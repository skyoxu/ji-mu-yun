using System.Reflection;
using System.Text.Json;
using PhaseA.Platform.Configuration;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S77SchedulerStartupTests(ITestOutputHelper output)
{
    // ADR-0061 AD18: actual composition and a disposable handle, with no service start.
    [Fact]
    public void AcquiresProductionOwnershipBeforeStartupEffects()
    {
        Assert.True(OperatingSystem.IsWindows());
        var root = Directory.CreateTempSubdirectory("s77-startup-");
        var scratch = Path.Combine(root.FullName, "observed.lock");
        try
        {
            var program = ReadComposition();
            var validate = program.IndexOf("options.ValidateServiceIdentity();", StringComparison.Ordinal);
            var ready = program.IndexOf("options.RequireSchedulerAnchorReadiness();", StringComparison.Ordinal);
            var acquire = program.IndexOf("Program.RetainSchedulerOwnership(options.AcquireSchedulerOwnership());", StringComparison.Ordinal);
            var metadata = program.IndexOf("Directory.CreateDirectory(metadataDirectory);", StringComparison.Ordinal);
            var schema = program.IndexOf("SqliteMetadataSchema.InitializeSingleNodeTestAsync(", StringComparison.Ordinal);
            var queue = program.IndexOf("var ownedRunnerQueues =", StringComparison.Ordinal);
            var acquiredBeforeEffects = validate >= 0 && validate < ready && ready < acquire &&
                acquire < metadata && acquire < schema && acquire < queue;
            var retainedForProcess = program.Contains("private static FileStream? _schedulerOwnership;", StringComparison.Ordinal) &&
                program.Contains("Interlocked.CompareExchange(ref _schedulerOwnership, handle, null)", StringComparison.Ordinal);

            var select = typeof(PhaseAPlatformOptions).GetMethod("AcquireSchedulerOwnership",
                BindingFlags.Instance | BindingFlags.NonPublic, null, [typeof(Func<string, FileStream>)], null);
            var production = Config(root, "production");
            production.ValidateServiceIdentity();
            production.RequireSchedulerAnchorReadiness(() => true);
            var acquireProduction = select?.CreateDelegate<Func<Func<string, FileStream>, FileStream?>>(production);
            string? observedPath = null;
            using var owned = acquireProduction?.Invoke(path =>
            {
                observedPath = path;
                return PhaseAPlatformOptions.OpenSchedulerOwnershipHandle(scratch);
            });
            var expected = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                "JiMuYun", "PhaseA", "node-owner", "scheduler.lock");
            var productionOwns = owned is { CanRead: true, CanWrite: true } &&
                string.Equals(expected, observedPath, StringComparison.Ordinal);
            var contenderDenied = false;
            if (owned is not null)
            {
                try
                {
                    using var contender = PhaseAPlatformOptions.OpenSchedulerOwnershipHandle(scratch);
                }
                catch (IOException error) when ((error.HResult & 0xffff) == 32)
                {
                    contenderDenied = true;
                }
            }
            var failurePropagates = false;
            try
            {
                using var unused = acquireProduction?.Invoke(_ => throw new IOException("isolated open unavailable"));
            }
            catch (IOException error) when (error.Message == "isolated open unavailable")
            {
                failurePropagates = true;
            }
            var entry = Config(root, "entry");
            entry.ValidateServiceIdentity();
            entry.RequireSchedulerAnchorReadiness(() => false);
            var acquireEntry = select?.CreateDelegate<Func<Func<string, FileStream>, FileStream?>>(entry);
            int entryCalls = 0;
            using var entryHandle = acquireEntry?.Invoke(_ =>
            {
                entryCalls++;
                throw new InvalidOperationException("Entry unexpectedly attempted to open");
            });

            output.WriteLine("S77_LOCAL_STARTUP:" + JsonSerializer.Serialize(new
            {
                acquiredBeforeEffects, retainedForProcess, productionOwns, contenderDenied, failurePropagates,
                entrySkipped = entryHandle is null && entryCalls == 0
            }));
        }
        finally
        {
            File.Delete(scratch);
            root.Delete(recursive: false);
        }
    }

    private static string ReadComposition()
    {
        for (var current = new DirectoryInfo(AppContext.BaseDirectory); current is not null; current = current.Parent)
        {
            var path = Path.Combine(current.FullName, "PhaseA.Platform", "Program.cs");
            if (File.Exists(path))
                return File.ReadAllText(path);
        }
        throw new DirectoryNotFoundException("The Phase A composition root was not found.");
    }

    private static PhaseAPlatformOptions Config(DirectoryInfo root, string role)
    {
        var options = new PhaseAPlatformOptions(
            HostedWorkspaceRoot: Path.Combine(root.FullName, "workspace"),
            HostedProjectLimit: 2, HttpsTermination: "caddy",
            AppBindUrl: "http://127.0.0.1:8080", PublicBaseUrl: "https://localhost",
            LlmGatewayProvider: "new-api", LlmGatewayBaseUrl: "https://localhost/v1",
            LlmGatewayTokenMode: "per-account", LlmGatewayBindingMode: "manual-admin",
            LlmCostStopLossPerRunCny: 2m, LlmCostStopLossDailyAccountCny: 20m,
            MetadataDatabasePath: Path.Combine(root.FullName, "metadata.sqlite3"),
            RepositoryRoot: root.FullName, PythonCommand: "py", GodotBin: null,
            DeliveryProfile: "fast-ship", AdminUsername: "unused", AdminPasswordHash: null,
            AdminTokenHash: null, TicketSigningSecret: null, WebPreviewSigningSecret: null,
            HostedContextSigningKeyRing: null, MaxConcurrentChats: 8, MaxConcurrentChatsPerAccount: 1,
            MaxConcurrentQuestionForms: 4, MaxConcurrentQuestionFormsPerAccount: 1,
            MaxConcurrentProjectCreations: 3, MaxConcurrentProjectCreationsPerAccount: 1,
            MaxConcurrentOtherRuns: 3, MaxConcurrentPrototypeCreations: 2, MaxConcurrentAssetGenerations: 2,
            MaxConcurrentWebPreviews: 3, MaxConcurrentWebPreviewsPerAccount: 1,
            Godot3WebPreviewExportTimeoutSeconds: 180, Godot3WebPreviewExportInactivityTimeoutSeconds: 45,
            MaxConcurrentAssetGenerationsPerAccount: 1, AiCodeMirrorBillingEnabled: false,
            AiCodeMirrorBaseUrl: "https://localhost", AiCodeMirrorCookie: null, AiCodeMirrorApiKeyName: null,
            AiCodeMirrorCodexHomeRoot: root.FullName, AssetAllowedUrlPrefixes: [])
        {
            PhaseServiceState = "test",
            NodeId = "s77-local",
            NodeScope = "single_node_test",
            NodeTopology = "single_service",
            AcceptNewAccounts = false,
            EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { role }
        };
        return options;
    }
}
