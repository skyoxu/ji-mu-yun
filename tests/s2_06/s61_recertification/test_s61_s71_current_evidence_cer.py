"""Current owner dispatch and entry restart evidence for S61."""

import pytest

from _s61_current_managed_witness import read_observation, read_witness


@pytest.mark.cer_assertion(
    "S206_ENTRY_RESTART_RETAINS_ABANDONED_ORDINARY_WORK_STATUS_BOUNDARY",
    "S206_ENTRY_RESTART_RETAINS_ABANDONED_ORDINARY_WORK_STATUS_DECISION",
)
def test_entry_restart_retains_abandoned_ordinary_work_status():
    binding, [result] = read_witness(
        "nq7i", "PhaseA.Platform.Tests.NodeIdentity.S61EntryTests.EntryOnlyRestartLeavesTheThreeWorkClassesUntouched",
    )
    observation = read_observation(result, "S206_S61_ENTRY_RESTART:")
    assert observation == binding["observations"] and observation["unchangedAfter"]
    assert [row["restart"] for row in observation["observations"]] == [1, 2]
    expected = {"chapter2-bootstrap": "running", "project-tdd": "queued", "project-web-preview": "running"}
    for row in observation["observations"]:
        assert row["ordinarySessionStatus"] == 200 and row["unchangedDuring"]
        assert row["artifacts"] == row["locks"] == 0
        assert len(row["classes"]) == 3 and {value["Type"]: value["Status"] for value in row["classes"]} == expected


@pytest.mark.cer_assertion(
    "S206_LEGITIMATE_CENTRAL_OWNER_AND_CURRENT_DISPATCH_POLICY_REMAIN_LINKED_BOUNDARY",
    "S206_LEGITIMATE_CENTRAL_OWNER_AND_CURRENT_DISPATCH_POLICY_REMAIN_LINKED_DECISION",
)
def test_legitimate_central_owner_and_current_dispatch_policy_remain_linked():
    _, [central] = read_witness(
        "nq7h", "PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.OrdinaryCentralAccountStatusBoundary",
    )
    _, [dispatch] = read_witness(
        "nq7d", "PhaseA.Platform.Tests.NodeIdentity.S61CurrentDispatchTests.WaitingLocalWorkUsesTheCurrentCentralDecision",
    )
    assert central.get("computerName") and central.get("computerName") == dispatch.get("computerName")
    decision = read_observation(central, "S206_S44_CENTRAL_STATUS:")
    assert decision["allowed"] == 200 and decision["denied"] == 403
    assert decision["active"]["Status"] == 200 and decision["inactive"]["Status"] == 401
    assert decision["initialWrites"] == decision["deniedWrites"] == []
    assert decision["admittedWrites"] == [[decision["target"], 1]]
    rows = {row["mode"]: row for row in read_observation(dispatch, "S206_S61_CURRENT_DISPATCH:")}
    assert rows["current"]["denial"] is None and rows["current"]["workCalls"] == 1
    for mode in ("disabled", "retired"):
        row = rows[mode]
        assert row["queuedBeforeRelease"] == 1 and row["cachedEnabled"] is True
        assert row["denial"] == "current_account_required" and row["workCalls"] == row["authorityChecks"] == 0


def test_admission_and_dispatch_observations_are_distinct():
    binding, results = read_witness(
        "nq7e", "PhaseA.Platform.Tests.NodeIdentity.S61BoundaryTests.QueueRechecksTheCurrentBoundary", count=2,
    )
    observed = [row for result in results for row in read_observation(result, "S206_S61_BOUNDARY:")]
    assert observed == binding["observations"]
    expected = {
        "current": None,
        "production-stopping": "production_admission_closed",
        "projection-home-changed": "current_node_authority_required",
        "projection-home-missing": "current_node_authority_required",
        "projection-revision-changed": "current_node_authority_required",
        "project-no-longer-present": "project_ownership_mismatch",
        "local-binding-missing": "node_binding_unavailable",
    }
    assert {(row["phase"], row["mode"]) for row in observed} == {
        (phase, mode) for phase in ("admission", "dispatch") for mode in expected
    }
    for row in observed:
        denial = expected[row["mode"]]
        permitted = denial is None
        assert row["earlierOwner"] and row["denial"] == denial
        assert row["observedWaiting"] == int(permitted or row["phase"] == "dispatch")
        assert row["workCalls"] == row["authorizationCalls"] == int(permitted)
        assert row["remoteHttpStarts"] == row["waitingAtEnd"] == 0
