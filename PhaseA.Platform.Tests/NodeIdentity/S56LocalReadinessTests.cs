using System.Reflection;
using System.Text.Json;
using PhaseA.Platform.Configuration;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S56LocalReadinessTests(ITestOutputHelper output)
{
    [Fact]
    public void ObservesReadinessBeforeProductionInitialization()
    {
        var startup = File.ReadAllText(Path.Combine(
            RepositoryRoot(), "PhaseA.Platform", "Program.cs"));
        var identity = startup.IndexOf("options.ValidateServiceIdentity();", StringComparison.Ordinal);
        var readiness = startup.IndexOf("options.RequireSchedulerAnchorReadiness();", StringComparison.Ordinal);
        var firstEffect = startup.IndexOf("Directory.CreateDirectory(metadataDirectory);", StringComparison.Ordinal);
        var schema = startup.IndexOf("await SqliteMetadataSchema.InitializeSingleNodeTestAsync(", StringComparison.Ordinal);
        var queues = startup.IndexOf("builder.Services.AddSingleton(options);", StringComparison.Ordinal);
        var inOrder = identity >= 0 && identity < readiness && readiness < firstEffect &&
            readiness < schema && readiness < queues && startup.LastIndexOf(
                "options.RequireSchedulerAnchorReadiness();", StringComparison.Ordinal) == readiness;

        // The production gate is discovered at the owned .NET boundary so this same case
        // can observe the absence of startup integration before the required change.
        var gate = typeof(PhaseAPlatformOptions).GetMethod("RequireSchedulerAnchorReadiness",
            BindingFlags.Instance | BindingFlags.NonPublic, [typeof(Func<bool>)]);
        var entry = ReadDecision("entry", false, gate);
        var productionReady = ReadDecision("production", true, gate);
        var productionUnavailable = ReadDecision("production", false, gate);
        var combinedUnavailable = ReadDecision("entry,production", false, gate);
        output.WriteLine("S56_LOCAL:" + JsonSerializer.Serialize(new
        {
            inOrder, gateBound = gate is not null, entry, productionReady, productionUnavailable, combinedUnavailable
        }));
    }

    private static string RepositoryRoot()
    {
        for (var current = new DirectoryInfo(AppContext.BaseDirectory); current is not null; current = current.Parent)
        {
            if (File.Exists(Path.Combine(current.FullName, "PhaseA.Platform", "Program.cs")))
                return current.FullName;
        }
        throw new DirectoryNotFoundException("The Phase A source root was not found.");
    }

    private static object ReadDecision(string roles, bool readiness, MethodInfo? gate)
    {
        // Exercise the actual record and existing validation with explicitly configured,
        // inert options. No host, database, register, credentials, or ACL is used.
        var options = new PhaseAPlatformOptions(
            HostedWorkspaceRoot: Path.Combine(Path.GetTempPath(), "s56-local-unused"),
            HostedProjectLimit: 2, HttpsTermination: "caddy",
            AppBindUrl: "http://127.0.0.1:8080", PublicBaseUrl: "https://localhost",
            LlmGatewayProvider: "new-api", LlmGatewayBaseUrl: "https://localhost/v1",
            LlmGatewayTokenMode: "per-account", LlmGatewayBindingMode: "manual-admin",
            LlmCostStopLossPerRunCny: 2m, LlmCostStopLossDailyAccountCny: 20m,
            MetadataDatabasePath: Path.Combine(Path.GetTempPath(), "s56-local-unused", "metadata.sqlite3"),
            RepositoryRoot: RepositoryRoot(), PythonCommand: "py", GodotBin: null,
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
            AiCodeMirrorCodexHomeRoot: Path.GetTempPath(), AssetAllowedUrlPrefixes: [])
        {
            PhaseServiceState = "test",
            NodeId = "s56-local-ordinary",
            NodeScope = "single_node_test",
            NodeTopology = "single_service",
            AcceptNewAccounts = false,
            EnabledRoles = roles.Split(',').ToHashSet(StringComparer.Ordinal)
        };
        options.ValidateServiceIdentity();
        int calls = 0;
        bool allowed = true;
        Func<bool> read = () =>
        {
            calls++;
            return readiness;
        };
        try
        {
            gate?.Invoke(options, [read]);
        }
        catch (TargetInvocationException ex) when (ex.InnerException is PhaseAPlatformConfigException)
        {
            allowed = false;
        }

        return new { calls, allowed, production = options.ProductionRoleEnabled, entry = options.EntryRoleEnabled };
    }
}
