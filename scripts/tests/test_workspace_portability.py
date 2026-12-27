"""ADR-0041: clean checkouts own their validation inputs and their Git index."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest


ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "execution-plans/2026-07-15-repository-maintenance-tdd-adapter/tools"
read_only_index_tree = runpy.run_path(str(TOOLS / "isolated_test_repository.py"))["read_only_index_tree"]


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root).decode("utf-8").strip()


@pytest.fixture(autouse=True)
def isolate_git_repository(monkeypatch):
    # ADR-0041: a caller's Git hook must never redirect fixture writes into its own index.
    for name in git(ROOT, "rev-parse", "--local-env-vars").splitlines():
        monkeypatch.delenv(name, raising=False)


def test_native_inputs_survive_a_clean_checkout():
    registry = ".agents/skill-baselines/test-contract-migrations.v1.json"
    inputs = [registry, "docs/workflows/task-ledger-and-extensions.md",
              "scripts/task_extensions/legacy_protocol/fixture_support.py"]
    manifest = json.loads((ROOT / registry).read_bytes())
    for entry in [manifest["authority"], *manifest["archives"]]:
        inputs.append(entry["path"])
        assert hashlib.sha256((ROOT / entry["path"]).read_bytes()).hexdigest() == entry["sha256"]
    # Local files ignored by Git cannot satisfy a clean-checkout contract.
    git(ROOT, "ls-files", "--error-unmatch", "--", *inputs)


def commit(root, title):
    git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--quiet", "--no-gpg-sign", "-m", title)


@pytest.fixture
def primary(tmp_path):
    root = tmp_path / f"primary{os.pathsep}objects"
    git(tmp_path, "init", "--quiet", str(root))
    (root / "item").write_bytes(b"committed\n")
    git(root, "add", "item")
    commit(root, "base")
    return root


@pytest.mark.parametrize("linked", [False, True], ids=["standalone", "linked"])
def test_probe_uses_the_checkout_index_without_writing_it(tmp_path, monkeypatch, primary, linked):
    root = primary
    if linked:
        root = tmp_path / "linked checkout"
        git(primary, "worktree", "add", "--quiet", "--detach", str(root), "HEAD")
    (root / "item").write_bytes(b"staged\n")
    git(root, "add", "item")
    (root / "item").write_bytes(b"unstaged\n")
    indexes = [Path(git(p, "rev-parse", "--path-format=absolute", "--git-path", "index"))
               for p in {primary, root}]
    # Even a pending split-index conversion must stay out of the real Git directories.
    git(root, "config", "core.splitIndex", "true")
    before = {path: path.read_bytes() for path in indexes}
    shared = {p for index in indexes for p in index.parent.glob("sharedindex.*")}
    with monkeypatch.context() as env:
        if linked:
            env.setenv("GIT_DIR", str(primary / ".git"))
            env.setenv("GIT_INDEX_FILE", str(primary / ".git" / "index"))
        tree = read_only_index_tree(root)
    assert {path: path.read_bytes() for path in indexes} == before
    assert {p for index in indexes for p in index.parent.glob("sharedindex.*")} == shared
    assert subprocess.run(["git", "cat-file", "-e", tree], cwd=root).returncode != 0
    assert tree == git(root, "write-tree")


def test_identity_uses_one_checkout_for_head_index_and_scoped_paths(tmp_path, monkeypatch, primary):
    monkeypatch.syspath_prepend(str(TOOLS))
    # The repository contains several unrelated validators with the same module names.
    with patch.dict(sys.modules):
        for name in ("validate_all", "protocol_guards", "isolated_test_repository"):
            sys.modules.pop(name, None)
        import validate_all as validator

    (primary / "agentbuild.txt").write_bytes(b"source\n")
    (primary / "scripts").mkdir()
    tracked = Path("scripts/\u539f.py")
    (primary / tracked).write_bytes(b"old\n")
    git(primary, "add", "agentbuild.txt", "scripts")
    commit(primary, "inputs")
    linked = tmp_path / "linked"
    git(primary, "worktree", "add", "--quiet", "--detach", str(linked), "HEAD")
    (primary / "item").write_bytes(b"advance\n")
    git(primary, "add", "item")
    commit(primary, "different head")

    plan = linked / "execution-plans" / "fixture"
    schemas = plan / "schemas"
    schemas.mkdir(parents=True)
    for name in ("command-registry", "authority-manifest"):
        (schemas / (name + ".v1.json")).write_bytes(b"{}")
    (schemas / "predicate-artifact-closure.v1.json").write_bytes(
        b'{"candidate_hash_scope":{"members":["agentbuild.txt"]}}')
    (plan / "implementation-contract.v1.json").write_bytes(
        b'{"slices":[{"slice_id":"RMAP-S0","allowed_changes":{"production":["scripts/**"]}}]}')
    monkeypatch.setattr(validator, "REPOSITORY_ROOT", linked)
    monkeypatch.setattr(validator, "PLAN_ROOT", plan)

    before = validator.current_candidate_identity("RMAP-S0")
    assert before["head"] == git(linked, "rev-parse", "HEAD") != git(primary, "rev-parse", "HEAD")
    with monkeypatch.context() as env:
        env.setenv("GIT_DIR", str(primary / ".git"))
        env.setenv("GIT_WORK_TREE", str(primary))
        env.setenv("GIT_INDEX_FILE", str(primary / ".git/index"))
        assert validator.current_candidate_identity("RMAP-S0") == before
        (linked / tracked).write_bytes(b"changed\n")
        modified = validator.current_candidate_identity("RMAP-S0")
        (linked / "scripts/\u65b0.py").write_bytes(b"new\n")
        added = validator.current_candidate_identity("RMAP-S0")
    assert before["tracked_diff_hash"] != modified["tracked_diff_hash"]
    assert modified["untracked_manifest_hash"] != added["untracked_manifest_hash"]
    assert len({x["candidate_worktree_hash"] for x in (before, modified, added)}) == 3
    assert validator.current_candidate_identity("RMAP-S0") == added
