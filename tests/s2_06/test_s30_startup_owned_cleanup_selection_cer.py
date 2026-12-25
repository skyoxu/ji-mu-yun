"""ADR-0061 AD18, read-only startup selection for verified owned Runner cleanup."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The .NET startup selection harness failed: " + (completed.stdout + completed.stderr)[-2400:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected a fresh successful TRX for the exact startup observation")
    marker = "S206_S30_STARTUP_CLEANUP:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observation = json.loads(payload)
    if not observation["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observation["satisfied"], observation


@pytest.mark.cer_assertion("S206_S30_STARTUP_CLEANUP_UNION_BOUNDARY", "S206_S30_STARTUP_CLEANUP_UNION_DECISION")
def test_startup_cleanup_covers_all_running_and_locked_work(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.CoversAllRunningAndLockedWork",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "CoversAllRunningAndLockedWork", "S206_S30_STARTUP_CLEANUP_UNION")


@pytest.mark.cer_assertion("S206_S30_STARTUP_CLEANUP_MATCH_BOUNDARY", "S206_S30_STARTUP_CLEANUP_MATCH_DECISION")
def test_startup_cleanup_ignores_unconfirmed_or_stale_attachment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.IgnoresUnconfirmedOrStaleAttachment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "IgnoresUnconfirmedOrStaleAttachment", "S206_S30_STARTUP_CLEANUP_MATCH")


@pytest.mark.cer_assertion("S206_S30_STARTUP_CLEANUP_ACCOUNT_BOUNDARY", "S206_S30_STARTUP_CLEANUP_ACCOUNT_DECISION")
def test_startup_cleanup_uses_exact_native_zero(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.UsesExactNativeZero",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "UsesExactNativeZero", "S206_S30_STARTUP_CLEANUP_ACCOUNT")


@pytest.mark.cer_assertion("S206_S30_STARTUP_CLEANUP_UNAVAILABLE_BOUNDARY", "S206_S30_STARTUP_CLEANUP_UNAVAILABLE_DECISION")
def test_startup_cleanup_rejects_missing_job_or_retired_attempt(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.RejectsMissingJobOrRetiredAttempt",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RejectsMissingJobOrRetiredAttempt", "S206_S30_STARTUP_CLEANUP_UNAVAILABLE")


@pytest.mark.cer_assertion("S206_S30_STARTUP_CLEANUP_COMPLETE_BOUNDARY", "S206_S30_STARTUP_CLEANUP_COMPLETE_DECISION")
def test_startup_cleanup_requires_every_dirty_commitment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.RequiresEveryDirtyCommitment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RequiresEveryDirtyCommitment", "S206_S30_STARTUP_CLEANUP_COMPLETE")


@pytest.mark.cer_assertion("S206_S30_STARTUP_CLEANUP_READONLY_BOUNDARY", "S206_S30_STARTUP_CLEANUP_READONLY_DECISION")
def test_startup_cleanup_preserves_readonly_state(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.PreservesReadonlyState",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreservesReadonlyState", "S206_S30_STARTUP_CLEANUP_READONLY")
