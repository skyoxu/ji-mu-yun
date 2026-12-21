"""ADR-0061 AD16/17: unresolved home or actual physical owner stops dispatch."""

import pytest

from test_s61_current_authority_gaps_cer import read_current_authority_observation
from _s61_current_managed_witness import read_observation, read_witness


@pytest.mark.cer_assertion(
    "S206_NULLABLE_HOME_OR_ACTUAL_OWNER_NEVER_ALLOWS_DISPATCH_BOUNDARY",
    "S206_NULLABLE_HOME_OR_ACTUAL_OWNER_NEVER_ALLOWS_DISPATCH_DECISION",
)
def test_nullable_home_or_actual_owner_never_allows_dispatch():
    # The actual physical owner in SM-IDENTITY-CONTRACT is projects.node_id.
    # An absent project row has no actual owner to resolve.
    legacy = read_current_authority_observation(
        "IncompleteLegacyBindingsCannotReachLocalDispatch", "S206_S61_LEGACY_BINDINGS:",
    )
    rows = {row["mode"]: row for row in legacy["observations"]}
    assert len(rows) == len(legacy["observations"])
    expectations = {
        "current": (None, 1),
        "legacy-null-home": ("current_node_authority_required", 0),
        "legacy-null-project-node": ("project_ownership_mismatch", 0),
        "missing-project": ("project_ownership_mismatch", 0),
    }
    for mode, (denial, call_count) in expectations.items():
        assert rows[mode]["denial"] == denial
        assert rows[mode]["checks"] == rows[mode]["work"] == call_count

    witness, results = read_witness(
        "nq7e", "PhaseA.Platform.Tests.NodeIdentity.S61BoundaryTests.QueueRechecksTheCurrentBoundary",
        count=2,
    )
    observed = [row for result in results for row in read_observation(result, "S206_S61_BOUNDARY:")]
    assert observed == witness["observations"]
    for phase in ("admission", "dispatch"):
        [missing_home] = [row for row in observed
                          if row["phase"] == phase and row["mode"] == "projection-home-missing"]
        assert missing_home["earlierOwner"]
        assert missing_home["observedWaiting"] == int(phase == "dispatch")
        assert missing_home["denial"] == "current_node_authority_required"
        assert missing_home["authorizationCalls"] == missing_home["workCalls"] == 0
        assert missing_home["waitingAtEnd"] == missing_home["remoteHttpStarts"] == 0
