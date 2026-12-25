using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Sockets;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Runs;
using System.Net.Http.Json;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD15: enforce cookie scope and bounded entry diagnostics.
[Collection("S206 persistence environment")]
public sealed class EntryBoundaryTests
{
    [Theory]
    [InlineData("login.example.invalid")]
    [InlineData("workbench.example.invalid")]
    [InlineData("public.example.invalid")]
    public void SessionHostCannotServeActiveContentOnAnotherPort(string host)
    {
            var settings = new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s38-unused-workspace"),
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PUBLIC_BASE_URL"] = "https://public.example.invalid/",
                ["PHASEA_NODE_ID"] = "s38-config-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "entry,production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                ["PHASEA_LOGIN_ENDPOINT"] = "https://login.example.invalid/sign-in",
                ["PHASEA_WORKBENCH_ENDPOINT"] = "https://workbench.example.invalid/projects",
                ["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid/",
            };

        PhaseAPlatformOptionsLoader.FromDictionary(settings).ValidateServiceIdentity();
        settings["PHASEA_ACTIVE_CONTENT_ORIGIN"] = $"https://{host}:8443/";
        Assert.Throws<PhaseAPlatformConfigException>(() =>
            PhaseAPlatformOptionsLoader.FromDictionary(settings).ValidateServiceIdentity());
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task BindingErrorsAreBoundedWithoutWriting(bool bound)
    {
        const string label = "instance-a";
        var home = Path.Combine(S206TestSupport.CreateOwnedFixtureRoot("entry-contract-"), "entry");
        if (Directory.Exists(home) || File.Exists(home))
            throw new InvalidOperationException("The scratch tree already exists.");
        var candidateAssembly = typeof(PhaseAMetadataStore).Assembly;
        var workspaces = Path.Combine(home, "workspaces");
        Directory.CreateDirectory(workspaces);
        Directory.CreateDirectory(Path.Combine(home, "wwwroot"));
        var database = Path.Combine(home, "fixture.sqlite3");
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        using var socket = new TcpListener(IPAddress.Loopback, 0);
        socket.Start();
        var address = "http://127.0.0.1:" + ((IPEndPoint)socket.LocalEndpoint).Port;
        socket.Stop();

        const string node = "s31-bound-diagnostic-node";
        var ephemeralAdmin = Guid.NewGuid().ToString("N");
        var settings = new Dictionary<string, string?>
        {
            ["ASPNETCORE_URLS"] = address,
            ["APP_BIND_URL"] = address,
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["PHASEA_REPOSITORY_ROOT"] = home,
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PHASEA_NODE_ID"] = node,
            ["PHASEA_INSTANCE_ID"] = label,
            ["PHASEA_NODE_SCOPE"] = "single_node_test",
            ["PHASEA_NODE_TOPOLOGY"] = "single_service",
            ["PHASEA_ENABLED_ROLES"] = "entry",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "true",
            ["PHASEA_LOGIN_ENDPOINT"] = "https://login.example.invalid/",
            ["PHASEA_WORKBENCH_ENDPOINT"] = "https://workbench.example.invalid/",
            ["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid/",
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(ephemeralAdmin),
            ["Logging__LogLevel__Default"] = "Warning",

        };
        string? ordinaryToken = null;
        if (bound)
        {
            var install = new Dictionary<string,string?>(settings) { ["PHASEA_ENABLED_ROLES"] = "entry,production" };
            var options = PhaseAPlatformOptionsLoader.FromDictionary(install);
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var store = new PhaseAMetadataStore(connection, options);
            ordinaryToken = (await store.CreateUserAccountAsync("fixture-normal", 1)).Token;
        }
        var previous = settings.Keys.ToDictionary(key => key, key => Environment.GetEnvironmentVariable(key));
        foreach (var setting in settings) Environment.SetEnvironmentVariable(setting.Key, setting.Value);

        var built = new TaskCompletionSource<IHost>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var observers = DiagnosticListener.AllListeners.Subscribe(new S31Observe<DiagnosticListener>(listener =>
        {
            if (listener.Name != "Microsoft.Extensions.Hosting") return;
            listener.Subscribe(new S31Observe<KeyValuePair<string, object?>>(item =>
            {
                if (item.Key == "HostBuilt" && item.Value is IHost host
                    && host.Services.GetService<PhaseAPlatformOptions>() is { } active
                    && active.MetadataDatabasePath == database && active.AppBindUrl == address)
                    built.TrySetResult(host);
            }));
        }));
        var entry = candidateAssembly.EntryPoint ?? throw new InvalidOperationException("Product entry missing.");
        var running = Task.Run(async () =>
        {
            if (entry.Invoke(null, [new string[] { "--contentRoot", home }]) is Task task)
                await task;
        });
        IHost? observed = null;

        try
        {
            var wake = await Task.WhenAny(built.Task, running, Task.Delay(TimeSpan.FromSeconds(12)));
            if (wake == running) await running;
            if (wake != built.Task) throw new InvalidOperationException("The candidate did not build the test host.");
            observed = await built.Task;
            var options = observed.Services.GetRequiredService<PhaseAPlatformOptions>();
            if (!options.EntryRoleEnabled || options.ProductionRoleEnabled || options.InstanceId != label)
                throw new InvalidOperationException("The active host must be entry-only with the requested label.");
            using var client = new HttpClient(new HttpClientHandler { UseProxy = false })
            {
                BaseAddress = new Uri(address), Timeout = TimeSpan.FromSeconds(3),
            };
            var healthy = false;
            for (var attempt = 0; attempt < 40; attempt++)
            {
                try
                {
                    using var check = await client.GetAsync("/healthz");
                    if (check.IsSuccessStatusCode) { healthy = true; break; }
                }
                catch (HttpRequestException) { }
                if (running.IsCompleted) await running;
                await Task.Delay(100);
            }
            if (!healthy) throw new InvalidOperationException("The fixture listener did not become ready.");

            if (bound)
            {
                client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", ordinaryToken);
                using var denied = await client.GetAsync("/api/admin/node-binding");
                Assert.Equal(HttpStatusCode.Forbidden, denied.StatusCode);
                Assert.True(denied.Headers.CacheControl?.NoStore);
                using var result = JsonDocument.Parse(await denied.Content.ReadAsStringAsync());
                Assert.False(result.RootElement.TryGetProperty("nodeId", out _));
                foreach (var key in new[] {"error","code"})
                    Assert.Equal("admin_required", result.RootElement.GetProperty(key).GetString());
                foreach (var key in new[] {"message","requestId"})
                    Assert.False(string.IsNullOrWhiteSpace(result.RootElement.GetProperty(key).GetString()));
                return;
            }
            async Task<string> Accounts()
            {
                await using var db = new SqliteConnection(connection);
                await db.OpenAsync();
                await using var cmd = db.CreateCommand();
                cmd.CommandText = "SELECT id,home_node_id,(SELECT count(*) FROM node_binding) FROM accounts ORDER BY id";
                await using var reader = await cmd.ExecuteReaderAsync();
                var rows = new List<string>();
                while (await reader.ReadAsync())
                {
                    Assert.Equal(0L, reader.GetInt64(2));
                    rows.Add(reader.GetString(0) + ":" + reader.GetValue(1));
                }
                Assert.NotEmpty(rows);
                return string.Join("|",rows);
            }
            client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", ephemeralAdmin);
            var initial = await Accounts();
            using var create = await client.PostAsJsonAsync("/api/admin/users", new { username = "fixture-normal", projectLimit = 1 });
            using var diagnostic = await client.GetAsync("/api/admin/node-binding");
            Assert.Equal(initial, await Accounts());
            Assert.Equal(HttpStatusCode.ServiceUnavailable, create.StatusCode);
            Assert.Equal(HttpStatusCode.NotFound, diagnostic.StatusCode);
            foreach (var response in new[] {create, diagnostic})
            {
                Assert.True(response.Headers.CacheControl?.NoStore);
                using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                foreach (var key in new[] {"error","code"})
                    Assert.Equal("node_binding_unavailable", body.RootElement.GetProperty(key).GetString());
                foreach (var key in new[] {"message","requestId"})
                    Assert.False(string.IsNullOrWhiteSpace(body.RootElement.GetProperty(key).GetString()));
            }
        }
        finally
        {
            if (observed is not null)
            {
                observed.Services.GetRequiredService<IHostApplicationLifetime>().StopApplication();
                await running.WaitAsync(TimeSpan.FromSeconds(15));
            }

            foreach (var setting in previous) Environment.SetEnvironmentVariable(setting.Key, setting.Value);
        }
    }
    private sealed class S31Observe<T>(Action<T> handle) : IObserver<T>
    {
        public void OnNext(T value) => handle(value);
        public void OnCompleted() { }
        public void OnError(Exception error) { }
    }
}
