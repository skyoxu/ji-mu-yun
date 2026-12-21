using System.Diagnostics;
using System.ComponentModel;
using System.Globalization;
using System.IO.Pipes;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using PhaseA.Platform.Security;
using PhaseA.Platform.Data;

namespace PhaseA.Platform.Runs;

public sealed class HostedProcessRunner : IHostedProcessRunner
{
    private readonly RunCancellationService _runCancellation;
    private readonly Func<Process, Task> _cleanupProcess;
    private int _cleanupFailureObserved;
    private readonly NodeProjectMetadata? _authority;
    private readonly RunnerJobCleanupObserver? _runnerJobObserver;

    public HostedProcessRunner(RunCancellationService? runCancellation = null,NodeProjectMetadata? authority=null)
        : this(runCancellation, StopProcessAsync)
    {
        _authority=authority;
    }

    internal HostedProcessRunner(RunCancellationService runCancellation, NodeProjectMetadata authority,
        RunnerJobCleanupObserver? runnerJobObserver) : this(runCancellation, authority)
    {
        _runnerJobObserver = runnerJobObserver;
    }

    internal HostedProcessRunner(RunCancellationService? runCancellation, Func<Process, Task> cleanupProcess)
    {
        ArgumentNullException.ThrowIfNull(cleanupProcess);
        _runCancellation = runCancellation ?? new RunCancellationService();
        _cleanupProcess = cleanupProcess;
    }

    public async Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(command);
        using var ownedRun = SchedulerOwnedWork.BeginCurrent();
        var registeredProject=RunnerIsolationPolicy.TryGetWorkspaceDescriptor(command.WorkingDirectory,out var projectBinding);
        if(command.RequireIsolation || registeredProject)
        {
            if(!registeredProject || _authority is null)
                return new HostedProcessResult(403,string.Empty,"current local project authority is required");
            try { _authority.DemandCurrent(projectBinding.AccountId,projectBinding.ProjectId,write:true); }
            catch(UnauthorizedAccessException)
            { return new HostedProcessResult(403,string.Empty,"current local project authority is required"); }
        }
        if (Volatile.Read(ref _cleanupFailureObserved) != 0 || RunCancellationService.HasFailedCleanup(command.RunId))
        {
            return new HostedProcessResult(409, string.Empty, "runner dispatch is blocked after a prior cleanup failure");
        }
        using var linkedCancellation = string.IsNullOrWhiteSpace(command.RunId)
            ? null
            : _runCancellation.CreateLinkedTokenSource(command.RunId, cancellationToken);
        var effectiveCancellationToken = linkedCancellation?.Token ?? cancellationToken;
        RunnerIsolationDescriptor? isolationDescriptor = null;
        var hasIsolation = OperatingSystem.IsWindows()
            && RunnerIsolationPolicy.TryGetWorkspaceDescriptor(command.WorkingDirectory, out isolationDescriptor);
        if (command.RequireIsolation && OperatingSystem.IsWindows() && !hasIsolation)
        {
            return new HostedProcessResult(403, string.Empty, "runner isolation registration is required");
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = command.FileName,
            WorkingDirectory = command.WorkingDirectory,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            RedirectStandardInput = command.StandardInput is not null,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            UseShellExecute = false,
            CreateNoWindow = true
        };
        if (hasIsolation)
        {
            var credential = RunnerCredentialStore.Read(RunnerIsolationPolicy.CredentialTarget(isolationDescriptor!));
            var logonIdentity = RunnerLogonIdentity.Parse(credential.UserName);
            startInfo.UserName = logonIdentity.UserName;
            startInfo.Domain = logonIdentity.Domain;
            startInfo.PasswordInClearText = credential.Password;
            startInfo.LoadUserProfile = true;
        }
        if (command.StandardInput is not null)
        {
            startInfo.StandardInputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
        }

        startInfo.Environment.Clear();
        if (OperatingSystem.IsWindows() && Environment.GetEnvironmentVariable("SystemRoot") is { Length: > 0 } systemRoot)
        {
            var systemDirectory = Path.Combine(systemRoot, "System32");
            startInfo.Environment["SystemRoot"] = systemRoot;
            startInfo.Environment["Path"] = string.Join(Path.PathSeparator, systemDirectory, Path.Combine(systemDirectory, "WindowsPowerShell", "v1.0"), systemRoot);
        }
        foreach (var argument in command.Arguments)
        {
            startInfo.ArgumentList.Add(argument);
        }

        foreach (var variable in command.Environment)
        {
            startInfo.Environment[variable.Key] = variable.Value;
        }

        using var processIsolation = hasIsolation ? RunnerIsolationPolicy.CreateProcessIsolation(isolationDescriptor!) : null;
        if (hasIsolation && !RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(isolationDescriptor!))
        {
            return new HostedProcessResult(403, string.Empty, "runner workspace security drift detected");
        }
        using var cleanup = RunCancellationService.TrackProcessCleanup(command.RunId);
        WindowsIsolatedProcess? launched = null;
        if (hasIsolation)
        {
            try
            {
                launched = WindowsIsolatedProcess.Start(command, isolationDescriptor!,
                    RunnerCredentialStore.Read(RunnerIsolationPolicy.CredentialTarget(isolationDescriptor!)), startInfo.Environment);
            }
            catch
            {
                cleanup?.RetainUnverified();
                SchedulerOwnedWork.MarkCurrentUnverified();
                throw;
            }
        }
        using var nativeProcess = launched;
        var processStarted = nativeProcess is not null;
        using var process = nativeProcess?.Process ?? new Process { StartInfo = startInfo };
        var stdout = new StringBuilder();
        var stderr = new StringBuilder();
        var startedAt = DateTimeOffset.UtcNow;
        var lastActivityAt = startedAt;
        string? timeoutReason = null;

        OwnedRunnerDispatchAttachment? confirmedAttachment = null;
        string? enrolledAttachment = null;
        Task? nativeStdoutPump = null;
        Task? nativeStderrPump = null;
        if (nativeProcess is null)
        {
            process.OutputDataReceived += (_, args) =>
            {
                if (args.Data is not null)
                {
                    lastActivityAt = DateTimeOffset.UtcNow;
                    stdout.AppendLine(args.Data);
                }
            };
            process.ErrorDataReceived += (_, args) =>
            {
                if (args.Data is not null)
                {
                    lastActivityAt = DateTimeOffset.UtcNow;
                    stderr.AppendLine(args.Data);
                }
            };
        }
        else
        {
            nativeStdoutPump = PumpLinesAsync(nativeProcess.StandardOutput, stdout, () => lastActivityAt = DateTimeOffset.UtcNow);
            nativeStderrPump = PumpLinesAsync(nativeProcess.StandardError, stderr, () => lastActivityAt = DateTimeOffset.UtcNow);
        }

        try
        {
            if (nativeProcess is null)
            {
                processStarted = process.Start();
            }
            startedAt = DateTimeOffset.UtcNow;
            startInfo.PasswordInClearText = null;
            try
            {
                var pendingAttachment = nativeProcess is not null && _authority is not null && !string.IsNullOrWhiteSpace(command.RunId)
                    ? await _authority.TryPrepareOwnedRunnerDispatchAsync(isolationDescriptor!.AccountId,
                        isolationDescriptor.ProjectId, command.RunId, effectiveCancellationToken)
                    : null;
                if (pendingAttachment is not null && _runnerJobObserver is { } observer)
                {
                    if (!observer.IsAvailable ||
                        !processIsolation!.TryAttachRecoverableProcess(process, pendingAttachment.AttachmentId))
                        throw new InvalidOperationException("Recoverable Runner Job enrollment is unavailable.");

                    await ConfirmObservedAttachmentAndResumeAsync(pendingAttachment, async (identity, token) =>
                    {
                        if (!await observer.EnrollAsync(identity, process, token)) return false;
                        enrolledAttachment = identity;
                        return observer.IsAvailable;
                    }, () =>
                    {
                        confirmedAttachment = pendingAttachment;
                        if (!observer.IsAvailable)
                            throw new InvalidOperationException("The Runner Job observer exited before resume.");
                        nativeProcess!.Resume();
                    }, effectiveCancellationToken);
                }
                else if (await AttachAndResumeOwnedRunnerAsync(pendingAttachment, identity =>
                {
                    if (identity is not null) return processIsolation!.TryAttachRecoverableProcess(process, identity);
                    processIsolation?.AttachProcess(process);
                    return false;
                }, () => nativeProcess?.Resume(), effectiveCancellationToken))
                {
                    confirmedAttachment = pendingAttachment;
                }
            }
            catch
            {
                try
                {
                    if (!process.HasExited)
                    {
                        process.Kill(entireProcessTree: true);
                        await process.WaitForExitAsync(CancellationToken.None);
                    }
                }
                catch (InvalidOperationException)
                {
                }

                throw;
            }
            if (command.StandardInput is not null)
            {
                if (nativeProcess is not null)
                {
                    await nativeProcess.StandardInput.WriteAsync(command.StandardInput);
                    await nativeProcess.StandardInput.FlushAsync(effectiveCancellationToken);
                    nativeProcess.StandardInput.Close();
                }
                else
                {
                    await process.StandardInput.WriteAsync(command.StandardInput);
                    await process.StandardInput.FlushAsync(effectiveCancellationToken);
                    process.StandardInput.Close();
                }
            }

            if (nativeProcess is null)
            {
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
            }
            using var timeoutMonitorCancellation = new CancellationTokenSource();
            var waitTask = process.WaitForExitAsync(effectiveCancellationToken);
            var timeoutTask = MonitorTimeoutsAsync(
                process,
                command,
                () => startedAt,
                () => lastActivityAt,
                value => lastActivityAt = value,
                reason => timeoutReason = reason,
                timeoutMonitorCancellation.Token);
            await waitTask;
            process.WaitForExit();
            await timeoutMonitorCancellation.CancelAsync();
            await timeoutTask;
            if (nativeStdoutPump is not null) await nativeStdoutPump;
            if (nativeStderrPump is not null) await nativeStderrPump;
            if (!string.IsNullOrWhiteSpace(timeoutReason))
            {
                return new HostedProcessResult(408, stdout.ToString(), timeoutReason);
            }
        }
        catch (OperationCanceledException)
        {
            try
            {
                if (!process.HasExited)
                {
                    process.Kill(entireProcessTree: true);
                    await process.WaitForExitAsync(CancellationToken.None);
                }
            }
            catch (InvalidOperationException)
            {
            }

            if (!string.IsNullOrWhiteSpace(timeoutReason) && !cancellationToken.IsCancellationRequested)
            {
                return new HostedProcessResult(408, stdout.ToString(), timeoutReason);
            }

            throw;
        }
        finally
        {
            try
            {
                // ADR-0035/0061: only an observed cleanup failure fences reuse.
                await _cleanupProcess(process);
                if (processStarted && OperatingSystem.IsWindows())
                {
                    if (!await VerifyAndRetireOwnedRunnerAsync(processIsolation, confirmedAttachment))
                    {
                        if (hasIsolation)
                            throw new InvalidOperationException("Runner cleanup could not be verified.");
                        SchedulerOwnedWork.MarkCurrentUnverified();
                    }
                    else if (enrolledAttachment is not null)
                    {
                        // Recovery is already retired under the scheduler's own verified Job.
                        // Observer loss cannot invalidate that native cleanup.
                        await _runnerJobObserver!.ReleaseAsync(enrolledAttachment, CancellationToken.None);
                    }
                }
            }
            catch
            {
                cleanup?.RetainUnverified();
                Interlocked.Exchange(ref _cleanupFailureObserved, 1);
                SchedulerOwnedWork.MarkCurrentUnverified();
                throw;
            }
            finally
            {
                if (!string.IsNullOrWhiteSpace(command.RunId))
                    _runCancellation.Unregister(command.RunId);
            }
        }

        return new HostedProcessResult(process.ExitCode, stdout.ToString(), stderr.ToString());
    }

    internal static async Task ConfirmObservedAttachmentAndResumeAsync(OwnedRunnerDispatchAttachment attachment,
        Func<string, CancellationToken, Task<bool>> enroll, Action resume, CancellationToken cancellationToken)
    {
        if (!await enroll(attachment.AttachmentId, cancellationToken) || !await attachment.ConfirmAsync(cancellationToken))
            throw new InvalidOperationException("The owned Runner Job attachment could not be confirmed before resume.");
        resume();
    }

    internal static async Task<bool> AttachAndResumeOwnedRunnerAsync(OwnedRunnerDispatchAttachment? attachment,
        Func<string?, bool> attach, Action resume, CancellationToken cancellationToken)
    {
        var attached = attach(attachment?.AttachmentId);
        if (attachment is not null && attached && !await attachment.ConfirmAsync(cancellationToken))
            throw new InvalidOperationException("The owned Runner Job attachment could not be confirmed before resume.");

        resume();
        return attachment is not null && attached;
    }

    internal static async Task<bool> VerifyAndRetireOwnedRunnerAsync(RunnerIsolationHandle? isolation,
        OwnedRunnerDispatchAttachment? attachment)
    {
        if (isolation is null || !isolation.HasVerifiedNoActiveProcesses()) return false;
        return attachment is null || await attachment.RetireAfterVerifiedEmptyAsync();
    }

    private static async Task StopProcessAsync(Process process)
    {
        try
        {
            _ = process.Id;
        }
        catch (InvalidOperationException)
        {
            // No process is associated when startup itself failed.
            return;
        }
        if (!process.HasExited)
        {
            try { process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) when (process.HasExited) { }
            await process.WaitForExitAsync(CancellationToken.None);
        }
    }

    private static async Task MonitorTimeoutsAsync(
        Process process,
        HostedProcessCommand command,
        Func<DateTimeOffset> startedAt,
        Func<DateTimeOffset> lastActivityAt,
        Action<DateTimeOffset> setLastActivityAt,
        Action<string> setTimeoutReason,
        CancellationToken cancellationToken)
    {
        if (command.TotalTimeout is null && command.InactivityTimeout is null)
        {
            return;
        }

        var lastWatchedSnapshot = GetWatchedActivitySnapshot(command);
        while (!process.HasExited)
        {
            var now = DateTimeOffset.UtcNow;
            var watchedSnapshot = GetWatchedActivitySnapshot(command);
            if (watchedSnapshot != lastWatchedSnapshot)
            {
                setLastActivityAt(now);
                lastWatchedSnapshot = watchedSnapshot;
            }
            else if (watchedSnapshot?.NewestWrite is { } watchedWrite && watchedWrite > lastActivityAt())
            {
                setLastActivityAt(watchedWrite);
            }

            if (command.TotalTimeout is { } totalTimeout && now - startedAt() > totalTimeout)
            {
                setTimeoutReason($"Process exceeded total timeout of {FormatTimeout(totalTimeout)}.");
                KillProcessTree(process);
                return;
            }

            if (command.InactivityTimeout is { } inactivityTimeout && now - lastActivityAt() > inactivityTimeout)
            {
                setTimeoutReason($"Process had no stdout, stderr, or watched file activity for {FormatTimeout(inactivityTimeout)}.");
                KillProcessTree(process);
                return;
            }

            try
            {
                await Task.Delay(command.ActivityWatchPollInterval ?? TimeSpan.FromSeconds(1), cancellationToken);
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                return;
            }
        }
    }

    private static WatchedActivitySnapshot? GetWatchedActivitySnapshot(HostedProcessCommand command)
    {
        if (command.ActivityWatchPaths is null || command.ActivityWatchPaths.Count == 0)
        {
            return null;
        }

        DateTimeOffset? newest = null;
        var fileCount = 0;
        long totalBytes = 0;
        foreach (var configuredPath in command.ActivityWatchPaths)
        {
            if (string.IsNullOrWhiteSpace(configuredPath))
            {
                continue;
            }

            var path = Path.IsPathRooted(configuredPath)
                ? configuredPath
                : Path.Combine(command.WorkingDirectory, configuredPath);

            try
            {
                if (File.Exists(path))
                {
                    AddFile(path, ref fileCount, ref totalBytes, ref newest);
                }
                else if (Directory.Exists(path))
                {
                    foreach (var file in Directory.EnumerateFiles(path, "*", SearchOption.AllDirectories))
                    {
                        AddFile(file, ref fileCount, ref totalBytes, ref newest);
                    }
                }
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
        }

        return fileCount == 0
            ? null
            : new WatchedActivitySnapshot(fileCount, totalBytes, newest);
    }

    private static void AddFile(string path, ref int fileCount, ref long totalBytes, ref DateTimeOffset? newest)
    {
        var info = new FileInfo(path);
        fileCount++;
        totalBytes += info.Length;
        newest = Max(newest, info.LastWriteTimeUtc);
    }

    private static DateTimeOffset Max(DateTimeOffset? current, DateTimeOffset candidate)
    {
        return current is null || candidate > current.Value ? candidate : current.Value;
    }

    private static void KillProcessTree(Process process)
    {
        try
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
            }
        }
        catch (InvalidOperationException)
        {
        }
    }

    private static string FormatTimeout(TimeSpan timeout)
    {
        return timeout.TotalMinutes >= 1
            ? $"{timeout.TotalMinutes:0.##} minute(s)"
            : $"{timeout.TotalSeconds:0.##} second(s)";
    }

    private sealed record WatchedActivitySnapshot(int FileCount, long TotalBytes, DateTimeOffset? NewestWrite);

    private static async Task PumpLinesAsync(StreamReader reader, StringBuilder output, Action onActivity)
    {
        while (await reader.ReadLineAsync() is { } line)
        {
            onActivity();
            output.AppendLine(line);
        }
    }
}

internal sealed record RunnerCredential(string UserName, string Password);

internal sealed record RunnerLogonIdentity(string UserName, string Domain)
{
    public static RunnerLogonIdentity Parse(string userName)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(userName);
        var separator = userName.IndexOf('\\');
        if (separator < 0)
        {
            return new RunnerLogonIdentity(userName, ".");
        }

        var domain = userName[..separator];
        var account = userName[(separator + 1)..];
        if (string.IsNullOrWhiteSpace(account) || account.Contains('\\'))
        {
            throw new InvalidOperationException("managed runner credential has an invalid user name");
        }

        return new RunnerLogonIdentity(account, string.IsNullOrWhiteSpace(domain) ? "." : domain);
    }
}

internal static class RunnerCredentialStore
{
    private const uint CredTypeGeneric = 1;

    // ADR-0061: credentials stay in the platform user's Windows vault across restarts.
    // Never place the password in an argument, environment variable, or workspace file.
    internal static void Write(string target, string userName, string password)
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException();
        var targetPointer = Marshal.StringToCoTaskMemUni(target);
        var passwordPointer = Marshal.StringToCoTaskMemUni(password);
        try
        {
            var credential = new NativeCredential
            {
                Type = CredTypeGeneric,
                TargetName = targetPointer,
                UserName = userName,
                CredentialBlobSize = checked((uint)(password.Length * sizeof(char))),
                CredentialBlob = passwordPointer,
                Persist = 2 // CRED_PERSIST_LOCAL_MACHINE, scoped to the platform OS user.
            };
            if (!CredWrite(ref credential, 0))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "runner credential registration failed");
        }
        finally
        {
            Marshal.ZeroFreeCoTaskMemUnicode(passwordPointer);
            Marshal.FreeCoTaskMem(targetPointer);
        }
    }

    internal static void Delete(string target)
    {
        if (!CredDelete(target, CredTypeGeneric, 0) && Marshal.GetLastWin32Error() != 1168)
            throw new Win32Exception(Marshal.GetLastWin32Error(), "runner credential cleanup failed");
    }

    public static RunnerCredential Read(string target)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(target);
        if (!OperatingSystem.IsWindows() || !CredRead(target, CredTypeGeneric, 0, out var pointer))
        {
            throw new InvalidOperationException($"managed runner credential is unavailable: target={target}");
        }

        try
        {
            var credential = Marshal.PtrToStructure<NativeCredential>(pointer);
            if (credential.CredentialBlob == nint.Zero || credential.CredentialBlobSize == 0 || string.IsNullOrWhiteSpace(credential.UserName))
            {
                throw new InvalidOperationException($"managed runner credential is incomplete: target={target}");
            }

            var password = Marshal.PtrToStringUni(credential.CredentialBlob, checked((int)credential.CredentialBlobSize / sizeof(char)));
            if (string.IsNullOrEmpty(password))
            {
                throw new InvalidOperationException($"managed runner credential is incomplete: target={target}");
            }

            return new RunnerCredential(credential.UserName, password);
        }
        finally
        {
            CredFree(pointer);
        }
    }

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredRead(string target, uint type, uint flags, out nint credential);

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredWrite(ref NativeCredential credential, uint flags);

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredDelete(string target, uint type, uint flags);

    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern void CredFree(nint buffer);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct NativeCredential
    {
        public uint Flags;
        public uint Type;
        public nint TargetName;
        public nint Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public uint CredentialBlobSize;
        public nint CredentialBlob;
        public uint Persist;
        public uint AttributeCount;
        public nint Attributes;
        public nint TargetAlias;
        [MarshalAs(UnmanagedType.LPWStr)] public string? UserName;
    }
}

internal sealed class WindowsIsolatedProcess : IDisposable
{
    private const uint LogonWithProfile = 1;
    private const uint CreateUnicodeEnvironment = 0x00000400;
    private const uint CreateNoWindow = 0x08000000;
    private const uint CreateSuspended = 0x00000004;
    private const uint StartfUseStdHandles = 0x00000100;
    private const uint HandleFlagInherit = 1;

    private readonly IntPtr _thread;

    private WindowsIsolatedProcess(Process process, IntPtr thread, StreamWriter standardInput, StreamReader standardOutput, StreamReader standardError)
    {
        Process = process;
        _thread = thread;
        StandardInput = standardInput;
        StandardOutput = standardOutput;
        StandardError = standardError;
    }

    public Process Process { get; }
    public StreamWriter StandardInput { get; }
    public StreamReader StandardOutput { get; }
    public StreamReader StandardError { get; }

    public void Resume()
    {
        if (ResumeThread(_thread) == uint.MaxValue)
            throw new Win32Exception(Marshal.GetLastWin32Error(), "isolated runner process could not be resumed after Job Object attachment");
    }

    public static WindowsIsolatedProcess Start(
        HostedProcessCommand command,
        RunnerIsolationDescriptor descriptor,
        RunnerCredential credential,
        IEnumerable<KeyValuePair<string, string?>> environment)
    {
        if (!OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("Windows isolated process launch is only supported on Windows.");

        var identity = RunnerLogonIdentity.Parse(credential.UserName);
        var security = new SecurityAttributes { Length = Marshal.SizeOf<SecurityAttributes>(), InheritHandle = true };
        IntPtr childStdout = IntPtr.Zero;
        IntPtr parentStdout = IntPtr.Zero;
        IntPtr childStderr = IntPtr.Zero;
        IntPtr parentStderr = IntPtr.Zero;
        IntPtr childStdin = IntPtr.Zero;
        IntPtr parentStdin = IntPtr.Zero;
        IntPtr environmentBlock = IntPtr.Zero;
        Process? process = null;

        try
        {
            DemandPipe(CreatePipe(out parentStdout, out childStdout, ref security, 0), "stdout");
            DemandPipe(SetHandleInformation(parentStdout, HandleFlagInherit, 0), "stdout parent");
            DemandPipe(CreatePipe(out parentStderr, out childStderr, ref security, 0), "stderr");
            DemandPipe(SetHandleInformation(parentStderr, HandleFlagInherit, 0), "stderr parent");
            DemandPipe(CreatePipe(out childStdin, out parentStdin, ref security, 0), "stdin");
            DemandPipe(SetHandleInformation(parentStdin, HandleFlagInherit, 0), "stdin parent");

            environmentBlock = BuildEnvironmentBlock(environment);
            var startup = new StartupInfo
            {
                Size = Marshal.SizeOf<StartupInfo>(),
                Flags = StartfUseStdHandles,
                StandardInput = childStdin,
                StandardOutput = childStdout,
                StandardError = childStderr
            };
            var commandLine = new StringBuilder(BuildCommandLine(command.FileName, command.Arguments));
            // Do not request CREATE_BREAKAWAY_FROM_JOB here. The hosted service
            // may itself run inside a platform-managed Job Object that does not
            // grant breakaway rights; CreateProcessWithLogonW then fails with
            // ERROR_ACCESS_DENIED before the child can be attached to the
            // per-dispatch containment job. A child created without breakaway
            // inherits the platform job and is still contained; when the host
            // is not already job-bound, AttachProcess adds the private job.
            var flags = CreateUnicodeEnvironment | CreateNoWindow | CreateSuspended;
            if (!CreateProcessWithLogonW(
                    identity.UserName,
                    identity.Domain,
                    credential.Password,
                    LogonWithProfile,
                    null,
                    commandLine,
                    flags,
                    environmentBlock,
                    command.WorkingDirectory,
                    ref startup,
                    out var processInformation))
            {
                var errorCode = Marshal.GetLastWin32Error();
                throw new Win32Exception(errorCode, $"isolated runner process could not be started with breakaway job semantics (win32={errorCode}; user={identity.Domain}\\{identity.UserName})");
            }

            CloseHandle(childStdin);
            childStdin = IntPtr.Zero;
            CloseHandle(childStdout);
            childStdout = IntPtr.Zero;
            CloseHandle(childStderr);
            childStderr = IntPtr.Zero;
            process = Process.GetProcessById(processInformation.ProcessId);
            CloseHandle(processInformation.Process);
            var output = new StreamReader(new FileStream(new SafeFileHandle(parentStdout, ownsHandle: true), FileAccess.Read, 4096, isAsync: false), Encoding.UTF8);
            parentStdout = IntPtr.Zero;
            var error = new StreamReader(new FileStream(new SafeFileHandle(parentStderr, ownsHandle: true), FileAccess.Read, 4096, isAsync: false), Encoding.UTF8);
            parentStderr = IntPtr.Zero;
            var input = new StreamWriter(new FileStream(new SafeFileHandle(parentStdin, ownsHandle: true), FileAccess.Write, 4096, isAsync: false), new UTF8Encoding(false))
            {
                AutoFlush = false,
                NewLine = Environment.NewLine
            };
            parentStdin = IntPtr.Zero;
            return new WindowsIsolatedProcess(process, processInformation.Thread, input, output, error);
        }
        catch
        {
            try
            {
                if (process is not null && !process.HasExited)
                    process.Kill(entireProcessTree: true);
            }
            catch (InvalidOperationException)
            {
            }
            CloseHandle(childStdin);
            CloseHandle(parentStdin);
            CloseHandle(childStdout);
            CloseHandle(parentStdout);
            CloseHandle(childStderr);
            CloseHandle(parentStderr);
            throw;
        }
        finally
        {
            if (environmentBlock != IntPtr.Zero)
                Marshal.FreeCoTaskMem(environmentBlock);
        }
    }

    public void Dispose()
    {
        CloseHandle(_thread);
        StandardInput.Dispose();
        StandardOutput.Dispose();
        StandardError.Dispose();
    }

    private static void DemandPipe(bool success, string pipe)
    {
        if (!success)
            throw new Win32Exception(Marshal.GetLastWin32Error(), $"isolated runner {pipe} pipe could not be created");
    }

    private static string BuildCommandLine(string fileName, IReadOnlyList<string> arguments)
    {
        var isBatch = fileName.EndsWith(".cmd", StringComparison.OrdinalIgnoreCase) || fileName.EndsWith(".bat", StringComparison.OrdinalIgnoreCase);
        var command = string.Join(" ", new[] { Quote(fileName) }.Concat(arguments.Select(argument => Quote(argument, force: isBatch))));
        if (!isBatch) return command;
        var executable = Environment.GetEnvironmentVariable("ComSpec") ?? "cmd.exe";
        // ADR-0035: cmd /s removes these outer quotes; do not CRT-escape the
        // entire inner command or replace the configured batch script with cmd.
        return $"{Quote(executable)} /d /s /c \"{command}\"";
    }

    private static string Quote(string value, bool force = false)
    {
        if (value.Length == 0) return "\"\"";
        if (!force && !value.Any(char.IsWhiteSpace) && !value.Contains('"')) return value;
        var builder = new StringBuilder("\"");
        var slashes = 0;
        foreach (var character in value)
        {
            if (character == '\\') { slashes++; continue; }
            if (character == '"') builder.Append('\\', slashes * 2 + 1);
            else builder.Append('\\', slashes);
            slashes = 0;
            builder.Append(character);
        }
        builder.Append('\\', slashes * 2).Append('"');
        return builder.ToString();
    }

    private static IntPtr BuildEnvironmentBlock(IEnumerable<KeyValuePair<string, string?>> environment)
    {
        var block = string.Join("\0", environment
            .Where(pair => pair.Key.Length > 0)
            .OrderBy(pair => pair.Key, StringComparer.OrdinalIgnoreCase)
            .Select(pair => $"{pair.Key}={pair.Value ?? string.Empty}")) + "\0\0";
        return Marshal.StringToCoTaskMemUni(block);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SecurityAttributes
    {
        public int Length;
        public IntPtr Descriptor;
        [MarshalAs(UnmanagedType.Bool)] public bool InheritHandle;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct StartupInfo
    {
        public int Size;
        public string? Reserved;
        public string? Desktop;
        public string? Title;
        public int X;
        public int Y;
        public int XSize;
        public int YSize;
        public int XCountChars;
        public int YCountChars;
        public int FillAttribute;
        public uint Flags;
        public short ShowWindow;
        public short Reserved2;
        public IntPtr Reserved2Pointer;
        public IntPtr StandardInput;
        public IntPtr StandardOutput;
        public IntPtr StandardError;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInformation
    {
        public IntPtr Process;
        public IntPtr Thread;
        public int ProcessId;
        public int ThreadId;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CreatePipe(out IntPtr readPipe, out IntPtr writePipe, ref SecurityAttributes attributes, int size);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetHandleInformation(IntPtr handle, uint mask, uint flags);

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CreateProcessWithLogonW(
        string userName,
        string domain,
        string password,
        uint logonFlags,
        string? applicationName,
        StringBuilder commandLine,
        uint creationFlags,
        IntPtr environment,
        string currentDirectory,
        ref StartupInfo startupInfo,
        out ProcessInformation processInformation);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CloseHandle(IntPtr handle);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint ResumeThread(IntPtr thread);
}

// The scheduler gives its own helper the private client ends before it starts serving work.
// Only this local protocol is reachable in child mode; it does not initialize the application.
internal sealed class RunnerJobCleanupObserver : IDisposable
{
    internal const string ChildArgument = "--internal-runner-job-cleanup-observer";
    private const string Ready = "runner-job-observer-ready-v1";
    private static readonly TimeSpan RequestTimeout = TimeSpan.FromSeconds(5);
    private static readonly TimeSpan HandoffRetention = TimeSpan.FromSeconds(30);

    private readonly Process _child;
    private readonly StreamWriter _requests;
    private readonly StreamReader _responses;
    private readonly SemaphoreSlim _requestGate = new(1, 1);
    private int _unavailable;

    private RunnerJobCleanupObserver(Process child, StreamWriter requests, StreamReader responses)
    {
        _child = child;
        _requests = requests;
        _responses = responses;
    }

    internal bool IsAvailable => Volatile.Read(ref _unavailable) == 0 && !_child.HasExited;

    internal static async Task<RunnerJobCleanupObserver> StartAsync(string executable, CancellationToken cancellationToken)
    {
        using var scheduler = Process.GetCurrentProcess();
        var requests = new AnonymousPipeServerStream(PipeDirection.Out, HandleInheritability.Inheritable);
        var responses = new AnonymousPipeServerStream(PipeDirection.In, HandleInheritability.Inheritable);
        var start = new ProcessStartInfo(executable) { UseShellExecute = false, CreateNoWindow = true };
        start.Environment.Clear();
        if (Environment.GetEnvironmentVariable("SystemRoot") is { Length: > 0 } systemRoot)
            start.Environment["SystemRoot"] = systemRoot;
        var loadedRuntime = new DirectoryInfo(RuntimeEnvironment.GetRuntimeDirectory());
        if (loadedRuntime.Parent is { Name: "Microsoft.NETCore.App", Parent: { Name: "shared", Parent: { } runtimeRoot } })
            start.Environment["DOTNET_ROOT"] = runtimeRoot.FullName;
        if (string.Equals(Path.GetFileNameWithoutExtension(executable), "dotnet", StringComparison.OrdinalIgnoreCase))
            start.ArgumentList.Add(typeof(RunnerJobCleanupObserver).Assembly.Location);
        start.ArgumentList.Add(ChildArgument);
        start.ArgumentList.Add(requests.GetClientHandleAsString());
        start.ArgumentList.Add(responses.GetClientHandleAsString());
        start.ArgumentList.Add(scheduler.Id.ToString(CultureInfo.InvariantCulture));
        start.ArgumentList.Add(scheduler.StartTime.ToUniversalTime().Ticks.ToString(CultureInfo.InvariantCulture));

        Process? child = null;
        try
        {
            child = Process.Start(start) ?? throw new InvalidOperationException("The Runner Job observer did not start.");
            requests.DisposeLocalCopyOfClientHandle();
            responses.DisposeLocalCopyOfClientHandle();
            var writer = new StreamWriter(requests) { AutoFlush = true };
            var reader = new StreamReader(responses);
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(RequestTimeout);
            if (await reader.ReadLineAsync(timeout.Token).AsTask().WaitAsync(timeout.Token) != Ready || child.HasExited)
                throw new InvalidOperationException("The Runner Job observer did not confirm readiness.");
            return new RunnerJobCleanupObserver(child, writer, reader);
        }
        catch
        {
            requests.Dispose();
            responses.Dispose();
            if (child is not null)
            {
                using (child)
                {
                    try { if (!child.HasExited) child.Kill(); }
                    catch (InvalidOperationException) when (child.HasExited) { }
                }
            }
            throw;
        }
    }

    internal Task<bool> EnrollAsync(string identity, Process runner, CancellationToken cancellationToken)
    {
        if (!IsAvailable) return Task.FromResult(false);
        return ExchangeAsync(new Request(identity, false, runner.Id, runner.StartTime.ToUniversalTime().Ticks),
            cancellationToken);
    }

    internal Task<bool> ReleaseAsync(string identity, CancellationToken cancellationToken) =>
        ExchangeAsync(new Request(identity, true, 0, 0), cancellationToken);

    private async Task<bool> ExchangeAsync(Request request, CancellationToken cancellationToken)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(RequestTimeout);
        try
        {
            await _requestGate.WaitAsync(timeout.Token);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            return false;
        }
        try
        {
            if (!IsAvailable) return false;
            await _requests.WriteLineAsync(JsonSerializer.Serialize(request).AsMemory(), timeout.Token);
            var line = await _responses.ReadLineAsync(timeout.Token).AsTask().WaitAsync(timeout.Token);
            if (line is not null && JsonSerializer.Deserialize<Reply>(line) is { } reply &&
                string.Equals(request.Identity, reply.Identity, StringComparison.Ordinal))
                return reply.Accepted;

            Interlocked.Exchange(ref _unavailable, 1);
            return false;
        }
        catch (Exception error) when (error is IOException or JsonException or OperationCanceledException or ObjectDisposedException)
        {
            Interlocked.Exchange(ref _unavailable, 1);
            cancellationToken.ThrowIfCancellationRequested();
            return false;
        }
        finally
        {
            _requestGate.Release();
        }
    }

    public void Dispose()
    {
        Interlocked.Exchange(ref _unavailable, 1);
        try { _requests.Dispose(); }
        finally
        {
            _responses.Dispose();
            _child.Dispose();
        }
    }

    private sealed record Request(string Identity, bool Release, int RunnerPid, long StartedUtcTicks);
    private sealed record Reply(string Identity, bool Accepted);

    internal static async Task<int> RunChildAsync(string[] args)
    {
        if (!OperatingSystem.IsWindows() || args.Length != 5 ||
            !int.TryParse(args[3], NumberStyles.None, CultureInfo.InvariantCulture, out var schedulerId) ||
            !long.TryParse(args[4], NumberStyles.None, CultureInfo.InvariantCulture, out var schedulerStarted))
            return 2;

        var jobs = new Dictionary<string, RunnerIsolationHandle.RetainedRunnerJob>(StringComparer.Ordinal);
        try
        {
            using var scheduler = Process.GetProcessById(schedulerId);
            if (scheduler.HasExited || scheduler.StartTime.ToUniversalTime().Ticks != schedulerStarted) return 2;
            using var input = new StreamReader(new AnonymousPipeClientStream(PipeDirection.In, args[1]));
            using var output = new StreamWriter(new AnonymousPipeClientStream(PipeDirection.Out, args[2])) { AutoFlush = true };
            var schedulerExited = scheduler.WaitForExitAsync();
            try
            {
                await output.WriteLineAsync(Ready);
                while (!schedulerExited.IsCompleted)
                {
                    var next = input.ReadLineAsync();
                    if (await Task.WhenAny(next, schedulerExited) != next || schedulerExited.IsCompleted) break;
                    var line = await next;
                    if (line is null) break;
                    if (JsonSerializer.Deserialize<Request>(line) is not { } request ||
                        !Guid.TryParseExact(request.Identity, "N", out var identity) || identity == Guid.Empty ||
                        identity.ToString("N") != request.Identity) break;
                    var accepted = request.Release
                        ? Release(jobs, request.Identity)
                        : Enroll(jobs, scheduler, request);
                    await output.WriteLineAsync(JsonSerializer.Serialize(new Reply(request.Identity, accepted)));
                }
            }
            catch (Exception error) when (error is IOException or JsonException)
            {
                // A channel failure cannot prove scheduler exit or authorize additional enrollment.
            }

            if (jobs.Count == 0) return 0;
            await schedulerExited;
            var retained = jobs.ToArray();
            var knownEmpty = await Task.WhenAll(retained.Select(pair =>
                Task.Run(pair.Value.TryStopAfterSchedulerExit)));
            for (var index = 0; index < retained.Length; index++)
            {
                if (!knownEmpty[index])
                {
                    retained[index].Value.Dispose();
                    jobs.Remove(retained[index].Key);
                }
            }
            if (jobs.Count != 0) await Task.Delay(HandoffRetention);
            return knownEmpty.All(empty => empty) ? 0 : 1;
        }
        catch (Exception error) when (error is ArgumentException or IOException or InvalidOperationException or Win32Exception)
        {
            return 2;
        }
        finally
        {
            foreach (var job in jobs.Values) job.Dispose();
        }
    }

    private static bool Enroll(Dictionary<string, RunnerIsolationHandle.RetainedRunnerJob> jobs,
        Process scheduler, Request request)
    {
        if (request.RunnerPid <= 0 || request.RunnerPid == scheduler.Id || jobs.ContainsKey(request.Identity))
            return false;

        try
        {
            using var runner = Process.GetProcessById(request.RunnerPid);
            if (runner.HasExited || runner.StartTime.ToUniversalTime().Ticks != request.StartedUtcTicks)
                return false;
            var retained = RunnerIsolationHandle.TryRetainEnrolledJobForCleanup(request.Identity, scheduler, runner);
            if (retained is null) return false;
            jobs.Add(request.Identity, retained);
            return true;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or Win32Exception)
        {
            return false;
        }
    }

    private static bool Release(Dictionary<string, RunnerIsolationHandle.RetainedRunnerJob> jobs, string identity)
    {
        if (!jobs.TryGetValue(identity, out var job) || job.ReadActiveProcessCount() != 0) return false;
        job.Dispose();
        jobs.Remove(identity);
        return true;
    }
}
