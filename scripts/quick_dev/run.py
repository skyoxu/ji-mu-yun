#!/usr/bin/env python3
"""Stable Chapter 4/5/6 Quick Dev entrypoint."""
from __future__ import annotations

import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
if __name__ == "__main__":
    from skill_admission_release import require_admission
    try:
        # ADR-0041/0062: verify the released reader and recheck the caller's own runtime.
        import hashlib
        import os
        import subprocess
        reader = Path(r"C:\jpre25\isr932v4\scripts\skill_admission_release.py")
        decision = {"status": "legacy"}
        if os.name == "nt" and reader.exists():
            if reader.resolve(strict=True) != reader or hashlib.sha256(reader.read_bytes()).hexdigest() != "227099e7667f25048c2c4f33f3c2c046723deb824b5987b0a9ed4f99292faba7":
                raise ValueError("SKILL_ADMISSION:installed-reader-bytes-changed")
            request = {"root": str(ROOT), "entry": str(Path(__file__).resolve()), "skill": "quick-dev", "argv": sys.argv[1:]}
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            response = subprocess.run([sys.executable, "-B", "-P", str(reader), "consume"],
                                      input=json.dumps(request).encode("utf-8"), stdout=subprocess.PIPE,
                                      cwd=reader.parent.parent, env=env, check=False)
            decision = json.loads(response.stdout)
            if response.returncode != 0:
                raise ValueError(decision.get("reason", "SKILL_ADMISSION:installed-reader-refused"))
        if decision["status"] == "legacy":
            if os.name == "nt" and ROOT == Path(r"C:\jpre25\r"):
                raise ValueError("SKILL_ADMISSION:registered-reader-required")
            require_admission(ROOT, "quick-dev", sys.argv[1:])
        elif decision["status"] == "admitted":
            from skill_admission_release import selected_reader
            caller = selected_reader()
            scoped = decision.pop("runtime_binding", None)
            if scoped is None:
                caller.require_runtime_component(ROOT, "quick-dev", decision.pop("caller_runtime"))
            else:
                current = {
                    "skill": "quick-dev", "run_id": decision["run_id"], "generation": decision["generation"],
                    "root": str(ROOT), "target": decision["input_fingerprint"], "certificate": decision["certificate"],
                    "core": caller.fingerprint(ROOT, "quick-dev")["sha256"],
                    "runtime": caller.runtime_fingerprint(ROOT, "quick-dev")["sha256"],
                    "contracts": caller.digest(caller.wire(caller._component_contract(ROOT, "quick-dev"))),
                    "tools": caller.tool_versions(), "environment": caller._component_environment(),
                }
                if current != scoped:
                    raise ValueError("SKILL_ADMISSION:initial-runtime-caller-binding-changed")
        elif decision["status"] != "fixture":
            raise ValueError("SKILL_ADMISSION:unknown-reader-result")
        if sys.argv[1:] == ["--admission-receipt"]:
            if decision["status"] != "admitted":
                raise ValueError("SKILL_ADMISSION:current-full-certificate-required")
            print(json.dumps(decision, sort_keys=True))
            raise SystemExit(0)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "authorizes": []}))
        raise SystemExit(1)
    from workflow_unit_budget import public_entry
    supervised_exit = public_entry("quick-dev", ROOT, sys.argv)
    if supervised_exit is not None:
        raise SystemExit(supervised_exit)
TOOLS = ROOT / ".agents" / "skills" / "quick-dev-tdd-adapter" / "tools"
TARGET = TOOLS / "stable_runner.py"
if not TARGET.is_file():
    raise SystemExit("stable Quick Dev runner is missing")
sys.path.insert(0, str(TOOLS))


def _consume_value(flag: str) -> str | None:
    if flag not in sys.argv:
        return None
    index = sys.argv.index(flag)
    if index + 1 >= len(sys.argv):
        raise SystemExit(f"{flag} requires a value")
    value = sys.argv[index + 1]
    del sys.argv[index:index + 2]
    return value


def _peek_value(flag: str) -> str | None:
    if flag not in sys.argv:
        return None
    index = sys.argv.index(flag)
    if index + 1 >= len(sys.argv):
        return None
    return sys.argv[index + 1]


def _inside_root(raw: str, label: str) -> Path:
    path = Path(raw).resolve()
    try:
        path.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise SystemExit(f"{label} must be inside repository") from exc
    if not path.is_file() or path.is_symlink():
        raise SystemExit(f"{label} is missing or unsafe")
    return path


def _public_repeat_guard() -> int | None:
    """Block a third identical deterministic failure before process launch."""
    if _peek_value("--action") != "execute-stage":
        return None
    history_raw = _consume_value("--failure-history")
    if history_raw is None:
        return None
    action = None
    if "--action" in sys.argv:
        index = sys.argv.index("--action")
        action = sys.argv[index + 1] if index + 1 < len(sys.argv) else None
    if action != "execute-stage":
        raise SystemExit("--failure-history is valid only for --action execute-stage")
    if "--descriptor" not in sys.argv:
        raise SystemExit("--failure-history requires --descriptor")
    descriptor_index = sys.argv.index("--descriptor")
    if descriptor_index + 1 >= len(sys.argv):
        raise SystemExit("--descriptor requires a value")
    descriptor_path = _inside_root(sys.argv[descriptor_index + 1], "descriptor")
    history_path = _inside_root(history_raw, "failure-history")
    descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
    history = json.loads(history_path.read_text(encoding="utf-8"))
    if not isinstance(descriptor, dict) or not isinstance(history, list):
        raise SystemExit("repeat guard inputs must be descriptor object and history list")
    from repeat_guard import repeat_guard

    result = repeat_guard(descriptor=descriptor, history=history)
    if result["status"] == "blocked":
        print(json.dumps(result, sort_keys=True))
        return 0
    return None


def _public_q1_planned_contract_guard() -> int | None:
    """Fail closed on an incomplete planned descriptor contract before Q1 runtime probe."""
    if "--recommendation-only" in sys.argv:
        return None
    action = _peek_value("--action") or "preflight"
    if action not in {"preflight", "run-preflight"}:
        return None
    plan_raw = _peek_value("--plan")
    slice_id = _peek_value("--slice")
    if plan_raw is None or slice_id is None:
        return None  # Let the stable argparse contract report missing required CLI values.
    plan = Path(plan_raw).resolve()
    try:
        plan.relative_to(ROOT.resolve())
    except ValueError:
        print(json.dumps({"status": "blocked", "recommended_action": "repair-vdd", "reason": "plan must be inside repository"}, sort_keys=True))
        return 1
    semantic = plan / "semantic-plan-bundle.v1.json"
    if not semantic.is_file() or semantic.is_symlink():
        return None  # Stable runner owns legacy/current plan routing diagnostics.
    timeout_raw = _peek_value("--worker-timeout-seconds")
    try:
        timeout_seconds = int(timeout_raw) if timeout_raw is not None else 1800
        bundle = json.loads(semantic.read_text(encoding="utf-8"))
        if not isinstance(bundle, dict):
            raise ValueError("semantic plan must be JSON object")
        from q1_planned_preflight import validate_planned_preflight

        validate_planned_preflight(
            workspace=ROOT,
            bundle=bundle,
            slice_id=slice_id,
            timeout_seconds=timeout_seconds,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "recommended_action": "repair-vdd", "reason": str(exc)}, sort_keys=True))
        return 1
    return None


def _public_red_production_entry_guard() -> int | None:
    """Reject fabricated RED selectors before any public RED process launch."""
    action = _peek_value("--action") or "preflight"
    if action not in {"run-red", "execute-stage"}:
        return None
    plan_raw = _peek_value("--plan")
    slice_id = _peek_value("--slice")
    if plan_raw is None or slice_id is None:
        return None
    plan = Path(plan_raw).resolve()
    try:
        plan.relative_to(ROOT.resolve())
    except ValueError:
        return None
    semantic = plan / "semantic-plan-bundle.v1.json"
    if not semantic.is_file() or semantic.is_symlink():
        return None

    descriptor_path: Path | None = None
    if action == "run-red":
        run_raw = _peek_value("--run-dir")
        if run_raw is None:
            return None
        run_dir = Path(run_raw).resolve()
        try:
            run_dir.relative_to(ROOT.resolve())
        except ValueError:
            return None
        descriptor_path = run_dir / "descriptors" / "red.json"
    else:
        descriptor_raw = _peek_value("--descriptor")
        if descriptor_raw is None:
            return None
        descriptor_path = Path(descriptor_raw).resolve()
        try:
            descriptor_path.relative_to(ROOT.resolve())
        except ValueError:
            return None

    if not descriptor_path.is_file() or descriptor_path.is_symlink():
        return None  # Stable runner reports missing descriptor with its canonical diagnostic.
    try:
        bundle = json.loads(semantic.read_text(encoding="utf-8"))
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
        if not isinstance(bundle, dict) or not isinstance(descriptor, dict):
            raise ValueError("RED guard inputs must be JSON objects")
        if descriptor.get("stage") != "red":
            return None
        from red_production_entry_guard import validate_red_production_entry

        validate_red_production_entry(
            workspace=ROOT,
            bundle=bundle,
            slice_id=slice_id,
            descriptor=descriptor,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "recommended_action": "author-red", "reason": str(exc)}, sort_keys=True))
        return 1
    return None


guard_exit = _public_repeat_guard()
if guard_exit is not None:
    raise SystemExit(guard_exit)
q1_exit = _public_q1_planned_contract_guard()
if q1_exit is not None:
    raise SystemExit(q1_exit)
red_guard_exit = _public_red_production_entry_guard()
if red_guard_exit is not None:
    raise SystemExit(red_guard_exit)
runpy.run_path(str(TARGET), run_name="__main__")
