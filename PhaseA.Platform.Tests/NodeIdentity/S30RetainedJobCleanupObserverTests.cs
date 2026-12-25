using System.Diagnostics;
using System.Reflection;
using System.Text.Json;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: only captured, private, same-account test Jobs.
public sealed class S30RetainedJobCleanupObserverTests(ITestOutputHelper output)
{
    private static readonly Type IsolationType = typeof(RunnerIsolationHandle);
    private static readonly MethodInfo? Retain = IsolationType.GetMethod(
        "TryRetainEnrolledJobForCleanup", BindingFlags.Static | BindingFlags.NonPublic);
    private static readonly MethodInfo Allocate = IsolationType.GetMethod(
        "NewAttachmentIdentity", BindingFlags.Static | BindingFlags.NonPublic)!;
    private static readonly MethodInfo Attach = IsolationType.GetMethod(
        "TryAttachRecoverableProcess", BindingFlags.Instance | BindingFlags.NonPublic)!;

    [Fact]
    public void RetainsExactJobOrRefuses() => Observe(() =>
    {
        using var scheduler = new TestChild();
        using var job = new TestJob();
        using var retained = RetainJob(job.Identity, scheduler.Process, job.Runner.Process);
        using var unavailable = RetainJob(AllocateIdentity(), scheduler.Process, job.Runner.Process);
        using var malformed = RetainJob("unbound", scheduler.Process, job.Runner.Process);
        return retained is not null && Active(retained) is >= 1 && unavailable is null && malformed is null;
    });

    [Fact]
    public void RetainsIndependentJobs() => Observe(() =>
    {
        using var scheduler = new TestChild();
        using var first = new TestJob();
        using var second = new TestJob();
        using var firstRetained = RetainJob(first.Identity, scheduler.Process, first.Runner.Process);
        using var secondRetained = RetainJob(second.Identity, scheduler.Process, second.Runner.Process);
        if (firstRetained is null || secondRetained is null) return false;
        scheduler.Stop();
        first.ReleaseOriginal();
        second.ReleaseOriginal();
        return TryCleanup(firstRetained) && first.Runner.WaitForExit() && Active(firstRetained) == 0 &&
            !second.Runner.Process.HasExited && Active(secondRetained) is >= 1 &&
            TryCleanup(secondRetained) && second.Runner.WaitForExit() && Active(secondRetained) == 0;
    });

    [Fact]
    public void RefusesUnboundSelector() => Observe(() =>
    {
        using var scheduler = new TestChild();
        using var first = new TestJob();
        using var second = new TestJob();
        using var selected = RetainJob(first.Identity, scheduler.Process, second.Runner.Process);
        using var missingRunner = RetainJob(first.Identity, scheduler.Process, null);
        return selected is null && missingRunner is null && !first.Runner.Process.HasExited && !second.Runner.Process.HasExited;
    });

    [Fact]
    public void RequiresExactSchedulerExit() => Observe(() =>
    {
        using var scheduler = new TestChild();
        using var unrelated = new TestChild();
        using var job = new TestJob();
        using var retained = RetainJob(job.Identity, scheduler.Process, job.Runner.Process);
        if (retained is null) return false;
        unrelated.Stop();
        if (TryCleanup(retained) || job.Runner.Process.HasExited || Active(retained) is not >= 1) return false;
        scheduler.Stop();
        job.ReleaseOriginal();
        return TryCleanup(retained) && Active(retained) == 0 && job.Runner.WaitForExit();
    });

    [Fact]
    public void ChecksZeroAfterTermination() => Observe(() =>
    {
        using var scheduler = new TestChild();
        using var job = new TestJob();
        using var retained = RetainJob(job.Identity, scheduler.Process, job.Runner.Process);
        if (retained is null || Active(retained) is not >= 1 || TryCleanup(retained)) return false;
        scheduler.Stop();
        job.ReleaseOriginal();
        var observedZero = TryCleanup(retained) && Active(retained) == 0 && job.Runner.WaitForExit();
        retained.Dispose();
        return observedZero && Active(retained) is null && !TryCleanup(retained);
    });

    [Fact]
    public void ReleasesOnlyItsHandle() => Observe(() =>
    {
        using var scheduler = new TestChild();
        using var job = new TestJob();
        using var retained = RetainJob(job.Identity, scheduler.Process, job.Runner.Process);
        if (retained is null || Active(retained) is not >= 1) return false;
        retained.Dispose();
        if (Active(retained) is not null || job.Runner.Process.HasExited) return false;
        job.ReleaseOriginal();
        return job.Runner.WaitForExit();
    });

    private void Observe(Func<bool> check)
    {
        Assert.True(OperatingSystem.IsWindows());
        output.WriteLine("S206_S30_RETAINED_CLEANUP:" + JsonSerializer.Serialize(new { satisfied = Retain is not null && check() }));
    }

    private static string AllocateIdentity() => (string)Allocate.Invoke(null, null)!;
    private static IDisposable? RetainJob(string id, Process scheduler, Process? runner) =>
        (IDisposable?)Retain!.Invoke(null, [id, scheduler, runner]);
    private static uint? Active(IDisposable observer) =>
        (uint?)observer.GetType().GetMethod("ReadActiveProcessCount", BindingFlags.Instance | BindingFlags.NonPublic)!.Invoke(observer, null);
    private static bool TryCleanup(IDisposable observer) =>
        (bool)observer.GetType().GetMethod("TryStopAfterSchedulerExit", BindingFlags.Instance | BindingFlags.NonPublic)!.Invoke(observer, null)!;

    private sealed class TestJob : IDisposable
    {
        private readonly RunnerIsolationHandle _handle = RunnerIsolationPolicy.CreateProcessIsolation(
            new RunnerIsolationDescriptor("retention-local", "retention-project", "", "", false, true, false));

        internal TestJob()
        {
            Runner = new TestChild();
            try
            {
                if (!(bool)Attach.Invoke(_handle, [Runner.Process, Identity])!)
                    throw new InvalidOperationException("The private disposable Runner was not assigned to its own Job.");
            }
            catch
            {
                _handle.Dispose();
                Runner.Dispose();
                throw;
            }
        }

        internal string Identity { get; } = AllocateIdentity();
        internal TestChild Runner { get; }
        internal void ReleaseOriginal() => _handle.Dispose();
        public void Dispose()
        {
            _handle.Dispose();
            Runner.Dispose();
        }
    }

    private sealed class TestChild : IDisposable
    {
        internal Process Process { get; } = Start();

        private static Process Start()
        {
            var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"))
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true,
            };
            foreach (var argument in new[] { "/d", "/q", "/c", "pause" }) start.ArgumentList.Add(argument);
            return Process.Start(start) ?? throw new InvalidOperationException("The disposable process did not start.");
        }

        internal bool WaitForExit() => Process.WaitForExit(5000);

        internal void Stop()
        {
            if (!Process.HasExited) Process.Kill();
            if (!WaitForExit()) throw new TimeoutException("The exact disposable process did not exit.");
        }

        public void Dispose()
        {
            try { Stop(); }
            finally { Process.Dispose(); }
        }
    }
}
