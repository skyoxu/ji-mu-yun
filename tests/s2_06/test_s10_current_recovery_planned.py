"""ADR-0036/0061: current recovery sources and the durable restore phase controls."""

from pathlib import Path

import pytest

from s206_retained_recovery_trx import read_fact


ROOT = Path.cwd()
PREFIX = "PhaseA.Platform.Tests.NodeIdentity."


def observe(tmp_path_factory, name, marker):
    return read_fact(ROOT, PREFIX + name, marker)


def check(failure, observations):
    failed = [name for name, passed in observations.items() if not passed]
    if failed:
        message = f"FAILURE_ID:{failure} | " + ", ".join(failed)
        print(message, flush=True)
        raise AssertionError(message)


def section(path, begin, end=None):
    text = (ROOT / "PhaseA.Platform" / path).read_text(encoding="utf-8-sig").split(begin, 1)[1]
    return text.split(end, 1)[0] if end else text


def in_order(text, *anchors):
    position = 0
    for anchor in anchors:
        found = text.find(anchor, position)
        if found < 0:
            return False
        position = found + len(anchor)
    return True


@pytest.mark.cer_assertion("S206_RESTORE_REOPENS_CURRENT_RECOVERY_SOURCES_BOUNDARY",
                           "S206_RESTORE_REOPENS_CURRENT_RECOVERY_SOURCES_DECISION")
def test_restore_reopens_current_recovery_sources(tmp_path_factory):
    recorded = observe(tmp_path_factory, "NodePersistenceTests.S10OwnedSnapshotRestoreReopensTheCurrentRouteSources",
                       "S206_S10_ROUTE_SOURCES:")
    expected = [name + ":True" for name in recorded["expectedSources"]]
    check("S206_RESTORE_REOPENS_CURRENT_RECOVERY_SOURCES", {
        "all eight exact current source identities and decisions agree": (
            len(set(expected)) == 8 and recorded["beforeCount"] == recorded["afterCount"] == 8
            and recorded["before"] == recorded["after"] == expected
            and recorded["CanContinue"] and recorded["afterCanContinue"]
        ),
        "current route binding keeps its own published prompt revision": (
            recorded["sourceId"] == recorded["expectedSourceId"] == "restore-route"
            and recorded["boundArtifact"] == "meta/prompt.json"
            and recorded["boundEvidence"] == "meta/prompt-evidence.json"
            and recorded["requestedRevision"] == recorded["beforeRevision"] == recorded["afterRevision"]
            == recorded["actualCurrentRevision"] != recorded["priorRevision"]
        ),
        "restored content has separate immutable prior snapshot lineage": (
            recorded["status"] == "Published" and recorded["sameLocalProject"]
            and recorded["priorSnapshotId"] == recorded["restoredSnapshotId"]
            and recorded["retainedDigest"] == recorded["restoredDigest"]
        ),
    })


@pytest.mark.cer_assertion("S206_WORKSPACE_RESTORE_RECHECKS_AFTER_EACH_PHASE_CONTROL",
                           "S206_WORKSPACE_RESTORE_RECHECKS_AFTER_EACH_PHASE_RESULT")
def test_workspace_restore_rechecks_after_each_phase(tmp_path_factory):
    stopped = observe(tmp_path_factory, "NodeRoleClosureTests.S24OrdinaryDurableAndRunnerAdmissionObservations",
                      "S206_S24_DURABLE_RUNNER_ROLES:")
    completed = observe(tmp_path_factory, "NodePersistenceTests.S67OwnedSnapshotRestorePreservesAuthority",
                        "S206_S67_OWNED_RESTORE:")
    staging = observe(tmp_path_factory, "NodeRoleClosureTests.S11DetachedRestorePublicationBoundary",
                      "S206_S11_RESTORE_PUBLICATION_GATE:")
    activate = observe(tmp_path_factory,
                       "S58RestoreActivationTests.OwnedActivationKeepsRunHistoryAndPinsRevalidationToTheCommittedGeneration",
                       "S206_S58_OWNED_ACTIVATION:")
    stages = {row["mode"]: row for row in staging}
    allowed = stages["current"]
    denied = stages["production-stopping"]

    durable = section("Program.cs", "static async Task<IResult> HandleDurableWorkspaceOperationAsync(",
                      "durable workspace operation executor is not connected")
    storage = section("Workspaces/WorkspaceStorageService.cs",
                      "internal WorkspaceSnapshotRecord CreateProjectWorkspaceSnapshot(",
                      "public void SoftDeleteSnapshot(")
    restore = section("Workspaces/RestoreService.cs", "private RestoreAttempt RestoreCore(",
                      "private static RunnerIsolationDescriptor? RequireCurrentRestoreDestination(")
    package = section("Readback/ProjectPackageRestoreService.cs", "public async Task<ProjectPackageRestoreAdmission> AdmitAsync(")
    activation = section("Data/PhaseAMetadataStore.WorkspaceRecovery.cs",
                         "public async Task ActivateWorkspaceGenerationAsync(",
                         "private async Task DemandWorkspaceActivationAuthorityAsync(")
    check("S206_WORKSPACE_RESTORE_RECHECKS_AFTER_EACH_PHASE", {
        "durable owner guard precedes admission while the queue owns execution": (
            in_order(durable, "store.DemandCurrentNodeOperation(", "GetOrCreateProjectOperationRunAsync(",
                     "SchedulerOwnedWork.Run(", "queue.ExecuteAsync(", "TryMarkRunStartedAsync(")
            and stopped["ownedSnapshotControl"] and stopped["ownedLeaseRetained"]
            and stopped["fixturePathsAndBytesUnchanged"] and stopped["readbackCalls"] == 0
            and all(stopped[phase] == "production_admission_closed"
                    for phase in ("snapshot", "restore", "versionRestore", "activation"))
        ),
        "snapshot and restore authorize before touching staging and retain integrity, quota and lease": (
            in_order(storage, "_authorizeCurrent(", "_backend.CreateSnapshot(")
            and in_order(restore, "authorizeNode?.Invoke()", "ValidateManifest(", "DemandAvailableQuota(",
                         "ReadProtectedContent(", "StageProtectedContent(", '"staging-written"',
                         "authorizeNode?.Invoke()", "DemandAuthoritativeLease(", "HasExpectedRestoreTreeSecurity(",
                         "Directory.Move(staging, published)")
            and completed["routeRecovery"]["eligibleControl"]
            and completed["routeRecovery"]["missingEvidenceDenied"]
            and completed["routeRecovery"]["deniedEffects"] == 0
            and completed["blockedQuota"]["refused"] and completed["blockedQuota"]["generationUnchanged"]
        ),
        "detached package dispatch and publication keep the current authorized owner and safeguard content": (
            in_order(package, "store.GetProjectSnapshotAsync(", "project.AccountId != context.AccountId",
                     "GetOrCreateProjectOperationRunAsync(", "SchedulerOwnedWork.Run(",
                     "queue.EnterAsync(", "store.GetProjectSnapshotAsync(", "project.AccountId != context.AccountId",
                     "ReadPackageAsync(", "SHA256.HashData(download.Content)", "lease.LeaseId != runId",
                     "RestoreProjectVersion(", "if (!Reauthorize())", "HasExpectedRestoreTreeSecurity(",
                     "ActivateWorkspaceGenerationAsync(")
            and completed["Status"] == "succeeded" and completed["snapshotMatchesRestored"]
            and completed["verifiedWorkspaceAcl"] and completed["fixtureLockReleased"]
            and completed["authorityUnchanged"] and completed["newGeneration"]
            and allowed["reachedAfterStaging"] and allowed["published"] and allowed["decision"] == "Published"
            and denied["reachedAfterStaging"] and denied["stopping"]
            and denied["decision"] == "Quarantined" and not denied["published"]
            and denied["originalUnchanged"] and denied["activeProjectUnchanged"] and denied["ownedLeaseRetained"]
        ),
        "local node, role and current generation are rechecked inside protected activation": (
            in_order(activation, "BeginTransaction(", "DemandWorkspaceActivationAuthorityAsync(",
                     "UPDATE workspaces", "DemandWorkspaceProductionRole()", "transaction.Commit()")
            and activate["StoppedRolePreservedState"] and activate["DisabledProjectionPreservedState"]
            and activate["DifferentNodePreservedState"] and activate["LockedAdmissionEffects"] == 1
            and activate["Activation"] == "succeeded" and activate["FenceAdvanced"]
            and activate["NewGenerationRevalidation"] and activate["KeptPriorRun"]
        ),
    })
