"""ADR-0041: exact frozen contracts do not depend on worker-authored group joins.

These are synthetic reproduction fixtures, not the uncollected live output.
"""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import semantic_feasibility_patch  # noqa: F401
import semantic_compiler_gate as gate
import semantic_worker_v3_group_repair_patch as grouped
import semantic_worker_v3_total_coverage_patch as total
from test_ch456_v3_total_coverage_and_slice_cohesion import _obligation, _raw_group


def _inline(count=2):
    contracts = {}
    for number in range(count):
        oid = f"O-{number:03d}"
        raw = _raw_group([oid])
        del raw["obligation_ids"], raw["slice_hint"]["obligation_ids"]
        raw["acceptance"]["oracle"]["observable"] = f"observable {oid}"
        raw["acceptance"]["assertion_ids"] = [f"ASSERT-{oid}"]
        raw["failure_intents"][0]["failure_id"] = f"FAIL-{oid}"
        contracts[oid] = raw
    return {"obligation_contracts": contracts}


def _refs(raw):
    return {oid: ["req.md#FR-1"] for oid in raw["obligation_contracts"]}


def test_inline_schema_requires_proof_and_context_without_reference_targets():
    obligations = [_obligation(oid) for oid in _refs(_inline(37))]
    schema = grouped._group_schema({"input": {"obligations": obligations}})
    assert set(schema["properties"]) == set(schema["required"]) == {"obligation_contracts"}
    contracts = schema["properties"]["obligation_contracts"]
    assert set(contracts["properties"]) == set(contracts["required"]) == set(_refs(_inline(37)))
    assert contracts["additionalProperties"] is False
    for contract in contracts["properties"].values():
        assert set(contract["properties"]) == set(contract["required"]) == {
            "acceptance", "failure_intents", "slice_hint"}
        assert contract["additionalProperties"] is False


def test_complete_prior_candidate_is_reused_before_chunk_recomposition(tmp_path, monkeypatch):
    raw = _inline()
    payload = {"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}}
    cache_dir = tmp_path / ".compiler-cache"
    cache_dir.mkdir()
    prior = cache_dir / f"{grouped._GROUP_STAGE}-prior.json"
    prior.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(grouped.sc, "_v3_cache_requires_contract_refresh", lambda *_args: False)

    recovered = grouped._reusable_prior_complete_contracts(
        root=tmp_path, cache_dir=cache_dir, payload=payload, ids=sorted(_refs(raw)),
    )

    assert recovered == raw


def test_forced_semantic_repair_does_not_reuse_prior_contract(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend

    raw = _inline(1)
    oid = "O-000"
    payload = {
        "_force_semantic_repair": True,
        "input": {"obligations": [_obligation(oid)]},
    }
    prior = deepcopy(raw["obligation_contracts"][oid])
    prior["acceptance"]["oracle"]["observable"] = "stale peer oracle"
    prior["acceptance"]["assertion_ids"] = ["ASSERT-STALE"]
    recovered = []
    calls = []

    def prior_contracts(**kwargs):
        recovered.append(kwargs["ids"])
        return {oid: prior}

    def fake_exec(**kwargs):
        calls.append(kwargs)
        fresh = deepcopy(raw)
        fresh["obligation_contracts"][oid]["acceptance"]["oracle"]["observable"] = "fresh obligation oracle"
        fresh["obligation_contracts"][oid]["acceptance"]["assertion_ids"] = ["ASSERT-FRESH"]
        kwargs["output_last_message"].write_text(json.dumps(fresh), encoding="utf-8")
        return 0, "OK", []

    monkeypatch.setattr(grouped, "_reusable_prior_contracts", prior_contracts)
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)

    result = grouped._live_group_repair_one(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        prompt="Repair.",
        payload=payload,
    )

    assert recovered == []
    assert len(calls) == 1
    assert result["acceptances"][0]["oracle"]["observable"] == "fresh obligation oracle"


def test_37_inline_contracts_compile_once_and_keep_one_cohesive_slice(tmp_path, monkeypatch):
    raw = _inline(37)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/ledger.py").write_text("VALUE = 0\n", encoding="utf-8")
    obligations = [_obligation(oid) for oid in _refs(raw)]
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    monkeypatch.setattr(_llm_backend, "run_llm_exec", lambda **kw: pytest.fail("unexpected live call"))
    acceptances, failures, hints = gate.sc.compile_acceptances(
        root=tmp_path, out_dir=tmp_path / "plan", obligations=obligations,
        worker_cache={"v3": {"acceptances": []}, "v3-schema-repair": raw})
    assert len(acceptances) == len(failures) == len(hints) == 37
    assert {a["obligation_ids"][0] for a in acceptances} == set(_refs(raw))
    assert len({a["oracle"]["observable"] for a in acceptances}) == 37
    edges = gate.sc.exact_cover(obligations, acceptances, failures)
    assert {e["acceptance_id"] for e in edges} == {a["acceptance_id"] for a in acceptances}
    slices, _ = gate.sc.partition_slices(obligations, acceptances, failures, hints)
    assert len(slices) == 1 and len(slices[0]["acceptance_ids"]) == 37
    receipts = [json.loads(p.read_text(encoding="utf-8")) for p in
                (tmp_path / "plan/.compiler-work/worker-receipts").glob("*.json")]
    assert len(receipts) == 1 and receipts[0]["schema_repair_attempted"] is True


def test_aggregated_group_result_grounds_legacy_restore_owner(tmp_path):
    """ADR-0041: retain canonical paths through explicit source-bound task data."""
    import task_bindings
    owner = "PhaseA.Platform/Workspaces/RestoreService.cs"
    test = "PhaseA.Platform.Tests/PhaseB/Repair/RestoreBoundaryTests.cs"
    for path in [owner, test]:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("class Fixture {}\n", encoding="utf-8")
    text = f"# FR-1\nUse `{owner}` and `{test}` for this fixture.\n"
    req = tmp_path / "req.md"
    req.write_text(text, encoding="utf-8")
    source = {"entries": [{"source_ref": "req.md#FR-1", "source_text": text,
        "repository_relative_source_path": "req.md", "source_sha256": task_bindings._hash(req.read_bytes()),
        "text_sha256": task_bindings._hash(text.encode("utf-8"))}], "companions": []}
    source["sha256"] = task_bindings._hash(json.dumps(source, sort_keys=True).encode("utf-8"))
    data = {"schema": "vdd.task-bindings.v1", "version": "explicit-legacy-path-fixture-v1", "authorizes": [],
        "requirements": {"path": "req.md", "sha256": task_bindings._hash(req.read_bytes())},
        "source_index_sha256": source["sha256"], "predecessor": None,
        "rules": [{"source_ref": "req.md#FR-1", "text_sha256": source["entries"][0]["text_sha256"],
            "path_replacements": {"PhaseA.Platform/Services/RestoreService.cs": owner,
                "PhaseA.Platform.Tests/Repair/RestoreBoundaryTests.cs": test}, "planned_paths": []}]}
    config = tmp_path / "binding.json"
    config.write_text(json.dumps(data), encoding="utf-8")
    selected = task_bindings.load(tmp_path, req, config, source)
    oid = "O-restore"
    payload = {"input": {"obligations": [{"obligation_id": oid, "source_refs": ["req.md#FR-1"]}],
                         "source_contracts": [{"source_ref": "req.md#FR-1", "source_text": text}]}}
    value = {"slice_hints": [{"obligation_ids": [oid],
        "production_owners": ["PhaseA.Platform/Services/RestoreService.cs"],
        "execution_snapshot_paths": ["PhaseA.Platform.Tests/Repair/RestoreBoundaryTests.cs"],
        "planned_new_files": []}]}
    original = deepcopy(value)
    with task_bindings.session(tmp_path, selected):
        grounded = grouped._ground_group_result(tmp_path, payload, value)
    hint = grounded["slice_hints"][0]
    assert hint["production_owners"] == [owner]
    assert hint["execution_snapshot_paths"] == [test, "binding.json", "req.md"]
    assert hint.get("allowed_write_paths", []) == []
    assert value == original
    assert task_bindings.description() is None


@pytest.mark.parametrize("mutation", ["missing", "extra", "no-context", "mixed-format", "null"])
def test_inline_invalid_domain_or_context_fails_before_projection(mutation):
    raw = _inline()
    refs = _refs(raw)
    if mutation == "missing":
        del raw["obligation_contracts"]["O-001"]
    elif mutation == "extra":
        raw["obligation_contracts"]["O-extra"] = deepcopy(raw["obligation_contracts"]["O-000"])
    elif mutation == "no-context":
        del raw["obligation_contracts"]["O-001"]["slice_hint"]
    elif mutation == "mixed-format":
        raw["obligation_group_assignments"] = {"O-000": "not-returned"}
    else:
        raw["obligation_contracts"] = None
    with pytest.raises(ValueError, match="V3 inline repair"):
        grouped._project(raw, refs_by_oid=refs)


def test_inline_contract_does_not_guess_missing_owner_from_other_context(tmp_path):
    raw = _inline()
    (tmp_path / "src").mkdir()
    (tmp_path / "src/ledger.py").write_text("VALUE = 0\n", encoding="utf-8")
    raw["obligation_contracts"]["O-001"]["slice_hint"]["production_owners"] = ["missing.py"]
    raw["obligation_contracts"]["O-001"]["slice_hint"]["rollback_scope"]["production_paths"] = ["missing.py"]
    with pytest.raises(ValueError, match="no-real-production-entry"):
        gate.normative_invoke_worker(
            root=tmp_path, out_dir=tmp_path / "plan", stage="v3",
            payload={"obligations": [_obligation(oid) for oid in _refs(raw)]}, prompt="Compile.",
            worker_cache={"v3": {"acceptances": []}, "v3-schema-repair": raw})


def test_inline_cloned_oracles_still_fail_domain_validation(tmp_path):
    raw = _inline()
    raw["obligation_contracts"]["O-001"]["acceptance"] = deepcopy(raw["obligation_contracts"]["O-000"]["acceptance"])
    with pytest.raises(ValueError, match="cloned-oracle-across-obligations"):
        grouped.group_repair_transport(
            root=tmp_path, out_dir=tmp_path / "plan", stage="v3-schema-repair", prompt="Repair.",
            payload={"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}},
            worker_cache={"v3-schema-repair": raw})


def test_missing_only_completion_consumes_inline_contract_without_rewriting_existing(tmp_path):
    raw = _inline()
    initial_raw = {"obligation_contracts": {"O-000": raw["obligation_contracts"]["O-000"]}}
    missing_raw = {"obligation_contracts": {"O-001": raw["obligation_contracts"]["O-001"]}}
    initial = grouped._project(initial_raw)
    result = total.complete_total_coverage(
        root=tmp_path, out_dir=tmp_path / "plan", stage="v3",
        payload={"obligations": [_obligation(oid) for oid in _refs(raw)]}, value=initial,
        worker_cache={"v3-coverage-completion": missing_raw})
    assert len(result["acceptances"]) == 2
    assert result["acceptances"][0] == initial["acceptances"][0]
    assert result["acceptances"][1]["obligation_ids"] == ["O-001"]


def test_live_transport_uses_inline_schema_then_reuses_cache_without_backend(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    raw = _inline(1)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/ledger.py").write_text("class Ledger: pass\n", encoding="utf-8")
    calls = []
    def fake_exec(**kwargs):
        calls.append(kwargs)
        schema_arg = kwargs["codex_extra_args"].index("--output-schema") + 1
        schema = json.loads(Path(kwargs["codex_extra_args"][schema_arg]).read_text(encoding="utf-8"))
        assert set(schema["properties"]) == {"obligation_contracts"}
        assert "Each value must reference one returned group_id" not in kwargs["prompt"]
        kwargs["output_last_message"].write_text(json.dumps(raw), encoding="utf-8")
        return 0, "OK", []
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    args = dict(root=tmp_path, out_dir=tmp_path / "plan", prompt="Repair.",
                payload={"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}})
    first = grouped._live_group_repair(**args)
    second = grouped._live_group_repair(**args)
    assert first == second == grouped._project(raw, refs_by_oid=_refs(raw))
    assert len(calls) == 1


def test_live_transport_chunks_large_exact_domain_without_losing_contracts(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    raw = _inline(grouped._MAX_CONTRACTS_PER_WORKER + 1)
    calls = []

    def fake_exec(**kwargs):
        calls.append(kwargs)
        schema_arg = kwargs["codex_extra_args"].index("--output-schema") + 1
        schema = json.loads(Path(kwargs["codex_extra_args"][schema_arg]).read_text(encoding="utf-8"))
        ids = schema["properties"]["obligation_contracts"]["required"]
        assert 0 < len(ids) <= grouped._MAX_CONTRACTS_PER_WORKER
        assert "CHUNK BINDING" in kwargs["prompt"]
        subset = {oid: raw["obligation_contracts"][oid] for oid in ids}
        kwargs["output_last_message"].write_text(
            json.dumps({"obligation_contracts": subset}), encoding="utf-8")
        return 0, "OK", []

    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    args = dict(root=tmp_path, out_dir=tmp_path / "plan", prompt="Repair.",
                payload={"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}})
    result = grouped._live_group_repair(**args)
    assert result == grouped._project(raw, refs_by_oid=_refs(raw))
    assert len(calls) == 2


def test_resume_recomposes_parent_chunk_from_successful_child_caches(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    raw = _inline(grouped._MAX_CONTRACTS_PER_WORKER)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/ledger.py").write_text("class Ledger: pass\n", encoding="utf-8")
    calls = []

    def fake_exec(**kwargs):
        calls.append(kwargs)
        schema_arg = kwargs["codex_extra_args"].index("--output-schema") + 1
        schema = json.loads(Path(kwargs["codex_extra_args"][schema_arg]).read_text(encoding="utf-8"))
        ids = schema["properties"]["obligation_contracts"]["required"]
        assert len(ids) == 1, "resume must reuse successful exact child contracts"
        kwargs["output_last_message"].write_text(
            json.dumps({"obligation_contracts": {ids[0]: raw["obligation_contracts"][ids[0]]}}), encoding="utf-8")
        return 0, "OK", []

    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    args = dict(root=tmp_path, out_dir=tmp_path / "plan", prompt="Repair.",
                payload={"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}})
    # Establish successful exact child caches without timeout-driven fan-out.
    for oid in _refs(raw):
        grouped._live_group_repair(**{**args, "payload": {"input": {"obligations": [_obligation(oid)]}}})
    assert grouped._live_group_repair(**args) == grouped._project(raw, refs_by_oid=_refs(raw))
    for path in (tmp_path / "plan/.compiler-cache").glob(f"{grouped._GROUP_STAGE}-*.json"):
        if "chunk-" not in path.name:
            path.unlink()
    prior_call_count = len(calls)
    assert grouped._live_group_repair(**args) == grouped._project(raw, refs_by_oid=_refs(raw))
    assert len(calls) == prior_call_count


@pytest.mark.parametrize("overlapping_id", [False, True, "changed-source"])
def test_unrelated_chunk_cache_is_not_a_response_to_current_request(tmp_path, monkeypatch, overlapping_id):
    """ADR-0041: historical chunks cannot block or supply an unrelated request."""
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend

    raw = _inline(1)
    historical = _inline(2)
    if not overlapping_id:
        del historical["obligation_contracts"]["O-000"]
    else:
        historical["obligation_contracts"]["O-000"]["acceptance"]["oracle"]["observable"] = "stale unrelated oracle"
    if overlapping_id == "changed-source":
        del historical["obligation_contracts"]["O-001"]
    cache_dir = tmp_path / "plan/.compiler-cache"
    cache_dir.mkdir(parents=True)
    historical_payload = {"input": {"obligations": [
        _obligation(oid) for oid in historical["obligation_contracts"]
    ]}}
    if overlapping_id == "changed-source":
        historical_payload["input"]["obligations"][0]["subject"] = "Historical subject"
    historical_path = cache_dir / grouped.sc._worker_cache_key(
        f"{grouped._GROUP_STAGE}-chunk-01", historical_payload)
    historical_text = json.dumps(historical)
    historical_path.write_text(historical_text, encoding="utf-8")
    calls = []

    def fake_exec(**kwargs):
        calls.append(kwargs)
        kwargs["output_last_message"].write_text(json.dumps(raw), encoding="utf-8")
        return 0, "OK", []

    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    result = grouped._live_group_repair(
        root=tmp_path, out_dir=tmp_path / "plan", prompt="Repair.",
        payload={"input": {"obligations": [_obligation("O-000")]}},
    )
    assert result == grouped._project(raw, refs_by_oid=_refs(raw))
    assert len(calls) == 1
    assert historical_path.read_text(encoding="utf-8") == historical_text


def test_historical_dangling_assignments_still_fail_closed():
    # Same failure class reported by the user; no invented copy of their raw output.
    raw = _inline(38)
    contracts = deepcopy(raw["obligation_contracts"])
    hint = contracts["O-000"]["slice_hint"]
    for contract in contracts.values():
        del contract["slice_hint"]
    legacy = {"groups": [{"group_id": "O-000", "slice_hint": hint}],
              "obligation_contracts": contracts,
              "obligation_group_assignments": {oid: oid for oid in contracts}}
    with pytest.raises(ValueError, match="assignments reference unknown groups"):
        grouped._project(legacy, refs_by_oid=_refs(raw))


def test_current_wire_cannot_fall_back_to_legacy_group_contract():
    with pytest.raises(ValueError, match="requires inline obligation_contracts"):
        grouped._project_current_output({"groups": [_raw_group(["O-000"])]}, {"O-000": ["req.md#FR-1"]})


def test_current_output_accepts_already_projected_composed_transport_result():
    projected = {"acceptances": [], "failure_intents": [], "slice_hints": []}
    assert grouped._project_current_output(projected, {}) == projected


def test_live_repair_chunks_large_frozen_obligation_sets(tmp_path: Path, monkeypatch) -> None:
    obligations = [_obligation(f"O-{index:03d}") for index in range(17)]
    calls: list[list[str]] = []

    def live_chunk(*, root, out_dir, payload, prompt, **_kwargs):
        chunk = grouped._repair_obligations(payload)
        calls.append([item["obligation_id"] for item in chunk])
        contracts = {}
        for item in chunk:
            oid = item["obligation_id"]
            contracts[oid] = _raw_group([oid])
            contracts[oid].pop("obligation_ids", None)
            contracts[oid]["acceptance"]["oracle"]["observable"] = f"observable {oid}"
            contracts[oid]["acceptance"]["assertion_ids"] = [f"ASSERT-{oid}"]
        return grouped._project_current_output(
            {"obligation_contracts": contracts}, grouped._obligation_refs(payload)
        )

    monkeypatch.setattr(grouped, "_MAX_OBLIGATIONS_PER_CALL", 8)
    monkeypatch.setattr(grouped, "_live_group_repair_one", live_chunk)
    combined = grouped._live_group_repair(
        root=tmp_path,
        out_dir=tmp_path,
        payload={"input": {"obligations": obligations}},
        prompt="p",
    )

    assert [len(call) for call in calls] == [8, 8, 1]
    assert len(combined["acceptances"]) == 17


def test_large_v3_call_uses_bounded_transport_before_full_worker(tmp_path: Path, monkeypatch) -> None:
    obligations = [_obligation(f"O-{index:03d}") for index in range(5)]
    projected = {
        "acceptances": [{"obligation_ids": [item["obligation_id"]]} for item in obligations],
        "failure_intents": [{"obligation_ids": [item["obligation_id"]]} for item in obligations],
        "slice_hints": [{"obligation_ids": [item["obligation_id"]]} for item in obligations],
    }
    calls: list[dict] = []

    def bounded(**kwargs):
        calls.append(kwargs["payload"])
        return projected

    monkeypatch.setattr(grouped, "_MAX_OBLIGATIONS_PER_CALL", 4)
    monkeypatch.setattr(grouped, "_live_group_repair", bounded)
    monkeypatch.setattr(grouped.v3_domain, "_domain_findings", lambda *args: [])

    result = grouped.group_repair_transport(
        root=tmp_path,
        out_dir=tmp_path,
        stage="v3",
        payload={"obligations": obligations},
        prompt="compile",
    )

    assert result == projected
    assert calls[0]["original_stage"] == "v3"
    assert calls[0]["input"]["obligations"] == obligations


def test_default_group_size_bounds_schema_without_single_obligation_serialization() -> None:
    assert grouped._MAX_OBLIGATIONS_PER_CALL == 4


def test_live_group_repair_retries_transient_worker_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    raw = _inline(1)
    attempts = []

    def fake_exec(**kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            return 1, "service unavailable: Error code: 503", []
        kwargs["output_last_message"].write_text(json.dumps(raw), encoding="utf-8")
        return 0, "OK", []

    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    result = grouped._live_group_repair(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        prompt="Repair.",
        payload={"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}},
    )
    assert result == grouped._project(raw, refs_by_oid=_refs(raw))
    assert len(attempts) == 2


def test_transient_multi_obligation_group_degrades_to_smaller_exact_groups(tmp_path: Path, monkeypatch) -> None:
    obligations = [_obligation("O-001"), _obligation("O-002")]
    calls: list[tuple[list[str], int | None]] = []

    def fake_one(*, root, out_dir, payload, prompt, max_attempts=None):
        chunk = grouped._repair_obligations(payload)
        ids = [item["obligation_id"] for item in chunk]
        calls.append((ids, max_attempts))
        if len(ids) > 1:
            raise grouped.TransientV3WorkerFailure("timeout")
        raw = {"obligation_contracts": {ids[0]: _raw_group(ids)}}
        raw["obligation_contracts"][ids[0]].pop("obligation_ids", None)
        raw["obligation_contracts"][ids[0]]["acceptance"]["oracle"]["observable"] = f"observable {ids[0]}"
        raw["obligation_contracts"][ids[0]]["acceptance"]["assertion_ids"] = [f"ASSERT-{ids[0]}"]
        return grouped._project_current_output(raw, grouped._obligation_refs(payload))

    monkeypatch.setattr(grouped, "_live_group_repair_one", fake_one)
    result = grouped._live_group_repair(
        root=tmp_path, out_dir=tmp_path, prompt="p",
        payload={"input": {"obligations": obligations}}, max_obligations=2,
    )
    assert [item["obligation_ids"] for item in result["slice_hints"]] == [["O-001"], ["O-002"]]
    assert calls[0] == (["O-001", "O-002"], 2)
    assert [ids for ids, _ in calls[1:]] == [["O-001"], ["O-002"]]
    events = [json.loads(line) for line in
              (tmp_path / ".compiler-work/compiler-progress.jsonl").read_text(encoding="utf-8").splitlines()]
    rejected = [event for event in events if event["event"] == "repair-rejected"]
    assert len(rejected) == 1
    assert rejected[0]["obligation_ids"] == ["O-001", "O-002"]
    assert rejected[0]["reason"] == "timeout"
    assert rejected[0]["error_type"] == "TransientV3WorkerFailure"


def test_group_cache_identity_ignores_discovery_context_and_repair_wrapper() -> None:
    semantic = {"obligations": [_obligation("O-001")], "source_contracts": [{"source_ref": "req.md#1"}]}
    direct = {**semantic, "repository_path_context": {"files": [{"path": "a.cs", "sha256": "one"}]}}
    repaired = {
        "original_stage": "v3",
        "validator_findings": ["path spelling"],
        "input": {**semantic, "repository_path_context": {"files": [{"path": "a.cs", "sha256": "two"}]}},
    }
    direct_identity = grouped.group_cache_identity_payload(direct)
    repaired_identity = grouped.group_cache_identity_payload(repaired)
    assert direct_identity == repaired_identity
    assert direct_identity["projection_contract"] == "vdd-v3-path-grounding-v2"
    assert {
        key: value for key, value in direct_identity.items() if key != "projection_contract"
    } == semantic


def test_group_cache_identity_changes_when_frozen_obligation_changes() -> None:
    first = {"obligations": [_obligation("O-001")]}
    second = {"obligations": [_obligation("O-002")]}
    assert grouped.group_cache_identity_payload(first) != grouped.group_cache_identity_payload(second)



def test_parallel_inline_workers_use_distinct_files_and_keep_phase_scope(tmp_path, monkeypatch):
    """ADR-0041: parallel transport composes with selective inline repair."""
    from threading import Barrier, Lock
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    raw = _inline(2)
    barrier, lock, outputs, schemas = Barrier(2), Lock(), [], []
    owner = "PhaseA.Platform/Workspaces/RestoreService.cs"
    (tmp_path / owner).parent.mkdir(parents=True)
    (tmp_path / owner).write_text("class RestoreService {}\n", encoding="utf-8")
    for contract in raw["obligation_contracts"].values():
        hint = contract["slice_hint"]
        hint["production_owners"] = [owner]
        hint["allowed_write_paths"] = [owner]
    def fake_exec(**kwargs):
        assert "Toolchain-only plan" not in kwargs["prompt"]
        args = kwargs["codex_extra_args"]
        schema_path = Path(args[args.index("--output-schema") + 1])
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        ids = schema["properties"]["obligation_contracts"]["required"]
        with lock:
            outputs.append(kwargs["output_last_message"])
            schemas.append(schema_path)
        barrier.wait(timeout=10)
        kwargs["output_last_message"].write_text(json.dumps({"obligation_contracts": {oid: raw["obligation_contracts"][oid] for oid in ids}}), encoding="utf-8")
        return 0, "OK", []
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    result = grouped._live_group_repair(root=tmp_path, out_dir=tmp_path / "plan", prompt="Implement Phase restore.",
        payload={"input": {"obligations": [_obligation(oid) for oid in _refs(raw)]}}, max_obligations=1)
    assert len(outputs) == len(set(outputs)) == len(schemas) == len(set(schemas)) == 2
    assert {item["obligation_ids"][0] for item in result["slice_hints"]} == set(_refs(raw))
    assert all(item["production_owners"] == [owner] for item in result["slice_hints"])


def test_partial_chunk_resume_retains_completed_sibling(tmp_path, monkeypatch):
    """ADR-0041: a prior split peer is neither a foreign response nor a new call."""
    monkeypatch.syspath_prepend(str(SCRIPTS.parents[3] / "scripts/sc"))
    import _llm_backend
    raw, calls = _inline(2), []
    (tmp_path / "src").mkdir()
    (tmp_path / "src/ledger.py").write_text("class Ledger: pass\n", encoding="utf-8")
    obligations = [_obligation(oid) for oid in _refs(raw)]
    obligations[0]["subject"] = "ledger writer"
    obligations[1]["subject"] = "snapshot restorer"
    for item in obligations:
        raw["obligation_contracts"][item["obligation_id"]]["slice_hint"]["affected_subjects"] = [item["subject"]]
    def fake_exec(**kwargs):
        args = kwargs["codex_extra_args"]
        schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
        ids = schema["properties"]["obligation_contracts"]["required"]
        calls.append(ids)
        kwargs["output_last_message"].write_text(json.dumps({"obligation_contracts": {oid: raw["obligation_contracts"][oid] for oid in ids}}), encoding="utf-8")
        return 0, "OK", []
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    monkeypatch.setattr(_llm_backend, "run_llm_exec", fake_exec)
    args = dict(root=tmp_path, out_dir=tmp_path / "plan", prompt="Repair.")
    first = grouped._live_group_repair(**args, payload={"input": {"obligations": obligations[:1]}})
    complete = grouped._live_group_repair(**args, max_obligations=1,
        payload={"input": {"obligations": obligations}})
    assert calls == [["O-000"], ["O-001"]]
    assert complete["acceptances"][0] == first["acceptances"][0]
    assert len(complete["acceptances"]) == 2


def test_aggregated_group_result_without_binding_keeps_legacy_paths(tmp_path):
    """ADR-0041: names and an existing canonical file cannot activate a mapping."""
    canonical = tmp_path / 'PhaseA.Platform/Workspaces/RestoreService.cs'
    canonical.parent.mkdir(parents=True)
    canonical.write_text('class RestoreService {}\n', encoding='utf-8')
    payload = {'input': {'obligations': [{'obligation_id': 'O-restore', 'source_refs': ['req.md#FR-1']}],
        'source_contracts': [{'source_ref': 'req.md#FR-1', 'source_text': 'RestoreBoundaryTests'}]}}
    value = {'slice_hints': [{'obligation_ids': ['O-restore'],
        'production_owners': ['PhaseA.Platform/Services/RestoreService.cs'],
        'execution_snapshot_paths': ['PhaseA.Platform.Tests/Repair/RestoreBoundaryTests.cs'],
        'planned_new_files': []}]}
    original = deepcopy(value)
    result = grouped._ground_group_result(tmp_path, payload, value)
    assert result == original
    assert value == original
    assert result['slice_hints'][0]['production_owners'] == ['PhaseA.Platform/Services/RestoreService.cs']
    assert result['slice_hints'][0]['execution_snapshot_paths'] == ['PhaseA.Platform.Tests/Repair/RestoreBoundaryTests.cs']
