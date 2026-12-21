using System.Collections;
using System.Diagnostics;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: a startup observation cannot dispose of an unproved commitment.
public sealed class S30StartupOwnedCleanupSelectionTests(ITestOutputHelper output)
{
    private const string Node = "cleanup-node";
    private const string FirstTuple = "cleanup-node|cleanup-project-one|cleanup-run-one|7|job-one";
    private const string SecondTuple = "cleanup-node|cleanup-project-two|cleanup-run-two|11|job-two";
    private static readonly MethodInfo? SelectCleanup = typeof(PhaseAMetadataStore).GetMethod(
        "ReadVerifiedStartupRunnerCleanupAsync", BindingFlags.Instance | BindingFlags.NonPublic);
    private static readonly MethodInfo Allocate = typeof(RunnerIsolationHandle).GetMethod(
        "NewAttachmentIdentity", BindingFlags.Static | BindingFlags.NonPublic)!;
    private static readonly MethodInfo Bind = typeof(RunnerIsolationHandle).GetMethod(
        "TryAttachRecoverableProcess", BindingFlags.Instance | BindingFlags.NonPublic)!;
    private static readonly MethodInfo Count = typeof(RunnerIsolationHandle).GetMethod(
        "ReadOwnedJobActiveProcessCount", BindingFlags.Static | BindingFlags.NonPublic)!;

    [Fact]
    public Task CoversAllRunningAndLockedWork() => ObserveAsync(async fixture =>
    {
        if (SelectCleanup is null) return false;
        var selected = await fixture.ReadAsync(_ => 0);
        if (selected is null || !selected.SequenceEqual(new[] { FirstTuple, SecondTuple })) return false;
        await fixture.ExecuteAsync("DELETE FROM runner_locks WHERE run_id='cleanup-run-two';");
        var unmatchedRun = await fixture.ReadAsync(_ => 0) is null;
        await fixture.ExecuteAsync("""
            INSERT INTO runner_locks (project_id,run_id,acquired_utc)
            VALUES ('cleanup-project-two','cleanup-run-two','2026-12-05');
            UPDATE runs SET status='failed' WHERE id='cleanup-run-two';
            """);
        var unmatchedLock = await fixture.ReadAsync(_ => 0) is null;
        return unmatchedRun && unmatchedLock;
    });

    [Fact]
    public Task IgnoresUnconfirmedOrStaleAttachment() => ObserveAsync(async fixture =>
    {
        if (SelectCleanup is null) return false;
        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET confirmed=0 WHERE run_id='cleanup-run-two';");
        var pending = await fixture.ReadAsync(_ => 0) is null;
        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET confirmed=1,fence=10 WHERE run_id='cleanup-run-two';");
        var stale = await fixture.ReadAsync(_ => 0) is null;
        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET fence=11,node_id='other-node' WHERE run_id='cleanup-run-two';");
        var wrongNode = await fixture.ReadAsync(_ => 0) is null;
        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET node_id='cleanup-node',project_id='cleanup-project-one' WHERE run_id='cleanup-run-two';");
        var wrongProject = await fixture.ReadAsync(_ => 0) is null;
        await fixture.ExecuteAsync("DELETE FROM runner_native_attachments WHERE run_id='cleanup-run-two';");
        var missing = await fixture.ReadAsync(_ => 0) is null;
        await fixture.ExecuteAsync("""
            INSERT INTO runner_native_attachments (run_id,project_id,node_id,fence,attachment_id,confirmed)
            VALUES ('cleanup-run-two','cleanup-project-two','cleanup-node',11,'job-two',1);
            """);
        var observed = new List<string>();
        var exact = await fixture.ReadAsync(identity => { observed.Add(identity); return 0; });
        return pending && stale && wrongNode && wrongProject && missing && exact?.Count == 2 &&
            observed.Order(StringComparer.Ordinal).SequenceEqual(new[] { "job-one", "job-two" });
    });

    [Fact]
    public Task UsesExactNativeZero() => ObserveAsync(async fixture =>
    {
        if (SelectCleanup is null) return false;
        await fixture.ExecuteAsync("""
            DELETE FROM runner_native_attachments WHERE run_id='cleanup-run-two';
            DELETE FROM runner_locks WHERE run_id='cleanup-run-two';
            UPDATE runs SET status='failed' WHERE id='cleanup-run-two';
            """);
        using var child = new OwnedChild();
        using var owned = RunnerIsolationPolicy.CreateProcessIsolation(new RunnerIsolationDescriptor(
            "cleanup-account", "cleanup-project-one", "", "", false, true, false));
        var identity = (string)Allocate.Invoke(null, null)!;
        if (!(bool)Bind.Invoke(owned, [child.Process, identity])!) return false;
        await fixture.ExecuteAsync("UPDATE runner_native_attachments SET attachment_id=$identity;", identity);
        var live = Count.Invoke(null, [identity]) is uint amount && amount == 1 && await fixture.ReadAsync() is null;
        child.Finish();
        if (!SpinWait.SpinUntil(() => Count.Invoke(null, [identity]) is uint current && current == 0, TimeSpan.FromSeconds(2))) return false;
        var observedEmpty = await fixture.ReadAsync();
        owned.Dispose();
        return live && observedEmpty?.SequenceEqual(new[] { $"cleanup-node|cleanup-project-one|cleanup-run-one|7|{identity}" }) == true &&
            await fixture.ReadAsync() is null;
    });

    [Fact]
    public Task RejectsMissingJobOrRetiredAttempt() => ObserveAsync(async fixture =>
    {
        if (SelectCleanup is null) return false;
        var noNamedObject = await fixture.ReadAsync() is null;
        await fixture.ExecuteAsync("""
            INSERT INTO runner_retired_native_attachments (attachment_id,run_id,project_id,node_id,fence,confirmed,retired_utc)
            SELECT attachment_id,run_id,project_id,node_id,fence,confirmed,'2026-12-05'
            FROM runner_native_attachments WHERE run_id='cleanup-run-two';
            DELETE FROM runner_native_attachments WHERE run_id='cleanup-run-two';
            """);
        var calls = new List<string>();
        var historyOnly = await fixture.ReadAsync(identity => { calls.Add(identity); return 0; }) is null;
        return noNamedObject && historyOnly && !calls.Contains("job-two");
    });

    [Fact]
    public Task RequiresEveryDirtyCommitment() => ObserveAsync(async fixture =>
    {
        if (SelectCleanup is null) return false;
        var both = await fixture.ReadAsync(_ => 0);
        var secondIsLive = await fixture.ReadAsync(identity => identity == "job-one" ? 0u : 1u);
        var secondUnavailable = await fixture.ReadAsync(identity => identity == "job-one" ? 0u : null);
        return both?.SequenceEqual(new[] { FirstTuple, SecondTuple }) == true && secondIsLive is null && secondUnavailable is null;
    });

    [Fact]
    public Task PreservesReadonlyState() => ObserveAsync(async fixture =>
    {
        if (SelectCleanup is null) return false;
        var before = fixture.DatabaseHash();
        var known = await fixture.ReadAsync(_ => 0);
        var unavailable = await fixture.ReadAsync(_ => null);
        return known?.Count == 2 && unavailable is null && before.SequenceEqual(fixture.DatabaseHash());
    });

    private async Task ObserveAsync(Func<Fixture, Task<bool>> check)
    {
        Assert.True(OperatingSystem.IsWindows());
        using var fixture = new Fixture();
        await fixture.InitializeAsync();
        output.WriteLine("S206_S30_STARTUP_CLEANUP:" + JsonSerializer.Serialize(new { satisfied = await check(fixture) }));
    }

    private sealed class Fixture : IDisposable
    {
        private readonly DirectoryInfo _folder = Directory.CreateTempSubdirectory("s206-s30-startup-cleanup-");
        private string DataFile => Path.Combine(_folder.FullName, "metadata.sqlite3");
        private string Connection => new SqliteConnectionStringBuilder { DataSource = DataFile, Pooling = false }.ToString();
        internal byte[] DatabaseHash() => SHA256.HashData(File.ReadAllBytes(DataFile));

        internal async Task InitializeAsync()
        {
            await SqliteMetadataSchema.InitializeAsync(Connection);
            await ExecuteAsync("""
                INSERT INTO node_binding (singleton_key,node_id,binding_version,initialization_scope,scheduler_clean_shutdown)
                VALUES (1,'cleanup-node',1,'single_node_test',0);
                INSERT INTO accounts (id,username,created_utc,home_node_id)
                VALUES ('cleanup-account','cleanup-fixture','2026-12-05','cleanup-node');
                INSERT INTO projects (id,account_id,name,game_name,game_type_source,template_rule_id,created_utc,node_id)
                VALUES ('cleanup-project-one','cleanup-account','First','First','manual','fixture','2026-12-05','cleanup-node'),
                       ('cleanup-project-two','cleanup-account','Second','Second','manual','fixture','2026-12-05','cleanup-node');
                INSERT INTO runs (id,project_id,run_type,status,created_utc)
                VALUES ('cleanup-run-one','cleanup-project-one','fixture','running','2026-12-05'),
                       ('cleanup-run-two','cleanup-project-two','fixture','running','2026-12-05');
                INSERT INTO runner_locks (project_id,run_id,acquired_utc)
                VALUES ('cleanup-project-one','cleanup-run-one','2026-12-05'),('cleanup-project-two','cleanup-run-two','2026-12-05');
                INSERT INTO runner_leases (lease_id,account_id,project_id,fence)
                VALUES ('cleanup-run-one','cleanup-account','cleanup-project-one',7),
                       ('cleanup-run-two','cleanup-account','cleanup-project-two',11);
                INSERT INTO runner_native_attachments (run_id,project_id,node_id,fence,attachment_id,confirmed)
                VALUES ('cleanup-run-one','cleanup-project-one','cleanup-node',7,'job-one',1),
                       ('cleanup-run-two','cleanup-project-two','cleanup-node',11,'job-two',1);
                """);
        }

        internal async Task<List<string>?> ReadAsync(Func<string, uint?>? observe = null)
        {
            var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(_folder.FullName, "workspaces"),
                ["PHASEA_NODE_ID"] = Node,
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_METADATA_DB_PATH"] = DataFile,
            });
            var store = new PhaseAMetadataStore(Connection, options);
            var task = (Task)SelectCleanup!.Invoke(store, [observe, CancellationToken.None])!;
            await task;
            var rows = task.GetType().GetProperty("Result")!.GetValue(task) as IEnumerable;
            return rows?.Cast<object>().Select(row => string.Join("|",
                new[] { "NodeId", "ProjectId", "RunId", "Fence", "AttachmentId" }.Select(key =>
                    row.GetType().GetProperty(key)!.GetValue(row)))).ToList();
        }

        internal async Task ExecuteAsync(string sql, string? identity = null)
        {
            await using var connection = new SqliteConnection(Connection);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            if (identity is not null) command.Parameters.AddWithValue("$identity", identity);
            await command.ExecuteNonQueryAsync();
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
