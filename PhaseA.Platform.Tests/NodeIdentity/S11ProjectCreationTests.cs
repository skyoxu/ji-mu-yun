using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Projects;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD20: observe the direct creation boundary with owned disposable state.
public sealed class S11ProjectCreationTests(ITestOutputHelper output)
{
    [Fact]
    public async Task LocalProjectCreationUsesTheRoleBeforeCallingWorkspaceConsumers()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-create-");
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
        var account = await store.CreateUserAccountAsync("s11-creation-owner", 2);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entry = new PhaseAMetadataStore(connection, entryOptions);
        var effects = new WorkspaceEffects();
        var rules = new ProjectRuleCatalog();
        var production = new ProjectCreationService(store, options, rules, effects, runnerProvisioner: effects);
        var entryCreation = new ProjectCreationService(entry, entryOptions, rules, effects, runnerProvisioner: effects);
        var request = new ProjectCreationRequest("S11 ordinary project", "S11 ordinary game", "manual",
            ProjectRuleCatalog.DefaultRuleId, null, null, null);

        var created = await production.CreateProjectAsync(owner.AccountId, request);
        Assert.True(created.Succeeded, created.FailureCode ?? "Could not create the owned control project.");
        var project = await store.GetProjectSnapshotAsync(created.ProjectId!);
        Assert.NotNull(project);
        var seeded = Assert.Single(effects.Seeded);
        var provisioned = Assert.Single(effects.Provisioned);
        var before = await File.ReadAllBytesAsync(database);
        var folders = Directory.GetDirectories(workspace, "*", SearchOption.AllDirectories).Order().ToArray();

        var refusal = await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => entryCreation.CreateProjectAsync(owner.AccountId, request));

        output.WriteLine("S206_S11_PROJECT_CREATION:" + JsonSerializer.Serialize(new
        {
            ownedProject = project.AccountId == owner.AccountId && project.WorkspaceId == created.WorkspaceId,
            expectedWorkspace = seeded == project.RepoPath && provisioned == (owner.AccountId, project.ProjectId, project.RepoPath),
            entryFailure = refusal.Message,
            entrySeederCalls = effects.Seeded.Count - 1,
            entryProvisionerCalls = effects.Provisioned.Count - 1,
            databaseUnchanged = before.SequenceEqual(await File.ReadAllBytesAsync(database)),
            workspaceUnchanged = folders.SequenceEqual(Directory.GetDirectories(workspace, "*", SearchOption.AllDirectories).Order()),
            runCount = (await store.ListRunsForProjectAsync(project.ProjectId)).Count,
        }));
    }

    private sealed class WorkspaceEffects : IProjectWorkspaceSeeder, IProjectRunnerProvisioner
    {
        public List<string> Seeded { get; } = [];
        public List<(string AccountId, string ProjectId, string RepoPath)> Provisioned { get; } = [];

        public void EnsureSeeded(string projectRepoPath) => Seeded.Add(projectRepoPath);

        public void Provision(string accountId, string projectId, WorkspaceLayout layout) =>
            Provisioned.Add((accountId, projectId, layout.RepoPath));
    }
}
