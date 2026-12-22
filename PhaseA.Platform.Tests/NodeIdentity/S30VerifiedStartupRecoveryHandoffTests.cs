using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: exercise the production startup boundary on disposable SQLite only.
public sealed class S30VerifiedStartupRecoveryHandoffTests(ITestOutputHelper output)
{
    private const string Pending = "scheduler_previous_cleanup_unverified";
    private const string Integrity = "completed_node_binding_integrity_required";
    private const string Node = "startup-handoff-node";
    private const string Project = "startup-handoff-project";
    private static readonly MethodInfo? Recover = typeof(Program).GetMethod(
        "RecoverVerifiedPriorSchedulerAsync", BindingFlags.Static | BindingFlags.NonPublic);

    [Fact]
    public Task RequiresHeldSchedulerOwner() => SchedulerTestProcess.RunAsync(output, RequiresHeldSchedulerOwnerBody);

    [SchedulerCase]
    private Task RequiresHeldSchedulerOwnerBody() => ObserveAsync(async () =>
    {
        var fixture = await Fixture.CreateAsync();
        var before = await fixture.StateAsync();
        var requested = 0;
        var failure = await CaptureRefusalAsync(fixture, _ => { requested++; return 0; });
        var source = File.ReadAllText(Path.Combine(S206TestSupport.RepositoryRoot, "PhaseA.Platform", "Program.cs"));
        var handle = source.IndexOf("Program.RetainSchedulerOwnership(", StringComparison.Ordinal);
        var validate = source.IndexOf("PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(", StringComparison.Ordinal);
        var recover = source.IndexOf("await Program.RecoverVerifiedPriorSchedulerAsync(", StringComparison.Ordinal);
        var initialize = source.IndexOf("SqliteMetadataSchema.InitializeSingleNodeTestAsync(", StringComparison.Ordinal);
        return failure == Pending && requested == 0 && before == await fixture.StateAsync() &&
            handle >= 0 && handle < validate && validate < recover && recover < initialize;
    });

    [Fact]
    public Task PreservesBindingIntegrityGate() => SchedulerTestProcess.RunAsync(output, PreservesBindingIntegrityGateBody);

    [SchedulerCase]
    private Task PreservesBindingIntegrityGateBody() => ObserveAsync(async () =>
    {
        var fixture = await Fixture.CreateAsync();
        using var owner = fixture.HoldFixtureScheduler();
        await fixture.ExecuteAsync("UPDATE account_node_projections SET authority_revision = authority_revision + 1;");
        var corrupt = await fixture.StateAsync();
        var requested = 0;
        var failure = await CaptureRefusalAsync(fixture, _ => { requested++; return 0; });
        return failure == Integrity && requested == 0 && corrupt == await fixture.StateAsync();
    });

    [Fact]
    public Task ReadsProofBeforeMaintenance() => SchedulerTestProcess.RunAsync(output, ReadsProofBeforeMaintenanceBody);

    [SchedulerCase]
    private Task ReadsProofBeforeMaintenanceBody() => ObserveAsync(async () =>
    {
        var fixture = await Fixture.CreateAsync();
        using var owner = fixture.HoldFixtureScheduler();
        var before = await fixture.StateAsync();
        var reads = 0;
        var missing = await CaptureRefusalAsync(fixture, _ => { reads++; return null; },
            fixture.Options with { AdminTokenHash = null });
        var readBeforeMissingAuthority = reads == 1;
        var unauthorized = await CaptureRefusalAsync(fixture, _ => { reads++; return 0; },
            fixture.Options with { AdminTokenHash = null });
        return missing == Pending && unauthorized == Pending && readBeforeMissingAuthority && reads == 2 &&
            before == await fixture.StateAsync();
    });

    [Fact]
    public Task RefusesUnknownAndStaleEvidence() => SchedulerTestProcess.RunAsync(output, RefusesUnknownAndStaleEvidenceBody);

    [SchedulerCase]
    private Task RefusesUnknownAndStaleEvidenceBody() => ObserveAsync(async () =>
    {
        var fixture = await Fixture.CreateAsync();
        using var owner = fixture.HoldFixtureScheduler();
        var before = await fixture.StateAsync();
        var missing = await CaptureRefusalAsync(fixture, _ => null);
        var live = await CaptureRefusalAsync(fixture, _ => 1);
        var unchanged = before == await fixture.StateAsync();
        var advanced = false;
        var stale = await CaptureRefusalAsync(fixture, _ =>
        {
            fixture.ExecuteAsync("UPDATE runner_leases SET fence = fence + 1;").GetAwaiter().GetResult();
            advanced = true;
            return 0;
        });
        return missing == Pending && live == Pending && unchanged && stale == Pending && advanced &&
            await fixture.IsStillOutstandingAsync();
    });

    [Fact]
    public Task RechecksAfterReconciliation() => SchedulerTestProcess.RunAsync(output, RechecksAfterReconciliationBody);

    [SchedulerCase]
    private Task RechecksAfterReconciliationBody() => ObserveAsync(async () =>
    {
        var fixture = await Fixture.CreateAsync();
        using var owner = fixture.HoldFixtureScheduler();
        var reads = 0;
        var state = await fixture.BindingAsync();
        await RunGateAsync(fixture, _ => { reads++; return 0; });
        await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(fixture.Connection);
        var after = await fixture.Store.GetRunSnapshotAsync(fixture.Run!);
        return reads == 1 && after?.Status == "failed" && after.FinishedUtc is not null
            && await fixture.ScalarAsync("SELECT count(*) FROM runner_locks;") == "0"
            && await fixture.ScalarAsync("SELECT count(*) FROM runner_retired_native_attachments;") == "1"
            && state == await fixture.BindingAsync()
            && state == $"{Node}|0";
    });

    [Fact]
    public Task PreservesFreshAndIdleStart() => SchedulerTestProcess.RunAsync(output, PreservesFreshAndIdleStartBody);

    [SchedulerCase]
    private Task PreservesFreshAndIdleStartBody() => ObserveAsync(async () =>
    {
        var fresh = await Fixture.CreateAsync(fresh: true);
        var idle = await Fixture.CreateAsync(idle: true);
        using var owner = fresh.HoldFixtureScheduler();
        var before = idle.FileHash();
        var reads = 0;
        foreach (var fixture in new[] { fresh, idle })
        {
            if (Recover is null)
                await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(fixture.Connection);
            else
                await RunGateAsync(fixture, _ => { reads++; return 0; });
        }
        return reads == 0 && !File.Exists(fresh.DataFile) && before.SequenceEqual(idle.FileHash());
    }, existingGateIsSufficient: true);

    private async Task ObserveAsync(Func<Task<bool>> check, bool existingGateIsSufficient = false)
    {
        output.WriteLine("S206_S30_STARTUP_HANDOFF:" + JsonSerializer.Serialize(new
        {
            satisfied = (Recover is not null || existingGateIsSufficient) && await check(),
        }));
    }

    private static Task RunGateAsync(Fixture fixture, Func<string, uint?> nativeRead, PhaseAPlatformOptions? options = null) =>
        (Task)Recover!.Invoke(null, [fixture.Connection, options ?? fixture.Options, nativeRead, CancellationToken.None])!;

    private static async Task<string> CaptureRefusalAsync(Fixture fixture, Func<string, uint?> nativeRead,
        PhaseAPlatformOptions? options = null)
    {
        var error = await Assert.ThrowsAsync<InvalidOperationException>(() => RunGateAsync(fixture, nativeRead, options));
        return error.Message;
    }

    private sealed class Fixture(string root, string database, string connection, PhaseAPlatformOptions options,
        PhaseAMetadataStore store, string? run)
    {
        internal string DataFile { get; } = database;
        internal string Connection { get; } = connection;
        internal PhaseAPlatformOptions Options { get; } = options;
        internal PhaseAMetadataStore Store { get; } = store;
        internal string? Run { get; } = run;

        internal static async Task<Fixture> CreateAsync(bool fresh = false, bool idle = false)
        {
            var root = S206TestSupport.CreateOwnedFixtureRoot("s206-s30-startup-handoff-");
            var workspaceRoot = Path.Combine(root, "workspaces");
            Directory.CreateDirectory(workspaceRoot);
            var database = Path.Combine(root, "metadata.sqlite3");
            var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
                ["PHASEA_METADATA_DB_PATH"] = database,
                ["PHASEA_NODE_ID"] = Node,
            });
            var store = new PhaseAMetadataStore(connection, options);
            if (fresh) return new Fixture(root, database, connection, options, store, null);

            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var account = await store.EnsureSingleAdminAsync();
            if (idle) return new Fixture(root, database, connection, options, store, null);

            var layout = WorkspaceLayoutBuilder.Build(workspaceRoot, account, Project);
            var created = await store.CreateProjectAsync(new(Project, account, "Startup handoff", "Startup handoff",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(created.Succeeded);
            var project = await store.GetProjectSnapshotAsync(Project);
            var run = await store.CreateRunAsync(Project, project!.WorkspaceId, "project-web-preview");
            Assert.True(await store.TryAcquireRunnerLockAsync(Project, run));
            var fixture = new Fixture(root, database, connection, options, store, run);
            await fixture.ExecuteAsync("""
                PRAGMA journal_mode=WAL;
                UPDATE runs SET status='running',started_utc='2026-12-05T00:00:00Z' WHERE id=$run;
                INSERT INTO runner_native_attachments (run_id,project_id,node_id,fence,attachment_id,confirmed)
                SELECT r.id,r.project_id,'startup-handoff-node',l.fence,'handoff-test-attachment',1
                FROM runs r JOIN runner_leases l ON l.lease_id=r.id WHERE r.id=$run;
                """, run);
            return fixture;
        }

        internal FileStream HoldFixtureScheduler()
        {
            var stream = File.Open(Path.Combine(root, "fixture-scheduler.lock"), FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
            Program.RetainSchedulerOwnership(stream);
            return stream;
        }

        internal byte[] FileHash() => SHA256.HashData(File.ReadAllBytes(DataFile));

        internal Task<string> BindingAsync() => ScalarAsync(
            "SELECT node_id || '|' || scheduler_clean_shutdown FROM node_binding;");

        internal Task<string> StateAsync() => ScalarAsync("""
            SELECT group_concat(entry,';') FROM (
              SELECT 'run|' || id || '|' || status || '|' || COALESCE(finished_utc,'') AS entry FROM runs
              UNION ALL SELECT 'lock|' || run_id FROM runner_locks
              UNION ALL SELECT 'retired|' || attachment_id FROM runner_retired_native_attachments
              UNION ALL SELECT 'lease|' || lease_id || '|' || fence FROM runner_leases
              UNION ALL SELECT 'active|' || attachment_id || '|' || fence FROM runner_native_attachments
              UNION ALL SELECT 'project|' || id || '|' || node_id FROM projects
              UNION ALL SELECT 'node|' || node_id || '|' || scheduler_clean_shutdown FROM node_binding
              ORDER BY entry
            );
            """);

        internal async Task<bool> IsStillOutstandingAsync() =>
            (await Store.GetRunSnapshotAsync(Run!))?.Status == "running"
            && await ScalarAsync("SELECT count(*) FROM runner_locks;") == "1"
            && await ScalarAsync("SELECT count(*) FROM runner_native_attachments;") == "1"
            && await ScalarAsync("SELECT count(*) FROM runner_retired_native_attachments;") == "0";

        internal async Task ExecuteAsync(string sql, string? id = null)
        {
            await using var connection = new SqliteConnection(Connection);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            if (id is not null) command.Parameters.AddWithValue("$run", id);
            await command.ExecuteNonQueryAsync();
        }

        internal async Task<string> ScalarAsync(string sql)
        {
            await using var connection = new SqliteConnection(Connection);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            return Convert.ToString(await command.ExecuteScalarAsync(), System.Globalization.CultureInfo.InvariantCulture) ?? "";
        }
    }
}
