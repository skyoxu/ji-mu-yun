"""Check each S60 Windows safeguard against independent originals."""

from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from test_node_role_closure_cer import (
    s60_clean_native_grants,
    s60_current_native_scope,
    s60_scoped_grants,
)
from test_node_scheduling_owner import _verify_native


ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ROOT / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
LIFETIME = ROOT / "logs/s206-r15-rebind-01/s60-lifetime"
RUNNER = ROOT / "logs/s206-s36-native-binding-01/native"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def require(condition, failure_id, detail):
    if not condition:
        print(f"FAILURE_ID:{failure_id}")
        pytest.fail(detail)


def current_scope():
    candidate = digest(PRODUCT)
    result, cleanup, test = s60_current_native_scope()
    assert result["candidateAssemblySha256"] == candidate
    assert result["result"] == "passed" and result["windows"].startswith("Microsoft Windows NT")
    assert s60_scoped_grants(result) and s60_clean_native_grants(cleanup, test)
    return candidate, result["machine"]


def verify_lifetime(candidate):
    result = load(LIFETIME / "lifetime-result.v1.json")
    assert result["scope"] == "disposable fixture with ordinary same-user Windows owner and child processes"
    assert result["windows"].startswith("Microsoft Windows NT") and result["machine"]
    assert result["candidateAssemblySha256"] == candidate == digest(LIFETIME / "bin/PhaseA.Platform.dll")
    assert result["observerSha256"] == digest(LIFETIME / "bin/NativeObservation.dll")
    assert result["sourceSha256"] == digest(LIFETIME / "observer/Program.cs")
    assert result["stdoutSha256"] == digest(LIFETIME / "native.stdout")
    assert result["stderrSha256"] == digest(LIFETIME / "native.stderr")
    assert result["stageExit"] == 0 and result["allCapturedProcessesExited"]
    assert result["productAndObserverUnchanged"] and result["fixtureVerified"]
    raw = load(LIFETIME / "native.stdout")
    assert raw == result["observations"] and set(raw) == {"graceful", "interrupted"}
    assert len({case[key] for case in raw.values() for key in ("OwnerPid", "WorkerPid")}) == 4
    for case in raw.values():
        assert case["OwnerPid"] > 0 and case["WorkerPid"] > 0
        assert case["Member"] and case["WorkerWasLive"] and case["LockHeldWhileWorkerLive"]
        assert not case["TrackerConfirmedWhileChildLive"] and not case["JobLookedEmptyWhileChildLive"]
        assert case["WorkerStopped"] and case["LockReacquired"]
    assert raw["graceful"]["ObservedOwnerExit"] == raw["graceful"]["ObservedWorkerExit"] == 0
    assert raw["graceful"]["Completion"] == {"WorkerExit": 0, "TrackerConfirmed": True, "NativeJobEmpty": True}
    assert raw["interrupted"]["ObservedOwnerExit"] != 0 and raw["interrupted"]["Completion"] is None


def verify_runner(candidate, machine):
    summary = load(RUNNER / "s36-native-summary.v1.json")
    manifest = load(RUNNER / "package-manifest.v1.json")
    report = RUNNER / "results/validation.trx"
    acl_path = RUNNER / "raw-native-acl.json"
    cleanup_path = RUNNER / "verified-cleanup.v1.json"
    assert summary["candidateAssemblySha256"] == manifest["assembly_sha256"] == candidate
    assert summary["machine"] == manifest["target_test_machine"] == machine
    assert summary["testAssemblySha256"] == manifest["test_assembly_sha256"]
    assert summary["planSha256"] == manifest["plan"]["sha256"] == digest(ROOT / manifest["plan"]["path"])
    assert summary["result"] == "passed" and summary["native"] and summary["cleanupVerified"]
    assert summary["testExit"] == 0 and summary["trxSha256"] == digest(report)
    assert summary["aclSha256"] == digest(acl_path) and summary["cleanupSha256"] == digest(cleanup_path)
    [case] = ET.parse(report).getroot().findall(".//{*}UnitTestResult")
    assert case.attrib["outcome"] == "Passed" and case.attrib["computerName"].casefold() == machine.casefold()
    assert "ConfiguredBatchEntryExecutesAndForwardsArgumentsAndInput" in case.attrib["testName"]
    assert '".cmd"' in case.attrib["testName"]
    acl = load(acl_path)
    sid = acl["fixtureSid"]
    assert sid.startswith("S-1-5-21-") and acl["capturedAt"]
    assert acl["rootCanonical"] and acl["markerProtected"] and acl["accountProtected"]
    assert acl["observedRunnerAllowRules"] > 0 and sid in acl["repositorySddl"]
    assert sid not in acl["accountRootSddl"] and sid not in acl["markerSddl"]
    cleanup = load(cleanup_path)
    assert cleanup["testExit"] == 0 and cleanup["exactCredentialWindowsResult"] == 1168
    assert all(cleanup[key] for key in ("capturedAccountAbsent", "capturedProfileAbsent", "fixtureTempAbsent"))


@pytest.mark.cer_assertion(
    "S206_WINDOWS_RUNNER_SAFEGUARDS_NEED_INDEPENDENT_OBSERVATIONS_BOUNDARY",
    "S206_WINDOWS_RUNNER_SAFEGUARDS_NEED_INDEPENDENT_OBSERVATIONS_DECISION",
)
def test_windows_runner_safeguards_need_independent_observations():
    failure_id = "S206_WINDOWS_RUNNER_SAFEGUARDS_NEED_INDEPENDENT_OBSERVATIONS"
    try:
        candidate, machine = current_scope()
        verify_runner(candidate, machine)
        verify_lifetime(candidate)
        _verify_native()
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError, ET.ParseError) as exc:
        require(False, failure_id, f"Current Runner safeguards or independent lifetime/fencing evidence: {exc!r}")


@pytest.mark.cer_assertion(
    "S206_NATIVE_RUNNER_ISOLATION_RETENTION_REQUIRES_CURRENT_MATCHING_EVIDENCE_BOUNDARY",
    "S206_NATIVE_RUNNER_ISOLATION_RETENTION_REQUIRES_CURRENT_MATCHING_EVIDENCE_DECISION",
)
def test_native_runner_isolation_retention_requires_current_matching_evidence():
    failure_id = "S206_NATIVE_RUNNER_ISOLATION_RETENTION_REQUIRES_CURRENT_MATCHING_EVIDENCE"
    try:
        candidate, machine = current_scope()
        verify_runner(candidate, machine)
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError, ET.ParseError) as exc:
        require(False, failure_id, f"Current Runner isolation or authorized Runner command evidence: {exc!r}")
