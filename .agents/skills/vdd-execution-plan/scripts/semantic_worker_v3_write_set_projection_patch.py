"""Normalize repaired V3 owner/write-set identity without inventing paths.

This wrapper is intentionally transparent to future grouped projection keyword
arguments (for example refs_by_oid). It only unions already-declared owners into
allowed_write_paths and removes non-protected exact owner overlaps from
forbidden_paths. Protected prohibitions must reach the final scope gate.
"""
from __future__ import annotations

from typing import Any, Mapping

import semantic_worker_v3_group_repair_patch as grouped
from semantic_phase_source_scope import preserve_forbidden

_BASE_PROJECT = grouped._project


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, str) and item]


def normalize_projected_owner_write_sets(result: dict[str, Any]) -> dict[str, Any]:
    """ADR-0041: share existing canonicalization; preserve trusted prohibitions."""
    hints = result.get("slice_hints")
    if not isinstance(hints, list):
        return result
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(hints):
        if not isinstance(raw, Mapping):
            raise ValueError(f"V3 repaired slice hint {index} is not object")
        hint = dict(raw)
        owners = set(_strings(hint.get("production_owners")))
        allowed = set(_strings(hint.get("allowed_write_paths")))
        forbidden = set(_strings(hint.get("forbidden_paths")))
        hint["allowed_write_paths"] = sorted(allowed | owners)
        hint["forbidden_paths"] = sorted(forbidden - {p for p in owners if not preserve_forbidden(p)})
        normalized.append(hint)
    result["slice_hints"] = normalized
    return result


def project_with_owner_write_set(value: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    return normalize_projected_owner_write_sets(_BASE_PROJECT(value, **kwargs))


def install() -> None:
    grouped._project = project_with_owner_write_set


install()
