"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {
    "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs": "sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f",
    "logs/pr32-lifecycle/managed-provenance.json": "sha256:c20dcb79d7f533cfa798706c1a7919529370fb6923cee247723b265599ea8abd",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll": "sha256:b755fdf9b7f35dd9dad12229dc933e1e2f2495a380444bdc894b63c4922138e7",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "sha256:5b134b4618175ae458c6faf6210be1fe876b60fda1b43c01b3ca96979d17fa50",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.pdb": "sha256:988a0e3b699ea9c79688b58e916185b741f9401f42f2627b20813de75a9b09f5",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.pdb": "sha256:d8b39d35452fa4d61295f4fe31f562350cc594b19ee9eb28924dcff9926ec04f"
}
ENTRY = {
    "logs/pr32-lifecycle/managed-entry/controls.trx": "sha256:a8691ead315422e037c0b0ab999bfc738af1f77247ef8a6d890706625b5e3e82",
    "logs/pr32-lifecycle/managed-entry/host-trace.txt": "sha256:d5daf1257509686c05fdd218f63938f42f8dbb9797966074cd7ef74ce385af13",
    "logs/pr32-lifecycle/managed-entry/exit.txt": "sha256:13bf7b3039c63bf5a50491fa3cfd8eb4e699d1ba1436315aef9cbe5711530354"
}


def verify_managed_build():
    for path, expected in BOUND.items():
        assert "sha256:" + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    records = json.loads((ROOT / "logs/pr32-lifecycle/managed-provenance.json").read_bytes())
    assert {r["file"] for r in records} == {"PhaseA.Platform.dll", "PhaseA.Platform.Tests.dll"}
    for record in records:
        assert record["sha256"] == BOUND["PhaseA.Platform.Tests/bin/Debug/net8.0/" + record["file"]]
        assert record["documents"]
        for doc in record["documents"]:
            assert doc["matches"] and "sha256:" + sha256((ROOT / doc["path"]).read_bytes()).hexdigest() == doc["sha256"]


def verify_entry_boundary():
    verify_managed_build()
    for path, expected in ENTRY.items():
        assert "sha256:" + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    folder = ROOT / "logs/pr32-lifecycle/managed-entry"
    assert (folder / "exit.txt").read_text(encoding="utf-8-sig").strip() == "0"
    trace = (folder / "host-trace.txt").read_text(encoding="utf-8", errors="replace").replace(chr(92), "/").casefold()
    for binary in (path for path in BOUND if path.endswith(".dll")):
        assert f"adding tpa entry: {(ROOT / binary).as_posix().casefold()}," in trace
    report = ET.parse(ROOT / next(p for p in ENTRY if p.endswith('.trx')))
    rows = report.findall('.//{*}UnitTestResult')
    expected = {f'SessionHostCannotServeActiveContentOnAnotherPort(host: "{purpose}.example.invalid")'
                for purpose in ('login','public','workbench')}
    expected.update(f'BindingErrorsAreBoundedWithoutWriting(bound: {bound})' for bound in (True,False))
    assert len(rows) == 5 and all(row.get("outcome") == "Passed" for row in rows)
    assert {row.get("testName") for row in rows} == {"PhaseA.Platform.Tests.NodeIdentity.EntryBoundaryTests."+name for name in expected}
