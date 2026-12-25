using System.Security.Principal;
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

// ADR-0061 AD21: ordinary file deletion is recoverable only through a retained covering snapshot.
public sealed class S58CoveringSnapshotTests(ITestOutputHelper output)
{
    [Fact]
    public Task DeletedOwnedFileReturnsOnlyWithItsCoveringSnapshotAndBoundEvidence() => SchedulerTestProcess.RunAsync(output, DeletedOwnedFileReturnsOnlyWithItsCoveringSnapshotAndBoundEvidenceBody);

    [SchedulerCase]
    private async Task DeletedOwnedFileReturnsOnlyWithItsCoveringSnapshotAndBoundEvidenceBody()
    {
        Assert.True(OperatingSystem.IsWindows(), "This case requires the Windows restore and ACL boundary.");
        var root = S206TestSupport.CreateOwnedFixtureRoot("s58-covering-snapshot-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "local.sqlite3"), Pooling = false,
        }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new() { ["HOSTED_WORKSPACE_ROOT"] = workspace });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
        var backing = new PhaseAMetadataStore(connectionString, options);
        NodeProjectMetadata store = backing;
        var owner = await backing.CreateUserAccountAsync("s58-covering-owner", 1);
        var actor = await S206TestSupport.FixtureContextAsync(backing, PhaseAAuth.HashTokenForStorage(owner.Token));
        using var current = S206TestSupport.EnterCurrentContext(actor);
        const string projectId = "s58-covering";
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var allocation = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Covering snapshot", "Fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(allocation.Succeeded);
        await backing.SetProjectBootstrapStatusAsync(projectId, "succeeded", null);
        var before = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
        Assert.True(WorkspacePathPolicy.IsUnderRoot(workspace, before.WorkspaceRootPath));
        RunnerIsolationPolicy.RequireNoReparsePoint(Path.GetPathRoot(workspace)!, before.WorkspaceRootPath);
        var localService = (NTAccount)new SecurityIdentifier(WellKnownSidType.LocalServiceSid, null)
            .Translate(typeof(NTAccount));
        var descriptor = new RunnerIsolationDescriptor(owner.AccountId, projectId, localService.Value,
            before.WorkspaceRootPath, true, true, true);
        using var registration = RunnerIsolationPolicy.PrepareWorkspace(descriptor);
        Assert.True(RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(descriptor));
        Directory.CreateDirectory(before.RepoPath);
        const string fileName = "ordinary-content.txt";
        var originalFile = Path.Combine(before.RepoPath, fileName);
        var content = "Owned content in a covering snapshot."u8.ToArray();
        await File.WriteAllBytesAsync(originalFile, content);

        var storage = backing.CreateWorkspaceStorageService();
        var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, backing);
        var packages = new ProjectPackageService(store, options, queue, processRunner: new NoProcess(), storage: storage);
        var priorRun = await store.CreateRunAsync(projectId, before.WorkspaceId, "prototype-7day-playable");
        await store.CompleteRunAsync(priorRun, "succeeded", 0, "", "", "{}");
        var package = await packages.CreatePackageAsync(owner.AccountId, projectId, requestContext: actor);
        Assert.Equal("succeeded", package.Status);
        var packageName = Assert.IsType<string>(package.FileName);
        var snapshotId = Assert.IsType<string>(package.SnapshotId);
        var covering = Assert.Single(storage.ListSnapshots(owner.AccountId, projectId),
            snapshot => snapshot.Manifest.SnapshotId == snapshotId);
        Assert.Equal(content, covering.Manifest.ReadProtectedContent()[$"repo/{fileName}"]);

        var scheduler = SchedulerOwnedWork.BindProductionHost();
        try
        {
            var restore = new ProjectPackageRestoreService(store, options, packages, storage,
                backing.CreateRestoreService(), queue, new RunCancellationService(),
                NullLogger<ProjectPackageRestoreService>.Instance);
            File.Delete(originalFile);
            Assert.False(File.Exists(originalFile));
            var request = await restore.AdmitAsync(actor, projectId, packageName, "s58-recover-deleted-file");
            var operationId = Assert.IsType<string>(request.OperationId);
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(25));
            RunSnapshot? run;
            do
            {
                run = await store.GetRunSnapshotAsync(operationId, deadline.Token);
                if (run is not null && run.Status is not ("queued" or "running") &&
                    await store.GetRunnerLockOwnerAsync(projectId, deadline.Token) is null)
                    break;
                await Task.Delay(25, deadline.Token);
            } while (true);
            Assert.Equal("succeeded", run.Status);
            var active = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
            Assert.NotEqual(before.RepoPath, active.RepoPath);
            Assert.Equal(before.WorkspaceId, active.WorkspaceId);
            var restoredFile = Path.Combine(active.RepoPath, fileName);
            Assert.True(WorkspacePathPolicy.IsUnderRoot(workspace, restoredFile));
            Assert.Equal(content, await File.ReadAllBytesAsync(restoredFile));
            using (var evidence = JsonDocument.Parse(Assert.IsType<string>(run.EvidenceJson)))
            {
                Assert.Equal(snapshotId, evidence.RootElement.GetProperty("snapshotId").GetString());
                Assert.Equal(operationId, evidence.RootElement.GetProperty("producerRunId").GetString());
                Assert.True(evidence.RootElement.GetProperty("activated").GetBoolean());
            }

            storage.SoftDeleteSnapshot(actor, snapshotId);
            Assert.DoesNotContain(storage.ListSnapshots(owner.AccountId, projectId),
                snapshot => snapshot.Manifest.SnapshotId == snapshotId);
            File.Delete(restoredFile);
            var historyBefore = await store.ListRunsForProjectAsync(projectId);
            var denied = await restore.AdmitAsync(actor, projectId, packageName, "s58-no-covering-snapshot");
            Assert.Equal("package_snapshot_unavailable", denied.FailureCode);
            Assert.Null(denied.OperationId);
            Assert.False(File.Exists(restoredFile));
            Assert.Equal(active, await store.GetProjectSnapshotAsync(projectId));
            Assert.Equal(historyBefore, await store.ListRunsForProjectAsync(projectId));
            Assert.Null(await store.GetRunnerLockOwnerAsync(projectId));
            output.WriteLine("S206_S58_COVERING_SNAPSHOT:" + JsonSerializer.Serialize(new
            {
                BoundRecovery = true, CoveringContentRestored = true,
                MissingProofDecision = denied.FailureCode, NoUnsupportedRecovery = true,
            }));
        }
        finally
        {
            scheduler.CloseAdmission();
            Assert.True(await scheduler.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(8)));
        }
    }

    private sealed class NoProcess : IHostedProcessRunner
    {
        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
            => throw new InvalidOperationException("The owned package recovery must not launch a process.");
    }
}
