"""Bind the four S92-R1 acceptance IDs to the existing owned-fixture observations."""

import pytest

from test_node_authority_cer import (
    s92_owned_read_observations,
    test_home_gate_precedes_private_content_selection as _home_gate,
    test_local_protected_write_compares_fresh_owner_immediately_before_commit as _current_write,
    test_missing_home_or_owner_denies_before_local_read as _missing_owner,
)
from test_node_persistence_cer import (
    test_workspace_logical_id_is_independent_of_placement as _workspace_key,
)


@pytest.mark.cer_assertion(
    "S206_WORKSPACE_LOGICAL_ID_IS_INDEPENDENT_OF_PLACEMENT_CONTROL",
    "S206_WORKSPACE_LOGICAL_ID_IS_INDEPENDENT_OF_PLACEMENT_RESULT",
)
def test_workspace_key_is_independent_of_placement():
    _workspace_key()


@pytest.mark.cer_assertion(
    "S206_LOCAL_PROTECTED_WRITE_COMPARES_FRESH_OWNER_IMMEDIATELY_BEFORE_COMMIT_BOUNDARY",
    "S206_LOCAL_PROTECTED_WRITE_COMPARES_FRESH_OWNER_IMMEDIATELY_BEFORE_COMMIT_DECISION",
)
def test_existing_write_uses_current_owned_project():
    _current_write()


@pytest.mark.cer_assertion(
    "S206_HOME_GATE_PRECEDES_PRIVATE_CONTENT_SELECTION_CONTROL",
    "S206_HOME_GATE_PRECEDES_PRIVATE_CONTENT_SELECTION_RESULT",
)
def test_owned_home_is_checked_before_content(s92_owned_read_observations):
    _home_gate(s92_owned_read_observations)


@pytest.mark.cer_assertion(
    "S206_MISSING_HOME_OR_OWNER_DENIES_BEFORE_LOCAL_READ_BOUNDARY",
    "S206_MISSING_HOME_OR_OWNER_DENIES_BEFORE_LOCAL_READ_DECISION",
)
def test_unresolved_home_and_owner_keep_content_unread(s92_owned_read_observations):
    _missing_owner(s92_owned_read_observations)
