"""Read sealed observations for the retained S22 and S68 assertions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path.cwd()
CANDIDATE = "0d2874cd322653a450f6ef209988c4685e60f54a349cff9ab0a554052cc1da30"
MANAGED = {'path': 'logs/s206-b16/managed22/inputs.json', 'sha256': '4327c4737b17103ab0173b9d43fbf0e6c7f7b10e6a5a0c6332152b754cd6b518'}
NATIVE = {'path': 'logs/s206-b16/managed22/native.json', 'sha256': '0c0356dfad3f8d0222e1002084462e79b54024301193e5c8be07247038701b11'}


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
    assert read_checked(witness["exit"]).decode("utf-8-sig").strip() == "0"
    report = ET.fromstring(read_checked(witness["trace"]))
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
