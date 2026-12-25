"""Read sealed observations for the retained S22 and S68 assertions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path.cwd()
CANDIDATE = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
MANAGED = {'path': 'logs/pr32-closure15/runner/inputs.json', 'sha256': '2a667890fceaf286786050f0ab9fe3b15ec068bba8675c16628da83f37d9cb26'}
NATIVE = {'path': 'logs/pr32-closure15/runner/native.json', 'sha256': '132ce7a81d494da0a6c9253e9f22b48192559cdaeeb2e19ee386395ea1199539'}


def read_checked(record):
    path = (ROOT / record["path"]).resolve(strict=True)
    assert path.is_relative_to(ROOT)
    content = path.read_bytes()
    assert sha256(content).hexdigest() == record["sha256"], path
    return content


def managed_fact(marker):
    witness = json.loads(read_checked(MANAGED))[marker]
    assert witness["product"]["sha256"] == CANDIDATE
    for key in ("product", "test"):
        read_checked(witness[key])
    report = ET.fromstring(read_checked(witness["trace"]))
    assert report.find("{*}ResultSummary").get("outcome") == "Completed"
    if "receipt" in witness:
        # The parent stage archived this exact child report and required a zero process exit.
        from datetime import datetime
        read_checked(witness["reader"])
        terminal = json.loads(read_checked(witness["terminal"]))
        receipt = json.loads(read_checked(witness["receipt"]))
        assert terminal["predicate_result"] is True and terminal["verification_outcome"] == "pass"
        assert terminal["receipt_sha256"] == "sha256:" + witness["receipt"]["sha256"]
        assert terminal["slice_id"] == witness["prior_slice"]
        assert receipt["exit_code"] == 0 and receipt["timed_out"] is False
        times = report.find("{*}Times")
        assert (datetime.fromisoformat(receipt["started_at"]) <= datetime.fromisoformat(times.get("start"))
                <= datetime.fromisoformat(times.get("finish")) <= datetime.fromisoformat(receipt["ended_at"]))
        assert Path(witness["trace"]["path"]).stem == witness["trace"]["sha256"]
    else:
        assert read_checked(witness["exit"]).decode("utf-8-sig").strip() == "0"
        request = json.loads(read_checked(witness["request"]))
        assert request["test"] == witness["test"]["sha256"] and request["product"] == CANDIDATE
        loaded = read_checked(witness["host"]).decode("utf-8", errors="replace").replace(chr(92), "/").lower()
        for key in ("product", "test"):
            assert "adding tpa entry: " + (ROOT / witness[key]["path"]).as_posix().lower() + "," in loaded
    results = report.findall(".//{*}UnitTestResult")
    assert len(results) == 1 and results[0].get("outcome") == "Passed"
    defs = {node.get("id"): node for node in report.findall(".//{*}UnitTest")}
    result, = (item for item in report.findall(".//{*}UnitTestResult")
               if defs[item.get("testId")].find("{*}TestMethod").get("name") == witness["method"])
    assert (result.get("outcome"), result.get("computerName")) == ("Passed", witness["machine"])
    assert Path(defs[result.get("testId")].get("storage")) == ROOT / witness["test"]["path"]
    payload, = (line.strip()[len(marker):] for output in result.findall(".//{*}StdOut")
                for line in (output.text or "").splitlines() if line.strip().startswith(marker))
    return json.loads(payload)


def native_checked(path):
    inputs = json.loads(read_checked(NATIVE))
    assert json.loads(read_checked(inputs["S36/s36-native-summary.v1.json"]))["candidateAssemblySha256"] == CANDIDATE
    assert json.loads(read_checked(inputs["S68/result.json"]))["candidateAssemblySha256"] == CANDIDATE
    return read_checked(inputs[path])
