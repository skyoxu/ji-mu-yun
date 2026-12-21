"""Current central state controls for delayed ordinary dispatch."""

import pytest

from _s61_current_managed_witness import read_observation, read_witness


METHOD = "PhaseA.Platform.Tests.NodeIdentity.S61CurrentDispatchTests.WaitingLocalWorkUsesTheCurrentCentralDecision"
MARKER = "S206_S61_CURRENT_DISPATCH:"


@pytest.mark.cer_assertion(
    "S206_QUEUED_DISPATCH_CHECKS_TRUSTED_CURRENT_CENTRAL_STATE_BOUNDARY",
    "S206_QUEUED_DISPATCH_CHECKS_TRUSTED_CURRENT_CENTRAL_STATE_DECISION",
)
def test_queued_dispatch_checks_trusted_current_central_state():
    binding, (result,) = read_witness("nq7d", METHOD)
    rows = read_observation(result, MARKER)
    expected = {
        "current": None,
        "disabled": "current_account_required",
        "expired": "current_account_required",
        "retired": "current_account_required",
        "projection-home": "current_node_authority_required",
        "projection-revision": "current_node_authority_required",
    }
    assert rows == binding["observations"]
    assert len(rows) == len(expected) and {row["mode"] for row in rows} == expected.keys()
    for row in rows:
        denial = expected[row["mode"]]
        assert row["queuedBeforeRelease"] == 1 and row["cachedEnabled"] is True
        assert row["denial"] == denial
        assert row["authorityChecks"] == row["workCalls"] == int(denial is None)
