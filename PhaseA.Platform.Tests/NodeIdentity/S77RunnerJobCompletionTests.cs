using System.Diagnostics;
using PhaseA.Platform.Security;
using Xunit;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S77RunnerJobCompletionTests
{
    [Fact]
    public async Task ConfirmsOnlyVerifiedOwnedJobCompletion()
    {
        Assert.True(OperatingSystem.IsWindows(), "This case requires the Windows Job Object API.");
        var descriptor = new RunnerIsolationDescriptor(
            "s77-local-user", "s77-owned-job", "current-user", Path.GetTempPath(),
            LowPrivilegeRequired: false, JobObjectRequired: true, NtfsAclRequired: false);
        using var noJob = RunnerIsolationPolicy.CreateProcessIsolation(descriptor);
        Assert.False(noJob.HasVerifiedNoActiveProcesses());

        var start = new ProcessStartInfo(
            Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"))
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true
        };
        foreach (var argument in new[] { "-NoProfile", "-NonInteractive", "-Command",
            "[Console]::WriteLine('ready'); [void][Console]::ReadLine()" })
        {
            start.ArgumentList.Add(argument);
        }

        using var child = Process.Start(start) ?? throw new InvalidOperationException("Owned fixture could not start.");
        using var job = RunnerIsolationPolicy.CreateProcessIsolation(descriptor);
        try
        {
            Assert.Equal("ready", await child.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(10)));
            job.AttachProcess(child);
            Assert.False(await Task.Run(job.HasVerifiedNoActiveProcesses).WaitAsync(TimeSpan.FromSeconds(4)));
            Assert.False(child.HasExited, "The fixture must still be held for the active-job observation.");

            var verificationEntered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var verification = Task.Factory.StartNew(() =>
            {
                verificationEntered.SetResult();
                return job.HasVerifiedNoActiveProcesses();
            }, CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);

            await verificationEntered.Task.WaitAsync(TimeSpan.FromSeconds(4));
            await Task.Delay(TimeSpan.FromMilliseconds(100));
            await child.StandardInput.WriteLineAsync("exit");
            child.StandardInput.Close();
            await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(10));
            Assert.Equal(0, child.ExitCode);
            var observed = await verification.WaitAsync(TimeSpan.FromSeconds(4));

            // Check that the process used our private job, even on hosts that can fall back to an inherited job.
            Assert.True(job.HasVerifiedNoActiveProcesses(), "The fixture never supplied an empty private job.");
            Assert.True(observed, "S77_VERIFIED_OWNED_JOB_COMPLETION_REQUIRED: the verification did not observe ordinary owned exit.");
        }
        finally
        {
            if (!child.HasExited)
            {
                child.Kill();
                await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(10));
            }
        }
    }
}
