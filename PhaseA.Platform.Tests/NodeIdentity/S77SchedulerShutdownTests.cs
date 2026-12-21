using System.Reflection;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S77SchedulerShutdownTests(ITestOutputHelper output)
{
    private const BindingFlags Member = BindingFlags.Instance | BindingFlags.NonPublic;

    // ADR-0061 AD18: use disposable node metadata and the current host-owned shutdown route.
    [Fact]
    public async Task CommitsCleanOnlyAfterKnownOwnedWorkStops()
    {
        const string node = "fixture-shutdown-node";
        var root = Directory.CreateTempSubdirectory("s77-shutdown-");
        try
        {
            var connectionString = await PrepareAsync(root.FullName, node);
            var options = LoadOptions(root.FullName, node, "production");
            var store = new PhaseAMetadataStore(connectionString, options);
            await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString);
            var tracker = typeof(PhaseAMetadataStore).Assembly.GetType("PhaseA.Platform.Runs.SchedulerOwnedWork");
            var apply = typeof(PhaseAMetadataStore).GetMethod("TryMarkSchedulerCleanAsync", Member);
            var methods = tracker is not null && apply is not null;
            var activeDirty = false;
            var lateRejected = false;
            var knownClean = false;
            var unknownDirty = false;
            var durableDirty = false;
            var entryDirty = false;
            var wrongNodeDirty = false;
            if (methods)
            {
                object NewTracker() => Activator.CreateInstance(tracker!, nonPublic: true)!;
                object? Call(object current, string name) => tracker!.GetMethod(name, Member)!.Invoke(current, null);
                Task<bool> Commit(PhaseAMetadataStore target, object current) =>
                    (Task<bool>)apply!.Invoke(target, [current, CancellationToken.None])!;

                var current = NewTracker();
                var live = (IDisposable)Call(current, "Begin")!;
                Call(current, "CloseAdmission");
                activeDirty = !await Commit(store, current) && await ReadFlagAsync(connectionString) == 0;
                try
                {
                    using var late = (IDisposable)Call(current, "Begin")!;
                }
                catch (TargetInvocationException e) when (e.InnerException is OperationCanceledException)
                {
                    lateRejected = true;
                }
                live.Dispose();
                knownClean = await Commit(store, current) && await ReadFlagAsync(connectionString) == 1;

                await ExecuteAsync(connectionString, "UPDATE node_binding SET scheduler_clean_shutdown=0;");
                var uncertain = NewTracker();
                Call(uncertain, "MarkUnverified");
                Call(uncertain, "CloseAdmission");
                unknownDirty = !await Commit(store, uncertain) && await ReadFlagAsync(connectionString) == 0;
                var entry = new PhaseAMetadataStore(connectionString, LoadOptions(root.FullName, node, "entry"));
                entryDirty = !await Commit(entry, current) && await ReadFlagAsync(connectionString) == 0;
                var other = new PhaseAMetadataStore(connectionString, LoadOptions(root.FullName, "foreign-node", "production"));
                wrongNodeDirty = !await Commit(other, current) && await ReadFlagAsync(connectionString) == 0;

                await ExecuteAsync(connectionString, """
                    INSERT INTO runs (id, project_id, run_type, status, created_utc)
                    VALUES ('fixture-run','fixture-project','fixture-type','running','2026-12-01');
                    """);
                durableDirty = !await Commit(store, current) && await ReadFlagAsync(connectionString) == 0;
            }

            var source = ReadComposition();
            var owned = source.IndexOf("Program.RetainSchedulerOwnership(", StringComparison.Ordinal);
            var seal = source.IndexOf("schedulerWork?.CloseAdmission(", StringComparison.Ordinal);
            var stop = source.IndexOf("await app.RunAsync(options.AppBindUrl)", StringComparison.Ordinal);
            var commit = source.IndexOf("metadataStore.TryMarkSchedulerCleanAsync(", StringComparison.Ordinal);
            output.WriteLine("S77_SHUTDOWN:" + JsonSerializer.Serialize(new
            {
                ordered = owned >= 0 && owned < seal && seal < stop && stop < commit,
                activeDirty, lateRejected, knownClean, unknownDirty, durableDirty, entryDirty, wrongNodeDirty
            }));
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete(recursive: false);
        }
    }

    private static PhaseAPlatformOptions LoadOptions(string root, string node, string role) =>
        PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "node.sqlite3"),
            ["HOSTED_WORKSPACE_ROOT"] = root,
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PHASEA_ENABLED_ROLES"] = role,
            ["PHASEA_NODE_ID"] = node,
            ["PHASEA_NODE_SCOPE"] = "single_node_test",
            ["PHASEA_NODE_TOPOLOGY"] = "single_service",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false"
        });

    private static async Task<string> PrepareAsync(string root, string node)
    {
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "node.sqlite3"), Pooling = false
        }.ToString();
        await SqliteMetadataSchema.InitializeAsync(connection);
        await ExecuteAsync(connection, """
            INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
            VALUES (1, $node, 1, 'single_node_test', 0);
            INSERT INTO accounts (id, username, created_utc, home_node_id)
            VALUES ('fixture-account', 's77-shutdown', '2026-12-01', $node);
            INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
            VALUES ('fixture-project','fixture-account','Fixture','Fixture','manual','fixture','2026-12-01',$node);
            """, node);
        return connection;
    }

    private static async Task ExecuteAsync(string connectionString, string sql, string? node = null)
    {
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = sql;
        if (node is not null) command.Parameters.AddWithValue("$node", node);
        await command.ExecuteNonQueryAsync();
    }

    private static async Task<int> ReadFlagAsync(string connectionString)
    {
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = "SELECT scheduler_clean_shutdown FROM node_binding WHERE singleton_key=1;";
        return Convert.ToInt32(await command.ExecuteScalarAsync());
    }

    private static string ReadComposition() => File.ReadAllText(
        Path.Combine(S206TestSupport.RepositoryRoot, "PhaseA.Platform", "Program.cs"));
}

