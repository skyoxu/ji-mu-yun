"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {
    "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs": "sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f",
    "logs/pr32-lifecycle/managed-provenance.json": "sha256:b12d4b456e01a5e946fed064e65d7d6d35a792ae21bd94d1bc537d223059ac03",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll": "sha256:3df42a9235d8b9f18232e4079b0f47afc03b777bbfae61f5c79f89fd9d384d31",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "sha256:954404fa14b34d07d8573882ffae55bbebdd4eee52b4d4347fa76477a1838a60",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.pdb": "sha256:a6e583311697d1ad70a9c2175810db71f742c10704090e3ab75d625626d95889",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.pdb": "sha256:0a25e1074e87c9f728638ecab0b503d6993c00e23ad12f90890c20ab175e652e"
}
ENTRY = {
    "logs/pr32-lifecycle/managed-entry/controls.trx": "sha256:dc7c00e49634a2ed0be91b461e4649edf01c82c4be5507f64e2bfb1c7c96f1c5",
    "logs/pr32-lifecycle/managed-entry/host-trace.txt": "sha256:85da4f270ae50fbb976e7958f4fdc03c5a4805c4192bc59a2971c83253a9836e",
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
