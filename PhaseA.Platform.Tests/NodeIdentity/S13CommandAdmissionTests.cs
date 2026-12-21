using System.Text.Json;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Data;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD19/20: ordinary command and bootstrap work must pass the current gate
// at admission and again out of the shared queue, before seeding or invoking a runner.
public sealed class S13CommandAdmissionTests(ITestOutputHelper output)
{
    [Fact]
    public async Task ActualCommandAndBootstrapConsumersRecheckCurrentRole()
    {
        using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(35));
        var token = budget.Token;
        var observations = new List<object>();
        foreach (var family in new[] { "tdd", "scene", "chapter2" })
        foreach (var mode in new[] { "entry-only", "owned-after-wait", "stopped-after-wait" })
        {
            var root = S206TestSupport.CreateOwnedFixtureRoot("s13-command-");
            var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
            var options = S206TestSupport.OwnedNodeOptions(new() { ["HOSTED_WORKSPACE_ROOT"] = workspaces });
            var connection = new SqliteConnectionStringBuilder
            {
                DataSource = Path.Combine(root, "metadata.sqlite3"), Pooling = false,
            }.ToString();
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var backing = new PhaseAMetadataStore(connection, options);
            var owner = await backing.CreateUserAccountAsync("s13-fixture-owner", 1);
            var actor = await S206TestSupport.FixtureContextAsync(backing, PhaseAAuth.HashTokenForStorage(owner.Token));
            using var current = S206TestSupport.EnterCurrentContext(actor);
            const string projectId = "s13-owned-command";
            var layout = WorkspaceLayoutBuilder.Build(workspaces, owner.AccountId, projectId);
            var allocated = await backing.CreateProjectAsync(new(projectId, owner.AccountId, "Owned command",
                "Fixture", "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath,
                layout.MetaPath), token);
            Assert.True(allocated.Succeeded);
            Directory.CreateDirectory(layout.RepoPath);

            using var lifetime = new FixtureLifetime();
            var serviceOptions = mode == "entry-only"
                ? options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } }
                : options with { };
            serviceOptions.BindNodeLifetime(lifetime);
            var store = new PhaseAMetadataStore(connection, serviceOptions);
            var queue = new HeavyRunnerQueueService(null, 1, store);
            var effects = new LocalEffects(layout.RepoPath);
            var commands = new PrototypeCommandService(store, serviceOptions, effects,
                new PrototypeCommandBuilder(serviceOptions), new PrototypeTddArtifactIndexer(), effects, queue);
            var bootstrap = new Chapter2BootstrapService(store, serviceOptions, effects,
                new Chapter2BootstrapCommandBuilder(serviceOptions), new ProjectHealthArtifactIndexer(), effects,
                heavyRunnerQueue: queue);

            Task<string> Invoke() => ExecuteAsync(family);
            var waited = mode != "entry-only";
            string? status = null;
            string? refusal = null;
            if (waited)
            {
                Task<string> pending;
                await using (var occupied = await queue.EnterAsync("s13-fixture-slot", owner.AccountId, projectId,
                    "fixture", token))
                {
                    pending = Invoke();
                    Assert.Equal(1, queue.GetReadback(owner.AccountId, includeAll: false).QueuedCount);
                    Assert.False(pending.IsCompleted);
                    Assert.Equal(0, effects.Seeds + effects.Calls);
                    if (mode == "stopped-after-wait")
                        lifetime.StopApplication();
                }
                try { status = await pending.WaitAsync(token); }
                catch (UnauthorizedAccessException error) { refusal = error.Message; }
            }
            else
            {
                refusal = (await Assert.ThrowsAsync<UnauthorizedAccessException>(Invoke)).Message;
                var plan = new PrototypeIterationPlanService(store);
                var planDenial = await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
                    plan.CreateAsync(owner.AccountId, projectId, new("Ordinary owned iteration."), token));
                Assert.Equal("production_role_disabled", planDenial.Message);
            }

            var allowed = mode == "owned-after-wait";
            Assert.Equal(allowed ? "succeeded" : null, status);
            Assert.Equal(mode switch
            {
                "entry-only" => "production_role_disabled",
                "stopped-after-wait" => "production_admission_closed",
                _ => null,
            }, refusal);
            Assert.Equal(allowed ? 1 : 0, effects.Seeds);
            Assert.Equal(allowed ? 1 : 0, effects.Calls);
            var runs = await backing.ListRunsForProjectAsync(projectId, token);
            if (mode == "entry-only")
                Assert.Empty(runs);
            else
                Assert.Equal(allowed ? "succeeded" : "queued", Assert.Single(runs).Status);
            if (allowed)
                Assert.Null(await backing.GetRunnerLockOwnerAsync(projectId, token));
            observations.Add(new
            {
                Family = family, Mode = mode, Waited = waited, Refusal = refusal, Status = status,
                SeedCalls = effects.Seeds, RunnerCalls = effects.Calls,
                IterationPlanDenied = mode == "entry-only",
            });

            async Task<string> ExecuteAsync(string selected) => selected switch
            {
                "tdd" => (await commands.RunTddAsync(owner.AccountId, projectId, new("fixture", "red"), token)).Status,
                "scene" => (await commands.CreateSceneAsync(owner.AccountId, projectId, new("fixture"), token)).Status,
                "chapter2" => (await bootstrap.RunAsync(owner.AccountId, projectId, token)).Status,
                _ => throw new InvalidOperationException("Unknown fixture command family."),
            };
        }
        output.WriteLine("S206_S13_ACTUAL_COMMAND_QUEUE:" + JsonSerializer.Serialize(observations));
    }

    private sealed class LocalEffects(string repository) : IProjectWorkspaceSeeder, IHostedProcessRunner
    {
        public int Seeds { get; private set; }
        public int Calls { get; private set; }

        public void EnsureSeeded(string path)
        {
            Assert.Equal(repository, path);
            Seeds++;
        }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            Assert.Equal(repository, command.WorkingDirectory);
            Calls++;
            return Task.FromResult(new HostedProcessResult(0, "", ""));
        }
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
