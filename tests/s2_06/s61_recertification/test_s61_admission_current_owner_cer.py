"""ADR-0061 AD19: ordinary admission rechecks current role, home and ownership."""

import pytest

from test_s61_current_authority_gaps_cer import read_current_authority_observation
from _s61_current_managed_witness import read_observation, read_witness


@pytest.mark.cer_assertion(
    "S206_ORDINARY_ADMISSION_CONSUMES_LATEST_OWNER_BEFORE_ACCEPTANCE_BOUNDARY",
    "S206_ORDINARY_ADMISSION_CONSUMES_LATEST_OWNER_BEFORE_ACCEPTANCE_DECISION",
)
def test_ordinary_admission_consumes_latest_owner_before_acceptance():
    witness, results = read_witness(
        "nq7e", "PhaseA.Platform.Tests.NodeIdentity.S61BoundaryTests.QueueRechecksTheCurrentBoundary",
        count=2,
    )
    observed = [row for result in results for row in read_observation(result, "S206_S61_BOUNDARY:")]
    assert observed == witness["observations"]
    expected = {
        "current": None,
        "production-stopping": "production_admission_closed",
        "projection-home-changed": "current_node_authority_required",
        "projection-home-missing": "current_node_authority_required",
        "projection-revision-changed": "current_node_authority_required",
        "project-no-longer-present": "project_ownership_mismatch",
        "local-binding-missing": "node_binding_unavailable",
    }
    admitted = [row for row in observed if row["phase"] == "admission"]
    assert len(admitted) == len(expected)
    assert {row["mode"]: row["denial"] for row in admitted} == expected
    for row in admitted:
        assert row["earlierOwner"]
        expected_count = int(row["mode"] == "current")
        assert row["observedWaiting"] == row["authorizationCalls"] == row["workCalls"] == expected_count
        assert row["waitingAtEnd"] == row["remoteHttpStarts"] == 0

    legacy = read_current_authority_observation(
        "IncompleteLegacyBindingsCannotReachLocalDispatch", "S206_S61_LEGACY_BINDINGS:",
    )
    other_owners = {
        "legacy-null-home": "current_node_authority_required",
        "legacy-other-home": "current_node_authority_required",
        "valid-different-owner": "project_ownership_mismatch",
    }
    rows = [row for row in legacy["observations"] if row["mode"] in other_owners]
    assert len(rows) == len(other_owners)
    for row in rows:
        assert row["denial"] == other_owners[row["mode"]]
        assert row["checks"] == row["work"] == 0
