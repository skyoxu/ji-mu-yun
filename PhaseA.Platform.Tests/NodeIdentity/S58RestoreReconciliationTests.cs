using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD21: restore recovery preserves the durable outcome and reconciles interrupted work.
public sealed class S58RestoreReconciliationTests(ITestOutputHelper output)
{
    [Fact]
    public async Task RestoreReopenReconcilesOwnedDurableIntentAndFileOutcome()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s58-restore-reopen-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "local.sqlite3"), Pooling = false,
        }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new() { ["HOSTED_WORKSPACE_ROOT"] = workspace });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
        var store = new PhaseAMetadataStore(connectionString, options);
        await store.EnsureSingleAdminAsync();
        var owner = await store.CreateUserAccountAsync("s58-recovery-owner", 4);
        var actor = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(owner.Token));
        using var scope = S206TestSupport.EnterCurrentContext(actor);
        _ = store.CreateRestoreService();

        var observations = new List<object>();
        foreach (var (caseName, before, retained, interrupted) in new[]
        {
            ("before-switch", RestoreAttemptStatus.Staging, "previous content", true),
            ("after-switch", RestoreAttemptStatus.Staging, "new ready content", true),
            ("committed", RestoreAttemptStatus.Published, "already committed content", false),
            ("failed", RestoreAttemptStatus.Failed, "previous ready content", false),
        })
        {
            var projectId = $"s58-{caseName}";
            var project = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
            var created = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Owned recovery", "Fixture",
                "manual", "default", false, [], project.RootPath, project.RepoPath, project.RuntimePath, project.MetaPath));
            Assert.True(created.Succeeded);
            var target = Directory.CreateDirectory(project.RootPath).FullName;
            var current = Path.Combine(target, ".restore-current");
            var staging = Path.Combine(target, ".restore-staging", caseName);
            var previous = Path.Combine(target, ".restore-previous", caseName);
            var quarantine = Path.Combine(target, ".restore-quarantine", caseName);
            await PutContent(caseName == "before-switch" ? previous : current, retained);
            if (interrupted)
                await PutContent(staging, "unfinished staging");
            await SaveOwnedCheckpoint(connectionString, caseName, before, owner.AccountId, projectId,
                Assert.IsType<string>(created.WorkspaceId), target);

            // ADR-0061 AD19/21: use the same isolated destination boundary as RestorePrepared.
            // The fixed CI fixture provides a low-privilege identity. No Runner is launched.
            using var isolation = RunnerIsolationPolicy.PrepareWorkspace(new RunnerIsolationDescriptor(
                owner.AccountId, projectId, "phase-r-a-p", target, true,
                OperatingSystem.IsWindows(), OperatingSystem.IsWindows()));
            try
            {
                Assert.True(RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(isolation.Descriptor));
                for (var reopen = 0; reopen < 2; reopen++)
                {
                    var reopened = new PhaseAMetadataStore(connectionString, options);
                    var service = reopened.CreateRestoreService();
                    using var maintenance = RequestContext.UseCurrent(await reopened.ResolveStartupMaintenanceContextAsync());
                    service.ReconcileAtStartup();
                }
            }
            finally
            {
                RunnerIsolationPolicy.ForgetWorkspace(target);
            }

            var after = await ReadAttempt(connectionString, caseName);
            Assert.Equal(interrupted ? "Quarantined" : before.ToString(), after.Status);
            Assert.Equal(interrupted ? "restore_interrupted" : null, after.Category);
            Assert.Equal(interrupted ? new[] { "recorded", "reconciled" } : new[] { "recorded" }, after.History);
            Assert.Equal(retained, await File.ReadAllTextAsync(Path.Combine(current, "ordinary.txt")));
            Assert.False(Directory.Exists(staging));
            if (interrupted)
                Assert.Equal("unfinished staging", await File.ReadAllTextAsync(Path.Combine(quarantine, "ordinary.txt")));
            else
                Assert.False(Directory.Exists(quarantine));
            Assert.False(Directory.Exists(previous));
            observations.Add(new
            {
                Case = caseName, Status = after.Status, Category = after.Category, History = after.History,
                RetainedReadyContent = true, StagingQuarantined = Directory.Exists(quarantine),
            });
        }

        output.WriteLine("S206_S58_RECOVERY_REOPEN:" + JsonSerializer.Serialize(observations));
    }

    private static async Task PutContent(string directory, string content)
    {
        Directory.CreateDirectory(directory);
        await File.WriteAllTextAsync(Path.Combine(directory, "ordinary.txt"), content);
    }

    // Seed only the persisted interruption point in this test-owned database. Production reopens and classifies it.
    private static async Task SaveOwnedCheckpoint(string connectionString, string id, RestoreAttemptStatus state,
        string account, string project, string workspace, string target)
    {
        await using var db = new SqliteConnection(connectionString);
        await db.OpenAsync();
        await using var command = db.CreateCommand();
        command.CommandText = """
            INSERT INTO restore_attempts
                (attempt_id, idempotency_key, snapshot_id, workspace_id, account_id, project_id, status, fence, updated_utc, target)
            VALUES ($id, $id, $snapshot, $workspace, $account, $project, $status, 1, $updated, $target);
            INSERT INTO restore_attempt_history (attempt_id, sequence, stage, outcome)
            VALUES ($id, 1, 'checkpoint', 'recorded');
            """;
        command.Parameters.AddWithValue("$id", id);
        command.Parameters.AddWithValue("$snapshot", $"{id}-snapshot");
        command.Parameters.AddWithValue("$workspace", workspace);
        command.Parameters.AddWithValue("$account", account);
        command.Parameters.AddWithValue("$project", project);
        command.Parameters.AddWithValue("$status", state.ToString());
        command.Parameters.AddWithValue("$updated", DateTimeOffset.UtcNow.ToString("O"));
        command.Parameters.AddWithValue("$target", target);
        await command.ExecuteNonQueryAsync();
    }

    private static async Task<(string Status, string? Category, string[] History)> ReadAttempt(
        string connectionString, string id)
    {
        await using var db = new SqliteConnection(new SqliteConnectionStringBuilder(connectionString)
            { Mode = SqliteOpenMode.ReadOnly }.ToString());
        await db.OpenAsync();
        await using var command = db.CreateCommand();
        command.CommandText = """
            SELECT status, failure_category FROM restore_attempts WHERE attempt_id = $id;
            SELECT outcome FROM restore_attempt_history WHERE attempt_id = $id ORDER BY sequence;
            """;
        command.Parameters.AddWithValue("$id", id);
        await using var reader = await command.ExecuteReaderAsync();
        Assert.True(await reader.ReadAsync());
        var status = reader.GetString(0);
        var category = reader.IsDBNull(1) ? null : reader.GetString(1);
        Assert.False(await reader.ReadAsync());
        Assert.True(await reader.NextResultAsync());
        var history = new List<string>();
        while (await reader.ReadAsync())
            history.Add(reader.GetString(0));
        return (status, category, history.ToArray());
    }
}
