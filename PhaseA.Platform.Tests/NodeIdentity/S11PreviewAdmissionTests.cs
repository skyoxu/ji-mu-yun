using System.IO.Compression;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.DependencyInjection;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD20: use the declared keyed consumer and a normal unavailable-input transition.
public sealed class S11PreviewAdmissionTests(ITestOutputHelper output)
{
    [Fact]
    public async Task QueuedPreviewOfARemovedPackageEndsBeforeStartingAProcess()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-preview-");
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
        var account = await store.CreateUserAccountAsync("s11-preview-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        const string projectId = "s11-preview";
        const string package = "sample.zip";
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var creation = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Preview catalog", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(creation.Succeeded, "Preview test project was not initialized.");
        var project = await store.GetProjectSnapshotAsync(projectId);
        Assert.NotNull(project);
        var exports = Directory.CreateDirectory(Path.Combine(ProjectPackageService.GetPackageRepositoryRoot(project), "exports"));
        var packagePath = Path.Combine(exports.FullName, package);
        using (var archive = ZipFile.Open(packagePath, ZipArchiveMode.Create))
        using (var writer = new StreamWriter(archive.CreateEntry("README.txt").Open()))
            await writer.WriteAsync("Ordinary preview catalog fixture.");

        NodeProjectMetadata authority = store;
        NodePreviewRuntime runtime = options;
        var keyed = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority);
        var unkeyed = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, authority);
        var process = new PreviewProcessMonitor();
        using var consumers = new ServiceCollection()
            .AddSingleton(authority)
            .AddSingleton(runtime)
            .AddKeyedSingleton("web-preview", keyed)
            .AddSingleton(unkeyed)
            .AddSingleton<IHostedProcessRunner>(process)
            .AddSingleton<ProjectWebPreviewService>()
            .BuildServiceProvider();
        var preview = consumers.GetRequiredService<ProjectWebPreviewService>();
        var noQueue = Assert.Throws<UnauthorizedAccessException>(
            () => new ProjectWebPreviewService(authority, runtime, processRunner: process));

        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        var entryPreview = new ProjectWebPreviewService(entryStore, entryOptions, keyed, processRunner: process);
        var refusal = await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => entryPreview.QueuePreviewAsync(owner.AccountId, projectId, package));
        var noEntryRuns = (await store.ListRunsForProjectAsync(projectId)).Count == 0;

        var initializing = await preview.QueuePreviewAsync(owner.AccountId, projectId, package);
        Assert.Equal("project_busy", initializing.FailureCode);
        // Seed the normal initialized project state before admitting the preview control.
        await store.SetProjectBootstrapStatusAsync(projectId, "succeeded", null);
        var admitted = await preview.QueuePreviewAsync(owner.AccountId, projectId, package);
        Assert.True(admitted.Status == "queued", admitted.FailureCode ?? admitted.Status);
        Assert.False(string.IsNullOrWhiteSpace(admitted.RunId));
        File.Move(packagePath, Path.Combine(root, package));
        var delayed = await preview.GenerateQueuedPreviewAsync(owner.AccountId, projectId, package, admitted.RunId);
        var run = Assert.Single(await store.ListRunsForProjectAsync(projectId));
        output.WriteLine("S206_S11_PREVIEW_ADMISSION:" + JsonSerializer.Serialize(new
        {
            missingQueue = noQueue.Message,
            entryDenial = refusal.Message,
            noEntryRuns,
            initializationDenial = initializing.FailureCode,
            delayedFailure = delayed.FailureCode,
            retainedFailedRun = run.RunId == admitted.RunId && run.Status == "failed",
            noArtifact = (await store.ListArtifactsForRunAsync(run.RunId)).Count == 0,
            noRunnerLock = await store.GetRunnerLockOwnerAsync(projectId) is null,
            keyedIdle = IsIdle(keyed),
            unkeyedIdle = IsIdle(unkeyed),
            processCalls = process.Calls,
        }));

        bool IsIdle(HeavyRunnerQueueService queue)
        {
            var state = queue.GetReadback(owner.AccountId, includeAll: false);
            return !state.Running && state.QueuedCount == 0;
        }
    }

    private sealed class PreviewProcessMonitor : IHostedProcessRunner
    {
        public int Calls { get; private set; }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
        {
            Calls++;
            throw new InvalidOperationException("This delayed preview must not reach a process runner.");
        }
    }
}
