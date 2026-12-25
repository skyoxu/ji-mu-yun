"""Check each S60 Windows safeguard against independent originals."""

from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from zipfile import ZipFile
from test_node_role_closure_cer import s27_grants
from test_unified_active_recovery import _verify_native
ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ROOT / "logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll"
LIFETIME = ROOT / "logs/pr32-7a1810e17/lifetime"
HISTORICAL_RUNNER = ROOT / "logs/s206-unified-recovery-01/remaining-native-chatgptpc/verified-native-evidence/S36"


RUNNER = ROOT / "logs/pr32-7a1810e17/returned36/S36"
S60_S78_NATIVE_INTAKE = LIFETIME

def s60_current_native_scope():
    """ADR-0061: bind the separate, owned native Runner observation and its cleanup."""
    assert digest(S60_S78_NATIVE_INTAKE / "verified-test-inputs.v1.json") == "2ffb0f6a2233bf5aac0536c2415bda9092e797efa211d62b3356ba54e176734d"
    reference = json.loads((S60_S78_NATIVE_INTAKE / "verified-test-inputs.v1.json").read_bytes())

    def original(ref):
        path = (ROOT / ref["path"]).resolve()
        if not path.is_relative_to(ROOT):
            raise RuntimeError("The native original is outside the verification workspace")
        data = path.read_bytes()
        if sha256(data).hexdigest() != ref["sha256"]:
            raise RuntimeError(f"Native original bytes differ: {ref['path']}")
        return data

    raw = {key: original(item) for key, item in reference["files"].items()}
    archive = original(reference["archive"])
    from io import BytesIO

    with ZipFile(BytesIO(archive)) as package:
        manifest = json.loads(raw["package-manifest.json"])
        if any(package.read(name) != raw[name] for name in (
            "package-manifest.json", "Run-Approved-Native.ps1", "Verify-OwnedCleanup.ps1",
        )):
            raise RuntimeError("The dispatch scripts do not match the bound native test package")
        app = sha256(package.read("app/PhaseA.Platform.dll")).hexdigest()
        probe = sha256(package.read("app/PhaseA.Platform.Tests.dll")).hexdigest()
    native = json.loads(raw["result.json"])
    dispatch = json.loads(raw["dispatch.json"])
    cleanup = json.loads(raw["verified-cleanup.v1.json"])
    test = json.loads(raw["cleanup.json"])
    if (native["candidateAssemblySha256"] != reference["candidate"] or app != reference["candidate"]
        or manifest["candidateAssemblySha256"] != app or dispatch["candidate"] != app
        or probe != reference["witness"] or dispatch["machine"] != native["machine"]
        or native["machine"] != reference["machine"] or native["windows"] != reference["windows"]
        or dispatch["action"] != "single-owned-runner-grant-observation"):
        raise RuntimeError("Native Runner original has a different target, candidate or custody")
    return native, cleanup, test


def s60_scoped_grants(native):
    child = native["observation"]
    access = child["Access"]
    central = {"centralDirectory", "centralConfiguration", "metadataDatabase"}
    rights = {"Read", "Write", "Append", "Delete", "ChangePermissions"}
    return (
        native["launchedRunners"] == 1 and native["runnerExit"] == 0 and native["matchingIdentity"]
        and child["Sid"].startswith("S-1-5-21-") and not child["Administrator"]
        and native["withinJob"] and child["InJob"]
        and native["inheritedNamesExcluded"] and child["PublicControl"]
        and not child["PrivateConfigVariable"] and not child["MetadataVariable"]
        and set(access) == central | {"projectRepository"}
        and all(set(row) == rights for row in access.values())
        and native["centralDenied"] and all(not any(access[name].values()) for name in central)
        and native["normalProjectControl"] and access["projectRepository"]["Read"]
        and access["projectRepository"]["Write"] and not access["projectRepository"]["ChangePermissions"]
    )


def s60_clean_native_grants(cleanup, test):
    return (
        test["testProcessExited"] and test["testExit"] == cleanup["testExit"] == 0
        and cleanup["capturedAccountAbsent"] and cleanup["exactCredentialWindowsResult"] == 1168
        and cleanup["capturedProfileAbsent"] and cleanup["capturedProfileFolderAbsent"]
        and cleanup["fixtureTempAbsent"]
    )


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
    assert candidate == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    assert digest(LIFETIME / "verified-test-inputs.v1.json") == "2ffb0f6a2233bf5aac0536c2415bda9092e797efa211d62b3356ba54e176734d"
    archive = ROOT / "logs/s206-unified-recovery-01/remaining-native-chatgptpc/s206-q7-chatgptpc-34c00d3e0f6e-evidence.zip"
    assert digest(archive) == "d63ba4389e939b54569cd430bee5515e01f4ccbda56a80a7f75d63e1d5ca8a66"
    with ZipFile(archive) as evidence:
        for name in evidence.namelist():
            if name.startswith(("evidence/S36/", "evidence/S68/")) and not name.endswith("/"):
                path = (HISTORICAL_RUNNER.parent / name.removeprefix("evidence/")).resolve()
                assert path.is_relative_to(HISTORICAL_RUNNER.parent) and evidence.read(name) == path.read_bytes()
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
    assert digest(RUNNER / "s36-native-summary.v1.json") == "de95515cd5805a4274a51cfd9461fc6a0c0d39f50f0e73e0e1f5c20553297f3b"
    summary = load(RUNNER / "s36-native-summary.v1.json")
    manifest = load(RUNNER / "package-manifest.v1.json")
    package = ROOT / "logs/pr32-7a1810e17/runner-pair-staged/s36-windows-runner-81e732cd1b8b.zip"
    assert digest(package) == "7d001ec08dd0f9f6d0885ed16b1712700ba4883c617d02af612be5fc8e3e30b3"
    with ZipFile(package) as original:
        assert original.read("package-manifest.v1.json") == (RUNNER / "package-manifest.v1.json").read_bytes()
        assert sha256(original.read("bin/PhaseA.Platform.dll")).hexdigest() == candidate
        assert sha256(original.read("bin/PhaseA.Platform.Tests.dll")).hexdigest() == summary["testAssemblySha256"]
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


@pytest.mark.cer_assertion(
    "S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES_BOUNDARY",
    "S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES_DECISION",
)
def test_runner_and_project_scope_excludes_central_resource_capabilities(s27_grants):
    """ADR-0061 AD14: compare project grant declarations with the actual isolated Windows token."""
    current_scope()
    _, declared = s27_grants
    native, cleanup, test = s60_current_native_scope()
    expected_env = {
        "run-local-hard-checks": {"GODOT_BIN"},
        "project-health-scan": {"GODOT_BIN"},
        "run-prototype-workflow": {
            "GODOT_BIN", "PHASEA_CODEX_DEFAULT_MODEL", "PHASEA_CODEX_REASONING_EFFORT",
        },
    }
    scopes = {row["operation"]: row for row in declared["commandScopes"]}
    properties = set(declared["executionProperties"])
    allowed_project = (
        len(scopes) == len(declared["commandScopes"]) == len(expected_env)
        and scopes.keys() == expected_env.keys()
        and all(row["WorkingDirectory"] == declared["project"] and not row["protectedMetadataPassed"]
                and set(row["environmentNames"]) <= expected_env[name] for name, row in scopes.items())
        and not properties & {
            "MetadataDatabasePath", "AdminTokenHash", "TicketSigningSecret",
            "WebPreviewSigningSecret", "HostedContextSigningKeyRing",
        }
        and declared["scope"]["WorkspaceRoot"] == declared["project"]
        and declared["scope"]["LowPrivilegeRequired"] and declared["scope"]["JobObjectRequired"]
        and declared["scope"]["NtfsAclRequired"]
    )
    candidate = sha256((ROOT / "logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll").read_bytes()).hexdigest()
    valid = (
        allowed_project and native["candidateAssemblySha256"] == candidate
        and native["result"] == "passed" and s60_scoped_grants(native)
        and s60_clean_native_grants(cleanup, test)
    )
    if not valid:
        print("FAILURE_ID:S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES")
    assert valid
