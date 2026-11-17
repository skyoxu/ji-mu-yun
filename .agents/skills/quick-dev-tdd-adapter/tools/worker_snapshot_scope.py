"""ADR-0041: explicit scope for the trusted caller's Q6 worker.

This checks declared runtime inputs; it never claims an entire-repository or
adversarial sandbox audit. Model output remains non-authoritative. The stable
runner still owns descriptors, real execution, Q6 regressions and Q7/Q8.
"""
from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path, PurePosixPath
import re
import stat
from typing import Any, Mapping, Sequence

from runtime_evidence import (ROOT_KINDS, current_snapshot, safe_relative,
                              sha256_bytes, sha256_value)

SCHEMA = "quick-dev.worker-snapshot-scope.v1"
NO_DESCENT = {".git", ".pytest_cache", "__pycache__", ".venv", "venv", ".mypy_cache", ".ruff_cache"}


def _fail(reason: str) -> None:
    raise ValueError("worker snapshot scope: " + reason)


def _relative(value: Any) -> str:
    if not isinstance(value, str) or not value or ":" in value:
        _fail("unsafe relative path")
    result = safe_relative(value)
    if result in {"", "."} or NO_DESCENT.intersection(PurePosixPath(result).parts):
        _fail("root or excluded tree is not an admissible scope")
    return result


def _paths(roots: Sequence[Mapping[str, Any]]) -> list[str]:
    if not isinstance(roots, (list, tuple)) or len(roots) != len(ROOT_KINDS):
        _fail("exact eight roots required")
    if any(not isinstance(row, Mapping) for row in roots):
        _fail("malformed root")
    if sorted(row.get("root_kind", "") for row in roots) != sorted(ROOT_KINDS):
        _fail("exact unique root kinds required")
    paths = set()
    for row in roots:
        single, multiple = row.get("repository_relative_posix_path"), row.get("repository_relative_posix_paths")
        if isinstance(single, str) and multiple is None:
            paths.add(_relative(single))
        elif single is None and isinstance(multiple, list) and multiple:
            paths.update(_relative(value) for value in multiple)
        else:
            _fail("malformed root paths")
    return sorted(paths)


def _covered(path: str, prefixes: Sequence[str]) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


def build_scope(*, workspace: Path, roots: Sequence[Mapping[str, Any]], source_commit: str,
                base_commit: str | None, readonly_paths: Sequence[str]) -> dict[str, Any]:
    """The native owner adds its actual consumed inputs, never worker prose."""
    effective = deepcopy(list(roots))
    _paths(effective)
    readonly = sorted({_relative(path) for path in readonly_paths})
    resolver = Path(__file__).resolve()
    if resolver.is_relative_to(workspace.resolve()):
        readonly = sorted(set(readonly) | {_relative(resolver.relative_to(workspace.resolve()).as_posix())})
    transition = next(row for row in effective if row["root_kind"] == "plan_state_transition")
    prior = ([transition.pop("repository_relative_posix_path")]
             if "repository_relative_posix_path" in transition
             else transition.pop("repository_relative_posix_paths"))
    transition["repository_relative_posix_paths"] = sorted(set(prior) | set(readonly))
    return {"schema": SCHEMA, "roots": effective, "source_commit": source_commit,
            "base_commit": base_commit, "required_readonly_paths": readonly}


def validate_scope(scope: Mapping[str, Any], required_paths: Sequence[str]) -> list[str]:
    if not isinstance(scope, Mapping) or scope.get("schema") != SCHEMA or set(scope) != {
            "schema", "roots", "source_commit", "base_commit", "required_readonly_paths"}:
        _fail("unknown schema or fields")
    for value in (scope.get("source_commit"), scope.get("base_commit") or scope.get("source_commit")):
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is None:
            _fail("explicit Git source/base identity required")
    prefixes = _paths(scope["roots"])
    readonly = scope.get("required_readonly_paths")
    if not isinstance(readonly, list) or not readonly:
        _fail("native readonly inputs required")
    for raw in [*required_paths, *readonly]:
        path = _relative(raw)
        if not _covered(path, prefixes):
            _fail("declared path is not covered: " + path)
    return prefixes


def _metadata(root: Path, path: Path):
    path.relative_to(root)
    for node in (path, *path.parents):
        if node == root:
            break
        value = node.lstat()
        if stat.S_ISLNK(value.st_mode) or getattr(value, "st_file_attributes", 0) & 0x400:
            _fail("reparse path is not admissible")
    return path.lstat()


def _collect(root: Path, prefixes: Sequence[str]) -> dict[str, str]:
    state: dict[str, str] = {}
    size = 0

    def add(path: Path) -> None:
        nonlocal size
        relative = _relative(path.relative_to(root).as_posix())
        before = _metadata(root, path)
        if not stat.S_ISREG(before.st_mode):
            _fail("nonregular input")
        raw = path.read_bytes()
        after = _metadata(root, path)
        fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_mode")
        if any(getattr(before, field) != getattr(after, field) for field in fields):
            _fail("input changed while reading")
        if relative not in state:
            if len(state) >= 50000:
                _fail("file or byte budget exceeded")
            size += len(raw)
        if size > 512 * 1024 * 1024:
            _fail("file or byte budget exceeded")
        state[relative] = sha256_value({"bytes": sha256_bytes(raw), "executable": bool(after.st_mode & 0o111)})

    def failed(error):
        raise error

    for prefix in prefixes:
        target = root.joinpath(*PurePosixPath(prefix).parts)
        metadata = _metadata(root, target)
        if stat.S_ISREG(metadata.st_mode):
            add(target)
        elif stat.S_ISDIR(metadata.st_mode):
            for directory, dirs, files in os.walk(target, topdown=True, followlinks=False, onerror=failed):
                for name in dirs:
                    child = Path(directory) / name
                    _relative(child.relative_to(root).as_posix())
                    _metadata(root, child)
                for name in files:
                    add(Path(directory) / name)
        else:
            _fail("nonregular root")
    return dict(sorted(state.items()))


def scoped_snapshot(workspace: Path, scope: Mapping[str, Any], required_paths: Sequence[str]) -> dict[str, str]:
    root = workspace.resolve()
    prefixes = validate_scope(scope, required_paths)
    before = _collect(root, prefixes)
    # Retain native exact-root, Git delta and cross-boundary rename validation.
    try:
        current_snapshot(root, scope["roots"], source_commit=scope["source_commit"],
                         base_commit=scope["base_commit"])
    except ValueError as exc:
        _fail("native resolver refused: " + str(exc))
    if _collect(root, prefixes) != before:
        _fail("concurrent input change during snapshot")
    return before
