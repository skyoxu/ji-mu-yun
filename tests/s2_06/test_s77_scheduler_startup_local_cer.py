import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest


@pytest.mark.cer_assertion(
    "S77_LOCAL_STARTUP_LOCK_ORDER",
    "S77_LOCAL_STARTUP_LOCK_ROLE_AND_FAILURE",
)
def test_production_acquires_scheduler_before_startup_effects(tmp_path):
    result_dir = tmp_path / "s77-local-handle-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S77SchedulerStartupTests.AcquiresProductionOwnershipBeforeStartupEffects",
            "--logger", "trx;LogFileName=ownership.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=160,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stdout[-3600:] + result.stderr[-1400:])

    raw = ET.parse(result_dir / "ownership.trx")
    tag = lambda item: item.tag.rsplit("}", 1)[-1]
    method = "PhaseA.Platform.Tests.NodeIdentity.S77SchedulerStartupTests.AcquiresProductionOwnershipBeforeStartupEffects"
    case = [item for item in raw.iter() if tag(item) == "UnitTestResult"]
    if len(case) != 1 or case[0].get("testName") != method or case[0].get("outcome") != "Passed":
        raise RuntimeError("No unique Windows .NET observation")
    rows = [line.partition("S77_LOCAL_STARTUP:")[2] for node in case[0].iter()
            if tag(node) == "StdOut" for line in (node.text or "").splitlines()
            if "S77_LOCAL_STARTUP:" in line]
    if len(rows) != 1:
        raise RuntimeError("No unique ownership observation")
    facts = json.loads(rows[0])
    expected = {
        "acquiredBeforeEffects": True, "retainedForProcess": True, "productionOwns": True,
        "contenderDenied": True, "failurePropagates": True, "entrySkipped": True,
    }
    if facts != expected:
        marker = "S77_LOCAL_STARTUP_OWNERSHIP_REQUIRED"
        print(f"FAILURE_ID:{marker}")
    assert facts == expected, facts
