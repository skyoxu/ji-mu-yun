"""Independent contract checks over immutable temporary-fixture observations."""
from pathlib import Path
from hashlib import sha256
import json
import xml.etree.ElementTree as ET
import pytest
from test_node_authority_cer import projection_contract_audit
from test_node_persistence_cer import s45_current

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "logs/s206-q8-125-b15/controls-40b2dc99"
PINS = {
    "logs/s206-q8-125-b15/controls-40b2dc99/writers.json": "8cd2f9e864a45d8426a462eba8f5c595908d0172a1d173cc6bc655f285d6e4b4",
    "logs/s206-q8-125-b15/controls-40b2dc99/upgrade.json": "7ec38d59709f5a749eb57d8fa3ce164d0d0b603f845b7a25e68d49e72273bddd",
    "logs/s206-q8-125-b15/controls-40b2dc99/conflict.json": "d65ff96afb126c88f690bf547ba62251d475c70c5391d1b34506ba6ff7bcc586",
    "tests/s2_06/boundary_controls/Observe.csproj": "d018f439717605217f6cba8c276914fdb3d05223bc6a1a46f1891640931da127",
    "tests/s2_06/boundary_controls/Program.cs": "f27d51fd30ca90b5013f8c39611a4927a4cc980a5d289a21ebe027dbd154487d",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/e_sqlite3.dll": "709f59cf73c06b03ebe6dd52645632522ec4c684558d6267f017aa46e1e3d313",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/Microsoft.Data.Sqlite.dll": "a144bc47efacb89483747fea39bbaf7ab18db12abdf9db48d3a4a4c6f142878b",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/PhaseA.Platform.dll": "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "5a5100be0e8128832ee4fe32465042fde58a1633c4aa3229954f25fd6cf2162b",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/SQLitePCLRaw.batteries_v2.dll": "f3010c16f4084897717995afd708564ec55e6614a5663ab4a204ec0cfd048907",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/SQLitePCLRaw.core.dll": "5d0107b1a835eb0470223f7256dfb5326ef5b81e322b5be8ea8041da25e0ab3d",
    "logs/s206-q8-125-b15/controls-40b2dc99/bin/Debug/net8.0/SQLitePCLRaw.provider.e_sqlite3.dll": "46ee772c3bd2458eb51db54354652a0e770d15b9b588dc19638a680806378626",
    "logs/s44-account-policy-wikzg6ak/results/Administrator_IZ3H5BJSZD44YHZ_2026-12-20_00_23_00.trx": "3fd1d3096230144b402bebb682891a63ca24f53589c16f252bc1b1f9ccc018e5"
}


def verify(case):
    for rel, digest in PINS.items():
        if rel.endswith(("/upgrade.json", "/writers.json", "/conflict.json")) and not rel.endswith("/"+case+".json"):
            continue
        assert sha256((ROOT / rel).read_bytes()).hexdigest() == digest, rel
    return json.loads((BASE / (case + ".json")).read_bytes())


@pytest.mark.cer_assertion("S206_BOTH_LOCAL_ROLES_LACK_CENTRAL_WRITER_CAPABILITY_BOUNDARY",
                          "S206_BOTH_LOCAL_ROLES_LACK_CENTRAL_WRITER_CAPABILITY_DECISION")
def test_both_local_roles_lack_central_writer_capability(projection_contract_audit):
    from test_node_authority_cer import _s44_current_writer_graph
    project, node = _s44_current_writer_graph(projection_contract_audit)
    evidence = verify("writers")
    [owner] = evidence["initial"]
    assert owner == evidence["rotated"] and owner
    assert {node["name"], project["name"]} == {"NodeAccountProjectionReader", "NodeProjectMetadata"}
    for assertion in ("BOUNDARY", "DECISION"):
        for service in (node, project):
            for duty in ("account", "home", "credential"):
                key = assertion, service["name"], duty
                matches = [r for r in evidence["matrix"] if (r["origin"],r["duty"]) == key[1:]]
                assert len(matches) == 1, key
                row = matches[0]
                assert row["unavailable"] is True and row["narrow"] is True, key
                assert not service["publicBroadTypes"] and not service["publicProtectedOperationNames"], key
                assert len(row["before"]) == 2 and row["before"] == row["after"], key
                assert any(f.startswith(owner+"|owned-node|") and f.endswith("|0|1") for f in row["before"]), key
        assert len(evidence["matrix"]) == 6
    trx = ET.parse(ROOT / next(p for p in PINS if p.endswith(".trx")))
    [record] = trx.findall(".//{*}UnitTestResult")
    assert record.get("outcome") == "Passed" and record.get("testName").endswith(".OrdinaryCentralAccountStatusBoundary")
    [payload] = [line.split("S206_S44_CENTRAL_STATUS:",1)[1] for line in record.find(".//{*}StdOut").text.splitlines() if "S206_S44_CENTRAL_STATUS:" in line]
    status = json.loads(payload)
    assert status["before"]["role"] == "user" and status["denied"] == 403
    for fact in ("accounts","projections","projects"):
        assert status["before"][fact] == status["after"][fact]
    assert status["deniedProjections"] == status["deniedWrites"] == []
    assert status["allowed"] == 200 and status["admittedWrites"] == [[status["target"],1]]


@pytest.mark.cer_assertion("S206_NO_TEST_DATA_TRANSFER","S206_NO_TEST_IDENTITY_TRANSFER","S206_NO_TEST_MARKER_TRANSFER")
def test_test_upgrade_never_exports_to_production(s45_current):
    from test_node_persistence_cer import test_test_upgrade_never_exports_to_production as check_retained
    check_retained(s45_current)
    identities = set()
    for case, outcome in (("upgrade","upgraded"),("conflict","node_binding_conflict")):
        evidence = verify(case)
        owner = evidence["ownerId"]
        assert owner and owner not in identities
        identities.add(owner)
        assert evidence["outcome"] == outcome, case
        assert evidence["finish"] == evidence["reopen"]
        source = evidence["start"]["original"]
        assert source["additive"] == (["0"] if case=="upgrade" else ["1"])
        for phase in ("start","finish","reopen"):
            left, right = (evidence[phase][k] for k in ("original","separate"))
            assert left["accounts"] == [owner+"|owned-node"] and right["accounts"] == [], (case,phase)
            assert left["projects"] == ["owned-project|"+owner+"|owned-node"] and right["projects"] == [], (case,phase)
            assert left["data"] == source["data"] and len(left["data"]) == 1 and left["data"][0].endswith("|owned-project")
            assert right["data"] == [] and right == evidence["start"]["separate"]
            assert left["copies"] == ["1"] and left["accepted"] is True and left["independentAccepted"] is False
            assert right["copies"] == ["0"] and right["accepted"] is False and right["independentAccepted"] is True
            if phase != "start":
                assert left["additive"] == ["1"]
