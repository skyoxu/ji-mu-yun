"""ADR-0061 AD-2: bind the S36 Windows Runner witness to current product behavior."""

from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from test_node_role_closure_cer import s36_entry, s36_policy  # noqa: F401


ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "logs/s206-s36-native-binding-01/native"
MANIFEST_SHA256 = "cde333f337208e0621d86ae14bc7b25b1771d87346bc5cf65645f56dc203136c"
SUMMARY_SHA256 = "5cc1414370e7c17871323fcc5a643249afc00f5818f04d6f8772de5b5ba83f76"


def read_bound_file(path, digest):
    content = path.read_bytes()
    assert sha256(content).hexdigest() == digest, path.name
    return content


def verify_native_runner(product_sha256):
    manifest = json.loads(read_bound_file(NATIVE / "package-manifest.v1.json", MANIFEST_SHA256))
    summary = json.loads(read_bound_file(NATIVE / "s36-native-summary.v1.json", SUMMARY_SHA256))
    assert manifest["slice"] == summary["slice"] == "S36"
    assert summary["native"] is True and summary["testExit"] == 0
    assert summary["result"] == "passed" and summary["cleanupVerified"] is True
    assert summary["candidateAssemblySha256"] == manifest["assembly_sha256"] == product_sha256
    assert summary["testAssemblySha256"] == manifest["test_assembly_sha256"]
    assert summary["machine"] == manifest["target_test_machine"] == "CHATGPT"
    plan = manifest["plan"]
    assert summary["planSha256"] == plan["sha256"]
    read_bound_file(ROOT / plan["path"], plan["sha256"])
    for name, digest in manifest["source_owners"].items():
        read_bound_file(ROOT / name, digest)

    trx = read_bound_file(NATIVE / "results/validation.trx", summary["trxSha256"])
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
    acl = json.loads(read_bound_file(NATIVE / "raw-native-acl.json", summary["aclSha256"]))
    assert acl["rootCanonical"] and acl["markerProtected"] and acl["accountProtected"]
    assert acl["observedRunnerAllowRules"] > 0
    cleanup = json.loads(read_bound_file(NATIVE / "verified-cleanup.v1.json", summary["cleanupSha256"]))
    assert cleanup["testExit"] == 0 and cleanup["capturedAccountAbsent"]
    assert cleanup["exactCredentialWindowsResult"] == 1168
    assert cleanup["capturedProfileAbsent"] and cleanup["capturedProfileFolderAbsent"]
    assert cleanup["fixtureTempAbsent"]


@pytest.mark.cer_assertion(
    "S206_HTTP_BACKGROUND_AND_RUNNER_USE_VERIFIED_CONTEXT_BOUNDARY",
    "S206_HTTP_BACKGROUND_AND_RUNNER_USE_VERIFIED_CONTEXT_DECISION",
)
def test_http_background_and_runner_use_verified_context(s36_entry, s36_policy):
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
