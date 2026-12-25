"""Current-candidate installation and account lifecycle observations."""
import pytest
from test_node_persistence_cer import s45_current
from test_node_authority_cer import s57_local_authority, _assert_current_projection_revision

CANDIDATE = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"


@pytest.fixture(scope="module")
def s31_local_binding_evidence(s45_current):
    """Bind the PR32 migration and reentry on the same isolated project."""
    from hashlib import sha256
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    raw = (root / "logs/pr32-7a1810e17/legacy31/witness.stdout").read_bytes()
    assert sha256(raw).hexdigest() == "8560d650cdd7094f979bfa6f1d622fcf1478503c55a3f2ae370dc1871a49b967"
    prefix, body = raw.decode("utf-8-sig").strip().split(":", 1)
    assert prefix == "S206_S31_LEGACY_BINDING"
    legacy = json.loads(body)
    project = s45_current["projects"]
    assert legacy["candidate"] == project["candidate"] == CANDIDATE
    return legacy, project


@pytest.mark.cer_assertion("S206_REPEATED_APPROVED_INSTALL_FINISHES_ONLY_MISSING_ADDITIVE_ITEMS_BOUNDARY",
                          "S206_REPEATED_APPROVED_INSTALL_FINISHES_ONLY_MISSING_ADDITIVE_ITEMS_DECISION")
def test_repeated_approved_install_finishes_only_missing_additive_items(s31_local_binding_evidence,s45_current):
    from entry_boundary_evidence import verify_entry_boundary
    verify_entry_boundary()
    from test_node_persistence_cer import test_repeated_approved_install_finishes_only_missing_additive_items as retained
    retained(s31_local_binding_evidence)
    legacy, project = s31_local_binding_evidence
    control = s45_current["account"]
    assert legacy["candidate"] == project["candidate"] == control["candidate"] == CANDIDATE
    assert legacy["entryPreservesCompletedBinding"] and legacy["originalPreserved"]
    assert control["identityPreserved"] and control["projectionMatch"] and control["idempotent"]
    assert control["retainedCount"] == 2
    assert control["rejectedConflict"] == "node_binding_conflict" and control["conflictRowsUnchanged"] is True


@pytest.mark.cer_assertion("S206_LOCAL_PROJECTION_FRESHNESS_IS_CHECKED_AGAINST_CURRENT_REVISION_BOUNDARY",
                          "S206_LOCAL_PROJECTION_FRESHNESS_IS_CHECKED_AGAINST_CURRENT_REVISION_DECISION")
def test_local_projection_freshness_is_checked_against_current_revision(s57_local_authority,s45_current):
    _assert_current_projection_revision(s57_local_authority)
    control = s45_current["account"]
    assert control["candidate"] == CANDIDATE and control["projectionMatch"]
    mutations = control["mutations"]
    assert mutations["interrupted"] and mutations["afterInterrupt"] == mutations["disabled"]
    previous = 0
    for phase in ("before","disabled","enabled","withExpiry","withoutExpiry","rotated"):
        row = mutations[phase]
        assert row["Revision"] == row["Projection"] > previous, phase
        assert row["Disabled"] is (phase == "disabled") and row["Enabled"] is (phase != "disabled"), phase
        previous = row["Revision"]
