"""ADR-0061: keep the exact Windows Job Object cleanup observation in CER."""

from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest


METHOD = (
    "PhaseA.Platform.Tests.NodeIdentity.S77RunnerJobCompletionTests."
    "ConfirmsOnlyVerifiedOwnedJobCompletion"
)
FAILURE = "S77_VERIFIED_OWNED_JOB_COMPLETION_REQUIRED"


@pytest.mark.cer_assertion(
    "S77_OWNED_JOB_NORMAL_COMPLETION_VERIFIED",
    "S77_OWNED_JOB_UNVERIFIED_REMAINS_CLOSED",
)
def test_confirms_only_verified_owned_job_completion(tmp_path):
    result_dir = tmp_path / "s77-job-completion-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S77RunnerJobCompletionTests.ConfirmsOnlyVerifiedOwnedJobCompletion",
            "--logger", "trx;LogFileName=completion.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    report = result_dir / "completion.trx"
    if not report.is_file():
        raise RuntimeError(result.stdout[-3600:] + result.stderr[-1400:])
    cases = ET.parse(report).findall(".//{*}UnitTestResult")
    if len(cases) != 1 or cases[0].get("testName") != METHOD:
        raise RuntimeError("No unique Windows Job Object case in test results.")
    outcome = cases[0].get("outcome")
    if outcome == "Failed" and result.returncode == 1:
        message = cases[0].findtext(".//{*}ErrorInfo/{*}Message", default="")
        if FAILURE not in message:
            raise RuntimeError(message or "Owned-job fixture failed without the bound observation.")
        print(f"FAILURE_ID:{FAILURE}")
    elif outcome != "Passed" or result.returncode != 0:
        raise RuntimeError(f"Unexpected Windows Job Object case outcome: {outcome}/{result.returncode}")
    assert outcome == "Passed", "The owned Job Object did not verify normal cleanup."
