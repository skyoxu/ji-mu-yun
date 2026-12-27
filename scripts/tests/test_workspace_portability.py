"""ADR-0041: clean checkouts own their validation inputs and their Git index."""

import hashlib
import json
import runpy
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "execution-plans/2026-07-15-repository-maintenance-tdd-adapter/tools"
read_only_index_tree = runpy.run_path(str(TOOLS / "isolated_test_repository.py"))["read_only_index_tree"]


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root).decode("utf-8").strip()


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


@pytest.mark.parametrize("linked", [False, True], ids=["standalone", "linked"])
def test_probe_uses_the_checkout_index_without_writing_it(tmp_path, monkeypatch, linked):
    primary = tmp_path / "primary"
    git(tmp_path, "init", "--quiet", str(primary))
    (primary / "item").write_bytes(b"committed\n")
    git(primary, "add", "item")
    git(primary, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--quiet", "--no-gpg-sign", "-m", "base")
    root = primary
    if linked:
        root = tmp_path / "linked checkout"
        git(primary, "worktree", "add", "--quiet", "--detach", str(root), "HEAD")
    (root / "item").write_bytes(b"staged\n")
    git(root, "add", "item")
    (root / "item").write_bytes(b"unstaged\n")
    indexes = [Path(git(p, "rev-parse", "--path-format=absolute", "--git-path", "index"))
               for p in {primary, root}]
    before = {path: path.read_bytes() for path in indexes}
    with monkeypatch.context() as env:
        if linked:
            env.setenv("GIT_DIR", str(primary / ".git"))
            env.setenv("GIT_INDEX_FILE", str(primary / ".git" / "index"))
        tree = read_only_index_tree(root)
    assert {path: path.read_bytes() for path in indexes} == before
    assert subprocess.run(["git", "cat-file", "-e", tree], cwd=root).returncode != 0
    assert tree == git(root, "write-tree")
