"""Observe unchanged historical content and the project-owned node relation."""

import os
from pathlib import Path
import re
import subprocess
from tempfile import mkdtemp

import pytest

from trx_support import read_observations


CASE = (
    "PhaseA.Platform.Tests.NodeIdentity.S58HistoricalContentIdentityTests."
    "ReadbackPreservesExistingOwnedArtifactAndSnapshotIdentities"
)
RECOVERY_CASE = (
    "PhaseA.Platform.Tests.NodeIdentity.S58RestoreReconciliationTests."
    "RestoreReopenReconcilesOwnedDurableIntentAndFileOutcome"
)
ACTIVATION_CASE = (
    "PhaseA.Platform.Tests.NodeIdentity.S58RestoreActivationTests."
    "OwnedActivationKeepsRunHistoryAndPinsRevalidationToTheCommittedGeneration"
)
OWNED_RESTORE_CASE = "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S67OwnedSnapshotRestorePreservesAuthority"
COVERING_CASE = (
    "PhaseA.Platform.Tests.NodeIdentity.S58CoveringSnapshotTests."
    "DeletedOwnedFileReturnsOnlyWithItsCoveringSnapshotAndBoundEvidence"
)
SHA256 = re.compile(r"[0-9a-f]{64}")


def observe(tmp_path, qualified_name, prefix):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "results"
    # Native Windows restore paths include the workspace, attempt and staging directories.
    fixture = Path(mkdtemp(prefix="s58-", dir=root / "logs"))
    keys = fixture / "keys"
    results.mkdir()
    keys.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--configuration", "Debug", "-p:BuildProjectReferences=false",
         "--filter", f"FullyQualifiedName={qualified_name}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, check=False, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
        env={**os.environ, "PHASEA_SNAPSHOT_KEY_ROOT": str(keys), "S206_OWNED_FIXTURE_ROOT": str(fixture)},
    )
    return read_observations(completed, results, qualified_name, prefix)


@pytest.mark.cer_assertion(
    "S206_OWNED_PROJECT_RELATION_PRESERVES_HISTORICAL_ARTIFACT_FORMAT_BOUNDARY",
    "S206_OWNED_PROJECT_RELATION_PRESERVES_HISTORICAL_ARTIFACT_FORMAT_DECISION",
    "S206_CURRENT_OWNER_IS_RESOLVED_FROM_PROJECT_WITHOUT_REKEYING_ARTIFACTS_BOUNDARY",
    "S206_CURRENT_OWNER_IS_RESOLVED_FROM_PROJECT_WITHOUT_REKEYING_ARTIFACTS_DECISION",
)
def test_owned_historical_content_keeps_identity_and_format(tmp_path):
    observed = observe(tmp_path, CASE, "S206_S58_OWNED_CONTENT_STABILITY:")
    stable = (
        observed["ExactOwnedRelation"] and observed["Effects"] == 0
        and observed["Status"] == "succeeded" and observed["ManifestSchema"] == "snapshot-manifest/v1"
        and observed["IdentifiedPackage"] == "S58-v0.1.20261213.001.zip"
        and observed["Snapshot"] == "s58-ordinary-cover" and bool(observed["Generation"])
        and all(SHA256.fullmatch(observed[name]) for name in ("PackageHash", "SourceHash", "ManifestHash"))
    )
    if not stable:
        print("FAILURE_ID:S206_OWNED_PROJECT_RELATION_PRESERVES_HISTORICAL_ARTIFACT_FORMAT")
        print("FAILURE_ID:S206_CURRENT_OWNER_IS_RESOLVED_FROM_PROJECT_WITHOUT_REKEYING_ARTIFACTS")
    assert stable, observed


@pytest.mark.cer_assertion(
    "S206_RECOVERY_RECONCILES_ACTUAL_DURABLE_INTENT_AND_OUTCOME_BOUNDARY",
    "S206_RECOVERY_RECONCILES_ACTUAL_DURABLE_INTENT_AND_OUTCOME_DECISION",
)
def test_restore_reopen_reconciles_actual_durable_intent_and_outcome(tmp_path):
    observed = observe(tmp_path, RECOVERY_CASE, "S206_S58_RECOVERY_REOPEN:")
    expected = {
        "before-switch": ("Quarantined", "restore_interrupted", True),
        "after-switch": ("Quarantined", "restore_interrupted", True),
        "committed": ("Published", None, False),
        "failed": ("Failed", None, False),
    }
    matched = len(observed) == len(expected) and {
        row["Case"]: (row["Status"], row["Category"], row["StagingQuarantined"])
        for row in observed
    } == expected
    retained = all(
        row["RetainedReadyContent"]
        and row["History"] == (["recorded", "reconciled"] if row["StagingQuarantined"] else ["recorded"])
        for row in observed
    )
    if not (matched and retained):
        print("FAILURE_ID:S206_RECOVERY_RECONCILES_ACTUAL_DURABLE_INTENT_AND_OUTCOME")
    assert matched and retained, observed


@pytest.mark.cer_assertion(
    "S206_PROTECTED_ACTIVATE_COMMITS_GENERATION_AND_RUN_TOGETHER_BOUNDARY",
    "S206_PROTECTED_ACTIVATE_COMMITS_GENERATION_AND_RUN_TOGETHER_DECISION",
    "S206_ACTIVATION_RECHECKS_ROLE_AND_OWNER_AFTER_STAGING_BOUNDARY",
    "S206_ACTIVATION_RECHECKS_ROLE_AND_OWNER_AFTER_STAGING_DECISION",
)
def test_activation_rechecks_current_authority_inside_the_write_transaction(tmp_path):
    root = Path(__file__).resolve().parents[2]
    source = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.WorkspaceRecovery.cs").read_text(encoding="utf-8-sig")
    activation = source.split("public async Task ActivateWorkspaceGenerationAsync(", 1)[1]
    activation = activation.split("public async Task<DateTimeOffset?> GetLastWorkspaceActivationUtcAsync(", 1)[0]
    begin = activation.index("connection.BeginTransaction(")
    write = activation.index("UPDATE workspaces")
    commit = activation.index("transaction.Commit()")
    gated = (
        "DemandWorkspaceActivationAuthorityAsync(connection, transaction," in activation[begin:write]
        and "DemandWorkspaceProductionRole();" in activation[write:commit]
        and all(part in activation[begin:write] for part in (
            "RequestContext.Current", "project.AccountId", "credentialHash",
        ))
    )
    if not gated:
        print("FAILURE_ID:S206_PROTECTED_ACTIVATE_COMMITS_GENERATION_AND_RUN_TOGETHER")
        print("FAILURE_ID:S206_ACTIVATION_RECHECKS_ROLE_AND_OWNER_AFTER_STAGING")
    # Do not run the interruption fixtures against a candidate without the transaction guard.
    assert gated, "Restore activation requires a current authority check inside its transaction"
    observed = observe(tmp_path, ACTIVATION_CASE, "S206_S58_OWNED_ACTIVATION:")
    expected = {
        "Activation": "succeeded",
        "KeptPriorRun": True,
        "ReleasedOwnLock": True,
        "NewGenerationRevalidation": True,
        "StoppedRolePreservedState": True,
        "DisabledProjectionPreservedState": True,
        "DifferentNodePreservedState": True,
    }
    assert all(observed[key] == value for key, value in expected.items()), observed


@pytest.mark.cer_assertion(
    "S206_LOCKED_RECHECK_USES_CURRENT_GENERATION_AND_OWNER_BOUNDARY",
    "S206_LOCKED_RECHECK_USES_CURRENT_GENERATION_AND_OWNER_DECISION",
)
def test_current_generation_and_owner_are_rechecked_under_the_lock(tmp_path):
    activation = tmp_path / "activation"
    activation.mkdir()
    observed = observe(activation, ACTIVATION_CASE, "S206_S58_OWNED_ACTIVATION:")
    authority = tmp_path / "restore"
    authority.mkdir()
    restore = observe(authority, OWNED_RESTORE_CASE, "S206_S67_OWNED_RESTORE:")
    valid = (
        observed["LockedAdmissionEffects"] == 1 and observed["FenceAdvanced"]
        and observed["StoppedRolePreservedState"] and observed["DisabledProjectionPreservedState"]
        and observed["DifferentNodePreservedState"] and restore["authorityUnchanged"]
        and restore["routeRecovery"] == {"eligibleControl": True, "missingEvidenceDenied": True, "deniedEffects": 0}
    )
    if not valid:
        print("FAILURE_ID:S206_LOCKED_RECHECK_USES_CURRENT_GENERATION_AND_OWNER")
    assert valid, (observed, restore)


@pytest.mark.cer_assertion(
    "S206_RESTORE_PRESERVES_PROTECTED_IDENTITY_AND_DB_HISTORY_BOUNDARY",
    "S206_RESTORE_PRESERVES_PROTECTED_IDENTITY_AND_DB_HISTORY_DECISION",
    "S206_SNAPSHOT_RESTORE_RETAINS_ITS_ORIGINAL_OWNING_AUTHORITY_BOUNDARY",
    "S206_SNAPSHOT_RESTORE_RETAINS_ITS_ORIGINAL_OWNING_AUTHORITY_DECISION",
)
def test_owned_snapshot_restore_preserves_its_authority_and_history(tmp_path):
    observed = observe(tmp_path, OWNED_RESTORE_CASE, "S206_S67_OWNED_RESTORE:")
    valid = (
        observed["Status"] == "succeeded" and observed["snapshotMatchesRestored"]
        and observed["beforeDifferent"] and observed["newGeneration"] and observed["currentWorkspaceUnchanged"]
        and observed["authorityUnchanged"] and observed["historyUnchanged"] and observed["newDescriptorSame"]
        and observed["verifiedWorkspaceAcl"] and observed["fixtureLockReleased"] and observed["processCalls"] == 0
        and observed["routeRecovery"] == {"eligibleControl": True, "missingEvidenceDenied": True, "deniedEffects": 0}
    )
    if not valid:
        print("FAILURE_ID:S206_RESTORE_PRESERVES_PROTECTED_IDENTITY_AND_DB_HISTORY")
        print("FAILURE_ID:S206_SNAPSHOT_RESTORE_RETAINS_ITS_ORIGINAL_OWNING_AUTHORITY")
    assert valid, observed


@pytest.mark.cer_assertion(
    "S206_EXISTING_DELETION_RECOVERY_USES_VALID_COVERING_SNAPSHOT_AND_BOUND_EVIDENCE_BOUNDARY",
    "S206_EXISTING_DELETION_RECOVERY_USES_VALID_COVERING_SNAPSHOT_AND_BOUND_EVIDENCE_DECISION",
)
def test_deleted_owned_file_requires_a_valid_covering_snapshot(tmp_path):
    observed = observe(tmp_path, COVERING_CASE, "S206_S58_COVERING_SNAPSHOT:")
    valid = observed == {
        "BoundRecovery": True,
        "CoveringContentRestored": True,
        "MissingProofDecision": "package_snapshot_unavailable",
        "NoUnsupportedRecovery": True,
    }
    if not valid:
        print("FAILURE_ID:S206_EXISTING_DELETION_RECOVERY_USES_VALID_COVERING_SNAPSHOT_AND_BOUND_EVIDENCE")
    assert valid, observed
