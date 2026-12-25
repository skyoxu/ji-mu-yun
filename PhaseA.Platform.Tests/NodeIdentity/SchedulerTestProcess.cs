using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061. A scheduler owns its process until exit. Run only explicitly marked
// test bodies in a fresh dotnet host, so Program can also start its real observer.
[AttributeUsage(AttributeTargets.Method)]
internal sealed class SchedulerCaseAttribute : Attribute { }

internal static class SchedulerTestProcess
{
    private const string Switch = "--isolated-scheduler-test";
    private const string Prefix = "S206_CHILD_RESULT:";
    private sealed record Result(string[] Lines, JsonElement? Value, int Pid, string Product, string Tests);

    private static string Digest(Assembly assembly)
    {
        using var stream = File.OpenRead(assembly.Location);
        return Convert.ToHexString(SHA256.HashData(stream));
    }

    internal static async Task RunAsync(ITestOutputHelper output, Func<Task> body, string? setting = null)
    {
        var result = await InvokeAsync(body.Method, setting);
        foreach (var line in result.Lines) output.WriteLine(line);
    }

    internal static async Task<JsonElement> ObserveAsync(Func<string, Task<object>> body, string mode) =>
        (await InvokeAsync(body.Method, mode)).Value ?? throw new InvalidOperationException("Missing child observation.");

    private static async Task<Result> InvokeAsync(MethodInfo method, string? mode)
    {
        var runtime = new DirectoryInfo(RuntimeEnvironment.GetRuntimeDirectory());
        var dotnet = Path.Combine(runtime.Parent!.Parent!.Parent!.FullName,
            OperatingSystem.IsWindows() ? "dotnet.exe" : "dotnet");
        var start = new ProcessStartInfo(dotnet)
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        start.ArgumentList.Add(typeof(SchedulerTestProcess).Assembly.Location);
        start.ArgumentList.Add(Switch);
        start.ArgumentList.Add(method.DeclaringType!.FullName!);
        start.ArgumentList.Add(method.Name);
        if (method.IsStatic) start.ArgumentList.Add(mode ?? throw new ArgumentNullException(nameof(mode)));
        start.Environment.Clear();
        foreach (var key in new[] { "PATH", "SystemRoot", "SystemDrive", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
            "LOCALAPPDATA", "APPDATA", "ProgramData", "COMSPEC", "DOTNET_ROOT", "DOTNET_CLI_HOME",
            "PHASEA_CI_FIXTURES", "PHASEA_CI_BASELINE_OWNER_PID", "GITHUB_ACTIONS", "RUNNER_ENVIRONMENT",
            "S35_TEST_ROOT", "S206_OWNED_FIXTURE_ROOT", "PHASEA_SNAPSHOT_KEY_ROOT", "S206_TEST_PYTHON",
            "S206_S18_PYTHON", "PHASEA_GODOT3_BIN", "S206_PERSISTENCE_RESTART_INPUT" })
            if (Environment.GetEnvironmentVariable(key) is { } value) start.Environment[key] = value;

        // A direct .NET launch has no Python fixture owner. Never lend a stale
        // process key location to the new disposable foundation scope.
        if (method.Name == "O_E173D2E7279DBody" && !start.Environment.ContainsKey("S206_OWNED_FIXTURE_ROOT"))
            start.Environment.Remove("PHASEA_SNAPSHOT_KEY_ROOT");
        if (!method.IsStatic && mode != null)
        {
            var key = method.Name switch
            {
                "S31AdminBindingDiagnosticBody" => "S206_S31_INSTANCE",
                "S31ProductionStartupCheckpointsBody" => "S206_S31_CHECKPOINT",
                _ => throw new ArgumentException("Unexpected scheduler option.")
            };
            start.Environment[key] = mode;
        }
        using var child = Process.Start(start) ?? throw new InvalidOperationException("No isolated test process.");
        var stdout = child.StandardOutput.ReadToEndAsync();
        var stderr = child.StandardError.ReadToEndAsync();
        try
        {
            await Task.WhenAll(child.WaitForExitAsync(), stdout, stderr).WaitAsync(TimeSpan.FromMinutes(3));
        }
        catch
        {
            if (!child.HasExited) child.Kill(entireProcessTree: true);
            await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(15));
            throw;
        }
        var records = (await stdout).Split('\n').Where(l => l.StartsWith(Prefix, StringComparison.Ordinal)).ToArray();
        var diagnostic = await stderr;
        if (child.ExitCode != 0 || records.Length != 1)
            throw new InvalidOperationException($"Scheduler case {method.Name} failed ({child.ExitCode}). {diagnostic}");
        var result = JsonSerializer.Deserialize<Result>(records[0][Prefix.Length..])
            ?? throw new InvalidOperationException("Missing child result.");
        if (result.Pid != child.Id || result.Product != Digest(typeof(Program).Assembly) ||
            result.Tests != Digest(typeof(SchedulerTestProcess).Assembly))
            throw new InvalidOperationException("Scheduler observation belongs to a different process or build.");
        return result;
    }

    private sealed class Output : ITestOutputHelper
    {
        internal List<string> Lines { get; } = [];
        public void WriteLine(string message) => Lines.Add(message);
        public void WriteLine(string format, params object[] args) => Lines.Add(string.Format(format, args));
    }

    public static async Task<int> Main(string[] args)
    {
        if (args.Length is not (3 or 4) || args[0] != Switch) return 2;
        Console.OutputEncoding = Encoding.UTF8;
        var writer = Console.Out;
        var error = Console.Error;
        try
        {
            var type = typeof(SchedulerTestProcess).Assembly.GetType(args[1], throwOnError: true)!;
            var method = type.GetMethod(args[2], BindingFlags.NonPublic | BindingFlags.DeclaredOnly |
                BindingFlags.Instance | BindingFlags.Static);
            if (type.Namespace != typeof(SchedulerTestProcess).Namespace ||
                method == null || !method.IsDefined(typeof(SchedulerCaseAttribute))) return 2;
            var output = new Output();
            JsonElement? observation = null;
            if (method.IsStatic)
            {
                if (args.Length != 4) return 2;
                var call = method.CreateDelegate<Func<string, Task<object>>>();
                observation = JsonSerializer.SerializeToElement(await call(args[3]));
            }
            else
            {
                if (args.Length != 3) return 2;
                var test = Activator.CreateInstance(type, output);
                await method.CreateDelegate<Func<Task>>(test)();
            }
            writer.WriteLine();
            writer.WriteLine(Prefix + JsonSerializer.Serialize(new Result(output.Lines.ToArray(), observation,
                Environment.ProcessId, Digest(typeof(Program).Assembly), Digest(typeof(SchedulerTestProcess).Assembly))));
            return 0;
        }
        catch (Exception ex)
        {
            error.WriteLine(ex);
            return 1;
        }
    }
}
