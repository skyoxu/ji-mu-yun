"""ADR-0041: local feedback only. Synthetic fixture records grant no repository admission."""
import argparse
from collections import Counter
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PHYSICAL = "scripts/tests/test_skill_baseline_physical_native.py"
OTHERS = ("scripts/tests/test_i07_native_bridge.py", "scripts/tests/test_skill_baseline.py")
PROBE = PHYSICAL + "::test_review_controlled_profile_records_actual_runtime_without_optional_plugins"


def pytest(python, *args, capture=False):
    return subprocess.run([str(python), "-B", "-m", "pytest", "-q", "--color=no", "-p", "no:cacheprovider", *args],
                          cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                          stdout=subprocess.PIPE if capture else None, encoding="utf-8", check=False)


def collect(python):
    result = pytest(python, "--collect-only", PHYSICAL, *OTHERS, capture=True)
    if result.returncode:
        raise SystemExit(result.stdout)
    nodes = [n for n in result.stdout.splitlines() if n.startswith("scripts/tests/") and "::" in n]
    if nodes.count(PROBE) != 1 or len(set(nodes)) != len(nodes) or any(
            not any(n.startswith(p + "::") for n in nodes) for p in (PHYSICAL, *OTHERS)):
        raise SystemExit("Missing suite, missing control or duplicate test ID")
    return nodes


def run(python, work, label, selectors, expected):
    report = work / (label + ".xml")
    result = pytest(python, "--basetemp", str(work / label), "--junitxml", str(report), *selectors)
    if result.returncode:
        return False
    cases = list(ET.parse(report).iter("testcase"))
    actual = [t.get("classname").replace(".", "/") + ".py::" + t.get("name") for t in cases]
    return Counter(actual) == Counter(expected) and all(
        t.find(tag) is None for t in cases for tag in ("skipped", "error", "failure"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-python", type=Path, required=True)
    parser.add_argument("--logs", type=Path, default=ROOT / "logs", help="Short writable log directory")
    args = parser.parse_args()
    if os.environ.get("PYTEST_ADDOPTS"):
        raise SystemExit("Unset PYTEST_ADDOPTS before running the three development suites")
    development = args.test_python.resolve(strict=True)
    work = args.logs.resolve() / uuid4().hex[:6]
    work.mkdir(parents=True, exist_ok=False)
    print("Development reports saved under", work, flush=True)
    nodes = collect(sys.executable)
    if nodes != collect(development):
        raise SystemExit("Interpreter collection mismatch")
    # A venv with user-site disabled cannot demonstrate the positive startup control.
    probe_ok = run(sys.executable, work, "p", [PROBE], [PROBE])
    rest = [n for n in nodes if n != PROBE]
    selected = [n for n in rest if n.startswith(PHYSICAL + "::")]
    # pytest 9 accepts a response file. Avoid the Windows process command-line limit.
    selection = work / "selection.txt"
    selection.write_text("\n".join([*selected, *OTHERS]) + "\n", encoding="utf-8")
    suites_ok = run(development, work, "d", ["@" + str(selection)], rest)
    if not (probe_ok and suites_ok):
        raise SystemExit("Development run failed, skipped cases or reported different test IDs")
    print(f"Verified {len(nodes)} local test results across both interpreters")


if __name__ == "__main__":
    main()
