using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD20: ordinary initialization replay stays scoped to the current production role.
public sealed class S11BootstrapReadbackTests(ITestOutputHelper output)
{
    [Fact]
    public async Task CompletedBootstrapReadbackDoesNotScheduleDuplicateWork()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-bootstrap-");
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
        var account = await store.CreateUserAccountAsync("s11-bootstrap-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        const string projectId = "s11-bootstrap-readback";
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var created = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Initialization control", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(created.Succeeded);
        var project = await store.GetProjectSnapshotAsync(projectId);
        Assert.NotNull(project);

        var run = await store.CreateRunAsync(projectId, project.WorkspaceId, "chapter2-bootstrap");
        await store.CompleteRunAsync(run, "succeeded", 0, "", "", "{}");
        await store.SetProjectBootstrapStatusAsync(projectId, "succeeded", null);
        var before = await File.ReadAllBytesAsync(database);
        var effects = new BootstrapEffects();
        NodeProjectMetadata authority = store;
        var dedicated = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority);
        var ordinary = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority);
        var builder = new Chapter2BootstrapCommandBuilder(options);
        var indexer = new ProjectHealthArtifactIndexer();
        var primary = new Chapter2BootstrapService(authority, options, effects, builder, indexer, effects,
            heavyRunnerQueue: ordinary, projectCreationRunnerQueue: new ProjectCreationRunnerQueue(dedicated));
        var rejectedWithoutQueue = Assert.Throws<UnauthorizedAccessException>(
            () => new Chapter2BootstrapService(authority, options, effects, builder, indexer, effects));
        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        var entry = new Chapter2BootstrapService(entryStore, entryOptions, effects,
            new Chapter2BootstrapCommandBuilder(entryOptions), indexer, effects, heavyRunnerQueue: ordinary);

        var replay = await primary.RunAsync(owner.AccountId, projectId);
        var roleRefusal = await Assert.ThrowsAsync<UnauthorizedAccessException>(() => entry.RunAsync(owner.AccountId, projectId));
        var rows = await store.ListRunsForProjectAsync(projectId);
        output.WriteLine("S206_S11_BOOTSTRAP_READBACK:" + JsonSerializer.Serialize(new
        {
            replayStatus = replay.Status,
            replaySameRun = replay.RunId == run,
            entryDenial = roleRefusal.Message,
            omittedQueueDenial = rejectedWithoutQueue.Message,
            onlyOriginalSuccessfulRun = rows.Count == 1 && rows[0].RunId == run && rows[0].Status == "succeeded",
            noRunnerLock = await store.GetRunnerLockOwnerAsync(projectId) is null,
            dedicatedIdle = IsIdle(dedicated),
            ordinaryIdle = IsIdle(ordinary),
            databaseUnchanged = before.SequenceEqual(await File.ReadAllBytesAsync(database)),
            noWorkspaceCreated = !Directory.Exists(layout.RootPath),
            effectCalls = effects.Calls,
        }));

        bool IsIdle(HeavyRunnerQueueService queue)
        {
            var state = queue.GetReadback(owner.AccountId, includeAll: false);
            return !state.Running && state.QueuedCount == 0;
        }
    }

    private sealed class BootstrapEffects : IHostedProcessRunner, IProjectWorkspaceSeeder
    {
        public int Calls { get; private set; }

        public void EnsureSeeded(string projectRepoPath)
        {
            Calls++;
            throw new InvalidOperationException("Completed initialization must not seed files again.");
        }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
        {
            Calls++;
            throw new InvalidOperationException("Completed initialization must not start another process.");
        }
    }
}
