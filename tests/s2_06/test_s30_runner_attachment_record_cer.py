"""ADR-0061 AD18, durable attachment records in isolated SQLite stores."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _assert_case(completed, directory, method, failure_id):
    if completed.returncode:
        raise RuntimeError("The .NET observation harness failed: " + completed.stdout[-1800:])
    [report] = directory.glob("*.trx")
    root = ET.parse(report).getroot()
    [result] = root.findall(".//{*}UnitTestResult")
    if result.attrib["testName"] != method or result.attrib["outcome"] != "Passed":
        raise RuntimeError("Expected a fresh successful TRX for the exact observation method")
    marker = "S206_S30_ATTACHMENT_RECORD:"
    [payload] = [line.strip()[len(marker):] for line in result.findtext(".//{*}StdOut", "").splitlines()
                 if line.strip().startswith(marker)]
    observed = json.loads(payload)
    if not observed["satisfied"]:
        print("FAILURE_ID:" + failure_id)
    assert observed["satisfied"], observed


@pytest.mark.cer_assertion("S206_S30_ATTACH_RECORD_CONFIRM_MATCH_BOUNDARY", "S206_S30_ATTACH_RECORD_CONFIRM_MATCH_DECISION")
def test_attachment_record_confirms_only_matching_platform_attachment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.ConfirmsOnlyMatchingPlatformAttachment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.ConfirmsOnlyMatchingPlatformAttachment", "S206_S30_ATTACH_RECORD_CONFIRM_MATCH")


@pytest.mark.cer_assertion("S206_S30_ATTACH_RECORD_LEGACY_BOUNDARY", "S206_S30_ATTACH_RECORD_LEGACY_DECISION")
def test_attachment_record_preserves_legacy_rows_without_inferred_attachment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.PreservesLegacyRowsWithoutInferredAttachment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.PreservesLegacyRowsWithoutInferredAttachment", "S206_S30_ATTACH_RECORD_LEGACY")


@pytest.mark.cer_assertion("S206_S30_ATTACH_RECORD_READBACK_BOUNDARY", "S206_S30_ATTACH_RECORD_READBACK_DECISION")
def test_attachment_record_retains_confirmed_attachment_and_exact_binding_after_reopen(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.RetainsConfirmedAttachmentAndExactBindingAfterReopen",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.RetainsConfirmedAttachmentAndExactBindingAfterReopen", "S206_S30_ATTACH_RECORD_READBACK")


@pytest.mark.cer_assertion("S206_S30_ATTACH_RECORD_PREPARE_BOUNDARY", "S206_S30_ATTACH_RECORD_PREPARE_DECISION")
def test_attachment_record_persists_preparation_without_confirming_attachment(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.PersistsPreparationWithoutConfirmingAttachment",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.PersistsPreparationWithoutConfirmingAttachment", "S206_S30_ATTACH_RECORD_PREPARE")


@pytest.mark.cer_assertion("S206_S30_ATTACH_RECORD_REPEAT_BOUNDARY", "S206_S30_ATTACH_RECORD_REPEAT_DECISION")
def test_attachment_record_repeats_exact_attachment_transitions_idempotently(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.RepeatsExactAttachmentTransitionsIdempotently",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.RepeatsExactAttachmentTransitionsIdempotently", "S206_S30_ATTACH_RECORD_REPEAT")


@pytest.mark.cer_assertion("S206_S30_ATTACH_RECORD_NONMUTATION_BOUNDARY", "S206_S30_ATTACH_RECORD_NONMUTATION_DECISION")
def test_attachment_record_preserves_commitments_on_invalid_attachment_input(tmp_path):
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.PreservesCommitmentsOnInvalidAttachmentInput",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    _assert_case(completed, tmp_path, "PhaseA.Platform.Tests.NodeIdentity.S30RunnerAttachmentRecordTests.PreservesCommitmentsOnInvalidAttachmentInput", "S206_S30_ATTACH_RECORD_NONMUTATION")
