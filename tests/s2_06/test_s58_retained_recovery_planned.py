"""Observe unchanged historical content and the project-owned node relation."""

from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest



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


def observe(_tmp_path, qualified_name, prefix):
    workspace = Path(__file__).resolve().parents[2]
    archive = workspace / "logs/s206-unified-recovery-01/existing-bindings-batch-02-input/s58-retained-managed.v1.json"
    record = json.loads(archive.read_bytes())
    row = record["records"][prefix]
    assert qualified_name == row["case"]
    artifacts = {}
    for role in ("trace", "product", "test"):
        ref = row[role]
        path = (workspace / ref["path"]).resolve(strict=True)
        assert path.is_relative_to(workspace)
        raw = path.read_bytes()
        assert sha256(raw).hexdigest() == ref["sha256"], role
        artifacts[role] = (path, raw)
    assert sha256(artifacts["product"][1]).hexdigest() == record["candidate"]
    trace = ElementTree.fromstring(artifacts["trace"][1])
    result, = trace.findall(".//{*}UnitTestResult")
    definition, = (entry for entry in trace.findall(".//{*}UnitTest") if entry.get("id") == result.get("testId"))
    method = definition.find("{*}TestMethod")
    assert method.get("className").split(",")[0] + "." + method.get("name") == qualified_name
    original = Path("C:/s206next") / artifacts["test"][0].relative_to(workspace)
    assert Path(definition.get("storage")) == original
    assert original.read_bytes() == artifacts["test"][1]
    assert (result.get("outcome"), result.get("computerName").upper()) == ("Passed", record["machine"])
    observation, = (json.loads(line.strip()[len(prefix):]) for stdout in result.findall(".//{*}StdOut")
                    for line in (stdout.text or "").splitlines() if line.strip().startswith(prefix))
    return observation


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
def test_restore_reopen_reconciles_actual_durable_intent_and_outcome():
    root = Path(__file__).resolve().parents[2]
    intake = root / "logs/s206-unified-recovery-01/s58-native-intake"
    evidence = intake / "s58-native-restore-reopen-34c00d3e0f6e-evidence.zip"
    metadata = intake / "verified-local-input.v1.json"
    candidate = "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
    metadata_bytes = metadata.read_bytes()
    assert sha256(metadata_bytes).hexdigest() == "3ed38505e8c57353b0deabd18c81402f96f95ab5b5a6d9a24064cb873207c771"
    witness = json.loads(metadata_bytes)
    assert witness["machine"] == "CHATGPT" and witness["candidate"] == candidate
    assert witness["native_test"] == RECOVERY_CASE
    application = root / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert sha256(application.read_bytes()).hexdigest() == candidate
    assert sha256(evidence.read_bytes()).hexdigest() == witness["evidence_zip_sha256"]
    with ZipFile(evidence) as archive:
        assert set(archive.namelist()) == witness["raw_files"].keys()
        files = {name: archive.read(name) for name in witness["raw_files"]}
        assert {name: sha256(data).hexdigest() for name, data in files.items()} == witness["raw_files"]
    manifest = json.loads(files["manifest.json"])
    assert (manifest["machine"], manifest["candidate"], manifest["test"]) == ("CHATGPT", candidate, RECOVERY_CASE)
    assert files["exit.txt"].decode("utf-8-sig").strip() == "testExit=0"
    report = ElementTree.fromstring(files["s58.trx"])
    (result,) = report.findall(".//{*}UnitTestResult")
    (test,) = report.findall(".//{*}UnitTest")
    method = test.find("{*}TestMethod")
    assert method is not None
    assert result.get("testId") == test.get("id") and result.get("outcome") == "Passed"
    assert result.get("computerName", "").upper() == "CHATGPT"
    assert method.get("className", "").split(",")[0] + "." + method.get("name", "") == RECOVERY_CASE
    prefix = "S206_S58_RECOVERY_REOPEN:"
    (observed,) = (
        json.loads(line.strip()[len(prefix):])
        for stdout in result.findall(".//{*}StdOut")
        for line in (stdout.text or "").splitlines()
        if line.strip().startswith(prefix)
    )
    assert observed == witness["observations"]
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
        row["RetainedReadyContent"] and row["RegistrationCleanupVerified"]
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
