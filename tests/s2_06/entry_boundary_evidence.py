"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {
    "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs": "sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f",
    "logs/pr32-lifecycle/managed-provenance.json": "sha256:856f810b08af7b4f9c13c10837cb6c3154af7d8896e7be83823c82a10aa5b571",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll": "sha256:f8b4e511af1e534158f490125b2b082de4b335fd6839631e3b7597ee3a5d016e",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "sha256:6093cb25e377f404c1b9b321109b43a20760f6c5858cae50e8754a87a72a4159",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.pdb": "sha256:fd26a2a936e302051538377125593affe41b7b9cdb0e4845d0accc5a0c896e69",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.pdb": "sha256:6935083af54c28b5ef3078d92115c27f0f3c851e043afe4a1f43436cb49d5ffa"
}
ENTRY = {
    "logs/pr32-lifecycle/managed-entry/controls.trx": "sha256:0d993c80c1120e242681b7eec1b35bd5378a1a17413e1a1d75140272872eda17",
    "logs/pr32-lifecycle/managed-entry/host-trace.txt": "sha256:9208130ddc404617bb2e8bda3acfa0b4cfe8324202fdc8b56eaf806a04d85ec5",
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
