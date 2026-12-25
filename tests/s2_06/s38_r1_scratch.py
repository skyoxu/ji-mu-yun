"""ADR-0061: reserve isolated pytest scratch for the four declared S38-R1 cases."""

from pathlib import Path
from tempfile import mkdtemp

import pytest


TEST = "tests/s2_06/test_node_configuration.py"
CASES = frozenset(
    f"{TEST}::{name}"
    for name in (
        "test_endpoint_roles_have_explicit_protected_independent_purposes",
        "test_startup_purpose_and_role_invariants_remain_independent",
        "test_endpoint_purposes_remain_distinct",
        "test_startup_roles_are_explicit_and_not_inferred_from_phase",
    )
)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    if len(config.args) != len(CASES) or frozenset(config.args) != CASES:
        raise pytest.UsageError("S38-R1 scratch requires the four declared case selectors")
    if config.option.basetemp is not None:
        raise pytest.UsageError("S38-R1 scratch cannot replace an explicit base directory")

    logs = Path(__file__).absolute().parents[2] / "logs"
    if not logs.is_dir() or logs.resolve(strict=True) != logs:
        raise pytest.UsageError("S38-R1 scratch requires a real repository logs directory")

    # Keep the leaf absent so the existing trx_support safety gate can check it.
    owned = Path(mkdtemp(prefix="s38r1-pytest-", dir=logs))
    config.option.basetemp = str(owned / "pytest")
