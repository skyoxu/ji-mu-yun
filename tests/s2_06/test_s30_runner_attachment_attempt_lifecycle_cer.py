"""ADR-0061 AD18, exact local SQLite attachment attempts and retirement."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests."


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The .NET observation harness failed: " + (completed.stdout + completed.stderr)[-2400:])
    [report] = directory.glob("*.trx")
    [result] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != PREFIX + method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected a fresh successful TRX for the exact attachment attempt observation")
    marker = "S206_S30_ATTACH_ATTEMPT:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observation = json.loads(payload)
    if not observation["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observation["satisfied"], observation


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_SEQUENTIAL_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_SEQUENTIAL_DECISION")
def test_attachment_attempt_second_attempt_requires_retirement(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.SecondAttemptRequiresRetirement",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "SecondAttemptRequiresRetirement", "S206_S30_ATTACH_ATTEMPT_SEQUENTIAL")


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_RACE_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_RACE_DECISION")
def test_attachment_attempt_concurrent_preparations_have_one_winner(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.ConcurrentPreparationsHaveOneWinner",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "ConcurrentPreparationsHaveOneWinner", "S206_S30_ATTACH_ATTEMPT_RACE")


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_IDEMPOTENT_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_IDEMPOTENT_DECISION")
def test_attachment_attempt_same_attempt_is_idempotent(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.SameAttemptIsIdempotent",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "SameAttemptIsIdempotent", "S206_S30_ATTACH_ATTEMPT_IDEMPOTENT")


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_SEPARATE_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_SEPARATE_DECISION")
def test_attachment_attempt_retired_attempt_cannot_confirm_successor(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.RetiredAttemptCannotConfirmSuccessor",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RetiredAttemptCannotConfirmSuccessor", "S206_S30_ATTACH_ATTEMPT_SEPARATE")


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_EXACT_RETIRE_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_EXACT_RETIRE_DECISION")
def test_attachment_attempt_requires_exact_confirmed_empty_job(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.RequiresExactConfirmedEmptyJob",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RequiresExactConfirmedEmptyJob", "S206_S30_ATTACH_ATTEMPT_EXACT_RETIRE")


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_HISTORY_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_HISTORY_DECISION")
def test_attachment_attempt_retains_retired_state_after_reopen(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.RetainsRetiredStateAfterReopen",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "RetainsRetiredStateAfterReopen", "S206_S30_ATTACH_ATTEMPT_HISTORY")


@pytest.mark.cer_assertion("S206_S30_ATTACH_ATTEMPT_LEGACY_BOUNDARY", "S206_S30_ATTACH_ATTEMPT_LEGACY_DECISION")
def test_attachment_attempt_preserves_earlier_schema_states(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentAttemptLifecycleTests.PreservesEarlierSchemaStates",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PreservesEarlierSchemaStates", "S206_S30_ATTACH_ATTEMPT_LEGACY")
