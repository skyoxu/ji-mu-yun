using System.ComponentModel;
using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.Json;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: only ordinary same-account test children and the jobs they own.
public sealed class S30PrivateJobAttachmentTests(ITestOutputHelper output)
{
    private static readonly Type HandleType = typeof(RunnerIsolationHandle);
    private static readonly MethodInfo? Allocate = HandleType.GetMethod("NewAttachmentIdentity", BindingFlags.Static | BindingFlags.NonPublic);
    private static readonly MethodInfo? Attach = HandleType.GetMethod("TryAttachRecoverableProcess", BindingFlags.Instance | BindingFlags.NonPublic);
    private static readonly MethodInfo? Account = HandleType.GetMethod("ReadOwnedJobActiveProcessCount", BindingFlags.Static | BindingFlags.NonPublic);
    private static readonly MethodInfo? Inherited = HandleType.GetMethod("AllowsInheritedContainment", BindingFlags.Static | BindingFlags.NonPublic);
    private static readonly FieldInfo JobField = HandleType.GetField("_job", BindingFlags.Instance | BindingFlags.NonPublic)!;

    [Fact]
    public void ProtectedLimits() => Observe(() =>
    {
        using var child = new OwnedChild();
        using var handle = NewHandle();
        var identity = NewIdentity();
        if (!TryAttach(handle, child.Process, identity)) return false;
        var job = GetJob(handle);
        if (!GetHandleInformation(job, out var flags) ||
            !QueryInformationJobObject(job, 9, out var limits, (uint)Marshal.SizeOf<ExtendedLimits>(), nint.Zero))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        var security = ReadJobSecurity(job);
        using var owner = WindowsIdentity.GetCurrent();
        return ReadAccounting(identity) == 1 && (flags & 1) == 0 &&
            (limits.Basic.Flags & 0x00002000) != 0 && (limits.Basic.Flags & 0x00001800) == 0 &&
            security.ControlFlags.HasFlag(ControlFlags.DiscretionaryAclProtected) &&
            security.DiscretionaryAcl is { Count: 1 } acl &&
            acl[0] is CommonAce { AceType: AceType.AccessAllowed } rule &&
            rule.SecurityIdentifier.Equals(owner.User);
    });

    [Fact]
    public void DistinctIdentities() => Observe(() =>
    {
        using var first = new OwnedChild();
        using var second = new OwnedChild();
        using var firstJob = NewHandle();
        using var secondJob = NewHandle();
        var firstIdentity = NewIdentity();
        var secondIdentity = NewIdentity();
        if (!TryAttach(firstJob, first.Process, firstIdentity) || !TryAttach(secondJob, second.Process, secondIdentity)) return false;
        if (!IsProcessInJob(first.Process.Handle, GetJob(firstJob), out var firstOwnJob) ||
            !IsProcessInJob(second.Process.Handle, GetJob(secondJob), out var secondOwnJob) ||
            !IsProcessInJob(first.Process.Handle, GetJob(secondJob), out var firstInSecondJob))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        return Guid.TryParseExact(firstIdentity, "N", out _) && Guid.TryParseExact(secondIdentity, "N", out _) &&
            firstIdentity != secondIdentity && firstOwnJob && secondOwnJob && !firstInSecondJob &&
            ReadAccounting(firstIdentity) == 1 && ReadAccounting(secondIdentity) == 1;
    });

    [Fact]
    public void ExactQueryAccounting() => Observe(() =>
    {
        using var child = new OwnedChild();
        using var handle = NewHandle();
        var identity = NewIdentity();
        if (!TryAttach(handle, child.Process, identity)) return false;
        var live = ReadAccounting(identity) == 1 && ReadAccounting(NewIdentity()) is null;
        child.Finish();
        var empty = SpinWait.SpinUntil(() => ReadAccounting(identity) == 0, TimeSpan.FromSeconds(2));
        handle.Dispose();
        return live && empty && ReadAccounting(identity) is null;
    });

    [Fact]
    public void RejectsUnownedOrUnattached() => Observe(() =>
    {
        using var child = new OwnedChild();
        using var other = new OwnedChild();
        using var existing = NewHandle();
        using var candidate = NewHandle();
        var identity = NewIdentity();
        if (!TryAttach(existing, child.Process, identity)) return false;
        var noAdoption = AttachRejected(candidate, other.Process, identity) && GetJob(candidate) == nint.Zero
            && ReadAccounting(identity) == 1;
        other.Finish();
        var failedIdentity = NewIdentity();
        var ordinaryAssignmentFailure = AttachRejected(candidate, other.Process, failedIdentity) &&
            GetJob(candidate) == nint.Zero && ReadAccounting(failedIdentity) is null;
        return noAdoption && ordinaryAssignmentFailure &&
            AllowsInherited(5, true) && !AllowsInherited(5, false) && !AllowsInherited(6, true);
    }, requiresInheritedDecision: true);

    [Fact]
    public void OwnedCleanup() => Observe(() =>
    {
        using var child = new OwnedChild();
        using var handle = NewHandle();
        var identity = NewIdentity();
        if (!TryAttach(handle, child.Process, identity) || ReadAccounting(identity) != 1) return false;
        handle.Dispose();
        return child.Process.WaitForExit(5000) && ReadAccounting(identity) is null;
    });

    private void Observe(Func<bool> check, bool requiresInheritedDecision = false)
    {
        Assert.True(OperatingSystem.IsWindows());
        var implemented = Allocate is not null && Attach is not null && Account is not null &&
            (!requiresInheritedDecision || Inherited is not null);
        output.WriteLine("S206_S30_PRIVATE_JOB:" + JsonSerializer.Serialize(new { satisfied = implemented && check() }));
    }

    private static RunnerIsolationHandle NewHandle() => RunnerIsolationPolicy.CreateProcessIsolation(
        new RunnerIsolationDescriptor("local-fixture-account", "local-fixture-project", "", "", false, true, false));

    private static string NewIdentity() => (string)Allocate!.Invoke(null, null)!;
    private static bool TryAttach(RunnerIsolationHandle handle, Process child, string identity) =>
        (bool)Attach!.Invoke(handle, [child, identity])!;
    private static uint? ReadAccounting(string identity) => (uint?)Account!.Invoke(null, [identity]);
    private static bool AllowsInherited(int error, bool alreadyInJob) =>
        (bool)Inherited!.Invoke(null, [error, alreadyInJob])!;
    private static nint GetJob(RunnerIsolationHandle handle) => (nint)JobField.GetValue(handle)!;

    private static bool AttachRejected(RunnerIsolationHandle handle, Process child, string identity)
    {
        try { return !TryAttach(handle, child, identity); }
        catch (TargetInvocationException error) when (error.InnerException is InvalidOperationException) { return true; }
    }

    private static RawSecurityDescriptor ReadJobSecurity(nint job)
    {
        const uint dacl = 4;
        GetKernelObjectSecurity(job, dacl, null, 0, out var required);
        if (required == 0) throw new Win32Exception(Marshal.GetLastWin32Error());
        var bytes = new byte[required];
        if (!GetKernelObjectSecurity(job, dacl, bytes, required, out _))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        return new RawSecurityDescriptor(bytes, 0);
    }

    private sealed class OwnedChild : IDisposable
    {
        public Process Process { get; } = Start();

        private static Process Start()
        {
            var options = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"))
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
            };
            foreach (var argument in new[] { "/d", "/q", "/c", "pause" })
                options.ArgumentList.Add(argument);
            return Process.Start(options) ?? throw new InvalidOperationException("The disposable local child did not start.");
        }

        public void Finish()
        {
            Process.StandardInput.WriteLine();
            Process.StandardInput.Close();
            if (!Process.WaitForExit(5000)) throw new TimeoutException("The disposable local child did not exit.");
        }

        public void Dispose()
        {
            try
            {
                if (!Process.HasExited)
                {
                    Process.Kill();
                    if (!Process.WaitForExit(5000)) throw new TimeoutException("The disposable local child survived cleanup.");
                }
            }
            finally { Process.Dispose(); }
        }
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool IsProcessInJob(nint process, nint job, out bool result);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetHandleInformation(nint handle, out uint flags);

    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool GetKernelObjectSecurity(nint handle, uint requested, [Out] byte[]? descriptor,
        uint length, out uint required);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool QueryInformationJobObject(nint job, int informationClass, out ExtendedLimits information,
        uint length, nint returnLength);

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimits
    {
        public long ProcessTime, JobTime;
        public uint Flags;
        public nuint MinimumWorkingSet, MaximumWorkingSet;
        public uint ActiveProcessLimit;
        public nuint Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimits
    {
        public BasicLimits Basic;
        public ulong ReadOperations, WriteOperations, OtherOperations, ReadBytes, WriteBytes, OtherBytes;
        public nuint ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }
}
