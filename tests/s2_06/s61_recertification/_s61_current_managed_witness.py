"""Read the exact current Windows evidence for the S61 managed assertions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree as ET


ROOT = Path.cwd()
# Host traces and TRX storage paths identify the recording directory.
RECORDED = Path("C:/s32next")
MANIFEST = {'path': 'logs/pr32-closure15/bindings/m61.json', 'sha256': 'sha256:b322a5485c249f64db517848f5fc87bc2c997e176a8d01103c23682608217bf8'}
CANDIDATE = "sha256:81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"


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
        original = ROOT / (ROOT / witness[key]["path"]).resolve().relative_to(ROOT)
        assert read_checked(witness[key]) == original.read_bytes()
        relative = original.relative_to(ROOT)
        assert relative == Path(witness[key]["path"]) and not relative.is_absolute()
        captured = (RECORDED / relative).resolve(strict=True)
        assert captured == RECORDED / relative and captured.is_relative_to(RECORDED)
        assert captured.read_bytes() == read_checked(witness[key])
        binary = captured.as_posix().casefold()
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
            assert Path(definition.get("storage")) == RECORDED / witness["test"]["path"]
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
