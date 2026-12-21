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

// ADR-0061 AD19: a nonmatching local node configuration cannot read an existing artifact.
public sealed class S44ArtifactScopeTests(ITestOutputHelper output)
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task DifferentLocalNodeDoesNotReadTheOwnedArtifact(bool administrator)
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-project-scope-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var credential = options.AdminTokenHash;
        if (!administrator)
        {
            var account = await store.CreateUserAccountAsync("s44-scope-owner", 1);
            credential = PhaseAAuth.HashTokenForStorage(account.Token);
        }
        var request = await S206TestSupport.FixtureContextAsync(store, credential);
        Assert.Equal(administrator, request.IsAdmin);
        using var current = S206TestSupport.EnterCurrentContext(request);
        const string projectId = "s44-local-fixture";
        var layout = WorkspaceLayoutBuilder.Build(workspaces, request.AccountId, projectId);
        var created = await store.CreateProjectAsync(new(projectId, request.AccountId, "Diagnostic fixture", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(created.Succeeded);
        var project = await store.GetProjectSnapshotAsync(projectId);
        Assert.NotNull(project);
        var runId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s44-artifact-control");
        var path = Path.Combine(project.RepoPath, "logs", "ci", "notes.txt");
        const string content = "Ordinary owned diagnostic artifact.";
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        await File.WriteAllTextAsync(path, content);
        await store.AddArtifactAsync(new ArtifactCreationCommand(runId, projectId, "sample", "logs/ci/notes.txt", "Owned notes"));
        var artifact = Assert.Single(await store.ListArtifactsForRunAsync(runId));

        NodeProjectMetadata authority = store;
        var queues = Enumerable.Range(0, 4).Select(_ => new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority)).ToArray();
        var readback = new ArtifactReadbackService(authority, options, queues[0], queues[1], queues[2], queues[3]);
        var allowed = await readback.ReadArtifactForAccountAsync(request.AccountId, artifact.ArtifactId);
        Assert.Equal(content, allowed?.Content);

        var otherOptions = options with { NodeId = "s44-other-fixture-node" };
        NodeProjectMetadata otherNode = new PhaseAMetadataStore(connection, otherOptions);
        var differentlyBoundReadback = new ArtifactReadbackService(otherNode, otherOptions,
            queues[0], queues[1], queues[2], queues[3]);

        var before = await File.ReadAllBytesAsync(database);
        using var transport = new ManagedTransportMonitor();
        var denial = await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => differentlyBoundReadback.ReadArtifactForAccountAsync(request.AccountId, artifact.ArtifactId));
        var absent = await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => authority.GetProjectSnapshotAsync("s44-absent-fixture"));
        var after = await File.ReadAllBytesAsync(database);
        output.WriteLine("S206_S44_ARTIFACT_SCOPE:" + JsonSerializer.Serialize(new
        {
            administrator,
            localControlRead = true,
            denial = denial.Message,
            absentProjectDenial = absent.Message,
            persistedMetadataUnchanged = before.SequenceEqual(after),
            fileUnchanged = await File.ReadAllTextAsync(path) == content,
            managedStarts = transport.Starts,
            explicitQueuesIdle = queues.All(queue =>
            {
                var state = queue.GetReadback(request.AccountId, includeAll: false);
                return !state.Running && state.QueuedCount == 0;
            }),
        }));
    }

    private sealed class ManagedTransportMonitor : EventListener
    {
        private int _starts;
        public int Starts => Volatile.Read(ref _starts);

        protected override void OnEventSourceCreated(EventSource source)
        {
            if (source.Name is "System.Net.Http" or "System.Net.Sockets")
                EnableEvents(source, EventLevel.Informational);
        }

        protected override void OnEventWritten(EventWrittenEventArgs observation)
        {
            if (observation.EventSource.Name == "System.Net.Http" && observation.EventName == "RequestStart" ||
                observation.EventSource.Name == "System.Net.Sockets" && observation.EventName == "ConnectStart")
                Interlocked.Increment(ref _starts);
        }
    }
}
