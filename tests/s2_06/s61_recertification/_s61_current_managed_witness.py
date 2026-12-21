"""Read the exact current Windows evidence for the S61 managed assertions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree as ET


ROOT = Path.cwd()
MANIFEST = {'path': 'logs/s206-unified-recovery-01/s61-current-managed-binding/witnesses.v1.json', 'sha256': 'sha256:b1797e703566c5e4cfffb77e0233342444d96bbad37145ecb8c3ef18e4a64db7'}
CANDIDATE = "sha256:34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"


def read_checked(reference):
    path = (ROOT / reference["path"]).resolve(strict=True)
    assert path.is_relative_to(ROOT)
    raw = path.read_bytes()
    assert "sha256:" + sha256(raw).hexdigest() == reference["sha256"], path
    return raw


def read_observation(result, prefix):
    payload, = (
        line.strip()[len(prefix):]
        for stdout in result.findall(".//{*}StdOut")
        for line in (stdout.text or "").splitlines()
        if line.strip().startswith(prefix)
    )
    return json.loads(payload)


def read_witness(name, method, count=1):
    manifest = json.loads(read_checked(MANIFEST))
    assert "sha256:" + manifest["candidate"] == CANDIDATE
    witness = manifest["witnesses"][name]
    assert (witness["method"], witness["count"]) == (method, count)
    assert witness["product"]["sha256"] == CANDIDATE
    trace = read_checked(witness["host"]).decode("utf-8", errors="replace").replace(chr(92), "/").casefold()
    for key in ("test", "product"):
        original = Path("C:/s206next") / (ROOT / witness[key]["path"]).resolve().relative_to(ROOT)
        assert read_checked(witness[key]) == original.read_bytes()
        binary = original.as_posix().casefold()
        assert f"adding tpa entry: {binary}," in trace, name
    read_checked(witness["source"])
    assert read_checked(witness["exit"]).decode("utf-8-sig").strip() == "0"
    report = ET.fromstring(read_checked(witness["trx"]))
    defs = {node.get("id"): node for node in report.findall(".//{*}UnitTest")}
    selected = []
    for row in report.findall(".//{*}UnitTestResult"):
        definition = defs[row.get("testId")]
        case = definition.find("{*}TestMethod")
        if case.get("className").split(",")[0] + "." + case.get("name") == method:
            assert row.get("outcome") == "Passed" and row.get("computerName") == "IZ3H5BJSZD44YHZ"
            assert Path(definition.get("storage")) == Path("C:/s206next") / witness["test"]["path"]
            selected.append(row)
    assert len(selected) == count
    return witness, sorted(selected, key=lambda result: result.get("testName"))


def read_managed_authority(method, marker):
    groups = {
        "IncompleteLegacyBindingsCannotReachLocalDispatch": "legacy",
        "WaitingDispatchRequiresTheAvailableCentralVerifier": "verifier",
    }
    witness, (result,) = read_witness(groups[method], "PhaseA.Platform.Tests.NodeIdentity.S61AuthorityTests." + method)
    observed = read_observation(result, marker)
    assert observed == witness["observations"]
    return observed
