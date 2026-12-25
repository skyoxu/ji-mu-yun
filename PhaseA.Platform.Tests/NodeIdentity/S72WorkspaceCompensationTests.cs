using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Projects;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD19/20: a local provisioning verifier can decline newly allocated test resources.
public sealed class S72WorkspaceCompensationTests(ITestOutputHelper output)
{
    [Fact]
    public async Task CreationCompensatesDisposableWorkspaceAfterProvisioningDenial()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s72-compensation-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var options = S206TestSupport.OwnedNodeOptions(new() { ["HOSTED_WORKSPACE_ROOT"] = workspace });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "local.sqlite3"), Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("s72-disposable-owner", 2);
        var actor = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(actor);

        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entry = new PhaseAMetadataStore(connection, entryOptions);
        var limiter = new ProjectCreationConcurrencyLimiter(1);
        var accepted = new OwnedFixtureProvisioner(workspace, store);
        var denied = new OwnedFixtureProvisioner(workspace, entry);
        ProjectCreationService Service(OwnedFixtureProvisioner fixture) => new(store, options, new ProjectRuleCatalog(),
            fixture, creationConcurrencyLimiter: limiter, runnerProvisioner: fixture);
        var request = new ProjectCreationRequest("Owned fixture", "Ordinary fixture", "manual",
            ProjectRuleCatalog.DefaultRuleId, null, null, null);

        var control = await Service(accepted).CreateProjectAsync(account.AccountId, request);
        Assert.True(control.Succeeded, control.FailureCode);
        var retained = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(control.ProjectId!));
        Assert.True(File.Exists(Path.Combine(retained.RepoPath, OwnedFixtureProvisioner.Marker)));
        var before = Directory.GetDirectories(workspace, "*", SearchOption.AllDirectories).Order().ToArray();

        var result = await Service(denied).CreateProjectAsync(account.AccountId, request);
        Assert.False(result.Succeeded);
        Assert.Equal("project_creation_failed", result.FailureCode);
        Assert.NotNull(denied.ProjectId);
        Assert.Equal("production_role_disabled", denied.Denial);
        Assert.Null(await store.GetProjectSnapshotAsync(denied.ProjectId));
        var failure = Assert.IsType<ProjectCreationFailureSnapshot>(await store.GetLatestProjectCreationFailureAsync(account.AccountId));
        Assert.Equal(denied.ProjectId, failure.ProjectId);
        Assert.Equal(before, Directory.GetDirectories(workspace, "*", SearchOption.AllDirectories).Order().ToArray());
        var after = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(retained.ProjectId));
        Assert.Equal((retained.AccountId, retained.WorkspaceId, retained.RepoPath), (after.AccountId, after.WorkspaceId, after.RepoPath));
        Assert.True(File.Exists(Path.Combine(retained.RepoPath, OwnedFixtureProvisioner.Marker)));
        var available = await limiter.TryAcquireAsync(account.AccountId);
        await using var lease = Assert.IsType<ProjectCreationConcurrencyLease>(available.Lease);
        Assert.Equal(1, accepted.Allowed);
        Assert.Equal(0, denied.Allowed);
        Assert.Equal(1, denied.Seeds);

        output.WriteLine("S206_S72_DISPOSABLE_COMPENSATION:" + JsonSerializer.Serialize(new
        {
            ControlApproved = accepted.Allowed,
            DeniedNativeAdapterCalls = denied.Allowed,
            SeedCalls = denied.Seeds,
            Denial = denied.Denial,
            FailureRecorded = failure.ProjectId == denied.ProjectId,
            PreviousProjectRetained = retained.ProjectId != denied.ProjectId,
        }));
    }

    private sealed class OwnedFixtureProvisioner(string workspace, NodeProjectMetadata policy) :
        IProjectWorkspaceSeeder, IProjectRunnerProvisioner
    {
        internal const string Marker = "fixture-seed.txt";
        public int Seeds { get; private set; }
        public int Allowed { get; private set; }
        public string? ProjectId { get; private set; }
        public string? Denial { get; private set; }

        public void EnsureSeeded(string projectRepoPath)
        {
            Assert.True(WorkspacePathPolicy.IsUnderRoot(workspace, projectRepoPath));
            File.WriteAllText(Path.Combine(projectRepoPath, Marker), "Owned disposable seed.");
            Seeds++;
        }

        public void Provision(string accountId, string projectId, WorkspaceLayout layout)
        {
            Assert.True(WorkspacePathPolicy.IsUnderRoot(workspace, layout.RootPath));
            Assert.True(File.Exists(Path.Combine(layout.RepoPath, Marker)));
            ProjectId = projectId;
            try { policy.DemandCurrent(accountId, projectId, write: true); }
            catch (UnauthorizedAccessException error) { Denial = error.Message; throw; }
            Allowed++;
        }
    }
}
