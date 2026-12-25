"""ADR-0061 AD18, isolated native retained Job observations for S30."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The Windows fixture did not complete: " + (completed.stdout + completed.stderr)[-2400:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected a fresh successful TRX for the exact Windows observation")
    marker = "S206_S30_RETAINED_CLEANUP:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observed = json.loads(payload)
    if not observed["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observed["satisfied"], observed


@pytest.mark.cer_assertion("S206_S30_RETAINED_CLEANUP_RETAIN_BOUNDARY", "S206_S30_RETAINED_CLEANUP_RETAIN_DECISION")
def test_retained_cleanup_retains_exact_job_or_refuses(tmp_path):
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests.RetainsExactJobOrRefuses",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(result, tmp_path, "RetainsExactJobOrRefuses", "S206_S30_RETAINED_CLEANUP_RETAIN")


@pytest.mark.cer_assertion("S206_S30_RETAINED_CLEANUP_SEPARATE_BOUNDARY", "S206_S30_RETAINED_CLEANUP_SEPARATE_DECISION")
def test_retained_cleanup_retains_independent_jobs(tmp_path):
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests.RetainsIndependentJobs",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(result, tmp_path, "RetainsIndependentJobs", "S206_S30_RETAINED_CLEANUP_SEPARATE")


@pytest.mark.cer_assertion("S206_S30_RETAINED_CLEANUP_FIXED_BOUNDARY", "S206_S30_RETAINED_CLEANUP_FIXED_DECISION")
def test_retained_cleanup_refuses_unbound_selector(tmp_path):
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests.RefusesUnboundSelector",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(result, tmp_path, "RefusesUnboundSelector", "S206_S30_RETAINED_CLEANUP_FIXED")


@pytest.mark.cer_assertion("S206_S30_RETAINED_CLEANUP_EXIT_BOUNDARY", "S206_S30_RETAINED_CLEANUP_EXIT_DECISION")
def test_retained_cleanup_requires_exact_scheduler_exit(tmp_path):
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests.RequiresExactSchedulerExit",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(result, tmp_path, "RequiresExactSchedulerExit", "S206_S30_RETAINED_CLEANUP_EXIT")


@pytest.mark.cer_assertion("S206_S30_RETAINED_CLEANUP_ZERO_BOUNDARY", "S206_S30_RETAINED_CLEANUP_ZERO_DECISION")
def test_retained_cleanup_checks_zero_after_termination(tmp_path):
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests.ChecksZeroAfterTermination",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(result, tmp_path, "ChecksZeroAfterTermination", "S206_S30_RETAINED_CLEANUP_ZERO")


@pytest.mark.cer_assertion("S206_S30_RETAINED_CLEANUP_RELEASE_BOUNDARY", "S206_S30_RETAINED_CLEANUP_RELEASE_DECISION")
def test_retained_cleanup_releases_only_its_handle(tmp_path):
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RetainedJobCleanupObserverTests.ReleasesOnlyItsHandle",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(result, tmp_path, "ReleasesOnlyItsHandle", "S206_S30_RETAINED_CLEANUP_RELEASE")
