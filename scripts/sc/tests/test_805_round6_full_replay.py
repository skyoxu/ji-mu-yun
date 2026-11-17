import json
import subprocess
import os
from unittest import mock
import sys
import tempfile
from pathlib import Path

import pytest
from scripts.sc import skill_replay_runtime as runtime


ROOT = Path(__file__).resolve().parents[3]
VALIDATOR = ROOT / "execution-plans" / "2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed" / "tools" / "validate_implementation.py"
REPLAY = ROOT / "scripts" / "sc" / "skill_package_replay.py"
PLAN = "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed"
CAPABILITY = "scripts/sc/config/skill-package-validator-capability.v1.json"


def assert_slice_ready(slice_id: str, failure_id: str) -> None:
    try:
        # ADR-0058: keep the same 120-second command bound and every original
        # assertion; the existing owned file transport prevents pipe-reader
        # hangs after a failed leader and preserves real timeout output.
        # This repository-owned test validator originally inherited its
        # authenticated fixture environment via subprocess.run. Restore that
        # test-only transport dependency, not a production channel permission.
        # Public CLI still verifies the real ancestor, candidate and scratch.
        with mock.patch.object(runtime, "child_environment", return_value=dict(os.environ)):
            result = runtime.capture_process(
                [sys.executable, "-B", str(VALIDATOR), "--slice", slice_id], ROOT, timeout=120,
            )
    except subprocess.TimeoutExpired as exc:
        print(f"FAILURE_ID:{failure_id}")
        for label, raw in (("stdout", exc.output), ("stderr", exc.stderr)):
            if raw:
                value = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
                print(label + ":" + value[-2000:])
        pytest.fail(f"{slice_id} validator exceeded 120 seconds")
    if result.returncode != 0:
        print(f"FAILURE_ID:{failure_id}")
        try:
            payload = json.loads(result.stdout)
            print(json.dumps({"status": payload.get("status"), "errors": payload.get("errors", [])}, sort_keys=True))
        except json.JSONDecodeError:
            print(result.stdout[-2000:])
            print(result.stderr[-2000:])
    assert result.returncode == 0


def run_replay(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(REPLAY), *args], cwd=ROOT,
        capture_output=True, text=True, encoding="utf-8", check=False,
    )


@pytest.mark.cer_assertion("RMAP-R6-S0")
def test_s0_repository_owned_validator_capability() -> None:
    assert_slice_ready("RMAP-S0", "RMAP-R6-S0-NOT-READY")


@pytest.mark.cer_assertion("RMAP-R6-S1")
def test_s1_historical_compatibility_replay() -> None:
    result = run_replay("replay-package", "--target", ".agents/skills/run-refactor-implementation-acceptance", "--capability", CAPABILITY, "--probe-mode", "detached-positive-negative")
    if result.returncode != 0:
        print("FAILURE_ID:RMAP-R6-S1-NOT-READY")
    assert result.returncode == 0
    receipt = json.loads(result.stdout)
    assert receipt["status"] == "pass" and receipt["authorizes"] == []
    # The current replay contract records the detached positive control before
    # the detached negative control; retain the historical compatibility
    # assertion while accounting for the explicit positive probe.
    assert [row["exit_code"] for row in receipt["current_wrapper_replay"]["probes"]] == [0, 0, 1]


@pytest.mark.cer_assertion("RMAP-R6-S2")
def test_s2_evaluation_seeds_and_matrix(tmp_path) -> None:
    historical = ROOT / PLAN / 'stable-candidate-replay-matrix.v1.json'
    original = historical.read_bytes()
    # ADR-0058: legacy labels are non-promotable. Exercise the real current
    # producer rather than weakening the source-supported v3 replay contract.
    legacy = run_replay('replay-matrix', '--matrix', historical.relative_to(ROOT).as_posix())
    assert legacy.returncode != 0
    assert json.loads(legacy.stdout)['aggregate_valid'] is False
    # ADR-0058: the real producer owns only repository-relative outputs.
    # Keep its fresh manifest under logs while detached process scratch stays short.
    output_root = Path(tempfile.mkdtemp(prefix='805-s2-', dir=ROOT / 'logs'))
    current = (output_root / 'current-matrix.json').relative_to(ROOT).as_posix()
    prepared = run_replay('prepare-matrix', '--target', '.agents/skills/run-refactor-implementation-acceptance',
                          '--capability', CAPABILITY, '--stable-commit', runtime.TRUST_BASELINE,
                          '--output', current)
    assert prepared.returncode == 0, prepared.stderr
    matrix = json.loads(prepared.stdout)
    assert matrix['schema_version'] == 'jimuyun.stable-candidate-replay-matrix.v3'
    assert matrix['stable']['commit'] == runtime.TRUST_BASELINE
    assert matrix['candidate']['bindings']
    result = run_replay("replay-matrix", "--matrix", current)
    if result.returncode != 0:
        print("FAILURE_ID:RMAP-R6-S2-NOT-READY")
    assert result.returncode == 0, result.stdout + result.stderr
    receipt = json.loads(result.stdout)
    rows = receipt["case_results"]
    assert len(rows) == 6 and all(row["executed"] and row["status"] == "pass" for row in rows)
    assert {row["category"] for row in rows} == {"positive", "negative", "historical_compatibility", "dirty_baseline", "knowledge_read_set", "closed_policy"}
    assert all(row['stable_subject']['pid'] != row['candidate_subject']['pid'] for row in rows)
    assert historical.read_bytes() == original


@pytest.mark.cer_assertion("RMAP-R6-S3")
def test_s3_consumer_and_terminal_integration() -> None:
    commands = [
        [sys.executable, "-B", str(REPLAY), "validate-package", "--target", ".agents/skills/run-refactor-implementation-acceptance", "--capability", CAPABILITY],
        [sys.executable, "-B", "scripts/sc/tests/test_workflow_model_routing.py"],
        [sys.executable, "-B", ".agents/skills/run-refactor-implementation-acceptance/tests/test_skill_replay_contract.py"],
    ]
    for command in commands:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        if result.returncode != 0:
            print("FAILURE_ID:RMAP-R6-S3-NOT-READY")
            print(result.stdout[-2000:])
            print(result.stderr[-2000:])
        assert result.returncode == 0
