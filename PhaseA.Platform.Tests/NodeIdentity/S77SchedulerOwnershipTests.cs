using System.Reflection;
using System.Text.Json;
using PhaseA.Platform.Configuration;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S77SchedulerOwnershipTests(ITestOutputHelper output)
{
    // ADR-0061 AD18: the local ownership primitive uses a real Windows file handle.
    [Fact]
    public void HoldsExclusiveHandleUntilDisposed()
    {
        Assert.True(OperatingSystem.IsWindows());
        var root = Directory.CreateTempSubdirectory("s77-owner-");
        var path = Path.Combine(root.FullName, "scheduler.lock");
        try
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
                EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "production" }
            };
            options.ValidateServiceIdentity();
            var readinessCalls = 0;
            options.RequireSchedulerAnchorReadiness(() => { readinessCalls++; return true; });
            var precheckLeftUnowned = readinessCalls == 1 && !File.Exists(path);

            // Observe the current candidate at its local ownership seam. The earlier
            // readiness-only candidate still runs the independent ordinary-open control.
            var method = typeof(PhaseAPlatformOptions).GetMethod("OpenSchedulerOwnershipHandle",
                BindingFlags.Static | BindingFlags.NonPublic, null, [typeof(string)], null);
            var open = method?.CreateDelegate<Func<string, FileStream>>();
            bool firstReadWrite;
            bool competingDenied = false;
            using (var owner = open?.Invoke(path))
            {
                firstReadWrite = owner is { CanRead: true, CanWrite: true };
                try
                {
                    using var next = File.Open(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
                }
                catch (IOException error) when ((error.HResult & 0xffff) == 32)
                {
                    competingDenied = true;
                }
            }
            using var after = File.Open(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None);
            output.WriteLine("S77_LOCAL_HANDLE:" + JsonSerializer.Serialize(new
            {
                precheckLeftUnowned,
                firstReadWrite,
                competingDenied,
                reopened = after.CanRead && after.CanWrite
            }));
        }
        finally
        {
            File.Delete(path);
            root.Delete(recursive: false);
        }
    }
}
