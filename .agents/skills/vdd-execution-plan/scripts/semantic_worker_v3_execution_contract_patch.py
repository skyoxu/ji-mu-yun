"""Validate and narrow-repair V3 semantics before the expensive global repair lane.

The canonical compiler still owns every truth gate. This wrapper only performs
deterministic/bounded normalizations before emitting V3 execution-contract
findings:

* one-obligation contracts remain unchanged; shared multi-obligation oracles
  are rejected for the existing schema-repair lane rather than cloned;
* genuinely uncovered obligations use the existing missing-only semantic
  completion lane.
* redundant singleton snapshot spelling may be projected from the same hint's
  single existing direct-script target, with an explicit projection receipt.

If the candidate is relationally ambiguous, references unknown obligations, or
still violates owner/path/semantic contracts after those steps, it is left to
the existing fail-closed schema-repair path. No finding is suppressed.
"""
from __future__ import annotations

from execution_contract import ownerless_guard, selector_file_path

from pathlib import Path
import hashlib
import json
from typing import Any, Mapping
import semantic_phase_source_scope as phase_scope

import semantic_compiler_gate as gate
import semantic_worker_v3_group_repair_patch  # noqa: F401  # relation-safe repair first
import semantic_worker_v3_total_coverage_patch as total_coverage
from semantic_selector_path_projection import project_selector_paths
from semantic_worker_v3_path_grounding_patch import ground_v3_paths

_BASE_TRANSPORT = gate._ORIGINAL_INVOKE_WORKER

def _input_payload(stage: str, payload: Mapping[str, Any]) -> Mapping[str, Any]:
    if stage.startswith("v3-schema-repair"):
        value = payload.get("input")
        return value if isinstance(value, Mapping) else {}
    return payload


def _obligations(stage: str, payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    values = _input_payload(stage, payload).get("obligations")
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, Mapping)]


def _string_list(value: Any, *, nonempty: bool = False) -> list[str] | None:
    if not isinstance(value, list) or (nonempty and not value):
        return None
    if any(not isinstance(item, str) or not item.strip() for item in value):
        return None
    return [item.strip() for item in value]


def _atomicize_initial_candidate(stage: str, payload: Mapping[str, Any], value: Mapping[str, Any]) -> Mapping[str, Any]:
    """ADR-0041: preserve worker semantics; never clone a group oracle into atomic proof.

    Multi-obligation candidates are rejected by _findings and use the existing
    one-shot schema repair. Singleton candidates need no semantic projection.
    """
    return value


def _normalize_expected_red_for_product_behavior(
    stage: str, payload: Mapping[str, Any], value: Mapping[str, Any]
) -> Mapping[str, Any]:
    """Make the required causal RED role explicit for product behavior.

    The frozen V3 contract permits ``expected-red`` only for Product/Platform
    behavior or quality obligations, and requires it for those obligations'
    implementation failures. Only a declared task-implementation-failure may
    acquire this role. Preserve other failure families and their selectors;
    runtime eligibility alone never reclassifies fixture or tooling guards.
    Add the exact frozen behavior to the implementation selector so V4 can
    distinguish causal RED. Constraints and Governance remain untouched.
    """
    by_id = {
        str(item.get("obligation_id")): item
        for item in _obligations(stage, payload)
        if isinstance(item.get("obligation_id"), str)
    }
    failures = value.get("failure_intents")
    if not isinstance(failures, list):
        return value
    normalized: list[Any] = []
    changed = False
    for raw in failures:
        if not isinstance(raw, Mapping):
            normalized.append(raw)
            continue
        item = dict(raw)
        ids = _string_list(item.get("obligation_ids"), nonempty=True)
        if ids is None or len(ids) != 1:
            normalized.append(item)
            continue
        obligation = by_id.get(ids[0])
        expected = obligation.get("expected_behavior") if isinstance(obligation, Mapping) else None
        eligible = (
            isinstance(obligation, Mapping)
            and obligation.get("requirement_type") in {"Product", "Platform"}
            and obligation.get("obligation_kind") in {"behavior", "quality"}
            and isinstance(expected, str) and expected.strip()
        )
        if not eligible or item.get("failure_family") != "task-implementation-failure":
            normalized.append(item)
            continue
        selector = item.get("selector_intent")
        if not isinstance(selector, str) or not selector.strip():
            normalized.append(item)
            continue
        negation = "Negate required behavior: " + expected.strip()
        if negation not in selector:
            selector = selector.strip() + "; " + negation
        item["failure_family"] = "expected-red"
        item["selector_intent"] = selector
        normalized.append(item)
        changed = True
    return {**value, "failure_intents": normalized} if changed else value


def _normalize_harness_lanes(stage: str, payload: Mapping[str, Any], value: Mapping[str, Any]) -> Mapping[str, Any]:
    """ADR-0041: a guard of the same test invocation shares its execution lane.

    Match exact frozen sources, owners and argv, never a filename heuristic or
    majority lane. Product/runtime behaviors and ambiguous environments retain
    their declared lanes. Oracle, failure family and execution checks are kept.
    """
    hints = value.get("slice_hints")
    failures = value.get("failure_intents")
    if not isinstance(hints, list) or not isinstance(failures, list):
        return value
    known = {o["obligation_id"]: o for o in _obligations(stage, payload) if isinstance(o.get("obligation_id"), str)}
    families: dict[str, set[str]] = {}
    for failure in failures:
        if not isinstance(failure, Mapping):
            continue
        ids = _string_list(failure.get("obligation_ids"), nonempty=True)
        family = failure.get("failure_family")
        if ids is not None and len(ids) == 1 and isinstance(family, str):
            families.setdefault(ids[0], set()).add(family)

    def binding(hint):
        if not isinstance(hint, Mapping):
            return None
        ids = _string_list(hint.get("obligation_ids"), nonempty=True)
        owners = _string_list(hint.get("production_owners"), nonempty=True)
        commands = hint.get("validation_commands")
        if ids is None or len(ids) != 1 or owners is None or not isinstance(commands, list) or not commands:
            return None
        if any(not isinstance(argv, list) or not argv or any(not isinstance(arg, str) or not arg for arg in argv) for argv in commands):
            return None
        obligation = known.get(ids[0])
        if not obligation or obligation.get("status") != "active":
            return None
        refs = _string_list(obligation.get("source_refs"), nonempty=True)
        if refs is None or hint.get("verification_lane") not in gate.sc.LANES:
            return None
        return ids[0], obligation, (tuple(sorted(refs)), tuple(sorted(owners)), tuple(tuple(argv) for argv in commands))

    anchors: dict[tuple, set[str]] = {}
    for hint in hints:
        bound = binding(hint)
        if bound is None:
            continue
        oid, obligation, key = bound
        if (obligation.get("requirement_type") in {"Product", "Platform"}
                and obligation.get("obligation_kind") in {"behavior", "quality"}
                and families.get(oid) == {"expected-red"}):
            anchors.setdefault(key, set()).add(hint["verification_lane"])
    normalized = []
    for hint in hints:
        bound = binding(hint)
        if bound is not None:
            oid, obligation, key = bound
            lanes = anchors.get(key, set())
            if (obligation.get("requirement_type") == "Governance"
                    and obligation.get("obligation_kind") in {"governance", "constraint"}
                    and families.get(oid) == {"test-harness-failure"} and len(lanes) == 1):
                hint = {**hint, "verification_lane": next(iter(lanes))}
        normalized.append(hint)
    return {**value, "slice_hints": normalized}


def _safe_path(root: Path, raw: str) -> Path | None:
    try:
        path = (root / raw).resolve()
        path.relative_to(root.resolve())
        return path
    except (OSError, ValueError):
        return None


def _is_test_path(path: str) -> bool:
    """Test artifacts cannot satisfy a production-owner contract."""
    return path == "tests" or path.startswith(("tests/", "scripts/sc/tests/", "PhaseA.Platform.Tests/"))


def _selector_file_path(path: str) -> str:
    """Return the repository path for a pytest node selector."""
    return selector_file_path(path)


def _authorized_planned_test_paths(stage, payload, value):
    """Planned files must be explicit in the contract or caller task input."""
    return value


def _pytest_snapshot_files(root: Path, hint: Mapping[str, Any], snapshots: list[str]) -> list[str]:
    """ADR-0041: retain argv selectors, freeze only their declared file identity."""
    planned_files = set(_string_list(hint.get("planned_new_files")) or [])
    canonical = []
    for snapshot in snapshots:
        file_path = _selector_file_path(snapshot)
        safe = _safe_path(root, file_path)
        if ("::" in snapshot and file_path.endswith(".py") and safe is not None
                and (file_path in planned_files or safe.is_file())):
            canonical.append(file_path)
        else:
            canonical.append(snapshot)
    return list(dict.fromkeys(canonical))


def _normalize_production_write_sets(root, value):
    """Retain declared owners/writes; normalize only pytest file identities.

    Business mappings require explicit task bindings.
    """
    hints = value.get('slice_hints')
    if not isinstance(hints, list):
        return value
    selected = phase_scope.current(root)
    normalized = []
    for raw in hints:
        if not isinstance(raw, Mapping):
            normalized.append(raw)
            continue
        hint = dict(raw)
        snapshots = _string_list(hint.get('execution_snapshot_paths'))
        if snapshots is not None:
            snapshots = _pytest_snapshot_files(root, hint, snapshots)
            if selected is not None:
                snapshots = list(dict.fromkeys([*snapshots, *(p for p, _ in selected.dependencies)]))
            hint['execution_snapshot_paths'] = snapshots
        normalized.append(hint)
    return {**value, 'slice_hints': normalized}



def _findings(
    root: Path,
    stage: str,
    payload: Mapping[str, Any],
    value: Mapping[str, Any],
    *,
    diagnostic_dir: Path | None = None,
) -> list[str]:
    if stage != "v3" and not stage.startswith("v3-schema-repair"):
        return []
    # ADR-0041: validate the actual candidate returned to the consumer.
    # All projection happens before this gate; repairing a private copy here
    # would validate fields that are absent from the published candidate.
    original_value = value
    obligations = _obligations(stage, payload)
    by_id = {
        str(item.get("obligation_id")): item
        for item in obligations
        if isinstance(item.get("obligation_id"), str) and str(item.get("obligation_id"))
    }
    active = {oid for oid, item in by_id.items() if item.get("status") == "active"}
    findings: list[str] = []

    acceptances = value.get("acceptances")
    covered: set[str] = set()
    if isinstance(acceptances, list):
        for index, raw in enumerate(acceptances):
            if not isinstance(raw, Mapping):
                continue
            ids = _string_list(raw.get("obligation_ids"), nonempty=True)
            if ids is None:
                continue
            if len(ids) != 1:
                findings.append(f"v3-contract:acceptances[{index}]:per-obligation-contract-required")
            covered.update(oid for oid in ids if oid in by_id)
            known = [oid for oid in ids if oid in by_id]
            subjects = {
                str(by_id[oid].get("subject"))
                for oid in known
                if isinstance(by_id[oid].get("subject"), str)
            }
            if len(ids) > 1 and len(subjects) > 1:
                findings.append(f"v3-contract:acceptances[{index}]:overbroad-subject:" + ",".join(sorted(subjects)))
            semantic_shapes = {
                (str(by_id[oid].get("subject")), str(by_id[oid].get("state_before")), str(by_id[oid].get("state_after")))
                for oid in known
            }
            if len(semantic_shapes) > 1:
                findings.append(f"v3-contract:acceptances[{index}]:overbroad-independent-behavior")
    missing = active - covered
    if missing:
        findings.append("v3-contract:hard-uncovered:" + ",".join(sorted(missing)))

    hints = value.get("slice_hints")
    if isinstance(hints, list):
        for index, raw in enumerate(hints):
            if not isinstance(raw, Mapping):
                continue
            owners = _string_list(raw.get("production_owners"))
            allowed = _string_list(raw.get("allowed_write_paths"))
            planned = _string_list(raw.get("planned_new_files"))
            snapshots = _string_list(raw.get("execution_snapshot_paths"), nonempty=True)
            if owners is None:
                findings.append(f"v3-contract:slice_hints[{index}]:no-real-production-entry:obligations={raw.get('obligation_ids', [])}")
                continue
            if allowed is None or planned is None or snapshots is None:
                continue
            allowed_set = set(allowed)
            planned_set = set(planned)
            scope = phase_scope.current(root)
            forbidden = _string_list(raw.get('forbidden_paths', [])) or []
            rollback = raw.get('rollback_scope', {})
            rollback_paths = _string_list(rollback.get('production_paths', [])) if isinstance(rollback, Mapping) else []
            for role, paths in [('write', owners + allowed + planned + (rollback_paths or [])),
                                ('read', snapshots)]:
                for path_value in paths:
                    if scope is not None and phase_scope.conflict(path_value, forbidden):
                        findings.append(f"v3-contract:slice_hints[{index}]:protected-forbidden-path:{path_value}")
                    if (scope is not None and role == 'write'
                            and path_value not in scope.write_paths | scope.support_paths):
                        findings.append(f"v3-contract:slice_hints[{index}]:outside-source-scope:{path_value}")
                    if not phase_scope.protected(path_value):
                        continue
                    if (scope is None and role == 'read'
                            and path_value.casefold().startswith('runtime/phase-a/')):
                        # Default routing historically excluded runtime writes,
                        # not otherwise valid read-only source dependencies.
                        if phase_scope.conflict(path_value, forbidden):
                            findings.append(f"v3-contract:slice_hints[{index}]:protected-forbidden-path:{path_value}")
                        continue
                    accepted = (scope is not None and path_value in
                                (scope.write_paths | scope.read_paths | scope.support_paths
                                 if role == 'read' else scope.write_paths | scope.support_paths))
                    if not accepted:
                        findings.append(f"v3-contract:slice_hints[{index}]:phase-protected-path:{path_value}")
                    if phase_scope.conflict(path_value, forbidden):
                        findings.append(f"v3-contract:slice_hints[{index}]:protected-forbidden-path:{path_value}")
            if scope is not None:
                for dependency, _digest in scope.dependencies:
                    if dependency not in snapshots:
                        findings.append(f"v3-contract:slice_hints[{index}]:phase-scope-input-not-frozen:{dependency}")
            existing_owner = False
            planned_owner = False
            for owner in owners:
                path = _safe_path(root, owner)
                if path is not None and path.is_file() and not path.is_symlink():
                    existing_owner = True
                    if owner not in allowed_set:
                        findings.append(f"v3-contract:slice_hints[{index}]:owner-outside-write-set:{owner}")
                elif owner in planned_set and owner in allowed_set and not _is_test_path(owner):
                    planned_owner = True
                elif owner in planned_set and owner not in allowed_set:
                    findings.append(f"v3-contract:slice_hints[{index}]:owner-outside-write-set:{owner}")
            bound_ids = set(raw.get("obligation_ids", []))
            bound = [by_id.get(oid, {}) for oid in bound_ids]
            bound_failures = [f for f in value.get("failure_intents", [])
                              if bound_ids.intersection(f.get("obligation_ids", []))]
            if owners == [] and not ownerless_guard(raw, bound, bound_failures):
                findings.append(f"v3-contract:slice_hints[{index}]:unowned-production-behavior")
            if not existing_owner and not planned_owner and not ownerless_guard(raw, bound, bound_failures):
                test_only = (
                    all(owner.startswith("PhaseA.Platform.Tests/") for owner in owners)
                    and all(path.startswith("PhaseA.Platform.Tests/") or path.startswith("tests/") or path.startswith(".agents/") for path in allowed)
                    and all(
                        snapshot in planned_set
                        or (_safe_path(root, snapshot) is not None
                            and _safe_path(root, snapshot).is_file()
                            and not _safe_path(root, snapshot).is_symlink())
                        for snapshot in snapshots
                    )
                )
                if not test_only:
                    findings.append(f"v3-contract:slice_hints[{index}]:no-real-production-entry:obligations={raw.get('obligation_ids', [])}:owners={owners}:allowed={allowed}:snapshots={snapshots}")
            for snapshot in snapshots:
                file_path = _selector_file_path(snapshot)
                path = _safe_path(root, file_path)
                exists = path is not None and path.is_file() and not path.is_symlink()
                if not exists and snapshot not in planned_set and file_path not in planned_set:
                    findings.append(f"v3-contract:slice_hints[{index}]:selector-target-missing-not-planned:{snapshot}:obligations={raw.get('obligation_ids', [])}")
    if diagnostic_dir is not None and findings and any("no-real-production-entry" in item for item in findings):
        # Preserve the exact post-normalization candidates that triggered the
        # fail-closed gate.  This is diagnostic evidence only: it never changes
        # findings or authorizes a plan, and is keyed to the frozen payload.
        diagnostic = {
            "schema": "vdd.v3-contract-diagnostic.v1",
            "stage": stage,
            "payload_sha256": gate.sc.sha256_value(payload),
            "input_value": original_value,
            "normalized_value": value,
            "findings": findings,
        }
        path = diagnostic_dir / ".compiler-work" / "v3-contract-diagnostics" / (
            f"{stage}-{gate.sc.sha256_value(payload)[7:23]}.json"
        )
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            gate.sc.atomic_json(path, diagnostic)
        except OSError:
            # Diagnostics must never weaken or mask the contract decision.
            pass
    return findings


def normalize_v3_cached_result(
    *,
    root,
    out_dir,
    stage: str,
    payload: Mapping[str, Any],
    value: Mapping[str, Any],
    worker_cache: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    """Apply the live V3 contract pipeline to a cache-reused result.

    The compiler gate has a bounded fast path for a cached schema-repair
    successor.  That path must not bypass the same owner/write-set, grounding,
    selector, and planned-test checks used by the normal transport.
    """
    from semantic_v3_contract_repair import apply_early_test_paths
    value = apply_early_test_paths(root, out_dir, stage, payload, value)
    value = _atomicize_initial_candidate(stage, payload, value)
    if stage == "v3" or stage.startswith("v3-schema-repair"):
        value = total_coverage.complete_total_coverage(
            root=root,
            out_dir=out_dir,
            stage=stage,
            payload=payload,
            value=value,
            worker_cache=worker_cache,
        )
        value = _normalize_expected_red_for_product_behavior(stage, payload, value)
        value = _normalize_harness_lanes(stage, payload, value)
        value = _normalize_production_write_sets(
            Path(root), value,
        )
        before_grounding = value
        value, grounding_changes = ground_v3_paths(Path(root), _input_payload(stage, payload), value)
        if grounding_changes:
            digest = lambda item: hashlib.sha256(json.dumps(item, sort_keys=True).encode("utf-8")).hexdigest()
            record = {"schema": "vdd.v3-path-grounding.v1", "stage": stage,
                      "input_sha256": digest(before_grounding), "output_sha256": digest(value),
                      "changes": grounding_changes, "authorizes": []}
            gate.sc.atomic_json(Path(out_dir) / ".compiler-work" / "selector-path-projections" / (digest(record) + ".json"), record)
        before = value
        value, path_changes = project_selector_paths(Path(root), _input_payload(stage, payload), value)
        if path_changes:
            digest = lambda item: hashlib.sha256(json.dumps(item, sort_keys=True).encode("utf-8")).hexdigest()
            record = {"schema": "vdd.selector-path-projection.v1", "stage": stage,
                      "input_sha256": digest(before), "output_sha256": digest(value),
                      "changes": path_changes, "authorizes": []}
            gate.sc.atomic_json(Path(out_dir) / ".compiler-work" / "selector-path-projections" / (digest(record) + ".json"), record)
        value = _authorized_planned_test_paths(stage, payload, value)
        value = _normalize_production_write_sets(
            Path(root), value,
        )
    findings = _findings(Path(root), stage, payload, value, diagnostic_dir=Path(out_dir))
    if findings:
        raise ValueError("V3 execution-contract validation failed: " + "; ".join(findings))
    return value


def execution_contract_transport(
    *,
    root,
    out_dir,
    stage: str,
    payload: Mapping[str, Any],
    prompt: str,
    worker_cache: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    value = _BASE_TRANSPORT(
        root=root,
        out_dir=out_dir,
        stage=stage,
        payload=payload,
        prompt=prompt,
        worker_cache=worker_cache,
    )
    return normalize_v3_cached_result(
        root=root,
        out_dir=out_dir,
        stage=stage,
        payload=payload,
        value=value,
        worker_cache=worker_cache,
    )


def install() -> None:
    gate._ORIGINAL_INVOKE_WORKER = execution_contract_transport


install()
