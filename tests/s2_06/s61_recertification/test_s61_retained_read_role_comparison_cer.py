"""ADR-0061: reconcile actual owned reads with recorded direct and route decisions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from _s61_current_managed_witness import CANDIDATE, read_observation, read_witness

ROOT = Path.cwd()
NATIVE = ROOT / "logs/s206-unified-recovery-01/remaining-native-chatgptpc/verified-native-evidence"
PRODUCT = "sha256:34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
MANIFEST_SHA = "72dd82e6b3c640ccac27d7566e7045afd00a8e9ad8b53260f88c65b5a70a014b"
EXPECTED = {
    "nq7v": {"project-list","project-runs","run","artifact","package-list","chat-history"},
    "nq7ab": {"workflow-route","asset-inventory"},
    "nq7ad": {"question-form","scene-route","requirements-map","repair-plan"},
}
SAVED = {
    "gdd/question-form/restore-latest":"question-form",
    "gdd/scene-route/latest":"scene-route",
    "gdd/requirements-map/latest":"requirements-map",
    "repair-plan/latest":"repair-plan",
}
CASES = {
    "nq7v": ("S61MatchedReadbackRoleTests.EntryHostAndDirectReadbackDenyTheSameOwnedResources",
             "S206_S61_READBACK_MATCHED_ROLES:"),
    "nq7ab": ("S61MatchedWorkflowRoleTests.EntryHostAndDirectWorkflowReadsUseTheSameRole",
              "S206_S61_WORKFLOW_MATCHED_ROLES:"),
    "nq7ad": ("S61SavedRoleTests.EntryHostAndSavedReadsUseTheSameRole", "S206_S61_SAVED_MATCHED_ROLES:"),
}


def native_readbacks():
    raw = (NATIVE / "verified-inputs.json").read_bytes()
    assert sha256(raw).hexdigest() == MANIFEST_SHA
    index = json.loads(raw)
    assert "sha256:" + index["candidate"] == CANDIDATE == PRODUCT
    for name,digest in index["files"].items():
        if name.startswith("S61/"):
            assert sha256((NATIVE/name).read_bytes()).hexdigest() == digest, name
    result = json.loads((NATIVE/"S61/result.json").read_bytes())
    assert result["candidate"] == index["candidate"]
    assert result["machine"] == "CHATGPT" and result["testExit"] == 0
    assert result["cleanupVerified"] and result["nativeHttpVerified"] and result["processExited"]
    trace = ET.parse(NATIVE/"S61/results/s61-native.trx")
    test, = trace.findall(".//{*}UnitTestResult")
    assert test.get("outcome") == "Passed" and test.get("computerName") == "CHATGPT"
    observed = read_observation(test,"S206_S61_NATIVE_HTTP_ALLOWED:")
    assert observed == result["observations"] and observed["ordinaryOwner"] and observed["fixtureUnchanged"]
    assert observed["startupProcessAdapterCalls"] == observed["readProcessAdapterCalls"] == 0
    by_name = {item["Name"]:item["status"] for item in observed["observations"]}
    assert set(by_name) == set.union(*EXPECTED.values()) and len(by_name) == len(observed["observations"])
    return by_name


@pytest.mark.cer_assertion(
    "S206_DIRECT_CONSUMERS_ENFORCE_THE_SAME_NORMAL_ROLE_DECISION_BOUNDARY",
    "S206_DIRECT_CONSUMERS_ENFORCE_THE_SAME_NORMAL_ROLE_DECISION_DECISION",
)
def test_direct_consumers_enforce_the_same_normal_role_decision():
    native = native_readbacks()
    for tag,(case,marker) in CASES.items():
        receipt,(result,) = read_witness(tag,"PhaseA.Platform.Tests.NodeIdentity."+case)
        data = read_observation(result,marker)
        assert receipt["observations"] == data and data["fixtureUnchanged"] and data["Calls"] == 0
        assert data["ordinaryDirectControls"] == len(data["observations"]) == len(EXPECTED[tag])
        observed = {row["Name"] if "Name" in row else SAVED[row["route"]]:row for row in data["observations"]}
        assert set(observed) == EXPECTED[tag]
        for name,row in observed.items():
            assert native[name] == 200
            assert row["httpStatus"] == 403 and row["routeDecision"] == "role_disabled"
            assert row["directDecision"] == "production_role_disabled"
