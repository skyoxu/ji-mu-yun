using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S77SchedulerRecoveryReadinessTests(ITestOutputHelper output)
{
    // ADR-0061 AD18: exercise the real read-only startup preflight against disposable metadata.
    [Fact]
    public async Task PreservesUnverifiedPreviousSchedulerCommitments()
    {
        var root = Directory.CreateTempSubdirectory("s77-recovery-");
        try
        {
            var before = ReadComposition();
            var observations = new List<(bool Admitted, bool Unchanged)>();
            foreach (var scenario in new[] { "fresh", "idle", "lock", "running" })
            {
                var builder = new SqliteConnectionStringBuilder
                {
                    DataSource = Path.Combine(root.FullName, scenario + ".sqlite3"),
                    Pooling = false
                };
                var connectionString = builder.ToString();
                if (scenario != "fresh")
                    await ArrangeMetadataAsync(connectionString, scenario);
                var prior = Digest(builder.DataSource);
                bool admitted;
                try
                {
                    await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString);
                    admitted = true;
                }
                catch (InvalidOperationException error) when (error.Message == "scheduler_previous_cleanup_unverified")
                {
                    admitted = false;
                }
                observations.Add((admitted, prior == Digest(builder.DataSource)));
            }

            var acquisition = before.IndexOf("Program.RetainSchedulerOwnership(", StringComparison.Ordinal);
            var validation = before.IndexOf("PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(", StringComparison.Ordinal);
            var schema = before.IndexOf("SqliteMetadataSchema.InitializeSingleNodeTestAsync(", StringComparison.Ordinal);
            var reconciliation = before.IndexOf("metadataStore.ReconcileInterruptedRunsAsync(", StringComparison.Ordinal);
            output.WriteLine("S77_RECOVERY_READINESS:" + JsonSerializer.Serialize(new
            {
                ordered = acquisition >= 0 && acquisition < validation && validation < schema && schema < reconciliation,
                freshAdmitted = observations[0].Admitted,
                dirtyIdleAdmitted = observations[1].Admitted,
                dirtyLockRejected = !observations[2].Admitted,
                dirtyRunRejected = !observations[3].Admitted,
                metadataUnchanged = observations.All(x => x.Unchanged)
            }));
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete(recursive: false);
        }
    }

    private static async Task ArrangeMetadataAsync(string connectionString, string scenario)
    {
        await SqliteMetadataSchema.InitializeAsync(connectionString);
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = """
            INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
            VALUES (1, 'fixture-node', 1, 'single_node_test', 0);
            INSERT INTO accounts (id, username, created_utc, home_node_id)
            VALUES ('fixture-account', 's77-fixture', '2026-12-01', 'fixture-node');
            INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
            VALUES ('fixture-project', 'fixture-account', 'Fixture', 'Fixture', 'manual', 'fixture', '2026-12-01', 'fixture-node');
            """;
        switch (scenario)
        {
            case "lock":
                command.CommandText += """
                    INSERT INTO runner_locks (project_id, acquired_utc)
                    VALUES ('fixture-project', '2026-12-01');
                    """;
                break;
            case "running":
                command.CommandText += """
                    INSERT INTO runs (id, project_id, run_type, status, created_utc)
                    VALUES ('fixture-run', 'fixture-project', 'fixture-type', 'running', '2026-12-01');
                    """;
                break;
        }
        await command.ExecuteNonQueryAsync();
    }

    private static string? Digest(string path) =>
        File.Exists(path) ? Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))) : null;

    private static string ReadComposition()
    {
        for (var current = new DirectoryInfo(AppContext.BaseDirectory); current is not null; current = current.Parent)
        {
            var path = Path.Combine(current.FullName, "PhaseA.Platform", "Program.cs");
            if (File.Exists(path)) return File.ReadAllText(path);
        }
        throw new DirectoryNotFoundException("The product composition root was not found.");
    }
}

