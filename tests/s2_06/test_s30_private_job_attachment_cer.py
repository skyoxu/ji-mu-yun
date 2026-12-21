"""ADR-0061 AD18, private Windows Job observation with disposable same-account children."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30PrivateJobAttachmentTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The Windows Job harness failed: " + (completed.stdout + completed.stderr)[-2200:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected a fresh successful TRX for the exact Windows Job observation")
    marker = "S206_S30_PRIVATE_JOB:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observation = json.loads(payload)
    if not observation["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observation["satisfied"], observation


@pytest.mark.cer_assertion("S206_S30_PRIVATE_JOB_PROTECTED_BOUNDARY", "S206_S30_PRIVATE_JOB_PROTECTED_DECISION")
def test_private_job_protected_limits(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30PrivateJobAttachmentTests.ProtectedLimits",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "ProtectedLimits", "S206_S30_PRIVATE_JOB_PROTECTED")


@pytest.mark.cer_assertion("S206_S30_PRIVATE_JOB_DISTINCT_BOUNDARY", "S206_S30_PRIVATE_JOB_DISTINCT_DECISION")
def test_private_job_distinct_identities(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30PrivateJobAttachmentTests.DistinctIdentities",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "DistinctIdentities", "S206_S30_PRIVATE_JOB_DISTINCT")


@pytest.mark.cer_assertion("S206_S30_PRIVATE_JOB_ACCOUNTING_BOUNDARY", "S206_S30_PRIVATE_JOB_ACCOUNTING_DECISION")
def test_private_job_exact_query_accounting(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30PrivateJobAttachmentTests.ExactQueryAccounting",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "ExactQueryAccounting", "S206_S30_PRIVATE_JOB_ACCOUNTING")


@pytest.mark.cer_assertion("S206_S30_PRIVATE_JOB_REJECT_BOUNDARY", "S206_S30_PRIVATE_JOB_REJECT_DECISION")
def test_private_job_rejects_unowned_or_unattached(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30PrivateJobAttachmentTests.RejectsUnownedOrUnattached",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RejectsUnownedOrUnattached", "S206_S30_PRIVATE_JOB_REJECT")


@pytest.mark.cer_assertion("S206_S30_PRIVATE_JOB_CLEANUP_BOUNDARY", "S206_S30_PRIVATE_JOB_CLEANUP_DECISION")
def test_private_job_owned_cleanup(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30PrivateJobAttachmentTests.OwnedCleanup",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "OwnedCleanup", "S206_S30_PRIVATE_JOB_CLEANUP")
