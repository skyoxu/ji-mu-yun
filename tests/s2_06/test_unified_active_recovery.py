"""S2-06 native scheduler recovery witness and same-candidate refusal control."""
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "logs/pr32-7a1810e17/s30-r2-raw"
ASSEMBLY = ROOT / "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.dll"
CANDIDATE = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
DIGESTS = {
    "active-owned-runners.json": "9c729333cb91f9136ede67b56840833420055d8fb2a667a64fbd58bf415697a3",
    "native-cleanup-verified.json": "7319d8545bba1cf72c7974f6cfa1af17b6b0bf253dfc47e05e45e159f6d7e5cd",
    "native-controller.json": "7725fdbeb31122db70f18af2b9ee20ad06783a36035f0746684df085e9ecfa49",
    "native-recovery.json": "20de4a9d88137ac7e5839469d4793698dbec35f216625cabc6765ffc10e9f222",
    "package-manifest.json": "25e24a4e5890c33824d00cef5c0b6664ad6603ccfca8a33ce5a51d1d86fcc776"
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
    assert manifest["planSha256"] == "sha256:9292adab7a808306cd22072a63bc26bf5b03dd61eb4eadebc258912779d82d93"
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
