using Microsoft.Data.Sqlite;
using System.Text.Json;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD19/20: the package catalog and its preview status share the scoped lookup.
public sealed class S94PackageListingTests(ITestOutputHelper output)
{
    [Fact]
    public async Task CatalogListsOnlyForCurrentLocalProductionOwner()
    {
        const string projectId = "s94-ordinary-catalog";
        const string fileName = "fixture-v0.1.20261213.001.zip";
        const string artifactType = "project-package-zip";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s94-catalog-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = "s94-local",
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("s94-ordinary-owner", 1);
        var otherAccount = await store.CreateUserAccountAsync("s94-other-ordinary-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        var other = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(otherAccount.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        Assert.True((await store.CreateProjectAsync(new(projectId, owner.AccountId, "Catalog fixture", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
        var project = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
        var exports = Directory.CreateDirectory(Path.Combine(project.RepoPath, "exports")).FullName;
        var packagePath = Path.Combine(exports, fileName);
        await File.WriteAllTextAsync(packagePath, "Disposable package catalog fixture.");
        var packageRun = await store.CreateRunAsync(projectId, project.WorkspaceId, "project-package");
        await store.AddArtifactAsync(new ArtifactCreationCommand(packageRun, projectId, artifactType,
            $"exports/{fileName}", "Owned package"));
        await store.MarkRunStartedAsync(packageRun);
        await store.CompleteRunAsync(packageRun, "succeeded", 0, "", "", "{}");
        var previewRun = await store.CreateRunAsync(projectId, project.WorkspaceId, "project-web-preview");
        await store.UpdateRunProgressAsync(previewRun, "project-web-preview", fileName, "Queued owned fixture preview.");

        ProjectPackageService Catalog(PhaseAMetadataStore currentStore, PhaseAPlatformOptions currentOptions)
        {
            var queue = new HeavyRunnerQueueService(null, 1, currentStore);
            var runner = new HostedProcessRunner(authority: currentStore);
            var previews = new ProjectWebPreviewService(currentStore, currentOptions, queue, processRunner: runner);
            return new ProjectPackageService(currentStore, currentOptions, queue, processRunner: runner, webPreviews: previews);
        }

        var authorized = Catalog(store, options);
        var result = Assert.IsType<ProjectPackageListResult>(await authorized.ListPackagesAsync(owner.AccountId, projectId));
        var package = Assert.Single(result.Packages);
        Assert.Equal(projectId, result.ProjectId);
        Assert.Equal(fileName, package.FileName);
        Assert.Equal(new FileInfo(packagePath).Length, package.SizeBytes);
        Assert.Equal("queued", package.WebPreview.Status);
        Assert.Equal(previewRun, package.WebPreview.RunId);

        UnauthorizedAccessException wrongOwner;
        using (S206TestSupport.EnterCurrentContext(other))
            wrongOwner = await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
                authorized.ListPackagesAsync(other.AccountId, projectId));

        var otherNode = options with { NodeId = "s94-other-node" };
        var wrongNode = await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            Catalog(new PhaseAMetadataStore(connection, otherNode), otherNode).ListPackagesAsync(owner.AccountId, projectId));

        var entry = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var denied = Assert.Throws<UnauthorizedAccessException>(() => Catalog(new PhaseAMetadataStore(connection, entry), entry));
        Assert.Equal("production_role_disabled", denied.Message);

        var retained = Assert.IsType<ProjectPackageListResult>(await authorized.ListPackagesAsync(owner.AccountId, projectId));
        Assert.Equal(package, Assert.Single(retained.Packages));
        Assert.Equal("Disposable package catalog fixture.", await File.ReadAllTextAsync(packagePath));
        output.WriteLine("S206_S94_CATALOG:" + JsonSerializer.Serialize(new
        {
            package.FileName,
            package.SizeBytes,
            PreviewStatus = package.WebPreview.Status,
            OwnerDenial = wrongOwner.Message,
            NodeDenial = wrongNode.Message,
            RoleDenial = denied.Message,
        }));
    }
}
