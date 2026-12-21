using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18/19. No native account, process, listener or machine-wide state.
public sealed class DurableWorkspaceRestartTests
{
    [Theory]
    [InlineData("registered")]
    [InlineData("unregistered")]
    [InlineData("unknown-running")]
    [InlineData("runner-lock")]
    [InlineData("changed-workspace")]
    [InlineData("rollback")]
    [InlineData("queued-only")]
    [InlineData("no-start-record")]
    public async Task RecoveryRequiresExactLocalOwnershipOfTheCompleteRunningSet(string scenario)
    {
        var root = Directory.CreateTempSubdirectory("owned-restart-");
        try
        {
            var db = Path.Combine(root.FullName, "metadata.sqlite3");
            var connection = new SqliteConnectionStringBuilder { DataSource = db, Pooling = false }.ToString();
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = root.FullName,
                ["PHASEA_METADATA_DB_PATH"] = db,
            });
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var store = new PhaseAMetadataStore(connection, options);
            var account = await store.EnsureSingleAdminAsync();
            const string id = "owned-restart";
            var layout = WorkspaceLayoutBuilder.Build(root.FullName, account, id);
            Assert.True((await store.CreateProjectAsync(new(id, account, "Restart", "Restart", "manual",
                "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
            var workspace = (await store.GetProjectSnapshotAsync(id))!.WorkspaceId;
            var queued = await store.GetOrCreateProjectOperationRunAsync(id, workspace, "workspace-snapshot:queued", "workspace-snapshot", default);
            var running = await store.GetOrCreateProjectOperationRunAsync(id, workspace, "workspace-restore:running",
                scenario == "unregistered" ? null : "workspace-restore", default);
            if (scenario is "unregistered" or "no-start-record")
                await store.MarkRunStartedAsync(running.RunId);
            else if (scenario != "queued-only")
                Assert.True(await store.TryMarkRunStartedAsync(running.RunId, null, "workspace-restore", default));
            if (scenario == "runner-lock")
                Assert.True(await store.TryAcquireRunnerLockAsync(id, running.RunId));
            if (scenario == "unknown-running")
                await store.MarkRunStartedAsync(await store.CreateRunAsync(id, workspace, "project-web-preview"));
            if (scenario == "changed-workspace")
            {
                await using var dbConnection = new SqliteConnection(connection);
                await dbConnection.OpenAsync();
                await using var command = dbConnection.CreateCommand();
                command.CommandText = "UPDATE workspaces SET root_path = root_path || '-changed' WHERE id = $id";
                command.Parameters.AddWithValue("$id", workspace);
                Assert.Equal(1, await command.ExecuteNonQueryAsync());
            }
            if (scenario == "rollback")
            {
                await using var dbConnection = new SqliteConnection(connection);
                await dbConnection.OpenAsync();
                await using var command = dbConnection.CreateCommand();
                command.CommandText = """
                    CREATE TRIGGER stop_second BEFORE UPDATE OF status ON runs
                    WHEN NEW.status='failed' AND (SELECT COUNT(*) FROM runs WHERE status='failed') > 0
                    BEGIN SELECT RAISE(ABORT, 'controlled rollback'); END;
                    """;
                await command.ExecuteNonQueryAsync();
            }

            var reopened = new PhaseAMetadataStore(connection, options);
            var requireRunning = scenario != "queued-only";
            Assert.Equal(scenario is "registered" or "rollback" or "changed-workspace",
                await reopened.HasOnlyLocalRunningOperationsAsync(default));
            const string message = "The service restarted before completion.";
            await Assert.ThrowsAsync<UnauthorizedAccessException>(
                () => reopened.ReconcileLocalWorkspaceOperationsAsync(message, requireRunning));
            using var owner = RequestContext.UseCurrent(await reopened.ResolveStartupMaintenanceContextAsync());
            if (scenario == "rollback")
            {
                var failure = await Assert.ThrowsAsync<SqliteException>(
                    () => reopened.ReconcileLocalWorkspaceOperationsAsync(message, requireRunning));
                Assert.Contains("controlled rollback", failure.Message);
                Assert.Equal("queued", (await store.GetRunSnapshotAsync(queued.RunId))!.Status);
                Assert.Equal("running", (await store.GetRunSnapshotAsync(running.RunId))!.Status);
                return;
            }
            var count = await reopened.ReconcileLocalWorkspaceOperationsAsync(message, requireRunning);
            var accepted = scenario is "registered" or "queued-only";
            Assert.Equal(accepted ? 2 : 0, count);
            Assert.Equal(accepted ? "failed" : "queued", (await store.GetRunSnapshotAsync(queued.RunId))!.Status);
            Assert.Equal(accepted ? "failed" : "running", (await store.GetRunSnapshotAsync(running.RunId))!.Status);
            if (accepted)
            {
                Assert.Equal(0, await reopened.ReconcileLocalWorkspaceOperationsAsync(message, requireRunning));
                await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connection);
                Assert.Equal(queued.RunId, (await store.GetOrCreateProjectOperationRunAsync(
                    id, workspace, "workspace-snapshot:queued")).RunId);
            }
        }
        finally
        {
            root.Delete(recursive: true);
        }
    }
}
