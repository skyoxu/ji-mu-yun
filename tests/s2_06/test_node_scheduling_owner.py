"""S2-06 native scheduler recovery witness and same-candidate refusal control."""
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "logs/s206-common-baseline-integration-01/native-11dc62f25d10/s30"
ASSEMBLY = ROOT / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
CANDIDATE = "11dc62f25d1067bd192adbe51217188085ee22ae31ea86046c50d073c1430642"
DIGESTS = {
    "native-controller.json": "0c252b8dd2ed4e092d2a3adb238cc894e5160adc85bb523e7f5fee118b6b8cdb",
    "native-recovery.json": "180ec4ca8fece3651f9c04f6582eaad12d160918057140c74feaf13b5fd9211b",
    "native-cleanup-verified.json": "da50ba0835521a702c99723e7cdbbe4908e123dc01eb4e1ddeea664c28fb9e28",
    "active-owned-runners.json": "599345f9f179e28bbf27ccaacdcf45614339dc8ef24da505badaabf0e6198c58"
}
NEGATIVE = "PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence"


def _read_native(name):
    contents = (FIXTURE / name).read_bytes()
    assert hashlib.sha256(contents).hexdigest() == DIGESTS[name], name
    return json.loads(contents)


def _verify_native():
    active = _read_native("active-owned-runners.json")
    controller = _read_native("native-controller.json")
    recovery = _read_native("native-recovery.json")
    cleanup = _read_native("native-cleanup-verified.json")

    assert active["machine"] == cleanup["machine"] == "CHATGPT"
    assert active["assemblySha256"] == cleanup["candidateAssemblySha256"] == CANDIDATE
    assert cleanup["controllerSha256"] == DIGESTS["native-controller.json"]
    assert cleanup["recoverySha256"] == DIGESTS["native-recovery.json"]
    assert active["servicePid"] == controller["controlledServicePid"]
    assert active["serviceStartedUtcTicks"] == controller["originalStartTimeUtcTicks"]
    assert controller["serviceExit"] != 0
    assert recovery["ServicePid"] == controller["successorPid"] != active["servicePid"]
    assert controller["successorExit"] == 0 and controller["cleanShutdown"]
    assert len(active["children"]) == 2
    assert {child["Pid"] for child in active["children"]} == set(controller["ownedChildPids"])
    runner_sids = {child["Sid"] for child in active["children"]}
    assert len(runner_sids) == 2

    capacity = active["capacity"]
    assert capacity["NodeId"] == recovery["NodeId"]
    assert capacity["MeasurementValid"] is False
    assert capacity["CapacityRef"] is None and capacity["ReadinessRef"] is None
    before = {row["RunId"]: row for row in active["before"]}
    after = {row["RunId"]: row for row in recovery["After"]}
    assert len(before) == 2 and before.keys() == after.keys() == {row["RunId"] for row in active["runs"]}
    for run, original in before.items():
        recovered = after[run]
        assert original["Status"] == "running" and original["LockOwner"] == run
        assert recovered["Status"] == "failed" and recovered["LockOwner"] is None
        assert recovered["FailureCode"] == "interrupted_by_service_restart"
        assert recovered["NodeId"] == recovered["AccountHome"] == capacity["NodeId"]
        for field in ("AccountId", "ProjectId", "WorkspaceId", "NodeId", "AccountHome", "Fence"):
            assert recovered[field] == original[field], field

    followup = recovery["followup"]
    assert followup["RunId"] not in before and followup["Sid"] in runner_sids
    assert followup["ExitCode"] == 0
    original = next(row for row in before.values() if row["ProjectId"] == followup["ProjectId"])
    assert followup["Fence"] > original["Fence"]

    assert cleanup["result"] == "passed" and cleanup["sharedAnchorAbsent"]
    assert {profile["Sid"] for profile in cleanup["profiles"]} == runner_sids
    for profile in cleanup["profiles"]:
        assert all(profile[field] for field in ("accountAbsent", "credentialAbsent", "registrationAbsent", "profileAbsent"))
    assert {stage["label"] for stage in cleanup["stages"]} == {"seed", "register", "controller", "registration-cleanup"}
    assert all(stage["exit"] == 0 for stage in cleanup["stages"])


@pytest.mark.cer_assertion(
    "S206_ACTIVE_WINDOWS_RECOVERY_RECONCILES_ONLY_VERIFIED_OWNED_RUNNERS_BOUNDARY",
    "S206_ACTIVE_WINDOWS_RECOVERY_RECONCILES_ONLY_VERIFIED_OWNED_RUNNERS_DECISION",
)
def test_active_windows_recovery_reconciles_only_verified_owned_runners(tmp_path):
    _verify_native()
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence",
         "--logger", "trx", "--results-directory", str(tmp_path)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-4000:]
    assert hashlib.sha256(ASSEMBLY.read_bytes()).hexdigest() == CANDIDATE
    [report] = tmp_path.glob("*.trx")
    [test] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    assert test.attrib["testName"] == NEGATIVE and test.attrib["outcome"] == "Passed"
    prefix = "S206_S30_STARTUP_HANDOFF:"
    [entry] = [line.strip()[len(prefix):] for line in test.findtext(".//{*}StdOut", "").splitlines()
               if line.strip().startswith(prefix)]
    assert json.loads(entry)["satisfied"] is True
