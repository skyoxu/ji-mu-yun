"""Bind S75 to the ADR-0061 private reader and AC08 snapshot fixtures."""

import pytest

from test_approved_source_cer import (
    s17_ordinary_eligibility,
    test_snapshot_policy_is_owner_local_with_approved_read as _check_snapshot_scope,
)
from test_s66_ordinary_readback_authority import read_ordinary_project_observations


@pytest.mark.cer_assertion(
    "S206_ARTIFACT_READBACK_RESOLVES_ACTUAL_PROJECT_BEFORE_CONTENT_BOUNDARY",
    "S206_ARTIFACT_READBACK_RESOLVES_ACTUAL_PROJECT_BEFORE_CONTENT_DECISION",
)
def test_actual_project_is_resolved_before_private_content(tmp_path):
    observed = read_ordinary_project_observations(tmp_path)
    private_surfaces = {
        "project-runs", "account-project-runs", "direct-run", "account-run", "artifact-list",
        "direct-artifact", "account-artifact", "route-state", "route-state-evidence", "route-state-artifacts",
        "asset-inventory", "cached-inventory", "gdd", "workflow",
    }
    assert all(observed["Allowed"][name] == "read" for name in private_surfaces)
    assert all(observed["OtherOwner"][name] and observed["OtherOwner"][name] != "read" for name in private_surfaces)
    assert observed["OfflineCalls"] == 0


@pytest.mark.cer_assertion(
    "S206_SNAPSHOT_ENTITLEMENT_IS_OWNER_LOCAL_BOTH_DIRECTIONS_BOUNDARY",
    "S206_SNAPSHOT_ENTITLEMENT_IS_OWNER_LOCAL_BOTH_DIRECTIONS_DECISION",
)
def test_snapshot_entitlement_is_owner_local_both_directions(s17_ordinary_eligibility):
    _check_snapshot_scope(s17_ordinary_eligibility)
