using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD25: ordinary diagnostics in a disposable store retain scope and history.
public sealed class S44DiagnosticScopeTests(ITestOutputHelper output)
{
    [Fact]
    public async Task DiagnosticHistoryFollowsCurrentStoreAndNeverOwnsProjects()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-diagnostic-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "true",
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("diagnostic-reader", 1);
        var context = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(context);
        const string projectId = "d1";
        var layout = WorkspaceLayoutBuilder.Build(workspaces, context.AccountId, projectId);
        var project = await store.CreateProjectAsync(new(projectId, context.AccountId, "Diagnostics", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(project.Succeeded, "Owned fixture project could not be initialized.");

        const string initialLabel = "Review recorded.";
        const string currentLabel = "Current follow-up.";
        const string archivedLabel = "Archived follow-up.";
        PhaseAMetadataStore.TryRecordBoundaryDiagnostic(
            connection, context.AccountId, projectId, "fixture-maintenance", "fixture-initial", initialLabel);
        var initial = Assert.Single(await store.ListProjectDiagnosticSpoolForAccountAsync(context.AccountId, projectId));
        Assert.Equal(initialLabel, initial.UserSafeSummary);

        var archivePath = Path.Combine(root, "superseded.sqlite3");
        var archiveConnection = new SqliteConnectionStringBuilder { DataSource = archivePath, Pooling = false }.ToString();
        await using (var from = new SqliteConnection(connection))
        await using (var to = new SqliteConnection(archiveConnection))
        {
            await from.OpenAsync();
            await to.OpenAsync();
            from.BackupDatabase(to);
        }

        PhaseAMetadataStore.TryRecordBoundaryDiagnostic(
            archiveConnection, context.AccountId, projectId, "fixture-maintenance", "fixture-archived", archivedLabel);
        PhaseAMetadataStore.TryRecordBoundaryDiagnostic(
            connection, context.AccountId, projectId, "fixture-maintenance", "fixture-current", currentLabel);
        var archivedStore = new PhaseAMetadataStore(archiveConnection, options with { MetadataDatabasePath = archivePath });
        var archivedRows = await archivedStore.ListProjectDiagnosticSpoolForAccountAsync(context.AccountId, projectId);
        var currentRows = await store.ListProjectDiagnosticSpoolForAccountAsync(context.AccountId, projectId);
        var sameCurrentAccountAndProject = currentRows.All(row =>
            row.AccountId == context.AccountId && row.ProjectId == projectId);
        var redactionVerified = currentRows.Count == 2 && currentRows.All(row => row.RedactionStatus == "redacted");
        var previousFailurePreserved =
            currentRows.SingleOrDefault(row => row.DiagnosticId == initial.DiagnosticId) == initial;
        var ownedBeforeArchival = await store.ProjectBelongsToAccountAsync(context.AccountId, projectId);
        await store.SoftDeleteProjectAsync(projectId);
        var retained = await store.ListProjectDiagnosticSpoolForAccountAsync(context.AccountId, projectId, triageStatus: "");
        var historicalRow = retained.SingleOrDefault(row => row.DiagnosticId == initial.DiagnosticId);
        var historyLinkedAfterArchival = historicalRow is not null &&
            historicalRow.UserSafeSummary == initial.UserSafeSummary &&
            historicalRow.CreatedUtc == initial.CreatedUtc &&
            !string.IsNullOrEmpty(historicalRow.ProjectTombstoneId);
        var ownedAfterArchival = await store.ProjectBelongsToAccountAsync(context.AccountId, projectId);

        output.WriteLine("S206_S44_DIAGNOSTIC_SCOPE:" + JsonSerializer.Serialize(new
        {
            currentReadsCurrentSource = currentRows.Select(row => row.UserSafeSummary).ToHashSet()
                .SetEquals([initialLabel, currentLabel]),
            archivedControlHasOwnSource = archivedRows.Select(row => row.UserSafeSummary).ToHashSet()
                .SetEquals([initialLabel, archivedLabel]),
            sameCurrentAccountAndProject,
            redactionVerified,
            previousFailurePreserved,
            ownedBeforeArchival,
            historyLinkedAfterArchival,
            ownedAfterArchival,
        }));
    }
}
