using System.Text.Json;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD19/21: the owned activation records the new generation and requires revalidation.
public sealed class S58RestoreActivationTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OwnedActivationKeepsRunHistoryAndPinsRevalidationToTheCommittedGeneration()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s58-restore-activate-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "local.sqlite3"), Pooling = false,
        }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new() { ["HOSTED_WORKSPACE_ROOT"] = workspace });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
        var backing = new PhaseAMetadataStore(connectionString, options);
        NodeProjectMetadata metadata = backing;
        var owner = await backing.CreateUserAccountAsync("s58-activation-owner", 1);
        var actor = await S206TestSupport.FixtureContextAsync(backing, PhaseAAuth.HashTokenForStorage(owner.Token));
        using var scope = S206TestSupport.EnterCurrentContext(actor);
        const string projectId = "s58-activation";
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var allocation = await metadata.CreateProjectAsync(new(projectId, owner.AccountId, "Owned activation", "Fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(allocation.Succeeded);
        var project = Assert.IsType<ProjectSnapshot>(await metadata.GetProjectSnapshotAsync(projectId));
        var originalGeneration = WorkspaceGenerationPaths.SourceGenerationId(project);
        Directory.CreateDirectory(project.RepoPath);
        const string fileName = "ordinary.txt";
        var oldFile = Path.Combine(project.RepoPath, fileName);
        await File.WriteAllTextAsync(oldFile, "prior generation");

        var storage = backing.CreateWorkspaceStorageService();
        var snapshot = storage.CreateSnapshot(actor, project.RepoPath, "s58-owned-activation", project.WorkspaceId,
            projectId, "s58 owned activation", new HashSet<string>());
        var savedBytes = snapshot.Manifest.ReadProtectedContent()[fileName];
        var generation = Path.Combine(WorkspaceGenerationPaths.StorageRoot(project), ".restore-generations", "s58-current");
        foreach (var part in new[] { "repo", "runtime", "meta" })
            Directory.CreateDirectory(Path.Combine(generation, part));
        var newFile = Path.Combine(generation, "repo", fileName);
        await File.WriteAllBytesAsync(newFile, savedBytes);

        var priorRunId = await metadata.CreateRunAsync(projectId, project.WorkspaceId, "prototype-7day-playable");
        await backing.MarkRunStartedAsync(priorRunId);
        await backing.CompleteRunAsync(priorRunId, "succeeded", 0, "", "", ValidationEvidence(originalGeneration));
        var priorRun = Assert.IsType<RunSnapshot>(await metadata.GetRunSnapshotAsync(priorRunId));
        var activationId = await metadata.CreateRunAsync(projectId, project.WorkspaceId, "project-package-restore");
        Assert.True(await metadata.TryAcquireRunnerLockAsync(projectId, activationId));
        Assert.True(await metadata.TryMarkRunStartedAsync(activationId, 0));
        Assert.True(await metadata.IsCurrentWorkspaceGenerationAsync(project, activationId));
        var restores = backing.CreateRestoreService();
        var activationLease = Assert.IsType<RunnerLease>(restores.GetAuthoritativeLease(owner.AccountId, projectId));
        Assert.Equal(activationId, activationLease.LeaseId);
        Assert.Null(await metadata.GetLastWorkspaceActivationUtcAsync(owner.AccountId, projectId));
        var running = Assert.IsType<RunSnapshot>(await metadata.GetRunSnapshotAsync(activationId));

        using var shutdown = new FixtureHostLifetime();
        var stoppingOptions = options with { };
        stoppingOptions.BindNodeLifetime(shutdown);
        shutdown.StopApplication();
        var stopping = new PhaseAMetadataStore(connectionString, stoppingOptions);
        var closing = await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            stopping.ActivateWorkspaceGenerationAsync(project, activationId, snapshot.Manifest.SnapshotId,
                "s58-owned-activation-attempt", generation, actor.CredentialId));
        Assert.Equal("production_admission_closed", closing.Message);
        await AssertStillStaged();

        var anotherNode = new PhaseAMetadataStore(connectionString, options with { NodeId = "s58-other-node" });
        await Assert.ThrowsAsync<UnauthorizedAccessException>(() => anotherNode.ActivateWorkspaceGenerationAsync(
            project, activationId, snapshot.Manifest.SnapshotId, "s58-owned-activation-attempt", generation, actor.CredentialId));
        await AssertStillStaged();

        await SetProjectionEnabled(false);
        try
        {
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => backing.ActivateWorkspaceGenerationAsync(
                project, activationId, snapshot.Manifest.SnapshotId, "s58-owned-activation-attempt", generation, actor.CredentialId));
            await AssertStillStaged();
        }
        finally
        {
            await SetProjectionEnabled(true);
        }

        await metadata.ActivateWorkspaceGenerationAsync(project, activationId, snapshot.Manifest.SnapshotId,
            "s58-owned-activation-attempt", generation, actor.CredentialId);

        var active = Assert.IsType<ProjectSnapshot>(await metadata.GetProjectSnapshotAsync(projectId));
        var activeGeneration = WorkspaceGenerationPaths.SourceGenerationId(active);
        Assert.NotEqual(originalGeneration, activeGeneration);
        Assert.Equal((project.AccountId, project.WorkspaceId), (active.AccountId, active.WorkspaceId));
        Assert.Equal((generation, Path.Combine(generation, "repo"), Path.Combine(generation, "runtime"),
            Path.Combine(generation, "meta")), (active.WorkspaceRootPath, active.RepoPath, active.RuntimePath, active.MetaPath));
        var activation = Assert.IsType<RunSnapshot>(await metadata.GetRunSnapshotAsync(activationId));
        Assert.Equal("succeeded", activation.Status);
        Assert.Null(await metadata.GetRunnerLockOwnerAsync(projectId));
        Assert.Equal(priorRun, await metadata.GetRunSnapshotAsync(priorRunId));
        Assert.Equal(savedBytes, await File.ReadAllBytesAsync(newFile));
        Assert.Equal(savedBytes, await File.ReadAllBytesAsync(oldFile));
        var stamp = Assert.IsType<DateTimeOffset>(await metadata.GetLastWorkspaceActivationUtcAsync(owner.AccountId, projectId));
        using var evidence = JsonDocument.Parse(Assert.IsType<string>(activation.EvidenceJson));
        Assert.Equal(activationId, evidence.RootElement.GetProperty("producerRunId").GetString());
        Assert.Equal(snapshot.Manifest.SnapshotId, evidence.RootElement.GetProperty("snapshotId").GetString());
        Assert.Equal(stamp, evidence.RootElement.GetProperty("activatedUtc").GetDateTimeOffset());
        Assert.True(evidence.RootElement.GetProperty("revalidationRequired").GetBoolean());
        Assert.True(await metadata.RequiresRestoreValidationAsync(owner.AccountId, projectId));

        // Record an ordinary fixture validation result for the new generation through the existing run store.
        var validationId = await metadata.CreateRunAsync(projectId, project.WorkspaceId, "prototype-7day-playable");
        Assert.True(await metadata.TryAcquireRunnerLockAsync(projectId, validationId));
        var currentLease = Assert.IsType<RunnerLease>(restores.GetAuthoritativeLease(owner.AccountId, projectId));
        Assert.Equal(validationId, currentLease.LeaseId);
        Assert.True(currentLease.Fence > activationLease.Fence);
        var permittedEffects = 0;
        foreach (var (source, leaseId) in new[]
        {
            (project, validationId),
            (active, activationId),
            (active, validationId),
        })
        {
            if (await metadata.IsCurrentWorkspaceGenerationAsync(source, leaseId))
                permittedEffects++;
        }
        Assert.Equal(1, permittedEffects);
        await metadata.ReleaseRunnerLockAsync(projectId, validationId);
        await backing.MarkRunStartedAsync(validationId);
        await backing.CompleteRunAsync(validationId, "succeeded", 0, "", "", ValidationEvidence(activeGeneration));
        Assert.False(await metadata.RequiresRestoreValidationAsync(owner.AccountId, projectId));
        output.WriteLine("S206_S58_OWNED_ACTIVATION:" + JsonSerializer.Serialize(new
        {
            Activation = activation.Status, KeptPriorRun = true, ReleasedOwnLock = true,
            NewGenerationRevalidation = true,
            StoppedRolePreservedState = true,
            DisabledProjectionPreservedState = true,
            LockedAdmissionEffects = permittedEffects,
            FenceAdvanced = currentLease.Fence > activationLease.Fence,
            DifferentNodePreservedState = true,
        }));

        async Task AssertStillStaged()
        {
            Assert.Equal(project, await backing.GetProjectSnapshotAsync(projectId));
            Assert.Equal(running, await backing.GetRunSnapshotAsync(activationId));
            Assert.Null(await backing.GetLastWorkspaceActivationUtcAsync(owner.AccountId, projectId));
            Assert.Equal(activationId, await backing.GetRunnerLockOwnerAsync(projectId));
            Assert.Equal(savedBytes, await File.ReadAllBytesAsync(newFile));
        }

        async Task SetProjectionEnabled(bool enabled)
        {
            // Toggle the test owner's projection in this private database to model an authority change after staging.
            await using var connection = new SqliteConnection(connectionString);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = "UPDATE account_node_projections SET is_enabled = $enabled WHERE account_id = $owner;";
            command.Parameters.AddWithValue("$enabled", enabled ? 1 : 0);
            command.Parameters.AddWithValue("$owner", owner.AccountId);
            Assert.Equal(1, await command.ExecuteNonQueryAsync());
        }
    }

    private static string ValidationEvidence(string generation) => JsonSerializer.Serialize(new
    {
        validation_only = true, workspace_generation_id = generation,
    });

    private sealed class FixtureHostLifetime : IHostApplicationLifetime, IDisposable
    {
        private readonly CancellationTokenSource _stopping = new();

        public CancellationToken ApplicationStarted => CancellationToken.None;
        public CancellationToken ApplicationStopping => _stopping.Token;
        public CancellationToken ApplicationStopped => CancellationToken.None;

        public void StopApplication() => _stopping.Cancel();
        public void Dispose() => _stopping.Dispose();
    }
}
