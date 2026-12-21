import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest


@pytest.mark.cer_assertion(
    "S77_RECOVERY_READINESS_PRESERVES_UNVERIFIED",
    "S77_RECOVERY_READINESS_ALLOWS_SAFE_BASELINE",
)
def test_startup_preserves_unverified_scheduler_commitments(tmp_path):
    result_dir = tmp_path / "s77-local-recovery-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S77SchedulerRecoveryReadinessTests.PreservesUnverifiedPreviousSchedulerCommitments",
            "--logger", "trx;LogFileName=recovery.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=160,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stdout[-3600:] + result.stderr[-1400:])

    raw = ET.parse(result_dir / "recovery.trx")
    tag = lambda item: item.tag.rsplit("}", 1)[-1]
    method = "PhaseA.Platform.Tests.NodeIdentity.S77SchedulerRecoveryReadinessTests.PreservesUnverifiedPreviousSchedulerCommitments"
    case = [item for item in raw.iter() if tag(item) == "UnitTestResult"]
    if len(case) != 1 or case[0].get("testName") != method or case[0].get("outcome") != "Passed":
        raise RuntimeError("No unique Windows .NET observation")
    rows = [line.partition("S77_RECOVERY_READINESS:")[2] for node in case[0].iter()
            if tag(node) == "StdOut" for line in (node.text or "").splitlines()
            if "S77_RECOVERY_READINESS:" in line]
    if len(rows) != 1:
        raise RuntimeError("No unique recovery readiness observation")
    facts = json.loads(rows[0])
    expected = {
        "ordered": True, "freshAdmitted": True, "dirtyIdleAdmitted": True,
        "dirtyLockRejected": True, "dirtyRunRejected": True, "metadataUnchanged": True,
    }
    if facts != expected:
        marker = "S77_RECOVERY_READINESS_REQUIRED"
        print(f"FAILURE_ID:{marker}")
    assert facts == expected, facts
