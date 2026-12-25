"""ADR-0061 AD17/19: current role, account, home, ownership and node gate ordinary queues."""

import pytest

from test_s61_current_authority_gaps_cer import read_current_authority_observation
from _s61_current_managed_witness import read_observation, read_witness


def check_current_chain(phase):
    ownership, ownership_results = read_witness(
        "nq7r", "PhaseA.Platform.Tests.NodeIdentity.S61AccountAndOwnerBoundaryTests.OrdinaryQueueRechecksCurrentAccountAndProjectOwner",
        count=2,
    )
    observed_owners = [
        row for result in ownership_results for row in read_observation(result, "S206_S61_ACCOUNT_OWNER_BOUNDARY:")
    ]
    assert sorted(observed_owners, key=lambda row: (row["phase"], row["mode"])) == ownership["observations"]
    assert len(observed_owners) == 4 and {row["phase"] for row in observed_owners} == {"admission", "dispatch"}
    owner_results = {row["mode"]: row for row in observed_owners if row["phase"] == phase}
    assert set(owner_results) == {"account-disabled", "current-project-owner-changed"}
    for mode, denial in {
        "account-disabled": "current_account_required",
        "current-project-owner-changed": "project_ownership_mismatch",
    }.items():
        row = owner_results[mode]
        assert row["earlierAllowed"] and row["waiting"] == int(phase == "dispatch")
        assert row["denial"] == denial
        assert row["newOwnerAccepted"] == (mode == "current-project-owner-changed")
        assert row["authorizationCalls"] == row["workCalls"] == row["waitingAtEnd"] == row["remoteHttpStarts"] == 0

    boundary, boundary_results = read_witness(
        "nq7e", "PhaseA.Platform.Tests.NodeIdentity.S61BoundaryTests.QueueRechecksTheCurrentBoundary",
        count=2,
    )
    observed_boundary = [
        row for result in boundary_results for row in read_observation(result, "S206_S61_BOUNDARY:")
    ]
    assert observed_boundary == boundary["observations"]
    expected = {
        "current": None,
        "production-stopping": "production_admission_closed",
        "projection-home-changed": "current_node_authority_required",
        "projection-home-missing": "current_node_authority_required",
        "projection-revision-changed": "current_node_authority_required",
        "project-no-longer-present": "project_ownership_mismatch",
        "local-binding-missing": "node_binding_unavailable",
    }
    selected = [row for row in observed_boundary if row["phase"] == phase]
    assert len(selected) == len(expected)
    assert {row["mode"]: row["denial"] for row in selected} == expected
    for row in selected:
        allowed = row["mode"] == "current"
        assert row["earlierOwner"] and row["observedWaiting"] == int(allowed or phase == "dispatch")
        assert row["authorizationCalls"] == row["workCalls"] == int(allowed)
        assert row["waitingAtEnd"] == row["remoteHttpStarts"] == 0

    persisted = read_current_authority_observation(
        "IncompleteLegacyBindingsCannotReachLocalDispatch", "S206_S61_LEGACY_BINDINGS:",
    )
    # Actual home and physical node assignments are immutable. Pre-existing
    # incomplete records supply their own controls without rewriting a valid binding.
    actual = {
        "legacy-null-home": "current_node_authority_required",
        "legacy-other-home": "current_node_authority_required",
        "legacy-null-project-node": "project_ownership_mismatch",
    }
    legacy = [row for row in persisted["observations"] if row["mode"] in actual]
    assert len(legacy) == len(actual)
    assert {row["mode"]: row["denial"] for row in legacy} == actual
    assert all(row["checks"] == row["work"] == 0 for row in legacy)


@pytest.mark.cer_assertion(
    "S206_ADMISSION_RECHECKS_FULL_CURRENT_OWNER_CHAIN_BOUNDARY",
    "S206_ADMISSION_RECHECKS_FULL_CURRENT_OWNER_CHAIN_DECISION",
)
def test_admission_rechecks_full_current_owner_chain():
    check_current_chain("admission")


@pytest.mark.cer_assertion(
    "S206_QUEUED_DISPATCH_RECHECKS_EVERY_CURRENT_OWNERSHIP_FACT_BOUNDARY",
    "S206_QUEUED_DISPATCH_RECHECKS_EVERY_CURRENT_OWNERSHIP_FACT_DECISION",
)
def test_queued_dispatch_rechecks_every_current_ownership_fact():
    check_current_chain("dispatch")
