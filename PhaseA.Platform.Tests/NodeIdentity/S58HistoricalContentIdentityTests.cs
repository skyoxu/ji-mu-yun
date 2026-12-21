using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD16 and AD21: one protected project owns the existing identities and content hashes.
public sealed class S58HistoricalContentIdentityTests(ITestOutputHelper output)
{
    [Fact]
    public async Task ReadbackPreservesExistingOwnedArtifactAndSnapshotIdentities()
    {
        const string node = "s58-local";
        const string projectId = "s58-owned";
        const string snapshotId = "s58-ordinary-cover";
        const string document = "Ordinary content from the disposable S58 repository.";
        const string package = "S58-v0.1.20261213.001.zip";
        var dir = S206TestSupport.CreateOwnedFixtureRoot("s58-existing-identities-");
        var workspace = Directory.CreateDirectory(Path.Combine(dir, "workspaces")).FullName;
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = node,
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(dir, "local.sqlite3"), Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        NodeProjectMetadata authority = store;
        var account = await store.CreateUserAccountAsync("s58-local-owner", 1);
        var actor = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(actor);
        var layout = WorkspaceLayoutBuilder.Build(workspace, account.AccountId, projectId);
        var created = await store.CreateProjectAsync(new(projectId, account.AccountId, "Owned archive", "Fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(created.Succeeded);
        var project = Assert.IsType<ProjectSnapshot>(await authority.GetProjectSnapshotAsync(projectId));
        const string sourceFile = "ordinary.txt";
        Directory.CreateDirectory(project.RepoPath);
        var sourcePath = Path.Combine(project.RepoPath, sourceFile);
        await File.WriteAllTextAsync(sourcePath, document);
        var exports = Directory.CreateDirectory(Path.Combine(ProjectPackageService.GetPackageRepositoryRoot(project), "exports"));
        var packagePath = Path.Combine(exports.FullName, package);
        using (var zip = ZipFile.Open(packagePath, ZipArchiveMode.Create))
        await using (var entry = zip.CreateEntry(sourceFile).Open())
            await entry.WriteAsync(Encoding.UTF8.GetBytes(document));
        var initialPackage = await File.ReadAllBytesAsync(packagePath);
        var initialDocument = await File.ReadAllBytesAsync(sourcePath);
        var initialPackageHash = Hash(initialPackage);
        var initialSourceHash = Hash(initialDocument);

        var storage = store.CreateWorkspaceStorageService();
        var snapshot = storage.CreateSnapshot(actor, project.RepoPath, snapshotId, project.WorkspaceId,
            projectId, "s58 fixture", new HashSet<string>());
        var manifestBytes = await File.ReadAllBytesAsync(snapshot.ManifestPath);
        var generation = WorkspaceGenerationPaths.SourceGenerationId(project);
        var runId = await store.CreateRunAsync(projectId, project.WorkspaceId, "project-package");
        await store.MarkRunStartedAsync(runId);
        var runEvidence = JsonSerializer.Serialize(new { package_sha256 = initialPackageHash });
        await store.CompleteRunAsync(runId, "succeeded", 0, "", "", runEvidence);
        await store.AddArtifactAsync(new ArtifactCreationCommand(runId, projectId, "project-package-zip", $"exports/{package}", "Owned archive"));
        var retainedArtifact = Assert.Single(await authority.ListArtifactsForRunAsync(runId));

        var queue = new HeavyRunnerQueueService(null, 1, authority);
        var readback = new ArtifactReadbackService(authority, options, queue, queue, queue, queue);
        var noProcess = new LocalReadOnlyProcess();
        var packages = new ProjectPackageService(authority, options, queue, processRunner: noProcess);
        var packageList = Assert.IsType<ProjectPackageListResult>(await packages.ListPackagesAsync(account.AccountId, projectId));
        var listed = Assert.Single(packageList.Packages);
        var file = Assert.IsType<ProjectPackageReadResult>(await packages.ReadPackageAsync(account.AccountId, projectId, package));
        var run = Assert.IsType<RunSnapshot>(await readback.GetRunForAccountAsync(account.AccountId, runId));
        var artifact = Assert.IsType<ArtifactSnapshot>(await authority.GetArtifactAsync(retainedArtifact.ArtifactId));
        var readSnapshot = Assert.Single(storage.ListSnapshots(account.AccountId, projectId));
        var manifest = readSnapshot.Manifest;
        var projectAfter = Assert.IsType<ProjectSnapshot>(await authority.GetProjectSnapshotAsync(projectId));
        Assert.Equal((projectId, project.WorkspaceId), (run.ProjectId, run.WorkspaceId));
        Assert.Equal((projectId, project.WorkspaceId), (manifest.ProjectId, manifest.WorkspaceId));
        Assert.Equal((projectId, runId, $"exports/{package}"), (artifact.ProjectId, artifact.RunId, artifact.RelativePath));
        Assert.Equal((snapshotId, package, runId), (manifest.SnapshotId, listed.FileName, run.RunId));
        Assert.Equal("succeeded", run.Status);
        Assert.Equal(runEvidence, run.EvidenceJson);
        Assert.Equal(initialPackageHash, listed.PackageSha256);
        Assert.Equal(initialPackageHash, Hash(file.Content));
        Assert.Equal(initialPackageHash, Hash(await File.ReadAllBytesAsync(packagePath)));
        Assert.Equal(initialSourceHash, Hash(manifest.ReadProtectedContent()[sourceFile]));
        Assert.Equal(initialSourceHash, Hash(await File.ReadAllBytesAsync(sourcePath)));
        Assert.Equal(snapshot.Manifest.SnapshotId, manifest.SnapshotId);
        Assert.Equal("snapshot-manifest/v1", manifest.SchemaVersion);
        Assert.Equal(account.AccountId, manifest.AccountId);
        Assert.Equal(snapshot.ManifestPath, readSnapshot.ManifestPath);
        Assert.Equal(manifestBytes, await File.ReadAllBytesAsync(readSnapshot.ManifestPath));
        Assert.Equal(generation, WorkspaceGenerationPaths.SourceGenerationId(projectAfter));
        Assert.Equal(project, projectAfter);
        using var storedManifest = JsonDocument.Parse(manifestBytes);
        Assert.DoesNotContain(storedManifest.RootElement.EnumerateObject(),
            property => property.Name.Replace("_", "").Equals("nodeid", StringComparison.OrdinalIgnoreCase));
        Assert.Equal(0, noProcess.Calls);

        await using var db = new SqliteConnection(new SqliteConnectionStringBuilder(connection) { Mode = SqliteOpenMode.ReadOnly }.ToString());
        await db.OpenAsync();
        await using var owner = db.CreateCommand();
        owner.CommandText = """
            SELECT p.node_id, p.account_id, w.id
            FROM projects p JOIN workspaces w ON w.project_id = p.id WHERE p.id = $project;
            """;
        owner.Parameters.AddWithValue("$project", run.ProjectId);
        await using var rows = await owner.ExecuteReaderAsync();
        Assert.True(await rows.ReadAsync());
        Assert.Equal((node, account.AccountId, project.WorkspaceId), (rows.GetString(0), rows.GetString(1), rows.GetString(2)));
        Assert.False(await rows.ReadAsync());
        output.WriteLine("S206_S58_OWNED_CONTENT_STABILITY:" + JsonSerializer.Serialize(new
        {
            IdentifiedPackage = listed.FileName, Snapshot = manifest.SnapshotId, Status = run.Status,
            PackageHash = initialPackageHash, SourceHash = initialSourceHash,
            ManifestHash = Hash(manifestBytes), ManifestSchema = manifest.SchemaVersion,
            Generation = generation,
            ExactOwnedRelation = true, Effects = noProcess.Calls,
        }));
    }

    private static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    private sealed class LocalReadOnlyProcess : IHostedProcessRunner
    {
        public int Calls { get; private set; }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
        {
            Calls++;
            throw new InvalidOperationException("Historical readback must not launch a process.");
        }
    }
}
