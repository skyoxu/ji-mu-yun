using System.IO.Compression;
using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD19/20: current ownership and production role govern both ticket families.
public sealed class S85OwnedTicketTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryTicketFamiliesRequireCurrentProjectAtIssueAndRead()
    {
        const string projectId = "s85-owned-export";
        const string assetName = "catalog.svg";
        const string resource = "res://catalog.svg";
        const string packageFile = "catalog.zip";
        const string assetText = "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"1\" height=\"1\" />";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s85-tickets-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = "s85-test",
            ["PHASEA_TICKET_SIGNING_SECRET"] = Guid.NewGuid().ToString("N"),
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("s85-owner", 1);
        var otherAccount = await store.CreateUserAccountAsync("s85-separate-test-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        var other = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(otherAccount.Token));

        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        ProjectSnapshot project;
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            Assert.True((await store.CreateProjectAsync(new(projectId, owner.AccountId, "Ticket fixture", "Fixture",
                "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
            project = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
        }

        var exports = Directory.CreateDirectory(Path.Combine(ProjectPackageService.GetPackageRepositoryRoot(project), "exports")).FullName;
        var packagePath = Path.Combine(exports, packageFile);
        using (var zip = ZipFile.Open(packagePath, ZipArchiveMode.Create))
        await using (var entry = zip.CreateEntry("fixture.txt").Open())
            await entry.WriteAsync(Encoding.UTF8.GetBytes("Disposable package."));
        var packageBytes = await File.ReadAllBytesAsync(packagePath);
        await File.WriteAllTextAsync(Path.Combine(project.RepoPath, assetName), assetText);
        var queue = new HeavyRunnerQueueService(null, 1, store);
        var offline = new NoExternalCalls();
        var assets = new ProjectAssetInventoryService(store, options, offline, offline, heavyRunnerQueue: queue);
        var packages = new ProjectPackageService(store, options, queue,
            processRunner: new HostedProcessRunner(authority: store));
        var assetTickets = new ProjectAssetPreviewTicketService((NodeTicketSigner)options, store);
        var packageTickets = new ProjectPackageDownloadTicketService((NodeTicketSigner)options, store);
        string assetTicket, packageTicket;
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            Assert.True(await store.ProjectBelongsToAccountAsync(owner.AccountId, projectId));
            assetTicket = assetTickets.CreateTicket(owner.AccountId, projectId, resource);
            packageTicket = packageTickets.CreateTicket(owner.AccountId, projectId, packageFile);
        }
        using (S206TestSupport.EnterCurrentContext(other))
        {
            Assert.False(await store.ProjectBelongsToAccountAsync(other.AccountId, projectId));
            Assert.Throws<UnauthorizedAccessException>(() => assetTickets.CreateTicket(other.AccountId, projectId, resource));
            Assert.Throws<UnauthorizedAccessException>(() => packageTickets.CreateTicket(other.AccountId, projectId, packageFile));
        }

        Assert.Equal(owner.AccountId, await store.GetProjectAccountForAuthorizationAsync(projectId, CancellationToken.None));
        var positiveReads = 0;
        using (assetTickets.BeginRead(assetTicket, owner.AccountId, projectId, resource))
        {
            var item = Assert.IsType<ProjectAssetPreviewReadResult>(await assets.ReadPreviewAsync(owner.AccountId, projectId, resource));
            Assert.Equal(assetText, Encoding.UTF8.GetString(item.Content));
            positiveReads++;
        }
        using (packageTickets.BeginRead(packageTicket, owner.AccountId, projectId, packageFile))
        {
            var item = Assert.IsType<ProjectPackageReadResult>(await packages.ReadPackageAsync(owner.AccountId, projectId, packageFile));
            Assert.Equal(packageBytes, item.Content);
            positiveReads++;
        }

        var rejected = 0;
        foreach (var variant in new[] {
            options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } },
            options with { NodeId = "s85-other-test-node" },
        })
        {
            var restricted = new PhaseAMetadataStore(connection, variant);
            var restrictedAssets = new ProjectAssetPreviewTicketService((NodeTicketSigner)variant, restricted);
            var restrictedPackages = new ProjectPackageDownloadTicketService((NodeTicketSigner)variant, restricted);
            using (S206TestSupport.EnterCurrentContext(owner))
            {
                Assert.Throws<UnauthorizedAccessException>(() => restrictedAssets.CreateTicket(owner.AccountId, projectId, resource));
                Assert.Throws<UnauthorizedAccessException>(() => restrictedPackages.CreateTicket(owner.AccountId, projectId, packageFile));
            }
            Assert.False(restrictedAssets.IsValid(assetTicket, owner.AccountId, projectId, resource));
            Assert.False(restrictedPackages.IsValid(packageTicket, owner.AccountId, projectId, packageFile));
            Assert.Throws<UnauthorizedAccessException>(() => restrictedAssets.BeginRead(assetTicket, owner.AccountId, projectId, resource));
            Assert.Throws<UnauthorizedAccessException>(() => restrictedPackages.BeginRead(packageTicket, owner.AccountId, projectId, packageFile));
            rejected++;
        }

        Assert.Null(RequestContext.Current);
        output.WriteLine("S206_S85_TICKETS:" + JsonSerializer.Serialize(new
        {
            PositiveReads = positiveReads,
            DeniedRoleOrNodeContexts = rejected,
        }));
    }

    private sealed class NoExternalCalls : ICodexChatClient, IProjectWorkspaceSeeder
    {
        public Task<CodexChatClientResult> CompleteAsync(string projectRoot, string model, string prompt,
            CodexChatClientOptions? options = null, string? billingApiKeyName = null,
            CancellationToken cancellationToken = default) =>
            throw new InvalidOperationException("A catalog read cannot invoke an external model.");

        public void EnsureSeeded(string projectRepoPath) =>
            throw new InvalidOperationException("A catalog read cannot create or seed a workspace.");
    }
}

