"""ADR-0061 AD17/19/21: S71 recovery admission, staging and activation contracts."""

from pathlib import Path
import re

import pytest

from s206_retained_recovery_trx import read_fact

ROOT = Path.cwd()
CASES = "PhaseA.Platform.Tests.NodeIdentity."
SOURCE = ROOT / "PhaseA.Platform"


def source(path, start, stop=None):
    text = (SOURCE / path).read_text(encoding="utf-8-sig").split(start, 1)[1]
    return text.split(stop, 1)[0] if stop else text


def ordered(text, *anchors):
    before = -1
    for anchor in anchors:
        position = text.find(anchor, before + 1)
        if position < 0:
            return False
        before = position
    return True


def require(failure_id, conditions):
    failed = [description for description, passed in conditions if not passed]
    if failed:
        marker = "FAILURE_ID:" + "S206_" + failure_id
        print(marker, flush=True)
        raise AssertionError(f"{marker} | " + "; ".join(failed))


def run_fact(tmp_path_factory, test_name, marker=None):
    return read_fact(ROOT, test_name, marker)


@pytest.fixture(scope="module")
def closed_production(tmp_path_factory):
    return run_fact(tmp_path_factory, CASES + "NodeRoleClosureTests.S24OrdinaryDurableAndRunnerAdmissionObservations",
                    "S206_S24_DURABLE_RUNNER_ROLES:")


@pytest.fixture(scope="module")
def activation(tmp_path_factory):
    return run_fact(
        tmp_path_factory,
        CASES + "S58RestoreActivationTests.OwnedActivationKeepsRunHistoryAndPinsRevalidationToTheCommittedGeneration",
        "S206_S58_OWNED_ACTIVATION:",
    )


def http_worker():
    return source("Program.cs", "static async Task<IResult> HandleDurableWorkspaceOperationAsync(",
                  "durable workspace operation executor is not connected")


def restore_core():
    return source("Workspaces/RestoreService.cs", "private RestoreAttempt RestoreCore(",
                  "private static RunnerIsolationDescriptor? RequireCurrentRestoreDestination(")


def activation_owner():
    return source("Data/PhaseAMetadataStore.WorkspaceRecovery.cs",
                  "public async Task ActivateWorkspaceGenerationAsync(",
                  "private async Task DemandWorkspaceActivationAuthorityAsync(")


def has_current_guard(text):
    # A role-only or generic process admission check does not establish project locality.
    return bool(re.search(
        r"\b(?:Demand|Check|Require|Validate|Authorize|Read|Can|Has|Is)\w*"
        r"(?:CurrentNode|CurrentLocal|RecoveryOwner|ProjectAuthority|RecoveryEligibility)\w*\(",
        text, re.IGNORECASE,
    ))


@pytest.mark.cer_assertion(
    "S206_RECOVERY_ADMISSION_CHECKS_CURRENT_ROLE_HOME_AND_ACTUAL_NODE_BOUNDARY",
    "S206_RECOVERY_ADMISSION_CHECKS_CURRENT_ROLE_HOME_AND_ACTUAL_NODE_DECISION",
)
def test_recovery_admission_checks_current_role_home_and_actual_node(tmp_path_factory, closed_production):
    entry = run_fact(tmp_path_factory, CASES + "NodeRoleClosureTests.S24EntryOnlyBrowserAndHttpObservations",
                     "S206_S24_ENTRY_HTTP_ROLES:")
    catalog = run_fact(tmp_path_factory, CASES + "S11RestoreAdmissionTests.MissingPackageLeavesTheOwnedRestoreQueueIdle",
                       "S206_S11_RESTORE_ADMISSION:")
    raw_store_admission = source("Data/PhaseAMetadataStore.cs", "public async Task<RunSnapshot> GetOrCreateProjectOperationRunAsync(",
                                 "public async Task MarkRunStartedAsync(")
    route_before_admit = http_worker().split("GetOrCreateProjectOperationRunAsync(", 1)[0]
    require("RECOVERY_ADMISSION_CHECKS_CURRENT_ROLE_HOME_AND_ACTUAL_NODE", [
        ("entry-only requests leave project and run rows unchanged",
         entry["runsUnchanged"] and entry["projectsUnchanged"]
         and all(entry["observed"][name] == "role_disabled" for name in ("snapshot", "snapshot-restore", "package-restore"))),
        ("missing packages cannot admit work",
         catalog["FailureCode"] == "package_not_found" and catalog["queueIdle"]
         and catalog["noOperation"] and catalog["noRunnerLock"] and catalog["databaseUnchanged"]),
        ("closing production admits no duplicate durable operation",
         closed_production["ownedSnapshotControl"] and closed_production["fixturePathsAndBytesUnchanged"]),
        ("the common durable route or its store checks fresh local authority before persisting a run",
         has_current_guard(route_before_admit) or has_current_guard(raw_store_admission.split("INSERT INTO runs", 1)[0])),
    ])


@pytest.mark.cer_assertion(
    "S206_RECOVERY_PRESERVES_LIVE_PUBLICATION_AND_LOCAL_OWNER_BOUNDARY",
    "S206_RECOVERY_PRESERVES_LIVE_PUBLICATION_AND_LOCAL_OWNER_DECISION",
)
def test_recovery_preserves_live_publication_and_local_owner(tmp_path_factory):
    local = run_fact(tmp_path_factory, CASES + "NodePersistenceTests.RestartRecoveryChecksCurrentLocalOwnerAndPriorGates",
                     "S206_S12_RECOVERY_AUTHORITY:")
    run_fact(tmp_path_factory,
             "PhaseA.Platform.Tests.PhaseB.Repair.S51BoundaryTests.Reconciliation_PreservesPublicationCompletedByActiveLockOwner")
    recovery = source("Workspaces/RestoreService.cs", "private void ReconcileInterruptedAttempts(",
                      "private void ReconcileAttemptDirectories(")
    before_reconciliation = recovery.split("ReconcileAttemptDirectories(", 1)[0]
    require("RECOVERY_PRESERVES_LIVE_PUBLICATION_AND_LOCAL_OWNER", [
        ("run recovery respects the held cleanup and ordinary local owner",
         local["heldCount"] == 0 and local["heldUnchanged"] and local["node"] == local["home"] == "current-home"
         and local["homeUntouched"] and local["untouched"]
         and local["currentOwner"] == "eligible" and local["recovered"] == 1 and local["lockReleased"]),
        ("restore journal classification follows acquisition and a fresh staging-status check",
         ordered(recovery, "AcquireCrossProcessCoordination(", "SELECT status FROM restore_attempts", "ReconcileAttemptDirectories(")),
        ("restore journal reconciliation independently rechecks actual project locality before effects",
         has_current_guard(before_reconciliation)
         or all(field in before_reconciliation for field in ("JOIN projects", "home_node_id", "node_id"))),
    ])


@pytest.mark.cer_assertion(
    "S206_RUN_PACKAGE_SNAPSHOT_RETAIN_EXISTING_PROJECT_WORKSPACE_MANIFEST_BINDING_BOUNDARY",
    "S206_RUN_PACKAGE_SNAPSHOT_RETAIN_EXISTING_PROJECT_WORKSPACE_MANIFEST_BINDING_DECISION",
)
def test_run_package_snapshot_retain_existing_project_workspace_manifest_binding(tmp_path_factory):
    observed = run_fact(
        tmp_path_factory, CASES + "S58HistoricalContentIdentityTests.ReadbackPreservesExistingOwnedArtifactAndSnapshotIdentities",
        "S206_S58_OWNED_CONTENT_STABILITY:",
    )
    readback = source("Readback/ArtifactReadbackService.cs", "public async Task<RunSnapshot?> GetRunForAccountAsync(",
                      "public async Task<IReadOnlyList<ArtifactSnapshot>> ListArtifactsForRunAsync(")
    run_store = source("Data/PhaseAMetadataStore.cs", "public async Task<RunSnapshot?> GetRunSnapshotAsync(",
                       "private static async Task<RunSnapshot?> GetRunForAccountAsync(")
    package = source("Readback/ProjectPackageRestoreService.cs", "public async Task<ProjectPackageRestoreAdmission> AdmitAsync(",
                     "private async Task ExecuteAsync(")
    storage = source("Workspaces/WorkspaceStorageService.cs", "private void DemandCurrentSnapshotBinding(",
                     "public void SoftDeleteSnapshot(")
    require("RUN_PACKAGE_SNAPSHOT_RETAIN_EXISTING_PROJECT_WORKSPACE_MANIFEST_BINDING", [
        ("ordinary run, package and snapshot preserve the same owned relation and original hashes",
         observed["ExactOwnedRelation"] and observed["Effects"] == 0 and observed["Status"] == "succeeded"
         and observed["ManifestSchema"] == "snapshot-manifest/v1"
         and all(len(observed[field]) == 64 for field in ("PackageHash", "SourceHash", "ManifestHash"))),
        ("package admission preserves both manifest and workspace match", ordered(
            package, "project.AccountId != context.AccountId", "item.Manifest.SnapshotId == package.SnapshotId",
            "item.Manifest.WorkspaceId == project.WorkspaceId", "store.GetOrCreateProjectOperationRunAsync(")),
        ("snapshot root and workspace are checked against the persistent owner binding",
         all(binding in storage for binding in ("w.id=$workspace", "w.project_id=$project", "p.account_id=$account",
                                                "current_workspace_binding_required"))),
        ("run readback adds the workspace relationship to its project and account check",
         ordered(readback, "GetRunSnapshotAsync(", "GetProjectSnapshotAsync(", "project.AccountId", ": run")
         and ("WorkspaceId" in readback
              or all(value in run_store for value in ("JOIN workspaces", "workspace_id", "project_id")))),
    ])


@pytest.mark.cer_assertion(
    "S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_STAGING_BOUNDARY",
    "S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_STAGING_DECISION",
)
def test_current_physical_guard_precedes_each_recovery_staging(closed_production):
    acl_branch = http_worker().split('if (operationType == "workspace-acl-repair")', 1)[1]
    package = source("Readback/ProjectPackageRestoreService.cs", "private async Task ExecuteAsync(")
    snapshot = source("Workspaces/WorkspaceStorageService.cs", "internal WorkspaceSnapshotRecord CreateProjectWorkspaceSnapshot(",
                      "public void SoftDeleteSnapshot(")
    require("CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_STAGING", [
        ("closing production stops ordinary staging with zero protected readback",
         closed_production["readbackCalls"] == 0 and closed_production["fixturePathsAndBytesUnchanged"]
         and all(closed_production[case] == "production_admission_closed" for case in ("snapshot", "restore", "versionRestore"))),
        ("snapshot wrapper checks current authority before invoking storage",
         ordered(snapshot, "_authorizeCurrent(", "_backend.CreateSnapshot(")),
        ("restore rechecks before reading protected bytes and staging",
         ordered(restore_core(), "authorizeNode?.Invoke()", "ValidateManifest(", "ReadProtectedContent(", "StageProtectedContent(")),
        ("package execution uses its checked queue and owner before package I/O",
         ordered(package, "queue.EnterAsync(", "store.GetProjectSnapshotAsync(", "project.AccountId != context.AccountId",
                 "packages.ReadPackageAsync(", "restores.RestoreProjectVersion(")),
        ("ACL repair rechecks the current owner before touching the registered workspace",
         has_current_guard(acl_branch.split("RunnerIsolationPolicy.PrepareWorkspace(", 1)[0])),
    ])


@pytest.mark.cer_assertion(
    "S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_ACTIVATION_BOUNDARY",
    "S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_ACTIVATION_DECISION",
)
def test_current_physical_guard_precedes_each_recovery_activation(activation, closed_production):
    require("CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_ACTIVATION", [
        ("independent role, projection and node denials keep every staged state invariant",
         activation["StoppedRolePreservedState"] and activation["DisabledProjectionPreservedState"]
         and activation["DifferentNodePreservedState"] and activation["Activation"] == "succeeded"),
        ("only one eligible generation and run holds the next fence",
         activation["LockedAdmissionEffects"] == 1 and activation["FenceAdvanced"]),
        ("closed earlier admission keeps the same fixture state and owned runner lock",
         closed_production["activation"] == "production_admission_closed"
         and closed_production["ownedLeaseRetained"] and closed_production["fixturePathsAndBytesUnchanged"]),
        ("restore repeats authorization and authoritative lease before replacement",
         ordered(restore_core(), '"staging-written"', "authorizeNode?.Invoke()", "DemandAuthoritativeLease(",
                 "HasExpectedRestoreTreeSecurity(", "Directory.Move(staging, published)")),
        ("generation checks its current authority inside the write transaction",
         ordered(activation_owner(), "BeginTransaction(", "DemandWorkspaceActivationAuthorityAsync(",
                 "UPDATE workspaces", "DemandWorkspaceProductionRole()", "transaction.Commit()")),
    ])


@pytest.mark.cer_assertion(
    "S206_ACTIVATION_TRANSACTION_PRESERVES_SOLE_CURRENT_PUBLISHER_BOUNDARY",
    "S206_ACTIVATION_TRANSACTION_PRESERVES_SOLE_CURRENT_PUBLISHER_DECISION",
)
def test_activation_transaction_preserves_sole_current_publisher(tmp_path_factory, activation):
    direct = run_fact(tmp_path_factory, CASES + "NodeRoleClosureTests.S11RestoreActivationOwnerGate",
                      "S206_S11_RESTORE_ACTIVATION_GATE:")
    store = activation_owner()
    authority = source("Data/PhaseAMetadataStore.WorkspaceRecovery.cs",
                      "private async Task DemandWorkspaceActivationAuthorityAsync(", "private void DemandWorkspaceProductionRole(")
    require("ACTIVATION_TRANSACTION_PRESERVES_SOLE_CURRENT_PUBLISHER", [
        ("only the matching control commits its new active paths, published run and receipt",
         direct["currentActivated"] and direct["ownedWorkspaceRetained"] and direct["activeReceiptObserved"]
         and direct["committedStatus"] == "succeeded" and direct["released"] and direct["contentUnchanged"]),
        ("stopped role and independently changed node preserve workspace, activation and run",
         {row["mode"] for row in direct["denied"]} == {"other-node","production-stopping"}
         and all(row["refusal"] and all(row[key] for key in
                 ("workspaceUnchanged","runUnchanged","activationUnchanged","leaseRetained","contentUnchanged"))
                 for row in direct["denied"])),
        ("activation leaves previous run history intact and accepts only the current generation",
         activation["KeptPriorRun"] and activation["NewGenerationRevalidation"] and activation["LockedAdmissionEffects"] == 1),
        ("the writer holds the same transaction from authority through both persistent writes and commit",
         ordered(store, "BeginTransaction(", "DemandWorkspaceActivationAuthorityAsync(", "UPDATE workspaces",
                 "INSERT INTO project_workspace_activations", "UPDATE runs", "ReleaseRunnerLockForRunAsync(", "transaction.Commit()")),
        ("protected owner, local binding and projection remain linked in the transaction",
         all(term in authority for term in ("p.account_id = $account", "p.node_id = $node", "owner.home_node_id = $node",
                                             "owner_projection.authority_revision = owner.authority_revision",
                                             "DemandWorkspaceProductionRole()"))),
    ])


@pytest.mark.cer_assertion(
    "S206_RESTORE_KEEPS_EACH_ATOMIC_ACTIVATION_SAFEGUARD_BOUNDARY",
    "S206_RESTORE_KEEPS_EACH_ATOMIC_ACTIVATION_SAFEGUARD_DECISION",
)
def test_restore_keeps_each_atomic_activation_safeguard(tmp_path_factory, activation):
    restored = run_fact(tmp_path_factory, CASES + "NodePersistenceTests.S67OwnedSnapshotRestorePreservesAuthority",
                        "S206_S67_OWNED_RESTORE:")
    package = source("Readback/ProjectPackageRestoreService.cs", "private async Task ExecuteAsync(")
    core = restore_core()
    store = activation_owner()
    require("RESTORE_KEEPS_EACH_ATOMIC_ACTIVATION_SAFEGUARD", [
        ("positive control restores exact content and preserves central identity, existing history and workspace",
         restored["Status"] == "succeeded" and restored["beforeDifferent"] and restored["snapshotMatchesRestored"]
         and restored["authorityUnchanged"] and restored["historyUnchanged"] and restored["currentWorkspaceUnchanged"]
         and restored["newGeneration"] and restored["fixtureLockReleased"] and restored["verifiedWorkspaceAcl"]),
        ("missing recovery authority and quota rejection leave no changed active generation",
         restored["routeRecovery"]["missingEvidenceDenied"] and restored["routeRecovery"]["deniedEffects"] == 0
         and restored["blockedQuota"]["refused"] and restored["blockedQuota"]["generationUnchanged"]),
        ("held and stale leases are rejected while current generation revalidation remains active",
         activation["LockedAdmissionEffects"] == 1 and activation["FenceAdvanced"] and activation["NewGenerationRevalidation"]),
        ("package integrity, current credential and target ACL are checked before transaction entry", ordered(
            package, "SHA256.HashData(download.Content)", "lease.LeaseId != runId", "RestoreProjectVersion(",
            "if (!Reauthorize())", "HasExpectedRestoreTreeSecurity(", "ActivateWorkspaceGenerationAsync(")),
        ("snapshot integrity, lease, reauthorization and ACL precede publication", ordered(
            core, "ValidateManifest(", "StageProtectedContent(", "DemandAuthoritativeLease(lease)",
            "!reauthorize()", "HasExpectedRestoreTreeSecurity(", "Directory.Move(staging, published)")),
        ("current workspace and running publisher lock constrain the atomic update",
         ordered(store, "runner_locks WHERE project_id=$project AND run_id=$run",
                 "workspace_id=$workspace AND status='running'", "INSERT INTO project_workspace_activations",
                 "UPDATE runs", "transaction.Commit()")),
    ])
