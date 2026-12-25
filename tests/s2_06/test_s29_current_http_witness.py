"""ADR-0061 AD19/20: read the current four-entry Windows ownership witness."""

from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path

import pytest


ROOT = Path(__file__).resolve().parents[2]
WITNESSES = ROOT / "logs/s47-q7-work-01/native-11dc62f25d10"


@pytest.mark.cer_assertion(
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_BOUNDARY",
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_DECISION",
)
def test_four_current_owned_entry_surfaces_match_their_originals():
    evidence = WITNESSES / "received-chatgptpc-r3"
    verifier = WITNESSES / "remaining-r3/s29-http/verify_http_cases.py"
    summary_bytes = (evidence / "result.json").read_bytes()
    assert sha256(verifier.read_bytes()).hexdigest() == "8086a315b2be707f0bcd63ff9d8c129ac8cb69f71448c38b1918c67d9dd8775e"
    assert sha256(summary_bytes).hexdigest() == "c479a39ee8cc12af8197e4e5f07476fe89717c610ce3df8b336451ad8866b4b9"
    summary = json.loads(summary_bytes.decode("utf-8-sig"))
    candidate = ROOT / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert summary["candidate"] == sha256(candidate.read_bytes()).hexdigest()
    assert summary["machine"] == "CHATGPT" and summary["native"] is True
    assert summary["processExited"] is True and summary["testExit"] == 0
    assert summary["cleanupVerified"] is True and summary["httpControlsVerified"] is True
    assert summary["runnerRegistrations"] == summary["runnerLaunches"] == summary["workspaceRegistrations"] == 0
    assert summary["error"] is summary["cleanupError"] is None

    validate = run_path(str(verifier))
    control_pairs = validate["HTTP"]
    assert set(control_pairs) == {
        (reader, owned) for reader in ("Ticket", "Artifact", "Readback", "Server") for owned in (True, False)
    }
    observed = [validate["inspect_case"](evidence / "results", reader, owned) for reader, owned in control_pairs]
    if observed != summary["observations"]:
        print("FAILURE_ID:S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE")
    assert observed == summary["observations"]
