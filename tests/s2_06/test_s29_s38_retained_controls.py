"""ADR-0061 AD15/19/20: bind retained ordinary controls to the current build."""

from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path

import pytest


ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = ROOT / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
INTAKE = ROOT / "logs/s206-q8-125-b12/s29-current-native-evidence-intake.json"
HTTP = ROOT / "logs/s206-unified-recovery-01/s47-current-intake/native-40aefad16a00-verified"
BROWSER = ROOT / "logs/s206-q8-125-b13/s38-browser-session-observations.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


@pytest.mark.cer_assertion(
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_BOUNDARY",
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_DECISION",
)
def test_four_retained_entry_controls_bind_actual_current_routes():
    assert digest(INTAKE) == "45a755478007bf1cebb6e4fd766318d8f039f5356565383297f7df80cafbfba5"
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
    from entry_boundary_evidence import verify_entry_boundary
    verify_entry_boundary()
    assert digest(BROWSER) == "b003b4398d5d0ceba805f36d9011bd7bad7e1ee6b00f635946a2187bc46dfd76"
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
