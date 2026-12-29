"""ADR-0041/0048: explicit, read-only historical context for published V4.

A link names two obligations in the validated predecessor. Only fixed identifiers
and locally derived context go to V4. Historical receipts never supply a verdict.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import re
import sys

from published_runtime_roles import capture_json

_active = ContextVar("v4_published_links", default=None)


@contextmanager
def published(links):
    token = _active.set(links)
    try:
        yield
    finally:
        _active.reset(token)


def frozen():
    return _active.get() is not None


def enabled():
    return bool(_active.get())


def _require(condition):
    if not condition:
        raise ValueError("V4 evidence link does not match its published binding")


def _one(rows):
    result, = rows
    return result


def _terminal_cases(receipt, descriptor):
    # Reuse the actual Quick Dev collector and assertion contract. No executor.
    tools = Path(__file__).resolve().parents[2] / "quick-dev-tdd-adapter" / "tools"
    sys.path.insert(0, str(tools))
    try:
        import case_evidence
        import runtime_evidence
        for module in (case_evidence, runtime_evidence):
            _require(Path(module.__file__).resolve().parent == tools)
        return case_evidence.assertion_cases(descriptor, receipt, expected="pass")
    finally:
        sys.path.pop(0)


def _binding(obligations, acceptance, failures):
    import semantic_compiler as sc
    oid, = acceptance["obligation_ids"]
    active = _one(o for o in obligations if o["obligation_id"] == oid and o["status"] == "active")
    rows = [f for f in failures if acceptance["acceptance_id"] in f["acceptance_ids"]]
    _require(rows and sorted(f["failure_intent_id"] for f in rows) == sorted(acceptance["red_intent_ids"]))
    return sc.sha256_value([active, acceptance["source_refs"], sorted(rows, key=lambda f: f["failure_intent_id"])])


def load(root, manifest, predecessor):
    """Read only the requested manifest and digest-named siblings below logs/."""
    root = Path(root).resolve()
    path = root / manifest
    path.resolve().relative_to(root / "logs")
    watched = {}
    data = capture_json(root, path, watched)
    plan = predecessor["bundle"]
    digest = predecessor["state"]["semantic_plan_sha256"]
    _require(set(data) == {"schema", "plan_sha256", "authorizes", "links"}
             and data["schema"] == "vdd.v4-evidence-links.v1"
             and data["plan_sha256"] == digest and data["authorizes"] == []
             and isinstance(data["links"], list) and data["links"])

    def artifact(pin):
        _require(isinstance(pin, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", pin))
        item = path.with_name(pin[7:] + ".json")
        value = capture_json(root, item, watched)
        _require(pin == "sha256:" + watched[item])
        return value

    def owner(oid):
        _require(any(o["obligation_id"] == oid and o["status"] == "active"
                     for o in plan["obligations"]))
        return _one(s for s in plan["slices"] if oid in s["obligation_ids"])

    result = {}
    for link in data["links"]:
        _require(isinstance(link, dict) and set(link) == {
            "target", "support", "receipt_sha256", "edge_sha256s"})
        target, support = link["target"], link["support"]
        primary, related = owner(target), owner(support)
        _require(primary["slice_id"] != related["slice_id"] and (target, support) not in result)
        acceptance = _one(a for a in plan["acceptances"] if a["obligation_ids"] == [support])
        aid = acceptance["acceptance_id"]
        assertions = set(acceptance["assertion_ids"])
        pins = link["edge_sha256s"]
        _require(aid in related["acceptance_ids"] and assertions
                 and assertions <= set(related["proof"]["assertion_ids"])
                 and isinstance(pins, list) and len(pins) == len(assertions))
        receipt = artifact(link["receipt_sha256"])
        _require(receipt.get("schema") == "quick-dev.process-receipt.v2"
                 and receipt.get("stage") == "terminal" and type(receipt.get("exit_code")) is int
                 and receipt["exit_code"] == 0 and receipt.get("timed_out") is False
                 and receipt.get("execution_reference") is None and not receipt.get("case_report_error"))
        descriptor = artifact(receipt["descriptor_sha256"])
        _require(descriptor["plan_id"] == plan["plan_id"] and descriptor["slice_id"] == related["slice_id"]
                 and descriptor["stage"] == "terminal" and descriptor["candidate_hash"] == receipt["candidate_hash"])
        cases = _terminal_cases(receipt, descriptor)
        for pin in pins:
            edge = artifact(pin)
            _require(edge["plan_id"] == plan["plan_id"] and edge["plan_hash"] == digest
                     and edge["slice_id"] == related["slice_id"] and edge["acceptance_id"] == aid
                     and edge["assertion_id"] in assertions and edge["stage"] == "terminal"
                     and edge["receipt_sha256"] == link["receipt_sha256"]
                     and edge["case_report_sha256"] == receipt["case_report_sha256"]
                     and edge["run_id"] == descriptor["run_id"]
                     and edge["case_ids"] == cases[aid, edge["assertion_id"]]
                     and edge["derived_by"] == "deterministic-validator"
                     and edge["verification_outcome"] == edge["actual_stage_outcome"]
                     == edge["expected_stage_outcome"] == "pass"
                     and edge["predicate_result"] is True and edge["observed"] is True
                     and all(edge[k] == receipt[k] for k in ("candidate_hash", "descriptor_sha256")))
            assertions.remove(edge["assertion_id"])
        result[target, support] = {
            **link, "slice_id": related["slice_id"], "acceptance_id": aid,
            "case_report_sha256": receipt["case_report_sha256"], "execution_credit": False,
            "support_binding": _binding(plan["obligations"], acceptance, plan["failure_intents"]),
            "assertion_ids": sorted(acceptance["assertion_ids"]), "plan_sha256": digest,
        }
    return list(result.values())


def partition_context(obligations, acceptances, failures):
    """Only stable supporting contracts may be linked, including on recheck."""
    if not enabled():
        return []
    active = {o["obligation_id"]: o for o in obligations if o["status"] == "active"}
    links = []
    for link in _active.get():
        target, support = link["target"], link["support"]
        _require(target in active and support in active)
        current = _one(a for a in acceptances if a["obligation_ids"] == [support])
        if (current["acceptance_id"] != link["acceptance_id"]
                or sorted(current["assertion_ids"]) != link["assertion_ids"]
                or _binding(obligations, current, failures) != link["support_binding"]):
            raise ValueError(f"Stale V4 evidence link for {target}: support {support} changed")
        links.append({**link, "observable": active[support]["observable_result"]})
    return links


def check_local(raw, ids, aids, failures):
    """Reject foreign coverage or repair targets before partitions are merged."""
    fids = {f["failure_intent_id"] for f in failures}

    def local(value, allowed):
        if not isinstance(value, str) or value not in allowed:
            raise ValueError("V4 partition returned a non-local identifier")

    for key, domain in (("covered_obligation_ids", ids), ("missing_obligation_ids", ids),
                        ("misaligned_acceptance_ids", aids)):
        if not isinstance(raw.get(key), list):
            raise ValueError(f"V4 partition missing {key}")
        for item in raw[key]:
            local(item, domain)
    invented = raw.get("invented_obligation_ids")
    if not isinstance(invented, list) or any(not isinstance(i, str) or not i for i in invented):
        raise ValueError("V4 partition has invalid invented IDs")
    if not isinstance(raw.get("repairs"), list):
        raise ValueError("V4 partition missing repairs")
    for repair in raw["repairs"]:
        if not isinstance(repair, dict):
            raise ValueError("V4 partition requires a structured repair")
        for key, domain in (("obligation_id", ids), ("acceptance_id", aids),
                            ("red_intent_id", fids), ("failure_intent_id", fids)):
            if key in repair:
                local(repair[key], domain)
