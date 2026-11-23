"""ADR-0041: clean/reuse contracts use real Git and native proof fixtures."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[2]),str(Path(__file__).resolve().parents[1])]
import skill_baseline as api
import skill_baseline_evidence as evidence
import skill_regression_orchestrator as orchestrator
from skill_regression_modes import clean_plan
from scripts.tests.test_skill_baseline import invoke,put,native_python_flags
from scripts.tests.test_skill_baseline_physical_native import orchestration_root

TARGETS=['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta']


def test_hit_discovery_view_reads_clean_roots_again_at_publication(tmp_path, monkeypatch):
    roots = [tmp_path / name for name in ('first', 'second')]
    for root in roots:
        root.mkdir()
        git(root, 'init', '-q')
        git(root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            'commit', '-qm', 'Initial discovery root', '--allow-empty')

    calls = []
    read = orchestrator.git_state

    def observed(api, source):
        calls.append(source)
        return read(api, source)

    monkeypatch.setattr(orchestrator, 'git_state', observed)
    view = orchestrator._HitDiscoveryView()
    for _ in range(3):
        for root in roots:
            assert view.read(api, root) == read(api, root)
    assert calls == roots
    assert view.current(api, tmp_path)
    assert calls == roots * 2
    (roots[0] / 'untracked').write_bytes(b'changed before publication')
    assert not view.current(api, tmp_path)
    fresh = orchestrator._HitDiscoveryView()
    for _ in range(2):
        assert not fresh.read(api, roots[0])['clean']
    assert calls[-2:] == [roots[0], roots[0]]
    assert not fresh.clean


def test_same_porcelain_does_not_authenticate_untracked_evidence(tmp_path):
    from skill_baseline_continuation import _reference

    source = tmp_path / 'external'
    source.mkdir()
    git(source, 'init', '-q')
    git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        'commit', '-qm', 'Initial checkout', '--allow-empty')
    artifact = put(source, 'logs/evidence.xml', 'passed')
    ref = _reference(api, source, artifact)
    status = git(source, 'status', '--porcelain', '--untracked-files=all')
    assert '?? logs/evidence.xml' in status
    head = git(source, 'rev-parse', 'HEAD')
    for view in (None, orchestrator._HitDiscoveryView()):
        artifact.write_bytes(b'passed')
        before = orchestrator.readonly_evidence_roots(api, tmp_path, [str(source)], discovery_view=view)
        orchestrator._verify_retained_file(api, source, ref)
        artifact.write_bytes(b'failed')
        assert git(source, 'status', '--porcelain', '--untracked-files=all') == status
        assert git(source, 'rev-parse', 'HEAD') == head
        assert orchestrator.readonly_evidence_roots(api, tmp_path, [str(source)], discovery_view=view) == before
        with pytest.raises(ValueError, match='regression-retained-original-changed'):
            orchestrator._verify_retained_file(api, source, ref)


def test_changed_discovery_view_rechecks_before_sealing(tmp_path, monkeypatch):
    """Exercise the publisher boundary independently of the source evidence fixture."""
    from types import SimpleNamespace
    import skill_baseline_continuation as native

    source = tmp_path / 'discovery'
    source.mkdir()
    git(source, 'init', '-q')
    git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        'commit', '-qm', 'Discovery checkout', '--allow-empty')
    root = tmp_path / 'publication'
    parent = put(root, 'logs/prior/native/run.json', '{}')
    reference = native._reference(api, root, parent)
    put(root, 'logs/prior/orchestration-result.json', '{"git":{},"plan_id":"test"}')
    put(root, 'logs/fresh/native/run.json', '{}')
    monkeypatch.setattr(native, '_run_read', lambda *a, **kw: {'claims':{'new':{'attempt':reference}}})
    retention = SimpleNamespace(read=lambda *a: {'old':{}}, base_proof=None)
    passes = []

    def evaluate(module, directory, record, **kwargs):
        view = kwargs['collected'].discovery_view
        passes.append(view is not None)
        if view is None:
            assert not orchestrator.git_state(api, source)['clean']
            raise ValueError('strict reader refused the changed fixture')
        assert view.read(api, source)['clean']
        return {'missing':['pending']}

    sync = orchestrator.os.fsync

    def change_while_staged(fd):
        sync(fd)
        (source / 'untracked').write_bytes(b'changed')

    monkeypatch.setattr(orchestrator, '_evaluate_successor', evaluate)
    monkeypatch.setattr(orchestrator.os, 'fsync', change_while_staged)
    with pytest.raises(ValueError, match='strict reader refused'):
        orchestrator.save_receipt_successor(api, root, reference, 'new', ['logs/fresh/native/run.json'],
                                             retention=retention)
    assert passes == [True, False]
    assert native._reference(api, root, parent) == reference
    assert not list((root / orchestrator.RECEIPT_SUCCESSORS).glob('*/successor.json'))


def git(root,*args):
    result=subprocess.run(['git','-c','safe.directory='+str(root),'-C',str(root),*args],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return result.stdout


def fixture(directory):
    root=orchestration_root(directory,bootstrap=False)
    for name in ('skill_regression_orchestrator.py', 'skill_regression_s2_stopped_scope.py'):
        source = Path(__file__).resolve().parents[1] / name
        put(root, 'scripts/' + name, source.read_text(encoding='utf-8'))
    put(root,'.gitignore','logs/\n__pycache__/\n.pytest_cache/\n')
    git(root,'init');git(root,'add','.')
    git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','fixture baseline')
    return root


def command(root,mode,name,*extra):
    return invoke(root,'orchestrate-run','--mode',mode,'--out','logs/'+name,'--new-cycle',name,
        '--target',TARGETS[0],'--target',TARGETS[1],*extra)


def test_dirty_refusal_precedes_outputs_cycles_and_leases(tmp_path):
    root=fixture(tmp_path/'repo');put(root,'untracked.txt','dirty')
    planned=clean_plan(api,root,['quick-dev','vdd'],TARGETS)
    assert not planned['git']['clean']
    before={p.relative_to(root).as_posix():p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}
    result=command(root,'reuse','refused')
    assert result.returncode==1 and 'target-worktree-dirty' in result.stdout
    assert {p.relative_to(root).as_posix():p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}==before
    assert not (root/'logs/refused').exists()
    assert git(root,'status','--porcelain')=='?? untracked.txt\n'
    with pytest.raises(ValueError,match='target-must-be-git-root'):
        orchestrator.git_state(api,root/'tests')


def test_clean_plan_keeps_each_consumer_and_legacy_plan_identity(tmp_path):
    root=fixture(tmp_path/'repo')
    legacy=evidence.plan(api,root,['quick-dev','vdd'],TARGETS)
    one=clean_plan(api,root,['vdd','quick-dev'],TARGETS)
    two=clean_plan(api,root,['quick-dev','vdd'],list(reversed(TARGETS)))
    assert one==two
    assert len(legacy['physical_groups'])==2 and len(one['coverage']['physical_groups'])==4
    assert all(len(g['members'])==1 for g in one['coverage']['physical_groups'].values())
    assert len(one['coverage']['batches'])==2
    assert all(len({one['coverage']['obligations'][oid]['consumer'] for gid in b['groups']
        for oid in one['coverage']['physical_groups'][gid]['members']})==1 for b in one['coverage']['batches'])
    assert 'execution_policy' not in legacy and legacy==evidence.plan(api,root,['quick-dev','vdd'],TARGETS)
    with pytest.raises(ValueError,match='clean-forbids-evidence-sources'):
        clean_plan(api,root,['quick-dev','vdd'],TARGETS,source_runs=['missing'])


def test_fresh_shared_composable_preflight_reports_all_blockers_before_execution(tmp_path):
    """ADR-0041: fresh sharing can collect composable proof, without guessing inputs."""
    root=fixture(tmp_path/'repo')
    policy=api.read_json(root/api.POLICY)
    for row in policy['catalog']['targets']:
        row['environment_profile']['status']='unknown'
    put(root,api.POLICY,json.dumps(policy))
    flags=['--mode','fresh-shared','--require-composable-inputs','--skill','quick-dev',
           '--target',TARGETS[0],'--target',TARGETS[1]]
    planned=invoke(root,'orchestrate-plan',*flags)
    started=invoke(root,'orchestrate-run',*flags,'--new-cycle','must-not-start','--out','logs/must-not-start')
    for command in (planned,started):
        assert command.returncode==1,command.stdout+command.stderr
        result=json.loads(command.stdout)
        assert result['reason']=='SKILL_ADMISSION:regression-composable-inputs-required'
        report=result['preflight']
        assert report['mode']=='fresh-shared' and report['authorizes']==[]
        assert {item['selector'] for item in report['issues']}==set(TARGETS)
        assert all(item['consumer']=='quick-dev' and 'unknown-environment' in item['reasons']
                   for item in report['issues'])
    assert not (root/'logs/must-not-start').exists()
    assert not (root/'logs/skill-regression-cycles/must-not-start').exists()


def test_consumer_order_is_derived_from_sharing_without_named_priority(tmp_path):
    root=fixture(tmp_path/'repo')
    p=api.read_json(root/api.POLICY)
    # Alpha belongs to both consumers; beta has no sharing. The stable tie-break
    # changes with generic identifiers, never a hardcoded quick-dev preference.
    value=orchestrator.plan(api,root,['quick-dev','vdd'],TARGETS,mode='reuse')
    assert value['coverage']['execution_policy']['consumer_order']==['quick-dev','vdd']
    assert len(value['coverage']['physical_groups'])==2
    assert len(value['coverage']['batches'])==1
    assert value['stages'][1]['batch_ids']==[]


def test_scheduler_drains_stage_and_preserves_internal_parallelism():
    from skill_baseline_scheduler import execute
    release=threading.Event();started=threading.Barrier(3);recorded=[];active=[];lock=threading.Lock()
    jobs=[{'unit':str(i),'target':str(i),'budget_key':str(i),'order':i,
        'consumer_stage':'first' if i<3 else 'second'} for i in range(6)]
    def worker(job,slot):
        with lock:
            if job['consumer_stage']=='second':assert set(recorded)>={'0','1','2'}
            active.append(job['unit'])
        if job['consumer_stage']=='first':started.wait(timeout=5)
        time.sleep(.02)
        return job['unit']
    def completed(job,result):recorded.append(result)
    result=execute(jobs,worker,completed,workers=3,parallel_targets=[str(i) for i in range(6)],
        independent_targets=['5','2'],stage_order=['first','second'])
    assert result['peak_active_units']==3 and set(recorded[:3])=={'0','1','2'}


def test_real_clean_execution_and_history_reuse_are_separate(tmp_path):
    root=fixture(tmp_path/'repo')
    clean=command(root,'clean','clean')
    assert clean.returncode==1,clean.stdout+clean.stderr
    assert json.loads(clean.stdout.splitlines()[-1])['status']=='review-required',clean.stdout+clean.stderr
    state=api.read_json(root/'logs/clean/native/run.json')
    assert state['terminal_reason']=='completed'
    assert state['metrics']['process_starts']==2 and state['metrics']['reused_claims']==0
    assert all(c['origin']=='fresh' for c in state['claims'].values())
    from skill_baseline_continuation import _scope_lease_key
    for reference in state['attempts']:
        attempt=evidence.verify_attempt(api,root,reference)
        request=api.read_json(root/attempt['artifacts']['request.json']['path'])
        binding=attempt['binding'];cycle=binding['verification_cycle']['id']
        expected={'run-'+state['run_id'],*binding['budget_keys'],
            *(_scope_lease_key(api,g['selector']) for g in attempt['groups'].values()),
            *('lineage-'+cycle+'-'+g['row']['target_id'] for g in attempt['groups'].values())}
        recorded=request['lease_acquisitions']['leases']
        assert {l['budget_key'] for l in recorded}==expected
        assert len(recorded)==len(expected)
        assert all(l['owner_root']==str(root) and l['pid']==state['process_owner']['pid'] for l in recorded)
    assert not (root/'logs/clean/native/measurement.json').exists()
    # Another clean cycle still starts both consumers despite existing success.
    again=command(root,'clean','again')
    assert json.loads(again.stdout.splitlines()[-1])['status']=='review-required',again.stdout+again.stderr
    assert api.read_json(root/'logs/again/native/run.json')['metrics']['process_starts']==2
    reuse=command(root,'reuse','shared')
    assert json.loads(reuse.stdout.splitlines()[-1])['status']=='review-required',reuse.stdout+reuse.stderr
    shared=api.read_json(root/'logs/shared/native/run.json')
    assert shared['metrics']['process_starts']==0 and shared['metrics']['reused_claims']==4 and len(shared['claims'])==4
    assert shared['process_owner']['state']=='not-started'
    assert orchestrator.git_state(api,root)['clean']


@pytest.mark.parametrize('failed',[False,True])
def test_fresh_shared_never_uses_history_and_repeats_failed_producer(tmp_path,failed):
    root=fixture(tmp_path/'repo')
    # The canonical fresh owner may not even import the history planner.
    put(root,'scripts/skill_regression_orchestrator.py','raise AssertionError("history discovery used")\n')
    historical=command(root,'clean','historical','--no-batch')
    assert json.loads(historical.stdout.splitlines()[-1])['native_terminal_reason']=='completed'
    old=api.read_json(root/'logs/historical/native/run.json')
    assert old['metrics']['process_starts']==4
    if failed:
        source=root/'tests/test_feature.py'
        source.write_text(source.read_text(encoding='utf-8').replace('assert value in {1,2}',
            'assert value == 0'),encoding='utf-8')
    result=command(root,'fresh-shared','owned','--no-batch')
    runtime=json.loads(result.stdout.splitlines()[-1])
    assert runtime['mode']=='fresh-shared'
    state=api.read_json(root/runtime['run'])
    assert state['terminal_reason']==('partial' if failed else 'completed')
    assert state['metrics']['process_starts']==(3 if failed else 2)
    assert state['metrics']['historical_attempts']==state['metrics']['reused_claims']==0
    assert state['metrics']['same_run_reused_claims']==(1 if failed else 2)
    assert set(row['path'] for row in old['attempts']).isdisjoint(row['path'] for row in state['attempts'])
    origin=api.read_json(root/'logs/owned/native/run-origin.json')
    coverage=state['plan']
    for oid,claim in state['claims'].items():
        obligation=coverage['obligations'][oid]
        if obligation['selector']==TARGETS[0] and failed:
            assert claim['origin']=='fresh' and claim['evidence_state']=='failed'
        if claim['origin']=='same-run-reused':
            source_id=coverage['same_run_sources'][oid]
            assert obligation['consumer']=='vdd' and coverage['obligations'][source_id]['consumer']=='quick-dev'
            assert claim['attempt']==state['claims'][source_id]['attempt']
            assert claim==evidence.claim(api,root,coverage,obligation,claim['attempt'],current_run=origin,live=True)
        with pytest.raises(ValueError,match='original-must-be-current-run'):
            evidence.claim(api,root,coverage,obligation,old['attempts'][0],current_run=origin)
    for options in (('--source-run','logs/historical/native/run.json'),('--cycle','historical')):
        denied=invoke(root,'orchestrate-plan','--mode','fresh-shared','--target',TARGETS[0],*options)
        assert denied.returncode==1 and 'fresh-shared-forbids-evidence-sources' in denied.stdout
    denied=invoke(root,'orchestrate-plan','--mode','fresh-shared','--target',TARGETS[0],'--evidence-root',str(root))
    assert denied.returncode==1 and 'evidence-roots-reuse-plan-or-run-only' in denied.stdout


def test_single_consumer_source_projects_only_verified_equivalent_obligations(tmp_path):
    root=fixture(tmp_path/'repo')
    source=command(root,'clean','producer','--skill','quick-dev')
    assert json.loads(source.stdout.splitlines()[-1])['status']=='review-required',source.stdout+source.stderr
    location='logs/producer/native/run.json'
    planned=orchestrator.plan(api,root,['quick-dev','vdd'],TARGETS,mode='reuse',source_runs=[location],cycle='producer')
    assert len(planned['reusable_claims'])==4
    assert all(v['action']=='reuse' for v in planned['actions'].values())
    assert sum('equivalent_source_obligation' in v for v in planned['reusable_claims'].values())==2
    automatic=orchestrator.plan(api,root,['quick-dev','vdd'],TARGETS,mode='reuse',cycle='producer')
    assert len(automatic['reusable_claims'])==4
    import skill_baseline_continuation as continuation
    continuation._cycle_manifest(api,root,'other-round')
    other=orchestrator.plan(api,root,['quick-dev','vdd'],TARGETS,mode='reuse',source_runs=[location],cycle='other-round')
    assert len(other['reusable_claims'])==4
    reused=invoke(root,'orchestrate-run','--mode','reuse','--cycle','producer','--out','logs/consumer',
        '--target',TARGETS[0],'--target',TARGETS[1],'--source-run',location)
    assert json.loads(reused.stdout.splitlines()[-1])['status']=='review-required',reused.stdout+reused.stderr
    state=api.read_json(root/'logs/consumer/native/run.json')
    assert state['metrics']['process_starts']==0 and state['metrics']['reused_claims']==4
    put(root,'shared.py','VALUE=2\n')
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','changed related input')
    changed=orchestrator.plan(api,root,['quick-dev','vdd'],TARGETS,mode='reuse',source_runs=[location],cycle='producer')
    assert not changed['reusable_claims']
    assert all(v['action']=='execute' for v in changed['actions'].values())


def test_llm_review_cannot_override_proof_or_result_binding(tmp_path):
    root=fixture(tmp_path/'repo');result=command(root,'reuse','candidate')
    assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr
    result_location='logs/candidate/orchestration-result.json';file=root/result_location
    value=api.read_json(file);state=api.read_json(root/value['run'])
    record={'schema':orchestrator.REVIEW,'authorizes':[],'plan_id':value['plan_id'],
        'result_sha256':api.digest(file.read_bytes()),'git_head':value['git']['head'],
        'decision':'accept-candidate','reviewer':{'kind':'llm','model':'controlled-fixture',
        'run_reference':'controlled-fixture-only'},'rationale':'Fixture verifies binding; no real review claimed.',
        'obligations':sorted(state['plan']['obligations'])}
    put(root,'logs/review.json',json.dumps(record))
    reviewed=orchestrator.review(api,root,result_location,'logs/review.json')
    assert reviewed['status']=='reviewed-candidate' and reviewed['authorizes']==[]
    original_result=file.read_bytes();forged=api.read_json(file);forged['mode']='clean';file.write_bytes(api.wire(forged))
    record['result_sha256']=api.digest(file.read_bytes());put(root,'logs/review.json',json.dumps(record))
    denied=invoke(root,'orchestrate-review','--result',result_location,'--review','logs/review.json')
    assert denied.returncode==1 and 'plan-binding' in denied.stdout
    file.write_bytes(original_result)
    record['result_sha256']='0'*64;put(root,'logs/review.json',json.dumps(record))
    with pytest.raises(ValueError,match='review-binding'):
        orchestrator.review(api,root,result_location,'logs/review.json')
    record['result_sha256']=api.digest(file.read_bytes());put(root,'logs/review.json',json.dumps(record))
    raw=next(iter(state['claims'].values()))['attempt'];put(root,raw['path'],'{}')
    with pytest.raises(ValueError):orchestrator.review(api,root,result_location,'logs/review.json')


@pytest.mark.skipif(sys.platform!='win32',reason='Windows path geometry')
def test_new_owned_cache_is_short_and_old_argv_is_unchanged(tmp_path):
    from skill_baseline_continuation import owned_native_scratch
    root=tmp_path/'repo';root.mkdir();producer=root/'logs'/('deep-'*22)/'unit'
    binding={'producer_root':str(root),'executable':sys.executable,
        'execution_recipe':evidence.EXECUTION_RECIPE,'selectors':['tests/test_x.py'],
        'pytest_configuration':None}
    # This v1 fixture needs no physical owner; it proves old argv remains readable.
    old={**binding,'owned_scratch':{'schema':'toolchain.native-owned-scratch.v1',
        'execution_root':str(root),'output':producer.relative_to(root).as_posix(),
        'owner_root':str(tmp_path/'old'),'path':str(tmp_path/'old/t'),'owner_nonce':'a'*48}}
    assert 'pycache_prefix='+str(producer/'bytecode-cache') in evidence.native_argv(old,producer)
    with owned_native_scratch(api,root,producer,binding) as scratch:
        cache=evidence.native_cache(binding,producer)
        assert cache.parent==scratch.parent and cache.name=='c' and len(str(cache))<100
        source=scratch/('nested-'*12)/'source.py';source.parent.mkdir(parents=True);source.write_text('VALUE=1\n')
        argv=[sys.executable,'-B','-X','pycache_prefix='+str(cache),'-c',
            'import py_compile,sys;py_compile.compile(sys.argv[1],doraise=True)',str(source)]
        result=subprocess.run(argv,capture_output=True,text=True)
        assert result.returncode==0,result.stdout+result.stderr
        assert 'pycache_prefix='+str(cache) in evidence.native_argv(binding,producer)
    assert binding['owned_scratch']['schema']=='toolchain.native-owned-scratch.v2'


def test_generated_output_paths_and_escape_refusal(tmp_path):
    root=tmp_path/'repo';root.mkdir()
    one=orchestrator.output_path(api,root,'cycle_1','clean')
    two=orchestrator.output_path(api,root,'cycle_1','clean')
    assert one.parent==two.parent==root/'logs/skill-regression/cycle_1/clean' and one!=two
    with pytest.raises(ValueError):orchestrator.output_path(api,root,'../escape','clean')
    with pytest.raises(ValueError):orchestrator.output_path(api,root,'cycle','clean','../escape')
    with pytest.raises(ValueError):orchestrator.output_path(api,root,'cycle','clean','scripts/escaped')


@pytest.mark.skipif(sys.platform!='win32',reason='Win32 extended physical I/O')
def test_long_source_and_destination_copy_preserves_every_byte(tmp_path):
    import hashlib,shutil
    source=tmp_path/('source-'*18)/('nested-'*12)
    destination=tmp_path/('destination-'*15)/('copied-'*12)
    physical_source=api._cleanup_io_path(source,force=True)
    physical_source.mkdir(parents=True)
    (physical_source/'original.json').write_bytes(b'{"necessary":true}')
    nested=physical_source/'historical-cache';nested.mkdir()
    (nested/('input-'*20+'record.json')).write_bytes(b'preserved historical fixture bytes')
    assert len(str(source/'historical-cache'/('input-'*20+'record.json')))>260
    assert len(str(destination/'historical-cache'/('input-'*20+'record.json')))>260
    shutil.copytree(physical_source,api._cleanup_io_path(destination,force=True))
    def inventory(root):
        physical=api._cleanup_io_path(root,force=True)
        return {p.relative_to(physical).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in physical.rglob('*') if p.is_file()}
    assert inventory(source)==inventory(destination) and len(inventory(destination))==2


@pytest.mark.skipif(sys.platform!='win32',reason='Windows native ownership')
def test_repository_scoped_native_owner_satisfies_both_boundaries(tmp_path):
    from skill_baseline_continuation import owned_native_scratch
    root=tmp_path/'repo';root.mkdir();directory=root/'logs/result/unit'
    binding={'producer_root':str(root)}
    with owned_native_scratch(api,root,directory,binding,repository_scoped=True) as scratch:
        assert scratch.is_relative_to(root/'logs/.native-scratch')
        assert api._inside(str(scratch/'req.md'),root,scratch)
        assert not api._inside(str(root/'logs/unrelated'),root,scratch)
        assert evidence.native_scratch(binding,directory)==scratch
        assert evidence.native_cache(binding,directory).parent==scratch.parent


def test_reuse_sources_do_not_require_the_execution_cycle(tmp_path):
    root=fixture(tmp_path/'repo')
    source=command(root,'clean','producer','--skill','quick-dev')
    assert json.loads(source.stdout.splitlines()[-1])['status']=='review-required'
    value=orchestrator.plan(api,root,['quick-dev','vdd'],TARGETS,mode='reuse',source_runs=['logs/producer/native/run.json'])
    assert len(value['reusable_claims'])==4


def test_same_round_later_failure_blocks_older_success_without_resetting_cost(tmp_path):
    root=fixture(tmp_path/'repo')
    source=command(root,'clean','producer','--skill','quick-dev')
    assert json.loads(source.stdout.splitlines()[-1])['status']=='review-required'
    original_shared=(root/'shared.py').read_bytes();feature=root/'tests/test_feature.py';original_feature=feature.read_bytes()
    before=api.read_json(root/'logs/producer/native/run.json')
    put(root,'shared.py','VALUE=2\n');feature.write_text(feature.read_text().replace('sum([1,2]) == 3','sum([1,2]) == 4'))
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','controlled failed candidate')
    failed=invoke(root,'orchestrate-run','--mode','reuse','--cycle','producer','--skill','quick-dev',
        '--out','logs/later','--target',TARGETS[0],'--target',TARGETS[1])
    assert failed.returncode==1 and json.loads(failed.stdout.splitlines()[-1])['status']=='partial',failed.stdout+failed.stderr
    later=api.read_json(root/'logs/later/native/run.json')
    assert later['verification_cycle']==before['verification_cycle']
    (root/'shared.py').write_bytes(original_shared);feature.write_bytes(original_feature)
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','restore controlled candidate inputs')
    value=orchestrator.plan(api,root,['quick-dev'],TARGETS,mode='reuse',cycle='producer')
    beta=next(oid for oid,o in value['coverage']['obligations'].items() if o['selector']==TARGETS[1])
    alpha=next(oid for oid,o in value['coverage']['obligations'].items() if o['selector']==TARGETS[0])
    assert beta not in value['reusable_claims'] and alpha in value['reusable_claims']
    assert any('later-failure' in reason or 'confirmations' in reason or 'retry-review' in reason or 'failure-needs-original-owner' in reason
        for reason in value['actions'][beta]['reasons'])
    starts=[]
    for reference in later['attempts']:
        attempt=evidence.verify_attempt(api,root,reference)
        starts.append(api.read_json(root/attempt['artifacts']['budget-start.json']['path']))
    assert starts and all(start['prior']['spent']>0 for start in starts)
    # The established native retry owner still requires two real confirmations.
    from skill_baseline_continuation import _lineage,_bank_path,REVIEW as NATIVE_REVIEW
    for name in ['confirm-one','confirm-two']:
        confirm=invoke(root,'orchestrate-run','--mode','reuse','--cycle','producer','--skill','quick-dev',
            '--out','logs/'+name,'--target',TARGETS[0],'--target',TARGETS[1])
        assert confirm.returncode==1,confirm.stdout+confirm.stderr
    tid=value['coverage']['obligations'][beta]['target_id'];cycle=value['verification_cycle']
    history=_lineage(api,root,tid,cycle)
    assert [row['state'] for row in history['attempts']]==['passed','failed','passed','passed']
    last=evidence.verify_attempt(api,root,history['attempts'][-1]['reference'])
    key=next(iter(last['budget_keys'].values()));bank=_bank_path(api,root,key);retained=bank.read_bytes()
    review={'schema':NATIVE_REVIEW,'target_id':tid,'attempts_sha256':api.digest(api.wire(history['attempts'])),
        'impact_assessment':'Controlled restored input; two genuine native confirmations retain all costs.',
        'protection_evidence':[history['attempts'][1]['reference']],'authorizes':[]}
    put(root,'logs/native-review.json',json.dumps(review))
    reviewed=invoke(root,'orchestrate-run','--mode','reuse','--cycle','producer','--skill','quick-dev',
        '--out','logs/native-reviewed','--retry-review','logs/native-review.json',
        '--target',TARGETS[0],'--target',TARGETS[1])
    assert json.loads(reviewed.stdout.splitlines()[-1])['status']=='review-required',reviewed.stdout+reviewed.stderr
    final=api.read_json(root/'logs/native-reviewed/native/run.json')
    assert final['attempts']==[] and final['metrics']['reused_claims']==2 and bank.read_bytes()==retained


def test_paused_new_mode_reports_partial_and_confirmed_cleanup(tmp_path):
    import os
    root=fixture(tmp_path/'repo');feature=root/'tests/test_feature.py'
    feature.write_text(feature.read_text().replace('assert value in {1,2}',
        'import time;time.sleep(2)\n    assert value in {1,2}'))
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','controlled pause fixture')
    argv=[sys.executable,*native_python_flags(),str(root/'scripts/skill_baseline.py'),'orchestrate-run',
        '--mode','clean','--skill','quick-dev','--new-cycle','paused','--out','logs/paused',
        '--target',TARGETS[0],'--target',TARGETS[1]]
    env=dict(os.environ);env.pop(api.CHANNEL,None)
    with (root/'logs/paused.stdout.log').open('wb') as output:
        child=subprocess.Popen(argv,cwd=root,env=env,stdout=output,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+30
            while not list((root/'logs/paused/native').glob('*/request.json')) and child.poll() is None and time.monotonic()<deadline:time.sleep(.02)
            assert child.poll() is None and list((root/'logs/paused/native').glob('*/request.json'))
            control=invoke(root,'control','--run','logs/paused/native/run.json','--control','pause')
            assert control.returncode==0,control.stdout+control.stderr
            assert child.wait(timeout=30)==1
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
    value=api.read_json(root/'logs/paused/orchestration-result.json')
    state=api.read_json(root/'logs/paused/native/run.json')
    assert value['status']=='partial' and value['native_terminal_reason']=='pause'
    assert state['process_owner']['state']=='cleanup-confirmed'


def test_legacy_resume_cannot_downgrade_new_mode_review_boundary(tmp_path):
    root=fixture(tmp_path/'repo');source=command(root,'clean','producer','--skill','quick-dev')
    assert json.loads(source.stdout.splitlines()[-1])['status']=='review-required'
    resumed=invoke(root,'resume','--skill','quick-dev','--resume-from','logs/producer/native/run.json',
        '--out','logs/downgrade','--target',TARGETS[0],'--target',TARGETS[1])
    assert resumed.returncode==1 and 'orchestration-resume-requires-mode-owner' in resumed.stdout
    assert not (root/'logs/downgrade').exists()


def test_cli_mode_boundaries_keep_clean_execution_outside_reuse_owner(tmp_path):
    root=fixture(tmp_path/'repo');put(root,'untracked.txt','retained dirty state')
    before={p.relative_to(root).as_posix():p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}
    refused=invoke(root,'orchestrate-plan','--mode','reuse','--target',TARGETS[0])
    assert refused.returncode==1 and 'target-worktree-dirty' in refused.stdout
    assert {p.relative_to(root).as_posix():p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}==before
    put(root,'scripts/skill_regression_orchestrator.py',"raise AssertionError('Clean execution imported reuse owner')\n")
    clean_plan=invoke(root,'orchestrate-plan','--mode','clean','--target',TARGETS[0])
    assert clean_plan.returncode==0,clean_plan.stdout+clean_plan.stderr
    for name in ['clean-one','clean-two']:
        result=invoke(root,'orchestrate-run','--mode','clean','--new-cycle',name,'--out','logs/'+name,'--target',TARGETS[0])
        assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr
        state=api.read_json(root/('logs/'+name+'/native/run.json'))
        assert state['metrics']['process_starts']==2 and state['metrics']['reused_claims']==0
        assert all(c['origin']=='fresh' for c in state['claims'].values())
    file=root/'logs/clean-two/orchestration-result.json';result=api.read_json(file);state=api.read_json(root/result['run'])
    assessment={'schema':orchestrator.REVIEW,'plan_id':result['plan_id'],'result_sha256':api.digest(file.read_bytes()),
        'git_head':result['git']['head'],'obligations':sorted(state['plan']['obligations']),'decision':'accept-candidate',
        'rationale':'Controlled protocol fixture, no provider call.','reviewer':{'kind':'llm','model':'fixture','run_reference':'logs/fixture-review'},'authorizes':[]}
    put(root,'logs/clean-review.json',json.dumps(assessment))
    reviewed=invoke(root,'orchestrate-review','--result','logs/clean-two/orchestration-result.json','--review','logs/clean-review.json')
    assert reviewed.returncode==0,reviewed.stdout+reviewed.stderr
    assert (root/'untracked.txt').read_text()=='retained dirty state'


@pytest.mark.parametrize("source_mode",["cycle","legacy-index"])
def test_cli_reuses_cross_cycle_cross_candidate_proofs_without_new_execution(tmp_path,source_mode):
    root=fixture(tmp_path/'repo')
    if source_mode=='cycle':
        assert json.loads(command(root,'clean','producer','--skill','quick-dev').stdout.splitlines()[-1])['status']=='review-required'
    else:
        result=invoke(root,'run','--skill','quick-dev','--out','logs/producer/native',*[arg for t in TARGETS for arg in ['--target',t]])
        assert result.returncode==0,result.stdout+result.stderr
    source=api.read_json(root/'logs/producer/native/run.json')
    banks={p.name:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    put(root,'audited-unrelated.json','{"audit":2}')
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','unrelated candidate change')
    args=[arg for target in TARGETS for arg in ['--target',target]]
    for explicit in [[],['--source-run','logs/producer/native/run.json']]:
        planned=invoke(root,'orchestrate-plan','--mode','reuse',*args,*explicit)
        assert planned.returncode==0,planned.stdout+planned.stderr
        value=json.loads(planned.stdout)
        assert len(value['reusable_claims'])==4 and all(v['action']=='reuse' for v in value['actions'].values())
    standalone=subprocess.run([sys.executable,*native_python_flags(),str(root/'scripts/skill_regression_orchestrator.py'),'plan',*args],cwd=root,capture_output=True,text=True)
    assert standalone.returncode==0,standalone.stdout+standalone.stderr
    assert json.loads(standalone.stdout)['mode']=='reuse' and len(json.loads(standalone.stdout)['reusable_claims'])==4
    run_args=['--new-cycle','successor','--out','logs/successor',*args,'--source-run','logs/producer/native/run.json']
    run=(invoke(root,'orchestrate-run','--mode','reuse',*run_args) if source_mode=='cycle' else
        subprocess.run([sys.executable,*native_python_flags(),str(root/'scripts/skill_regression_orchestrator.py'),'run',*run_args],cwd=root,capture_output=True,text=True))
    assert json.loads(run.stdout.splitlines()[-1])['status']=='review-required',run.stdout+run.stderr
    state=api.read_json(root/'logs/successor/native/run.json')
    assert state['candidate_ref']['candidate_sha256']!=source['candidate_ref']['candidate_sha256']
    assert state['metrics']['process_starts']==0 and state['metrics']['reused_claims']==4
    assert state['verification_cycle']!=source['verification_cycle']
    assert {p.name:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}==banks


@pytest.mark.parametrize('fault',['related-input','tampered-proof','unsettled-bank','held-owner','reset-cost'])
def test_cli_historical_reuse_refuses_invalid_originals(tmp_path,fault):
    root=fixture(tmp_path/'repo');command(root,'clean','producer','--skill','quick-dev')
    source=api.read_json(root/'logs/producer/native/run.json');attempt=evidence.verify_attempt(api,root,source['attempts'][0])
    if fault=='related-input':
        put(root,'shared.py','VALUE=2\n')
        git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','changed target input')
    elif fault=='tampered-proof':put(root,attempt['artifacts']['stdout.log']['path'],'changed original bytes')
    elif fault=='held-owner':
        tid=next(iter(attempt['groups'].values()))['row']['target_id']
        put(root,'logs/workflow-unit-budgets/skill-baseline/.leases/lineage-producer-'+tid+'.json',
            json.dumps({'schema':'toolchain.skill-baseline-unit-lease.v1','owner_root':str(root),'pid':99999999,'acquisition_id':'retained-original-owner','output':'logs/producer/native'}))
    else:
        from skill_baseline_continuation import _bank_path
        key=next(iter(attempt['budget_keys'].values()));bank=_bank_path(api,root,key);value=api.read_json(bank)
        if fault=='unsettled-bank':value['active_attempt']=api.read_json(root/attempt['artifacts']['budget-start.json']['path'])['active_attempt']
        else:value['spent']=0
        bank.write_bytes(api.wire(value))
    planned=invoke(root,'orchestrate-plan','--mode','reuse','--source-run','logs/producer/native/run.json',
        *[arg for t in TARGETS for arg in ['--target',t]])
    value=json.loads(planned.stdout)
    if fault in {'reset-cost','held-owner'}:
        affected=next(g['selector'] for g in attempt['groups'].values() if g['row']['target_id']==tid) if fault=='held-owner' else next(g['selector'] for gid,g in attempt['groups'].items() if attempt['budget_keys'][gid]==key)
        assert all(value['actions'][oid]['action']=='blocked' for oid,o in value['coverage']['obligations'].items() if o['selector']==affected)
        assert all(item['evidence_state']=='passed' for item in value['reusable_claims'].values())
    else:assert not value['reusable_claims'],{k:x['action'] for k,x in value['actions'].items()}
    if fault=='related-input':
        assert planned.returncode==0 and all(x['action']=='execute' for x in value['actions'].values())
    else:assert planned.returncode==1 and value['status']=='blocked'


@pytest.mark.parametrize('later_mode',['cycle','legacy-index','module-cycle'])
def test_cli_other_cycle_failure_blocks_old_green_without_resetting_budgets(tmp_path,later_mode):
    root=fixture(tmp_path/'repo');command(root,'clean','producer','--skill','quick-dev')
    path=root/'tests/test_feature.py';original=path.read_bytes()
    path.write_text(path.read_text().replace('sum([1,2]) == 3','sum([1,2]) == 4'))
    if later_mode=='module-cycle':
        import copy,skill_baseline_catalog as catalog
        policy=api.read_json(root/api.POLICY);row=copy.deepcopy(policy['catalog']['targets'][0]);row['selector']='tests/test_feature.py';row['target_id']=catalog.target_id(row['selector'])
        for c in row['consumers']:
            c['obligation_id']=catalog.obligation_id(row['target_id'],c['consumer']);c['legacy_index']=2;c['legacy_key']=c['consumer']+':2'
        policy['catalog']['targets'].append(row);put(root,api.POLICY,json.dumps(policy))
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','failed candidate')
    if later_mode=='cycle':failed=command(root,'clean','later','--skill','quick-dev')
    elif later_mode=='legacy-index':failed=invoke(root,'run','--skill','quick-dev','--out','logs/later/native',*[arg for t in TARGETS for arg in ['--target',t]])
    else:failed=invoke(root,'orchestrate-run','--mode','clean','--new-cycle','later','--skill','quick-dev','--out','logs/later','--target','tests/test_feature.py')
    assert failed.returncode==1 and api.read_json(root/'logs/later/native/run.json')['terminal_reason']=='partial',failed.stdout+failed.stderr
    path.write_bytes(original)
    git(root,'add','.');git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','restored candidate')
    banks={p.name:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    args=[arg for t in TARGETS for arg in ['--target',t]]
    planned=invoke(root,'orchestrate-plan','--mode','reuse','--source-run','logs/producer/native/run.json',*args)
    value=json.loads(planned.stdout);assert planned.returncode==1 and value['status']=='blocked'
    assert all(value['actions'][oid]['action']==('blocked' if o['selector']==TARGETS[1] else 'reuse')
        for oid,o in value['coverage']['obligations'].items())
    run=invoke(root,'orchestrate-run','--mode','reuse','--new-cycle','must-not-reset','--out','logs/refused',*args,
        '--source-run','logs/producer/native/run.json')
    assert json.loads(run.stdout.splitlines()[-1])['status']=='partial',run.stdout+run.stderr
    state=api.read_json(root/'logs/refused/native/run.json');assert state['metrics']['process_starts']==0
    assert {p.name:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}==banks


# ADR-0041: plan-only external evidence preserves native producer ownership.
def external_target(tmp_path, source_mode='cycle', *, controlled=False,complete_runtime=False):
    source=fixture(tmp_path/'producer')
    if complete_runtime:
        from skill_regression_applicability import distribution_closure
        import importlib.metadata
        plugins={d.metadata['Name'] for d in importlib.metadata.distributions()
            if any(ep.group=='pytest11' for ep in d.entry_points)}
        policy=api.read_json(source/api.POLICY)
        for row in policy['catalog']['targets']:
            row['environment_profile']['distributions']=sorted(distribution_closure(
                set(row['environment_profile'].get('distributions',['pytest','pluggy']))|plugins))
        put(source,api.POLICY,json.dumps(policy))
        git(source,'add','.');git(source,'-c','user.name=Regression Fixture',
            '-c','user.email=fixture@example.invalid','commit','-m','observe full selected plugin runtime closure')
    if controlled:
        policy=api.read_json(source/api.POLICY)
        for row in policy['catalog']['targets']:
            row['environment_profile'].update(execution_mode=evidence.CONTROLLED_PYTEST,
                environment_keys=['JMY_REUSE_CONTEXT'])
        put(source,api.POLICY,json.dumps(policy))
        git(source,'add','.');git(source,'-c','user.name=Regression Fixture',
            '-c','user.email=fixture@example.invalid','commit','-m','controlled source profile')
    if source_mode=='cycle':
        produced=command(source,'clean','producer','--skill','quick-dev')
    else:
        produced=invoke(source,'run','--skill','quick-dev','--out','logs/producer/native',
            *[a for t in TARGETS for a in ['--target',t]])
    if source_mode=='cycle':
        assert json.loads(produced.stdout.splitlines()[-1])['status']=='review-required',produced.stdout+produced.stderr
    else:
        assert produced.returncode==0,produced.stdout+produced.stderr
    target=tmp_path/'target'
    result=subprocess.run(['git','-c','safe.directory='+str(source),'clone','--quiet',str(source),str(target)],
        capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return source,target,api.read_json(source/'logs/producer/native/run.json')


@pytest.mark.parametrize('source_mode',['cycle','legacy-index'])
def test_cli_readonly_evidence_root_reuses_native_proofs_without_relocation(tmp_path,source_mode):
    source,target,state=external_target(tmp_path,source_mode)
    before={p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}
    # Unrelated producer dirt is not target dirt or permission to rewrite history.
    put(source,'unrelated-local.txt','retained producer state')
    args=[a for t in TARGETS for a in ['--target',t]]
    planned=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),*args)
    assert planned.returncode==0,planned.stdout+planned.stderr
    value=json.loads(planned.stdout)
    assert value['read_only'] is True and value['git']['clean']
    assert len(value['reusable_claims'])==4
    assert all(x['action']=='reuse' for x in value['actions'].values())
    assert all(x['historical_evidence_root']==str(source) for x in value['reusable_claims'].values())
    assert all(x['reusable']==2 for x in value['reuse_summary'].values())
    assert {p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}==before
    assert not (target/'logs/skill-regression-cycles').exists()
    assert orchestrator.git_state(api,target)['clean']


@pytest.mark.parametrize('fault',['related-input','tampered-proof','unsettled-bank','held-owner','reset-cost'])
def test_cli_readonly_evidence_root_keeps_original_guards(tmp_path,fault):
    source,target,state=external_target(tmp_path)
    attempt=evidence.verify_attempt(api,source,state['attempts'][0])
    if fault=='related-input':
        put(target,'shared.py','VALUE=2\n')
        git(target,'add','.')
        git(target,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
            'commit','-m','changed related input')
    elif fault=='tampered-proof':put(source,attempt['artifacts']['stdout.log']['path'],'changed original')
    elif fault=='held-owner':
        tid=next(iter(attempt['groups'].values()))['row']['target_id']
        put(source,'logs/workflow-unit-budgets/skill-baseline/.leases/lineage-producer-'+tid+'.json',
            json.dumps({'schema':'toolchain.skill-baseline-unit-lease.v1','owner_root':str(source),
            'pid':99999999,'acquisition_id':'retained-original-owner','output':'logs/producer/native'}))
    else:
        from skill_baseline_continuation import _bank_path
        key=next(iter(attempt['budget_keys'].values()));bank=_bank_path(api,source,key);value=api.read_json(bank)
        if fault=='unsettled-bank':value['active_attempt']=api.read_json(source/attempt['artifacts']['budget-start.json']['path'])['active_attempt']
        else:value['spent']=0
        bank.write_bytes(api.wire(value))
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    value=json.loads(p.stdout)
    if fault=='related-input':
        assert p.returncode==0 and not value['reusable_claims']
        assert all(a['action']=='execute' for a in value['actions'].values())
    else:
        assert p.returncode==1 and value['status']=='blocked'
        assert any(a['action']=='blocked' for a in value['actions'].values())
    assert all(x['evidence_state']=='passed' for x in value['reusable_claims'].values())


def test_cli_external_evidence_roots_keep_reuse_and_dirty_target_boundaries(tmp_path):
    source,target,state=external_target(tmp_path)
    put(target,'dirty.txt','retain')
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),'--target',TARGETS[0])
    assert p.returncode==1 and 'target-worktree-dirty' in p.stdout
    reused=command(target,'reuse','dirty-refused','--evidence-root',str(source))
    assert reused.returncode==1 and 'target-worktree-dirty' in reused.stdout
    assert not (target/'logs/dirty-refused').exists()
    for action,mode in [('orchestrate-plan','clean'),('orchestrate-run','clean')]:
        p=invoke(target,action,'--mode',mode,'--evidence-root',str(source),'--target',TARGETS[0])
        assert p.returncode==1 and 'evidence-roots-reuse-plan-or-run-only' in p.stdout


def test_cli_readonly_evidence_root_reports_unknown_contract_as_pending(tmp_path):
    source,target,state=external_target(tmp_path)
    policy=api.read_json(target/api.POLICY)
    policy['catalog']['targets'][0]['dependency_contract']['status']='unknown'
    put(target,api.POLICY,json.dumps(policy))
    git(target,'add','.')
    git(target,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
        'commit','-m','retain unknown dependency contract')
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    assert p.returncode==0,p.stdout+p.stderr
    value=json.loads(p.stdout)
    for counts in value['reuse_summary'].values():
        assert counts=={'total':2,'reusable':1,'not_reusable':0,'pending':1}
    assert all(value['actions'][oid]['action']!='reuse' for oid,o in value['coverage']['obligations'].items()
        if not o['input_contract']['complete'])


def test_cli_readonly_evidence_root_keeps_later_original_failure(tmp_path):
    source,target,state=external_target(tmp_path)
    path=source/'tests/test_feature.py';raw=path.read_bytes()
    path.write_bytes(raw.replace(b'sum([1,2]) == 3',b'sum([1,2]) == 4'))
    git(source,'add','.')
    git(source,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
        'commit','-m','later failed source candidate')
    failed=command(source,'clean','later','--skill','quick-dev')
    assert api.read_json(source/'logs/later/native/run.json')['terminal_reason']=='partial',failed.stdout+failed.stderr
    path.write_bytes(raw);git(source,'add','.')
    git(source,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
        'commit','-m','restore source input without erasing history')
    banks={p.name:p.read_bytes() for p in (source/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    value=json.loads(p.stdout);assert p.returncode==1 and value['status']=='blocked'
    assert all(value['actions'][oid]['action']==('blocked' if o['selector']==TARGETS[1] else 'reuse')
        for oid,o in value['coverage']['obligations'].items())
    assert {p.name:p.read_bytes() for p in (source/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}==banks


def test_cli_readonly_evidence_root_rejects_relocated_native_cycle(tmp_path):
    import shutil
    source,target,state=external_target(tmp_path)
    relocated=tmp_path/'relocated'
    p=subprocess.run(['git','-c','safe.directory='+str(source),'clone','--quiet',str(source),str(relocated)],
        capture_output=True,text=True)
    assert p.returncode==0,p.stderr
    shutil.copytree(api._cleanup_io_path(source/'logs',force=True),
        api._cleanup_io_path(relocated/'logs',force=True))
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(relocated),
        *[a for t in TARGETS for a in ['--target',t]])
    assert p.returncode==1 and 'cycle-binding' in p.stdout


def test_history_guard_reads_catalog_once_across_registered_cycles(tmp_path,monkeypatch):
    """ADR-0041: cycle proof checks retain scope without reparsing one catalog."""
    import skill_baseline_continuation as continuation
    root=fixture(tmp_path/'repo')
    for index in range(12):continuation._cycle_manifest(api,root,'registered-'+str(index))
    row=evidence.catalog_rows(api,root,['quick-dev','vdd'])[0]
    real=evidence.catalog_rows;reads=[]
    def observed(*args,**kwargs):
        reads.append(1)
        return real(*args,**kwargs)
    monkeypatch.setattr(evidence,'catalog_rows',observed)
    orchestrator.guard_reuse_history(api,root,{'selector':row['selector'],'target_id':row['target_id']})
    assert len(reads)<=4,reads


def test_readonly_unknown_inputs_do_not_hide_a_known_sibling_reservation(tmp_path):
    source,target,state=external_target(tmp_path)
    policy=api.read_json(target/api.POLICY)
    policy['catalog']['targets'][0]['dependency_contract']['status']='unknown'
    put(target,api.POLICY,json.dumps(policy));git(target,'add','.')
    git(target,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
        'commit','-m','retain opaque first target')
    attempt=evidence.verify_attempt(api,source,state['attempts'][0])
    gid=next(gid for gid,g in attempt['groups'].items() if g['selector']==TARGETS[0])
    from skill_baseline_continuation import _bank_path
    bank=_bank_path(api,source,attempt['budget_keys'][gid]);value=api.read_json(bank)
    value['active_attempt']=api.read_json(source/attempt['artifacts']['budget-start.json']['path'])['active_attempt']
    bank.write_bytes(api.wire(value));before=bank.read_bytes()
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    plan=json.loads(p.stdout);assert p.returncode==1 and plan['status']=='blocked'
    assert not plan['reusable_claims']
    assert all(s=={'total':2,'reusable':0,'not_reusable':0,'pending':2} for s in plan['reuse_summary'].values())
    unknown=[oid for oid,o in plan['coverage']['obligations'].items() if not o['input_contract']['complete']]
    known=[oid for oid,o in plan['coverage']['obligations'].items() if o['input_contract']['complete']]
    assert all('historical-proof-not-evaluated-incomplete-inputs' in plan['actions'][oid]['reasons'] for oid in unknown)
    assert all(plan['actions'][oid]['action']=='blocked' for oid in known)
    assert bank.read_bytes()==before


def test_readonly_partial_source_catalog_does_not_block_another_original(tmp_path):
    source,target,state=external_target(tmp_path)
    partial=fixture(tmp_path/'partial-source')
    policy=api.read_json(partial/api.POLICY);policy['catalog']['targets']=policy['catalog']['targets'][1:]
    for consumer in policy['catalog']['targets'][0]['consumers']:
        consumer['legacy_index']=0;consumer['legacy_key']=consumer['consumer']+':0'
    put(partial,api.POLICY,json.dumps(policy))
    p=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        '--evidence-root',str(partial),*[a for s in TARGETS for a in ['--target',s]])
    assert p.returncode==0,p.stdout+p.stderr
    plan=json.loads(p.stdout)
    assert len(plan['reusable_claims'])==4
    assert all(a['action']=='reuse' for a in plan['actions'].values())
    assert all(s=={'total':2,'reusable':2,'not_reusable':0,'pending':0} for s in plan['reuse_summary'].values())


@pytest.mark.parametrize('fault',['none','failure','reservation','owner','missing','resolved','reset-cost'])
def test_cli_reuse_plan_preserves_original_frozen_budget_guards(tmp_path,fault):
    """ADR-0041: old owner bank facts do not need v3 convenience flags."""
    from contextlib import nullcontext
    from scripts.tests.test_skill_baseline_continuation import _root,_run,_bank,_session
    from skill_baseline_scheduler import budget_lease
    root,candidate,enrolled=_root(tmp_path/'producer',permanent=fault=='failure',flaky=fault=='resolved')
    result=_run(root,candidate,'original')
    assert result.returncode==(1 if fault in {'failure','resolved'} else 0),result.stdout+result.stderr
    if fault=='resolved':
        import skill_baseline_continuation as continuation
        previous='original'
        for name in ['confirmation-one','confirmation-two']:
            confirmed=_run(root,candidate,name,'--resume-from','logs/'+previous+'/session.json',
                '--retry-target','tests/test_feature.py')
            assert confirmed.returncode==1,confirmed.stdout+confirmed.stderr
            previous=name
        session=_session(root,previous)
        protection=put(root,'logs/impact.json','{"kind":"controlled original-owner closure"}')
        review={'schema':continuation.REVIEW,'candidate_sha256':session['candidate_sha256'],
            'context_sha256':session['context_sha256'],'authorizes':[],
            'units':{'quick-dev:0':{'attempts_sha256':api.digest(api.wire(session['units']['quick-dev:0']['attempts'])),
                'decision':'accept-recorded-intermittency','impact_assessment':'Two real original-owner confirmations retain the intentional fixture failure.',
                'protection_evidence':[{'path':'logs/impact.json','sha256':api.digest(protection.read_bytes())}]}}}
        put(root,'logs/review.json',json.dumps(review))
        accepted=_run(root,candidate,'reviewed','--resume-from','logs/'+previous+'/session.json',
            '--retry-review','logs/review.json')
        assert accepted.returncode==0,accepted.stdout+accepted.stderr
    put(root,'scripts/skill_regression_orchestrator.py',Path(orchestrator.__file__).read_text())
    put(root,'.gitignore','logs/\n__pycache__/\n.pytest_cache/\n')
    git(root,'init');git(root,'config','core.longpaths','true');git(root,'add','.')
    git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
        'commit','-m','retained original owner fixture')
    bank=_bank(root,enrolled)
    if fault=='reservation':
        session=_session(root,'original');unit=session['units']['quick-dev:0']['attempts'][0]
        start=api.read_json(root/unit['artifacts']['budget-start.json']['path'])
        value=api.read_json(bank);value['active_attempt']=start['active_attempt']
        bank.write_bytes(api.wire(value))
    elif fault=='missing':bank.unlink()
    elif fault=='reset-cost':
        value=api.read_json(bank);assert value['spent']>0
        value['spent']=0;bank.write_bytes(api.wire(value))
    retained={p.relative_to(root).as_posix():p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}
    owned=budget_lease(api,root,bank.stem,'logs/held-owner') if fault=='owner' else nullcontext()
    with owned:
        planned=invoke(root,'orchestrate-plan','--mode','reuse','--target','tests/test_feature.py')
    value=json.loads(planned.stdout)
    allowed=fault in {'none','resolved'}
    assert planned.returncode==(0 if allowed else 1),value.get('actions',value.get('reason'))
    assert all(a['action']==('execute' if allowed else 'blocked') for a in value['actions'].values())
    assert {p.relative_to(root).as_posix():p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}==retained


@pytest.mark.parametrize('source_mode',['cycle','legacy-index'])
def test_cli_external_sources_supply_native_run_and_rechecked_review(tmp_path,source_mode):
    """ADR-0041: borrow original proofs without copying or renewing their cost."""
    source,target,produced=external_target(tmp_path,source_mode)
    put(source,'unrelated-local.txt','Retained original producer dirt')
    retained={p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}
    result=command(target,'reuse','borrowed','--evidence-root',str(source))
    value=json.loads(result.stdout.splitlines()[-1])
    assert value.get('status')=='review-required',value
    state=api.read_json(target/value['run'])
    assert state['terminal_reason']=='completed'
    assert state['metrics']['process_starts']==0 and state['metrics']['reused_claims']==4
    assert state['attempts']==[] and all(c['origin']=='reused' for c in state['claims'].values())
    assert {c['historical_evidence_root'] for c in state['claims'].values()}=={str(source)}
    for oid,item in state['claims'].items():
        native=evidence.verify_attempt(api,target,item['attempt'])
        assert native['binding']['producer_root']==str(source)
        from skill_baseline_continuation import verify_lineage_claim
        verify_lineage_claim(api,target,state['plan']['obligations'][oid],item)
    review={'schema':orchestrator.REVIEW,'authorizes':[],'plan_id':value['plan_id'],
        'result_sha256':api.digest((target/'logs/borrowed/orchestration-result.json').read_bytes()),
        'git_head':value['git']['head'],'decision':'accept-candidate',
        'reviewer':{'kind':'llm','model':'controlled-fixture','run_reference':'fixture-only-no-real-review'},
        'rationale':'Exercise the real review verifier; this fixture grants no admission.',
        'obligations':sorted(state['plan']['obligations'])}
    put(target,'logs/review.json',json.dumps(review))
    checked=invoke(target,'orchestrate-review','--result','logs/borrowed/orchestration-result.json',
        '--review','logs/review.json')
    assert checked.returncode==0,checked.stdout+checked.stderr
    assert json.loads(checked.stdout)['status']=='reviewed-candidate'
    assert {p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}==retained
    # A new reservation at the original owner invalidates the previously green
    # candidate at review time; a saved plan or LLM record cannot waive it.
    original=evidence.verify_attempt(api,source,produced['attempts'][0])
    from skill_baseline_continuation import _bank_path
    bank=_bank_path(api,source,next(iter(original['budget_keys'].values())))
    budget=api.read_json(bank)
    budget['active_attempt']=api.read_json(source/original['artifacts']['budget-start.json']['path'])['active_attempt']
    bank.write_bytes(api.wire(budget));unsettled=bank.read_bytes()
    rejected=invoke(target,'orchestrate-review','--result','logs/borrowed/orchestration-result.json',
        '--review','logs/review.json')
    assert rejected.returncode==1 and json.loads(rejected.stdout)['status']=='blocked'
    assert bank.read_bytes()==unsettled and orchestrator.git_state(api,target)['clean']


def test_cli_external_unknown_inputs_execute_fresh_and_keep_known_sibling_reuse(tmp_path):
    """ADR-0041: an opaque target is not promoted or a global reuse gate."""
    source,target,produced=external_target(tmp_path)
    policy=api.read_json(target/api.POLICY)
    policy['catalog']['targets'][0]['dependency_contract']['status']='unknown'
    put(target,api.POLICY,json.dumps(policy));git(target,'add','.')
    git(target,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid',
        'commit','-m','retain opaque target input')
    before={p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}
    result=command(target,'reuse','mixed','--evidence-root',str(source))
    value=json.loads(result.stdout.splitlines()[-1]);assert value.get('status')=='review-required',value
    state=api.read_json(target/value['run'])
    assert state['metrics']['process_starts']==2 and state['metrics']['reused_claims']==2
    for oid,item in state['claims'].items():
        assert item['evidence_state']=='passed'
        assert item['origin']==('fresh' if state['plan']['obligations'][oid]['selector']==TARGETS[0] else 'reused')
    assert {p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}==before


def test_cli_external_execution_checks_unselected_source_failures_locally(tmp_path):
    """ADR-0041: selecting one green never discharges another related owner."""
    source,target,produced=external_target(tmp_path)
    other=fixture(tmp_path/'other-owner');feature=other/'tests/test_feature.py'
    original=feature.read_bytes();feature.write_bytes(original.replace(b'sum([1,2]) == 3',b'sum([1,2]) == 4'))
    failed=command(other,'clean','failed','--skill','quick-dev')
    assert json.loads(failed.stdout.splitlines()[-1])['status']=='partial'
    feature.write_bytes(original)
    before={str(p):p.read_bytes() for owner in (source,other) for p in (owner/'logs').rglob('*') if p.is_file()}
    result=command(target,'reuse','mixed-failure','--evidence-root',str(source),'--evidence-root',str(other))
    value=json.loads(result.stdout.splitlines()[-1]);assert value.get('status')=='partial',value
    state=api.read_json(target/value['run'])
    assert state['metrics']['process_starts']==0 and state['metrics']['reused_claims']==2
    for oid,item in state['claims'].items():
        assert item['evidence_state']==('incomplete' if state['plan']['obligations'][oid]['selector']==TARGETS[1] else 'passed')
    assert {str(p):p.read_bytes() for owner in (source,other) for p in (owner/'logs').rglob('*') if p.is_file()}==before


def test_cli_review_keeps_native_source_domain_after_plan_metadata_is_changed(tmp_path):
    """ADR-0041: display/discovery metadata cannot shrink the native input domain."""
    source,target,produced=external_target(tmp_path)
    other=fixture(tmp_path/'other-owner')
    result=command(target,'reuse','original-domain','--evidence-root',str(source),'--evidence-root',str(other))
    value=json.loads(result.stdout.splitlines()[-1]);assert value.get('status')=='review-required',value
    state=api.read_json(target/value['run'])
    assert set(state['plan']['reuse_evidence_roots'])=={str(source),str(other)}
    feature=other/'tests/test_feature.py';original=feature.read_bytes()
    feature.write_bytes(original.replace(b'sum([1,2]) == 3',b'sum([1,2]) == 4'))
    failed=command(other,'clean','later-failure','--skill','quick-dev')
    assert json.loads(failed.stdout.splitlines()[-1])['status']=='partial'
    feature.write_bytes(original)
    # Controlled metadata tampering: leave the actual native domain intact.
    proposed=api.read_json(target/'logs/original-domain/orchestration-plan.json')
    proposed['evidence_roots']=[s for s in proposed['evidence_roots'] if s['root']!=str(other)]
    proposed['plan_id']=api.digest(api.wire({k:v for k,v in proposed.items() if k!='plan_id'}))
    put(target,'logs/original-domain/orchestration-plan.json',json.dumps(proposed))
    value['plan_id']=proposed['plan_id']
    result_path=target/'logs/original-domain/orchestration-result.json'
    result_path.write_bytes(api.wire(value))
    assessment={'schema':orchestrator.REVIEW,'authorizes':[],'plan_id':value['plan_id'],
        'result_sha256':api.digest(result_path.read_bytes()),'git_head':value['git']['head'],
        'decision':'accept-candidate','reviewer':{'kind':'llm','model':'controlled-fixture',
            'run_reference':'tamper-fixture-only'},'rationale':'A fixture record cannot waive the original native domain.',
        'obligations':sorted(state['plan']['obligations'])}
    put(target,'logs/review.json',json.dumps(assessment))
    checked=invoke(target,'orchestrate-review','--result','logs/original-domain/orchestration-result.json',
        '--review','logs/review.json')
    assert checked.returncode==1 and json.loads(checked.stdout)['status']=='blocked'


def test_planning_checks_each_original_history_once_per_obligation(tmp_path,monkeypatch):
    """ADR-0041: retain every original domain without repeated global scans."""
    source,target,state=external_target(tmp_path)
    calls=[];real=orchestrator.guard_reuse_history
    def observed(api,producer,obligation,**kwargs):
        calls.append((str(producer),obligation['obligation_id']))
        return real(api,producer,obligation,**kwargs)
    monkeypatch.setattr(orchestrator,'guard_reuse_history',observed)
    value=orchestrator.plan(api,target,['quick-dev','vdd'],TARGETS,evidence_roots=[str(source)])
    assert len(value['reusable_claims'])==4
    assert len(calls)==8,{'guard_calls':len(calls),'expected_original_domains':8}


@pytest.mark.parametrize('fault',['none','declared-env','path','startup','related-input','tampered-proof'])
def test_cli_controlled_external_context_projects_only_derived_repository_paths(tmp_path,monkeypatch,fault):
    """ADR-0041: authenticate both sealed contexts; retain actual environment changes."""
    import os
    monkeypatch.setenv('JMY_REUSE_CONTEXT','original')
    # Fixture owners use the supported CLI startup independently of pytest's mode.
    # The negative changes the actual next owner, not an ineffective parent env.
    startup=['env']
    def actual_invoke(root,*args):
        return _preflight_invoke(root,*args,startup=startup[0])
    monkeypatch.setattr(sys.modules[__name__],'invoke',actual_invoke)
    source,target,state=external_target(tmp_path,controlled=True)
    if fault=='declared-env':monkeypatch.setenv('JMY_REUSE_CONTEXT','changed')
    elif fault=='path':monkeypatch.setenv('PATH',os.environ['PATH']+os.pathsep+str(tmp_path/'different-search-root'))
    elif fault=='startup':startup[0]='off'
    elif fault=='related-input':
        put(target,'shared.py','VALUE=2\n');git(target,'add','.')
        git(target,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','changed related source')
    elif fault=='tampered-proof':
        reference=state['attempts'][0];put(source,reference['path'],'{}')
    before={p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}
    result=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    assert result.returncode==(1 if fault=='tampered-proof' else 0),result.stderr
    value=json.loads(result.stdout)
    assert len(value['reusable_claims'])==(4 if fault=='none' else 0),value['actions']
    assert {p.relative_to(source).as_posix():p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}==before
    assert orchestrator.git_state(api,target)['clean']
    if fault=='none':
        result=command(target,'reuse','projected','--evidence-root',str(source))
        assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stderr
        native=api.read_json(target/'logs/projected/native/run.json')
        assert native['metrics']['process_starts']==0 and native['metrics']['reused_claims']==4
        location='logs/projected/orchestration-result.json';file=target/location;value=api.read_json(file)
        record={'schema':orchestrator.REVIEW,'authorizes':[],'plan_id':value['plan_id'],
            'result_sha256':api.digest(file.read_bytes()),'git_head':value['git']['head'],
            'decision':'accept-candidate','reviewer':{'kind':'llm','model':'controlled-fixture',
                'run_reference':'controlled-fixture-only'},'rationale':'Fixture protocol only; no real review.',
            'obligations':sorted(native['plan']['obligations'])}
        put(target,'logs/review.json',json.dumps(record))
        checked=invoke(target,'orchestrate-review','--result',location,'--review','logs/review.json')
        assert json.loads(checked.stdout)['status']=='reviewed-candidate',checked.stdout+checked.stderr


@pytest.mark.parametrize('controlled',[False,True])
def test_native_path_environment_is_recorded_without_fixture_source_patching(tmp_path,controlled):
    source,target,state=external_target(tmp_path,controlled=controlled)
    original=evidence.verify_attempt(api,source,state['attempts'][0])
    report=api.read_json(source/original['artifacts']['case-report.json']['path'])
    values=report['runtime']['startup_environment']
    assert {'PATH','PYTHONPATH','PYTHONHOME'}<=set(values),sorted(values)
    assert values['PATH'].startswith(str(Path(original['binding']['executable']).parent))
    assert str(source/'scripts') in values['PYTHONPATH'].split(__import__('os').pathsep)
    assert original['binding'].get('startup_environment',values)==values


def test_cli_readonly_discovery_preserves_original_git_index(tmp_path):
    """ADR-0041: status queries must not refresh an original producer index."""
    import os
    source=fixture(tmp_path/'producer');target=tmp_path/'target'
    cloned=subprocess.run(['git','clone','--quiet',str(source),str(target)],capture_output=True,text=True)
    assert cloned.returncode==0,cloned.stderr
    original_index=(source/'.git/index').read_bytes()
    file=source/'shared.py';metadata=file.stat();original=file.read_bytes()
    os.utime(file,(metadata.st_atime,metadata.st_mtime-1000))
    result=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['git']['clean']
    assert file.read_bytes()==original
    assert (source/'.git/index').read_bytes()==original_index


import os

def _preflight_checkpoint(root):
    git(root,'add','.')
    git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','declared launch prerequisites')

def _preflight_invoke(root,*args,startup='env',extra_env=None):
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1' if startup=='env' else '0')
    env.pop(api.CHANNEL,None);env.pop('PYTHONIOENCODING',None)
    if extra_env:env.update(extra_env)
    flags=['-B']+(['-X','utf8'] if startup=='flag' else [])
    return subprocess.run([sys.executable,*flags,str(root/'scripts/skill_baseline.py'),*args],cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',timeout=180)

def _preflight_run(root,**kwargs):
    return _preflight_invoke(root,'orchestrate-run','--mode','clean','--skill','quick-dev','--new-cycle','probe',
        '--out','logs/probe','--target',TARGETS[0],**kwargs)

def _preflight_refused_before_native(root,result,reason):
    assert result.stdout.strip(),result.stderr
    value=json.loads(result.stdout.splitlines()[-1])
    assert result.returncode==1 and value['status']=='blocked',value
    assert reason in json.dumps(value),value
    assert not (root/'logs/probe').exists()
    assert not (root/'logs/skill-regression-cycles/probe').exists()
    assert not list((root/'logs/workflow-unit-budgets').glob('**/*.json'))

@pytest.mark.parametrize('startup',['off','env'])
def test_launch_requires_actual_utf8_and_declared_executable(tmp_path,startup):
    root=fixture(tmp_path/'repo')
    if startup=='env':
        policy=api.read_json(root/api.POLICY)
        policy['catalog']['targets'][0]['environment_profile']['executables']=[{'name':'missing-regression-test-tool','probe_args':['--version'],'stdout_prefix':'fixture ' }]
        put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    result=_preflight_run(root,startup=startup)
    _preflight_refused_before_native(root,result,'python-utf8-startup-required' if startup=='off' else 'executable-unavailable')

def test_missing_scoped_git_reference_refuses_before_native(tmp_path):
    root=fixture(tmp_path/'repo');tree=git(root,'rev-parse','HEAD:tests').strip()
    put(root,'reference_contract.py',"PATH = 'tests'\nTREE = "+repr(tree)+'\n')
    policy=api.read_json(root/api.POLICY)
    policy['catalog']['targets'][0]['environment_profile']['git_refs']=[{'ref':'refs/heads/fixture-history',
        'path_from':{'source':'reference_contract.py','constant':'PATH'},'tree_from':{'source':'reference_contract.py','constant':'TREE'}}]
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    _preflight_refused_before_native(root,_preflight_run(root),'git-reference-unavailable')

@pytest.mark.parametrize('path',['tests/missing.py','tests'])
def test_missing_or_non_blob_history_input_refuses_before_native(tmp_path,path):
    root=fixture(tmp_path/'repo');commit=git(root,'rev-parse','HEAD').strip()
    put(root,'reference_contract.py','BASE = '+repr(commit)+'\n')
    policy=api.read_json(root/api.POLICY)
    policy['catalog']['targets'][0]['environment_profile']['git_refs']=[{
        'commit_from':{'source':'reference_contract.py','constant':'BASE'},'path':path}]
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    _preflight_refused_before_native(root,_preflight_run(root),'git-blob-unavailable')

def test_history_blob_snapshot_binds_effective_git_show_bytes(tmp_path):
    from skill_regression_modes import input_snapshot
    root=fixture(tmp_path/'repo');path='tests/test_feature.py';commit=git(root,'rev-parse','HEAD').strip()
    put(root,'reference_contract.py','BASE = '+repr(commit)+'\n')
    revision=commit+':'+path
    profile={'git_refs':[{'commit_from':{'source':'reference_contract.py','constant':'BASE'},'path':path}]}
    before,reasons=input_snapshot(api,root,profile)
    original=subprocess.check_output(['git','show',revision],cwd=root)
    assert not reasons and before['git_refs']==[{'commit':commit,'path':path,'blob':{
        'object_id':git(root,'rev-parse',revision).strip(),'sha256':api.digest(original)}}]
    replacement=subprocess.check_output(['git','hash-object','-w','--stdin'],cwd=root,input=b'replacement\x00blob')
    git(root,'replace',before['git_refs'][0]['blob']['object_id'],replacement.decode('ascii').strip())
    after,reasons=input_snapshot(api,root,profile)
    assert not reasons and after['git_refs'][0]['blob']['sha256']==api.digest(b'replacement\x00blob')
    assert before!=after and git(root,'rev-parse','HEAD').strip()==commit

def test_candidate_identity_cache_preserves_live_hash_and_fresh_objects(tmp_path,monkeypatch):
    import skill_baseline_evidence as evidence
    candidate={'schema':'test-candidate.v1','nested':{'value':1}}
    reference=evidence.store_candidate(api,tmp_path,candidate)
    file=tmp_path/reference['path'];wire=api.wire;serialized=[]
    def counted(value):
        serialized.append(value)
        return wire(value)
    monkeypatch.setattr(api,'wire',counted)
    with evidence.candidate_identity_cache():
        first=evidence.read_candidate(api,tmp_path,reference)
        first['nested']['value']=2
        assert evidence.read_candidate(api,tmp_path,reference)==candidate
        with pytest.raises(ValueError,match='shared-candidate-subject'):
            evidence.read_candidate(api,tmp_path,{**reference,'candidate_sha256':'0'*64})
        assert len(serialized)==1
        file.write_bytes(wire(first)+b'\n')
        with pytest.raises(ValueError,match='shared-candidate-corrupt'):
            evidence.read_candidate(api,tmp_path,reference)
    file.write_bytes(wire(candidate)+b'\n')
    with evidence.candidate_identity_cache():
        assert evidence.read_candidate(api,tmp_path,reference)==candidate
    assert len(serialized)==2

def test_unselected_requirement_does_not_block_healthy_scope(tmp_path):
    root=fixture(tmp_path/'repo');policy=api.read_json(root/api.POLICY)
    policy['catalog']['targets'][1]['environment_profile']['executables']=[{'name':'missing-unselected-regression-tool','probe_args':['--version'],'stdout_prefix':'fixture '}]
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    result=_preflight_run(root)
    assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr

def test_explicit_utf8_flag_reaches_default_file_and_grandchild_decoding(tmp_path):
    root=fixture(tmp_path/'repo')
    put(root,'payload.txt',''.join(chr(value) for value in [0x4e2d,0x6587,32,0x2014]))
    put(root,'tests/test_feature.py',r"""from pathlib import Path
import json,subprocess,sys

def test_alpha():
    payload=Path(__file__).parents[1]/'payload.txt'
    assert payload.read_text() == ''.join(chr(value) for value in [0x4e2d,0x6587,32,0x2014])
    code="import json,sys;from pathlib import Path;print(json.dumps({'utf8':sys.flags.utf8_mode,'text':Path(sys.argv[1]).read_text()},ensure_ascii=False))"
    child=subprocess.run([sys.executable,'-c',code,str(payload)],capture_output=True,text=True,check=True)
    value=json.loads(child.stdout)
    assert value['utf8']==1 and value['text']==payload.read_text()

def test_beta():
    assert True
""")
    policy=api.read_json(root/api.POLICY)
    policy['catalog']['targets'][0]['dependency_contract']['data']=['payload.txt']
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    result=_preflight_run(root,startup='flag')
    assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr

def test_conflicting_child_stdio_is_rejected_before_native(tmp_path):
    root=fixture(tmp_path/'repo')
    _preflight_refused_before_native(root,_preflight_run(root,extra_env={'PYTHONIOENCODING':'cp936'}),'python-utf8-runtime-mismatch')


@pytest.mark.parametrize('valid',[True,False])
def test_preflight_checks_real_executable_identity_and_version(tmp_path,valid):
    root=fixture(tmp_path/'repo');policy=api.read_json(root/api.POLICY)
    policy['catalog']['targets'][0]['environment_profile']['executables']=[{'name':Path(sys.executable).name,
        'probe_args':['--version'],'stdout_prefix':'Python ' if valid else 'not-python '}]
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    result=_preflight_run(root)
    if valid:assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr
    else:_preflight_refused_before_native(root,result,'executable-probe-failed')

@pytest.mark.parametrize('failure',['missing','version'])
def test_preflight_python_requirements_fail_before_reservations(tmp_path,failure):
    root=fixture(tmp_path/'repo');policy=api.read_json(root/api.POLICY);profile=policy['catalog']['targets'][0]['environment_profile']
    if failure=='missing':profile['distributions']=['pytest','pluggy','missing-preflight-fixture-distribution']
    else:
        put(root,'requirements-fixture.txt','pytest==0.0\n')
        profile['python_requirements']=[{'requirement':'pytest==0.0','module':'pytest','source':'requirements-fixture.txt'}]
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    _preflight_refused_before_native(root,_preflight_run(root),'python-distribution-unavailable' if failure=='missing' else 'python-distribution-version-mismatch')

def _preflight_reference_fixture(tmp_path):
    source=fixture(tmp_path/'source');tree=git(source,'rev-parse','HEAD:tests').strip()
    put(source,'reference_contract.py',"PATH = 'tests'\nTREE = "+repr(tree)+'\n')
    policy=api.read_json(source/api.POLICY)
    policy['catalog']['targets'][0]['environment_profile']['git_refs']=[{'ref':'refs/heads/fixture-history',
        'path_from':{'source':'reference_contract.py','constant':'PATH'},'tree_from':{'source':'reference_contract.py','constant':'TREE'}}]
    put(source,api.POLICY,json.dumps(policy));_preflight_checkpoint(source);git(source,'branch','fixture-history')
    target=tmp_path/'target';result=subprocess.run(['git','clone','--quiet',str(source),str(target)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return source,target

def test_preflight_reference_preparation_is_atomic_and_does_not_merge(tmp_path):
    source,target=_preflight_reference_fixture(tmp_path);head=git(target,'rev-parse','HEAD');index=(source/'.git/index').read_bytes()
    missing=_preflight_invoke(target,'preflight','--skill','quick-dev','--target',TARGETS[0])
    assert missing.returncode==1 and 'git-reference-unavailable' in missing.stdout
    result=_preflight_invoke(target,'preflight','--skill','quick-dev','--target',TARGETS[0],'--prepare-git-from',str(source))
    record=json.loads(result.stdout);assert result.returncode==0 and record['status']=='ready',result.stdout+result.stderr
    assert len(record['prepared_refs'])==1
    assert git(target,'rev-parse','HEAD')==head
    assert git(target,'rev-parse','refs/heads/fixture-history')==git(source,'rev-parse','refs/heads/fixture-history')
    assert git(target,'status','--porcelain')=='' and (source/'.git/index').read_bytes()==index
    used=_preflight_run(target)
    assert json.loads(used.stdout.splitlines()[-1])['status']=='review-required',used.stdout+used.stderr

@pytest.mark.parametrize('fault',['source-mismatch','existing-mismatch','shared-worktree'])
def test_preflight_reference_preparation_preserves_existing_domains(tmp_path,fault):
    source,target=_preflight_reference_fixture(tmp_path)
    if fault=='source-mismatch':
        wrong=git(target,'rev-parse','HEAD^{tree}').strip()
        put(target,'reference_contract.py',"PATH = 'tests'\nTREE = "+repr(wrong)+'\n');_preflight_checkpoint(target)
    elif fault=='existing-mismatch':
        put(target,'tests/test_feature.py','def test_alpha():\n    assert True\ndef test_beta():\n    assert True\n')
        _preflight_checkpoint(target);git(target,'branch','fixture-history')
    else:
        target=tmp_path/'shared-worktree';git(source,'worktree','add','--detach',str(target),'HEAD')
    head=git(target,'rev-parse','HEAD');source_ref=git(source,'rev-parse','refs/heads/fixture-history')
    before=subprocess.run(['git','-C',str(target),'rev-parse','--verify','refs/heads/fixture-history'],capture_output=True,text=True)
    result=_preflight_invoke(target,'preflight','--skill','quick-dev','--target',TARGETS[0],'--prepare-git-from',str(source))
    assert result.returncode==1,result.stdout+result.stderr
    expected={'source-mismatch':'source-mismatch','existing-mismatch':'git-reference-tree-mismatch','shared-worktree':'shared-git-directory'}[fault]
    assert expected in result.stdout
    after=subprocess.run(['git','-C',str(target),'rev-parse','--verify','refs/heads/fixture-history'],capture_output=True,text=True)
    assert (before.returncode,before.stdout)==(after.returncode,after.stdout)
    assert git(target,'rev-parse','HEAD')==head and git(source,'rev-parse','refs/heads/fixture-history')==source_ref


def test_preflight_rejects_execution_options_without_side_effects(tmp_path):
    root=fixture(tmp_path/'repo')
    result=_preflight_invoke(root,'preflight','--target',TARGETS[0],'--out','logs/probe')
    assert result.returncode==1 and 'regression-preflight-scope-options-only' in result.stdout
    assert not (root/'logs/probe').exists()


def test_preflight_reference_preparation_checks_all_refs_before_creating_any(tmp_path):
    source,target=_preflight_reference_fixture(tmp_path)
    git(source,'branch','missing-history')
    policy=api.read_json(target/api.POLICY)
    refs=policy['catalog']['targets'][0]['environment_profile']['git_refs']
    refs.insert(0,{**refs[0],'ref':'refs/heads/missing-history'})
    put(target,api.POLICY,json.dumps(policy))
    put(target,'tests/test_feature.py','def test_alpha():\n    assert True\ndef test_beta():\n    assert True\n')
    _preflight_checkpoint(target);git(target,'branch','fixture-history')
    result=_preflight_invoke(target,'preflight','--target',TARGETS[0],'--prepare-git-from',str(source))
    assert result.returncode==1 and 'git-reference-tree-mismatch' in result.stdout
    check=subprocess.run(['git','-C',str(target),'show-ref','--verify','refs/heads/missing-history'],capture_output=True)
    assert check.returncode!=0


@pytest.mark.parametrize('startup',['env','flag'])
def test_preflight_system_locale_does_not_override_actual_utf8_reads(tmp_path,startup):
    """The OS codec is independent of the actual owner and descendant defaults."""
    import codecs,locale
    root=fixture(tmp_path/'repo')
    result=_preflight_invoke(root,'preflight','--skill','quick-dev','--target',TARGETS[0],startup=startup)
    report=json.loads(result.stdout)
    assert result.returncode==0 and report['status']=='ready',result.stdout+result.stderr
    runtime=[v for v in report['checks'] if v['kind']=='python-runtime']
    assert runtime
    for check in runtime:
        observed=check['observed']
        assert observed['utf8']==1 and observed['text_ok'] is True
        assert observed['descendant']['utf8']==1 and observed['descendant']['text_ok'] is True
        assert codecs.lookup(observed['encoding']).name=='utf-8'
        assert codecs.lookup(observed['descendant']['encoding']).name=='utf-8'
    # Record the actual system codec in the test report without using it as a gate.
    assert isinstance(locale.getencoding(),str)


@pytest.mark.parametrize('fault',['none','rg','main'])
def test_formal_launch_real_rg_and_local_main_controls(tmp_path,fault):
    """Use the declared real executable and real Git reference in the public CLI."""
    import shutil
    assert shutil.which('rg'),'The positive control requires real ripgrep in PATH'
    root=fixture(tmp_path/'repo');tree=git(root,'rev-parse','HEAD:tests').strip()
    put(root,'reference_contract.py',"PATH = 'tests'\nTREE = "+repr(tree)+'\n')
    policy=api.read_json(root/api.POLICY);profile=policy['catalog']['targets'][0]['environment_profile']
    profile['executables']=[{'name':'rg','probe_args':['--version'],'stdout_prefix':'ripgrep '}]
    profile['git_refs']=[{'ref':'refs/heads/main','path_from':{'source':'reference_contract.py','constant':'PATH'},
                          'tree_from':{'source':'reference_contract.py','constant':'TREE'}}]
    put(root,api.POLICY,json.dumps(policy));_preflight_checkpoint(root)
    git(root,'update-ref','refs/heads/main','HEAD');git(root,'checkout','--detach','HEAD')
    options={}
    if fault=='main':git(root,'update-ref','-d','refs/heads/main')
    elif fault=='rg':
        search=[str(Path(shutil.which('git')).parent),str(Path(sys.executable).parent)]
        if os.name=='nt':
            search.extend([str(Path(os.environ['SystemRoot'])/'System32'),str(Path(shutil.which('powershell')).parent)])
        assert shutil.which('rg',path=os.pathsep.join(search)) is None
        options={'extra_env':{'PATH':os.pathsep.join(search)}}
    if fault=='none':
        result=_preflight_invoke(root,'preflight','--skill','quick-dev','--target',TARGETS[0])
        report=json.loads(result.stdout)
        assert result.returncode==0 and report['status']=='ready',result.stdout+result.stderr
        assert any(v['kind']=='executable' and v['name']=='rg' for v in report['checks'])
        assert any(v['kind']=='git-reference' and v['ref']=='refs/heads/main' for v in report['checks'])
    else:
        result=_preflight_run(root,**options)
        _preflight_refused_before_native(root,result,'executable-unavailable' if fault=='rg' else 'git-reference-unavailable')


def test_approved_module_retains_exact_native_parameter_order():
    nodes=['tests/test_scope.py::test_a[1]','tests/test_scope.py::test_a[2]']
    proof={'path':'logs/known/attempt.json','sha256':'a'*64}
    approved={'attempt':proof,'nodes':nodes,'evidence_state':'passed'}
    actual=orchestrator._classify_case_impact(nodes,approved,nodes,[],[],reasons=[])
    assert actual['status']=='reuse' and actual['reference']==proof
    assert not actual['minimum_confirmation_nodeids'] and not actual['other_unproven_nodeids']


def test_partial_history_preserves_changed_failed_and_unproven_cases_separately():
    nodes=['a[1]','a[2]','b','c']
    reasons=['historical-input-contract-incomplete','regression-related-history-failure-needs-original-owner']
    actual=orchestrator._classify_case_impact(nodes,None,['a[1]','b','c'],['b'],['a[1]'],reasons=reasons)
    assert actual['status']=='blocked' and actual['reference'] is None
    assert actual['minimum_confirmation_nodeids']==['a[1]','a[2]','b']
    assert actual['other_unproven_nodeids']==['c'] and sorted(reasons)==actual['reasons']


@pytest.mark.parametrize('other',[['b','a'],['a'],['a','b','c']])
def test_complete_module_proof_does_not_cover_changed_collection(other):
    approved={'attempt':{'path':'logs/known/attempt.json'},'nodes':other,'evidence_state':'passed'}
    actual=orchestrator._classify_case_impact(['a','b'],approved,other,[],[],reasons=[])
    assert actual['status']=='blocked' and actual['reference'] is None
    assert 'native-node-order-or-coverage-differs' in actual['reasons']


@pytest.mark.parametrize('current,original',[([],[]),(['a','a'],['a']),(['a'],['a','a'])])
def test_malformed_node_set_fails_closed(current,original):
    with pytest.raises(ValueError,match='duplicate-or-empty-node-inventory'):
        orchestrator._classify_case_impact(current,None,original,[],[],reasons=[])


@pytest.mark.parametrize('failed',[False, True])
def test_case_impact_cli_uses_real_native_collection_and_authority(tmp_path,failed):
    """ADR-0041: the dry report still relies on the ordinary evidence owner."""
    root=fixture(tmp_path/'repo')
    selector=TARGETS[1]
    code=root/'tests/test_feature.py'
    if failed:
        # Backend diagnostics remain capped at 64 KiB. A real historical test
        # blob may be larger and must still reach the applicability checks.
        original=code.read_bytes()+b'\n'+(b'# historical source content\n'*3000)
        assert len(original)>65536
        code.write_bytes(original.replace(b'== 3',b'== 4'))
        git(root,'add','.')
        git(root,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','Expected fixture failure')
    source=invoke(root,'orchestrate-run','--mode','clean','--skill','quick-dev','--workers','1',
        '--new-cycle','impact-fixture','--out','logs/impact-fixture','--target',selector)
    value=json.loads(source.stdout.splitlines()[-1])
    assert value['status']==('partial' if failed else 'review-required'),value
    original_run=root/value['run']
    original_bytes=original_run.read_bytes()
    if failed:
        code.write_bytes(original)
        git(root,'add','.')
        git(root,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','Repair fixture test')
    run=subprocess.run([sys.executable,*native_python_flags(),str(root/'scripts/skill_regression_orchestrator.py'),
        'plan','--skill','quick-dev','--workers','1','--case-impact-from',str(original_run),'--target',selector],
        cwd=root,capture_output=True,text=True,timeout=90,check=False)
    impact=json.loads(run.stdout)
    assert impact['status']==('blocked' if failed else 'ready'),impact
    item,=impact['obligations']
    assert item['nodes']==[selector] and impact['test_cases_executed']==0
    assert item['minimum_confirmation_nodeids']==([selector] if failed else [])
    if failed:
        assert any('failure-needs-original-owner' in reason for reason in item['reasons'])
        assert not item['reference']
    else:assert item['status']=='reuse' and item['reference']
    assert original_run.read_bytes()==original_bytes and api.current(root) is None


def test_case_impact_source_refuses_missing_non_blob_and_oversized_objects(tmp_path,monkeypatch):
    root=tmp_path/'repo'
    root.mkdir()
    relative='tests/test_large.py'
    put(root,relative,'#'*(orchestrator.IMPACT_SOURCE_LIMIT+1))
    git(root,'init')
    git(root,'add','.')
    git(root,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','Oversized blob')
    revision=git(root,'rev-parse','HEAD').strip()
    original_git=orchestrator._impact_git
    calls=[]

    def observe(*args,**kwargs):
        calls.append(args[2:])
        return original_git(*args,**kwargs)

    monkeypatch.setattr(orchestrator,'_impact_git',observe)
    for path in ('tests/test_missing.py','tests'):
        with pytest.raises(ValueError,match='regression-impact-source-blob-unavailable'):
            orchestrator._impact_source_blob(api,root,revision,path)
    with pytest.raises(ValueError,match='regression-impact-source-blob-too-large'):
        orchestrator._impact_source_blob(api,root,revision,relative)
    assert len(calls)==3 and all(call[1]=='ls-tree' for call in calls)


def test_case_impact_source_refuses_same_size_different_content(tmp_path,monkeypatch):
    original=b'pass\n'
    object_id=hashlib.sha1(b'blob 5\0'+original).hexdigest().encode('ascii')
    listing=b'100644 blob '+object_id+b' 5\ttest_example.py\0'
    outputs=iter([listing,b'fail\n'])
    monkeypatch.setattr(orchestrator,'_impact_git',lambda *args,**kw:next(outputs))
    with pytest.raises(ValueError,match='regression-impact-source-blob-identity-mismatch'):
        orchestrator._impact_source_blob(api,tmp_path,'0'*40,'test_example.py')
