using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using PhaseA.Platform.Security;
using Xunit;

namespace PhaseA.S8.IsolatedContract;

// ADR-0061: use the real ASP.NET entry role without acquiring the machine scheduler.
public sealed class OwnershipEnvelopeObservations
{
    [Fact]
    public async Task EntryRoleUsesCompatibleRedactedErrors()
    {
        var evidenceRoot = Environment.GetEnvironmentVariable("S8_HOST_PROOF_ROOT")
            ?? throw new InvalidOperationException("The caller must supply the isolated proof directory.");
        if (Directory.Exists(evidenceRoot))
            throw new InvalidOperationException("Use a new isolated proof directory.");
        Directory.CreateDirectory(evidenceRoot);
        Directory.CreateDirectory(Path.Combine(evidenceRoot, "wwwroot"));
        var ephemeral = Convert.ToBase64String(RandomNumberGenerator.GetBytes(32));
        var settings = new Dictionary<string, string>
        {
            ["APP_BIND_URL"] = "http://127.0.0.1:58481",
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["PHASEA_LOGIN_ENDPOINT"] = "https://login.example.invalid",
            ["PHASEA_WORKBENCH_ENDPOINT"] = "https://workbench.example.invalid",
            ["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid",
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PHASEA_NODE_ID"] = "s8-isolated-http",
            ["PHASEA_NODE_SCOPE"] = "single_node_test",
            ["PHASEA_NODE_TOPOLOGY"] = "single_service",
            ["PHASEA_ENABLED_ROLES"] = "entry",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(ephemeral),
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(evidenceRoot, "metadata.sqlite3"),
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(evidenceRoot, "workspaces"),
            ["PHASEA_REPOSITORY_ROOT"] = evidenceRoot,
        };
        var previous = settings.ToDictionary(item => item.Key, item => Environment.GetEnvironmentVariable(item.Key));
        try
        {
            foreach (var setting in settings)
                Environment.SetEnvironmentVariable(setting.Key, setting.Value);

            using var template = new WebApplicationFactory<Program>();
            using var factory = template.WithWebHostBuilder(builder =>
                builder.UseContentRoot(evidenceRoot).UseEnvironment("Production"));
            using var client = factory.CreateClient(new() { AllowAutoRedirect = false });

            using var old = await client.GetAsync("/api/session");
            client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", ephemeral);
            using var role = await client.GetAsync("/api/projects");
            using var session = await client.GetAsync("/api/session");
            var observations = new[]
            {
                await Read("anonymous", old),
                await Read("entry_role", role),
                await Read("node_binding", session),
            };
            var payload = JsonSerializer.Serialize(observations, new JsonSerializerOptions { WriteIndented = true });
            if (payload.Contains(ephemeral, StringComparison.Ordinal) ||
                payload.Contains(settings["PHASEA_ADMIN_TOKEN_HASH"], StringComparison.Ordinal))
                throw new InvalidOperationException("A response contained the disposable identity.");
            await File.WriteAllTextAsync(Path.Combine(evidenceRoot, "observations.json"), payload);
            Assert.Equal(HttpStatusCode.Unauthorized, old.StatusCode);
            Assert.Equal(HttpStatusCode.Forbidden, role.StatusCode);
            Assert.Equal(HttpStatusCode.Conflict, session.StatusCode);
            Assert.All(observations, row => Assert.True(row.NoStore, row.Control));
            Assert.Equal("authentication_required", observations[0].Body.GetProperty("error").GetString());
            var owners = new[] { (observations[1], "role_disabled"), (observations[2], "node_binding_unavailable") };
            Assert.All(owners, pair =>
            {
                var (row, expectedCode) = pair;
                var body = row.Body;
                var hasCode = body.TryGetProperty("code", out var code) && code.GetString() == expectedCode;
                var hasRequestId = body.TryGetProperty("requestId", out var requestId)
                    && !string.IsNullOrWhiteSpace(requestId.GetString());
                var hasMessage = body.TryGetProperty("message", out var message)
                    && !string.IsNullOrWhiteSpace(message.GetString());
                var hasDetails = body.TryGetProperty("details", out var details)
                    && details.ValueKind == JsonValueKind.Object
                    && details.EnumerateObject().Count() == 1
                    && details.TryGetProperty("operation", out var operation)
                    && operation.ValueKind == JsonValueKind.String
                    && operation.GetString() is { Length: > 0 } name
                    && name.All(c => c is >= 'a' and <= 'z' or >= '0' and <= '9' or '_');
                Assert.True(hasCode && hasRequestId && hasMessage && hasDetails,
                    "FAILURE_ID:S206_OWNERSHIP_ERRORS_KEEP_LEGACY_AND_REDACTED_CONTRACT " + row.Control);
            });
        }
        finally
        {
            foreach (var setting in previous)
                Environment.SetEnvironmentVariable(setting.Key, setting.Value);
        }
    }

    private static async Task<Observation> Read(string control, HttpResponseMessage response)
    {
        var raw = await response.Content.ReadAsStringAsync();
        using var json = JsonDocument.Parse(raw);
        return new(control, (int)response.StatusCode, response.Headers.CacheControl?.NoStore == true,
                   json.RootElement.Clone());
    }

    private sealed record Observation(string Control, int Status, bool NoStore, JsonElement Body);
}
