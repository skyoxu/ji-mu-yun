"""Retained S22 assertions for the fresh managed and owned Windows Runner witnesses."""
from hashlib import sha256
import json
import xml.etree.ElementTree as ET

import pytest

from _s22_s68_current_evidence import managed_fact, native_checked, read_checked


def verify_native_runner(product_sha256):
    manifest = json.loads(native_checked("S36/package-manifest.v1.json"))
    summary = json.loads(native_checked("S36/s36-native-summary.v1.json"))
    assert manifest["slice"] == summary["slice"] == "S36"
    assert summary["native"] is True and summary["testExit"] == 0
    assert summary["result"] == "passed" and summary["cleanupVerified"] is True
    assert summary["candidateAssemblySha256"] == manifest["assembly_sha256"] == product_sha256
    assert summary["testAssemblySha256"] == manifest["test_assembly_sha256"]
    assert summary["machine"] == manifest["target_test_machine"] == "CHATGPT"
    plan = manifest["plan"]
    assert summary["planSha256"] == plan["sha256"]
    read_checked({"path": plan["path"], "sha256": plan["sha256"]})
    for name, digest in manifest["source_owners"].items():
        read_checked({"path": name, "sha256": digest})

    assert sha256(native_checked("S36/results/validation.trx")).hexdigest() == summary["trxSha256"]
    assert sha256(native_checked("S36/raw-native-acl.json")).hexdigest() == summary["aclSha256"]
    assert sha256(native_checked("S36/verified-cleanup.v1.json")).hexdigest() == summary["cleanupSha256"]
    trx = native_checked("S36/results/validation.trx")
    entries = ET.fromstring(trx).findall(".//{*}UnitTestResult")
    assert len(entries) == 1
    case = entries[0].attrib
    assert case["testName"] == summary["approvedCase"]
    assert case["testName"].startswith(
        "PhaseA.Platform.Tests.Projects.ProjectRunnerProvisioningTests."
        "ConfiguredBatchEntryExecutesAndForwardsArgumentsAndInput("
    )
    assert case["testName"].endswith('(extension: ".cmd")')
    assert case["outcome"] == "Passed" and case["computerName"].casefold() == summary["machine"].casefold()
    acl = json.loads(native_checked("S36/raw-native-acl.json"))
    assert acl["rootCanonical"] and acl["markerProtected"] and acl["accountProtected"]
    assert acl["observedRunnerAllowRules"] > 0
    cleanup = json.loads(native_checked("S36/verified-cleanup.v1.json"))
    assert cleanup["testExit"] == 0 and cleanup["capturedAccountAbsent"]
    assert cleanup["exactCredentialWindowsResult"] == 1168
    assert cleanup["capturedProfileAbsent"] and cleanup["capturedProfileFolderAbsent"]
    assert cleanup["fixtureTempAbsent"]


def _verified_runner(s36_entry, s36_policy):
    verify_native_runner(s36_policy["productAssemblySha256"])
    assert len(s36_entry["observations"]) == 2
    assert all(
        item["session"] == 200
        and item["sessionAccount"] == s36_entry["owner"]
        and item["deniedWithoutContext"] == 401
        for item in s36_entry["observations"]
    )
    assert s36_policy["backgroundAllowed"] == 1
    assert s36_policy["backgroundDenied"] and s36_policy["drained"]
    assert s36_policy["runnerStatus"] == 403
    assert s36_policy["runnerOutputEmpty"] and s36_policy["runnerRejectedAtAuthority"]


def _ownership(s36_policy):
    rows = {case["name"]: case for case in s36_policy["rows"]}
    allowed = rows["verified"]
    ok = (
        allowed["executionDenial"] is None and allowed["callbacks"] == 1
        and all(rows[case]["executionDenial"] and rows[case]["callbacks"] == 0
                for case in ("entry", "node", "home", "prior-dispatch-check"))
        and all(case["retainedLock"] == s36_policy["secondRun"] for case in rows.values())
    )
    if not ok:
        print("FAILURE_ID:S206_CONTROLLED_EXECUTION_RETAINS_OWNER_AND_CHECKS_CURRENT_ROLE_NODE_HOME")
    assert ok, rows


@pytest.mark.cer_assertion(
    "S206_NORMAL_RUNNER_LAUNCH_NEEDS_SERVER_VERIFIED_LOCAL_PROJECT_BOUNDARY",
    "S206_NORMAL_RUNNER_LAUNCH_NEEDS_SERVER_VERIFIED_LOCAL_PROJECT_DECISION",
)
def test_normal_runner_launch_needs_server_verified_local_project():
    s36_entry = managed_fact("S206_S36_ENTRY_RESTART:")
    s36_policy = managed_fact("S206_S36_LOCAL_POLICY:")
    try:
        _verified_runner(s36_entry, s36_policy)
        _ownership(s36_policy)
    except AssertionError:
        print("FAILURE_ID:S206_NORMAL_RUNNER_LAUNCH_NEEDS_SERVER_VERIFIED_LOCAL_PROJECT")
        raise
