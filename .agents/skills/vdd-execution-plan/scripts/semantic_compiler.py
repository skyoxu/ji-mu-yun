"""VDD Chapter 4/5/6 semantic compiler, V0 through V7.

Semantic workers are read-only inputs. Deterministic stages own validation,
coverage, partitioning, feasibility, and final artifact publication.
"""
from __future__ import annotations

from semantic_progress import worker_call, stage_call

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any, Mapping, Sequence

from semantic_plan_contract import STAGE_SCOPE, validate_semantic_bundle
from execution_contract import selector_file_path, test_only_surface

REQ_ID_RE = re.compile(r"^(FR-[0-9]+|NFR-[0-9]+|SM-[A-Z0-9-]+)$")
HEADING_RE = re.compile(r"^#{1,6}\s*(FR-[0-9]+|NFR-[0-9]+|SM-[A-Z0-9-]+)\b(?:\s*[:：\-]\s*)?(.*)$", re.I)
INLINE_REQ_RE = re.compile(r"\b(FR-[0-9]+|NFR-[0-9]+|SM-[A-Z0-9-]+)\b", re.I)
CASE_ROW_RE = re.compile(r"^\|\s*([A-Z][0-9]{2})\s*\|", re.I)
ANCHORED_CASE_ROW_RE = re.compile(
    r'^\|\s*<a\s+id=["\'](SM-[A-Z][0-9]{2})["\']></a>([A-Z][0-9]{2})\s*\|',
    re.I,
)
TABLE_SEPARATOR_RE = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
FAILURE_FAMILIES = {
    "semantic-contract-gap", "artifact-integrity", "target-binding-failure",
    "test-harness-failure", "timeout-no-observation", "repo-noise",
    "unexpected-green", "expected-red", "task-implementation-failure",
    "repeated-deterministic-failure",
}
LANES = {"unit", "integration", "matrix", "runtime"}
RUNTIME_FIELDS = {
    "run_id", "candidate_hash", "receipt_ref", "receipt_sha256", "observation_id",
    "observation_ref", "observation_sha256", "result_ref", "result_sha256",
    "runtime_edge_ref", "runtime_edge_sha256", "current_snapshot_sha256",
    "exit_code", "timed_out", "process_attempts", "test_executions", "cases",
    "verification_outcome", "actual_stage_outcome", "predicate_result",
}
_v1_reuse_predecessor_text_hashes: dict[str, str] = {}
_v1_reuse_predecessor_plan: dict[str, Any] | None = None


def repository_root(start: Path) -> Path:
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (_artifact_io_path(candidate / "AGENTS.md")).is_file() and (_artifact_io_path(candidate / ".agents")).is_dir():
            return candidate
    raise ValueError("repository root not found")


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def sha256_bytes(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def sha256_value(value: Any) -> str:
    return sha256_bytes(canonical_bytes(value))


def safe_relative(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("path must be repository-relative POSIX")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {".", ".."} for part in path.parts):
        raise ValueError("path escapes repository")
    return path.as_posix()


def _relative(root: Path, path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError("source path is outside repository") from exc


def _artifact_io_path(path: Path) -> Path:
    """Extend only physical Win32 IO; logical artifact identities stay intact."""
    if os.name != 'nt':
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith('\\\\?\\'):
        return path
    if absolute.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + absolute[2:])
    return Path('\\\\?\\' + absolute)


def atomic_json(path: Path, value: Any) -> None:
    logical_path = path
    path = _artifact_io_path(path)
    payload = canonical_bytes(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if _artifact_io_path(path).exists():
        if _artifact_io_path(path).read_bytes() != payload:
            raise ValueError(f"immutable artifact conflict: {logical_path}")
        return
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temporary, path)
    except FileExistsError:
        if _artifact_io_path(path).read_bytes() != payload:
            raise ValueError(f"immutable artifact race: {logical_path}")
    finally:
        if _artifact_io_path(temporary).exists():
            temporary.unlink()


def _sections(text: str) -> list[tuple[str, str, int]]:
    lines = text.splitlines()
    starts: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line.strip())
        if match:
            starts.append((index, match.group(1).upper()))
    if not starts:
        for index, line in enumerate(lines):
            match = INLINE_REQ_RE.search(line)
            if match:
                req_id = match.group(1).upper()
                if not any(existing == req_id for _, existing in starts):
                    starts.append((index, req_id))
    result: list[tuple[str, str, int]] = []
    for position, (start, req_id) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        body = "\n".join(lines[start:end]).strip()
        if body:
            result.append((req_id, body, start + 1))
    return result


_EXECUTION_CONTEXT_START = "<!-- selector-repair-binding-start -->"
_EXECUTION_CONTEXT_END = "<!-- selector-repair-binding-end -->"


def _semantic_requirement_text(source_text: str) -> str:
    """Exclude plan-local V3 authoring metadata from V1/V4 requirement meaning."""
    before, marker, remainder = source_text.partition(_EXECUTION_CONTEXT_START)
    if not marker:
        return source_text
    _, end, after = remainder.partition(_EXECUTION_CONTEXT_END)
    if not end:
        raise ValueError("unterminated selector-repair execution context")
    return (before.rstrip() + ("\n" + after.lstrip() if after.strip() else "")).strip()


def _behavior_case_sections(text: str) -> list[tuple[str, str, int]]:
    """Extract stable atomic behavior rows from a repair-input case table."""
    anchored_rows: list[tuple[str, str, int]] = []
    for index, line in enumerate(text.splitlines()):
        match = ANCHORED_CASE_ROW_RE.match(line.strip())
        if not match:
            continue
        requirement_id = match.group(1).upper()
        if requirement_id != f"SM-{match.group(2).upper()}":
            raise ValueError(f"anchored behavior case id mismatch: {requirement_id}")
        anchored_rows.append((requirement_id, line.strip(), index + 1))

    # Anchored IDs are authoritative when a repair input supplies them. This
    # avoids treating unrelated two-character tables as requirements and keeps
    # companions as frozen context rather than duplicate requirement sources.
    rows = anchored_rows or [
        (f"SM-{match.group(1).upper()}", line.strip(), index + 1)
        for index, line in enumerate(text.splitlines())
        if (match := CASE_ROW_RE.match(line.strip()))
    ]
    result: list[tuple[str, str, int]] = []
    seen: set[str] = set()
    for requirement_id, source_text, line_no in rows:
        if requirement_id in seen:
            raise ValueError(f"duplicate behavior case id: {requirement_id}")
        seen.add(requirement_id)
        result.append((requirement_id, source_text, line_no))
    return result


def build_source_index(root: Path, requirements: Path, companions: Sequence[Path] = ()) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    order = 0
    relative = _relative(root, requirements)
    raw = _artifact_io_path(requirements).read_bytes()
    text = raw.decode("utf-8")
    source_hash = sha256_bytes(raw)
    case_sections = _behavior_case_sections(text)
    sections = case_sections or _sections(text)
    for req_id, source_text, line_no in sections:
        if not REQ_ID_RE.fullmatch(req_id):
            continue
        source_ref = f"{relative}#{req_id}"
        if source_ref in seen:
            raise ValueError(f"duplicate source anchor: {source_ref}")
        seen.add(source_ref)
        order += 1
        semantic_text = _semantic_requirement_text(source_text)
        if not semantic_text:
            raise ValueError(f"requirement {req_id} has no semantic text outside execution context")
        entries.append({
            "requirement_id": req_id,
            "repository_relative_source_path": relative,
            "anchor": req_id,
            "source_ref": source_ref,
            "source_text": semantic_text,
            "execution_context_text": source_text,
            "source_sha256": source_hash,
            "text_sha256": sha256_bytes(semantic_text.encode("utf-8")),
            "source_order": order,
            "line": line_no,
        })
    companion_sources: list[dict[str, Any]] = []
    for companion in companions:
        companion_relative = _relative(root, companion)
        companion_raw = _artifact_io_path(companion).read_bytes()
        companion_sources.append({
            "repository_relative_source_path": companion_relative,
            "source_sha256": sha256_bytes(companion_raw),
            "source_text": companion_raw.decode("utf-8"),
        })
    # ADR-0041: table inputs retain non-row rules and every companion as
    # independently recallable source, not merely optional worker context.
    additional = []
    if case_sections:
        remaining = "\n".join(
            line for line in text.splitlines()
            if not (
                CASE_ROW_RE.match(line.strip())
                or ANCHORED_CASE_ROW_RE.match(line.strip())
                or TABLE_SEPARATOR_RE.match(line.strip())
                or (line.strip().startswith("|") and "PIWR parents" in line)
            )
        ).strip()
        if remaining:
            additional.append((relative, raw, [("SM-REPAIR-CONSTRAINTS", remaining, 1)]))
    if not case_sections:
        for companion in companions:
            path = _relative(root, companion)
            content = _artifact_io_path(companion).read_bytes()
            additional.append((path, content, _sections(content.decode("utf-8"))))
    for path, content, parts in additional:
        for req_id, source_text, line_no in parts:
            source_ref = f"{path}#{req_id}"
            if source_ref in seen:
                raise ValueError(f"duplicate source anchor: {source_ref}")
            seen.add(source_ref)
            order += 1
            semantic_text = _semantic_requirement_text(source_text)
            if not semantic_text:
                raise ValueError(f"requirement {req_id} has no semantic text outside execution context")
            entries.append({
                "requirement_id": req_id,
                "repository_relative_source_path": path,
                "anchor": req_id,
                "source_ref": source_ref,
                "source_text": semantic_text,
                "execution_context_text": source_text,
                "source_sha256": sha256_bytes(content),
                "text_sha256": sha256_bytes(semantic_text.encode("utf-8")),
                "source_order": order,
                "line": line_no,
            })
    if not entries:
        raise ValueError("no canonical requirement anchors found")
    ids = [entry["requirement_id"] for entry in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("requirement ids are ambiguous across active sources")
    if not case_sections:
        return {"schema": "source-index.v1", "entries": entries, "sha256": sha256_value(entries)}
    identity = {"entries": entries, "companions": companion_sources}
    return {"schema": "source-index.v1", **identity, "sha256": sha256_value(identity)}


def source_preflight(root: Path, source_index: Mapping[str, Any]) -> dict[str, Any]:
    findings: list[str] = []
    entries = source_index.get("entries")
    if not isinstance(entries, list) or not entries:
        return {"valid": False, "recommended_action": "repair-vdd", "findings": ["source-index:empty"]}
    refs: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            findings.append(f"source[{index}]:not-object")
            continue
        req_id = entry.get("requirement_id")
        if not isinstance(req_id, str) or not REQ_ID_RE.fullmatch(req_id):
            findings.append(f"source[{index}]:requirement-id")
        path = entry.get("repository_relative_source_path")
        try:
            relative = safe_relative(str(path))
            full = (root / relative).resolve()
            full.relative_to(root.resolve())
            if not _artifact_io_path(full).is_file() or _artifact_io_path(full).is_symlink():
                findings.append(f"source[{index}]:unreadable")
            elif sha256_bytes(_artifact_io_path(full).read_bytes()) != entry.get("source_sha256"):
                findings.append(f"source[{index}]:stale-source-hash")
        except (OSError, UnicodeError, ValueError):
            findings.append(f"source[{index}]:unsafe-path")
        ref = entry.get("source_ref")
        if not isinstance(ref, str) or not ref:
            findings.append(f"source[{index}]:source-ref")
        elif ref in refs:
            findings.append(f"source[{index}]:duplicate-ref")
        else:
            refs.add(ref)
        text = entry.get("source_text")
        if not isinstance(text, str) or not text.strip():
            findings.append(f"source[{index}]:empty-text")
    companions = source_index.get("companions", [])
    if not isinstance(companions, list):
        findings.append("companions:not-list")
        companions = []
    for index, companion in enumerate(companions):
        if not isinstance(companion, Mapping):
            findings.append(f"companion[{index}]:not-object")
            continue
        try:
            relative = safe_relative(str(companion.get("repository_relative_source_path")))
            full = (root / relative).resolve()
            full.relative_to(root.resolve())
            if not _artifact_io_path(full).is_file() or _artifact_io_path(full).is_symlink():
                findings.append(f"companion[{index}]:unreadable")
            elif sha256_bytes(_artifact_io_path(full).read_bytes()) != companion.get("source_sha256"):
                findings.append(f"companion[{index}]:stale-source-hash")
        except (OSError, UnicodeError, ValueError):
            findings.append(f"companion[{index}]:unsafe-path")
        if not isinstance(companion.get("source_text"), str) or not companion["source_text"].strip():
            findings.append(f"companion[{index}]:empty-text")
    return {"valid": not findings, "recommended_action": "continue" if not findings else "repair-vdd", "findings": findings}


def _worker_cache_key(stage: str, payload: Any, prompt: str = "") -> str:
    """Bind cached worker output to both frozen input and extraction policy."""
    identity = {"payload": payload, "prompt": prompt} if prompt else payload
    if stage == "v3" or stage.startswith("v3-schema-repair"):
        import published_runtime_roles
        provenance = published_runtime_roles.cache_identity()
        if provenance is not None:
            identity = {"worker_input": identity, "runtime_role_provenance": provenance}
    import task_bindings
    binding = task_bindings.description()
    if binding is not None:
        identity = {"worker_input": identity, "task_bindings_ref": binding}
    return f"{stage}-{sha256_value(identity)[7:31]}.json"


def configure_v1_reuse_predecessor_text_hashes(values: Mapping[str, str]) -> None:
    """Configure explicitly verified predecessor text identities for V1 cache reuse."""
    global _v1_reuse_predecessor_text_hashes
    if not all(isinstance(ref, str) and isinstance(digest, str) for ref, digest in values.items()):
        raise ValueError("V1 reuse predecessor identities are invalid")
    _v1_reuse_predecessor_text_hashes = dict(values)


_MISSING_PUBLISHED_JSON = object()


def _read_published_json(path, *, optional=False):
    path = _artifact_io_path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if optional and not path.is_symlink():
            return _MISSING_PUBLISHED_JSON
        raise


def published_recall_path(plan_dir: Path, *, read_json=None) -> Path:
    """ADR-0041: resolve final V4 by the published plan, never by latest-file scans."""
    if read_json is None:
        read_json = _read_published_json
    state = read_json(plan_dir / "compiler-state.v1.json")
    plan_hash = state.get("semantic_plan_sha256")
    if plan_hash is None:
        # Older explicit V1 predecessors use the canonical witness only.
        return plan_dir / "atomic-recall-alignment.v1.json"
    if not isinstance(plan_hash, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", plan_hash):
        raise ValueError("published recall plan identity invalid")
    binding_path = plan_dir / ".compiler-attempts" / f"v4-published-recall-{plan_hash[7:]}.json"
    try:
        binding = read_json(binding_path, optional=True)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("published recall binding is not valid JSON") from exc
    if binding is _MISSING_PUBLISHED_JSON:
        return plan_dir / "atomic-recall-alignment.v1.json"
    if not isinstance(binding, Mapping):
        raise ValueError("published recall binding must be a JSON object")
    obligations = read_json(plan_dir / "obligations.v1.json")
    source = read_json(plan_dir / "source-index.v1.json")
    if (binding.get("semantic_plan_sha256") != plan_hash
            or binding.get("obligations_sha256") != sha256_value(obligations)
            or binding.get("source_index_sha256") != source.get("sha256")):
        raise ValueError("published recall binding stale")
    alignment = binding.get("alignment")
    if (not isinstance(alignment, Mapping) or not isinstance(alignment.get("path"), str)
            or not isinstance(alignment.get("sha256"), str)):
        raise ValueError("published recall binding alignment is invalid")
    path = (plan_dir / safe_relative(alignment["path"])).resolve()
    path.relative_to(plan_dir.resolve())
    recall = read_json(path)
    if sha256_value(recall) != alignment["sha256"]:
        raise ValueError("published recall alignment stale")
    return path


def configure_v1_reuse_predecessor_plan(plan_dir: Path, *, read_json=None) -> None:
    """Load one explicitly selected, independently successful V1 predecessor.

    Raw worker caches are an optimization only: older versions did not bind every
    cache filename to the complete source entry.  A published plan-ready bundle
    plus its successful V4 recall result is instead a durable semantic witness.
    Keep this selection explicit; scanning neighbouring repair directories would
    turn incidental history into authority.
    """
    global _v1_reuse_predecessor_plan
    if read_json is None:
        read_json = _read_published_json
    try:
        values = {
            "state": read_json(plan_dir / "compiler-state.v1.json"),
            "recall": read_json(published_recall_path(plan_dir, read_json=read_json)),
            "source": read_json(plan_dir / "source-index.v1.json"),
            "obligations": read_json(plan_dir / "obligations.v1.json"),
        }
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("V1 reuse predecessor bundle is unreadable") from exc
    if not all(isinstance(values[name], Mapping) for name in ("state", "recall", "source")) or not isinstance(values["obligations"], list):
        raise ValueError("V1 reuse predecessor bundle is malformed")
    if values["state"].get("state") != "plan-ready":
        raise ValueError("V1 reuse predecessor is not plan-ready")
    if values["recall"].get("valid") is not True:
        raise ValueError("V1 reuse predecessor lacks valid atomic recall")
    entries = values["source"].get("entries")
    obligations = values["obligations"]
    if not isinstance(entries, list) or not entries or not isinstance(obligations, list) or not obligations:
        raise ValueError("V1 reuse predecessor is incomplete")
    by_requirement: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("V1 reuse predecessor source entry is malformed")
        requirement_id = entry.get("requirement_id")
        source_ref = entry.get("source_ref")
        digest = entry.get("text_sha256")
        if (not isinstance(requirement_id, str) or requirement_id in by_requirement
                or not isinstance(source_ref, str) or not isinstance(digest, str)):
            raise ValueError("V1 reuse predecessor source identity is invalid")
        by_requirement[requirement_id] = entry
    active_ids = {
        item.get("obligation_id") for item in obligations
        if isinstance(item, Mapping) and item.get("status") == "active"
    }
    supported = values["recall"].get("worker", {}).get("supported_obligation_ids")
    if (not active_ids or not all(isinstance(item, str) for item in active_ids)
            or not isinstance(supported, list) or not active_ids.issubset(set(supported))):
        raise ValueError("V1 reuse predecessor recall does not support every active obligation")
    for obligation in obligations:
        if not isinstance(obligation, Mapping):
            raise ValueError("V1 reuse predecessor obligation is malformed")
        refs = obligation.get("source_refs")
        if not isinstance(refs, list) or len(refs) != 1 or refs[0] not in {
            entry["source_ref"] for entry in by_requirement.values()
        }:
            raise ValueError("V1 reuse predecessor obligation source binding is invalid")
    _v1_reuse_predecessor_plan = {
        "entries": by_requirement,
        "obligations": [dict(item) for item in obligations],
    }


def _reusable_predecessor_obligations(source_index: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Rebind verified predecessor obligations by unchanged semantic anchor.

    Recompute every current obligation ID after changing its source reference and
    translate only dependencies whose old IDs are also reused.  An unresolved
    cross-anchor dependency fails closed to the V1 worker for that anchor.
    """
    if _v1_reuse_predecessor_plan is None:
        return {}
    candidates: dict[str, tuple[Mapping[str, Any], list[Mapping[str, Any]], set[str]]] = {}
    old_to_new: dict[str, str] = {}
    predecessor_entries = _v1_reuse_predecessor_plan["entries"]
    predecessor_obligations = _v1_reuse_predecessor_plan["obligations"]
    for entry in source_index.get("entries", []):
        if not isinstance(entry, Mapping):
            continue
        requirement_id = entry.get("requirement_id")
        prior = predecessor_entries.get(requirement_id)
        if not isinstance(prior, Mapping) or prior.get("text_sha256") != entry.get("text_sha256"):
            continue
        prior_ref = prior.get("source_ref")
        if not isinstance(prior_ref, str):
            continue
        raw_items = [item for item in predecessor_obligations if item.get("source_refs") == [prior_ref]]
        if not raw_items:
            continue
        rebound: list[Mapping[str, Any]] = []
        try:
            for item in raw_items:
                raw = dict(item)
                raw["source_refs"] = [entry["source_ref"]]
                normalized = _normalize_obligation(entry, raw)
                old_id = item.get("obligation_id")
                if not isinstance(old_id, str) or old_id in old_to_new:
                    raise ValueError("ambiguous predecessor obligation identity")
                old_to_new[old_id] = normalized["obligation_id"]
                rebound.append(raw)
        except (KeyError, TypeError, ValueError):
            continue
        candidates[str(requirement_id)] = (entry, rebound, {str(item["obligation_id"]) for item in raw_items})

    # Dependencies can form a graph.  Remove an anchor only when it names an
    # old obligation that this exact reusable graph cannot translate.
    usable = set(candidates)
    changed = True
    while changed:
        changed = False
        usable_old_ids = set().union(*(candidates[key][2] for key in usable)) if usable else set()
        for requirement_id in tuple(usable):
            _entry, raw_items, _old_ids = candidates[requirement_id]
            if any(
                isinstance(dep, str) and dep.startswith("O-") and dep not in usable_old_ids
                for raw in raw_items for dep in raw.get("depends_on", [])
            ):
                usable.remove(requirement_id)
                changed = True
    result: dict[str, list[dict[str, Any]]] = {}
    for requirement_id in usable:
        entry, raw_items, _old_ids = candidates[requirement_id]
        normalized_items: list[dict[str, Any]] = []
        try:
            for raw in raw_items:
                rebound = dict(raw)
                rebound["depends_on"] = [old_to_new.get(dep, dep) for dep in raw.get("depends_on", [])]
                normalized_items.append(_normalize_obligation(entry, rebound))
        except (KeyError, TypeError, ValueError):
            continue
        result[requirement_id] = normalized_items
    return result


def _v1_cached_value_matches_entry(value: Mapping[str, Any], entry: Mapping[str, Any]) -> bool:
    """Accept a prior V1 result only when it is wholly bound to one unchanged source entry."""
    obligations = value.get("obligations")
    source_ref = entry.get("source_ref")
    if not isinstance(obligations, list) or not obligations or not isinstance(source_ref, str):
        return False
    return all(
        isinstance(obligation, Mapping) and obligation.get("source_refs") == [source_ref]
        for obligation in obligations
    )


def _v1_prior_source_text_matches(out_dir: Path, entry: Mapping[str, Any]) -> bool:
    """Find a retained source index proving that this individual V1 input is unchanged.

    A requirements file can change for one anchor without invalidating every other
    anchor.  The source file digest is intentionally stricter than this reuse
    check; retained source-index entries provide the per-anchor text identity
    needed to reuse a peer's read-only extraction safely.
    """
    source_ref = entry.get("source_ref")
    text_sha256 = entry.get("text_sha256")
    if not isinstance(source_ref, str) or not isinstance(text_sha256, str):
        return False
    if _v1_reuse_predecessor_text_hashes.get(source_ref) == text_sha256:
        return True
    candidates = [out_dir / "source-index.v1.json"]
    if len(out_dir.parents) >= 2:
        candidates.extend((out_dir.parents[1] / "current-plan").glob("source-index.v1.json*"))
    for candidate in candidates:
        if not _artifact_io_path(candidate).is_file() or candidate.name.endswith(".tmp"):
            continue
        try:
            value = json.loads(_artifact_io_path(candidate).read_text(encoding="utf-8"))
            entries = value.get("entries") if isinstance(value, Mapping) else None
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(entries, list) and any(
            isinstance(prior, Mapping)
            and prior.get("source_ref") == source_ref
            and prior.get("text_sha256") == text_sha256
            for prior in entries
        ):
            return True
    return False


def _v1_prior_index_paths(out_dir: Path) -> list[Path]:
    paths = [out_dir / "source-index.v1.json"]
    if len(out_dir.parents) >= 2:
        paths.extend((out_dir.parents[1] / "current-plan").glob("source-index.v1.json*"))
    return [path for path in paths if _artifact_io_path(path).is_file() and not path.name.endswith(".tmp")]


def _rebind_v1_source_ref(value: Mapping[str, Any], prior_ref: str, current_ref: str) -> Mapping[str, Any] | None:
    """Rebind only source provenance after exact anchor-text identity is proven."""
    if prior_ref == current_ref:
        return value
    cloned = json.loads(json.dumps(value))
    obligations = cloned.get("obligations")
    if not isinstance(obligations, list):
        return None
    for obligation in obligations:
        if not isinstance(obligation, dict) or obligation.get("source_refs") != [prior_ref]:
            return None
        obligation["source_refs"] = [current_ref]
    return cloned


def _reusable_prior_v1_cache(cache_dir: Path, stage: str, payload: Mapping[str, Any], out_dir: Path) -> Mapping[str, Any] | None:
    source = payload.get("source")
    if not isinstance(source, Mapping):
        return None
    current_ref = source.get("source_ref")
    text_sha256 = source.get("text_sha256")
    if not isinstance(current_ref, str) or not isinstance(text_sha256, str):
        return None
    if _v1_prior_source_text_matches(out_dir, source):
        cache_sets = [(cache_dir, dict(source))]
    else:
        cache_sets = []
    for index_path in _v1_prior_index_paths(out_dir):
        try:
            index = json.loads(_artifact_io_path(index_path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        entries = index.get("entries") if isinstance(index, Mapping) else None
        if not isinstance(entries, list):
            continue
        for prior in entries:
            if isinstance(prior, Mapping) and prior.get("text_sha256") == text_sha256 and isinstance(prior.get("source_ref"), str):
                cache_sets.append((index_path.parent / ".compiler-cache", dict(prior)))
    for prior_cache_dir, prior_entry in cache_sets:
        prior_ref = prior_entry.get("source_ref")
        if not isinstance(prior_ref, str):
            continue
        # The cache key binds every source-entry byte.  Never pick an arbitrary
        # same-stage file merely because it happens to name the same source ref.
        candidate = prior_cache_dir / _worker_cache_key(stage, {"source": prior_entry})
        try:
            value = json.loads(_artifact_io_path(candidate).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(value, Mapping) and _v1_cached_value_matches_entry(value, {"source_ref": prior_ref}):
            rebound = _rebind_v1_source_ref(value, prior_ref, current_ref)
            if rebound is not None:
                return rebound
    return None


def _parse_json_output(text: str) -> Mapping[str, Any]:
    stripped = text.strip()
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("semantic worker did not return JSON")
        value = json.loads(stripped[start:end + 1])
    if not isinstance(value, Mapping):
        raise ValueError("semantic worker JSON must be an object")
    return value


def _v3_cache_requires_contract_refresh(
    value: Mapping[str, Any], root: Path, payload: Mapping[str, Any] | None = None,
) -> bool:
    """Refresh only a V3 contract whose declared execution target is unusable.

    ADR-0041: a V3 worker payload may gain unrelated obligations during a bounded repair.
    That changes a group cache key, but it does not make an already-produced
    per-obligation contract unusable.  Governance classification, write scope,
    and failure-family policy are validated by their owning compiler gates; they
    must not discard an otherwise executable contract from the V3 cache.
    """
    hints = value.get("slice_hints")
    if not isinstance(hints, list) and isinstance(value.get("obligation_contracts"), Mapping):
        hints = [item.get("slice_hint") for item in value["obligation_contracts"].values()
                 if isinstance(item, Mapping)]
    if not isinstance(hints, list):
        return False
    for hint in hints:
        if not isinstance(hint, Mapping):
            continue
        planned = set(hint.get("planned_new_files") or [])
        allowed = set(hint.get("allowed_write_paths") or [])
        # A cached V3 contract is unusable when a declared production owner is
        # absent from the current repository unless that exact non-test path is
        # explicitly planned and write-authorized.  Snapshot-only refresh used
        # to let stale owner contracts survive, preventing the frozen source
        # projection from adding the required planned production entry.
        for owner in hint.get("production_owners") or []:
            if not isinstance(owner, str):
                continue
            if owner == "PhaseA.Platform" or owner.startswith("PhaseA.Platform/"):
                continue
            candidate = root / Path(owner)
            exists = _artifact_io_path(candidate).is_file() and not _artifact_io_path(candidate).is_symlink()
            if (not exists and (owner not in planned or owner not in allowed
                                or owner.startswith(("tests/", "scripts/sc/tests/", "PhaseA.Platform.Tests/")))):
                return True
        for snapshot in hint.get("execution_snapshot_paths") or []:
            if isinstance(snapshot, str):
                # ADR-0041: use the same file component as the execution-
                # contract gate; pytest node IDs are selectors, not filenames.
                file_path = snapshot.split("::", 1)[0]
                candidate = root / Path(file_path)
                if not _artifact_io_path(candidate).is_file() and snapshot not in planned and file_path not in planned:
                    return True
    return False


def invoke_worker(*, root: Path, out_dir: Path, stage: str, payload: Mapping[str, Any], prompt: str, worker_cache: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    cache_dir = out_dir / ".compiler-cache"
    cache_path = cache_dir / _worker_cache_key(stage, payload, prompt)
    if _artifact_io_path(cache_path).is_file():
        value = json.loads(_artifact_io_path(cache_path).read_text(encoding="utf-8"))
        if not isinstance(value, Mapping):
            raise ValueError("worker cache is malformed")
        if stage != "v3" or not _v3_cache_requires_contract_refresh(value, root, payload):
            return value
    if stage.startswith("v1-"):
        prior = _reusable_prior_v1_cache(cache_dir, stage, payload, out_dir)
        if prior is not None:
            atomic_json(cache_path, prior)
            return prior
    if worker_cache and stage in worker_cache:
        value = worker_cache[stage]
        if not isinstance(value, Mapping):
            raise ValueError(f"injected worker cache {stage} must be object")
        if stage != "v3" or not _v3_cache_requires_contract_refresh(value, root, payload):
            atomic_json(cache_path, value)
            return value
    sc = root / "scripts" / "sc"
    if str(sc) not in sys.path:
        sys.path.insert(0, str(sc))
    try:
        from _llm_backend import run_llm_exec, resolve_llm_backend
    except ImportError as exc:
        raise RuntimeError("shared LLM backend is unavailable") from exc
    work = out_dir / ".compiler-work"
    output = work / f"{stage}-last-message.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    full_prompt = (
        "You are a read-only semantic compiler worker. Do not modify files. "
        "Return JSON only. Do not invent requirements or runtime evidence.\n\n"
        + prompt + "\n\nINPUT:\n" + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    )
    code, trace, _argv = worker_call(run_llm_exec, progress_dir=out_dir, progress_stage=stage,
        backend=resolve_llm_backend(None), root=root, prompt=full_prompt,
        output_last_message=output, timeout_sec=180,
        codex_configs=["model_reasoning_effort=\"high\""], codex_sandbox="read-only",
    )
    if code != 0 or not _artifact_io_path(output).is_file():
        raise RuntimeError(f"semantic worker {stage} failed: {trace.strip()[:500]}")
    value = _parse_json_output(_artifact_io_path(output).read_text(encoding="utf-8"))
    atomic_json(cache_path, value)
    return value


def _normalize_obligation(entry: Mapping[str, Any], raw: Mapping[str, Any]) -> dict[str, Any]:
    required = ("subject", "trigger", "state_before", "state_after", "expected_behavior", "observable_result")
    for key in required:
        if not isinstance(raw.get(key), str) or not str(raw[key]).strip():
            raise ValueError(f"obligation missing {key}")
    source_refs = raw.get("source_refs")
    if not isinstance(source_refs, list) or not source_refs or any(ref != entry["source_ref"] for ref in source_refs):
        raise ValueError("obligation source refs must bind the active requirement source")
    requirement_type = raw.get("requirement_type")
    if requirement_type not in {"Product", "Platform", "Governance"}:
        raise ValueError("obligation requirement_type is invalid")
    kind = raw.get("obligation_kind", "behavior")
    if kind not in {"behavior", "quality", "constraint", "governance"}:
        raise ValueError("obligation kind is invalid")
    semantics = {
        "requirement_id": entry["requirement_id"], "source_refs": source_refs,
        "subject": str(raw["subject"]).strip(), "trigger": str(raw["trigger"]).strip(),
        "state_before": str(raw["state_before"]).strip(), "state_after": str(raw["state_after"]).strip(),
        "expected_behavior": str(raw["expected_behavior"]).strip(),
        "observable_result": str(raw["observable_result"]).strip(),
    }
    obligation_id = "O-" + sha256_value(semantics)[7:19].upper()
    unresolved = raw.get("unresolved_fragments", [])
    forbidden = raw.get("forbidden_result", [])
    depends = raw.get("depends_on", [])
    for name, value in (("unresolved_fragments", unresolved), ("forbidden_result", forbidden), ("depends_on", depends)):
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"obligation {name} is invalid")
    status = raw.get("status", "active")
    if status not in {"active", "deferred", "not_applicable"}:
        raise ValueError("obligation status is invalid")
    # A witness pending future Quick Dev execution is a planned verification
    # activity, not an unresolved requirement. Keep it in the active plan so
    # it receives a real RED/GREEN route instead of becoming an unrouteable
    # deferred obligation.
    if status == "deferred" and unresolved == ["pending independent witness"]:
        status = "active"
        unresolved = []
    return {
        "obligation_id": obligation_id, "requirement_id": entry["requirement_id"],
        "source_refs": list(source_refs), "subject": semantics["subject"], "trigger": semantics["trigger"],
        "state_before": semantics["state_before"], "state_after": semantics["state_after"],
        "expected_behavior": semantics["expected_behavior"], "observable_result": semantics["observable_result"],
        "forbidden_result": list(forbidden), "requirement_type": requirement_type,
        "obligation_kind": kind, "unresolved_fragments": list(unresolved), "status": status,
        "depends_on": list(depends),
    }


def _entry_companion_context(entry: Mapping[str, Any], companions: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Keep a repair case's semantic context to its declared source owner.

    The complete companion set remains frozen in the source index and V4
    recall.  V1 must not resend every companion to every case row: that makes
    unrelated clauses look bound to the row and multiplies output volume.
    """
    text = str(entry.get("source_text") or "")
    cells = [cell.strip() for cell in text.strip().strip("|").split("|")]
    if len(cells) < 6 or not str(entry.get("requirement_id") or "").startswith("SM-"):
        return list(companions)
    owner = Path(cells[4]).name.casefold()
    selected = [
        companion for companion in companions
        if Path(str(companion.get("repository_relative_source_path") or "")).name.casefold() == owner
    ]
    return selected or list(companions)


def compile_obligations(*, root: Path, out_dir: Path, source_index: Mapping[str, Any], worker_cache: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    obligations: list[dict[str, Any]] = []
    reused = _reusable_predecessor_obligations(source_index)
    for entry in source_index["entries"]:
        if entry["requirement_id"] in reused:
            obligations.extend(reused[entry["requirement_id"]])
            continue
        stage = f"v1-{entry['requirement_id']}"
        # ADR-0041: V1 extracts product obligations from semantic source only.
        # The full frozen entry remains available to V3; handing its authoring
        # context to V1 would turn existing workflow controls into new features.
        payload = {"source": {key: value for key, value in entry.items()
                              if key != "execution_context_text"}}
        if "companions" in source_index:
            payload["companions"] = _entry_companion_context(entry, source_index["companions"])
        raw = invoke_worker(
            root=root, out_dir=out_dir, stage=stage, payload=payload, worker_cache=worker_cache,
            prompt=(
                "Extract every independently assertable atomic obligation from source.source_text only. "
                "Source identity fields are provenance, not additional feature requirements. The supplied "
                "companions are frozen interpretation context for this requirement only: do not duplicate every "
                "companion clause into this row, and do not emit a duty that is not explicitly bound by the row. "
                "Treat each semicolon-separated "
                "duty, named boundary, quantitative limit, required readback/evidence field, denial condition, "
                "lifecycle transition, and forbidden outcome as a candidate independent obligation; retain it unless "
                "the frozen source makes it purely descriptive context. Do not summarize a compound case row into "
                "a small representative subset. Keep a parameterized boundary family as one obligation when every "
                "member has the same trigger, production boundary and oracle shape; retain every member explicitly "
                "in that obligation's observable and forbidden results so later Acceptance can assert each one. "
                "Return {\"obligations\":[...]}. "
                "Each obligation must contain source_refs (exactly the supplied source_ref), subject, trigger, state_before, state_after, expected_behavior, observable_result, forbidden_result[], requirement_type Product|Platform|Governance, obligation_kind behavior|quality|constraint|governance, unresolved_fragments[], status active|deferred|not_applicable, depends_on[]. A future independent witness is planned implementation work: use status=active and unresolved_fragments=[]; reserve deferred for a genuinely unresolved requirement dependency. Split independent behaviors; do not collapse multiple observable rules into one obligation."
            ),
        )
        items = raw.get("obligations")
        if not isinstance(items, list) or not items:
            raise ValueError(f"{entry['requirement_id']} produced no obligations")
        for item in items:
            if not isinstance(item, Mapping):
                raise ValueError("obligation worker item is not object")
            obligations.append(_normalize_obligation(entry, item))
    ids = [item["obligation_id"] for item in obligations]
    if len(ids) != len(set(ids)):
        raise ValueError("obligation semantic identities collide")
    return sorted(obligations, key=lambda item: (item["requirement_id"], item["obligation_id"]))


def guard_obligations(source_index: Mapping[str, Any], obligations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    findings: list[str] = []
    source_refs = {entry["source_ref"] for entry in source_index["entries"]}
    requirement_ids = {entry["requirement_id"] for entry in source_index["entries"]}
    covered: set[str] = set()
    seen: set[str] = set()
    for item in obligations:
        oid = item.get("obligation_id")
        if oid in seen:
            findings.append(f"obligation:{oid}:duplicate")
        seen.add(str(oid))
        rid = item.get("requirement_id")
        if rid not in requirement_ids:
            findings.append(f"obligation:{oid}:unknown-requirement")
        else:
            covered.add(str(rid))
        refs = item.get("source_refs")
        if not isinstance(refs, list) or not refs or any(ref not in source_refs for ref in refs):
            findings.append(f"obligation:{oid}:source-ref")
        unresolved = item.get("unresolved_fragments")
        if item.get("status") == "active" and isinstance(unresolved, list) and unresolved:
            findings.append(f"obligation:{oid}:active-unresolved")
        if set(item) & RUNTIME_FIELDS:
            findings.append(f"obligation:{oid}:runtime-evidence")
    missing = requirement_ids - covered
    if missing:
        findings.append("requirements-without-obligation:" + ",".join(sorted(missing)))
    return {"valid": not findings, "findings": findings}


def _stable_acceptance_id(raw: Mapping[str, Any]) -> str:
    material = {key: raw.get(key) for key in ("obligation_ids", "given", "when", "then", "oracle", "assertion_ids")}
    return "A-" + sha256_value(material)[7:19].upper()


def _stable_failure_intent_id(raw: Mapping[str, Any]) -> str:
    material = {key: raw.get(key) for key in ("acceptance_ids", "failure_family", "selector_intent")}
    return "FI-" + sha256_value(material)[7:19].upper()


def compile_acceptances(*, root: Path, out_dir: Path, obligations: Sequence[Mapping[str, Any]], worker_cache: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    import semantic_phase_source_scope as phase_scope
    payload = {"obligations": list(obligations)}
    scope = phase_scope.description(root)
    if scope is not None:
        payload['source_scope'] = scope
    raw = invoke_worker(
        root=root, out_dir=out_dir, stage="v3", payload=payload, worker_cache=worker_cache,
        prompt=(
            "Compile observable Acceptance contracts, RED failure intents, and slice_hints. Return {\"acceptances\":[],\"failure_intents\":[],\"slice_hints\":[]}. "
            "Acceptance: obligation_ids[], source_refs[], given, when, then, oracle{observable,expected,forbidden[]}, assertion_ids[]. Do not include acceptance_id or red_intent_ids; they are assigned deterministically. "
            "Failure intent: obligation_ids[] identifying the Acceptance it serves, failure_family from the allowed taxonomy, selector_intent, expected_outcome='fail', failure_id uppercase token. "
            "Treat expected-red as a runtime observation role, never as a generic label for RED-process guards. For non-Governance obligations, it is eligible only when every bound frozen obligation has obligation_kind behavior or quality. Constraint obligations and rules about RED construction, failure-marker emission, validation commands, write scope, fixtures, or harness integrity must retain a failure intent but use the appropriate non-expected-red family. Governance classification does not change V3 runtime-marker eligibility. "
            "Each slice_hint: obligation_ids[], production_owners[], verification_lane unit|integration|matrix|runtime, behavior_change, affected_subjects[], state_transition, rollback_scope{production_paths[],state_or_schema_compatibility}, allowed_write_paths[], execution_snapshot_paths[], planned_new_files[], terminal_predicate, forbidden_paths[], validation_commands as argv arrays. Paths must be repository-relative POSIX. Existing production owners must point to real repository files. A genuinely new non-test production owner must be listed in all three fields production_owners, allowed_write_paths, and planned_new_files; do not invent a path that is not declared there. Test files remain execution snapshots/planned files and can never be production owners. Derived evidence contracts must always have authorizes=[]. Preserve the actual frozen requirement scope; do not inject another package's Consumer Manifest or replay requirements. "
            + phase_scope.prompt(root)
            + "When source_scope is present, include every source_scope.inputs path in each hint's execution_snapshot_paths. Scope is producer input, not worker-issued authority."
        ),
    )
    import task_bindings
    raw, changes = task_bindings.apply(root, payload, raw)
    if changes:
        record = {'schema': 'vdd.task-path-projection.v1', 'task_bindings_ref': task_bindings.description(root),
                  'changes': changes, 'authorizes': []}
        atomic_json(out_dir / '.compiler-work' / 'task-path-projections' / (sha256_value(record)[7:] + '.json'), record)
    raw_acceptances = raw.get("acceptances")
    raw_failures = raw.get("failure_intents")
    hints = raw.get("slice_hints")
    if not isinstance(raw_acceptances, list) or not raw_acceptances or not isinstance(raw_failures, list) or not raw_failures or not isinstance(hints, list) or not hints:
        raise ValueError("V3 worker output is incomplete")
    phase_scope.validate_hints(root, hints)
    obligation_by_id = {item["obligation_id"]: item for item in obligations}
    acceptances: list[dict[str, Any]] = []
    acceptance_by_obligation_set: dict[tuple[str, ...], str] = {}
    for item in raw_acceptances:
        if not isinstance(item, Mapping):
            raise ValueError("acceptance worker item is not object")
        obligation_ids = item.get("obligation_ids")
        if not isinstance(obligation_ids, list) or not obligation_ids or any(oid not in obligation_by_id for oid in obligation_ids):
            raise ValueError("acceptance obligation binding is invalid")
        for field in ("given", "when", "then"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError(f"acceptance {field} is missing")
        oracle = item.get("oracle")
        if not isinstance(oracle, Mapping) or not isinstance(oracle.get("observable"), str) or not isinstance(oracle.get("expected"), str) or not isinstance(oracle.get("forbidden"), list):
            raise ValueError("acceptance oracle is invalid")
        assertion_ids = item.get("assertion_ids")
        if not isinstance(assertion_ids, list) or not assertion_ids or any(not isinstance(x, str) or not x for x in assertion_ids):
            raise ValueError("acceptance assertion ids are invalid")
        source_refs = sorted({ref for oid in obligation_ids for ref in obligation_by_id[oid]["source_refs"]})
        normalized = {
            "obligation_ids": sorted(set(obligation_ids)), "source_refs": source_refs,
            "given": item["given"].strip(), "when": item["when"].strip(), "then": item["then"].strip(),
            "oracle": {"observable": oracle["observable"].strip(), "expected": oracle["expected"].strip(), "forbidden": list(oracle["forbidden"])},
            "assertion_ids": sorted(set(assertion_ids)),
        }
        aid = _stable_acceptance_id(normalized)
        normalized["acceptance_id"] = aid
        normalized["red_intent_ids"] = []
        key = tuple(normalized["obligation_ids"])
        if key in acceptance_by_obligation_set:
            raise ValueError("duplicate/overlapping acceptance semantic group")
        acceptance_by_obligation_set[key] = aid
        acceptances.append(normalized)
    failures: list[dict[str, Any]] = []
    for item in raw_failures:
        if not isinstance(item, Mapping):
            raise ValueError("failure intent item is not object")
        obligation_ids = item.get("obligation_ids")
        if not isinstance(obligation_ids, list) or not obligation_ids:
            raise ValueError("failure intent obligation binding missing")
        aid = acceptance_by_obligation_set.get(tuple(sorted(set(obligation_ids))))
        if not aid:
            raise ValueError("failure intent does not bind exactly one Acceptance")
        family = item.get("failure_family")
        if family not in FAILURE_FAMILIES:
            raise ValueError("failure intent family invalid")
        selector = item.get("selector_intent")
        failure_id = item.get("failure_id")
        if not isinstance(selector, str) or not selector.strip() or not isinstance(failure_id, str) or not failure_id.strip():
            raise ValueError("failure intent selector/failure id missing")
        normalized = {
            "acceptance_ids": [aid], "failure_id": failure_id.strip().upper(), "failure_family": family,
            "selector_intent": selector.strip(), "expected_outcome": "fail",
        }
        normalized["failure_intent_id"] = _stable_failure_intent_id(normalized)
        failures.append(normalized)
        next(acc for acc in acceptances if acc["acceptance_id"] == aid)["red_intent_ids"].append(normalized["failure_intent_id"])
    if any(not acc["red_intent_ids"] for acc in acceptances):
        raise ValueError("every Acceptance needs a RED intent")
    return sorted(acceptances, key=lambda x: x["acceptance_id"]), sorted(failures, key=lambda x: x["failure_intent_id"]), list(hints)


def semantic_preflight(obligations: Sequence[Mapping[str, Any]], acceptances: Sequence[Mapping[str, Any]], failures: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    findings: list[str] = []
    active = {item["obligation_id"] for item in obligations if item.get("status") == "active"}
    covered: set[str] = set()
    acceptance_ids = {item["acceptance_id"] for item in acceptances}
    for item in acceptances:
        obligation_ids = set(item.get("obligation_ids", []))
        covered |= obligation_ids
        if len({next(ob["subject"] for ob in obligations if ob["obligation_id"] == oid) for oid in obligation_ids}) > 1 and len(obligation_ids) > 1:
            findings.append(f"acceptance:{item['acceptance_id']}:overbroad-subject")
        if not item.get("assertion_ids") or not item.get("red_intent_ids"):
            findings.append(f"acceptance:{item['acceptance_id']}:unobservable")
    missing = active - covered
    if missing:
        findings.append("hard-uncovered:" + ",".join(sorted(missing)))
    failure_acceptances = {aid for item in failures for aid in item.get("acceptance_ids", [])}
    missing_red = acceptance_ids - failure_acceptances
    if missing_red:
        findings.append("acceptance-without-red:" + ",".join(sorted(missing_red)))
    return {"valid": not findings, "recommended_action": "continue" if not findings else "repair-vdd", "findings": findings}


def _compact_alignment_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Drop duplicated provenance fields when the worker transport nears its limit."""
    compact = dict(payload)
    source = payload.get("source_index")
    if isinstance(source, Mapping):
        compact["source_index"] = {
            "schema": source.get("schema"),
            "entries": [
                {key: entry.get(key) for key in ("requirement_id", "source_ref", "source_text", "source_order") if key in entry}
                for entry in source.get("entries", []) if isinstance(entry, Mapping)
            ],
            "companions": [
                {key: item.get(key) for key in ("repository_relative_source_path", "source_text") if key in item}
                for item in source.get("companions", []) if isinstance(item, Mapping)
            ],
        }
    compact["obligations"] = [
        {key: item.get(key) for key in (
            "obligation_id", "requirement_id", "source_refs", "subject", "trigger",
            "state_before", "state_after", "expected_behavior", "observable_result", "status",
        ) if key in item}
        for item in payload.get("obligations", []) if isinstance(item, Mapping)
    ]
    compact["non_active_obligation_context"] = [
        {key: item.get(key) for key in ("obligation_id", "requirement_id", "source_refs", "status", "unresolved_fragments") if key in item}
        for item in payload.get("non_active_obligation_context", []) if isinstance(item, Mapping)
    ]
    compact["acceptances"] = [
        {key: item.get(key) for key in (
            "acceptance_id", "obligation_ids", "source_refs", "given", "when", "then",
            "oracle", "assertion_ids", "red_intent_ids",
        ) if key in item}
        for item in payload.get("acceptances", []) if isinstance(item, Mapping)
    ]
    compact["failure_intents"] = [
        {key: item.get(key) for key in (
            "failure_intent_id", "acceptance_ids", "obligation_ids", "failure_family",
            "selector_intent", "expected_outcome",
        ) if key in item}
        for item in payload.get("failure_intents", []) if isinstance(item, Mapping)
    ]
    compact["transport_projection"] = "vdd-v4-alignment-compact-v1"
    return compact


def alignment_payload(source_index, obligations, acceptances, failures) -> dict[str, Any]:
    """ADR-0041: distinguish active proof targets from retained disposition context."""
    payload = {
        "alignment_scope": "active-obligation-acceptance-coverage.v1",
        "source_index": source_index,
        "obligations": [item for item in obligations if item.get("status") == "active"],
        "non_active_obligation_context": [item for item in obligations if item.get("status") != "active"],
        "acceptances": list(acceptances),
        "failure_intents": list(failures),
    }
    if len(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))) > 800_000:
        return _compact_alignment_payload(payload)
    return payload


ALIGNMENT_SCOPE_PROMPT = (
    " Coverage targets are exactly the active records in obligations. "
    "non_active_obligation_context retains deferred/excluded records and their unresolved fragments for context; "
    "do not demand Acceptance or RED intents for those records or include their IDs in covered/missing/invented arrays. "
    "Do not merge IDs, change status, or treat descriptive similarity as proof. Independently check every active "
    "obligation against its bound Acceptance and RED intent. Source recall remains a separate gate."
)


def semantic_align(*, root: Path, out_dir: Path, source_index: Mapping[str, Any], obligations: Sequence[Mapping[str, Any]], acceptances: Sequence[Mapping[str, Any]], failures: Sequence[Mapping[str, Any]], worker_cache: Mapping[str, Any] | None) -> dict[str, Any]:
    payload = alignment_payload(source_index, obligations, acceptances, failures)
    raw = invoke_worker(
        root=root, out_dir=out_dir, stage="v4", payload=payload, worker_cache=worker_cache,
        prompt=(
            "Independently align the frozen source to obligations, Acceptance and RED intents. Failure intents bind Acceptance IDs; evaluate the supplied Acceptance-to-RED links when classifying coverage. Do not read another worker's reasoning. Return covered_obligation_ids[], missing_obligation_ids[], invented_obligation_ids[], misaligned_acceptance_ids[], oracle_alignment object, repairs[]. A boolean valid may be included but is not authoritative."
            + ALIGNMENT_SCOPE_PROMPT
        ),
    )
    for key in ("covered_obligation_ids", "missing_obligation_ids", "invented_obligation_ids", "misaligned_acceptance_ids", "repairs"):
        if not isinstance(raw.get(key), list):
            raise ValueError(f"V4 {key} missing")
    known = {item["obligation_id"] for item in obligations if item.get("status") == "active"}
    # A full V4 response can exceed a worker's practical output budget.  Keep
    # V4 independent, but ask it to classify only the still-unreported frozen
    # IDs in bounded follow-up calls rather than treating truncation as proof
    # that those obligations are absent.
    reported = {item for item in raw["covered_obligation_ids"] if isinstance(item, str)}
    reported.update(item for item in raw["missing_obligation_ids"] if isinstance(item, str))
    for round_index in range(10):
        remaining = sorted(known - reported)
        if not remaining:
            break
        # Keep each repair response well below the worker's output budget.
        remaining_set = set(remaining[:40])
        narrowed_obligations = [item for item in obligations if item.get("obligation_id") in remaining_set]
        narrowed_acceptances = [item for item in acceptances if remaining_set.intersection(item.get("obligation_ids", []))]
        # V3 failure intents bind their Acceptance IDs, not obligation IDs.
        # Preserve the RED contract for each bounded V4 recheck by following
        # that normative binding; otherwise every recheck sees an empty RED
        # set and can only classify its obligations as missing.
        narrowed_acceptance_ids = {
            item.get("acceptance_id")
            for item in narrowed_acceptances
            if isinstance(item.get("acceptance_id"), str) and item.get("acceptance_id")
        }
        narrowed_failures = [
            item for item in failures
            if narrowed_acceptance_ids.intersection(item.get("acceptance_ids", []))
        ]
        supplement = invoke_worker(
            root=root, out_dir=out_dir, stage=f"v4-coverage-repair-{round_index}",
            payload=alignment_payload(source_index, narrowed_obligations, narrowed_acceptances, narrowed_failures),
            worker_cache=worker_cache,
            prompt=(
                "Independently classify EVERY active obligation in this bounded frozen input. Failure intents bind the supplied Acceptance IDs and are part of each obligation's RED contract. "
                "Return covered_obligation_ids[], missing_obligation_ids[], invented_obligation_ids[], "
                "misaligned_acceptance_ids[], oracle_alignment object, repairs[]. Do not omit an input ID."
                + ALIGNMENT_SCOPE_PROMPT
            ),
        )
        for key in ("covered_obligation_ids", "missing_obligation_ids", "invented_obligation_ids", "misaligned_acceptance_ids", "repairs"):
            if not isinstance(supplement.get(key), list):
                raise ValueError(f"V4 coverage repair {key} missing")
            raw[key].extend(supplement[key])
        reported.update(item for item in supplement["covered_obligation_ids"] if isinstance(item, str))
        reported.update(item for item in supplement["missing_obligation_ids"] if isinstance(item, str))
    covered = set(raw["covered_obligation_ids"])
    missing = set(raw["missing_obligation_ids"])
    invented = set(raw["invented_obligation_ids"])
    misaligned = set(raw["misaligned_acceptance_ids"])
    findings: list[str] = []
    if known - covered:
        findings.append("v4:active-not-covered:" + ",".join(sorted(known - covered)))
    if missing:
        findings.append("v4:missing:" + ",".join(sorted(missing)))
    if invented:
        findings.append("v4:invented:" + ",".join(sorted(invented)))
    if misaligned:
        findings.append("v4:misaligned-acceptance:" + ",".join(sorted(misaligned)))
    return {"valid": not findings, "findings": findings, "worker": dict(raw)}


def exact_cover(obligations: Sequence[Mapping[str, Any]], acceptances: Sequence[Mapping[str, Any]], failures: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    obligation_by_id = {item["obligation_id"]: item for item in obligations}
    failure_by_id = {item["failure_intent_id"]: item for item in failures}
    edges: list[dict[str, Any]] = []
    for acceptance in acceptances:
        for oid in acceptance["obligation_ids"]:
            obligation = obligation_by_id[oid]
            if obligation.get("status") != "active":
                continue
            for source_ref in sorted(set(obligation["source_refs"]) & set(acceptance["source_refs"])):
                for fid in acceptance["red_intent_ids"]:
                    failure = failure_by_id[fid]
                    if acceptance["acceptance_id"] not in failure["acceptance_ids"]:
                        raise ValueError("V5 failure/Acceptance edge mismatch")
                    edges.append({
                        "requirement_id": obligation["requirement_id"], "obligation_id": oid,
                        "acceptance_id": acceptance["acceptance_id"], "source_ref": source_ref,
                        "failure_intent_id": fid,
                    })
    active = {item["obligation_id"] for item in obligations if item.get("status") == "active"}
    if {edge["obligation_id"] for edge in edges} != active:
        raise ValueError("V5 hard-uncovered obligation")
    if {edge["acceptance_id"] for edge in edges} != {item["acceptance_id"] for item in acceptances}:
        raise ValueError("V5 orphan Acceptance")
    return sorted(edges, key=lambda e: tuple(e[k] for k in ("requirement_id", "obligation_id", "acceptance_id", "source_ref", "failure_intent_id")))


def _hint_for_acceptance(hints: Sequence[Mapping[str, Any]], acceptance: Mapping[str, Any]) -> Mapping[str, Any]:
    target = set(acceptance["obligation_ids"])
    matches = [hint for hint in hints if isinstance(hint, Mapping) and set(hint.get("obligation_ids", [])) == target]
    if len(matches) != 1:
        raise ValueError(f"Acceptance {acceptance['acceptance_id']} requires exactly one slice hint")
    return matches[0]


def _validate_paths(values: Any, label: str, *, nonempty: bool = False) -> list[str]:
    if not isinstance(values, list) or (nonempty and not values) or any(not isinstance(x, str) or not x for x in values):
        raise ValueError(f"{label} must be string list")
    return [safe_relative(x) for x in values]


def project_slice_dependencies(obligations: Sequence[Mapping[str, Any]], slices: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Project only explicit obligation dependencies onto executable slices."""
    obligation_to_slice = {
        obligation_id: slice_item["slice_id"]
        for slice_item in slices
        for obligation_id in slice_item["obligation_ids"]
    }
    obligation_by_id = {item["obligation_id"]: item for item in obligations}
    for slice_item in slices:
        dependencies = {
            obligation_to_slice[dependency]
            for obligation_id in slice_item["obligation_ids"]
            for dependency in obligation_by_id.get(obligation_id, {}).get("depends_on", [])
            if dependency in obligation_to_slice and obligation_to_slice[dependency] != slice_item["slice_id"]
        }
        slice_item["depends_on"] = sorted(dependencies)
    return list(slices)


def partition_slices(obligations: Sequence[Mapping[str, Any]], acceptances: Sequence[Mapping[str, Any]], failures: Sequence[Mapping[str, Any]], hints: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Mapping[str, Any]]]:
    failure_by_acceptance = {aid: [] for aid in [a["acceptance_id"] for a in acceptances]}
    for failure in failures:
        for aid in failure["acceptance_ids"]:
            failure_by_acceptance.setdefault(aid, []).append(failure)
    buckets: dict[str, list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = {}
    hint_by_acceptance: dict[str, Mapping[str, Any]] = {}
    for acceptance in acceptances:
        hint = _hint_for_acceptance(hints, acceptance)
        hint_by_acceptance[acceptance["acceptance_id"]] = hint
        owners = _validate_paths(hint.get("production_owners"), "production_owners", nonempty=True)
        allowed = _validate_paths(hint.get("allowed_write_paths"), "allowed_write_paths")
        snapshots = _validate_paths(hint.get("execution_snapshot_paths"), "execution_snapshot_paths", nonempty=True)
        planned = _validate_paths(hint.get("planned_new_files", []), "planned_new_files")
        lane = hint.get("verification_lane")
        if lane not in LANES:
            raise ValueError("slice hint verification_lane invalid")
        transition = hint.get("state_transition")
        if not isinstance(transition, str) or not transition:
            raise ValueError("slice hint state_transition missing")
        families = sorted({f["failure_family"] for f in failure_by_acceptance[acceptance["acceptance_id"]]})
        key = sha256_value({"owners": sorted(owners), "lane": lane, "transition": transition, "families": families, "snapshots": sorted(snapshots), "allowed": sorted(allowed), "planned": sorted(planned)})
        buckets.setdefault(key, []).append((acceptance, hint))
    slices: list[dict[str, Any]] = []
    for number, key in enumerate(sorted(buckets), start=1):
        pairs = buckets[key]
        acceptance_ids = sorted(a["acceptance_id"] for a, _ in pairs)
        obligation_ids = sorted({oid for a, _ in pairs for oid in a["obligation_ids"]})
        related_failures = [f for f in failures if set(f["acceptance_ids"]) & set(acceptance_ids)]
        first_hint = pairs[0][1]
        production_owners = sorted({p for _, h in pairs for p in _validate_paths(h.get("production_owners"), "production_owners", nonempty=True)})
        allowed_write_paths = sorted({p for _, h in pairs for p in _validate_paths(h.get("allowed_write_paths"), "allowed_write_paths")})
        execution_snapshot_paths = sorted({p for _, h in pairs for p in _validate_paths(h.get("execution_snapshot_paths"), "execution_snapshot_paths", nonempty=True)})
        planned_new_files = sorted({p for _, h in pairs for p in _validate_paths(h.get("planned_new_files", []), "planned_new_files")})
        affected = sorted({x for _, h in pairs for x in h.get("affected_subjects", []) if isinstance(x, str) and x})
        selectors = sorted({f["selector_intent"] for f in related_failures})
        assertions = sorted({x for a, _ in pairs for x in a["assertion_ids"]})
        rollback_paths = sorted({p for _, h in pairs for p in _validate_paths((h.get("rollback_scope") or {}).get("production_paths", []), "rollback.production_paths")})
        behavior_change = " | ".join(sorted({str(h.get("behavior_change") or "").strip() for _, h in pairs if str(h.get("behavior_change") or "").strip()}))
        terminal_values = {str(h.get("terminal_predicate") or "").strip() for _, h in pairs}
        if len(terminal_values) != 1 or not next(iter(terminal_values)):
            raise ValueError("bucket terminal predicates are incompatible")
        rollback_compat = {str((h.get("rollback_scope") or {}).get("state_or_schema_compatibility") or "").strip() for _, h in pairs}
        if len(rollback_compat) != 1 or not next(iter(rollback_compat)):
            raise ValueError("bucket rollback compatibility is incompatible")
        lane = first_hint["verification_lane"]
        transition = first_hint["state_transition"]
        slice_id = f"S{number}"
        slice_input_hash = sha256_value({"bucket": key, "acceptance_ids": acceptance_ids, "obligation_ids": obligation_ids})
        slices.append({
            "slice_id": slice_id, "slice_input_hash": slice_input_hash,
            "obligation_ids": obligation_ids, "acceptance_ids": acceptance_ids,
            "failure_intent_ids": sorted(f["failure_intent_id"] for f in related_failures),
            "production_owners": production_owners, "verification_lane": lane,
            "behavior_change": behavior_change or "Implement the bound Acceptance behaviors",
            "affected_subjects": affected or production_owners, "state_transition": transition,
            "proof": {"acceptance_ids": acceptance_ids, "selector_intents": selectors, "assertion_ids": assertions},
            "rollback_scope": {"production_paths": rollback_paths or production_owners, "state_or_schema_compatibility": next(iter(rollback_compat))},
            "allowed_write_paths": allowed_write_paths, "execution_snapshot_paths": execution_snapshot_paths,
            "planned_new_files": planned_new_files, "terminal_predicate": next(iter(terminal_values)),
        })
    return project_slice_dependencies(obligations, slices), hint_by_acceptance


def final_cover(pre_edges: Sequence[Mapping[str, Any]], slices: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    slice_for_acceptance: dict[str, Mapping[str, Any]] = {}
    for slice_item in slices:
        for aid in slice_item["acceptance_ids"]:
            if aid in slice_for_acceptance:
                raise ValueError("Acceptance appears in multiple slices")
            slice_for_acceptance[aid] = slice_item
    for edge in pre_edges:
        selected = slice_for_acceptance.get(edge["acceptance_id"])
        if selected is None:
            raise ValueError("V6A cannot bind V5 edge to slice")
        result.append({
            **dict(edge), "slice_id": selected["slice_id"], "verification_lane": selected["verification_lane"],
            "terminal_predicate": selected["terminal_predicate"], "stage_scope": list(STAGE_SCOPE),
        })
    if len(result) != len(pre_edges):
        raise ValueError("V6A does not preserve V5 cardinality")
    return result


def _validation_commands(hint: Mapping[str, Any]) -> list[list[str]]:
    commands = hint.get("validation_commands")
    if not isinstance(commands, list) or not commands:
        raise ValueError("slice hint validation_commands missing")
    normalized: list[list[str]] = []
    for command in commands:
        if not isinstance(command, list) or not command or any(not isinstance(part, str) or not part for part in command):
            raise ValueError("validation command must be argv array")
        normalized.append(list(command))
    return normalized


def feasibility(root: Path, slices: Sequence[Mapping[str, Any]], acceptances: Sequence[Mapping[str, Any]], failures: Sequence[Mapping[str, Any]], hints_by_acceptance: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    findings: list[str] = []
    acceptance_by_id = {a["acceptance_id"]: a for a in acceptances}
    failure_by_id = {f["failure_intent_id"]: f for f in failures}
    for slice_item in slices:
        sid = slice_item["slice_id"]
        allowed = set(slice_item["allowed_write_paths"])
        planned = set(slice_item["planned_new_files"])
        existing_owner = False
        planned_owner = False
        for owner in slice_item["production_owners"]:
            if owner not in allowed:
                findings.append(f"{sid}:owner-outside-write-set:{owner}")
            path = (root / owner).resolve()
            try:
                path.relative_to(root.resolve())
            except ValueError:
                findings.append(f"{sid}:owner-escape:{owner}")
                continue
            if _artifact_io_path(path).is_file() and not _artifact_io_path(path).is_symlink():
                existing_owner = True
            elif owner in planned and not owner.startswith(("tests/", "scripts/sc/tests/", "PhaseA.Platform.Tests/")):
                planned_owner = True
            else:
                findings.append(f"{sid}:owner-missing:{owner}")
        test_only_guard = test_only_surface(slice_item,
            [failure_by_id[fid] for fid in slice_item["failure_intent_ids"]])
        # Final semantic validation additionally requires governance/constraint
        # obligations; V7 only checks this bounded test-only execution surface.
        if not existing_owner and not planned_owner and not test_only_guard:
            findings.append(f"{sid}:no-real-production-entry")
        for snapshot in slice_item["execution_snapshot_paths"]:
            path = (root / selector_file_path(snapshot)).resolve()
            if not _artifact_io_path(path).is_file() or _artifact_io_path(path).is_symlink():
                findings.append(f"{sid}:selector-target-missing:{snapshot}")
        for fid in slice_item["failure_intent_ids"]:
            selector = failure_by_id[fid]["selector_intent"].lower()
            if selector.strip().rstrip(".;") in {"assert false", "always fail", "exit 1", "raise assertionerror"}:
                findings.append(f"{sid}:fixed-failure-selector:{fid}")
        for aid in slice_item["acceptance_ids"]:
            hint = hints_by_acceptance[aid]
            try:
                _validation_commands(hint)
            except ValueError as exc:
                findings.append(f"{sid}:{exc}")
            acceptance = acceptance_by_id[aid]
            if not acceptance.get("assertion_ids"):
                findings.append(f"{sid}:acceptance-unobservable:{aid}")
    return {"valid": not findings, "recommended_action": "plan-ready" if not findings else "repair-vdd", "findings": findings}


def agent_contexts(slices: Sequence[Mapping[str, Any]], obligations: Sequence[Mapping[str, Any]], acceptances: Sequence[Mapping[str, Any]], hints_by_acceptance: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    obligation_by_id = {o["obligation_id"]: o for o in obligations}
    acceptance_by_id = {a["acceptance_id"]: a for a in acceptances}
    result: list[dict[str, Any]] = []
    for slice_item in slices:
        source_refs = sorted({ref for oid in slice_item["obligation_ids"] for ref in obligation_by_id[oid]["source_refs"]})
        requirement_ids = sorted({obligation_by_id[oid]["requirement_id"] for oid in slice_item["obligation_ids"]})
        forbidden = sorted({p for aid in slice_item["acceptance_ids"] for p in _validate_paths(hints_by_acceptance[aid].get("forbidden_paths", []), "forbidden_paths")})
        commands: list[list[str]] = []
        for aid in slice_item["acceptance_ids"]:
            for command in _validation_commands(hints_by_acceptance[aid]):
                if command not in commands:
                    commands.append(command)
        result.append({
            "slice_id": slice_item["slice_id"], "requirement_ids": requirement_ids,
            "obligation_ids": list(slice_item["obligation_ids"]), "acceptance_ids": list(slice_item["acceptance_ids"]),
            "source_refs": source_refs, "contracts": ["vdd.semantic-plan-bundle.v1", slice_item["terminal_predicate"]],
            "allowed_paths": list(slice_item["allowed_write_paths"]), "forbidden_paths": forbidden,
            "selector_intents": list(slice_item["proof"]["selector_intents"]), "validation_commands": commands,
        })
    return result


def compile_plan(*, requirements: Path, out_dir: Path, companions: Sequence[Path] = (), profile: str = "standard", worker_cache: Mapping[str, Any] | None = None, recommendation_only: bool = False) -> dict[str, Any]:
    if profile not in {"standard", "resumable", "self-hosted"}:
        raise ValueError("VDD plan-shape profile is invalid")
    root = repository_root(requirements.parent)
    source_index = build_source_index(root, requirements, companions)
    preflight = source_preflight(root, source_index)
    if not preflight["valid"]:
        return {"status": "repair-vdd", "stage": "V0A", "source_index": source_index, "preflight": preflight}
    if recommendation_only:
        return {"status": "recommendation-only", "recommended_action": "compile-v1", "profile": profile, "source_index_sha256": source_index["sha256"], "model_called": False, "writes_performed": False}
    obligations = stage_call(out_dir, "V1", compile_obligations, root=root, out_dir=out_dir, source_index=source_index, worker_cache=worker_cache)
    guard = stage_call(out_dir, "V2", guard_obligations, source_index, obligations)
    if not guard["valid"]:
        return {"status": "repair-vdd", "stage": "V2", "findings": guard["findings"]}
    acceptances, failures, hints = stage_call(out_dir, "V3", compile_acceptances, root=root, out_dir=out_dir, obligations=obligations, worker_cache=worker_cache)
    plan_preflight = stage_call(out_dir, "V3A", semantic_preflight, obligations, acceptances, failures)
    if not plan_preflight["valid"]:
        return {"status": "repair-vdd", "stage": "V3A", "findings": plan_preflight["findings"]}
    alignment = stage_call(out_dir, "V4", semantic_align, root=root, out_dir=out_dir, source_index=source_index, obligations=obligations, acceptances=acceptances, failures=failures, worker_cache=worker_cache)
    if not alignment["valid"]:
        return {"status": "repair-vdd", "stage": "V4", "findings": alignment["findings"]}
    pre_edges = stage_call(out_dir, "V5", exact_cover, obligations, acceptances, failures)
    slices, hints_by_acceptance = stage_call(out_dir, "V6", partition_slices, obligations, acceptances, failures, hints)
    final_edges = stage_call(out_dir, "V6A", final_cover, pre_edges, slices)
    contexts = stage_call(out_dir, "agent-context", agent_contexts, slices, obligations, acceptances, hints_by_acceptance)
    feasibility_result = stage_call(out_dir, "V7", feasibility, root, slices, acceptances, failures, hints_by_acceptance)
    if not feasibility_result["valid"]:
        # ADR-0041: preserve the exact rejected candidate for bounded authoring
        # repair. This diagnostic is not a published plan or worker cache.
        candidate = {"schema": "vdd.rejected-execution-candidate.v1", "authorizes": [],
                     "source_index_sha256": source_index["sha256"],
                     "obligations": obligations, "acceptances": acceptances,
                     "failure_intents": failures, "slice_hints": hints,
                     "slices": slices, "findings": feasibility_result["findings"]}
        identity = sha256_value(candidate).removeprefix("sha256:")
        path = out_dir / ".compiler-work" / "rejected-execution-candidates" / (identity + ".json")
        if not _artifact_io_path(path).exists():
            atomic_json(path, candidate)
        elif json.loads(_artifact_io_path(path).read_text(encoding="utf-8")) != candidate:
            raise ValueError("rejected execution candidate collision")
        return {"status": "repair-vdd", "stage": "V7", "findings": feasibility_result["findings"],
                "rejected_candidate": {"path": str(path.relative_to(out_dir)), "sha256": sha256_value(candidate)}}
    plan_id = "PLAN-" + sha256_value({"source": source_index["sha256"], "profile": profile})[7:19].upper()
    bundle = {
        "schema_version": "vdd.semantic-plan-bundle.v1", "plan_id": plan_id, "profile": profile,
        "obligations": obligations, "acceptances": acceptances, "failure_intents": failures,
        "pre_slice_coverage": pre_edges, "slices": slices, "final_plan_coverage": final_edges,
        "agent_contexts": contexts,
    }
    # ADR-0041: project probe intent without claiming current behavior or running tests.
    from semantic_behavior_contract import SCHEMA, project_deferred, project_intents
    bundle["behavior_routing"] = {
        "schema": SCHEMA,
        "intents": project_intents(bundle),
        "deferred": project_deferred(bundle),
    }
    from semantic_phase_source_scope import description, validate_bundle
    scope_binding = description(root)
    if scope_binding is not None:
        bundle['source_scope'] = scope_binding
    validate_bundle(root, bundle)
    import task_bindings
    binding = task_bindings.description(root)
    if binding is not None:
        bundle['task_bindings_ref'] = binding
    task_bindings.validate_bundle(root, bundle)
    valid, findings = stage_call(out_dir, "final-validation", validate_semantic_bundle, bundle)
    if not valid:
        return {"status": "repair-vdd", "stage": "final-validation", "findings": findings}
    from quick_dev_handoff import handoff_findings
    handoff_errors = handoff_findings(bundle, workspace=root)
    if handoff_errors:
        # Preserve an independently validated *semantic* candidate for the
        # execution-only repair path.  This is deliberately not a plan
        # publication: Quick Dev cannot consume it and it has no lifecycle
        # authority.  Without this sidecar the handoff repair has no exact
        # bundle to repair, while its old predecessor rule requires a bundle
        # that cannot be published until the very handoff defects are fixed.
        digest = sha256_value(bundle)[7:31]
        pending = out_dir / ".compiler-work" / "semantic-handoff-pending" / digest
        for name, value in {
            "source-index": source_index, "obligations": obligations,
            "acceptances": acceptances, "failure-intents": failures,
            "pre-slice-coverage": pre_edges, "slices": slices,
            "final-plan-coverage": final_edges, "semantic-alignment": alignment,
            "feasibility": feasibility_result, "semantic-plan-bundle": bundle,
        }.items():
            atomic_json(pending / (name + ".v1.json"), value)
        for context in contexts:
            atomic_json(pending / "agent-context" / context["slice_id"] / "agent-context.json", context)
        pending_receipt = {
            "schema": "vdd.semantic-handoff-pending.v1", "authorizes": [],
            "semantic_plan_sha256": sha256_value(bundle),
            "origin_out_dir": out_dir.resolve().relative_to(root.resolve()).as_posix(),
            "findings": handoff_errors,
        }
        atomic_json(pending / "semantic-handoff-pending.v1.json", pending_receipt)
        atomic_json(pending / "compiler-state.v1.json", {
            "schema": "vdd.compiler-state.v1", "plan_id": plan_id,
            "state": "semantic-validated-pending-handoff",
            "completed_stages": ["V0", "V0A", "V1", "V2", "V3", "V3A", "V5", "V6", "V6A", "V7", "final-validation"],
            "semantic_plan_sha256": sha256_value(bundle),
        })
        return {"status": "repair-vdd", "stage": "quick-dev-handoff", "findings": handoff_errors,
                "semantic_handoff_pending": pending.resolve().relative_to(root.resolve()).as_posix()}
    atomic_json(out_dir / "source-index.v1.json", source_index)
    atomic_json(out_dir / "obligations.v1.json", obligations)
    atomic_json(out_dir / "acceptances.v1.json", acceptances)
    atomic_json(out_dir / "failure-intents.v1.json", failures)
    atomic_json(out_dir / "pre-slice-coverage.v1.json", pre_edges)
    atomic_json(out_dir / "slices.v1.json", slices)
    atomic_json(out_dir / "final-plan-coverage.v1.json", final_edges)
    atomic_json(out_dir / "semantic-alignment.v1.json", alignment)
    atomic_json(out_dir / "feasibility.v1.json", feasibility_result)
    for context in contexts:
        atomic_json(out_dir / "agent-context" / context["slice_id"] / "agent-context.json", context)
    atomic_json(out_dir / "semantic-plan-bundle.v1.json", bundle)
    state = {"schema": "vdd.compiler-state.v1", "plan_id": plan_id, "state": "plan-ready", "completed_stages": ["V0", "V0A", "V1", "V2", "V3", "V3A", "V4", "V5", "V6", "V6A", "V7"], "semantic_plan_sha256": sha256_value(bundle)}
    atomic_json(out_dir / "compiler-state.v1.json", state)
    return {"status": "plan-ready", "plan_id": plan_id, "semantic_plan_sha256": sha256_value(bundle), "slices": [s["slice_id"] for s in slices]}
