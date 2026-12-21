"""S9 binds creation, import, and limiter observations from disposable owned projects."""

import pytest

from test_node_role_closure_cer import (
    test_creation_and_import_gate_before_ordinary_admission as _admission,
    test_project_creation_observes_current_role as _wait,
)


@pytest.mark.cer_assertion(
    "S206_CREATION_FAMILIES_CHECK_AUTHORITY_BEFORE_PROVISIONING_BOUNDARY",
    "S206_CREATION_FAMILIES_CHECK_AUTHORITY_BEFORE_PROVISIONING_DECISION",
)
def test_creation_families_check_authority_before_provisioning(tmp_path):
    try:
        _admission(tmp_path)
        _wait(tmp_path)
    except AssertionError:
        print("FAILURE_ID:S206_CREATION_FAMILIES_CHECK_AUTHORITY_BEFORE_PROVISIONING")
        raise
