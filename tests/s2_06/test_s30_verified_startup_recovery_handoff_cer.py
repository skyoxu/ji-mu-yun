"""ADR-0061 AD18, verified prior cleanup at the existing startup gate."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The disposable startup harness failed: " + (completed.stdout + completed.stderr)[-3000:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected one fresh TRX for the exact startup gate case")
    marker = "S206_S30_STARTUP_HANDOFF:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observation = json.loads(payload)
    if not observation["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observation["satisfied"], observation


@pytest.mark.cer_assertion("S206_S30_STARTUP_HANDOFF_LOCK_BOUNDARY", "S206_S30_STARTUP_HANDOFF_LOCK_DECISION")
def test_startup_handoff_requires_held_scheduler_owner(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RequiresHeldSchedulerOwner",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RequiresHeldSchedulerOwner", "S206_S30_STARTUP_HANDOFF_LOCK")


@pytest.mark.cer_assertion("S206_S30_STARTUP_HANDOFF_INTEGRITY_BOUNDARY", "S206_S30_STARTUP_HANDOFF_INTEGRITY_DECISION")
def test_startup_handoff_preserves_binding_integrity_gate(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.PreservesBindingIntegrityGate",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreservesBindingIntegrityGate", "S206_S30_STARTUP_HANDOFF_INTEGRITY")


@pytest.mark.cer_assertion("S206_S30_STARTUP_HANDOFF_PROOF_BOUNDARY", "S206_S30_STARTUP_HANDOFF_PROOF_DECISION")
def test_startup_handoff_reads_proof_before_maintenance(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.ReadsProofBeforeMaintenance",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "ReadsProofBeforeMaintenance", "S206_S30_STARTUP_HANDOFF_PROOF")


@pytest.mark.cer_assertion("S206_S30_STARTUP_HANDOFF_REFUSAL_BOUNDARY", "S206_S30_STARTUP_HANDOFF_REFUSAL_DECISION")
def test_startup_handoff_refuses_unknown_and_stale_evidence(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RefusesUnknownAndStaleEvidence", "S206_S30_STARTUP_HANDOFF_REFUSAL")


@pytest.mark.cer_assertion("S206_S30_STARTUP_HANDOFF_RECHECK_BOUNDARY", "S206_S30_STARTUP_HANDOFF_RECHECK_DECISION")
def test_startup_handoff_rechecks_after_reconciliation(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RechecksAfterReconciliation",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RechecksAfterReconciliation", "S206_S30_STARTUP_HANDOFF_RECHECK")


@pytest.mark.cer_assertion("S206_S30_STARTUP_HANDOFF_FRESH_BOUNDARY", "S206_S30_STARTUP_HANDOFF_FRESH_DECISION")
def test_startup_handoff_preserves_fresh_and_idle_start(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.PreservesFreshAndIdleStart",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreservesFreshAndIdleStart", "S206_S30_STARTUP_HANDOFF_FRESH")
