"""Replay the current S61 dispatch observations from an isolated Windows fixture."""

import pytest

from _s61_current_managed_witness import read_managed_authority


def read_current_authority_observation(method, marker):
    return read_managed_authority(method, marker)


@pytest.mark.cer_assertion(
    "S206_DISPATCH_REAUTHORIZES_FROM_INPROCESS_CENTRAL_OBSERVATION_BOUNDARY",
    "S206_DISPATCH_REAUTHORIZES_FROM_INPROCESS_CENTRAL_OBSERVATION_DECISION",
)
def test_dispatch_reauthorizes_from_inprocess_central_observation():
    observed = read_current_authority_observation(
        "WaitingDispatchRequiresTheAvailableCentralVerifier", "S206_S61_VERIFIER_AVAILABILITY:",
    )
    assert observed == [
        dict(unavailable=False, waiting=1, projectionEnabled=True, sqliteError=None, checks=1, work=1),
        dict(unavailable=True, waiting=1, projectionEnabled=True, sqliteError=1, checks=0, work=0),
    ]


def test_legacy_binding_observations_preserve_their_scope():
    observed = read_current_authority_observation(
        "IncompleteLegacyBindingsCannotReachLocalDispatch", "S206_S61_LEGACY_BINDINGS:",
    )
    assert observed["actualOwnerColumnNotNull"] is True
    expected = {
        "current": None,
        "legacy-null-home": "current_node_authority_required",
        "legacy-other-home": "current_node_authority_required",
        "legacy-null-project-node": "project_ownership_mismatch",
        "missing-project": "project_ownership_mismatch",
        "valid-different-owner": "project_ownership_mismatch",
    }
    rows = observed["observations"]
    assert len(rows) == len(expected)
    assert {row["mode"]: row["denial"] for row in rows} == expected
    for row in rows:
        assert row["checks"] == row["work"] == int(row["mode"] == "current")
