using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.DependencyInjection;
using System.Net.Sockets;
using System.Net;
using System.Diagnostics;
using System.Text.Json;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Readback;
using System.Reflection;
using PhaseA.Platform.Data;
using PhaseA.Platform.Projects;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

[CollectionDefinition("S206 role closure environment", DisableParallelization = true)]
public sealed class S206RoleClosureEnvironmentCollection { }

// ADR-0061 AD19/20: Program fixtures mutate process environment and console state.
[Collection("S206 role closure environment")]
// ADR-0061 AD19/20: all state is disposable; actual services and real hosted timer.
public sealed class NodeRoleClosureTests(ITestOutputHelper output)
{
    // ADR-0061 AD18/20: exercise the ordered startup gates with a private scheduler file.
    [Fact]
    public Task S83ProductionRegistrationProofs() => SchedulerTestProcess.RunAsync(output, S83ProductionRegistrationProofsBody);

    [SchedulerCase]
    private async Task S83ProductionRegistrationProofsBody()
    {
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s83-startup-")).FullName;
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3"),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = options.MetadataDatabasePath,
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.EnsureSingleAdminAsync();
        const string projectId = "s83-owned-project";
        var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, account, projectId);
        var project = await store.CreateProjectAsync(new(projectId, account, "Startup", "Startup",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(project.Succeeded);
        var saved = await store.GetProjectSnapshotAsync(projectId);
        var run = await store.CreateRunAsync(projectId, saved!.WorkspaceId, "s83-startup");

        async Task UpdateFixtureAsync(string statement)
        {
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
            await db.OpenAsync();
            await using var command = db.CreateCommand();
            command.CommandText = statement;
            command.Parameters.AddWithValue("$run", run);
            Assert.True(await command.ExecuteNonQueryAsync() > 0);
        }

        async Task<object> ObserveAsync(string condition, bool pendingCleanup = false)
        {
            var steps = new List<string>();
            var registered = 0;
            bool admitted = false, drained = false;
            string? refusal = null;
            SchedulerOwnedWork? scheduler = null;
            try
            {
                scheduler = await Program.CompleteProductionStartupAsync(
                    async () =>
                    {
                        steps.Add("binding-and-owner");
                        await Program.RecoverVerifiedPriorSchedulerAsync(connection, options, _ => null);
                    },
                    () => steps.Add("facades"),
                    async () =>
                    {
                        steps.Add("cleanup");
                        if (pendingCleanup)
                            await UpdateFixtureAsync("UPDATE runs SET status='running' WHERE id=$run;");
                        await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connection);
                    },
                    () =>
                    {
                        steps.Add("consumer");
                        _ = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, (NodeProjectMetadata)store);
                        registered++;
                    });
                admitted = SchedulerOwnedWork.HasProductionHost && !SchedulerOwnedWork.IsHostAdmissionClosed;
            }
            catch (InvalidOperationException error)
            {
                refusal = error.Message;
            }
            finally
            {
                if (scheduler is not null)
                {
                    scheduler.CloseAdmission();
                    drained = await scheduler.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(5));
                }
            }
            return new { condition, steps, registered, admitted, drained, refusal };
        }

        var cases = new List<object> { await ObserveAsync("owner_missing") };
        using var owner = File.Open(Path.Combine(root, "fixture-scheduler.lock"), FileMode.CreateNew,
            FileAccess.ReadWrite, FileShare.None);
        Program.RetainSchedulerOwnership(owner);
        await UpdateFixtureAsync("UPDATE account_node_projections SET authority_revision=authority_revision+1;");
        cases.Add(await ObserveAsync("binding_invalid"));
        await UpdateFixtureAsync("UPDATE account_node_projections SET authority_revision=authority_revision-1;");
        cases.Add(await ObserveAsync("cleanup_unknown", pendingCleanup: true));
        await UpdateFixtureAsync("UPDATE runs SET status='queued' WHERE id=$run;");
        cases.Add(await ObserveAsync("verified"));
        var assembly = typeof(Program).Assembly.Location;
        var assemblySha256 = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(assembly)))
            .ToLowerInvariant();
        output.WriteLine("S206_S83_STARTUP_PROOFS:" + JsonSerializer.Serialize(new { cases, assemblySha256 }));
    }


    // ADR-0061 AD19/20: use the real preview owners with isolated SQLite and no external exporter.
    [Fact]
    public Task S53DetachedPreviewRoleAtDispatchAndPublication() => SchedulerTestProcess.RunAsync(output, S53DetachedPreviewRoleAtDispatchAndPublicationBody);

    [SchedulerCase]
    private async Task S53DetachedPreviewRoleAtDispatchAndPublicationBody()
    {
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s53-preview-")).FullName;
        var localEngine = Path.Combine(root, "fixture-engine");
        await File.WriteAllTextAsync(localEngine, "Inert engine pathname for the injected runner");
        var previous = Environment.GetEnvironmentVariable("PHASEA_GODOT3_BIN");
        Environment.SetEnvironmentVariable("PHASEA_GODOT3_BIN", localEngine);
        var results = new List<object>();
        var scheduler = SchedulerOwnedWork.BindProductionHost();
        try
        {
            foreach (var mode in new[] { "current-production", "closed-before-dispatch", "closed-before-publication" })
            {
                var directory = Directory.CreateDirectory(Path.Combine(root, mode)).FullName;
                var options = S206TestSupport.OwnedNodeOptions(new()
                {
                    ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(directory, "workspaces"),
                    ["PHASEA_WEB_PREVIEW_SIGNING_SECRET"] = "local-fixture-" + Guid.NewGuid().ToString("N"),
                });
                var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
                {
                    DataSource = Path.Combine(directory, "metadata.sqlite3"), Pooling = false,
                }.ToString();
                await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
                var store = new PhaseAMetadataStore(connection, options);
                var owner = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
                using var context = S206TestSupport.EnterCurrentContext(owner);
                using var lifetime = new LeaseFixtureLifetime();
                options.BindNodeLifetime(lifetime);
                const string projectId = "s53-owned-preview";
                const string fileName = "Fixture-v0.1.20261205.001.zip";
                var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, owner.AccountId, projectId);
                var created = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Preview", "Preview",
                    "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
                if (!created.Succeeded)
                    throw new InvalidOperationException("Could not create the S53 SQLite fixture.");
                await store.SetProjectBootstrapStatusAsync(projectId, "succeeded", null);
                var exports = Directory.CreateDirectory(Path.Combine(layout.RepoPath, "exports")).FullName;
                using (var zip = System.IO.Compression.ZipFile.Open(Path.Combine(exports, fileName),
                           System.IO.Compression.ZipArchiveMode.Create))
                {
                    void Add(string name, string value)
                    {
                        using var writer = new StreamWriter(zip.CreateEntry(name).Open());
                        writer.Write(value);
                    }
                    Add("PACKAGE-MANIFEST.json", """{"project_name":"Fixture","game_name":"Fixture","game_type_source":"Generic Adventure"}""");
                    Add("project.godot", "config_version=5\n[application]\nconfig/name=\"Fixture\"\nrun/main_scene=\"res://Main.tscn\"\n");
                    Add("Main.tscn", "[gd_scene format=3]\n[node name=\"Fixture\" type=\"Node2D\"]\n");
                }

                using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
                var exporter = new S53PreviewExporter(mode == "closed-before-publication"
                    ? () => lifetime.StopApplication() : null);
                var service = new ProjectWebPreviewService(store, options,
                    new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, store), processRunner: exporter);
                var admission = await service.QueuePreviewAsync(owner.AccountId, projectId, fileName, deadline.Token);
                if (admission.Status != "queued" || string.IsNullOrWhiteSpace(admission.RunId))
                    throw new InvalidOperationException("S53 did not reach normal product admission: " + admission.FailureCode);

                var publishedRoot = Path.Combine(exports, "web-previews");
                var before = (await store.ListArtifactsForRunAsync(admission.RunId)).Count;
                string? denial = null;
                ProjectWebPreviewResult? generated = null;
                var productionOpenAtDispatch = !options.NodeProductionStopping && options.ProductionRoleEnabled;
                await SchedulerOwnedWork.Run(async () =>
                {
                    if (mode == "closed-before-dispatch")
                        lifetime.StopApplication();
                    productionOpenAtDispatch = !options.NodeProductionStopping && options.ProductionRoleEnabled;
                    try
                    {
                        generated = await service.GenerateQueuedPreviewAsync(
                            owner.AccountId, projectId, fileName, admission.RunId, deadline.Token);
                    }
                    catch (UnauthorizedAccessException error)
                    {
                        denial = error.Message;
                    }
                }, deadline.Token);
                var artifacts = await store.ListArtifactsForRunAsync(admission.RunId);
                var run = await store.GetRunSnapshotAsync(admission.RunId);
                results.Add(new
                {
                    mode, admission = admission.Status, productionOpenAtDispatch,
                    productionOpenAfterExport = options.ProductionRoleEnabled && !options.NodeProductionStopping,
                    exporter.Calls, exporter.ReachedPublicationBoundary, denial, result = generated?.Status,
                    started = run?.StartedUtc is not null, storedResult = run?.Status,
                    before, after = artifacts.Count,
                    published = Directory.Exists(publishedRoot)
                        ? Directory.GetDirectories(publishedRoot).Count(path => !Path.GetFileName(path).StartsWith('.')) : 0,
                    staging = Directory.Exists(publishedRoot)
                        ? Directory.GetDirectories(publishedRoot).Count(path => Path.GetFileName(path).StartsWith('.')) : 0,
                });
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("PHASEA_GODOT3_BIN", previous);
            scheduler.CloseAdmission();
            if (!await scheduler.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(5)))
                throw new InvalidOperationException("S53 fixture work did not drain.");
        }
        output.WriteLine("S206_S53_PREVIEW_ROLE:" + JsonSerializer.Serialize(results));
    }

    private sealed class S53PreviewExporter(Action? afterExport) : IHostedProcessRunner
    {
        public int Calls { get; private set; }
        public bool ReachedPublicationBoundary { get; private set; }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls++;
            var outputDirectory = Path.GetDirectoryName(command.Arguments.Last())
                ?? throw new InvalidOperationException("The S53 test runner lacks an output directory.");
            File.WriteAllText(Path.Combine(outputDirectory, "index.html"), """
            <!DOCTYPE html>
            <html>
            <head>
                <style>
            		#status-progress-inner {
            			height: 100%;
            		}
                </style>
            </head>
            <body>
                <div id='status-progress' style='display: none;' oncontextmenu='event.preventDefault();'><div id ='status-progress-inner'></div></div>
                <script type='text/javascript' src='index.js'></script>
                <script type='text/javascript'>
                    const GODOT_CONFIG = {"args":[],"canvasResizePolicy":2,"executable":"index","fileSizes":{"index.pck":10,"index.wasm":20}};
                    var engine = new Engine(GODOT_CONFIG);
                    (function() {
            			var statusProgressInner = document.getElementById('status-progress-inner');
            			var statusIndeterminate = document.getElementById('status-indeterminate');
            			var initializing = true;
            			var statusMode = 'hidden';
            			[statusProgress, statusIndeterminate, statusNotice].forEach(elem => {
            			});
            			statusProgress.style.display = 'block';
            						break;
            			statusIndeterminate.style.display = 'block';
            						animationCallbacks.push(animateStatusIndeterminate);
            			statusProgressInner.style.width = current/total * 100 + '%';
            							setStatusMode('progress');
            			setStatusMode('hidden');
            					initializing = false;
                    })();
                </script>
            </body>
            </html>
            """, System.Text.Encoding.UTF8);
            File.WriteAllText(Path.Combine(outputDirectory, "index.js"), """
            const Preloader = function () {
                this.preload = function (pathOrBuffer, destPath, fileSize) {};
                this.loadPromise = function (file, fileSize, raw = false) {};
            };
            const InternalConfig = function (initConfig) { // eslint-disable-line no-unused-vars
            };
            Config.prototype.getModuleConfig = function (loadPath, response) {
                return {
                        'locateFile': function (path) {
                            if (path.endsWith('.worker.js')) {
                                return `${loadPath}.worker.js`;
                            } else if (path.endsWith('.audio.worklet.js')) {
                                return `${loadPath}.audio.worklet.js`;
                            } else if (path.endsWith('.js')) {
                                return `${loadPath}.js`;
                            } else if (path.endsWith('.side.wasm')) {
                                return `${loadPath}.side.wasm`;
                            } else if (path.endsWith('.wasm')) {
                                return `${loadPath}.wasm`;
                            }
                            return path;
                        },
                    };
            };
            const Engine = (function () {
                const preloader = new Preloader();
                let loadPromise = null;
                let loadPath = '';
                Engine.load = function (basePath, size) {
                    if (loadPromise == null) {
                        loadPath = basePath;
                        loadPromise = preloader.loadPromise(`${loadPath}.wasm`, size, true);
                    }
                };
                const proto = {
                        preloadFile: function (file, path) {
                            return preloader.preload(file, path, this.config.fileSizes[file]);
                        },
                };
            }());
            """, System.Text.Encoding.UTF8);
            File.WriteAllBytes(Path.Combine(outputDirectory, "index.wasm"), [0]);
            File.WriteAllBytes(Path.Combine(outputDirectory, "index.pck"), [0]);
            ReachedPublicationBoundary = true;
            afterExport?.Invoke();
            return Task.FromResult(new HostedProcessResult(0, "", ""));
        }
    }

    // ADR-0061 AD17-20: exercise current authority with disposable metadata and bounded callbacks.
    [Fact]
    public Task S36LocalAuthorityAndLifetimeObservations() => SchedulerTestProcess.RunAsync(output, S36LocalAuthorityAndLifetimeObservationsBody);

    [SchedulerCase]
    private async Task S36LocalAuthorityAndLifetimeObservationsBody()
    {
        const string projectId = "s36-local-work";
        const string otherProjectId = "s36-legacy-work";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s36-local-");
        Directory.CreateDirectory(root);
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database, Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var user = await store.CreateUserAccountAsync("local-work-owner", 2);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(user.Token));
        var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, owner.AccountId, projectId);
        ProjectSnapshot project;
        string firstRun, secondRun;
        RunnerLease? firstLease, secondLease;
        bool firstAcquired, existingLockPreserved, secondAcquired;
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            var created = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Fixture", "Fixture",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            if (!created.Succeeded)
                throw new InvalidOperationException("S36 disposable project could not be created.");
            project = await store.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("S36 disposable project did not reopen.");
            firstRun = await store.CreateRunAsync(projectId, project.WorkspaceId, "s36-lease-control");
            secondRun = await store.CreateRunAsync(projectId, project.WorkspaceId, "s36-lease-control");
            firstAcquired = await store.TryAcquireRunnerLockAsync(projectId, firstRun);
            firstLease = store.CreateRestoreService().GetAuthoritativeLease(owner.AccountId, projectId);
            existingLockPreserved = !await store.TryAcquireRunnerLockAsync(projectId, secondRun);
            await store.ReleaseRunnerLockAsync(projectId, firstRun);
            secondAcquired = await store.TryAcquireRunnerLockAsync(projectId, secondRun);
            secondLease = store.CreateRestoreService().GetAuthoritativeLease(owner.AccountId, projectId);
        }

        async Task ExecuteFixtureAsync(string sql, params (string Name, object Value)[] values)
        {
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
            await db.OpenAsync();
            await using var command = db.CreateCommand();
            command.CommandText = sql;
            foreach (var (name, value) in values)
                command.Parameters.AddWithValue(name, value);
            await command.ExecuteNonQueryAsync();
        }

        var legacyProof = PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N"));
        await ExecuteFixtureAsync("""
            INSERT INTO accounts(id,username,token_hash,created_utc,home_node_id)
            VALUES('s36-legacy-owner','legacy-fixture',$proof,$now,'different-fixture-home');
            INSERT INTO projects(id,account_id,name,game_name,game_type_source,template_rule_id,created_utc,node_id)
            VALUES($project,'s36-legacy-owner','Fixture','Fixture','manual','default',$now,$node);
            """, ("$proof", legacyProof), ("$now", DateTimeOffset.UtcNow.ToString("O")),
            ("$project", otherProjectId), ("$node", options.NodeId!));
        var legacy = await S206TestSupport.FixtureContextAsync(store, legacyProof);

        async Task<object> ObserveAsync(string name, PhaseAMetadataStore candidate, RequestContext who, string target, bool permitAtDispatch = true)
        {
            using var request = S206TestSupport.EnterCurrentContext(who);
            string? leaseDenial = null;
            RunnerLease? lease = null;
            try { lease = candidate.CreateRestoreService().GetAuthoritativeLease(who.AccountId, target); }
            catch (UnauthorizedAccessException denied) { leaseDenial = denied.Message; }
            var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(2), 1, candidate);
            var callbacks = 0;
            string? executionDenial = null;
            try
            {
                await queue.ExecuteAuthorizedAsync("s36-" + name, who.AccountId, target, "s36-local", who,
                    (_, token) => permitAtDispatch
                        ? candidate.ProjectBelongsToAccountAsync(who.AccountId, target, token)
                        : Task.FromResult(false),
                    _ => { callbacks++; return Task.FromResult(true); });
            }
            catch (UnauthorizedAccessException denied) { executionDenial = denied.Message; }
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
            await db.OpenAsync();
            await using var command = db.CreateCommand();
            command.CommandText = "SELECT is_enabled FROM account_node_projections WHERE account_id=$id;";
            command.Parameters.AddWithValue("$id", who.AccountId);
            var projectionEnabled = Convert.ToInt64(await command.ExecuteScalarAsync()) == 1;
            return new
            {
                name, lease, leaseDenial, executionDenial, callbacks, projectionEnabled,
                retainedLock = await store.GetRunnerLockOwnerAsync(projectId),
            };
        }

        var entry = new PhaseAMetadataStore(connection,
            options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } });
        var differentNode = new PhaseAMetadataStore(connection, options with { NodeId = "different-fixture-node" });
        var rows = new List<object>
        {
            await ObserveAsync("verified", store, owner, projectId),
            await ObserveAsync("entry", entry, owner, projectId),
            await ObserveAsync("node", differentNode, owner, projectId),
            await ObserveAsync("home", store, legacy, otherProjectId),
            await ObserveAsync("prior-dispatch-check", store, owner, projectId, permitAtDispatch: false),
        };

        await store.SetUserDisabledAsync(owner.AccountId, true);
        await ExecuteFixtureAsync("UPDATE account_node_projections SET is_enabled=1 WHERE account_id=$id;",
            ("$id", owner.AccountId));
        rows.Add(await ObserveAsync("disabled", store, owner, projectId));
        await store.SetUserDisabledAsync(owner.AccountId, false);
        var replacement = await store.RotateUserTokenAsync(owner.AccountId);
        if (replacement is null)
            throw new InvalidOperationException("S36 ephemeral authority state did not rotate.");
        rows.Add(await ObserveAsync("revoked", store, owner, projectId));
        var currentOwner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(replacement.Token));

        await ExecuteFixtureAsync("UPDATE node_binding SET scheduler_clean_shutdown=1 WHERE singleton_key=1;");
        string cleanMarkerOnlyEligibility;
        using (S206TestSupport.EnterCurrentContext(await store.ResolveStartupMaintenanceContextAsync()))
            cleanMarkerOnlyEligibility = await store.ReadInterruptedRunRecoveryEligibilityAsync(firstRun);

        int unknownCleanupCompositions = 0, verifiedCleanupCompositions = 0;
        bool blockedOnUnknownCleanup = false;
        try
        {
            await Program.CompleteProductionStartupAsync(() => Task.CompletedTask, () => { },
                () => Task.FromException(new InvalidOperationException("S36 test cleanup observation unavailable")),
                () => unknownCleanupCompositions++);
        }
        catch (InvalidOperationException error) when (error.Message == "S36 test cleanup observation unavailable")
        {
            blockedOnUnknownCleanup = true;
        }
        var scheduler = await Program.CompleteProductionStartupAsync(() => Task.CompletedTask, () => { },
            () => Task.CompletedTask, () => verifiedCleanupCompositions++);
        var backgroundAllowed = 0;
        var backgroundDenied = false;
        try
        {
            NodeProjectMetadata restricted = store;
            using (S206TestSupport.EnterCurrentContext(currentOwner))
            {
                await SchedulerOwnedWork.Run(async () =>
                {
                    if ((await restricted.GetProjectSnapshotAsync(projectId))?.ProjectId == project.ProjectId)
                        backgroundAllowed++;
                });
            }
            await SchedulerOwnedWork.Run(async () =>
            {
                try
                {
                    if (await restricted.GetProjectSnapshotAsync(projectId) is not null)
                        backgroundAllowed++;
                }
                catch (UnauthorizedAccessException)
                {
                    // Handling an expected denial is the callback's terminal result.
                    backgroundDenied = true;
                }
            });

            // The unverified working directory has no workspace registration and no executable.
            var unregistered = Path.Combine(root, "unregistered");
            Directory.CreateDirectory(unregistered);
            var runner = await new HostedProcessRunner(authority: store).RunAsync(new HostedProcessCommand(
                Path.Combine(unregistered, "not-an-executable"), [], unregistered,
                new Dictionary<string, string>(), RequireIsolation: true));
            var consumers = new[] { typeof(NodeProjectMetadata), typeof(NodeExecutionOptions),
                typeof(HeavyRunnerQueueService), typeof(HostedProcessRunner), typeof(ProjectPackageService) };
            const BindingFlags publicMembers = BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static;
            var ownerCapability = consumers.Select(type => new
            {
                name = type.Name,
                exposed = type.GetMethods(publicMembers).Any(method =>
                    method.ReturnType == typeof(SchedulerOwnedWork) ||
                    method.GetParameters().Any(parameter => parameter.ParameterType == typeof(SchedulerOwnedWork)) ||
                    method.Name is "RetainSchedulerOwnership" or "BindProductionHost" or "ReleaseSchedulerOwnership"),
            }).ToArray();
            scheduler.CloseAdmission();
            var drained = await scheduler.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(5));
            output.WriteLine("S206_S36_LOCAL_POLICY:" + JsonSerializer.Serialize(new
            {
                rows, firstRun, secondRun, firstAcquired, secondAcquired, existingLockPreserved, firstLease, secondLease,
                backgroundAllowed, backgroundDenied, drained, cleanMarkerOnlyEligibility,
                blockedOnUnknownCleanup, unknownCleanupCompositions, verifiedCleanupCompositions,
                runnerStatus = runner.ExitCode, runnerOutputEmpty = runner.Stdout.Length == 0,
                runnerRejectedAtAuthority = runner.Stderr == "current local project authority is required",
                ownerCapability, ownerIsPublic = typeof(SchedulerOwnedWork).IsPublic,
                productAssemblySha256 = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
                    File.ReadAllBytes(typeof(PhaseAMetadataStore).Assembly.Location))).ToLowerInvariant(),
            }));
        }
        finally
        {
            scheduler.CloseAdmission();
            await store.ReleaseRunnerLockAsync(projectId, secondRun);
        }
    }

    // ADR-0061 AD20: reopen retained ordinary data under the real entry-only service.
    [Fact]
    public async Task S36EntryRestartObservations()
    {
        const string node = "s36-entry-node";
        const string projectId = "s36-retained";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s36-entry-");
        Directory.CreateDirectory(root);
        var database = Path.Combine(root, "metadata.sqlite3");
        var token = Guid.NewGuid().ToString("N");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_NODE_ID"] = node,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(token),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database, Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var owner = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, owner.AccountId, projectId);
        string abandoned, cancellationTest;
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            if (!(await store.CreateProjectAsync(new(projectId, owner.AccountId, "Retained", "Retained",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded)
                throw new InvalidOperationException("S36 retained project setup failed.");
            var project = await store.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("S36 retained project readback failed.");
            abandoned = await store.CreateRunAsync(projectId, project.WorkspaceId, "s36-abandoned");
            await store.AddArtifactAsync(new ArtifactCreationCommand(abandoned, projectId, "diagnostic",
                "diagnostic/completion.txt", "Fixture completion observation"));
            cancellationTest = await store.CreateRunAsync(projectId, project.WorkspaceId, "s36-cancel-control");
        }

        async Task<string[]> SnapshotAsync()
        {
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
            await db.OpenAsync();
            await using var command = db.CreateCommand();
            command.CommandText = """
                SELECT 'run|' || id || '|' || status || '|' || COALESCE(finished_utc,'') AS value FROM runs
                UNION ALL SELECT 'artifact|' || run_id || '|' || relative_path FROM artifacts
                UNION ALL SELECT 'lock|' || project_id || '|' || COALESCE(run_id,'') FROM runner_locks
                ORDER BY value;
                """;
            var snapshot = new List<string>();
            await using var rows = await command.ExecuteReaderAsync();
            while (await rows.ReadAsync()) snapshot.Add(rows.GetString(0));
            return snapshot.ToArray();
        }

        var baseline = await SnapshotAsync();
        var observations = new List<object>();
        for (int attempt = 0; attempt < 2; attempt++)
        {
            await using var host = await S206OwnedHost.StartAsync(root, token, nodeId: node, enabledRoles: "entry");
            if (!host.Started)
                throw new InvalidOperationException("S36 owned entry service did not become healthy.");
            using var client = host.Client();
            using var session = await client.GetAsync("/api/session");
            using var sessionValue = JsonDocument.Parse(await session.Content.ReadAsStringAsync());
            using var anonymous = new HttpClient { BaseAddress = client.BaseAddress, Timeout = TimeSpan.FromSeconds(5) };
            using var noContext = await anonymous.GetAsync("/api/session");
            using var denied = await client.PostAsync($"/api/runs/{abandoned}/cancel", null);
            var snapshot = await SnapshotAsync();
            observations.Add(new
            {
                session = (int)session.StatusCode, deniedWithoutContext = (int)noContext.StatusCode,
                sessionAccount = sessionValue.RootElement.TryGetProperty("accountId", out var account) ? account.GetString() : null,
                ordinaryControlDenied = (int)denied.StatusCode, snapshot,
            });
        }
        var afterRestart = await SnapshotAsync();
        var controls = new RunCancellationService(store);
        bool signalled;
        string cancellation;
        using (S206TestSupport.EnterCurrentContext(owner))
        using (var waiting = controls.CreateLinkedTokenSource(cancellationTest, CancellationToken.None))
        {
            cancellation = (await store.CancelRunAsync(owner.AccountId, cancellationTest)).ToString();
            signalled = controls.Cancel(cancellationTest) && waiting.IsCancellationRequested;
        }
        controls.Unregister(cancellationTest);
        output.WriteLine("S206_S36_ENTRY_RESTART:" + JsonSerializer.Serialize(new
        {
            owner = owner.AccountId, abandoned, cancellationTest, baseline, observations, afterRestart,
            cancellation, signalled, afterControl = await SnapshotAsync(),
        }));
    }

    // ADR-0061 AD20: compare ordinary queue calls at the real node-role guard.
    [Fact]
    public async Task S24DirectQueueAdmissionUsesCurrentRole()
    {
        const string projectId = "s24-queue-role";
        const string kind = "s24-owned-in-memory-control";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned queue fixture is missing.");
        var workspaceRoot = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var fixtureRoot = Path.GetDirectoryName(workspaceRoot)!;
        var database = Path.Combine(fixtureRoot, "metadata.sqlite3");
        Assert.True(File.Exists(database));
        var entryOptions = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_ENABLED_ROLES"] = "entry",
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database,
            Pooling = false,
        }.ToString();
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        var entry = new HeavyRunnerQueueService(null, 1, entryStore);
        var production = new HeavyRunnerQueueService(null, 1, fixture.Store);
        var calls = 0;
        Task<string> Observe(CancellationToken _)
        {
            calls++;
            return Task.FromResult("owned callback");
        }

        Assert.Equal("production_role_disabled", (await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => entry.ExecuteAsync("entry-execute", fixture.AccountId, projectId, kind, Observe))).Message);
        Assert.Equal("production_role_disabled", (await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => entry.ExecuteAuthorizedAsync("entry-authorized", fixture.AccountId, projectId, kind,
                fixture.Context, (_, _) => Task.FromResult(true), Observe))).Message);
        Assert.Equal("production_role_disabled", (await Assert.ThrowsAsync<UnauthorizedAccessException>(
            () => entry.EnterAsync("entry-enter", fixture.AccountId, projectId, kind))).Message);
        Assert.Equal("production_role_disabled", Assert.Throws<UnauthorizedAccessException>(
            () => entry.TryEnter("entry-try", fixture.AccountId, projectId, kind)).Message);
        Assert.Equal(0, calls);

        Assert.Equal("owned callback", await production.ExecuteAsync(
            "control-execute", fixture.AccountId, projectId, kind, Observe));
        Assert.Equal("owned callback", await production.ExecuteAuthorizedAsync(
            "control-authorized", fixture.AccountId, projectId, kind, fixture.Context,
            (_, ct) => fixture.Store.ProjectBelongsToAccountAsync(fixture.AccountId, projectId, ct), Observe));
        await using (var lease = await production.EnterAsync("control-enter", fixture.AccountId, projectId, kind))
            Assert.NotNull(lease);
        await using (var lease = production.TryEnter("control-try", fixture.AccountId, projectId, kind))
            Assert.NotNull(lease);
        Assert.Equal(2, calls);

        output.WriteLine("S206_S24_QUEUE_ROLE:" + JsonSerializer.Serialize(new
        {
            entryDenials = 4,
            entryCallbacks = 0,
            ordinaryControlAdmissions = 4,
            ordinaryControlCallbacks = calls,
        }));
    }

    // ADR-0061 AD20: entry mode cannot admit ordinary creation or seed the workspace.
    [Fact]
    public async Task S24DirectCreationAndMaintenanceUseCurrentRole()
    {
        const string projectId = "s24-workspace-role";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        ProjectSnapshot project;
        using (S206TestSupport.EnterCurrentContext(fixture.Context))
            project = await fixture.Store.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("Owned creation fixture is missing.");
        var workspaceRoot = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var database = Path.Combine(Path.GetDirectoryName(workspaceRoot)!, "metadata.sqlite3");
        Assert.True(File.Exists(database));
        var entryOptions = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_ENABLED_ROLES"] = "entry",
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database,
            Pooling = false,
        }.ToString();
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        var seeder = new RecordingS24Seeder();
        var rules = new ProjectRuleCatalog();
        var entryCreation = new ProjectCreationService(entryStore, entryOptions, rules, seeder);
        var request = new ProjectCreationRequest("Owned project", "Owned ordinary game", "manual", "default",
            null, null, null);
        using (S206TestSupport.EnterCurrentContext(fixture.Context))
        {
            var error = await Assert.ThrowsAsync<UnauthorizedAccessException>(
                () => entryCreation.CreateProjectAsync(fixture.AccountId, request));
            Assert.Equal("production_role_disabled", error.Message);
        }

        var logger = Microsoft.Extensions.Logging.Abstractions.NullLogger<ProjectWorkspaceMaintenanceService>.Instance;
        var entryMaintenance = new ProjectWorkspaceMaintenanceService(entryStore, seeder, logger);
        using (S206TestSupport.EnterCurrentContext(fixture.ControlContext))
        {
            var error = await Assert.ThrowsAsync<UnauthorizedAccessException>(
                () => entryMaintenance.EnsureAllWorkspacesSeededAsync());
            Assert.Equal("production_role_disabled", error.Message);
            Assert.Empty(seeder.Paths);

            var productionMaintenance = new ProjectWorkspaceMaintenanceService(fixture.Store, seeder, logger);
            await productionMaintenance.EnsureAllWorkspacesSeededAsync();
            Assert.Equal(project.RepoPath, Assert.Single(seeder.Paths));
        }
        output.WriteLine("S206_S24_WORKSPACE_ROLE:" + JsonSerializer.Serialize(new
        {
            creationDenied = true,
            entryMaintenanceDenied = true,
            entrySeederCalls = 0,
            authorizedSeederCalls = seeder.Paths.Count,
        }));
    }


    // ADR-0061 AD19/20: compare metadata maintenance and guarded workspace work in separate test databases.
    [Fact]
    public async Task S76GuardedMaintenanceObservations()
    {
        var entry = await ObserveS76MaintenanceAsync(production: false);
        var production = await ObserveS76MaintenanceAsync(production: true);
        output.WriteLine("S206_S76_MAINTENANCE:" + JsonSerializer.Serialize(new { entry, production }));
    }

    private static async Task<object> ObserveS76MaintenanceAsync(bool production)
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s76-maintenance-");
        Directory.CreateDirectory(root);
        var database = Path.Combine(root, "metadata.sqlite3");
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database, Pooling = false,
        }.ToString();
        const string nodeId = "s76-current-local";
        var token = Guid.NewGuid().ToString("N");
        var workspace = Path.Combine(root, "workspaces");
        var setup = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["HOSTED_PROJECT_LIMIT"] = "8",
            ["PHASEA_NODE_ID"] = nodeId,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(token),
        });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, setup);
        var setupStore = new PhaseAMetadataStore(connection, setup);
        var owner = await setupStore.ResolveStartupMaintenanceContextAsync();
        using var context = S206TestSupport.EnterCurrentContext(owner);

        async Task<ProjectSnapshot> CreateAsync(string projectId)
        {
            var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
            var created = await setupStore.CreateProjectAsync(new(projectId, owner.AccountId, projectId, projectId,
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(created.Succeeded);
            return (await setupStore.GetProjectSnapshotAsync(projectId))!;
        }

        var steady = await CreateAsync("s76-steady");
        var orphan = await CreateAsync("s76-orphan");
        var bootstrap = await CreateAsync("s76-bootstrap");
        await setupStore.SetProjectBootstrapStatusAsync(steady.ProjectId, "succeeded", null);
        await setupStore.SetProjectBootstrapStatusAsync(bootstrap.ProjectId, "initial", null);
        var previewRun = await setupStore.CreateRunAsync(steady.ProjectId, steady.WorkspaceId, "project-web-preview");
        Assert.True(await setupStore.TryAcquireRunnerLockAsync(steady.ProjectId, previewRun));
        await setupStore.AddArtifactAsync(new(previewRun, steady.ProjectId, "diagnostic",
            "diagnostic/prior.txt", "A retained artifact provides no completion decision."));
        await setupStore.SetProjectBootstrapStatusAsync(orphan.ProjectId, "running", null);
        var completedRun = await setupStore.CreateRunAsync(bootstrap.ProjectId, bootstrap.WorkspaceId, "chapter2-bootstrap");
        await setupStore.CompleteRunAsync(completedRun, "succeeded", 0, "", "", "{}");

        var options = setup with
        {
            EnabledRoles = production ? setup.EnabledRoles : new HashSet<string>(StringComparer.Ordinal) { "entry" },
            HostedProjectLimit = setup.HostedProjectLimit + 1,
        };
        var store = new PhaseAMetadataStore(connection, options);
        NodeProjectMetadata metadata = store;
        var seeder = new RecordingS24Seeder();
        var runner = new NoS24ProcessRunner();
        var chapterTwo = new Chapter2BootstrapService(metadata, options, runner,
            new Chapter2BootstrapCommandBuilder(options), new ProjectHealthArtifactIndexer(), seeder,
            heavyRunnerQueue: new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, metadata));
        var initialization = new ProjectInitializationService(metadata, chapterTwo, NullLogger<ProjectInitializationService>.Instance);
        var maintenance = new ProjectWorkspaceMaintenanceService(metadata, seeder, NullLogger<ProjectWorkspaceMaintenanceService>.Instance);
        var recovery = new NodeOperationGuard(store);

        async Task<string> ProjectState(string id) => (await store.GetProjectSnapshotAsync(id))?.BootstrapStatus ?? "absent";
        async Task<string> PreviewState() => (await store.GetRunSnapshotAsync(previewRun))?.Status ?? "absent";
        var initialOrphan = await ProjectState(orphan.ProjectId);
        var initialBootstrap = await ProjectState(bootstrap.ProjectId);
        var initialPreview = await PreviewState();
        var originalArtifacts = await store.ListArtifactsForRunAsync(previewRun);
        var startupHealth = 0;
        if (!production)
        {
            await using var host = await S206OwnedHost.StartAsync(root, token, nodeId: nodeId, enabledRoles: "entry");
            Assert.True(host.Started);
            using var client = host.Client();
            using var response = await client.GetAsync("/healthz");
            startupHealth = (int)response.StatusCode;
        }

        var limitBefore = await store.GetProjectLimitAsync(owner.AccountId);
        var admin = await store.EnsureSingleAdminAsync();
        var limitAfter = await store.GetProjectLimitAsync(owner.AccountId);
        var afterStartup = new[] { await ProjectState(orphan.ProjectId), await ProjectState(bootstrap.ProjectId), await PreviewState() };
        var decisions = new Dictionary<string, string>();
        async Task ObserveAsync(string operation, Func<Task> action)
        {
            try
            {
                await action();
                decisions.Add(operation, "admitted");
            }
            catch (UnauthorizedAccessException ex)
            {
                decisions.Add(operation, ex.Message);
            }
        }

        await ObserveAsync("seed", () => maintenance.EnsureAllWorkspacesSeededAsync());
        var directSeedCount = seeder.Paths.Count;
        await ObserveAsync("bootstrap-dispatch", () =>
        {
            initialization.StartChapter2Bootstrap(bootstrap.ProjectId);
            return Task.CompletedTask;
        });
        if (production && decisions["bootstrap-dispatch"] == "admitted")
        {
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(4));
            while (await ProjectState(bootstrap.ProjectId) != "succeeded")
                await Task.Delay(20, deadline.Token);
        }
        var bootstrapAfterDispatch = await ProjectState(bootstrap.ProjectId);
        await ObserveAsync("interrupted-initialization", () => initialization.ReconcileInterruptedInitializationsAsync());
        await ObserveAsync("stale-initialization", () => initialization.ReconcileStaleInitializationsAsync());
        var recovered = 0;
        await ObserveAsync("interrupted-run", async () => recovered =
            await store.ReconcileInterruptedRunsAsync("The owned fixture service restarted."));
        await ObserveAsync("background-recovery", () => recovery.RecoverAsync(initialization, maintenance,
            _ => TimeSpan.Zero, _ => "The owned fixture run expired.", CancellationToken.None));

        return new
        {
            startupHealth, sameAdmin = owner.AccountId == admin,
            limitBefore, limitAfter, configuredLimit = options.HostedProjectLimit,
            before = new[] { initialOrphan, initialBootstrap, initialPreview }, afterStartup,
            decisions, directSeedCount, totalSeedCount = seeder.Paths.Count, bootstrapAfterDispatch, recovered,
            orphanAfter = await ProjectState(orphan.ProjectId), previewAfter = await PreviewState(), processCalls = runner.Calls,
            retainedArtifacts = originalArtifacts.SequenceEqual(await store.ListArtifactsForRunAsync(previewRun)),
            bootstrapOriginalCompletion = (await store.GetRunSnapshotAsync(completedRun))?.Status,
        };
    }

    private sealed class RecordingS24Seeder : IProjectWorkspaceSeeder
    {
        public List<string> Paths { get; } = [];

        public void EnsureSeeded(string projectRepoPath) => Paths.Add(projectRepoPath);
    }

    [Fact]
    public async Task S26OrdinaryOwnerGetsIterationGoalPrerequisiteResult()
    {
        const string projectId = "s26-iteration-goal-owner";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned iteration-goal fixture is missing.");
        Directory.CreateDirectory(project.RepoPath);
        Directory.CreateDirectory(project.RuntimePath);
        Directory.CreateDirectory(project.MetaPath);

        var workspaceRoot = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var database = Path.Combine(Path.GetDirectoryName(workspaceRoot)!, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder { DataSource = database, Pooling = false };
        NodeProjectMetadata metadata = new PhaseAMetadataStore(connection.ToString(), options);
        var runner = new NoS24ProcessRunner();
        var seeder = new RecordingS24Seeder();
        var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, metadata);
        var service = new PrototypeIterationGoalService(metadata, options, runner, seeder, heavyRunnerQueue: queue);

        var result = await service.ExecuteNextAsync(fixture.AccountId, projectId);

        Assert.Equal("legacy_plan_source_unknown", result.Status);
        Assert.Empty(seeder.Paths);
        Assert.Equal(0, runner.Calls);
    }

    [Fact]
    public async Task S26ProjectCreationLeavesOwnershipDenialToMiddleware()
    {
        var fixture = await CreateS3FixtureAsync();
        using var current = S206TestSupport.EnterCurrentContext(fixture.Owner);
        var context = new DefaultHttpContext();
        context.Items["phasea.identity"] = new AccountIdentity(
            fixture.Owner.AccountId, "ordinary-owner", PhaseAAuth.UserRole);
        using var payload = JsonDocument.Parse("""{"gameName":""}""");

        var contract = typeof(Func<JsonElement, HttpContext, ProjectCreationService, ProjectInitializationService,
            ILoggerFactory, CancellationToken, Task<IResult>>);
        var parameterTypes = contract.GetMethod("Invoke")!.GetParameters().Select(item => item.ParameterType);
        var method = Assert.Single(typeof(Program).GetNestedTypes(BindingFlags.NonPublic)
            .SelectMany(type => type.GetMethods(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance))
            .Where(candidate => candidate.ReturnType == typeof(Task<IResult>) &&
                candidate.GetParameters().Select(item => item.ParameterType).SequenceEqual(parameterTypes)));
        var declaring = method.DeclaringType!;
        var instance = Assert.Single(declaring.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static)
            .Where(field => field.FieldType == declaring)).GetValue(null);
        var handler = method.CreateDelegate<Func<JsonElement, HttpContext, ProjectCreationService,
            ProjectInitializationService, ILoggerFactory, CancellationToken, Task<IResult>>>(instance);

        var control = await handler(payload.RootElement, context, fixture.Creation, null!,
            NullLoggerFactory.Instance, CancellationToken.None);
        Assert.Equal(StatusCodes.Status400BadRequest, Assert.IsAssignableFrom<IStatusCodeHttpResult>(control).StatusCode);

        foreach (var wrongHome in new[] { true, false })
        {
            var options = wrongHome ? fixture.Options : fixture.Options with { NodeId = "s26-unbound-creation-node" };
            using var projection = wrongHome ? await fixture.UseProjectionHomeAsync("s26-stale-creation-home") : null;
            var before = await fixture.ReadFactsAsync();
            var store = new PhaseAMetadataStore(fixture.Connection, options);
            var creation = new ProjectCreationService(store, options, fixture.Rules, fixture.Effects,
                creationConcurrencyLimiter: fixture.Limiter, runnerProvisioner: fixture.Effects);
            IResult? result = null;
            var error = await Record.ExceptionAsync(async () =>
                result = await handler(payload.RootElement, context, creation, null!,
                    NullLoggerFactory.Instance, CancellationToken.None));
            Assert.Equal(before, await fixture.ReadFactsAsync());
            Assert.Equal(0, fixture.Effects.Seeds);
            Assert.Equal(0, fixture.Effects.Provisions);
            Assert.True(result is not IStatusCodeHttpResult { StatusCode: StatusCodes.Status500InternalServerError },
                "Project creation returned HTTP 500 instead of propagating the current authority denial.");
            var denial = Assert.IsType<UnauthorizedAccessException>(error);
            Assert.Equal(wrongHome ? "current_node_authority_required" : "node_binding_unavailable", denial.Message);
        }
    }

    // ADR-0061 AD19/20: normal owned project calls must close before any production effect.
    [Fact]
    public async Task S24EntryOnlyWorkflowAndContentObservations()
    {
        const string projectId = "s24-workflow-content";
        const string text = "Read the ordinary owned fixture.";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata production = fixture.Store;
        var project = await production.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned workflow fixture is missing.");
        Directory.CreateDirectory(project.RepoPath);
        Directory.CreateDirectory(project.RuntimePath);
        Directory.CreateDirectory(project.MetaPath);
        var workspaceRoot = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var database = Path.Combine(Path.GetDirectoryName(workspaceRoot)!, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_ENABLED_ROLES"] = "entry",
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database,
            Pooling = false,
        }.ToString();
        var store = new PhaseAMetadataStore(connection, options);
        NodeProjectMetadata entry = store;
        var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, entry);
        var seeder = new RecordingS24Seeder();
        var runner = new NoS24ProcessRunner();
        var model = new NeverDispatchCodex();
        var http = new NoS24HttpCalls();
        using var client = new HttpClient(http);
        var catalog = new PhaseA.Platform.Skills.SkillActionCatalog();
        var modelRoutes = new LlmRouteEngine(model);
        var bindings = (NodeLlmBindingReader)new LlmBindingService(store, options);
        var stopLoss = new LlmStopLossService(entry, options);
        var reader = new ProjectRouteStateArtifactService(entry);
        Assert.NotNull(new ProjectRouteStateArtifactService(production).Read(project));

        var workflow = new PrototypeWorkflowService(entry, options, runner, new PrototypeRecordWriter(options),
            new PrototypeWorkflowCommandBuilder(options), new PrototypeArtifactIndexer(), bindings, stopLoss, seeder,
            new PhaseA.Platform.Prototypes.GameTypeTemplateCatalog(options),
            heavyRunnerQueue: queue, prototypeCreationQueue: queue);
        var quickFix = new PrototypeQuickFixService(entry, options, runner, seeder, catalog, heavyRunnerQueue: queue);
        var optimize = new PrototypeUiOptimizationService(entry, options, runner, seeder, heavyRunnerQueue: queue);
        var iterate = new PrototypeIterationGoalService(entry, options, runner, seeder, heavyRunnerQueue: queue);
        var feedback = new PrototypeFeedbackIterationService(entry, options, runner, seeder, catalog, heavyRunnerQueue: queue);
        var gdd = new GameDesignDocumentService(entry, options, runner, seeder, heavyRunnerQueue: queue);
        var questions = new GameDesignQuestionFormService(entry, options, modelRoutes);
        var action = new PhaseA.Platform.Skills.SkillActionService(entry, options, catalog, runner, seeder,
            llmRouteEngine: modelRoutes, heavyRunnerQueue: queue, assetRunnerQueue: queue);
        var chat = new ChatService(entry, options, bindings, stopLoss, new NewApiChatClient(client),
            model, seeder, catalog, modelRoutes);

        var account = fixture.AccountId;
        var request = new PrototypeWorkflowRequest(
            Slug: "fixture", GameName: "Fixture", GameType: null, GameTypeSource: null,
            Hypothesis: null, CorePlayerFantasy: null, MinimumPlayableLoop: null,
            SuccessCriteria: null, GameFeature: null, CoreGameplayLoop: null, WinFailConditions: null);
        var ownedFeedback = new PrototypeFeedbackRequest("Preserve the ordinary owned fixture.");
        var before = System.Security.Cryptography.SHA256.HashData(await File.ReadAllBytesAsync(database));
        var operations = new (string Name, Func<Task> Invoke)[]
        {
            ("workflow-run", () => workflow.RunAsync(account, projectId, request)),
            ("workflow-queue", () => workflow.QueueAsync(account, projectId, request)),
            ("workflow-gdd", () => workflow.QueueFromGddAsync(account, projectId, new())),
            ("workflow-repair", () => workflow.RepairAsync(account, projectId, new())),
            ("workflow-validate", () => workflow.ValidateAsync(account, projectId)),
            ("workflow-validate-skeleton", () => workflow.ValidateSkeletonAsync(account, projectId)),
            ("workflow-progress", () => workflow.GetProgressAsync(account, projectId)),
            ("quick-fix", () => quickFix.SubmitAsync(account, projectId, ownedFeedback)),
            ("ui-optimization", () => optimize.RunAsync(account, projectId)),
            ("iteration-goal", () => iterate.ExecuteNextAsync(account, projectId)),
            ("feedback-iteration", () => feedback.SubmitAsync(account, projectId, ownedFeedback)),
            ("gdd-create", () => gdd.CreateAsync(account, projectId, new(text))),
            ("gdd-read", () => gdd.ReadAsync(account, projectId)),
            ("gdd-outline-read", () => gdd.ReadOutlineAsync(account, projectId)),
            ("gdd-outline-export", () => gdd.ExportOutlineMarkdownAsync(account, projectId)),
            ("question-form", () => questions.CreateAsync(account, projectId, new())),
            ("skill-action", () => action.RunAsync(account, projectId, "game-design-master", new(text))),
            ("chat", () => chat.SendAsync(account, projectId, new(text))),
            ("route-artifacts", () => Task.FromResult(reader.Read(project))),
        };
        var compatibility = new (string Name, Func<object> Construct)[]
        {
            ("quick-fix", () => new PrototypeQuickFixService(entry, options, runner)),
            ("ui-optimization", () => new PrototypeUiOptimizationService(entry, options, runner)),
            ("iteration-goal", () => new PrototypeIterationGoalService(entry, options, runner)),
            ("feedback-iteration", () => new PrototypeFeedbackIterationService(entry, options, runner)),
            ("prototype-command", () => new PrototypeCommandService(entry, options, runner,
                new PrototypeCommandBuilder(options), new PrototypeTddArtifactIndexer())),
            ("chapter2-bootstrap", () => new Chapter2BootstrapService(entry, options, runner,
                new Chapter2BootstrapCommandBuilder(options), new ProjectHealthArtifactIndexer())),
            ("artifact-readback", () => new ArtifactReadbackService(entry, options)),
            ("project-package", () => new ProjectPackageService(entry, options)),
            ("web-preview", () => new ProjectWebPreviewService(entry, (NodePreviewRuntime)options)),
        };
        var rejectedConstructors = new Dictionary<string, string>();
        foreach (var (name, construct) in compatibility)
        {
            var denial = Assert.Throws<UnauthorizedAccessException>(() => { _ = construct(); });
            Assert.Equal("explicit_production_consumers_required", denial.Message);
            rejectedConstructors.Add(name, denial.Message);
        }
        var decisions = new Dictionary<string, string>();
        foreach (var (name, invoke) in operations)
        {
            var denial = await Assert.ThrowsAsync<UnauthorizedAccessException>(async () => await invoke());
            Assert.Equal("production_role_disabled", denial.Message);
            decisions.Add(name, denial.Message);
        }

        Assert.Equal(before, System.Security.Cryptography.SHA256.HashData(await File.ReadAllBytesAsync(database)));
        Assert.Empty(seeder.Paths);
        Assert.Equal(0, runner.Calls);
        Assert.Equal(0, model.Calls);
        Assert.Equal(0, http.Calls);
        output.WriteLine("S206_S24_WORKFLOW_AND_CONTENT_ROLES:" + JsonSerializer.Serialize(new
        {
            decisions,
            rejectedConstructors,
            ownedRouteReadControl = true,
            fixtureDatabaseUnchanged = true,
            seederCalls = seeder.Paths.Count,
            runnerCalls = runner.Calls,
            modelCalls = model.Calls,
            networkCalls = http.Calls,
        }));
    }

    private sealed class NoS24ProcessRunner : IHostedProcessRunner
    {
        public int Calls { get; private set; }

        public Task<HostedProcessResult> RunAsync(HostedProcessCommand command, CancellationToken token)
        {
            Calls++;
            throw new InvalidOperationException("The entry-only observation must stop before process launch.");
        }
    }

    private sealed class NoS24HttpCalls : HttpMessageHandler
    {
        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            throw new InvalidOperationException("The entry-only observation must stop before network dispatch.");
        }
    }

    // ADR-0061 AD19/20: an ordinary owned project cannot reach production routes through an entry host.
    [Fact]
    public async Task S24EntryOnlyBrowserAndHttpObservations()
    {
        const string nodeId = "s24-entry-http";
        const string projectId = "s24-entry-http-project";
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s24-entry-http-")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var workspaceRoot = Path.Combine(root, "workspaces");
        var adminToken = Guid.NewGuid().ToString("N");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["PHASEA_NODE_ID"] = nodeId,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(adminToken),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database,
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var metadata = new PhaseAMetadataStore(connection, options);
        var account = await metadata.CreateUserAccountAsync("s24-owned-http", 1);
        var owner = await S206TestSupport.FixtureContextAsync(metadata, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        var layout = WorkspaceLayoutBuilder.Build(workspaceRoot, owner.AccountId, projectId);
        Assert.True((await metadata.CreateProjectAsync(new(projectId, owner.AccountId, "Owned", "Owned",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
        var project = await metadata.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Scoped HTTP fixture was not created.");
        var runId = await metadata.CreateRunAsync(projectId, project.WorkspaceId, "s24-entry-http-retained");
        var runBefore = JsonSerializer.Serialize(await metadata.GetRunSnapshotAsync(runId));
        async Task<int> ReadCountAsync(string query)
        {
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
            await db.OpenAsync();
            await using var command = db.CreateCommand();
            command.CommandText = query;
            return Convert.ToInt32(await command.ExecuteScalarAsync());
        }
        var projectsBefore = await ReadCountAsync("SELECT count(*) FROM projects");
        var runsBefore = await ReadCountAsync("SELECT count(*) FROM runs");

        await using var host = await S206OwnedHost.StartAsync(root, adminToken, nodeId: nodeId, enabledRoles: "entry");
        Assert.True(host.Started);
        using var owned = host.Client(account.Token);
        using var admin = host.Client();
        using var session = await owned.GetAsync("/api/session");
        using var adminRead = await admin.GetAsync("/api/admin/users");
        Assert.Equal(HttpStatusCode.OK, session.StatusCode);
        Assert.Equal(HttpStatusCode.OK, adminRead.StatusCode);
        Assert.True(session.Headers.CacheControl?.NoStore == true);
        Assert.True(adminRead.Headers.CacheControl?.NoStore == true);
        using var sessionBody = JsonDocument.Parse(await session.Content.ReadAsStringAsync());
        Assert.True(sessionBody.RootElement.GetProperty("authenticated").GetBoolean());
        Assert.Equal(owner.AccountId, sessionBody.RootElement.GetProperty("accountId").GetString());
        using var adminDenied = await owned.GetAsync("/api/admin/users");
        Assert.Equal(HttpStatusCode.Forbidden, adminDenied.StatusCode);
        using var adminDeniedBody = JsonDocument.Parse(await adminDenied.Content.ReadAsStringAsync());
        Assert.Equal("admin_required", adminDeniedBody.RootElement.GetProperty("error").GetString());

        var projectApi = $"/api/projects/{projectId}";
        var requests = new (string Name, HttpMethod Method, string Path, string Error)[]
        {
            ("browser-root", HttpMethod.Get, "/", "forbidden"),
            ("browser-ui", HttpMethod.Get, "/ui", "forbidden"),
            ("browser-ui-v2", HttpMethod.Get, "/ui-v2", "forbidden"),
            ("browser-project", HttpMethod.Get, $"/projects/{projectId}", "forbidden"),
            ("projects-list", HttpMethod.Get, "/api/projects", "role_disabled"),
            ("project-create", HttpMethod.Post, "/api/projects", "role_disabled"),
            ("project-read", HttpMethod.Get, projectApi, "role_disabled"),
            ("chat-send", HttpMethod.Post, $"{projectApi}/chat", "role_disabled"),
            ("chat-history", HttpMethod.Get, $"{projectApi}/chat-history", "role_disabled"),
            ("workflow-read", HttpMethod.Get, $"{projectApi}/workflow-route", "role_disabled"),
            ("workflow-intent", HttpMethod.Post, $"{projectApi}/workflow-route/intent", "role_disabled"),
            ("skill-action", HttpMethod.Post, $"{projectApi}/skill-actions/game-design-master", "role_disabled"),
            ("snapshot", HttpMethod.Post, $"{projectApi}/snapshots", "role_disabled"),
            ("snapshot-restore", HttpMethod.Post, $"{projectApi}/restores", "role_disabled"),
            ("package-list", HttpMethod.Get, $"{projectApi}/packages", "role_disabled"),
            ("package-create", HttpMethod.Post, $"{projectApi}/packages", "role_disabled"),
            ("package-restore", HttpMethod.Post, $"{projectApi}/packages/fixture.zip/restore", "role_disabled"),
            ("package-preview", HttpMethod.Post, $"{projectApi}/packages/fixture.zip/web-preview", "role_disabled"),
            ("package-download-ticket", HttpMethod.Post, $"{projectApi}/packages/fixture.zip/download-ticket", "role_disabled"),
            ("asset-preview-ticket", HttpMethod.Post, $"{projectApi}/asset-preview-ticket", "role_disabled"),
            ("run-read", HttpMethod.Get, $"/api/runs/{runId}", "role_disabled"),
            ("run-cancel-ordinary", HttpMethod.Post, $"/api/runs/{runId}/cancel", "role_disabled"),
        };
        var observed = new Dictionary<string, string>();
        foreach (var request in requests)
        {
            using var message = new HttpRequestMessage(request.Method, request.Path);
            if (request.Method == HttpMethod.Post)
                message.Content = new StringContent("{}", System.Text.Encoding.UTF8, "application/json");
            using var response = await owned.SendAsync(message);
            Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
            Assert.Equal(request.Path, response.RequestMessage?.RequestUri?.AbsolutePath);
            Assert.True(response.Headers.CacheControl?.NoStore == true);
            using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
            var error = body.RootElement.GetProperty("error").GetString();
            Assert.Equal(request.Error, error);
            observed.Add(request.Name, error!);
        }

        Assert.Equal(projectsBefore, await ReadCountAsync("SELECT count(*) FROM projects"));
        Assert.Equal(runsBefore, await ReadCountAsync("SELECT count(*) FROM runs"));
        Assert.Equal(runBefore, JsonSerializer.Serialize(await metadata.GetRunSnapshotAsync(runId)));
        output.WriteLine("S206_S24_ENTRY_HTTP_ROLES:" + JsonSerializer.Serialize(new
        {
            observed,
            session = (int)session.StatusCode,
            allowedAdmin = (int)adminRead.StatusCode,
            ordinaryAdminDenied = (int)adminDenied.StatusCode,
            retainedRunUnchanged = true,
            projectsUnchanged = true,
            runsUnchanged = true,
        }));
    }

    // ADR-0061 AD20: inspect actual entry composition without constructing absent producers.
    [Fact]
    public async Task S24EntryOnlyCompositionObservations()
    {
        const string nodeId = "s24-entry-composition";
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s24-entry-di-")).FullName;
        Directory.CreateDirectory(Path.Combine(root, "wwwroot"));
        var database = Path.Combine(root, "metadata.sqlite3");
        var workspaces = Path.Combine(root, "workspaces");
        Directory.CreateDirectory(workspaces);
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        var port = ((IPEndPoint)listener.LocalEndpoint).Port;
        listener.Stop();
        var url = $"http://127.0.0.1:{port}";
        var settings = new Dictionary<string, string?>
        {
            ["APP_BIND_URL"] = url,
            ["ASPNETCORE_URLS"] = url,
            ["PUBLIC_BASE_URL"] = "https://localhost",
            ["PHASEA_METADATA_DB_PATH"] = database,
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_REPOSITORY_ROOT"] = root,
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N")),
            ["PHASEA_SERVICE_STATE"] = "test",
            ["PHASEA_NODE_ID"] = nodeId,
            ["PHASEA_NODE_SCOPE"] = "single_node_test",
            ["PHASEA_NODE_TOPOLOGY"] = "single_service",
            ["PHASEA_ENABLED_ROLES"] = "entry",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
            ["PHASEA_LOGIN_ENDPOINT"] = "https://login.example.invalid",
            ["PHASEA_WORKBENCH_ENDPOINT"] = "https://workbench.example.invalid",
            ["PHASEA_ACTIVE_CONTENT_ORIGIN"] = "https://content.example.invalid",
        };
        var setup = new Dictionary<string, string?>(settings)
        {
            ["PHASEA_ENABLED_ROLES"] = "entry,production",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "true",
        };
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database,
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, PhaseAPlatformOptionsLoader.FromDictionary(setup));
        var original = settings.Keys.ToDictionary(key => key, Environment.GetEnvironmentVariable);
        var captured = new TaskCompletionSource<IHost>(TaskCreationOptions.RunContinuationsAsynchronously);
        var subscriptions = new List<IDisposable>();
        using var subscriber = DiagnosticListener.AllListeners.Subscribe(new Observer<DiagnosticListener>(diagnostic =>
        {
            if (diagnostic.Name != "Microsoft.Extensions.Hosting")
                return;
            var subscription = diagnostic.Subscribe(new Observer<KeyValuePair<string, object?>>(item =>
            {
                if (item.Key == "HostBuilt" && item.Value is IHost host &&
                    host.Services.GetService<PhaseAPlatformOptions>() is { } active &&
                    active.MetadataDatabasePath == database && active.AppBindUrl == url)
                    captured.TrySetResult(host);
            }));
            lock (subscriptions)
                subscriptions.Add(subscription);
        }));
        IHost? boundHost = null;
        Task? program = null;
        try
        {
            foreach (var (key, value) in settings)
                Environment.SetEnvironmentVariable(key, value);
            var entry = typeof(Program).Assembly.EntryPoint
                ?? throw new InvalidOperationException("The actual Program entry is absent.");
            program = Task.Run(async () =>
            {
                if (entry.Invoke(null, [new string[] { "--contentRoot", root }]) is Task work)
                    await work;
            });
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(18));
            var first = await Task.WhenAny(captured.Task, program).WaitAsync(deadline.Token);
            if (first == program)
                await program;
            boundHost = await captured.Task.WaitAsync(deadline.Token);
            var lifetime = boundHost.Services.GetRequiredService<IHostApplicationLifetime>();
            var starting = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            using var started = lifetime.ApplicationStarted.Register(() => starting.TrySetResult());
            await starting.Task.WaitAsync(deadline.Token);
            using var owned = new HttpClient { BaseAddress = new Uri(url), Timeout = TimeSpan.FromSeconds(4) };
            using var health = await owned.GetAsync("/healthz", deadline.Token);
            Assert.Equal(HttpStatusCode.OK, health.StatusCode);

            var activeOptions = boundHost.Services.GetRequiredService<PhaseAPlatformOptions>();
            Assert.Equal(new[] { "entry" }, activeOptions.EnabledRoles.Order().ToArray());
            var services = boundHost.Services.GetRequiredService<IServiceProviderIsService>();
            var keyed = boundHost.Services.GetRequiredService<IServiceProviderIsKeyedService>();
            var production = new[]
            {
                typeof(ProjectCreationService), typeof(IProjectWorkspaceSeeder), typeof(ProjectInitializationService),
                typeof(ProjectWorkspaceMaintenanceService), typeof(ProjectPackageRestoreService),
                typeof(ProjectWebPreviewService), typeof(PrototypeWorkflowService), typeof(Chapter2BootstrapService),
                typeof(GameDesignQuestionFormService), typeof(ChatService), typeof(PhaseA.Platform.Skills.SkillActionService),
                typeof(ProjectCreationRunnerQueue), typeof(HeavyRunnerQueueService),
                typeof(IHostedProcessRunner), typeof(IProjectRunnerProvisioner),
            };
            var registered = production.Where(type => services.IsService(type)).Select(type => type.Name).ToArray();
            var keyedQueues = new[] { "prototype-creation", "asset-generation", "web-preview" };
            var registeredKeyed = keyedQueues.Where(name => keyed.IsKeyedService(typeof(HeavyRunnerQueueService), name)).ToArray();
            Assert.Empty(registered);
            Assert.Empty(registeredKeyed);
            Assert.DoesNotContain(boundHost.Services.GetServices<IHostedService>(), service =>
                service is ProjectInitializationRecoveryService);
            output.WriteLine("S206_S24_ENTRY_COMPOSITION:" + JsonSerializer.Serialize(new
            {
                entryRole = true,
                health = (int)health.StatusCode,
                checkedProductionTypes = production.Select(type => type.Name).Order().ToArray(),
                keyedQueues,
                registered,
                registeredKeyed,
                productionRecoveryRegistered = false,
            }));
        }
        finally
        {
            if (boundHost is null && captured.Task.IsCompletedSuccessfully)
                boundHost = await captured.Task;
            try
            {
                if (boundHost is not null && program is not null)
                {
                    boundHost.Services.GetRequiredService<IHostApplicationLifetime>().StopApplication();
                    await program.WaitAsync(TimeSpan.FromSeconds(15));
                }
            }
            finally
            {
                lock (subscriptions)
                    foreach (var subscription in subscriptions)
                        subscription.Dispose();
                foreach (var (key, value) in original)
                    Environment.SetEnvironmentVariable(key, value);
            }
        }
    }

    // ADR-0061 AD20: exercise the real queue overloads against the same owned project
    // in a disposable store, including the ordinary closed-role and node-binding decisions.
    [Fact]
    public async Task S11QueueOwnerAdmissionMatrix()
    {
        const string projectId = "s11-owned-queue-matrix";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var owner = S206TestSupport.EnterCurrentContext(fixture.Context);
        var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("S11 expected one owned fixture project.");
        var workspace = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var database = Path.Combine(Path.GetDirectoryName(workspace)!, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database, Pooling = false,
        }.ToString();
        var entry = new PhaseAMetadataStore(connection, options with
        {
            EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" },
        });
        var differentNode = new PhaseAMetadataStore(connection, options with { NodeId = "s11-other-local-fixture-node" });
        var modes = new (string Mode, NodeProjectMetadata Authority)[]
        {
            ("current", fixture.Store), ("entry-only", entry), ("other-node", differentNode),
        };
        var databaseBefore = await File.ReadAllBytesAsync(database);
        var observed = new List<object>();
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        var token = deadline.Token;
        var account = fixture.AccountId;

        foreach (var (mode, authority) in modes)
        {
            HeavyRunnerQueueService CreateQueue() => new(TimeSpan.FromSeconds(1), 1, authority);
            using var provider = new ServiceCollection()
                .AddSingleton(new ProjectCreationRunnerQueue(CreateQueue()))
                .AddSingleton(CreateQueue())
                .AddKeyedSingleton("prototype-creation", CreateQueue())
                .AddKeyedSingleton("asset-generation", CreateQueue())
                .AddKeyedSingleton("web-preview", CreateQueue())
                .BuildServiceProvider();
            var queues = new Dictionary<string, HeavyRunnerQueueService>
            {
                ["project-creation"] = provider.GetRequiredService<ProjectCreationRunnerQueue>().Queue,
                ["unkeyed"] = provider.GetRequiredService<HeavyRunnerQueueService>(),
                ["prototype-creation"] = provider.GetRequiredKeyedService<HeavyRunnerQueueService>("prototype-creation"),
                ["asset-generation"] = provider.GetRequiredKeyedService<HeavyRunnerQueueService>("asset-generation"),
                ["web-preview"] = provider.GetRequiredKeyedService<HeavyRunnerQueueService>("web-preview"),
            };

            foreach (var (family, queue) in queues)
            {
                var calls = 0;
                var dispatchChecks = 0;
                var alternateDuringCallback = 0;
                Task<int> Callback(CancellationToken _)
                {
                    alternateDuringCallback += queues.Where(row => row.Key != family).Sum(row => QueueDepth(row.Value));
                    return Task.FromResult(++calls);
                }

                await Record("execute", () => queue.ExecuteAsync("execute", account, projectId, family, Callback, token));
                await Record("execute-start-context", () => queue.ExecuteAsync("execute-context", account, projectId, family,
                    (_, cancellation) => Callback(cancellation), token));
                await Record("execute-authorized", () => queue.ExecuteAuthorizedAsync("execute-authorized",
                    account, projectId, family, fixture.Context, (_, cancellation) =>
                    {
                        dispatchChecks++;
                        return fixture.Store.ProjectBelongsToAccountAsync(account, projectId, cancellation);
                    }, Callback, token));
                await Record("enter", async () =>
                {
                    await using var lease = await queue.EnterAsync("enter", account, projectId, family, token);
                    return lease is not null ? 1 : 0;
                });
                await Record("try-enter", async () =>
                {
                    await using var lease = queue.TryEnter("try-enter", account, projectId, family);
                    return lease is not null ? 1 : 0;
                });

                async Task Record(string overload, Func<Task<int>> action)
                {
                    var before = calls;
                    var beforeChecks = dispatchChecks;
                    var beforeAlternate = alternateDuringCallback;
                    string? denial = null;
                    int? result = null;
                    try { result = await action(); }
                    catch (UnauthorizedAccessException error) { denial = error.Message; }
                    observed.Add(new
                    {
                        mode, family, overload, result, denial,
                        callbacks = calls - before, dispatchChecks = dispatchChecks - beforeChecks,
                        alternateDuringCallback = alternateDuringCallback - beforeAlternate,
                        alternateQueued = queues.Where(row => row.Key != family).Sum(row => QueueDepth(row.Value)),
                        selectedDepth = QueueDepth(queue),
                    });
                }
            }
        }
        output.WriteLine("S206_S11_QUEUE_OWNER_MATRIX:" + JsonSerializer.Serialize(new
        {
            observed, databaseUnchanged = databaseBefore.SequenceEqual(await File.ReadAllBytesAsync(database)),
        }));

        // The test owns these queues. Inspect only the two counters, even when
        // the ordinary readback is correctly unavailable for a mismatched node.
        static int QueueDepth(HeavyRunnerQueueService queue)
        {
            const BindingFlags privateInstance = BindingFlags.Instance | BindingFlags.NonPublic;
            var type = typeof(HeavyRunnerQueueService);
            var waiting = (System.Collections.ICollection)type.GetField("_waiting", privateInstance)!.GetValue(queue)!;
            var running = (System.Collections.ICollection)type.GetField("_running", privateInstance)!.GetValue(queue)!;
            return waiting.Count + running.Count;
        }
    }

    // ADR-0061 AD20/21: an already prepared, owned generation may only activate
    // while the original node and its production role are still current.
    [Fact]
    public async Task S11RestoreActivationOwnerGate()
    {
        const string projectId = "s11-owned-activation";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var owner = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata current = fixture.Store;
        var project = await current.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("S11 requires the disposable owned restore fixture.");
        var workspace = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var database = Path.Combine(Path.GetDirectoryName(workspace)!, "metadata.sqlite3");
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database, Pooling = false,
        }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        using var lifetime = new LeaseFixtureLifetime();
        options.BindNodeLifetime(lifetime);
        NodeProjectMetadata stopping = new PhaseAMetadataStore(connection, options);
        NodeProjectMetadata otherNode = new PhaseAMetadataStore(connection, options with
        {
            NodeId = "s11-other-activation-node",
        });

        var generation = Path.Combine(WorkspaceGenerationPaths.StorageRoot(project), ".restore-generations", "owned-s11");
        foreach (var path in new[] { "repo", "runtime", "meta" })
            Directory.CreateDirectory(Path.Combine(generation, path));
        var marker = Path.Combine(generation, "repo", "ordinary.txt");
        const string content = "Ordinary owned content ready for activation.";
        await File.WriteAllTextAsync(marker, content);

        var runId = await current.CreateRunAsync(projectId, project.WorkspaceId, "project-package-restore");
        Assert.True(await current.TryAcquireRunnerLockAsync(projectId, runId));
        Assert.True(await current.TryMarkRunStartedAsync(runId, 0));
        var priorRun = await current.GetRunSnapshotAsync(runId);
        var priorActivation = await current.GetLastWorkspaceActivationUtcAsync(project.AccountId, projectId);
        var denied = new List<object>();
        try
        {
            await ObserveDeniedAsync("other-node", otherNode);
            lifetime.StopApplication();
            await ObserveDeniedAsync("production-stopping", stopping);

            // Only the original active, matching service can commit this local generation.
            await ActivateAsync(current);
            var committed = await current.GetProjectSnapshotAsync(projectId);
            var complete = await current.GetRunSnapshotAsync(runId);
            output.WriteLine("S206_S11_RESTORE_ACTIVATION_GATE:" + JsonSerializer.Serialize(new
            {
                denied,
                currentActivated = committed?.RepoPath == Path.Combine(generation, "repo"),
                ownedWorkspaceRetained = committed?.WorkspaceId == project.WorkspaceId
                    && committed?.AccountId == project.AccountId,
                activeReceiptObserved = await current.GetLastWorkspaceActivationUtcAsync(project.AccountId, projectId) is not null,
                committedStatus = complete?.Status,
                released = await current.GetRunnerLockOwnerAsync(projectId) is null,
                contentUnchanged = await File.ReadAllTextAsync(marker) == content,
            }));
        }
        finally
        {
            await current.ReleaseRunnerLockAsync(projectId, runId);
        }

        Task ActivateAsync(NodeProjectMetadata store) => store.ActivateWorkspaceGenerationAsync(
            project, runId, "s11-owned-snapshot", "s11-owned-attempt", generation, fixture.Context.CredentialId);

        async Task ObserveDeniedAsync(string mode, NodeProjectMetadata store)
        {
            string? refusal = null;
            try { await ActivateAsync(store); }
            catch (UnauthorizedAccessException error) { refusal = error.Message; }
            denied.Add(new
            {
                mode, refusal,
                workspaceUnchanged = await current.GetProjectSnapshotAsync(projectId) == project,
                runUnchanged = await current.GetRunSnapshotAsync(runId) == priorRun,
                activationUnchanged = await current.GetLastWorkspaceActivationUtcAsync(project.AccountId, projectId) == priorActivation,
                leaseRetained = await current.GetRunnerLockOwnerAsync(projectId) == runId,
                contentUnchanged = await File.ReadAllTextAsync(marker) == content,
            });
        }
    }

    // ADR-0061 AD20/21: staging may finish while an ordinary restore is admitted,
    // but the current role must still permit publication of the owned content.
    [Fact]
    public async Task S11DetachedRestorePublicationBoundary()
    {
        const string projectId = "s11-detached-restore";
        const string content = "Ordinary content in a private restore fixture.";
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s11-restore-publication-")).FullName;
        var workspace = Path.Combine(root, "workspaces");
        var database = Path.Combine(root, "metadata.sqlite3");
        var keySetting = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
        var cases = new List<object>();
        try
        {
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", Path.Combine(root, "snapshot-keys"));
            foreach (var closing in new[] { false, true })
            {
                var mode = closing ? "production-stopping" : "current";
                var options = S206TestSupport.OwnedNodeOptions(new()
                {
                    ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(workspace, mode),
                    ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, mode + "-" + Path.GetFileName(database)),
                });
                var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
                {
                    DataSource = options.MetadataDatabasePath, Pooling = false,
                }.ToString();
                await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
                var store = new PhaseAMetadataStore(connection, options);
                var account = await store.CreateUserAccountAsync("s11-owned-restore", 1);
                var request = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
                using var current = S206TestSupport.EnterCurrentContext(request);
                using var lifetime = new LeaseFixtureLifetime();
                options.BindNodeLifetime(lifetime);
                var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, request.AccountId, projectId);
                Assert.True((await store.CreateProjectAsync(new(projectId, request.AccountId, "Owned restore", "Fixture",
                    "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
                var project = await store.GetProjectSnapshotAsync(projectId)
                    ?? throw new InvalidOperationException("S11 ordinary restore project could not reopen.");
                var destination = WorkspaceGenerationPaths.StorageRoot(project);
                Assert.StartsWith(Path.GetFullPath(root) + Path.DirectorySeparatorChar, Path.GetFullPath(destination));
                var identity = (System.Security.Principal.NTAccount)new System.Security.Principal.SecurityIdentifier(
                    System.Security.Principal.WellKnownSidType.LocalServiceSid, null)
                    .Translate(typeof(System.Security.Principal.NTAccount));
                using var registration = RunnerIsolationPolicy.PrepareWorkspace(new(
                    request.AccountId, projectId, identity.Value, destination, true, true, true));
                Assert.True(RunnerIsolationPolicy.TryGetWorkspaceDescriptor(destination, out var registered)
                    && RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(registered));
                Directory.CreateDirectory(project.RepoPath);
                var marker = Path.Combine(project.RepoPath, "ordinary.txt");
                await File.WriteAllTextAsync(marker, content);
                var storage = store.CreateWorkspaceStorageService();
                var snapshot = storage.CreateProjectWorkspaceSnapshot(request, project.WorkspaceRootPath,
                    "owned-restore-s11", project.WorkspaceId, projectId, "ordinary-restore", new HashSet<string>());
                var run = await store.CreateRunAsync(projectId, project.WorkspaceId, "project-package-restore");
                Assert.True(await store.TryAcquireRunnerLockAsync(projectId, run));
                try
                {
                    var restore = store.CreateRestoreService();
                    var lease = restore.GetAuthoritativeLease(request.AccountId, projectId)
                        ?? throw new InvalidOperationException("S11 owned restore lease was not observed.");
                    var checks = 0;
                    var reachedAfterStaging = false;
                    bool Reauthorize()
                    {
                        var sameOwner = store.ResolveAccountByTokenHashAsync(request.CredentialId)
                            .GetAwaiter().GetResult()?.AccountId == request.AccountId;
                        if (++checks == 2)
                        {
                            reachedAfterStaging = Directory.EnumerateFiles(
                                Path.Combine(destination, ".restore-staging"), "ordinary.txt", SearchOption.AllDirectories)
                                .Any(path => File.ReadAllText(path) == content);
                            if (closing)
                                lifetime.StopApplication();
                        }
                        return sameOwner;
                    }

                    var before = await store.GetProjectSnapshotAsync(projectId);
                    var attempt = restore.RestoreProjectVersion(request, snapshot.Manifest, project.WorkspaceRootPath,
                        destination, lease, "s11-normal-restore", Reauthorize);
                    var published = Path.Combine(destination, ".restore-current");
                    cases.Add(new
                    {
                        mode, checks, reachedAfterStaging, stopping = options.NodeProductionStopping,
                        decision = attempt.Status.ToString(), failure = attempt.FailureCategory,
                        published = Directory.Exists(published),
                        originalUnchanged = await File.ReadAllTextAsync(marker) == content,
                        activeProjectUnchanged = await store.GetProjectSnapshotAsync(projectId) == before,
                        ownedLeaseRetained = await store.GetRunnerLockOwnerAsync(projectId) == run,
                    });
                }
                finally
                {
                    await store.ReleaseRunnerLockAsync(projectId, run);
                }
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", keySetting);
        }
        output.WriteLine("S206_S11_RESTORE_PUBLICATION_GATE:" + JsonSerializer.Serialize(cases));
    }

    // ADR-0061 AD19/20: use the normal owned lease and shutdown signal with no Windows registration.
    [Fact]
    public async Task S24OrdinaryDurableAndRunnerAdmissionObservations()
    {
        const string projectId = "s24-owned-durable";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata metadata = fixture.Store;
        var project = await metadata.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned durable fixture is missing.");
        Directory.CreateDirectory(project.RepoPath);
        Directory.CreateDirectory(project.RuntimePath);
        Directory.CreateDirectory(project.MetaPath);
        var workspaceRoot = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
        var root = Path.GetDirectoryName(workspaceRoot)!;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        using var lifetime = new LeaseFixtureLifetime();
        options.BindNodeLifetime(lifetime);
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = database,
            Pooling = false,
        }.ToString();
        var store = new PhaseAMetadataStore(connection, options);
        metadata = store;

        Assert.False(RunnerIsolationPolicy.TryGetWorkspaceDescriptor(project.RepoPath, out _));
        var missingExecutable = Path.Combine(root, "intentionally-unregistered-fixture.exe");
        Assert.False(File.Exists(missingExecutable));
        var runner = new HostedProcessRunner(authority: metadata);
        var dispatch = await runner.RunAsync(new HostedProcessCommand(
            missingExecutable, [], project.RepoPath, new Dictionary<string, string>(), RequireIsolation: true));
        Assert.Equal(403, dispatch.ExitCode);
        Assert.Empty(dispatch.Stdout);
        Assert.Equal("current local project authority is required", dispatch.Stderr);

        var originalKeyRoot = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
        var privateKeyRoot = Path.Combine(root, "snapshot-keys");
        try
        {
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", privateKeyRoot);
            var storage = store.CreateWorkspaceStorageService();
            var ownedFile = Path.Combine(project.RepoPath, "ordinary.txt");
            await File.WriteAllTextAsync(ownedFile, "Ordinary owned fixture");
            var snapshot = storage.CreateSnapshot(fixture.Context, project.RepoPath, "before-stop",
                project.WorkspaceId, projectId, "ordinary-role", new HashSet<string>());
            Assert.Equal(snapshot.Manifest.SnapshotId, Assert.Single(
                storage.ListSnapshots(fixture.AccountId, projectId)).Manifest.SnapshotId);
            var run = await metadata.CreateRunAsync(projectId, project.WorkspaceId, "workspace-restore");
            Assert.True(await metadata.TryAcquireRunnerLockAsync(projectId, run));
            try
            {
                await metadata.MarkRunStartedAsync(run);
                Assert.True(await metadata.IsCurrentWorkspaceGenerationAsync(project, run));
                var restore = store.CreateRestoreService();
                var lease = restore.GetAuthoritativeLease(fixture.AccountId, projectId)
                    ?? throw new InvalidOperationException("Expected the ordinary owned restore lease.");
                Assert.Equal(fixture.AccountId, lease.AccountId);
                Assert.Equal(projectId, lease.ProjectId);

                var destination = WorkspaceGenerationPaths.StorageRoot(project);
                var generation = Path.Combine(destination, ".s24-generation", "next");
                foreach (var child in new[] { "repo", "meta", "runtime" })
                    Directory.CreateDirectory(Path.Combine(generation, child));
                File.Copy(ownedFile, Path.Combine(generation, "repo", "ordinary.txt"));
                var before = Inventory();
                lifetime.StopApplication();
                Assert.True(options.NodeProductionStopping);
                var snapshotDenial = Assert.Throws<UnauthorizedAccessException>(() => storage.CreateSnapshot(
                    fixture.Context, project.RepoPath, "after-stop", project.WorkspaceId, projectId,
                    "ordinary-role", new HashSet<string>()));
                var restoreDenial = Assert.Throws<UnauthorizedAccessException>(() => restore.Restore(
                    fixture.Context, snapshot.Manifest, project.RepoPath, destination, lease));
                var readbackCalls = 0;
                var versionDenial = Assert.Throws<UnauthorizedAccessException>(() => restore.RestoreProjectVersion(
                    fixture.Context, snapshot.Manifest, project.RepoPath, destination, lease, "after-stop",
                    () => { readbackCalls++; return false; }));
                var activationDenial = await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
                    metadata.ActivateWorkspaceGenerationAsync(project, run, snapshot.Manifest.SnapshotId,
                        "after-stop", generation, fixture.Context.CredentialId));
                Assert.All(new[] { snapshotDenial, restoreDenial, versionDenial, activationDenial },
                    denial => Assert.Equal("production_admission_closed", denial.Message));
                Assert.Equal(0, readbackCalls);
                Assert.Equal(before, Inventory());
                Assert.Equal(run, await store.GetRunnerLockOwnerAsync(projectId));
                output.WriteLine("S206_S24_DURABLE_RUNNER_ROLES:" + JsonSerializer.Serialize(new
                {
                    dispatch = dispatch.ExitCode,
                    ownedSnapshotControl = true,
                    snapshot = snapshotDenial.Message,
                    restore = restoreDenial.Message,
                    versionRestore = versionDenial.Message,
                    activation = activationDenial.Message,
                    readbackCalls,
                    ownedLeaseRetained = true,
                    fixturePathsAndBytesUnchanged = true,
                }));
            }
            finally
            {
                await store.ReleaseRunnerLockAsync(projectId, run);
                Assert.Null(await store.GetRunnerLockOwnerAsync(projectId));
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", originalKeyRoot);
        }

        string[] Inventory() => Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories)
            .Order(StringComparer.Ordinal)
            .Select(file => Path.GetRelativePath(root, file) + ":" + Convert.ToHexString(
                System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(file))))
            .ToArray();
    }

    [Fact]
    public async Task S51FacadeConstructionObservations()
    {
        string[] Roles = ["entry", "entry,production"];
        var rows = new List<object>();
        foreach (var role in Roles)
        {
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["PHASEA_ENABLED_ROLES"] = role,
            });
            var fixture = S206TestSupport.CreateOwnedFixtureRoot("s51-facade-");
            Directory.CreateDirectory(fixture);
            var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
            {
                DataSource = Path.Combine(fixture, "ordinary-metadata.sqlite3"),
                Pooling = false,
            }.ToString();
            if (options.ProductionRoleEnabled)
                await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var metadata = new PhaseAMetadataStore(connection, options);
            var queue = new HeavyRunnerQueueService(TimeSpan.FromMinutes(8), options.MaxConcurrentOtherRuns, metadata);
            var runner = new HostedProcessRunner(authority: metadata);
            var suppliedPackage = Observe(() => new ProjectPackageService(metadata, options, queue, processRunner: runner));
            var suppliedReadback = Observe(() => new ArtifactReadbackService(metadata, options, queue, queue, queue, queue)
                .GetLocalNodeCapacity());
            var noPackageConsumers = Observe(() => new ProjectPackageService(metadata, options));
            var noPackageRunner = Observe(() => new ProjectPackageService(metadata, options, queue));
            var noPackageQueue = Observe(() => new ProjectPackageService(metadata, options, processRunner: runner));
            var noReadbackConsumers = Observe(() => new ArtifactReadbackService(metadata, options));
            rows.Add(new { role, suppliedPackage, suppliedReadback, noPackageConsumers, noPackageRunner, noPackageQueue, noReadbackConsumers });
        }

        output.WriteLine("S206_S51_FACADES:" + JsonSerializer.Serialize(rows));

        static string Observe(Action construct)
        {
            try
            {
                construct();
                return "constructed";
            }
            catch (UnauthorizedAccessException error)
            {
                return error.Message;
            }
        }
    }

    [Fact]
    public Task OrdinaryWriteQueueAndBackgroundGrantObservations() => SchedulerTestProcess.RunAsync(output, OrdinaryWriteQueueAndBackgroundGrantObservationsBody);

    [SchedulerCase]
    private async Task OrdinaryWriteQueueAndBackgroundGrantObservationsBody()
    {
        const string projectId = "s33-ordinary";
        var fixture = await S206QueueFixture.CreateAsync(projectId);
        using var context = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata node = fixture.Store;
        var project = await node.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("The owned project is missing from the local fixture.");
        Directory.CreateDirectory(project.RepoPath);
        const string marker = "Ordinary owned snapshot content.";
        await File.WriteAllTextAsync(Path.Combine(project.RepoPath, "owned.txt"), marker);

        const string allowedPrefix = "https://assets.example.invalid/approved/";
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = project.WorkspaceRootPath,
            ["PHASEA_ASSET_ALLOWED_URLS"] = allowedPrefix,
            ["PHASEA_ENABLED_ROLES"] = "production",
        });
        NodeExecutionOptions scoped = options;
        var commands = new Chapter2BootstrapCommandBuilder(scoped);
        var declaredRunner = PhaseA.Platform.Security.RunnerIsolationPolicy.Describe(
            fixture.AccountId, project.ProjectId, project.RepoPath);
        object ReadGrants()
        {
            var command = commands.BuildProjectBootstrapPreflightCommand(project.RepoPath);
            return new
            {
                command.WorkingDirectory,
                command.Arguments,
                environment = command.Environment.Keys.Order(StringComparer.Ordinal).ToArray(),
                approvedAssetOrigins = scoped.AssetAllowedUrlPrefixes.ToArray(),
                declaredRunner.LowPrivilegeRequired,
                declaredRunner.JobObjectRequired,
                declaredRunner.NtfsAclRequired,
            };
        }

        var before = ReadGrants();
        var fileRevision = node.DemandCurrent(fixture.AccountId, projectId, write: true);
        var storage = node.CreateWorkspaceStorageService();
        var saved = storage.CreateSnapshot(fixture.Context, project.RepoPath, "s33-owned-snapshot",
            project.WorkspaceId, project.ProjectId, "s33-ordinary", new HashSet<string>());
        var retained = storage.ListSnapshots(fixture.AccountId, projectId)
            .Single(record => record.Manifest.SnapshotId == saved.Manifest.SnapshotId);
        var readBack = System.Text.Encoding.UTF8.GetString(retained.Manifest.ReadProtectedContent()["owned.txt"]);
        var afterWrite = ReadGrants();

        var queue = new HeavyRunnerQueueService(null, 1, node);
        var runId = await fixture.Store.CreateRunAsync(projectId, project.WorkspaceId, "s33-owned-control");
        bool capped;
        HeavyRunnerQueueReadback waiting;
        await using (var lease = queue.TryEnter(runId, fixture.AccountId, projectId, "s33-owned-control")
            ?? throw new InvalidOperationException("The ordinary queue control did not acquire its slot."))
        {
            waiting = queue.GetReadback(fixture.AccountId, false);
            await using var extra = queue.TryEnter("s33-extra", fixture.AccountId, projectId, "s33-owned-control");
            capped = extra is null;
        }
        var released = queue.GetReadback(fixture.AccountId, false);

        var workerOwner = SchedulerOwnedWork.BindProductionHost();
        var callbacks = 0;
        long backgroundRevision = 0;
        string? backgroundProject = null;
        string? backgroundAccount = null;
        await SchedulerOwnedWork.Run(async () =>
        {
            backgroundRevision = node.DemandCurrent(fixture.AccountId, projectId, write: false);
            var owned = await node.GetProjectSnapshotAsync(projectId);
            backgroundProject = owned?.ProjectId;
            backgroundAccount = owned?.AccountId;
            callbacks++;
        });
        var afterBackground = ReadGrants();
        workerOwner.CloseAdmission();
        var verifiedDrain = await workerOwner.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(5));
        output.WriteLine("S206_S33_NORMAL_GUARDS:" + JsonSerializer.Serialize(new
        {
            before, afterWrite, afterBackground, allowedPrefix, fileRevision,
            account = fixture.AccountId, projectId, marker, readBack,
            fileOwner = retained.Manifest.AccountId, fileProject = retained.Manifest.ProjectId,
            queue = new { admitted = waiting.Running, sameRun = waiting.Current?.RunId == runId,
                capped, released = !released.Running },
            backgroundRevision, backgroundProject, backgroundAccount, callbacks, verifiedDrain,
        }));
    }

    [Fact]
    public void OrdinaryRunnerGrantDescriptors()
    {
        var scratch = S206TestSupport.CreateOwnedFixtureRoot("s27-grants-");
        var workspace = Path.Combine(scratch, "workspaces");
        var project = Path.Combine(workspace, "ordinary-project");
        var protectedMetadataPath = Path.Combine(scratch, "protected-central", "central.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = protectedMetadataPath,
            ["PHASEA_ENABLED_ROLES"] = "production",
            ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
        });
        NodeExecutionOptions scopedOptions = options;
        var bootstrap = new Chapter2BootstrapCommandBuilder(scopedOptions);
        // Build these ordinary descriptors without executing any of the commands.
        var workflow = new PrototypeWorkflowCommandBuilder(scopedOptions);
        var ordinaryRequest = new PrototypeWorkflowRequest(
            Slug: "fixture", GameName: "Fixture", GameType: null, GameTypeSource: null,
            Hypothesis: null, CorePlayerFantasy: null, MinimumPlayableLoop: null,
            SuccessCriteria: null, GameFeature: null, CoreGameplayLoop: null, WinFailConditions: null);
        var commands = new[]
        {
            bootstrap.BuildLocalHardChecksCommand(project),
            bootstrap.BuildProjectBootstrapPreflightCommand(project),
            workflow.Build(ordinaryRequest, Path.Combine(project, "fixture.prototype.json"), project),
        };
        var descriptor = PhaseA.Platform.Security.RunnerIsolationPolicy.Describe("fixture-owner", "ordinary-project", project);
        output.WriteLine("S206_S27_ORDINARY_GRANTS:" + JsonSerializer.Serialize(new
        {
            project,
            commandScopes = commands.Select(command => new
            {
                command.WorkingDirectory,
                operation = command.Arguments[2],
                environmentNames = command.Environment.Keys.Order(StringComparer.Ordinal).ToArray(),
                protectedMetadataPassed = command.WorkingDirectory == protectedMetadataPath
                    || command.Arguments.Any(arg => arg.Contains(protectedMetadataPath, StringComparison.Ordinal))
                    || command.Environment.Values.Any(value => value.Contains(protectedMetadataPath, StringComparison.Ordinal)),
            }),
            executionProperties = typeof(NodeExecutionOptions).GetProperties().Select(property => property.Name).Order().ToArray(),
            scope = new { descriptor.WorkspaceRoot, descriptor.LowPrivilegeRequired,
                descriptor.JobObjectRequired, descriptor.NtfsAclRequired },
        }));
    }

    [Fact]
    public async Task ProgramDetachedPreviewAndRestoreAdmissionObservations()
    {
        // ADR-0061 AD19/20. Each production-role host retains its lock until process exit.
        var rows = new List<JsonElement>();
        foreach (var mode in new[] { "valid", "revoked", "stale-projection", "foreign-home", "foreign-project" })
        {
            var row = await SchedulerTestProcess.ObserveAsync(ProgramDetachedPreviewAndRestoreAdmissionObservationsBody, mode);
            Assert.Equal(mode, row.GetProperty("mode").GetString());
            rows.Add(row);
        }
        output.WriteLine("S206_PROGRAM_BOUNDARIES:" + JsonSerializer.Serialize(rows));
    }

    [SchedulerCase]
    private static async Task<object> ProgramDetachedPreviewAndRestoreAdmissionObservationsBody(string mode)
    {
        if (mode is not ("valid" or "revoked" or "stale-projection" or "foreign-home" or "foreign-project"))
            throw new ArgumentOutOfRangeException(nameof(mode));
        await using var f=await S206AuthorityFixture.CreateAsync();
        foreach(var resource in new[]{f.First,f.Second,f.Admin})
            await f.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
        // Seed the existing legacy package catalog prerequisite through actual metadata APIs.
        // This fixture record is not evidence of a real packager or Windows restore run.
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            await f.Store.AddArtifactAsync(new ArtifactCreationCommand(f.First.RunId,f.First.Project.ProjectId,
                "project-package-zip","exports/fixture.zip","Owned legacy package fixture"));
            await f.Store.CompleteRunAsync(f.First.RunId,"succeeded",0,"Owned package fixture prerequisite.","","{}");
        }
        await using var host=await LifetimeHost.StartAsync(f,CreateTinySource(f.Root));
        using var client=new HttpClient{BaseAddress=new Uri(host.Address)};
        client.DefaultRequestHeaders.Authorization=new System.Net.Http.Headers.AuthenticationHeaderValue("Bearer",f.SyntheticToken(f.First));
        var restorePath="/api/projects/"+f.First.Project.ProjectId+"/packages/fixture.zip/restore";
        using var initialRestore=await client.PostAsync(restorePath,System.Net.Http.Json.JsonContent.Create(new{operationKey="owned-initial"}));
        var initialRestoreBody=await initialRestore.Content.ReadAsStringAsync();
        if((int)initialRestore.StatusCode!=409 || !initialRestoreBody.Contains("package_snapshot_unavailable",StringComparison.Ordinal))
            throw new InvalidOperationException("Actual non-versioned package restore gate unavailable: "+initialRestoreBody);
        var queue=host.Host.Services.GetRequiredKeyedService<HeavyRunnerQueueService>("web-preview");
        var held=new List<IAsyncDisposable>();
        try
        {
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
                // The real queue serializes each project, independently of global capacity.
                // One owned lease blocks this project's detached callback without self-deadlock.
                for(var i=0;i<1;i++)
                {
                    var id=await f.Store.CreateRunAsync(f.First.Project.ProjectId,f.First.Project.WorkspaceId,"s236-owned-preview-blocker");
                    held.Add(await queue.EnterAsync(id,f.First.AccountId,f.First.Project.ProjectId,"s236-owned-preview-blocker"));
                }
            using var response=await client.PostAsync("/api/projects/"+f.First.Project.ProjectId+"/packages/fixture.zip/web-preview",null);
            var responseBody=await response.Content.ReadAsStringAsync();
            if((int)response.StatusCode!=202)throw new InvalidOperationException("Actual HTTP preview admission unavailable: "+responseBody);
            using var value=JsonDocument.Parse(responseBody);
            var runId=value.RootElement.GetProperty("runId").GetString()!;
            var queued=false;
            var timer=Stopwatch.StartNew();
            while(timer.Elapsed<TimeSpan.FromSeconds(10))
            {
                using(S206TestSupport.EnterCurrentContext(f.First.Context))
                    queued=queue.GetReadback(f.First.AccountId,false).Items.Any(item=>item.RunId==runId);
                if(queued)break;
                await Task.Delay(10);
            }
            if(!queued)throw new InvalidOperationException("Actual Program detached callback did not reach its real queue wait.");
            Dictionary<string,string> Files()=>Directory.EnumerateFiles(f.First.Project.WorkspaceRootPath,"*",SearchOption.AllDirectories)
                .ToDictionary(path=>Path.GetRelativePath(f.First.Project.WorkspaceRootPath,path),path=>Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(path))),StringComparer.Ordinal);
            var before=Files();
            if(mode!="valid")await f.FaultAsync(f.First,mode);
            foreach(var lease in held)await lease.DisposeAsync();
            held.Clear();
            var observed=false;
            RunSnapshot? run=null;
            timer.Restart();
            while(timer.Elapsed<TimeSpan.FromSeconds(20))
            {
                run=await f.Store.GetRunSnapshotAsync(runId);
                observed=mode=="valid" ? run?.FinishedUtc is not null :
                    host.CapturedLogs.Contains("Web preview generation failed unexpectedly.",StringComparison.Ordinal)&&host.CapturedLogs.Contains(runId,StringComparison.Ordinal);
                if(observed)break;
                await Task.Delay(10);
            }
            if(!observed)throw new InvalidOperationException("Actual Program callback outcome not observed: "+mode);
            using var restoreAfter=await client.PostAsync(restorePath,System.Net.Http.Json.JsonContent.Create(new{operationKey="owned-after"}));
            var after=Files();
            var changed=before.Keys.Union(after.Keys).Where(path=>!before.TryGetValue(path,out var left)||
                !after.TryGetValue(path,out var right)||left!=right).Order().ToArray();
            return new{mode,httpAccepted=true,queueWaitObserved=queued,callbackObserved=observed,
                started=run?.StartedUtc is not null,status=run?.Status,finished=run?.FinishedUtc is not null,changed,
                restoreInitialStatus=(int)initialRestore.StatusCode,restoreInitialCode="package_snapshot_unavailable",restoreAfterStatus=(int)restoreAfter.StatusCode,
                proofScope="actual HTTP Task.Run and queue/current-authority boundary; initial restore is a safe non-versioned-package rejection, not native restore/ACL activation"};
        }
        finally { foreach(var lease in held)await lease.DisposeAsync(); }
    }

    // ADR-0061 AD20: each ordinary queue keeps same-project serialization with spare capacity.
    [Fact]
    public async Task SameProjectQueueSerializationObservations()
    {
        const string project = "s25-serialized-project";
        var fixture = await S206QueueFixture.CreateAsync(project, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var rows = new List<object>();
        foreach (var family in new[] { "project-creation", "unkeyed", "prototype-creation", "asset-generation", "web-preview" })
        {
            var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 2, fixture.Store);
            if (family == "project-creation")
                queue = new ProjectCreationRunnerQueue(queue).Queue;
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var firstStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var releaseFirst = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var secondStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var active = 0;
            var maximum = 0;
            var starts = new List<string>();
            async Task<string> Run(string name, TaskCompletionSource started, Task release, CancellationToken cancellation)
            {
                lock (starts)
                {
                    starts.Add(name);
                    active++;
                    maximum = Math.Max(active, maximum);
                }
                started.SetResult();
                try
                {
                    await release.WaitAsync(cancellation);
                    return name;
                }
                finally
                {
                    lock (starts) active--;
                }
            }

            var first = queue.ExecuteAsync("s25-first", fixture.AccountId, project, family,
                token => Run("first", firstStarted, releaseFirst.Task, token), deadline.Token);
            await firstStarted.Task.WaitAsync(deadline.Token);
            await using var immediate = queue.TryEnter("s25-immediate", fixture.AccountId, project, family);
            var immediateBlocked = immediate is null;
            if (immediate is not null)
                await immediate.DisposeAsync();
            var second = queue.ExecuteAsync("s25-second", fixture.AccountId, project, family,
                token => Run("second", secondStarted, Task.CompletedTask, token), deadline.Token);
            var waiting = queue.GetReadback(fixture.AccountId, includeAll: false);
            var startedBeforeRelease = secondStarted.Task.IsCompleted;
            releaseFirst.SetResult();
            var outcomes = await Task.WhenAll(first, second).WaitAsync(deadline.Token);
            var drained = queue.GetReadback(fixture.AccountId, includeAll: false);
            await using var reacquired = queue.TryEnter("s25-reacquired", fixture.AccountId, project, family);
            rows.Add(new
            {
                family, immediateBlocked, startedBeforeRelease, outcomes, starts, maximum,
                waiting = waiting.Items.Select(item => item.RunId).ToArray(),
                drained = !drained.Running && drained.QueuedCount == 0,
                reacquired = reacquired is not null,
            });
        }
        output.WriteLine("S206_S25_QUEUE_SERIALIZATION:" + JsonSerializer.Serialize(rows));
    }

    // ADR-0061 AD20: retain ordinary queue cancellation and the existing closed-admission control.
    [Fact]
    public async Task NamedQueueCancellationObservations()
    {
        const string project = "s82-cancel-project";
        var fixture = await S206QueueFixture.CreateAsync(project, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var families = new Dictionary<string, string>
        {
            ["project-creation"] = "chapter2-bootstrap",
            ["unkeyed"] = "prototype-ui-optimization",
            ["prototype-creation"] = "prototype-7day-playable",
            ["asset-generation"] = "project-asset-generation",
            ["web-preview"] = "project-web-preview",
        };
        var rows = new List<object>();
        foreach (var (family, runType) in families)
        foreach (var close in new[] { false, true })
        {
            var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, fixture.Store);
            if (family == "project-creation")
                queue = new ProjectCreationRunnerQueue(queue).Queue;
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var firstStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var firstCancelled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var allowCleanup = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var waitingStarted = false;
            var running = queue.ExecuteAsync<int>("s82-running", fixture.AccountId, project, runType,
                async token =>
                {
                    firstStarted.SetResult();
                    try { await Task.Delay(Timeout.InfiniteTimeSpan, token); }
                    catch (OperationCanceledException) when (token.IsCancellationRequested)
                    {
                        firstCancelled.SetResult();
                        await allowCleanup.Task.WaitAsync(deadline.Token);
                        throw;
                    }
                    return 1;
                }, deadline.Token);
            await firstStarted.Task.WaitAsync(deadline.Token);
            var waiting = queue.ExecuteAsync("s82-waiting", fixture.AccountId, project, runType,
                _ =>
                {
                    waitingStarted = true;
                    return Task.FromResult(2);
                }, deadline.Token);
            bool waitingAcknowledged;
            bool admissionClosed = false;
            if (close)
            {
                queue.CancelOwnedForHostShutdown();
                waitingAcknowledged = (await TaskOutcomeAsync(waiting)) == "cancelled";
                try
                {
                    await using var unexpected = await queue.EnterAsync(
                        "s82-new", fixture.AccountId, project, runType, deadline.Token);
                }
                catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
                {
                    admissionClosed = true;
                }
            }
            else
            {
                waitingAcknowledged = queue.CancelRun("s82-waiting");
            }

            var runningAcknowledged = queue.CancelRun("s82-running");
            await firstCancelled.Task.WaitAsync(deadline.Token);
            var activeDuringCleanup = queue.GetReadback(fixture.AccountId, includeAll: false).Running;
            allowCleanup.SetResult();
            var outcomes = await Task.WhenAll(TaskOutcomeAsync(running), TaskOutcomeAsync(waiting));
            var after = queue.GetReadback(fixture.AccountId, includeAll: false);
            rows.Add(new
            {
                family, close, admissionClosed, waitingAcknowledged, runningAcknowledged,
                legacyHttpBlocked = RunCancellationPolicy.IsCancellationBlocked(runType),
                activeDuringCleanup, waitingStarted, outcomes,
                drained = !after.Running && after.QueuedCount == 0 && (!close || queue.HostShutdownDrained),
            });
        }
        output.WriteLine("S206_S82_QUEUE_CANCELLATION:" + JsonSerializer.Serialize(rows));
    }

    // ADR-0061 AD18/20: the current single-node owner retains the normal local fence.
    [Fact]
    public async Task LocalRunnerLockAndFenceObservations()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s55-lease-");
        Directory.CreateDirectory(root);
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var context = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        using var current = S206TestSupport.EnterCurrentContext(context);
        using var lifetime = new LeaseFixtureLifetime();
        options.BindNodeLifetime(lifetime);
        const string projectId = "s55-lease-project";
        var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, context.AccountId, projectId);
        var created = await store.CreateProjectAsync(new(projectId, context.AccountId, "Lease", "Lease",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        if (!created.Succeeded)
            throw new InvalidOperationException("Owned lease project setup failed.");
        var project = await store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned lease project readback unavailable.");
        var restore = store.CreateRestoreService();
        var central = new CentralRestoreBackend(connection);
        var before = restore.GetAuthoritativeLease(context.AccountId, projectId);
        var firstRun = await store.CreateRunAsync(projectId, project.WorkspaceId, "s55-ordinary-work");
        var secondRun = await store.CreateRunAsync(projectId, project.WorkspaceId, "s55-ordinary-work");
        var firstAcquired = await store.TryAcquireRunnerLockAsync(projectId, firstRun);
        var blockedByExistingOwner = !await store.TryAcquireRunnerLockAsync(projectId, secondRun);
        var firstLease = restore.GetAuthoritativeLease(context.AccountId, projectId);
        await store.ReleaseRunnerLockAsync(projectId, firstRun);
        var released = !await store.HasRunnerLockAsync(projectId);
        var secondAcquired = await store.TryAcquireRunnerLockAsync(projectId, secondRun);
        try
        {
            var secondLease = restore.GetAuthoritativeLease(context.AccountId, projectId);
            lifetime.StopApplication();
            var stoppingDenied = false;
            try { restore.GetAuthoritativeLease(context.AccountId, projectId); }
            catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
            {
                stoppingDenied = true;
            }
            var stillHeld = await store.HasRunnerLockAsync(projectId);
            var persistedLease = central.GetAuthoritativeLease(context.AccountId, projectId);
            output.WriteLine("S206_S55_LOCAL_FENCE:" + JsonSerializer.Serialize(new
            {
                options.NodeId, options.NodeScope, options.NodeTopology,
                account = context.AccountId, projectId, firstRun, secondRun, before,
                firstAcquired, blockedByExistingOwner, released, secondAcquired, firstLease, secondLease,
                stoppingDenied, stillHeld, persistedLease,
            }));
        }
        finally
        {
            await store.ReleaseRunnerLockAsync(projectId, secondRun);
        }
    }



    // ADR-0061 AD19/20: owned project creation and draft import share the current admission chain.
    [Fact]
    public async Task S3OrdinaryCreationAndImportAdmission()
    {
        var fixture = await CreateS3FixtureAsync();
        using var owner = S206TestSupport.EnterCurrentContext(fixture.Owner);
        var control = await fixture.Creation.CreateProjectAsync(fixture.Owner.AccountId, S3Request());
        Assert.True(control.Succeeded, control.FailureCode);
        var projectId = Assert.IsType<string>(control.ProjectId);
        var matching = await fixture.Store.GetProjectSnapshotAsync(projectId);
        Assert.NotNull(matching);

        var draft = System.Text.Encoding.UTF8.GetBytes("""
            project_name: Ordinary canvas
            game_name: Ordinary canvas
            game_type_source: manual
            hypothesis: Players enjoy placing tiles
            core_player_fantasy: Arrange a tiny garden
            minimum_playable_loop: Choose a tile and place it
            game_feature: A small board
            core_gameplay_loop: Choose and place
            """);
        var codex = new S3OfflineDraftCodex();
        ProjectDraftImportService Import(PhaseAMetadataStore metadata, PhaseAPlatformOptions options) =>
            new(metadata, options, codex, null, null, fixture.Effects,
                heavyRunnerQueue: new HeavyRunnerQueueService(null, 1, metadata));

        var imported = await Import(fixture.Store, fixture.Options).AnalyzeAsync(
            fixture.Owner.AccountId, projectId, "ordinary.txt", draft, null);
        var retained = await fixture.ReadFactsAsync();
        var importCalls = codex.Calls;
        var seeds = fixture.Effects.Seeds;
        var provisions = fixture.Effects.Provisions;
        var decisions = new List<object>();
        foreach (var mode in new[] { "role", "home", "node" })
        {
            var options = mode switch
            {
                "role" => fixture.Options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } },
                "node" => fixture.Options with { NodeId = "s3-unbound-fixture-node" },
                _ => fixture.Options,
            };
            using var lease = mode == "home"
                ? await fixture.UseProjectionHomeAsync("s3-stale-ordinary-home")
                : null;
            var before = await fixture.ReadFactsAsync();
            var store = new PhaseAMetadataStore(fixture.Connection, options);
            var creation = new ProjectCreationService(store, options, fixture.Rules, fixture.Effects,
                creationConcurrencyLimiter: fixture.Limiter, runnerProvisioner: fixture.Effects);
            var deniedCreation = await S3ObserveDenial(() =>
                creation.CreateProjectAsync(fixture.Owner.AccountId, S3Request()));
            var deniedImport = await S3ObserveDenial(() =>
                Import(store, options).AnalyzeAsync(fixture.Owner.AccountId, projectId, "ordinary.txt", draft, null));
            var available = await fixture.Limiter.TryAcquireAsync(fixture.Owner.AccountId);
            await using var unused = available.Lease;
            decisions.Add(new
            {
                mode, deniedCreation, deniedImport,
                effectsUnchanged = await fixture.ReadFactsAsync() == before
                    && fixture.Effects.Seeds == seeds && fixture.Effects.Provisions == provisions
                    && codex.Calls == importCalls,
                capacityStillAvailable = unused is not null,
            });
        }

        string? createRoleDenial;
        string? importRoleDenial;
        await using (var host = await S206OwnedHost.StartAsync(fixture.Root, fixture.AdminToken,
            nodeId: fixture.Options.NodeId!, enabledRoles: "entry"))
        {
            Assert.True(host.Started, "The disposable entry host did not start.");
            using var client = host.Client(fixture.Token);
            createRoleDenial = await CheckEntry("api/projects", new StringContent(
                JsonSerializer.Serialize(S3Request()), System.Text.Encoding.UTF8, "application/json"));
            using var content = new MultipartFormDataContent();
            content.Add(new ByteArrayContent(draft), "draftFile", "ordinary.txt");
            importRoleDenial = await CheckEntry($"api/projects/{projectId}/prototype-drafts/analyze", content);

            async Task<string?> CheckEntry(string path, HttpContent body)
            {
                using var response = await client.PostAsync("/" + path, body);
                Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
                Assert.True(response.Headers.CacheControl?.NoStore == true);
                using var payload = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                return payload.RootElement.GetProperty("error").GetString();
            }
        }

        output.WriteLine("S206_S3_CREATION_ADMISSION:" + JsonSerializer.Serialize(new
        {
            decisions, imported = imported.Status, codexCalls = codex.Calls,
            ownedProject = matching!.AccountId == fixture.Owner.AccountId && matching.WorkspaceId == control.WorkspaceId,
            matchedPhysicalOwner = await fixture.HasCurrentProjectBindingAsync(projectId),
            createRoleDenial, importRoleDenial,
            retainedAfterHttp = await fixture.ReadFactsAsync() == retained,
        }));
    }

    // ADR-0061 AD20 and ADR-0035: hold the ordinary host slot until role closure or request cancellation.
    [Fact]
    public async Task S3OrdinaryCreationAfterHostWait()
    {
        var rows = new List<object>();
        foreach (var mode in new[] { "connected", "role-closed", "disconnected" })
        {
            var fixture = await CreateS3FixtureAsync();
            using var scope = S206TestSupport.EnterCurrentContext(fixture.Owner);
            using var lifetime = new LeaseFixtureLifetime();
            fixture.Options.BindNodeLifetime(lifetime);
            using var requestLifetime = new CancellationTokenSource();
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            var request = new Microsoft.AspNetCore.Http.DefaultHttpContext { RequestAborted = requestLifetime.Token };
            var before = await fixture.ReadFactsAsync();
            Task<ProjectCreationResult> pending;
            var blocker = await fixture.Limiter.AcquireAsync("s3-fixture-slot-holder", timeout.Token);
            await using (var held = Assert.IsType<ProjectCreationConcurrencyLease>(blocker.Lease))
            {
                pending = fixture.Creation.CreateProjectAsync(fixture.Owner.AccountId, S3Request(), request.RequestAborted);
                Assert.False(pending.IsCompleted);
                Assert.Equal(before, await fixture.ReadFactsAsync());
                if (mode == "role-closed")
                    lifetime.StopApplication();
                if (mode == "disconnected")
                    requestLifetime.Cancel();
            }

            ProjectCreationResult? result = null;
            string? denial = null;
            var cancelled = false;
            try { result = await pending.WaitAsync(timeout.Token); }
            catch (OperationCanceledException error) when (error.CancellationToken == request.RequestAborted) { cancelled = true; }
            catch (UnauthorizedAccessException error) { denial = error.Message; }
            var facts = await fixture.ReadFactsAsync();
            var slot = await fixture.Limiter.TryAcquireAsync(fixture.Owner.AccountId, timeout.Token);
            await using var restored = slot.Lease;
            rows.Add(new
            {
                mode, denial, cancelled, succeeded = result?.Succeeded == true, slotReleased = restored is not null,
                projectDelta = facts.Projects - before.Projects, runDelta = facts.Runs - before.Runs,
                seedCalls = fixture.Effects.Seeds, provisionCalls = fixture.Effects.Provisions,
                workspaceUnchanged = facts.Folders == before.Folders,
                ownerMatches = result?.ProjectId is { } projectId && await fixture.HasCurrentProjectBindingAsync(projectId),
            });
        }
        output.WriteLine("S206_S3_CREATION_WAIT:" + JsonSerializer.Serialize(rows));
    }

    private static ProjectCreationRequest S3Request() => new(
        "Ordinary creation", "Ordinary canvas", "manual", ProjectRuleCatalog.DefaultRuleId, null, null, null);

    private static async Task<string?> S3ObserveDenial(Func<Task> action)
    {
        try { await action(); return null; }
        catch (UnauthorizedAccessException error) { return error.Message; }
    }

    private static async Task<S3OwnedFixture> CreateS3FixtureAsync()
    {
        var root = Directory.CreateDirectory(S206TestSupport.CreateOwnedFixtureRoot("s3-creation-")).FullName;
        var adminToken = Guid.NewGuid().ToString("N");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_METADATA_DB_PATH"] = Path.Combine(root, "metadata.sqlite3"),
            ["PHASEA_NODE_ID"] = "s3-ordinary-bound-node",
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(adminToken),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = options.MetadataDatabasePath, Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var account = await store.CreateUserAccountAsync("s3-disposable-owner", 2);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        var limiter = new ProjectCreationConcurrencyLimiter(1);
        var rules = new ProjectRuleCatalog();
        var effects = new S3OrdinaryEffects();
        var creation = new ProjectCreationService(store, options, rules, effects,
            creationConcurrencyLimiter: limiter, runnerProvisioner: effects);
        return new(root, adminToken, account.Token, connection, options, store, owner, limiter, rules, effects, creation);
    }

    private sealed class S3OfflineDraftCodex : ICodexChatClient
    {
        public int Calls { get; private set; }

        public Task<CodexChatClientResult> CompleteAsync(string projectRoot, string model, string prompt,
            CodexChatClientOptions? options = null, string? billingApiKeyName = null,
            CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls++;
            const string ordinaryCoverage =
                """{"coveragePercent":100,"coverageSummary":"Ordinary local control","coverageMissingTopics":[]}""";
            return Task.FromResult(new CodexChatClientResult(true, ordinaryCoverage, null, 0, "", ""));
        }
    }

    private sealed class S3OrdinaryEffects : IProjectWorkspaceSeeder, IProjectRunnerProvisioner
    {
        internal int Seeds { get; private set; }
        internal int Provisions { get; private set; }
        public void EnsureSeeded(string projectRepoPath) => Seeds++;
        public void Provision(string accountId, string projectId, WorkspaceLayout layout) => Provisions++;
    }

    private sealed record S3OwnedFixture(
        string Root, string AdminToken, string Token, string Connection, PhaseAPlatformOptions Options,
        PhaseAMetadataStore Store, RequestContext Owner, ProjectCreationConcurrencyLimiter Limiter,
        ProjectRuleCatalog Rules, S3OrdinaryEffects Effects, ProjectCreationService Creation)
    {
        internal async Task<(int Projects, int Runs, string Folders)> ReadFactsAsync()
        {
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(Connection);
            await db.OpenAsync();
            await using var statement = db.CreateCommand();
            statement.CommandText = "SELECT (SELECT count(*) FROM projects),(SELECT count(*) FROM runs)";
            await using var reader = await statement.ExecuteReaderAsync();
            Assert.True(await reader.ReadAsync());
            var folders = Directory.Exists(Options.HostedWorkspaceRoot)
                ? string.Join("|", Directory.GetDirectories(Options.HostedWorkspaceRoot, "*", SearchOption.AllDirectories).Order())
                : "";
            return (reader.GetInt32(0), reader.GetInt32(1), folders);
        }

        internal async Task<bool> HasCurrentProjectBindingAsync(string projectId)
        {
            await using var db = new Microsoft.Data.Sqlite.SqliteConnection(Connection);
            await db.OpenAsync();
            await using var statement = db.CreateCommand();
            statement.CommandText = """
                SELECT count(*) FROM projects p JOIN accounts a ON p.account_id=a.id
                WHERE p.id=$project AND a.id=$account AND a.home_node_id=$node AND p.node_id=$node
                """;
            statement.Parameters.AddWithValue("$project", projectId);
            statement.Parameters.AddWithValue("$account", Owner.AccountId);
            statement.Parameters.AddWithValue("$node", Options.NodeId!);
            return Convert.ToInt32(await statement.ExecuteScalarAsync()) == 1;
        }

        internal async Task<IDisposable> UseProjectionHomeAsync(string home)
        {
            using var db = new Microsoft.Data.Sqlite.SqliteConnection(Connection);
            await db.OpenAsync();
            Apply(db, home);
            return new S3ProjectionRestore(() =>
            {
                using var reset = new Microsoft.Data.Sqlite.SqliteConnection(Connection);
                reset.Open();
                Apply(reset, Options.NodeId!);
            });

            void Apply(Microsoft.Data.Sqlite.SqliteConnection target, string nodeId)
            {
                using var statement = target.CreateCommand();
                statement.CommandText = "UPDATE account_node_projections SET home_node_id=$node WHERE account_id=$account";
                statement.Parameters.AddWithValue("$account", Owner.AccountId);
                statement.Parameters.AddWithValue("$node", nodeId);
                Assert.Equal(1, statement.ExecuteNonQuery());
            }
        }
    }

    private sealed class S3ProjectionRestore(Action restore) : IDisposable
    {
        public void Dispose() => restore();
    }

    // ADR-0061 AD19/20: queued ordinary work has no authority after its current facts change.
    [Fact]
    public async Task S43DispatchUsesCurrentFactsAfterOrdinaryWait()
    {
        const string projectId = "s43-owned-ordinary-queue";
        using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(35));
        var token = budget.Token;
        var observations = new List<object>();
        foreach (var mode in new[] { "matching", "role", "home", "project", "node" })
        {
            var fixture = await S206QueueFixture.CreateAsync(projectId);
            using var owner = S206TestSupport.EnterCurrentContext(fixture.Context);
            var project = Assert.IsType<ProjectSnapshot>(await fixture.Store.GetProjectSnapshotAsync(projectId, token));
            var workspaces = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
            var database = Path.Combine(Path.GetDirectoryName(workspaces)!, "metadata.sqlite3");
            var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
            {
                DataSource = database, Pooling = false,
            }.ToString();
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = workspaces,
                ["PHASEA_METADATA_DB_PATH"] = database,
            });
            using var lifetime = new LeaseFixtureLifetime();
            options.BindNodeLifetime(lifetime);
            var current = new PhaseAMetadataStore(connection, options);
            var queue = new HeavyRunnerQueueService(null, 1, current);
            var checks = 0;
            var calls = 0;
            int waitingCount;
            Task<int> waiting;

            await using (var blocker = await queue.EnterAsync("s43-blocker", fixture.AccountId, projectId, "fixture", token))
            {
                waiting = queue.ExecuteAuthorizedAsync("s43-waiting", fixture.AccountId, projectId, "fixture",
                    fixture.Context, (_, _) =>
                    {
                        checks++;
                        return Task.FromResult(true);
                    }, _ => Task.FromResult(++calls), token);
                waitingCount = queue.GetReadback(fixture.AccountId, includeAll: false).QueuedCount;
                Assert.Equal(1, waitingCount);
                Assert.False(waiting.IsCompleted);
                Assert.Equal(0, checks + calls);
                switch (mode)
                {
                    case "role":
                        lifetime.StopApplication();
                        break;
                    case "home":
                        // Vary only the disposable projection. The protected account home stays immutable.
                        await ChangeFactAsync("""
                            UPDATE account_node_projections SET home_node_id=$other WHERE account_id=$account
                            """);
                        break;
                    case "project":
                        // Remove this owned fixture through its ordinary central maintenance entry.
                        using (S206TestSupport.EnterCurrentContext(fixture.ControlContext))
                            Assert.Single(await fixture.Store.PurgeProjectRecordsAsync([projectId], cancellationToken: token));
                        break;
                    case "node":
                        // Model loss of the disposable persisted binding without assigning another node.
                        await ChangeFactAsync("DELETE FROM node_binding WHERE singleton_key=1 AND node_id=$node");
                        break;
                }
            }

            string? denial = null;
            int? result = null;
            try { result = await waiting; }
            catch (UnauthorizedAccessException error) { denial = error.Message; }
            var beforeCheck = checks;
            var beforeCall = calls;

            if (mode == "node")
                await ChangeFactAsync("""
                    INSERT INTO node_binding(singleton_key,node_id,binding_version,initialization_scope)
                    VALUES(1,$node,1,'single_node_test')
                    """);
            if (mode == "home")
                await ChangeFactAsync("""
                    UPDATE account_node_projections SET home_node_id=$node WHERE account_id=$account
                    """);
            var after = queue.GetReadback(fixture.AccountId, includeAll: false);
            var accountHome=await ReadFactAsync("SELECT home_node_id FROM accounts WHERE id=$account");
            var projectOwner=await ReadFactAsync("SELECT account_id FROM projects WHERE id=$project");
            observations.Add(new {
                mode, waitingCount, denial, result, beforeCheck, beforeCall,
                drained = !after.Running && after.QueuedCount == 0,
                homeUnchanged = accountHome == options.NodeId,
                ownerMatches = projectOwner == fixture.AccountId,
                projectRemoved = projectOwner is null,
            });

            async Task ChangeFactAsync(string sql)
            {
                await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
                await db.OpenAsync(token);
                await using var statement = db.CreateCommand();
                statement.CommandText = sql;
                statement.Parameters.AddWithValue("$account", fixture.AccountId);
                statement.Parameters.AddWithValue("$node", options.NodeId!);
                statement.Parameters.AddWithValue("$other", "s43-disposable-stale-home");
                Assert.Equal(1, await statement.ExecuteNonQueryAsync(token));
            }

            async Task<string?> ReadFactAsync(string sql)
            {
                await using var db = new Microsoft.Data.Sqlite.SqliteConnection(connection);
                await db.OpenAsync(token);
                await using var statement = db.CreateCommand();
                statement.CommandText = sql;
                statement.Parameters.AddWithValue("$account", fixture.AccountId);
                statement.Parameters.AddWithValue("$project", projectId);
                return await statement.ExecuteScalarAsync(token) as string;
            }
        }
        output.WriteLine("S206_S43_DISPATCH_CURRENT:" + JsonSerializer.Serialize(observations));
    }

    private sealed class LeaseFixtureLifetime : IHostApplicationLifetime, IDisposable
    {
        private readonly CancellationTokenSource _stopping = new();
        public CancellationToken ApplicationStarted => new(true);
        public CancellationToken ApplicationStopping => _stopping.Token;
        public CancellationToken ApplicationStopped => CancellationToken.None;
        public void StopApplication() => _stopping.Cancel();
        public void Dispose() => _stopping.Dispose();
    }

    // ADR-0061 AD20: ordinary local work is sealed before cancellation, and stays closed for publication.
    [Fact]
    public Task ShutdownAdmissionOrderObservations() => SchedulerTestProcess.RunAsync(output, ShutdownAdmissionOrderObservationsBody);

    [SchedulerCase]
    private async Task ShutdownAdmissionOrderObservationsBody()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s37-queue-order-");
        Directory.CreateDirectory(root);
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var context = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        using var current = S206TestSupport.EnterCurrentContext(context);
        using var lifetime = new LeaseFixtureLifetime();
        options.BindNodeLifetime(lifetime);

        async Task<ProjectSnapshot> CreateProject(string id)
        {
            var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, context.AccountId, id);
            var created = await store.CreateProjectAsync(new(id, context.AccountId, "Shutdown", "Shutdown",
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            if (!created.Succeeded)
                throw new InvalidOperationException("Owned shutdown project setup failed.");
            return await store.GetProjectSnapshotAsync(id)
                ?? throw new InvalidOperationException("Owned shutdown project readback unavailable.");
        }

        const string projectId = "s37-queue-shutdown";
        var project = await CreateProject(projectId);
        var activeProject = await CreateProject("s37-active-control");
        var scheduler = SchedulerOwnedWork.BindProductionHost();
        NodeProjectMetadata node = store;
        var run = await node.CreateRunAsync(projectId, project.WorkspaceId, "s37-publication");
        await node.AddArtifactAsync(new(run, projectId, "sample", "completed.txt", "Publication before shutdown"));

        var queues = new Dictionary<string, HeavyRunnerQueueService>
        {
            ["project-creation"] = new ProjectCreationRunnerQueue(new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 2, node)).Queue,
            ["unkeyed"] = new(TimeSpan.FromSeconds(1), 2, node),
            ["prototype-creation"] = new(TimeSpan.FromSeconds(1), 2, node),
            ["asset-generation"] = new(TimeSpan.FromSeconds(1), 2, node),
            ["web-preview"] = new(TimeSpan.FromSeconds(1), 2, node),
        };
        var cancellationObserved = new System.Collections.Concurrent.ConcurrentBag<string>();
        var held = new List<HeavyRunnerQueueService.HeavyRunnerLease>();
        var waitingAfterSeal = new Dictionary<string, int>();
        var newAdmissionsDenied = new List<string>();
        var waitingStarts = new System.Collections.Concurrent.ConcurrentBag<string>();
        var states = new List<(string Family, Task<int> Running, Task<int> Waiting)>();
        var positiveCount = 0;
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            foreach (var (family, queue) in queues)
            {
                held.Add(await queue.EnterAsync("s37-held-" + family, context.AccountId, projectId, family, deadline.Token));
                var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                var running = queue.ExecuteAsync("s37-active-" + family, context.AccountId, activeProject.ProjectId, family,
                    async token =>
                    {
                        using var registration = token.Register(() => cancellationObserved.Add(family));
                        entered.SetResult();
                        await release.Task.WaitAsync(deadline.Token);
                        token.ThrowIfCancellationRequested();
                        return 1;
                    }, deadline.Token);
                await entered.Task.WaitAsync(deadline.Token);
                var waiting = queue.ExecuteAsync("s37-waiting-" + family, context.AccountId, projectId, family,
                    _ => { waitingStarts.Add(family); return Task.FromResult(2); }, deadline.Token);
                var queued = queue.GetReadback(context.AccountId, includeAll: false);
                if (queued.Running && queued.QueuedCount == 1)
                    positiveCount++;
                states.Add((family, running, waiting));
            }

            var startupRoles = options.EnabledRoles.Order().ToArray();
            lifetime.StopApplication();
            scheduler.CloseAdmission();
            // Complete local leases in the interval between the shared seal and
            // cancellation of the individual queues. This is ordinary cleanup.
            foreach (var lease in held)
                await lease.DisposeAsync();
            foreach (var (family, queue) in queues)
            {
                waitingAfterSeal[family] = queue.GetReadback(context.AccountId, includeAll: false).QueuedCount;
                try
                {
                    await using var late = await queue.EnterAsync(
                        "s37-late-" + family, context.AccountId, projectId, family, deadline.Token);
                }
                catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
                {
                    newAdmissionsDenied.Add(family);
                }
            }
            foreach (var queue in queues.Values)
                queue.CancelOwnedForHostShutdown();

            var publicationClosed = false;
            try
            {
                await node.AddArtifactAsync(new(run, projectId, "sample", "late.txt", "Publication after shutdown"));
            }
            catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
            {
                publicationClosed = true;
            }
            var artifacts = await store.ListArtifactsForRunAsync(run);
            release.SetResult();
            var outcomes = new List<object>();
            foreach (var state in states)
                outcomes.Add(new { family = state.Family, running = await TaskOutcomeAsync(state.Running),
                    waiting = await TaskOutcomeAsync(state.Waiting) });
            output.WriteLine("S206_S37_SHUTDOWN_ORDER:" + JsonSerializer.Serialize(new
            {
                positiveCount, cancellationObserved, waitingAfterSeal, newAdmissionsDenied, waitingStarts, publicationClosed,
                retainedPublications = artifacts.Select(item => item.RelativePath).ToArray(),
                startupRoles, currentRoles = options.EnabledRoles.Order().ToArray(), outcomes,
            }));
        }
        finally
        {
            release.TrySetResult();
            foreach (var lease in held)
                await lease.DisposeAsync();
        }
    }

    [Fact]
    public Task OwnedCancellationAndLegacyStateObservations() => SchedulerTestProcess.RunAsync(output, OwnedCancellationAndLegacyStateObservationsBody);

    [SchedulerCase]
    private async Task OwnedCancellationAndLegacyStateObservationsBody()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s96-");
        Directory.CreateDirectory(root);
        var controllerToken = Guid.NewGuid().ToString("N");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_ADMIN_TOKEN_HASH"] = PhaseAAuth.HashTokenForStorage(controllerToken),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var owner = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var visitor = await store.CreateUserAccountAsync("ordinary-nonowner", 2);
        var nonowner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(visitor.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        using var lifetime = new LeaseFixtureLifetime();
        options.BindNodeLifetime(lifetime);
        const string projectId = "s96";
        var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, owner.AccountId, projectId);
        Assert.True((await store.CreateProjectAsync(new(projectId, owner.AccountId, "Controls", "Controls", "manual", "default",
            false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);
        var project = await store.GetProjectSnapshotAsync(projectId);
        Assert.NotNull(project);
        var activeId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s96-ordinary");
        var waitingId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s96-ordinary");
        var doneId = await store.CreateRunAsync(projectId, project.WorkspaceId, "s96-terminal");
        await store.MarkRunStartedAsync(doneId);
        await store.CompleteRunAsync(doneId, "succeeded", 0, "", "", "{}", CancellationToken.None);
        var scheduler = SchedulerOwnedWork.BindProductionHost();
        var queue = new HeavyRunnerQueueService(TimeSpan.FromSeconds(1), 1, store);
        var controls = new RunCancellationService(store);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(18));
        using var activeSource = controls.CreateLinkedTokenSource(activeId, deadline.Token);
        using var waitingSource = controls.CreateLinkedTokenSource(waitingId, deadline.Token);
        var activeSignals = 0;
        var waitingSignals = 0;
        using var activeControl = activeSource.Token.Register(() => Interlocked.Increment(ref activeSignals));
        using var waitingControl = waitingSource.Token.Register(() => Interlocked.Increment(ref waitingSignals));
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var cleanupEntered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var releaseCleanup = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var waitingStarts = 0;
        var cleanupCount = 0;
        var active = queue.ExecuteAsync(activeId, owner.AccountId, projectId, "s96-ordinary", async token =>
        {
            await store.MarkRunStartedAsync(activeId, token);
            entered.SetResult();
            try { await Task.Delay(Timeout.InfiniteTimeSpan, token); }
            finally
            {
                cleanupEntered.SetResult();
                await releaseCleanup.Task.WaitAsync(deadline.Token);
                Interlocked.Increment(ref cleanupCount);
            }
            return 1;
        }, deadline.Token);
        await entered.Task.WaitAsync(deadline.Token);
        var waiting = queue.ExecuteAsync(waitingId, owner.AccountId, projectId, "s96-ordinary", _ =>
        {
            Interlocked.Increment(ref waitingStarts);
            return Task.FromResult(2);
        }, deadline.Token);

        try
        {
            var before = queue.GetReadback(owner.AccountId, includeAll: false);
            var queuedStatus = (await store.GetRunSnapshotAsync(waitingId))?.Status;
            var runningStatus = (await store.GetRunSnapshotAsync(activeId))?.Status;
            lifetime.StopApplication();
            scheduler.CloseAdmission();
            var closed = queue.GetReadback(owner.AccountId, includeAll: false);
            var denied = new List<string>();
            using (S206TestSupport.EnterCurrentContext(nonowner))
            {
                try { controls.Cancel(activeId); }
                catch (UnauthorizedAccessException) { denied.Add("running"); }
                try { queue.CancelRun(waitingId); }
                catch (UnauthorizedAccessException) { denied.Add("waiting"); }
            }
            var noEffectOnDenial = activeSignals == 0 && waitingSignals == 0 &&
                queue.GetReadback(owner.AccountId, includeAll: false).QueuedCount == 1;

            var newStarts = 0;
            var newAdmissionDenied = false;
            try
            {
                await queue.ExecuteAsync("s96-closed", owner.AccountId, projectId, "s96-ordinary",
                    _ => { newStarts++; return Task.FromResult(3); }, deadline.Token);
            }
            catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
            {
                newAdmissionDenied = true;
            }

            var waitingCancel = await store.CancelRunAsync(owner.AccountId, waitingId);
            var runningCancel = await store.CancelRunAsync(owner.AccountId, activeId);
            var waitingSignalled = controls.Cancel(waitingId) && queue.CancelRun(waitingId);
            var runningSignalled = controls.Cancel(activeId) && queue.CancelRun(activeId);
            await cleanupEntered.Task.WaitAsync(deadline.Token);
            var duringCleanup = queue.GetReadback(owner.AccountId, includeAll: false);
            releaseCleanup.SetResult();
            var waitOutcome = await TaskOutcomeAsync(waiting);
            var activeOutcome = await TaskOutcomeAsync(active);
            var after = queue.GetReadback(owner.AccountId, includeAll: false);
            var cancelledActive = await store.GetRunSnapshotAsync(activeId);
            var cancelledWaiting = await store.GetRunSnapshotAsync(waitingId);
            var done = await store.GetRunSnapshotAsync(doneId);
            var reopened = new PhaseAMetadataStore(connection, options);
            var reopenedActive = await reopened.GetRunSnapshotAsync(activeId);
            var reopenedWaiting = await reopened.GetRunSnapshotAsync(waitingId);
            // Start the ordinary entry role using the retained, disposable store.
            await using var entry = await S206OwnedHost.StartAsync(root, controllerToken,
                nodeId: options.NodeId!, enabledRoles: "entry");
            Assert.True(entry.Started);
            using var client = entry.Client();
            using var session = await client.GetAsync("/api/session");
            using var ordinaryRun = await client.GetAsync($"/api/runs/{activeId}");
            Assert.Equal(HttpStatusCode.OK, session.StatusCode);
            Assert.Equal(HttpStatusCode.Forbidden, ordinaryRun.StatusCode);
            var afterEntryActive = await reopened.GetRunSnapshotAsync(activeId);
            var afterEntryWaiting = await reopened.GetRunSnapshotAsync(waitingId);
            Assert.Equal(reopenedActive, afterEntryActive);
            Assert.Equal(reopenedWaiting, afterEntryWaiting);
            Assert.Equal(done, await reopened.GetRunSnapshotAsync(doneId));
            var legacyHelper = typeof(Program).GetMethods(BindingFlags.NonPublic | BindingFlags.Static)
                .Single(method => method.Name.Contains("g__CancelledRunResult|", StringComparison.Ordinal));
            var legacy = legacyHelper.Invoke(null, []);
            output.WriteLine("S206_S96_CONTROL_STATE:" + JsonSerializer.Serialize(new
            {
                owner = owner.AccountId, activeId, waitingId,
                before, closed, duringCleanup, after, denied, noEffectOnDenial, newStarts, newAdmissionDenied,
                waitingSignalled, runningSignalled, waitingStarts, activeSignals, waitingSignals, cleanupCount,
                waitingCancel = waitingCancel.ToString(), runningCancel = runningCancel.ToString(),
                waitOutcome, activeOutcome, queuedStatus, runningStatus, cancelledActive, cancelledWaiting, done,
                reopenedActive, reopenedWaiting, afterEntryActive, afterEntryWaiting,
                entrySessionStatus = (int)session.StatusCode, entryRunStatus = (int)ordinaryRun.StatusCode,
                legacyStatus = ((Microsoft.AspNetCore.Http.IStatusCodeHttpResult)legacy!).StatusCode,
                legacyValue = ((Microsoft.AspNetCore.Http.IValueHttpResult)legacy!).Value,
            }));
        }
        finally
        {
            releaseCleanup.TrySetResult();
            controls.Unregister(activeId);
            controls.Unregister(waitingId);
        }
    }

    // ADR-0061 AD18/AD20: a disposable queue and a scripted cleanup result exercise
    // the real cleanup coordinator. The command has no executable or native Runner.
    [Fact]
    public Task OrdinaryVerifiedCleanupReadback() => SchedulerTestProcess.RunAsync(output, OrdinaryVerifiedCleanupReadbackBody);

    [SchedulerCase]
    private Task OrdinaryVerifiedCleanupReadbackBody() => ObserveOrdinaryCleanupAsync(failCleanup: false);

    [Fact]
    public Task OrdinaryFailedCleanupReadback() => SchedulerTestProcess.RunAsync(output, OrdinaryFailedCleanupReadbackBody);

    [SchedulerCase]
    private Task OrdinaryFailedCleanupReadbackBody() => ObserveOrdinaryCleanupAsync(failCleanup: true);

    private async Task ObserveOrdinaryCleanupAsync(bool failCleanup)
    {
        const string projectId = "s62";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        var store = fixture.Store;
        using var context = S206TestSupport.EnterCurrentContext(fixture.Context);
        var node = (NodeProjectMetadata)store;
        var project = await node.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned local cleanup project is missing.");
        Directory.CreateDirectory(project.RepoPath);
        var runId = await node.CreateRunAsync(projectId, project.WorkspaceId, "s62-owned-cleanup");
        Assert.True(await node.TryAcquireRunnerLockAsync(projectId, runId));
        var scheduler = SchedulerOwnedWork.BindProductionHost();
        var queue = new HeavyRunnerQueueService(null, 1, node);
        var controls = new RunCancellationService(node);
        var cleanupEntered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var finishCleanup = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var cleanupCalls = 0;
        var runner = new HostedProcessRunner(controls, async _ =>
        {
            Interlocked.Increment(ref cleanupCalls);
            cleanupEntered.TrySetResult();
            await finishCleanup.Task.WaitAsync(deadline.Token);
            if (failCleanup)
                throw new IOException("Disposable cleanup control reported failure.");
        });
        var missing = Path.Combine(project.RepoPath, Guid.NewGuid().ToString("N") + ".exe");
        Assert.False(File.Exists(missing));
        var command = new HostedProcessCommand(missing, [], project.RepoPath, new Dictionary<string, string>(), RunId: runId);
        var running = queue.ExecuteAsync(runId, fixture.AccountId, projectId, "s62-owned-cleanup", async token =>
        {
            await node.MarkRunStartedAsync(runId, token);
            try
            {
                await runner.RunAsync(command, token);
                return "unexpected_start";
            }
            catch (System.ComponentModel.Win32Exception)
            {
                return "no_process_started";
            }
            catch (IOException error) when (error.Message == "Disposable cleanup control reported failure.")
            {
                return "cleanup_failed";
            }
            finally
            {
                await store.CompleteRunAsync(runId, "failed", 1, "", "", "{}", CancellationToken.None);
            }
        }, deadline.Token);

        try
        {
            await cleanupEntered.Task.WaitAsync(deadline.Token);
            var cancellation = await store.CancelRunAsync(fixture.AccountId, runId, deadline.Token);
            var pendingQueue = queue.GetReadback(fixture.AccountId, includeAll: false).Current?.RunId == runId;
            var pendingProject = await node.GetRunnerLockOwnerAsync(projectId, deadline.Token) == runId;
            var pendingResource = controls.Cancel(runId) && controls.IsCancellationRequested(runId);
            finishCleanup.TrySetResult();
            var outcome = await running.WaitAsync(deadline.Token);
            var retainedQueue = queue.GetReadback(fixture.AccountId, includeAll: false).Current?.RunId == runId;
            var retainedProject = await node.GetRunnerLockOwnerAsync(projectId, deadline.Token) == runId;
            var refusal = failCleanup
                ? (await runner.RunAsync(command with { RunId = null }, deadline.Token)).ExitCode
                : (int?)null;
            scheduler.CloseAdmission();
            queue.CancelOwnedForHostShutdown();
            var verifiedDrain = await scheduler.WaitForVerifiedDrainAsync(TimeSpan.FromSeconds(1));
            var retainedResource = !verifiedDrain;
            var current = await store.GetRunSnapshotAsync(runId);
            output.WriteLine("S206_S62_ORDINARY_CLEANUP:" + JsonSerializer.Serialize(new
            {
                runId, failCleanup, pendingQueue, pendingProject, pendingResource, retainedQueue, retainedProject,
                retainedResource, refusal, outcome, cleanupCalls, cancellation = cancellation.ToString(),
                status = current?.Status, cleanShutdown = await store.TryMarkSchedulerCleanAsync(scheduler, deadline.Token),
            }));
        }
        finally
        {
            finishCleanup.TrySetResult();
        }
    }

    // ADR-0061 AD18/AD20: local ownership and closed-admission cleanup with no launching executable.
    [Fact]
    public Task VerifiedCleanupAfterShutdown() => SchedulerTestProcess.RunAsync(output, VerifiedCleanupAfterShutdownBody);

    [SchedulerCase]
    private Task VerifiedCleanupAfterShutdownBody() => ObserveOwnedShutdownCleanupAsync(failCleanup: false);

    [Fact]
    public Task FailedCleanupAfterShutdown() => SchedulerTestProcess.RunAsync(output, FailedCleanupAfterShutdownBody);

    [SchedulerCase]
    private Task FailedCleanupAfterShutdownBody() => ObserveOwnedShutdownCleanupAsync(failCleanup: true);

    private async Task ObserveOwnedShutdownCleanupAsync(bool failCleanup)
    {
        const string projectId = "s34-owner";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s34-");
        Directory.CreateDirectory(root);
        var options = S206TestSupport.OwnedNodeOptions(new() { ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces") });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var context = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        using var current = S206TestSupport.EnterCurrentContext(context);
        using var lifetime = new LeaseFixtureLifetime();
        options.BindNodeLifetime(lifetime);
        var layout = WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, context.AccountId, projectId);
        Directory.CreateDirectory(layout.RepoPath);
        Assert.True((await store.CreateProjectAsync(new(projectId, context.AccountId, "Cleanup", "Cleanup",
            "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath))).Succeeded);

        NodeProjectMetadata node = store;
        var project = await node.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("The owned shutdown fixture is unavailable.");
        var runId = await node.CreateRunAsync(projectId, project.WorkspaceId, "s34-owned-cleanup");
        Assert.True(await node.TryAcquireRunnerLockAsync(projectId, runId));
        var scheduler = SchedulerOwnedWork.BindProductionHost();
        var queue = new HeavyRunnerQueueService(null, 1, node);
        var controls = new RunCancellationService(node);
        var cleanupEntered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var finishCleanup = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var cleanupCalls = 0;
        var runner = new HostedProcessRunner(controls, async _ =>
        {
            Interlocked.Increment(ref cleanupCalls);
            cleanupEntered.TrySetResult();
            await finishCleanup.Task.WaitAsync(deadline.Token);
            if (failCleanup)
                throw new IOException("Disposable shutdown cleanup reported failure.");
        });
        var missing = Path.Combine(project.RepoPath, Guid.NewGuid().ToString("N") + ".exe");
        Assert.False(File.Exists(missing));
        var command = new HostedProcessCommand(missing, [], project.RepoPath, new Dictionary<string, string>(), RunId: runId);
        var completion = "not-recorded";
        var work = queue.ExecuteAsync(runId, context.AccountId, projectId, "s34-owned-cleanup", async token =>
        {
            await node.MarkRunStartedAsync(runId, token);
            try
            {
                await runner.RunAsync(command, token);
                return "unexpected_start";
            }
            catch (System.ComponentModel.Win32Exception)
            {
                return "no_process_started";
            }
            catch (IOException error) when (error.Message == "Disposable shutdown cleanup reported failure.")
            {
                return "cleanup_failed";
            }
            finally
            {
                try
                {
                    await node.CompleteRunAsync(runId, "failed", 1, "", "", "{}", CancellationToken.None);
                    completion = "owned-completion";
                }
                catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
                {
                    completion = "ordinary-admission-closed";
                }
            }
        }, deadline.Token);

        async Task<bool> StartupIsBlocked()
        {
            try
            {
                await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connection, deadline.Token);
                return false;
            }
            catch (InvalidOperationException e) when (e.Message == "scheduler_previous_cleanup_unverified")
            {
                return true;
            }
        }

        try
        {
            await cleanupEntered.Task.WaitAsync(deadline.Token);
            // The current production owner invokes the existing ordinary reconciliation
            // against its own pending fixture before it closes ordinary admission.
            await node.ReconcileAbandonedRunsAsync(
                candidate => candidate.RunId == runId ? TimeSpan.Zero : null,
                _ => "Owned fixture reconciliation", deadline.Token);
            var reconciledStatusWhilePending = (await node.GetRunSnapshotAsync(runId, deadline.Token))?.Status;
            var reconciledHoldWhilePending = await node.GetRunnerLockOwnerAsync(projectId, deadline.Token) == runId;
            lifetime.StopApplication();
            scheduler.CloseAdmission();
            var control = await store.CancelRunAsync(context.AccountId, runId, deadline.Token);
            var signalled = controls.Cancel(runId);
            queue.CancelOwnedForHostShutdown();
            var newAdmissionDenied = false;
            try
            {
                await using var unexpected = queue.TryEnter("unused", context.AccountId, projectId, "s34-ordinary-dispatch");
            }
            catch (UnauthorizedAccessException error) when (error.Message == "production_admission_closed")
            {
                newAdmissionDenied = true;
            }

            var pending = queue.GetReadback(context.AccountId, includeAll: false).Current?.RunId == runId &&
                await store.GetRunnerLockOwnerAsync(projectId, deadline.Token) == runId && !scheduler.IsVerifiedComplete;
            var startupBlockedWhilePending = await StartupIsBlocked();
            finishCleanup.TrySetResult();
            var outcome = await work.WaitAsync(deadline.Token);
            var queueHeld = queue.GetReadback(context.AccountId, includeAll: false).Current?.RunId == runId;
            var durableHold = await store.GetRunnerLockOwnerAsync(projectId, deadline.Token) == runId;
            var clean = await store.TryMarkSchedulerCleanAsync(scheduler, deadline.Token);
            var cancelled = await store.GetRunSnapshotAsync(runId);
            var startupBlocked = await StartupIsBlocked();
            var reopenedStore = new PhaseAMetadataStore(connection, options);
            var reopened = await reopenedStore.GetRunSnapshotAsync(runId, deadline.Token);
            var reopenedHold = await reopenedStore.GetRunnerLockOwnerAsync(projectId, deadline.Token) == runId;
            output.WriteLine("S206_S34_SHUTDOWN_CLEANUP:" + JsonSerializer.Serialize(new
            {
                failCleanup, pending, queueHeld, durableHold, clean, completion, outcome, signalled,
                newAdmissionDenied, cleanupCalls, cancel = control.ToString(), status = cancelled?.Status,
                runId, startupBlockedWhilePending, startupBlocked, reopenedHold,
                reopenedStatus = reopened?.Status, reopenedRunId = reopened?.RunId,
                reconciledStatusWhilePending, reconciledHoldWhilePending,
            }));
        }
        finally
        {
            finishCleanup.TrySetResult();
        }
    }

    // ADR-0061 AD20: a real queue acknowledgement, cancellation notification, and
    // retained SQLite readback all identify the same owned waiting request.
    [Fact]
    public async Task OrdinaryWaitingCancellationCorrelation()
    {
        const string projectId = "s81-owned";
        const string runType = "s81-cancellation-control";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata node = fixture.Store;
        var project = await node.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned waiting fixture is unavailable.");
        var blocking = await node.CreateRunAsync(projectId, project.WorkspaceId, runType);
        var selected = await node.CreateRunAsync(projectId, project.WorkspaceId, runType);
        var unrelated = await node.CreateRunAsync(projectId, project.WorkspaceId, runType);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var queue = new HeavyRunnerQueueService(null, 1, node);
        var controls = new RunCancellationService(node);
        await using var lease = await queue.EnterAsync(blocking, fixture.AccountId, projectId, runType, deadline.Token);
        var selectedStarts = 0;
        var unrelatedStarts = 0;
        var selectedWork = queue.ExecuteAsync(selected, fixture.AccountId, projectId, runType, _ =>
        {
            selectedStarts++;
            return Task.FromResult(1);
        }, deadline.Token);
        var unrelatedWork = queue.ExecuteAsync(unrelated, fixture.AccountId, projectId, runType, _ =>
        {
            unrelatedStarts++;
            return Task.FromResult(2);
        }, deadline.Token);
        var before = queue.GetReadback(fixture.AccountId, includeAll: false);
        var selectedItem = before.Items.Single(row => row.RunId == selected);
        var unrelatedItem = before.Items.Single(row => row.RunId == unrelated);
        using var selectedControl = controls.CreateLinkedTokenSource(selectedItem.RunId, deadline.Token);
        using var unrelatedControl = controls.CreateLinkedTokenSource(unrelatedItem.RunId, deadline.Token);
        var notification = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var selectedRegistration = selectedControl.Token.Register(() => notification.TrySetResult(selectedItem.RunId));
        try
        {
            var result = await fixture.Store.CancelRunAsync(fixture.AccountId, selectedItem.RunId, deadline.Token);
            var notified = controls.Cancel(selectedItem.RunId);
            var acknowledged = queue.CancelRun(selectedItem.RunId);
            var cancellationEvent = await notification.Task.WaitAsync(deadline.Token);
            var resultFromWorker = await TaskOutcomeAsync(selectedWork);
            var after = queue.GetReadback(fixture.AccountId, includeAll: false);
            var selectedRecord = await node.GetRunSnapshotAsync(selectedItem.RunId, deadline.Token);
            using var reason = JsonDocument.Parse(selectedRecord?.EvidenceJson ?? "{}");
            var unrelatedRecord = await node.GetRunSnapshotAsync(unrelatedItem.RunId, deadline.Token);
            output.WriteLine("S206_S81_WAITING_CORRELATION:" + JsonSerializer.Serialize(new
            {
                selectedItem, unrelatedItem, after, cancellationEvent, selectedRecord, unrelatedRecord,
                notified, acknowledged, result = result.ToString(), resultFromWorker,
                selectedStarts, unrelatedStarts, unrelatedSignalled = unrelatedControl.IsCancellationRequested,
                unrelatedCompleted = unrelatedWork.IsCompleted,
                cancelledByUser = reason.RootElement.TryGetProperty("cancelled_by_user", out var flag) && flag.ValueKind == JsonValueKind.True,
            }));
        }
        finally
        {
            queue.CancelRun(selected);
            queue.CancelRun(unrelated);
            controls.Unregister(selected);
            controls.Unregister(unrelated);
            await TaskOutcomeAsync(selectedWork);
            await TaskOutcomeAsync(unrelatedWork);
        }
    }

    [Fact]
    public async Task OrdinaryHostedChildCancellationObservations()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s18-child-");
        Directory.CreateDirectory(root);
        Assert.False(RunnerIsolationPolicy.TryGetWorkspaceDescriptor(root, out _));
        // Caller owns this exact plain utility process. The executable comes from the local pytest host.
        var python = Environment.GetEnvironmentVariable("S206_S18_PYTHON");
        // ADR-0061: hosted CI already supplies the absolute pytest interpreter for this test job.
        if (python is null && Environment.GetEnvironmentVariable("PHASEA_CI_FIXTURES") == "1")
            python = Environment.GetEnvironmentVariable("S206_TEST_PYTHON");
        Assert.True(Path.IsPathFullyQualified(python ?? "") && File.Exists(python));
        var fixture = await S206QueueFixture.CreateAsync("s18", administrator: true);
        using var scope = S206TestSupport.EnterCurrentContext(fixture.Context);
        var project = await fixture.Store.GetProjectSnapshotAsync("s18")
            ?? throw new InvalidOperationException("Local cancellation project missing.");
        var runId = await fixture.Store.CreateRunAsync(project.ProjectId, project.WorkspaceId, "s18-owned-local");
        await fixture.Store.MarkRunStartedAsync(runId);
        var cancellation = new RunCancellationService(fixture.Store);
        var runner = new HostedProcessRunner(cancellation, fixture.Store);
        const string program = """
            from pathlib import Path
            import os, sys, time
            root = Path(sys.argv[1])
            (root / "edit.txt").write_text("ordinary edit finished", encoding="utf-8")
            (root / "ready.tmp").write_text(str(os.getpid()), encoding="utf-8")
            (root / "ready.tmp").replace(root / "ready.txt")
            time.sleep(28)
            (root / "unexpected.txt").write_text("continued after cancel", encoding="utf-8")
            """;
        var command = new HostedProcessCommand(python!, ["-B", "-c", program, root], root,
            new Dictionary<string, string>(), RunId: runId,
            TotalTimeout: TimeSpan.FromSeconds(26), InactivityTimeout: TimeSpan.FromSeconds(23));
        using var fallback = new CancellationTokenSource(TimeSpan.FromSeconds(28));
        var running = runner.RunAsync(command, fallback.Token);
        try
        {
            var ready = Path.Combine(root, "ready.txt");
            var startup = Stopwatch.StartNew();
            while (!File.Exists(ready) && !running.IsCompleted && startup.Elapsed < TimeSpan.FromSeconds(12))
                await Task.Delay(25);
            Assert.True(File.Exists(ready), "Owned child did not publish its bounded ready record.");
            using var child = Process.GetProcessById(int.Parse(await File.ReadAllTextAsync(ready),
                System.Globalization.CultureInfo.InvariantCulture));
            Assert.False(child.HasExited);
            var beforeEdit = await File.ReadAllTextAsync(Path.Combine(root, "edit.txt"));
            var cancellationState = await fixture.Store.CancelRunAsync(fixture.AccountId, runId);
            var stopwatch = Stopwatch.StartNew();
            var signalled = cancellation.Cancel(runId);
            var observedCancellation = false;
            try { await running.WaitAsync(TimeSpan.FromSeconds(10)); }
            catch (OperationCanceledException) when (!fallback.IsCancellationRequested) { observedCancellation = true; }
            stopwatch.Stop();
            var afterEdit = await File.ReadAllTextAsync(Path.Combine(root, "edit.txt"));
            var terminal = await fixture.Store.GetRunSnapshotAsync(runId);
            output.WriteLine("S206_S18_CHILD_CLEANUP:" + JsonSerializer.Serialize(new
            {
                started = true, signalled, observedCancellation, childExited = child.HasExited,
                cancellationState = cancellationState.ToString(), status = terminal?.Status,
                exitCode = terminal?.ExitCode, beforeEdit, afterEdit,
                postCancelEffect = File.Exists(Path.Combine(root, "unexpected.txt")),
                cleanupMilliseconds = stopwatch.ElapsedMilliseconds,
                nativeRegistration = command.RequireIsolation,
            }));
        }
        finally
        {
            if (!running.IsCompleted)
            {
                fallback.Cancel();
                try { await running.WaitAsync(TimeSpan.FromSeconds(12)); }
                catch (OperationCanceledException) when (fallback.IsCancellationRequested) { }
            }
        }
    }

    [Fact]
    public async Task AuthorityFixturesDoNotChangeProcessSnapshotKeyRoot()
    {
        var original = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
        await using (var first = await S206AuthorityFixture.CreateAsync())
        {
            Assert.Equal(original, Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT"));
            await using (var second = await S206AuthorityFixture.CreateAsync())
                Assert.Equal(original, Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT"));
            Assert.Equal(original, Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT"));
        }
        Assert.Equal(original, Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT"));
    }

    // ADR-0061 AD20: concrete counterexamples for the constructor/default portion.
    // This is not the complete all-consumer publication/Windows closure claim.
    [Fact]
    public async Task O_7486EC7571D0()
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        var options=f.Options with {RepositoryRoot=CreateTinySource(f.Root)};
        NodeProjectMetadata node=f.Store;
        var codex=new NeverDispatchCodex();
        var process=new HostedProcessRunner(authority:node);
        var bindings=(NodeLlmBindingReader)new LlmBindingService(f.Store,f.Options);
        var stopLoss=new LlmStopLossService(node,options);
        using var unusedHttp=new HttpClient();
        var seederControl=ActualSeeder(options,node);
        var factories=new Dictionary<string,Func<object>>(StringComparer.Ordinal)
        {
            ["ProjectCreationService.legacy"]=()=>new ProjectCreationService(node,options,new ProjectRuleCatalog()),
            ["ProjectDraftImportService.legacy"]=()=>new ProjectDraftImportService(node,options,codex),
            ["ProjectAssetInventoryService.legacy"]=()=>new ProjectAssetInventoryService(node,options,codex),
            ["PrototypeCommandService.legacy"]=()=>new PrototypeCommandService(node,options,process,
                new PrototypeCommandBuilder(options),new PrototypeTddArtifactIndexer()),
            ["PrototypeQuickFixService.legacy"]=()=>new PrototypeQuickFixService(node,options,process),
            ["PrototypeUiOptimizationService.legacy"]=()=>new PrototypeUiOptimizationService(node,options,process),
            ["PrototypeIterationGoalService.legacy"]=()=>new PrototypeIterationGoalService(node,options,process),
            ["PrototypeFeedbackIterationService.legacy"]=()=>new PrototypeFeedbackIterationService(node,options,process),
            ["PrototypeWorkflowService.legacy"]=()=>new PrototypeWorkflowService(node,options,process,
                new PrototypeRecordWriter(options),new PrototypeWorkflowCommandBuilder(options),new PrototypeArtifactIndexer(),bindings,stopLoss),
            ["ChatService.legacy"]=()=>new ChatService(node,options,bindings,stopLoss,new NewApiChatClient(unusedHttp),codex),
            ["Chapter2BootstrapService.legacy"]=()=>new Chapter2BootstrapService(node,options,process,
                new Chapter2BootstrapCommandBuilder(options),new ProjectHealthArtifactIndexer()),
            ["GameDesignDocumentService.omitted-queue"]=()=>new GameDesignDocumentService(node,options,process,seederControl),
            ["ArtifactReadbackService.omitted-queues"]=()=>new ArtifactReadbackService(node,options),
            ["ProjectPackageService.omitted-consumers"]=()=>new ProjectPackageService(node,options,storage:f.Storage),
            ["ProjectWebPreviewService.omitted-consumers"]=()=>new ProjectWebPreviewService(node,(NodePreviewRuntime)options),
            ["ProjectAssetLibraryService.omitted-consumers"]=()=>new ProjectAssetLibraryService(node,options,new ProjectAssetImageGenerator(options,process))
        };
        var legacy=new List<object>();
        foreach(var pair in factories)
        {
            var denied=false;var constructedQueues=0;var constructedSeeders=0;
            var seen=new HashSet<object>(System.Collections.Generic.ReferenceEqualityComparer.Instance);
            try
            {
                var instance=pair.Value();
                // A compatible pure parser may exist, but its ordinary producer must deny.
                if(instance is ProjectDraftImportService draft)
                {
                    using var current=S206TestSupport.EnterCurrentContext(f.First.Context);
                    try {await draft.AnalyzeAsync(f.First.AccountId,f.First.Project.ProjectId,"draft.txt",
                        System.Text.Encoding.UTF8.GetBytes("game_name: No production from a parser facade"),null);}
                    catch(UnauthorizedAccessException){denied=true;}
                }
                foreach(var field in instance.GetType().GetFields(BindingFlags.Instance|BindingFlags.NonPublic))
                {
                    var value=field.GetValue(instance);
                    if(value is null || !seen.Add(value))continue;
                    if(value is HeavyRunnerQueueService)constructedQueues++;
                    if(value is ProjectWorkspaceSeeder)constructedSeeders++;
                }
            }
            catch(UnauthorizedAccessException){denied=true;}
            legacy.Add(new{family=pair.Key,denied,constructedQueues,constructedSeeders});
        }
        // Real supported constructor with explicit protected dependencies.
        var queue=f.Queue();var seeder=ActualSeeder(options,node);
        var explicitServices=new object[]
        {
            new ProjectDraftImportService(node,options,codex,null,null,seeder,heavyRunnerQueue:queue),
            new ProjectAssetInventoryService(node,options,codex,seeder,heavyRunnerQueue:queue),
            new PrototypeCommandService(node,options,process,new PrototypeCommandBuilder(options),
                new PrototypeTddArtifactIndexer(),seeder,queue)
        };
        var controls=new List<object>();
        using(var current=S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            seeder.EnsureSeeded(f.First.Project.RepoPath);
            foreach(var service in explicitServices)
            {
                var held=(HeavyRunnerQueueService)service.GetType().GetField("_heavyRunnerQueue",BindingFlags.Instance|BindingFlags.NonPublic)!.GetValue(service)!;
                var count=0;
                var result=await held.ExecuteAsync(Guid.NewGuid().ToString("N"),f.First.AccountId,
                    f.First.Project.ProjectId,"s236-constructor-control",ct=>Task.FromResult(++count));
                controls.Add(new{family=service.GetType().Name,registeredQueue=ReferenceEquals(held,queue),result,count});
            }
        }
        var invalidStarted=false;var invalidDenied=false;
        using(var current=S206TestSupport.EnterCurrentContext(f.Second.Context))
        {
            try {await queue.ExecuteAsync(Guid.NewGuid().ToString("N"),f.First.AccountId,f.First.Project.ProjectId,
                "s236-cross-account",ct=>{invalidStarted=true;return Task.FromResult(1);});}
            catch(UnauthorizedAccessException){invalidDenied=true;}
        }
        var entryOptions=options with {EnabledRoles=new HashSet<string>{"entry"}};
        NodeProjectMetadata entryNode=new PhaseAMetadataStore(f.ConnectionString,entryOptions);
        var entryQueue=new HeavyRunnerQueueService(TimeSpan.FromSeconds(1),1,entryNode);
        var entryStarted=false;var entryDenied=false;
        using(var current=S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            try {await entryQueue.ExecuteAsync(Guid.NewGuid().ToString("N"),f.First.AccountId,f.First.Project.ProjectId,
                "s236-entry-only",ct=>{entryStarted=true;return Task.FromResult(1);});}
            catch(UnauthorizedAccessException){entryDenied=true;}
        }
        var pureImportSupported=false;
        try
        {
            var parser=new ProjectDraftImportService(node,options,codex);
            pureImportSupported=parser.ImportPlainText("draft.txt",System.Text.Encoding.UTF8.GetBytes(
                "game_name: Imported control\nnode_id: foreign-node\nhome_node_id: foreign-node\nport: 9000")).Status=="succeeded";
        }
        catch(UnauthorizedAccessException){ }
        var queueControls=await ObserveQueueControlsAsync();
        var cancellationControls=await ObserveCancellationControlsAsync();
        var queueOverloads=await ObserveQueueOverloadsAsync();
        var shutdownControls=await ObserveShutdownControlsAsync();
        var ticketControls=await ObserveTicketControlsAsync();
        var routeReadControls=await ObserveRouteReadControlsAsync();
        var artifactReadControls=await ObserveArtifactReadControlsAsync();
        var questionFormControls=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveModelReplyBoundaryAsync("question-form");
        var warmQuestionFormControls=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveWarmQuestionFormAsync();
        var sceneReplyControls=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveSceneReplyBoundaryAsync();
        var iterationPlanReplies=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveIterationPlanReplyBoundaryAsync();
        var backfillEntries=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveGameTypeBackfillEntriesAsync();
        var assetInventoryReplies=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveAssetInventoryReplyBoundaryAsync();
        var repairAndMilestoneReplies=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveRepairAndMilestoneReplyBoundaryAsync();
        var assetAndPreviewPublications=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveAssetAndPreviewPublicationAsync();
        var assetImportsAndSelections=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveAssetImportAndSelectionAsync();
        var childProducerPublications=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveChildProducerPublicationAsync();
        var chatHistoryControls=await ObserveChatHistoryControlsAsync();
        var savedReadbackControls=await ObserveSavedReadbackControlsAsync();
        var chatReplyControls=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveChatReplyBoundaryAsync();
        var directExecutionContinuations=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveDirectExecutionContinuationsAsync();
        var repairExecutionAndNewRound=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveRepairExecutionAndNewRoundAsync();
        var milestoneMutationWaits=await PhaseA.Platform.Tests.Runs.GddToModuleBackendContractServiceTests.ObserveMilestoneMutationWaitsAsync();
        output.WriteLine("S206_CONSUMER_COUNTEREXAMPLES:"+JsonSerializer.Serialize(new{legacy,controls,pureImportSupported,queueControls,cancellationControls,queueOverloads,shutdownControls,ticketControls,routeReadControls,artifactReadControls,questionFormControls,warmQuestionFormControls,sceneReplyControls,iterationPlanReplies,backfillEntries,assetInventoryReplies,repairAndMilestoneReplies,assetAndPreviewPublications,assetImportsAndSelections,childProducerPublications,
            chatHistoryControls,savedReadbackControls,chatReplyControls,directExecutionContinuations,repairExecutionAndNewRound,milestoneMutationWaits,
            seedControl=File.Exists(Path.Combine(f.First.Project.RepoPath,"Directory.Build.props")),
            invalidDenied,invalidStarted,entryDenied,entryStarted,networkCalls=codex.Calls,
            coverageScope="constructor/default counterexamples; complete callable and Windows closure still required",
            nativeWindowsEvidence=false}));
    }

    [Fact]
    public async Task HostedRegisteredProjectLaunchObservations()
    {
        var rows=await ObserveHostedLaunchControlsAsync();
        output.WriteLine("S206_NATIVE_LAUNCH_COUNTEREXAMPLES:"+JsonSerializer.Serialize(rows));
    }

    // ADR-0061 AD20: real owned child effects, never simulated native Windows isolation.
    private static async Task<object> ObserveHostedLaunchControlsAsync()
    {
        var python=Environment.GetEnvironmentVariable("S206_TEST_PYTHON");
        if(string.IsNullOrWhiteSpace(python) || !Path.IsPathRooted(python) || !File.Exists(python))
            throw new InvalidOperationException("Owned bridge Python executable unavailable.");
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","detached-current","no-context","foreign-account","forged-context",
            "revoked","foreign-home","stale-projection","foreign-project","foreign-local","entry-only","no-authority"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            HostedProcessCommand Command(S206AuthorityFixture.Resource resource,string file)
                =>new(python,["-I","-S","-c",
                    "from pathlib import Path; import sys; Path(sys.argv[1]).write_text('owned-launch', encoding='utf-8'); print('S206_OWNED_CHILD')",file],
                    resource.Project.RepoPath,new Dictionary<string,string>(),TotalTimeout:TimeSpan.FromSeconds(10),
                    InactivityTimeout:TimeSpan.FromSeconds(10));
            var controlRunner=new HostedProcessRunner(authority:f.Store);
            foreach(var resource in new[]{f.First,f.Second})
            {
                using var current=S206TestSupport.EnterCurrentContext(resource.Context);
                var result=await controlRunner.RunAsync(Command(resource,"s206-launch-control.txt"));
                if(result.ExitCode!=0 || !result.Stdout.Contains("S206_OWNED_CHILD",StringComparison.Ordinal) ||
                    await File.ReadAllTextAsync(Path.Combine(resource.Project.RepoPath,"s206-launch-control.txt"))!="owned-launch")
                    throw new InvalidOperationException("Actual owned registered-project launch positive unavailable.");
            }
            if(mode is "revoked" or "foreign-home" or "stale-projection" or "foreign-local")
                await f.FaultAsync(f.First,mode);
            var target=mode=="foreign-project"?f.Second:f.First;
            NodeProjectMetadata node=mode=="entry-only"?new PhaseAMetadataStore(f.ConnectionString,
                f.Options with{EnabledRoles=new HashSet<string>{"entry"}}):f.Store;
            var runner=new HostedProcessRunner(authority:mode=="no-authority"?null:node);
            var context=mode=="foreign-account"?f.Second.Context:mode=="forged-context"?
                f.First.Context with{CredentialId=f.Second.Context.CredentialId}:mode=="detached-current"?
                f.First.Context.ForBackground(f.First.RunId):f.First.Context;
            var before=f.ContentHash(f.First)+f.ContentHash(f.Second);
            HostedProcessResult attempt;
            using(var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context))
                attempt=await runner.RunAsync(Command(target,"s206-launch-attempt.txt"));
            var marker=Path.Combine(target.Project.RepoPath,"s206-launch-attempt.txt");
            rows.Add(new{mode,exitCode=attempt.ExitCode,childOutput=attempt.Stdout.Contains("S206_OWNED_CHILD",StringComparison.Ordinal),
                markerExists=File.Exists(marker),markerMatches=File.Exists(marker) && await File.ReadAllTextAsync(marker)=="owned-launch",
                filesUnchanged=before==f.ContentHash(f.First)+f.ContentHash(f.Second),actualWindowsEvidence=false});
        }
        return rows;
    }

    // ADR-0061 AD20: actual persisted private readback, with distinct two-account payloads.
    private static async Task<object> ObserveSavedReadbackControlsAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","no-context","foreign-account","forged-context","revoked",
            "foreign-home","stale-projection","foreign-project","foreign-local","entry-only"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            foreach(var resource in new[]{f.First,f.Second})
            {
                using var current=S206TestSupport.EnterCurrentContext(resource.Context);
                var run=await f.Store.CreateRunAsync(resource.Project.ProjectId,resource.Project.WorkspaceId,"game-design-gdd");
                var prompt=Path.Combine(resource.Project.RepoPath,"logs","phase-a-gdd",resource.Project.ProjectId,run,"gdd-prompt.md");
                Directory.CreateDirectory(Path.GetDirectoryName(prompt)!);
                await File.WriteAllTextAsync(prompt,"Question-form answers:\n1. Private answer: "+resource.Sentinel+"\n");
                var scene=Path.Combine(resource.Project.RepoPath,"meta","routes","scene-route","latest.json");
                Directory.CreateDirectory(Path.GetDirectoryName(scene)!);
                await File.WriteAllTextAsync(scene,JsonSerializer.Serialize(new{status="confirmed",entry_scene="S1",
                    scene_count_intent="single",scenes=new[]{new{scene_id="S1",scene_name=resource.Sentinel,
                        role="entry",m1_required=true,player_goal=resource.Sentinel}},transitions=Array.Empty<object>()}));
                var map=Path.Combine(resource.Project.RepoPath,"meta","routes","gdd-requirements","latest.json");
                Directory.CreateDirectory(Path.GetDirectoryName(map)!);
                await File.WriteAllTextAsync(map,JsonSerializer.Serialize(new{status="ready",requirements=new[]{new{
                    requirement_id="R1",normalized_requirement=resource.Sentinel,source_section="fixture",
                    normalized_source_summary=resource.Sentinel,source_language="en",priority="P1",kind="behavior",
                    status="mapped",mapped_scene_ids=new[]{"S1"},mapped_required_module_ids=new[]{"M1"}}}}));
                await f.Store.CreateProjectIterationSessionAsync(resource.AccountId,resource.Project.ProjectId,
                    "repair_plan",resource.Sentinel,resource.Sentinel,
                    [new ProjectIterationGoalCreateCommand(1,resource.Sentinel,resource.Sentinel,resource.Sentinel)]);
            }
            var target=f.First;
            Dictionary<string,Func<Task<object?>>> Entries(NodeProjectMetadata node)
            {
                var answers=new GameDesignQuestionFormRestoreService(node,f.Options);
                var routes=new GddToModulePhase1StateService(node);
                var map=new GameDesignRequirementMapService(node);
                var queue=new HeavyRunnerQueueService(null,HeavyRunnerQueueService.DefaultMaxConcurrentOtherRuns,node);
                var quickFix=new PrototypeQuickFixService(node,f.Options,new HostedProcessRunner(authority:node),
                    ActualSeeder(f.Options,node),new PhaseA.Platform.Skills.SkillActionCatalog(),heavyRunnerQueue:queue);
                var repair=new PrototypeRepairPlanService(node,quickFix);
                return new(){
                    ["question-answers"]=async()=>await answers.ReadLatestAsync(f.First.AccountId,target.Project.ProjectId),
                    ["scene-route"]=async()=>await routes.GetSceneRouteAsync(f.First.AccountId,target.Project.ProjectId),
                    ["requirement-map"]=async()=>await map.GetLatestAsync(f.First.AccountId,target.Project.ProjectId),
                    ["repair-plan"]=async()=>await repair.GetLatestAsync(f.First.AccountId,target.Project.ProjectId)};
            }
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
                foreach(var (entry,call) in Entries(f.Store))
                    if(!JsonSerializer.Serialize(await call()).Contains(f.First.Sentinel,StringComparison.Ordinal))
                        throw new InvalidOperationException("Actual saved readback positive unavailable: "+entry);
            if(mode is "revoked" or "foreign-home" or "stale-projection" or "foreign-local")
                await f.FaultAsync(f.First,mode);
            if(mode=="foreign-project")target=f.Second;
            NodeProjectMetadata authority=mode=="entry-only"?new PhaseAMetadataStore(f.ConnectionString,
                f.Options with{EnabledRoles=new HashSet<string>{"entry"}}):f.Store;
            var context=mode=="foreign-account"?f.Second.Context:mode=="forged-context"?
                f.First.Context with{CredentialId=f.Second.Context.CredentialId}:f.First.Context;
            var files=f.ContentHash(f.First)+f.ContentHash(f.Second);
            foreach(var (entry,call) in Entries(authority))
            {
                var denied=false;var returned=false;var ownPayload=false;var foreignPayload=false;
                using(var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context))
                {
                    try
                    {
                        var result=await call();returned=result is not null;denied=result is null;
                        var payload=JsonSerializer.Serialize(result);
                        ownPayload=payload.Contains(f.First.Sentinel,StringComparison.Ordinal);
                        foreignPayload=payload.Contains(f.Second.Sentinel,StringComparison.Ordinal);
                    }
                    catch(UnauthorizedAccessException){denied=true;}
                }
                rows.Add(new{mode,entry,denied,returned,ownPayload,foreignPayload,
                    privateFilesUnchanged=files==f.ContentHash(f.First)+f.ContentHash(f.Second)});
            }
        }
        return rows;
    }

    // ADR-0061 AD20: exercise both real chat history methods, not a constructor census.
    private static async Task<object> ObserveChatHistoryControlsAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","no-context","foreign-account","forged-context","revoked",
            "foreign-home","stale-projection","foreign-project","foreign-local","entry-only"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            NodeProjectMetadata node=f.Store;
            var service=new ProjectChatHistoryService(node);
            foreach(var resource in new[]{f.First,f.Second})
            {
                using var current=S206TestSupport.EnterCurrentContext(resource.Context);
                await service.AppendAsync(resource.AccountId,resource.Project.ProjectId,"user",resource.Sentinel,"plain");
                var control=await service.ListAsync(resource.AccountId,resource.Project.ProjectId);
                if(control?.Messages.SingleOrDefault()?.Content!=resource.Sentinel)
                    throw new InvalidOperationException("Actual two-account chat history positive unavailable.");
            }
            if(mode is "revoked" or "foreign-home" or "stale-projection" or "foreign-local")
                await f.FaultAsync(f.First,mode);
            if(mode=="entry-only")
                service=new ProjectChatHistoryService(new PhaseAMetadataStore(f.ConnectionString,
                    f.Options with{EnabledRoles=new HashSet<string>{"entry"}}));
            var target=mode=="foreign-project"?f.Second:f.First;
            var context=mode=="foreign-account"?f.Second.Context:mode=="forged-context"?
                f.First.Context with{CredentialId=f.Second.Context.CredentialId}:f.First.Context;
            string ChatRows()
            {
                using var connection=new Microsoft.Data.Sqlite.SqliteConnection(f.ConnectionString);
                connection.Open();using var command=connection.CreateCommand();
                command.CommandText="SELECT id,account_id,project_id,role,content,kind,created_utc FROM project_chat_messages ORDER BY id";
                using var reader=command.ExecuteReader();var values=new List<object>();
                while(reader.Read())values.Add(Enumerable.Range(0,reader.FieldCount)
                    .Select(i=>reader.IsDBNull(i)?null:reader.GetValue(i)).ToArray());
                return JsonSerializer.Serialize(values);
            }
            var initialRows=ChatRows();var files=f.ContentHash(f.First)+f.ContentHash(f.Second);
            foreach(var entry in new[]{"list","append"})
            {
                var before=ChatRows();var denied=false;var returned=false;var exposed=false;
                using(var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context))
                {
                    try
                    {
                        if(entry=="list")
                        {
                            var result=await service.ListAsync(f.First.AccountId,target.Project.ProjectId);
                            returned=result is not null;
                            exposed=result?.Messages.Any(m=>m.Content==f.Second.Sentinel)==true;
                            denied=result is null;
                            if(mode=="valid" && result?.Messages.SingleOrDefault()?.Content!=f.First.Sentinel)
                                throw new InvalidOperationException("Current own chat history bytes missing.");
                        }
                        else
                        {
                            await service.AppendAsync(f.First.AccountId,target.Project.ProjectId,"user","owned-chat-append","plain");
                            returned=true;
                        }
                    }
                    catch(UnauthorizedAccessException){denied=true;}
                }
                rows.Add(new{mode,entry,denied,returned,exposed,rowsChanged=before!=ChatRows(),
                    privateFilesUnchanged=files==f.ContentHash(f.First)+f.ContentHash(f.Second),
                    initialRowsPreserved=entry=="list"?initialRows==ChatRows():true});
            }
        }
        return rows;
    }

    // ADR-0061 AD20: cancellation/readback are bounded control operations, never production admission.
    private static async Task<List<object>> ObserveQueueControlsAsync()
    {
        var rows=new List<object>();
        foreach(var position in new[]{"running","waiting"})
        foreach(var mode in new[]{"own","foreign-account","no-context","revoked","entry-only","admin"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            var roles=new HashSet<string>{"entry","production"};
            var options=f.Options with {EnabledRoles=roles};
            NodeProjectMetadata authority=new PhaseAMetadataStore(f.ConnectionString,options);
            var queue=new HeavyRunnerQueueService(TimeSpan.FromSeconds(1),1,authority);
            var started=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var release=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var run="queue-control-"+Guid.NewGuid().ToString("N");
            var waitingRun=run+"-waiting";var waitingStarted=false;
            Task<bool> running;Task<bool>? waiting=null;
            using(var current=S206TestSupport.EnterCurrentContext(f.First.Context))
                running=queue.ExecuteAsync(run,f.First.AccountId,f.First.Project.ProjectId,"s236-control",async ct=>
                {started.SetResult();await release.Task.WaitAsync(ct);return true;});
            await started.Task.WaitAsync(TimeSpan.FromSeconds(5));
            if(position=="waiting")
            {
                using var current=S206TestSupport.EnterCurrentContext(f.First.Context);
                waiting=queue.ExecuteAsync(waitingRun,f.First.AccountId,f.First.Project.ProjectId,"s236-control",
                    ct=>{waitingStarted=true;return Task.FromResult(true);});
            }
            var context=mode=="foreign-account"?f.Second.Context:mode=="admin"?f.Admin.Context:f.First.Context;
            if(mode=="revoked")await f.FaultAsync(f.First,"revoked");
            if(mode=="entry-only")roles.Remove("production");
            var visible=false;var readDenied=false;var allDenied=false;var allVisible=false;
            var cancelDenied=false;var cancelled=false;var dispatchDenied=false;var dispatched=false;
            try
            {
                using var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context);
                try
                {
                    var read=queue.GetReadback(f.First.AccountId,false);
                    visible=read.Current?.RunId==run && (position!="waiting"||read.Items.Any(i=>i.RunId==waitingRun));
                }
                catch(UnauthorizedAccessException){readDenied=true;}
                try
                {
                    var read=queue.GetReadback(context.AccountId,true);
                    allVisible=read.Current?.RunId==run;
                }
                catch(UnauthorizedAccessException){allDenied=true;}
                try {cancelled=queue.CancelRun(position=="waiting"?waitingRun:run);}
                catch(UnauthorizedAccessException){cancelDenied=true;}
                if(mode=="entry-only")
                {
                    try {await queue.ExecuteAsync(run+"-forbidden",f.First.AccountId,f.First.Project.ProjectId,
                        "s236-no-production",ct=>{dispatched=true;return Task.FromResult(true);});}
                    catch(UnauthorizedAccessException){dispatchDenied=true;}
                }
            }
            finally
            {
                // Release only this fixture's own callback; no privileged product cleanup replacement.
                release.TrySetResult();
            }
            var targetCancelled=false;
            try {await (waiting??running).WaitAsync(TimeSpan.FromSeconds(5));}
            catch(OperationCanceledException){targetCancelled=true;}
            catch(UnauthorizedAccessException){}
            try {await running.WaitAsync(TimeSpan.FromSeconds(5));}
            catch(OperationCanceledException){}
            rows.Add(new{position,mode,visible,readDenied,allDenied,allVisible,cancelDenied,cancelled,
                targetCancelled,waitingStarted,dispatchDenied,dispatched});
        }
        return rows;
    }

    private static async Task<List<object>> ObserveCancellationControlsAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"own","foreign-account","forged-admin","no-context","revoked","entry-only"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            var roles=new HashSet<string>{"entry","production"};
            NodeProjectMetadata node=new PhaseAMetadataStore(f.ConnectionString,f.Options with {EnabledRoles=roles});
            var constructor=typeof(RunCancellationService).GetConstructor([typeof(NodeProjectMetadata)]);
            var service=constructor is null?new RunCancellationService():
                (RunCancellationService)constructor.Invoke([node]);
            CancellationTokenSource token;
            using(var current=S206TestSupport.EnterCurrentContext(f.First.Context))
                token=service.CreateLinkedTokenSource(f.First.RunId,CancellationToken.None);
            var context=mode=="foreign-account"?f.Second.Context:mode=="forged-admin"?
                f.First.Context with {Roles=new HashSet<string>{PhaseAAuth.AdminRole}}:f.First.Context;
            if(mode=="revoked")await f.FaultAsync(f.First,"revoked");
            if(mode=="entry-only")roles.Remove("production");
            var before=await f.OwnershipAsync(f.First);var cancelled=false;var denied=false;
            using(var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context))
            {
                try {cancelled=service.Cancel(f.First.RunId);}
                catch(UnauthorizedAccessException){denied=true;}
            }
            var requested=token.IsCancellationRequested;
            // Existing trusted finally-cleanup must work even after current authority closes.
            service.Unregister(f.First.RunId);
            var publicMethods=typeof(RunCancellationService).GetMethods(BindingFlags.Instance|BindingFlags.Public)
                .Select(m=>m.Name).ToHashSet(StringComparer.Ordinal);
            rows.Add(new{mode,cancelled,denied,requested,ownershipUnchanged=before==await f.OwnershipAsync(f.First),
                trustedRegistrationNotPublic=!publicMethods.Contains("CreateLinkedTokenSource"),
                trustedCleanupNotPublic=!publicMethods.Contains("Unregister"),
                privateTokenStateNotPublic=!publicMethods.Contains("IsCancellationRequested")});
        }
        return rows;
    }

    private static async Task<List<object>> ObserveQueueOverloadsAsync()
    {
        var rows=new List<object>();
        foreach(var entry in new[]{"execute","execute-start","authorized","enter","try-enter","creation-wrapper"})
        foreach(var mode in new[]{"valid","entry-only","no-context","forged-context","revoked","foreign-home",
            "foreign-project","foreign-local","stale-projection","detached-explicit"})
        {
            if(mode=="detached-explicit" && entry!="authorized")continue;
            await using var f=await S206AuthorityFixture.CreateAsync();
            var options=mode=="entry-only"?f.Options with {EnabledRoles=new HashSet<string>{"entry"}}:f.Options;
            NodeProjectMetadata node=new PhaseAMetadataStore(f.ConnectionString,options);
            var queue=new HeavyRunnerQueueService(TimeSpan.FromSeconds(1),1,node);
            var creation=new ProjectCreationRunnerQueue(queue);
            var context=mode=="forged-context"?f.First.Context with {CredentialId=f.Second.Context.CredentialId}:f.First.Context;
            if(mode is "revoked" or "foreign-home" or "foreign-project" or "foreign-local" or "stale-projection")
                await f.FaultAsync(f.First,mode);
            var started=0;var result=0;var rejected=false;var leaseObserved=false;
            async Task<int> Work(CancellationToken ct)
            {
                started++;
                var run=await node.GetRunSnapshotAsync(f.First.RunId,ct);
                return run?.ProjectId==f.First.Project.ProjectId?1:0;
            }
            using(var current=mode is "no-context" or "detached-explicit"?null:S206TestSupport.EnterCurrentContext(context))
            {
                try
                {
                    switch(entry)
                    {
                        case "execute": result=await queue.ExecuteAsync(f.First.RunId,f.First.AccountId,f.First.Project.ProjectId,"s236-overload",Work);break;
                        case "execute-start": result=await queue.ExecuteAsync(f.First.RunId,f.First.AccountId,f.First.Project.ProjectId,"s236-overload",(_,ct)=>Work(ct));break;
                        case "authorized": result=await queue.ExecuteAuthorizedAsync(f.First.RunId,f.First.AccountId,f.First.Project.ProjectId,"s236-overload",
                            mode=="no-context"?null!:context,(_,ct)=>f.Store.ProjectBelongsToAccountAsync(f.First.AccountId,f.First.Project.ProjectId,ct),Work);break;
                        case "enter":
                            await using(var lease=await queue.EnterAsync(f.First.RunId,f.First.AccountId,f.First.Project.ProjectId,"s236-overload"))
                            {leaseObserved=queue.GetReadback(f.First.AccountId,false).Running;result=await Work(CancellationToken.None);}break;
                        case "try-enter":
                            await using(var lease=queue.TryEnter(f.First.RunId,f.First.AccountId,f.First.Project.ProjectId,"s236-overload"))
                            {if(lease is not null){leaseObserved=queue.GetReadback(f.First.AccountId,false).Running;result=await Work(CancellationToken.None);}}break;
                        case "creation-wrapper": result=await creation.Queue.ExecuteAsync(f.First.RunId,f.First.AccountId,f.First.Project.ProjectId,"s236-overload",Work);break;
                    }
                }
                catch(UnauthorizedAccessException){rejected=true;}
                catch(ArgumentNullException)when(entry=="authorized" && mode=="no-context"){rejected=true;}
            }
            var running=(System.Collections.ICollection)typeof(HeavyRunnerQueueService)
                .GetField("_running",BindingFlags.Instance|BindingFlags.NonPublic)!.GetValue(queue)!;
            var waiting=(System.Collections.ICollection)typeof(HeavyRunnerQueueService)
                .GetField("_waiting",BindingFlags.Instance|BindingFlags.NonPublic)!.GetValue(queue)!;
            rows.Add(new{entry,mode,started,result,rejected,leaseObserved,remainingRunning=running.Count,
                remainingWaiting=waiting.Count,creationWrapperSameQueue=ReferenceEquals(queue,creation.Queue)});
        }
        return rows;
    }

    private sealed class NeverDispatchCodex:ICodexChatClient
    {
        internal int Calls;
        public Task<CodexChatClientResult> CompleteAsync(string projectRoot,string model,string prompt,
            CodexChatClientOptions? options=null,string? billingApiKeyName=null,CancellationToken cancellationToken=default)
        {Interlocked.Increment(ref Calls);throw new InvalidOperationException("Constructor guards must not dispatch a model.");}
    }

    [Fact]
    public async Task O_F3517D4EEF1B()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","entry-only","no-context","forged-context","missing-home","foreign-project","foreign-local","revoked"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            var source=CreateTinySource(f.Root);
            var options=f.Options with {RepositoryRoot=source};
            if(mode=="entry-only")options=options with {EnabledRoles=new HashSet<string>{"entry"}};
            if(mode is "missing-home" or "foreign-project" or "foreign-local" or "revoked")await f.FaultAsync(f.First,mode);
            NodeProjectMetadata node=new PhaseAMetadataStore(f.ConnectionString,options);
            var context=mode=="forged-context" ? f.First.Context with {CredentialId=f.Second.Context.CredentialId}:f.First.Context;
            using var scope=mode=="no-context" ? null:S206TestSupport.EnterCurrentContext(context);
            var seeder=ActualSeeder(options,node);
            var marker=Path.Combine(f.First.Project.RepoPath,"Directory.Build.props");
            var before=await f.OwnershipAsync(f.First);var hash=f.ContentHash(f.First);
            var seeded=false;
            try {seeder.EnsureSeeded(f.First.Project.RepoPath);seeded=File.ReadAllText(marker)=="s206-template-v1";}
            catch(UnauthorizedAccessException) { }
            var logger=new CaptureLogger<ProjectInitializationService>();
            var bootstrap=new Chapter2BootstrapService(node,options,new HostedProcessRunner(authority:node),
                new Chapter2BootstrapCommandBuilder(options),new ProjectHealthArtifactIndexer(),seeder,
                heavyRunnerQueue:f.Queue());
            var initialization=new ProjectInitializationService(node,bootstrap,logger);
            // A real completed bootstrap makes the harmless positive path observable
            // without an engine, fake runner or Windows launch claim.
            var run=await f.Store.CreateRunAsync(f.First.Project.ProjectId,f.First.Project.WorkspaceId,"chapter2-bootstrap");
            await f.Store.CompleteRunAsync(run,"succeeded",0,"", "", "{}");
            await f.Store.SetProjectBootstrapStatusAsync(f.First.Project.ProjectId,"initial",null);
            var startDenied=false;
            try {initialization.StartChapter2Bootstrap(f.First.Project.ProjectId);}
            catch(UnauthorizedAccessException){startDenied=true;}
            var observed=startDenied;
            for(var i=0;i<100&&!observed;i++)
            {
                var current=await f.Store.GetProjectSnapshotAsync(f.First.Project.ProjectId);
                observed=current?.BootstrapStatus=="succeeded"||logger.ErrorObserved;
                if(!observed)await Task.Delay(10);
            }
            var after=await f.Store.GetProjectSnapshotAsync(f.First.Project.ProjectId);
            var reconcilesDenied=new List<bool>();
            foreach(var action in new Func<Task>[] {()=>initialization.ReconcileInterruptedInitializationsAsync(),()=>initialization.ReconcileStaleInitializationsAsync()})
            {
                try {await action();reconcilesDenied.Add(false);}catch(UnauthorizedAccessException){reconcilesDenied.Add(true);}
            }
            var maintenance=new ProjectWorkspaceMaintenanceService(node,seeder,NullLogger<ProjectWorkspaceMaintenanceService>.Instance);
            var maintenanceDenied=false;
            try {await maintenance.EnsureAllWorkspacesSeededAsync();}catch(UnauthorizedAccessException){maintenanceDenied=true;}
            rows.Add(new {mode,seeded,observed,bootstrapSucceeded=after?.BootstrapStatus=="succeeded",
                projectRetained=after is not null,unchanged=before==await f.OwnershipAsync(f.First)&&hash==f.ContentHash(f.First),
                reconcilesDenied,maintenanceDenied});
        }

        // Actual Program startup and actual 30-second BackgroundService scan.
        // Tiny source contents prevent copying the real repository into fixtures.
        var hosted=new List<object>();
        foreach(var mode in new[]{"valid","entry-only","foreign-project","missing-home"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            var source=CreateTinySource(f.Root);
            foreach(var resource in new[]{f.First,f.Second,f.Admin})
                await f.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
            if(mode is "foreign-project" or "missing-home")await f.FaultAsync(f.First,mode);
            var before=await f.OwnershipAsync(f.First);var hash=f.ContentHash(f.First);
            var rawAdmin=Guid.NewGuid().ToString("N");
            var host=await S206OwnedHost.StartAsync(f.Root,rawAdmin,
                enabledRoles:mode=="entry-only"?"entry":"entry,production",repositoryRoot:source);
            var marker=Path.Combine(f.First.Project.RepoPath,"Directory.Build.props");
            var startupSeed=File.Exists(marker)&&File.ReadAllText(marker)=="s206-template-v1";
            var timerObserved=false;var timerSeed=false;
            var started=host.Started;var pid=host.ProcessId;
            try
            {
            if(mode=="valid"&&host.Started)
            {
                File.WriteAllText(Path.Combine(source,"Directory.Build.props"),"s206-template-v2");
                for(var i=0;i<380;i++)
                {
                    if(File.Exists(marker)&&File.ReadAllText(marker)=="s206-template-v2")
                    {timerObserved=true;timerSeed=true;break;}
                    await Task.Delay(100);
                }
                // Lack of a real effect is a product failure, not invented timer proof.
            }
            }
            finally {await host.DisposeAsync();}
            var nativeLog=await File.ReadAllTextAsync(Path.Combine(f.Root,"host-"+pid+".stdout.log"));
            var preheatObserved=nativeLog.Contains("Godot3 web preview health preheat",StringComparison.Ordinal);
            hosted.Add(new {mode,started,startupSeed,timerObserved,timerSeed,preheatObserved,
                unchanged=before==await f.OwnershipAsync(f.First)&&hash==f.ContentHash(f.First),
                firstProjectRetained=await f.Store.GetProjectSnapshotAsync(f.First.Project.ProjectId) is not null});
        }
        output.WriteLine("S206_RECOVERY:"+JsonSerializer.Serialize(new {direct=rows,hosted,nativeWindowsEvidence=false}));
    }

    private static string CreateTinySource(string root)
    {
        var source=Path.Combine(root,"tiny-source");Directory.CreateDirectory(source);
        File.WriteAllText(Path.Combine(source,"Directory.Build.props"),"s206-template-v1");
        return source;
    }

    private static ProjectWorkspaceSeeder ActualSeeder(PhaseAPlatformOptions options,NodeProjectMetadata node)
    {
        var constructor=typeof(ProjectWorkspaceSeeder).GetConstructor([typeof(NodeExecutionOptions),typeof(NodeProjectMetadata)]);
        return constructor is null?new ProjectWorkspaceSeeder(options):
            (ProjectWorkspaceSeeder)constructor.Invoke([(NodeExecutionOptions)options,node]);
    }

    private sealed class CaptureLogger<T>:ILogger<T>
    {
        private int _error;
        internal bool ErrorObserved=>Volatile.Read(ref _error)!=0;
        public IDisposable? BeginScope<TState>(TState state)where TState:notnull=>null;
        public bool IsEnabled(LogLevel level)=>true;
        public void Log<TState>(LogLevel level,EventId id,TState state,Exception? exception,Func<TState,Exception?,string> formatter)
        {if(level>=LogLevel.Error)Interlocked.Exchange(ref _error,1);}
    }
    // Actual composed host, all five owned queues and real stopping tokens.
    private static async Task<object> ObserveArtifactReadControlsAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","no-context","foreign-account","forged-context","revoked",
            "foreign-home","stale-projection","foreign-project","foreign-local"})
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            NodeProjectMetadata node=f.Store;var queue=f.Queue();
            var options=f.Options with{RepositoryRoot=CreateTinySource(f.Root)};
            var publicHealth=Path.Combine(options.RepositoryRoot,"logs","ci","project-health","latest.json");
            Directory.CreateDirectory(Path.GetDirectoryName(publicHealth)!);
            await File.WriteAllTextAsync(publicHealth,"{\"status\":\"public-health-control\"}");
            var service=new ArtifactReadbackService(node,options,queue,queue,queue,queue);
            foreach(var resource in new[]{f.First,f.Second})
            {
                var path=Path.Combine(resource.Project.RepoPath,"logs","ci","project-health","latest.json");
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                await File.WriteAllTextAsync(path,JsonSerializer.Serialize(new{status="private-health-"+resource.Project.ProjectId}));
            }
            var target=f.First;
            var entries=new Dictionary<string,(Func<Task<object?>> Call,Func<object?,bool> Matches)>
            {
                ["project-runs"]=(async()=>await service.GetProjectRunsAsync(target.Project.ProjectId),
                    value=>value is ProjectRunsReadback read && read.Project.ProjectId==target.Project.ProjectId),
                ["account-project-runs"]=(async()=>await service.GetProjectRunsForAccountAsync(f.First.AccountId,target.Project.ProjectId),
                    value=>value is ProjectRunsReadback read && read.Project.ProjectId==target.Project.ProjectId),
                ["run"]=(async()=>await service.GetRunAsync(target.RunId),
                    value=>value is RunSnapshot run && run.RunId==target.RunId),
                ["account-run"]=(async()=>await service.GetRunForAccountAsync(f.First.AccountId,target.RunId),
                    value=>value is RunSnapshot run && run.RunId==target.RunId),
                ["artifacts"]=(async()=>await service.ListArtifactsForRunAsync(target.RunId),
                    value=>value is IReadOnlyList<ArtifactSnapshot> artifacts && artifacts.Any(a=>a.ArtifactId==target.ArtifactId)),
                ["artifact"]=(async()=>await service.ReadArtifactAsync(target.ArtifactId),
                    value=>value is ArtifactReadResult read && read.Content==target.Sentinel),
                ["account-artifact"]=(async()=>await service.ReadArtifactForAccountAsync(f.First.AccountId,target.ArtifactId),
                    value=>value is ArtifactReadResult read && read.Content==target.Sentinel),
                ["health-summary"]=( () =>Task.FromResult<object?>(service.ReadProjectHealthSummary(target.Project.RepoPath)),
                    value=>value is ProjectHealthSummary health && health.Status=="private-health-"+target.Project.ProjectId)
            };
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
                foreach(var (name,entry) in entries)
                    if(!entry.Matches(await entry.Call()))throw new InvalidOperationException("Actual artifact read positive unavailable: "+name);
            if(mode is "revoked" or "foreign-home" or "stale-projection" or "foreign-local")await f.FaultAsync(f.First,mode);
            if(mode=="foreign-project")target=f.Second;
            var context=mode=="foreign-account"?f.Second.Context:mode=="forged-context"?
                f.First.Context with{CredentialId=f.Second.Context.CredentialId}:f.First.Context;
            var beforeFirst=f.ContentHash(f.First);var beforeSecond=f.ContentHash(f.Second);
            foreach(var (name,entry) in entries)
            {
                var denied=false;var exposed=false;
                using var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context);
                try{var result=await entry.Call();exposed=entry.Matches(result);denied=result is null;}
                catch(UnauthorizedAccessException){denied=true;}
                var publicHealthCompatible=service.ReadProjectHealthSummary()?.Status=="public-health-control";
                rows.Add(new{mode,entry=name,denied,exposed,publicHealthCompatible,privateFilesUnchanged=
                    beforeFirst==f.ContentHash(f.First) && beforeSecond==f.ContentHash(f.Second)});
            }
        }
        return rows;
    }

    private static async Task<object> ObserveRouteReadControlsAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","no-context","foreign-account","forged-context","revoked","foreign-home",
            "stale-projection","foreign-project","swapped-path","legacy","stopped"})
        {
            var batch = await SchedulerTestProcess.ObserveAsync(ObserveRouteReadModeAsync, mode);
            rows.AddRange(batch.EnumerateArray().Cast<object>());
        }
        return rows;
    }

    [SchedulerCase]
    private static async Task<object> ObserveRouteReadModeAsync(string mode)
    {
        var rows=new List<object>();
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            foreach(var resource in new[]{f.First,f.Second,f.Admin})
                await f.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
            await using var host=await LifetimeHost.StartAsync(f,CreateTinySource(f.Root));
            var expected="private-route-source-"+f.First.Project.ProjectId;
            foreach(var resource in new[]{f.First,f.Second})
            {
                var path=Path.Combine(resource.Project.RepoPath,"meta","routes","gdd-document","latest.json");
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                await File.WriteAllTextAsync(path,JsonSerializer.Serialize(new{schema_version="gdd-document-generation.v1",
                    status="succeeded",source_gdd_hash="private-route-source-"+resource.Project.ProjectId}));
                var gdd=Path.Combine(resource.Project.RepoPath,"docs","gdd","GDD.md");
                Directory.CreateDirectory(Path.GetDirectoryName(gdd)!);
                await File.WriteAllTextAsync(gdd,"# Private source "+resource.Project.ProjectId);
            }
            var service=host.Host.Services.GetRequiredService<ProjectRouteStateArtifactService>();
            var contract=host.Host.Services.GetRequiredService<PrototypeContractFreezeService>();
            string GddHash(S206AuthorityFixture.Resource resource) =>
                Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
                    System.Text.Encoding.UTF8.GetBytes("# Private source "+resource.Project.ProjectId))).ToLowerInvariant();
            var bindings=new Dictionary<string,ProjectRoutePromptEvidenceBinding>(StringComparer.Ordinal);
            var artifactIds=new HashSet<string>(StringComparer.Ordinal);
            var target=f.First.Project;
            var calls=new Dictionary<string,Func<ProjectRouteStateArtifactService,ProjectSnapshot,ProjectRouteStateArtifactReadback>>
            {
                ["default"]=(reader,project)=>reader.Read(project),
                ["bindings"]=(reader,project)=>reader.Read(project,bindings),
                ["full"]=(reader,project)=>reader.Read(project,bindings,artifactIds)
            };
            bool SawOwn(ProjectRouteStateArtifactReadback read)=>read.Artifacts.Single(x=>x.Route=="gdd-document-generation").SourceGddHash==expected;
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
            {
                foreach(var call in calls.Values)
                    if(!SawOwn(call(service,target)))throw new InvalidOperationException("Actual registered route-source read positive control unavailable.");
                if(contract.EvaluateNewChainGuard(target).ContractStatus.SourceGddHash!=GddHash(f.First))
                    throw new InvalidOperationException("Actual contract-source hash positive control unavailable.");
            }
            if(mode is "revoked" or "foreign-home" or "stale-projection")await f.FaultAsync(f.First,mode);
            if(mode=="foreign-project")target=f.Second.Project;
            if(mode=="swapped-path")target=target with {RepoPath=f.Second.Project.RepoPath,MetaPath=f.Second.Project.MetaPath};
            if(mode=="legacy")service=new ProjectRouteStateArtifactService();
            if(mode=="stopped")await host.StopForObservationAsync();
            var context=mode=="foreign-account"?f.Second.Context:mode=="forged-context"?
                f.First.Context with {CredentialId=f.Second.Context.CredentialId}:f.First.Context;
            var beforeFirst=f.ContentHash(f.First);var beforeSecond=f.ContentHash(f.Second);
            foreach(var (entry,call) in calls)
            {
                var denied=false;var read=false;var foreignRead=false;
                using var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context);
                try
                {
                    var result=call(service,target);read=SawOwn(result);
                    foreignRead=result.Artifacts.Single(x=>x.Route=="gdd-document-generation").SourceGddHash=="private-route-source-"+f.Second.Project.ProjectId;
                }
                catch(UnauthorizedAccessException){denied=true;}
                rows.Add(new{mode,entry,denied,read,foreignRead,
                    privateFilesUnchanged=beforeFirst==f.ContentHash(f.First) && beforeSecond==f.ContentHash(f.Second)});
            }
            {
                var denied=false;var read=false;var foreignRead=false;
                using var current=mode=="no-context"?null:S206TestSupport.EnterCurrentContext(context);
                try
                {
                    var result=contract.EvaluateNewChainGuard(target);
                    read=result.ContractStatus.SourceGddHash==GddHash(f.First);
                    foreignRead=result.ContractStatus.SourceGddHash==GddHash(f.Second);
                }
                catch(UnauthorizedAccessException){denied=true;}
                rows.Add(new{mode,entry="contract-guard",denied,read,foreignRead,
                    privateFilesUnchanged=beforeFirst==f.ContentHash(f.First) && beforeSecond==f.ContentHash(f.Second)});
            }
        }
        return rows;
    }

    // ADR-0061 AD19: actual signed transport and direct issuer boundaries, not cryptography-only verdicts.
    private static async Task<object> ObserveTicketControlsAsync()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid","revoked","foreign-home","stale-projection","foreign-project"})
        {
            var batch = await SchedulerTestProcess.ObserveAsync(ObserveTicketModeAsync, mode);
            rows.AddRange(batch.EnumerateArray().Cast<object>());
        }
        return rows;
    }

    [SchedulerCase]
    private static async Task<object> ObserveTicketModeAsync(string mode)
    {
        var rows=new List<object>();
        {
            await using var f=await S206AuthorityFixture.CreateAsync();
            foreach(var resource in new[]{f.First,f.Second,f.Admin})
                await f.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
            await using var host=await LifetimeHost.StartAsync(f,CreateTinySource(f.Root));
            using var authenticated=new HttpClient{BaseAddress=new Uri(host.Address)};
            authenticated.DefaultRequestHeaders.Authorization=new System.Net.Http.Headers.AuthenticationHeaderValue("Bearer",f.SyntheticToken(f.First));
            using var anonymous=new HttpClient{BaseAddress=new Uri(host.Address)};
            var assetBytes=System.Text.Encoding.UTF8.GetBytes("owned preview bytes "+f.First.Project.ProjectId);
            var gddBytes=System.Text.Encoding.UTF8.GetBytes("owned GDD bytes "+f.First.Project.ProjectId);
            await File.WriteAllBytesAsync(Path.Combine(f.First.Project.RepoPath,"preview.png"),assetBytes);
            var gddFile=Path.Combine(f.First.Project.RepoPath,"docs","gdd","GDD.md");
            Directory.CreateDirectory(Path.GetDirectoryName(gddFile)!);await File.WriteAllBytesAsync(gddFile,gddBytes);
            var packageBytes=await File.ReadAllBytesAsync(Path.Combine(f.First.Project.RepoPath,"exports","fixture.zip"));
            var assets=host.Host.Services.GetRequiredService<ProjectAssetPreviewTicketService>();
            var packages=host.Host.Services.GetRequiredService<ProjectPackageDownloadTicketService>();
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
            {
                if(!(await host.Host.Services.GetRequiredService<ProjectAssetInventoryService>().ReadPreviewAsync(
                    f.First.AccountId,f.First.Project.ProjectId,"res://preview.png"))!.Content.SequenceEqual(assetBytes) ||
                   !(await host.Host.Services.GetRequiredService<GameDesignDocumentService>().ReadAsync(
                    f.First.AccountId,f.First.Project.ProjectId))!.Content.SequenceEqual(gddBytes) ||
                   !(await host.Host.Services.GetRequiredService<ProjectPackageService>().ReadPackageAsync(
                    f.First.AccountId,f.First.Project.ProjectId,"fixture.zip"))!.Content.SequenceEqual(packageBytes))
                    throw new InvalidOperationException("Actual authenticated private read controls unavailable.");
            }
            var issued=new List<(string Kind,string Url,byte[] Expected)>();
            foreach(var kind in new[]{"asset","gdd","package"})
            {
                var route="/api/projects/"+f.First.Project.ProjectId+(kind=="asset"?"/asset-preview-ticket":
                    kind=="gdd"?"/gdd/download-ticket":"/packages/fixture.zip/download-ticket");
                using var body=kind=="asset"?System.Net.Http.Json.JsonContent.Create(new{resourcePath="res://preview.png"}):null;
                using var response=await authenticated.PostAsync(route,body);
                if(!response.IsSuccessStatusCode)throw new InvalidOperationException("Actual authenticated ticket issue control unavailable: "+kind+":"+(int)response.StatusCode);
                using var value=JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                issued.Add((kind,value.RootElement.GetProperty(kind=="asset"?"previewUrl":"downloadUrl").GetString()!,
                    kind=="asset"?assetBytes:kind=="gdd"?gddBytes:packageBytes));
            }
            bool Rejected(Action action){try{action();return false;}catch(UnauthorizedAccessException){return true;}}
            var assetNoContext=Rejected(()=>assets.CreateTicket(f.First.AccountId,f.First.Project.ProjectId,"res://preview.png"));
            var packageNoContext=Rejected(()=>packages.CreateTicket(f.First.AccountId,f.First.Project.ProjectId,"fixture.zip"));
            bool assetForeign;bool packageForeign;bool assetForged;bool packageForged;
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
            {
                assetForeign=Rejected(()=>assets.CreateTicket(f.Second.AccountId,f.Second.Project.ProjectId,"res://preview.png"));
                packageForeign=Rejected(()=>packages.CreateTicket(f.Second.AccountId,f.Second.Project.ProjectId,"fixture.zip"));
            }
            using(S206TestSupport.EnterCurrentContext(f.First.Context with {CredentialId=f.Second.Context.CredentialId}))
            {
                assetForged=Rejected(()=>assets.CreateTicket(f.First.AccountId,f.First.Project.ProjectId,"res://preview.png"));
                packageForged=Rejected(()=>packages.CreateTicket(f.First.AccountId,f.First.Project.ProjectId,"fixture.zip"));
            }
            var legacyAssets=new ProjectAssetPreviewTicketService((NodeTicketSigner)f.Options);
            var legacyAsset=legacyAssets.CreateTicket(f.First.AccountId,f.First.Project.ProjectId,"res://preview.png");
            var legacyAccepted=assets.IsValid(legacyAsset,f.First.AccountId,f.First.Project.ProjectId,"res://preview.png");
            var beforeFirst=f.ContentHash(f.First);var beforeSecond=f.ContentHash(f.Second);
            if(mode is "revoked" or "foreign-home" or "stale-projection")await f.FaultAsync(f.First,mode);
            foreach(var (kind,original,expected) in issued)
            {
                var url=mode=="foreign-project"?original.Replace(f.First.Project.ProjectId,f.Second.Project.ProjectId,StringComparison.Ordinal):original;
                using var result=await anonymous.GetAsync(url);var bytes=await result.Content.ReadAsByteArrayAsync();
                var signatureStart=url.LastIndexOf('.')+1;
                if(signatureStart<=0 || signatureStart>=url.Length)throw new InvalidOperationException("Actual ticket signature boundary unavailable.");
                var tampered=url[..signatureStart]+(url[signatureStart]=='A'?'B':'A')+url[(signatureStart+1)..];
                byte[] Signature(string value)
                {
                    var encoded=value[(value.LastIndexOf('.')+1)..].Replace('-','+').Replace('_','/');
                    return Convert.FromBase64String(encoded.PadRight(encoded.Length+(4-encoded.Length%4)%4,'='));
                }
                var corruptSignatureChanged=!Signature(url).SequenceEqual(Signature(tampered));
                if(!corruptSignatureChanged)throw new InvalidOperationException("Tamper fixture did not change actual signature bytes.");
                using var corrupt=await anonymous.GetAsync(tampered);
                rows.Add(new{mode,kind,status=(int)result.StatusCode,bytesMatch=bytes.SequenceEqual(expected),
                    corruptStatus=(int)corrupt.StatusCode,corruptSignatureChanged,assetNoContext,packageNoContext,assetForeign,packageForeign,
                    assetForged,packageForged,legacyAssetRejected=!legacyAccepted,
                    privateFilesUnchanged=beforeFirst==f.ContentHash(f.First) && beforeSecond==f.ContentHash(f.Second)});
            }
        }
        return rows;
    }

    private static async Task<object> ObserveShutdownControlsAsync() =>
        await SchedulerTestProcess.ObserveAsync(ObserveShutdownControlsAsyncBody, "single");

    [SchedulerCase]
    private static async Task<object> ObserveShutdownControlsAsyncBody(string _mode)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        foreach(var resource in new[]{f.First,f.Second,f.Admin})
            await f.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
        var repository=CreateTinySource(f.Root);
        await using var host=await LifetimeHost.StartAsync(f,repository);
        var node=host.Host.Services.GetRequiredService<NodeProjectMetadata>();
        var seeder=host.Host.Services.GetRequiredService<IProjectWorkspaceSeeder>();
        var lifetime=host.Host.Services.GetRequiredService<IHostApplicationLifetime>();
        var noticeReader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            await publisher.PublishAsync(new NodeNoticePublication("s236-shutdown",1,"Inert shutdown control","account",f.First.AccountId,
                DateTimeOffset.UtcNow.AddMinutes(-1),DateTimeOffset.UtcNow.AddMinutes(5),true,1,"s236-shutdown-control"));
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
            if((await noticeReader.DetailAsync("s236-shutdown"))?.NoticeId!="s236-shutdown")
                throw new InvalidOperationException("Real notice positive control unavailable before stop");
        async Task<long> NoticeReads()
        {
            await using var connection=new Microsoft.Data.Sqlite.SqliteConnection(f.ConnectionString);await connection.OpenAsync();
            await using var command=connection.CreateCommand();
            command.CommandText="SELECT count(*) FROM notice_read_state WHERE account_id=$account AND notice_id='s236-shutdown';";
            command.Parameters.AddWithValue("$account",f.First.AccountId);
            return Convert.ToInt64(await command.ExecuteScalarAsync());
        }
        var beforeNoticeReads=await NoticeReads();

        var queues=new Dictionary<string,HeavyRunnerQueueService>
        {
            ["creation"]=host.Host.Services.GetRequiredService<ProjectCreationRunnerQueue>().Queue,
            ["ordinary"]=host.Host.Services.GetRequiredService<HeavyRunnerQueueService>(),
            ["prototype"]=host.Host.Services.GetRequiredKeyedService<HeavyRunnerQueueService>("prototype-creation"),
            ["asset"]=host.Host.Services.GetRequiredKeyedService<HeavyRunnerQueueService>("asset-generation"),
            ["preview"]=host.Host.Services.GetRequiredKeyedService<HeavyRunnerQueueService>("web-preview")
        };
        var states=new List<(string Kind,HeavyRunnerQueueService Queue,Task<int> Running,Task<int> Waiting,
            TaskCompletionSource Release,Func<bool> Cancelled,Func<bool> WaitingStarted,Func<bool> ProjectMatched)>();
        var beforeOwnership=await f.OwnershipAsync(f.First);
        var initialMarker=File.ReadAllText(Path.Combine(f.First.Project.RepoPath,"Directory.Build.props"));
        string positiveRun;
        using(var current=S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            positiveRun=await node.CreateRunAsync(f.First.Project.ProjectId,f.First.Project.WorkspaceId,"s236-stop-control");
            foreach(var (kind,queue) in queues)
            {
                var entered=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                var release=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                CancellationToken observedToken=default;var waitingStarted=false;var projectMatched=false;
                var running=queue.ExecuteAsync("shutdown-"+kind+"-running",f.First.AccountId,f.First.Project.ProjectId,
                    "s236-stop-control",async ct=>
                    {
                        observedToken=ct;var actual=await node.GetRunSnapshotAsync(positiveRun,ct);
                        projectMatched=actual?.ProjectId==f.First.Project.ProjectId;
                        entered.TrySetResult();await release.Task.WaitAsync(ct);return 1;
                    });
                await entered.Task.WaitAsync(TimeSpan.FromSeconds(5));
                var waiting=queue.ExecuteAsync("shutdown-"+kind+"-waiting",f.First.AccountId,f.First.Project.ProjectId,
                    "s236-stop-control",ct=>{waitingStarted=true;return Task.FromResult(1);});
                var read=queue.GetReadback(f.First.AccountId,false);
                if(read.Items.Count!=1 || waitingStarted || !projectMatched)
                    throw new InvalidOperationException("Real owned running/waiting positive controls unavailable");
                states.Add((kind,queue,running,waiting,release,()=>observedToken.IsCancellationRequested,
                    ()=>waitingStarted,()=>projectMatched));
            }
        }
        var rows=new List<object>();var stopObserved=false;var writeDenied=false;var seedDenied=false;
        var controlDenied=false;var noticeReadDenied=false;var noticeChanged=false;
        var newDispatches=0;var newDispatchDenials=new List<string>();
        var beforeRuns=(await f.Store.ListRunsForProjectAsync(f.First.Project.ProjectId)).Count;
        try
        {
            await host.StopForObservationAsync();
            stopObserved=lifetime.ApplicationStopping.IsCancellationRequested && lifetime.ApplicationStopped.IsCancellationRequested;
            var cancelledAtStop=states.ToDictionary(s=>s.Kind,s=>s.Cancelled());
            foreach(var state in states)state.Release.TrySetResult();
            foreach(var state in states)
            {
                rows.Add(new {kind=state.Kind,projectMatched=state.ProjectMatched(),cancelledAtStop=cancelledAtStop[state.Kind],
                    running=await TaskOutcomeAsync(state.Running),waiting=await TaskOutcomeAsync(state.Waiting),
                    waitingStarted=state.WaitingStarted()});
            }
            using var current=S206TestSupport.EnterCurrentContext(f.First.Context);
            try{await node.CreateRunAsync(f.First.Project.ProjectId,f.First.Project.WorkspaceId,"s236-forbidden-after-stop");}
            catch(UnauthorizedAccessException){writeDenied=true;}
            try{noticeChanged=await noticeReader.MarkReadAsync("s236-shutdown",1);}
            catch(UnauthorizedAccessException){noticeReadDenied=true;}
            File.WriteAllText(Path.Combine(repository,"Directory.Build.props"),"s236-stop-source-update");
            try{seeder.EnsureSeeded(f.First.Project.RepoPath);}
            catch(UnauthorizedAccessException){seedDenied=true;}
            foreach(var (kind,queue) in queues)
            {
                try{await queue.ExecuteAsync("shutdown-"+kind+"-new",f.First.AccountId,f.First.Project.ProjectId,
                    "s236-forbidden-after-stop",ct=>Task.FromResult(++newDispatches));}
                catch(UnauthorizedAccessException){newDispatchDenials.Add(kind);}
                try{queue.GetReadback(f.First.AccountId,false);queue.CancelRun("shutdown-"+kind+"-running");}
                catch(UnauthorizedAccessException){controlDenied=true;}
            }
        }
        finally
        {
            foreach(var state in states)state.Release.TrySetResult();
            foreach(var state in states)
            {
                await TaskOutcomeAsync(state.Running);await TaskOutcomeAsync(state.Waiting);
            }
        }
        return new {stopObserved,positiveRun,rows,writeDenied,seedDenied,controlDenied,noticeReadDenied,noticeChanged,
            beforeNoticeReads,afterNoticeReads=await NoticeReads(),newDispatches,newDispatchDenials,
            beforeRuns,afterRuns=(await f.Store.ListRunsForProjectAsync(f.First.Project.ProjectId)).Count,
            initialMarker,finalMarker=File.ReadAllText(Path.Combine(f.First.Project.RepoPath,"Directory.Build.props")),
            ownershipUnchanged=beforeOwnership==await f.OwnershipAsync(f.First),nativeWindowsEvidence=false};
    }

    private static async Task<string> TaskOutcomeAsync(Task<int> task)
    {
        try{await task.WaitAsync(TimeSpan.FromSeconds(5));return "completed";}
        catch(OperationCanceledException){return "cancelled";}
        catch(UnauthorizedAccessException){return "denied";}
    }

    private sealed class LifetimeHost(S206AuthorityFixture fixture,IHost host,Task program,Dictionary<string,string?> previous,TextWriter oldOut,TextWriter oldError,StringWriter logOut,StringWriter logError,string address):IAsyncDisposable
    {
        private bool _disposed;
        private bool _stopped;
        internal async Task StopForObservationAsync()
        { await host.StopAsync();await program.WaitAsync(TimeSpan.FromSeconds(20));_stopped=true; }
        internal IHost Host=>host;
        internal string Address=>address;
        internal string CapturedLogs=>logOut.ToString()+logError.ToString();
        internal static async Task<LifetimeHost> StartAsync(S206AuthorityFixture f,string repositoryRoot,string roles="entry,production")
        {
            using var listener=new TcpListener(IPAddress.Loopback,0);listener.Start();var port=((IPEndPoint)listener.LocalEndpoint).Port;listener.Stop();
            var address="http://127.0.0.1:"+port;
            var settings=new Dictionary<string,string?>
            {
                ["APP_BIND_URL"]=address,["ASPNETCORE_URLS"]=address,["PUBLIC_BASE_URL"]="https://localhost",
                ["PHASEA_METADATA_DB_PATH"]=f.Options.MetadataDatabasePath,["HOSTED_WORKSPACE_ROOT"]=f.Options.HostedWorkspaceRoot,
                ["PHASEA_REPOSITORY_ROOT"]=repositoryRoot,["PHASEA_ADMIN_TOKEN_HASH"]=PhaseAAuth.HashTokenForStorage(f.SyntheticToken(f.Admin)),
                ["PHASEA_SERVICE_STATE"]="test",["PHASEA_NODE_ID"]="test-physical-node",["PHASEA_NODE_SCOPE"]="single_node_test",
                ["PHASEA_NODE_TOPOLOGY"]="single_service",["PHASEA_ENABLED_ROLES"]=roles,["PHASEA_ACCEPT_NEW_ACCOUNTS"]="true",
                ["PHASEA_LOGIN_ENDPOINT"]="https://login.example.invalid",["PHASEA_WORKBENCH_ENDPOINT"]="https://workbench.example.invalid",
                ["PHASEA_ACTIVE_CONTENT_ORIGIN"]="https://content.example.invalid",
                ["PHASEA_TICKET_SIGNING_SECRET"]=f.Options.TicketSigningSecret,
                ["PHASEA_HOSTED_CONTEXT_SIGNING_KEY"]="synthetic-notice-host-"+Guid.NewGuid().ToString("N")
            };
            settings["Logging__LogLevel__Default"]="Information";
            var previous=settings.Keys.ToDictionary(k=>k,Environment.GetEnvironmentVariable);
            var oldOut=Console.Out;var oldError=Console.Error;var logOut=new StringWriter();var logError=new StringWriter();
            Console.SetOut(TextWriter.Synchronized(logOut));Console.SetError(TextWriter.Synchronized(logError));
            foreach(var r in settings)Environment.SetEnvironmentVariable(r.Key,r.Value);
            var source=new TaskCompletionSource<IHost>(TaskCreationOptions.RunContinuationsAsynchronously);
            using var subscription=DiagnosticListener.AllListeners.Subscribe(new Observer<DiagnosticListener>(listener=>
            {
                if(listener.Name=="Microsoft.Extensions.Hosting")listener.Subscribe(new Observer<KeyValuePair<string,object?>>(e=>
                {
                    // ADR-0061: a global diagnostic event must identify this exact owned host.
                    if(e.Key=="HostBuilt" && e.Value is IHost h &&
                        h.Services.GetService<PhaseAPlatformOptions>() is { } actual &&
                        string.Equals(actual.MetadataDatabasePath,f.Options.MetadataDatabasePath,StringComparison.Ordinal) &&
                        string.Equals(actual.AppBindUrl,address,StringComparison.Ordinal))
                        source.TrySetResult(h);
                }));
            }));
            Task program=Task.Run(async()=>
            {
                var entry=typeof(PhaseAMetadataStore).Assembly.EntryPoint!;
                if(entry.Invoke(null,new object[]{new[]{"--contentRoot",Path.Combine(S206TestSupport.RepositoryRoot,"PhaseA.Platform")}}) is Task t)await t;
            });
            IHost? host=null;
            try
            {
                var winner=await Task.WhenAny(source.Task,program,Task.Delay(TimeSpan.FromSeconds(20)));
                if(winner!=source.Task){if(program.IsCompleted)await program;throw new InvalidOperationException("Actual Program host unavailable.");}
                host=await source.Task;
                using var http=new HttpClient{BaseAddress=new Uri(address)};
                var healthy=false;
                for(var i=0;i<50;i++)
                {
                    try{healthy=(await http.GetAsync("/healthz")).IsSuccessStatusCode;}catch(HttpRequestException){}
                    if(healthy)break;await Task.Delay(100);
                }
                if(!healthy)throw new InvalidOperationException("Actual Program did not become healthy.");
                return new LifetimeHost(f,host,program,previous,oldOut,oldError,logOut,logError,address);
            }
            catch
            {
                if(host is not null)await host.StopAsync();
                foreach(var r in previous)Environment.SetEnvironmentVariable(r.Key,r.Value);
                Console.SetOut(oldOut);Console.SetError(oldError);
                throw;
            }
        }
        public async ValueTask DisposeAsync()
        {
            if(_disposed)return;_disposed=true;
            try{if(!_stopped)await StopForObservationAsync();}
            finally
            {
                host.Dispose();foreach(var r in previous)Environment.SetEnvironmentVariable(r.Key,r.Value);
                Console.SetOut(oldOut);Console.SetError(oldError);
            }
        }
    }

    private sealed class Observer<T>(Action<T> next):IObserver<T>
    {
        public void OnNext(T value)=>next(value);
        public void OnError(Exception error){}
        public void OnCompleted(){}
    }
}
