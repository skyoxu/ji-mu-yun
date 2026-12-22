"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {
    "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs": "sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f",
    "logs/pr32-lifecycle/managed-provenance.json": "sha256:412edbd23c4f8c7e866d643cfb78b471ff795e0058eeee4a24189ee4ea1f9196",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll": "sha256:3e15def721dd739af0a4cd527e8e68b73db2a4a19775ed472e5f2f65f9e3d9ed",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "sha256:b6d852db1b5f7ba26b212208e989e9bea4386e3bc56dd42f4cd98832a6782920",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.pdb": "sha256:e697a5c40b824d8c0d1568b1df3a56b142b1f00c0e3d0fb7b3030d21eebc1558",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.pdb": "sha256:8cd43a2ab7099d779247fdfc63f3391d1ba52f5b5d80c77977c58c9a9c973b97"
}
ENTRY = {
    "logs/pr32-lifecycle/managed-entry/controls.trx": "sha256:56d52b48cfacb70116733d216782757e1db7d2e8b5a7ba52aae00b675cce3182",
    "logs/pr32-lifecycle/managed-entry/host-trace.txt": "sha256:9062091991e98162808c60a82d990debb84b3b00c226ab3b3113f7dff6f785ee",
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
