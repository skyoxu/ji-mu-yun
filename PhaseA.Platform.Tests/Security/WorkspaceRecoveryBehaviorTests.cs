using PhaseA.Platform.Tests.NodeIdentity;
using FluentAssertions;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Tests.PhaseB.Repair;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;
using PhaseA.Platform.Workflow;
using Xunit;

namespace PhaseA.Platform.Tests.PhaseB;

public sealed class WorkspaceRecoveryBehaviorTests
{
    [Fact]
    public void Context_Propagates_ToBackgroundAndRejectsOtherAccount()
    {
        var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
        context.ForBackground("r2").AccountId.Should().Be("a");
        var act = () => context.DemandAccount("b");
        act.Should().Throw<UnauthorizedAccessException>();
    }

    [Fact]
    public void RunnerPolicy_RejectsEscapeAndStaleFence()
    {
        var act = () => RunnerIsolationPolicy.RequireContainedPath(Path.GetTempPath(), "..\\outside");
        act.Should().Throw<UnauthorizedAccessException>();
        var expected = new RunnerLease("l", "a", "p", 2);
        var stale = () => RunnerIsolationPolicy.DemandCurrentLease(expected, expected with { Fence = 1 });
        stale.Should().Throw<InvalidOperationException>();
        RunnerIsolationPolicy.Describe("a", "p", Path.GetTempPath()).LowPrivilegeRequired.Should().BeTrue();
    }

    [Fact]
    public void RunnerPolicy_RejectsReparsePointWhenPlatformSupportsLinks()
    {
        if (!OperatingSystem.IsWindows()) return;
        var root = Directory.CreateTempSubdirectory("phase-b-reparse");
        var target = Directory.CreateTempSubdirectory("phase-b-reparse-target");
        try
        {
            var link = Path.Combine(root.FullName, "link");
            try { Directory.CreateSymbolicLink(link, target.FullName); }
            catch (Exception) { return; }
            var act = () => RunnerIsolationPolicy.RequireContainedPath(root.FullName, "link/file.txt");
            act.Should().Throw<UnauthorizedAccessException>();
        }
        finally { root.Delete(true); target.Delete(true); }
    }

    [Fact]
    public void SnapshotAndRestore_RoundTripWithQuotaAndSoftDelete()
    {
        var root = Directory.CreateTempSubdirectory("phase-b");
        try
        {
            File.WriteAllText(Path.Combine(root.FullName, "project.godot"), "hello");
            File.WriteAllBytes(Path.Combine(root.FullName, "large.jpg"), new byte[32]);
            var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
            var storage = new CentralWorkspaceStorageBackend();
            storage.SetQuota("a", 100);
            var record = storage.CreateSnapshot(context, root.FullName, "s1", "w", "p", "policy-1", new HashSet<string>(StringComparer.OrdinalIgnoreCase) { ".jpg" });
            record.Manifest.Files.Should().ContainSingle();
            var destination = Directory.CreateTempSubdirectory("phase-b-restore");
            // ADR-0061: a positive restore prepares the real destination isolation boundary.
            var attempt = new CentralRestoreBackend().RestorePrepared(context, record.Manifest, root.FullName, destination.FullName, new RunnerLease("l", "a", "p", 1));
            attempt.Status.Should().Be(RestoreAttemptStatus.Published);
            File.ReadAllText(Path.Combine(destination.FullName, ".restore-current", "project.godot")).Should().Be("hello");
            storage.SoftDeleteSnapshot(context, "s1");
            storage.GetQuota("a").UsedBytes.Should().Be(0);
            destination.Delete(true);
        }
        finally { root.Delete(true); }
    }

    [Fact]
    public void Restore_CorruptSourceQuarantinesWithoutPublishing()
    {
        var source = Directory.CreateTempSubdirectory("phase-b-source");
        var destination = Directory.CreateTempSubdirectory("phase-b-destination");
        try
        {
            File.WriteAllText(Path.Combine(source.FullName, "project.godot"), "original");
            var manifest = SnapshotManifest.Create("s", "w", "a", "p", "v", [("project.godot", "original"u8.ToArray())]);
            File.WriteAllText(Path.Combine(source.FullName, "project.godot"), "corrupt");
            var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
            var attempt = new CentralRestoreBackend().Restore(context, manifest, source.FullName, destination.FullName, new RunnerLease("l", "a", "p", 1));
            attempt.Status.Should().Be(RestoreAttemptStatus.Quarantined);
            Directory.Exists(Path.Combine(destination.FullName, ".restore-current")).Should().BeFalse();
        }
        finally { source.Delete(true); destination.Delete(true); }
    }

    [Fact]
    public async Task SqliteMigration_IsFreshUpgradeAndReuseSafe()
    {
        var path = Path.Combine(Path.GetTempPath(), $"phase-b-{Guid.NewGuid():N}.db");
        try
        {
            var service = new SqliteMigrationService();
            var first = await service.MigrateAsync($"Data Source={path}", "a", "p", "c1");
            var second = await service.MigrateAsync($"Data Source={path}", "a", "p", "c2");
            first.Status.Should().Be("completed");
            second.Status.Should().Be("completed");
            await using (var connection = new SqliteConnection($"Data Source={path}"))
            {
                await connection.OpenAsync();
                await using var command = connection.CreateCommand();
                command.CommandText = "SELECT COUNT(*) FROM phase_b_schema";
                Convert.ToInt32(await command.ExecuteScalarAsync()).Should().Be(1);
            }
        }
        finally { SqliteConnection.ClearAllPools(); if (File.Exists(path)) File.Delete(path); }
    }

    [Fact]
    public void PersistentStorage_UsesProjectOwnershipAndQuotaAcrossInstances()
    {
        var path = Path.Combine(Path.GetTempPath(), $"phase-b-{Guid.NewGuid():N}.db");
        var root = Directory.CreateTempSubdirectory("phase-b-persistent");
        try
        {
            using (var connection = new SqliteConnection($"Data Source={path}"))
            { connection.Open(); using var command = connection.CreateCommand(); command.CommandText = "CREATE TABLE projects(id TEXT PRIMARY KEY, account_id TEXT NOT NULL); INSERT INTO projects(id,account_id) VALUES('p','a');"; command.ExecuteNonQuery(); }
            File.WriteAllText(Path.Combine(root.FullName, "project.godot"), "hello");
            var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
            var storage = new CentralWorkspaceStorageBackend($"Data Source={path}"); storage.SetQuota("a", 100);
            storage.CreateSnapshot(context, root.FullName, "persisted", "w", "p", "v", new HashSet<string>());
            new CentralWorkspaceStorageBackend($"Data Source={path}").GetQuota("a").UsedBytes.Should().Be(5);
        }
        finally { SqliteConnection.ClearAllPools(); root.Delete(true); if (File.Exists(path)) File.Delete(path); }
    }

    [Fact]
    public void PersistentStorage_ReloadsAndSoftDeletesSnapshotsAfterRestart()
    {
        var path = Path.Combine(Path.GetTempPath(), $"phase-b-{Guid.NewGuid():N}.db");
        var root = Directory.CreateTempSubdirectory("phase-b-snapshot-reload");
        try
        {
            using (var connection = new SqliteConnection($"Data Source={path}"))
            { connection.Open(); using var command = connection.CreateCommand(); command.CommandText = "CREATE TABLE projects(id TEXT PRIMARY KEY, account_id TEXT NOT NULL); INSERT INTO projects(id,account_id) VALUES('p','a');"; command.ExecuteNonQuery(); }
            File.WriteAllText(Path.Combine(root.FullName, "project.godot"), "hello");
            var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
            var first = new CentralWorkspaceStorageBackend($"Data Source={path}"); first.SetQuota("a", 100);
            first.CreateSnapshot(context, root.FullName, "persisted", "w", "p", "v", new HashSet<string>());
            var restarted = new CentralWorkspaceStorageBackend($"Data Source={path}");
            restarted.ListSnapshots("a", "p").Should().ContainSingle(x => x.Manifest.SnapshotId == "persisted");
            restarted.SoftDeleteSnapshot(context, "persisted");
            new CentralWorkspaceStorageBackend($"Data Source={path}").ListSnapshots("a", "p").Should().BeEmpty();
        }
        finally { SqliteConnection.ClearAllPools(); root.Delete(true); if (File.Exists(path)) File.Delete(path); }
    }

    [Fact]
    public void Restore_RejectsLeaseThatIsNotThePersistedAuthority()
    {
        var path = Path.Combine(Path.GetTempPath(), $"phase-b-{Guid.NewGuid():N}.db");
        var source = Directory.CreateTempSubdirectory("phase-b-lease-source");
        var destination = Directory.CreateTempSubdirectory("phase-b-lease-destination");
        try
        {
            using (var connection = new SqliteConnection($"Data Source={path}"))
            {
                connection.Open();
                using var command = connection.CreateCommand();
                command.CommandText = "CREATE TABLE accounts (id TEXT PRIMARY KEY, is_disabled INTEGER NOT NULL); INSERT INTO accounts VALUES('a',0);" +
                    "CREATE TABLE runner_leases (lease_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, project_id TEXT NOT NULL, fence INTEGER NOT NULL); INSERT INTO runner_leases VALUES('lease','a','p',2);" +
                    "CREATE TABLE restore_audit (recorded_utc TEXT NOT NULL, action TEXT NOT NULL, account_id TEXT NOT NULL, workspace_id TEXT NOT NULL, correlation_id TEXT NOT NULL);" +
                    "CREATE TABLE route_recovery_evidence (recorded_utc TEXT NOT NULL, authority_count INTEGER NOT NULL, has_current_blocker INTEGER NOT NULL, is_blocked INTEGER NOT NULL, can_continue INTEGER NOT NULL, source_order_json TEXT NOT NULL, blocker_json TEXT NOT NULL);" +
                    "INSERT INTO route_recovery_evidence VALUES($utc,8,0,0,1,$sources,'[]');";
                command.Parameters.AddWithValue("$utc", DateTimeOffset.UtcNow.ToString("O"));
                command.Parameters.AddWithValue("$sources", System.Text.Json.JsonSerializer.Serialize(HostedRouteRecoveryContract.SourceOrder));
                command.ExecuteNonQuery();
            }
            File.WriteAllText(Path.Combine(source.FullName, "project.godot"), "content");
            var manifest = SnapshotManifest.Create("s", "w", "a", "p", "v", [("project.godot", "content"u8.ToArray())]);
            var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
            // ADR-0061 AD19: isolate the stale lease from destination security failures.
            var act = () => new CentralRestoreBackend($"Data Source={path}").RestorePrepared(
                context, manifest, source.FullName, destination.FullName, new RunnerLease("lease", "a", "p", 1));
            act.Should().Throw<InvalidOperationException>().WithMessage("*not authoritative*");
        }
        finally { SqliteConnection.ClearAllPools(); source.Delete(true); destination.Delete(true); if (File.Exists(path)) File.Delete(path); }
    }

    [Fact]
    public void Restore_IsIdempotentAndDoesNotDeleteExistingPublishedTreeBeforeCommit()
    {
        var source = Directory.CreateTempSubdirectory("phase-b-idempotent-source");
        var destination = Directory.CreateTempSubdirectory("phase-b-idempotent-destination");
        try
        {
            File.WriteAllText(Path.Combine(source.FullName, "project.godot"), "new");
            File.WriteAllText(Path.Combine(destination.FullName, "keep.txt"), "old");
            var context = RequestContext.FromIdentity(new AccountIdentity("a", "owner", PhaseAAuth.UserRole), "p", "c", "r");
            // ADR-0061: a publishable snapshot includes the protected payload as well as its manifest.
            var storage = new CentralWorkspaceStorageBackend();
            storage.SetQuota("a", 100);
            var manifest = storage.CreateSnapshot(context, source.FullName, "s", "w", "p", "v",
                new HashSet<string>(StringComparer.OrdinalIgnoreCase)).Manifest;
            manifest.ReadProtectedContent()["project.godot"].Should().Equal("new"u8.ToArray());
            var service = new CentralRestoreBackend(); var lease = new RunnerLease("l", "a", "p", 1);
            var first = service.RestorePrepared(context, manifest, source.FullName, destination.FullName, lease, "key-1");
            first.Status.Should().Be(RestoreAttemptStatus.Published);
            var second = service.Restore(context, manifest, source.FullName, destination.FullName, lease, "key-1");
            first.Should().Be(second);
            File.ReadAllText(Path.Combine(destination.FullName, "keep.txt")).Should().Be("old");
            File.ReadAllText(Path.Combine(destination.FullName, ".restore-current", "project.godot")).Should().Be("new");
        }
        finally
        {
            RunnerIsolationPolicy.ForgetWorkspace(destination.FullName);
            source.Delete(true);
            destination.Delete(true);
        }
    }
}


/// <summary>ADR-0061 AD19: observe ordinary writes in isolated, owned workspaces.</summary>
[Collection("PhaseA snapshot environment")]
public sealed class S92LocalWorkspaceEvidenceTests(Xunit.Abstractions.ITestOutputHelper output)
{
    [Fact]
    public async Task LocalWriteUsesCurrentPhysicalBinding()
    {
        const string local = "s92-local";
        const string alternate = "s92-independent";
        const string accountId = "s92-owner";
        const string projectId = "s92-project";
        var original = "ordinary original bytes"u8.ToArray();
        var replacement = "ordinary replacement bytes"u8.ToArray();
        var remoteCalls = 0;
        var subscriptions = new System.Collections.Concurrent.ConcurrentBag<IDisposable>();
        using var observer = System.Diagnostics.DiagnosticListener.AllListeners.Subscribe(
            new S92Observer<System.Diagnostics.DiagnosticListener>(listener =>
            {
                if (listener.Name == "HttpHandlerDiagnosticListener")
                    subscriptions.Add(listener.Subscribe(new S92Observer<KeyValuePair<string, object?>>(entry =>
                    {
                        if (entry.Key == "System.Net.Http.HttpRequestOut.Start")
                            Interlocked.Increment(ref remoteCalls);
                    })));
            }));

        try
        {
            var observations = new List<object>();
            foreach (var (label, home, projectNode, actualNode) in new[]
            {
                ("matched", local, local, local),
                ("home", alternate, local, local),
                ("project", local, alternate, local),
                ("actual", local, local, alternate),
            })
            {
                var root = S206TestSupport.CreateOwnedFixtureRoot("s92-local-write-");
                var workspace = Path.Combine(root, "workspaces");
                var layout = WorkspaceLayoutBuilder.Build(workspace, accountId, projectId);
                Directory.CreateDirectory(layout.RepoPath);
                var path = Path.Combine(layout.RepoPath, "ordinary.txt");
                await File.WriteAllBytesAsync(path, original);
                var before = Convert.ToHexString(await File.ReadAllBytesAsync(path));

                PhaseA.Platform.Configuration.PhaseAPlatformOptions Options(string node) =>
                    S206TestSupport.OwnedNodeOptions(new()
                    {
                        ["HOSTED_WORKSPACE_ROOT"] = workspace,
                        ["PHASEA_NODE_ID"] = node,
                    });

                var connection = new SqliteConnectionStringBuilder
                {
                    DataSource = Path.Combine(root, "metadata.sqlite3"),
                    Pooling = false,
                }.ToString();
                var options = Options(local);
                await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
                var credential = PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N"));
                await using (var database = new SqliteConnection(connection))
                {
                    await database.OpenAsync();
                    await using var seed = database.CreateCommand();
                    seed.CommandText = """
                        INSERT INTO accounts(id,username,token_hash,created_utc,home_node_id)
                        VALUES($account,$account,$credential,$now,$home);
                        INSERT INTO projects(id,account_id,name,game_name,game_type_source,template_rule_id,created_utc,node_id)
                        VALUES($project,$account,'Local workspace','Local workspace','manual','fixture',$now,$projectNode);
                        """;
                    seed.Parameters.AddWithValue("$account", accountId);
                    seed.Parameters.AddWithValue("$credential", credential);
                    seed.Parameters.AddWithValue("$now", DateTimeOffset.UtcNow.ToString("O"));
                    seed.Parameters.AddWithValue("$home", home);
                    seed.Parameters.AddWithValue("$project", projectId);
                    seed.Parameters.AddWithValue("$projectNode", projectNode);
                    Assert.Equal(2, await seed.ExecuteNonQueryAsync());
                }

                var context = await S206TestSupport.FixtureContextAsync(new PhaseAMetadataStore(connection, options), credential);
                var queue = new PhaseA.Platform.Runs.HeavyRunnerQueueService(null, 1,
                    new PhaseAMetadataStore(connection, Options(actualNode)));
                var callsBeforeAdmission = Volatile.Read(ref remoteCalls);
                var admissions = 0;
                var reads = 0;
                var writes = 0;
                var executions = 0;
                string? returned = null;
                string? denial = null;
                using (S206TestSupport.EnterCurrentContext(context))
                {
                    try
                    {
                        returned = await queue.ExecuteAuthorizedAsync("s92-local-write", accountId, projectId,
                            "s92-ordinary", context, (_, _) =>
                            {
                                admissions++;
                                return Task.FromResult(true);
                            },
                            async token =>
                            {
                                executions++;
                                reads++;
                                var previous = await File.ReadAllBytesAsync(path, token);
                                writes++;
                                await File.WriteAllBytesAsync(path, replacement, token);
                                return Convert.ToHexString(previous);
                            });
                    }
                    catch (UnauthorizedAccessException error)
                    {
                        denial = error.Message;
                    }
                }

                observations.Add(new
                {
                    label, home, projectNode, actualNode, denial, admissions, reads, writes, executions, returned, before,
                    after = Convert.ToHexString(await File.ReadAllBytesAsync(path)),
                    remoteCalls = Volatile.Read(ref remoteCalls) - callsBeforeAdmission,
                });
            }

            output.WriteLine("S206_S92_LOCAL_WRITE:" + System.Text.Json.JsonSerializer.Serialize(observations));
        }
        finally
        {
            foreach (var subscription in subscriptions)
                subscription.Dispose();
        }
    }

    [Fact]
    public async Task LogicalWorkspaceIdentitySurvivesOwnedPlacementAndRunnerChanges()
    {
        // ADR-0061 AD-5: compare logical identity across independently owned local placements.
        const string accountId = "s92-placement-owner";
        const string projectId = "s92-placement-project";
        const string workspaceId = "s92-logical-workspace";
        const string originalNode = "s92-placement-node-a";
        var root = S206TestSupport.CreateOwnedFixtureRoot("s92-placement-");
        var workspaceRoot = Path.Combine(root, "workspaces");
        var observations = new List<object>();

        foreach (var (variant, placement, node) in new[]
        {
            ("baseline", "placement-a", originalNode),
            ("path", "placement-b", originalNode),
            ("node", "placement-a", "s92-placement-node-b"),
        })
        {
            var layout = WorkspaceLayoutBuilder.Build(Path.Combine(workspaceRoot, placement), accountId, projectId);
            Directory.CreateDirectory(layout.RepoPath);
            var connectionString = new SqliteConnectionStringBuilder
            {
                DataSource = Path.Combine(root, variant + ".sqlite3"),
                Pooling = false,
            }.ToString();
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = workspaceRoot,
                ["PHASEA_NODE_ID"] = node,
            });
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
            await using (var database = new SqliteConnection(connectionString))
            {
                await database.OpenAsync();
                await using var command = database.CreateCommand();
                command.CommandText = """
                    INSERT INTO accounts(id,username,created_utc,home_node_id)
                    VALUES($account,$account,$now,$node);
                    INSERT INTO projects(id,account_id,name,game_name,game_type_source,template_rule_id,created_utc,node_id)
                    VALUES($project,$account,'Placement fixture','Placement fixture','manual','fixture',$now,$node);
                    INSERT INTO workspaces(id,project_id,root_path,repo_path,runtime_path,meta_path,created_utc)
                    VALUES($workspace,$project,$root,$repo,$runtime,$meta,$now);
                    """;
                command.Parameters.AddWithValue("$account", accountId);
                command.Parameters.AddWithValue("$project", projectId);
                command.Parameters.AddWithValue("$workspace", workspaceId);
                command.Parameters.AddWithValue("$node", node);
                command.Parameters.AddWithValue("$root", layout.RootPath);
                command.Parameters.AddWithValue("$repo", layout.RepoPath);
                command.Parameters.AddWithValue("$runtime", layout.RuntimePath);
                command.Parameters.AddWithValue("$meta", layout.MetaPath);
                command.Parameters.AddWithValue("$now", DateTimeOffset.UtcNow.ToString("O"));
                Assert.Equal(3, await command.ExecuteNonQueryAsync());
            }

            var store = new PhaseAMetadataStore(connectionString, options);
            store.DemandNodeCapability();
            var observedNode = options.ReadLocalNodeCapacity(null).NodeId;
            Assert.Equal(node, observedNode);
            var initial = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
            Assert.Equal((accountId, projectId, workspaceId, layout.RepoPath),
                (initial.AccountId, initial.ProjectId, initial.WorkspaceId, initial.RepoPath));

            // Runner ownership changes through ordinary persisted leases. No process is started.
            var runs = new List<string>();
            for (var index = 0; index < 2; index++)
            {
                var runId = await store.CreateRunAsync(projectId, initial.WorkspaceId, "s92-placement");
                Assert.True(await store.TryAcquireRunnerLockAsync(projectId, runId));
                try
                {
                    var active = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
                    var run = Assert.IsType<RunSnapshot>(await store.GetRunSnapshotAsync(runId));
                    Assert.Equal((initial.ProjectId, initial.WorkspaceId, initial.RepoPath),
                        (active.ProjectId, active.WorkspaceId, active.RepoPath));
                    Assert.Equal((projectId, workspaceId), (run.ProjectId, run.WorkspaceId));
                    runs.Add(runId);
                }
                finally
                {
                    await store.ReleaseRunnerLockAsync(projectId, runId);
                }

                Assert.False(await store.HasRunnerLockAsync(projectId));
            }

            Assert.NotEqual(runs[0], runs[1]);
            var final = Assert.IsType<ProjectSnapshot>(await store.GetProjectSnapshotAsync(projectId));
            Assert.Equal((initial.AccountId, initial.ProjectId, initial.WorkspaceId),
                (final.AccountId, final.ProjectId, final.WorkspaceId));
            observations.Add(new
            {
                variant, node = observedNode, placement, project = final.ProjectId, workspace = final.WorkspaceId,
                physicalPath = final.RepoPath, runnerLeaseCount = runs.Count,
            });
        }

        output.WriteLine("S206_S92_LOGICAL_WORKSPACE:" + System.Text.Json.JsonSerializer.Serialize(observations));
    }

    [Fact]
    public async Task OwnedReadRequiresCurrentHomeAndOwner()
    {
        const string otherHome = "s92-other-fixture-node";
        var observations = new List<object>();
        foreach (var label in new[]
        {
            "matching", "unassigned-home", "different-home", "unconfirmed-projection",
            "unassigned-owner", "unknown-project", "unavailable-node",
        })
        {
            var fixture = await CreateOwnedAuthorityFixtureAsync(
                label == "unassigned-home" ? null : label == "different-home" ? otherHome : AuthorityNode,
                label == "unassigned-owner" ? null : AuthorityNode);
            if (label == "unconfirmed-projection")
                ExecuteFixtureChange(fixture.Connection, "UPDATE account_node_projections SET home_node_id = 's92-other-fixture-node' WHERE account_id = 's92-evidence-owner';");
            if (label == "unavailable-node")
                ExecuteFixtureChange(fixture.Connection, "DELETE FROM node_binding WHERE singleton_key = 1;");

            NodeProjectMetadata node = fixture.Store;
            var projectKey = label == "unknown-project" ? "absent-owned-fixture-project" : AuthorityProject;
            string? denial = null;
            string? content = null;
            var reads = 0;
            using (S206TestSupport.EnterCurrentContext(fixture.Context))
            {
                try
                {
                    var project = await node.GetProjectSnapshotAsync(projectKey);
                    Assert.NotNull(project);
                    Assert.Equal(fixture.RepoPath, project.RepoPath);
                    reads++;
                    content = await File.ReadAllTextAsync(Path.Combine(project.RepoPath, AuthorityFile));
                }
                catch (UnauthorizedAccessException error)
                {
                    denial = error.Message;
                }
            }

            observations.Add(new { label, denial, reads, content });
        }

        output.WriteLine("S206_S92_OWNED_READ:" + System.Text.Json.JsonSerializer.Serialize(observations));
    }

    [Fact]
    public async Task OwnedSnapshotRequiresCurrentAuthorityAtCommit()
    {
        var observations = new List<object>();
        var priorKeyRoot = Environment.GetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT");
        try
        {
            foreach (var label in new[]
            {
                "matching", "role-closed", "account-disabled", "projection-unavailable",
                "projection-home-changed", "node-unavailable", "workspace-changed",
            })
            {
                var fixture = await CreateOwnedAuthorityFixtureAsync(AuthorityNode, AuthorityNode);
                Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", Path.Combine(fixture.RootPath, "keys"));
                var backend = new CentralWorkspaceStorageBackend(fixture.Connection);
                var checks = 0;
                var storage = new WorkspaceStorageService(backend, fixture.Store.DemandNodeCapability, (context, account, project, write) =>
                {
                    var current = fixture.Store;
                    if (++checks == 2)
                    {
                        switch (label)
                        {
                            case "role-closed":
                                current = new PhaseAMetadataStore(fixture.Connection, fixture.Options with
                                {
                                    EnabledRoles = new HashSet<string> { "entry" },
                                });
                                break;
                            case "account-disabled":
                                ExecuteFixtureChange(fixture.Connection, "UPDATE accounts SET is_disabled = 1 WHERE id = 's92-evidence-owner';");
                                break;
                            case "projection-unavailable":
                                ExecuteFixtureChange(fixture.Connection, "DELETE FROM account_node_projections WHERE account_id = 's92-evidence-owner';");
                                break;
                            case "projection-home-changed":
                                ExecuteFixtureChange(fixture.Connection, "UPDATE account_node_projections SET home_node_id = 's92-other-fixture-node' WHERE account_id = 's92-evidence-owner';");
                                break;
                            case "node-unavailable":
                                ExecuteFixtureChange(fixture.Connection, "DELETE FROM node_binding WHERE singleton_key = 1;");
                                break;
                            case "workspace-changed":
                                var nextRepo = Path.Combine(Path.GetDirectoryName(fixture.RepoPath)!, "next-repo");
                                Directory.CreateDirectory(nextRepo);
                                ExecuteFixtureChange(fixture.Connection,
                                    "UPDATE workspaces SET repo_path = $repoPath WHERE id = 's92-evidence-workspace';", nextRepo);
                                break;
                        }
                    }
                    current.DemandCurrentNodeOperation(account, project, context, write);
                });

                string? denial = null;
                string? returned = null;
                const string snapshotId = "s92-commit-control";
                try
                {
                    returned = storage.CreateSnapshot(fixture.Context, fixture.RepoPath, snapshotId,
                        AuthorityWorkspace, AuthorityProject, "fixture", new HashSet<string>()).Manifest.SnapshotId;
                }
                catch (UnauthorizedAccessException error)
                {
                    denial = error.Message;
                }

                observations.Add(new
                {
                    label, checks, denial, returned,
                    published = backend.ListSnapshots(AuthorityAccount, AuthorityProject).Count,
                    manifests = Directory.GetFiles(fixture.RepoPath, ".snapshots-*").Length,
                    sourceUnchanged = await File.ReadAllTextAsync(Path.Combine(fixture.RepoPath, AuthorityFile)) == AuthorityText,
                });
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("PHASEA_SNAPSHOT_KEY_ROOT", priorKeyRoot);
        }

        output.WriteLine("S206_S92_OWNED_COMMIT:" + System.Text.Json.JsonSerializer.Serialize(observations));
    }

    private const string AuthorityNode = "s92-evidence-local";
    private const string AuthorityAccount = "s92-evidence-owner";
    private const string AuthorityProject = "s92-evidence-project";
    private const string AuthorityWorkspace = "s92-evidence-workspace";
    private const string AuthorityFile = "ordinary.txt";
    private const string AuthorityText = "ordinary owned workspace text";

    private sealed record OwnedAuthorityFixture(
        string RootPath, string RepoPath, string Connection,
        PhaseA.Platform.Configuration.PhaseAPlatformOptions Options,
        PhaseAMetadataStore Store, RequestContext Context);

    private static async Task<OwnedAuthorityFixture> CreateOwnedAuthorityFixtureAsync(string? home, string? projectNode)
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s92-authority-");
        var workspace = Path.Combine(root, "workspaces");
        var layout = WorkspaceLayoutBuilder.Build(workspace, AuthorityAccount, AuthorityProject);
        Directory.CreateDirectory(layout.RepoPath);
        await File.WriteAllTextAsync(Path.Combine(layout.RepoPath, AuthorityFile), AuthorityText);
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_NODE_ID"] = AuthorityNode,
        });
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var credential = PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N"));
        await using (var database = new SqliteConnection(connection))
        {
            await database.OpenAsync();
            await using var seed = database.CreateCommand();
            seed.CommandText = """
                INSERT INTO accounts(id,username,token_hash,created_utc,home_node_id)
                VALUES($account,$account,$credential,$now,$home);
                INSERT INTO projects(id,account_id,name,game_name,game_type_source,template_rule_id,created_utc,node_id)
                VALUES($project,$account,'Authority fixture','Authority fixture','manual','fixture',$now,$projectNode);
                INSERT INTO workspaces(id,project_id,root_path,repo_path,runtime_path,meta_path,created_utc)
                VALUES($workspace,$project,$root,$repo,$runtime,$meta,$now);
                """;
            seed.Parameters.AddWithValue("$account", AuthorityAccount);
            seed.Parameters.AddWithValue("$credential", credential);
            seed.Parameters.AddWithValue("$project", AuthorityProject);
            seed.Parameters.AddWithValue("$workspace", AuthorityWorkspace);
            seed.Parameters.AddWithValue("$home", (object?)home ?? DBNull.Value);
            seed.Parameters.AddWithValue("$projectNode", (object?)projectNode ?? DBNull.Value);
            seed.Parameters.AddWithValue("$root", layout.RootPath);
            seed.Parameters.AddWithValue("$repo", layout.RepoPath);
            seed.Parameters.AddWithValue("$runtime", layout.RuntimePath);
            seed.Parameters.AddWithValue("$meta", layout.MetaPath);
            seed.Parameters.AddWithValue("$now", DateTimeOffset.UtcNow.ToString("O"));
            Assert.Equal(3, await seed.ExecuteNonQueryAsync());
        }

        var store = new PhaseAMetadataStore(connection, options);
        var context = await S206TestSupport.FixtureContextAsync(store, credential);
        return new OwnedAuthorityFixture(root, layout.RepoPath, connection, options, store, context);
    }

    private static void ExecuteFixtureChange(string connection, string sql, string? repoPath = null)
    {
        using var database = new SqliteConnection(connection);
        database.Open();
        using var command = database.CreateCommand();
        command.CommandText = sql;
        if (repoPath is not null)
            command.Parameters.AddWithValue("$repoPath", repoPath);
        Assert.Equal(1, command.ExecuteNonQuery());
    }

    private sealed class S92Observer<T>(Action<T> onNext) : IObserver<T>
    {
        public void OnCompleted() { }
        public void OnError(Exception error) { }
        public void OnNext(T value) => onNext(value);
    }
}
