using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD20: ordinary callbacks in both local queue facades, with entry-only controls.
public sealed class S11QueueAdmissionTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryQueueOverloadsRespectConfiguredServiceRole()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-queue-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "true",
            ["PHASEA_ENABLED_ROLES"] = "entry,production",
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("ordinary-queue-owner", 1);
        var context = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(context);
        const string projectId = "ordinary-queue";
        var layout = WorkspaceLayoutBuilder.Build(workspaces, context.AccountId, projectId);
        var project = await store.CreateProjectAsync(new(projectId, context.AccountId, "Queue fixture", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(project.Succeeded, "Owned queue project could not be initialized.");

        var entryStore = new PhaseAMetadataStore(connection, options with
        {
            EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" },
        });
        var rows = new List<object>();
        var before = await File.ReadAllBytesAsync(database);
        using var testBudget = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        foreach (var (role, source) in new[] { ("production", store), ("entry-only", entryStore) })
        {
            var direct = new HeavyRunnerQueueService(null, 1, source);
            var creation = new ProjectCreationRunnerQueue(new HeavyRunnerQueueService(null, 1, source)).Queue;
            await Observe(role, "heavy-runner", direct, creation);
            await Observe(role, "project-creation", creation, direct);
        }

        output.WriteLine("S206_S11_QUEUE_OVERLOADS:" + JsonSerializer.Serialize(new
        {
            rows,
            databaseUnchanged = before.SequenceEqual(await File.ReadAllBytesAsync(database)),
        }));

        async Task Observe(string role, string family, HeavyRunnerQueueService queue, HeavyRunnerQueueService other)
        {
            var calls = 0;
            var startChecks = 0;
            var alternateIdle = true;
            var denied = new List<string>();
            int Work()
            {
                var state = other.GetReadback(context.AccountId, includeAll: false);
                alternateIdle &= !state.Running && state.QueuedCount == 0;
                return ++calls;
            }

            const string kind = "fixture-work";
            var token = testBudget.Token;
            var owner = context.AccountId;
            var plain = await Decision("plain", () => queue.ExecuteAsync("plain", owner, projectId, kind,
                _ => Task.FromResult(Work()), token));
            var typed = await Decision("typed", () => queue.ExecuteAsync("typed", owner, projectId, kind,
                (_, _) => Task.FromResult(Work()), token));
            var authorized = await Decision("authorized", () => queue.ExecuteAuthorizedAsync("authorized", owner,
                projectId, kind, context, (_, _) =>
                {
                    startChecks++;
                    return Task.FromResult(true);
                }, _ => Task.FromResult(Work()), token));
            var tryEnter = await Decision("try-enter", async () =>
            {
                await using var available = queue.TryEnter("try-enter", owner, projectId, kind);
                return available is null ? 0 : 1;
            });
            var busyTryReturnedNoLease = false;
            var queuedAfterBusyTry = 0;
            var waitingStarts = 0;
            var leaseWasRunning = false;
            var cancellationAccepted = false;
            var waitingWasCancelled = false;
            var queuedBeforeCancellation = 0;
            var lease = await Decision("lease", async () =>
            {
                await using var held = await queue.EnterAsync("lease", owner, projectId, kind, token);
                leaseWasRunning = queue.GetReadback(owner, includeAll: false).Running;
                var waiting = queue.ExecuteAsync("waiting", owner, projectId, kind,
                    _ => Task.FromResult(++waitingStarts), token);
                queuedBeforeCancellation = queue.GetReadback(owner, includeAll: false).QueuedCount;
                await using (var busyLease = queue.TryEnter("try-busy", owner, projectId, kind))
                    busyTryReturnedNoLease = busyLease is null;
                queuedAfterBusyTry = queue.GetReadback(owner, includeAll: false).QueuedCount;
                cancellationAccepted = queue.CancelRun("waiting");
                try
                {
                    await waiting;
                }
                catch (OperationCanceledException) when (!token.IsCancellationRequested)
                {
                    waitingWasCancelled = true;
                }
                var otherState = other.GetReadback(owner, includeAll: false);
                alternateIdle &= !otherState.Running && otherState.QueuedCount == 0;
                return 1;
            });
            var state = queue.GetReadback(owner, includeAll: false);
            rows.Add(new { role, family, plain, typed, authorized, calls, startChecks, denied, lease,
                tryEnter, busyTryReturnedNoLease, queuedAfterBusyTry,
                leaseWasRunning, queuedBeforeCancellation, cancellationAccepted, waitingWasCancelled, waitingStarts,
                alternateIdle, drained = !state.Running && state.QueuedCount == 0 });

            async Task<int?> Decision(string overload, Func<Task<int>> operation)
            {
                try
                {
                    return await operation();
                }
                catch (UnauthorizedAccessException)
                {
                    denied.Add(overload);
                    return null;
                }
            }
        }
    }

    [Fact]
    public async Task WaitingLocalQueueRechecksOrdinaryOwnerBeforeItsCallback()
    {
        const string projectId = "s11-queued-current";
        var results = new List<object>();
        foreach (var disableWhileWaiting in new[] { false, true })
        {
            var fixture = await S206QueueFixture.CreateAsync(projectId);
            using var owner = S206TestSupport.EnterCurrentContext(fixture.Context);
            using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var queue = new HeavyRunnerQueueService(null, 1, fixture.Store);
            var alternate = new ProjectCreationRunnerQueue(new HeavyRunnerQueueService(null, 1, fixture.Store)).Queue;
            var beforeStartChecks = 0;
            var callbacks = 0;
            Task<int> waiting;
            int observedWaiting;
            await using (var first = await queue.EnterAsync("first", fixture.AccountId, projectId, "fixture-work", budget.Token))
            {
                waiting = queue.ExecuteAuthorizedAsync("waiting", fixture.AccountId, projectId, "fixture-work", fixture.Context,
                    (_, _) =>
                    {
                        beforeStartChecks++;
                        return Task.FromResult(true);
                    },
                    _ => Task.FromResult(++callbacks), budget.Token);
                observedWaiting = queue.GetReadback(fixture.AccountId, includeAll: false).QueuedCount;
                Assert.Equal(1, observedWaiting);
                Assert.Equal(0, callbacks);
                if (disableWhileWaiting)
                {
                    using var control = S206TestSupport.EnterCurrentContext(fixture.ControlContext);
                    Assert.True(await fixture.Store.SetUserDisabledAsync(fixture.AccountId, true, budget.Token));
                }
            }

            var denied = false;
            try { await waiting; }
            catch (UnauthorizedAccessException) { denied = true; }
            using var readbackControl = S206TestSupport.EnterCurrentContext(fixture.ControlContext);
            var final = queue.GetReadback(fixture.ControlContext.AccountId, includeAll: true);
            var other = alternate.GetReadback(fixture.ControlContext.AccountId, includeAll: true);
            results.Add(new { disableWhileWaiting, observedWaiting, beforeStartChecks, callbacks, denied,
                primaryEmpty = !final.Running && final.QueuedCount == 0,
                alternateEmpty = !other.Running && other.QueuedCount == 0 });
        }

        output.WriteLine("S206_S11_WAITING_QUEUE_CURRENT:" + JsonSerializer.Serialize(results));
    }
}
