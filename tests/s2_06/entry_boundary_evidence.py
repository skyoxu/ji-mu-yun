"""ADR-0061 AD15. Check the isolated successor against the retained entry controls."""
from hashlib import sha256
from pathlib import Path
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BOUND = {'logs/s206-b16/green2/Administrator_IZ3H5BJSZD44YHZ_2026-12-21_01_21_45.trx': 'sha256:c88db412f2ab01d30cdfb9dcd68ede432ce2ada1e46d3ae8b309354ebfe8cb3c', 'PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs': 'sha256:01a845cc9937b1e98760f7b17bd8573192daee20fdf49b0e4fd6dd9689bf090f', 'logs/s206-b16/isolated-managed-provenance.json': 'sha256:a289d84d96b777e87f2dbe228dd996e8897b2953a9923cf3df98208df3dbf445', 'logs/s206-b16/build/net8.0/PhaseA.Platform.dll': 'sha256:0d2874cd322653a450f6ef209988c4685e60f54a349cff9ab0a554052cc1da30', 'logs/s206-b16/build/net8.0/PhaseA.Platform.Tests.dll': 'sha256:a39b195ea4e080d3ed3e9cbdbd860f6b115b581f4bd0fd0e943ee2c6e5765776', 'logs/s206-b16/build/net8.0/PhaseA.Platform.pdb': 'sha256:7f9b7b9ce25c3a4058ff847697619c2936b6921117c3f43f8634dd2ba09d15bb', 'logs/s206-b16/build/net8.0/PhaseA.Platform.Tests.pdb': 'sha256:21909c8ad15bba4c9033d60ef37c8ebba0a28a8eeba2147c6322c700a9871863'}


def verify_entry_boundary():
    for path, expected in BOUND.items():
        assert 'sha256:' + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    records = json.loads((ROOT / next(p for p in BOUND if p.endswith("provenance.json"))).read_bytes())
    for record in records:
        assert record["sha256"] == BOUND["logs/s206-b16/build/net8.0/" + record["file"]]
        for doc in record["documents"]:
            assert doc["matches"] and 'sha256:' + sha256((ROOT/doc["path"]).read_bytes()).hexdigest() == doc["sha256"]
    report = ET.parse(ROOT / next(p for p in BOUND if p.endswith('.trx')))
    rows = report.findall('.//{*}UnitTestResult')
    expected = {f'SessionHostCannotServeActiveContentOnAnotherPort(host: "{purpose}.example.invalid")'
                for purpose in ('login','public','workbench')}
    expected.update(f'BindingErrorsAreBoundedWithoutWriting(bound: {bound})' for bound in (True,False))
    assert len(rows) == 5 and all(row.get("outcome") == "Passed" for row in rows)
    assert {row.get("testName") for row in rows} == {"PhaseA.Platform.Tests.NodeIdentity.EntryBoundaryTests."+name for name in expected}
