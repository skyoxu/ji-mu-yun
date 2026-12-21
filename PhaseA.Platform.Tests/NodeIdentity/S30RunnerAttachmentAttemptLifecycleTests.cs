using System.Reflection;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: the local store retains each completed attachment separately.
public sealed class S30RunnerAttachmentAttemptLifecycleTests(ITestOutputHelper output)
{
    private const string Project = "attempt-project";
    private const string Run = "attempt-run";
    private const string First = "attempt-one";
    private const string Second = "attempt-two";
    private const long Fence = 11;

    [Fact]
    public Task SecondAttemptRequiresRetirement() => ObserveAsync(async store =>
        await store.PrepareAsync(First) && !await store.PrepareAsync(Second)
        && await store.ConfirmAsync(First) && !await store.PrepareAsync(Second)
        && store.CanRetire && await store.RetireAsync(First, 0)
        && await store.PrepareAsync(Second) && (await store.CurrentAsync()).SequenceEqual(new[] { "attempt-two|0" }));

    [Fact]
    public Task ConcurrentPreparationsHaveOneWinner() => ObserveAsync(async store =>
    {
        var simultaneous = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var first = Task.Run(async () => { await simultaneous.Task; return await store.PrepareAsync(First); });
        var second = Task.Run(async () => { await simultaneous.Task; return await store.PrepareAsync(Second); });
        simultaneous.SetResult();
        var outcomes = await Task.WhenAll(first, second);
        var current = await store.CurrentAsync();
        return outcomes.Count(value => value) == 1 && current.Count == 1 &&
            current[0] == (outcomes[0] ? "attempt-one|0" : "attempt-two|0");
    });

    [Fact]
    public Task SameAttemptIsIdempotent() => ObserveAsync(async store =>
    {
        if (!await store.PrepareAsync(First) || !await store.ConfirmAsync(First)) return false;
        return await store.PrepareAsync(First) && await store.HasConfirmedAsync(First)
            && (await store.CurrentAsync()).SequenceEqual(new[] { "attempt-one|1" });
    });

    [Fact]
    public Task RetiredAttemptCannotConfirmSuccessor() => ObserveAsync(async store =>
    {
        if (!await store.PrepareAsync(First) || !await store.ConfirmAsync(First) ||
            !store.CanRetire || !await store.RetireAsync(First, 0) || !await store.PrepareAsync(Second)) return false;
        return !await store.HasConfirmedAsync(First) && !await store.HasConfirmedAsync(Second)
            && !await store.ConfirmAsync(First)
            && !await store.PrepareAsync(First) && !await store.RetireAsync(First, 0)
            && !await store.RetireAsync(Second, 0)
            && (await store.CurrentAsync()).SequenceEqual(new[] { "attempt-two|0" })
            && await store.ConfirmAsync(Second) && await store.HasConfirmedAsync(Second);
    });

    [Fact]
    public Task RequiresExactConfirmedEmptyJob() => ObserveAsync(async store =>
    {
        if (!await store.PrepareAsync(First) || !store.CanRetire) return false;
        var refusedPending = !await store.RetireAsync(First, 0);
        if (!await store.ConfirmAsync(First)) return false;
        var refusedOtherCases = !await store.RetireAsync("absent-attempt", 0) &&
            !await store.RetireAsync(First, null) && !await store.RetireAsync(First, 1) &&
            !await store.RetireAsync(First, 0, Fence - 1);
        var priorStillConfirmed = (await store.CurrentAsync()).SequenceEqual(new[] { "attempt-one|1" }) &&
            (await store.ArchiveAsync()).Count == 0;
        return refusedPending && refusedOtherCases && priorStillConfirmed &&
            await store.RetireAsync(First, 0) && (await store.CurrentAsync()).Count == 0 &&
            (await store.ArchiveAsync()).SequenceEqual(new[] { "attempt-one|1|1" });
    });

    [Fact]
    public Task RetainsRetiredStateAfterReopen() => ObserveAsync(async store =>
    {
        if (!await store.PrepareAsync(First) || !await store.ConfirmAsync(First) || !store.CanRetire ||
            !await store.RetireAsync(First, 0) || !await store.PrepareAsync(Second)) return false;
        await SqliteMetadataSchema.InitializeAsync(store.ConnectionString);
        return (await store.ArchiveAsync()).SequenceEqual(new[] { "attempt-one|1|1" }) &&
            (await store.CurrentAsync()).SequenceEqual(new[] { "attempt-two|0" });
    });

    [Fact]
    public Task PreservesEarlierSchemaStates() => ObserveAsync(async store =>
    {
        await store.SeedEarlierRowsAsync();
        await SqliteMetadataSchema.InitializeAsync(store.ConnectionString);
        await SqliteMetadataSchema.InitializeAsync(store.ConnectionString);
        var states = await store.CurrentAsync();
        return states.SequenceEqual(new[] { "earlier-confirmed|1", "earlier-pending|0" }) &&
            (await store.ArchiveAsync()).Count == 0 && !await store.PrepareAsync(Second)
            && !await store.PrepareAsync(Second, project: "other-project", run: "other-run");
    });

    private async Task ObserveAsync(Func<Fixture, Task<bool>> check)
    {
        using var fixture = new Fixture();
        await fixture.InitializeAsync();
        output.WriteLine("S206_S30_ATTACH_ATTEMPT:" + JsonSerializer.Serialize(new { satisfied = await check(fixture) }));
    }

    private sealed class Fixture : IDisposable
    {
        private static readonly Type[] Exact = [typeof(string), typeof(string), typeof(long), typeof(string), typeof(CancellationToken)];
        private static readonly MethodInfo Prepare = Find("TryPrepareOwnedRunnerAttachmentAsync", Exact)!;
        private static readonly MethodInfo Confirm = Find("TryConfirmOwnedRunnerAttachmentAsync",
            [typeof(string), typeof(string), typeof(long), typeof(string), typeof(bool), typeof(CancellationToken)])!;
        private static readonly MethodInfo HasConfirmed = Find("HasConfirmedOwnedRunnerAttachmentAsync", Exact)!;
        private static readonly MethodInfo? Retire = Find("TryRetireOwnedRunnerAttachmentAsync",
            [typeof(string), typeof(string), typeof(long), typeof(string), typeof(uint?), typeof(CancellationToken)]);
        private readonly DirectoryInfo _folder = Directory.CreateTempSubdirectory("s206-s30-attachment-attempt-");

        internal bool CanRetire => Retire is not null;

        internal string ConnectionString => new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(_folder.FullName, "metadata.sqlite3"), Pooling = false,
        }.ToString();

        internal async Task InitializeAsync()
        {
            await SqliteMetadataSchema.InitializeAsync(ConnectionString);
            await ExecuteAsync("""
                INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
                VALUES (1, 'attempt-node', 1, 'single_node_test', 0);
                INSERT INTO accounts (id, username, created_utc, home_node_id)
                VALUES ('attempt-account', 'attempt-fixture', '2026-12-05', 'attempt-node');
                INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
                VALUES ('attempt-project', 'attempt-account', 'Fixture', 'Fixture', 'manual', 'fixture', '2026-12-05', 'attempt-node'),
                       ('other-project', 'attempt-account', 'Control', 'Control', 'manual', 'fixture', '2026-12-05', 'attempt-node');
                INSERT INTO runs (id, project_id, run_type, status, created_utc)
                VALUES ('attempt-run', 'attempt-project', 'fixture', 'running', '2026-12-05'),
                       ('other-run', 'other-project', 'fixture', 'running', '2026-12-05');
                INSERT INTO runner_locks (project_id, run_id, acquired_utc)
                VALUES ('attempt-project', 'attempt-run', '2026-12-05'),
                       ('other-project', 'other-run', '2026-12-05');
                INSERT INTO runner_leases (lease_id, account_id, project_id, fence)
                VALUES ('attempt-run', 'attempt-account', 'attempt-project', 11),
                       ('other-run', 'attempt-account', 'other-project', 11);
                """);
        }

        internal Task<bool> PrepareAsync(string attachment, string project = Project, string run = Run) =>
            InvokeAsync(Prepare, [project, run, Fence, attachment, CancellationToken.None]);

        internal Task<bool> ConfirmAsync(string attachment) =>
            InvokeAsync(Confirm, [Project, Run, Fence, attachment, true, CancellationToken.None]);

        internal Task<bool> HasConfirmedAsync(string attachment) =>
            InvokeAsync(HasConfirmed, [Project, Run, Fence, attachment, CancellationToken.None]);

        internal Task<bool> RetireAsync(string attachment, uint? activeProcesses, long fence = Fence) =>
            InvokeAsync(Retire!, [Project, Run, fence, attachment, activeProcesses, CancellationToken.None]);

        internal Task SeedEarlierRowsAsync() => ExecuteAsync("""
            DROP TABLE IF EXISTS runner_retired_native_attachments;
            INSERT INTO runner_native_attachments (run_id, project_id, node_id, fence, attachment_id, confirmed)
            VALUES ('attempt-run', 'attempt-project', 'attempt-node', 11, 'earlier-confirmed', 1),
                   ('other-run', 'other-project', 'attempt-node', 11, 'earlier-pending', 0);
            """);

        internal Task<List<string>> CurrentAsync() => ReadAsync("""
            SELECT attachment_id || '|' || confirmed FROM runner_native_attachments ORDER BY attachment_id;
            """);

        internal async Task<List<string>> ArchiveAsync() =>
            (await ReadAsync("SELECT name FROM sqlite_master WHERE name = 'runner_retired_native_attachments';")).Count == 0
            ? []
            : await ReadAsync("""
                SELECT attachment_id || '|' || confirmed || '|' || (length(retired_utc) > 0)
                FROM runner_retired_native_attachments ORDER BY attachment_id;
                """);

        private Task<bool> InvokeAsync(MethodInfo method, object?[] arguments)
        {
            var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(_folder.FullName, "workspaces"),
                ["PHASEA_NODE_ID"] = "attempt-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_METADATA_DB_PATH"] = Path.Combine(_folder.FullName, "metadata.sqlite3"),
            });
            return Assert.IsAssignableFrom<Task<bool>>(method.Invoke(new PhaseAMetadataStore(ConnectionString, options), arguments));
        }

        private static MethodInfo? Find(string method, Type[] parameters) =>
            typeof(PhaseAMetadataStore).GetMethod(method, BindingFlags.Instance | BindingFlags.NonPublic, parameters);

        private async Task ExecuteAsync(string sql)
        {
            await using var connection = new SqliteConnection(ConnectionString);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            await command.ExecuteNonQueryAsync();
        }

        private async Task<List<string>> ReadAsync(string sql)
        {
            await using var connection = new SqliteConnection(ConnectionString);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            await using var reader = await command.ExecuteReaderAsync();
            var rows = new List<string>();
            while (await reader.ReadAsync()) rows.Add(reader.GetString(0));
            return rows;
        }

        public void Dispose() => _folder.Delete(recursive: true);
    }
}
