import pytest, json
from hashlib import sha256
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

@pytest.mark.cer_assertion(
    "S206_TICKET_VERIFICATION_AND_EXPORT_ROOT_REMAIN_STABLE_BOUNDARY",
    "S206_TICKET_VERIFICATION_AND_EXPORT_ROOT_REMAIN_STABLE_DECISION",
)
def test_ticket_verification_and_export_root_remain_stable():
    base = ROOT / "logs/s206-q8-gap-audit-01/s79-current"
    assert sha256((base / "verified-witness-inputs.v1.json").read_bytes()).hexdigest() == "63fc5aeaf0e0b373cb286a57431b75a9535cd46a52bfdccfa3c9184c1226e14e"
    index = json.loads((base / "verified-witness-inputs.v1.json").read_bytes())
    for relative, digest in index["source_owners"].items():
        assert sha256((ROOT / relative).read_bytes()).hexdigest() == digest
    def read(path):
        ref = index["files"][path]
        p = (base / path).resolve()
        assert p.is_relative_to(base)
        raw = p.read_bytes()
        assert sha256(raw).hexdigest() == ref
        return raw

    ticket = json.loads(read("ordinary-ticket/native-readback.v1.json"))
    lifecycle = [json.loads(line) for line in read("ordinary-ticket/probe.stdout").splitlines()]
    export = json.loads(read("export-root/witness-readback.v1.json"))
    export_observation = json.loads(read("export-root/probe.stdout"))
    assert ticket["candidate_assembly_sha256"] == export["assembly_sha256"] == index["assembly_sha256"]
    assert ticket["observations"] == lifecycle[-1] and export["observation"] == export_observation
    assert ticket["root_removed"] and export["scratch_removed"]
    active, expiry = lifecycle[0], lifecycle[-1]
    assert active["phase"] == "active-and-revoked" and expiry["phase"] == "complete"

    had_normal_access = active["activeControls"] and expiry["freshAfterExpiryBytes"] > 0
    denied_without_bytes = active["revokedBytes"] == expiry["revokedBytes"] == expiry["expiredBytes"] == 0
    historical_export_retained = (
        export_observation["stableAssociation"] and export_observation["matched"]
        and export_observation["earlierHash"] == export_observation["currentHash"]
    )
    if not (had_normal_access and denied_without_bytes and historical_export_retained):
        print("FAILURE_ID:S206_TICKET_VERIFICATION_AND_EXPORT_ROOT_REMAIN_STABLE")
    assert had_normal_access and denied_without_bytes
    assert expiry["elapsedSeconds"] >= 600
    assert historical_export_retained

