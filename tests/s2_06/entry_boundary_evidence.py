"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {
    "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs": "sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f",
    "logs/pr32-closure11/s38-observations/managed-provenance.json": "sha256:31b1f77c0a6a473dd5c32a539ca9a4c256fdef0252876c053caa06c54a9d7b7b",
    "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.dll": "sha256:81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8",
    "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.Tests.dll": "sha256:309be150463fbd7cfcedc8eabdc720b6d5758e7e65d5a6ca2fce7718aae3320e",
    "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.pdb": "sha256:421e9755b4210bebc1634a9680c9fe5c71bcd5500461eccc7148affb0a6cc202",
    "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.Tests.pdb": "sha256:c319b5bc9f57db85dd789b7c57e5e4d72f79716f5aa78a29e4196a165842b617"
}
ENTRY = {
    "logs/pr32-closure11/s38-observations/managed-entry/controls.trx": "sha256:908b48947ee6e3dec4b253447e4e1efba3c96acebbef8e839d105e23b27390b9",
    "logs/pr32-closure11/s38-observations/managed-entry/host-trace.txt": "sha256:014ad3e5e7642256046d4e3bea48f01acc4067b4826152a4f8a78f43bf8da6ec",
    "logs/pr32-closure11/s38-observations/managed-entry/exit.txt": "sha256:5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9"
}


def verify_managed_build():
    for path, expected in BOUND.items():
        assert "sha256:" + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    records = json.loads((ROOT / "logs/pr32-closure11/s38-observations/managed-provenance.json").read_bytes())
    assert {r["file"] for r in records} == {"PhaseA.Platform.dll", "PhaseA.Platform.Tests.dll"}
    for record in records:
        assert record["sha256"] == BOUND["PhaseA.Platform.Tests/bin/PR32/net8.0/" + record["file"]]
        assert record["documents"]
        for doc in record["documents"]:
            assert doc["matches"] and "sha256:" + sha256((ROOT / doc["path"]).read_bytes()).hexdigest() == doc["sha256"]


def verify_entry_boundary():
    verify_managed_build()
    for path, expected in ENTRY.items():
        assert "sha256:" + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    folder = ROOT / "logs/pr32-closure11/s38-observations/managed-entry"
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
