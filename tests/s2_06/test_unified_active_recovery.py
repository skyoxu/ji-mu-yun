"""S2-06 native scheduler recovery witness and same-candidate refusal control."""
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "logs/s206-q8-gap-audit-01/s30-current"
ASSEMBLY = ROOT / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
CANDIDATE = "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
DIGESTS = {
    "active-owned-runners.json": "323b8b7cf9f93eafce2035124ba4529b9c1c8d8345b5015c1a0093dbd1649e7f",
    "native-cleanup-verified.json": "db17a7ed24f87a328c1aacc786302709027cbcd9f240c22d48a1c84ed90a518f",
    "native-controller.json": "ae0516059bbdc9dcbedb8c42bf7e97065c1cdd327ae9effdfaa55a60fc30948a",
    "native-recovery.json": "e677ec125173c339679f73ff92f93d4328982c28233675c801d34726118ba36f",
    "package-manifest.json": "ac3e753aaaab0854b80659302d2d1f90dee3f6f493fecb9ae6163802c5dde1ec"
}
NEGATIVE = "PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence"


def _read_native(name):
    contents = (FIXTURE / name).read_bytes()
    assert hashlib.sha256(contents).hexdigest() == DIGESTS[name], name
    return json.loads(contents)


def _verify_native():
    manifest = _read_native("package-manifest.json")
    assert manifest["candidateAssemblySha256"] == CANDIDATE == manifest["files"]["app/PhaseA.Platform.dll"]
    assert manifest["machine"] == "CHATGPT" and manifest["sliceId"] == "S30"
    assert manifest["planSha256"] == "sha256:ca044aa83a89fac1e38a5ac58d9addbfa220b816f35364b4f6e5afaf24c20d90"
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
