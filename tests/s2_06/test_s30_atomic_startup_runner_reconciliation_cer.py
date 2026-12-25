"""ADR-0061 AD18, exact atomic recovery on disposable startup metadata."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30AtomicStartupRunnerReconciliationTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The disposable SQLite startup harness failed: " + (completed.stdout + completed.stderr)[-3000:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected one fresh TRX for the exact recovery transaction case")
    marker = "S206_S30_STARTUP_ATOMIC:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observation = json.loads(payload)
    if not observation["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observation["satisfied"], observation


@pytest.mark.cer_assertion("S206_S30_STARTUP_ATOMIC_COMMIT_BOUNDARY", "S206_S30_STARTUP_ATOMIC_COMMIT_DECISION")
def test_startup_atomic_commits_complete_set(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30AtomicStartupRunnerReconciliationTests.CommitsCompleteSet",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "CommitsCompleteSet", "S206_S30_STARTUP_ATOMIC_COMMIT")


@pytest.mark.cer_assertion("S206_S30_STARTUP_ATOMIC_RECHECK_BOUNDARY", "S206_S30_STARTUP_ATOMIC_RECHECK_DECISION")
def test_startup_atomic_refuses_ineligible_sets(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30AtomicStartupRunnerReconciliationTests.RefusesIneligibleSets",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RefusesIneligibleSets", "S206_S30_STARTUP_ATOMIC_RECHECK")


@pytest.mark.cer_assertion("S206_S30_STARTUP_ATOMIC_ROLLBACK_BOUNDARY", "S206_S30_STARTUP_ATOMIC_ROLLBACK_DECISION")
def test_startup_atomic_rolls_back_after_second_write_fails(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30AtomicStartupRunnerReconciliationTests.RollsBackAfterSecondWriteFails",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RollsBackAfterSecondWriteFails", "S206_S30_STARTUP_ATOMIC_ROLLBACK")


@pytest.mark.cer_assertion("S206_S30_STARTUP_ATOMIC_REPLAY_BOUNDARY", "S206_S30_STARTUP_ATOMIC_REPLAY_DECISION")
def test_startup_atomic_preserves_successful_result_on_replay(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30AtomicStartupRunnerReconciliationTests.PreservesSuccessfulResultOnReplay",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreservesSuccessfulResultOnReplay", "S206_S30_STARTUP_ATOMIC_REPLAY")


@pytest.mark.cer_assertion("S206_S30_STARTUP_ATOMIC_OWNER_BOUNDARY", "S206_S30_STARTUP_ATOMIC_OWNER_DECISION")
def test_startup_atomic_requires_startup_maintenance(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30AtomicStartupRunnerReconciliationTests.RequiresStartupMaintenance",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RequiresStartupMaintenance", "S206_S30_STARTUP_ATOMIC_OWNER")
