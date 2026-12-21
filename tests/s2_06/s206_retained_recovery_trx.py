"""Read exact retained Windows TRX within the isolated Q7 candidate workspace."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree


CANDIDATE = "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
MANIFEST = Path("logs/s206-unified-recovery-01/s10-s71-current-binding/original-run-references.json")
MANIFEST_SHA256 = "3ca093fb8a79c0ae51e63627ed87cbadc94f63348321a9599c892621d66ea43d"


def verified_bytes(root, relative_path, expected):
    path = (root / relative_path).resolve(strict=True)
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Evidence path leaves the isolated workspace: {relative_path}")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"Retained evidence changed: {relative_path}")
    return raw


def read_fact(root, name, marker):
    manifest = json.loads(verified_bytes(root, MANIFEST, MANIFEST_SHA256))
    assert manifest["candidate"] == CANDIDATE
    row = manifest["records"][name]
    verified_bytes(root, row["product"], CANDIDATE)
    verified_bytes(root, row["test"], row["test_sha256"])
    trace = ElementTree.fromstring(verified_bytes(root, row["trace"], row["trace_sha256"]))
    result, = trace.findall(".//{*}UnitTestResult")
    definition, = (test for test in trace.findall(".//{*}UnitTest") if test.get("id") == result.get("testId"))
    method = definition.find("{*}TestMethod")
    assert method is not None
    assert name == method.get("className").split(",")[0] + "." + method.get("name")
    assert (result.get("outcome"), result.get("computerName")) == ("Passed", row["host"])
    original = Path("C:/s206next") / (root / row["test"]).resolve().relative_to(root)
    assert Path(definition.get("storage")) == original
    assert original.read_bytes() == (root / row["test"]).read_bytes()
    if marker is None:
        return None
    payload, = (
        line.strip()[len(marker):]
        for item in result.findall(".//{*}StdOut")
        for line in (item.text or "").splitlines()
        if line.strip().startswith(marker)
    )
    return json.loads(payload)
