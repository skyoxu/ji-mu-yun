using System.Text.Json;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Logging.Abstractions;
using PhaseA.Platform.Data;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S11RestoreAdmissionTests(ITestOutputHelper output)
{
    [Fact]
    public async Task MissingPackageLeavesTheOwnedRestoreQueueIdle()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-restore-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("restore-catalog-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        const string projectId = "s11-restore-catalog";
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var creation = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Restore catalog", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(creation.Succeeded, "Restore test project was not initialized.");
        NodeProjectMetadata authority = store;
        var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority);
        var process = new RestoreProcessMonitor();
        var storage = store.CreateWorkspaceStorageService();
        var restore = store.CreateRestoreService(new RouteRecoveryAuthorityResolver(connection));
        var packages = new ProjectPackageService(authority, options, queue, processRunner: process);
        var admission = new ProjectPackageRestoreService(authority, options, packages, storage,
            restore, queue, new RunCancellationService(), NullLogger<ProjectPackageRestoreService>.Instance);

        var catalog = await packages.ListPackagesAsync(owner.AccountId, projectId);
        var snapshot = await File.ReadAllBytesAsync(database);
        var ordinary = await admission.AdmitAsync(owner, projectId, "unavailable.zip", "ordinary-restore");
        var repeated = await admission.AdmitAsync(owner, projectId, "unavailable.zip", "ordinary-restore");
        var queueState = queue.GetReadback(owner.AccountId, includeAll: false);
        output.WriteLine("S206_S11_RESTORE_ADMISSION:" + JsonSerializer.Serialize(new
        {
            readOwnEmptyCatalog = catalog?.ProjectId == projectId && catalog.Packages.Count == 0,
            ordinary.FailureCode,
            noOperation = ordinary.OperationId is null,
            stableRepeat = ordinary == repeated,
            queueIdle = !queueState.Running && queueState.QueuedCount == 0,
            noRunnerLock = await store.GetRunnerLockOwnerAsync(projectId) is null,
            runCount = (await store.ListRunsForProjectAsync(projectId)).Count,
            databaseUnchanged = snapshot.SequenceEqual(await File.ReadAllBytesAsync(database)),
            processCalls = process.Calls,
        }));
    }

    private sealed class RestoreProcessMonitor : IHostedProcessRunner
    {
        public int Calls { get; private set; }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
        {
            Calls++;
            throw new InvalidOperationException("A missing package must not reach the process runner.");
        }
    }
}
