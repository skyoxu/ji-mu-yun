"""ADR-0061 AD18 private observer lifecycle and exact recoverable dispatch."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests."


def _assert_case(completed, tmp_path, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The isolated observer test harness failed: " + (completed.stdout + completed.stderr)[-4000:])
    [report] = tmp_path.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected one fresh TRX for the exact observer case")
    prefix = "S206_S30_OBSERVER_ENROLLMENT:"
    [payload] = [line.strip()[len(prefix):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(prefix)]
    observation = json.loads(payload)
    if not observation["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observation["satisfied"], observation



@pytest.mark.cer_assertion("S206_S30_OBSERVER_LIFECYCLE_BOUNDARY", "S206_S30_OBSERVER_LIFECYCLE_RESULT")
def test_private_observer_lifecycle(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.PrivateObserverLifecycle",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "PrivateObserverLifecycle", "S206_S30_OBSERVER_LIFECYCLE")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_CHANNEL_BOUNDARY", "S206_S30_OBSERVER_CHANNEL_RESULT")
def test_private_observer_channel_scope(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.PrivateObserverChannelScope",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "PrivateObserverChannelScope", "S206_S30_OBSERVER_CHANNEL")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_ACK_BOUNDARY", "S206_S30_OBSERVER_ACK_RESULT")
def test_recoverable_dispatch_requires_observer_ack(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.RequiresObserverAcknowledgement",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "RequiresObserverAcknowledgement", "S206_S30_OBSERVER_ACK")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_ORDINARY_BOUNDARY", "S206_S30_OBSERVER_ORDINARY_RESULT")
def test_ordinary_dispatch_does_not_enroll(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.OrdinaryDispatchDoesNotEnroll",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "OrdinaryDispatchDoesNotEnroll", "S206_S30_OBSERVER_ORDINARY")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_RELEASE_BOUNDARY", "S206_S30_OBSERVER_RELEASE_RESULT")
def test_verified_finish_releases_exact_observer_handle(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.VerifiedFinishReleasesExactHandle",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "VerifiedFinishReleasesExactHandle", "S206_S30_OBSERVER_RELEASE")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_CLEANUP_BOUNDARY", "S206_S30_OBSERVER_CLEANUP_RESULT")
def test_observer_cleans_enrolled_jobs_after_owner_exit(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.ObserverCleansAfterOwnerExit",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "ObserverCleansAfterOwnerExit", "S206_S30_OBSERVER_CLEANUP")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_HANDOFF_BOUNDARY", "S206_S30_OBSERVER_HANDOFF_RESULT")
def test_verified_native_jobs_survive_for_startup_handoff(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.VerifiedJobsSurviveForHandoff",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "VerifiedJobsSurviveForHandoff", "S206_S30_OBSERVER_HANDOFF")

@pytest.mark.cer_assertion("S206_S30_OBSERVER_LOSS_BOUNDARY", "S206_S30_OBSERVER_LOSS_RESULT")
def test_observer_loss_keeps_owned_cleanup_and_closes_admission(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30ObserverDispatchEnrollmentTests.ObserverLossKeepsOwnedCleanup",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        shell=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    _assert_case(completed, tmp_path, "ObserverLossKeepsOwnedCleanup", "S206_S30_OBSERVER_LOSS")
