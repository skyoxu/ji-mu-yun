from __future__ import annotations

from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import semantic_compiler_gate as gate
import semantic_feasibility_patch  # noqa: F401  # installs stable patch stack
import semantic_alignment_repair_patch as alignment


def test_interrupted_published_v4_replays_only_native_verified_chunks(tmp_path, monkeypatch):
    """ADR-0041/0048: exercise the real transport, cache, receipt and replay gate."""
    import json
    import pytest
    import semantic_resume_cache as replay
    import semantic_worker_transport_patch as transport
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts" / "sc"))
    import _llm_backend
    calls = []
    result = {"covered_obligation_ids": ["O"], "missing_obligation_ids": [],
              "invented_obligation_ids": [], "misaligned_acceptance_ids": [],
              "oracle_alignment": {}, "repairs": []}
    def answer(*args, **kwargs):
        calls.append(kwargs["output_last_message"])
        kwargs["output_last_message"].write_text(json.dumps(result), encoding="utf-8")
        return 0, "", []
    monkeypatch.setattr(transport, "worker_call", answer)
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    origin = tmp_path / "interrupted"
    payload = {"obligations": [{"obligation_id": "O"}], "acceptances": []}
    prepared = {"status": "prepared", "authorizes": [], "query_result": {
        "episode_id": "old", "diagnostic": {"recorded_at": "then"}, "read_set": [{"sha256": "bound"}]}}
    def run(out, prior=None, data=payload, binding="same", observation=prepared):
        resume = replay.PublishedV4(tmp_path, out, prior, binding, observation)
        return resume.invoke(gate.normative_invoke_worker, root=tmp_path, out_dir=out,
                             stage="v4-source-chunk-01", payload=data, prompt="align", worker_cache=None)
    assert run(origin) == result
    fresh = json.loads(json.dumps(prepared))
    fresh["query_result"]["episode_id"] = "next"
    fresh["query_result"]["diagnostic"]["recorded_at"] = "now"
    assert run(tmp_path / "next", origin, observation=fresh) == result
    assert run(tmp_path / "third", tmp_path / "next") == result
    assert len(calls) == 1
    receipt = next((origin / ".compiler-work/worker-receipts").glob("*.json"))
    original = receipt.read_bytes()
    for field in ("model", "model_version", "prompt_version", "duration_ms"):
        damaged = json.loads(original)
        del damaged[field]
        receipt.write_text(json.dumps(damaged), encoding="utf-8")
        with pytest.raises(ValueError, match="witness"):
            run(tmp_path / field, origin)
    receipt.write_bytes(original)
    run(tmp_path / "changed", origin, data={**payload, "extra": 1})
    assert len(calls) == 2
    with pytest.raises(ValueError, match="binding"):
        run(tmp_path / "wrong", origin, binding="different")
    fresh["query_result"]["read_set"][0]["sha256"] = "drift"
    with pytest.raises(ValueError, match="binding"):
        run(tmp_path / "drift", origin, observation=fresh)
    with pytest.raises(ValueError, match="planning"):
        run(tmp_path / "blocked", origin, observation={"status": "blocked"})
    result["misaligned_acceptance_ids"] = ["unresolved"]
    failed = tmp_path / "finding"
    run(failed)
    result["misaligned_acceptance_ids"] = []
    run(tmp_path / "after-finding", failed)
    assert len(calls) == 4
    calls[0].write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="witness"):
        run(tmp_path / "corrupt", origin)
    (origin / "compiler-state.v1.json").write_text("{}")
    with pytest.raises(ValueError, match="unpublished"):
        run(tmp_path / "published", origin)
    assert len(calls) == 4


def test_published_budget_lineage_matches_across_two_interruptions(tmp_path, monkeypatch):
    """ADR-0041: retries must reuse the ledger and the same content key."""
    import json
    import pytest
    import semantic_resume_cache as replay
    import semantic_progress as progress
    import workflow_unit_budget as budget
    one, two, three = (tmp_path / name for name in ("one", "two", "three"))
    advice = {"status": "prepared", "authorizes": [], "query_result": {}}
    for out, prior in ((one, None), (two, one)):
        replay.PublishedV4(tmp_path, out, prior, "same", advice).invoke(
            lambda **kw: {}, stage="v4-source-chunk-01", payload={}, prompt="align")
    assert replay.published_budget_scope(tmp_path, three, two) == one
    events = tmp_path / "logs/workflow-unit-budgets/vdd" / budget.identity(str(one)) / "attempt.events.jsonl"
    events.parent.mkdir(parents=True)
    monkeypatch.setenv(budget.EVENT_ENV, str(events))
    for out, prior in ((one, None), (two, one), (three, two)):
        recovery = replay.PublishedV4(tmp_path, out, prior, "same", advice)
        with progress.budget_lineage(out, recovery.budget_scope):
            progress.worker_call(lambda **kwargs: (0, "", []), progress_dir=out,
                                 progress_stage="v4-source-chunk-01", prompt='\n\nINPUT:\n{"x":1}')
    starts = [r for r in map(json.loads, events.read_text().splitlines()) if r["event"] == "start"]
    assert len(starts) == 3 and len({r["key"] for r in starts}) == 1
    with pytest.raises(ValueError, match="ledger"):
        with progress.budget_lineage(three, two):
            pytest.fail("mismatched ledger must stop before dispatch")


def test_indivisible_repair_counts_native_prompt_framing(monkeypatch):
    """ADR-0041: the complete request, including transport framing, must fit."""
    import json
    import pytest
    payload = {"obligations": [{"obligation_id": "o"}],
               "acceptances": [{"acceptance_id": "a", "obligation_ids": ["o"]}],
               "failure_intents": [], "misaligned_acceptance_ids": ["a"], "v4_repairs": [""]}
    prompt = "repair"
    with alignment.repair_envelope({"status": "prepared"}, "advice"):
        size = len(json.dumps(payload)) + alignment._repair_overhead.get() + len(prompt)
        payload["v4_repairs"] = ["x" * (900000 - size)]
        monkeypatch.setattr(alignment.sc, "invoke_worker", lambda **kw: pytest.fail("oversize dispatch"))
        with pytest.raises(ValueError, match="closure exceeds"):
            alignment._invoke_repair(stage="v4-acceptance-repair", payload=payload, prompt=prompt)


def test_schema_retry_stops_before_oversize_repair_dispatch(tmp_path, monkeypatch):
    """ADR-0041: format diagnostics must not overflow the worker envelope."""
    import pytest
    import semantic_worker_transport_patch as transport
    from semantic_worker_errors import WorkerTransportError
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts" / "sc"))
    import _llm_backend
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "host-session")
    def malformed(**kw):
        if kw["stage"].endswith("-schema-repair"):
            pytest.fail("oversize schema retry")
        raise ValueError("invalid worker output")
    monkeypatch.setattr(transport, "execute_transport", lambda execute, **kw: malformed(**kw))
    with pytest.raises(WorkerTransportError, match="transport limit"):
        gate.normative_invoke_worker(root=tmp_path, out_dir=tmp_path / "out",
            stage="v4-acceptance-repair", payload={"body": "x" * 899800}, prompt="repair")


def test_repair_batches_preserve_shared_red_and_validate_each_target():
    # ADR-0041: independent review still receives the entire candidate.
    import json
    import pytest
    payload = {
        "obligations": [{"obligation_id": str(i), "body": "x" * 420000} for i in range(4)],
        "acceptances": [{"acceptance_id": str(i), "obligation_ids": [str(i)]} for i in range(4)],
        "failure_intents": [{"acceptance_ids": ["0", "1"]}, {"acceptance_ids": ["2"]}],
        "misaligned_acceptance_ids": ["0", "2"], "v4_repairs": ["keep this advice"],
    }
    batches = alignment._repair_batches(payload)
    assert [b["misaligned_acceptance_ids"] for b in batches] == [["0"], ["2"]]
    assert [a["acceptance_id"] for a in batches[0]["acceptances"]] == ["0", "1"]
    assert [o["obligation_id"] for o in batches[0]["obligations"]] == ["0", "1"]
    assert all(b["v4_repairs"] == payload["v4_repairs"] for b in batches)
    assert all(len(json.dumps(b)) < 900000 for b in batches)
    assert len(payload["obligations"]) == 4
    with pytest.raises(ValueError, match="target is invalid"):
        alignment._repair_map({"acceptance_repairs": [{"acceptance_id": "2"}]}, {"0"})
    with pytest.raises(ValueError, match="exceeds"):
        alignment._repair_batches(payload, limit=800000)
    payload["obligations"][0]["depends_on"] = ["3"]
    with pytest.raises(ValueError, match="exceeds"):
        alignment._repair_batches(payload)


def test_repair_preserves_small_request_and_counts_planning_envelope():
    import pytest
    payload = {"misaligned_acceptance_ids": ["a"], "acceptances": [
        {"acceptance_id": "a", "obligation_ids": ["o"]}],
        "obligations": [{"obligation_id": "o"}], "failure_intents": [], "v4_repairs": []}
    assert alignment._repair_batches(payload) == [payload]
    with pytest.raises(ValueError, match="exceeds"):
        alignment._repair_batches({**payload, "planning_source_observations": {"text": "x"*400}}, limit=450)


def _v3_payload(oid: str) -> dict:
    return {
        "acceptances": [{
            "obligation_ids": [oid],
            "source_refs": ["req.md#FR-1"],
            "given": "a duplicate claim",
            "when": "the claim is evaluated",
            "then": "duplicate is returned",
            "oracle": {"observable": "claim result", "expected": "duplicate", "forbidden": ["accepted"]},
            "assertion_ids": ["ASSERT-DUPLICATE"],
        }],
        "failure_intents": [{
            "obligation_ids": [oid],
            "failure_family": "expected-red",
            "selector_intent": "tests/test_ledger.py",
            "expected_outcome": "fail",
            "failure_id": "DUPLICATE-RED",
        }],
        "slice_hints": [{
            "obligation_ids": [oid],
            "production_owners": ["src/ledger.py"],
            "verification_lane": "unit",
            "behavior_change": "reject duplicate claims",
            "affected_subjects": ["ledger"],
            "state_transition": "active->active",
            "rollback_scope": {"production_paths": ["src/ledger.py"], "state_or_schema_compatibility": "compatible"},
            "allowed_write_paths": ["src/ledger.py"],
            "execution_snapshot_paths": ["tests/test_ledger.py"],
            "planned_new_files": ["tests/test_ledger.py"],
            "terminal_predicate": "all assertions pass",
            "forbidden_paths": [],
            "validation_commands": [[sys.executable, "-m", "pytest", "tests/test_ledger.py", "-q"]],
        }],
    }


def _v3_inline_repair_payload(oid: str) -> dict:
    payload = _v3_payload(oid)
    return {
        "obligation_contracts": {
            oid: {
                "acceptance": payload["acceptances"][0],
                "failure_intents": payload["failure_intents"],
                "slice_hint": payload["slice_hints"][0],
            }
        }
    }


def test_unknown_v3_obligation_routes_through_existing_single_repair(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ledger.py").write_text("VALUE = 1\n", encoding="utf-8")
    obligations = [{
        "obligation_id": "O-1",
        "source_refs": ["req.md#FR-1"],
        "subject": "ledger",
        "requirement_type": "Product",
        "obligation_kind": "behavior",
        "status": "active",
    }]
    repaired = _v3_payload("O-1")
    result = gate.normative_invoke_worker(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        stage="v3",
        payload={"obligations": obligations},
        prompt="Compile Acceptance contracts.",
        worker_cache={
            "v3": _v3_payload("O-UNKNOWN"),
            "v3-schema-repair": _v3_inline_repair_payload("O-1"),
        },
    )
    assert result == repaired


def _acceptance() -> dict:
    item = {
        "obligation_ids": ["O-1"],
        "source_refs": ["req.md#FR-1"],
        "given": "a request",
        "when": "processed",
        "then": "a result exists",
        "oracle": {"observable": "result", "expected": "ok", "forbidden": ["error"]},
        "assertion_ids": ["ASSERT-OLD"],
        "red_intent_ids": [],
    }
    item["acceptance_id"] = gate.sc._stable_acceptance_id(item)
    return item


def _failure(aid: str) -> dict:
    item = {
        "acceptance_ids": [aid],
        "failure_id": "CLAIM-RED",
        "failure_family": "expected-red",
        "selector_intent": "tests/test_ledger.py",
        "expected_outcome": "fail",
    }
    item["failure_intent_id"] = gate.sc._stable_failure_intent_id(item)
    return item


def test_v4_misaligned_acceptance_gets_bounded_repair_and_independent_recheck(monkeypatch, tmp_path: Path) -> None:
    obligations = [{
        "obligation_id": "O-1",
        "status": "active",
        "subject": "ledger",
        "source_refs": ["req.md#FR-1"],
    }]
    acceptance = _acceptance()
    failure = _failure(acceptance["acceptance_id"])
    acceptance["red_intent_ids"] = [failure["failure_intent_id"]]
    acceptances = [acceptance]
    failures = [failure]
    old_aid = acceptance["acceptance_id"]
    old_binding = (list(acceptance["obligation_ids"]), list(acceptance["source_refs"]))

    monkeypatch.setattr(
        alignment,
        "_BASE_SEMANTIC_ALIGN",
        lambda **_kwargs: {
            "valid": False,
            "findings": [f"v4:misaligned-acceptance:{old_aid}"],
            "worker": {
                "covered_obligation_ids": ["O-1"],
                "missing_obligation_ids": [],
                "invented_obligation_ids": [],
                "misaligned_acceptance_ids": [old_aid],
                "oracle_alignment": {},
                "repairs": ["make the observable and assertion discriminate the bound behavior"],
            },
        },
    )

    calls: list[str] = []

    def fake_worker(**kwargs):
        stage = kwargs["stage"]
        calls.append(stage)
        if stage == "v4-acceptance-repair":
            return {
                "acceptance_repairs": [{
                    "acceptance_id": old_aid,
                    "given": "the ledger has no active claim for the key",
                    "when": "the key is claimed",
                    "then": "the claim is accepted and becomes active",
                    "oracle": {
                        "observable": "claim result and active state",
                        "expected": "accepted with one active claim",
                        "forbidden": ["duplicate active claims", "no active claim"],
                    },
                    "assertion_ids": ["ASSERT-CLAIM-ACCEPTED", "ASSERT-ACTIVE-ONCE"],
                }]
            }
        if stage == "v4-recheck":
            current_aid = kwargs["payload"]["acceptances"][0]["acceptance_id"]
            return {
                "covered_obligation_ids": ["O-1"],
                "missing_obligation_ids": [],
                "invented_obligation_ids": [],
                "misaligned_acceptance_ids": [],
                "oracle_alignment": {current_aid: "aligned"},
                "repairs": [],
            }
        raise AssertionError(stage)

    monkeypatch.setattr(gate.sc, "invoke_worker", fake_worker)
    result = alignment.semantic_align_with_bounded_repair(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
        obligations=obligations,
        acceptances=acceptances,
        failures=failures,
        worker_cache=None,
    )

    assert result["valid"] is True
    assert result["repair_attempted"] is True
    assert calls == ["v4-acceptance-repair", "v4-recheck"]
    assert (acceptances[0]["obligation_ids"], acceptances[0]["source_refs"]) == old_binding
    assert acceptances[0]["acceptance_id"] != old_aid
    assert failures[0]["acceptance_ids"] == [acceptances[0]["acceptance_id"]]
    assert acceptances[0]["red_intent_ids"] == [failures[0]["failure_intent_id"]]


def test_v4_missing_semantics_never_invokes_acceptance_repair(monkeypatch, tmp_path: Path) -> None:
    obligations = [{"obligation_id": "O-1", "status": "active", "subject": "ledger", "source_refs": ["req.md#FR-1"]}]
    acceptance = _acceptance()
    failure = _failure(acceptance["acceptance_id"])
    acceptance["red_intent_ids"] = [failure["failure_intent_id"]]

    monkeypatch.setattr(
        alignment,
        "_BASE_SEMANTIC_ALIGN",
        lambda **_kwargs: {
            "valid": False,
            "findings": ["v4:missing:O-1", f"v4:misaligned-acceptance:{acceptance['acceptance_id']}"],
            "worker": {},
        },
    )
    monkeypatch.setattr(gate.sc, "invoke_worker", lambda **_kwargs: (_ for _ in ()).throw(AssertionError("repair must not run")))

    result = alignment.semantic_align_with_bounded_repair(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
        obligations=obligations,
        acceptances=[acceptance],
        failures=[failure],
        worker_cache=None,
    )
    assert result["valid"] is False
    assert "v4:missing:O-1" in result["findings"]


def test_v4_isolated_missing_bound_to_misaligned_acceptance_gets_repaired(monkeypatch, tmp_path: Path) -> None:
    obligations = [{"obligation_id": "O-1", "status": "active", "subject": "ledger", "source_refs": ["req.md#FR-1"]}]
    acceptance = _acceptance()
    failure = _failure(acceptance["acceptance_id"])
    acceptance["red_intent_ids"] = [failure["failure_intent_id"]]
    old_aid = acceptance["acceptance_id"]

    monkeypatch.setattr(
        alignment,
        "_BASE_SEMANTIC_ALIGN",
        lambda **_kwargs: {
            "valid": False,
            "findings": [
                "v4:active-not-covered:O-1",
                "v4:missing:O-1",
                f"v4:misaligned-acceptance:{old_aid}",
            ],
            "worker": {
                "covered_obligation_ids": [],
                "missing_obligation_ids": ["O-1"],
                "invented_obligation_ids": [],
                "misaligned_acceptance_ids": [old_aid],
                "oracle_alignment": {},
                "repairs": ["make the Acceptance describe the bound ledger behavior"],
            },
        },
    )

    def worker(**kwargs):
        if kwargs["stage"] == "v4-acceptance-repair":
            return {"acceptance_repairs": [{
                "acceptance_id": old_aid,
                "given": "the ledger has no active claim for the key",
                "when": "the key is claimed",
                "then": "the claim is accepted within the declared ledger boundary",
                "oracle": {"observable": "claim result", "expected": "accepted", "forbidden": ["error"]},
                "assertion_ids": ["ASSERT-CLAIM-BOUNDARY"],
            }]}
        if kwargs["stage"] == "v4-recheck":
            repaired_aid = kwargs["payload"]["acceptances"][0]["acceptance_id"]
            return {
                "covered_obligation_ids": ["O-1"],
                "missing_obligation_ids": [],
                "invented_obligation_ids": [],
                "misaligned_acceptance_ids": [],
                "oracle_alignment": {repaired_aid: "aligned"},
                "repairs": [],
            }
        raise AssertionError(kwargs["stage"])

    monkeypatch.setattr(gate.sc, "invoke_worker", worker)
    result = alignment.semantic_align_with_bounded_repair(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
        obligations=obligations,
        acceptances=[acceptance],
        failures=[failure],
        worker_cache=None,
    )
    assert result["valid"] is True
    assert result["repair_attempted"] is True


def test_v4_permits_one_follow_up_repair_only_for_the_same_isolated_closure(monkeypatch, tmp_path: Path) -> None:
    obligations = [{"obligation_id": "O-1", "status": "active", "subject": "ledger", "source_refs": ["req.md#FR-1"]}]
    acceptance = _acceptance()
    failure = _failure(acceptance["acceptance_id"])
    acceptance["red_intent_ids"] = [failure["failure_intent_id"]]
    old_aid = acceptance["acceptance_id"]
    calls: list[str] = []

    monkeypatch.setattr(
        alignment,
        "_BASE_SEMANTIC_ALIGN",
        lambda **_kwargs: {
            "valid": False,
            "findings": ["v4:active-not-covered:O-1", "v4:missing:O-1", f"v4:misaligned-acceptance:{old_aid}"],
            "worker": {
                "covered_obligation_ids": [], "missing_obligation_ids": ["O-1"],
                "invented_obligation_ids": [], "misaligned_acceptance_ids": [old_aid],
                "oracle_alignment": {}, "repairs": ["make the Acceptance precise"],
            },
        },
    )

    def worker(**kwargs):
        stage = kwargs["stage"]
        calls.append(stage)
        current_aid = kwargs["payload"]["acceptances"][0]["acceptance_id"]
        if stage == "v4-acceptance-repair":
            return {"acceptance_repairs": [{
                "acceptance_id": current_aid,
                "given": "the ledger has no active claim", "when": "the key is claimed",
                "then": "the claim is accepted exactly once",
                "oracle": {"observable": "claim result", "expected": "accepted once", "forbidden": ["duplicate", "error"]},
                "assertion_ids": [f"ASSERT-ROUND-{calls.count(stage)}"],
            }]}
        if stage == "v4-recheck" and calls.count(stage) == 1:
            return {
                "covered_obligation_ids": [], "missing_obligation_ids": ["O-1"],
                "invented_obligation_ids": [], "misaligned_acceptance_ids": [current_aid],
                "oracle_alignment": {}, "repairs": ["make the observable discriminate the result"],
            }
        if stage == "v4-recheck":
            return {
                "covered_obligation_ids": ["O-1"], "missing_obligation_ids": [],
                "invented_obligation_ids": [], "misaligned_acceptance_ids": [],
                "oracle_alignment": {current_aid: "aligned"}, "repairs": [],
            }
        raise AssertionError(stage)

    monkeypatch.setattr(gate.sc, "invoke_worker", worker)
    result = alignment.semantic_align_with_bounded_repair(
        root=tmp_path, out_dir=tmp_path / "plan",
        source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
        obligations=obligations, acceptances=[acceptance], failures=[failure], worker_cache=None,
    )
    assert result["valid"] is True
    assert result["repair_attempted"] is True
    assert result["repair_passes"] == 2
    assert calls == ["v4-acceptance-repair", "v4-recheck", "v4-acceptance-repair", "v4-recheck"]


def test_v4_allows_a_final_closed_repair_after_rechecks_expand_pure_misalignment(monkeypatch, tmp_path: Path) -> None:
    obligations = [{"obligation_id": "O-1", "status": "active", "subject": "ledger", "source_refs": ["req.md#FR-1"]}]
    acceptance = _acceptance()
    failure = _failure(acceptance["acceptance_id"])
    acceptance["red_intent_ids"] = [failure["failure_intent_id"]]
    calls: list[str] = []

    monkeypatch.setattr(
        alignment, "_BASE_SEMANTIC_ALIGN", lambda **_kwargs: {
            "valid": False,
            "findings": [f"v4:misaligned-acceptance:{acceptance['acceptance_id']}"],
            "worker": {
                "covered_obligation_ids": ["O-1"], "missing_obligation_ids": [],
                "invented_obligation_ids": [], "misaligned_acceptance_ids": [acceptance["acceptance_id"]],
                "oracle_alignment": {}, "repairs": ["narrow the oracle"],
            },
        },
    )

    def worker(**kwargs):
        stage = kwargs["stage"]
        calls.append(stage)
        current = kwargs["payload"]["acceptances"][0]["acceptance_id"]
        if stage == "v4-acceptance-repair":
            return {"acceptance_repairs": [{
                "acceptance_id": current, "given": "a ledger is available", "when": "a claim is checked",
                "then": "the claim result is observed", "oracle": {"observable": "claim result", "expected": "observed", "forbidden": ["substitute"]},
                "assertion_ids": [f"ASSERT-{calls.count(stage)}"],
            }]}
        if stage == "v4-recheck" and calls.count(stage) < 3:
            return {
                "covered_obligation_ids": ["O-1"], "missing_obligation_ids": [],
                "invented_obligation_ids": [], "misaligned_acceptance_ids": [current],
                "oracle_alignment": {}, "repairs": ["narrow the oracle again"],
            }
        if stage == "v4-recheck":
            return {
                "covered_obligation_ids": ["O-1"], "missing_obligation_ids": [],
                "invented_obligation_ids": [], "misaligned_acceptance_ids": [],
                "oracle_alignment": {current: "aligned"}, "repairs": [],
            }
        raise AssertionError(stage)

    monkeypatch.setattr(gate.sc, "invoke_worker", worker)
    result = alignment.semantic_align_with_bounded_repair(
        root=tmp_path, out_dir=tmp_path / "plan", source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
        obligations=obligations, acceptances=[acceptance], failures=[failure], worker_cache=None,
    )
    assert result["valid"] is True
    assert result["repair_passes"] == 3
    assert calls == ["v4-acceptance-repair", "v4-recheck"] * 3


def test_v4_explicit_approval_adds_exactly_one_three_repair_cycle(monkeypatch, tmp_path: Path) -> None:
    alignment.configure_approved_v4_repair_cycles(1)
    assert alignment._maximum_closed_v4_repair_passes() == 6
    alignment.configure_approved_v4_repair_cycles(0)
    assert alignment._maximum_closed_v4_repair_passes() == 3


def test_v4_repair_targets_use_only_actual_acceptance_for_a_missing_obligation() -> None:
    acceptances = [
        {"acceptance_id": "A-BOUND", "obligation_ids": ["O-MISSING"]},
        {"acceptance_id": "A-REPORTED", "obligation_ids": ["O-OTHER"]},
    ]
    raw = {
        "missing_obligation_ids": ["O-MISSING"],
        # The worker may correctly identify a wording defect yet incorrectly
        # associate it with the missing obligation. The compiler owns IDs.
        "misaligned_acceptance_ids": ["A-REPORTED"],
    }
    assert alignment._repair_targets(raw, acceptances) == {"A-BOUND"}


def test_v4_repair_targets_drop_a_stale_worker_acceptance_id() -> None:
    acceptances = [{"acceptance_id": "A-BOUND", "obligation_ids": ["O-MISSING"]}]
    raw = {
        "missing_obligation_ids": ["O-MISSING"],
        "misaligned_acceptance_ids": ["A-STALE"],
    }
    assert alignment._repair_targets(raw, acceptances) == {"A-BOUND"}


def test_v4_repair_targets_include_compiler_uncovered_obligation_closure() -> None:
    acceptances = [
        {"acceptance_id": "A-MISSING", "obligation_ids": ["O-MISSING"]},
        {"acceptance_id": "A-UNCOVERED", "obligation_ids": ["O-UNCOVERED"]},
    ]
    raw = {"missing_obligation_ids": ["O-MISSING"], "misaligned_acceptance_ids": []}
    assert alignment._repair_targets(
        raw, acceptances, findings=["v4:active-not-covered:O-MISSING,O-UNCOVERED"]
    ) == {"A-MISSING", "A-UNCOVERED"}


def test_v4_does_not_treat_frozen_red_or_assertion_binding_as_wording_repair() -> None:
    assert alignment._requires_frozen_execution_binding_change({
        "repairs": [{"action": "Bind assertions and at least one RED intent to the lifecycle request."}],
    })
    assert alignment._requires_frozen_execution_binding_change({
        "repairs": [{"repair": "Replace the foreign assertion bindings with current assertion IDs."}],
    })
    assert not alignment._requires_frozen_execution_binding_change({
        "repairs": [{"repair": "Make the observable distinguish rejection from acceptance."}],
    })


def test_v4_source_chunk_retries_only_its_stale_acceptance_scope(monkeypatch, tmp_path: Path) -> None:
    payload = {"acceptances": [{"acceptance_id": "A-CURRENT"}]}
    stage = "v4-source-chunk-09"
    cache_path = tmp_path / ".compiler-cache" / gate.sc._worker_cache_key(stage, payload)
    cache_path.parent.mkdir(parents=True)
    cache_path.write_text("{}", encoding="utf-8")
    calls = []

    def worker(**kwargs):
        calls.append(kwargs["worker_cache"])
        if len(calls) == 1:
            return {
                "covered_obligation_ids": ["O-1"], "missing_obligation_ids": [],
                "misaligned_acceptance_ids": ["A-HISTORICAL"],
            }
        return {
            "covered_obligation_ids": ["O-1"], "missing_obligation_ids": [],
            "misaligned_acceptance_ids": [],
        }

    monkeypatch.setattr(gate.sc, "invoke_worker", worker)
    result = alignment._invoke_v4_source_chunk(
        root=tmp_path, out_dir=tmp_path, stage=stage, payload=payload, prompt="test",
        worker_cache={stage: {"unused": True}}, obligation_ids={"O-1"}, acceptance_ids={"A-CURRENT"},
        acceptance_obligations={"A-CURRENT": {"O-1"}},
    )

    assert result["misaligned_acceptance_ids"] == []
    assert calls == [{stage: {"unused": True}}, None]
    assert not cache_path.exists()
    assert list(cache_path.parent.glob(cache_path.name + ".stale-v4-source-scope*"))


def test_v4_source_chunk_retries_when_missing_obligation_omits_its_bound_acceptance(monkeypatch, tmp_path: Path) -> None:
    payload = {"acceptances": [{"acceptance_id": "A-BOUND"}, {"acceptance_id": "A-OTHER"}]}
    stage = "v4-source-chunk-09"
    cache_path = tmp_path / ".compiler-cache" / gate.sc._worker_cache_key(stage, payload)
    cache_path.parent.mkdir(parents=True)
    cache_path.write_text("{}", encoding="utf-8")
    calls = []

    def worker(**kwargs):
        calls.append(kwargs["worker_cache"])
        if len(calls) == 1:
            return {
                "covered_obligation_ids": [], "missing_obligation_ids": ["O-MISSING"],
                "misaligned_acceptance_ids": ["A-OTHER"],
            }
        return {
            "covered_obligation_ids": [], "missing_obligation_ids": ["O-MISSING"],
            "misaligned_acceptance_ids": ["A-BOUND"],
        }

    monkeypatch.setattr(gate.sc, "invoke_worker", worker)
    result = alignment._invoke_v4_source_chunk(
        root=tmp_path, out_dir=tmp_path, stage=stage, payload=payload, prompt="test",
        worker_cache={stage: {"unused": True}}, obligation_ids={"O-MISSING"},
        acceptance_ids={"A-BOUND", "A-OTHER"},
        acceptance_obligations={"A-BOUND": {"O-MISSING"}, "A-OTHER": {"O-OTHER"}},
    )

    assert result["misaligned_acceptance_ids"] == ["A-BOUND"]
    assert calls == [{stage: {"unused": True}}, None]
    assert list(cache_path.parent.glob(cache_path.name + ".stale-v4-source-scope*"))
