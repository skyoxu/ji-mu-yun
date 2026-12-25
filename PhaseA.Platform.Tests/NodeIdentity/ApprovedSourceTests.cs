using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Data;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD24: actual protected catalog, actual Program and two independent projects.
[Collection("PhaseA process HTTP")]
public sealed class ApprovedSourceTests(ITestOutputHelper output)
{
    [Fact]
    public async Task GlobalVersionChangesNeverOverwriteUserEditedCopies() =>
        output.WriteLine("S206_APPROVED_SOURCE:"+JsonSerializer.Serialize(await ObserveAsync("copy")));

    [Fact]
    public async Task Ac08FixtureHasOneApprovedVersionAndTwoRealAccounts() =>
        output.WriteLine("S206_APPROVED_SOURCE:"+JsonSerializer.Serialize(await ObserveAsync("accounts")));

    [Fact]
    public async Task SharedQueryCacheUsesAllKeysAndBoundedHostOwnership() =>
        output.WriteLine("S206_APPROVED_SOURCE:"+JsonSerializer.Serialize(await ObserveAsync("cache")));

    [Fact]
    public async Task OrdinaryCacheHitPreservesQueueAndProjectPolicy()
    {
        const string projectId = "s64-cache-project";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned cache project fixture unavailable.");
        var repository = S206TestSupport.CreateOwnedFixtureRoot("s64-approved-repository-");
        var guides = Path.Combine(repository, "docs", "game-type-guides");
        Directory.CreateDirectory(Path.Combine(guides, "versions", "one"));
        const string content = "Alpha approved source for the cache control.";
        await File.WriteAllTextAsync(Path.Combine(guides, "versions", "one", "rpg.md"), content, new UTF8Encoding(false));
        await PublishCatalogAsync(Path.Combine(guides, "game-types.csv"), "versions/one/rpg.md", "Approved cache control");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_REPOSITORY_ROOT"] = repository,
            ["HOSTED_WORKSPACE_ROOT"] = project.WorkspaceRootPath,
        });
        NodeProjectMetadata node = fixture.Store;
        var reader = new NodeApprovedSourceReader(node, repository, project.WorkspaceRootPath,
            () => new PhaseA.Platform.Prototypes.GameTypeGuideCatalog(options));
        var queue = new PhaseA.Platform.Runs.HeavyRunnerQueueService(TimeSpan.FromSeconds(1),
            options.MaxConcurrentOtherRuns, node);
        var run = await fixture.Store.CreateRunAsync(projectId, project.WorkspaceId, "s64-owned-cache-control");
        if (!await fixture.Store.TryAcquireRunnerLockAsync(projectId, run))
            throw new InvalidOperationException("Known owned lock control was unavailable.");
        try
        {
            await using var lease = await queue.EnterAsync(run, fixture.AccountId, projectId, "s64-owned-cache-control");
            async Task<object> Observe()
            {
                var queueState = queue.GetReadback(fixture.AccountId, includeAll: false);
                await using var competing = queue.TryEnter("s64-competing", fixture.AccountId, projectId, "s64-owned-cache-control");
                return new
                {
                    currentRevision = node.DemandCurrent(fixture.AccountId, projectId),
                    lockHeld = await fixture.Store.HasRunnerLockAsync(projectId),
                    competingWorkBlocked = competing is null,
                    queueState.Running, queueState.QueuedCount, queueOwner = queueState.Current?.RunId,
                    queueBudget = options.MaxConcurrentOtherRuns,
                    gameCreationBudget = options.MaxConcurrentPrototypeCreations,
                    projectCreationBudget = options.MaxConcurrentProjectCreations,
                };
            }

            var reference = await reader.ResolveAsync(fixture.AccountId, projectId, "rpg");
            var before = await Observe();
            var miss = await reader.QueryAsync(fixture.AccountId, projectId, reference, "Alpha", "contains-ordinal-v1");
            var hit = await reader.QueryAsync(fixture.AccountId, projectId, reference, "Alpha", "contains-ordinal-v1");
            var after = await Observe();
            output.WriteLine("S206_S64_CACHE_POLICY:" + JsonSerializer.Serialize(new { before, miss, hit, after, run }));
        }
        finally
        {
            await fixture.Store.ReleaseRunnerLockAsync(projectId, run);
        }
    }

    [Fact]
    public Task OrdinaryProjectAndSnapshotEligibilityObservations() => ObserveOwnerEligibilityAsync(includeInventory: false);

    [Fact]
    public Task OrdinaryPrivateInventoryEntitlements() => ObserveOwnerEligibilityAsync(includeInventory: true);

    private async Task ObserveOwnerEligibilityAsync(bool includeInventory, bool includeApprovedSourceMatrix = false, bool includeGeneration = false)
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s17-");
        Directory.CreateDirectory(root);
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_REPOSITORY_ROOT"] = Path.Combine(root, "source"),
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
        });
        var connection = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        NodeProjectMetadata node = store;
        var owners = new List<(string Label, RequestContext Context, ProjectSnapshot Project, string Snapshot, string Payload)>();
        foreach (var label in new[] { "a", "b" })
        {
            var account = await store.CreateUserAccountAsync("s17-fixture-" + label, 2);
            var context = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
            using var current = S206TestSupport.EnterCurrentContext(context);
            var projectId = "s17" + label;
            var layout = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(options.HostedWorkspaceRoot, context.AccountId, projectId);
            Directory.CreateDirectory(layout.RepoPath);
            var result = await node.CreateProjectAsync(new(projectId, context.AccountId, "Local " + label, "Local " + label,
                "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(result.Succeeded);
            var project = await node.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("Own project positive control missing.");
            var payload = "Private fixture material for " + label;
            await File.WriteAllTextAsync(Path.Combine(project.RepoPath, "owned.txt"), payload, new UTF8Encoding(false));
            var snapshot = "s17-snapshot-" + label;
            store.CreateWorkspaceStorageService().CreateSnapshot(context, project.RepoPath, snapshot,
                project.WorkspaceId, project.ProjectId, "s17", new HashSet<string>());
            owners.Add((label, context, project, snapshot, payload));
        }

        var guides = Path.Combine(options.RepositoryRoot, "docs", "game-type-guides");
        var source = Path.Combine(guides, "versions", "one", "rpg.md");
        Directory.CreateDirectory(Path.GetDirectoryName(source)!);
        const string shared = "Approved read-only version for two ordinary owners.";
        await File.WriteAllTextAsync(source, shared, new UTF8Encoding(false));
        await PublishCatalogAsync(Path.Combine(guides, "game-types.csv"), "versions/one/rpg.md", "S17 approved control");
        var approved = new NodeApprovedSourceReader(node, options.RepositoryRoot, options.HostedWorkspaceRoot,
            () => new PhaseA.Platform.Prototypes.GameTypeGuideCatalog(options));
        var snapshotEligibility = new PhaseA.Platform.Workspaces.CentralWorkspaceStorageBackend(connection);
        var decisions = new List<object>();
        var reads = new List<object>();
        foreach (var actor in owners)
        {
            using var current = S206TestSupport.EnterCurrentContext(actor.Context);
            var reference = await approved.ResolveAsync(actor.Context.AccountId, actor.Project.ProjectId, "rpg");
            var read = await approved.ReadAsync(actor.Context.AccountId, actor.Project.ProjectId, reference);
            reads.Add(new { actor = actor.Label, read });
            var storage = store.CreateWorkspaceStorageService();
            foreach (var resource in owners)
            {
                // These are the ordinary metadata membership decisions. Only a matching
                // owner goes on to the public storage read and materializes a payload.
                var projectEligible = await store.ProjectBelongsToAccountAsync(actor.Context.AccountId, resource.Project.ProjectId);
                var snapshotEligible = snapshotEligibility.ListSnapshots(actor.Context.AccountId, resource.Project.ProjectId)
                    .Any(item => item.Manifest.SnapshotId == resource.Snapshot);
                string? readPayload = null;
                if (projectEligible && snapshotEligible)
                {
                    var eligible = storage.ListSnapshots(actor.Context.AccountId, resource.Project.ProjectId)
                        .Single(item => item.Manifest.SnapshotId == resource.Snapshot);
                    readPayload = Encoding.UTF8.GetString(eligible.Manifest.ReadProtectedContent()["owned.txt"]);
                }
                decisions.Add(new { actor = actor.Label, resource = resource.Label, projectEligible, snapshotEligible, readPayload });
            }
        }
        var inventories = new List<object>();
        object? generations = null;
        if (includeInventory)
        {
            var offline = new NoExternalInventoryCalls();
            var queue = new PhaseA.Platform.Runs.HeavyRunnerQueueService(null,
                PhaseA.Platform.Runs.HeavyRunnerQueueService.DefaultMaxConcurrentOtherRuns, node);
            var inventory = new ProjectAssetInventoryService(node, options, offline, offline, heavyRunnerQueue: queue);
            foreach (var owner in owners)
            {
                using var current = S206TestSupport.EnterCurrentContext(owner.Context);
                var id = owner.Project.ProjectId;
                var session = await store.CreateProjectIterationSessionAsync(owner.Context.AccountId, id,
                    "local", "local", "local", [new ProjectIterationGoalCreateCommand(1, "final", "final", null)]);
                var details = await store.GetLatestProjectIterationSessionAsync(id);
                Assert.NotNull(details);
                var goal = Assert.Single(details.Goals);
                var completedAt = DateTimeOffset.UtcNow.ToString("O");
                await store.UpdateProjectIterationGoalStatusAsync(goal.GoalId, "succeeded", "done", completedAt);
                await store.UpdateProjectIterationSessionStatusAsync(session.SessionId, "completed", 1, "done", null, completedAt);

                // With no generation candidates the real producer writes its ordinary cache locally.
                var refreshed = await inventory.GetInventoryAsync(owner.Context.AccountId, id, includeLlmJudgement: true, forceRefresh: true);
                var cachePath = Path.Combine(owner.Project.RepoPath, "_phasea", "asset-inventory-cache.json");
                var beforeRead = Hash(await File.ReadAllBytesAsync(cachePath));
                var read = await inventory.GetInventoryAsync(owner.Context.AccountId, id, includeLlmJudgement: true);
                var afterRead = Hash(await File.ReadAllBytesAsync(cachePath));
                var refreshRuns = (await node.ListRunsForProjectAsync(id))
                    .Where(run => run.RunType == "project-asset-inventory").ToArray();
                inventories.Add(new
                {
                    owner.Label, ProjectId = id, owner.Project.WorkspaceId,
                    refreshed, read, beforeRead, afterRead,
                    runs = refreshRuns.Select(run => new { run.Status, run.EvidenceJson }),
                });
            }
            if (includeGeneration)
                generations = await ReadPrivateCacheGenerationsAsync(approved, store, inventory, owners, source);
        }
        var privatePolicy = new List<object>();
        if (includeApprovedSourceMatrix)
        {
            foreach (var actor in owners)
            {
                using var current = S206TestSupport.EnterCurrentContext(actor.Context);
                foreach (var owner in owners)
                {
                    bool eligible;
                    try
                    {
                        node.DemandCurrent(actor.Context.AccountId, owner.Project.ProjectId, write: false);
                        eligible = true;
                    }
                    catch (UnauthorizedAccessException)
                    {
                        eligible = false;
                    }
                    privatePolicy.Add(new { actor = actor.Label, owner = owner.Label, eligible });
                }
            }
        }
        var sourceMatrix = includeApprovedSourceMatrix
            ? await ReadApprovedSourceVersionMatrixAsync(approved, store, owners, source, includeGeneration)
            : null;
        output.WriteLine("S206_S17_ELIGIBILITY:" + JsonSerializer.Serialize(new
        {
            reads, decisions, inventories,
            sourceMatrix, privatePolicy, generations,
            distinctOwners = owners.Select(x => x.Context.AccountId).Distinct().Count(),
            distinctWorkspaces = owners.Select(x => x.Project.WorkspaceId).Distinct().Count(),
            sourceHash = Hash(await File.ReadAllBytesAsync(source)),
        }));
    }

    // The local catalog, two projects and all observed runs belong to the same disposable fixture.
    [Fact]
    public Task OrdinaryApprovedSourceVersionMatrix()
        => ObserveOwnerEligibilityAsync(includeInventory: true, includeApprovedSourceMatrix: true);

    // ADR-0061 AD24: exercise the private cache and approved catalog with owned local data.
    [Fact]
    public Task OrdinaryApprovedSourceOwnerAndGeneration()
        => ObserveOwnerEligibilityAsync(includeInventory: true, includeApprovedSourceMatrix: true, includeGeneration: true);

    private static async Task<object> ReadPrivateCacheGenerationsAsync(
        NodeApprovedSourceReader approved, PhaseAMetadataStore store, ProjectAssetInventoryService inventory,
        List<(string Label, RequestContext Context, ProjectSnapshot Project, string Snapshot, string Payload)> owners,
        string source)
    {
        NodeProjectMetadata node = store;
        var first = owners[0];
        var second = owners[1];
        var account = first.Context.AccountId;
        var project = first.Project;
        var catalog = Path.Combine(Path.GetDirectoryName(source)!, "..", "..", "game-types.csv");
        var catalogBefore = Hash(await File.ReadAllBytesAsync(catalog));
        var sourceBefore = Hash(await File.ReadAllBytesAsync(source));

        var descriptors = new List<object>();
        foreach (var owner in owners)
        {
            using var current = S206TestSupport.EnterCurrentContext(owner.Context);
            var id = owner.Project.ProjectId;
            var reference = await approved.ResolveAsync(owner.Context.AccountId, id, "rpg");
            var own = await approved.ReadAsync(owner.Context.AccountId, id, reference);
            string? selectionRejection = null;
            try
            {
                await approved.ResolveAsync(owner.Context.AccountId, id, id);
            }
            catch (UnauthorizedAccessException ex)
            {
                selectionRejection = ex.Message;
            }
            descriptors.Add(new { owner.Label, privateDescriptor = id, own, selectionRejection });
        }

        using var firstContext = S206TestSupport.EnterCurrentContext(first.Context);
        var version = await approved.ResolveAsync(account, project.ProjectId, "rpg");
        Task<NodeApprovedSourceQuery> Query(string owner, string projectId) =>
            approved.QueryAsync(owner, projectId, version, "Approved", "contains-ordinal-v1");

        var initial = await Query(account, project.ProjectId);
        var initialHit = await Query(account, project.ProjectId);
        NodeApprovedSourceQuery secondMiss;
        NodeApprovedSourceQuery secondHit;
        using (S206TestSupport.EnterCurrentContext(second.Context))
        {
            secondMiss = await Query(second.Context.AccountId, second.Project.ProjectId);
            secondHit = await Query(second.Context.AccountId, second.Project.ProjectId);
        }
        const string alternateProject = "s49-alternate";
        var stableRoot = PhaseA.Platform.Workspaces.WorkspaceGenerationPaths.StorageRoot(project);
        var accountRoot = Path.GetDirectoryName(stableRoot)!;
        var alternate = Path.Combine(accountRoot, alternateProject);
        foreach (var child in new[] { "repo", "runtime", "meta" })
            Directory.CreateDirectory(Path.Combine(alternate, child));
        var created = await node.CreateProjectAsync(new(alternateProject, account, "Local alternate", "Local alternate",
            "manual", "default", false, [], alternate, Path.Combine(alternate, "repo"),
            Path.Combine(alternate, "runtime"), Path.Combine(alternate, "meta")));
        Assert.True(created.Succeeded);
        var primaryAfterOtherOwner = await Query(account, project.ProjectId);
        var alternateMiss = await Query(account, alternateProject);
        var alternateHit = await Query(account, alternateProject);
        var oldGenerationMiss = await Query(account, project.ProjectId);
        var oldGenerationHit = await Query(account, project.ProjectId);

        // Use the existing owned snapshot, real running restore record, and real active-path transaction.
        // This verifies a local cache boundary only and makes no native Runner or restore-publication claim.
        var oldCache = Path.Combine(project.RepoPath, "_phasea", "asset-inventory-cache.json");
        var oldCacheBefore = Hash(await File.ReadAllBytesAsync(oldCache));
        var generation = Path.Combine(stableRoot, ".s49-generations", "next");
        foreach (var child in new[] { "repo", "runtime", "meta" })
            Directory.CreateDirectory(Path.Combine(generation, child));
        await File.WriteAllTextAsync(Path.Combine(generation, "repo", "owned.txt"), first.Payload, new UTF8Encoding(false));
        var restoreRun = await node.CreateRunAsync(project.ProjectId, project.WorkspaceId, "workspace-restore");
        Assert.True(await node.TryAcquireRunnerLockAsync(project.ProjectId, restoreRun));
        await node.MarkRunStartedAsync(restoreRun);
        await node.ActivateWorkspaceGenerationAsync(project, restoreRun, first.Snapshot,
            "s49-owned-generation", generation, first.Context.CredentialId);
        var active = await node.GetProjectSnapshotAsync(project.ProjectId)
            ?? throw new InvalidOperationException("Own active generation must remain eligible.");
        var cache = Path.Combine(active.RepoPath, "_phasea", "asset-inventory-cache.json");
        var newCacheAbsent = !File.Exists(cache);
        owners[0] = (first.Label, first.Context, active, first.Snapshot, first.Payload);
        var generationMiss = await Query(account, project.ProjectId);
        var generationHit = await Query(account, project.ProjectId);
        var newInventory = await inventory.GetInventoryAsync(account, project.ProjectId, includeLlmJudgement: true);
        var newCacheAfterWrite = Hash(await File.ReadAllBytesAsync(cache));
        var cachedInventory = await inventory.GetInventoryAsync(account, project.ProjectId, includeLlmJudgement: true);
        return new
        {
            descriptors, initial, initialHit, secondMiss, secondHit, primaryAfterOtherOwner, alternateMiss,
            alternateHit, oldGenerationMiss, oldGenerationHit, generationMiss, generationHit,
            workspaceIdBefore = project.WorkspaceId, workspaceIdAfter = active.WorkspaceId,
            generationBefore = PhaseA.Platform.Workspaces.WorkspaceGenerationPaths.SourceGenerationId(project),
            generationAfter = PhaseA.Platform.Workspaces.WorkspaceGenerationPaths.SourceGenerationId(active),
            activePathMatches = StringComparer.OrdinalIgnoreCase.Equals(active.RepoPath, Path.Combine(generation, "repo")),
            oldCacheBefore, oldCacheAfter = Hash(await File.ReadAllBytesAsync(oldCache)),
            newCacheAbsent, newCacheAfterWrite, newCacheAfterRead = Hash(await File.ReadAllBytesAsync(cache)),
            newInventory, cachedInventory, catalogBefore, catalogAfter = Hash(await File.ReadAllBytesAsync(catalog)),
            sourceBefore, sourceAfter = Hash(await File.ReadAllBytesAsync(source)), version,
        };
    }

    private async Task<object> ReadApprovedSourceVersionMatrixAsync(
        NodeApprovedSourceReader approved, PhaseAMetadataStore store,
        List<(string Label, RequestContext Context, ProjectSnapshot Project, string Snapshot, string Payload)> owners,
        string source, bool observeIndependentAcceptance)
    {
        async Task<string> Decision(Func<Task> operation)
        {
            try
            {
                await operation();
                return "accepted";
            }
            catch (Exception error) when (error is UnauthorizedAccessException or InvalidDataException or FileNotFoundException)
            {
                return error.Message;
            }
        }

        using var firstContext = S206TestSupport.EnterCurrentContext(owners[0].Context);
        var account = owners[0].Context.AccountId;
        var project = owners[0].Project.ProjectId;
        var reference = await approved.ResolveAsync(account, project, "rpg");
        var before = await approved.ReadAsync(account, project, reference);
        var cold = await approved.QueryAsync(account, project, reference, "Approved", "contains-ordinal-v1");
        var warm = await approved.QueryAsync(account, project, reference, "Approved", "contains-ordinal-v1");
        var changedTerm = await approved.QueryAsync(account, project, reference, "Two", "contains-ordinal-v1");
        var changedImplementation = await approved.QueryAsync(account, project, reference, "Two", "contains-ignorecase-v1");
        var otherReference = new NodeApprovedSourceRef(reference.SourceId, reference.Version,
            new string('0', 64), reference.ApprovalRef);
        var noApproval = otherReference with { ContentHash = reference.ContentHash, ApprovalRef = "" };
        var noVersion = reference with { Version = "" };
        var unavailable = new Dictionary<string, string>
        {
            ["missingSource"] = await Decision(() => approved.ResolveAsync(account, project, "not-yet-published")),
            ["missingRef"] = await Decision(() => approved.ReadAsync(account, project, null!)),
            ["invalidHash"] = await Decision(() => approved.QueryAsync(account, project, otherReference, "Two", "contains-ignorecase-v1")),
            ["missingApproval"] = await Decision(() => approved.QueryAsync(account, project, noApproval, "Two", "contains-ignorecase-v1")),
            ["missingVersion"] = await Decision(() => approved.ReadAsync(account, project, noVersion)),
            ["missingScope"] = await Decision(() => approved.QueryAsync(account, "not-an-available-project", reference, "Two", "contains-ignorecase-v1")),
            ["invalidCopy"] = await Decision(() => approved.CopyAsync(account, project, otherReference)),
            ["unapprovedCopy"] = await Decision(() => approved.CopyAsync(account, project, noApproval)),
            ["unavailableCopyScope"] = await Decision(() => approved.CopyAsync(account, "not-an-available-project", reference)),
        };

        var unavailablePath = source + ".unavailable";
        File.Move(source, unavailablePath);
        try
        {
            unavailable["backingUnavailable"] = await Decision(
                () => approved.QueryAsync(account, project, reference, "Two", "contains-ignorecase-v1"));
        }
        finally
        {
            File.Move(unavailablePath, source);
        }
        var recovered = await approved.QueryAsync(account, project, reference, "Two", "contains-ignorecase-v1");

        var firstCopy = await approved.CopyAsync(account, project, reference);
        var firstPath = Path.Combine(owners[0].Project.RepoPath, firstCopy.RelativePath);
        var firstOriginal = Hash(await File.ReadAllBytesAsync(firstPath));
        NodeApprovedSourceCopy secondCopy;
        NodeApprovedSourceRead secondRead;
        NodeApprovedSourceQuery otherOwner;
        var second = owners[1];
        using (S206TestSupport.EnterCurrentContext(second.Context))
        {
            secondRead = await approved.ReadAsync(second.Context.AccountId, second.Project.ProjectId, reference);
            otherOwner = await approved.QueryAsync(second.Context.AccountId, second.Project.ProjectId,
                reference, "Two", "contains-ignorecase-v1");
            secondCopy = await approved.CopyAsync(second.Context.AccountId, second.Project.ProjectId, reference);
        }
        var secondPath = Path.Combine(second.Project.RepoPath, secondCopy.RelativePath);
        var secondOriginal = Hash(await File.ReadAllBytesAsync(secondPath));
        await File.WriteAllTextAsync(firstPath, "Private editable content of first fixture owner.", new UTF8Encoding(false));
        var edited = await approved.CopyAsync(account, project, reference);
        var editedRun = await store.GetRunSnapshotAsync(edited.RunId)
            ?? throw new InvalidOperationException("Approved copy run missing from owning store.");
        var editedRecorded = JsonSerializer.Deserialize<NodeApprovedSourceCopy>(editedRun.EvidenceJson ?? "{}")
            ?? throw new InvalidOperationException("Approved copy lineage missing from owning store.");
        var independentlyEdited = Hash(await File.ReadAllBytesAsync(firstPath));

        const string independentProjectId = "s49-independent";
        string? independentAcceptanceId = null;
        string[]? independentRunsBefore = null;
        RunSnapshot? independentBefore = null;
        bool? requiresValidationBefore = null;
        if (observeIndependentAcceptance)
        {
            using var independent = S206TestSupport.EnterCurrentContext(second.Context);
            NodeProjectMetadata node = store;
            var workspaceRoot = Path.GetDirectoryName(Path.GetDirectoryName(second.Project.WorkspaceRootPath)!)!;
            var layout = PhaseA.Platform.Workspaces.WorkspaceLayoutBuilder.Build(workspaceRoot, second.Context.AccountId, independentProjectId);
            Directory.CreateDirectory(layout.RepoPath);
            var created = await node.CreateProjectAsync(new(independentProjectId, second.Context.AccountId, "Independent",
                "Independent", "manual", "default", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
            Assert.True(created.Succeeded);
            var independentProject = await node.GetProjectSnapshotAsync(independentProjectId)
                ?? throw new InvalidOperationException("Own independent acceptance project unavailable.");
            // Existing accepted baseline for the local fixture. The independent acceptance
            // has no approved-source reference and is distinct from the approved copy runs.
            independentAcceptanceId = await node.CreateRunAsync(independentProject.ProjectId,
                independentProject.WorkspaceId, "prototype-7day-playable");
            await node.MarkRunStartedAsync(independentAcceptanceId);
            await node.CompleteRunAsync(independentAcceptanceId, "succeeded", 0, "Local acceptance baseline", "",
                """{"validation_only":true,"prototype_completion":{"succeeded":true}}""", CancellationToken.None);
            independentBefore = await node.GetRunSnapshotAsync(independentAcceptanceId);
            independentRunsBefore = (await node.ListRunsForProjectAsync(independentProjectId)).Select(run => run.RunType).Order().ToArray();
            requiresValidationBefore = await node.RequiresRestoreValidationAsync(second.Context.AccountId, independentProject.ProjectId);
        }

        var oldKeyBeforeUpdate = await approved.QueryAsync(account, project, reference, "Approved", "contains-ordinal-v1");
        var oldKeyWasWarm = await approved.QueryAsync(account, project, reference, "Approved", "contains-ordinal-v1");
        var guideRoot = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(source)!, "..", ".."));
        var nextSource = Path.Combine(guideRoot, "versions", "two", "rpg.md");
        Directory.CreateDirectory(Path.GetDirectoryName(nextSource)!);
        await File.WriteAllTextAsync(nextSource, "Approved next version.", new UTF8Encoding(false));
        await PublishCatalogAsync(Path.Combine(guideRoot, "game-types.csv"), "versions/two/rpg.md", "S93 revised approved version");
        var newReference = await approved.ResolveAsync(account, project, "rpg");
        var newRead = await approved.ReadAsync(account, project, newReference);
        var priorVersion = await Decision(() => approved.QueryAsync(account, project, reference, "Approved", "contains-ordinal-v1"));
        var priorCopy = await Decision(() => approved.CopyAsync(account, project, reference));
        var refreshed = await approved.QueryAsync(account, project, newReference, "Approved", "contains-ordinal-v1");
        var ownRuns = (await ((NodeProjectMetadata)store).ListRunsForProjectAsync(project))
            .Where(run => run.RunType == "approved-source-copy").Select(run => run.RunId).Order().ToArray();
        RunSnapshot? independentAfter = null;
        string[]? independentRunsAfter = null;
        bool? requiresValidationAfter = null;
        if (independentAcceptanceId is not null)
        {
            using var independent = S206TestSupport.EnterCurrentContext(second.Context);
            NodeProjectMetadata node = store;
            independentAfter = await node.GetRunSnapshotAsync(independentAcceptanceId);
            independentRunsAfter = (await node.ListRunsForProjectAsync(independentProjectId)).Select(run => run.RunType).Order().ToArray();
            requiresValidationAfter = await node.RequiresRestoreValidationAsync(second.Context.AccountId, independentProjectId);
        }
        return new
        {
            before, cold, warm, changedTerm, changedImplementation, recovered, secondRead, otherOwner,
            oldKeyBeforeUpdate, oldKeyWasWarm,
            firstCopy, secondCopy, edited, editedRecorded, editedRunProject = editedRun.ProjectId,
            editedRunStatus = editedRun.Status, firstOriginal, secondOriginal, independentlyEdited, ownRuns,
            firstAfterUpdate = Hash(await File.ReadAllBytesAsync(firstPath)),
            secondAfterUpdate = Hash(await File.ReadAllBytesAsync(secondPath)),
            originalAfterUpdate = Hash(await File.ReadAllBytesAsync(source)),
            newSourceDigest = Hash(await File.ReadAllBytesAsync(nextSource)),
            differentPaths = !StringComparer.Ordinal.Equals(firstPath, secondPath),
            unavailable, priorVersion, priorCopy, newRead, refreshed, project,
            independentProjectId, independentAcceptanceId, independentBefore, independentAfter,
            independentRunsBefore, independentRunsAfter, requiresValidationBefore, requiresValidationAfter,
        };
    }

    private sealed class NoExternalInventoryCalls : PhaseA.Platform.Llm.ICodexChatClient,
        PhaseA.Platform.Workspaces.IProjectWorkspaceSeeder
    {
        public Task<PhaseA.Platform.Llm.CodexChatClientResult> CompleteAsync(string projectRoot, string model,
            string prompt, PhaseA.Platform.Llm.CodexChatClientOptions? options = null, string? billingApiKeyName = null,
            CancellationToken cancellationToken = default) =>
            throw new InvalidOperationException("An empty local inventory must not call a model.");

        public void EnsureSeeded(string projectRepoPath) =>
            throw new InvalidOperationException("An empty local inventory does not need a workspace seed.");
    }

    [Fact]
    public async Task FourLocalAuthorityObservations()
    {
        const string projectId = "s35";
        const string sourceText = "Shared version in the approved catalog.";
        const string privateText = "Private edit stays with its owning project.";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        NodeProjectMetadata node = fixture.Store;
        var project = await node.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned project required for the local contract.");
        var repository = S206TestSupport.CreateOwnedFixtureRoot("s35-repository-");
        var guides = Path.Combine(repository, "docs", "game-type-guides");
        var source = Path.Combine(guides, "versions", "one", "rpg.md");
        Directory.CreateDirectory(Path.GetDirectoryName(source)!);
        await File.WriteAllTextAsync(source, sourceText, new UTF8Encoding(false));
        await PublishCatalogAsync(Path.Combine(guides, "game-types.csv"), "versions/one/rpg.md", "S35 approved source");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_REPOSITORY_ROOT"] = repository,
            ["HOSTED_WORKSPACE_ROOT"] = project.WorkspaceRootPath,
        });
        var approved = new NodeApprovedSourceReader(node, repository, project.WorkspaceRootPath,
            () => new PhaseA.Platform.Prototypes.GameTypeGuideCatalog(options));
        var reference = await approved.ResolveAsync(fixture.AccountId, projectId, "rpg");
        var first = await approved.QueryAsync(fixture.AccountId, projectId, reference, "Shared", "contains-ordinal-v1");
        var second = await approved.QueryAsync(fixture.AccountId, projectId, reference, "Shared", "contains-ordinal-v1");
        var differentInputs = await approved.QueryAsync(fixture.AccountId, projectId, reference, "Private", "contains-ordinal-v1");
        var sourceUnavailable = false;
        try { await approved.ResolveAsync(fixture.AccountId, projectId, "ordinary-unlisted-guide"); }
        catch (UnauthorizedAccessException e) when (e.Message == "source_not_in_protected_approved_catalog")
        {
            sourceUnavailable = true;
        }

        var copy = await approved.CopyAsync(fixture.AccountId, projectId, reference);
        var copyPath = Path.GetFullPath(Path.Combine(project.RepoPath, copy.RelativePath));
        Assert.True(copyPath.StartsWith(project.RepoPath + Path.DirectorySeparatorChar, StringComparison.Ordinal));
        var beforeEdit = Hash(await File.ReadAllBytesAsync(copyPath));
        await File.WriteAllTextAsync(copyPath, privateText, new UTF8Encoding(false));
        var read = await approved.ReadAsync(fixture.AccountId, projectId, reference);

        var observationRunId = await node.CreateRunAsync(projectId, project.WorkspaceId, "s35-local-control");
        await node.MarkRunStartedAsync(observationRunId);
        await node.CompleteRunAsync(observationRunId, "succeeded", 0, "Independent local result", "", "{}", CancellationToken.None);
        var run = await node.GetRunSnapshotAsync(observationRunId);
        var copyRun = await node.GetRunSnapshotAsync(copy.RunId);
        var ownedAfter = await node.GetProjectSnapshotAsync(projectId);

        var now = DateTimeOffset.UtcNow;
        var available = new NodeNoticePublication("s35-visible", 1, "Ordinary visible notice", "account", fixture.AccountId,
            now.AddMinutes(-1), now.AddHours(1), true, 1, "s35-local-change");
        var publisher = fixture.Store.CreateNoticePublisher();
        var published = await publisher.PublishAsync(available);
        var scheduled = await publisher.PublishAsync(available with
        {
            NoticeId = "s35-later",
            ChangeRevision = 2,
            ChangeRef = "s35-scheduled-change",
            ValidFromUtc = now.AddHours(2),
            ValidUntilUtc = now.AddHours(3),
        });
        var notices = fixture.Store.CreateNoticeReader();
        var beforeRead = await notices.DetailAsync(available.NoticeId);
        var marked = await notices.MarkReadAsync(available.NoticeId, available.Revision);
        var afterRead = await notices.DetailAsync(available.NoticeId);
        var future = await notices.DetailAsync("s35-later");
        output.WriteLine("S206_S35_LOCAL_LAYERS:" + JsonSerializer.Serialize(new
        {
            projectId, owner = fixture.AccountId, workspace = project.WorkspaceId, ownedAfter,
            reference, first, second, differentInputs, sourceUnavailable, read, copy, beforeEdit,
            nowPrivate = Hash(await File.ReadAllBytesAsync(copyPath)),
            sourceBytes = Hash(await File.ReadAllBytesAsync(source)),
            actualPrivateText = await File.ReadAllTextAsync(copyPath),
            run, copyRun, published, scheduled, beforeRead, marked, afterRead, future,
            visible = await notices.ListAsync(),
        }));
    }

    [Fact]
    public async Task LocalApprovedSourceCopyReceiptObservations()
    {
        const string projectId = "s21-local-source-project";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
            ?? throw new InvalidOperationException("Owned source project fixture unavailable.");
        var repository = S206TestSupport.CreateOwnedFixtureRoot("s21-approved-repository-");
        var guides = Path.Combine(repository, "docs", "game-type-guides");
        var source = Path.Combine(guides, "versions", "one", "rpg.md");
        Directory.CreateDirectory(Path.GetDirectoryName(source)!);
        const string content = "Approved local source for an ordinary independent copy.";
        await File.WriteAllTextAsync(source, content, new UTF8Encoding(false));
        await PublishCatalogAsync(Path.Combine(guides, "game-types.csv"), "versions/one/rpg.md", "Local source contract");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_REPOSITORY_ROOT"] = repository,
            ["HOSTED_WORKSPACE_ROOT"] = project.WorkspaceRootPath,
        });
        var reader = new NodeApprovedSourceReader(fixture.Store, repository, project.WorkspaceRootPath,
            () => new PhaseA.Platform.Prototypes.GameTypeGuideCatalog(options));

        var reference = await reader.ResolveAsync(fixture.AccountId, projectId, "rpg");
        var read = await reader.ReadAsync(fixture.AccountId, projectId, reference);
        var copy = await reader.CopyAsync(fixture.AccountId, projectId, reference);
        var copyPath = Path.GetFullPath(Path.Combine(project.RepoPath, copy.RelativePath));
        Assert.True(copyPath.StartsWith(project.RepoPath + Path.DirectorySeparatorChar, StringComparison.Ordinal));
        var bytesCopied = Hash(await File.ReadAllBytesAsync(copyPath));
        var run = await fixture.Store.GetRunSnapshotAsync(copy.RunId);
        Assert.NotNull(run);
        Assert.NotNull(run.EvidenceJson);
        var receipt = JsonSerializer.Deserialize<JsonElement>(run.EvidenceJson);
        await File.WriteAllTextAsync(copyPath, "Independent edit in the owned workspace", new UTF8Encoding(false));

        output.WriteLine("S206_S21_LOCAL_COPY:" + JsonSerializer.Serialize(new
        {
            projectId, reference, read, copy, receipt, bytesCopied, content,
            receiptProjectId = run.ProjectId, run.RunType, run.Status,
            sourceHash = Hash(await File.ReadAllBytesAsync(source)),
            editedHash = Hash(await File.ReadAllBytesAsync(copyPath)),
        }));
    }

    private static string Hash(byte[] value)=>Convert.ToHexString(SHA256.HashData(value)).ToLowerInvariant();

    private static async Task<object> ObserveAsync(string scenario) =>
        await SchedulerTestProcess.ObserveAsync(ObserveAsyncBody, scenario);

    [SchedulerCase]
    private static async Task<object> ObserveAsyncBody(string scenario)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        var repository=Path.Combine(f.Root,"protected-approved-repository");
        var guides=Path.Combine(repository,"docs","game-type-guides");
        var catalog=Path.Combine(guides,"game-types.csv");
        var first=Path.Combine(guides,"versions","one","rpg.md");
        Directory.CreateDirectory(Path.GetDirectoryName(first)!);
        const string original="Alpha shared approved version one.\nPrivate projects are separate.\n";
        await File.WriteAllTextAsync(first,original,new UTF8Encoding(false));
        await PublishCatalogAsync(catalog,"versions/one/rpg.md","Approved one");
        var approvedHash=Hash(await File.ReadAllBytesAsync(first));
        var approvalHash=Hash(await File.ReadAllBytesAsync(catalog));
        // The real startup reconciler removes unfinished bootstrap projects by design.
        // These are ready read/copy fixtures, not abandoned initialization attempts.
        foreach(var resource in new[]{f.First,f.Second,f.Admin})
            await f.Store.SetProjectBootstrapStatusAsync(resource.Project.ProjectId,"succeeded",null);
        await using var host=await SourceHost.StartAsync(f,repository);
        var type=typeof(ProjectAssetInventoryService).Assembly.GetType("PhaseA.Platform.Readback.NodeApprovedSourceReader");
        var reader=type is null?null:host.Host.Services.GetService(type);
        var identities=new[]{f.First.AccountId,f.Second.AccountId};
        // Independently reopen the real declared metadata owner for fixture ownership.
        var reopenedStore=new PhaseAMetadataStore(f.ConnectionString,f.Options);
        var owned=new List<bool>();
        foreach(var resource in new[]{f.First,f.Second})
        {
            using var current=S206TestSupport.EnterCurrentContext(resource.Context);
            var actual=await reopenedStore.GetProjectSnapshotAsync(resource.Project.ProjectId);
            owned.Add(actual?.AccountId==resource.AccountId);
        }
        if(reader is null)
            return new {scenario,available=false,identities,owned,approvedHash,approvalHash,
                actualProgramBuilt=host.Host is not null,caseAttempts=4,
                missing="Approved local source operation unavailable from actual protected Program"};
        JsonElement reference;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
            reference=await CallAsync(reader,"ResolveAsync",f.First.AccountId,f.First.Project.ProjectId,"rpg");
        var cases=new List<object>();
        foreach(var resource in new[]{f.First,f.Second})
        {
            using var current=S206TestSupport.EnterCurrentContext(resource.Context);
            var read=await CallAsync(reader,"ReadAsync",resource.AccountId,resource.Project.ProjectId,reference);
            var forged=JsonSerializer.SerializeToElement(new {SourceId=resource.Project.RepoPath,
                Version=reference.GetProperty("Version").GetString(),ContentHash=approvedHash,
                ApprovalRef=reference.GetProperty("ApprovalRef").GetString()});
            var denied=await DeniedAsync(()=>CallAsync(reader,"ReadAsync",resource.AccountId,resource.Project.ProjectId,forged));
            cases.Add(new {account=resource.AccountId,read,privateAsSourceDenied=denied,
                privateHash=Hash(await File.ReadAllBytesAsync(Path.Combine(resource.Project.RepoPath,"private.txt")))});
        }
        var approvalUnchanged=approvalHash==Hash(await File.ReadAllBytesAsync(catalog));
        if(scenario=="accounts")
            return new {scenario,available=true,identities,owned,approvedHash,approvalHash,reference,cases,approvalUnchanged};
        if(scenario=="copy")
        {
            var copies=new List<object>();
            var copyPaths=new List<string>();
            foreach(var resource in new[]{f.First,f.Second})
            {
                using var current=S206TestSupport.EnterCurrentContext(resource.Context);
                var copied=await CallAsync(reader,"CopyAsync",resource.AccountId,resource.Project.ProjectId,reference);
                var relative=copied.GetProperty("RelativePath").GetString()!;
                var path=Path.GetFullPath(Path.Combine(resource.Project.RepoPath,relative));
                if(!path.StartsWith(resource.Project.RepoPath+Path.DirectorySeparatorChar,StringComparison.Ordinal))
                    throw new InvalidOperationException("Copy result escaped the real owned repository");
                var initial=await File.ReadAllBytesAsync(path);
                await File.WriteAllTextAsync(path,"Independent edit by "+resource.AccountId,new UTF8Encoding(false));
                copyPaths.Add(path);
                copies.Add(new {account=resource.AccountId,copied,initialHash=Hash(initial),editedHash=Hash(await File.ReadAllBytesAsync(path))});
            }
            var before=await Task.WhenAll(copyPaths.Select(path=>File.ReadAllBytesAsync(path)));
            var second=Path.Combine(guides,"versions","two","rpg.md");Directory.CreateDirectory(Path.GetDirectoryName(second)!);
            const string updated="Beta approved version two.\n";
            await File.WriteAllTextAsync(second,updated,new UTF8Encoding(false));
            await PublishCatalogAsync(catalog,"versions/two/rpg.md","Approved two");
            JsonElement newReference,newRead;
            using(S206TestSupport.EnterCurrentContext(f.First.Context))
            {
                newReference=await CallAsync(reader,"ResolveAsync",f.First.AccountId,f.First.Project.ProjectId,"rpg");
                newRead=await CallAsync(reader,"ReadAsync",f.First.AccountId,f.First.Project.ProjectId,newReference);
            }
            var after=await Task.WhenAll(copyPaths.Select(path=>File.ReadAllBytesAsync(path)));
            return new {scenario,available=true,identities,owned,approvedHash,approvalHash,reference,cases,approvalUnchanged,
                copies,newReference,newRead,expectedUpdated=updated,updatedHash=Hash(await File.ReadAllBytesAsync(second)),
                before=before.Select(Hash).ToArray(),after=after.Select(Hash).ToArray(),
                originalUnchanged=approvedHash==Hash(await File.ReadAllBytesAsync(first))};
        }
        var observations=new List<object>();
        async Task Query(string label,S206AuthorityFixture.Resource resource,JsonElement referenceValue,string term,string implementation)
        {
            using var current=S206TestSupport.EnterCurrentContext(resource.Context);
            var result=await CallAsync(reader,"QueryAsync",resource.AccountId,resource.Project.ProjectId,referenceValue,term,implementation);
            observations.Add(new {label,account=resource.AccountId,result});
        }
        await Query("parameter-first",f.First,reference,"Alpha","contains-ordinal-v1");
        await Query("parameter-hit",f.First,reference,"Alpha","contains-ordinal-v1");
        await Query("parameter-change",f.First,reference,"absent","contains-ordinal-v1");
        await Query("case-sensitive",f.First,reference,"alpha","contains-ordinal-v1");
        await Query("implementation-change",f.First,reference,"alpha","contains-ignorecase-v1");
        await Query("implementation-hit",f.First,reference,"alpha","contains-ignorecase-v1");
        await Query("visibility-change",f.Second,reference,"alpha","contains-ignorecase-v1");
        await Query("visibility-hit",f.Second,reference,"alpha","contains-ignorecase-v1");
        // A project cannot impersonate either the protected catalog or the host cache.
        var imitation=Path.Combine(f.First.Project.RepoPath,"docs","game-type-guides");Directory.CreateDirectory(imitation);
        await File.WriteAllTextAsync(Path.Combine(imitation,"game-types.csv"),"attacker-controlled imitation");
        await File.WriteAllTextAsync(Path.Combine(f.First.Project.RepoPath,"shared-query-cache.json"),"{\"Matched\":false}");
        await Query("project-imitation",f.Second,reference,"alpha","contains-ignorecase-v1");
        // Change the protected catalog version while preserving the approved source bytes.
        await PublishCatalogAsync(catalog,"versions/one/rpg.md","Approved same bytes new catalog revision");
        JsonElement currentReference;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
            currentReference=await CallAsync(reader,"ResolveAsync",f.First.AccountId,f.First.Project.ProjectId,"rpg");
        await Query("version-change",f.First,currentReference,"alpha","contains-ignorecase-v1");
        await Query("version-hit",f.First,currentReference,"alpha","contains-ignorecase-v1");
        bool oldDenied,badHashDenied,corruptSourceDenied,revokedDenied,foreignProjectDenied;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            oldDenied=await DeniedAsync(()=>CallAsync(reader,"QueryAsync",f.First.AccountId,f.First.Project.ProjectId,reference,"alpha","contains-ignorecase-v1"));
            var altered=JsonSerializer.SerializeToElement(new {SourceId="rpg",Version=currentReference.GetProperty("Version").GetString(),
                ContentHash=new string('0',64),ApprovalRef=currentReference.GetProperty("ApprovalRef").GetString()});
            badHashDenied=await DeniedAsync(()=>CallAsync(reader,"QueryAsync",f.First.AccountId,f.First.Project.ProjectId,altered,"alpha","contains-ignorecase-v1"));
            await File.WriteAllTextAsync(first,"Corrupted protected source",new UTF8Encoding(false));
            corruptSourceDenied=await DeniedAsync(()=>CallAsync(reader,"QueryAsync",f.First.AccountId,f.First.Project.ProjectId,currentReference,"alpha","contains-ignorecase-v1"));
            await File.WriteAllTextAsync(first,original,new UTF8Encoding(false));
            foreignProjectDenied=await DeniedAsync(()=>CallAsync(reader,"QueryAsync",f.First.AccountId,f.Second.Project.ProjectId,currentReference,"alpha","contains-ignorecase-v1"));
        }
        // Pressure the real finite policy, rather than testing a local cache model.
        for(var i=0;i<40;i++)await Query("pressure-"+i,f.First,currentReference,"missing-"+i,"contains-ordinal-v1");
        await Query("evicted-original",f.First,currentReference,"alpha","contains-ignorecase-v1");
        await Query("recomputed-hit",f.First,currentReference,"alpha","contains-ignorecase-v1");
        await f.FaultAsync(f.First,"revoked");
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
            revokedDenied=await DeniedAsync(()=>CallAsync(reader,"QueryAsync",f.First.AccountId,f.First.Project.ProjectId,currentReference,"alpha","contains-ignorecase-v1"));
        return new {scenario,available=true,identities,owned,approvedHash,approvalHash,reference,cases,approvalUnchanged,
            currentReference,observations,oldDenied,badHashDenied,corruptSourceDenied,revokedDenied,foreignProjectDenied,
            protectedSourceUnchanged=approvedHash==Hash(await File.ReadAllBytesAsync(first))};
    }

    private static async Task PublishCatalogAsync(string path,string fragment,string name)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        await File.WriteAllTextAsync(path,"id,name,description,genre_tags,fragment_file\nrpg,"+name+",Approved repository guide,rpg,"+fragment+"\n",new UTF8Encoding(false));
    }

    private static async Task<bool> DeniedAsync(Func<Task<JsonElement>> operation)
    {
        try {await operation();return false;}
        catch(UnauthorizedAccessException){return true;}
        catch(InvalidDataException){return true;}
    }

    private static async Task<JsonElement> CallAsync(object target,string name,params object?[] values)
    {
        var method=target.GetType().GetMethod(name,BindingFlags.Public|BindingFlags.Instance)
            ??throw new InvalidOperationException("Present approved adapter lacks the required actual operation");
        var parameters=method.GetParameters();var args=new object?[parameters.Length];
        for(var i=0;i<args.Length;i++)
            args[i]=i<values.Length?(values[i] is JsonElement element?JsonSerializer.Deserialize(element.GetRawText(),parameters[i].ParameterType):values[i]):
                parameters[i].HasDefaultValue?parameters[i].DefaultValue:throw new InvalidOperationException("Unbound operation parameter");
        Task task;
        try {task=(Task)method.Invoke(target,args)!;}
        catch(TargetInvocationException ex) when(ex.InnerException is UnauthorizedAccessException or InvalidDataException){throw ex.InnerException;}
        await task;var value=task.GetType().GetProperty("Result")?.GetValue(task);
        return JsonSerializer.SerializeToElement(value,value?.GetType()??typeof(object));
    }

    private sealed class SourceHost(S206AuthorityFixture fixture,IHost host,Task program,Dictionary<string,string?> previous,TextWriter oldOut,TextWriter oldError,StringWriter logOut,StringWriter logError):IAsyncDisposable
    {
        private bool _disposed;
        internal IHost Host=>host;
        internal string CapturedLogs=>logOut.ToString()+logError.ToString();
        internal static async Task<SourceHost> StartAsync(S206AuthorityFixture f,string repositoryRoot,string roles="entry,production")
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
                {if(e.Key=="HostBuilt" && e.Value is IHost h)source.TrySetResult(h);}));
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
                return new SourceHost(f,host,program,previous,oldOut,oldError,logOut,logError);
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
            try{await host.StopAsync();await program.WaitAsync(TimeSpan.FromSeconds(20));}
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
