"""Merge handoff regressions, ADR-0041 and ADR-0042."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.toolchain import check_merge_candidate as gate


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "reviewed"
    root.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root).decode().strip()

    git("init", "-q")
    git("config", "core.autocrlf", "false")
    for path in [gate.READER, gate.RELEASE, ".gitignore", "plan/input.md", "binding.json"]:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"ignored\n" if path == ".gitignore" else b"{}")
    git("add", ".")
    git("-c", "user.name=test", "-c", "user.email=test@example.org",
        "-c", "commit.gpgsign=false", "commit", "-qm", "test")
    return root, git("rev-parse", "HEAD")


def test_untracked_plan_changed_binding_and_ignored_dependency(repo, tmp_path):
    root, head = repo
    source = tmp_path / "proof"
    (source / "plan").mkdir(parents=True)
    (source / "plan/input.md").write_bytes(b"{}")
    (source / "plan/new.md").write_bytes(b"missing")
    (source / "binding.json").write_bytes(b"{}\n")
    for base in (source, root):
        (base / "ignored").write_bytes(b"local")
    rows = gate.compare_inputs(root, head, source, ["plan", "binding.json", "ignored"])
    assert {p: row["state"] for p, row in rows.items()} == {
        "plan/input.md": "match", "plan/new.md": "not-in-commit",
        "binding.json": "different-bytes", "ignored": "not-in-commit"}


def test_reviewed_identity_and_clean_checkout(repo):
    root, head = repo
    assert gate.snapshot(root, head, head)
    with pytest.raises(ValueError, match="reviewed head"):
        gate.snapshot(root, head, "0" * 40)
    (root / "binding.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="dirty"):
        gate.snapshot(root, head, head)


@pytest.mark.parametrize("path", ["../plan", ".", ".git/config", "C:/root", "missing"])
def test_unresolved_or_external_source_blocks(tmp_path, path):
    with pytest.raises(ValueError):
        list(gate.source_files(tmp_path, [path]))


def test_check_both_even_if_first_refuses(repo, monkeypatch):
    root, head = repo
    calls = []

    def refuse(root, release, name):
        calls.append(name)
        raise ValueError("SKILL_ADMISSION:skill-core-changed")

    monkeypatch.setattr(gate, "admission", refuse)
    result = gate.check(root, head, head, None, [])
    assert calls == ["vdd", "quick-dev"]
    assert result["status"] == "blocked"
    assert len(result["errors"]) == 2


def test_receipt_must_match_manifest_and_full_scope(repo, monkeypatch):
    root, _ = repo
    source = dict(skill="vdd", status="admitted", passed=2, required=2, scope="full", waived=0)
    release = dict(skills={"vdd": dict(source_receipt=source, core_sha256="core")},
                   source_qualification_sha256="runtime")
    answer = dict(source, core_sha256="core", admission_subject="skill-content",
                  startup_reader_sha256=gate.digest(root / gate.READER),
                  runtime_qualification_sha256="runtime")
    monkeypatch.setattr(gate, "process", lambda *_: subprocess.CompletedProcess(
        [], 0, json.dumps(answer).encode()))
    assert gate.admission(root, release, "vdd") == answer
    answer["core_sha256"] = "wrong"
    with pytest.raises(ValueError):
        gate.admission(root, release, "vdd")
    answer["core_sha256"] = "core"
    source["scope"] = answer["scope"] = "targeted"
    with pytest.raises(ValueError):
        gate.admission(root, release, "vdd")
