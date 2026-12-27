from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path


def repository_git_environment() -> dict[str, str]:
    environment = dict(os.environ)
    # Hooks can export another checkout's index and object store.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        environment.pop(key, None)
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    return environment


def decode_git_paths(payload: bytes) -> list[str]:
    return [item.decode("utf-8") for item in payload.split(b"\0") if item]


def _git_paths(repository_root: Path, *arguments: str) -> list[str]:
    environment = repository_git_environment()
    result = subprocess.run(
        ["git", "-c", "core.longpaths=true", "-C", str(repository_root), *arguments],
        capture_output=True,
        check=True,
        env=environment,
        timeout=120,
    )
    payload = result.stdout.encode("utf-8") if isinstance(result.stdout, str) else result.stdout
    return decode_git_paths(payload)


def _copy_worktree_path(repository_root: Path, relative: str, clone_root: Path) -> None:
    source = repository_root / relative
    target = clone_root / relative
    if not source.exists():
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        shutil.copy2(source, target)


def _include_untracked_test_input(relative: str, plan: str) -> bool:
    excluded = (
        f"{plan}/.acceptance-snapshots/",
        f"{plan}/acceptance-inputs/",
        f"{plan}/acceptance-runs/",
        "knowledge/indexes/generations/",
        "logs/",
    )
    return not relative.startswith(excluded)


def _native_path(path: Path) -> Path:
    if os.name != "nt":
        return path
    rendered = os.path.abspath(str(path))
    if rendered.startswith("\\\\?\\"):
        return Path(rendered)
    if rendered.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + rendered[2:])
    return Path("\\\\?\\" + rendered)


def _clear_readonly_and_retry(operation, path: str, _exception) -> None:
    os.chmod(path, stat.S_IWRITE)
    operation(path)


def read_only_index_tree(repository_root: Path) -> str:
    # ADR-0041: this read-only index probe needs no drive-root write access.
    # The caller can select a persistent test scratch through normal tempfile.
    environment = repository_git_environment()
    # Git resolves the per-worktree index and shared object directory separately.
    paths = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--show-toplevel",
         "--git-path", "index", "--git-path", "objects"],
        cwd=repository_root, env=environment, capture_output=True, check=True, timeout=120,
    )
    top, source_index, source_objects = paths.stdout.decode("utf-8").splitlines()
    if not repository_root.samefile(top):
        raise ValueError("Index probe requires the repository root")
    temporary = Path(tempfile.mkdtemp(prefix="ri"))
    try:
        index = temporary / "index"
        objects = temporary / "objects"
        shutil.copy2(source_index, index)
        objects.mkdir()
        environment.update({
            "GIT_INDEX_FILE": str(index),
            "GIT_OBJECT_DIRECTORY": str(objects),
            # Git parses a list here. Quote the single object path even if it contains the separator.
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": json.dumps(source_objects, ensure_ascii=False),
        })
        result = subprocess.run(
            # A pending split-index conversion would create sharedindex.* in the real Git directory.
            ["git", "-c", "core.splitIndex=false", "write-tree"], cwd=repository_root, env=environment,
            capture_output=True, check=True, timeout=120,
        )
        return result.stdout.decode("ascii").strip()
    finally:
        native = _native_path(temporary)
        if native.exists():
            shutil.rmtree(native, onexc=_clear_readonly_and_retry)


@contextmanager
def isolated_test_repository(repository_root: Path, plan_root: Path):
    temporary = Path(tempfile.mkdtemp(prefix="r", dir=repository_root.anchor))
    try:
        clone_root = temporary / "repository"
        subprocess.run(
            [
                "git", "-c", "core.longpaths=true", "clone", "--quiet", "--shared",
                str(repository_root), str(clone_root),
            ],
            capture_output=True,
            check=True,
            timeout=180,
            env=repository_git_environment(),
        )
        plan = plan_root.relative_to(repository_root).as_posix()
        exact_roots = [
            plan,
            "agentbuild.txt",
            ".agents/skills/quick-dev-tdd-adapter",
            ".agents/skills/run-phase-bootstrap-review",
            ".agents/skills/vdd-execution-plan",
            "execution-plans/2026-07-07-phase-a-frontend-gdd-to-module-workflow-hardening",
            "execution-plans/2026-07-11-phase-frontend-boundary-hardening-execution-plan",
            "execution-plans/2026-07-12-llm-review-evidence-gate-hardening",
        ]
        for relative in _git_paths(repository_root, "ls-files", "-z", "--", *exact_roots):
            _copy_worktree_path(repository_root, relative, clone_root)
        changed = set(_git_paths(repository_root, "diff", "--name-only", "--no-ext-diff", "-z"))
        changed.update(_git_paths(repository_root, "diff", "--cached", "--name-only", "--no-ext-diff", "-z"))
        changed.update(
            relative
            for relative in _git_paths(repository_root, "ls-files", "--others", "--exclude-standard", "-z")
            if _include_untracked_test_input(relative, plan)
        )
        for relative in sorted(changed):
            _copy_worktree_path(repository_root, relative, clone_root)
        yield clone_root
    finally:
        native = _native_path(temporary)
        if native.exists():
            shutil.rmtree(native, onexc=_clear_readonly_and_retry)
