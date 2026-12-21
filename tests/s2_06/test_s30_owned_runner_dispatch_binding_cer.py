"""ADR-0061 AD18, protected local Runner binding and dispatch release observations."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The .NET dispatch harness failed: " + (completed.stdout + completed.stderr)[-2400:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected a fresh successful TRX for the exact dispatch observation")
    marker = "S206_S30_OWNED_DISPATCH:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    payload = json.loads(payload)
    if not payload["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert payload["satisfied"], payload


@pytest.mark.cer_assertion("S206_S30_OWNED_DISPATCH_EXACT_BOUNDARY", "S206_S30_OWNED_DISPATCH_EXACT_DECISION")
def test_owned_dispatch_resolves_current_commitment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests.ResolvesCurrentCommitment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "ResolvesCurrentCommitment", "S206_S30_OWNED_DISPATCH_EXACT")


@pytest.mark.cer_assertion("S206_S30_OWNED_DISPATCH_MISMATCH_BOUNDARY", "S206_S30_OWNED_DISPATCH_MISMATCH_DECISION")
def test_owned_dispatch_refuses_mismatched_commitments(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests.RefusesMismatchedCommitments",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RefusesMismatchedCommitments", "S206_S30_OWNED_DISPATCH_MISMATCH")


@pytest.mark.cer_assertion("S206_S30_OWNED_DISPATCH_ORDER_BOUNDARY", "S206_S30_OWNED_DISPATCH_ORDER_DECISION")
def test_owned_dispatch_prepares_and_confirms_before_release(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests.PreparesAndConfirmsBeforeRelease",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreparesAndConfirmsBeforeRelease", "S206_S30_OWNED_DISPATCH_ORDER")


@pytest.mark.cer_assertion("S206_S30_OWNED_DISPATCH_UNCONFIRMED_BOUNDARY", "S206_S30_OWNED_DISPATCH_UNCONFIRMED_DECISION")
def test_owned_dispatch_never_confirms_missing_attachment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests.NeverConfirmsMissingAttachment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "NeverConfirmsMissingAttachment", "S206_S30_OWNED_DISPATCH_UNCONFIRMED")


@pytest.mark.cer_assertion("S206_S30_OWNED_DISPATCH_RETIRE_BOUNDARY", "S206_S30_OWNED_DISPATCH_RETIRE_DECISION")
def test_owned_dispatch_retires_only_after_owned_job_is_empty(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests.RetiresOnlyAfterOwnedJobIsEmpty",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RetiresOnlyAfterOwnedJobIsEmpty", "S206_S30_OWNED_DISPATCH_RETIRE")


@pytest.mark.cer_assertion("S206_S30_OWNED_DISPATCH_LEGACY_BOUNDARY", "S206_S30_OWNED_DISPATCH_LEGACY_DECISION")
def test_owned_dispatch_preserves_nonrecoverable_path(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30OwnedRunnerDispatchBindingTests.PreservesNonrecoverablePath",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreservesNonrecoverablePath", "S206_S30_OWNED_DISPATCH_LEGACY")
