using System.Diagnostics.Tracing;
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

// ADR-0061 AD19/20: measure ordinary owned readback and local construction boundaries.
public sealed class S11OwnedReadbackTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryOwnedReadbackLeavesExplicitQueuesIdle()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-readback-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_TICKET_SIGNING_SECRET"] = Guid.NewGuid().ToString("N"),
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("readback-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        const string projectId = "s11-readback";
        var layout = WorkspaceLayoutBuilder.Build(workspaces, owner.AccountId, projectId);
        var creation = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Readback fixture", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(creation.Succeeded, "Could not initialize the owned readback fixture.");
        var project = await store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Could not load the owned readback fixture.");
        var runId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s11-readback-control");

        const string relativePath = "logs/ci/notes.txt";
        const string content = "Ordinary isolated readback.";
        var path = Path.Combine(project.RepoPath, "logs", "ci", "notes.txt");
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        await File.WriteAllTextAsync(path, content);
        await store.AddArtifactAsync(new ArtifactCreationCommand(runId, projectId, "sample", relativePath, "Owned notes"));
        var artifact = Assert.Single(await store.ListArtifactsForRunAsync(runId));

        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        NodeProjectMetadata primaryAuthority = store;
        NodeProjectMetadata entryAuthority = entryStore;
        var primaryQueues = CreateOwnedQueues(primaryAuthority);
        var entryQueues = CreateOwnedQueues(entryAuthority);
        var process = new ReadbackProcessMonitor();
        using var transport = new ManagedReadbackMonitor();
        var before = await CaptureFixture();

        var readback = new ArtifactReadbackService(primaryAuthority, options,
            primaryQueues[0], primaryQueues[1], primaryQueues[2], primaryQueues[3]);
        var packages = new ProjectPackageService(primaryAuthority, options, primaryQueues[0], processRunner: process);
        var actualRun = await readback.GetRunForAccountAsync(owner.AccountId, runId);
        var actualArtifact = await readback.ReadArtifactForAccountAsync(owner.AccountId, artifact.ArtifactId);
        var actualPackages = await packages.ListPackagesAsync(owner.AccountId, projectId);
        var entryReadbackDenied = DeniesEntry(() => _ = new ArtifactReadbackService(entryAuthority, entryOptions,
            entryQueues[0], entryQueues[1], entryQueues[2], entryQueues[3]));
        var entryPackagesDenied = DeniesEntry(() => _ = new ProjectPackageService(entryAuthority, entryOptions,
            entryQueues[0], processRunner: process));
        var after = await CaptureFixture();

        output.WriteLine("S206_S11_OWNED_READBACK:" + JsonSerializer.Serialize(new
        {
            ownedRunRead = actualRun?.RunId == runId && actualRun.ProjectId == projectId,
            ownedArtifactRead = actualArtifact?.Content == content && actualArtifact.RelativePath == relativePath,
            ownedPackageList = actualPackages?.ProjectId == projectId,
            entryReadbackDenied,
            entryPackagesDenied,
            fixtureUnchanged = before == after,
            explicitQueueCount = primaryQueues.Length + entryQueues.Length,
            explicitQueuesIdle = primaryQueues.Concat(entryQueues).All(queue =>
            {
                var state = queue.GetReadback(owner.AccountId, includeAll: false);
                return !state.Running && state.QueuedCount == 0;
            }),
            processCalls = process.Calls,
            managedHttpRequests = transport.HttpRequests,
            managedSocketConnects = transport.SocketConnects,
        }));

        async Task<string> CaptureFixture()
        {
            var runs = await store.ListRunsForProjectAsync(projectId);
            var artifacts = await store.ListArtifactsForRunAsync(runId);
            return JsonSerializer.Serialize(new
            {
                runs = runs.Select(r => new { r.RunId, r.Status }).ToArray(),
                artifacts = artifacts.Select(a => new { a.ArtifactId, a.RelativePath }).ToArray(),
                content = await File.ReadAllTextAsync(path),
            });
        }
    }

    private static HeavyRunnerQueueService[] CreateOwnedQueues(NodeProjectMetadata authority) =>
        Enumerable.Range(0, 4).Select(_ => new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority)).ToArray();

    private static bool DeniesEntry(Action construct)
    {
        try { construct(); }
        catch (UnauthorizedAccessException error) when (error.Message == "production_role_disabled") { return true; }
        return false;
    }

    private sealed class ReadbackProcessMonitor : IHostedProcessRunner
    {
        public int Calls { get; private set; }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
        {
            Calls++;
            throw new InvalidOperationException("Ordinary readback must not launch child processes.");
        }
    }

    private sealed class ManagedReadbackMonitor : EventListener
    {
        private int _httpRequests;
        private int _socketConnects;

        public int HttpRequests => Volatile.Read(ref _httpRequests);
        public int SocketConnects => Volatile.Read(ref _socketConnects);

        protected override void OnEventSourceCreated(EventSource source)
        {
            if (source.Name is "System.Net.Http" or "System.Net.Sockets")
                EnableEvents(source, EventLevel.Informational);
        }

        protected override void OnEventWritten(EventWrittenEventArgs observation)
        {
            if (observation.EventSource.Name == "System.Net.Http" && observation.EventName == "RequestStart")
                Interlocked.Increment(ref _httpRequests);
            if (observation.EventSource.Name == "System.Net.Sockets" && observation.EventName == "ConnectStart")
                Interlocked.Increment(ref _socketConnects);
        }
    }
}
