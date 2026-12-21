using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S11TicketRoleTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OwnedTicketReadbackRequiresTheCurrentProductionRole()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-tickets-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_TICKET_SIGNING_SECRET"] = Guid.NewGuid().ToString("N"),
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("ticket-readback-owner", 1);
        var currentOwner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        const string projectId = "s11-ticket-readback";
        const string asset = "preview.txt";
        const string package = "fixture.zip";
        var layout = WorkspaceLayoutBuilder.Build(workspace, currentOwner.AccountId, projectId);
        using (S206TestSupport.EnterCurrentContext(currentOwner))
        {
            var project = await store.CreateProjectAsync(new(projectId, currentOwner.AccountId, "Ticket readback", "Fixture",
                "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(project.Succeeded, "Ticket test project was not initialized.");
        }

        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        NodeProjectMetadata production = store;
        NodeProjectMetadata entry = entryStore;
        var productionAssets = new ProjectAssetPreviewTicketService((NodeTicketSigner)options, production);
        var productionPackages = new ProjectPackageDownloadTicketService((NodeTicketSigner)options, production);
        var entryAssets = new ProjectAssetPreviewTicketService((NodeTicketSigner)entryOptions, entry);
        var entryPackages = new ProjectPackageDownloadTicketService((NodeTicketSigner)entryOptions, entry);
        var databaseBefore = await File.ReadAllBytesAsync(database);

        string assetTicket;
        string packageTicket;
        bool entryAssetIssueDenied;
        bool entryPackageIssueDenied;
        using (S206TestSupport.EnterCurrentContext(currentOwner))
        {
            assetTicket = productionAssets.CreateTicket(currentOwner.AccountId, projectId, asset);
            packageTicket = productionPackages.CreateTicket(currentOwner.AccountId, projectId, package);
            entryAssetIssueDenied = IsDenied(() => entryAssets.CreateTicket(currentOwner.AccountId, projectId, asset));
            entryPackageIssueDenied = IsDenied(() => entryPackages.CreateTicket(currentOwner.AccountId, projectId, package));
        }

        var ownedAssetScope = CheckOwnedRead(() => productionAssets.BeginRead(assetTicket, currentOwner.AccountId, projectId, asset));
        var ownedPackageScope = CheckOwnedRead(() => productionPackages.BeginRead(packageTicket, currentOwner.AccountId, projectId, package));
        var entryAssetReadDenied = IsDenied(() => CheckOwnedRead(() => entryAssets.BeginRead(assetTicket, currentOwner.AccountId, projectId, asset)));
        var entryPackageReadDenied = IsDenied(() => CheckOwnedRead(() => entryPackages.BeginRead(packageTicket, currentOwner.AccountId, projectId, package)));

        output.WriteLine("S206_S11_TICKET_ROLE:" + JsonSerializer.Serialize(new
        {
            ownedAssetScope,
            ownedPackageScope,
            entryAssetIssueDenied,
            entryPackageIssueDenied,
            entryAssetReadDenied,
            entryPackageReadDenied,
            readScopeReleased = RequestContext.Current is null,
            databaseUnchanged = databaseBefore.SequenceEqual(await File.ReadAllBytesAsync(database)),
        }));

        bool CheckOwnedRead(Func<IDisposable> beginRead)
        {
            using var scope = beginRead();
            return RequestContext.Current is { } context && context.AccountId == currentOwner.AccountId &&
                context.TicketProjectId == projectId && !context.IsAdmin;
        }
    }

    private static bool IsDenied(Action operation)
    {
        try { operation(); }
        catch (UnauthorizedAccessException) { return true; }
        return false;
    }
}
