"""ADR-0041/0048: V4 may use related context, never foreign coverage or mutations."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import semantic_compiler_gate as gate
import semantic_feasibility_patch  # noqa: F401
import semantic_alignment_repair_patch as alignment
import semantic_v4_evidence as evidence


@pytest.mark.parametrize("advice", [
    {"repair": "Make a missing outcome detectable by the bound RED intent."},
    {"repair": "Require the RED intent to fail either claim when adoption is its sole basis."},
    {"reason": "The RED intent observes status. Clarify the existing oracle."},
    {"gap": "The RED selector observes that new work is refused."},
    {"repair": "Clarify the expected result. Do not change the RED intent."},
    {"reason": "Never replace existing assertion IDs."},
])
def test_existing_references_are_not_mutations(advice):
    assert not alignment._requires_frozen_execution_binding_change({"repairs": [advice]})


@pytest.mark.parametrize("advice", [
    {"change": "Add a RED intent for the missing case."},
    {"repair": "Preserve references, then replace the existing assertion IDs."},
    {"action": "Remove one assertion binding."},
    {"repair": "Do not change the RED intent. Replace the assertion IDs."},
    {"red_change": "Rewrite the selector intent."},
    {"selector_intent": "different test"},
    {"repair": "The RED intent must be replaced."},
    {"assertion_ids": ["REPLACEMENT"]},
])
def test_mutations_are_not_wording(advice):
    assert alignment._requires_frozen_execution_binding_change({"repairs": [advice]})


def _example(root, *, outcome="passed", override=None):
    """Minimal Quick Dev terminal data under the fixture root; never execution credit."""
    sc = gate.sc
    folder = root / "logs"
    folder.mkdir()
    def put(value):
        data = sc.canonical_bytes(value)
        digest = sc.sha256_bytes(data)
        (folder / (digest[7:] + ".json")).write_bytes(data)
        return digest

    assertion = dict(acceptance_id="B", assertion_id="CHECK")
    collector = Path(__file__).resolve().parents[3] / "quick-dev-tdd-adapter/tools/pytest_case_collector.py"
    identity = dict(run_id="run", stage="terminal")
    desc = put(dict(**identity, cwd=".", plan_id="P", slice_id="S2", candidate_hash="candidate",
                    acceptance_assertions=[assertion], case_contract=dict(
                        schema="quick-dev.case-contract.v1", collector_sha256=sc.sha256_bytes(collector.read_bytes()),
                        bindings=[dict(**assertion, marker="CHECK", case_ids=[], expected_failure_ids=[])])))
    case = "test_control.py::test_bound"
    report = dict(**identity, schema="quick-dev.pytest-case-report.v1", complete=True, errors=[],
                  descriptor_sha256=desc, exit_code=0, selected=[case], collected={case: ["CHECK"]},
                  events=[dict(node_id=case, phase=phase, outcome=outcome if phase == "call" else "passed",
                               xfail=False) for phase in ("setup", "call", "teardown")])
    facts = dict(descriptor_sha256=desc, candidate_hash="candidate", case_report_sha256=sc.sha256_value(report))
    receipt = put(dict(**facts, schema="quick-dev.process-receipt.v2", stage="terminal", exit_code=0,
                       target_hashes={"test_control.py": sc.sha256_bytes(b"fixture")},
                       timed_out=False, case_report=report))
    plan = dict(plan_id="P", obligations=[dict(obligation_id=oid, status="active", observable_result="check",
                                           source_refs=[oid]) for oid in ("A1", "B1")],
                acceptances=[dict(acceptance_id=aid, obligation_ids=[aid + "1"], assertion_ids=["CHECK"])
                             for aid in ("A", "B")],
                slices=[dict(slice_id=sid, obligation_ids=[aid + "1"], acceptance_ids=[aid],
                             proof={"assertion_ids": ["CHECK"]}) for aid, sid in (("A", "S1"), ("B", "S2"))])
    for item in plan["acceptances"]:
        item["source_refs"] = list(item["obligation_ids"])
        item["red_intent_ids"] = ["F-" + item["acceptance_id"]]
    plan["failure_intents"] = [dict(acceptance_ids=[aid], failure_intent_id="F-" + aid,
                                    selector_intent="bound test") for aid in ("A", "B")]
    plan_hash = sc.sha256_value(plan)
    edge = dict(**identity, **assertion, **facts, receipt_sha256=receipt, plan_hash=plan_hash,
                plan_id="P", slice_id="S2", case_ids=[case], derived_by="deterministic-validator",
                observed=True, predicate_result=True, verification_outcome="pass",
                expected_stage_outcome="pass", actual_stage_outcome="pass")
    edge.update(override or {})
    path = folder / "links.json"
    path.write_text(json.dumps(dict(schema="vdd.v4-evidence-links.v1", plan_sha256=plan_hash, authorizes=[],
                                    links=[dict(target="A1", support="B1", receipt_sha256=receipt,
                                                edge_sha256s=[put(edge)])])), encoding="utf-8")
    return path, dict(bundle=plan, state=dict(semantic_plan_sha256=plan_hash))


@pytest.mark.parametrize("override", [
    {"stage": "probe"}, {"slice_id": "S1"}, {"plan_hash": "other"}, {"predicate_result": False},
    {"assertion_id": "unrelated"}, {"receipt_sha256": "wrong"}, {"case_ids": ["other"]},
])
def test_edge_must_match_bound_pass(tmp_path, override):
    path, previous = _example(tmp_path, override=override)
    with pytest.raises(ValueError):
        evidence.load(tmp_path, path, previous)


def test_failed_case_cannot_supply_context(tmp_path):
    path, previous = _example(tmp_path, outcome="failed")
    with pytest.raises(ValueError, match="unexpected-outcome"):
        evidence.load(tmp_path, path, previous)


def test_context_is_scoped_and_cannot_fill_missing_coverage(tmp_path, monkeypatch):
    path, previous = _example(tmp_path)
    links = evidence.load(tmp_path, path, previous)
    plan = previous["bundle"]
    calls = []
    def observer(**kwargs):
        payload = kwargs["payload"]
        calls.append(payload)
        oid = payload["obligations"][0]["obligation_id"]
        return dict(covered_obligation_ids=[] if oid == "A1" else [oid],
                    missing_obligation_ids=[oid] if oid == "A1" else [], invented_obligation_ids=[],
                    misaligned_acceptance_ids=["A"] if oid == "A1" else [], repairs=[], oracle_alignment={})

    monkeypatch.setattr(alignment, "_invoke_v4_source_chunk", observer)
    with evidence.published(links):
        raw = alignment._chunked_alignment(
            root=tmp_path, out_dir=tmp_path, worker_cache=None,
            source_index={"entries": [{"source_ref": o} for o in ("A1", "B1")]},
            obligations=plan["obligations"], acceptances=plan["acceptances"], failures=plan["failure_intents"])
    assert raw["missing_obligation_ids"] == ["A1"]
    assert raw["covered_obligation_ids"] == ["B1"]
    assert calls[0]["related_evidence_context"][0]["execution_credit"] is False
    assert [a["acceptance_id"] for a in calls[0]["acceptances"]] == ["A"]
    assert "related_evidence_context" not in calls[1]
    assert not evidence.enabled()
    pin = links[0]["receipt_sha256"]
    path.with_name(pin[7:] + ".json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        evidence.load(tmp_path, path, previous)


def test_foreign_retry_cannot_modify_another_partition():
    raw = dict(covered_obligation_ids=["A1"], missing_obligation_ids=[], misaligned_acceptance_ids=[],
               invented_obligation_ids=[],
               repairs=[{"acceptance_id": "B"}])
    with pytest.raises(ValueError):
        evidence.check_local(raw, {"A1"}, {"A"}, [])


@pytest.mark.parametrize("change", [{"assertion_ids": ["Z"]}, {"selector_intent": "new"},
                                    {"failure_family": "other"}, {"source_refs": []}])
def test_disguised_binding_change_fails_before_application(change):
    patch = dict(acceptance_id="A", given="g", when="w", then="t",
                 oracle=dict(expected="e", observable="o", forbidden=["x"]), assertion_ids=["X"])
    original = dict(patch, obligation_ids=["O"], source_refs=["REF"], red_intent_ids=[])
    with evidence.published([]):
        with pytest.raises(ValueError, match="frozen execution"):
            alignment._apply_repairs([original], [], {"A": dict(patch, **change)})
        updated, _ = alignment._apply_repairs([original], [], {"A": dict(patch, then="clear")})
    assert updated[0]["assertion_ids"] == ["X"] and updated[0]["then"] == "clear"
    assert original["then"] == "t"

@pytest.mark.parametrize("kind", ["same-slice", "duplicate", "stale-plan", "authorizing"])
def test_no_ambient_or_invalid_links(tmp_path, kind):
    path, previous = _example(tmp_path)
    item = json.loads(path.read_text(encoding="utf-8"))
    if kind == "duplicate":
        item["links"] *= 2
    elif kind == "same-slice":
        item["links"][0]["target"] = "B1"
    elif kind == "stale-plan":
        item["plan_sha256"] = "sha256:" + "a" * 64
    else:
        item["authorizes"] = ["run"]
    path.write_text(json.dumps(item), encoding="utf-8")
    with pytest.raises(ValueError):
        evidence.load(tmp_path, path, previous)


@pytest.mark.parametrize("field", ["assertion_ids", "selector_intent"])
def test_changed_support_contract_is_not_reused(tmp_path, field):
    path, previous = _example(tmp_path)
    links = evidence.load(tmp_path, path, previous)
    plan = previous["bundle"]
    if field == "assertion_ids":
        plan["acceptances"][1][field] = ["CHANGED"]
    else:
        plan["failure_intents"][1][field] = "replacement"
    with evidence.published(links), pytest.raises(ValueError, match=links[0]["support"]):
        evidence.partition_context(plan["obligations"], plan["acceptances"], plan["failure_intents"])
    assert not evidence.frozen()


def test_wording_still_requires_independent_recheck(tmp_path, monkeypatch):
    _check_wording_route(tmp_path, monkeypatch, "published")


def test_ordinary_binding_change_stops_before_repair(tmp_path, monkeypatch):
    _check_wording_route(tmp_path, monkeypatch, "ordinary-binding-change")


def _check_wording_route(tmp_path, monkeypatch, route):
    sc = gate.sc
    obligation = dict(obligation_id="O-1", status="active", subject="ledger", source_refs=["req.md#FR-1"])
    oracle = dict(observable="claim result", expected="accepted", forbidden=["duplicate"])
    original = dict(obligation_ids=["O-1"], source_refs=obligation["source_refs"],
                    given="an empty ledger", when="a claim arrives", then="a result exists",
                    oracle=oracle, assertion_ids=["CLAIM"])
    aid = sc._stable_acceptance_id(original)
    failure = dict(acceptance_ids=[aid], failure_id="F-1", failure_family="expected-red",
                   selector_intent="tests/test_ledger.py", expected_outcome="fail")
    failure["failure_intent_id"] = sc._stable_failure_intent_id(failure)
    acceptances = [dict(original, acceptance_id=aid, red_intent_ids=[failure["failure_intent_id"]])]
    failures = [failure]
    issue = dict(covered_obligation_ids=["O-1"], missing_obligation_ids=[], invented_obligation_ids=[],
                 misaligned_acceptance_ids=[aid], oracle_alignment={},
                 repairs=[{"repair": "Clarify the bound RED intent observation in the oracle."}])
    monkeypatch.setattr(alignment, "_BASE_SEMANTIC_ALIGN", lambda **_: dict(
        valid=False, findings=["v4:misaligned-acceptance:" + aid], worker=issue))
    calls = []

    def worker(**args):
        calls.append(args["stage"])
        if args["stage"] == "v4-acceptance-repair":
            return {"acceptance_repairs": [dict(
                acceptance_id=aid, given=original["given"], when=original["when"],
                then="the claim is accepted exactly once", oracle=oracle, assertion_ids=["CLAIM"])]}
        # A contrary independent finding must survive the wording repair.
        return dict(issue, misaligned_acceptance_ids=[], invented_obligation_ids=["O-OTHER"], repairs=[])

    monkeypatch.setattr(sc, "invoke_worker", worker)
    if route == "ordinary-binding-change":
        issue["repairs"] = [{"repair": "The assertion IDs must both be replaced."}]
        result = alignment.semantic_align_with_bounded_repair(
            root=tmp_path, out_dir=tmp_path, source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
            obligations=[obligation], acceptances=acceptances, failures=failures, worker_cache=None)
        assert not result["valid"] and calls == []
        assert acceptances[0]["acceptance_id"] == aid
        return
    with evidence.published([]):
        result = alignment.semantic_align_with_bounded_repair(
            root=tmp_path, out_dir=tmp_path, source_index={"entries": [{"source_ref": "req.md#FR-1"}]},
            obligations=[obligation], acceptances=acceptances, failures=failures, worker_cache=None)
    assert calls == ["v4-acceptance-repair", "v4-recheck"]
    assert not result["valid"] and result["findings"]
    assert failures[0]["selector_intent"] == failure["selector_intent"]
    assert acceptances[0]["assertion_ids"] == ["CLAIM"]


@pytest.mark.parametrize("mode", [
    "foreign", "corrected", "local-finding", "mixed", "clean",
    "missing-oracle", "malformed-oracle", "invalid-retry", "invalid-and-foreign",
])
def test_published_link_partition_retry_and_resume(tmp_path, monkeypatch, mode):
    """ADR-0041/0048. Keep the real cache and receipt path. Stub only the model."""
    import semantic_resume_cache as replay
    import semantic_worker_transport_patch as transport
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[5] / "scripts" / "sc"))
    import _llm_backend

    path, previous = _example(tmp_path)
    links = evidence.load(tmp_path, path, previous)
    plan = previous["bundle"]
    calls = []
    prepared = {"status": "prepared", "authorizes": [], "query_result": {
        "episode_id": "old", "diagnostic": {"recorded_at": "then"}, "read_set": [{"sha256": "bound"}]}}
    binding = gate.sc.sha256_value(links)
    original = gate.sc.invoke_worker

    def answer(*args, **kwargs):
        output = kwargs["output_last_message"]
        calls.append(output)
        first = output.name.startswith("v4-source-chunk-01-")
        covered = ["A1"] if first else ["B1"]
        bad_peer = mode in {"foreign", "corrected"}
        finding = mode == "local-finding" or (mode == "mixed" and len(calls) == 2)
        if first and bad_peer:
            covered = []
        if not first and (mode == "foreign" or (mode in {"corrected", "mixed"} and len(calls) == 2)):
            covered.append("A1")
        result = dict(covered_obligation_ids=covered, missing_obligation_ids=[],
                      invented_obligation_ids=[], repairs=[], oracle_alignment={},
                      misaligned_acceptance_ids=["B"] if not first and finding else [])
        if not first:
            if mode in {"invalid-retry", "invalid-and-foreign"} and len(calls) == 2:
                covered.append("A1")
            if mode in {"missing-oracle", "invalid-and-foreign"}:
                del result["oracle_alignment"]
            if mode == "malformed-oracle" or (mode == "invalid-retry" and len(calls) == 3):
                result["oracle_alignment"] = False
        output.write_text(json.dumps(result), encoding="utf-8")
        return 0, "", []

    def run(out, prior=None):
        resume = replay.PublishedV4(tmp_path, out, prior, binding, prepared)
        monkeypatch.setattr(gate.sc, "invoke_worker", lambda **kw: resume.invoke(original, **kw))
        with evidence.published(links):
            return alignment._chunked_alignment(
                root=tmp_path, out_dir=out, worker_cache=None,
                source_index={"entries": [{"source_ref": oid} for oid in ("A1", "B1")]},
                obligations=plan["obligations"], acceptances=plan["acceptances"], failures=plan["failure_intents"])

    monkeypatch.setattr(transport, "worker_call", answer)
    monkeypatch.setattr(_llm_backend, "resolve_llm_backend", lambda _: "codex-cli")
    origin = tmp_path / "interrupted"
    if mode in {"missing-oracle", "malformed-oracle", "invalid-retry", "invalid-and-foreign"}:
        # A partition summary cannot replace missing or malformed worker evidence.
        with pytest.raises(ValueError, match="oracle_alignment"):
            run(origin)
        assert len(calls) == (3 if mode == "invalid-retry" else 2)
        return
    if mode == "mixed":
        # An out-of-scope claim must never trigger a clean retry that
        # erases a real, in-scope negative finding.
        with pytest.raises(ValueError, match="partition"):
            run(origin)
        assert len(calls) == 2
        return
    if mode == "foreign":
        with pytest.raises(ValueError, match="partition"):
            run(origin)
        assert len(calls) == 3
        return
    result = run(origin)
    if mode == "corrected":
        assert result["covered_obligation_ids"] == ["B1"]
        assert len(calls) == 3 and len(set(calls)) == 3
        assert all(p.is_file() for p in calls)
        assert alignment._alignment_findings(result, plan["obligations"], plan["acceptances"]) == [
            "v4:active-not-covered:A1"]
    elif mode == "local-finding":
        assert result["misaligned_acceptance_ids"] == ["B"]
        assert len(calls) == 2
    else:
        assert result["covered_obligation_ids"] == ["A1", "B1"]
        assert run(tmp_path / "next", origin) == result
        assert len(calls) == 2
        with pytest.raises(ValueError, match="binding"):
            replay.PublishedV4(tmp_path, tmp_path / "changed", origin, gate.sc.sha256_value([]), prepared)
