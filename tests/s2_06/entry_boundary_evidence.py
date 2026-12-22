"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {
    "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs": "sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f",
    "logs/pr32-lifecycle/managed-provenance.json": "sha256:7ad1f33005436dfd6c6f3bf5e474552773299821074fbcc56c0d1cea7a4172aa",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll": "sha256:379124d7730c560b31d6ede1888e2d00323c14e95fd4f9611b97c720f5f2e2c8",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "sha256:2929e9d791ec8c78fb2cc4eb67e11636bce1c7de3fc86878f609a3fa09e9c004",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.pdb": "sha256:4f565cdb035c8ee2c7e02e76491a22489c4ba6b9f939e3b3d6bde310716d310f",
    "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.Tests.pdb": "sha256:7fed484c8a732f74858bcb8e46f5f56c967ce2541cb18204d61f5b6d01c15557"
}
ENTRY = {
    "logs/pr32-lifecycle/managed-entry/controls.trx": "sha256:ccde78c157b5e1454fa65c8cd95cdf62d3073e873026538c45dd1b5818a09548",
    "logs/pr32-lifecycle/managed-entry/host-trace.txt": "sha256:84c990a3dab7d31ba51e777944b308689560aaf3f5c9f63078f4d78e8a4bda35",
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
