using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class NodeSchedulingOwnerTests(ITestOutputHelper output)
{
    private const string ProjectId = "owned-restart-artifact";

    [Fact]
    public async Task RecoveryPrimaryRecordObservations()
    {
        var fixture = await SeedAsync();
        var store = new PhaseAMetadataStore(fixture.ConnectionString, fixture.Options);
        using var context = RequestContext.UseCurrent(await store.ResolveStartupMaintenanceContextAsync());
        var before = await store.GetRunSnapshotAsync(fixture.RunId);
        var artifacts = await store.ListArtifactsForRunAsync(fixture.RunId);
        var prior = await ReadLeaseAsync(fixture);
        var generation = await store.GetProjectSnapshotAsync(ProjectId);
        Assert.NotNull(before);
        Assert.NotNull(generation);
        Assert.Single(artifacts);
        Assert.True(prior > 0);
        Assert.True(await store.IsCurrentWorkspaceGenerationAsync(generation, fixture.RunId));
        var artifactHash = Digest(fixture.ArtifactPath);

        var eligible = await ReadEligibilityAsync(store, fixture.RunId);
        int heldCount;
        bool retainedLock;
        using (RunCancellationService.TrackProcessCleanup(fixture.RunId))
        {
            heldCount = await store.ReconcileInterruptedRunsAsync("The service restarted before the run finished.");
            retainedLock = await store.GetRunnerLockOwnerAsync(ProjectId) == fixture.RunId;
            Assert.Equal(before, await store.GetRunSnapshotAsync(fixture.RunId));
        }

        var recovered = await store.ReconcileInterruptedRunsAsync("The service restarted before the run finished.");
        var after = await store.GetRunSnapshotAsync(fixture.RunId);
        Assert.NotNull(after);
        var afterGeneration = await store.GetProjectSnapshotAsync(ProjectId);
        Assert.NotNull(afterGeneration);
        var failures = new Dictionary<string, string?>();
        foreach (var missing in new[] { "production-role", "current-home", "current-generation", "current-lease", "current-fence" })
        {
            var incomplete = await SeedAsync(missing);
            var configuration = missing switch
            {
                "production-role" => incomplete.Options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } },
                "current-home" => incomplete.Options with { NodeId = "other-test-node" },
                _ => incomplete.Options,
            };
            var distinctStore = new PhaseAMetadataStore(incomplete.ConnectionString, configuration);
            using var distinctContext = RequestContext.UseCurrent(await distinctStore.ResolveStartupMaintenanceContextAsync());
            failures.Add(missing, await ReadEligibilityAsync(distinctStore, incomplete.RunId));
        }

        output.WriteLine("S206_S2_RECOVERY:" + JsonSerializer.Serialize(new
        {
            eligible,
            failures,
            before = before.Status,
            after = after.Status,
            heldCount,
            retainedLock,
            recovered,
            noCompletion = after.StartedUtc is null && after.FinishedUtc is not null
                && after.ExitCode == 500 && after.EvidenceJson?.Contains("interrupted_by_service_restart", StringComparison.Ordinal) == true,
            artifactUnchanged = artifactHash == Digest(fixture.ArtifactPath)
                && artifacts.SequenceEqual(await store.ListArtifactsForRunAsync(fixture.RunId)),
            generationUnchanged = WorkspaceGenerationPaths.SourceGenerationId(generation)
                == WorkspaceGenerationPaths.SourceGenerationId(afterGeneration),
            leaseRetained = prior == await ReadLeaseAsync(fixture),
            lockReleased = await store.GetRunnerLockOwnerAsync(ProjectId) is null,
        }));
    }

    private static async Task<string?> ReadEligibilityAsync(PhaseAMetadataStore store, string runId)
    {
        // Observe the additive diagnostic when available while still exercising the
        // existing recovery entry on the original candidate.
        var read = typeof(PhaseAMetadataStore).GetMethod("ReadInterruptedRunRecoveryEligibilityAsync",
            BindingFlags.Instance | BindingFlags.NonPublic, [typeof(string), typeof(CancellationToken)]);
        return read?.Invoke(store, [runId, CancellationToken.None]) is Task<string> result
            ? await result
            : null;
    }

    private static async Task<Fixture> SeedAsync(string? missing = null)
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s2-recovery-");
        var workspaceRoot = Path.Combine(root, "workspaces");
        Directory.CreateDirectory(workspaceRoot);
        var database = Path.Combine(root, "metadata.sqlite3");
        var connectionString = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_NODE_ID"] = "s2-restart-local",
        });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
        var store = new PhaseAMetadataStore(connectionString, options);
        var account = await store.EnsureSingleAdminAsync();
        var layout = WorkspaceLayoutBuilder.Build(workspaceRoot, account, ProjectId);
        var created = await store.CreateProjectAsync(new(ProjectId, account, "Owned restart artifact", "Owned restart artifact",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(created.Succeeded);
        var project = await store.GetProjectSnapshotAsync(ProjectId);
        Assert.NotNull(project);
        var run = await store.CreateRunAsync(ProjectId, project.WorkspaceId, "project-web-preview");
        Assert.True(await store.TryAcquireRunnerLockAsync(ProjectId, run));
        var artifact = Path.Combine(root, "prior-preview.txt");
        await File.WriteAllTextAsync(artifact, "A prior preview artifact has no completion verdict.");
        await store.AddArtifactAsync(new(run, ProjectId, "preview-diagnostic", "prior-preview.txt", "Existing owned artifact"));
        await SetDisposableFixtureStateAsync(connectionString, run, missing);
        return new Fixture(connectionString, options, run, artifact);
    }

    private static async Task SetDisposableFixtureStateAsync(string connectionString, string runId, string? missing)
    {
        var statement = missing switch
        {
            "current-generation" => "UPDATE runs SET workspace_id=NULL WHERE id=$run",
            "current-lease" => "DELETE FROM runner_leases WHERE lease_id=$run",
            "current-fence" => "UPDATE runner_leases SET fence=0 WHERE lease_id=$run",
            _ => null,
        };
        if (statement is null)
            return;

        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = statement;
        command.Parameters.AddWithValue("$project", ProjectId);
        command.Parameters.AddWithValue("$run", runId);
        Assert.Equal(1, await command.ExecuteNonQueryAsync());
    }

    private static async Task<long> ReadLeaseAsync(Fixture fixture)
    {
        await using var connection = new SqliteConnection(fixture.ConnectionString);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = "SELECT fence FROM runner_leases WHERE lease_id=$run AND project_id=$project";
        command.Parameters.AddWithValue("$run", fixture.RunId);
        command.Parameters.AddWithValue("$project", ProjectId);
        return Assert.IsType<long>(await command.ExecuteScalarAsync());
    }

    private static string Digest(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));

    private sealed record Fixture(string ConnectionString, PhaseAPlatformOptions Options, string RunId, string ArtifactPath);
}
