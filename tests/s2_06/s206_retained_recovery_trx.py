"""Read exact retained Windows TRX within the isolated Q7 candidate workspace."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree


CANDIDATE = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
MANIFEST = Path("logs/pr32-closure16/bindings/s10-s71.json")
MANIFEST_SHA256 = "ace953ae67df4962edc7e129222deaa15edafcfcb332e190a5d6cfd7de4d9fc8"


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
    original = (root / row["test"]).resolve(strict=True)
    assert original.is_relative_to(root.resolve()) and Path(definition.get("storage")) == original
    assert original.read_bytes() == (root / row["test"]).read_bytes()
    assert original.with_name("PhaseA.Platform.dll") == (root / row["product"]).resolve(strict=True)

    def checked(key):
        ref = row[key]
        return verified_bytes(root, ref["path"], ref["sha256"])

    assert trace.find("{*}ResultSummary").get("outcome") == "Completed"
    if "receipt" in row:
        from datetime import datetime
        checked("reader")
        terminal = json.loads(checked("terminal"))
        receipt = json.loads(checked("receipt"))
        assert terminal["stage"] == "terminal" and terminal["predicate_result"] is True
        assert terminal["verification_outcome"] == "pass" and terminal["slice_id"] == row["prior"]
        assert terminal["receipt_sha256"] == "sha256:" + row["receipt"]["sha256"]
        assert receipt["exit_code"] == 0 and receipt["timed_out"] is False
        assert Path(row["trace"]).stem == row["trace_sha256"]
        times = trace.find("{*}Times")
        assert (datetime.fromisoformat(receipt["started_at"]) <= datetime.fromisoformat(times.get("start"))
                <= datetime.fromisoformat(times.get("finish")) <= datetime.fromisoformat(receipt["ended_at"]))
    else:
        request = json.loads(checked("request"))
        assert request["test"] == row["test_sha256"] and request["product"] == CANDIDATE
        assert checked("exit").decode("utf-8-sig").strip() == "0"
        loaded = checked("hostlog").decode("utf-8", errors="replace").replace(chr(92), "/").casefold()
        for key in ("product", "test"):
            assert "adding tpa entry: " + (root / row[key]).as_posix().casefold() + "," in loaded
    if marker is None:
        return None
    payload, = (
        line.strip()[len(marker):]
        for item in result.findall(".//{*}StdOut")
        for line in (item.text or "").splitlines()
        if line.strip().startswith(marker)
    )
    return json.loads(payload)
