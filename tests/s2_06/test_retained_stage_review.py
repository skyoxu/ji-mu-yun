import pytest, re
from test_node_configuration_cer import (
    s80_review, _s80_live_pair, _s80_validate,
    _s80_adoption, _s80_native_history_pending, _s80_current_scope, _s80_crosswalk,
)
from pathlib import Path
from hashlib import sha256
import json
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "execution-plans/2026-12-24-s2-06-pr32-witnesses16/semantic-plan-bundle.v1.json"
RUNS = ROOT / "logs/pr32-closure16"
HEAD = "88a515cf50a0e41ca7ced8bcd85e7fffd8492a46"


def digest(path):
    return 'sha256:' + sha256(path.read_bytes()).hexdigest()


def document(path):
    return json.loads(path.read_bytes())


def intake(consumer):
    assert consumer == "S80"
    plan = document(PLAN)
    state = document(PLAN.with_name("compiler-state.v1.json"))
    assert state["state"] == "plan-ready" and state["semantic_plan_sha256"] == digest(PLAN)
    assert subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True).strip() == HEAD
    req = document(RUNS / "sync7/through80.json")
    assert req["profile"] == "standard" and req["plan_sha256"] == digest(PLAN) and req["source_commit"] == HEAD
    assert req["base_commit"] == "08885dcc520767fd025e5a814bd5c048654b2a80"
    planned = {item["slice_id"]:item for item in plan["slices"]}
    owners = {oid: row["slice_id"] for row in plan["slices"] for oid in row["obligation_ids"]}
    obligations = {row["obligation_id"]: row["depends_on"] for row in plan["obligations"]}
    assert owners.keys() == obligations.keys() and len(owners) == sum(len(row["obligation_ids"]) for row in plan["slices"])
    assert all(obligations[row["obligation_id"]] == row["depends_on"] for row in plan["behavior_routing"]["intents"])
    dependencies = {key: {owners[dep] for oid in spec["obligation_ids"] for dep in obligations[oid]} - {key}
                    for key, spec in planned.items()}
    targets = {item["slice_id"]:item for item in req["slices"]}
    assert set(planned) == set(targets) and len(planned) == len(req["slices"]) == len(plan["slices"])
    previous = document(ROOT / "execution-plans/2026-12-22-s2-06-pr32-recovery/semantic-plan-bundle.v1.json")
    assert plan["obligations"] == previous["obligations"]
    # The review consumes only the two current sources and their transitive dependencies.
    result = {}
    visiting = set()

    def check(sid):
        if sid in result:
            return
        assert sid not in visiting and sid != consumer
        visiting.add(sid)
        for dep in sorted(dependencies[sid]):
            check(dep)
        visiting.remove(sid)
        row = targets[sid]
        path = (ROOT / row["ready_path"]).resolve()
        run = (ROOT / row["run_dir"]).resolve()
        end = (run / "canonical-evidence/terminal/stage-result.v2.json").resolve()
        assert path == RUNS.resolve() / "sync/r" / sid / "ready.json"
        if sid == "S84":
            assert run == RUNS.resolve() / "sync5/r" / sid / "run"
        elif sid == "S77":
            assert run == RUNS.resolve() / "sync7/r" / sid / "run"
        elif sid == "S7":
            assert run == RUNS.resolve() / "sync6/r" / sid / "run"
        elif sid == "S45":
            assert run == RUNS.resolve() / "sync2/r" / sid / "run"
        else:
            assert run in {RUNS.resolve() / prefix / sid / "run" for prefix in ("r", "sync/r")}
        assert end.is_relative_to(run)
        ready, terminal = document(path), document(end)
        assert ready["schema"] == "quick-dev.slice-ready-result.v2" and ready["predicate"] == "slice-ready"
        assert terminal["schema"] == "quick-dev.stage-result.v2" and terminal["stage"] == "terminal"
        assert ready["source_commit"] == HEAD and ready["base_commit"] == req["base_commit"]
        assert ready["slice_id"] == terminal["slice_id"] == sid
        assert ready["plan_sha256"] == terminal["plan_hash"] == digest(PLAN) and terminal["plan_id"] == plan["plan_id"]
        assert ready["candidate_hash"] == terminal["candidate_hash"] and ready["run_id"] == terminal["run_id"]
        assert ready["selector_identity"] == terminal["selector_identity"]
        assert ready["status"] == terminal["verification_outcome"] == "pass" and terminal["predicate_result"] is True
        for key, hashed in terminal["production_hashes"].items():
            source = (ROOT / key).resolve()
            assert source.is_relative_to(ROOT) and digest(source) == hashed
        result[sid] = dict(q7=path.relative_to(ROOT).as_posix(), terminal=end.relative_to(ROOT).as_posix(),
                           q7_sha256=digest(path), terminal_sha256=digest(end))

    for sid in ("S63","S77"):
        check(sid)
    out = (ROOT / req["out"]).resolve()
    assert out == RUNS.resolve() / "sync7/q8/implementation-complete.json"
    return dict(q8_submitted=out.is_file(), ready_pairs=result)


def verified_pair(sid, consumer):
    return intake(consumer)["ready_pairs"][sid]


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
    native_path = "logs/pr32-7a1810e17/s77-current/test-inputs.v1.json"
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
    assert digest(ROOT/native_path) == "sha256:97e0a477ee6fd7e6b953f0fd74ce81bd5923e6cedde4c8269389f46bcc94b521"
    assert original["plan"]["sha256"] == "sha256:9292adab7a808306cd22072a63bc26bf5b03dd61eb4eadebc258912779d82d93"
    assert digest(ROOT/original["plan"]["path"])==original["plan"]["sha256"]
    for pair in rows.values():
        assert digest(ROOT / pair["q7"]) == pair["q7_sha256"] and digest(ROOT / pair["terminal"]) == pair["terminal_sha256"]
    q7 = review["document"](rows["S77"]["q7"])
    paths={p for group in q7["snapshot_roots"] for p in group["repository_relative_posix_paths"]}
    assert {native_path,"tests/s2_06/test_unified_windows_claims.py"} <= paths
    assert original["assembly_sha256"]=="81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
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

