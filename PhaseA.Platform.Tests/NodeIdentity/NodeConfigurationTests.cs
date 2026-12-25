using System.Text.Json;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using Xunit;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class NodeConfigurationTests(ITestOutputHelper output)
{
    [Fact]
    public void IndependentTopologyAndConsumerLimitsObservations()
    {
        PhaseAPlatformOptions Options(string topology) => S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_NODE_TOPOLOGY"] = topology,
        });
        var ordinary = Options("single_service");
        ordinary.ValidateServiceIdentity();
        var variants = new List<object>();
        foreach (var topology in new[] { "single_service", "independent", "multi_dotnet" })
        {
            try
            {
                var options = Options(topology);
                options.ValidateServiceIdentity();
                variants.Add(new { topology, permitted = true, error = (string?)null });
            }
            catch (PhaseAPlatformConfigException error)
            {
                variants.Add(new { topology, permitted = false, error = (string?)error.Message });
            }
        }
        var capacity = ordinary.ReadLocalNodeCapacity(null);
        output.WriteLine("S206_S88_TOPOLOGY:" + JsonSerializer.Serialize(new
        {
            variants, capacity,
            defaults = new
            {
                ordinary.MaxConcurrentChats, ordinary.MaxConcurrentChatsPerAccount,
                ordinary.MaxConcurrentQuestionForms, ordinary.MaxConcurrentQuestionFormsPerAccount,
                ordinary.MaxConcurrentProjectCreations, ordinary.MaxConcurrentProjectCreationsPerAccount,
                ordinary.MaxConcurrentOtherRuns, ordinary.MaxConcurrentPrototypeCreations,
                ordinary.MaxConcurrentAssetGenerations, ordinary.MaxConcurrentAssetGenerationsPerAccount,
                ordinary.MaxConcurrentWebPreviews, ordinary.MaxConcurrentWebPreviewsPerAccount,
                ordinary.Godot3WebPreviewExportTimeoutSeconds, ordinary.Godot3WebPreviewExportInactivityTimeoutSeconds,
                HeavyRunnerQueueService.DefaultMaxConcurrentOtherRuns,
            },
        }));
    }

    // ADR-0061: this real parser observation is supplementary, never provenance/authority proof.
    // ADR-0061: real existing parser/HTTPS validation; source claim assessment remains in Python.
    // ADR-0061: real built metadata and a fresh shared in-memory schema; no deployment or WAL claim.
    [Fact]
    public async Task StackPinsAndWindowsConstraintsPreserved()
    {
        var platform = typeof(PhaseAPlatformOptionsLoader).Assembly;
        var configuration = new DirectoryInfo(AppContext.BaseDirectory).Parent!.Name;
        var productionOutput = Path.Combine(S206TestSupport.RepositoryRoot, "PhaseA.Platform", "bin", configuration, "net8.0");
        var depsPath = Path.Combine(productionOutput, "PhaseA.Platform.deps.json");
        using var deps = JsonDocument.Parse(File.ReadAllBytes(depsPath));
        var libraries = deps.RootElement.GetProperty("libraries").EnumerateObject().Select(x => x.Name).Order().ToArray();
        var sourceDll = Path.Combine(productionOutput, "PhaseA.Platform.dll");
        var connectionString = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = "stack-" + Guid.NewGuid().ToString("N"), Mode = Microsoft.Data.Sqlite.SqliteOpenMode.Memory,
            Cache = Microsoft.Data.Sqlite.SqliteCacheMode.Shared, Pooling = false
        }.ToString();
        await using var connection = new Microsoft.Data.Sqlite.SqliteConnection(connectionString);
        await connection.OpenAsync();
        await SqliteMetadataSchema.InitializeAsync(connectionString);
        await using var command = connection.CreateCommand();
        command.CommandText = "SELECT sqlite_version();";
        var engine = (string)(await command.ExecuteScalarAsync())!;
        command.CommandText = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='accounts';";
        var schemaTables = Convert.ToInt64(await command.ExecuteScalarAsync());
        command.CommandText = "PRAGMA database_list;";
        var databases = new List<object>();
        await using (var rows = await command.ExecuteReaderAsync())
            while (await rows.ReadAsync()) databases.Add(new { name = rows.GetString(1), file = rows.GetString(2) });
        output.WriteLine("S206_STACK:" + JsonSerializer.Serialize(new
        {
            schema = "s206.built-stack.v1", framework = System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription,
            platform = StackAssemblyMetadata(platform), test = StackAssemblyMetadata(GetType().Assembly),
            aspnet = StackAssemblyMetadata(typeof(Microsoft.AspNetCore.Builder.WebApplication).Assembly),
            sqlite = StackAssemblyMetadata(typeof(Microsoft.Data.Sqlite.SqliteConnection).Assembly),
            batteries = StackAssemblyMetadata(typeof(SQLitePCL.Batteries_V2).Assembly),
            schemaOwnerAssembly = typeof(SqliteMetadataSchema).Assembly.GetName().FullName,
            builtAssemblyIdentity = System.Reflection.AssemblyName.GetAssemblyName(sourceDll).FullName,
            builtAssemblySha256 = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(sourceDll))).ToLowerInvariant(),
            depsTarget = deps.RootElement.GetProperty("runtimeTarget").GetProperty("name").GetString(),
            depsSha256 = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(depsPath))).ToLowerInvariant(),
            sqliteLibraries = libraries.Where(x => x.Contains("sqlite", StringComparison.OrdinalIgnoreCase)).ToArray(),
            engineVersion = engine, schemaAccountsTables = schemaTables, databases,
            isWindows = OperatingSystem.IsWindows(), osDescription = System.Runtime.InteropServices.RuntimeInformation.OSDescription
        }));
    }

    // ADR-0061 AD15: actual protected configuration parsing without a service or credentials.
    [Fact]
    public void ProtectedEndpointStartupConfigurationObservation()
    {
        var rows = new List<object>();
        var cases = new Dictionary<string, Action<Dictionary<string, string?>>>
        {
            ["distinct"] = _ => { },
            ["changed-workbench"] = settings => settings["PHASEA_WORKBENCH_ENDPOINT"] = "https://next.example.invalid/projects",
            ["missing-purpose"] = settings => settings.Remove("PHASEA_LOGIN_ENDPOINT"),
            ["insecure-purpose"] = settings => settings["PHASEA_WORKBENCH_ENDPOINT"] = "http://workbench.example.invalid/projects",
            ["content-with-path"] = settings => settings["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid/path",
            ["content-login-origin"] = settings => settings["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://login.example.invalid/",
            ["content-workbench-origin"] = settings => settings["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://workbench.example.invalid/",
            ["content-public-origin"] = settings => settings["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://public.example.invalid/",
            ["unsupported-topology"] = settings => settings["PHASEA_NODE_TOPOLOGY"] = "independent_services",
            ["missing-node"] = settings => settings.Remove("PHASEA_NODE_ID"),
            ["missing-roles"] = settings => settings.Remove("PHASEA_ENABLED_ROLES"),
            ["development-entry"] = settings => { settings["PHASEA_SERVICE_STATE"] = "development"; settings["PHASEA_ENABLED_ROLES"] = "entry"; },
            ["production-state-entry"] = settings => { settings["PHASEA_SERVICE_STATE"] = "production"; settings["PHASEA_ENABLED_ROLES"] = "entry"; },
        };
        foreach (var (name, change) in cases)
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
            change(settings);
            try
            {
                var options = PhaseAPlatformOptionsLoader.FromDictionary(settings);
                options.ValidateServiceIdentity();
                var purposes = options.GetType().GetProperty("EndpointPurposes")?.GetValue(options);
                string? Read(string name) => purposes?.GetType().GetProperty(name)?.GetValue(purposes)?.ToString();
                rows.Add(new
                {
                    name, rejected = false, options.NodeId, options.EntryRoleEnabled, options.ProductionRoleEnabled,
                    login = Read("LoginEndpoint"), workbench = Read("WorkbenchEndpoint"), content = Read("ActiveContentOrigin"),
                });
            }
            catch (PhaseAPlatformConfigException)
            {
                rows.Add(new { name, rejected = true });
            }
        }
        output.WriteLine("S206_S38_PROTECTED_CONFIG:" + JsonSerializer.Serialize(rows));
    }

    // ADR-0061 AD15/AD23: use the actual entry-only read endpoint and a private test database.
    [Fact]
    public async Task OrdinaryEndpointPurposesOperatorReadback()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s38-readonly-");
        Directory.CreateDirectory(root);
        var testIdentity = Guid.NewGuid().ToString("N");
        var nodeId = "test-physical-node";
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3"),
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_NODE_ID"] = nodeId,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseA.Platform.Security.PhaseAAuth.HashTokenForStorage(testIdentity),
            ["PHASEA_LOGIN_ENDPOINT"] = "https://login.example.invalid/",
            ["PHASEA_WORKBENCH_ENDPOINT"] = "https://workbench.example.invalid/",
            ["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid/",
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = options.MetadataDatabasePath,
            Pooling = false,
        }.ToString();
        var configured = options.EndpointPurposes
            ?? throw new InvalidOperationException("The three fixture endpoints did not load.");
        // Only the isolated SQLite input is initialized, with no projects or Windows registration.
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        await using var host = await S206OwnedHost.StartAsync(root, testIdentity, acceptNewAccounts: false,
            nodeId: nodeId, enabledRoles: "entry", repositoryRoot: options.RepositoryRoot);
        Assert.True(host.Started);
        using var client = host.Client();
        using var response = await client.GetAsync("/api/session");
        Assert.True(response.IsSuccessStatusCode, "The normal read-only session did not return its established success.");
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        var value = body.RootElement;
        var owner = value.GetProperty("ownership");

        string? Read(JsonElement element, string key) =>
            element.ValueKind == JsonValueKind.Object && element.TryGetProperty(key, out var property) &&
            property.ValueKind == JsonValueKind.String ? property.GetString() : null;

        value.TryGetProperty("endpointPurposes", out var purposes);
        bool? contentSession = null;
        if (purposes.ValueKind == JsonValueKind.Object &&
            purposes.TryGetProperty("activeContentReceivesPlatformSession", out var eligible) &&
            eligible.ValueKind is JsonValueKind.False or JsonValueKind.True)
            contentSession = eligible.GetBoolean();

        output.WriteLine("S206_S38_PURPOSE_READBACK:" + JsonSerializer.Serialize(new
        {
            configured = new
            {
                loginEndpoint = configured.LoginEndpoint.AbsoluteUri,
                workbenchEndpoint = configured.WorkbenchEndpoint.AbsoluteUri,
                activeContentOrigin = configured.ActiveContentOrigin.AbsoluteUri,
            },
            readback = new
            {
                loginEndpoint = Read(purposes, "loginEndpoint"),
                workbenchEndpoint = Read(purposes, "workbenchEndpoint"),
                activeContentOrigin = Read(purposes, "activeContentOrigin"),
            },
            contentSession, nodeId = Read(owner, "nodeId"), homeNodeId = Read(owner, "homeNodeId"),
            roles = owner.GetProperty("enabledRoles").EnumerateArray().Select(role => role.GetString()).ToArray(),
            authenticated = value.GetProperty("authenticated").GetBoolean(),
            responseSetsSession = response.Headers.Contains("Set-Cookie"),
            noStore = response.Headers.CacheControl?.NoStore == true,
        }));
    }

    private static object StackAssemblyMetadata(System.Reflection.Assembly assembly)
    {
        var target = assembly.GetCustomAttributes(typeof(System.Runtime.Versioning.TargetFrameworkAttribute), false)
            .Cast<System.Runtime.Versioning.TargetFrameworkAttribute>().SingleOrDefault()?.FrameworkName;
        var name = assembly.GetName();
        return new
        {
            name = name.Name, identity = name.FullName, version = name.Version!.ToString(), target,
            productVersion = System.Diagnostics.FileVersionInfo.GetVersionInfo(assembly.Location).ProductVersion,
            sha256 = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(assembly.Location))).ToLowerInvariant()
        };
    }

    // ADR-0061 AD15: actual identity validation fails closed without any service/network action.
    [Fact]
    public void O_116AC63F1FFB()
    {
        var observations = new List<object>();
        foreach (var topology in new[] { "single_service", "independent_services", "cross_host" })
        {
            var settings = new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "topology-" + Guid.NewGuid().ToString("N")),
                ["PHASEA_SERVICE_STATE"] = "test", ["PHASEA_NODE_ID"] = "isolated-config-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test", ["PHASEA_NODE_TOPOLOGY"] = topology,
                ["PHASEA_ENABLED_ROLES"] = "entry,production", ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false"
            };
            var rejected = false; string? diagnostic = null;
            PhaseAPlatformOptions? configuration = null;
            try { configuration = PhaseAPlatformOptionsLoader.FromDictionary(settings); configuration.ValidateServiceIdentity(); }
            catch (PhaseAPlatformConfigException error) { rejected = true; diagnostic = error.Message; }
            observations.Add(new { requested = topology, actual = configuration?.NodeTopology, parserReturned = configuration is not null, rejected, diagnostic,
                node = configuration?.NodeId, scope = configuration?.NodeScope, roles = configuration?.EnabledRoles.Order().ToArray() });
        }
        output.WriteLine("S206_TOPOLOGY_BOUNDARY:" + JsonSerializer.Serialize(new
        {
            schema = "s206.config-topology-boundary.v1", observations,
            sourceHashes = new[] { "PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs", "PhaseA.Platform/Configuration/PhaseAPlatformOptionsLoader.cs",
                "docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md", "docs/workflows/phase-service-node-identity-and-roles.md" }
                .ToDictionary(p => p, p => Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(Path.Combine(S206TestSupport.RepositoryRoot, p)))).ToLowerInvariant())
        }));
    }

    [Fact]
    public void O_3541A1914CAF()
    {
        var settings = new Dictionary<string, string?>
        {
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s162-scope-" + Guid.NewGuid().ToString("N"))
        };
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(settings);
        settings["PUBLIC_BASE_URL"] = "http://localhost";
        var insecureRejected = false;
        try { _ = PhaseAPlatformOptionsLoader.FromDictionary(settings); }
        catch (PhaseAPlatformConfigException) { insecureRejected = true; }
        output.WriteLine("S206_SCOPE_BOUNDARY:" + JsonSerializer.Serialize(new
        {
            @case = "O-3541A1914CAF", phaseServiceState = configuration.PhaseServiceState,
            httpsAccepted = Uri.TryCreate(configuration.PublicBaseUrl, UriKind.Absolute, out var publicUrl) && publicUrl.Scheme == Uri.UriSchemeHttps,
            insecurePublicUrlRejected = insecureRejected,
            actualConfigurationType = configuration.GetType().FullName,
            productionRoleEnabled = configuration.ProductionRoleEnabled
        }));
    }

    // ADR-0061: real existing parser/HTTPS validation; source claim assessment remains in Python.
    [Fact]
    public void O_57C432D34201()
    {
        var settings = new Dictionary<string, string?>
        {
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s162-scope-" + Guid.NewGuid().ToString("N"))
        };
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(settings);
        settings["PUBLIC_BASE_URL"] = "http://localhost";
        var insecureRejected = false;
        try { _ = PhaseAPlatformOptionsLoader.FromDictionary(settings); }
        catch (PhaseAPlatformConfigException) { insecureRejected = true; }
        output.WriteLine("S206_SCOPE_BOUNDARY:" + JsonSerializer.Serialize(new
        {
            @case = "O-57C432D34201", phaseServiceState = configuration.PhaseServiceState,
            httpsAccepted = Uri.TryCreate(configuration.PublicBaseUrl, UriKind.Absolute, out var publicUrl) && publicUrl.Scheme == Uri.UriSchemeHttps,
            insecurePublicUrlRejected = insecureRejected,
            actualConfigurationType = configuration.GetType().FullName,
            productionRoleEnabled = configuration.ProductionRoleEnabled
        }));
    }

    // ADR-0061: real existing parser/HTTPS validation; source claim assessment remains in Python.
    [Fact]
    public void O_5FB690F6AA79()
    {
        var settings = new Dictionary<string, string?>
        {
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s162-scope-" + Guid.NewGuid().ToString("N"))
        };
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(settings);
        settings["PUBLIC_BASE_URL"] = "http://localhost";
        var insecureRejected = false;
        try { _ = PhaseAPlatformOptionsLoader.FromDictionary(settings); }
        catch (PhaseAPlatformConfigException) { insecureRejected = true; }
        output.WriteLine("S206_SCOPE_BOUNDARY:" + JsonSerializer.Serialize(new
        {
            @case = "O-5FB690F6AA79", phaseServiceState = configuration.PhaseServiceState,
            httpsAccepted = Uri.TryCreate(configuration.PublicBaseUrl, UriKind.Absolute, out var publicUrl) && publicUrl.Scheme == Uri.UriSchemeHttps,
            insecurePublicUrlRejected = insecureRejected,
            actualConfigurationType = configuration.GetType().FullName,
            productionRoleEnabled = configuration.ProductionRoleEnabled
        }));
    }

    // ADR-0061: real existing parser/HTTPS validation; source claim assessment remains in Python.
    [Fact]
    public void O_B6F8A8621F40()
    {
        var settings = new Dictionary<string, string?>
        {
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s162-scope-" + Guid.NewGuid().ToString("N"))
        };
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(settings);
        settings["PUBLIC_BASE_URL"] = "http://localhost";
        var insecureRejected = false;
        try { _ = PhaseAPlatformOptionsLoader.FromDictionary(settings); }
        catch (PhaseAPlatformConfigException) { insecureRejected = true; }
        output.WriteLine("S206_SCOPE_BOUNDARY:" + JsonSerializer.Serialize(new
        {
            @case = "O-B6F8A8621F40", phaseServiceState = configuration.PhaseServiceState,
            httpsAccepted = Uri.TryCreate(configuration.PublicBaseUrl, UriKind.Absolute, out var publicUrl) && publicUrl.Scheme == Uri.UriSchemeHttps,
            insecurePublicUrlRejected = insecureRejected,
            actualConfigurationType = configuration.GetType().FullName,
            productionRoleEnabled = configuration.ProductionRoleEnabled
        }));
    }

    // ADR-0061: real existing parser/HTTPS validation; source claim assessment remains in Python.
    [Fact]
    public void O_E0AF971772C4()
    {
        var settings = new Dictionary<string, string?>
        {
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s162-scope-" + Guid.NewGuid().ToString("N"))
        };
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(settings);
        settings["PUBLIC_BASE_URL"] = "http://localhost";
        var insecureRejected = false;
        try { _ = PhaseAPlatformOptionsLoader.FromDictionary(settings); }
        catch (PhaseAPlatformConfigException) { insecureRejected = true; }
        output.WriteLine("S206_SCOPE_BOUNDARY:" + JsonSerializer.Serialize(new
        {
            @case = "O-E0AF971772C4", phaseServiceState = configuration.PhaseServiceState,
            httpsAccepted = Uri.TryCreate(configuration.PublicBaseUrl, UriKind.Absolute, out var publicUrl) && publicUrl.Scheme == Uri.UriSchemeHttps,
            insecurePublicUrlRejected = insecureRejected,
            actualConfigurationType = configuration.GetType().FullName,
            productionRoleEnabled = configuration.ProductionRoleEnabled
        }));
    }

    [Fact]
    public void O_A45D4EDED200()
    {
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_SERVICE_STATE"] = "test",
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s162-provenance-" + Guid.NewGuid().ToString("N"))
        });
        output.WriteLine("S206_SOURCE_PROVENANCE:" + JsonSerializer.Serialize(new
        {
            entry = "PhaseAPlatformOptionsLoader.FromDictionary", phaseServiceState = configuration.PhaseServiceState,
            actualConfigurationType = configuration.GetType().FullName,
            productionRoleEnabled = configuration.ProductionRoleEnabled
        }));
    }

    [Fact]
    public async Task O_C8FCBDB2A9F7()
    {
        var observations = new List<object>();
        foreach (var phase in new[] { "development", "test", "production" })
        {
            // Directly exercise the declared current production parser, without creating a substitute.
            var parsed = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
                ["PHASEA_SERVICE_STATE"] = phase,
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-options-" + Guid.NewGuid().ToString("N"))
            });
            Assert.Equal(phase, parsed.PhaseServiceState);
            foreach (var roles in new string?[] { null, "", "unknown", "entry", "production", "entry,production" })
                observations.Add(await S206TestSupport.ObserveRoleAsync(phase, roles));
        }
        Assert.Equal(18, observations.Count);
        output.WriteLine("S206_ROLE_OBSERVATIONS:" + JsonSerializer.Serialize(observations));
    }

    [Fact]
    public async Task O_C145D65BFB3C()
    {
        var root = Path.Combine(Path.GetTempPath(), "s206-capacity-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3"),
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces")
        });
        var connection = "Data Source=" + options.MetadataDatabasePath;
        await SqliteMetadataSchema.InitializeAsync(connection);
        var store = new PhaseAMetadataStore(connection, options);
        var first = await store.CreateUserAccountAsync("capacity-one", 1);
        var second = await store.CreateUserAccountAsync("capacity-two", 1);
        var observations = new List<object>();
        foreach (var policy in new[] { true, false })
            observations.Add(await S206TestSupport.ObserveRoleAsync("test", "entry,production", policy, root));
        var accounts = await store.ListAccountsAsync();
        Assert.Contains(accounts, item => item.AccountId == first.AccountId);
        Assert.Contains(accounts, item => item.AccountId == second.AccountId);
        output.WriteLine("S206_CAPACITY_OBSERVATIONS:" + JsonSerializer.Serialize(observations));
    }

    private async Task ObserveCapacityMatrixAsync(PhaseAPlatformOptions baseline)
    {
        var observations = new List<object>();
        var root = Path.Combine(Path.GetTempPath(), "s206-capacity-matrix-" + Guid.NewGuid().ToString("N"));
        foreach (var policy in new[] { false, true })
        foreach (var reference in new string?[] { null, "unknown-reference", "stale-reference", "unavailable-reference" })
        {
            var instance = policy ? "diagnostic-beta" : "diagnostic-alpha";
            observations.Add(await S206TestSupport.ObserveRoleAsync("test", "entry,production", policy,
                root, instance, reference, exerciseExistingProject: policy && reference == "unavailable-reference"));
        }
        Assert.Equal(8, observations.Count);
        var defaults = baseline;
        var overridden = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_MAX_CONCURRENT_OTHER_RUNS"] = "2",
            ["PHASEA_MAX_CONCURRENT_PROJECT_CREATIONS"] = "2"
        });
        var availability = new List<object>();
        foreach (var policy in new[] { false, true })
        {
            var local = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
                ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3"),
                ["PHASEA_NODE_ID"] = "test-physical-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "entry,production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = policy ? "true" : "false"
            });
            using var host = new HostBuilder().ConfigureServices(services =>
            {
                services.AddSingleton(local);
                services.AddSingleton<NodeExecutionOptions>((NodeExecutionOptions)local);
                services.AddSingleton(new PhaseAMetadataStore("Data Source=" + local.MetadataDatabasePath, local));
                services.AddSingleton<NodeProjectMetadata>(services =>
                    (NodeProjectMetadata)services.GetRequiredService<PhaseAMetadataStore>());
                services.AddSingleton(new HeavyRunnerQueueService());
                services.AddKeyedSingleton("prototype-creation", new HeavyRunnerQueueService());
                services.AddKeyedSingleton("asset-generation", new HeavyRunnerQueueService());
                services.AddKeyedSingleton("web-preview", new HeavyRunnerQueueService());
                services.AddSingleton<ArtifactReadbackService>();
            }).Build();
            var reader = host.Services.GetRequiredService<ArtifactReadbackService>();
            var lifetime = host.Services.GetRequiredService<IHostApplicationLifetime>();
            // Safe runtime observation for a not-yet-implemented result, never missing-type RED.
            var read = reader.GetType().GetMethod("GetLocalNodeCapacity", Type.EmptyTypes);
            await host.StartAsync();
            availability.Add(new { policy, online = lifetime.ApplicationStarted.IsCancellationRequested &&
                !lifetime.ApplicationStopping.IsCancellationRequested, readback = JsonSerializer.SerializeToElement(
                    read?.Invoke(reader, null), new JsonSerializerOptions(JsonSerializerDefaults.Web)) });
            await host.StopAsync();
            availability.Add(new { policy, online = lifetime.ApplicationStarted.IsCancellationRequested &&
                !lifetime.ApplicationStopping.IsCancellationRequested, readback = JsonSerializer.SerializeToElement(
                    read?.Invoke(reader, null), new JsonSerializerOptions(JsonSerializerDefaults.Web)) });
        }
        output.WriteLine("S206_CAPACITY_MATRIX:" + JsonSerializer.Serialize(new
        {
            observations,
            availability,
            defaultOtherRuns = defaults.MaxConcurrentOtherRuns,
            defaultCreations = defaults.MaxConcurrentProjectCreations,
            defaultPerAccount = defaults.MaxConcurrentProjectCreationsPerAccount,
            overrideOtherRuns = overridden.MaxConcurrentOtherRuns,
            overrideCreations = overridden.MaxConcurrentProjectCreations
        }));
    }

    [Fact]
    public Task O_44305F724FA7()
    {
        var baseline = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-capacity-options-" + Guid.NewGuid().ToString("N"))
        });
        return ObserveCapacityMatrixAsync(baseline);
    }

    [Fact]
    public Task O_9BF16D4EDE9E()
    {
        var baseline = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-capacity-options-" + Guid.NewGuid().ToString("N"))
        });
        return ObserveCapacityMatrixAsync(baseline);
    }

    [Fact]
    public Task O_A960BE607452()
    {
        var baseline = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-capacity-options-" + Guid.NewGuid().ToString("N"))
        });
        return ObserveCapacityMatrixAsync(baseline);
    }

    [Fact]
    public Task O_C740CE8BB7BA()
    {
        var baseline = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-capacity-options-" + Guid.NewGuid().ToString("N"))
        });
        return ObserveCapacityMatrixAsync(baseline);
    }

    [Fact]
    public Task O_D15470FAB535()
    {
        var baseline = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-capacity-options-" + Guid.NewGuid().ToString("N"))
        });
        return ObserveCapacityMatrixAsync(baseline);
    }

    [Fact]
    public Task O_D8D207360833()
    {
        var baseline = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-capacity-options-" + Guid.NewGuid().ToString("N"))
        });
        return ObserveCapacityMatrixAsync(baseline);
    }

    [Fact]
    public void O_5044D91BC32C()
    {
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-authority-options")
        });
        new NodePersistenceTests(output).WriteAuthorityObservation(configuration);
    }

    [Fact]
    public void O_A18D7D0A4419()
    {
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-authority-options")
        });
        new NodePersistenceTests(output).WriteAuthorityObservation(configuration);
    }

    // ADR-0061 AD15: access settings and the optional diagnostic instance are not identity inputs.
    [Fact]
    public async Task AccessSettingsRetainEstablishedIdentity()
    {
        const string node = "s48-physical-node";
        const string account = "s48-account";
        const string project = "s48-project";
        var root = Directory.CreateTempSubdirectory("s206-s48-");
        try
        {
            var database = Path.Combine(root.FullName, "fixture.sqlite3");
            var workspace = Path.Combine(root.FullName, "workspace");
            var fixtureDatabase = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
            {
                DataSource = database,
                Pooling = false
            };
            await SqliteMetadataSchema.InitializeAsync(fixtureDatabase.ToString());
            await using (var connection = new Microsoft.Data.Sqlite.SqliteConnection(fixtureDatabase.ToString()))
            {
                await connection.OpenAsync();
                await using var seed = connection.CreateCommand();
                seed.CommandText = """
                    ALTER TABLE accounts ADD COLUMN last_used_utc TEXT NULL;
                    INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
                    VALUES (1, $node, 1, 'single_node_test', 1);
                    INSERT INTO accounts (id, username, created_utc, home_node_id)
                    VALUES ($account, 's48-fixture', '2026-01-01T00:00:00Z', $node);
                    INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
                    VALUES ($project, $account, 'Fixture', 'Fixture', 'manual', 'fixture', '2026-01-01T00:00:00Z', $node);
                    INSERT INTO workspaces (id, project_id, root_path, repo_path, runtime_path, meta_path, created_utc)
                    VALUES ('s48-workspace', $project, $workspace, $workspace, $workspace, $workspace, '2026-01-01T00:00:00Z');
                    """;
                seed.Parameters.AddWithValue("$node", node);
                seed.Parameters.AddWithValue("$account", account);
                seed.Parameters.AddWithValue("$project", project);
                seed.Parameters.AddWithValue("$workspace", workspace);
                await seed.ExecuteNonQueryAsync();
            }

            fixtureDatabase.Mode = Microsoft.Data.Sqlite.SqliteOpenMode.ReadOnly;
            var rows = new List<object>();
            const string initialEndpoint = "https://workbench-a.example.invalid";
            const string initialPort = "http://127.0.0.1:18080";
            const string? initialInstance = null;
            foreach (var (variant, endpoint, bind, instance) in new[]
            {
                ("baseline", initialEndpoint, initialPort, initialInstance),
                ("endpoint", "https://workbench-b.example.invalid", initialPort, initialInstance),
                ("port", initialEndpoint, "http://127.0.0.1:18081", initialInstance),
                ("instance", initialEndpoint, initialPort, "instance-b")
            })
            {
                var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
                {
                    ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
                    ["PHASEA_METADATA_DB_PATH"] = database,
                    ["HOSTED_WORKSPACE_ROOT"] = root.FullName,
                    ["PHASEA_SERVICE_STATE"] = "test",
                    ["PHASEA_ENABLED_ROLES"] = "production",
                    ["PHASEA_NODE_ID"] = node,
                    ["PHASEA_NODE_SCOPE"] = "single_node_test",
                    ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                    ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                    ["PUBLIC_BASE_URL"] = endpoint,
                    ["APP_BIND_URL"] = bind,
                    ["PHASEA_INSTANCE_ID"] = instance
                });

                var connectionString = fixtureDatabase.ToString();
                await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString);
                var store = new PhaseAMetadataStore(connectionString, options);
                store.DemandNodeCapability();
                var accountRow = Assert.Single(await store.ListAccountsAsync());
                var projectRow = Assert.Single(await store.ListProjectsAsync(accountRow.AccountId));
                rows.Add(new
                {
                    variant,
                    node = options.ReadLocalNodeCapacity(null).NodeId,
                    account = accountRow.AccountId,
                    project = projectRow.ProjectId,
                    endpoint = options.PublicBaseUrl,
                    port = new Uri(options.AppBindUrl).Port,
                    instance = typeof(PhaseAPlatformOptions).GetProperty("InstanceId")?.GetValue(options) as string
                });
            }

            output.WriteLine("S206_ACCESS_CONTINUITY:" + JsonSerializer.Serialize(rows));

            // ADR-0061 AD15: distinguish endpoint validation from persisted ownership.
            var purposeSettings = new Dictionary<string,string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = root.FullName,
                ["PHASEA_METADATA_DB_PATH"] = database,
                ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_NODE_ID"] = node,
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                ["PUBLIC_BASE_URL"] = initialEndpoint,
                ["APP_BIND_URL"] = initialPort,
                ["PHASEA_LOGIN_ENDPOINT"] = "https://login.example.invalid/start",
                ["PHASEA_WORKBENCH_ENDPOINT"] = "https://workbench.example.invalid/projects",
                ["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid/"
            };
            var baselineOptions = PhaseAPlatformOptionsLoader.FromDictionary(purposeSettings);
            var decisions = new List<object>();
            foreach (var (label, key, value) in new (string, string?, string?)[]
            {
                ("baseline", null, null),
                ("valid-login", "PHASEA_LOGIN_ENDPOINT", "https://login.example.invalid/new"),
                ("valid-workbench", "PHASEA_WORKBENCH_ENDPOINT", "https://workbench.example.invalid/new"),
                ("valid-content", "PHASEA_ACTIVE_CONTENT_ORIGIN", "https://next-content.example.invalid/"),
                ("invalid-login", "PHASEA_LOGIN_ENDPOINT", "not-a-url"),
                ("invalid-workbench", "PHASEA_WORKBENCH_ENDPOINT", "http://workbench.example.invalid/new"),
                ("invalid-content", "PHASEA_ACTIVE_CONTENT_ORIGIN", "https://content.example.invalid/not-an-origin"),
            })
            {
                var settings = new Dictionary<string,string?>(purposeSettings);
                if (key is not null)
                    settings[key] = value;

                var live = baselineOptions;
                var rejected = false;
                try
                {
                    live = PhaseAPlatformOptionsLoader.FromDictionary(settings);
                    live.ValidateServiceIdentity();
                }
                catch (PhaseAPlatformConfigException ex) when (key is not null && ex.Message.Contains(key, StringComparison.Ordinal))
                {
                    rejected = true;
                }

                var fixtureConnection = fixtureDatabase.ToString();
                await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(fixtureConnection);
                var reader = new PhaseAMetadataStore(fixtureConnection, live);
                var binding = await reader.ReadPersistedNodeBindingAsync()
                    ?? throw new InvalidOperationException("The fixture has no physical binding.");
                await using var ownership = new Microsoft.Data.Sqlite.SqliteConnection(fixtureConnection);
                await ownership.OpenAsync();
                await using var command = ownership.CreateCommand();
                command.CommandText = """
                    SELECT a.home_node_id, p.id, p.node_id
                    FROM accounts a JOIN projects p ON p.account_id = a.id
                    ORDER BY p.id;
                    """;
                await using var found = await command.ExecuteReaderAsync();
                Assert.True(await found.ReadAsync());
                var purposes = live.EndpointPurposes!;
                decisions.Add(new { label, rejected, node = binding.NodeId,
                    home = found.GetString(0), project = found.GetString(1), projectNode = found.GetString(2),
                    login = purposes.LoginEndpoint.AbsoluteUri, workbench = purposes.WorkbenchEndpoint.AbsoluteUri,
                    content = purposes.ActiveContentOrigin.AbsoluteUri });
                Assert.False(await found.ReadAsync());
            }
            output.WriteLine("S206_ENDPOINT_OWNERSHIP:" + JsonSerializer.Serialize(decisions));
        }
        finally
        {
            root.Delete(recursive: true);
        }
    }

    [Fact]
    public async Task PhysicalNodeReadbackIgnoresDiagnosticLabels()
    {
        const string node = "s54-physical-node";
        var scratch = S206TestSupport.CreateOwnedFixtureRoot("s54-physical-");
        Directory.CreateDirectory(scratch);
        var database = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(scratch, "fixture.sqlite3"),
            Pooling = false
        };
        await SqliteMetadataSchema.InitializeAsync(database.ToString());
        await using (var seedConnection = new Microsoft.Data.Sqlite.SqliteConnection(database.ToString()))
        {
            await seedConnection.OpenAsync();
            await using var seed = seedConnection.CreateCommand();
            seed.CommandText = """
                INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
                VALUES (1, $node, 1, 'single_node_test', 1);
                INSERT INTO accounts (id, username, created_utc, home_node_id)
                VALUES ('s54-owner', 's54-fixture', '2026-01-01T00:00:00Z', $node);
                INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
                VALUES ('s54-project', 's54-owner', 'Fixture', 'Fixture', 'manual', 'fixture', '2026-01-01T00:00:00Z', $node);
                INSERT INTO workspaces (id, project_id, root_path, repo_path, runtime_path, meta_path, created_utc)
                VALUES ('s54-workspace', 's54-project', $fixture, $fixture, $fixture, $fixture, '2026-01-01T00:00:00Z');
                """;
            seed.Parameters.AddWithValue("$node", node);
            seed.Parameters.AddWithValue("$fixture", scratch);
            await seed.ExecuteNonQueryAsync();
        }

        // Invoke the compiled admission decision on the fixture's existing
        // transaction. No account creation or placement feature is involved.
        var resolve = typeof(PhaseAMetadataStore).GetMethod("ResolveNewAccountHomeAsync",
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)
            ?? throw new InvalidOperationException("The single-node admission decision is unavailable.");
        database.Mode = Microsoft.Data.Sqlite.SqliteOpenMode.ReadOnly;
        var rows = new List<object>();
        foreach (var (variant, runnerCount, roles, instance) in new[]
        {
            ("baseline", 1, "entry", "instance-a"),
            ("runners", 3, "entry", "instance-a"),
            ("roles", 1, "entry,production", "instance-a"),
            ("instance", 1, "entry", "instance-b")
        })
        {
            var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["PHASEA_REPOSITORY_ROOT"] = S206TestSupport.RepositoryRoot,
                ["PHASEA_METADATA_DB_PATH"] = database.DataSource,
                ["HOSTED_WORKSPACE_ROOT"] = scratch,
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_ENABLED_ROLES"] = roles,
                ["PHASEA_NODE_ID"] = node,
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "true",
                ["PHASEA_INSTANCE_ID"] = instance,
                ["PUBLIC_BASE_URL"] = "https://workbench.example.invalid",
                ["APP_BIND_URL"] = "http://127.0.0.1:18080"
            });
            // Describe returns disposable diagnostic facts. No Runner is
            // registered, provisioned or started by this fixture.
            var runners = Enumerable.Range(1, runnerCount).Select(index =>
                PhaseA.Platform.Security.RunnerIsolationPolicy.Describe("s54-owner",
                    $"project-{index}", Path.Combine(scratch, $"workspace-{index}")).OsIdentity).ToArray();
            var capacity = options.ReadLocalNodeCapacity(null);
            await using var connection = new Microsoft.Data.Sqlite.SqliteConnection(database.ToString());
            await connection.OpenAsync();
            using var transaction = connection.BeginTransaction(deferred: true);
            var store = new PhaseAMetadataStore(database.ToString(), options);
            var decision = (Task<string?>)resolve.Invoke(store, [connection, transaction, CancellationToken.None])!;
            var candidate = await decision;
            await using var facts = connection.CreateCommand();
            facts.Transaction = transaction;
            facts.CommandText = """
                SELECT n.node_id, a.home_node_id, a.id, p.id, w.id, p.node_id
                FROM node_binding n JOIN accounts a ON a.id = 's54-owner'
                JOIN projects p ON p.account_id = a.id
                JOIN workspaces w ON w.project_id = p.id
                ORDER BY n.singleton_key;
                """;
            var physicalRows = new List<string>();
            var homes = new List<string>();
            var identities = new List<object>();
            await using (var reader = await facts.ExecuteReaderAsync())
                while (await reader.ReadAsync())
                {
                    physicalRows.Add(reader.GetString(0));
                    homes.Add(reader.GetString(1));
                    identities.Add(new
                    {
                        account = reader.GetString(2),
                        project = reader.GetString(3),
                        workspace = reader.GetString(4),
                        projectNode = reader.GetString(5),
                    });
                }
            rows.Add(new
            {
                variant, physicalRows, homes, identities, candidate, capacity, runners,
                adapters = new[] { options.EntryRoleEnabled ? "entry" : null,
                    options.ProductionRoleEnabled ? "production" : null }.OfType<string>().ToArray(),
                instance = options.InstanceId
            });
        }
        output.WriteLine("S206_S54_PHYSICAL_READBACK:" + JsonSerializer.Serialize(rows));

        // ADR-0061 AD15: the existing admission decision can be tested read-only.
        var admission = new List<object>();
        var fixtureHashBefore = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            await File.ReadAllBytesAsync(database.DataSource)));
        foreach (var admit in new[] { true, false })
        {
            var settings = new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = scratch,
                ["PHASEA_METADATA_DB_PATH"] = database.DataSource,
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_NODE_ID"] = node,
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "entry,production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = admit ? "true" : "false",
            };
            var options = PhaseAPlatformOptionsLoader.FromDictionary(settings);
            var store = new PhaseAMetadataStore(database.ToString(), options);
            await using var connection = new Microsoft.Data.Sqlite.SqliteConnection(database.ToString());
            await connection.OpenAsync();
            using var transaction = connection.BeginTransaction(deferred: true);
            string? selected = null;
            var closed = false;
            try
            {
                selected = await ((Task<string?>)resolve.Invoke(store, [connection, transaction, CancellationToken.None])!);
            }
            catch (InvalidOperationException ex) when (ex.Message == "account_admission_closed")
            {
                closed = true;
            }
            await using var command = connection.CreateCommand();
            command.Transaction = transaction;
            command.CommandText = """
                SELECT a.id, a.home_node_id, p.id, p.node_id
                FROM accounts a JOIN projects p ON p.account_id=a.id
                ORDER BY p.id;
                """;
            await using var reader = await command.ExecuteReaderAsync();
            var existing = new List<string[]>();
            while (await reader.ReadAsync())
                existing.Add([reader.GetString(0), reader.GetString(1), reader.GetString(2), reader.GetString(3)]);
            admission.Add(new { admit, selected, closed, existing, options.EntryRoleEnabled, options.ProductionRoleEnabled });
        }
        var fixtureHashAfter = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            await File.ReadAllBytesAsync(database.DataSource)));
        output.WriteLine("S206_CLOSED_ADMISSION:" + JsonSerializer.Serialize(new
        {
            admission, fixtureUnchanged = fixtureHashBefore == fixtureHashAfter,
        }));
    }
}
