import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ENTRY_FAILURE = "S56_LOCAL_ENTRY_ONLY_GATE"
PRODUCTION_FAILURE = "S56_LOCAL_PRODUCTION_READINESS"


@pytest.fixture(scope="module")
def observations(tmp_path_factory):
    result_dir = tmp_path_factory.mktemp("s56-local-trx")
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
            "--no-restore", "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S56LocalReadinessTests.ObservesReadinessBeforeProductionInitialization",
            "--logger", "trx;LogFileName=readiness.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=130,
    )
    if result.returncode:
        raise RuntimeError(result.stdout[-4000:] + result.stderr[-2000:])
    raw = ET.parse(result_dir / "readiness.trx")
    tag = lambda item: item.tag.rsplit("}", 1)[-1]
    method = "PhaseA.Platform.Tests.NodeIdentity.S56LocalReadinessTests.ObservesReadinessBeforeProductionInitialization"
    executed = [item for item in raw.iter() if tag(item) == "UnitTestResult"]
    if len(executed) != 1 or executed[0].get("testName") != method or executed[0].get("outcome") != "Passed":
        raise RuntimeError("No unique exact .NET observation")
    items = [line.partition("S56_LOCAL:")[2] for node in executed[0].iter()
             if tag(node) == "StdOut" for line in (node.text or "").splitlines() if "S56_LOCAL:" in line]
    if len(items) != 1:
        raise RuntimeError("No unique S56 local observation")
    return json.loads(items[0])


@pytest.mark.parametrize(
    "role",
    [
        pytest.param("entry", id="entry", marks=pytest.mark.cer_assertion(
            "S56_LOCAL_ENTRY_ONLY_GATE_OBSERVABLE", "S56_LOCAL_ENTRY_ONLY_GATE_DECISION",
        )),
        pytest.param("production", id="production", marks=pytest.mark.cer_assertion(
            "S56_LOCAL_PRODUCTION_READINESS_OBSERVABLE", "S56_LOCAL_PRODUCTION_READINESS_DECISION",
        )),
    ],
)
def test_s56_local_startup_readiness(role, observations):
    if role == "entry":
        expected = {"calls": 0, "allowed": True, "production": False, "entry": True}
        if observations["entry"] != expected:
            print(f"FAILURE_ID:{ENTRY_FAILURE}")
        assert observations["entry"] == expected
        return

    expected = (
        {"calls": 1, "allowed": True, "production": True, "entry": False},
        {"calls": 1, "allowed": False, "production": True, "entry": False},
        {"calls": 1, "allowed": False, "production": True, "entry": True},
    )
    actual = tuple(observations[key] for key in ("productionReady", "productionUnavailable", "combinedUnavailable"))
    matches = observations["inOrder"] and observations["gateBound"] and actual == expected
    if not matches:
        print(f"FAILURE_ID:{PRODUCTION_FAILURE}")
    assert matches, observations
