"""Cross-process startup verification on a real, isolated three-selector catalogue."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from scripts.tests.test_skill_regression_orchestrator import api, fixture, git, put
import skill_baseline_catalog as catalog


def test_normal_continuation_retains_only_unchanged_owner_verified_receipts(tmp_path):
    source = fixture(tmp_path / "producer")
    policy = api.read_json(source / api.POLICY)
    alpha, beta = policy["catalog"]["targets"]
    gamma = copy.deepcopy(beta)
    gamma["selector"] = "tests/test_feature.py::test_gamma"
    gamma["target_id"] = catalog.target_id(gamma["selector"])
    for row in gamma["consumers"]:
        name = row["consumer"]
        row.update(obligation_id=catalog.obligation_id(gamma["target_id"], name),
                   legacy_index=2, legacy_key=name + ":2")
    delta = copy.deepcopy(gamma)
    delta["selector"] = "tests/test_feature.py::test_delta"
    delta["target_id"] = catalog.target_id(delta["selector"])
    for row in delta["consumers"]:
        name = row["consumer"]
        row.update(obligation_id=catalog.obligation_id(delta["target_id"], name),
                   legacy_index=3, legacy_key=name + ":3")
    policy["catalog"]["targets"].extend([gamma, delta])
    put(source, api.POLICY, json.dumps(policy))
    feature = source / "tests/test_feature.py"
    with feature.open("a", encoding="utf-8") as stream:
        stream.write("\ndef test_gamma():\n    from pathlib import Path\n    assert not Path('logs/fail-gamma').exists()\ndef test_delta():\n    assert True\n")
    git(source, "add", ".")
    git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-m", "Add a pending isolated fixture selector")
    target = tmp_path / "target"
    git(source, "clone", "--quiet", str(source), str(target))
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    env.pop(api.CHANNEL, None)

    def child(root, *args):
        process = subprocess.run([sys.executable, "-X", "utf8", "-B", *args],
                                 cwd=root, env=env, text=True, encoding="utf-8",
                                 capture_output=True, timeout=180)
        assert process.stdout.strip(), process.stderr
        raw = process.stdout.splitlines()[-1]
        return json.loads(raw[raw.index("{"):])

    def cli(root, *args):
        return child(root, "scripts/skill_baseline.py", *args)

    mode = ("--mode", "reuse", "--no-batch", "--workers", "1")
    prior = cli(source, "orchestrate-run", "--mode", "clean", "--skill", "quick-dev",
                "--out", "logs/prior", "--new-cycle", "prior", "--target", alpha["selector"])
    assert prior["status"] == "review-required", prior
    selectors = [arg for row in (alpha, beta, gamma, delta) for arg in ("--target", row["selector"])]
    args = [*mode, *selectors, "--evidence-root", str(source)]
    plan = cli(target, "orchestrate-plan", *args)
    ids = lambda r: sorted(c["obligation_id"] for c in r["consumers"])
    assert sorted(plan["reusable_claims"]) == ids(alpha), plan.get("actions", plan)
    wanted = [arg for oid in ids(beta) for arg in ("--start-obligation", oid)]
    seed = child(target, "scripts/skill_regression_orchestrator.py", "run", *args,
                 "--out", "logs/seed", "--new-cycle", "ledger", "--expected-plan-id", plan["plan_id"], *wanted)
    assert seed.get("status") == "partial", seed
    result_path = target / "logs/seed/orchestration-result.json"
    raw = result_path.read_bytes()
    result = json.loads(raw)
    assert sorted(result["retention_ledger"]["entries"]) == sorted(ids(alpha) + ids(beta))
    probe = """
from pathlib import Path
import json, sys
from collections import Counter
from time import perf_counter
sys.path.insert(0, 'scripts')
import skill_baseline as api, skill_regression_orchestrator as owner
import skill_baseline_evidence as evidence, skill_baseline_continuation as native
from unittest.mock import patch
from contextlib import ExitStack
root=Path.cwd()
t=perf_counter()
with ExitStack() as stack:
    calls={}
    for obj,name in [(evidence,'input_contract'),(evidence,'claim'),(evidence,'verify_attempt'),(owner,'guard_reuse_history'),
                     (native,'_verify_lineage_budgets'),(native,'_lineage')]:
        calls[name]=stack.enter_context(patch.object(obj,name,wraps=getattr(obj,name)))
    try:
        _,_,data=owner._composition_parent(api,root,owner.git_state(api,root),['quick-dev','vdd'],
                           sys.argv[1],json.loads(sys.argv[2]))
        report=data['retained_preflight']
        report['selected_groups']=len(data['marker']['groups'])
    except (ValueError,OSError) as error:
        report={'rejection':str(error)}
    report.update(calls={k:v.call_count for k,v in calls.items()},elapsed=perf_counter()-t)
print(json.dumps(report))
"""
    measurements = {}
    def check(label, narrow=False):
        report = child(target, "-c", probe, seed["run"], json.dumps(ids(gamma) if narrow else ids(gamma)+ids(delta)))
        measurements[label] = report
        (tmp_path / "ledger-timings.json").write_text(json.dumps(measurements, indent=2), encoding="utf-8")
        return report

    def cost(label, expected):
        report = check(label, narrow=label == "unchanged_second_process")
        assert sorted(report["revalidated"]) == sorted(expected), report
        assert report["calls"]["claim"] == len(expected), report
        assert report["calls"]["guard_reuse_history"] and report["calls"]["_verify_lineage_budgets"], report
        if not expected:
            assert report["calls"]["verify_attempt"] == 0, report

    cold = copy.deepcopy(result)
    cold.pop("retention_ledger")
    api.atomic(result_path, cold, replace=True)
    cost("cold", ids(alpha) + ids(beta))
    result_path.write_bytes(raw)
    cost("unchanged", [])
    cost("unchanged_second_process", [])
    assert measurements["unchanged"]["selected_groups"] == 2
    assert measurements["unchanged_second_process"]["selected_groups"] == 1
    one = copy.deepcopy(result)
    del one["retention_ledger"]["entries"][ids(beta)[0]]
    api.atomic(result_path, one, replace=True)
    cost("one_record_missing", ids(beta)[:1])
    result_path.write_bytes(raw)
    put(source, "unrelated-producer-note.txt", "source checkout changed\n")
    cost("one_source_changed", ids(alpha))
    (source / "unrelated-producer-note.txt").unlink()

    run = api.read_json(target / seed["run"])
    claim = run["claims"][ids(beta)[0]]
    attempt = api.read_json(target / claim["attempt"]["path"])
    import skill_baseline_continuation as native
    import skill_baseline_scheduler as scheduler
    with scheduler.budget_lease(api, target, native._scope_lease_key(api,beta["selector"]), "logs/seed/native"):
        assert "owner-held" in check("live_scope_lease")["rejection"]
    bank = native._bank_path(api,target,next(iter(attempt["budget_keys"].values())))
    original_bank = bank.read_bytes()
    api.atomic(bank,dict(json.loads(original_bank), active_attempt={"fixture":True}), replace=True)
    assert any(word in check("unsettled_bank")["rejection"] for word in ("unsettled","settlement"))
    bank.write_bytes(original_bank)
    lineage = native._lineage_path(api,target,beta["target_id"],attempt["binding"]["verification_cycle"])
    saved_lineage = lineage.read_bytes()
    value=json.loads(saved_lineage)
    value["attempts"][-1]["state"]="failed"
    api.atomic(lineage,value,replace=True)
    assert "rejection" in check("observed_failure")
    lineage.write_bytes(saved_lineage)
    receipt=source / api.read_json(source / prior["run"])["attempts"][0]["path"]
    stdout=source / api.read_json(receipt)["artifacts"]["stdout.log"]["path"]
    original=stdout.read_bytes()
    stdout.write_bytes(original+b"changed")
    assert "original-changed" in check("original_bytes_changed")["rejection"]
    stdout.write_bytes(original)
    dispatch_started = perf_counter()
    accepted = cli(target, "orchestrate-run", *mode, "--resume-from", seed["run"],
                   *(arg for oid in ids(gamma) for arg in ("--resume-obligation", oid)))
    batch_seconds = perf_counter() - dispatch_started
    assert accepted.get("status") == "partial", accepted
    assert accepted["retained_preflight"]["revalidated"] == []
    final = api.read_json(target / accepted["run"])
    assert final["process_owner"]["processes_started"] == 1
    last_attempt = api.read_json(target / final["attempts"][0]["path"])
    last_exit = api.read_json(target / last_attempt["artifacts"]["exit.json"]["path"])
    measurements["normal_cli_batch"] = {"seconds":batch_seconds,
        "native_seconds":last_exit["elapsed_seconds"], "exit_code":last_exit["exit_code"],
        "cleanup":last_exit["cleanup"], "started":final["process_owner"]["processes_started"],
        "retention":accepted["retained_preflight"]}
    assert all(final["claims"][oid] == run["claims"][oid] for oid in ids(alpha)+ids(beta))
    put(target, "logs/fail-gamma", "trigger one later failure in this fixture")
    failed = cli(target, "orchestrate-run", "--mode", "clean", "--skill", "quick-dev",
                 "--out", "logs/later-failure", "--new-cycle", "later-failure", "--target", gamma["selector"])
    failed_state = api.read_json(target / failed["run"])
    assert any(c.get("evidence_state") == "failed" for c in failed_state["claims"].values()), failed
    later = child(target, "-c", probe, accepted["run"], json.dumps(ids(delta)))
    assert "failure" in later["rejection"], later
    measurements["later_native_failure"] = later
    (tmp_path / "ledger-timings.json").write_text(json.dumps(measurements, indent=2), encoding="utf-8")

def test_catalogue_first_dispatch_retains_partial_plan_and_runs_only_the_gap(tmp_path):
    """ADR-0041: the full coverage request and one native dispatch have distinct scopes."""
    from skill_baseline_scheduler import budget_lease
    from skill_baseline_continuation import _scope_lease_key
    source=fixture(tmp_path/'producer')
    policy=api.read_json(source/api.POLICY)
    alpha,beta=policy['catalog']['targets']
    gamma=copy.deepcopy(beta)
    gamma['selector']='tests/test_feature.py::test_gamma'
    gamma['target_id']=catalog.target_id(gamma['selector'])
    for row in gamma['consumers']:
        name=row['consumer']
        row.update(obligation_id=catalog.obligation_id(gamma['target_id'],name),legacy_index=2,legacy_key=name+':2')
    policy['catalog']['targets'].append(gamma)
    put(source,api.POLICY,json.dumps(policy))
    with (source/'tests/test_feature.py').open('a',encoding='utf8') as stream:
        stream.write("\ndef test_gamma():\n    from pathlib import Path\n    Path('logs/gamma-execution').touch()\n")
    git(source,'add','.')
    git(source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','Add a deferred selector')
    root=tmp_path/'target'
    git(source,'clone','--quiet',str(source),str(root))
    env=dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    env.pop(api.CHANNEL,None)

    def cli(where,script,*args):
        proc=subprocess.run([sys.executable,'-X','utf8','-B','scripts/'+script,*args],cwd=where,
            env=env,capture_output=True,encoding='utf8',timeout=180)
        assert proc.stdout.strip(),proc.stderr
        line=proc.stdout.splitlines()[-1]
        return json.loads(line[line.index('{'):])

    baseline='skill_baseline.py'
    runner='skill_regression_orchestrator.py'
    common=('--mode','reuse','--workers','1','--no-batch','--evidence-root',str(source))
    result=cli(source,baseline,'orchestrate-run','--mode','clean','--skill','quick-dev',
        '--out','logs/prior','--new-cycle','prior','--target',alpha['selector'])
    assert result['status']=='review-required',result
    prior=cli(root,baseline,'orchestrate-plan',*common,'--target',alpha['selector'])
    alpha_ids={row['obligation_id'] for row in alpha['consumers']}
    beta_ids={row['obligation_id'] for row in beta['consumers']}
    assert prior['reusable_claims'].keys()==alpha_ids
    path=tmp_path/'prior-plan.json'
    path.write_text(json.dumps(prior),encoding='utf8')
    def scope(ids):
        row=next(r for r in (alpha,beta,gamma) if set(ids)&{c['obligation_id'] for c in r['consumers']})
        return [*common,'--retain-from-plan',str(path),'--target',row['selector'],
                *[v for oid in sorted(ids) for v in ('--start-obligation',oid)]]
    selected=next(row['obligation_id'] for row in beta['consumers'] if row['consumer']=='quick-dev')
    assert cli(root,runner,'plan',*scope([selected]))['status']=='blocked'
    current=cli(root,runner,'plan',*scope(beta_ids))
    assert current.get('schema')==prior['schema'],current
    assert set(current['coverage']['requested_selectors'])=={r['selector'] for r in (alpha,beta,gamma)}
    assert all(current['reusable_claims'][oid]['attempt']==prior['reusable_claims'][oid]['attempt'] for oid in alpha_ids)
    assert current['actions'][selected]['action']=='execute'
    assert all(current['actions'][r['obligation_id']]['action']=='deferred' for r in gamma['consumers'])
    assert cli(root,runner,'plan',*scope(alpha_ids))['status']=='blocked'
    changed=copy.deepcopy(prior)
    changed['reusable_claims'][sorted(alpha_ids)[0]]['attempt']={'path':'logs/nonexistent','sha256':'0'*64}
    changed['plan_id']=api.digest(api.wire({k:v for k,v in changed.items() if k!='plan_id'}))
    path.write_text(json.dumps(changed),encoding='utf8')
    drift=cli(root,runner,'plan',*scope(beta_ids))
    assert 'regression-composition-retained-proof-changed' in drift.get('reason',''),drift
    path.write_text(json.dumps(prior),encoding='utf8')
    args=('--new-cycle','first-scope','--out','logs/first-scope','--expected-plan-id',current['plan_id'])
    assert cli(root,runner,'run',*scope(beta_ids),*args[:-1],'0'*64)['status']=='blocked'
    assert not (root/'logs/first-scope').exists()
    gamma_qd=next(row['obligation_id'] for row in gamma['consumers'] if row['consumer']=='quick-dev')
    gamma_ids=next(g['members'] for g in current['coverage']['physical_groups'].values() if gamma_qd in g['members'])
    initial=cli(root,runner,'plan',*scope(gamma_ids))
    assert all(initial['actions'][oid]['action']=='execute' for oid in gamma_ids),initial
    # The fixture lease has no sealed owner/settlement. It cannot authorize either its target or retention.
    with budget_lease(api,root,_scope_lease_key(api,gamma['selector']),'logs/held-sample'):
        refused=cli(root,runner,'run',*scope(gamma_ids),'--new-cycle','held','--out','logs/held',
                    '--expected-plan-id',initial['plan_id'])
        assert refused['status']=='blocked' and not (root/'logs/held').exists(),refused
        assert not (root/'logs/skill-regression-cycles/held').exists()
    actual=cli(root,runner,'run',*scope(beta_ids),*args)
    assert actual.get('status')=='partial',actual
    final=cli(root,baseline,'status','--run',actual['run'])
    native=api.read_json(root/actual['run'])
    passed={k for k,c in native['claims'].items() if c['evidence_state']=='passed'}
    assert passed==alpha_ids|beta_ids
    assert native['process_owner']['processes_started']==1
    assert native['claims'][selected]['origin']=='fresh'
    assert len(native['attempts'])==1
    assert final['run_id']==native['run_id']
    saved=api.read_json(root/'logs/first-scope/orchestration-result.json')
    assert set(saved['retention_ledger']['entries'])==passed
    for oid in alpha_ids:
        assert native['claims'][oid]['attempt']==prior['reusable_claims'][oid]['attempt']
    assert not (root/'logs/gamma-execution').exists()
    later=cli(root,baseline,'orchestrate-run','--mode','reuse','--workers','1','--no-batch','--resume-from',actual['run'],
              *[v for oid in gamma_ids for v in ('--resume-obligation',oid)])
    assert later['status'] in {'partial','review-required'},later
    resumed=api.read_json(root/later['run'])
    assert {k for k,c in resumed['claims'].items() if c['evidence_state']=='passed'}==passed|set(gamma_ids)
    assert (root/'logs/gamma-execution').is_file()


def test_owner_catalog_is_built_once_per_root_and_per_preflight(tmp_path, monkeypatch):
    import skill_baseline_evidence as evidence
    import skill_regression_orchestrator as owner

    first = fixture(tmp_path / "first")
    second = fixture(tmp_path / "second")
    policy = api.read_json(second / api.POLICY)
    policy["catalog"]["targets"][0]["contract_revision"] = "independent-policy"
    put(second, api.POLICY, json.dumps(policy))
    builds = []
    original = evidence.catalog_rows

    def record(api_, root, *args, **kwargs):
        builds.append(root)
        return original(api_, root, *args, **kwargs)

    monkeypatch.setattr(evidence, "catalog_rows", record)
    views = owner._PreflightCatalogs(api)
    for root in (first, second, first, second):
        index = views.selectors(root)
        tid, selector = next(iter(index.items()))
        owner.guard_reuse_history(api, root, {"target_id": tid, "selector": selector},
                                  owner_catalogs=views)
    views.verify()
    assert views.policy(first) != views.policy(second)
    assert builds == [first, second]
    owner._PreflightCatalogs(api).selectors(first)
    assert builds == [first, second, first]


def test_catalog_drift_retries_with_ordinary_owner_validation(tmp_path, monkeypatch):
    import pytest
    import skill_regression_orchestrator as owner

    root = fixture(tmp_path / "repo")
    policy_file = root / api.POLICY
    stamp = policy_file.stat()
    runs = []

    def validate(api_, root_, *args, owner_catalogs, **kwargs):
        runs.append(owner_catalogs is not None)
        if owner_catalogs is None:
            api.policy(root_)
            return {}
        owner_catalogs.selectors(root_)
        # Same filename, byte length and timestamp. The scoped index cannot mask it.
        content = policy_file.read_bytes()
        schema = api.read_json(policy_file)["schema"].encode("utf-8")
        assert content.count(schema) == 1
        policy_file.write_bytes(content.replace(schema, b"x" * len(schema)))
        os.utime(policy_file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        return {}

    monkeypatch.setattr(owner, "_validate_retained", validate)
    with pytest.raises(ValueError, match="policy-shape"):
        owner.validate_composition_retained(api, root, {}, {}, {}, coalesce_external_checks=True,
                                            ledger_entries={})
    assert runs == [True, False]


def test_disappearing_policy_input_invalidates_view(tmp_path):
    import pytest
    import skill_regression_orchestrator as owner

    root = fixture(tmp_path / "repo")
    views = owner._PreflightCatalogs(api)
    tid, selector = next(iter(views.selectors(root).items()))
    (root / selector.split("::")[0]).unlink()
    with pytest.raises(owner._CatalogViewChanged):
        views.selectors(root)
    with pytest.raises(ValueError, match="missing-or-external-path"):
        owner.guard_reuse_history(api, root, {"target_id": tid, "selector": selector})


def test_catalog_hits_still_check_reservations_failures_and_locks(tmp_path, monkeypatch):
    import pytest
    import skill_baseline_continuation as native
    import skill_regression_orchestrator as owner

    root = fixture(tmp_path / "repo")
    views = owner._PreflightCatalogs(api)
    tid, selector = next(iter(views.selectors(root).items()))
    obligation = {"target_id": tid, "selector": selector}
    bank = native._bank_path(api, root, "a" * 64)
    put(root, bank.relative_to(root).as_posix(), json.dumps({"spent": 0, "failures": 0}))
    calls = []

    def banks(api_, repo, select, target, *, known_selectors):
        calls.append((repo, known_selectors[target]))
        return [{"bank_key": bank.stem}]

    monkeypatch.setattr(native, "known_banks", banks)
    owner.guard_reuse_history(api, root, obligation, owner_catalogs=views)
    for value, error in [({"active_attempt": {"nonce": "busy"}}, "original-unsettled"),
                         ({"failures": 1}, "original-failure-needs-original-owner")]:
        put(root, bank.relative_to(root).as_posix(), json.dumps(value))
        with pytest.raises(ValueError, match=error):
            owner.guard_reuse_history(api, root, obligation, owner_catalogs=views)
    assert calls == [(root, selector)] * 3
    key = native._scope_lease_key(api, selector)
    put(root, (bank.parent / ".leases" / (key + ".json")).relative_to(root).as_posix(), "{}")
    with pytest.raises(ValueError, match="scope-owner-held"):
        owner.guard_reuse_history(api, root, obligation, owner_catalogs=views)
