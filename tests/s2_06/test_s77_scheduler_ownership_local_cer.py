import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest


@pytest.mark.cer_assertion(
    "S77_LOCAL_SCHEDULER_OWNERSHIP_OBSERVATION",
    "S77_LOCAL_SCHEDULER_OWNERSHIP_DECISION",
)
def test_scheduler_handle_is_exclusive_until_disposed(tmp_path):
    result_dir = tmp_path / "s77-local-handle-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S77SchedulerOwnershipTests.HoldsExclusiveHandleUntilDisposed",
            "--logger", "trx;LogFileName=ownership.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=160,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stdout[-3600:] + result.stderr[-1400:])

    raw = ET.parse(result_dir / "ownership.trx")
    tag = lambda item: item.tag.rsplit("}", 1)[-1]
    method = "PhaseA.Platform.Tests.NodeIdentity.S77SchedulerOwnershipTests.HoldsExclusiveHandleUntilDisposed"
    case = [item for item in raw.iter() if tag(item) == "UnitTestResult"]
    if len(case) != 1 or case[0].get("testName") != method or case[0].get("outcome") != "Passed":
        raise RuntimeError("No unique Windows .NET observation")
    rows = [line.partition("S77_LOCAL_HANDLE:")[2] for node in case[0].iter()
            if tag(node) == "StdOut" for line in (node.text or "").splitlines()
            if "S77_LOCAL_HANDLE:" in line]
    if len(rows) != 1:
        raise RuntimeError("No unique ownership observation")
    facts = json.loads(rows[0])
    expected = {"precheckLeftUnowned": True, "firstReadWrite": True,
                "competingDenied": True, "reopened": True}
    if facts != expected:
        marker = "S77_LOCAL_EXCLUSIVE_HANDLE_REQUIRED"
        print(f"FAILURE_ID:{marker}")
    assert facts == expected, facts
