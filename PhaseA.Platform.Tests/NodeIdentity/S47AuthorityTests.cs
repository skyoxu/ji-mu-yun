using Microsoft.AspNetCore.Routing;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Logging;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Projects;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using System.Diagnostics;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.Sockets;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text;
using Xunit.Abstractions;
using Xunit;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD19/20: measure ordinary local reads and a configuration-mismatch refusal.
public sealed class S47OwnedReadback(ITestOutputHelper output)
{
    [Fact]
    public async Task FourOrdinaryReadConsumersShareTheCurrentPhysicalNodeDecision()
    {
        const string nodeId = "s29-readback-fixture";
        const string projectId = "s29-readback-project";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s29-ordinary-readback-");
        Directory.CreateDirectory(root);
        var workspace = Path.Combine(root, "workspaces");
        var settings = new Dictionary<string, string?>
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = nodeId,
        };
        var options = S206TestSupport.OwnedNodeOptions(settings);
        var path = Path.Combine(root, "metadata.sqlite3");
        var connection = new SqliteConnectionStringBuilder { DataSource = path, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var owner = await store.CreateUserAccountAsync("s29-readback-owner", 1);
        var verified = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(owner.Token));
        using var ownedContext = S206TestSupport.EnterCurrentContext(verified);
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var added = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Ordinary readback", "Fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(added.Succeeded);
        var project = await store.GetProjectSnapshotAsync(projectId);
        Assert.NotNull(project);
        Directory.CreateDirectory(project!.RepoPath);
        var sentinel = Path.Combine(project.RepoPath, "ordinary.txt");
        await File.WriteAllTextAsync(sentinel, "owned product readback");
        var runId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s29-readback");
        var storage = store.CreateWorkspaceStorageService();
        storage.CreateSnapshot(verified, project.RepoPath, "ordinary-snapshot", project.WorkspaceId, projectId,
            "s29-readback", new HashSet<string>());
        var originalRuns = await store.ListRunsForProjectAsync(projectId);
        var originalSnapshots = storage.ListSnapshots(owner.AccountId, projectId);
        Assert.Single(originalSnapshots);

        var process = new S47UnusedProcess();
        async Task<Dictionary<string, bool>> ReadAsync(PhaseAMetadataStore selected, PhaseAPlatformOptions configuration)
        {
            NodeProjectMetadata metadata = selected;
            var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, metadata);
            var runReadback = new ArtifactReadbackService(metadata, configuration, queue, queue, queue, queue);
            return new()
            {
                ["project"] = await PresentAsync(async () => (await metadata.GetProjectSnapshotAsync(projectId))?.ProjectId == projectId),
                ["run"] = await PresentAsync(async () => (await runReadback.GetRunForAccountAsync(owner.AccountId, runId))?.RunId == runId),
                ["package"] = await PresentAsync(async () =>
                {
                    var packages = new ProjectPackageService(metadata, configuration, queue, processRunner: process);
                    return (await packages.ListPackagesAsync(owner.AccountId, projectId))?.ProjectId == projectId;
                }),
                ["snapshot"] = await PresentAsync(() => Task.FromResult(selected.CreateWorkspaceStorageService()
                    .ListSnapshots(owner.AccountId, projectId).Any(item => item.Manifest.SnapshotId == "ordinary-snapshot"))),
            };
        }

        var eligible = await ReadAsync(store, options);
        Assert.All(eligible.Values, decision => Assert.True(decision));
        var otherNode = S206TestSupport.OwnedNodeOptions(new(settings) { ["PHASEA_NODE_ID"] = "s29-other-fixture-node" });
        var mismatched = await ReadAsync(new PhaseAMetadataStore(connection, otherNode), otherNode);
        Assert.All(mismatched.Values, decision => Assert.False(decision));
        Assert.Equal(originalRuns, await store.ListRunsForProjectAsync(projectId));
        Assert.Equal(originalSnapshots, storage.ListSnapshots(owner.AccountId, projectId));
        Assert.Equal("owned product readback", await File.ReadAllTextAsync(sentinel));
        // ADR-0061 AD17/19: an absent current context is evaluated separately from a wrong node.
        ownedContext?.Dispose();
        var withoutContext = await ReadAsync(store, options);
        Assert.All(withoutContext.Values, decision => Assert.False(decision));
        Assert.Equal(0, process.Calls);
        output.WriteLine("S206_R13_OWNED_READBACK:" + JsonSerializer.Serialize(new
        {
            eligible, mismatched, withoutContext, unchangedFixture = true, externalProcessCalls = process.Calls,
        }));
    }

    private static async Task<bool> PresentAsync(Func<Task<bool>> read)
    {
        try { return await read(); }
        catch (UnauthorizedAccessException) { return false; }
    }
}

// ADR-0061 AD17/19: unresolved project references have no local or remote read effects.
public sealed class S206UnresolvedOwnerReadTests(ITestOutputHelper output)
{
    [Fact]
    public async Task UnresolvedOwnershipPrecedesOrdinaryLocalRead()
    {
        const string node = "s47-read-local";
        const string projectId = "s47-read";
        const string content = "ordinary owned S47 read fixture";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s47r-");
        Directory.CreateDirectory(root);
        var workspace = Path.Combine(root, "workspaces");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = node,
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var owner = await store.CreateUserAccountAsync("read-owner", 1);
        var anotherOwner = await store.CreateUserAccountAsync("another-owner", 1);
        var ownerContext = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(owner.Token));
        var otherContext = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(anotherOwner.Token));
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        using (S206TestSupport.EnterCurrentContext(ownerContext))
        {
            var created = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Owned project", "Fixture",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(created.Succeeded);
        }
        Directory.CreateDirectory(layout.RepoPath);
        var sentinel = Path.Combine(layout.RepoPath, "plain.txt");
        await File.WriteAllTextAsync(sentinel, content);

        async Task<(string Owner, string ProjectNode, string Home, long Revision)> BindingAsync()
        {
            await using var database = new SqliteConnection(connection);
            await database.OpenAsync();
            await using var command = database.CreateCommand();
            command.CommandText = """
                SELECT p.account_id, p.node_id, a.home_node_id, a.authority_revision
                FROM projects p JOIN accounts a ON p.account_id = a.id
                WHERE p.id = $project
                """;
            command.Parameters.AddWithValue("$project", projectId);
            await using var rows = await command.ExecuteReaderAsync();
            Assert.True(await rows.ReadAsync());
            var binding = (rows.GetString(0), rows.GetString(1), rows.GetString(2), rows.GetInt64(3));
            Assert.False(await rows.ReadAsync());
            return binding;
        }

        var original = await BindingAsync();
        Assert.Equal((owner.AccountId, node, node), (original.Owner, original.ProjectNode, original.Home));
        var alternateNode = new PhaseAMetadataStore(connection, options with { NodeId = "s47-read-alternate" });

        async Task<object> ObserveAsync(string label, PhaseAMetadataStore current, RequestContext context, string requested)
        {
            var reads = 0;
            string? result = null, denial = null;
            using var events = new FixtureNetworkCounter();
            using (S206TestSupport.EnterCurrentContext(context))
            {
                try
                {
                    NodeProjectMetadata reader = current;
                    var project = Assert.IsType<ProjectSnapshot>(await reader.GetProjectSnapshotAsync(requested));
                    Assert.Equal(layout.RepoPath, project.RepoPath);
                    reads++;
                    result = await File.ReadAllTextAsync(Path.Combine(project.RepoPath, "plain.txt"));
                }
                catch (UnauthorizedAccessException exception)
                {
                    denial = exception.Message;
                }
            }
            return new
            {
                label, reads, result, denial, fallbackCalls = events.Count,
                ownershipUnchanged = original == await BindingAsync(),
                contentUnchanged = await File.ReadAllTextAsync(sentinel) == content,
            };
        }

        var observations = new[]
        {
            await ObserveAsync("matching", store, ownerContext, projectId),
            await ObserveAsync("unassigned-project", store, ownerContext, "unassigned-s47-project"),
            await ObserveAsync("different-owner", store, otherContext, projectId),
            await ObserveAsync("different-node", alternateNode, ownerContext, projectId),
        };
        output.WriteLine("S206_S47_UNRESOLVED_OWNER:" + JsonSerializer.Serialize(observations));
    }

    private sealed class FixtureNetworkCounter : System.Diagnostics.Tracing.EventListener
    {
        private int _count;
        internal int Count => Volatile.Read(ref _count);

        protected override void OnEventSourceCreated(System.Diagnostics.Tracing.EventSource source)
        {
            if (source.Name is "System.Net.Http" or "System.Net.Sockets")
                EnableEvents(source, System.Diagnostics.Tracing.EventLevel.Informational);
        }

        protected override void OnEventWritten(System.Diagnostics.Tracing.EventWrittenEventArgs payload)
        {
            if (payload.EventName is "RequestStart" or "ConnectStart")
                Interlocked.Increment(ref _count);
        }
    }
}


// ADR-0061 AD17/19: normal local path resolution consumes current, typed ownership facts.
public sealed class S206LocalResolutionTests(ITestOutputHelper output)
{
    [Fact]
    public async Task CurrentLocalFactsGateThePathAdapter()
    {
        const string node = "s47-path-local";
        const string otherNode = "s47-path-other";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s47p-");
        Directory.CreateDirectory(root);
        var workspace = Path.Combine(root, "workspaces");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = node,
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        NodeProjectMetadata local = store;
        var owner = await store.CreateUserAccountAsync("path-owner", 3);
        var separate = await store.CreateUserAccountAsync("separate-owner", 1);
        var pending = await store.CreateUserAccountAsync("unprojected-owner", 1);
        var ownerContext = await ResolveAsync(owner.Token);
        var separateContext = await ResolveAsync(separate.Token);
        var pendingContext = await ResolveAsync(pending.Token);
        var administrator = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var historicalHash = PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N"));

        Task<RequestContext> ResolveAsync(string token) =>
            S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(token));

        ProjectCreationCommand Creation(string key, string account)
        {
            var layout = WorkspaceLayoutBuilder.Build(workspace, account, key);
            return new(key, account, "Ordinary project", "Fixture", "manual", "default", false, [],
                layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath);
        }

        using (S206TestSupport.EnterCurrentContext(ownerContext))
            Assert.True((await local.CreateProjectAsync(Creation("owned", owner.AccountId))).Succeeded);

        // Populate owned migration-fixture rows before observing decisions. Existing home and owner
        // assignments remain intact; the fixture does not disable protected constraints.
        await using (var database = new SqliteConnection(connection))
        {
            await database.OpenAsync();
            await using var command = database.CreateCommand();
            command.CommandText = """
                INSERT INTO accounts(id,username,token_hash,created_utc,home_node_id)
                    VALUES('historical-owner','historical-owner',$proof,$now,$other);
                INSERT INTO projects(id,account_id,name,game_name,game_type_source,template_rule_id,created_utc,node_id)
                    VALUES('retained-other-node',$owner,'Fixture','Fixture','manual','default',$now,$other),
                          ('retained-home','historical-owner','Fixture','Fixture','manual','default',$now,$node),
                          ('retained-unprojected',$pending,'Fixture','Fixture','manual','default',$now,$node);
                DELETE FROM account_node_projections WHERE account_id = $pending;
                """;
            command.Parameters.AddWithValue("$proof", historicalHash);
            command.Parameters.AddWithValue("$now", DateTimeOffset.UtcNow.ToString("O"));
            command.Parameters.AddWithValue("$other", otherNode);
            command.Parameters.AddWithValue("$node", node);
            command.Parameters.AddWithValue("$owner", owner.AccountId);
            command.Parameters.AddWithValue("$pending", pending.AccountId);
            await command.ExecuteNonQueryAsync();
        }
        var historical = await S206TestSupport.FixtureContextAsync(store, historicalHash);
        NodeProjectMetadata alternate = new PhaseAMetadataStore(connection, options with { NodeId = otherNode });

        async Task<object> ReadAsync(string label, NodeProjectMetadata reader, RequestContext? context, string requested)
        {
            using var scope = context is null ? null : S206TestSupport.EnterCurrentContext(context);
            var lookups = 0;
            string? denial = null;
            try
            {
                var selected = Assert.IsType<ProjectSnapshot>(await reader.GetProjectSnapshotAsync(requested));
                lookups++;
                Assert.Equal(requested, selected.ProjectId);
                Assert.True(Path.GetFullPath(selected.RepoPath).StartsWith(workspace + Path.DirectorySeparatorChar,
                    StringComparison.OrdinalIgnoreCase));
            }
            catch (UnauthorizedAccessException error)
            {
                denial = error.Message;
            }
            return new { label, lookups, denial };
        }

        var rows = new[]
        {
            await ReadAsync("matching", local, ownerContext, "owned"),
            await ReadAsync("missing-context", local, null, "owned"),
            await ReadAsync("other-account", local, separateContext, "owned"),
            await ReadAsync("historical-home", local, historical, "retained-home"),
            await ReadAsync("missing-projection", local, pendingContext, "retained-unprojected"),
            await ReadAsync("other-project-node", local, ownerContext, "retained-other-node"),
            await ReadAsync("other-actual-node", alternate, ownerContext, "owned"),
            await ReadAsync("missing-project", local, ownerContext, "absent"),
            await ReadAsync("administrator-other-node", alternate, administrator, "owned"),
        };

        string? deniedCreate;
        using (S206TestSupport.EnterCurrentContext(ownerContext))
        {
            var refusal = await Assert.ThrowsAsync<UnauthorizedAccessException>(
                () => alternate.CreateProjectAsync(Creation("wrong-node-create", owner.AccountId)));
            deniedCreate = refusal.Message;
        }

        await using var readback = new SqliteConnection(connection);
        await readback.OpenAsync();
        await using var query = readback.CreateCommand();
        query.CommandText = "SELECT COUNT(*) FROM projects WHERE id='wrong-node-create';";
        var rejectedRows = Convert.ToInt64(await query.ExecuteScalarAsync());
        query.CommandText = "SELECT node_id FROM projects WHERE id='owned' AND account_id=$owner;";
        query.Parameters.AddWithValue("$owner", owner.AccountId);
        var stampedNode = await query.ExecuteScalarAsync() as string;
        output.WriteLine("S206_S47_PATH_POLICY:" + JsonSerializer.Serialize(new
        {
            rows, deniedCreate, rejectedRows, serverStampedMatchingNode = stampedNode == node,
        }));
    }
}


// ADR-0061 AD17/19: a once-valid private reader must observe the current central decision.
public sealed class S206PrivateReaderFreshnessTests(ITestOutputHelper output)
{
    [Fact]
    public async Task PrivateReaderRequiresCurrentCentralStatus()
    {
        var observations = new List<object>();
        foreach (var state in new[] { "matching", "disabled", "revoked", "expired", "home", "revision", "role-stopping", "other-account" })
        {
            const string node = "s47-private-local";
            const string projectId = "private-home";
            var root = S206TestSupport.CreateOwnedFixtureRoot("s47a-");
            Directory.CreateDirectory(root);
            var workspace = Path.Combine(root, "workspaces");
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = workspace,
                ["PHASEA_NODE_ID"] = node,
            });
            var connection = new SqliteConnectionStringBuilder
            {
                DataSource = Path.Combine(root, "metadata.sqlite3"),
                Pooling = false,
            }.ToString();
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            using var lifetime = new FixtureLifetime();
            options.BindNodeLifetime(lifetime);
            var store = new PhaseAMetadataStore(connection, options);
            NodeProjectMetadata reader = store;
            var owner = await store.CreateUserAccountAsync("s47-private-owner", 1);
            var context = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(owner.Token));
            var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
            string workspaceId;
            using (S206TestSupport.EnterCurrentContext(context))
            {
                var created = await reader.CreateProjectAsync(new(projectId, owner.AccountId, "Private fixture", "Fixture",
                    "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
                Assert.True(created.Succeeded);
                workspaceId = Assert.IsType<ProjectSnapshot>(await reader.GetProjectSnapshotAsync(projectId)).WorkspaceId;
            }
            Directory.CreateDirectory(layout.RepoPath);
            var plain = Path.Combine(layout.RepoPath, "plain.txt");
            await File.WriteAllTextAsync(plain, "ordinary private fixture");
            var initial = await store.GetCurrentNodeProjectionAsync(context);
            Assert.NotNull(initial);
            Assert.True(initial.IsEnabled);

            async Task<(int Reads, string? Denial)> CheckedReadAsync(RequestContext selectedContext)
            {
                using var current = S206TestSupport.EnterCurrentContext(selectedContext);
                try
                {
                    var project = Assert.IsType<ProjectSnapshot>(await reader.GetProjectSnapshotAsync(projectId));
                    Assert.Equal(layout.RepoPath, project.RepoPath);
                    Assert.Equal("ordinary private fixture", await File.ReadAllTextAsync(Path.Combine(project.RepoPath, "plain.txt")));
                    return (1, null);
                }
                catch (UnauthorizedAccessException error)
                {
                    return (0, error.Message);
                }
            }

            var storage = store.CreateWorkspaceStorageService();
            var restores = store.CreateRestoreService();
            var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, reader);
            var process = new S47UnusedProcess();
            var packages = new ProjectPackageService(reader, options, queue, processRunner: process, storage: storage);
            string? WriteSnapshot(RequestContext selectedContext, string id)
            {
                using var current = S206TestSupport.EnterCurrentContext(selectedContext);
                try
                {
                    var snapshot = storage.CreateSnapshot(selectedContext, layout.RepoPath, id,
                        workspaceId, projectId, "s47-ordinary-snapshot", new HashSet<string>());
                    Assert.Equal(id, snapshot.Manifest.SnapshotId);
                    return null;
                }
                catch (UnauthorizedAccessException error)
                {
                    return error.Message;
                }
            }

            var before = await CheckedReadAsync(context);
            var priorWriteDenial = WriteSnapshot(context, "s47-before");
            var currentContext = context;
            var cachedEnabled = initial.IsEnabled;
            if (state == "role-stopping")
            {
                lifetime.StopApplication();
            }
            else if (state == "other-account")
            {
                var otherOwner = await store.CreateUserAccountAsync("s47-other-fixture-owner", 1);
                currentContext = await S206TestSupport.FixtureContextAsync(store,
                    PhaseAAuth.HashTokenForStorage(otherOwner.Token));
            }
            else
            {
                cachedEnabled = await S206RetainedProjectionFixture.ApplyAsync(
                    store, connection, owner.AccountId, initial, state);
            }

            using var network = new FixtureNetworkCounter();
            var after = await CheckedReadAsync(currentContext);
            var writeDenial = WriteSnapshot(currentContext, "s47-after");
            var afterSnapshotFileCount = Directory.EnumerateFiles(layout.RepoPath, ".snapshots-s47-after.*").Count();
            var homeFamilyDenials = new Dictionary<string, string?>();
            if (state == "home")
            {
                using var guardScope = S206TestSupport.EnterCurrentContext(currentContext);
                var nextLayout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, "s47-next-owned-project");
                homeFamilyDenials["create"] = await DenialAsync(() => reader.CreateProjectAsync(new(
                    "s47-next-owned-project", owner.AccountId, "Ordinary local project", "Fixture", "manual", "default", false,
                    [], nextLayout.RootPath, nextLayout.RepoPath, nextLayout.RuntimePath, nextLayout.MetaPath)));
                homeFamilyDenials["read"] = after.Denial;
                homeFamilyDenials["write"] = writeDenial;
                homeFamilyDenials["run"] = await DenialAsync(() => reader.CreateRunAsync(projectId, workspaceId, "ordinary"));
                homeFamilyDenials["package"] = await DenialAsync(() => packages.ListPackagesAsync(owner.AccountId, projectId));
                homeFamilyDenials["restore"] = await DenialAsync(() => Task.FromResult(
                    restores.GetAuthoritativeLease(owner.AccountId, projectId)));
                Assert.False(Directory.Exists(nextLayout.RootPath));
                Assert.Equal(0, afterSnapshotFileCount);
                Assert.Equal(0, process.Calls);
            }
            observations.Add(new
            {
                state, priorReads = before.Reads, priorDenial = before.Denial,
                reads = after.Reads, denial = after.Denial, cachedEnabled, externalCalls = network.Count,
                priorWriteDenial, writeDenial, afterSnapshotFileCount, homeFamilyDenials,
                contentUnchanged = await File.ReadAllTextAsync(plain) == "ordinary private fixture",
            });
        }
        output.WriteLine("S206_S47_PRIVATE_FRESHNESS:" + JsonSerializer.Serialize(observations));
    }

    private static async Task<string?> DenialAsync(Func<Task> operation)
    {
        try { await operation(); return null; }
        catch (UnauthorizedAccessException error) { return error.Message; }
    }

    private sealed class FixtureLifetime : IHostApplicationLifetime, IDisposable
    {
        private readonly CancellationTokenSource _stopping = new();
        public CancellationToken ApplicationStarted => new(true);
        public CancellationToken ApplicationStopping => _stopping.Token;
        public CancellationToken ApplicationStopped => CancellationToken.None;
        public void StopApplication() => _stopping.Cancel();
        public void Dispose() => _stopping.Dispose();
    }

    private sealed class FixtureNetworkCounter : System.Diagnostics.Tracing.EventListener
    {
        private int _count;
        internal int Count => Volatile.Read(ref _count);

        protected override void OnEventSourceCreated(System.Diagnostics.Tracing.EventSource source)
        {
            if (source.Name is "System.Net.Http" or "System.Net.Sockets")
                EnableEvents(source, System.Diagnostics.Tracing.EventLevel.Informational);
        }

        protected override void OnEventWritten(System.Diagnostics.Tracing.EventWrittenEventArgs message)
        {
            if (message.EventName is "RequestStart" or "ConnectStart")
                Interlocked.Increment(ref _count);
        }
    }
}


// ADR-0061 AD19/24: ordinary approved copies remain editable data in the owned workspace.
public sealed class S206CopiedContentScopeTests(ITestOutputHelper output)
{
    [Fact]
    public async Task ApprovedContentCopiesRetainOrdinaryEditScope()
    {
        const string projectId = "s47-copy";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata metadata = fixture.Store;
        var project = Assert.IsType<ProjectSnapshot>(await metadata.GetProjectSnapshotAsync(projectId));
        var before = await fixture.Store.GetCurrentNodeProjectionAsync(fixture.Context);
        Assert.NotNull(before);

        var repository = S206TestSupport.CreateOwnedFixtureRoot("s47g-");
        var guides = Path.Combine(repository, "docs", "game-type-guides");
        var versions = Path.Combine(guides, "versions");
        Directory.CreateDirectory(versions);
        var examples = new[]
        {
            (Id: "agents", File: "AGENTS.md", Content: "Ordinary fixture notes about the game art."),
            (Id: "skill", File: "SKILL.md", Content: "Ordinary fixture notes about tile colors."),
            (Id: "configuration", File: "settings.json", Content: "{\"palette\":\"green\"}"),
            (Id: "evidence", File: "evidence.json", Content: "{\"example\":\"owned fixture\"}"),
        };
        foreach (var item in examples)
            await File.WriteAllTextAsync(Path.Combine(versions, item.File), item.Content, new UTF8Encoding(false));
        await File.WriteAllTextAsync(Path.Combine(guides, "game-types.csv"),
            "id,name,description,genre_tags,fragment_file\n" +
            string.Join("\n", examples.Select(item => $"{item.Id},{item.Id},Approved fixture,rpg,versions/{item.File}")) +
            "\n", new UTF8Encoding(false));

        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_REPOSITORY_ROOT"] = repository,
            ["HOSTED_WORKSPACE_ROOT"] = project.WorkspaceRootPath,
        });
        var reader = new NodeApprovedSourceReader(metadata, repository, project.WorkspaceRootPath,
            () => new PhaseA.Platform.Prototypes.GameTypeGuideCatalog(options));
        var observations = new List<object>();
        foreach (var item in examples)
        {
            var reference = await reader.ResolveAsync(fixture.AccountId, projectId, item.Id);
            var copy = await reader.CopyAsync(fixture.AccountId, projectId, reference);
            var copiedPath = Path.GetFullPath(Path.Combine(project.RepoPath, copy.RelativePath));
            Assert.True(copiedPath.StartsWith(project.RepoPath + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase));
            var copiedText = await File.ReadAllTextAsync(copiedPath);
            const string localEdit = "Ordinary independent edit made in the owned fixture.";
            await File.WriteAllTextAsync(copiedPath, localEdit, new UTF8Encoding(false));
            var copiedAgain = await reader.CopyAsync(fixture.AccountId, projectId, reference);
            var owned = Assert.IsType<ProjectSnapshot>(await metadata.GetProjectSnapshotAsync(projectId));
            var projection = await fixture.Store.GetCurrentNodeProjectionAsync(fixture.Context);
            observations.Add(new
            {
                category = item.Id,
                sameInitialCopy = copiedText == item.Content,
                localEditRetained = copiedAgain.RelativePath == copy.RelativePath
                    && await File.ReadAllTextAsync(copiedPath) == localEdit,
                sourceUnchanged = await File.ReadAllTextAsync(Path.Combine(versions, item.File)) == item.Content,
                owned = (owned.AccountId, owned.ProjectId, owned.WorkspaceId) == (project.AccountId, project.ProjectId, project.WorkspaceId),
                authorityUnchanged = projection == before,
            });
        }

        var available = typeof(NodeApprovedSourceReader).GetMethods(BindingFlags.Instance | BindingFlags.Public |
            BindingFlags.DeclaredOnly).Select(member => member.Name).Order().ToArray();
        output.WriteLine("S206_S47_COPIED_CONTENT:" + JsonSerializer.Serialize(new { observations, available }));
    }
}


// ADR-0061 AD14/17/19: dummy private values do not appear in ordinary readback or host logs.
public sealed class S206ReadbackPrivacyTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryProjectionArtifactAndLogsExcludePrivateFixtureValues()
    {
        const string node = "s47-redacted-local";
        const string projectId = "s47-redacted";
        const string content = "Ordinary readback fixture content.";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s47d-");
        Directory.CreateDirectory(root);
        var workspace = Path.Combine(root, "workspaces");
        var administrator = Guid.NewGuid().ToString("N");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = node,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(administrator),
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var owner = await store.CreateUserAccountAsync("ordinary-readback", 1);
        var tokenHash = PhaseAAuth.HashTokenForStorage(owner.Token);
        var dummyPasswordHash = "unused-fixture-canary-" + Guid.NewGuid().ToString("N");
        var context = await S206TestSupport.FixtureContextAsync(store, tokenHash);
        await using (var db = new SqliteConnection(connection))
        {
            await db.OpenAsync();
            await using var command = db.CreateCommand();
            command.CommandText = "UPDATE accounts SET password_hash=$marker WHERE id=$owner AND token_hash=$token;";
            command.Parameters.AddWithValue("$owner", owner.AccountId);
            command.Parameters.AddWithValue("$token", tokenHash);
            command.Parameters.AddWithValue("$marker", dummyPasswordHash);
            Assert.Equal(1, await command.ExecuteNonQueryAsync());
        }

        bool Clean(string text) => !new[] { tokenHash, dummyPasswordHash, owner.Token }.Any(
            marker => text.Contains(marker, StringComparison.Ordinal));
        using var authorized = S206TestSupport.EnterCurrentContext(context);
        NodeProjectMetadata owned = store;
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var project = await owned.CreateProjectAsync(new(projectId, owner.AccountId, "Readback", "Fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(project.Succeeded);
        var snapshot = Assert.IsType<ProjectSnapshot>(await owned.GetProjectSnapshotAsync(projectId));
        Directory.CreateDirectory(snapshot.RepoPath);
        const string relative = "ordinary.txt";
        await File.WriteAllTextAsync(Path.Combine(snapshot.RepoPath, relative), content);
        var runId = await owned.CreateRunAsync(projectId, snapshot.WorkspaceId, "s47-redaction");
        await owned.AddArtifactAsync(new(runId, projectId, "diagnostic", relative, "An ordinary owned artifact."));
        var artifact = Assert.Single(await owned.ListArtifactsForRunAsync(runId));
        var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, owned);
        var readback = new ArtifactReadbackService(owned, options, queue, queue, queue, queue);

        var projection = await store.GetCurrentNodeProjectionAsync(context);
        Assert.NotNull(projection);
        var ownFile = Assert.IsType<ArtifactReadResult>(await readback.ReadArtifactForAccountAsync(owner.AccountId, artifact.ArtifactId));
        var projectionJson = JsonSerializer.SerializeToElement(projection);
        var ownedFileJson = JsonSerializer.SerializeToElement(ownFile);

        int pid;
        string sessionBody;
        await using (var host = await S206OwnedHost.StartAsync(root, administrator, nodeId:node, enabledRoles:"entry"))
        {
            Assert.True(host.Started);
            pid = host.ProcessId;
            using var client = host.Client(owner.Token);
            using var session = await client.GetAsync("/api/session");
            Assert.Equal(HttpStatusCode.OK, session.StatusCode);
            sessionBody = await session.Content.ReadAsStringAsync();
        }

        var log = await File.ReadAllTextAsync(Path.Combine(root, $"host-{pid}.stdout.log"));
        var hostErrors = await File.ReadAllTextAsync(Path.Combine(root, $"host-{pid}.stderr.log"));
        output.WriteLine("S206_S47_READBACK_PRIVACY:" + JsonSerializer.Serialize(new
        {
            projectionFields = projectionJson.EnumerateObject().Select(property => property.Name).Order().ToArray(),
            ownedFileFields = ownedFileJson.EnumerateObject().Select(property => property.Name).Order().ToArray(),
            projectionOwn = projection.AccountId == owner.AccountId && projection.HomeNodeId == node,
            projectionPrivateValuesAbsent = Clean(projectionJson.GetRawText()) && Clean(sessionBody),
            fileOwn = ownFile.Content == content && ownFile.RelativePath == relative,
            filePrivateValuesAbsent = Clean(ownedFileJson.GetRawText()),
            ordinaryLogObserved = log.Contains("Request finished", StringComparison.Ordinal)
                && log.Contains("/api/session", StringComparison.Ordinal),
            logPrivateValuesAbsent = Clean(log) && Clean(hostErrors),
        }));
    }
}


// ADR-0061 AD17: copy independent stale states only inside a disposable test database.
internal static class S206RetainedProjectionFixture
{
    internal static async Task<bool> ApplyAsync(
        PhaseAMetadataStore store, string connection, string account, NodeAccountProjection initial, string state)
    {
        if (state == "disabled")
            Assert.True(await store.SetUserDisabledAsync(account, true));
        if (state == "revoked")
            Assert.NotNull(await store.RotateUserTokenAsync(account));

        await using var database = new SqliteConnection(connection);
        await database.OpenAsync();
        await using var command = database.CreateCommand();
        command.Parameters.AddWithValue("$owner", account);
        if (state == "expired")
        {
            command.CommandText = "UPDATE accounts SET valid_until_utc = $until WHERE id = $owner;";
            command.Parameters.AddWithValue("$until", DateTimeOffset.UtcNow.AddMinutes(-1).ToString("O"));
            Assert.Equal(1, await command.ExecuteNonQueryAsync());
        }

        var localHome = state == "home" ? "s47-other-projection" : initial.HomeNodeId;
        var localRevision = state == "revision" ? initial.AuthorityRevision + 1 : initial.AuthorityRevision;
        command.CommandText = "UPDATE account_node_projections SET home_node_id=$home, is_enabled=1, authority_revision=$rev WHERE account_id=$owner;";
        command.Parameters.AddWithValue("$home", localHome);
        command.Parameters.AddWithValue("$rev", localRevision);
        Assert.Equal(1, await command.ExecuteNonQueryAsync());
        command.CommandText = "SELECT is_enabled FROM account_node_projections WHERE account_id=$owner;";
        return Convert.ToInt64(await command.ExecuteScalarAsync()) == 1;
    }
}

// ADR-0061 AD15/16/19: the ordinary entry session and project reader share one disposable owner.
public sealed class S206SessionHomeTests(ITestOutputHelper output)
{
    [Fact]
    public async Task EntrySessionAndOwnedProjectRetainPhysicalHome()
    {
        const string node = "s47-local";
        const string projectId = "s47-home";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s47-");
        Directory.CreateDirectory(root);
        var workspace = Path.Combine(root, "workspaces");
        var administrator = Guid.NewGuid().ToString("N");
        var configuration = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = node,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(administrator),
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, configuration);
        var producerOptions = configuration with { EnabledRoles = new HashSet<string> { "production" } };
        var producer = new PhaseAMetadataStore(connection, producerOptions);
        var central = new PhaseAMetadataStore(connection, configuration);
        var owner = await central.CreateUserAccountAsync("s47-owner", 1);
        var identity = await S206TestSupport.FixtureContextAsync(producer, PhaseAAuth.HashTokenForStorage(owner.Token));
        var layout = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        using var scope = S206TestSupport.EnterCurrentContext(identity);
        var created = await producer.CreateProjectAsync(new(projectId, owner.AccountId, "Owned project", "Fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(created.Succeeded);

        await using var host = await S206OwnedHost.StartAsync(root, administrator, nodeId:node, enabledRoles:"entry");
        Assert.True(host.Started, "The disposable entry service must start normally.");
        using var client = host.Client(owner.Token);

        async Task<(string? Account, string? Home, string? Node, string Roles)> SessionAsync()
        {
            using var response = await client.GetAsync("/api/session");
            Assert.Equal(HttpStatusCode.OK, response.StatusCode);
            using var document = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
            var session = document.RootElement;
            var ownership = session.GetProperty("ownership");
            return (session.GetProperty("accountId").GetString(), ownership.GetProperty("homeNodeId").GetString(),
                ownership.GetProperty("nodeId").GetString(),
                string.Join(",", ownership.GetProperty("enabledRoles").EnumerateArray().Select(role => role.GetString())));
        }

        async Task<(string Owner, string Project, string Home)> ProtectedBindingAsync()
        {
            await using var database = new SqliteConnection(connection);
            await database.OpenAsync();
            await using var command = database.CreateCommand();
            command.CommandText = "SELECT account_id, id, node_id FROM projects WHERE id = $project";
            command.Parameters.AddWithValue("$project", projectId);
            await using var rows = await command.ExecuteReaderAsync();
            Assert.True(await rows.ReadAsync());
            var binding = (rows.GetString(0), rows.GetString(1), rows.GetString(2));
            Assert.False(await rows.ReadAsync());
            return binding;
        }

        var before = await SessionAsync();
        var beforeProject = await ProtectedBindingAsync();
        NodeProjectMetadata ownedReader = producer;
        var used = Assert.IsType<ProjectSnapshot>(await ownedReader.GetProjectSnapshotAsync(projectId));
        var after = await SessionAsync();
        var afterProject = await ProtectedBindingAsync();
        output.WriteLine("S206_S47_SESSION_HOME:" + JsonSerializer.Serialize(new
        {
            sessionStable = before == after,
            sessionOwned = before.Account == owner.AccountId,
            sessionAtPhysicalHome = before.Home == node && before.Node == node,
            projectStable = beforeProject == afterProject,
            projectOwned = beforeProject == (owner.AccountId, projectId, node)
                && (used.AccountId, used.ProjectId) == (owner.AccountId, projectId),
            entryRoles = before.Roles,
            projectRoles = string.Join(",", producerOptions.EnabledRoles.Order()),
        }));
    }
}

// ADR-0061 AD17/19/21: independently observe current authority before local generation activation.
public sealed class S206ActivationFreshnessTests(ITestOutputHelper output)
{
    [Fact]
    public async Task ActivationRequiresCurrentCentralAuthority()
    {
        var observations = new List<object>();
        foreach (var state in new[] { "matching", "disabled", "revoked", "expired", "home", "revision" })
        {
            const string projectId = "s47-activation";
            var fixture = await S206QueueFixture.CreateAsync(projectId);
            using var scope = S206TestSupport.EnterCurrentContext(fixture.Context);
            NodeProjectMetadata owned = fixture.Store;
            var project = Assert.IsType<ProjectSnapshot>(await owned.GetProjectSnapshotAsync(projectId));
            var projection = await fixture.Store.GetCurrentNodeProjectionAsync(fixture.Context);
            Assert.NotNull(projection);
            Assert.True(projection.IsEnabled);
            var workspace = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
            var filename = Path.Combine(Path.GetDirectoryName(workspace)!, "metadata.sqlite3");
            var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
            {
                DataSource = filename, Pooling = false,
            }.ToString();
            Assert.True(File.Exists(filename));

            var generation = Path.Combine(WorkspaceGenerationPaths.StorageRoot(project), ".restore-generations", "s47");
            foreach (var directory in new[] { "repo", "runtime", "meta" })
                Directory.CreateDirectory(Path.Combine(generation, directory));
            var content = Path.Combine(generation, "repo", "ordinary.txt");
            await File.WriteAllTextAsync(content, "ordinary staged generation");

            var runId = await owned.CreateRunAsync(projectId, project.WorkspaceId, "project-package-restore");
            Assert.True(await owned.TryAcquireRunnerLockAsync(projectId, runId));
            Assert.True(await owned.TryMarkRunStartedAsync(runId, 0));
            var beforeRun = await fixture.Store.GetRunSnapshotAsync(runId);
            var beforePointer = await owned.GetLastWorkspaceActivationUtcAsync(project.AccountId, projectId);
            var cacheEnabled = await S206RetainedProjectionFixture.ApplyAsync(
                fixture.Store, connection, fixture.AccountId, projection, state);
            string? denial = null;
            try
            {
                await owned.ActivateWorkspaceGenerationAsync(project, runId, "s47-snapshot", "s47-attempt",
                    generation, fixture.Context.CredentialId);
            }
            catch (UnauthorizedAccessException error)
            {
                denial = error.Message;
            }

            var after = Assert.IsType<ProjectSnapshot>(await fixture.Store.GetProjectSnapshotAsync(projectId));
            var afterRun = await fixture.Store.GetRunSnapshotAsync(runId);
            var lockOwner = await fixture.Store.GetRunnerLockOwnerAsync(projectId);
            var afterPointer = await fixture.Store.GetLastWorkspaceActivationUtcAsync(project.AccountId, projectId);
            observations.Add(new
            {
                state, denial, cacheEnabled,
                generationActivated = after.RepoPath == Path.Combine(generation, "repo"),
                projectUnchanged = after == project, runUnchanged = afterRun == beforeRun,
                pointerUnchanged = beforePointer == afterPointer,
                lockRetained = lockOwner == runId, lockReleased = lockOwner is null,
                committed = afterRun?.Status == "succeeded",
                contentUnchanged = await File.ReadAllTextAsync(content) == "ordinary staged generation",
            });
        }
        output.WriteLine("S206_S47_ACTIVATION_FRESHNESS:" + JsonSerializer.Serialize(observations));
    }
}

internal sealed class S47UnusedProcess : IHostedProcessRunner
{
    public int Calls { get; private set; }

    public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
    {
        Calls++;
        throw new InvalidOperationException("An ordinary read started a process.");
    }
}
