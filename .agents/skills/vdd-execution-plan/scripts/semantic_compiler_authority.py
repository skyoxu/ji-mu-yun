"""Stable VDD Chapter 4/5/6 compiler authority.

The lower-level semantic_compiler_gate supplies the normative worker envelope
and preflight-bearing schema. This layer owns stable publication semantics:
failed semantic attempts are content-addressed diagnostics, while canonical
plan artifacts are written only after the corresponding gate is valid.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
from typing import Any, Mapping, Sequence

import semantic_compiler_gate as gate
import semantic_feasibility_patch  # noqa: F401  # installs normative planned-new-file V7 rule
from semantic_chain_audit import audit_bundle
from semantic_progress import stage_call


def _resolved_backend_metadata(root: Path, *, injected: bool) -> tuple[str, str]:
    """Return a concrete runtime backend/model identity for worker receipts."""
    if injected:
        return "injected-worker-cache", "fixture-v1"
    scripts = root / "scripts" / "sc"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    try:
        from _llm_backend import inspect_llm_backend, resolve_llm_backend

        backend = resolve_llm_backend(None)
        info = inspect_llm_backend(backend)
        backend_name = str(info.get("backend") or backend or "unknown-backend")
        model = str(info.get("model") or "runtime-default-model")
        version = str(
            info.get("sdk_version")
            or info.get("executable_version")
            or info.get("version")
            or "runtime-resolved"
        )
        return f"{backend_name}:{model}", version
    except Exception:
        return "shared-llm-backend:runtime-default-model", "runtime-resolved"


# The lower-level gate writes the receipt; stable authority supplies the
# runtime-resolved backend metadata so a string backend is never misreported as
# Python type `str`.
gate._backend_metadata = _resolved_backend_metadata


_BASE_WORKER_SCHEMA_FINDINGS = gate._worker_schema_findings
_V1_REQUIRED_TEXT_FIELDS = (
    "subject",
    "trigger",
    "state_before",
    "state_after",
    "expected_behavior",
    "observable_result",
)
_V1_STRING_LIST_FIELDS = (
    "source_refs",
    "forbidden_result",
    "unresolved_fragments",
    "depends_on",
)


def _strict_worker_schema_findings(stage: str, value: Mapping[str, Any]) -> list[str]:
    """Validate V1 obligation shape early enough for the one-shot repair lane.

    The lower-level gate historically checked only that `obligations[]` existed.
    Real model output could therefore pass the worker boundary and fail later in
    `_normalize_obligation()` or V2, after the schema-repair opportunity had been
    lost. Keep the canonical obligation contract strict, but surface those
    failures at the worker boundary so the existing one-attempt repair contract
    can correct formatting without weakening semantic truth.
    """
    findings = list(_BASE_WORKER_SCHEMA_FINDINGS(stage, value))
    if not stage.startswith("v1-"):
        return findings
    obligations = value.get("obligations")
    if not isinstance(obligations, list) or not obligations:
        return findings

    for index, raw in enumerate(obligations):
        prefix = f"worker-output:obligations[{index}]"
        if not isinstance(raw, Mapping):
            findings.append(f"{prefix}:not-object")
            continue
        for field in _V1_REQUIRED_TEXT_FIELDS:
            item = raw.get(field)
            if not isinstance(item, str) or not item.strip():
                findings.append(f"{prefix}:{field}:nonempty-string-required")
        for field in _V1_STRING_LIST_FIELDS:
            item = raw.get(field)
            if not isinstance(item, list) or any(not isinstance(entry, str) for entry in item):
                if field == "depends_on":
                    findings.append(
                        f"{prefix}:depends_on:string-list-required-use-empty-list-when-source-declares-no-dependency"
                    )
                else:
                    findings.append(f"{prefix}:{field}:string-list-required")
        requirement_type = raw.get("requirement_type")
        if requirement_type not in {"Product", "Platform", "Governance"}:
            findings.append(f"{prefix}:requirement_type:invalid")
        kind = raw.get("obligation_kind", "behavior")
        if kind not in {"behavior", "quality", "constraint", "governance"}:
            findings.append(f"{prefix}:obligation_kind:invalid")
        status = raw.get("status", "active")
        if status not in {"active", "deferred", "not_applicable"}:
            findings.append(f"{prefix}:status:invalid")
        unresolved = raw.get("unresolved_fragments")
        if status == "active" and isinstance(unresolved, list) and unresolved:
            findings.append(
                f"{prefix}:active-unresolved:mandatory-active-obligations-require-empty-unresolved_fragments"
            )
    return findings


# The normative worker wrapper resolves this global on every invocation. Patch it
# once here so both normal compilation and schema-repair validation use the same
# strict V1 contract.
gate._worker_schema_findings = _strict_worker_schema_findings


_BASE_VALIDATE = gate.validate_semantic_bundle_with_preflight


def _strict_validate_semantic_bundle(bundle: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """Compose structural/preflight validation with exact semantic-chain audit."""
    base_valid, base_findings = _BASE_VALIDATE(bundle)
    audit = audit_bundle(bundle)
    findings = list(base_findings) + [str(item) for item in audit["findings"]]
    return bool(base_valid and audit["valid"] and not findings), findings


# `_ORIGINAL_COMPILE_PLAN` resolves this symbol from semantic_compiler globals at
# runtime, so this patch blocks plan-ready publication rather than auditing only
# after canonical artifacts have already been written.  Resume validation uses
# the gate-level name, so patch both authorities.
gate.validate_semantic_bundle_with_preflight = _strict_validate_semantic_bundle
gate.sc.validate_semantic_bundle = _strict_validate_semantic_bundle


def _attempt(out_dir: Path, label: str, value: Mapping[str, Any]) -> None:
    digest = gate.sc.sha256_value(value)[7:31]
    gate.sc.atomic_json(out_dir / ".compiler-attempts" / f"{label}-{digest}.json", dict(value))


def _archive_repair_publications(out_dir: Path) -> None:
    """Move prior canonical publications aside before an append-only repair publish."""
    names = (
        "source-index.v1.json", "obligations.v1.json", "acceptances.v1.json",
        "failure-intents.v1.json", "pre-slice-coverage.v1.json", "slices.v1.json",
        "final-plan-coverage.v1.json", "semantic-alignment.v1.json", "feasibility.v1.json",
        "semantic-plan-bundle.v1.json", "compiler-state.v1.json",
    )
    for name in names:
        path = out_dir / name
        if not path.is_file():
            continue
        sidecar = path.with_name(path.name + ".stale-p1-round-7-refresh")
        suffix = 1
        while sidecar.exists():
            sidecar = path.with_name(path.name + f".stale-p1-round-7-refresh-{suffix}")
            suffix += 1
        path.rename(sidecar)
    context_root = out_dir / "agent-context"
    if context_root.is_dir():
        for path in context_root.glob("*/agent-context.json"):
            sidecar = path.with_name(path.name + ".stale-p1-round-7-refresh")
            suffix = 1
            while sidecar.exists():
                sidecar = path.with_name(path.name + f".stale-p1-round-7-refresh-{suffix}")
                suffix += 1
            path.rename(sidecar)


def _archive_stale_publication(out_dir: Path, name: str) -> None:
    """Preserve a superseded intermediate publication before a repaired reissue."""
    path = out_dir / name
    if not path.is_file():
        return
    sidecar = path.with_name(path.name + ".stale-p1-round-7-refresh")
    suffix = 1
    while sidecar.exists():
        sidecar = path.with_name(path.name + f".stale-p1-round-7-refresh-{suffix}")
        suffix += 1
    path.rename(sidecar)


def _publish_atomic_recall(out_dir: Path, recall: Mapping[str, Any]) -> Mapping[str, str]:
    """Publish current V4 output without letting an old canonical file authorize it.

    Failed runs are immutable evidence.  If an earlier run already published a
    different root-level alignment, preserve that file and publish the current
    validated value under its content address instead.  The returned binding is
    included in the current compiler result, so consumers never discover an
    alignment by filename ordering or mistake the historical root artifact for
    current authority.
    """
    canonical = out_dir / "atomic-recall-alignment.v1.json"
    payload = gate.sc.canonical_bytes(dict(recall))
    digest = gate.sc.sha256_value(recall)
    if not canonical.exists() or canonical.read_bytes() == payload:
        gate.sc.atomic_json(canonical, dict(recall))
        path = canonical
    else:
        path = out_dir / ".compiler-attempts" / f"v4-atomic-recall-alignment-{digest[7:31]}.json"
        gate.sc.atomic_json(path, dict(recall))
    return {
        "path": path.relative_to(out_dir).as_posix(),
        "sha256": digest,
    }


def _explicit_fixture_cache_wins(out_dir: Path, worker_cache: Mapping[str, Any] | None) -> None:
    """An explicitly supplied deterministic worker fixture supersedes old cache.

    `.compiler-cache` is a replay optimization rather than evidence authority.
    Keeping an older cache ahead of an explicit repair fixture would make the
    stable `--resume-from first-failed-stage` contract impossible to exercise
    and would turn cache presence into semantic authority.
    """
    if worker_cache is None:
        return
    cache_dir = out_dir / ".compiler-cache"
    if cache_dir.exists():
        shutil.rmtree(cache_dir)


def _plan_chain_audit(out_dir: Path) -> Mapping[str, Any]:
    bundle_path = out_dir / "semantic-plan-bundle.v1.json"
    if not bundle_path.is_file():
        raise ValueError("plan-ready result is missing semantic bundle")
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    if not isinstance(bundle, Mapping):
        raise ValueError("semantic bundle must be object")
    audit = audit_bundle(bundle)
    if not audit["valid"]:
        raise ValueError("plan-ready semantic chain audit failed: " + ",".join(audit["findings"]))
    audit_path = out_dir / "semantic-chain-audit.v1.json"
    if audit_path.is_file() and audit_path.read_bytes() != gate.sc.canonical_bytes(audit):
        # The chain audit is a derived current publication. Preserve its prior
        # successful snapshot as append-only repair history before publishing
        # the audit for the repaired semantic bundle.
        _archive_stale_publication(out_dir, audit_path.name)
    gate.sc.atomic_json(audit_path, audit)
    return audit


def _published_recall_matches_obligations(out_dir: Path) -> bool:
    """Require the published V4 witness to cover the actual published V1 set."""
    try:
        obligations = json.loads((out_dir / "obligations.v1.json").read_text(encoding="utf-8"))
        recall = json.loads(gate.sc.published_recall_path(out_dir).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return False
    if not isinstance(obligations, list) or not isinstance(recall, Mapping) or recall.get("valid") is not True:
        return False
    active = {str(item.get("obligation_id")) for item in obligations if isinstance(item, Mapping) and item.get("status") == "active"}
    worker = recall.get("worker")
    supported = worker.get("supported_obligation_ids") if isinstance(worker, Mapping) else None
    return bool(active) and isinstance(supported, list) and set(supported) == active


def compile_plan(
    *,
    requirements: Path,
    out_dir: Path,
    companions: Sequence[Path] = (),
    profile: str = "standard",
    worker_cache: Mapping[str, Any] | None = None,
    recommendation_only: bool = False,
    resume_from: str | None = None,
    published_v3_repair: bool = False,
    candidate_v3_repair: bool = False,
    stop_after: str | None = None,
) -> dict[str, Any]:
    if stop_after not in {None, "v3"}:
        raise ValueError("unsupported VDD pause boundary")
    if not (published_v3_repair or candidate_v3_repair):
        import semantic_v3_contract_repair as published_repair
        published_repair.reset_published_overlays()
    published_marker = Path(out_dir) / ".compiler-work" / "published-v3-repair-active.json"
    if published_v3_repair:
        published_marker.parent.mkdir(parents=True, exist_ok=True)
        published_marker.write_text("{\"active\":true}\n", encoding="utf-8")
    elif published_marker.exists():
        published_marker.unlink()
    if resume_from not in {None, "first-failed-stage"}:
        raise ValueError("unsupported VDD resume mode")
    if recommendation_only and resume_from is not None:
        raise ValueError("recommendation-only cannot be combined with resume")
    root = gate.sc.repository_root(requirements.parent)
    source_index = gate.sc.build_source_index(root, requirements, companions)
    import task_bindings
    binding = task_bindings.description(root)
    if binding is not None:
        # Public load already validated all source bytes; reject changed parsing scope.
        selected = task_bindings.selected_source_identity()
        if selected != source_index['sha256']:
            raise ValueError('task-bindings: source index changed during compilation')
    if candidate_v3_repair:
        from semantic_v3_contract_repair import validate_active_input
        validate_active_input(source_index, root=root, companions=companions)

    if resume_from == "first-failed-stage":
        completed = gate._completed_resume(
            out_dir,
            source_index_sha256=source_index["sha256"],
            profile=profile,
        )
        if completed is not None and completed.get("status") != "plan-ready":
            return completed
        if completed is not None and stop_after == "v3":
            raise ValueError("V3 pause requires unfinished output; completed plans cannot be relabeled paused")
        if completed is not None and _published_recall_matches_obligations(out_dir):
            from quick_dev_handoff import handoff_findings
            handoff_errors = handoff_findings(json.loads((out_dir / "semantic-plan-bundle.v1.json").read_text(encoding="utf-8")), workspace=root)
            if handoff_errors:
                return {"status": "repair-vdd", "stage": "quick-dev-handoff", "findings": handoff_errors}
            audit = _plan_chain_audit(out_dir)
            return {**completed, "semantic_chain_metrics": audit["metrics"]}
        if completed is not None:
            _archive_repair_publications(out_dir)

    if recommendation_only:
        return gate._ORIGINAL_COMPILE_PLAN(
            requirements=requirements,
            out_dir=out_dir,
            companions=companions,
            profile=profile,
            worker_cache=worker_cache,
            recommendation_only=True,
        )

    _explicit_fixture_cache_wins(out_dir, worker_cache)
    preflight = stage_call(out_dir, "V0A", gate.sc.source_preflight, root, source_index)
    if not preflight["valid"]:
        result = {"status": "repair-vdd", "stage": "V0A", "source_index": source_index, "preflight": preflight}
        _attempt(out_dir, "v0a", result)
        return result

    obligations = stage_call(out_dir, "V1", gate.sc.compile_obligations,
        root=root, out_dir=out_dir, source_index=source_index, worker_cache=worker_cache
    )
    guard = stage_call(out_dir, "V2", gate.sc.guard_obligations, source_index, obligations)
    if not guard["valid"]:
        result = {"status": "repair-vdd", "stage": "V2", "findings": guard["findings"]}
        _attempt(out_dir, "v2", result)
        return result

    import semantic_v3_checkpoint
    v3_reused = semantic_v3_checkpoint.prepare(
        source_index=source_index, obligations=obligations, profile=profile)
    acceptances, failures, _hints = stage_call(out_dir, "V3", gate.sc.compile_acceptances,
        root=root, out_dir=out_dir, obligations=obligations, worker_cache=worker_cache
    )
    plan_preflight = stage_call(out_dir, "V3A", gate.sc.semantic_preflight, obligations, acceptances, failures)
    if not plan_preflight["valid"]:
        result = {"status": "repair-vdd", "stage": "V3A", "findings": plan_preflight["findings"]}
        _attempt(out_dir, "v3a", result)
        return result

    from execution_preflight import check_candidate
    execution_check = stage_call(out_dir, "V3-execution-preflight", check_candidate,
        gate.sc, root, out_dir, source_index, obligations, acceptances, failures, _hints, profile=profile)
    if not execution_check["valid"]:
        result = {"status": "repair-vdd", "stage": "V3-execution-preflight",
                  "repair_class": "execution-contract", **execution_check}
        _attempt(out_dir, "v3-execution-preflight", result)
        return result

    if stop_after == "v3":
        checkpoint = semantic_v3_checkpoint.save()
        return {"status": "paused", "stage": "V3", "next_stage": "V4-atomic-recall",
                "completed_checks": ["V3", "V3A", "V3-execution-preflight"],
                "source_index_sha256": source_index["sha256"],
                "obligation_count": len(obligations), "acceptance_count": len(acceptances),
                "v3_checkpoint_reused": v3_reused, "checkpoint": checkpoint,
                "authorizes": []}

    recall = stage_call(out_dir, "V4-atomic-recall", gate.atomic_recall_alignment,
        root=root,
        out_dir=out_dir,
        source_index=source_index,
        obligations=obligations,
        worker_cache=worker_cache,
    )
    if not recall["valid"]:
        if (
            not published_v3_repair
            and
            isinstance(recall.get("findings"), list)
            and recall["findings"]
            and all(str(item).startswith("atomic-recall:source-gap-count:") for item in recall["findings"])
            and isinstance(recall.get("source_gap_claims"), list)
            and recall["source_gap_claims"]
        ):
            import semantic_obligation_gap_repair_patch as gap_repair
            gap_repair.configure_pending_post_v4_source_gaps(recall["source_gap_claims"], out_dir=out_dir)
            return compile_plan(
                requirements=requirements, out_dir=out_dir, companions=companions,
                profile=profile, worker_cache=worker_cache,
                recommendation_only=False, resume_from=None,
                published_v3_repair=published_v3_repair,
            )
        result = {
            "status": "repair-vdd",
            "stage": "V4",
            "gate": "atomic-source-recall",
            "findings": recall["findings"],
            "atomic_quality_metrics": recall["metrics"],
            "source_gap_claims": recall["source_gap_claims"],
        }
        _attempt(out_dir, "v4-atomic-recall", {**result, "alignment": recall})
        return result

    # Canonical recall exists only after the gate is valid. A distinct old
    # alignment remains immutable historical evidence; the current output gets
    # an explicit content-addressed binding instead of overwriting it.
    recall_binding = _publish_atomic_recall(out_dir, recall)

    result = dict(
        gate._ORIGINAL_COMPILE_PLAN(
            requirements=requirements,
            out_dir=out_dir,
            companions=companions,
            profile=profile,
            worker_cache=worker_cache,
            recommendation_only=False,
        )
    )
    result["v3_checkpoint_reused"] = v3_reused
    result["execution_preflight"] = execution_check
    result["atomic_quality_metrics"] = recall["metrics"]
    result["atomic_recall_alignment"] = recall_binding
    if result.get("status") != "plan-ready":
        pending_ref = result.get("semantic_handoff_pending")
        if result.get("stage") == "quick-dev-handoff" and isinstance(pending_ref, str):
            pending = root / pending_ref
            try:
                pending_bundle = json.loads((pending / "semantic-plan-bundle.v1.json").read_text(encoding="utf-8"))
                pending_obligations = json.loads((pending / "obligations.v1.json").read_text(encoding="utf-8"))
                pending_recall = stage_call(out_dir, "V4-pending-handoff", gate.atomic_recall_alignment,
                    root=root, out_dir=out_dir, source_index=source_index,
                    obligations=pending_obligations, worker_cache=worker_cache)
                if pending_recall.get("valid") and gate.sc.sha256_value(pending_bundle) == json.loads(
                    (pending / "compiler-state.v1.json").read_text(encoding="utf-8"))["semantic_plan_sha256"]:
                    gate.sc.atomic_json(pending / "atomic-recall-alignment.v1.json", pending_recall)
                    audit = audit_bundle(pending_bundle)
                    if not audit["valid"]:
                        raise ValueError("pending semantic chain audit failed")
                    gate.sc.atomic_json(pending / "semantic-chain-audit.v1.json", audit)
                else:
                    result = {"status": "repair-vdd", "stage": "V4", "gate": "atomic-source-recall",
                              "findings": pending_recall.get("findings", [])}
            except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                result = {"status": "repair-vdd", "stage": "semantic-handoff-pending", "reason": str(exc)}
        findings = result.get("findings")
        gaps = result.get("source_gap_claims")
        # Feed back only a final V4 result that contains *only* independently
        # stated source gaps.  This is a new V1 candidate on the same frozen
        # source, not an acceptance-only repair and not a licence to discard
        # current V3 contracts.  One bounded feedback pass keeps a malformed or
        # oscillating worker result fail-closed for the caller to inspect.
        if (
            not published_v3_repair
            and
            result.get("stage") == "V4"
            and isinstance(findings, list)
            and findings
            and all(str(item).startswith("atomic-recall:source-gap-count:") for item in findings)
            and isinstance(gaps, list)
            and gaps
        ):
            import semantic_obligation_gap_repair_patch as gap_repair
            gap_repair.configure_pending_post_v4_source_gaps(gaps, out_dir=out_dir)
            return compile_plan(
                requirements=requirements, out_dir=out_dir, companions=companions,
                profile=profile, worker_cache=worker_cache,
                recommendation_only=False, resume_from=None,
                published_v3_repair=published_v3_repair,
            )
        _attempt(out_dir, str(result.get("stage") or "compile"), result)
        return result
    # The lower-level publisher recomputes V1 while composing its canonical
    # bundle. Bind the V4 witness to those *published* obligations, never to an
    # earlier candidate from the authority preflight.
    published_obligations = json.loads((out_dir / "obligations.v1.json").read_text(encoding="utf-8"))
    final_recall = stage_call(out_dir, "V4-published-obligations", gate.atomic_recall_alignment,
        root=root, out_dir=out_dir, source_index=source_index,
        obligations=published_obligations, worker_cache=worker_cache,
    )
    if not final_recall.get("valid"):
        _archive_repair_publications(out_dir)
        result = {"status": "repair-vdd", "stage": "V4", "gate": "atomic-source-recall",
                  "findings": final_recall.get("findings", []),
                  "atomic_quality_metrics": final_recall.get("metrics", {}),
                  "source_gap_claims": final_recall.get("source_gap_claims", [])}
        _attempt(out_dir, "v4-published-obligations", result)
        return result
    final_binding = _publish_atomic_recall(out_dir, final_recall)
    state = json.loads((out_dir / "compiler-state.v1.json").read_text(encoding="utf-8"))
    plan_hash = state["semantic_plan_sha256"]
    gate.sc.atomic_json(out_dir / ".compiler-attempts" / f"v4-published-recall-{plan_hash[7:]}.json", {
        "semantic_plan_sha256": plan_hash,
        "obligations_sha256": gate.sc.sha256_value(published_obligations),
        "source_index_sha256": source_index["sha256"],
        "alignment": final_binding,
        "authorizes": [],
    })
    result["atomic_quality_metrics"] = final_recall["metrics"]
    result["atomic_recall_alignment"] = final_binding
    audit = _plan_chain_audit(out_dir)
    result["semantic_chain_metrics"] = audit["metrics"]
    if resume_from is not None:
        result["resumed"] = True
        result["resume_from"] = resume_from
        result["resume_strategy"] = "first-failed-stage-cache-replay"
    return result
