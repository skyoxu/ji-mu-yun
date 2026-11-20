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



@pytest.mark.parametrize("scenario", ["success", "missing-receipt", "owner-held"])
def test_real_opt_in_continuation_distinguishes_receipts_from_failed_dispatch(tmp_path, scenario):
    """Run the actual Windows CLI on its miniature frozen catalogue."""
    import copy
    import json
    import os
    import subprocess
    from time import perf_counter

    import skill_baseline_catalog as catalog
    from scripts.tests.test_skill_regression_orchestrator import fixture, git

    missing_receipt = scenario == "missing-receipt"
    root = fixture(tmp_path / "repo")
    policy_file = root / api.POLICY
    policy = api.read_json(policy_file)
    alpha, beta = policy["catalog"]["targets"]
    consumers = ("quick-dev", "vdd")

    def register(source, selector, members, indices):
        row = copy.deepcopy(source)
        row["target_id"] = catalog.target_id(selector)
        row["selector"] = selector
        row["required_by"] = list(members)
        template = source["consumers"][0]
        row["consumers"] = [dict(template, consumer=name,
            obligation_id=catalog.obligation_id(row["target_id"], name),
            legacy_index=indices[name], legacy_key=f"{name}:{indices[name]}")
            for name in members]
        return row

    gamma = "tests/test_feature.py::test_gamma"
    opaque = "tests/test_feature.py::test_opaque"
    policy["catalog"]["targets"] = [
        alpha,
        register(beta, beta["selector"], ("quick-dev",) if missing_receipt else consumers,
                 {name: 1 for name in consumers}),
        register(beta, gamma, ("vdd",) if missing_receipt else consumers,
                 {name: 1 if missing_receipt else 2 for name in consumers}),
        register(beta, opaque, ("vdd",), {"vdd": 2 if missing_receipt else 3}),
    ]
    policy["catalog"]["targets"][-1]["dependency_contract"]["status"] = "unknown"
    policy_file.write_text(json.dumps(policy), encoding="utf-8")
    beta_body = "    os._exit(17)\n" if missing_receipt else "    assert True\n"
    source = ("import os\n"
              "from pathlib import Path\n"
              "def test_alpha():\n"
              "    marker = Path('logs/alpha-count.txt')\n"
              "    with marker.open('a', encoding='utf-8') as output:\n"
              "        output.write('alpha\\n')\n"
              "def test_beta():\n" + beta_body +
              "def test_gamma():\n"
              "    assert True\n"
              "def test_opaque():\n"
              "    raise AssertionError('opaque scope must not be started')\n")
    (root / "tests/test_feature.py").write_text(source, encoding="utf-8")
    git(root, "add", ".")
    git(root, "-c", "user.name=Regression Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-m", "Freeze bounded continuation fixture")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    env.pop(api.CHANNEL, None)

    def call(script, *args):
        return subprocess.run([sys.executable, "-X", "utf8", "-B", str(root / "scripts" / script), *args],
                              cwd=root, env=env, capture_output=True, text=True, encoding="utf-8",
                              timeout=180, shell=False)

    targets = [arg for row in policy["catalog"]["targets"] for arg in ("--target", row["selector"])]
    scoped = ("--mode", "reuse", "--workers", "1", "--no-batch")
    planned = call("skill_baseline.py", "orchestrate-plan", *scoped, *targets)
    assert planned.stdout, planned.stdout + planned.stderr
    plan = json.loads(planned.stdout.splitlines()[-1])
    seed_ids = [row["obligation_id"] for row in alpha["consumers"]]
    seeded = call("skill_regression_orchestrator.py", "run", *scoped, *targets,
                  "--out", "logs/seed", "--new-cycle", "bounded-fixture",
                  "--expected-plan-id", plan["plan_id"],
                  *(arg for oid in seed_ids for arg in ("--start-obligation", oid)))
    assert seeded.stdout, seeded.stdout + seeded.stderr
    first = json.loads(seeded.stdout.splitlines()[-1])
    assert first["status"] == "partial", first
    previous = api.read_json(root / first["run"])
    assert set(k for k, row in previous["claims"].items() if row["evidence_state"] == "passed") == set(seed_ids)
    assert previous["process_owner"]["processes_started"] == 1
    started = perf_counter()
    from contextlib import nullcontext
    scope_key = native._scope_lease_key(api, beta["selector"])
    held = (scheduler.budget_lease(api, root, scope_key, "logs/seed/native")
            if scenario == "owner-held" else nullcontext())
    with held:
        resumed = call("skill_baseline.py", "orchestrate-run", "--mode", "reuse",
                       "--resume-from", first["run"], "--admission-gaps-only")
    elapsed = perf_counter() - started
    assert resumed.stdout, resumed.stdout + resumed.stderr
    last_line = resumed.stdout.splitlines()[-1]
    resumed_result = json.loads(last_line[last_line.index("{"):])
    assert resumed_result["status"] == "partial", resumed_result
    if scenario == "owner-held":
        assert resumed_result["scheduling_preview"] is True
        assert resumed_result["saved_pass_obligations"] == 2
        assert resumed_result["retained_validation_performed"] is False
        assert resumed_result["retained_obligations"] == resumed_result["newly_accepted_obligations"] == 0
        assert resumed_result["outcomes"] == {}
        assert not (root / owner.COMPOSITION_GENERATIONS).exists()
        blocked = {row["selector"]: row for row in resumed_result["blocked_groups"].values()}
        assert blocked[beta["selector"]]["owner"]["run_id"] == previous["run_id"]
        assert blocked[gamma]["owner"]["lease"].endswith(scope_key + ".json")
        assert (root / "logs/alpha-count.txt").read_text(encoding="utf-8") == "alpha\n"
        (tmp_path / "bounded-batch-timings.json").write_text(json.dumps({
            "resume_wall_seconds": round(elapsed, 4), "physical_starts": 0,
            "preflight_timings": resumed_result["preflight_timings"]}), encoding="utf-8")
        return
    saved = api.read_json(root / resumed_result["run"])
    report = api.read_json(root / resumed_result["admission_gaps_report"])
    assert saved["run_id"] == previous["run_id"]
    assert saved["plan"]["coverage_request_id"] == previous["plan"]["coverage_request_id"]
    assert all(saved["claims"][oid] == previous["claims"][oid] for oid in seed_ids)
    assert (root / "logs/alpha-count.txt").read_text(encoding="utf-8") == "alpha\n"
    assert any(item["selector"] == opaque for item in report["blocked_groups"].values())
    native_dir = (root / resumed_result["run"]).parent
    requests = sorted(native_dir.glob("*/request.json"))
    assert len(requests) == (1 if missing_receipt else 2)
    picked = {oid: row for oid, row in saved["claims"].items() if row["evidence_state"] == "passed"}
    if missing_receipt:
        assert set(picked) == set(seed_ids)
        assert report["receipt_stop"]["invalid_obligations"]
        later, = policy["catalog"]["targets"][2]["consumers"]
        assert report["outcomes"][later["obligation_id"]]["evidence_state"] == "not-dispatched"
    else:
        assert len(picked) == 6
        assert report["receipt_stop"] is None
        for row in policy["catalog"]["targets"][1:3]:
            claims = [picked[item["obligation_id"]] for item in row["consumers"]]
            assert claims[0]["attempt"] == claims[1]["attempt"]
    native_tests = [api.read_json(req.parent / "exit.json")["elapsed_seconds"] for req in requests]
    phases = {
        "resume_wall_seconds": round(elapsed, 4),
        "native_test_seconds": native_tests,
        "previous_passes": len(seed_ids),
        "passes_read_back": len(picked),
        "physical_starts": len(requests),
        "receipt_stop": bool(report["receipt_stop"]),
    }
    if "preflight_timings" in report:
        phases["preflight_timings"] = report["preflight_timings"]
    (tmp_path / "bounded-batch-timings.json").write_text(json.dumps(phases, indent=2), encoding="utf-8")



@pytest.mark.parametrize("scenario", ["stable", "source-drift", "producer-blocked", "discovery-blocked"])
def test_coalesced_external_checks_preserve_owners_and_recheck_drift(tmp_path, monkeypatch, scenario):
    """One original proof still checks all live owners, with a drift fallback."""
    from collections import Counter

    root = tmp_path / "target"
    producer = tmp_path / "producer"
    discovery = tmp_path / "discovery"
    for path in (root, producer, discovery):
        path.mkdir()
    git_calls = Counter()
    guards = Counter()
    verified = []
    original = {"path": "logs/real-fixture-attempt.json", "sha256": "fixture"}
    ref = {"schema": owner.EXTERNAL_REFERENCE, "source_root": str(producer), "reference": original}
    contract = {"complete": True, "declaration": {"services": [], "dynamic_inputs": []}}
    obligation = {"target_id": "fixture", "selector": "tests/test_fixture.py",
                  "obligation_id": "obligation", "input_contract": contract,
                  "isolation": {"state_completeness": "complete"}, "execution_context": {}}
    plan = {"execution_policy": {"mode": "reuse"}, "obligations": {"obligation": obligation},
            "reuse_evidence_roots": [str(producer), str(discovery)],
            "physical_groups": {"group": {"members": ["obligation"], "row": {}}}}
    projection = {"evidence_state": "passed"}
    item = {**projection, "attempt": ref, "references": [ref], "historical_evidence_root": str(producer)}
    actual_claim = evidence.claim

    def git_state(api_, path):
        git_calls[path] += 1
        drifted = scenario == "source-drift" and path == producer and git_calls[path] > 1
        return {"head": "changed" if drifted else "original", "root": str(path)}

    def history(api_, path, *args, **kwargs):
        guards[path] += 1
        if ((scenario == "producer-blocked" and path == producer)
                or (scenario == "discovery-blocked" and path == discovery)):
            api.fail("fixture-live-owner-held")

    def claim(api_, path, coverage, received, reference, **options):
        if reference == original:
            assert path == producer and received["input_contract"] == contract
            return projection
        return actual_claim(api_, path, coverage, received, reference, **options)

    monkeypatch.setattr(owner, "git_state", git_state)
    monkeypatch.setattr(owner, "guard_reuse_history", history)
    monkeypatch.setattr(evidence, "input_contract", lambda *args: contract)
    monkeypatch.setattr(evidence, "claim", claim)
    monkeypatch.setattr(native, "verify_lineage_claim", lambda api_, path, *_: verified.append(path))

    def prepare():
        owner.validate_composition_retained(api, root, plan, {"obligation": item}, None,
                                            coalesce_external_checks=True)

    if scenario.endswith("-blocked"):
        with pytest.raises(ValueError, match="fixture-live-owner-held"):
            prepare()
        assert guards[producer if scenario == "producer-blocked" else discovery] == 1
        assert verified == []
        return
    prepare()
    if scenario == "stable":
        assert guards == {root: 1, producer: 1, discovery: 1}
        assert git_calls == {producer: 2, discovery: 1}
        assert verified == [producer]
    else:
        assert git_calls[producer] > 2 and guards[discovery] == 2
        assert verified == [producer, producer, root]


def test_all_eligible_physical_groups_use_one_selection(tmp_path, monkeypatch):
    entries = [(f"group-{i}", f"tests/test_gap_{i}.py", [f"claim-{i}"], []) for i in range(12)]
    inspected = []
    def inspect(api_, root, names, selectors):
        inspected.append(selectors)
        return {"issues": []}
    monkeypatch.setattr(modes, "inspect", inspect)
    run = scoped_run(entries)

    chosen, report = owner._admission_gap_selection(api, tmp_path, ["quick-dev", "vdd"], run, {})

    assert chosen == [members[0] for _, _, members, _ in entries]
    assert len(report["selected_groups"]) == 12
    assert len(inspected) == 1 and len(inspected[0]) == 12



@pytest.mark.parametrize("change", ["unheld", "lease-disappears", "input-changed", "origin-missing"])
def test_preview_uncertainty_falls_through(tmp_path, monkeypatch, change):
    selector = "tests/test_pending.py"
    run = scoped_run([("pending", selector, ["pending"], [])])
    contract = run["plan"]["physical_groups"]["pending"]["input_contract"]
    key = native._scope_lease_key(api, selector)
    path = tmp_path / "logs/workflow-unit-budgets/skill-baseline/.leases" / (key + ".json")
    output = tmp_path / "logs/known/native"
    output.mkdir(parents=True)
    if change != "origin-missing":
        api.atomic(output / "run-origin.json", {
            "schema": "toolchain.skill-regression-run-origin.v1", "run_id": "owner-run"})
    if change != "unheld":
        path.parent.mkdir(parents=True)
        api.atomic(path, {"schema": scheduler.LEASE, "budget_key": key, "pid": 123,
                          "owner_root": str(tmp_path), "acquisition_id": "fixture",
                          "output": "logs/known/native"})

    def current_contract(*_):
        if change == "lease-disappears":
            path.unlink()
        if change == "input-changed":
            return {**contract, "complete": False}
        return contract

    monkeypatch.setattr(evidence, "input_contract", current_contract)
    monkeypatch.setattr(owner, "git_state", lambda *args, **kwargs: {})
    assert owner._admission_gap_preview(api, tmp_path, {}, ["vdd"], run, {}) is None



def test_retained_candidate_view_rechecks_bytes_and_preserves_public_objects(tmp_path, monkeypatch):
    """Repeated parsing is optional, while content and subject checks stay live."""
    candidate = {"skills": {"vdd": {"suite": {"cases": {"tests/test_gap.py": "digest"}}}}}
    ref = evidence.store_candidate(api, tmp_path, candidate)
    parses = []
    loads = evidence.json.loads

    def count_parse(raw):
        parses.append(raw)
        return loads(raw)

    monkeypatch.setattr(evidence.json, "loads", count_parse)
    with evidence.retained_candidate_views():
        views = evidence._RETAINED_CANDIDATE_VIEWS.get()
        first = evidence._read_candidate_view(api, tmp_path, ref, views)
        assert evidence._read_candidate_view(api, tmp_path, ref, views) is first
        assert len(parses) == 1
        public = evidence.read_candidate(api, tmp_path, ref)
        public["skills"].clear()
        assert first == candidate
        with pytest.raises(ValueError, match="shared-candidate-subject"):
            evidence._read_candidate_view(api, tmp_path, {**ref, "candidate_sha256": "wrong"}, views)
        with evidence.retained_candidate_views(enabled=False):
            assert evidence._RETAINED_CANDIDATE_VIEWS.get() is None
        (tmp_path / ref["path"]).write_bytes(b"{}")
        with pytest.raises(ValueError, match="shared-candidate-corrupt"):
            evidence._read_candidate_view(api, tmp_path, ref, views)
    assert evidence._RETAINED_CANDIDATE_VIEWS.get() is None
