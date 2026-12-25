using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Projects;
using PhaseA.Platform.Prototypes;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Skills;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD17/19/20: ordinary readback uses current local authority even after data is cached.
public sealed class S66OrdinaryReadbackAuthorityTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryReadersRequireCurrentProjectAndProductionScope()
    {
        const string projectId = "s66-catalog";
        const string ordinaryText = "Ordinary disposable S66 fixture.";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s66-readback-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = "s66-local",
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "fixture.sqlite3"), Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        using var lifetime = new FixtureLifetime();
        options.BindNodeLifetime(lifetime);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("s66-ordinary-owner", 1);
        var actor = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        var independentAccount = await store.CreateUserAccountAsync("s66-independent-fixture-owner", 1);
        var independentActor = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(independentAccount.Token));
        var layout = WorkspaceLayoutBuilder.Build(workspace, account.AccountId, projectId);
        var offline = new OfflineEffects();
        var queues = Enumerable.Range(0, 4).Select(_ => new HeavyRunnerQueueService(null, 1, store)).ToArray();
        var readers = new ArtifactReadbackService(store, options, queues[0], queues[1], queues[2], queues[3]);
        var routeArtifacts = new ProjectRouteStateArtifactService(store);
        var llm = new LlmRouteEngine(offline);
        var inventory = new ProjectAssetInventoryService(store, options, offline, offline, llm, heavyRunnerQueue: queues[2]);
        var gdd = new GameDesignDocumentService(store, options, offline, offline, heavyRunnerQueue: queues[0]);
        var prototype = new PrototypeWorkflowService(store, options, offline, new PrototypeRecordWriter(options),
            new PrototypeWorkflowCommandBuilder(options), new PrototypeArtifactIndexer(), new LlmBindingService(store, options),
            new LlmStopLossService(store, options), offline, new GameTypeTemplateCatalog(options),
            heavyRunnerQueue: queues[0], prototypeCreationQueue: queues[1]);
        var quickFix = new PrototypeQuickFixService(store, options, offline, offline, new SkillActionCatalog(), heavyRunnerQueue: queues[0]);
        var repair = new PrototypeRepairPlanService(store, quickFix, new PrototypeRouteStateWriter(), llmRouteEngine: llm);
        var packages = new ProjectPackageService(store, options, queues[0], processRunner: offline);
        var workflow = new ProjectWorkflowRouteService(store, options, prototype, repair, packages, inventory, llm, routeArtifacts);
        const string artifactPath = "notes.txt";
        ProjectSnapshot project;
        string runId;
        ArtifactSnapshot artifact;
        ProjectWorkflowActionDescriptorRef descriptor;
        Dictionary<string, Func<Task<bool>>> surfaces;
        Dictionary<string, string> allowed;
        var cachePath = Path.Combine(layout.RepoPath, "_phasea", "asset-inventory-cache.json");
        byte[] cache;

        using (S206TestSupport.EnterCurrentContext(actor))
        {
            Assert.True((await store.CreateProjectAsync(new(projectId, account.AccountId, "Owned readback", "Fixture",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
            project = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
            Directory.CreateDirectory(Path.Combine(project.RepoPath, "docs", "gdd"));
            await File.WriteAllTextAsync(Path.Combine(project.RepoPath, artifactPath), ordinaryText);
            await File.WriteAllTextAsync(Path.Combine(project.RepoPath, "docs", "gdd", "GDD.md"), ordinaryText);
            runId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s66-readback-fixture");
            await store.MarkRunStartedAsync(runId);
            await store.CompleteRunAsync(runId, "succeeded", 0, "", "", "{}");
            await store.AddArtifactAsync(new ArtifactCreationCommand(runId, projectId, "sample", artifactPath, "Ordinary fixture notes"));
            artifact = Assert.Single(await store.ListArtifactsForRunAsync(runId));
            var session = await store.CreateProjectIterationSessionAsync(account.AccountId, projectId,
                "local", "local", "local", [new ProjectIterationGoalCreateCommand(1, "final", "final", null)]);
            var detail = Assert.IsType<ProjectIterationSessionDetails>(await store.GetLatestProjectIterationSessionAsync(projectId));
            var goal = Assert.Single(detail.Goals);
            var utc = DateTimeOffset.UtcNow.ToString("O");
            await store.UpdateProjectIterationGoalStatusAsync(goal.GoalId, "succeeded", "done", utc);
            await store.UpdateProjectIterationSessionStatusAsync(session.SessionId, "completed", 1, "done", null, utc);
            Assert.True((await inventory.GetInventoryAsync(account.AccountId, projectId, includeLlmJudgement: true, forceRefresh: true))?.CanReadInventory);
            cache = await File.ReadAllBytesAsync(cachePath);

            surfaces = new Dictionary<string, Func<Task<bool>>>(StringComparer.Ordinal)
            {
                ["project-list"] = async () => (await readers.ListProjectsAsync(account.AccountId)).Any(),
                ["project-runs"] = async () => (await readers.GetProjectRunsAsync(projectId))?.Project.ProjectId == projectId,
                ["account-project-runs"] = async () => (await readers.GetProjectRunsForAccountAsync(account.AccountId, projectId))?.Project.ProjectId == projectId,
                ["direct-run"] = async () => (await readers.GetRunAsync(runId))?.RunId == runId,
                ["account-run"] = async () => (await readers.GetRunForAccountAsync(account.AccountId, runId))?.RunId == runId,
                ["artifact-list"] = async () => (await readers.ListArtifactsForRunAsync(runId)).Any(x => x.ArtifactId == artifact.ArtifactId),
                ["direct-artifact"] = async () => (await readers.ReadArtifactAsync(artifact.ArtifactId))?.Content == ordinaryText,
                ["account-artifact"] = async () => (await readers.ReadArtifactForAccountAsync(account.AccountId, artifact.ArtifactId))?.Content == ordinaryText,
                ["route-state"] = () => Task.FromResult(routeArtifacts.Read(project).Artifacts.Count > 0),
                ["route-state-evidence"] = () => Task.FromResult(routeArtifacts.Read(project, new Dictionary<string, ProjectRoutePromptEvidenceBinding>()).Artifacts.Count > 0),
                ["route-state-artifacts"] = () => Task.FromResult(routeArtifacts.Read(project, new Dictionary<string, ProjectRoutePromptEvidenceBinding>(),
                    new HashSet<string> { artifact.ArtifactId }).Artifacts.Count > 0),
                ["asset-inventory"] = async () => (await inventory.GetInventoryAsync(account.AccountId, projectId))?.CanReadInventory == true,
                ["cached-inventory"] = async () => (await inventory.GetInventoryAsync(account.AccountId, projectId, includeLlmJudgement: true))?.CanReadInventory == true,
                ["gdd"] = async () => (await gdd.ReadAsync(account.AccountId, projectId))?.Content.SequenceEqual(Encoding.UTF8.GetBytes(ordinaryText)) == true,
                ["workflow"] = async () => await workflow.QueryAsync(account.AccountId, projectId) is not null,
            };
            allowed = await ObserveAsync(surfaces);
            Assert.All(allowed, item => Assert.Equal("read", item.Value));
            var route = Assert.IsType<ProjectWorkflowRouteResult>(await workflow.QueryAsync(account.AccountId, projectId));
            descriptor = Assert.IsType<ProjectWorkflowRecommendation>(route.WorkflowRecommendation).ActionDescriptorRef;
            Assert.Equal(ProjectRouteStateArtifactService.DescriptorRef(), descriptor);
            Assert.NotEmpty(cache);
        }

        var absent = await ObserveAsync(surfaces);
        Assert.All(absent, item => Assert.NotEqual("read", item.Value));
        Dictionary<string, string> otherOwner;
        using (S206TestSupport.EnterCurrentContext(independentActor))
            otherOwner = await ObserveAsync(surfaces);
        Assert.All(otherOwner, item => Assert.NotEqual("read", item.Value));
        using (S206TestSupport.EnterCurrentContext(actor))
        {
            var otherOptions = options with { NodeId = "s66-independent-node" };
            NodeProjectMetadata otherNode = new PhaseAMetadataStore(connection, otherOptions);
            Assert.Throws<UnauthorizedAccessException>(() => new ProjectRouteStateArtifactService(otherNode).Read(project));
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => otherNode.GetRunSnapshotAsync(runId));
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => otherNode.GetArtifactAsync(artifact.ArtifactId));
            var otherQueue = new HeavyRunnerQueueService(null, 1, otherNode);
            var otherReads = new ArtifactReadbackService(otherNode, otherOptions, otherQueue, otherQueue, otherQueue, otherQueue);
            var otherInventory = new ProjectAssetInventoryService(otherNode, otherOptions, offline, offline, llm, heavyRunnerQueue: otherQueue);
            var otherGdd = new GameDesignDocumentService(otherNode, otherOptions, offline, offline, heavyRunnerQueue: otherQueue);
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => otherReads.GetProjectRunsForAccountAsync(account.AccountId, projectId));
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => otherReads.ReadArtifactForAccountAsync(account.AccountId, artifact.ArtifactId));
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => otherInventory.GetInventoryAsync(account.AccountId, projectId, includeLlmJudgement: true));
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => otherGdd.ReadAsync(account.AccountId, projectId));
            Assert.All(queues, queue =>
            {
                var status = queue.GetReadback(account.AccountId, includeAll: false);
                Assert.False(status.Running);
                Assert.Equal(0, status.QueuedCount);
            });
            lifetime.StopApplication();
        }

        Dictionary<string, string> stopped;
        using (S206TestSupport.EnterCurrentContext(actor))
            stopped = await ObserveAsync(surfaces);
        Assert.All(stopped, item => Assert.NotEqual("read", item.Value));
        Assert.Equal(cache, await File.ReadAllBytesAsync(cachePath));
        Assert.Equal(0, offline.Calls);

        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entry = new PhaseAMetadataStore(connection, entryOptions);
        var noImplicitQueues = Assert.Throws<UnauthorizedAccessException>(() => new ArtifactReadbackService(entry, entryOptions));
        Assert.Equal("explicit_production_consumers_required", noImplicitQueues.Message);
        var entryDenied = Assert.Throws<UnauthorizedAccessException>(() =>
            new ArtifactReadbackService(entry, entryOptions, queues[0], queues[1], queues[2], queues[3]));
        Assert.Equal("production_role_disabled", entryDenied.Message);

        output.WriteLine("S206_S66_OWNED_READBACK:" + JsonSerializer.Serialize(new
        {
            Allowed = allowed, Absent = absent, OtherOwner = otherOwner, Stopped = stopped,
            ExplicitQueueCount = queues.Length,
            NoImplicitQueues = noImplicitQueues.Message,
            EntryDenied = entryDenied.Message,
            OfflineCalls = offline.Calls,
            RetainedFacts = new Dictionary<string, string>
            {
                ["project-snapshot"] = absent["route-state"],
                ["artifact-record"] = absent["direct-artifact"],
                ["inventory-cache"] = absent["cached-inventory"],
                ["workflow-recommendation"] = absent["workflow"],
            },
            DescriptorHash = descriptor.DescriptorHash,
            CacheBytes = cache.Length,
        }));
    }

    private static async Task<Dictionary<string, string>> ObserveAsync(Dictionary<string, Func<Task<bool>>> readers)
    {
        var observations = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var (label, read) in readers)
        {
            try { observations.Add(label, await read() ? "read" : "empty"); }
            catch (UnauthorizedAccessException error) { observations.Add(label, error.Message); }
        }
        return observations;
    }

    private sealed class OfflineEffects : IHostedProcessRunner, IProjectWorkspaceSeeder, ICodexChatClient
    {
        public int Calls { get; private set; }

        private InvalidOperationException UnexpectedEffect()
        {
            Calls++;
            return new InvalidOperationException("A readback fixture cannot seed a workspace, run a process, or call a model.");
        }

        public void EnsureSeeded(string projectRepoPath) => throw UnexpectedEffect();

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default) =>
            throw UnexpectedEffect();

        public Task<CodexChatClientResult> CompleteAsync(string projectRoot, string model, string prompt,
            CodexChatClientOptions? options = null, string? billingApiKeyName = null, CancellationToken cancellationToken = default) =>
            throw UnexpectedEffect();
    }

    private sealed class FixtureLifetime : IHostApplicationLifetime, IDisposable
    {
        private readonly CancellationTokenSource _stopping = new();
        public CancellationToken ApplicationStarted => CancellationToken.None;
        public CancellationToken ApplicationStopping => _stopping.Token;
        public CancellationToken ApplicationStopped => CancellationToken.None;
        public void StopApplication() => _stopping.Cancel();
        public void Dispose() => _stopping.Dispose();
    }
}
