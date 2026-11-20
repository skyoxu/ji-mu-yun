"""ADR-0041: exercise the opt-in gap selector and existing receipt gate."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import skill_baseline as api
import skill_baseline_continuation as native
import skill_baseline_evidence as evidence
import skill_baseline_scheduler as scheduler
import skill_regression_modes as modes
import skill_regression_orchestrator as owner


def scoped_run(entries):
    obligations = {}
    groups = {}
    for group_id, selector, members, closure in entries:
        module = selector.split("::", 1)[0]
        groups[group_id] = {
            "selector": selector,
            "members": members,
            "input_contract": {
                "schema": evidence.INPUT_CONTRACT,
                "complete": closure is not None,
                "target_files": dict.fromkeys([module, *(closure or ())], "fixture"),
            },
            "row": {"target_id": group_id},
        }
        for oid in members:
            obligations[oid] = {"required": True, "selector": selector, "execution_context": {}}
    return {
        "run_id": "run",
        "plan": {"coverage_request_id": "scope", "obligations": obligations,
                 "physical_groups": groups, "batches": [{"groups": list(groups)}]},
    }


def test_only_disjoint_groups_and_never_split_shared_members(tmp_path, monkeypatch):
    alpha = "tests/Test_Alpha.py" if sys.platform == "win32" else "tests/test_alpha.py"
    approved = alpha + "::test_example[approved]"
    run = scoped_run([
        ("accepted", approved, ["old"], []),
        ("whole", "tests/test_alpha.py", ["whole"], []),
        ("complement", "tests/test_alpha.py::test_example[new]", ["exact"], []),
        ("shared", "tests/test_shared.py", ["quick", "vdd"], []),
        ("duplicate", "tests/test_shared.py", ["no-equivalence"], []),
        ("hidden", "tests/test_launcher.py::test_run", ["hidden"], ["tests/test_alpha.py"]),
        ("unknown", "tests/test_dynamic.py", ["unknown"], None),
        ("bad-launch", "tests/test_preflight.py", ["bad-launch"], []),
    ])
    inspected = []
    def inspect(api_, root, names, selectors):
        inspected.extend(selectors)
        return {"issues": [{"selector": "tests/test_preflight.py", "cause": "executable-unavailable"}]}
    monkeypatch.setattr(modes, "inspect", inspect)
    retained = {"old": {"nodes": [approved], "evidence_state": "passed"}}

    wanted, report = owner._admission_gap_selection(api, tmp_path, ["quick-dev", "vdd"], run, retained)

    assert wanted == ["exact", "quick", "vdd"]
    assert report["selected_groups"] == ["complement", "shared"]
    assert report["retained_obligations"] == 1
    assert report["blocked_groups"]["whole"]["overlap"] == [approved]
    assert report["blocked_groups"]["hidden"]["overlap"] == [approved]
    assert report["blocked_groups"]["duplicate"]["reason"].endswith("overlaps-pending-native-group")
    assert report["blocked_groups"]["unknown"]["reason"].endswith("execution-scope-unproven")
    assert report["blocked_groups"]["bad-launch"]["issues"][0]["cause"] == "executable-unavailable"
    assert "tests/test_dynamic.py" not in inspected
    assert "tests/test_alpha.py" not in inspected
    assert inspected.count("tests/test_shared.py") == 1


def test_mixed_physical_group_cannot_repeat_accepted_member(tmp_path):
    selector = "tests/test_shared.py"
    run = scoped_run([("shared", selector, ["quick", "vdd"], [])])
    wanted, report = owner._admission_gap_selection(
        api, tmp_path, ["quick-dev", "vdd"], run,
        {"quick": {"nodes": [selector + "::test_ready"], "evidence_state": "passed"}},
    )
    assert wanted == []
    assert report["blocked_groups"]["shared"]["obligations"] == ["vdd"]
    assert report["blocked_groups"]["shared"]["reason"].endswith("approved-instances-overlap")


@pytest.mark.parametrize("request_already_written", [False, True])
def test_resource_collision_and_invalid_receipt_use_native_serial_gate(tmp_path, monkeypatch, request_already_written):
    out = tmp_path / "logs" / "generation"
    entries = [
        ("locked", "tests/test_locked.py", ["locked"], []),
        ("shared", "tests/test_shared.py", ["quick", "vdd"], []),
        ("no-receipt", "tests/test_bad.py", ["no-receipt"], []),
        ("later", "tests/test_next.py", ["later"], []),
    ]
    run = scoped_run(entries)
    plan = run["plan"]
    plan.update(requested_selectors=[item[1] for item in entries], unknown_selectors=[],
                execution_policy={"mode": "reuse"})
    state = {**run, "claims": {}, "candidate_ref": {"candidate_sha256": "candidate"}}
    gap_report = {"selected_groups": [item[0] for item in entries], "blocked_groups": {}}
    proposed = {"coverage": plan, "reusable_claims": {}}
    monkeypatch.setattr(owner, "git_state", lambda *args, **kwargs: {"head": "head"})
    monkeypatch.setattr(owner, "_composition_parent", lambda *args, **kwargs: (
        proposed, out, {"admission_gaps": gap_report},
    ))
    monkeypatch.setattr(native, "regression_status", lambda *args, **kwargs: state)
    monkeypatch.setattr(native, "regression_control", lambda *args, **kwargs: None)
    monkeypatch.setattr(owner, "finish_run", lambda *args, **kwargs: {"status": "partial"})
    started = []
    def regression_run(*args, **kwargs):
        (out / "native").mkdir(parents=True)
        jobs = []
        for index, (gid, _, _, _) in enumerate(entries):
            directory = out / "native" / gid
            directory.mkdir()
            jobs.append({"group": gid, "groups": {gid: plan["physical_groups"][gid]}, "order": index,
                         "unit": gid, "target": gid, "budget_key": gid, "directory": directory,
                         "binding": {"run_id": "run", "coverage_request_id": "scope",
                                     "candidate_sha256": "candidate"}})
        def worker(job, _):
            gid = job["group"]
            started.append(gid)
            if gid != "locked" or request_already_written:
                (job["directory"] / "request.json").write_text("{}", encoding="utf-8")
            return gid
        def completed(job, gid):
            for member in plan["physical_groups"][gid]["members"]:
                if gid == "locked":
                    state["claims"][member] = {
                        "evidence_state": "incomplete", "origin": "none", "resource_keys": ["fixture"],
                        "reasons": ["resource-lease-held"],
                    }
                elif gid == "shared":
                    state["claims"][member] = {
                        "evidence_state": "passed", "origin": "fresh", "attempt_id": job["unit"],
                        "attempt": {"path": "fixture shared attempt"},
                    }
        scheduler.execute(jobs, worker, completed, workers=1, parallel_targets=[])
    monkeypatch.setattr(native, "regression_run", regression_run)

    result = owner.run(api, tmp_path, ["quick-dev", "vdd"], None, None, workers=1, batch=False,
                       resume_from="logs/parent/native/run.json", admission_gaps_only=True)

    report = api.read_json(tmp_path / result["admission_gaps_report"])
    assert started == (["locked"] if request_already_written else ["locked", "shared", "no-receipt"])
    assert report["outcomes"]["later"]["evidence_state"] == "not-dispatched"
    assert report["receipt_stop"]["invalid_obligations"] == [
        "locked" if request_already_written else "no-receipt"
    ]
    if not request_already_written:
        assert report["outcomes"]["quick"]["attempt"] == report["outcomes"]["vdd"]["attempt"]
        assert started.count("shared") == 1


def test_no_safe_gap_returns_inline_and_does_not_start_native(tmp_path, monkeypatch):
    report = {"selected_groups": [], "blocked_groups": {"whole": {"reason": "overlap"}}}
    monkeypatch.setattr(owner, "git_state", lambda *args, **kwargs: {"head": "head"})
    monkeypatch.setattr(owner, "_composition_parent", lambda *args, **kwargs: (
        None, tmp_path / "unclaimed", {"admission_gaps": report},
    ))
    monkeypatch.setattr(native, "regression_run", lambda *args, **kwargs: pytest.fail("unexpected dispatch"))

    result = owner.run(api, tmp_path, ["vdd"], None, None, workers=1, batch=False,
                       resume_from="logs/parent/native/run.json", admission_gaps_only=True)

    assert result == {**report, "status": "partial", "outcomes": {}}
    assert not (tmp_path / "unclaimed").exists()


def test_cli_option_is_explicit_and_ordinary_defaults_are_unchanged(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(api, "_test_runner_preflight", lambda *args: None)
    monkeypatch.setattr(api, "registered_skills", lambda *args: {"vdd": "fixture", "quick-dev": "fixture"})
    monkeypatch.setattr(modes, "run", lambda *args, **kw: seen.append(kw) or {"status": "partial"})
    monkeypatch.setattr(owner, "run", lambda *args, **kw: seen.append(kw) or {"status": "partial"})

    monkeypatch.setattr(sys, "argv", ["skill_baseline.py", "orchestrate-run", "--target", "test_example.py"])
    assert api.main() == 1
    assert seen.pop() == {"mode": "clean", "workers": 3, "batch": True,
                          "source_runs": None, "new_cycle": None, "cycle": None, "retry_review": None}
    monkeypatch.setattr(sys, "argv", ["skill_baseline.py", "orchestrate-run", "--mode", "reuse",
                                    "--resume-from", "logs/parent/native/run.json", "--admission-gaps-only"])
    assert api.main() == 1
    assert seen[-1]["admission_gaps_only"] is True
    assert seen[-1]["workers"] == 1 and seen[-1]["batch"] is False
    assert seen[-1]["resume_obligations"] == []
    monkeypatch.setattr(sys, "argv", ["skill_baseline.py", "orchestrate-run", "--mode", "clean",
                                    "--resume-from", "logs/parent/native/run.json", "--admission-gaps-only"])
    calls = len(seen)
    assert api.main() == 1 and len(seen) == calls
    assert "regression-admission-gaps-requires-composition-parent" in capsys.readouterr().out
