import pytest, re
from test_node_configuration_cer import (
    s80_review, _s80_live_pair, _s80_validate,
    _s80_adoption, _s80_native_history_pending, _s80_current_scope, _s80_crosswalk,
)
from retained_evidence_sources import PLAN, ROOT, digest, verified_pair, intake

def _s80_current_windows_scope(review):
    import subprocess

    ready, terminal = _s80_live_pair(review, "S77")
    current = review["current_native"]
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"],
                                   cwd=review["root"], text=True).strip()
    assert ready["source_commit"] == head
    assert current["slice_id"] == "S77" and ready["plan_sha256"] == review["plan_sha256"]
    assert digest(ROOT/current["plan"]["path"]) == current["plan"]["sha256"]
    assert current["scopes"]["active_runner_application_crash_recovery"] == "unverified"
    assert review["current_index"]["formalQ8"] is False
    assert all("sha256:" + review["digest"](path) == sha
               for path, sha in current["source_owners"].items())
    for name in ("package_manifest", "binary", "laptop_intake", "worker", "runner", "runner_trx", "runner_cleanup"):
        ref = current["files"][name]
        assert "sha256:" + review["digest"](ref["path"]) == ref["sha256"]
    run = review["document"](current["files"]["runner"]["path"])
    host = review["document"](current["files"]["laptop_intake"]["path"])
    cleanup = review["document"](current["files"]["runner_cleanup"]["path"])
    assert run["machine"].upper() == host["source_machine"].upper() == "CHATGPT"
    assert run["assembly_sha256"] == current["assembly_sha256"]
    assert current["files"]["binary"]["sha256"] == "sha256:" + current["assembly_sha256"]
    assert cleanup["testExit"] == 0 and cleanup["capturedAccountAbsent"] and cleanup["capturedProfileAbsent"]
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", terminal["candidate_hash"])
    return terminal

@pytest.fixture
def s80_current_review(s80_review):
    review = dict(s80_review)
    plan = PLAN.parent.relative_to(ROOT).as_posix()
    rows = {sid: verified_pair(sid,"S80") for sid in ('S63','S77')}
    index = dict(planSha256=digest(PLAN), currentPairs=sorted(rows), formalQ8=intake("S80")["q8_submitted"],
                 receipts={sid:dict(q7Ref=row['q7'],terminalRef=row['terminal'],current=True)
                           for sid,row in rows.items()})
    native_path = "logs/s206-b16/s77-current/test-inputs.v1.json"
    previous = review["plan_sha256"]
    actual = review["document"](f"{plan}/semantic-plan-bundle.v1.json")
    review.update(plan_sha256=digest(PLAN),scope=actual["source_scope"],bundle=actual,
                  compiler=review["document"](f"{plan}/compiler-state.v1.json"),
                  chain=review["document"](f"{plan}/semantic-chain-audit.v1.json"),
                  previous_plan_sha256=previous,current_index=index,current_native_path=native_path,
                  current_native=review["document"](native_path))
    # Bind the original dispatch manifest to the independently certified S77 snapshot.
    # Retain its dispatch identity separately from the review plan.
    original = review["current_native"]
    assert digest(ROOT/native_path)=="sha256:af7aef80173b1be39b939d02074b737167f1e3c59631dc54ec7af9685e488df8"
    assert digest(ROOT/original["plan"]["path"])==original["plan"]["sha256"]
    q7 = review["document"](rows["S77"]["q7"])
    paths={p for group in q7["snapshot_roots"] for p in group["repository_relative_posix_paths"]}
    assert {native_path,"tests/s2_06/test_unified_windows_claims.py"} <= paths
    assert original["assembly_sha256"]=="0d2874cd322653a450f6ef209988c4685e60f54a349cff9ab0a554052cc1da30"
    assert _s80_current_scope(review)
    return review

@pytest.mark.cer_assertion(
    "S206_EXECUTION_TIER_CLAIMS_REQUIRE_ACTUAL_MATCHING_ISOLATION_EVIDENCE_BOUNDARY",
    "S206_EXECUTION_TIER_CLAIMS_REQUIRE_ACTUAL_MATCHING_ISOLATION_EVIDENCE_DECISION",
)
def test_execution_tier_claims_require_actual_matching_isolation_evidence(s80_current_review):
    review = s80_current_review
    local_ref = review["proofs"]["native_pass_pairs"]["S63"]["terminal"]
    local = review["document"](local_ref["path"])
    observed = (
        _s80_native_history_pending(review)
        and "sha256:" + review["digest"](local_ref["path"]) == local_ref["sha256"]
        and local["plan_hash"] == review["previous_plan_sha256"] and local["predicate_result"] is True
        and local["candidate_hash"].startswith("sha256:")
        and review["native"]["native_candidate"] != local["candidate_hash"]
        and _s80_current_windows_scope(review)["candidate_hash"]
        != _s80_live_pair(review, "S63")[1]["candidate_hash"]
    )
    _s80_validate(observed, "S206_EXECUTION_TIER_CLAIMS_REQUIRE_ACTUAL_MATCHING_ISOLATION_EVIDENCE")

@pytest.mark.cer_assertion(
    "S206_WINDOWS_ACCEPTANCE_REFERENCES_ACTUAL_CURRENT_EVIDENCE_BOUNDARY",
    "S206_WINDOWS_ACCEPTANCE_REFERENCES_ACTUAL_CURRENT_EVIDENCE_DECISION",
)
def test_windows_acceptance_references_actual_current_evidence(s80_current_review):
    review = s80_current_review
    text = review["requirements"]
    observed = (
        _s80_crosswalk(review) and _s80_native_history_pending(review)
        and "all nine scenario results must name the actual implementation HEAD and retained raw evidence" in text
        and "True Windows Runner/ACL evidence required for OS claims" in text
        and "document lint is not that proof" in text
        and bool(re.fullmatch(r"sha256:[a-f0-9]{64}", review["native"]["native_candidate"]))
        and _s80_current_windows_scope(review)["verification_outcome"] == "pass"
    )
    _s80_validate(observed, "S206_WINDOWS_ACCEPTANCE_REFERENCES_ACTUAL_CURRENT_EVIDENCE")

@pytest.mark.cer_assertion(
    "S206_HANDOFF_EVIDENCE_DISTINGUISHES_EACH_ACTUAL_WORK_STAGE_BOUNDARY",
    "S206_HANDOFF_EVIDENCE_DISTINGUISHES_EACH_ACTUAL_WORK_STAGE_DECISION",
)
def test_handoff_evidence_distinguishes_each_actual_work_stage(s80_current_review):
    review = s80_current_review
    statuses = review["proofs"]
    pair = statuses["native_pass_pairs"]["S63"]
    local = review["document"](pair["terminal"]["path"])
    observed = (
        _s80_current_scope(review) and _s80_adoption(review)
        and _s80_live_pair(review, "S63")[1]["verification_outcome"] == "pass"
        and review["handoff"]["ordering"] == [
            "accepted_irreversible_authority", "restricted_interfaces_and_storage",
            "dispatch_implementation", "runtime_validation",
        ]
        and "This is design authoring, not implementation or runtime acceptance" in review["spec"]
        and local["schema"] == "quick-dev.stage-result.v2" and local["predicate_result"] is True
        and not statuses["q8_executed"] and "S77" not in statuses["native_pass_pairs"]
    )
    _s80_validate(observed, "S206_HANDOFF_EVIDENCE_DISTINGUISHES_EACH_ACTUAL_WORK_STAGE")

