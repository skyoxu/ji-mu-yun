"""ADR-0061 AD19/20/21: current owned controls before local reads, publication and activation."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import pytest

import test_node_authority
from trx_support import read_observations


ROOT = Path(__file__).resolve().parents[2]
WITNESSES = ROOT / "logs/s47-q7-work-01"
CANDIDATE = ROOT / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
PUBLICATION_COUNTERS = "current-publication-local-witnesses/r1-owned-effect-counters-01/native.stdout"
PROJECTION_CHANGES = "pub-short-01/local-result.json"
ROLE_CHANGES = "native-11dc62f25d10/remaining-r3-smoke/fresh-extract/publication-role/local-result.json"


@contextmanager
def report_failure(failure_id):
    try:
        yield
    except AssertionError:
        print(f"FAILURE_ID:{failure_id}")
        raise


def read_native_cases(relative, expected_digest, key):
    raw = (WITNESSES / relative).read_bytes()
    if sha256(raw).hexdigest() != expected_digest:
        raise RuntimeError(f"Current owned witness differs: {relative}")
    witness = json.loads(raw)
    if witness["candidateAssemblySha256"] != sha256(CANDIDATE.read_bytes()).hexdigest():
        raise RuntimeError(f"Current owned witness belongs to a different product assembly: {relative}")
    cases = {row[key]: row for row in witness["cases"]}
    if len(cases) != len(witness["cases"]):
        raise RuntimeError(f"Duplicated owned witness cases: {relative}")
    return cases


@pytest.fixture(scope="module")
def current_effect_controls():
    return (
        read_native_cases(PUBLICATION_COUNTERS, "1cf39a0c6838f3e3d83ce48196d4a72e649582770f89211c4fc1b41a49e35bf5", "name"),
        read_native_cases(PROJECTION_CHANGES, "919cb4863165b6b95f96dda80c1bf9b94284fc9d6f07f4932e97086747ba628d", "mode"),
        read_native_cases(ROLE_CHANGES, "d9cb20b6cae1fac711d2ee6373c1539a20c861c21ecc498581cc96425973a99e", "mode"),
    )


@pytest.fixture(scope="module")
def current_activation_controls(tmp_path_factory):
    result_root = tmp_path_factory.mktemp("s29-activation-roles")
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate",
         "--logger", "trx", "--results-directory", str(result_root)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    return read_observations(completed, result_root,
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate",
        "S206_S11_RESTORE_ACTIVATION_GATE:")


@pytest.fixture(scope="module")
def current_projection_activation(tmp_path_factory):
    result_root = tmp_path_factory.mktemp("s29-activation-projection")
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S206ActivationFreshnessTests.ActivationRequiresCurrentCentralAuthority",
         "--logger", "trx", "--results-directory", str(result_root)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    return read_observations(completed, result_root,
        "PhaseA.Platform.Tests.NodeIdentity.S206ActivationFreshnessTests.ActivationRequiresCurrentCentralAuthority",
        "S206_S47_ACTIVATION_FRESHNESS:")


@pytest.mark.cer_assertion(
    "S206_LOCAL_ACTUAL_HOME_GUARDS_ALL_NAMED_RESOURCE_CLASS_DECISIONS_BOUNDARY",
    "S206_LOCAL_ACTUAL_HOME_GUARDS_ALL_NAMED_RESOURCE_CLASS_DECISIONS_DECISION",
)
def test_four_owned_resource_classes_respect_the_current_home(tmp_path):
    test_node_authority.test_local_actual_home_guards_all_named_resource_class_decisions(tmp_path)


@pytest.mark.cer_assertion(
    "S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD_BOUNDARY",
    "S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD_DECISION",
)
def test_publication_preserves_original_guards_and_requires_current_authority(current_effect_controls):
    counters, projection, roles = current_effect_controls
    with report_failure("S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD"):
        expected = {"account-home": "current_node_authority_required", "project-node": "project_ownership_mismatch"}
        assert counters.keys() == expected.keys()
        for case, reason in expected.items():
            row = counters[case]
            assert row["publishAttempts"] == 1 and row["publishDenial"] == reason
            assert row["publicationEffects"] == row["publishingRequests"] == row["publishingConnections"] == 0
            assert row["retained"] and not row["authorityRowsReassigned"]

        assert projection["current"]["publicationDecision"] == "Published" and projection["current"]["published"]
        for case in ("projection-disabled", "projection-stale"):
            row = projection[case]
            assert row["checks"] == 2 and row["reachedStaging"] and row["testedThroughEffectGuard"]
            assert row["projectedDecision"] == "current_node_authority_required"
            assert row["publicationDecision"] == "Quarantined" and not row["published"] and row["stateRetained"]

        allowed, closed = roles["current"], roles["role-disabled"]
        assert allowed["decision"] == "Published" and allowed["published"]
        assert closed["checks"] == 2 and closed["reachedAfterStaging"] and closed["disabled"]
        assert closed["decision"] == "Quarantined" and not closed["published"]
        assert closed["originalUnchanged"] and closed["activeProjectUnchanged"] and closed["ownedLeaseRetained"]


@pytest.mark.cer_assertion(
    "S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION_BOUNDARY",
    "S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION_DECISION",
)
def test_activation_checks_current_role_and_complete_owner_tuple(
    current_effect_controls, current_activation_controls, current_projection_activation,
):
    counters, projection, _ = current_effect_controls
    with report_failure("S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION"):
        for case in ("account-home", "project-node"):
            row = counters[case]
            assert row["activationAttempts"] == 1 and row["activationDenial"] == row["publishDenial"]
            assert row["activationEffects"] == row["activationRequests"] == row["activationConnections"] == 0
            assert row["retained"] and not row["authorityRowsReassigned"]
        for case in ("projection-disabled", "projection-stale"):
            row = projection[case]
            assert row["testedThroughEffectGuard"] and row["activationDenied"] == "current_node_authority_required"
            assert row["stateRetained"]

        ordinary = current_activation_controls
        assert ordinary["currentActivated"] and ordinary["committedStatus"] == "succeeded" and ordinary["released"]
        rejected = {row["mode"]: row for row in ordinary["denied"]}
        assert len(ordinary["denied"]) == 2 and rejected.keys() == {"other-node", "production-stopping"}
        assert rejected["other-node"]["refusal"] == "node_binding_unavailable"
        assert rejected["production-stopping"]["refusal"] == "production_admission_closed"
        assert all(row["workspaceUnchanged"] and row["runUnchanged"] and row["activationUnchanged"]
                   and row["leaseRetained"] and row["contentUnchanged"] for row in rejected.values())

        rows = {row["state"]: row for row in current_projection_activation}
        reasons = {"disabled": "current_account_required", "revoked": "current_account_required",
                   "expired": "current_account_required", "home": "current_node_authority_required",
                   "revision": "current_node_authority_required"}
        assert len(rows) == len(current_projection_activation) == 6 and rows.keys() == {"matching", *reasons}
        assert rows["matching"]["generationActivated"] and rows["matching"]["committed"]
        for case, reason in reasons.items():
            row = rows[case]
            assert row["denial"] == reason and not row["generationActivated"] and not row["committed"]
            assert row["projectUnchanged"] and row["runUnchanged"] and row["pointerUnchanged"]
            assert row["lockRetained"] and row["contentUnchanged"]


@pytest.mark.cer_assertion(
    "S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE_BOUNDARY",
    "S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE_DECISION",
)
def test_closed_role_refuses_both_effects_after_ordinary_admission(current_effect_controls, current_activation_controls):
    _, _, roles = current_effect_controls
    with report_failure("S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE"):
        assert roles.keys() == {"current", "role-disabled"}
        assert roles["current"]["published"] and current_activation_controls["currentActivated"]
        row = roles["role-disabled"]
        assert row["checks"] == 2 and row["reachedAfterStaging"] and row["disabled"]
        assert row["decision"] == "Quarantined" and not row["published"]
        assert row["roleDisabledAtActivation"] and row["activationDenied"] and row["noActivation"]
        assert row["originalUnchanged"] and row["activeProjectUnchanged"] and row["ownedLeaseRetained"]
