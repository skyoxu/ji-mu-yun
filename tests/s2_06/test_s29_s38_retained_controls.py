"""ADR-0061 AD15/19/20: bind retained ordinary controls to the current build."""

from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path

import pytest


ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = ROOT / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
BROWSER = ROOT / "logs/pr32-closure11/s38-observations/browser/browser-session-observations.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


@pytest.mark.cer_assertion(
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_BOUNDARY",
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_DECISION",
)
def test_four_retained_entry_controls_bind_actual_current_routes():
    # Only the route case consumes the original Windows evidence.
    from test_s47_authority_cer import S29_INTAKE as INTAKE, S29_HTTP as HTTP, S29_INTAKE_SHA256
    assert digest(INTAKE) == S29_INTAKE_SHA256
    intake = json.loads(INTAKE.read_bytes())
    assert intake["observations"] == 8
    for relative, expected in intake["checked_files"].items():
        assert digest(ROOT / relative) == expected, relative
    summary = json.loads((HTTP / "result.json").read_text(encoding="utf-8-sig"))
    assert summary["candidate"] == intake["candidate"] == digest(CANDIDATE)
    assert summary["machine"] == "CHATGPT" and summary["native"] is True
    assert summary["processExited"] is True and summary["testExit"] == 0
    assert summary["cleanupVerified"] is True and summary["httpControlsVerified"] is True
    assert summary["runnerRegistrations"] == summary["runnerLaunches"] == summary["workspaceRegistrations"] == 0
    assert summary["error"] is summary["cleanupError"] is None

    verifier = run_path(str(HTTP / "verify_http_cases.py"))
    pairs = verifier["HTTP"]
    assert set(pairs) == {
        (reader, owned) for reader in ("Ticket", "Artifact", "Readback", "Server") for owned in (True, False)
    }
    observed = [verifier["inspect_case"](HTTP / "results", reader, owned) for reader, owned in pairs]
    if observed != summary["observations"]:
        print("FAILURE_ID:S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE")
    assert observed == summary["observations"]


@pytest.mark.cer_assertion(
    "S206_AD15_ACTIVE_CONTENT_SESSION_BOUNDARY_BOUNDARY",
    "S206_AD15_ACTIVE_CONTENT_SESSION_BOUNDARY_DECISION",
)
def test_retained_browser_control_keeps_session_on_workbench():
    verify_retained_entry_boundary()
    assert digest(BROWSER) == "cea9289d35708c7fdf0c41611b0b866638396c427cb50a4ddd85d0134ad3ad9f"
    result = json.loads(BROWSER.read_bytes())
    assert result["candidateSha256"] == digest(CANDIDATE)
    assert result["processExited"] is True
    assert len({result["workbenchOrigin"], result["contentOrigin"], result["loginOrigin"]}) == 3
    bootstrap, ordinary = result["workbenchControls"]
    assert bootstrap["status"] == ordinary["status"] == 200
    assert bootstrap["sessionCookieIssued"] and ordinary["inputCookiePresent"]
    assert ordinary["authenticated"] and ordinary["sameFixtureIdentity"]
    assert not ordinary["bootstrapHeaderPresent"]
    assert ordinary["nodeId"] == ordinary["homeNodeId"] == "s38-browser-test-node"
    assert ordinary["purposes"]["activeContentReceivesPlatformSession"] is False
    content = result["content"]
    assert not any(content[field] for field in ("cookiePresent", "authorizationPresent", "platformHeaderPresent"))
    assert result["cookieScope"][0]["domain"] == "workbench.example.invalid"


def verify_retained_managed_build():
    import subprocess
    from entry_boundary_evidence import BOUND
    assert digest(ROOT / "tests/s2_06/entry_boundary_evidence.py") == "02fa225e016630f66c98c2312307381b0e25650a1f06f1d17993d1e751c3227f"
    parent = subprocess.check_output(["git", "rev-parse", "HEAD^1"], cwd=ROOT, text=True).strip()
    assert parent == "7a1810e17d97a2381e4d19b2437d1b91a78891a7"
    support = "PhaseA.Platform.Tests/NodeIdentity/S206TestSupport.cs"
    original = subprocess.check_output(["git", "show", parent + ":" + support], cwd=ROOT)
    current = (ROOT / support).read_bytes()
    assert sha256(original).hexdigest() == "3523c87a62c82577ba0697b66ca6ae813aa61381f210a9a3b20fbd3bc952eb60"
    assert sha256(current).hexdigest() == "1675ec14c0beacc63038df22fb886892f917beb70641e175eebc89823e45f252"
    assert digest(ROOT / "PhaseA.Platform.Tests/NodeIdentity/RoleObservationHttpTransportTests.cs") == "7c6b072fa7d469075249d6372386704ae8c375892c491bedda6cd9f86975ad03"
    entry = (ROOT / "PhaseA.Platform.Tests/NodeIdentity/EntryBoundaryTests.cs").read_bytes()
    assert b"ObserveRoleAsync" not in entry and entry.count(b"S206TestSupport.") == entry.count(b"S206TestSupport.CreateOwnedFixtureRoot(") == 1
    marker = b"internal static async Task<object> ObserveRoleAsync"
    assert original.count(marker) == current.count(marker) == 1
    assert original.partition(marker)[0] == current.partition(marker)[0]
    changed = []
    for path, expected in BOUND.items():
        assert "sha256:" + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    records = json.loads((ROOT / "logs/pr32-closure11/s38-observations/managed-provenance.json").read_bytes())
    assert {r["file"] for r in records} == {"PhaseA.Platform.dll", "PhaseA.Platform.Tests.dll"}
    for record in records:
        assert record["sha256"] == BOUND["PhaseA.Platform.Tests/bin/PR32/net8.0/" + record["file"]]
        assert record["documents"]
        for doc in record["documents"]:
            data = (ROOT / doc["path"]).read_bytes()
            if doc["path"] == support:
                assert record["file"] == "PhaseA.Platform.Tests.dll" and data == current
                changed.append(doc["path"])
                data = original
            assert doc["matches"] and "sha256:" + sha256(data).hexdigest() == doc["sha256"]
    assert changed == [support] and sum(len(r["documents"]) for r in records) == 542


def verify_retained_entry_boundary():
    import xml.etree.ElementTree as ET
    from entry_boundary_evidence import BOUND, ENTRY
    verify_retained_managed_build()
    # Bind the original absolute host trace to its recording workspace.
    recorded_root = Path("C:/s32next")
    for path, expected in ENTRY.items():
        assert "sha256:" + sha256((ROOT / path).read_bytes()).hexdigest() == expected
    folder = ROOT / "logs/pr32-closure11/s38-observations/managed-entry"
    assert (folder / "exit.txt").read_text(encoding="utf-8-sig").strip() == "0"
    trace = (folder / "host-trace.txt").read_text(encoding="utf-8", errors="replace").replace(chr(92), "/").casefold()
    for binary in (path for path in BOUND if path.endswith(".dll")):
        assert f"adding tpa entry: {(recorded_root / binary).as_posix().casefold()}," in trace
    report = ET.parse(ROOT / next(p for p in ENTRY if p.endswith('.trx')))
    rows = report.findall('.//{*}UnitTestResult')
    expected = {f'SessionHostCannotServeActiveContentOnAnotherPort(host: "{purpose}.example.invalid")'
                for purpose in ('login','public','workbench')}
    expected.update(f'BindingErrorsAreBoundedWithoutWriting(bound: {bound})' for bound in (True,False))
    assert len(rows) == 5 and all(row.get("outcome") == "Passed" for row in rows)
    assert {row.get("testName") for row in rows} == {"PhaseA.Platform.Tests.NodeIdentity.EntryBoundaryTests."+name for name in expected}
