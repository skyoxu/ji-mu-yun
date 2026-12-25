"""Native proof producer and every consumer agree on physical coverage."""
from pathlib import Path
import json,sys
import pytest
from contextlib import contextmanager
sys.path[:0]=[str(Path(__file__).resolve().parents[2]),str(Path(__file__).resolve().parents[1])]
import skill_baseline as baseline
import skill_baseline_continuation as frozen
from scripts.tests.test_skill_baseline import candidate_file,invoke,put,native_python_flags
from scripts.tests.test_skill_baseline_continuation import _root,_run,_session,_bank


@contextmanager
def _hard_interruption_fixture(tmp_path, mode='clean'):
    """ADR-0041/0058: a real collector and nested child lose their Job owner."""
    import os, subprocess, time
    import skill_baseline_recovery as recovery
    from scripts.tests.test_skill_regression_orchestrator import fixture
    root = fixture(tmp_path/'original')
    policy = baseline.read_json(root/baseline.POLICY)
    policy['shared_roots'].extend(recovery.CONTROL_FILES)
    put(root, baseline.POLICY, json.dumps(policy))
    put(root, 'tests/test_feature.py', '''import json,subprocess,sys,time
from pathlib import Path
import pytest
@pytest.mark.parametrize('value',[1,2])
def test_alpha(value):
    child=subprocess.Popen([sys.executable,'-B','-c','import time;time.sleep(300)'])
    Path('logs/started-child.json').write_text(json.dumps({'pid':child.pid}))
    while True:time.sleep(.05)
def test_beta():
    assert 1 == 1
''')
    argv = [sys.executable, *native_python_flags(), str(root/'scripts/skill_baseline.py'),
        'orchestrate-run', '--mode', mode, '--workers', '1', '--new-cycle', 'interrupted',
        '--target', 'tests/test_feature.py::test_alpha', '--out', 'logs/interrupted']
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env.pop(baseline.CHANNEL, None)
    with (tmp_path/'owner.log').open('wb') as log:
        owner = subprocess.Popen(argv, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            out=root/'logs/interrupted/native'
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                units=list(out.glob('*/process.json')) if out.exists() else []
                if units and (root/'logs/started-child.json').exists():break
                assert owner.poll() is None,(tmp_path/'owner.log').read_text(errors='replace')
                time.sleep(.05)
            assert units and (root/'logs/started-child.json').exists()
            yield root, owner, out, units[0].parent
        finally:
            if owner.poll() is None:owner.kill()
            owner.wait(timeout=10)


@contextmanager
def _wait_for_job_shutdown(owner, descendant):
    """Pin the observed child while the Job terminates after owner exit."""
    import ctypes
    import time
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.restype = ctypes.c_int
    handle = kernel.OpenProcess(0x100000, False, descendant)  # SYNCHRONIZE only
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        deadline = time.monotonic() + 10
        owner.kill()
        owner.wait(timeout=max(0, deadline - time.monotonic()))
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        assert remaining_ms >= 0, 'Owner exceeded the shutdown budget'
        result = kernel.WaitForSingleObject(handle, remaining_ms)
        if result == 0xffffffff:
            raise ctypes.WinError(ctypes.get_last_error())
        assert result == 0, 'Job descendant did not exit within the shutdown budget'
        yield
    finally:
        if not kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows Job interruption contract')
@pytest.mark.parametrize('mode,alternate_case',[
    pytest.param('clean',False,id='False'), pytest.param('clean',True,id='True'),
    pytest.param('fresh-shared',False,id='fresh-shared')])
def test_hard_interruption_recovery_retains_unknown_cost_and_one_isolated_successor(tmp_path,mode,alternate_case):
    import skill_baseline_recovery as recovery
    with _hard_interruption_fixture(tmp_path,mode) as (root, owner, out, unit):
        descendant=baseline.read_json(root/'logs/started-child.json')['pid']
        with _wait_for_job_shutdown(owner, descendant):
            with recovery._stopped(baseline,descendant) as stopped_child:
                assert stopped_child['state'] in {'kernel-no-such-process','pinned-terminated-process'}
        original={p:p.read_bytes() for p in out.rglob('*') if p.is_file()}
        banks=root/'logs/workflow-unit-budgets/skill-baseline'
        original.update({p:p.read_bytes() for p in banks.rglob('*.json')})
        location=str(out/'run.json')
        stopped=recovery.recover(baseline,location.swapcase() if alternate_case else location)
        receipt=Path(stopped['recovery']);value=baseline.read_json(receipt)
        assert stopped['status']=='quarantined-interruption' and not stopped['tests_reusable']
        assert value['result_state']=='incomplete' and value['original_state_preserved']=='running'
        assert value['units'][0]['budget_charges'][0]['actual_interrupted_seconds'] is None
        assert value['units'][0]['budget_charges'][0]['conservative_total_seconds']==1800
        assert value['units'][0]['budget_charges'][0]['remaining_seconds']==0
        assert not (unit/'exit.json').exists() and not (unit/'budget-end.json').exists()
        assert all(p.read_bytes()==raw for p,raw in original.items())
        assert len(value['leases_retained'])==4
        again=invoke(root,'recover','--run',str(out/'run.json'))
        assert again.returncode==0,again.stdout+again.stderr
        from scripts.tests.test_skill_regression_orchestrator import fixture
        successor=fixture(tmp_path/'successor')
        policy=baseline.read_json(successor/baseline.POLICY)
        policy['shared_roots'].extend(recovery.CONTROL_FILES)
        put(successor,baseline.POLICY,json.dumps(policy))
        unrelated=put(successor,'logs/workflow-unit-budgets/quick-dev/historical/budget-ledger.json',
                      '{"spent":{"archived-call":0.25}}')
        unrelated_bytes=unrelated.read_bytes()
        result=invoke(successor,'orchestrate-run','--mode','clean','--workers','1',
            '--new-cycle','isolated-replacement','--target','tests/test_feature.py::test_alpha',
            '--out','logs/replacement','--interruption-recovery',str(receipt))
        assert result.returncode==1,result.stdout+result.stderr
        assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required'
        state=baseline.read_json(successor/'logs/replacement/native/run.json')
        assert state['terminal_reason']=='completed' and len(state['attempts'])==2
        assert unrelated.read_bytes()==unrelated_bytes
        assert all(p.read_bytes()==raw for p,raw in original.items())
        duplicate=invoke(successor,'orchestrate-run','--mode','clean','--workers','1',
            '--new-cycle','another','--target','tests/test_feature.py::test_alpha',
            '--out','logs/duplicate','--interruption-recovery',str(receipt))
        assert duplicate.returncode==1 and not (successor/'logs/duplicate').exists()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows Job interruption contract')
@pytest.mark.parametrize('mode',['clean','fresh-shared'])
def test_hard_interruption_recovery_rejects_live_owner_channel_and_changed_controls(tmp_path,mode):
    import socket
    import skill_baseline_recovery as recovery
    with _hard_interruption_fixture(tmp_path,mode) as (root, owner, out, unit):
        with pytest.raises(ValueError,match='process-still-active-or-unknown'):
            recovery.recover(baseline,out/'run.json')
        owner.kill();owner.wait(timeout=10)
        channel=baseline.read_json(out/'channels'/unit.name/'test-channel.json')
        with socket.socket() as occupied:
            occupied.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            occupied.bind(tuple(channel['address']));occupied.listen()
            with pytest.raises(ValueError,match='channel-still-active-or-unknown'):
                recovery.recover(baseline,out/'run.json')
        control=root/recovery.CONTROL_FILES[-1];raw=control.read_bytes()
        try:
            control.write_bytes(raw+b'\n# changed containment\n')
            with pytest.raises(ValueError,match='containment-binding-unknown'):
                recovery.recover(baseline,out/'run.json')
        finally:control.write_bytes(raw)
        assert not (root/'logs/skill-regression-recoveries').exists()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows Job interruption contract')
def test_recovery_claim_rejects_changed_original_and_shared_runtime(tmp_path):
    import skill_baseline_recovery as recovery
    with _hard_interruption_fixture(tmp_path) as (root, owner, out, unit):
        owner.kill();owner.wait(timeout=10)
        receipt=Path(recovery.recover(baseline,out/'run.json')['recovery'])
        successor=orchestration_root(tmp_path/'successor',bootstrap=False)
        args=(baseline,receipt,successor,['tests/test_feature.py::test_alpha'],['quick-dev','vdd'],'new','logs/new')
        with pytest.raises(ValueError,match='independent-scope-required'):
            recovery.claim_successor(baseline,receipt,root,args[3],args[4],'new','logs/new')
        start=baseline.read_json(unit/'budget-start.json');key=baseline.read_json(unit/'request.json')['frozen']['budget_keys'][0]
        bank=root/'logs/workflow-unit-budgets/skill-baseline'/(key+'.json');raw=bank.read_bytes()
        try:
            changed=baseline.read_json(bank);changed['spent']=1
            bank.write_bytes(baseline.wire(changed))
            with pytest.raises(ValueError,match='reservation-binding'):
                recovery.claim_successor(*args)
        finally:bank.write_bytes(raw)
        (successor/'logs/workflow-unit-budgets/skill-baseline').mkdir(parents=True)
        with pytest.raises(ValueError,match='fresh-runtime-root-required'):
            recovery.claim_successor(*args)
        assert not (receipt.parent/'successor-claim.json').exists()
        assert baseline.read_json(unit/'budget-start.json')==start


@pytest.mark.parametrize('action,mode',[('orchestrate-plan','reuse'),('orchestrate-run','reuse'),('run',None)])
def test_interruption_recovery_flag_is_confined_to_clean_execution(tmp_path,action,mode):
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    args=[action,'--interruption-recovery','not-a-receipt']
    if mode:args+=['--mode',mode]
    result=invoke(root,*args)
    assert result.returncode==1 and 'interruption-recovery-clean-run-only' in result.stdout

def dedup_root(directory,*,flaky=False):
    root,_,_=_root(directory,flaky=flaky)
    policy=baseline.read_json(root/baseline.POLICY)
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[],'deduplicate_targets':['tests/test_feature.py']}
    put(root,baseline.POLICY,json.dumps(policy))
    feature=root/'tests/test_feature.py'
    feature.write_text(feature.read_text()+'''
def test_physical_coverage_contract():
    request=json.loads((Path(os.environ['TMPDIR']).parent/'request.json').read_text())
    binding=request['frozen']
    assert binding['coverage_obligations']==['quick-dev:0','vdd:0']
    assert len(binding['physical_execution_id'])==64
    assert binding['unit']=='quick-dev:0'
''')
    candidate,enrolled=candidate_file(root,'dedup.json')
    return root,candidate,enrolled

def test_native_shared_attempt_has_two_coverage_proofs_and_normal_admission(tmp_path):
    root,candidate,enrolled=dedup_root(tmp_path/'p')
    result=_run(root,candidate,'physical')
    assert result.returncode==0,result.stdout+result.stderr
    session=_session(root,'physical');raw=baseline.read_json(root/'logs/physical/session.json')
    assert 'candidate' not in raw and len(session['events'])==1 and len(session['units'])==2
    assert len(session['physical_groups'])==1
    assert session['units']['quick-dev:0']['attempts']==session['units']['vdd:0']['attempts']
    assert len(list((root/'logs/frozen-regression-inputs').glob('*.json')))==1
    assert not list((root/'logs/physical/channels').rglob('candidate.json'))
    session_file=root/'logs/physical/session.json';retained=session_file.read_bytes()
    try:
        for bad_map in ({},None):
            forged=json.loads(retained);forged['physical_groups']=bad_map
            session_file.write_bytes(baseline.wire(forged))
            with pytest.raises(ValueError,match='physical-coverage-map-changed'):
                frozen.validate_session(baseline,root,'logs/physical/session.json')
    finally:session_file.write_bytes(retained)
    measured=baseline.read_json(root/'logs/physical/measurement.json')
    q=measured['units']['quick-dev'][0];v=measured['units']['vdd'][0]
    assert q['nonce']==v['nonce'] and q['physical_execution_id']==v['physical_execution_id']
    assert q['coverage_obligation']!=v['coverage_obligation']
    admission=invoke(root,'admit','--measurement','logs/physical/measurement.json')
    assert admission.returncode==0,admission.stdout+admission.stderr
    assert invoke(root,'check').returncode==0

def test_shared_failure_keeps_one_budget_history_and_two_required_confirmations(tmp_path):
    root,candidate,enrolled=dedup_root(tmp_path/'p',flaky=True)
    first=_run(root,candidate,'first');assert first.returncode==1
    original=_session(root,'first');attempt=original['units']['quick-dev:0']['attempts'][0]
    retained={key:(root/ref['path']).read_bytes() for key,ref in attempt['artifacts'].items()}
    assert original['units']['vdd:0']['state']=='failed' and len(original['events'])==1
    one=_run(root,candidate,'one','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py')
    assert one.returncode==1 and _session(root,'one')['units']['vdd:0']['state']=='confirmation-required'
    two=_run(root,candidate,'two','--resume-from','logs/one/session.json','--retry-target','tests/test_feature.py')
    assert two.returncode==1
    session=_session(root,'two');chain=session['units']['quick-dev:0']['attempts']
    assert [item['outcome'] for item in chain]==['failed','passed','passed']
    assert session['status']=='review-required' and len(session['events'])==3
    evidence=put(root,'logs/impact.json','{"fixture_only":true}')
    review={'schema':'toolchain.regression-retry-review.v1','candidate_sha256':session['candidate_sha256'],
        'context_sha256':session['context_sha256'],'authorizes':[],
        'units':{'quick-dev:0':{'attempts_sha256':baseline.digest(baseline.wire(chain)),
          'decision':'accept-recorded-intermittency','impact_assessment':'Intentional attempt-zero fixture failure; both confirmations completed.',
          'protection_evidence':[{'path':'logs/impact.json','sha256':baseline.digest(evidence.read_bytes())}]}}}
    put(root,'logs/review.json',json.dumps(review));bank=_bank(root,enrolled).read_bytes()
    accepted=_run(root,candidate,'reviewed','--resume-from','logs/two/session.json','--retry-review','logs/review.json')
    assert accepted.returncode==0,accepted.stdout+accepted.stderr
    assert _bank(root,enrolled).read_bytes()==bank
    assert all((root/attempt['artifacts'][key]['path']).read_bytes()==raw for key,raw in retained.items())
    measured=baseline.read_json(root/'logs/reviewed/measurement.json')
    assert measured['continuation']['prior_failed_attempts']==1
    result=invoke(root,'admit','--measurement','logs/reviewed/measurement.json')
    assert result.returncode==0,result.stdout+result.stderr
    assert invoke(root,'check').returncode==0


def orchestration_root(directory, *, bootstrap=True):
    """ADR-0041/0062: real isolated publisher, no accepted-result substitute."""
    from scripts.tests.test_skill_baseline import small_root
    import skill_baseline_catalog as catalog
    root=small_root(directory)
    for relative in ('scripts/skill_baseline_continuation.py','scripts/sc/skill_replay_runtime.py',
                     'scripts/sc/skill_replay_windows_job.py'):
        destination=root/relative;destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes((Path(__file__).resolve().parents[2]/relative).read_bytes())
    put(root,'tests/test_feature.py','''import pytest
@pytest.mark.parametrize('value',[1,2])
def test_alpha(value):
    assert value in {1,2}
def test_beta():
    assert sum([1,2]) == 3
''')
    p=baseline.read_json(root/baseline.POLICY)
    p['shared_roots'].append('audited-unrelated.json')
    put(root,'audited-unrelated.json','{"audit":1}')
    put(root,baseline.POLICY,json.dumps(p))
    h=baseline.read_json(root/p['bootstrap_history'])
    for v in h['skills'].values():v['families'][0]['tests']=['tests/test_feature.py::test_alpha']
    put(root,p['bootstrap_history'],json.dumps(h))
    if bootstrap:
        initial,_=candidate_file(root,'initial.json')
        boot=invoke(root,'test','--candidate',initial.relative_to(root).as_posix(),'--out','logs/boot','--bootstrap')
        assert boot.returncode==0,boot.stdout+boot.stderr
    p['schema']=catalog.POLICY_V2
    for v in p['skills'].values():v.pop('suites')
    rows=[]
    for selector in ['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta']:
        tid=catalog.target_id(selector)
        rows.append({'target_id':tid,'selector':selector,'contract_revision':'fixture-1',
            'actual_owner':'test-component','required_by':['quick-dev','vdd'],
            'consumers':[{'consumer':name,'obligation_id':catalog.obligation_id(tid,name),
                'role':'primary','relationship':'required','rationale':'Required isolated fixture contract',
                'legacy_index':index,'legacy_key':name+':'+str(index)}
                for name in ['quick-dev','vdd'] for index in [len(rows)]],
            'dependency_contract':{'status':'complete','implementation':['shared.py'],'fixtures':[],
                'configuration':[],'data':[],'dynamic_inputs':[],'namespace_roots':['tests'],'services':[]},
            'environment_profile':{'status':'complete','distributions':['pytest','pluggy'],'environment_keys':[]},
            'isolation':{'state_completeness':'complete','parallel_safe':True,'scope':'private-fixture'},
            'resource_keys':[],'grouping_constraints':{'batch':'compatible','order_independent':True,
                'state_contract':'no-shared-mutable-state'}})
    p['catalog']={'schema':catalog.CATALOG_V1,'targets':rows,
        'components':{'schema':catalog.COMPONENT_V1,'authority':'ADR-0041','skills':{}}}
    put(root,baseline.POLICY,json.dumps(p))
    return root


def test_current_plan_deterministic_equivalence_and_unknown_are_local(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    selectors=['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta']
    one=evidence.plan(baseline,root,['quick-dev','vdd'],selectors)
    two=evidence.plan(baseline,root,['quick-dev','vdd'],list(reversed(selectors)))
    assert one==two and len(one['obligations'])==4 and len(one['physical_groups'])==2
    assert len(one['batches'])==1 and len(one['batches'][0]['selectors'])==2
    unknown=evidence.plan(baseline,root,['quick-dev','vdd'],selectors+['tests/test_missing.py'])
    assert unknown['unknown_selectors']==['tests/test_missing.py'] and len(unknown['obligations'])==4
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][0]['consumers'][0]['execution_context']={'different':True}
    put(root,baseline.POLICY,json.dumps(p))
    changed=evidence.plan(baseline,root,['quick-dev','vdd'],selectors)
    assert len(changed['physical_groups'])==3
    assert any('consumer-execution-context-differs' in r.get('details',[]) for r in changed['rejections'])


def test_current_real_batch_reuse_measurement_admit_startup_and_negatives(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    selectors=['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta']
    args=[arg for selector in selectors for arg in ['--target',selector]]
    first=invoke(root,'run','--out','logs/first',*args)
    assert first.returncode==0,first.stdout+first.stderr
    original=baseline.read_json(root/'logs/first/run.json')
    assert len(original['attempts'])==1 and len(original['claims'])==4
    ref=original['attempts'][0];raw=(root/ref['path']).read_bytes()
    attempt=evidence.verify_attempt(baseline,root,ref)
    assert sum(len(p['nodes']) for p in attempt['projections'].values())==3
    assert baseline.read_json(root/attempt['artifacts']['exit.json']['path'])['exit_code']==0
    put(root,'audited-unrelated.json','{"audit":2}')
    assert baseline.digest(baseline.wire(baseline.candidate(root,['quick-dev','vdd'])))!=original['candidate_ref']['candidate_sha256']
    second=invoke(root,'resume','--resume-from','logs/first/run.json','--out','logs/reused',*args)
    assert second.returncode==0,second.stdout+second.stderr
    current=baseline.read_json(root/'logs/reused/run.json')
    assert current['candidate_ref']['candidate_sha256']!=original['candidate_ref']['candidate_sha256']
    assert current['attempts']==[] and all(c['origin']=='reused' for c in current['claims'].values())
    assert (root/ref['path']).read_bytes()==raw
    measurement=root/'logs/reused/measurement.json';retained=measurement.read_bytes()
    pointer=(root/baseline.STORE/'current.json').read_bytes()
    forged=baseline.read_json(measurement);forged['coverage']['claims'].pop(next(iter(forged['coverage']['claims'])))
    measurement.write_bytes(baseline.wire(forged))
    denied=invoke(root,'admit','--measurement',measurement.relative_to(root).as_posix())
    assert denied.returncode==1 and (root/baseline.STORE/'current.json').read_bytes()==pointer
    measurement.write_bytes(retained)
    admitted=invoke(root,'admit','--measurement',measurement.relative_to(root).as_posix())
    assert admitted.returncode==0,admitted.stdout+admitted.stderr
    assert invoke(root,'check').returncode==0
    put(root,'shared.py','VALUE = 999\n')
    refused=invoke(root,'admit','--measurement',measurement.relative_to(root).as_posix())
    assert refused.returncode==1
    changed=invoke(root,'check')
    assert changed.returncode==1


def test_current_batch_projects_assertion_but_not_shared_teardown(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][1]['actual_owner']='mixed'
    put(root,baseline.POLICY,json.dumps(p))
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text().replace('assert sum([1,2]) == 3','assert sum([1,2]) == 4'))
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    result=invoke(root,'run','--out','logs/mixed',*args)
    assert result.returncode==1,result.stdout+result.stderr
    state=baseline.read_json(root/'logs/mixed/run.json')
    attempt=evidence.verify_attempt(baseline,root,state['attempts'][0])
    projections={g['selector']:attempt['projections'][gid] for gid,g in attempt['groups'].items()}
    assert projections['tests/test_feature.py::test_alpha']['evidence_state']=='passed'
    assert projections['tests/test_feature.py::test_beta']['evidence_state']=='failed'
    assert all(item['cause']=='mixed' for oid,item in state['claims'].items()
        if state['plan']['obligations'][oid]['selector'].endswith('test_beta'))
    report=baseline.read_json(root/attempt['artifacts']['case-report.json']['path'])
    exit_=baseline.read_json(root/attempt['artifacts']['exit.json']['path'])
    assert exit_['exit_code']==1
    for gid,group in attempt['groups'].items():
        key=attempt['budget_keys'][gid];first=key==attempt['binding']['budget_keys'][0]
        before=baseline.read_json(root/attempt['artifacts']['budget-start.json' if first else 'budget-start-'+key+'.json']['path'])['prior']
        after=baseline.read_json(root/attempt['artifacts']['budget-end.json' if first else 'budget-end-'+key+'.json']['path'])
        assert after['failures']-before['failures']==int(group['selector'].endswith('test_beta'))
        assert baseline.read_json(frozen._bank_path(baseline,root,key))==after
    report['events'][0].update(outcome='failed',phase='teardown',assertion_failure=False)
    projected=evidence.project(baseline,report,exit_,'tests/test_feature.py::test_alpha',
        baseline.test_inventory(root,['tests/test_feature.py::test_alpha']))
    assert projected['evidence_state']=='incomplete'


def test_current_inputs_reject_related_changes_and_namespace_shadow(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=evidence.plan(baseline,root,['quick-dev'],['tests/test_feature.py::test_alpha'])
    old=next(iter(p['obligations'].values()))['input_contract']
    put(root,'unrelated.txt','independent\n')
    same=evidence.plan(baseline,root,['quick-dev'],['tests/test_feature.py::test_alpha'])
    assert next(iter(same['obligations'].values()))['input_contract']==old
    put(root,'tests/shadow.py','VALUE = 1\n')
    new=evidence.plan(baseline,root,['quick-dev'],['tests/test_feature.py::test_alpha'])
    assert next(iter(new['obligations'].values()))['input_contract']!=old


def test_current_later_failure_cannot_be_hidden_by_reuse_or_new_candidate(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    args=['--target','tests/test_feature.py::test_beta']
    assert invoke(root,'run','--out','logs/green',*args).returncode==0
    source=root/'tests/test_feature.py';retained=source.read_bytes()
    source.write_bytes(retained.replace(b'== 3',b'== 4'))
    assert invoke(root,'run','--out','logs/failed',*args).returncode==1
    failed=baseline.read_json(root/'logs/failed/run.json')
    target=next(iter(failed['plan']['physical_groups'].values()))['row']['target_id']
    lineage=baseline.read_json(root/'logs/skill-regression-lineages'/(target+'.json'))
    actual=evidence.verify_attempt(baseline,root,failed['attempts'][0])
    key=next(iter(actual['budget_keys'].values()));original_banks=list(lineage['banks']);before=baseline.read_json(root/'logs/workflow-unit-budgets/skill-baseline'/(key+'.json'))
    source.write_bytes(retained)
    put(root,'audited-unrelated.json','{"audit":99}')
    next_=invoke(root,'resume','--resume-from','logs/failed/run.json','--out','logs/confirm',*args)
    assert next_.returncode==1
    history=baseline.read_json(root/'logs/skill-regression-lineages'/(target+'.json'))
    assert history['banks']==original_banks and [a['state'] for a in history['attempts']]==['passed','failed','passed']
    after=baseline.read_json(root/'logs/workflow-unit-budgets/skill-baseline'/(key+'.json'))
    assert after['spent']>before['spent'] and after['failures']==before['failures']==1
    assert not (root/'logs/confirm/measurement.json').exists()


def test_current_cancel_owned_child_retains_incomplete_facts_and_resume_is_safe(tmp_path):
    import os,subprocess,time
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text().replace('assert sum([1,2]) == 3','import time\n    time.sleep(30)\n    assert True'))
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1');env.pop(baseline.CHANNEL,None)
    argv=[sys.executable,'-B',str(root/'scripts/skill_baseline.py'),'run','--out','logs/cancelled',
        '--target','tests/test_feature.py::test_beta']
    with (root/'logs/cancel.stdout').open('wb') as stdout:
        child=subprocess.Popen(argv,cwd=root,env=env,stdout=stdout,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+20
            while not list((root/'logs/cancelled').glob('*/request.json')) and child.poll() is None and time.monotonic()<deadline:
                time.sleep(.02)
            assert child.poll() is None
            requested=invoke(root,'control','--run','logs/cancelled/run.json','--control','cancel')
            assert requested.returncode==0,requested.stdout
            child.wait(timeout=20)
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
    state=baseline.read_json(root/'logs/cancelled/run.json')
    assert state['state']=='terminal' and state['terminal_reason']=='cancel'
    assert state['process_owner']['state']=='cleanup-confirmed'
    assert not (root/'logs/cancelled/measurement.json').exists()
    assert len(state['attempts'])==1
    original=evidence.verify_attempt(baseline,root,state['attempts'][0])
    assert all(p['evidence_state']=='incomplete' for p in original['projections'].values())
    receipt=baseline.read_json(root/original['artifacts']['exit.json']['path'])
    assert receipt['cleanup']=='confirmed' and receipt['timeout']=='controller-cancelled'
    terminal=invoke(root,'control','--run','logs/cancelled/run.json','--control','cancel')
    assert 'already-terminal' in terminal.stdout


def test_historical_validation_uses_sealed_inventory_and_keeps_current_guard(tmp_path):
    root,candidate,enrolled=_root(tmp_path/'repo')
    assert _run(root,candidate,'origin').returncode==0
    put(root,'shared.py','VALUE = 900\n')
    with pytest.raises(ValueError,match='frozen-session-identity'):
        frozen.validate_session(baseline,root,'logs/origin/session.json')
    historical=frozen.validate_session(baseline,root,'logs/origin/session.json',historical=True)
    assert historical['candidate']==enrolled


def _invalid_regression_commands(text):
    # ADR-0041: the release reader owns admission and the baseline owner runs the tests.
    import re
    import shlex

    fenced_or_inline = r"```[^\n]*\n(.*?)```|`([^`\n]+)`"
    examples = [(block or span, bool(block)) for block, span in re.findall(fenced_or_inline, text, re.DOTALL)]
    bare = r"^\s*(?:python[\w.]*|py(?:\.exe)?|pytest(?:\.exe)?|admit)\s+(?=\S*(?:-|[/\\]|\.py\b))"
    examples.extend((line, True) for line in text.splitlines() if re.match(bare, line, re.IGNORECASE))
    invalid = []
    for snippet, standalone in examples:
        for command in re.split(r"\n|&&|\|\||[;|]", snippet):
            if not re.search(r"\b(?:admit|pytest|py\.test)\b", command, re.IGNORECASE):
                continue
            words = [word.strip("\"'").replace("\\", "/") for word in shlex.split(command, posix=False)]
            program = words[0].rsplit("/", 1)[-1].lower().removesuffix(".exe")
            python = re.fullmatch(r"py|python(?:3(?:\.\d+)?)?", program) is not None
            if (program in ("pytest", "py.test") and (standalone or len(words) > 1)
                    or python and ("-m", "pytest") in zip(words, words[1:])):
                invalid.append(command.strip())
            elif "admit" in words and (python or program == "admit" and len(words) > 1 or program.endswith(".py")):
                script = next((word for word in words if word.endswith(".py")), "")
                if (script.removeprefix("./") != "scripts/skill_admission_release.py"
                        or words.index("admit") != words.index(script) + 1):
                    invalid.append(command.strip())
    return list(dict.fromkeys(invalid))


def test_thin_regression_skill_has_one_fixed_owner_and_real_quality_validation():
    import subprocess
    root=Path(__file__).resolve().parents[2]
    package=root/'.agents/skills/run-skill-regression'
    text=(package/'SKILL.md').read_text(encoding='utf-8')
    assert 'scripts/skill_baseline.py' in text
    assert _invalid_regression_commands(text) == []
    assert _invalid_regression_commands("Install `pytest` as a dependency.") == []
    official = "python -X utf8 -B scripts/skill_admission_release.py admit --resume-run example"
    assert _invalid_regression_commands(f"`{official}`") == []
    for wrong in ('python -B -m pytest scripts/tests', 'pytest scripts/tests', 'py.test scripts/tests',
                  'python -B scripts/skill_baseline.py admit --resume-run example',
                  'admit --resume-run example'):
        assert _invalid_regression_commands(f'`{wrong}`') == [wrong]
    assert not list(package.rglob('*.py'))
    argv=[sys.executable,'-B','scripts/sc/validate_skill_quality.py','--repository-root','.',
        '--policy','scripts/sc/config/skill-authoring-standard.v1.json','--skill-root',
        '.agents/skills/run-skill-regression','--mode','strict']
    result=subprocess.run(argv,cwd=root,capture_output=True,text=True,timeout=60,shell=False)
    assert result.returncode==0,result.stdout+result.stderr
    declaration=json.loads((package/'skill-quality.v1.json').read_text(encoding='utf-8'))
    assert declaration['controls']['subprocess']['argv']==['python','-B','--version']
    checked=subprocess.run([sys.executable,'-B','--version'],cwd=package,capture_output=True,text=True)
    assert checked.returncode==0 and 'Python' in checked.stdout


def test_current_verifier_rejects_origin_relabel_and_rehashed_input_metadata(tmp_path):
    import copy
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    assert invoke(root,'run','--out','logs/one',*args).returncode==0
    assert invoke(root,'resume','--resume-from','logs/one/run.json','--out','logs/two',*args).returncode==0
    measurement=root/'logs/two/measurement.json';retained=measurement.read_bytes()
    value=baseline.read_json(measurement);pointer=(root/baseline.STORE/'current.json').read_bytes()
    relabel=copy.deepcopy(value)
    for item in relabel['coverage']['claims'].values():item['origin']='fresh'
    measurement.write_bytes(baseline.wire(relabel))
    assert invoke(root,'admit','--measurement','logs/two/measurement.json').returncode==1
    measurement.write_bytes(retained)
    ref=next(iter(value['coverage']['claims'].values()))['attempt'];file=root/ref['path'];raw=file.read_bytes()
    altered=baseline.read_json(file)
    for group in altered['groups'].values():group['input_contract']['files']['shared.py']='0'*64
    file.write_bytes(baseline.wire(altered))
    try:
        forged_ref={**ref,'sha256':baseline.digest(file.read_bytes())}
        with pytest.raises(ValueError,match='original-input-binding'):
            evidence.verify_attempt(baseline,root,forged_ref)
        for item in value['coverage']['claims'].values():
            item['attempt']=forged_ref;item['references']=[forged_ref]
        measurement.write_bytes(baseline.wire(value))
        assert invoke(root,'admit','--measurement','logs/two/measurement.json').returncode==1
    finally:file.write_bytes(raw);measurement.write_bytes(retained)
    wrong=baseline.read_json(measurement);wrong['predecessor']=None
    measurement.write_bytes(baseline.wire(wrong))
    assert invoke(root,'admit','--measurement','logs/two/measurement.json').returncode==1
    assert (root/baseline.STORE/'current.json').read_bytes()==pointer


def test_current_run_cannot_escape_known_legacy_failure_by_changing_candidate(tmp_path):
    root=orchestration_root(tmp_path/'repo')
    source=root/'tests/test_feature.py';source.write_text(source.read_text().replace('== 3','== 4'))
    current,_=candidate_file(root,'failed-candidate.json')
    original=invoke(root,'test','--candidate',current.relative_to(root).as_posix(),'--skill','quick-dev',
        '--out','logs/original','--diagnostic-target','tests/test_feature.py::test_beta')
    assert original.returncode==1
    keys=list((root/'logs/skill-regression-bank-links').glob('*.jsonl'))
    assert keys
    banks={p.name:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    put(root,'audited-unrelated.json','{"audit":100}')
    stopped=invoke(root,'run','--out','logs/no-reset','--target','tests/test_feature.py::test_beta')
    assert stopped.returncode==1 and 'historical-failure-needs-original-owner' in stopped.stdout
    assert not list((root/'logs/no-reset').glob('*/request.json'))
    for name,raw in banks.items():assert (root/'logs/workflow-unit-budgets/skill-baseline'/name).read_bytes()==raw


def test_primary_measurement_is_consumable_while_incidental_child_is_running(tmp_path):
    import copy,os,subprocess,time
    import skill_baseline_catalog as catalog
    root=orchestration_root(tmp_path/'repo')
    advisory=put(root,'tests/test_advisory.py','import time\ndef test_advisory():\n    time.sleep(10)\n    assert False\n')
    p=baseline.read_json(root/baseline.POLICY)
    row=copy.deepcopy(p['catalog']['targets'][0]);selector='tests/test_advisory.py::test_advisory'
    row.update(target_id=catalog.target_id(selector),selector=selector,required_by=[])
    put(root,'advisory-only.json','original')
    row['dependency_contract']['data']=['advisory-only.json']
    row['consumers']=[{'consumer':name,'obligation_id':catalog.obligation_id(row['target_id'],name),
        'role':'incidental','relationship':'unrelated','rationale':'Independent deliberately failing advisory fixture',
        'legacy_index':2,'legacy_key':name+':2','unrelated_evidence':{'source':'tests/test_advisory.py',
        'source_sha256':baseline.digest(advisory.read_bytes()),'reason':'No required consumer depends on this independent fixture'}}
        for name in ['quick-dev','vdd']]
    p['catalog']['targets'].append(row)
    put(root,baseline.POLICY,json.dumps(p))
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1');env.pop(baseline.CHANNEL,None)
    args=['--target',selector,'--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    argv=[sys.executable,*native_python_flags(),str(root/'scripts/skill_baseline.py'),'run','--out','logs/separate',*args]
    with (root/'logs/separate.stdout').open('wb') as stream:
        child=subprocess.Popen(argv,cwd=root,env=env,stdout=stream,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+30
            while not (root/'logs/separate/measurement.json').exists() and child.poll() is None and time.monotonic()<deadline:
                time.sleep(.02)
            assert (root/'logs/separate/measurement.json').exists() and child.poll() is None
            running=baseline.read_json(root/'logs/separate/run.json')
            assert running['views']['primary']['state']=='ready' and running['views']['incidental']['state']=='incomplete'
            # Consume the actual necessary coverage while unrelated work remains.
            accepted=invoke(root,'admit','--measurement','logs/separate/measurement.json')
            assert accepted.returncode==0,accepted.stdout+accepted.stderr
            child.wait(timeout=30)
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
    terminal=baseline.read_json(root/'logs/separate/run.json')
    assert terminal['views']['primary']['state']=='ready' and terminal['views']['incidental']['state']=='failed'
    assert terminal['notifications']['ready_event_id']
    assert invoke(root,'check').returncode==0
    put(root,'advisory-only.json','independent incidental input changed')
    assert invoke(root,'check').returncode==0


def test_original_bank_discovery_follows_later_child_instead_of_selected_origin(tmp_path):
    root,candidate,enrolled=_root(tmp_path/'repo',flaky=True)
    assert _run(root,candidate,'first').returncode==1
    assert _run(root,candidate,'later','--resume-from','logs/first/session.json',
        '--retry-target','tests/test_feature.py').returncode==1
    links=frozen.known_banks(baseline,root,'tests/test_feature.py')
    original_key=baseline.digest(baseline.wire({'candidate':enrolled,'target':'tests/test_feature.py',
        'platform':baseline.platform_key()}))
    row=next(row for row in links if row['bank_key']==original_key)
    assert row['session']['path']=='logs/later/session.json'
    assert len(row['child_chain'])==2 and row['resolved_by_original_owner'] is False
    assert baseline.read_json(_bank(root,enrolled))['failures']==1


def test_unknown_contract_cannot_be_promoted_by_fresh_label(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    for row in p['catalog']['targets']:row['dependency_contract']['status']='unknown'
    put(root,baseline.POLICY,json.dumps(p))
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    result=invoke(root,'run','--out','logs/unknown',*args)
    assert result.returncode==0,result.stdout+result.stderr
    state=baseline.read_json(root/'logs/unknown/run.json')
    assert state['attempts'] and (root/'logs/unknown/measurement.json').exists()
    item=next(iter(state['claims'].values()));oid=item['obligation_id']
    origin=baseline.read_json(root/'logs/unknown/run-origin.json')
    actual=evidence.claim(baseline,root,state['plan'],state['plan']['obligations'][oid],
        item['attempt'],fresh=True)
    assert actual['origin']=='reused' and actual['evidence_state']=='incomplete'
    assert 'unknown-dependencies' in actual['reasons']
    accepted=invoke(root,'admit','--measurement','logs/unknown/measurement.json')
    assert accepted.returncode==0,accepted.stdout+accepted.stderr
    assert invoke(root,'check').returncode==0
    put(root,'audited-unrelated.json','{"audit":2}')
    assert invoke(root,'check').returncode==1
    repeated=invoke(root,'resume','--resume-from','logs/unknown/run.json','--out','logs/unknown-new',*args)
    assert repeated.returncode==0,repeated.stdout+repeated.stderr
    new=baseline.read_json(root/'logs/unknown-new/run.json')
    assert len(new['attempts'])==4 and all(c['origin']=='fresh' for c in new['claims'].values())
    assert all(not g['input_contract']['complete'] for g in new['plan']['physical_groups'].values())


# ADR-0041/ADR-0062: review-loop proof boundaries use real native consumers.
def test_review_unexplained_batch_exit_never_projects_green():
    import skill_baseline_evidence as evidence
    node='tests/test_x.py::test_ok'
    report={'schema':'toolchain.skill-baseline-case-report.v1','complete':True,
        'selected':[node],'collected':{node:{}},'errors':[],'exit_code':1,
        'events':[{'node_id':node,'phase':p,'outcome':'passed'} for p in ('setup','call','teardown')]}
    exit_={'exit_code':1,'timeout':None,'cleanup':'confirmed','reader_complete':True}
    result=evidence.project(baseline,report,exit_,node,{node:{}})
    assert result['evidence_state']=='incomplete'
    assert 'unexplained-nonzero-exit' in result['reasons']


def test_review_context_variant_is_not_dispatched_and_known_scope_progresses(tmp_path):
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][0]['consumers'][0]['execution_context']={'variant':'unsupported'}
    put(root,baseline.POLICY,json.dumps(p))
    result=invoke(root,'run','--out','logs/context','--target','tests/test_feature.py::test_alpha',
        '--target','tests/test_feature.py::test_beta','--target','tests/test_missing.py')
    assert result.returncode==1
    state=baseline.read_json(root/'logs/context/run.json')
    assert state['terminal_reason']=='partial' and state['plan']['unknown_selectors']==['tests/test_missing.py']
    assert any('unsupported-execution-context' in item.get('reasons',[]) for item in state['claims'].values())
    assert any(item['evidence_state']=='passed' for item in state['claims'].values())
    for ref in state['attempts']:
        value=baseline.read_json(root/ref['path'])
        assert all(not c.get('execution_context') for g in value['groups'].values()
            for c in g['row']['consumers'] if c['obligation_id'] in g['members'])
    assert not (root/'logs/context/measurement.json').exists()


def test_review_status_and_control_require_logs_containment(tmp_path):
    import skill_baseline_evidence as evidence
    root=tmp_path/'repo';root.mkdir()
    put(root,'outside/run.json',json.dumps({'schema':evidence.RUN,'run_id':'foreign','state':'running'}))
    with pytest.raises(ValueError,match='regression-run-location'):
        frozen.regression_status(baseline,root,'outside/run.json')
    with pytest.raises(ValueError,match='regression-run-location'):
        frozen.regression_control(baseline,root,'outside/run.json','cancel')
    assert not (root/'outside/control.json').exists()


def test_review_current_catalog_addition_is_required_by_live_startup(tmp_path):
    import copy
    import skill_baseline_catalog as catalog
    root=orchestration_root(tmp_path/'repo')
    source=root/'tests/test_feature.py';source.write_text(source.read_text()+'\ndef test_required_new():\n    assert True\n')
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    assert invoke(root,'run','--out','logs/current',*args).returncode==0
    admitted=invoke(root,'admit','--measurement','logs/current/measurement.json')
    assert admitted.returncode==0,admitted.stdout+admitted.stderr
    p=baseline.read_json(root/baseline.POLICY)
    row=copy.deepcopy(p['catalog']['targets'][0]);selector='tests/test_feature.py::test_required_new'
    row.update(target_id=catalog.target_id(selector),selector=selector)
    for c in row['consumers']:
        c.update(obligation_id=catalog.obligation_id(row['target_id'],c['consumer']),legacy_index=2,
            legacy_key=c['consumer']+':2')
    p['catalog']['targets'].append(row)
    put(root,baseline.POLICY,json.dumps(p))
    checked=invoke(root,'check')
    assert checked.returncode==1 and 'missing-required-obligations' in checked.stdout


def test_review_legacy_subselector_cannot_escape_v3_module_history(tmp_path):
    import skill_baseline_catalog as catalog
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    put(root,'tests/test_module.py',(root/'tests/test_feature.py').read_text())
    row=p['catalog']['targets'][0];tid=catalog.target_id('tests/test_module.py')
    row.update(selector='tests/test_module.py',target_id=tid)
    for c in row['consumers']:c['obligation_id']=catalog.obligation_id(tid,c['consumer'])
    p['catalog']['targets']=[row]
    put(root,baseline.POLICY,json.dumps(p))
    source=root/'tests/test_module.py';source.write_text(source.read_text().replace('== 3','== 4'))
    assert invoke(root,'run','--out','logs/module','--target','tests/test_module.py').returncode==1
    banks={p.name:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    candidate,_=candidate_file(root,'legacy.json')
    denied=invoke(root,'test','--candidate',candidate.relative_to(root).as_posix(),'--skill','quick-dev',
        '--out','logs/alias','--diagnostic-target','tests/test_module.py::test_alpha')
    assert denied.returncode==1 and 'stable-history-requires-current-coverage-route' in denied.stdout
    assert not list((root/'logs/alias').glob('**/request.json'))
    for name,raw in banks.items():assert (root/'logs/workflow-unit-budgets/skill-baseline'/name).read_bytes()==raw


def test_review_declared_environment_change_reaches_real_consumers(tmp_path,monkeypatch):
    root=orchestration_root(tmp_path/'repo')
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text().replace('assert value in {1,2}',
        "assert value in {1,2}\n    import os\n    assert int(os.environ['JMY_REVIEW_INPUT']) > 0"))
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][0]['environment_profile']['environment_keys']=['JMY_REVIEW_INPUT']
    put(root,baseline.POLICY,json.dumps(p));monkeypatch.setenv('JMY_REVIEW_INPUT','1')
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    first=invoke(root,'run','--out','logs/env-first',*args)
    assert first.returncode==0,first.stdout+first.stderr
    accepted=invoke(root,'admit','--measurement','logs/env-first/measurement.json')
    assert accepted.returncode==0,accepted.stdout+accepted.stderr
    assert invoke(root,'check').returncode==0
    monkeypatch.setenv('JMY_REVIEW_INPUT','2')
    assert invoke(root,'check').returncode==1
    assert invoke(root,'admit','--measurement','logs/env-first/measurement.json').returncode==1
    resumed=invoke(root,'resume','--resume-from','logs/env-first/run.json','--out','logs/env-next',*args)
    assert resumed.returncode==0,resumed.stdout+resumed.stderr
    state=baseline.read_json(root/'logs/env-next/run.json')
    assert len(state['attempts'])==1
    for oid,item in state['claims'].items():
        selector=state['plan']['obligations'][oid]['selector']
        assert item['origin']==('fresh' if selector.endswith('test_alpha') else 'reused')
    assert invoke(root,'admit','--measurement','logs/env-next/measurement.json').returncode==0
    assert invoke(root,'check').returncode==0


def test_review_execution_drift_is_local_to_its_physical_group(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    put(root,'alpha-data.json','original')
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][0]['dependency_contract']['data']=['alpha-data.json']
    put(root,baseline.POLICY,json.dumps(p))
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text().replace('assert sum([1,2]) == 3',
        "from pathlib import Path\n    Path('alpha-data.json').write_text('changed')\n    assert sum([1,2]) == 3"))
    result=invoke(root,'run','--out','logs/drift','--target','tests/test_feature.py::test_alpha',
        '--target','tests/test_feature.py::test_beta')
    assert result.returncode==1,result.stdout+result.stderr
    state=baseline.read_json(root/'logs/drift/run.json');assert len(state['attempts'])==1
    original=evidence.verify_attempt(baseline,root,state['attempts'][0])
    assert original['inputs_stable'] is False
    for gid,group in original['groups'].items():
        stable=group['selector'].endswith('test_beta')
        assert original['group_inputs_stable'][gid] is stable
        history=frozen._lineage(baseline,root,group['row']['target_id'])
        assert history['attempts'][-1]['state']==('passed' if stable else 'incomplete')
        for oid in group['members']:
            assert state['claims'][oid]['evidence_state']==('passed' if stable else 'incomplete')
    legacy={k:v for k,v in original.items() if k!='group_inputs_stable'}
    assert all(not evidence.group_inputs_stable(legacy,gid) for gid in legacy['groups'])


def test_review_distinct_successful_units_do_not_exhaust_lifetime_quota(tmp_path):
    root=orchestration_root(tmp_path/'repo')
    target='tests/test_feature.py::test_beta';archives=[];banks={}
    for number in range(5):
        put(root,'shared.py','VALUE = '+str(number)+'\n')
        result=invoke(root,'run','--skill','quick-dev','--out','logs/unit-'+str(number),'--target',target)
        assert result.returncode==0,result.stdout+result.stderr
        state=baseline.read_json(root/('logs/unit-'+str(number)+'/run.json'))
        assert len(state['attempts'])==1
        group=next(iter(state['plan']['physical_groups'].values()))
        history=frozen._lineage(baseline,root,group['row']['target_id'])
        assert len(history['attempts'])==number+1
        for ref in archives:assert (root/ref['path']).read_bytes()==ref['raw']
        ref=state['attempts'][0];archives.append({**ref,'raw':(root/ref['path']).read_bytes()})
        for key,raw in banks.items():assert frozen._bank_path(baseline,root,key).read_bytes()==raw
        banks={key:frozen._bank_path(baseline,root,key).read_bytes() for key in history['banks'] if frozen._bank_path(baseline,root,key).exists()}



def test_review_resolved_failure_review_survives_independent_success(tmp_path):
    root=orchestration_root(tmp_path/'repo');target='tests/test_feature.py::test_beta'
    source=root/'tests/test_feature.py';original=source.read_bytes()
    source.write_bytes(original.replace(b'== 3',b'== 4'))
    args=['--skill','quick-dev','--target',target]
    assert invoke(root,'run','--out','logs/event',*args).returncode==1
    source.write_bytes(original)
    assert invoke(root,'run','--out','logs/confirm-one',*args).returncode==1
    assert invoke(root,'run','--out','logs/confirm-two',*args).returncode==1
    state=baseline.read_json(root/'logs/confirm-two/run.json')
    tid=next(iter(state['plan']['physical_groups'].values()))['row']['target_id']
    history=frozen._lineage(baseline,root,tid)
    assert [r['state'] for r in history['attempts']]==['failed','passed','passed']
    proof=put(root,'logs/protection.json',json.dumps({'kind':'intentional isolated failure and real confirmations'}))
    review={'schema':frozen.REVIEW,'target_id':tid,'attempts_sha256':baseline.digest(baseline.wire(history['attempts'])),
        'impact_assessment':'Deliberately failing isolated assertion repaired; original failure and both confirmations retained.',
        'protection_evidence':[frozen._reference(baseline,root,proof)],'authorizes':[]}
    put(root,'logs/review.json',json.dumps(review));raw=(root/'logs/review.json').read_bytes()
    reviewed=invoke(root,'resume','--resume-from','logs/confirm-two/run.json','--out','logs/reviewed',
        '--retry-review','logs/review.json',*args)
    assert reviewed.returncode==0,reviewed.stdout+reviewed.stderr
    before={k:frozen._bank_path(baseline,root,k).read_bytes() for k in history['banks'] if frozen._bank_path(baseline,root,k).exists()}
    put(root,'shared.py','VALUE = 100\n')
    independent=invoke(root,'run','--out','logs/independent',*args)
    assert independent.returncode==0,independent.stdout+independent.stderr
    latest=frozen._lineage(baseline,root,tid)
    assert len(latest['attempts'])==4 and latest['attempts'][:3]==history['attempts']
    assert (root/'logs/review.json').read_bytes()==raw
    for k,data in before.items():assert frozen._bank_path(baseline,root,k).read_bytes()==data
    item=next(iter(baseline.read_json(root/'logs/independent/run.json')['claims'].values()))
    frozen.verify_lineage_claim(baseline,root,{'target_id':tid},item)
    before=frozen._lineage_path(baseline,root,tid).read_bytes()
    invalid={**review,'attempts_sha256':'0'*64}
    put(root,'logs/invalid-review.json',json.dumps(invalid))
    rejected=invoke(root,'resume','--resume-from','logs/independent/run.json','--out','logs/rejected-review',
        '--retry-review','logs/invalid-review.json',*args)
    assert rejected.returncode==1
    assert frozen._lineage_path(baseline,root,tid).read_bytes()==before
    rejected_state=baseline.read_json(root/'logs/rejected-review/run.json')
    assert rejected_state['state']=='terminal' and rejected_state['process_owner']['state']=='not-started'
    import copy
    forged=copy.deepcopy(latest);forged.pop('review',None);forged['attempts'][0]['state']='passed'
    with pytest.raises(ValueError,match='regression-lineage-projection'):
        frozen._logical_scope(baseline,root,forged,'arbitrary-new-candidate')


def test_review_declared_resource_excludes_distinct_native_coordinators(tmp_path):
    import os,subprocess,time
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    for row in p['catalog']['targets']:row['resource_keys']=['shared-fixture-resource']
    put(root,baseline.POLICY,json.dumps(p))
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text().replace('assert value in {1,2}',
        'import time\n    time.sleep(3)\n    assert value in {1,2}'))
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1');env.pop(baseline.CHANNEL,None)
    argv=[sys.executable,'-B',str(root/'scripts/skill_baseline.py'),'run','--skill','quick-dev',
        '--out','logs/holder','--target','tests/test_feature.py::test_alpha']
    folder=root/'logs/workflow-unit-budgets/skill-baseline/.leases'
    with (root/'logs/holder.stdout').open('wb') as stream:
        child=subprocess.Popen(argv,cwd=root,env=env,stdout=stream,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+45
            while not list(folder.glob('resource-*.json')) and child.poll() is None and time.monotonic()<deadline:time.sleep(.02)
            assert child.poll() is None and list(folder.glob('resource-*.json'))
            rival=invoke(root,'run','--skill','quick-dev','--out','logs/rival','--target','tests/test_feature.py::test_beta')
            assert rival.returncode==1 and not list((root/'logs/rival').glob('*/request.json'))
            child.wait(timeout=60)
            assert child.returncode==0,(root/'logs/holder.stdout').read_text()
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
    assert not list(folder.glob('resource-*.json'))



def test_review_observer_deduplicates_same_persisted_ready_identity(tmp_path):
    import skill_baseline_evidence as evidence
    root=tmp_path/'repo';file=put(root,'logs/new/run.json',json.dumps({'schema':evidence.RUN,
        'run_id':'new-only','state':'running','notifications':{'ready_event_id':'ready-one'}}))
    raw=file.read_bytes()
    one=frozen.regression_observe(baseline,root,'logs/new/run.json','completion')
    two=frozen.regression_observe(baseline,root,'logs/new/run.json','periodic')
    assert one['ready_event_ids']==two['ready_event_ids']==['ready-one']
    assert two['checks']==2 and two['delivery']=='not-configured' and file.read_bytes()==raw


def test_review_controlled_profile_records_actual_runtime_without_optional_plugins(tmp_path,monkeypatch):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    for row in p['catalog']['targets']:row['environment_profile']['execution_mode']=evidence.CONTROLLED_PYTEST
    put(root,baseline.POLICY,json.dumps(p))
    monkeypatch.setenv('PYTEST_ADDOPTS','--collect-only')
    monkeypatch.setenv('PYTEST_PLUGINS','does_not_exist_review_negative')
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    result=invoke(root,'run','--out','logs/controlled',*args)
    assert result.returncode==0,result.stdout+result.stderr
    state=baseline.read_json(root/'logs/controlled/run.json');assert len(state['attempts'])==1
    original=evidence.verify_attempt(baseline,root,state['attempts'][0])
    report=baseline.read_json(root/original['artifacts']['case-report.json']['path'])
    runtime=report['runtime']
    assert runtime['no_user_site']==1 and runtime['plugin_distributions']==[]
    assert runtime['startup_environment']['PYTEST_DISABLE_PLUGIN_AUTOLOAD']=='1'
    assert runtime['startup_environment']['PYTEST_ADDOPTS'] is None
    assert runtime['startup_environment']['PYTEST_PLUGINS'] is None
    assert len(report['selected'])==3 and len(report['events'])==9
    observer=baseline.read_json(root/'logs/controlled/observation.json')
    assert observer['ready_event_ids']==[state['notifications']['ready_event_id']]
    assert observer['delivery']=='not-configured'
    assert invoke(root,'admit','--measurement','logs/controlled/measurement.json').returncode==0
    assert invoke(root,'check').returncode==0
    # A real fake-user-site startup file would execute without this profile.
    import os,subprocess
    fake=tmp_path/'userbase';marker=tmp_path/'startup-executed.txt'
    site=fake/('Python'+str(sys.version_info.major)+str(sys.version_info.minor))/'site-packages'
    site.mkdir(parents=True)
    (site/'startup_probe.pth').write_text("import pathlib; pathlib.Path("+repr(str(marker))+ ").write_text('observed')\n")
    profile=p['catalog']['targets'][0]['environment_profile']
    controlled=evidence.execution_environment(baseline,root,profile,os.environ)
    controlled['PYTHONUSERBASE']=str(fake)
    observed=subprocess.run([sys.executable,'-B','-c','import pytest,sys; assert sys.flags.no_user_site == 1'],
        cwd=root,env=controlled,capture_output=True,text=True)
    assert observed.returncode==0,observed.stdout+observed.stderr
    assert not marker.exists()
    ordinary=dict(controlled);ordinary.pop('PYTHONNOUSERSITE')
    control=subprocess.run([sys.executable,'-B','-c','pass'],cwd=root,env=ordinary,capture_output=True,text=True)
    assert control.returncode==0 and marker.read_text()=='observed'



def test_review_busy_resource_blocks_only_associated_native_target(tmp_path):
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][0]['resource_keys']=['held-resource']
    put(root,baseline.POLICY,json.dumps(p))
    lease='resource-'+baseline.digest(baseline.wire('held-resource'))
    with scheduler.budget_lease(baseline,root,lease,'other-existing-coordinator'):
        result=invoke(root,'run','--skill','quick-dev','--out','logs/local-busy',
            '--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta')
        assert result.returncode==1,result.stdout+result.stderr
        state=baseline.read_json(root/'logs/local-busy/run.json')
        assert state['terminal_reason']=='partial' and state['process_owner']['state']=='cleanup-confirmed'
        assert len(state['attempts'])==1
        for oid,item in state['claims'].items():
            selector=state['plan']['obligations'][oid]['selector']
            if selector.endswith('test_alpha'):
                assert item['reasons']==['resource-lease-held'] and item['origin']=='none'
            else:assert item['evidence_state']=='passed'


# ADR-0041/ADR-0062: bounded R2 defect and actual owner-interface evidence.
def test_r2_controlled_recipe_excludes_startup_cache_and_parent_config(tmp_path,monkeypatch):
    import os,py_compile,sys
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    external=tmp_path/'distribution';external.mkdir()
    marker=tmp_path/'sitecustomize-ran'
    (external/'sitecustomize.py').write_text("from pathlib import Path; Path("+repr(str(marker))+").write_text('unbound startup')\n")
    helper=external/'recipe_helper.py';helper.write_text('VALUE = 999\n')
    py_compile.compile(str(helper),invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,doraise=True)
    helper.write_text('VALUE = 1\n')
    info=external/'recipe_probe-1.0.dist-info';info.mkdir()
    (info/'METADATA').write_text('Name: recipe-probe\nVersion: 1.0\n')
    (info/'RECORD').write_text('recipe_helper.py,,\nrecipe_probe-1.0.dist-info/METADATA,,\nrecipe_probe-1.0.dist-info/RECORD,,\n')
    monkeypatch.syspath_prepend(str(external))
    (tmp_path/'pytest.ini').write_text('[pytest]\nfilterwarnings = error\n')
    source=root/'tests/test_feature.py';source.write_text(source.read_text().replace('assert sum([1,2]) == 3',
        "import recipe_helper,warnings\n    warnings.warn('source warning',UserWarning)\n    assert recipe_helper.VALUE == 1"))
    p=baseline.read_json(root/baseline.POLICY)
    for row in p['catalog']['targets']:
        row['environment_profile'].update(execution_mode=evidence.CONTROLLED_PYTEST,
            distributions=['pytest','pluggy','recipe-probe'])
    put(root,baseline.POLICY,json.dumps(p))
    result=frozen.regression_run(baseline,root,['quick-dev'],['tests/test_feature.py::test_beta'],'logs/recipe')
    assert result['status']=='ready' and not marker.exists()
    state=baseline.read_json(root/'logs/recipe/run.json')
    attempt=evidence.verify_attempt(baseline,root,state['attempts'][0])
    report=baseline.read_json(root/attempt['artifacts']['case-report.json']['path'])
    runtime=report['runtime'];argv=baseline.read_json(root/attempt['artifacts']['argv.json']['path'])
    assert runtime['no_site']==1 and runtime['source_backed'] and runtime['dont_write_bytecode']
    assert runtime['pycache_prefix'] in argv[argv.index('-X')+1]
    assert '-S' in argv and '--confcutdir' in argv and '-c' in argv
    assert not list(Path(runtime['pycache_prefix']).rglob('*.pyc'))
    ready=baseline.read_json(root/'logs/recipe/primary-ready.json')
    assert ready['schema']==evidence.SCOPED_RESULT and not (root/'logs/recipe/measurement.json').exists()
    with pytest.raises(ValueError,match='unknown-coverage-schema'):
        evidence.verify_coverage(baseline,root,ready,baseline.candidate(root,['quick-dev']))
    put(root,'pytest.ini','[pytest]\nfilterwarnings = error\n')
    changed=frozen.regression_run(baseline,root,['quick-dev'],['tests/test_feature.py::test_beta'],'logs/declared-config')
    assert changed['status']=='partial'
    current=baseline.read_json(root/'logs/declared-config/run.json')
    actual=evidence.verify_attempt(baseline,root,current['attempts'][0])
    assert actual['binding']['pytest_configuration']['path']=='pytest.ini'
    assert baseline.read_json(root/actual['artifacts']['exit.json']['path'])['exit_code']==1


def test_r2_v3_parent_failure_is_local_to_actual_child_scope(tmp_path):
    import copy
    import skill_baseline_catalog as catalog
    root=orchestration_root(tmp_path/'repo')
    p=baseline.read_json(root/baseline.POLICY);row=copy.deepcopy(p['catalog']['targets'][0])
    selector='tests/test_feature.py';tid=catalog.target_id(selector)
    row.update(selector=selector,target_id=tid)
    for c in row['consumers']:c.update(obligation_id=catalog.obligation_id(tid,c['consumer']),legacy_index=2,legacy_key=c['consumer']+':2')
    p['catalog']['targets'].append(row);put(root,baseline.POLICY,json.dumps(p))
    source=root/'tests/test_feature.py';source.write_text(source.read_text().replace('== 3','== 4'))
    assert invoke(root,'run','--skill','quick-dev','--out','logs/parent','--target',selector).returncode==1
    parent=frozen._lineage(baseline,root,tid)
    banks={k:frozen._bank_path(baseline,root,k).read_bytes() for k in parent['banks'] if frozen._bank_path(baseline,root,k).exists()}
    healthy=invoke(root,'run','--skill','quick-dev','--out','logs/healthy-child','--target',selector+'::test_alpha')
    assert healthy.returncode==0,healthy.stdout+healthy.stderr
    # The failed original ID is no longer live; its verified raw scope still applies.
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets']=[r for r in p['catalog']['targets'] if r['target_id']!=tid]
    put(root,baseline.POLICY,json.dumps(p))
    denied=invoke(root,'run','--skill','quick-dev','--out','logs/affected-child','--target',selector+'::test_beta','--target',selector+'::test_alpha')
    assert denied.returncode==1
    current=baseline.read_json(root/'logs/affected-child/run.json')
    assert current['state']=='terminal' and not current['attempts']
    for oid,item in current['claims'].items():
        if current['plan']['obligations'][oid]['selector'].endswith('test_beta'):
            assert any('overlapping-v3' in r for r in item['reasons'])
        else:assert item['evidence_state']=='passed' and item['origin']=='reused'
    for k,raw in banks.items():assert frozen._bank_path(baseline,root,k).read_bytes()==raw


@pytest.mark.parametrize('dispatch_race',[False,True])
def test_r2_exhausted_target_keeps_independent_native_work_eligible(tmp_path,dispatch_race):
    root=orchestration_root(tmp_path/'repo')
    source=root/'tests/test_feature.py';source.write_text(source.read_text().replace('== 3','== 4'))
    target='tests/test_feature.py::test_beta'
    if dispatch_race:
        p=baseline.read_json(root/baseline.POLICY)
        p['catalog']['targets'][1]['dependency_contract']['status']='unknown'
        put(root,baseline.POLICY,json.dumps(p))
    for n in range(1 if dispatch_race else 2):assert invoke(root,'run','--skill','quick-dev','--out','logs/fail-'+str(n),'--target',target).returncode==1
    skills=[] if dispatch_race else ['--skill','quick-dev']
    result=invoke(root,'run',*skills,'--out','logs/independent','--target',target,'--target','tests/test_feature.py::test_alpha')
    assert result.returncode==1
    state=baseline.read_json(root/'logs/independent/run.json')
    assert state['state']=='terminal' and state['terminal_reason']=='partial' and len(state['attempts'])==(2 if dispatch_race else 1)
    blocked=[]
    for oid,item in state['claims'].items():
        if state['plan']['obligations'][oid]['selector'].endswith('test_alpha'):assert item['evidence_state']=='passed'
        else:
            assert item['evidence_state']!='passed'
            blocked.extend(r for r in item['reasons'] if 'exhausted' in r)
    assert blocked


def test_r2_pre_dispatch_exception_is_terminal_without_fake_cleanup(tmp_path,monkeypatch):
    root=orchestration_root(tmp_path/'repo')
    def failure(*args,**kwargs):raise RuntimeError('fixture coordinator exception')
    monkeypatch.setattr(frozen,'_logical_scope',failure)
    with pytest.raises(RuntimeError,match='fixture coordinator'):
        frozen.regression_run(baseline,root,['quick-dev'],['tests/test_feature.py::test_beta'],'logs/pre-dispatch')
    state=baseline.read_json(root/'logs/pre-dispatch/run.json')
    assert state['state']=='terminal' and state['terminal_reason']=='coordinator-error'
    assert state['process_owner']['state']=='not-started' and state['process_owner']['processes_started']==0
    assert not list((root/'logs/pre-dispatch').glob('*/request.json'))


def test_r2_raw_unknown_cleanup_is_archived_and_cannot_resume(tmp_path,monkeypatch):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo');real=baseline.run_unit
    def unknown(*args,**kwargs):
        result=real(*args,**kwargs)
        directory=args[2];value=baseline.read_json(directory/'exit.json')
        value.update(cleanup='unconfirmed',reader_complete=False)
        baseline.atomic(directory/'exit.json',value,replace=True)
        binding=kwargs['frozen'];key=binding['budget_keys'][0]
        start=baseline.read_json(directory/'budget-start.json')
        baseline.atomic(frozen._bank_path(baseline,root,key),{**start['prior'],'active_attempt':start['active_attempt']},replace=True)
        return result
    monkeypatch.setattr(baseline,'run_unit',unknown)
    result=frozen.regression_run(baseline,root,['quick-dev'],['tests/test_feature.py::test_beta'],'logs/unknown-cleanup')
    state=baseline.read_json(root/'logs/unknown-cleanup/run.json')
    assert result['status']=='partial' and state['terminal_reason']=='unknown'
    assert state['process_owner']['state']=='unknown' and len(state['attempts'])==1
    assert all(c['evidence_state']!='passed' for c in state['claims'].values())
    attempt=evidence.verify_attempt(baseline,root,state['attempts'][0])
    assert baseline.read_json(root/attempt['artifacts']['exit.json']['path'])['cleanup']=='unconfirmed'
    assert (root/'logs/workflow-unit-budgets/skill-baseline/.leases'/(frozen._scope_lease_key(baseline,'tests/test_feature.py')+'.json')).exists()
    with pytest.raises(ValueError,match='previous-process-or-cleanup-unknown'):
        frozen.regression_run(baseline,root,['quick-dev'],['tests/test_feature.py::test_beta'],'logs/forbidden-resume',resume_from='logs/unknown-cleanup/run.json')



def test_r2_real_pause_public_resume_retains_confirmation_and_cost_chain(tmp_path,monkeypatch):
    import os,subprocess,time
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo');target='tests/test_feature.py::test_beta'
    source=root/'tests/test_feature.py';source.write_text(source.read_text().replace('assert sum([1,2]) == 3',
        "import os,time\n    from pathlib import Path\n    if os.environ.get('JMY_PAUSE_PHASE') == 'hold':\n        (Path(os.environ['TMPDIR'])/'ready').write_text('started')\n        time.sleep(30)\n    assert sum([1,2]) == 3"))
    p=baseline.read_json(root/baseline.POLICY)
    for row in p['catalog']['targets']:
        row['environment_profile'].update(execution_mode=evidence.CONTROLLED_PYTEST,environment_keys=['JMY_PAUSE_PHASE'])
    put(root,baseline.POLICY,json.dumps(p));monkeypatch.setenv('JMY_PAUSE_PHASE','hold')
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1');env.pop(baseline.CHANNEL,None)
    args=['--skill','quick-dev','--target',target]
    argv=[sys.executable,*native_python_flags(),str(root/'scripts/skill_baseline.py'),'run','--out','logs/paused',*args]
    with (root/'logs/paused.stdout').open('wb') as stream:
        child=subprocess.Popen(argv,cwd=root,env=env,stdout=stream,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+40
            def markers():
                found=[]
                for request in (root/'logs/paused').glob('*/request.json'):
                    binding=baseline.read_json(request)['frozen']
                    marker=evidence.native_scratch(binding,request.parent)/'ready'
                    if marker.is_file():found.append(marker)
                return found
            while not markers() and child.poll() is None and time.monotonic()<deadline:time.sleep(.02)
            assert markers() and child.poll() is None
            paused=invoke(root,'control','--run','logs/paused/run.json','--control','pause')
            assert paused.returncode==0,paused.stdout+paused.stderr
            child.wait(timeout=30)
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
    state=baseline.read_json(root/'logs/paused/run.json')
    assert state['terminal_reason']=='pause' and state['process_owner']['state']=='cleanup-confirmed'
    assert len(state['attempts'])==1
    original=state['attempts'][0];raw=(root/original['path']).read_bytes()
    value=evidence.verify_attempt(baseline,root,original)
    assert 'case-report.json' not in value['artifacts']
    assert all(p['evidence_state']=='incomplete' for p in value['projections'].values())
    gid=next(iter(value['groups']));tid=value['groups'][gid]['row']['target_id'];key=value['budget_keys'][gid]
    first_bank=baseline.read_json(frozen._bank_path(baseline,root,key));assert first_bank['failures']==1
    monkeypatch.setenv('JMY_PAUSE_PHASE','pass')
    previous='logs/paused/run.json'
    for name in ('confirm-one','confirm-two'):
        current=invoke(root,'resume','--resume-from',previous,'--out','logs/'+name,*args)
        assert current.returncode==1,current.stdout+current.stderr
        previous='logs/'+name+'/run.json'
    history=frozen._lineage(baseline,root,tid)
    assert [r['state'] for r in history['attempts']]==['incomplete','passed','passed']
    assert (root/original['path']).read_bytes()==raw
    bank=baseline.read_json(frozen._bank_path(baseline,root,key))
    assert bank['spent']>first_bank['spent'] and bank['failures']==first_bank['failures']==1
    proof=value['artifacts']['exit.json']
    review={'schema':frozen.REVIEW,'target_id':tid,'attempts_sha256':baseline.digest(baseline.wire(history['attempts'])),
        'impact_assessment':'Actual owned pause retained as incomplete; both subsequent real confirmations completed under the existing rules.',
        'protection_evidence':[proof],'authorizes':[]}
    put(root,'logs/pause-review.json',json.dumps(review));spent=frozen._bank_path(baseline,root,key).read_bytes()
    accepted=invoke(root,'resume','--resume-from',previous,'--retry-review','logs/pause-review.json','--out','logs/reviewed-pause',*args)
    assert accepted.returncode==0,accepted.stdout+accepted.stderr
    current=baseline.read_json(root/'logs/reviewed-pause/run.json')
    assert current['attempts']==[] and all(c['origin']=='reused' for c in current['claims'].values())
    observer=baseline.read_json(root/'logs/reviewed-pause/observation.json')
    assert observer['checks']==1 and observer['ready_event_ids']==[current['notifications']['ready_event_id']]
    assert frozen._bank_path(baseline,root,key).read_bytes()==spent


def test_r2_intersecting_scope_lease_blocks_alias_but_not_other_module(tmp_path):
    import copy
    import skill_baseline_catalog as catalog
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo')
    selector='tests/test_other.py::test_other';put(root,'tests/test_other.py','def test_other():\n    assert True\n')
    p=baseline.read_json(root/baseline.POLICY);row=copy.deepcopy(p['catalog']['targets'][0]);tid=catalog.target_id(selector)
    row.update(selector=selector,target_id=tid)
    for c in row['consumers']:c.update(obligation_id=catalog.obligation_id(tid,c['consumer']),legacy_index=2,legacy_key=c['consumer']+':2')
    p['catalog']['targets'].append(row);put(root,baseline.POLICY,json.dumps(p))
    with scheduler.budget_lease(baseline,root,frozen._scope_lease_key(baseline,'tests/test_feature.py'),'existing-module-owner'):
        current=invoke(root,'run','--skill','quick-dev','--out','logs/scope-busy',
            '--target','tests/test_feature.py::test_alpha','--target',selector)
        assert current.returncode==1
        state=baseline.read_json(root/'logs/scope-busy/run.json')
        assert len(state['attempts'])==1 and state['terminal_reason']=='partial'
        for oid,item in state['claims'].items():
            if state['plan']['obligations'][oid]['selector']==selector:assert item['evidence_state']=='passed'
            else:assert item['reasons']==['overlapping-scope-owner-held']


# ADR-0041: concrete unavailable inputs are not executable unknown metadata.
@pytest.mark.parametrize('missing', ['data', 'fixtures', 'distribution'])
def test_target_input_locality_plan_preserves_obligations_without_native(tmp_path, missing):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    beta=p['catalog']['targets'][1]
    if missing=='distribution':
        beta['environment_profile']['distributions'].append('jmy-absent-locality-distribution')
    else:beta['dependency_contract'][missing]=['data/required.json']
    put(root,baseline.POLICY,json.dumps(p))
    before=baseline.candidate(root,['quick-dev','vdd'])
    one=evidence.plan(baseline,root,['quick-dev','vdd'])
    assert one==evidence.plan(baseline,root,['vdd','quick-dev'])
    assert len(one['obligations'])==4 and len(one['physical_groups'])==3
    assert len(one['batches'])==1 and one['batches'][0]['selectors']==['tests/test_feature.py::test_alpha']
    obligations=[o for o in one['obligations'].values() if o['selector'].endswith('test_beta')]
    assert all(o['required'] and o['required_by']==['quick-dev','vdd'] for o in obligations)
    assert all(o['input_contract']['schema']==evidence.INPUT_UNAVAILABLE for o in obligations)
    for o in obligations:
        diagnostic=evidence.unavailable_claim(baseline,o)
        assert diagnostic['evidence_state']=='unavailable' and diagnostic['origin']=='none'
        assert diagnostic['cause']==('environment' if missing=='distribution' else 'unknown')
        assert diagnostic['obligation_id']==o['obligation_id'] and diagnostic['target_id']==beta['target_id']
        assert diagnostic['required_by']==o['required_by'] and diagnostic['references']
    assert baseline.candidate(root,['quick-dev','vdd'])==before
    assert not (root/'logs/boot').exists()
    assert not (root/'logs/workflow-unit-budgets').exists()


@pytest.mark.parametrize('unsafe', ['../outside.json', 'data/link.json'])
def test_target_input_locality_does_not_catch_path_rejection(tmp_path, unsafe):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    if unsafe.endswith('link.json'):
        source=put(root,'actual.json','{}')
        (root/'data').mkdir()
        (root/unsafe).symlink_to(source)
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][1]['dependency_contract']['data']=[unsafe]
    put(root,baseline.POLICY,json.dumps(p))
    with pytest.raises(ValueError,match='unsafe-path|symlink-path'):
        evidence.plan(baseline,root,['quick-dev','vdd'])


def test_target_input_locality_does_not_catch_unexpected_distribution_error(tmp_path, monkeypatch):
    import importlib.metadata
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    def broken(name):raise RuntimeError('unexpected distribution reader failure')
    monkeypatch.setattr(importlib.metadata,'distribution',broken)
    with pytest.raises(RuntimeError,match='unexpected distribution reader failure'):
        evidence.plan(baseline,root,['quick-dev','vdd'])


def test_target_input_locality_real_required_reuse_incidental_and_end_loss(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo')
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text(encoding='utf-8').replace('assert sum([1,2]) == 3',
        "from pathlib import Path\n    if Path('data/delete.flag').read_text()=='delete':\n        Path('data/required.json').unlink()\n    assert sum([1,2]) == 3"),encoding='utf-8')
    p=baseline.read_json(root/baseline.POLICY);beta=p['catalog']['targets'][1]
    beta['dependency_contract']['data']=['data/required.json','data/delete.flag']
    put(root,'data/delete.flag','keep');put(root,baseline.POLICY,json.dumps(p))
    args=['--target','tests/test_feature.py::test_alpha','--target','tests/test_feature.py::test_beta']
    def state(folder):return baseline.read_json(root/('logs/'+folder+'/run.json'))
    def items(value,selector):return [c for oid,c in value['claims'].items()
        if value['plan']['obligations'][oid]['selector'].endswith(selector)]
    first=invoke(root,'run','--out','logs/missing',*args)
    assert first.returncode==1,first.stdout+first.stderr
    one=state('missing');assert one['metrics']['process_starts']==1
    assert all(c['evidence_state']=='passed' and c['origin']=='fresh' for c in items(one,'test_alpha'))
    assert all(c['evidence_state']=='unavailable' and c['origin']=='none' for c in items(one,'test_beta'))
    assert not (root/'logs/missing/measurement.json').exists()
    assert not frozen._lineage_path(baseline,root,beta['target_id']).exists()
    original=evidence.verify_attempt(baseline,root,one['attempts'][0])
    originals={ref['path']:(root/ref['path']).read_bytes() for ref in original['artifacts'].values()}
    banks={str(frozen._bank_path(baseline,root,key)):frozen._bank_path(baseline,root,key).read_bytes()
        for key in set(original['budget_keys'].values())}
    assert banks
    again=invoke(root,'resume','--resume-from','logs/missing/run.json','--out','logs/still-missing',*args)
    assert again.returncode==1,again.stdout+again.stderr
    two=state('still-missing');assert two['metrics']['process_starts']==0 and two['metrics']['reused_claims']==2
    assert all(c['origin']=='reused' for c in items(two,'test_alpha'))
    assert all(Path(file).read_bytes()==raw for file,raw in banks.items())
    assert not (root/'logs/still-missing/measurement.json').exists()
    put(root,'data/required.json','restored')
    fixed=invoke(root,'resume','--resume-from','logs/still-missing/run.json','--out','logs/restored',*args)
    assert fixed.returncode==0,fixed.stdout+fixed.stderr
    three=state('restored');assert three['metrics']['process_starts']==1 and three['metrics']['reused_claims']==2
    assert all(c['origin']=='fresh' for c in items(three,'test_beta'))
    assert invoke(root,'admit','--measurement','logs/restored/measurement.json').returncode==0
    assert invoke(root,'check').returncode==0
    # A source/hash-bound unrelated declaration remains visible but not required.
    p=baseline.read_json(root/baseline.POLICY);beta=p['catalog']['targets'][1]
    beta['required_by']=[]
    for c in beta['consumers']:
        c.update(role='incidental',relationship='unrelated',unrelated_evidence={
            'source':'tests/test_feature.py::test_beta','source_sha256':baseline.digest(source.read_bytes()),
            'reason':'Isolated fixture explicitly demonstrates independent primary coverage.'})
    put(root,baseline.POLICY,json.dumps(p));(root/'data/required.json').unlink()
    incidental=invoke(root,'resume','--resume-from','logs/restored/run.json','--out','logs/incidental',*args)
    assert incidental.returncode==0,incidental.stdout+incidental.stderr
    four=state('incidental');assert four['metrics']['process_starts']==0
    assert four['views']['primary']['state']=='ready' and four['views']['incidental']['state']=='incomplete'
    assert all(c['evidence_state']=='unavailable' for c in items(four,'test_beta'))
    assert invoke(root,'admit','--measurement','logs/incidental/measurement.json').returncode==0
    assert invoke(root,'check').returncode==0
    # The real selected beta case removes its declared data after launch.
    beta['required_by']=['quick-dev','vdd']
    for c in beta['consumers']:
        c.update(role='primary',relationship='required');c.pop('unrelated_evidence')
    put(root,baseline.POLICY,json.dumps(p));put(root,'data/required.json','restored')
    put(root,'data/delete.flag','delete')
    lost=invoke(root,'resume','--resume-from','logs/incidental/run.json','--out','logs/end-loss',*args)
    assert lost.returncode==1,lost.stdout+lost.stderr
    five=state('end-loss');assert five['metrics']['process_starts']==1 and five['metrics']['reused_claims']==2
    assert all(c['evidence_state']=='passed' and c['origin']=='reused' for c in items(five,'test_alpha'))
    assert all(c['evidence_state']=='incomplete' and c['origin']=='fresh' and c['references'] for c in items(five,'test_beta'))
    attempt=evidence.verify_attempt(baseline,root,five['attempts'][0])
    assert len(attempt['groups'])==1 and attempt['end_input_unavailable']
    exit_=baseline.read_json(root/attempt['artifacts']['exit.json']['path'])
    assert exit_['exit_code']==0 and exit_['cleanup']=='confirmed' and exit_['reader_complete'] is True
    assert all(p['evidence_state']=='passed' for p in attempt['projections'].values())
    assert all(not evidence.group_inputs_stable(attempt,gid) for gid in attempt['groups'])
    bank=baseline.read_json(frozen._bank_path(baseline,root,next(iter(attempt['budget_keys'].values()))))
    assert bank['spent']>0 and bank['failures']==0 and 'active_attempt' not in bank
    assert not (root/'logs/end-loss/measurement.json').exists()
    put(root,'data/required.json','restored')
    for oid in next(iter(attempt['groups'].values()))['members']:
        claim=evidence.claim(baseline,root,five['plan'],five['plan']['obligations'][oid],five['attempts'][0],live=True)
        assert claim['evidence_state']=='incomplete' and 'inputs-changed-during-execution' in claim['reasons']
    assert all((root/file).read_bytes()==raw for file,raw in originals.items())
    summary={'schema':'toolchain.target-input-locality-fixture-summary.v1',
        'bootstrap_process_starts':2,'current_process_starts':3,
        'current_runs':{name:state(name)['metrics'] for name in ['missing','still-missing','restored','incidental','end-loss']},
        'real_admit_check_pairs':2,'originals_unchanged':True,'authorizes':[]}
    put(root,'logs/locality-summary.json',json.dumps(summary,indent=2))


def test_target_input_locality_unknown_remains_executable_without_native(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    for row in p['catalog']['targets']:row['dependency_contract']['status']='unknown'
    put(root,baseline.POLICY,json.dumps(p))
    plan=evidence.plan(baseline,root,['quick-dev','vdd'])
    assert len(plan['obligations'])==4 and len(plan['physical_groups'])==4
    assert {gid for b in plan['batches'] for gid in b['groups']}==set(plan['physical_groups'])
    assert all(o['input_contract']['schema']==evidence.INPUT_CONTRACT
        and o['input_contract']['complete'] is False
        and 'unknown-dependencies' in o['input_contract']['reasons'] for o in plan['obligations'].values())
    assert not (root/'logs/boot').exists()


def test_target_input_locality_late_missing_member_is_not_dispatched(tmp_path,monkeypatch):
    import skill_baseline_evidence as evidence
    import skill_baseline_scheduler as scheduler
    from skill_baseline_native_bridge import PrelaunchBlocked
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][1]['dependency_contract']['data']=['data/required.json']
    put(root,baseline.POLICY,json.dumps(p));data=put(root,'data/required.json','available-at-plan')
    captured=[]
    class NoNativeChannel:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
    def no_native(root,selectors,directory,channel,key,*,frozen):
        captured.append(frozen)
        assert selectors==['tests/test_feature.py::test_alpha']
        assert all(s==selectors for s in frozen['budget_selectors'].values())
        assert set(frozen['selector_cases'])==set(selectors) and len(frozen['budget_keys'])==1
        raise PrelaunchBlocked('controlled-no-native-boundary')
    def controlled_execute(jobs,worker,completed,**kwargs):
        assert len(jobs)==1 and len(jobs[0]['groups'])==2
        data.unlink()
        for job in jobs:completed(job,worker(job,0))
        return {'elapsed_seconds':0,'peak_active_units':0,'authorizes':[]}
    monkeypatch.setattr(scheduler,'execute',controlled_execute)
    monkeypatch.setattr(baseline,'TestChannel',NoNativeChannel)
    monkeypatch.setattr(baseline,'run_unit',no_native)
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],
        ['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta'],'logs/late-missing')
    state=baseline.read_json(root/result['run'])
    assert len(captured)==1 and state['attempts']==[] and state['metrics']['process_starts']==0
    assert result['status']=='partial' and result['measurement'] is None
    for oid,item in state['claims'].items():
        beta=state['plan']['obligations'][oid]['selector'].endswith('test_beta')
        assert item['evidence_state']==('unavailable' if beta else 'incomplete')
    assert all(not frozen._bank_path(baseline,root,key).exists() for key in captured[0]['budget_keys'])


# ADR-0041: exact declared missing namespace overlap stays target-local.
def test_target_input_locality_missing_fixture_namespace_keeps_independent_plan(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    beta=p['catalog']['targets'][1]
    beta['dependency_contract']['fixtures']=['fixtures/required']
    beta['dependency_contract']['namespace_roots'].append(
        {'path':'fixtures/required','recursive':True,'kind':'all'})
    put(root,baseline.POLICY,json.dumps(p))
    plan=evidence.plan(baseline,root,['quick-dev','vdd'])
    assert len(plan['obligations'])==4
    assert [s for b in plan['batches'] for s in b['selectors']]==['tests/test_feature.py::test_alpha']
    for o in plan['obligations'].values():
        if o['selector'].endswith('test_beta'):
            contract=o['input_contract']
            assert contract['schema']==evidence.INPUT_UNAVAILABLE and contract['complete'] is False
            assert any(i.get('path')=='fixtures/required' and i['category']=='fixtures' for i in contract['unavailable'])
            assert 'namespaces' not in contract
    assert not (root/'logs/boot').exists()


def test_target_input_locality_extra_missing_namespace_still_rejects(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    beta=p['catalog']['targets'][1]
    beta['dependency_contract']['fixtures']=['fixtures/required']
    beta['dependency_contract']['namespace_roots']=[
        {'path':'fixtures/required','recursive':True,'kind':'all'},
        'fixtures/required/undeclared-child']
    put(root,baseline.POLICY,json.dumps(p))
    with pytest.raises(ValueError,match='missing-or-external-path:fixtures/required/undeclared-child$'):
        evidence.plan(baseline,root,['quick-dev','vdd'])
    assert not (root/'logs/boot').exists()


# ADR-0041: every explicitly declared safe input has the same local absence rule.
@pytest.mark.parametrize('category',['implementation','configuration','dynamic_inputs'])
def test_declared_input_completion_present_then_missing_keeps_independent_plan(tmp_path,category):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    beta=p['catalog']['targets'][1]
    relative='declared/'+category+'.json'
    leaf=put(root,relative,'{"required":true}')
    beta['dependency_contract'][category].append(relative)
    put(root,baseline.POLICY,json.dumps(p))
    valid=evidence.plan(baseline,root,['quick-dev','vdd'])
    candidate=baseline.candidate(root,['quick-dev','vdd'])
    assert len(valid['obligations'])==4 and len(valid['physical_groups'])==2
    assert all(o['input_contract']['complete'] for o in valid['obligations'].values())
    assert all(relative not in s['validation_snapshot']['files'] for s in candidate['skills'].values())
    leaf.unlink()
    unavailable=evidence.plan(baseline,root,['quick-dev','vdd'])
    assert unavailable==evidence.plan(baseline,root,['vdd','quick-dev'])
    assert set(unavailable['obligations'])==set(valid['obligations'])
    assert len(unavailable['physical_groups'])==3
    assert [s for b in unavailable['batches'] for s in b['selectors']]==['tests/test_feature.py::test_alpha']
    for oid,o in unavailable['obligations'].items():
        prior=valid['obligations'][oid]
        assert all(o[key]==prior[key] for key in ['target_id','role','required_by','required','consumer'])
        if o['selector'].endswith('test_beta'):
            contract=o['input_contract']
            assert contract['schema']==evidence.INPUT_UNAVAILABLE and contract['complete'] is False
            assert any(i.get('path')==relative and i['category']==category for i in contract['unavailable'])
            result=evidence.unavailable_claim(baseline,o)
            assert result['evidence_state']=='unavailable' and result['origin']=='none'
        else:assert o==prior
    assert baseline.candidate(root,['quick-dev','vdd'])==candidate
    assert not (root/'logs/boot').exists()
    assert not (root/'logs/workflow-unit-budgets').exists()


def test_declared_input_completion_keeps_existing_global_root_required(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    assert 'shared.py' in p['shared_roots']
    p['catalog']['targets'][1]['dependency_contract']['dynamic_inputs'].append('declared/missing.json')
    put(root,baseline.POLICY,json.dumps(p))
    plan=evidence.plan(baseline,root,['quick-dev','vdd'])
    assert len(plan['obligations'])==4 and plan['batches']
    baseline.candidate(root,['quick-dev','vdd'])
    (root/'shared.py').unlink()
    with pytest.raises(ValueError,match='missing-or-external-path:shared.py$'):
        baseline.candidate(root,['quick-dev','vdd'])
    assert not (root/'logs/boot').exists()


# ADR-0041: local absence must not mask pre-existing global/safety refusals.
@pytest.mark.parametrize('fault',['executable','pytest-configuration'])
def test_locality_review_absence_preserves_interpreter_and_configuration_refusal(tmp_path,monkeypatch,fault):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    row=baseline.read_json(root/baseline.POLICY)['catalog']['targets'][1]
    row['dependency_contract']['data']=['declared/missing.json']
    if fault=='executable':
        monkeypatch.setattr(sys,'executable',str(root/'missing-python.exe'))
        error=FileNotFoundError
    else:
        put(root,'pytest.ini','[pytest'+chr(10)+'invalid')
        error=pytest.UsageError
    with pytest.raises(error):evidence.input_contract(baseline,root,row)
    assert not (root/'logs/boot').exists()


@pytest.mark.parametrize('prefix',['logs',baseline.STORE,baseline.COMPONENT_STORE])
def test_locality_review_missing_private_input_keeps_existing_refusal(tmp_path,prefix):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    row=baseline.read_json(root/baseline.POLICY)['catalog']['targets'][1]
    row['dependency_contract']['data']=[prefix+'/missing.json']
    with pytest.raises(ValueError,match='circular-or-private-input'):
        evidence.input_contract(baseline,root,row)
    assert not (root/'logs/boot').exists()


def _locality_review_no_native_boundary(monkeypatch,captured):
    from skill_baseline_native_bridge import PrelaunchBlocked
    class NoNativeChannel:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
    def stop(root,selectors,directory,channel,key,*,frozen):
        captured.append({'selectors':selectors,'binding':frozen})
        raise PrelaunchBlocked('controlled-no-native-boundary')
    monkeypatch.setattr(baseline,'TestChannel',NoNativeChannel)
    monkeypatch.setattr(baseline,'run_unit',stop)


def test_locality_review_controlled_package_loss_after_plan_stays_local(tmp_path,monkeypatch):
    import importlib.metadata
    import skill_baseline_evidence as evidence
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][1]['environment_profile']['execution_mode']=evidence.CONTROLLED_PYTEST
    put(root,baseline.POLICY,json.dumps(p))
    original_plan=evidence.plan;distribution=importlib.metadata.distribution;captured=[]
    def plan_then_lose(*args,**kwargs):
        result=original_plan(*args,**kwargs)
        assert all(g['input_contract']['complete'] for g in result['physical_groups'].values())
        def unavailable(name):
            if name=='colorama':raise importlib.metadata.PackageNotFoundError(name)
            return distribution(name)
        monkeypatch.setattr(importlib.metadata,'distribution',unavailable)
        return result
    def execute_without_native(jobs,worker,completed,**kwargs):
        for job in jobs:completed(job,worker(job,0))
        return {'elapsed_seconds':0,'peak_active_units':0,'authorizes':[]}
    monkeypatch.setattr(evidence,'plan',plan_then_lose)
    monkeypatch.setattr(scheduler,'execute',execute_without_native)
    _locality_review_no_native_boundary(monkeypatch,captured)
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],
        ['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta'],'logs/package-loss')
    state=baseline.read_json(root/result['run'])
    assert [c['selectors'] for c in captured]==[['tests/test_feature.py::test_alpha']]
    assert state['metrics']['process_starts']==0 and state['attempts']==[]
    for oid,item in state['claims'].items():
        if state['plan']['obligations'][oid]['selector'].endswith('test_beta'):
            assert item['evidence_state']=='unavailable' and item['cause']=='environment'
            assert 'distribution-unavailable:colorama' in item['reasons'] and item['references']


def test_locality_review_scope_conflict_retains_concrete_unavailability(tmp_path):
    import skill_baseline_evidence as evidence
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    p['catalog']['targets'][1]['environment_profile']['distributions'].append('jmy-review-absent')
    put(root,baseline.POLICY,json.dumps(p))
    selector='tests/test_feature.py::test_beta'
    plan=evidence.plan(baseline,root,['quick-dev','vdd'])
    expected={oid:evidence.unavailable_claim(baseline,o) for oid,o in plan['obligations'].items()
        if o['selector']==selector}
    with scheduler.budget_lease(baseline,root,frozen._scope_lease_key(baseline,selector),'logs/other-owner'):
        result=frozen.regression_run(baseline,root,['quick-dev','vdd'],
            ['tests/test_feature.py::test_alpha',selector],'logs/scope-conflict')
        state=baseline.read_json(root/result['run'])
        assert state['metrics']['process_starts']==0 and state['attempts']==[]
        for oid,prior in expected.items():
            actual=state['claims'][oid]
            assert actual['evidence_state']=='unavailable'
            for key in ['origin','cause','references','next_action','affected_obligations']:
                assert actual[key]==prior[key]
            assert set(actual['reasons'])==set(prior['reasons'])|{'overlapping-scope-owner-held'}
        assert result['status']=='partial' and result['measurement'] is None


def test_locality_review_real_late_filter_authenticates_surviving_attempt(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    p=baseline.read_json(root/baseline.POLICY)
    beta=p['catalog']['targets'][1]
    beta['dependency_contract']['data']=['declared/late.json']
    put(root,baseline.POLICY,json.dumps(p));put(root,'declared/late.json','present-at-plan')
    # This isolated source hook controls deletion only. The real scheduler,
    # TestChannel, run_unit, collector and proof consumers remain active.
    scheduler=root/'scripts/skill_baseline_scheduler.py'
    scheduler.write_text(scheduler.read_text(encoding='utf-8')+'''
_locality_real_execute=execute
def execute(jobs,*args,**kwargs):
    assert len(jobs)==1 and len(jobs[0]['groups'])==2
    Path('declared/late.json').unlink()
    return _locality_real_execute(jobs,*args,**kwargs)
''',encoding='utf-8')
    result=invoke(root,'run','--out','logs/late-real','--target','tests/test_feature.py::test_alpha',
        '--target','tests/test_feature.py::test_beta')
    assert result.returncode==1,result.stdout+result.stderr
    state=baseline.read_json(root/'logs/late-real/run.json')
    assert len(state['attempts'])==1 and state['metrics']['process_starts']==1
    assert state['metrics']['collected_nodes']==2 and state['metrics']['phase_events']==6
    original=evidence.verify_attempt(baseline,root,state['attempts'][0])
    assert original['binding']['selectors']==['tests/test_feature.py::test_alpha']
    assert original['binding']['group_contract_sha256']==baseline.digest(baseline.wire(original['groups']))
    assert all(g['selector'].endswith('test_alpha') for g in original['groups'].values())
    exit_=baseline.read_json(root/original['artifacts']['exit.json']['path'])
    assert exit_['exit_code']==0 and exit_['cleanup']=='confirmed' and exit_['reader_complete'] is True
    for key in original['budget_keys'].values():
        bank=frozen._bank_path(baseline,root,key);value=baseline.read_json(bank)
        assert value['spent']>0 and value['failures']==0 and 'active_attempt' not in value
        assert bank.read_bytes()==(root/original['artifacts']['budget-end.json']['path']).read_bytes()
    enrolled=evidence.read_candidate(baseline,root,state['candidate_ref'])
    beta_key=evidence.budget_keys(baseline,enrolled,[beta['selector']],baseline.platform_key())[beta['selector']]
    assert not frozen._bank_path(baseline,root,beta_key).exists()
    assert frozen._lineage(baseline,root,beta['target_id'])['attempts']==[]
    for oid,item in state['claims'].items():
        unavailable=state['plan']['obligations'][oid]['selector']==beta['selector']
        assert item['evidence_state']==('unavailable' if unavailable else 'passed')
        assert item['origin']==('none' if unavailable else 'fresh')
    assert not (root/'logs/late-real/measurement.json').exists()
    assert not (root/'logs/boot').exists()


@pytest.fixture(scope='session')
def legacy_success_original(tmp_path_factory,request):
    """One genuine v2 self-test original, shared by both review test modules."""
    cached=getattr(request.config,'_legacy_success_original',None)
    if cached is not None:return cached
    if getattr(request.config,'_legacy_success_original_started',False):
        pytest.fail('The one genuine original generation already started; retain it and never launch another')
    import os
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path_factory.mktemp('legacy-original')/'repo',bootstrap=False)
    selector='tests/test_feature.py::test_alpha'
    put(root,'tests/test_feature.py','def test_alpha():'+chr(10)+'    assert 2 + 2 == 4'+chr(10))
    put(root,'tests/extra_collector_rule.py','RULE = 1'+chr(10))
    policy=baseline.read_json(root/baseline.POLICY);row=policy['catalog']['targets'][0]
    policy['catalog']['targets']=[row]
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[],'deduplicate_targets':[selector],'independent_targets':[]}
    row['dependency_contract']['collector_rules']=['scripts/skill_case_collector.py','tests/extra_collector_rule.py']
    row['dependency_contract']['namespace_roots']=[{'path':'tests','recursive':False,'kind':'python'}]
    row['environment_profile']['import_search_path']=['scripts','.']
    put(root,baseline.POLICY,json.dumps(policy))
    # Use the unmodified source-owned startup observer, including path context.
    with pytest.MonkeyPatch.context() as environment:
        environment.delenv('PYTEST_ADDOPTS',raising=False);environment.delenv('PYTEST_PLUGINS',raising=False)
        enrolled=baseline.candidate(root,['quick-dev','vdd'])
        request.config._legacy_success_original_started=str(root)
        produced=frozen.run(baseline,root,enrolled,'logs/legacy-original',workers=1,frozen_targets=[selector])
        assert produced['status']=='frozen-measured-only'
    session=evidence.read_session(baseline,root,produced['session'])
    assert len(session['events'])==len(session['physical_groups'])==1
    reference=evidence.legacy_successes(baseline,root,selector)[0]
    original=evidence.verify_attempt(baseline,root,reference)
    raw_exit=baseline.read_json(root/original['artifacts']['exit.json']['path'])
    report=baseline.read_json(root/original['artifacts']['case-report.json']['path'])
    key=evidence.budget_keys(baseline,enrolled,{selector},baseline.platform_key())[selector]
    bank=frozen._bank_path(baseline,root,key)
    assert raw_exit['exit_code']==0 and raw_exit['cleanup']=='confirmed' and raw_exit['reader_complete'] is True
    assert len(report['selected'])==1 and len(report['events'])==3
    assert baseline.read_json(bank)['failures']==0 and 'active_attempt' not in baseline.read_json(bank)
    facts={'schema':'toolchain.isolated-legacy-success-fixture.v1','root':str(root),
        'session':produced['session'],'reference':reference,'physical_native_starts':1,
        'bootstrap_native_starts':0,'nodes':1,'phases':3,'raw_exit':raw_exit,
        'artifacts':original['artifacts'],'actual_bank':baseline.read_json(bank),
        'bank_key':key,'meaning':'Genuine new isolated self-test original; no production/history recovery or native result fabrication.','authorizes':[]}
    manifest=root/'logs/legacy-original-fixture.json';manifest.write_bytes(baseline.wire(facts))
    cached={'root':root,'selector':selector,'reference':reference,'original':original,
        'bank_key':key,'manifest':manifest,'facts':facts}
    request.config._legacy_success_original=cached
    return cached


def test_legacy_normal_run_auto_discovers_original_without_dispatch(legacy_success_original,tmp_path,monkeypatch,record_property):
    import shutil
    import skill_baseline_evidence as evidence
    from skill_baseline_scheduler import budget_lease
    fixture=legacy_success_original;root=fixture['root'];selector=fixture['selector']
    monkeypatch.delenv('PYTEST_ADDOPTS',raising=False);monkeypatch.delenv('PYTEST_PLUGINS',raising=False)
    record_property('legacy_original_manifest',str(fixture['manifest']))
    record_property('legacy_original_manifest_sha256',baseline.digest(fixture['manifest'].read_bytes()))
    banks={p:p.read_bytes() for p in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    # ADR-0041: a bound Skill document changes the aggregate candidate while
    # remaining outside this source-audited target's actual read closure.
    old=fixture['original']['legacy_session'];document=baseline.SKILLS['quick-dev']+'/SKILL.md'
    row=next(row for row in baseline.read_json(root/baseline.POLICY)['catalog']['targets'] if row['selector']==selector)
    assert document in baseline.validation_identity(old['candidate']['skills']['quick-dev'])['files']
    assert document not in evidence._target_files(baseline,root,row)
    source=root/document;source.write_text(source.read_text(encoding='utf-8')+chr(10)+'Unrelated bounded documentation revision.'+chr(10),encoding='utf-8')
    changed=baseline.digest(baseline.wire(baseline.candidate(root,['quick-dev','vdd'])))
    assert changed!=old['candidate_sha256']
    record_property('legacy_original_candidate_sha256',old['candidate_sha256'])
    record_property('current_candidate_sha256',changed)
    record_property('unrelated_changed_path',document)
    def no_native(*args,**kwargs):raise AssertionError('A genuine accepted legacy original must skip native dispatch')
    monkeypatch.setattr(baseline,'run_unit',no_native)
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector],
        'logs/automatic-reuse',workers=1,batch=False)
    assert result['status']=='ready'
    run=baseline.read_json(root/'logs/automatic-reuse/run.json')
    assert run['candidate_ref']['candidate_sha256']==changed and changed!=old['candidate_sha256']
    assert run['attempts']==[] and run['metrics']['process_starts']==0
    assert len(run['claims'])==2 and all(c['origin']=='reused' and c['evidence_state']=='passed' for c in run['claims'].values())
    assert not list((root/'logs/automatic-reuse').rglob('request.json'))
    assert {p:p.read_bytes() for p in banks}==banks
    plan=run['plan'];obligation=next(iter(plan['obligations'].values()));claim=run['claims'][obligation['obligation_id']]
    with budget_lease(baseline,root,fixture['bank_key'],root/'logs/held-control'):
        with pytest.raises(ValueError,match='legacy-success-original-owner-held'):
            frozen.verify_lineage_claim(baseline,root,obligation,claim,live=True)
    copied=tmp_path/'failed-bank-copy';shutil.copytree(root,copied)
    bank=frozen._bank_path(baseline,copied,fixture['bank_key']);value=baseline.read_json(bank);value['failures']=1;bank.write_bytes(baseline.wire(value))
    with pytest.raises(ValueError,match='legacy-success-budget-changed-or-unsettled'):
        frozen.verify_lineage_claim(baseline,copied,obligation,claim,live=True)
    assert {p:p.read_bytes() for p in banks}==banks


@pytest.mark.parametrize('defect',['unknown-outcome','corrupt-later','too-many'])
def test_legacy_selected_unit_authenticates_complete_bounded_history(legacy_success_original,defect):
    from copy import deepcopy
    import skill_baseline_evidence as evidence
    fixture=legacy_success_original;root=fixture['root'];reference=fixture['reference']
    session=evidence.read_session(baseline,root,reference['path']);key=reference['unit']
    record=deepcopy(session['units'][key]['attempts'][0])
    if defect=='unknown-outcome':record['outcome']='unknown'
    else:
        record['binding']=evidence.binding(baseline,session,fixture['original']['legacy_snapshot'],key,1)
        record['nonce']='c'*48
    session['units'][key]['attempts'].append(record)
    if defect=='too-many':session['units'][key]['attempts']*=2
    session['units'][key]['state']='passed';evidence.synchronize(session)
    file=root/('logs/control-history-'+defect+'.json');evidence.write_session(baseline,root,file,session)
    changed=dict(reference,path=file.relative_to(root).as_posix(),sha256=baseline.digest(file.read_bytes()))
    with pytest.raises(ValueError,match='legacy-success-original-history-shape|legacy-success-binding|frozen-attempt-unconfirmed'):
        evidence.verify_attempt(baseline,root,changed)
    assert evidence.verify_attempt(baseline,root,reference)['outcome']=='passed'


def test_legacy_discovery_error_blocks_only_affected_target(legacy_success_original,tmp_path,monkeypatch):
    from copy import deepcopy
    import shutil
    import skill_baseline_evidence as evidence
    import skill_baseline_catalog as catalog
    fixture=legacy_success_original;root=tmp_path/'late-origin-error';shutil.copytree(fixture['root'],root)
    monkeypatch.delenv('PYTEST_ADDOPTS',raising=False);monkeypatch.delenv('PYTEST_PLUGINS',raising=False)
    selector='isolated/test_other.py::test_other';put(root,'isolated/test_other.py','def test_other(): assert True'+chr(10))
    policy=baseline.read_json(root/baseline.POLICY);row=deepcopy(policy['catalog']['targets'][0]);row.update(selector=selector,target_id=catalog.target_id(selector))
    row['dependency_contract']['namespace_roots']=[{'path':'isolated','recursive':False,'kind':'python'}]
    for consumer in row['consumers']:
        consumer.update(obligation_id=catalog.obligation_id(row['target_id'],consumer['consumer']),legacy_index=1,legacy_key=consumer['consumer']+':1')
    policy['catalog']['targets'].append(row);put(root,baseline.POLICY,json.dumps(policy))
    original_discovery=evidence.legacy_successes
    refusal='legacy-original-missing:logs/selected-missing-candidate.json'
    def discover(api,repository,target):
        if target==selector:raise ValueError(refusal)
        return original_discovery(api,repository,target)
    monkeypatch.setattr(evidence,'legacy_successes',discover)
    def no_native(*args,**kwargs):raise AssertionError('A related original error must not reset into fresh dispatch')
    monkeypatch.setattr(baseline,'run_unit',no_native)
    frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector,fixture['selector']],
        'logs/local-origin-control',workers=1,batch=False)
    run=baseline.read_json(root/'logs/local-origin-control/run.json')
    affected=[oid for oid,o in run['plan']['obligations'].items() if o['selector']==selector]
    independent=[oid for oid,o in run['plan']['obligations'].items() if o['selector']==fixture['selector']]
    assert all(run['claims'][oid]['evidence_state']=='incomplete' and refusal in run['claims'][oid]['reasons'] for oid in affected)
    assert all(run['claims'][oid]['evidence_state']=='passed' and run['claims'][oid]['origin']=='reused' for oid in independent)
    assert run['attempts']==[] and run['metrics']['process_starts']==0
    assert not list((root/'logs/local-origin-control').rglob('request.json'))


@pytest.mark.parametrize('mode',['default','fresh','resume','failure','active'])
def test_fresh_baseline_skips_only_prior_success_and_preserves_resume_guards(legacy_success_original,tmp_path,monkeypatch,mode):
    from copy import deepcopy
    import shutil
    from skill_baseline_native_bridge import PrelaunchBlocked
    fixture=legacy_success_original;root=tmp_path/'mode-repo';shutil.copytree(fixture['root'],root)
    selector=fixture['selector'];monkeypatch.delenv('PYTEST_ADDOPTS',raising=False);monkeypatch.delenv('PYTEST_PLUGINS',raising=False)
    bank=frozen._bank_path(baseline,root,fixture['bank_key']);before=bank.read_bytes();calls=[]
    if mode in {'failure','active'}:
        value=baseline.read_json(bank)
        if mode=='failure':value['failures']=1
        else:
            original=fixture['original'];start=baseline.read_json(root/original['artifacts']['budget-start.json']['path'])
            value['active_attempt']=deepcopy(start['active_attempt'])
        bank.write_bytes(baseline.wire(value));before=bank.read_bytes()
    def dispatch(*args,**kwargs):
        calls.append(kwargs.get('frozen',{}));raise PrelaunchBlocked('Controlled prelaunch dispatch witness; no native starts')
    monkeypatch.setattr(baseline,'run_unit',dispatch)
    out='logs/mode-control'
    frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector],out,workers=1,batch=False,fresh_baseline=mode!='default')
    run=baseline.read_json(root/out/'run.json')
    if mode=='default':
        assert calls==[] and not run['fresh_baseline']
        assert len(run['claims'])==2 and all(c['origin']=='reused' and c['evidence_state']=='passed' for c in run['claims'].values())
    elif mode in {'failure','active'}:
        assert calls==[] and run['fresh_baseline']
        assert all(c['evidence_state']!='passed' for c in run['claims'].values())
    else:
        assert len(calls)==1 and run['fresh_baseline']
        assert all(c['evidence_state']!='passed' for c in run['claims'].values())
        if mode=='resume':
            frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector],'logs/mode-resumed',
                resume_from=out+'/run.json',workers=1,batch=False)
            resumed=baseline.read_json(root/'logs/mode-resumed/run.json')
            assert resumed['fresh_baseline'] and resumed['parent']['path']==out+'/run.json'
            assert len(calls)==2 and all(c['evidence_state']!='passed' for c in resumed['claims'].values())
            assert resumed['attempts']==[] and resumed['process_owner']['processes_started']==0
    assert run['attempts']==[] and run['process_owner']['processes_started']==0
    assert not list((root/out).rglob('request.json'))
    assert bank.read_bytes()==before


# ADR-0041: an explicitly authorized verification cycle owns new bounded cost.
def test_new_cycle_real_execution_preserves_old_history_and_resume(tmp_path):
    import skill_baseline_evidence as evidence
    from skill_baseline_scheduler import budget_lease
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    selector='tests/test_feature.py::test_alpha'
    enrolled=baseline.candidate(root,['quick-dev','vdd'])
    row=next(r for r in baseline.read_json(root/baseline.POLICY)['catalog']['targets'] if r['selector']==selector)
    tid=row['target_id'];key=evidence.budget_keys(baseline,enrolled,[selector],baseline.platform_key())[selector]
    old_bank=frozen._bank_path(baseline,root,key);put(root,old_bank.relative_to(root).as_posix(),json.dumps({'spent':1800.25,'failures':2}))
    old_lineage=frozen._lineage_path(baseline,root,tid)
    put(root,old_lineage.relative_to(root).as_posix(),json.dumps({'schema':'toolchain.skill-regression-lineage.v1','target_id':tid,'banks':[key],'primary_bank':key,'attempts':[],'selectors':[selector],'authorizes':[]}))
    preserved={p:p.read_bytes() for p in [old_bank,old_lineage]}
    args=['--target',selector,'--workers','3']
    result=invoke(root,'run','--new-cycle','isolated-current','--out','logs/cycle',*args)
    assert result.returncode==0,result.stdout+result.stderr
    state=baseline.read_json(root/'logs/cycle/run.json')
    assert state['verification_cycle']['id']=='isolated-current' and state['fresh_baseline']
    assert state['metrics']['process_starts']==1 and len(state['attempts'])==1
    original=evidence.verify_attempt(baseline,root,state['attempts'][0])
    assert all(c['evidence_state']=='passed' and c['origin']=='fresh' for c in state['claims'].values())
    raw=baseline.read_json(root/original['artifacts']['exit.json']['path'])
    assert raw['exit_code']==0 and raw['cleanup']=='confirmed' and raw['reader_complete'] is True
    for bank_key in original['budget_keys'].values():
        assert bank_key!=key and bank_key.startswith('cycle-')
        actual=baseline.read_json(frozen._bank_path(baseline,root,bank_key))
        assert actual['spent']>0 and actual['failures']==0 and 'active_attempt' not in actual
    assert {p:p.read_bytes() for p in preserved}==preserved
    status=invoke(root,'status','--run','logs/cycle/run.json')
    assert status.returncode==0,status.stdout+status.stderr
    resumed=invoke(root,'resume','--resume-from','logs/cycle/run.json','--out','logs/resumed',*args)
    assert resumed.returncode==0,resumed.stdout+resumed.stderr
    latest=baseline.read_json(root/'logs/resumed/run.json')
    assert latest['verification_cycle']==state['verification_cycle'] and latest['metrics']['process_starts']==0
    assert all(c['evidence_state']=='passed' and c['origin']=='reused' for c in latest['claims'].values())
    held=invoke(root,'run','--new-cycle','isolated-current','--out','logs/duplicate',*args)
    assert held.returncode!=0 and 'regression-cycle-already-exists' in held.stdout+held.stderr
    with budget_lease(baseline,root,frozen._scope_lease_key(baseline,selector),'logs/actual-owner'):
        conflict=invoke(root,'run','--new-cycle','scope-conflict','--out','logs/held',*args)
    assert conflict.returncode==1,conflict.stdout+conflict.stderr
    blocked=baseline.read_json(root/'logs/held/run.json')
    assert blocked['attempts']==[] and all(c['evidence_state']!='passed' for c in blocked['claims'].values())
    assert {p:p.read_bytes() for p in preserved}==preserved


def test_new_cycle_remote_unknown_reservation_isolated_but_shared_resource_held(tmp_path):
    root=tmp_path/'current';owner=tmp_path/'previous';root.mkdir();owner.mkdir()
    bank=put(owner,'logs/workflow-unit-budgets/skill-baseline/old.json',json.dumps({'spent':1800.25,'failures':2,'active_attempt':{'out':'logs/old'}}))
    put(owner,'logs/old/request.json',json.dumps({'frozen':{'unit':'old:114','producer_root':str(owner)},'nonce':'old','run_id':'old','stage':'regression'}))
    retained=bank.read_bytes()
    manifest=put(root,'logs/skill-regression-cycles/control/manifest.json',json.dumps({'schema':'toolchain.skill-verification-cycle.v1','id':'control','root':str(root),'historical_owner_roots':[str(owner)]}))
    cycle={'id':'control','manifest':frozen._reference(baseline,root,manifest)}
    frozen._cycle_resource_guard(baseline,root,cycle,'tests/test_independent.py')
    resource='shared-service:fixture'
    lease=put(owner,'logs/workflow-unit-budgets/skill-baseline/.leases/resource-'+baseline.digest(baseline.wire(resource))+'.json','{}')
    with pytest.raises(ValueError,match='regression-cycle-shared-resource-owner-held'):
        frozen._cycle_resource_guard(baseline,root,cycle,'tests/test_independent.py',[resource])
    assert lease.exists() and bank.read_bytes()==retained


@pytest.mark.skipif(sys.platform!='win32',reason='Windows ordinary-path geometry')
def test_winerror206_native_owned_scratch_is_short_bound_and_cleaned(tmp_path):
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    put(root,'tests/test_feature.py',"import os\nfrom pathlib import Path\ndef test_alpha(tmp_path):\n    nested=tmp_path/'repository/logs/measurement/quick-dev/0/scratch/first-target'\n    nested.mkdir(parents=True)\n    nested.joinpath('proof.txt').write_text('actual nested path',encoding='utf-8')\n    assert os.environ['TMP']==os.environ['TEMP']==os.environ['TMPDIR']\n    assert tmp_path.is_relative_to(Path(os.environ['TMP']))\n")
    out='logs/'+('long-record-'*4)+'/'+'a'*48
    result=invoke(root,'run','--out',out,'--target','tests/test_feature.py::test_alpha','--workers','1')
    assert result.returncode==0,result.stdout+result.stderr
    state=baseline.read_json(root/out/'run.json')
    assert len(state['attempts'])==state['metrics']['process_starts']==1
    original=evidence.verify_attempt(baseline,root,state['attempts'][0])
    binding=original['binding'];owned=binding['owned_scratch'];scratch=Path(owned['path'])
    assert len(str(scratch))<80 and not scratch.is_relative_to(root)
    argv=baseline.read_json(root/original['artifacts']['argv.json']['path'])
    assert argv[argv.index('--basetemp')+1]==str(scratch)
    assert all(c['evidence_state']=='passed' and c['origin']=='fresh' for c in state['claims'].values())
    unit=(root/state['attempts'][0]['path']).parent
    cleanup=baseline.read_json(unit/'scratch-cleanup.json')
    assert cleanup['state']=='removed' and cleanup['owned_scratch']==owned
    assert not Path(owned['owner_root']).exists()
    assert baseline.read_json(unit/'exit.json')['cleanup']=='confirmed'


@pytest.mark.skipif(sys.platform!='win32',reason='Windows owned short temp')
@pytest.mark.parametrize('outcome',['passed','failed','unknown'])
def test_winerror206_owned_scratch_unique_isolated_and_retained(tmp_path,outcome,record_property):
    from contextlib import ExitStack
    import skill_baseline_evidence as evidence
    root=tmp_path/'repo';root.mkdir();records=[]
    with ExitStack() as owners:
        for index in range(2):
            directory=root/'logs'/str(index)
            binding={'producer_root':str(root)}
            scratch=owners.enter_context(frozen.owned_native_scratch(baseline,root,directory,binding))
            scratch.mkdir();scratch.joinpath('private.txt').write_text('private fixture',encoding='utf-8')
            directory.mkdir(parents=True)
            records.append((directory,binding,scratch))
        first,second=records
        assert first[2]!=second[2] and first[2].parent!=second[2].parent
        assert baseline._inside(str(first[2]/'private.txt'),root,first[2])
        assert not baseline._inside(str(second[2]/'private.txt'),root,first[2])
        for directory,binding,scratch in records:
            assert evidence.native_scratch(binding,directory)==scratch
            if outcome!='unknown':
                baseline.atomic(directory/'exit.json',{'exit_code':int(outcome=='failed'),'cleanup':'confirmed','reader_complete':True,'timeout':None})
                baseline.atomic(directory/'budget-end.json',{'spent':1,'failures':int(outcome=='failed')})
            record_property('owned_'+directory.name,binding['owned_scratch']['owner_root'])
    for directory,binding,scratch in records:
        cleanup=baseline.read_json(directory/'scratch-cleanup.json')
        assert cleanup['state']==('removed' if outcome=='passed' else 'retained')
        assert Path(binding['owned_scratch']['owner_root']).exists()==(outcome!='passed')
    # Old sealed bindings retain their exact previous --basetemp spelling.
    assert evidence.native_scratch({'producer_root':str(root)},root/'logs/old')==root/'logs/old/scratch'


@pytest.mark.skipif(sys.platform!='win32',reason='Windows owned short temp')
def test_winerror206_owned_scratch_refuses_changed_owner_before_deletion(tmp_path,record_property):
    root=tmp_path/'repo';root.mkdir();directory=root/'logs/unit';binding={'producer_root':str(root)}
    with frozen.owned_native_scratch(baseline,root,directory,binding) as scratch:
        scratch.mkdir();scratch.joinpath('retained.txt').write_text('retained fixture',encoding='utf-8')
        directory.mkdir(parents=True)
        baseline.atomic(directory/'exit.json',{'exit_code':0,'cleanup':'confirmed','reader_complete':True,'timeout':None})
        baseline.atomic(directory/'budget-end.json',{'spent':1,'failures':0})
        owner=Path(binding['owned_scratch']['owner_root'])
        baseline.atomic(owner/'owner.json',{'changed':True},replace=True)
        record_property('retained_owner',str(owner))
    assert scratch.joinpath('retained.txt').read_text(encoding='utf-8')=='retained fixture'
    cleanup=baseline.read_json(directory/'scratch-cleanup.json')
    assert cleanup['state']=='retained-cleanup-refused'
    assert 'regression-owned-scratch-owner-changed' in cleanup['error']['message']


@pytest.mark.skipif(sys.platform!='win32',reason='Windows owned short temp')
@pytest.mark.parametrize('fault',['owner-changed','remove-oserror'])
def test_winerror206_scratch_cleanup_fault_keeps_independent_job_eligible(tmp_path,monkeypatch,fault):
    from skill_baseline_scheduler import execute
    root=tmp_path/'repo';root.mkdir();finished=[];first_owner=[]
    remove=baseline._remove_owned_scratch_tree
    def controlled_remove(owner,scratch):
        if fault=='remove-oserror' and owner in first_owner:raise OSError('Controlled disposable-tree cleanup refusal')
        return remove(owner,scratch)
    monkeypatch.setattr(baseline,'_remove_owned_scratch_tree',controlled_remove)
    jobs=[{'unit':name,'target':name,'budget_key':name,'order':index} for index,name in enumerate(['affected','independent'])]
    def worker(job,slot):
        directory=root/'logs'/job['unit'];binding={'producer_root':str(root)}
        with frozen.owned_native_scratch(baseline,root,directory,binding) as scratch:
            scratch.mkdir();scratch.joinpath('retained.txt').write_text('control fixture',encoding='utf-8')
            directory.mkdir(parents=True)
            baseline.atomic(directory/'exit.json',{'exit_code':0,'cleanup':'confirmed','reader_complete':True,'timeout':None})
            baseline.atomic(directory/'budget-end.json',{'spent':1,'failures':0})
            if job['unit']=='affected':
                first_owner.append(scratch.parent)
                if fault=='owner-changed':baseline.atomic(scratch.parent/'owner.json',{'changed':True},replace=True)
        return baseline.read_json(directory/'scratch-cleanup.json')
    execute(jobs,worker,lambda job,result:finished.append((job['unit'],result)),workers=1,parallel_targets=[])
    assert [name for name,_ in finished]==['affected','independent']
    assert finished[0][1]['state']=='retained-cleanup-refused' and finished[0][1]['error']['type'] in {'ValueError','OSError'}
    assert finished[1][1]['state']=='removed'
    assert first_owner[0].joinpath('t/retained.txt').exists()


# ADR-0041: typed run readers, not generic JSON, own full-catalog payloads.
def _large_observer_run(root,location,**changes):
    import skill_baseline_evidence as evidence
    value={'schema':evidence.RUN,'run_id':'typed-large','state':'running',
        'terminal_reason':None,'notifications':{'ready_event_id':'ready-one'},
        'plan':{'fixture_payload':'x'*(17*1024*1024)},**changes}
    return put(root,location,json.dumps(value))


@pytest.mark.parametrize('state',['running','terminal'])
@pytest.mark.parametrize('action',['pause','cancel'])
def test_observer_large_typed_run_status_control_and_ready_dedup(tmp_path,state,action):
    root=tmp_path/'repo';root.mkdir()
    file=_large_observer_run(root,'logs/current/run.json',state=state,terminal_reason='completed' if state=='terminal' else None)
    before=baseline.digest(file.read_bytes())
    status=frozen.regression_status(baseline,root,'logs/current/run.json')
    assert status['run_id']=='typed-large' and status['state']==state
    one=frozen.regression_observe(baseline,root,'logs/current/run.json','completion')
    two=frozen.regression_observe(baseline,root,'logs/current/run.json','periodic')
    assert one['ready_event_ids']==two['ready_event_ids']==['ready-one'] and two['checks']==2
    control=frozen.regression_control(baseline,root,'logs/current/run.json',action)
    assert control['status']==('already-terminal' if state=='terminal' else 'stopping')
    if state=='running':
        assert baseline.read_json(root/'logs/current/control.json')['action']==action
    else:assert not (root/'logs/current/control.json').exists()
    assert baseline.digest(file.read_bytes())==before
    with pytest.raises(ValueError,match='oversized-record'):baseline.read_json(file)


def test_observer_typed_run_bound_schema_and_logs_boundary(tmp_path):
    import skill_baseline_evidence as evidence
    root=tmp_path/'repo';root.mkdir();capacity=64*1024*1024
    file=put(root,'logs/bound/run.json',json.dumps({'schema':evidence.RUN,'run_id':'at-bound'}))
    with file.open('ab') as stream:stream.write(b' '*(capacity-file.stat().st_size))
    assert frozen.regression_status(baseline,root,'logs/bound/run.json')['run_id']=='at-bound'
    with pytest.raises(ValueError,match='oversized-record'):baseline.read_json(file)
    with file.open('ab') as stream:stream.write(b' ')
    with pytest.raises(ValueError,match='regression-run-oversized'):
        frozen.regression_status(baseline,root,'logs/bound/run.json')
    for name,value in [('schema',{'schema':'unrelated-record'}),('array',[])]:
        put(root,'logs/'+name+'/run.json',json.dumps(value))
        with pytest.raises(ValueError,match='regression-unknown-run-schema'):
            frozen.regression_status(baseline,root,'logs/'+name+'/run.json')
    put(root,'outside/run.json',json.dumps({'schema':evidence.RUN}))
    with pytest.raises(ValueError,match='regression-run-location'):
        frozen.regression_status(baseline,root,'outside/run.json')


def test_observer_resume_reads_large_raw_hash_bound_parent_before_output(tmp_path,monkeypatch):
    import skill_baseline_evidence as evidence
    root=tmp_path/'repo';root.mkdir()
    parent=_large_observer_run(root,'logs/parent/run.json',state='terminal',terminal_reason='partial',fresh_baseline=True,parent=None,run_id='large-parent')
    reference=frozen._reference(baseline,root,parent)
    _large_observer_run(root,'logs/previous/run.json',state='terminal',terminal_reason='partial',fresh_baseline=True,parent=reference)
    monkeypatch.setattr(evidence,'plan',lambda *args,**kwargs:{})
    monkeypatch.setattr(baseline,'candidate',lambda *args,**kwargs:{})
    monkeypatch.setattr(baseline,'current',lambda *args,**kwargs:None)
    path=baseline.path
    def stop_after_read(repository,location,*args,**kwargs):
        if location=='logs/not-created':raise ValueError('controlled-after-large-parent-read')
        return path(repository,location,*args,**kwargs)
    monkeypatch.setattr(baseline,'path',stop_after_read)
    # Route control stops before output creation, leases or native execution.
    with pytest.raises(ValueError,match='controlled-after-large-parent-read'):
        frozen.regression_run(baseline,root,['quick-dev'],['tests/never-executed.py'],'logs/not-created',resume_from='logs/previous/run.json')
    assert not (root/'logs/not-created').exists()
    with parent.open('ab') as stream:stream.write(b' ')
    with pytest.raises(ValueError,match='frozen-reference-changed'):
        frozen.regression_run(baseline,root,['quick-dev'],['tests/never-executed.py'],'logs/not-created',resume_from='logs/previous/run.json')
    assert not (root/'logs/not-created').exists()

    _large_observer_run(root,'logs/previous/run.json',state='terminal',terminal_reason='partial',fresh_baseline=True,parent='malformed-parent')
    with pytest.raises(ValueError,match='frozen-reference-shape'):
        frozen.regression_run(baseline,root,['quick-dev'],['tests/never-executed.py'],'logs/not-created',resume_from='logs/previous/run.json')
    assert not (root/'logs/not-created').exists()


@pytest.mark.parametrize('mode',['eligible','unknown-isolation','mixed-batch'])
def test_current_coordinator_routes_only_reviewed_independent_batches(tmp_path,monkeypatch,mode):
    """ADR-0041: selector priorities must reach the batch scheduler safely."""
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    policy=baseline.read_json(root/baseline.POLICY)
    alpha,beta=[row['selector'] for row in policy['catalog']['targets']]
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[alpha,beta],'independent_targets':[beta]}
    if mode=='unknown-isolation':
        policy['catalog']['targets'][1]['isolation']['state_completeness']='unknown'
    put(root,baseline.POLICY,json.dumps(policy))
    captured={}
    def capture(jobs,worker,completed,**kwargs):
        captured.update(jobs=jobs,**kwargs)
        return {'elapsed_seconds':0,'peak_active_units':0,'authorizes':[]}
    monkeypatch.setattr(scheduler,'execute',capture)
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],[alpha,beta],
        'logs/priority',batch=mode=='mixed-batch',fresh_baseline=True)
    jobs=captured['jobs']
    expected=[j['target'] for j in jobs if j['parallel'] and j['selectors']==[beta]]
    assert captured['independent_targets']==expected
    assert bool(expected)==(mode=='eligible')
    assert set(captured['independent_targets'])<=set(captured['parallel_targets'])
    state=baseline.read_json(root/result['run'])
    assert state['attempts']==[] and state['metrics']['process_starts']==0


def test_new_cycle_separate_consumer_executions_keep_finite_own_budgets(tmp_path,monkeypatch):
    """ADR-0041: distinct mandatory executions are not retries of one another."""
    import skill_baseline_evidence as evidence
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    policy=baseline.read_json(root/baseline.POLICY)
    row=policy['catalog']['targets'][0];selector=row['selector']
    row['dependency_contract']['status']='unknown'
    put(root,baseline.POLICY,json.dumps(policy))
    original_execute=scheduler.execute;captured=[]
    def seeded(jobs,*args,**kwargs):
        captured.extend(jobs)
        # Simulate retained finite costs in each independently required unit.
        for job in jobs:
            for key in job['budget_keys']:
                baseline.atomic(frozen._bank_path(baseline,root,key),{'spent':1245,'failures':0},replace=True)
        return original_execute(jobs,*args,**kwargs)
    monkeypatch.setattr(scheduler,'execute',seeded)
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector],
        'logs/consumer-budget',new_cycle='consumer-budget',batch=False,workers=1)
    assert len(captured)==2 and len({j['budget_key'] for j in captured})==2
    assert result['status']=='ready'
    state=baseline.read_json(root/result['run'])
    assert len(state['attempts'])==2 and all(c['evidence_state']=='passed' for c in state['claims'].values())
    for reference in state['attempts']:
        attempt=evidence.verify_attempt(baseline,root,reference)
        start=baseline.read_json(root/attempt['artifacts']['budget-start.json']['path'])
        end=baseline.read_json(root/attempt['artifacts']['budget-end.json']['path'])
        assert start['prior']=={'spent':1245,'failures':0}
        assert 1245<end['spent']<1800 and end['failures']==0
    monkeypatch.setattr(scheduler,'execute',original_execute)
    resumed=frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector],
        'logs/consumer-resumed',resume_from=result['run'],batch=False,workers=1)
    latest=baseline.read_json(root/resumed['run'])
    # Unknown dependency closure still forbids reuse, even inside this cycle.
    assert resumed['status']=='ready' and len(latest['attempts'])==2
    assert all(c['origin']=='fresh' for c in latest['claims'].values())
    previous_ends={next(iter(evidence.verify_attempt(baseline,root,r)['budget_keys'].values())):
        baseline.read_json(root/evidence.verify_attempt(baseline,root,r)['artifacts']['budget-end.json']['path'])
        for r in state['attempts']}
    for reference in latest['attempts']:
        attempt=evidence.verify_attempt(baseline,root,reference)
        key=next(iter(attempt['budget_keys'].values()))
        assert baseline.read_json(root/attempt['artifacts']['budget-start.json']['path'])['prior']==previous_ends[key]


@pytest.mark.parametrize('candidate',['original','changed'])
def test_consumer_scope_retains_own_attempts_failures_and_costs_across_candidate_changes(monkeypatch,candidate):
    """ADR-0041: sibling execution cannot spend or reset an unresolved unit."""
    import skill_baseline_evidence as evidence
    tid='target';members=['quick'];originals={};rows=[]
    for index,(consumer,state,bank) in enumerate([
            ('quick','passed','q'),('vdd','passed','v'),('quick','failed','q'),
            ('vdd','passed','v'),('quick','passed','q')]):
        identity=str(index);gid='group-'+consumer
        rows.append({'attempt_id':identity,'reference':identity,'state':state})
        originals[identity]={'binding':{'attempt_id':identity,'candidate_sha256':'original'},
            'groups':{gid:{'row':{'target_id':tid},'members':[consumer],'group_id':gid}},
            'projections':{gid:{'evidence_state':state}},'budget_keys':{gid:bank}}
    monkeypatch.setattr(evidence,'verify_attempt',lambda api,root,reference:originals[reference])
    monkeypatch.setattr(evidence,'group_inputs_stable',lambda *args:True)
    monkeypatch.setattr(frozen,'_reviewed_prefix',lambda *args:0)
    selected,banks,bad=frozen._logical_scope(baseline,Path('.'),
        {'target_id':tid,'attempts':rows},candidate,members=members)
    assert [r['attempt_id'] for r in selected]==['0','2','4']
    assert len(selected)==frozen.MAX_ATTEMPTS and banks=={'q'} and bad==2
    # A later equivalence merge must inherit all overlapping original banks.
    _,merged_banks,_=frozen._logical_scope(baseline,Path('.'),
        {'target_id':tid,'attempts':rows},'original',members=['quick','vdd'])
    assert merged_banks=={'q','v'}


def test_cycle_budget_binding_preserves_old_manifest_semantics():
    cycle={'id':'old','manifest':{'path':'logs/old/manifest.json','sha256':'original'}}
    expected='cycle-'+baseline.digest(baseline.wire({'cycle':cycle['id'],
        'manifest':cycle['manifest'],'selector':'tests/test_one.py'}))
    assert frozen._cycle_bank_key(baseline,cycle,'tests/test_one.py',{'members':['q']})==expected
    assert frozen._cycle_bank_key(baseline,cycle,'tests/test_one.py',{'members':['v']})==expected
    current={**cycle,'budget_unit':'obligation-group.v1'}
    assert frozen._cycle_bank_key(baseline,current,'tests/test_one.py',{'members':['q']})!=expected
    assert frozen._cycle_bank_key(baseline,current,'tests/test_one.py',{'members':['q']})!=frozen._cycle_bank_key(
        baseline,current,'tests/test_one.py',{'members':['v']})
    assert frozen._cycle_bank_key(baseline,current,'tests/test_one.py',{'members':['q','v']})==frozen._cycle_bank_key(
        baseline,current,'tests/test_one.py',{'members':['v','q']})


def test_new_cycle_disjoint_consumer_can_dispatch_while_sibling_native_bank_is_active(tmp_path,monkeypatch):
    """ADR-0041: a real sibling reservation is not this consumer's budget."""
    import time
    import skill_baseline_scheduler as scheduler
    import skill_baseline_evidence as evidence
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    policy=baseline.read_json(root/baseline.POLICY)
    row=policy['catalog']['targets'][0];selector=row['selector']
    row['dependency_contract']['status']='unknown'
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[selector],'independent_targets':[selector]}
    put(root,baseline.POLICY,json.dumps(policy))
    source=root/'tests/test_feature.py'
    source.write_text(source.read_text().replace('    assert value in {1,2}',
        "    from pathlib import Path\n    import time\n"
        "    gate=Path(__file__).resolve().parents[1]/'logs/consumer-gate'\n"
        "    gate.mkdir(parents=True,exist_ok=True)\n"
        "    if value==1:\n"
        "        try: (gate/'first').open('x').close()\n"
        "        except FileExistsError: (gate/'release').write_text('second native consumer')\n"
        "        else:\n"
        "            due=time.monotonic()+20\n"
        "            while not (gate/'release').exists() and time.monotonic()<due: time.sleep(.01)\n"
        "            assert (gate/'release').exists()\n"
        "    assert value in {1,2}"),encoding='utf-8')
    gate=root/'logs/consumer-gate';original=scheduler.execute
    def gated_execute(jobs,worker,completed,**kwargs):
        first=jobs[0]['unit']
        def gated_worker(job,slot):
            if job['unit']==first:return worker(job,slot)
            due=time.monotonic()+20
            while not (gate/'first').exists() and time.monotonic()<due:time.sleep(.01)
            assert (gate/'first').exists(),'first native child did not start'
            try:return worker(job,slot)
            finally:(gate/'release').write_text('second dispatch completed',encoding='utf-8')
        return original(jobs,gated_worker,completed,**kwargs)
    monkeypatch.setattr(scheduler,'execute',gated_execute)
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],[selector],
        'logs/concurrent-consumers',new_cycle='concurrent-consumers',batch=False,workers=3)
    state=baseline.read_json(root/result['run'])
    assert result['status']=='ready',state['claims']
    assert state['metrics']['process_starts']==state['metrics']['observation_accounting']['authenticated_attempts']==2
    assert state['metrics']['peak_active_units']==2
    assert all(c['evidence_state']=='passed' and c['origin']=='fresh' for c in state['claims'].values())
    attempts=[evidence.verify_attempt(baseline,root,r) for r in state['attempts']]
    assert len({next(iter(a['budget_keys'].values())) for a in attempts})==2
    assert all(baseline.read_json(root/a['artifacts']['exit.json']['path'])['cleanup']=='confirmed' for a in attempts)


def test_new_cycle_own_active_bank_still_blocks_before_native_dispatch(tmp_path,monkeypatch):
    """ADR-0041: separate sibling costs do not waive own unknown ownership."""
    import skill_baseline_scheduler as scheduler
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    policy=baseline.read_json(root/baseline.POLICY);row=policy['catalog']['targets'][0]
    row['dependency_contract']['status']='unknown';put(root,baseline.POLICY,json.dumps(policy))
    original=scheduler.execute;seeded=[]
    def held(jobs,*args,**kwargs):
        for job in jobs:
            for key in job['budget_keys']:
                path=frozen._bank_path(baseline,root,key)
                baseline.atomic(path,{'spent':0,'failures':0,'active_attempt':{'out':'logs/unknown'}},replace=True)
                seeded.append(path)
        return original(jobs,*args,**kwargs)
    monkeypatch.setattr(scheduler,'execute',held)
    monkeypatch.setattr(baseline,'run_unit',lambda *a,**k:pytest.fail('own active bank cannot start native'))
    result=frozen.regression_run(baseline,root,['quick-dev','vdd'],[row['selector']],
        'logs/own-held',new_cycle='own-held',batch=False,workers=1)
    state=baseline.read_json(root/result['run'])
    assert result['status']=='partial' and state['attempts']==[] and state['metrics']['process_starts']==0
    assert all(c['reasons']==['regression-budget-unsettled-or-exhausted-before-dispatch'] for c in state['claims'].values())
    assert all(baseline.read_json(p)['active_attempt']=={'out':'logs/unknown'} for p in seeded)


@pytest.mark.skipif(sys.platform!='win32',reason='Real Windows extended-path association I/O')
def test_long_bank_link_reader_keeps_associated_history_visible(tmp_path):
    """ADR-0041: long physical spelling cannot discard an original bank link."""
    import skill_baseline_catalog as catalog
    from skill_baseline_native_bridge import scoped_bank_links
    root=tmp_path/('r'*max(1,280-len(str(tmp_path))))
    selector='tests/test_existing.py';tid=catalog.target_id(selector)
    record={'schema':'toolchain.skill-regression-bank-link.v1','selector':selector,
        'target_id':tid,'bank_key':'7'*64,'output':'logs/original','authorizes':[]}
    path=root/'logs/skill-regression-bank-links'/(tid+'.jsonl')
    assert len(str(path.parent))>260
    baseline.atomic(path,record)
    assert list(scoped_bank_links(baseline,root,selector,tid))==[record]
    baseline._cleanup_io_path(path,force=True).write_text('invalid-json\n',encoding='utf-8')
    with pytest.raises(ValueError,match='regression-related-original-failure-link-invalid'):
        list(scoped_bank_links(baseline,root,selector,tid))


def test_primary_measurement_publication_has_durable_backing_state(tmp_path,monkeypatch):
    """ADR-0041: a consumable measurement cannot precede its saved claims."""
    import skill_baseline_continuation as continuation
    root=orchestration_root(tmp_path/'repo')
    out=root/'logs/publish-state';observed=[]
    atomic=baseline.atomic
    def observe(path,value,*args,**kwargs):
        if Path(path)==out/'measurement.json':
            saved=baseline.read_json(out/'run.json')
            observed.append(saved['views'])
            assert saved['views']['primary']['state']=='ready', 'measurement preceded its durable primary state'
            assert saved['views']['component']['state']=='ready'
            assert saved['notifications']['ready_event_id']
        return atomic(path,value,*args,**kwargs)
    monkeypatch.setattr(baseline,'atomic',observe)
    result=continuation.regression_run(baseline,root,['quick-dev','vdd'],
        ['tests/test_feature.py::test_alpha','tests/test_feature.py::test_beta'],
        'logs/publish-state',workers=1)
    assert result['status']=='ready' and len(observed)==1


@pytest.fixture(scope='module')
def reviewed_materialization_source(tmp_path_factory):
    """ADR-0041: real two-consumer reuse of immutable external native proof."""
    from scripts.tests.test_skill_regression_orchestrator import external_target,TARGETS
    source,root,_=external_target(tmp_path_factory.mktemp('materialization'))
    history=baseline.read_json(source/baseline.policy(source)['bootstrap_history'])
    for row in history['skills'].values():
        ref=row['source_analysis'];raw=(source/ref['path']).read_bytes()
        assert baseline.digest(raw)==ref['sha256']
        destination=root/ref['path'];destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes(raw)
    before={p:p.read_bytes() for p in (source/'logs').rglob('*') if p.is_file()}
    result=invoke(root,'orchestrate-run','--mode','reuse','--workers','1','--new-cycle','consumer',
        '--out','logs/consumer','--evidence-root',str(source),
        *[a for t in TARGETS for a in ['--target',t]])
    assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr
    location='logs/consumer/orchestration-result.json';value=baseline.read_json(root/location)
    state=baseline.read_json(root/value['run'])
    assert state['metrics']['process_starts']==0 and len(state['claims'])==4
    record={'schema':'toolchain.regression-orchestration-review.v1','authorizes':[],
        'plan_id':value['plan_id'],'result_sha256':baseline.digest((root/location).read_bytes()),
        'git_head':value['git']['head'],'decision':'accept-candidate',
        'reviewer':{'kind':'llm','model':'controlled-fixture','run_reference':'fixture-only'},
        'rationale':'Exercise provenance validation; no production approval claimed.',
        'obligations':sorted(state['plan']['obligations'])}
    put(root,'logs/review.json',json.dumps(record))
    yield source,root,location,state,before
    assert all(p.read_bytes()==raw for p,raw in before.items())
    assert baseline.current(root) is None and not (root/baseline.COMPONENT_STORE).exists()


def test_reviewed_materialization_real_cli_external_proofs_and_admit_validation(
        reviewed_materialization_source,monkeypatch):
    source,root,location,state,before=reviewed_materialization_source
    result=invoke(root,'orchestrate-materialize','--result',location,'--review','logs/review.json',
                  '--out','logs/materialized-positive','--bootstrap')
    assert result.returncode==0,result.stdout+result.stderr
    response=json.loads(result.stdout);assert response['status']=='measured-only' and response['authorizes']==[]
    measurement=baseline.read_json(root/response['measurement'])
    assert set(measurement['units'])=={'quick-dev','vdd'}
    assert sum(map(len,measurement['units'].values()))==4
    assert all(c['historical_evidence_root']==str(source) for c in measurement['coverage']['claims'].values())
    assert baseline.current(root) is None
    calls=[]
    def intercept(*args,**kwargs):
        calls.append((args,kwargs));return {'status':'validated-without-publication'}
    monkeypatch.setattr(baseline,'publish_admission',intercept)
    assert baseline.admit_measurement(root,response['measurement'])['status']=='validated-without-publication'
    assert len(calls)==1 and all(p.read_bytes()==raw for p,raw in before.items())


def test_reviewed_clean_materialization_requires_full_scope_and_keeps_automatic_boundary(tmp_path):
    from scripts.tests.test_skill_regression_orchestrator import fixture,command,TARGETS
    from skill_regression_modes import materialize
    root=fixture(tmp_path/'repo')
    for label,targets in [('partial',TARGETS[:1]),('complete',TARGETS)]:
        result=invoke(root,'orchestrate-run','--mode','clean','--workers','1',
            '--new-cycle',label,'--out','logs/'+label,*[a for t in targets for a in ['--target',t]])
        assert json.loads(result.stdout.splitlines()[-1])['status']=='review-required',result.stdout+result.stderr
        location='logs/'+label+'/orchestration-result.json';value=baseline.read_json(root/location)
        state=baseline.read_json(root/value['run'])
        assert not (root/'logs'/label/'native/measurement.json').exists()
        record={'schema':'toolchain.regression-orchestration-review.v1','authorizes':[],
            'plan_id':value['plan_id'],'result_sha256':baseline.digest((root/location).read_bytes()),
            'git_head':value['git']['head'],'decision':'accept-candidate',
            'reviewer':{'kind':'llm','model':'controlled-fixture','run_reference':'fixture-only'},
            'rationale':'Validate exact native scope without production admission.',
            'obligations':sorted(state['plan']['obligations'])}
        review='logs/'+label+'-review.json';put(root,review,json.dumps(record))
        output='logs/'+label+'-measurement'
        if label=='partial':
            with pytest.raises(ValueError,match='incomplete-coverage'):
                materialize(baseline,root,location,review,output,bootstrap=True)
            assert not (root/output).exists()
        else:
            measured=materialize(baseline,root,location,review,output,bootstrap=True)
            assert measured['status']=='measured-only'
            assert len(baseline.read_json(root/measured['measurement'])['coverage']['claims'])==4
        assert baseline.current(root) is None


@pytest.mark.parametrize('fault',['review','claim','candidate','source-proof','existing','outside','missing-bootstrap'])
def test_reviewed_materialization_refuses_invalid_sources_without_output(reviewed_materialization_source,fault):
    from skill_regression_modes import materialize
    source,root,location,state,_=reviewed_materialization_source
    saved={};output='logs/materialize-refused-'+fault
    try:
        if fault=='review':file=root/'logs/review.json';raw=b'{}'
        elif fault=='claim':
            file=root/'logs/consumer/native/run.json';value=baseline.read_json(file)
            next(iter(value['claims'].values()))['evidence_state']='failed';raw=baseline.wire(value)
        elif fault=='candidate':file=root/'shared.py';raw=b'VALUE=42\n'
        elif fault=='source-proof':
            ref=next(iter(state['claims'].values()))['attempt']['reference']
            import skill_baseline_evidence as evidence
            attempt=evidence.verify_attempt(baseline,source,ref)
            file=source/attempt['artifacts']['case-report.json']['path'];raw=b'{}'
        elif fault=='existing':(root/output).mkdir();file=None
        elif fault=='outside':output='forbidden-output';file=None
        else:file=None
        if file is not None:saved[file]=file.read_bytes();file.write_bytes(raw)
        with pytest.raises((ValueError,KeyError)):
            materialize(baseline,root,location,'logs/review.json',output,bootstrap=fault!='missing-bootstrap')
        if fault!='existing':assert not (root/output).exists()
        assert baseline.current(root) is None
    finally:
        for file,raw in saved.items():file.write_bytes(raw)


@pytest.mark.parametrize('fault',['binding-removed','review-changed','transport-changed'])
def test_reviewed_measurement_admit_revalidates_provenance_without_publishing(
        reviewed_materialization_source,monkeypatch,fault):
    from skill_regression_modes import materialize
    _,root,location,_,_=reviewed_materialization_source
    result=materialize(baseline,root,location,'logs/review.json','logs/materialized-'+fault,bootstrap=True)
    file=root/result['measurement'];value=baseline.read_json(file);review=root/'logs/review.json';original=review.read_bytes()
    monkeypatch.setattr(baseline,'publish_admission',lambda *a,**k:pytest.fail('invalid measurement reached publisher'))
    try:
        if fault=='binding-removed':del value['reviewed_materialization'];file.write_bytes(baseline.wire(value))
        elif fault=='review-changed':review.write_bytes(b'{}')
        else:(root/value['units']['vdd'][0]['source']).write_bytes(b'{}')
        with pytest.raises(ValueError):baseline.admit_measurement(root,result['measurement'])
        assert baseline.current(root) is None
    finally:review.write_bytes(original)
