"""ADR-0041: stable fixture API; historical task fixtures are external inputs.

This helper grants no task, execution, completion or evidence authority.
"""
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parents[4]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.task_extensions.legacy_protocol.fixture_support import (
    hydrate_protocol_fixture, load_protocol_run,
)
