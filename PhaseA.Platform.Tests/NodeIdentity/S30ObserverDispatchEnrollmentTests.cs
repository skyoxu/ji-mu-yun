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

public sealed class S30ObserverDispatchEnrollmentTests(ITestOutputHelper output)
{
    private const string OwnerFixtureVariable = "S206_S30_LOCAL_OBSERVER_FIXTURE";
    private const BindingFlags Static = BindingFlags.Static | BindingFlags.NonPublic;
    private const BindingFlags Instance = BindingFlags.Instance | BindingFlags.NonPublic;
    private static readonly Type? Observer = typeof(Program).Assembly.GetType(
        "PhaseA.Platform.Runs.RunnerJobCleanupObserver");
    private static string ProductExecutable => Path.ChangeExtension(typeof(Program).Assembly.Location, ".exe");

    [Fact]
    public Task PrivateObserverLifecycle() => Observe(async () =>
    {
        var program = Read("PhaseA.Platform/Program.cs");
        var acquired = program.IndexOf("Program.RetainSchedulerOwnership", StringComparison.Ordinal);
        var observerStarted = program.IndexOf("RunnerJobCleanupObserver.StartAsync", StringComparison.Ordinal);
        var admitted = program.IndexOf("schedulerWork = await Program.CompleteProductionStartupAsync", StringComparison.Ordinal);
        using var observer = await StartObserver();
        return observer is not null && Available(observer) && Child(observer).Id != Environment.ProcessId
            && acquired >= 0 && acquired < observerStarted && observerStarted < admitted;
    });

    [Fact]
    public Task PrivateObserverChannelScope() => Observe(async () =>
    {
        using var observer = await StartObserver();
        if (observer is null) return false;
        var program = Read("PhaseA.Platform/Program.cs");
        var hostedRunner = Read("PhaseA.Platform/Runs/HostedProcessRunner.cs");
        var channel = hostedRunner[hostedRunner.IndexOf("internal sealed class RunnerJobCleanupObserver", StringComparison.Ordinal)..];
        using var job = new TestJob();
        return await Enroll(observer, job) &&
            program.IndexOf("RunChildAsync", StringComparison.Ordinal) <
                program.IndexOf("WebApplication.CreateBuilder", StringComparison.Ordinal) &&
            channel.Contains("AnonymousPipe", StringComparison.Ordinal) &&
            channel.Contains("start.Environment.Clear()", StringComparison.Ordinal) &&
            !channel.Contains("PhaseAMetadataStore", StringComparison.Ordinal)
            && !channel.Contains("Microsoft.AspNetCore", StringComparison.Ordinal);
    });

    [Fact]
    public Task RequiresObserverAcknowledgement() => Observe(async () =>
    {
        var gate = typeof(HostedProcessRunner).GetMethod("ConfirmObservedAttachmentAndResumeAsync", Static);
        if (gate is null) return false;
        using var observer = await StartObserver() ?? throw new InvalidOperationException("Observer did not start.");
        using var job = new TestJob();
        using var directory = new TempFolder();
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(directory.Info.FullName, "fixture.db"),
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(directory.Info.FullName, "workspaces"),
            ["PHASEA_NODE_ID"] = "observer-node",
            ["PHASEA_NODE_SCOPE"] = "single_node_test",
            ["PHASEA_NODE_TOPOLOGY"] = "single_service",
            ["PHASEA_ENABLED_ROLES"] = "production",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
            ["PHASEA_SERVICE_STATE"] = "test",
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = options.MetadataDatabasePath, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeAsync(connection);
        var store = new PhaseAMetadataStore(connection, options);
        await using var database = new SqliteConnection(connection);
        await database.OpenAsync(deadline.Token);
        await using var command = database.CreateCommand();
        command.CommandText = """
            INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
            VALUES (1, 'observer-node', 1, 'single_node_test', 0);
            INSERT INTO accounts (id, username, created_utc, home_node_id)
            VALUES ('observer-account', 'observer-fixture', '2026-12-05', 'observer-node');
            INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
            VALUES ('observer-project', 'observer-account', 'Fixture', 'Fixture', 'manual', 'fixture', '2026-12-05', 'observer-node');
            INSERT INTO runs (id, project_id, run_type, status, created_utc)
            VALUES ('observer-run', 'observer-project', 'fixture', 'running', '2026-12-05');
            INSERT INTO runner_locks (project_id, run_id, acquired_utc)
            VALUES ('observer-project', 'observer-run', '2026-12-05');
            INSERT INTO runner_leases (lease_id, account_id, project_id, fence)
            VALUES ('observer-run', 'observer-account', 'observer-project', 19);
            INSERT INTO runner_native_attachments (node_id, project_id, run_id, fence, attachment_id, confirmed)
            VALUES ('observer-node', 'observer-project', 'observer-run', 19, $attachment, 0);
            """;
        command.Parameters.AddWithValue("$attachment", job.Identity);
        await command.ExecuteNonQueryAsync(deadline.Token);
        command.CommandText = "SELECT confirmed FROM runner_native_attachments;";
        var attachment = new OwnedRunnerDispatchAttachment(store, "observer-project", "observer-run", 19, job.Identity);
        var resumed = false;
        Task Confirm(Func<string, CancellationToken, Task<bool>> enroll, Action resume) =>
            (Task)gate.Invoke(null, [attachment, enroll, resume, deadline.Token])!;

        await Assert.ThrowsAsync<InvalidOperationException>(() => Confirm((_, _) => Task.FromResult(false), () => resumed = true));
        if (resumed || (long)(await command.ExecuteScalarAsync(deadline.Token))! != 0) return false;
        await Confirm((id, _) => id == job.Identity ? Enroll(observer, job) : Task.FromResult(false),
            () => resumed = (long)command.ExecuteScalar()! == 1);
        return resumed && !job.Process.HasExited;
    });

    [Fact]
    public Task OrdinaryDispatchDoesNotEnroll() => Observe(async () =>
    {
        using var work = new TempFolder();
        var executable = Path.Combine(Environment.SystemDirectory, "cmd.exe");
        var runner = new HostedProcessRunner();
        var result = await runner.RunAsync(new HostedProcessCommand(executable, ["/d", "/q", "/c", "exit", "0"],
            work.Info.FullName, new Dictionary<string, string>(), TotalTimeout: TimeSpan.FromSeconds(5)));
        return result.ExitCode == 0;
    });

    [Fact]
    public Task VerifiedFinishReleasesExactHandle() => Observe(async () =>
    {
        using var observer = await StartObserver();
        if (observer is null) return false;
        using var first = new TestJob();
        using var second = new TestJob();
        var enrolled = await Enroll(observer, first) && await Enroll(observer, second);
        if (!enrolled || await Release(observer, first.Identity)) return false;
        first.Stop();
        var observedEmpty = first.HasVerifiedEmpty();
        var released = observedEmpty && await Release(observer, first.Identity);
        first.ReleaseOriginal();
        var retiredCount = Count(first.Identity);
        var untouchedCount = Count(second.Identity);
        output.WriteLine("S206_S30_RELEASE_DIAGNOSTIC:" + JsonSerializer.Serialize(new
        {
            observedEmpty, released, retiredCount, untouchedCount, untouchedExited = second.Process.HasExited,
        }));
        return released && retiredCount is null && untouchedCount is > 0 && !second.Process.HasExited;
    });

    [Fact]
    public Task ObserverCleansAfterOwnerExit() => Observe(() => CheckOwnerExitAsync(false));

    [Fact]
    public Task VerifiedJobsSurviveForHandoff() => Observe(() => CheckOwnerExitAsync(true));

    [Fact]
    public Task ObserverLossKeepsOwnedCleanup() => Observe(async () =>
    {
        using var observer = await StartObserver();
        if (observer is null) return false;
        using var first = new TestJob();
        using var second = new TestJob();
        if (!await Enroll(observer, first)) return false;
        var child = Child(observer);
        child.Kill();
        await child.WaitForExitAsync();
        var remaining = !first.Process.HasExited && Count(first.Identity) is > 0;
        var refused = !Available(observer) && !await Enroll(observer, second);
        first.Stop();
        return remaining && refused && first.HasVerifiedEmpty();
    });

    [Fact]
    public async Task DisposableOwnerActor()
    {
        var root = Environment.GetEnvironmentVariable(OwnerFixtureVariable);
        if (string.IsNullOrEmpty(root)) return;
        var scope = new DirectoryInfo(root);
        Assert.Equal(Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar), scope.Parent!.FullName,
            ignoreCase: true);
        Assert.StartsWith("s206-s30-observer-", scope.Name);
        using var observer = await StartObserver() ?? throw new InvalidOperationException("Observer did not start.");
        using var first = new TestJob();
        using var second = new TestJob();
        Assert.True(await Enroll(observer, first) && await Enroll(observer, second));
        using var owner = Process.GetCurrentProcess();
        var child = Child(observer);
        var record = new OwnerProof(owner.Id, owner.StartTime.ToUniversalTime().Ticks, first.Identity, second.Identity,
            first.Process.Id, second.Process.Id, child.Id);
        var partial = Path.Combine(root, "owner.partial");
        await File.WriteAllTextAsync(partial, JsonSerializer.Serialize(record));
        File.Move(partial, Path.Combine(root, "owner.json"));
        using var duration = new CancellationTokenSource(TimeSpan.FromSeconds(25));
        while (!File.Exists(Path.Combine(root, "exit")))
            await Task.Delay(30, duration.Token);
        Environment.Exit(0); // Model abrupt shutdown of this disposable test owner; no service or registration is involved.
    }

    private async Task<bool> CheckOwnerExitAsync(bool verifyHandoff)
    {
        if (Observer is null) return false;
        using var folder = new TempFolder();
        var root = folder.Info.FullName;
        var path = typeof(S30ObserverDispatchEnrollmentTests).Assembly.Location;
        var launch = new ProcessStartInfo("dotnet") { UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true };
        foreach (var argument in new[] { "vstest", path,
            "--TestCaseFilter:FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.DisposableOwnerActor" })
            launch.ArgumentList.Add(argument);
        launch.Environment[OwnerFixtureVariable] = root;
        using var actor = Process.Start(launch) ?? throw new InvalidOperationException("Could not start disposable test owner.");
        var actorStdout = actor.StandardOutput.ReadToEndAsync();
        var actorStderr = actor.StandardError.ReadToEndAsync();
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var file = Path.Combine(root, "owner.json");
        try
        {
            while (!File.Exists(file) && !actor.HasExited)
                await Task.Delay(30, deadline.Token);
            if (!File.Exists(file))
                throw new InvalidOperationException("Disposable owner did not publish proof: " +
                    await actorStdout.WaitAsync(deadline.Token) + await actorStderr.WaitAsync(deadline.Token));

            var proof = JsonSerializer.Deserialize<OwnerProof>(await File.ReadAllTextAsync(file, deadline.Token))!;
            using var owner = Process.GetProcessById(proof.Owner);
            using var first = Process.GetProcessById(proof.FirstRunner);
            using var second = Process.GetProcessById(proof.SecondRunner);
            using var unrelated = new TestJob();
            var firstActive = Count(proof.FirstJob);
            var secondActive = Count(proof.SecondJob);
            var bound = owner.StartTime.ToUniversalTime().Ticks == proof.OwnerStarted &&
                proof.FirstJob != proof.SecondJob && firstActive is > 0 && secondActive is > 0 &&
                !first.HasExited && !second.HasExited;
            File.WriteAllText(Path.Combine(root, "exit"), "");
            await owner.WaitForExitAsync(deadline.Token);
            await first.WaitForExitAsync(deadline.Token);
            await second.WaitForExitAsync(deadline.Token);
            var limit = Stopwatch.StartNew();
            while ((Count(proof.FirstJob) != 0 || Count(proof.SecondJob) != 0) && limit.Elapsed < TimeSpan.FromSeconds(5))
                await Task.Delay(30, deadline.Token);
            var firstEmpty = Count(proof.FirstJob);
            var secondEmpty = Count(proof.SecondJob);
            var unrelatedPreserved = !unrelated.Process.HasExited && Count(unrelated.Identity) is > 0;
            var exactCleanup = bound && firstEmpty == 0 && secondEmpty == 0 && unrelatedPreserved;
            if (verifyHandoff) await Task.Delay(100, deadline.Token);
            var firstRetained = Count(proof.FirstJob);
            var secondRetained = Count(proof.SecondJob);
            var missing = Count(RunnerIsolationHandle.NewAttachmentIdentity());
            output.WriteLine("S206_S30_HANDOFF_DIAGNOSTIC:" + JsonSerializer.Serialize(new
            {
                bound, firstActive, secondActive, firstEmpty, secondEmpty, unrelatedPreserved, firstRetained, secondRetained, missing,
                observerPid = proof.CleanupObserver, testDriverExited = actor.HasExited,
            }));
            return exactCleanup && (!verifyHandoff || (firstRetained == 0 && secondRetained == 0 && missing is null));
        }
        finally
        {
            if (!File.Exists(Path.Combine(root, "exit")))
                File.WriteAllText(Path.Combine(root, "exit"), "");
            if (!actor.HasExited && !actor.WaitForExit(5000))
            {
                actor.Kill(entireProcessTree: true);
                actor.WaitForExit(5000);
            }
        }
    }

    private sealed record OwnerProof(int Owner, long OwnerStarted, string FirstJob, string SecondJob, int FirstRunner, int SecondRunner, int CleanupObserver);

    private async Task Observe(Func<Task<bool>> check)
    {
        Assert.True(OperatingSystem.IsWindows());
        output.WriteLine("S206_S30_OBSERVER_ENROLLMENT:" + JsonSerializer.Serialize(new { satisfied = await check() }));
    }

    private static async Task<IDisposable?> StartObserver()
    {
        if (Observer is null) return null;
        var method = Observer.GetMethod("StartAsync", Static)!;
        var task = (Task)method.Invoke(null, [ProductExecutable, CancellationToken.None])!;
        await task;
        return (IDisposable?)task.GetType().GetProperty("Result")!.GetValue(task);
    }

    private static Process Child(IDisposable observer) => (Process)Observer!.GetField("_child", Instance)!.GetValue(observer)!;
    private static bool Available(IDisposable observer) => (bool)Observer!.GetProperty("IsAvailable", Instance)!.GetValue(observer)!;
    private static Task<bool> Enroll(IDisposable observer, TestJob job) =>
        (Task<bool>)Observer!.GetMethod("EnrollAsync", Instance)!.Invoke(observer, [job.Identity, job.Process, CancellationToken.None])!;
    private static Task<bool> Release(IDisposable observer, string job) =>
        (Task<bool>)Observer!.GetMethod("ReleaseAsync", Instance)!.Invoke(observer, [job, CancellationToken.None])!;

    private static string Read(string file) => File.ReadAllText(Path.Combine(S206TestSupport.RepositoryRoot, file));
    private static uint? Count(string identity) => RunnerIsolationHandle.ReadOwnedJobActiveProcessCount(identity);

    private sealed class TestJob : IDisposable
    {
        private readonly RunnerIsolationHandle _job = RunnerIsolationPolicy.CreateProcessIsolation(
            new RunnerIsolationDescriptor("observer-local", "observer-project", "", "", false, true, false));

        internal TestJob()
        {
            var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"))
            { UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true };
            foreach (var arg in new[] { "/d", "/q", "/c", "pause" }) start.ArgumentList.Add(arg);
            Process = Process.Start(start) ?? throw new InvalidOperationException("The local test child could not start.");
            if (!_job.TryAttachRecoverableProcess(Process, Identity))
            {
                Dispose();
                throw new InvalidOperationException("The disposable test child did not enter its Job.");
            }
        }

        internal Process Process { get; }
        internal string Identity { get; } = RunnerIsolationHandle.NewAttachmentIdentity();
        internal void ReleaseOriginal() => _job.Dispose();
        internal bool HasVerifiedEmpty() => _job.HasVerifiedNoActiveProcesses();

        internal void Stop()
        {
            if (!Process.HasExited) Process.Kill();
            Assert.True(Process.WaitForExit(5000));
        }

        public void Dispose()
        {
            try { Stop(); }
            finally { _job.Dispose(); Process.Dispose(); }
        }
    }

    private sealed class TempFolder : IDisposable
    {
        internal DirectoryInfo Info { get; } = Directory.CreateTempSubdirectory("s206-s30-observer-");
        public void Dispose() => Info.Delete(recursive: true);
    }
}
