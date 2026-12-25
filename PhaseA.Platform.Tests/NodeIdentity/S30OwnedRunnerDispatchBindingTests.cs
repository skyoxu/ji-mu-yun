using System.Diagnostics;
using System.Reflection;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: protected local SQLite plus disposable same-account children.
public sealed class S30OwnedRunnerDispatchBindingTests(ITestOutputHelper output)
{
    private const string Run = "dispatch-run";
    private const string Project = "dispatch-project";
    private const string Commitment = "dispatch-node|dispatch-project|dispatch-run|19";
    private static readonly MethodInfo? Prepare = Find(typeof(PhaseAMetadataStore), "TryPrepareOwnedRunnerDispatchAsync", BindingFlags.Instance);
    private static readonly MethodInfo? Bind = Find(typeof(HostedProcessRunner), "AttachAndResumeOwnedRunnerAsync", BindingFlags.Static);
    private static readonly MethodInfo? Cleanup = Find(typeof(HostedProcessRunner), "VerifyAndRetireOwnedRunnerAsync", BindingFlags.Static);
    private static readonly MethodInfo? AttachNative = Find(typeof(RunnerIsolationHandle), "TryAttachRecoverableProcess", BindingFlags.Instance);
    private static readonly MethodInfo? ObserveNative = Find(typeof(RunnerIsolationHandle), "ReadOwnedJobActiveProcessCount", BindingFlags.Static);

    [Fact]
    public Task ResolvesCurrentCommitment() => ObserveAsync(async fixture =>
    {
        if (Prepare is null) return false;
        var binding = await fixture.PrepareAsync();
        if (binding is null) return false;
        var rows = await fixture.CurrentAsync();
        return Guid.TryParseExact(Attachment(binding), "N", out _) &&
            rows.SequenceEqual(new[] { Commitment + "|" + Attachment(binding) + "|0" });
    });

    [Fact]
    public Task RefusesMismatchedCommitments() => ObserveAsync(async fixture =>
    {
        if (Prepare is null) return false;
        var wrong = await fixture.PrepareAsync(project: "uninvolved-project") is null;
        var missing = await fixture.PrepareAsync(run: "missing-run") is null;
        await fixture.ExecuteAsync("""
            INSERT INTO runner_leases (lease_id, project_id, account_id, fence)
            VALUES ('newer-lease', 'dispatch-project', 'dispatch-account', 20);
            """);
        var stale = await fixture.PrepareAsync() is null;
        await fixture.ExecuteAsync("""
            DELETE FROM runner_leases WHERE lease_id='newer-lease';
            UPDATE node_binding SET node_id='new-node' WHERE singleton_key=1;
            """);
        var changed = await fixture.PrepareAsync() is null;
        return wrong && missing && stale && changed && (await fixture.CurrentAsync()).Count == 0;
    });

    [Fact]
    public Task PreparesAndConfirmsBeforeRelease() => ObserveAsync(async fixture =>
    {
        if (Prepare is null || Bind is null || AttachNative is null || ObserveNative is null) return false;
        using var child = new OwnedChild();
        using var handle = NewJob();
        var binding = await fixture.PrepareAsync();
        if (binding is null) return false;
        var proof = Attachment(binding);
        var observedPrepare = false;
        var releaseObserved = false;
        var confirmed = await BindAsync(binding, identity =>
        {
            observedPrepare = identity == proof && fixture.CurrentAsync().GetAwaiter().GetResult()
                .SequenceEqual(new[] { Commitment + "|" + proof + "|0" });
            return Attach(handle, child.Process, identity!);
        }, () =>
        {
            releaseObserved = fixture.CurrentAsync().GetAwaiter().GetResult()
                .SequenceEqual(new[] { Commitment + "|" + proof + "|1" }) && Accounting(proof) == 1;
        });
        return confirmed && observedPrepare && releaseObserved;
    });

    [Fact]
    public Task NeverConfirmsMissingAttachment() => ObserveAsync(async fixture =>
    {
        if (Prepare is null || Bind is null) return false;
        var binding = await fixture.PrepareAsync();
        if (binding is null) return false;
        var failed = await Assert.ThrowsAsync<InvalidOperationException>(() => BindAsync(binding,
            _ => throw new InvalidOperationException("Owned assignment did not complete."),
            () => throw new TestReleaseException()));
        var inheritedResultUsed = false;
        var claimed = await BindAsync(binding, _ => false, () => inheritedResultUsed = true);
        return failed.Message == "Owned assignment did not complete." && inheritedResultUsed && !claimed &&
            (await fixture.CurrentAsync()).SequenceEqual(new[] { Commitment + "|" + Attachment(binding) + "|0" });
    });

    [Fact]
    public Task RetiresOnlyAfterOwnedJobIsEmpty() => ObserveAsync(async fixture =>
    {
        if (Prepare is null || Bind is null || Cleanup is null || AttachNative is null || ObserveNative is null) return false;
        using var child = new OwnedChild();
        using var handle = NewJob();
        var binding = await fixture.PrepareAsync();
        if (binding is null) return false;
        var confirmed = await BindAsync(binding, identity => Attach(handle, child.Process, identity!), () => { });
        var proof = Attachment(binding);
        var refusedLive = !await CleanAsync(handle, binding) && Accounting(proof) == 1;
        var refusedUnavailable = !await CleanAsync(null, binding);
        child.Finish();
        return confirmed && refusedLive && refusedUnavailable && await CleanAsync(handle, binding) &&
            (await fixture.ArchiveAsync()).SequenceEqual(new[] { Commitment + "|" + proof + "|1" }) &&
            await fixture.PrepareAsync() is not null;
    });

    [Fact]
    public Task PreservesNonrecoverablePath() => ObserveAsync(async fixture =>
    {
        var shell = Path.Combine(Environment.SystemDirectory, "cmd.exe");
        var runner = new HostedProcessRunner();
        var result = await runner.RunAsync(new HostedProcessCommand(shell, ["/d", "/q", "/c", "exit", "0"],
            fixture.WorkingDirectory, new Dictionary<string, string> { ["ATTACHMENT_ID"] = "untrusted-input" },
            RunId: Run, TotalTimeout: TimeSpan.FromSeconds(5)));
        return result.ExitCode == 0 && (await fixture.CurrentAsync()).Count == 0 && (await fixture.ArchiveAsync()).Count == 0;
    });

    private async Task ObserveAsync(Func<Fixture, Task<bool>> check)
    {
        Assert.True(OperatingSystem.IsWindows());
        using var fixture = new Fixture();
        await fixture.InitializeAsync();
        output.WriteLine("S206_S30_OWNED_DISPATCH:" + JsonSerializer.Serialize(new { satisfied = await check(fixture) }));
    }

    private sealed class TestReleaseException : Exception { }

    private static RunnerIsolationHandle NewJob() => RunnerIsolationPolicy.CreateProcessIsolation(
        new RunnerIsolationDescriptor("dispatch-account", Project, "", "", false, true, false));

    private static MethodInfo? Find(Type owner, string name, BindingFlags kind) =>
        owner.GetMethod(name, kind | BindingFlags.NonPublic);

    private static string Attachment(object binding) => (string)binding.GetType()
        .GetProperty("AttachmentId", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public)!.GetValue(binding)!;

    private static bool Attach(RunnerIsolationHandle handle, Process process, string identity) =>
        (bool)AttachNative!.Invoke(handle, [process, identity])!;

    private static uint? Accounting(string identity) => (uint?)ObserveNative!.Invoke(null, [identity]);

    private static Task<bool> BindAsync(object binding, Func<string?, bool> attach, Action release) =>
        (Task<bool>)Bind!.Invoke(null, [binding, attach, release, CancellationToken.None])!;

    private static Task<bool> CleanAsync(RunnerIsolationHandle? handle, object binding) =>
        (Task<bool>)Cleanup!.Invoke(null, [handle, binding])!;

    private sealed class Fixture : IDisposable
    {
        private readonly DirectoryInfo _folder = Directory.CreateTempSubdirectory("s206-s30-owned-dispatch-");
        internal string WorkingDirectory => _folder.FullName;
        private string Database => Path.Combine(WorkingDirectory, "metadata.sqlite3");
        private string Connection => new SqliteConnectionStringBuilder { DataSource = Database, Pooling = false }.ToString();

        internal async Task InitializeAsync()
        {
            await SqliteMetadataSchema.InitializeAsync(Connection);
            await ExecuteAsync("""
                INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
                VALUES (1, 'dispatch-node', 1, 'single_node_test', 0);
                INSERT INTO accounts (id, username, created_utc, home_node_id)
                VALUES ('dispatch-account', 'dispatch-fixture', '2026-12-05', 'dispatch-node');
                INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
                VALUES ('dispatch-project', 'dispatch-account', 'Fixture', 'Fixture', 'manual', 'fixture', '2026-12-05', 'dispatch-node');
                INSERT INTO runs (id, project_id, run_type, status, created_utc)
                VALUES ('dispatch-run', 'dispatch-project', 'fixture', 'running', '2026-12-05');
                INSERT INTO runner_locks (project_id, run_id, acquired_utc)
                VALUES ('dispatch-project', 'dispatch-run', '2026-12-05');
                INSERT INTO runner_leases (lease_id, account_id, project_id, fence)
                VALUES ('dispatch-run', 'dispatch-account', 'dispatch-project', 19);
                """);
        }

        internal async Task<object?> PrepareAsync(string project = Project, string run = Run)
        {
            var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(WorkingDirectory, "workspaces"),
                ["PHASEA_NODE_ID"] = "dispatch-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_METADATA_DB_PATH"] = Database,
            });
            var store = new PhaseAMetadataStore(Connection, options);
            var invocation = (Task)Prepare!.Invoke(store, [project, run, CancellationToken.None])!;
            await invocation;
            return invocation.GetType().GetProperty("Result")!.GetValue(invocation);
        }

        internal Task<List<string>> CurrentAsync() => ReadAsync("""
            SELECT node_id || '|' || project_id || '|' || run_id || '|' || fence || '|' || attachment_id || '|' || confirmed
            FROM runner_native_attachments ORDER BY run_id;
            """);

        internal Task<List<string>> ArchiveAsync() => ReadAsync("""
            SELECT node_id || '|' || project_id || '|' || run_id || '|' || fence || '|' || attachment_id || '|' || confirmed
            FROM runner_retired_native_attachments ORDER BY retired_utc;
            """);

        internal async Task ExecuteAsync(string sql)
        {
            await using var connection = new SqliteConnection(Connection);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            await command.ExecuteNonQueryAsync();
        }

        private async Task<List<string>> ReadAsync(string sql)
        {
            await using var connection = new SqliteConnection(Connection);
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

    private sealed class OwnedChild : IDisposable
    {
        internal Process Process { get; } = Start();

        private static Process Start()
        {
            var options = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"))
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true,
            };
            foreach (var argument in new[] { "/d", "/q", "/c", "pause" }) options.ArgumentList.Add(argument);
            return Process.Start(options) ?? throw new InvalidOperationException("The private disposable child did not start.");
        }

        internal void Finish()
        {
            Process.StandardInput.WriteLine();
            Process.StandardInput.Close();
            if (!Process.WaitForExit(5000)) throw new TimeoutException("The private disposable child did not exit.");
        }

        public void Dispose()
        {
            try
            {
                if (!Process.HasExited)
                {
                    Process.Kill();
                    if (!Process.WaitForExit(5000)) throw new TimeoutException("The private disposable child survived cleanup.");
                }
            }
            finally { Process.Dispose(); }
        }
    }
}
