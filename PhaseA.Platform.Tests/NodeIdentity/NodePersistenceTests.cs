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

[CollectionDefinition("S206 persistence environment", DisableParallelization = true)]
public sealed class S206PersistenceEnvironmentCollection { }

[Collection("S206 persistence environment")]
public sealed class NodePersistenceTests(ITestOutputHelper output)
{
    // ADR-0061 AD21: restore only one ordinary content snapshot in a disposable Windows workspace.
    [Fact]
    public Task S67OwnedSnapshotRestorePreservesAuthority() => SchedulerTestProcess.RunAsync(output, S67OwnedSnapshotRestorePreservesAuthorityBody);

    [SchedulerCase]
    private async Task S67OwnedSnapshotRestorePreservesAuthorityBody()
    {
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s67-restore-")).FullName;
        var workspace = Path.Combine(root, "workspaces");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "fixture.sqlite3"),
        });
        var db = new SqliteConnectionStringBuilder { DataSource = options.MetadataDatabasePath, Pooling = false };
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(db.ToString(), options);
        var store = new PhaseAMetadataStore(db.ToString(), options);
        var owner = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        using var context = S206TestSupport.EnterCurrentContext(owner);
        var previous = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
        Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", Path.Combine(root, "fixture-keys"));
        var scheduler = SchedulerOwnedWork.BindProductionHost();
        try
        {
            const string projectId = "s67-owned";
            const string name = "owned-content.txt";
            const string original = "The original contents of the owned snapshot.";
            const string changed = "An ordinary later edit in the same private project.";
            var layout = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
            var seeded = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Owned restore", "Owned restore",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            if (!seeded.Succeeded)
                throw new InvalidOperationException("S67 could not create its disposable project.");
            await store.SetProjectBootstrapStatusAsync(projectId, "succeeded", null);
            var initial = await store.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("S67 project was not present.");
            var workspaceRoot = Path.GetFullPath(initial.WorkspaceRootPath);
            if (!workspaceRoot.StartsWith(Path.GetFullPath(workspace) + Path.DirectorySeparatorChar,
                    StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("S67 workspace is outside the isolated fixture.");
            for (var dir = new DirectoryInfo(workspaceRoot); dir is not null; dir = dir.Parent)
                if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException("S67 requires ordinary directories.");

            var local = (System.Security.Principal.NTAccount)new System.Security.Principal.SecurityIdentifier(
                System.Security.Principal.WellKnownSidType.LocalServiceSid, null)
                .Translate(typeof(System.Security.Principal.NTAccount));
            using var registration = RunnerIsolationPolicy.PrepareWorkspace(new RunnerIsolationDescriptor(
                owner.AccountId, projectId, local.Value, workspaceRoot, true, true, true));
            if (!RunnerIsolationPolicy.TryGetWorkspaceDescriptor(initial.RepoPath, out var descriptor) ||
                !RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(descriptor))
                throw new InvalidOperationException("S67 private workspace ACL was not verified.");

            Directory.CreateDirectory(initial.RepoPath);
            var stableMarker = Path.Combine(workspaceRoot, "retained-control.txt");
            await File.WriteAllTextAsync(stableMarker, "Outside the repository generation.");
            var payload = Path.Combine(initial.RepoPath, name);
            await File.WriteAllTextAsync(payload, original);
            var priorRunId = await store.CreateRunAsync(projectId, initial.WorkspaceId, "prototype-7day-playable");
            await store.MarkRunStartedAsync(priorRunId);
            await store.CompleteRunAsync(priorRunId, "succeeded", 0, "Existing history", "", "{}", CancellationToken.None);
            var priorRun = await store.GetRunSnapshotAsync(priorRunId);
            var storage = store.CreateWorkspaceStorageService();
            var contentSample = storage.CreateSnapshot(owner, initial.RepoPath, "s67-route-probe",
                initial.WorkspaceId, projectId, "s67-ordinary", new HashSet<string>());
            var routeResolver = new PhaseA.Platform.Workspaces.RouteRecoveryAuthorityResolver(db.ToString());
            var routeControl = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, "s67-route-control");
            var routeProject = await store.CreateProjectAsync(new("s67-route-control", owner.AccountId, "Route control", "Route control",
                "manual", "default", false, [], routeControl.RootPath, routeControl.RepoPath, routeControl.RuntimePath, routeControl.MetaPath));
            if (!routeProject.Succeeded)
                throw new InvalidOperationException("S67 could not create the independent route source fixture.");
            PhaseA.Platform.Tests.PhaseB.Repair.RouteAuthorityFixture.Seed(db.ToString(), owner.AccountId,
                "s67-route-control", routeControl.RootPath);
            var ordinaryRouteResolved = routeResolver.Resolve(owner.AccountId, "s67-route-control").CanContinue;
            var routeRun = await store.CreateRunAsync(projectId, initial.WorkspaceId, "s67-route-readiness");
            if (!await store.TryAcquireRunnerLockAsync(projectId, routeRun))
                throw new InvalidOperationException("S67 could not take its one private fixture lease.");
            var blockedAtRoute = false;
            var publishedWithoutRoute = false;
            try
            {
                var routeRestore = store.CreateRestoreService(routeResolver);
                var ownedLease = routeRestore.GetAuthoritativeLease(owner.AccountId, projectId)
                    ?? throw new InvalidOperationException("S67 fixture lease did not read back.");
                var denied = routeRestore.Restore(owner, contentSample.Manifest, initial.RepoPath, workspaceRoot,
                    ownedLease, "s67-missing-route-evidence");
                var readOnly = new SqliteConnectionStringBuilder(db.ToString()) { Mode = SqliteOpenMode.ReadOnly };
                await using var readBack = new SqliteConnection(readOnly.ToString());
                await readBack.OpenAsync();
                await using var decision = readBack.CreateCommand();
                decision.CommandText = "SELECT failure_category FROM restore_attempts WHERE attempt_id=$attempt;";
                decision.Parameters.AddWithValue("$attempt", denied.AttemptId);
                publishedWithoutRoute = Directory.Exists(Path.Combine(workspaceRoot, ".restore-current"));
                blockedAtRoute = denied.Status == PhaseA.Platform.Workspaces.RestoreAttemptStatus.Quarantined
                    && await decision.ExecuteScalarAsync() as string == "route_authority_missing"
                    && !Directory.Exists(Path.Combine(workspaceRoot, ".restore-current"));
            }
            finally
            {
                await store.ReleaseRunnerLockAsync(projectId, routeRun);
                await store.CompleteRunAsync(routeRun, "failed", 409, "", "", "{}", CancellationToken.None);
            }
            var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, store);
            var noProcess = new LocalPackageNoProcess();
            var packages = new PhaseA.Platform.Readback.ProjectPackageService(store, options, queue,
                processRunner: noProcess, storage: storage);
            var package = await packages.CreatePackageAsync(owner.AccountId, projectId, requestContext: owner);
            if (package.Status != "succeeded" || string.IsNullOrWhiteSpace(package.FileName) || package.SnapshotId is null)
                throw new InvalidOperationException("S67 could not create the covering snapshot.");
            var manifest = storage.ListSnapshots(owner.AccountId, projectId)
                .Single(record => record.Manifest.SnapshotId == package.SnapshotId).Manifest;
            var covered = manifest.ReadProtectedContent()["repo/" + name];
            var quota = storage.GetQuota(owner.AccountId);
            var saved = await ReadS67IdentityAsync(db.ToString(), owner.AccountId, projectId);
            var markerHash = Convert.ToHexString(SHA256.HashData(await File.ReadAllBytesAsync(stableMarker)));
            await File.WriteAllTextAsync(payload, changed);
            var restore = new PhaseA.Platform.Readback.ProjectPackageRestoreService(store, options, packages, storage,
                store.CreateRestoreService(), queue, new RunCancellationService(),
                Microsoft.Extensions.Logging.Abstractions.NullLogger<PhaseA.Platform.Readback.ProjectPackageRestoreService>.Instance);
            var admitted = await restore.AdmitAsync(owner, projectId, package.FileName, "s67-normal");
            if (string.IsNullOrWhiteSpace(admitted.OperationId))
                throw new InvalidOperationException("S67 ordinary restore was not admitted.");

            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(28));
            RunSnapshot? result;
            do
            {
                result = await store.GetRunSnapshotAsync(admitted.OperationId, deadline.Token);
                if (result is not null && result.Status is not ("queued" or "running") &&
                    !await store.HasRunnerLockAsync(projectId))
                    break;
                await Task.Delay(30, deadline.Token);
            } while (true);

            var restored = await store.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("S67 did not read back an active workspace.");
            var entry = await ReadS67IdentityAsync(db.ToString(), owner.AccountId, projectId);
            var restoredFiles = Directory.EnumerateFiles(restored.RepoPath, "*", SearchOption.AllDirectories)
                .Select(path => Path.GetRelativePath(restored.RepoPath, path).Replace(Path.DirectorySeparatorChar, '/'))
                .Order(StringComparer.Ordinal).ToArray();
            var priorContent = await File.ReadAllTextAsync(payload);
            var newContent = await File.ReadAllBytesAsync(Path.Combine(restored.RepoPath, name));
            var reopenedRun = await store.GetRunSnapshotAsync(priorRunId);
            var newDescriptorSame = RunnerIsolationPolicy.TryGetWorkspaceDescriptor(restored.RepoPath, out var newDescriptor)
                && newDescriptor.AccountId == descriptor.AccountId && newDescriptor.ProjectId == descriptor.ProjectId
                && newDescriptor.OsIdentity == descriptor.OsIdentity;
            var markerSame = markerHash == Convert.ToHexString(SHA256.HashData(await File.ReadAllBytesAsync(stableMarker)));
            var restoredQuota = storage.GetQuota(owner.AccountId);
            var quotaPolicyRetained = quota.LimitBytes == restoredQuota.LimitBytes && restoredQuota.UsedBytes >= 0
                && restoredQuota.RemainingBytes == Math.Max(0, restoredQuota.LimitBytes - restoredQuota.UsedBytes);
            var quotaBackend = new PhaseA.Platform.Workspaces.CentralWorkspaceStorageBackend(db.ToString());
            quotaBackend.SetQuota(owner.AccountId, 0);
            var quotaRefused = false;
            try
            {
                var constrained = store.CreateWorkspaceStorageService();
                constrained.CreateSnapshot(owner, restored.RepoPath, "s67-over-quota", restored.WorkspaceId,
                    projectId, "s67-ordinary", new HashSet<string>());
            }
            catch (IOException error) when (error.Message == "account workspace quota exceeded")
            {
                quotaRefused = true;
            }
            finally { quotaBackend.SetQuota(owner.AccountId, quota.LimitBytes); }
            var afterQuota = await store.GetProjectSnapshotAsync(projectId);
            output.WriteLine("S206_S67_OWNED_RESTORE:" + JsonSerializer.Serialize(new
            {
                result.Status, ordinarySnapshotProduced = manifest.ContentSize > 0,
                beforeDifferent = priorContent == changed && !newContent.SequenceEqual(System.Text.Encoding.UTF8.GetBytes(changed)),
                snapshotMatchesRestored = covered.SequenceEqual(newContent) &&
                    newContent.SequenceEqual(System.Text.Encoding.UTF8.GetBytes(original)),
                restoredFiles, newGeneration = initial.RepoPath != restored.RepoPath,
                currentWorkspaceUnchanged = initial.WorkspaceId == restored.WorkspaceId,
                authorityUnchanged = saved == entry, historyUnchanged = priorRun == reopenedRun,
                markerSame, newDescriptorSame, quotaPolicyRetained,
                routeRecovery = new { eligibleControl = ordinaryRouteResolved, missingEvidenceDenied = blockedAtRoute,
                    deniedEffects = publishedWithoutRoute ? 1 : 0 },
                blockedQuota = new { refused = quotaRefused, generationUnchanged = afterQuota?.RepoPath == restored.RepoPath },

                processCalls = noProcess.Calls, fixtureLockReleased = !await store.HasRunnerLockAsync(projectId),
                verifiedWorkspaceAcl = RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(descriptor),
            }));
        }
        finally
        {
            scheduler.CloseAdmission();
            var drained = await scheduler.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(8));
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", previous);
            if (!drained)
                throw new InvalidOperationException("S67 owned fixture work did not drain.");
        }
    }

    private static async Task<string> ReadS67IdentityAsync(string connection, string account, string project)
    {
        var settings = new SqliteConnectionStringBuilder(connection) { Mode = SqliteOpenMode.ReadOnly };
        await using var db = new SqliteConnection(settings.ToString());
        await db.OpenAsync();
        await using var q = db.CreateCommand();
        // Only the disposable fixture is opened. The digest remains local; no account values are printed.
        q.CommandText = """
            SELECT a.id, a.home_node_id, a.authority_revision, a.is_disabled, a.valid_until_utc,
                a.token_hash, a.password_hash, p.id, p.node_id, w.id, w.project_id, n.node_id,
                pr.home_node_id, pr.is_enabled, pr.authority_revision
            FROM accounts a JOIN projects p ON p.account_id=a.id JOIN workspaces w ON w.project_id=p.id
            JOIN account_node_projections pr ON pr.account_id=a.id JOIN node_binding n ON n.singleton_key=1
            WHERE a.id=$account AND p.id=$project
            """;
        q.Parameters.AddWithValue("$account", account);
        q.Parameters.AddWithValue("$project", project);
        await using var row = await q.ExecuteReaderAsync();
        if (!await row.ReadAsync())
            throw new InvalidOperationException("S67 identity rows are missing.");
        var typed = Enumerable.Range(0, row.FieldCount).Select(index => row.IsDBNull(index) ? null : row.GetValue(index));
        return Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(typed)));
    }

    [Fact]
    public async Task S31AdminBindingDiagnostic()
    {
        var selected = Environment.GetEnvironmentVariable("S206_S31_INSTANCE");
        string[] cases = selected is null ? ["instance-a", "instance-b"] : [selected];
        foreach (var item in cases)
            await SchedulerTestProcess.RunAsync(output, S31AdminBindingDiagnosticBody, item);
    }

    [SchedulerCase]
    private async Task S31AdminBindingDiagnosticBody()
    {
        var label = Environment.GetEnvironmentVariable("S206_S31_INSTANCE");
        if (label is not ("instance-a" or "instance-b"))
            throw new InvalidOperationException("Expected an explicit disposable diagnostic label.");
        var home = Path.Combine(S206TestSupport.CreateOwnedFixtureRoot("s31-admin-entry-"), "entry");
        if (Directory.Exists(home) || File.Exists(home))
            throw new InvalidOperationException("The scratch tree already exists.");
        var candidateAssembly = typeof(PhaseAMetadataStore).Assembly;
        var candidateHash = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(candidateAssembly.Location))).ToLowerInvariant();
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
        var preinstall = new Dictionary<string, string?>(settings)
        {
            ["PHASEA_ENABLED_ROLES"] = "entry,production",
        };
        var preinstallOptions = PhaseAPlatformOptionsLoader.FromDictionary(preinstall);
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, preinstallOptions);
        var store = new PhaseAMetadataStore(connection, preinstallOptions);
        var user = await store.CreateUserAccountAsync("s31-disposable-normal-user", 1);
        var before = await ReadBinding();
        if (before != (1, node, 1, "single_node_test"))
            throw new InvalidOperationException("The local binding fixture was not populated as intended.");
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
        object evidence;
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

            using var allowedControl = await Get("/api/admin/users", ephemeralAdmin);
            using var normalControl = await Get("/api/admin/users", user.Token);
            if (allowedControl.StatusCode != HttpStatusCode.OK || normalControl.StatusCode != HttpStatusCode.Forbidden)
                throw new InvalidOperationException("The two ordinary role controls did not produce the expected decisions.");

            using var admin = await Get("/api/admin/node-binding", ephemeralAdmin);
            using var normal = await Get("/api/admin/node-binding", user.Token);
            bool adminTupleMatches = false;
            string[] diagnosticFields = [];
            if (admin.StatusCode == HttpStatusCode.OK)
            {
                using var response = JsonDocument.Parse(await admin.Content.ReadAsStringAsync());
                var diagnostic = response.RootElement;
                if (diagnostic.ValueKind == JsonValueKind.Object)
                {
                    diagnosticFields = diagnostic.EnumerateObject().Select(x => x.Name).Order(StringComparer.Ordinal).ToArray();
                    adminTupleMatches = diagnosticFields.SequenceEqual(new[] { "bindingVersion", "initializationScope", "nodeId" })
                        && diagnostic.GetProperty("nodeId").GetString() == before.Node
                        && diagnostic.GetProperty("bindingVersion").GetInt64() == before.Version
                        && diagnostic.GetProperty("initializationScope").GetString() == before.Scope;
                }
            }
            var normalBody = await normal.Content.ReadAsStringAsync();
            var normalHasBindingFields = normalBody.Contains(before.Node, StringComparison.Ordinal)
                || normalBody.Contains("initializationScope", StringComparison.Ordinal)
                || normalBody.Contains("bindingVersion", StringComparison.Ordinal);
            var routes = observed.Services.GetServices<EndpointDataSource>().SelectMany(source => source.Endpoints)
                .OfType<RouteEndpoint>().Select(route => route.RoutePattern.RawText).OfType<string>()
                .Where(route => route.StartsWith("/api/admin", StringComparison.Ordinal))
                .Distinct(StringComparer.Ordinal).Order(StringComparer.Ordinal).ToArray();
            var after = await ReadBinding();
            if (after != before) throw new InvalidOperationException("The diagnostic read changed the binding.");
            var physicalNode = options.ReadLocalNodeCapacity(observed.Services.GetRequiredService<IHostApplicationLifetime>());
            evidence = new
            {
                candidateHash, instanceLabel = options.InstanceId, scope = options.NodeScope,
                binding = new { after.Count, after.Node, after.Version, after.Scope },
                physicalNodeId = physicalNode.NodeId, bindingPreserved = true,
                administrativeControl = (int)allowedControl.StatusCode, normalControl = (int)normalControl.StatusCode,
                adminDiagnostic = (int)admin.StatusCode, normalDiagnostic = (int)normal.StatusCode,
                matchingAdminRoutes = routes.Where(route => route.Contains("node", StringComparison.OrdinalIgnoreCase)
                    || route.Contains("diagnostic", StringComparison.OrdinalIgnoreCase)).ToArray(),
                entryOnly = true, adminTupleMatches, diagnosticFields, normalHasBindingFields,
                adminDiagnosticNoStore = admin.Headers.CacheControl?.NoStore == true,
            };

            async Task<HttpResponseMessage> Get(string path, string ephemeralAuth)
            {
                using var request = new HttpRequestMessage(HttpMethod.Get, path);
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", ephemeralAuth);
                return await client.SendAsync(request);
            }
        }
        finally
        {
            if (observed is not null)
            {
                observed.Services.GetRequiredService<IHostApplicationLifetime>().StopApplication();
                await running.WaitAsync(TimeSpan.FromSeconds(15));
            }
        }
        output.WriteLine("S206_S31_ADMIN_DIAGNOSTIC:" + JsonSerializer.Serialize(evidence));

        async Task<(long Count, string Node, long Version, string Scope)> ReadBinding()
        {
            var readOnly = new SqliteConnectionStringBuilder(connection) { Mode = SqliteOpenMode.ReadOnly };
            await using var query = new SqliteConnection(readOnly.ToString());
            await query.OpenAsync();
            await using var command = query.CreateCommand();
            command.CommandText = "SELECT (SELECT count(*) FROM node_binding), node_id, binding_version, initialization_scope FROM node_binding WHERE singleton_key=1";
            await using var reader = await command.ExecuteReaderAsync();
            if (!await reader.ReadAsync()) throw new InvalidOperationException("Missing fixture binding.");
            return (reader.GetInt64(0), reader.GetString(1), reader.GetInt64(2), reader.GetString(3));
        }
    }

    [Fact]
    public async Task S31ProductionStartupCheckpoints()
    {
        var selected = Environment.GetEnvironmentVariable("S206_S31_CHECKPOINT");
        string[] cases = selected is null ? ["normal", "readback", "facades", "cleanup", "consumers"] : [selected];
        foreach (var item in cases)
            await SchedulerTestProcess.RunAsync(output, S31ProductionStartupCheckpointsBody, item);
    }

    [SchedulerCase]
    private async Task S31ProductionStartupCheckpointsBody()
    {
        var candidate = typeof(SchedulerOwnedWork).Assembly;
        var program = candidate.GetType("Program", throwOnError: true)!;
        var signature = new[] { typeof(Func<Task>), typeof(Action), typeof(Func<Task>), typeof(Action) };
        var complete = program.GetMethod("CompleteProductionStartupAsync", BindingFlags.Static | BindingFlags.NonPublic,
            null, signature, null);
        var mode = Environment.GetEnvironmentVariable("S206_S31_CHECKPOINT");
        if (mode is not ("normal" or "readback" or "facades" or "cleanup" or "consumers"))
            throw new ArgumentException("Unexpected test checkpoint.");

        var events = new List<string>();
        var prematureAdmission = false;
        var returnedOwner = false;
        var initialTrackerClosed = false;
        var blocker = (string?)null;
        var scratch = S206TestSupport.CreateOwnedFixtureRoot("s31-startup-gate-");
        Directory.CreateDirectory(scratch);
        var owned = Path.Combine(scratch, "fixture.sqlite3");
        if (File.Exists(owned)) throw new InvalidOperationException("Refusing to replace the disposable fixture.");
        var connectionString = new SqliteConnectionStringBuilder { DataSource = owned, Pooling = false }.ToString();
        SQLitePCL.Batteries_V2.Init();
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = "CREATE TABLE node_binding(singleton_key INTEGER PRIMARY KEY, scheduler_clean_shutdown INTEGER NOT NULL);"
            + " INSERT INTO node_binding VALUES (1,0);";
        await command.ExecuteNonQueryAsync();

        void Observe(string phase)
        {
            events.Add(phase);
            prematureAdmission |= SchedulerOwnedWork.HasProductionHost && !SchedulerOwnedWork.IsHostAdmissionClosed;
            if (mode == phase) throw new InvalidOperationException("disposable-checkpoint:" + phase);
        }
        Task AsyncObserve(string phase)
        {
            Observe(phase);
            return Task.CompletedTask;
        }

        if (complete is null)
        {
            // Observe the existing compiled scheduler's default state. No work is scheduled.
            var tracker = SchedulerOwnedWork.BindProductionHost();
            initialTrackerClosed = SchedulerOwnedWork.IsHostAdmissionClosed;
            tracker.CloseAdmission();
            if (!SchedulerOwnedWork.IsHostAdmissionClosed)
                throw new InvalidOperationException("Scheduler close control failed.");
        }
        else
        {
            try
            {
                var task = (Task<SchedulerOwnedWork>)complete.Invoke(null, [
                    (Func<Task>)(() => AsyncObserve("readback")), (Action)(() => Observe("facades")),
                    (Func<Task>)(() => AsyncObserve("cleanup")), (Action)(() => Observe("consumers"))
                ])!;
                var owner = await task;
                returnedOwner = SchedulerOwnedWork.HasProductionHost && !SchedulerOwnedWork.IsHostAdmissionClosed;
                owner.CloseAdmission();
            }
            catch (InvalidOperationException ex) { blocker = ex.Message; }
        }

        command.CommandText = "SELECT scheduler_clean_shutdown FROM node_binding WHERE singleton_key=1";
        var dirtyPreserved = Convert.ToInt64(await command.ExecuteScalarAsync()) == 0;
        var blockedAfterFailure = blocker is not null
            && (!SchedulerOwnedWork.HasProductionHost || SchedulerOwnedWork.IsHostAdmissionClosed);
        output.WriteLine("S206_S31_STARTUP_CHECKPOINT:" + JsonSerializer.Serialize(new
        {
            candidate = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(candidate.Location))).ToLowerInvariant(),
            mode, orderedBarrierAvailable = complete is not null, initialTrackerClosed, prematureAdmission,
            events, blocker, dirtyPreserved, blockedAfterFailure, returnedOwner,
        }));
    }

    private sealed class S31Observe<T>(Action<T> handle) : IObserver<T>
    {
        public void OnNext(T value) => handle(value);
        public void OnCompleted() { }
        public void OnError(Exception error) { }
    }

    [Fact]
    public async Task RestartRecoveryChecksCurrentLocalOwnerAndPriorGates()
    {
        var current = await CreateRecoveryFixture("valid");
        var independentHome = await CreateRecoveryFixture("missing-projection");
        var store = new PhaseAMetadataStore(current.Connection, current.Options);
        using var authorized = RequestContext.UseCurrent(await store.ResolveStartupMaintenanceContextAsync());
        var pending = await store.GetRunSnapshotAsync(current.Run);
        Assert.NotNull(pending);
        var missingLease = await store.ReadInterruptedRunRecoveryEligibilityAsync(current.Run);
        Assert.True(await store.TryAcquireRunnerLockAsync(current.Project, current.Run));

        var entryOnly = new PhaseAMetadataStore(current.Connection,
            current.Options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } });
        var otherNode = new PhaseAMetadataStore(current.Connection,
            current.Options with { NodeId = "s12-independent-node" });
        var role = await entryOnly.ReadInterruptedRunRecoveryEligibilityAsync(current.Run);
        var node = await otherNode.ReadInterruptedRunRecoveryEligibilityAsync(current.Run);

        var homeStore = new PhaseAMetadataStore(independentHome.Connection, independentHome.Options);
        using var homeContext = RequestContext.UseCurrent(await homeStore.ResolveStartupMaintenanceContextAsync());
        Assert.True(await homeStore.TryAcquireRunnerLockAsync(independentHome.Project, independentHome.Run));
        var beforeHome = await homeStore.GetRunSnapshotAsync(independentHome.Run);
        await using (var connection = new SqliteConnection(independentHome.Connection))
        {
            await connection.OpenAsync();
            await using var remove = connection.CreateCommand();
            remove.CommandText = "DELETE FROM account_node_projections WHERE account_id=$owner";
            remove.Parameters.AddWithValue("$owner", independentHome.Owner);
            Assert.Equal(1, await remove.ExecuteNonQueryAsync());
        }
        var home = await homeStore.ReadInterruptedRunRecoveryEligibilityAsync(independentHome.Run);
        var homeUntouched = beforeHome == await homeStore.GetRunSnapshotAsync(independentHome.Run)
            && await homeStore.GetRunnerLockOwnerAsync(independentHome.Project) == independentHome.Run;
        homeContext.Dispose();

        var untouched = pending == await store.GetRunSnapshotAsync(current.Run)
            && await store.GetRunnerLockOwnerAsync(current.Project) == current.Run;
        var currentOwner = await store.ReadInterruptedRunRecoveryEligibilityAsync(current.Run);
        int heldCount;
        bool heldUnchanged;
        using (PhaseA.Platform.Runs.RunCancellationService.TrackProcessCleanup(current.Run))
        {
            heldCount = await store.ReconcileInterruptedRunsAsync("Recovery test after reopening an isolated store.");
            heldUnchanged = pending == await store.GetRunSnapshotAsync(current.Run)
                && await store.GetRunnerLockOwnerAsync(current.Project) == current.Run;
        }
        var recovered = await store.ReconcileInterruptedRunsAsync("Recovery test after reopening an isolated store.");
        var completed = await store.GetRunSnapshotAsync(current.Run);
        output.WriteLine("S206_S12_RECOVERY_AUTHORITY:" + JsonSerializer.Serialize(new
        {
            role, node, home, untouched, homeUntouched, missingLease, currentOwner, heldCount, heldUnchanged, recovered,
            status = completed?.Status,
            lockReleased = await store.GetRunnerLockOwnerAsync(current.Project) is null
        }));
    }

    private static async Task<(string Connection, PhaseAPlatformOptions Options, string Project, string Owner, string Run)>
        CreateRecoveryFixture(string label)
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s12-recovery-");
        var workspace = Path.Combine(root, "workspaces");
        Directory.CreateDirectory(workspace);
        var database = Path.Combine(root, "fixture.sqlite3");
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_NODE_ID"] = "s12-fixture-" + label,
        });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var owner = await store.EnsureSingleAdminAsync();
        var project = "s12-" + label;
        var layout = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(workspace, owner, project);
        var created = await store.CreateProjectAsync(new(project, owner, "Isolated restart fixture", "Isolated restart fixture",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(created.Succeeded);
        var snapshot = await store.GetProjectSnapshotAsync(project);
        Assert.NotNull(snapshot);
        var run = await store.CreateRunAsync(project, snapshot.WorkspaceId, "project-web-preview");
        return (connection, options, project, owner, run);
    }

    [Fact]
    public async Task AutomaticPackageSnapshotObservations()
    {
        const string projectId = "s87";
        const string relativePayload = "Game.Core/Payload.cs";
        const string originalText = "public sealed class OriginalPackagePayload {}";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        await fixture.Store.SetProjectBootstrapStatusAsync(projectId, "succeeded", null);
        var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned packaging fixture unavailable.");
        var payload = Path.Combine(project.RepoPath, relativePayload);
        Directory.CreateDirectory(Path.GetDirectoryName(payload)!);
        await File.WriteAllTextAsync(payload, originalText);
        var prototype = await fixture.Store.CreateRunAsync(projectId, project.WorkspaceId, "prototype-7day-playable");
        await fixture.Store.MarkRunStartedAsync(prototype);
        await fixture.Store.CompleteRunAsync(prototype, "succeeded", 0, "", "", "{}", CancellationToken.None);

        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath)!)!,
        });
        var storage = fixture.Store.CreateWorkspaceStorageService();
        var queue = new PhaseA.Platform.Runs.HeavyRunnerQueueService(null,
            PhaseA.Platform.Runs.HeavyRunnerQueueService.DefaultMaxConcurrentOtherRuns, fixture.Store);
        var noProcess = new LocalPackageNoProcess();
        var packages = new PhaseA.Platform.Readback.ProjectPackageService(fixture.Store, options, queue,
            processRunner: noProcess, storage: storage);
        var first = await packages.CreatePackageAsync(fixture.AccountId, projectId, requestContext: fixture.Context);
        Assert.Equal("succeeded", first.Status);
        Assert.NotNull(first.SnapshotId);
        var firstRun = await fixture.Store.GetRunSnapshotAsync(first.RunId);
        Assert.NotNull(firstRun?.EvidenceJson);
        var evidence = JsonSerializer.Deserialize<JsonElement>(firstRun.EvidenceJson);
        var prior = Assert.Single(storage.ListSnapshots(fixture.AccountId, projectId));
        var originalHash = Convert.ToHexString(SHA256.HashData(await File.ReadAllBytesAsync(payload)));
        string ProtectedHash(PhaseA.Platform.Workspaces.WorkspaceSnapshotRecord record) =>
            Convert.ToHexString(SHA256.HashData(record.Manifest.ReadProtectedContent()["repo/" + relativePayload]));
        var beforeHash = ProtectedHash(prior);
        var download = await packages.ReadPackageAsync(fixture.AccountId, projectId, first.FileName);
        Assert.NotNull(download);
        using var archive = new System.IO.Compression.ZipArchive(new MemoryStream(download.Content));
        using var packed = archive.GetEntry(relativePayload)!.Open();
        var archiveHash = Convert.ToHexString(await SHA256.HashDataAsync(packed));

        await File.WriteAllTextAsync(payload, "public sealed class LaterWorkspaceEdit {}");
        Assert.EndsWith(".001.zip", first.RelativePath);
        // A directory occupies the second destination so ZIP publication fails after capture.
        var secondTarget = Path.Combine(project.RepoPath, first.RelativePath[..^8] + ".002.zip");
        Directory.CreateDirectory(secondTarget);
        var second = await packages.CreatePackageAsync(fixture.AccountId, projectId, requestContext: fixture.Context);
        var secondRun = await fixture.Store.GetRunSnapshotAsync(second.RunId);
        var snapshots = storage.ListSnapshots(fixture.AccountId, projectId, includeDeleted: true);
        var priorAfter = Assert.Single(snapshots.Where(x => !x.Deleted));
        var listed = await packages.ListPackagesAsync(fixture.AccountId, projectId);
        output.WriteLine("S206_S87_PACKAGE_SNAPSHOT:" + JsonSerializer.Serialize(new
        {
            first.Status, first.SnapshotId, priorId = prior.Manifest.SnapshotId,
            recordedId = evidence.GetProperty("snapshot_id").GetString(),
            originalHash, beforeHash, archiveHash, afterHash = ProtectedHash(priorAfter),
            failedStatus = second.Status, failedCode = second.FailureCode,
            failedSnapshot = second.SnapshotId, failedRun = secondRun?.Status,
            rolledBackCapture = snapshots.Any(x => x.Deleted && x.Manifest.SnapshotId == "package-" + second.RunId),
            stagingRemoved = !Directory.Exists(Path.Combine(project.RuntimePath,"tmp","package-" + second.RunId)),
            priorAfterId = priorAfter.Manifest.SnapshotId,
            publishedSnapshots = listed?.Packages.Select(x => x.SnapshotId).ToArray(),
            lockHeld = await fixture.Store.HasRunnerLockAsync(projectId),
            processCalls = noProcess.Calls,
        }));
    }

    private sealed class LocalPackageNoProcess : PhaseA.Platform.Runs.IHostedProcessRunner
    {
        public int Calls { get; private set; }

        public Task<PhaseA.Platform.Runs.HostedProcessResult> RunAsync(PhaseA.Platform.Runs.HostedProcessCommand command,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            throw new InvalidOperationException("A local package without asset replacement must not start a process.");
        }
    }

    // ADR-0061: real local persistence survives a new test-host process; no service/global owner startup.
    [Fact]
    public Task O_E173D2E7279D() => SchedulerTestProcess.RunAsync(output, O_E173D2E7279DBody);

    [SchedulerCase]
    private async Task O_E173D2E7279DBody()
    {
        using var environment = FoundationEnvironment.Create();
        var restartInput = Environment.GetEnvironmentVariable("S206_PERSISTENCE_RESTART_INPUT");
        if (!string.IsNullOrEmpty(restartInput))
        {
            output.WriteLine("S206_FOUNDATION_REOPEN:" + JsonSerializer.Serialize(await ReadFoundationAsync(restartInput)));
            return;
        }
        var root = S206TestSupport.CreateOwnedFixtureRoot("f7-");
        Directory.CreateDirectory(root);
        var database = Path.Combine(root, "metadata.sqlite3");
        var connectionString = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        var options = FoundationOptions(root);
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
        var store = new PhaseAMetadataStore(connectionString, options);
        var account = await store.CreateUserAccountAsync("foundation-synthetic", 2);
        var credential = PhaseAAuth.HashTokenForStorage(account.Token);
        var context = await S206TestSupport.FixtureContextAsync(store, credential);
        var projectId = "f7" + Guid.NewGuid().ToString("N")[..8];
        var layout = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, account.AccountId, projectId);
        foreach (var directory in new[] { layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath }) Directory.CreateDirectory(directory);
        if (layout.RepoPath.Length > 247 || Path.Combine(layout.RepoPath, ".snapshots-f7.protected").Length > 259)
            throw new InvalidOperationException("Owned persistence fixture exceeds native cleanup path limits.");
        var content = System.Text.Encoding.UTF8.GetBytes("foundation-byte-control\r\n\0\u4e2d\n");
        File.WriteAllBytes(Path.Combine(layout.RepoPath, "persisted.txt"), content);
        var creation = await store.CreateProjectAsync(new(projectId, account.AccountId, "Foundation", "Foundation", "manual", "default", false, [],
            layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        if (!creation.Succeeded) throw new InvalidOperationException("Actual temporary project setup failed.");
        var project = await store.GetProjectSnapshotAsync(projectId) ?? throw new InvalidOperationException("Created project missing.");
        using (S206TestSupport.EnterCurrentContext(context))
            store.CreateWorkspaceStorageService().CreateSnapshot(context, project.RepoPath, "f7", project.WorkspaceId,
                project.ProjectId, "foundation-test", new HashSet<string>());
        var input = Path.Combine(root, "restart-input.json");
        File.WriteAllText(input, JsonSerializer.Serialize(new { root, accountId = account.AccountId, projectId, credential }));
        var before = await ReadFoundationAsync(input);
        // A fresh exact test-host process recreates the production store/workspace service.
        var results = Path.Combine(root, "restart-trx"); Directory.CreateDirectory(results);
        var start = new System.Diagnostics.ProcessStartInfo("dotnet")
        {
            WorkingDirectory = S206TestSupport.RepositoryRoot, UseShellExecute = false,
            RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true
        };
        foreach (var arg in new[] { "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore", "--no-build", "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.O_E173D2E7279D", "--logger", "trx", "--results-directory", results })
            start.ArgumentList.Add(arg);
        start.Environment["S206_PERSISTENCE_RESTART_INPUT"] = input;
        using var child = System.Diagnostics.Process.Start(start) ?? throw new InvalidOperationException("Readback child did not start.");
        var stdout = child.StandardOutput.ReadToEndAsync(); var stderr = child.StandardError.ReadToEndAsync();
        try { await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(90)); }
        catch { if (!child.HasExited) child.Kill(entireProcessTree: true); await child.WaitForExitAsync(); throw; }
        var captured = await stdout; var errors = await stderr;
        if (child.ExitCode != 0) throw new InvalidOperationException("Separate readback harness failed: " + captured + errors);
        var files = Directory.GetFiles(results, "*.trx");
        if (files.Length != 1) throw new InvalidOperationException("Separate readback requires one fresh TRX.");
        var trx = System.Xml.Linq.XDocument.Load(files[0]); System.Xml.Linq.XNamespace ns = "http://microsoft.com/schemas/VisualStudio/TeamTest/2010";
        var units = trx.Descendants(ns + "UnitTestResult").ToArray();
        var methods = trx.Descendants(ns + "TestMethod").ToArray();
        if (units.Length != 1 || units[0].Attribute("outcome")?.Value != "Passed" || methods.Length != 1 ||
            methods[0].Attribute("name")?.Value != nameof(O_E173D2E7279D) ||
            methods[0].Attribute("className")?.Value.Split(',')[0] != GetType().FullName)
            throw new InvalidOperationException("Separate readback ran the wrong native case.");
        var lines = units[0].Descendants(ns + "StdOut").SelectMany(n => n.Value.Split('\n')).Select(s => s.Trim())
            .Where(s => s.StartsWith("S206_FOUNDATION_REOPEN:", StringComparison.Ordinal)).ToArray();
        if (lines.Length != 1) throw new InvalidOperationException("Separate readback observation is ambiguous.");
        var after = JsonSerializer.Deserialize<JsonElement>(lines[0]["S206_FOUNDATION_REOPEN:".Length..]);
        output.WriteLine("S206_FOUNDATION:" + JsonSerializer.Serialize(new
        {
            schema = "s206.local-foundation.v1", before, after, expectedContentSha256 = Convert.ToHexString(SHA256.HashData(content)).ToLowerInvariant(),
            processId = Environment.ProcessId, childLauncherProcessId = child.Id,
            framework = System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription,
            storeAssembly = typeof(PhaseAMetadataStore).Assembly.GetName().Name,
            sqliteAssembly = typeof(SqliteConnection).Assembly.GetName().Name,
            storageAssembly = typeof(PhaseA.Platform.Workspaces.WorkspaceStorageService).Assembly.GetName().Name,
            sourceHead = await FoundationHeadAsync(),
            sourceHashes = new[] { "PhaseA.Platform/Program.cs", "PhaseA.Platform/Data/PhaseAMetadataStore.cs", "PhaseA.Platform/Data/SqliteMetadataSchema.cs",
                "PhaseA.Platform/Workspaces/WorkspaceStorageService.cs", "PhaseA.Platform/PhaseA.Platform.csproj", "PhaseA.Platform/packages.lock.json" }
                .ToDictionary(p => p, p => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(Path.Combine(S206TestSupport.RepositoryRoot, p)))).ToLowerInvariant()),
            nativeReadbackTrx = files[0], fixedAnchorOpened = false, windowsAccountOrCredentialCreated = false
        }));
    }

    // The nonparallel collection confines these temporary process environment values.
    // No machine/user environment, key directory or existing ACL is modified.
    private sealed class FoundationEnvironment : IDisposable
    {
        private readonly string? _oldOwner = Environment.GetEnvironmentVariable("S206_OWNED_FIXTURE_ROOT");
        private readonly string? _oldKeys = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
        private bool _changed;
        internal static FoundationEnvironment Create()
        {
            var scope = new FoundationEnvironment();
            if (string.IsNullOrWhiteSpace(scope._oldOwner) && string.IsNullOrWhiteSpace(scope._oldKeys))
            {
                // ADR-0061: direct .NET runs use the same repository-owned boundary as Python.
                var logs = Path.Combine(S206TestSupport.RepositoryRoot, "logs");
                RunnerIsolationPolicy.RequireNoReparsePoint(S206TestSupport.RepositoryRoot, logs);
                var owner = Path.Combine(logs, "f7s-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(owner);
                Environment.SetEnvironmentVariable("S206_OWNED_FIXTURE_ROOT", owner);
                Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", Path.Combine(owner, "synthetic-snapshot-keys"));
                scope._changed = true;
            }
            try
            {
                var owner = Environment.GetEnvironmentVariable("S206_OWNED_FIXTURE_ROOT");
                var keys = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
                if (string.IsNullOrWhiteSpace(owner) || string.IsNullOrWhiteSpace(keys) || !Directory.Exists(owner) ||
                    !Path.GetFullPath(keys).StartsWith(Path.GetFullPath(owner) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("Foundation keys require an explicit owned fixture scope.");
                RunnerIsolationPolicy.RequireNoReparsePoint(owner, owner);
                if (Directory.Exists(keys)) RunnerIsolationPolicy.RequireNoReparsePoint(owner, keys);
                return scope;
            }
            catch { scope.Dispose(); throw; }
        }
        public void Dispose()
        {
            if (!_changed) return;
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", _oldKeys);
            Environment.SetEnvironmentVariable("S206_OWNED_FIXTURE_ROOT", _oldOwner);
            _changed = false;
        }
    }

    private static PhaseAPlatformOptions FoundationOptions(string root) => S206TestSupport.OwnedNodeOptions(new()
    {
        ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "w"),
        ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3"),
        ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage("synthetic-foundation-admin-not-a-real-credential")
    });

    private static async Task<object> ReadFoundationAsync(string input)
    {
        var owner = Environment.GetEnvironmentVariable("S206_OWNED_FIXTURE_ROOT") ?? throw new InvalidOperationException("Owned fixture parent required.");
        var full = Path.GetFullPath(input);
        if (!full.StartsWith(Path.GetFullPath(owner) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Readback path escapes the owned fixture.");
        RunnerIsolationPolicy.RequireNoReparsePoint(owner, full);
        using var document = JsonDocument.Parse(File.ReadAllBytes(full)); var state = document.RootElement;
        var root = state.GetProperty("root").GetString()!;
        if (Path.GetDirectoryName(full) != root) throw new InvalidOperationException("Readback root does not match its input.");
        var database = Path.Combine(root, "metadata.sqlite3");
        var connectionString = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        var store = new PhaseAMetadataStore(connectionString, FoundationOptions(root));
        var context = await S206TestSupport.FixtureContextAsync(store, state.GetProperty("credential").GetString()!);
        var project = await store.GetProjectSnapshotAsync(state.GetProperty("projectId").GetString()!)
            ?? throw new InvalidOperationException("Persisted project readback is missing.");
        PhaseA.Platform.Workspaces.WorkspaceSnapshotRecord[] snapshots;
        using (S206TestSupport.EnterCurrentContext(context))
            snapshots = store.CreateWorkspaceStorageService().ListSnapshots(context.AccountId, project.ProjectId).ToArray();
        var snapshot = snapshots.Single();
        var manifestRaw = File.ReadAllBytes(snapshot.ManifestPath);
        var contentPath = Path.Combine(project.RepoPath, "persisted.txt");
        var payloadPath = Path.ChangeExtension(snapshot.ManifestPath, ".protected");
        var databases = new List<object>();
        await using (var connection = new SqliteConnection(connectionString))
        {
            await connection.OpenAsync(); await using var command = connection.CreateCommand(); command.CommandText = "PRAGMA database_list;";
            await using var reader = await command.ExecuteReaderAsync();
            while (await reader.ReadAsync()) databases.Add(new { name = reader.GetString(1), file = reader.GetString(2) });
        }
        var header = new byte[16]; using (var file = new FileStream(database, FileMode.Open, FileAccess.Read, FileShare.ReadWrite)) file.ReadExactly(header);
        return new
        {
            processId = Environment.ProcessId, accountId = context.AccountId, projectId = project.ProjectId, workspaceId = project.WorkspaceId,
            expectedAccountId = state.GetProperty("accountId").GetString(), projectAccountId = project.AccountId,
            databasePath = database, databases, sqliteHeaderHex = Convert.ToHexString(header),
            databaseIdentity = FoundationFileIdentity(database), contentIdentity = FoundationFileIdentity(contentPath),
            contentSha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(contentPath))).ToLowerInvariant(),
            manifestIdentity = FoundationFileIdentity(snapshot.ManifestPath), manifestSha256 = Convert.ToHexString(SHA256.HashData(manifestRaw)).ToLowerInvariant(),
            payloadIdentity = FoundationFileIdentity(payloadPath), payloadSha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(payloadPath))).ToLowerInvariant(),
            snapshotId = snapshot.Manifest.SnapshotId, snapshotManifest = snapshot.Manifest,
            serviceType = store.CreateWorkspaceStorageService().GetType().FullName
        };
    }

    private static string FoundationFileIdentity(string path)
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("This observation requires Windows file identity.");
        using var file = File.OpenHandle(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, FileOptions.None);
        if (!FoundationFileInformation(file, out var data)) throw new System.ComponentModel.Win32Exception(System.Runtime.InteropServices.Marshal.GetLastWin32Error());
        if ((data.Attributes & 0x400) != 0 || data.Links != 1) throw new InvalidOperationException("Readback file is aliased.");
        return $"{data.Volume:X8}:{((ulong)data.High << 32) | data.Low}";
    }
    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    private struct FoundationFileInfo
    {
        public uint Attributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME Creation, Access, Write;
        public uint Volume, SizeHigh, SizeLow, Links, High, Low;
    }
    [System.Runtime.InteropServices.DllImport("kernel32.dll", EntryPoint = "GetFileInformationByHandle", SetLastError = true)]
    [return: System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.Bool)]
    private static extern bool FoundationFileInformation(Microsoft.Win32.SafeHandles.SafeFileHandle file, out FoundationFileInfo data);
    private static async Task<string> FoundationHeadAsync()
    {
        var start = new System.Diagnostics.ProcessStartInfo("git") { WorkingDirectory = S206TestSupport.RepositoryRoot,
            RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true };
        start.ArgumentList.Add("rev-parse"); start.ArgumentList.Add("HEAD");
        using var process = System.Diagnostics.Process.Start(start)!;
        var text = process.StandardOutput.ReadToEndAsync(); await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(10));
        if (process.ExitCode != 0) throw new InvalidOperationException("Source HEAD unavailable.");
        return (await text).Trim();
    }

    [Fact]
    public async Task O_B093CBB29DA6()
    {
        var root = Path.Combine(Path.GetTempPath(), "s206-home-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3")
        });
        await SqliteMetadataSchema.InitializeAsync("Data Source=" + options.MetadataDatabasePath);
        var store = new PhaseAMetadataStore("Data Source=" + options.MetadataDatabasePath, options);
        var observation=JsonSerializer.SerializeToNode(await ObserveAsync(root,store))!.AsObject();
        observation["bindingReentry"]=JsonSerializer.SerializeToNode(await ObserveBindingReentryAsync());
        output.WriteLine("S206_PERSISTENCE:"+observation.ToJsonString());
    }

    [Fact]
    public async Task O_B30BD7CEB94E()
    {
        var root = Path.Combine(Path.GetTempPath(), "s206-new-home-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3")
        });
        await SqliteMetadataSchema.InitializeAsync("Data Source=" + options.MetadataDatabasePath);
        var store = new PhaseAMetadataStore("Data Source=" + options.MetadataDatabasePath, options);
        output.WriteLine("S206_PERSISTENCE:" + JsonSerializer.Serialize(await ObserveAsync(root, store)));
    }

    [Fact]
    public async Task O_B77520560CA4()
    {
        var root = Path.Combine(Path.GetTempPath(), "s206-atomic-home-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3")
        });
        await SqliteMetadataSchema.InitializeAsync("Data Source=" + options.MetadataDatabasePath);
        var store = new PhaseAMetadataStore("Data Source=" + options.MetadataDatabasePath, options);
        output.WriteLine("S206_PERSISTENCE:" + JsonSerializer.Serialize(await ObserveAsync(root, store)));
    }

    [Fact]
    public void O_53E6DDB4537B()
    {
        var configuration = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(Path.GetTempPath(), "s206-authority-options")
        });
        WriteAuthorityObservation(configuration);
    }

    internal void WriteAuthorityObservation(PhaseAPlatformOptions configuration)
    {
        // Read the real handoff and immutable owning source; these are not runtime pass flags.
        var root = S206TestSupport.RepositoryRoot;
        var adr = File.ReadAllText(Path.Combine(root, "docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md"));
        var spine = File.ReadAllBytes(Path.Combine(root, "_bmad-output/planning-artifacts/architecture/architecture-s2-06-20261028/ARCHITECTURE-SPINE.md"));
        var document = File.ReadAllText(Path.Combine(root, "docs/workflows/phase-service-node-identity-and-roles.md"));
        output.WriteLine("S206_AUTHORITY:" + JsonSerializer.Serialize(new
        {
            adr, document, phaseServiceState = configuration.PhaseServiceState,
            productionRoleEnabled = configuration.ProductionRoleEnabled, spineSha256 = Convert.ToHexString(SHA256.HashData(spine)).ToLowerInvariant(),
            ownerPaths = new[] { "PhaseA.Platform/Program.cs", "PhaseA.Platform/Data/PhaseAMetadataStore.cs", "PhaseA.Platform/Data/SqliteMetadataSchema.cs", "PhaseA.Platform/Security/RequestContext.cs" }
                .Select(path => new { path, present = File.Exists(Path.Combine(root, path)) }).ToArray()
        }));
    }

    private static async Task<object> ObserveBindingReentryAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"unchanged","missing-home","missing-project","missing-projection","stale-projection"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            if(mode!="unchanged")await f.FaultAsync(f.First,mode);
            var before=await f.OwnershipAsync(f.First);var hash=f.ContentHash(f.First);
            var rejected=false;
            try {await SqliteMetadataSchema.InitializeSingleNodeTestAsync(f.ConnectionString,f.Options);}
            catch(InvalidOperationException) {rejected=true;}
            var after=await f.OwnershipAsync(f.First);
            using var beforeDocument=JsonDocument.Parse(before);
            var beforeFields=beforeDocument.RootElement;
            using var afterDocument=JsonDocument.Parse(after);
            var afterFields=afterDocument.RootElement;
            rows.Add(new {mode,rejected,unchanged=before==after&&hash==f.ContentHash(f.First),
                authorityUnchanged=new[]{0,1,2,5}.All(i=>beforeFields[i].GetRawText()==afterFields[i].GetRawText())&&hash==f.ContentHash(f.First),
                projectionCurrent=afterFields[3].ValueKind!=JsonValueKind.Null&&afterFields[4].ValueKind!=JsonValueKind.Null
                    &&afterFields[3].GetString()==afterFields[0].GetString()&&afterFields[4].GetInt64()==afterFields[5].GetInt64()});
        }

        // Explicit revocation is a valid persisted state, not damaged ownership.
        // Real startup must retain that project without seeding it, while another
        // enabled local account still receives the existing harmless seed.
        await using var disabled=await S206AuthorityFixture.CreateAsync();
        foreach(var resource in new[]{disabled.First,disabled.Second,disabled.Admin})
            await disabled.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
        await disabled.FaultAsync(disabled.First,"revoked");
        var prior=await disabled.OwnershipAsync(disabled.First);var sentinel=disabled.ContentHash(disabled.First);
        var source=Path.Combine(disabled.Root,"small-reentry-source");Directory.CreateDirectory(source);
        File.WriteAllText(Path.Combine(source,"Directory.Build.props"),"s206-disabled-owner-positive");
        bool started,firstSeeded,secondSeeded;
        await using(var host=await S206OwnedHost.StartAsync(disabled.Root,Guid.NewGuid().ToString("N"),repositoryRoot:source))
        {
            started=host.Started;
            firstSeeded=File.Exists(Path.Combine(disabled.First.Project.RepoPath,"Directory.Build.props"));
            var second=Path.Combine(disabled.Second.Project.RepoPath,"Directory.Build.props");
            secondSeeded=File.Exists(second)&&File.ReadAllText(second)=="s206-disabled-owner-positive";
        }
        return new {cases=rows,disabledOwner=new {started,firstSeeded,secondSeeded,
            unchanged=prior==await disabled.OwnershipAsync(disabled.First)&&sentinel==disabled.ContentHash(disabled.First),
            retained=await disabled.Store.GetProjectSnapshotAsync(disabled.First.Project.ProjectId) is not null}};
    }

    private static async Task<object> ObserveAsync(string root, PhaseAMetadataStore legacyStore)
    {
        Directory.CreateDirectory(root);
        var database = Path.Combine(root, "metadata.sqlite3");
        var first = await legacyStore.CreateUserAccountAsync("home-a", 2);
        var second = await legacyStore.CreateUserAccountAsync("home-b", 2);
        for (var index = 0; index < 4; index++)
            await legacyStore.UpsertAiCodeMirrorKeyAsync(new AiCodeMirrorKeyImportCommand("synthetic-fixture-key-" + index, CredentialImported: true));
        var installedBeforeStartup = await ColumnsAsync(database, "accounts");
        var adminToken = Guid.NewGuid().ToString("N");
        var sessions = new List<object>();
        int adminListStatus, userAdminStatus, forgedCreateStatus, newStatus, disableStatus;
        JsonElement adminUsers = default;
        string? directAccountId = null;
        string? newAccountId = null;
        object initialState, changedState, faultBefore, faultAfter;
        bool projectionFaultReached = false;
        bool creationFaultReached = false;
        int? faultStatus = null;
        await using (var host = await S206OwnedHost.StartAsync(root, adminToken))
        {
            if (!host.Started) throw new InvalidOperationException("Valid persistence fixture host rejected startup.");
            var currentOptions = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
                ["PHASEA_METADATA_DB_PATH"] = database,
                ["PHASEA_NODE_ID"] = "test-physical-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "entry,production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "true"
            });
            var currentStore = new PhaseAMetadataStore("Data Source=" + database, currentOptions);
            using var admin = host.Client();
            using var a = host.Client(first.Token);
            using var b = host.Client(second.Token);
            foreach (var pair in new[] { (first.AccountId, a), (second.AccountId, b) })
            {
                using var response = await pair.Item2.GetAsync("/api/session?accountId=foreign&homeNodeId=foreign&nodeId=foreign");
                sessions.Add(new { accountId = pair.Item1, status = (int)response.StatusCode,
                    body = JsonDocument.Parse(await response.Content.ReadAsStringAsync()).RootElement.Clone() });
            }
            using (var response = await admin.GetAsync("/api/admin/users"))
            {
                adminListStatus = (int)response.StatusCode;
                adminUsers = JsonDocument.Parse(await response.Content.ReadAsStringAsync()).RootElement.Clone();
            }
            using (var response = await a.GetAsync("/api/admin/users")) userAdminStatus = (int)response.StatusCode;
            using (var response = await a.PostAsJsonAsync("/api/admin/users", new { username = "forged", projectLimit = 1, role = "admin", nodeId = "foreign", homeNodeId = "foreign" }))
                forgedCreateStatus = (int)response.StatusCode;
            using (var response = await admin.PostAsJsonAsync("/api/admin/users", new { username = "central-created", projectLimit = 1, nodeId = "foreign", homeNodeId = "foreign" }))
            {
                newStatus = (int)response.StatusCode;
                if (response.IsSuccessStatusCode)
                    newAccountId = JsonDocument.Parse(await response.Content.ReadAsStringAsync()).RootElement.GetProperty("accountId").GetString();
            }
            directAccountId = (await currentStore.CreateUserAccountAsync("direct-central", 1)).AccountId;
            initialState = await StateAsync(database);
            using (var response = await admin.PostAsJsonAsync("/api/admin/users/" + first.AccountId + "/status", new { disabled = true }))
                disableStatus = (int)response.StatusCode;
            changedState = await StateAsync(database);
            using (var response = await admin.PostAsJsonAsync("/api/admin/users/" + first.AccountId + "/status", new { disabled = false }))
                _ = await response.Content.ReadAsStringAsync();
            faultBefore = await StateAsync(database);
            var projectionColumns = await ColumnsAsync(database, "account_node_projections");
            if (projectionColumns.Count > 0)
            {
                await using var connection = new SqliteConnection("Data Source=" + database);
                await connection.OpenAsync();
                await using var fault = connection.CreateCommand();
                fault.CommandText = "CREATE TRIGGER s206_projection_insert_fault BEFORE INSERT ON account_node_projections BEGIN SELECT RAISE(ABORT,'s206_owned_projection_fault'); END; CREATE TRIGGER s206_projection_update_fault BEFORE UPDATE ON account_node_projections BEGIN SELECT RAISE(ABORT,'s206_owned_projection_fault'); END;";
                await fault.ExecuteNonQueryAsync();
                try
                {
                    try { await currentStore.SetUserDisabledAsync(first.AccountId, true); }
                    catch (SqliteException exception) when (exception.Message.Contains("s206_owned_projection_fault", StringComparison.Ordinal))
                    {
                        projectionFaultReached = true;
                        faultStatus = exception.SqliteErrorCode;
                    }
                    try { await currentStore.CreateUserAccountAsync("interrupted-new", 1); }
                    catch (SqliteException exception) when (exception.Message.Contains("s206_owned_projection_fault", StringComparison.Ordinal))
                    {
                        creationFaultReached = true;
                    }
                }
                finally
                {
                    fault.CommandText = "DROP TRIGGER s206_projection_insert_fault; DROP TRIGGER s206_projection_update_fault;";
                    await fault.ExecuteNonQueryAsync();
                }
            }
            faultAfter = await StateAsync(database);
        }
        var beforeConflict = await StateAsync(database);
        var conflicts = new List<object>();
        foreach (var candidate in new[] { "other-physical-node", "TEST-PHYSICAL-NODE", " test-physical-node " })
        {
            await using var conflict = await S206OwnedHost.StartAsync(root, adminToken, nodeId: candidate);
            conflicts.Add(new { candidate, conflict.Started, state = await StateAsync(database) });
        }
        int falsePolicyStatus;
        int falsePolicyControlStatus;
        string? falsePolicyAccountId = null;
        await using (var host = await S206OwnedHost.StartAsync(root, adminToken, acceptNewAccounts: false))
        {
            if (!host.Started) throw new InvalidOperationException("Policy-false fixture lost valid existing entry duties.");
            using var admin = host.Client();
            using (var control = await admin.GetAsync("/api/admin/users")) falsePolicyControlStatus = (int)control.StatusCode;
            using var response = await admin.PostAsJsonAsync("/api/admin/users", new { username = "policy-must-not-create", projectLimit = 1 });
            falsePolicyStatus = (int)response.StatusCode;
            if (response.IsSuccessStatusCode)
                falsePolicyAccountId = JsonDocument.Parse(await response.Content.ReadAsStringAsync()).RootElement.GetProperty("accountId").GetString();
        }
        var unsafeConsumers = new[] { "ArtifactReadbackService", "ProjectCreationService", "ProjectDraftImportService", "ProjectInitializationService", "ProjectInitializationRecoveryService", "ProjectWorkspaceMaintenanceService", "PrototypeWorkflowService", "ProjectWebPreviewService", "HostedProcessRunner", "SkillActionService", "ChatService" }
            .SelectMany(name => typeof(Program).Assembly.GetTypes().Where(type => type.Name == name))
            .Where(type => type.GetConstructors().Any(ctor => ctor.GetParameters().Any(parameter =>
                parameter.ParameterType == typeof(PhaseAMetadataStore) || parameter.ParameterType == typeof(PhaseAPlatformOptions) ||
                parameter.ParameterType == typeof(IServiceProvider) || parameter.ParameterType == typeof(SqliteConnection))))
            .Select(type => type.FullName).ToArray();
        return new
        {
            firstId = first.AccountId, secondId = second.AccountId, installedBeforeStartup, sessions,
            adminListStatus, adminUsers, userAdminStatus, forgedCreateStatus, newStatus, newAccountId, directAccountId,
            initialState, changedState, disableStatus, faultBefore, faultAfter, faultStatus, projectionFaultReached, creationFaultReached,
            beforeConflict, conflicts, falsePolicyStatus, falsePolicyControlStatus, falsePolicyAccountId,
            finalState = await StateAsync(database), unsafeConsumers
        };
    }

    private static async Task<List<object>> ColumnsAsync(string database, string table)
    {
        if (table is not "accounts" and not "account_node_projections") throw new ArgumentException("Unknown fixture table.");
        var rows = new List<object>();
        await using var connection = new SqliteConnection("Data Source=" + database);
        await connection.OpenAsync();
        await using var command = connection.CreateCommand();
        command.CommandText = "PRAGMA table_info(" + table + ");";
        await using var reader = await command.ExecuteReaderAsync();
        while (await reader.ReadAsync()) rows.Add(new { name = reader.GetString(1), notNull = reader.GetInt64(3) != 0 });
        return rows;
    }

    private static async Task<object> StateAsync(string database)
    {
        await using var connection = new SqliteConnection("Data Source=" + database);
        await connection.OpenAsync();
        var columns = new HashSet<string>(StringComparer.Ordinal);
        await using (var command = connection.CreateCommand())
        {
            command.CommandText = "PRAGMA table_info(accounts);";
            await using var reader = await command.ExecuteReaderAsync();
            while (await reader.ReadAsync()) columns.Add(reader.GetString(1));
        }
        var accounts = new List<Dictionary<string, object?>>();
        await using (var command = connection.CreateCommand())
        {
            command.CommandText = "SELECT id,is_disabled," + (columns.Contains("home_node_id") ? "home_node_id" : "NULL AS home_node_id") +
                "," + (columns.Contains("authority_revision") ? "authority_revision" : "NULL AS authority_revision") + " FROM accounts ORDER BY id;";
            await using var reader = await command.ExecuteReaderAsync();
            while (await reader.ReadAsync()) accounts.Add(Enumerable.Range(0, reader.FieldCount).ToDictionary(reader.GetName,
                index => reader.IsDBNull(index) ? null : reader.GetValue(index)));
        }
        var projections = new List<Dictionary<string, object?>>();
        await using (var command = connection.CreateCommand())
        {
            command.CommandText = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='account_node_projections';";
            if (Convert.ToInt64(await command.ExecuteScalarAsync()) > 0)
            {
                command.CommandText = "SELECT account_id,home_node_id,is_enabled,authority_revision FROM account_node_projections ORDER BY account_id;";
                await using var reader = await command.ExecuteReaderAsync();
                while (await reader.ReadAsync()) projections.Add(Enumerable.Range(0, reader.FieldCount).ToDictionary(reader.GetName,
                    index => reader.IsDBNull(index) ? null : reader.GetValue(index)));
            }
        }
        return new { accounts, projections };
    }
}
