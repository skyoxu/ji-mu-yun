import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest


@pytest.mark.cer_assertion(
    "S77_OWNED_WORK_CLOSURE_AND_CONFIRMATION",
    "S77_DIRTY_MARKER_REQUIRES_VERIFIED_STOP",
)
def test_commits_clean_only_after_verified_owned_work(tmp_path):
    result_dir = tmp_path / "s77-local-shutdown-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S77SchedulerShutdownTests.CommitsCleanOnlyAfterKnownOwnedWorkStops",
            "--logger", "trx;LogFileName=shutdown.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=160,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stdout[-3600:] + result.stderr[-1400:])

    raw = ET.parse(result_dir / "shutdown.trx")
    tag = lambda item: item.tag.rsplit("}", 1)[-1]
    method = "PhaseA.Platform.Tests.NodeIdentity.S77SchedulerShutdownTests.CommitsCleanOnlyAfterKnownOwnedWorkStops"
    case = [item for item in raw.iter() if tag(item) == "UnitTestResult"]
    if len(case) != 1 or case[0].get("testName") != method or case[0].get("outcome") != "Passed":
        raise RuntimeError("No unique Windows .NET observation")
    rows = [line.partition("S77_SHUTDOWN:")[2] for node in case[0].iter()
            if tag(node) == "StdOut" for line in (node.text or "").splitlines()
            if "S77_SHUTDOWN:" in line]
    if len(rows) != 1:
        raise RuntimeError("No unique owned shutdown observation")
    facts = json.loads(rows[0])
    expected = {
        "ordered": True, "activeDirty": True, "lateRejected": True, "knownClean": True,
        "unknownDirty": True, "durableDirty": True, "entryDirty": True, "wrongNodeDirty": True,
    }
    if facts != expected:
        marker = "S77_VERIFIED_SCHEDULER_SHUTDOWN_REQUIRED"
        print(f"FAILURE_ID:{marker}")
    assert facts == expected, facts
