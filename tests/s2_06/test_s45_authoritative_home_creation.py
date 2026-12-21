from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from test_node_authority_cer import test_one_home_serves_all_owned_object_kinds as verify_retained_objects
from test_node_persistence_cer import s45_current

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "logs/s206-unified-recovery-01/s45-creation-current/verified-creation-evidence.v1.json"
CANDIDATE = "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"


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
