"""ADR-0041: advisory path overlap cannot create dependencies or reuse rights."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from toolchain import slice_impact as impact


def bundle():
    return {
        "schema_version": "vdd.semantic-plan-bundle.v1", "plan_id": "PLAN-TEST",
        "obligations": [
            {"obligation_id": "O-" + name, "depends_on": parents}
            for name, parents in (("A", []), ("B", ["O-A"]), ("C", ["O-B"]), ("D", []))
        ],
        "slices": [
            {"slice_id": name, "obligation_ids": ["O-" + name], "production_owners": [],
             "planned_new_files": [], "allowed_write_paths": [name + ".py"],
             "execution_snapshot_paths": ["tests/support.py"] if name in "AD" else [name + ".py"]}
            for name in "ABCD"
        ],
    }


def test_shared_fixture_and_dependency_chain_are_different():
    plan = bundle()
    plan["slices"][0]["production_owners"] = ["A.py"]
    plan["slices"][3]["planned_new_files"] = ["future.py"]
    pristine = json.dumps(plan)
    report = impact.analyze(plan, ["tests/support.py", "A.py", "future.py", "other.py", "A.py"])
    assert report["direct_slices"] == ["A", "D"]
    assert report["downstream_review_only"] == ["B", "C"]
    assert report["unmatched_paths"] == ["other.py"]
    assert report["matches"]["tests/support.py"] == {"execution_snapshot_paths": ["A", "D"]}
    assert report["matches"]["A.py"] == {"production_owners": ["A"], "allowed_write_paths": ["A"]}
    assert report["matches"]["future.py"] == {"planned_new_files": ["D"]}
    assert report["authorizes"] == []
    assert json.dumps(plan) == pristine
    isolated = impact.analyze(plan, ["D.py"])
    assert isolated["direct_slices"] == ["D"] and not isolated["downstream_review_only"]


def test_no_declaration_match_does_not_clear_execution_or_evidence():
    report = impact.analyze(bundle(), ["tests/support.py.bak"])
    assert report["direct_slices"] == report["downstream_review_only"] == []
    assert report["unmatched_paths"] == ["tests/support.py.bak"]
    assert report["authorizes"] == []


@pytest.mark.parametrize("fault", ["stale", "cycle", "missing_snapshot", "empty_snapshot", "invalid_paths"])
def test_bad_plan_is_not_an_empty_impact(fault):
    plan = bundle()
    if fault == "stale":
        plan["slices"][1]["depends_on"] = []
    elif fault == "cycle":
        plan["obligations"][0]["depends_on"] = ["O-C"]
    elif fault == "missing_snapshot":
        del plan["slices"][0]["execution_snapshot_paths"]
    elif fault == "empty_snapshot":
        plan["slices"][0]["execution_snapshot_paths"] = []
    else:
        plan["slices"][0]["production_owners"] = "helpers.py"
    with pytest.raises(ValueError):
        impact.analyze(plan, ["A.py"])


def test_committed_rename_covers_both_paths_without_using_dirty_files(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path).decode().strip()

    git("init", "-q")
    (tmp_path / "A.py").write_bytes(b"pass\n")
    git("add", "A.py")
    commit = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
              "-c", "commit.gpgsign=false", "commit", "-qm"]
    git(*commit, "first")
    before = git("rev-parse", "HEAD")
    git("mv", "A.py", "B.py")
    git(*commit, "second")
    (tmp_path / "D.py").write_bytes(b"pass\n")
    report = impact.analyze(bundle(), impact.changed_paths(tmp_path, before, git("rev-parse", "HEAD")))
    assert report["direct_slices"] == ["A", "B"]
    assert report["downstream_review_only"] == ["C"]
    with pytest.raises((subprocess.CalledProcessError, ValueError)):
        impact.changed_paths(tmp_path, before, "0" * 40)


def test_cli_rejects_duplicate_keys_and_preserves_plan_bytes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(impact, "ROOT", tmp_path)
    plan = tmp_path / "bundle.json"
    monkeypatch.setattr(sys, "argv", ["slice_impact", "--plan", plan.name, "--path", "tests\\support.py"])
    plan.write_text('{"slices":[],"slices":[]}', encoding="utf-8")
    assert impact.main() != 0
    failure = json.loads(capsys.readouterr().out)
    assert "duplicate" in failure["error"] and failure["authorizes"] == []
    original = json.dumps(bundle()).encode()
    plan.write_bytes(original)
    assert impact.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["direct_slices"] == ["A", "D"]
    assert result["plan_sha256"] == impact.digest(original)
    assert plan.read_bytes() == original
    monkeypatch.setattr(sys, "argv", ["slice_impact", "--plan", ".", "--path", "A.py"])
    assert impact.main() != 0
    assert json.loads(capsys.readouterr().out)["authorizes"] == []
