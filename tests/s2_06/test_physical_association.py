"""Same service and physical ownership through two actual Runner registrations."""
from pathlib import Path
import json
import pytest
from hashlib import sha256

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "logs/s206-q8-125-b15/s54-association"


@pytest.mark.cer_assertion("ONE_PHYSICAL_CAPACITY_BOUNDARY","ONE_PHYSICAL_CAPACITY_RESULT")
def test_runner_labels_do_not_multiply_physical_capacity():
    package = RUN / "s54-association-34c00d3e0f6e.zip"
    assert sha256(package.read_bytes()).hexdigest() == "c3de4deef64937fd76255aa299b7c4adb9e767884507800a0f5afbca1ec3ea90"
    result = RUN / "native/result.json"
    assert result.is_file(), "FAILURE_ID:ONE_PHYSICAL_CAPACITY missing actual Runner association sequence"
    record = json.loads(result.read_bytes())
    assert record["candidate"] == "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
    assert record["machine"] == "CHATGPT"
    baseline, added, diagnostic = record["rows"]
    assert [r["variant"] for r in record["rows"]] == ["baseline","associated","diagnostic"]
    assert baseline["instance"] == added["instance"] == "instance-a" and diagnostic["instance"] == "instance-b"
    assert set(baseline["runners"]) == {"owned-a"}
    assert added["runners"] == diagnostic["runners"] and set(added["runners"]) == {"owned-a","owned-b"}
    assert baseline["runners"]["owned-a"] == added["runners"]["owned-a"]
    assert len(set(added["runners"].values())) == 2
    assert all(sid.startswith("S-1-5-21-") and sid != baseline["serviceOwner"] for sid in added["runners"].values())
    assert baseline["servicePid"] > 0 and baseline["started"] > 0 and baseline["serviceOwner"]
    for row in record["rows"]:
        for field in ("servicePid","started","serviceOwner","homes","projects","physical","candidates","capacity"):
            assert row[field] == baseline[field], (row["variant"],field)
        assert row["associationOwner"] == "WindowsProjectRunnerProvisioner"
        node = "s54-physical-node"
        assert row["physical"] == row["candidates"] == [node]
        assert len(set(row["homes"])) == len(row["homes"]) == 2 and all(x.endswith("|"+node) for x in row["homes"])
        owner = row["projects"][0].split("|",1)[1]
        assert owner in row["homes"] and row["projects"] == ["owned-a|"+owner,"owned-b|"+owner]
        cap = row["capacity"]
        assert cap["NodeId"] == node and cap["AcceptNewAccounts"] is True
        assert cap["MeasurementValid"] is False and cap["CapacityRef"] is None and cap["ReadinessRef"] is None
    assert record["cleaned"] == json.loads((RUN / "native/cleanup.json").read_bytes())
    assert sorted(c["ProjectId"] for c in record["cleaned"]) == ["owned-a","owned-b"]
    for item in record["cleaned"]:
        assert all(item[k] is True for k in ("accountAbsent","credentialAbsent","registrationAbsent"))
