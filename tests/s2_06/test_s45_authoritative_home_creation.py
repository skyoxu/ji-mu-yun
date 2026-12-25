from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from test_node_authority_cer import test_one_home_serves_all_owned_object_kinds as verify_retained_objects
from test_node_persistence_cer import s45_current

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "logs/pr32-7a1810e17/s45-create/verified-creation-evidence.v1.json"
CANDIDATE = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"


@pytest.mark.cer_assertion(
    "S206_ONE_HOME_SERVES_ALL_OWNED_OBJECT_KINDS_CONTROL",
    "S206_ONE_HOME_SERVES_ALL_OWNED_OBJECT_KINDS_RESULT",
)
def test_created_and_retained_objects_share_one_authoritative_home(s45_current):
    """ADR-0061 FR-2: retain the old readback control and verify ordinary creation."""
    verify_retained_objects(s45_current)
    witness = json.loads(EVIDENCE.read_bytes())
    assert witness["candidate"] == CANDIDATE
    sources = {}
    for item in witness["inputs"]:
        path = (ROOT / item["path"]).resolve(strict=True)
        assert path.is_relative_to(ROOT)
        data = path.read_bytes()
        if item["path"] == "PhaseA.Platform.Tests/NodeIdentity/S206TestSupport.cs":
            # The creation TRX predates the merge of the role-observation transport.
            # Verify the exact source used to build it and the current helper independently.
            assert sha256(data).hexdigest() == "1675ec14c0beacc63038df22fb886892f917beb70641e175eebc89823e45f252"
            transport = ROOT / "PhaseA.Platform.Tests/NodeIdentity/RoleObservationHttpTransportTests.cs"
            assert sha256(transport.read_bytes()).hexdigest() == "7c6b072fa7d469075249d6372386704ae8c375892c491bedda6cd9f86975ad03"
            original = (ROOT / "logs/pr32-closure16/sync2/original" / item["path"]).resolve(strict=True)
            assert original.is_relative_to(ROOT)
            current, data = data, original.read_bytes()
            assert sha256(data).hexdigest() == "3523c87a62c82577ba0697b66ca6ae813aa61381f210a9a3b20fbd3bc952eb60"
            before, after = data.splitlines(keepends=True), current.splitlines(keepends=True)
            assert before[:213] == after[:213] and before[214:219] == after[214:219]
            assert before[221:] == after[220:]
            assert b"RoleObservationHttpTransport.CreateClient(url)" in after[213]
            assert b"RoleObservationHttpTransport.IsHealthyAsync(client)" in after[219]
        assert sha256(data).hexdigest() == item["sha256"], item["path"]
        sources[path.name] = data
    assert sha256(sources["PhaseA.Platform.dll"]).hexdigest() == CANDIDATE
    trace = ElementTree.fromstring(sources["creation.trx"])
    result, = trace.findall(".//{*}UnitTestResult")
    method, = (test.find("{*}TestMethod") for test in trace.findall(".//{*}UnitTest")
               if test.get("id") == result.get("testId"))
    assert method.get("className").split(",")[0] + "." + method.get("name") == witness["case"]
    assert result.get("outcome") == "Passed"
    prefix = "S206_S45_CREATION_HOME:"
    observed, = (json.loads(line.strip()[len(prefix):]) for stdout in result.findall(".//{*}StdOut")
                 for line in (stdout.text or "").splitlines() if line.strip().startswith(prefix))
    assert observed == witness["observation"] and observed["candidate"] == CANDIDATE
    assert observed["ordinaryOwner"] and observed["reopened"] and observed["allResolveToSameOwnerAndHome"]
    assert observed["singleHome"] == "s45-ordinary-home" and observed["homeRevision"] > 0
    assert all(observed[kind] for kind in ("project", "execution", "package", "snapshot"))
    assert observed["runnerLaunches"] == 0
    assert "S206TestSupport.cs" in sources
    assert b"ObserveRoleAsync" not in sources["S45OwnedObjectCreationTests.cs"]
