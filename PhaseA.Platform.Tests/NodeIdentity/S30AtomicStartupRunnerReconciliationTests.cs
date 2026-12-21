using System.Collections;
using System.Reflection;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: all persisted observations below use a disposable SQLite database.
public sealed class S30AtomicStartupRunnerReconciliationTests(ITestOutputHelper output)
{
    private static readonly Type StoreType = typeof(PhaseAMetadataStore);
    private static readonly MethodInfo Read = StoreType.GetMethod("ReadVerifiedStartupRunnerCleanupAsync", BindingFlags.Instance | BindingFlags.NonPublic)!;
    private static readonly MethodInfo? Reconcile = StoreType.GetMethod("ReconcileVerifiedStartupRunnerCleanupAsync", BindingFlags.Instance | BindingFlags.NonPublic);
    private const string Node = "atomic-startup-node";

    [Fact]
    public Task CommitsCompleteSet() => ObserveAsync(async fixture =>
    {
        using var owner = RequestContext.UseCurrent(await fixture.Store.ResolveStartupMaintenanceContextAsync());
        var evidence = await fixture.ReadEvidenceAsync();
        var retained = await fixture.HistoryAsync();
        var firstArtifact = await fixture.Store.ListArtifactsForRunAsync(fixture.First.Run);
        var count = await fixture.ApplyAsync(evidence);
        return count == 2 && await fixture.IsReconciledAsync() &&
            retained == await fixture.HistoryAsync() &&
            firstArtifact.SequenceEqual(await fixture.Store.ListArtifactsForRunAsync(fixture.First.Run));
    });

    [Fact]
    public Task RefusesIneligibleSets() => ObserveAsync(async fixture =>
    {
        using var owner = RequestContext.UseCurrent(await fixture.Store.ResolveStartupMaintenanceContextAsync());
        var evidence = await fixture.ReadEvidenceAsync();
        var values = ((IEnumerable)evidence).Cast<object>().ToArray();
        var type = values[0].GetType();
        var extra = Activator.CreateInstance(type, Node, "extra-project", "extra-run", 17L, "extra-attachment")!;
        var start = await fixture.StateAsync();
        var refused = await fixture.ApplyAsync(Bind(type, values[0])) == 0
            && await fixture.ApplyAsync(Bind(type, values[0], values[1], extra)) == 0
            && await fixture.ApplyAsync(Bind(type, values[0], values[0])) == 0
            && await fixture.ApplyAsync(null) == 0;
        using (RunCancellationService.TrackProcessCleanup(fixture.Second.Run))
        {
            refused &= await fixture.ApplyAsync(evidence) == 0;
        }
        refused &= start == await fixture.StateAsync();

        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET confirmed = 0 WHERE run_id = $run;", fixture.Second.Run);
        var pending = await fixture.StateAsync();
        refused &= await fixture.ApplyAsync(evidence) == 0 && pending == await fixture.StateAsync();
        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET confirmed = 1 WHERE run_id = $run;", fixture.Second.Run);
        await fixture.ExecuteAsync("UPDATE runner_leases SET fence = fence + 1 WHERE lease_id = $run;", fixture.Second.Run);
        var stale = await fixture.StateAsync();
        refused &= await fixture.ApplyAsync(evidence) == 0 && stale == await fixture.StateAsync();
        await fixture.ExecuteAsync("UPDATE runner_leases SET fence = fence - 1 WHERE lease_id = $run;", fixture.Second.Run);
        await fixture.ExecuteAsync("UPDATE runs SET workspace_id = NULL WHERE id = $run;", fixture.Second.Run);
        var generation = await fixture.StateAsync();
        refused &= await fixture.ApplyAsync(evidence) == 0 && generation == await fixture.StateAsync();

        return refused;
    });

    [Fact]
    public Task RollsBackAfterSecondWriteFails() => ObserveAsync(async fixture =>
    {
        using var owner = RequestContext.UseCurrent(await fixture.Store.ResolveStartupMaintenanceContextAsync());
        var evidence = await fixture.ReadEvidenceAsync();
        await fixture.ExecuteAsync("""
            CREATE TRIGGER atomic_fixture_second_write BEFORE INSERT ON runner_retired_native_attachments
            WHEN NEW.project_id = 'atomic-second'
            BEGIN
              SELECT CASE
                WHEN EXISTS (SELECT 1 FROM runner_retired_native_attachments WHERE project_id = 'atomic-first') THEN
                  RAISE(ABORT, 'fixture failed after first write')
                ELSE RAISE(ABORT, 'fixture did not reach first write')
              END;
            END;
            """);
        var before = await fixture.StateAsync();
        var failure = await Assert.ThrowsAsync<SqliteException>(() => fixture.ApplyAsync(evidence));
        return failure.Message.Contains("fixture failed after first write", StringComparison.Ordinal) &&
            before == await fixture.StateAsync();
    });

    [Fact]
    public Task PreservesSuccessfulResultOnReplay() => ObserveAsync(async fixture =>
    {
        using var owner = RequestContext.UseCurrent(await fixture.Store.ResolveStartupMaintenanceContextAsync());
        var evidence = await fixture.ReadEvidenceAsync();
        if (await fixture.ApplyAsync(evidence) != 2 || !await fixture.IsReconciledAsync()) return false;
        var committed = await fixture.StateAsync();
        return await fixture.ApplyAsync(evidence) == 0 && committed == await fixture.StateAsync();
    });

    [Fact]
    public Task RequiresStartupMaintenance() => ObserveAsync(async fixture =>
    {
        var evidence = await fixture.ReadEvidenceAsync();
        var before = await fixture.StateAsync();
        await Assert.ThrowsAsync<UnauthorizedAccessException>(() => fixture.ApplyAsync(evidence));
        using var owner = RequestContext.UseCurrent(await fixture.Store.ResolveStartupMaintenanceContextAsync());
        var runtime = typeof(HostedProcessRunner).Assembly.GetType("PhaseA.Platform.Runs.SchedulerOwnedWork")!;
        runtime.GetMethod("BindProductionHost", BindingFlags.Static | BindingFlags.NonPublic)!.Invoke(null, null);
        await Assert.ThrowsAsync<UnauthorizedAccessException>(() => fixture.ApplyAsync(evidence));
        return before == await fixture.StateAsync();
    });

    private async Task ObserveAsync(Func<Fixture, Task<bool>> check)
    {
        var fixture = await Fixture.CreateAsync();
        output.WriteLine("S206_S30_STARTUP_ATOMIC:" + JsonSerializer.Serialize(new
        {
            satisfied = Reconcile is not null && await check(fixture),
        }));
    }

    private static Array Bind(Type type, params object[] values)
    {
        var result = Array.CreateInstance(type, values.Length);
        for (var index = 0; index < values.Length; index++) result.SetValue(values[index], index);
        return result;
    }

    private sealed record Member(string Project, string Run);

    private sealed class Fixture(PhaseAMetadataStore store, string connection, Member first, Member second, string queued)
    {
        internal PhaseAMetadataStore Store { get; } = store;
        internal Member First { get; } = first;
        internal Member Second { get; } = second;
        internal string Queued { get; } = queued;

        internal static async Task<Fixture> CreateAsync()
        {
            var root = S206TestSupport.CreateOwnedFixtureRoot("s206-s30-atomic-");
            var workspaceRoot = Path.Combine(root, "workspaces");
            Directory.CreateDirectory(workspaceRoot);
            var database = Path.Combine(root, "metadata.sqlite3");
            var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
                ["PHASEA_METADATA_DB_PATH"] = database,
                ["PHASEA_NODE_ID"] = Node,
            });
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var store = new PhaseAMetadataStore(connection, options);
            var account = await store.EnsureSingleAdminAsync();
            var first = await CreateMemberAsync(store, workspaceRoot, account, "atomic-first");
            var second = await CreateMemberAsync(store, workspaceRoot, account, "atomic-second");
            var separate = await store.GetProjectSnapshotAsync(first.Project);
            var queued = await store.CreateRunAsync(first.Project, separate!.WorkspaceId, "project-web-preview");
            var fixture = new Fixture(store, connection, first, second, queued);
            foreach (var member in new[] { first, second })
            {
                await fixture.ExecuteAsync("""
                    UPDATE runs SET status = 'running', started_utc = '2026-12-05T00:00:00Z' WHERE id = $run;
                    INSERT INTO runner_native_attachments (run_id, project_id, node_id, fence, attachment_id, confirmed)
                    SELECT r.id, r.project_id, 'atomic-startup-node', lease.fence, 'test-attachment-' || r.id, 1
                    FROM runs r JOIN runner_leases lease ON lease.lease_id=r.id WHERE r.id=$run;
                    """, member.Run);
            }
            await store.AddArtifactAsync(new(first.Run, first.Project, "preview-diagnostic",
                "fixture-preview.txt", "Untouched local test history"));
            return fixture;
        }

        private static async Task<Member> CreateMemberAsync(PhaseAMetadataStore store,
            string workspaceRoot, string account, string id)
        {
            var layout = WorkspaceLayoutBuilder.Build(workspaceRoot, account, id);
            var created = await store.CreateProjectAsync(new(id, account, "Atomic startup", "Atomic startup",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(created.Succeeded);
            var project = await store.GetProjectSnapshotAsync(id);
            var run = await store.CreateRunAsync(id, project!.WorkspaceId, "project-web-preview");
            Assert.True(await store.TryAcquireRunnerLockAsync(id, run));
            return new Member(id, run);
        }

        internal async Task<object> ReadEvidenceAsync()
        {
            var task = (Task)Read.Invoke(Store, [(Func<string, uint?>)(_ => 0), CancellationToken.None])!;
            await task;
            return task.GetType().GetProperty("Result")!.GetValue(task)
                ?? throw new InvalidOperationException("The controlled fixture did not produce an evidence tuple set.");
        }

        internal async Task<int> ApplyAsync(object? evidence) =>
            await (Task<int>)Reconcile!.Invoke(Store, [evidence, "The test service stopped before the run completed.", CancellationToken.None])!;

        internal async Task<bool> IsReconciledAsync()
        {
            var firstRun = await Store.GetRunSnapshotAsync(First.Run);
            var secondRun = await Store.GetRunSnapshotAsync(Second.Run);
            var queuedRun = await Store.GetRunSnapshotAsync(Queued);
            return Interrupted(firstRun) && Interrupted(secondRun) && queuedRun?.Status == "queued" &&
                await ScalarAsync("SELECT count(*) FROM runner_locks;") == "0" &&
                await ScalarAsync("SELECT count(*) FROM runner_native_attachments;") == "0" &&
                await ScalarAsync("SELECT count(*) FROM runner_retired_native_attachments;") == "2";
        }

        private static bool Interrupted(RunSnapshot? snapshot) =>
            snapshot?.Status == "failed" && snapshot.ExitCode == 500 && snapshot.FinishedUtc is not null &&
            snapshot.EvidenceJson?.Contains("interrupted_by_service_restart", StringComparison.Ordinal) == true;

        internal Task<string> HistoryAsync() => ScalarAsync("""
            SELECT group_concat(entry,';') FROM (
              SELECT 'node|' || node_id || '|' || scheduler_clean_shutdown AS entry FROM node_binding
              UNION ALL SELECT 'lease|' || lease_id || '|' || project_id || '|' || fence FROM runner_leases
              UNION ALL SELECT 'workspace|' || id || '|' || root_path FROM workspaces
              ORDER BY entry
            );
            """);

        internal Task<string> StateAsync() => ScalarAsync("""
            SELECT group_concat(entry,';') FROM (
              SELECT 'run|' || id || '|' || status || '|' || COALESCE(finished_utc,'') || '|' || COALESCE(workspace_id,'') AS entry FROM runs
              UNION ALL SELECT 'lock|' || project_id || '|' || run_id FROM runner_locks
              UNION ALL SELECT 'active|' || attachment_id || '|' || fence || '|' || confirmed FROM runner_native_attachments
              UNION ALL SELECT 'retired|' || attachment_id || '|' || fence FROM runner_retired_native_attachments
              UNION ALL SELECT 'node|' || node_id || '|' || scheduler_clean_shutdown FROM node_binding
              ORDER BY entry
            );
            """);

        internal async Task ExecuteAsync(string sql, string? run = null)
        {
            await using var opened = new SqliteConnection(connection);
            await opened.OpenAsync();
            await using var command = opened.CreateCommand();
            command.CommandText = sql;
            if (run is not null) command.Parameters.AddWithValue("$run", run);
            await command.ExecuteNonQueryAsync();
        }

        private async Task<string> ScalarAsync(string sql)
        {
            await using var opened = new SqliteConnection(connection);
            await opened.OpenAsync();
            await using var command = opened.CreateCommand();
            command.CommandText = sql;
            return Convert.ToString(await command.ExecuteScalarAsync(), System.Globalization.CultureInfo.InvariantCulture) ?? "";
        }
    }
}
