"""ADR-0041: bounded workers retain isolation, budgets and unknown outcomes."""
from pathlib import Path
from types import SimpleNamespace
import json
import ast
import os
import subprocess
import sys
import threading
import time

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
import skill_baseline_scheduler as scheduler

def test_reviewed_independent_work_moves_ahead_without_overlapping_serial_barriers():
    targets=['serial-first','slow-b','serial-second','slow-a','slow-c']
    priorities=['slow-a','slow-b','slow-c'];gate=threading.Barrier(3);active=set();done=[]
    events=[];lock=threading.Lock()
    def worker(job,slot):
        with lock:
            if job['target'].startswith('serial'):
                assert not active and len([target for target in done if target in priorities])==3
            active.add(job['target'])
        if job['target'] in priorities:gate.wait(timeout=5)
        with lock:active.remove(job['target']);done.append(job['target'])
        return job['target']
    result=scheduler.execute(_jobs(targets),worker,lambda job,result:None,workers=3,
        parallel_targets=priorities,independent_targets=priorities,event=events.append)
    assert result['peak_active_units']==3
    assert [row['target'] for row in events if row['event']=='unit-starting'][:3]==priorities
    assert [target for target in done if target.startswith('serial')]==['serial-first','serial-second']

def test_unreviewed_target_cannot_gain_independent_reordering_or_overlap():
    called=[]
    with pytest.raises(ValueError,match='explicit reviewed'):
        scheduler.execute(_jobs(['unsafe']),lambda *args:called.append(args),lambda *args:None,
                          workers=3,parallel_targets=[],independent_targets=['unsafe'])
    assert called==[]

@pytest.mark.skipif(os.name!='nt',reason='Real Windows Job IO accounting')
def test_owned_job_resources_measure_real_file_io_instead_of_reserved_fields(tmp_path):
    from sc.skill_replay_runtime import start_owned,close_owned
    payload=tmp_path/'payload.bin';ready=tmp_path/'ready';script=tmp_path/'worker.py';size=4*1024*1024
    script.write_text('from pathlib import Path\nimport os,time\np=Path('+repr(str(payload))+')\n'
        'with p.open("wb") as stream:\n stream.write(b"x"*'+str(size)+');stream.flush();os.fsync(stream.fileno())\n'
        'assert len(p.read_bytes())=='+str(size)+'\nPath('+repr(str(ready))+').write_text("ready")\ntime.sleep(20)\n')
    with (tmp_path/'log').open('wb') as log:
        child=start_owned([sys.executable,'-B',str(script)],cwd=tmp_path,env=dict(os.environ),stdout=log,stderr=log)
        try:
            deadline=time.monotonic()+5
            while not ready.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.01)
            assert ready.exists()
            result=scheduler.owned_job_resources(child)
            assert result['status']=='measured' and result['io_accounting_status']=='measured'
            assert result['read_transfer_bytes']>=size and result['write_transfer_bytes']>=size
            assert result['peak_job_memory_bytes']>0 and result['active_processes']>=1
        finally:close_owned(child)


def _jobs(targets,keys=None):
    return [{'unit':str(i),'order':i,'target':target,'budget_key':(keys or targets)[i]}
            for i,target in enumerate(targets)]


def _api():
    def fail(message):raise ValueError(message)
    def path(root,name,**kwargs):
        target=(Path(root)/name).resolve()
        if not target.is_relative_to(Path(root).resolve()):raise ValueError('outside root')
        return target
    return SimpleNamespace(_cleanup_io_path=lambda path,**kwargs:Path(path),
        wire=lambda value:json.dumps(value,sort_keys=True).encode(),
        read_json=lambda path:json.loads(Path(path).read_bytes()),fail=fail,path=path)


def test_three_workers_overlap_but_shared_budget_keys_never_overlap():
    lock=threading.Lock();active=set();peaks=[];started=[];finished=[]
    barrier=threading.Barrier(3);main=threading.get_ident()
    def worker(job,slot):
        with lock:
            assert job['budget_key'] not in active
            active.add(job['budget_key']);peaks.append(len(active));started.append(job['unit'])
        if job['unit']!='1':barrier.wait(timeout=5)
        with lock:active.remove(job['budget_key'])
        return job['unit']
    def completed(job,result):
        assert threading.get_ident()==main and result==job['unit']
        finished.append(result)
    jobs=_jobs(['a','b','c','d'],['shared','shared','other','third'])
    summary=scheduler.execute(jobs,worker,completed,workers=3,parallel_targets=['a','b','c','d'])
    assert max(peaks)==summary['peak_active_units']==3
    assert set(finished)=={'0','1','2','3'} and started.index('1')>started.index('0')


def test_unknown_or_sensitive_target_is_a_global_serial_barrier():
    active=set();lock=threading.Lock();barriers={'a':threading.Barrier(2),'b':None,
        'd':threading.Barrier(2),'e':None}
    first,last=barriers['a'],barriers['d']
    def worker(job,slot):
        target=job['target']
        with lock:
            assert 'serial' not in active
            if target=='serial':assert not active
            active.add(target)
        if target in {'a','b'}:first.wait(timeout=5)
        if target in {'d','e'}:last.wait(timeout=5)
        with lock:active.remove(target)
        return target
    recorded=[]
    scheduler.execute(_jobs(['a','b','serial','d','e']),worker,
        lambda job,result:recorded.append(result),workers=3,parallel_targets=['a','b','d','e'])
    assert set(recorded[:2])=={'a','b'} and recorded[2]=='serial' and set(recorded[3:])=={'d','e'}


def test_unknown_worker_error_cancels_and_drains_without_starting_later_work():
    started=threading.Event();drained=threading.Event();observed=[]
    def worker(job,slot):
        observed.append(job['target'])
        if job['target']=='bad':
            assert started.wait(5)
            raise ValueError('unconfirmed actual worker result')
        if job['target']=='running':
            started.set()
            assert scheduler.CANCELLATION.get().wait(5)
            drained.set();return 'owned-work-cleaned'
        raise AssertionError('Serial later work must not start after an unknown result')
    completed=[]
    with pytest.raises(ValueError,match='unconfirmed'):
        scheduler.execute(_jobs(['bad','running','later']),worker,
            lambda job,result:completed.append(result),workers=3,parallel_targets=['bad','running'])
    assert drained.is_set() and completed==['owned-work-cleaned']
    assert set(observed)=={'bad','running'}


def test_unit_lease_is_exclusive_and_keeps_existing_cumulative_budget(tmp_path):
    api=_api();bank=tmp_path/'logs/workflow-unit-budgets/skill-baseline/key.json'
    with scheduler.budget_lease(api,tmp_path,'key','first'):
        bank.write_text(json.dumps({'spent':17.5,'failures':1}))
        before=bank.read_bytes()
        with pytest.raises(FileExistsError):
            with scheduler.budget_lease(api,tmp_path,'key','second'):raise AssertionError('not exclusive')
        assert bank.read_bytes()==before
    with scheduler.budget_lease(api,tmp_path,'key','later'):
        assert json.loads(bank.read_bytes())=={'spent':17.5,'failures':1}


def test_unconfirmed_reservation_keeps_lease_and_rejects_retry(tmp_path):
    api=_api();bank=tmp_path/'logs/workflow-unit-budgets/skill-baseline/key.json'
    with scheduler.budget_lease(api,tmp_path,'key','unknown'):
        bank.write_text(json.dumps({'spent':9,'failures':0,'active_attempt':{'nonce':'unknown'}}))
    original=bank.read_bytes()
    with pytest.raises(FileExistsError):
        with scheduler.budget_lease(api,tmp_path,'key','retry'):raise AssertionError('Unknown was renewed')
    assert bank.read_bytes()==original


def test_ordinary_and_frozen_entries_share_the_exclusive_unit_lease(tmp_path,monkeypatch):
    import skill_baseline as baseline
    def forbidden(*args,**kwargs):raise AssertionError('A competing native entry reached the collector')
    monkeypatch.setattr(baseline,'_run_unit_leased',forbidden)
    with scheduler.budget_lease(baseline,tmp_path,'shared','existing'):
        for frozen in [None,{'unit':'controlled-fixture'}]:
            with pytest.raises(FileExistsError):
                baseline.run_unit(tmp_path,'test.py',tmp_path/'not-started','', 'shared',frozen=frozen)
        assert not (tmp_path/'not-started').exists()


def test_process_crash_retains_exclusive_claim_without_pid_takeover(tmp_path):
    script='''from pathlib import Path
from types import SimpleNamespace
import json,os,sys
sys.path.insert(0,sys.argv[1])
from skill_baseline_scheduler import budget_lease
api=SimpleNamespace(_cleanup_io_path=lambda path,**kw:Path(path),wire=lambda v:json.dumps(v).encode(),read_json=lambda p:json.loads(Path(p).read_bytes()),path=lambda root,name,**kw:root/name)
with budget_lease(api,Path(sys.argv[2]),'crashed','original'):
    os._exit(3)
'''
    result=subprocess.run([sys.executable,'-B','-c',script,str(ROOT/'scripts'),str(tmp_path)],
                          capture_output=True,timeout=15)
    assert result.returncode==3
    lease=tmp_path/'logs/workflow-unit-budgets/skill-baseline/.leases/crashed.json'
    original=lease.read_bytes()
    with pytest.raises(FileExistsError):
        with scheduler.budget_lease(_api(),tmp_path,'crashed','retry'):raise AssertionError('Crash claim reset')
    assert lease.read_bytes()==original


def test_execution_policy_defaults_unreviewed_targets_to_serial():
    api=_api();api.policy=lambda root:{'regression_execution':{
        'schema':'toolchain.regression-execution.v1','workers':3,'parallel_targets':['a']}}
    enrolled={'skills':{'one':{'suite':{'targets':['a','unknown']}}}}
    profile=scheduler.execution_profile(api,None,enrolled,3)
    assert profile['workers']==3 and profile['parallel_targets']==['a']
    assert profile['unknown_targets']=='global-serial-barrier'
    for invalid in [True,0,2,4,'3']:
        with pytest.raises(ValueError):scheduler.execution_profile(api,None,enrolled,invalid)


def test_serial_worker_override_retains_every_result():
    threads=[];results=[]
    def worker(job,slot):threads.append((threading.get_ident(),slot));return job['unit']
    summary=scheduler.execute(_jobs(['a','b','c']),worker,
        lambda job,result:results.append(result),workers=1,parallel_targets=['a','b','c'])
    assert summary['peak_active_units']==1 and results==['0','1','2']
    assert {slot for _,slot in threads}=={0}


def _native_parallel_root(directory, *, include_sensitive=False, pause=False):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline import small_root,put,candidate_file,invoke
    root=small_root(directory)
    for name in ['scripts/skill_baseline_continuation.py','scripts/sc/skill_replay_runtime.py',
                 'scripts/sc/skill_replay_windows_job.py']:
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((ROOT/name).read_bytes())
    original_source=(root/'tests/test_feature.py').read_text(encoding='utf8')
    tree=ast.parse(original_source)
    # The original fixture module (kept unchanged on disk) also deliberately
    # mutates the producer's shared.py to prove rejection. Independent worker
    # probes must not race that global mutation; it remains separately covered
    # by the existing mandatory baseline/continuation tests and serial policy.
    tree.body=[node for node in tree.body if not (isinstance(node,ast.FunctionDef)
               and node.name=='test_live_broker_rejects_changed_shared_dependency')]
    source=ast.unparse(tree)+'\n'
    source+='''

def test_broker_refuses_another_worker_root():
    import json,shutil
    from multiprocessing.connection import Client
    root=Path.cwd()
    ticket=json.loads(os.environ['JIMUYUN_REGRESSION_CHANNEL'])
    context=json.loads((root/ticket['context']).read_bytes())
    candidate=json.loads((root/context['candidate_path']).read_bytes())
    request=json.loads((Path(os.environ['TMPDIR']).parent/'request.json').read_bytes())
    foreign=root/'logs'/('foreign-'+request['nonce'])
    entry=foreign/'scripts/vdd/compile_plan.py'
    entry.parent.mkdir(parents=True)
    entry.write_bytes((root/'scripts/vdd/compile_plan.py').read_bytes())
    with Client(tuple(context['address']),authkey=bytes.fromhex(ticket['key'])) as connection:
        connection.send_bytes(json.dumps({'skill':'vdd','root':str(foreign),'entry':str(entry),
          'fingerprint':candidate['skills']['vdd']['fingerprint']['sha256'],'argv':[]}).encode())
        assert json.loads(connection.recv_bytes()) is False
'''
    if pause:
        source+='''

def test_owned_pause_only_during_frozen_measurement():
    import json,time
    scratch=Path(os.environ['TMPDIR'])
    request=json.loads((scratch.parent/'request.json').read_bytes())
    if request.get('frozen'):
        (scratch/'owned-pid').write_text(str(os.getpid()))
        while True:
            (scratch/'owned-heartbeat').write_text(str(time.monotonic()))
            time.sleep(.02)
'''
    targets=['tests/test_a.py','tests/test_b.py','tests/test_c.py']
    for name in targets:put(root,name,source)
    parallel_targets=list(targets)
    if include_sensitive:targets.append('tests/test_feature.py')
    policy=baseline.read_json(root/baseline.POLICY)
    for skill in policy['skills'].values():skill['suites']=targets
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,'parallel_targets':parallel_targets}
    put(root,baseline.POLICY,json.dumps(policy))
    history=baseline.read_json(root/policy['bootstrap_history'])
    for skill in history['skills'].values():
        for family in skill['families']:
            family['tests']=[name+'::test_required_case' for name in targets]
    put(root,policy['bootstrap_history'],json.dumps(history))
    pointer,enrolled=candidate_file(root)
    boot=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),'--out','logs/boot','--bootstrap')
    assert boot.returncode==0,boot.stdout+boot.stderr
    return root,pointer,enrolled


def test_native_three_workers_keep_brokers_nonces_results_and_resource_receipts(tmp_path):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline import invoke
    root,pointer,enrolled=_native_parallel_root(tmp_path/'repo')
    result=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),'--out','logs/parallel',
                  '--frozen-session','--workers','3','--defer-admission')
    assert result.returncode==0,result.stdout+result.stderr
    session=baseline.read_json(root/'logs/parallel/session.json')
    assert session['status']=='complete' and len(session['events'])==6
    summary=baseline.read_json(root/'logs/parallel/scheduling-summary.json')
    assert summary['workers']==summary['peak_active_units']==3
    nonces=set();keys=set()
    for unit in session['units'].values():
        attempt=unit['attempts'][0];assert attempt['outcome']=='passed'
        assert attempt['nonce'] not in nonces;nonces.add(attempt['nonce'])
        report=root/attempt['source']['path']
        assert baseline.read_json(report.parent/'exit.json')['cleanup']=='confirmed'
        metrics=baseline.read_json(report.parent/'resources.json')
        if os.name=='nt':
            assert metrics['status']=='measured' and metrics['total_processes']>=1
            assert metrics['cpu_seconds']>=0 and metrics['peak_job_memory_bytes']>=0
        key=baseline.digest(baseline.wire({'candidate':enrolled,'target':unit['target'],'platform':baseline.platform_key()}))
        bank=baseline.read_json(root/'logs/workflow-unit-budgets/skill-baseline'/(key+'.json'))
        assert 'active_attempt' not in bank and bank['spent']>0 and bank['failures']==0
    contexts=list((root/'logs/parallel/channels').glob('*/test-channel.json'))
    assert len(contexts)==6
    for path in contexts:keys.add(baseline.read_json(path)['key_sha256'])
    assert len(keys)==6
    approved=invoke(root,'admit','--measurement','logs/parallel/measurement.json')
    assert approved.returncode==0,approved.stdout+approved.stderr
    assert invoke(root,'check').returncode==0


def test_native_resume_cannot_change_frozen_worker_profile(tmp_path):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline import invoke
    root,pointer,enrolled=_native_parallel_root(tmp_path/'repo')
    result=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),'--out','logs/serial',
                  '--frozen-session','--workers','1','--defer-admission')
    assert result.returncode==0,result.stdout+result.stderr
    before={path.name:path.read_bytes() for path in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    denied=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),'--out','logs/changed-workers',
                  '--resume-from','logs/serial/session.json','--workers','3','--defer-admission')
    assert denied.returncode==1 and 'frozen-execution-profile-changed' in denied.stdout+denied.stderr
    assert not (root/'logs/changed-workers').exists()
    assert before=={path.name:path.read_bytes() for path in (root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}


def test_native_global_barrier_preserves_actual_shared_source_mutation_guard(tmp_path):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline import invoke
    root,pointer,enrolled=_native_parallel_root(tmp_path/'repo',include_sensitive=True)
    before=(root/'shared.py').read_bytes()
    result=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),'--out','logs/barriers',
                  '--frozen-session','--workers','3','--defer-admission')
    assert result.returncode==0,result.stdout+result.stderr
    assert (root/'shared.py').read_bytes()==before
    session=baseline.read_json(root/'logs/barriers/session.json')
    assert session['status']=='complete' and len(session['events'])==8
    active={};serial_starts=0
    for row in map(json.loads,(root/'logs/barriers/scheduling.jsonl').read_text().splitlines()):
        if row['event']=='unit-starting':
            if row['target']=='tests/test_feature.py':
                assert not active;serial_starts+=1
            else:assert 'tests/test_feature.py' not in active.values()
            active[row['unit']]=row['target']
        else:
            assert row['event']=='unit-recorded';active.pop(row['unit'])
    assert not active and serial_starts==2


@pytest.mark.skipif(os.name!='nt',reason='Owned nested Windows Job cleanup')
def test_native_three_worker_termination_retains_unknown_budgets_and_blocks_restart(tmp_path):
    import time
    import skill_baseline as baseline
    from sc.skill_replay_runtime import start_owned,close_owned
    from scripts.tests.test_skill_baseline import invoke,native_python_flags
    root,pointer,enrolled=_native_parallel_root(tmp_path/'repo',pause=True)
    heartbeat=tmp_path/'unrelated-heartbeat'
    writer="from pathlib import Path;import sys,time;p=Path(sys.argv[1]);\nwhile True:\n p.write_text(str(time.monotonic()));time.sleep(.02)"
    unrelated=subprocess.Popen([sys.executable,'-B','-c',writer,str(heartbeat)],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    argv=[sys.executable,'-u',*native_python_flags(),str(root/'scripts/skill_baseline.py'),'test','--candidate',
          pointer.relative_to(root).as_posix(),'--out','logs/interrupted','--frozen-session',
          '--workers','3','--defer-admission']
    environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1');environment.pop(baseline.CHANNEL,None)
    process=None;closed=False
    try:
        with (tmp_path/'controller.stdout.log').open('wb') as output:
            process=start_owned(argv,cwd=root,env=environment,stdout=output,stderr=subprocess.STDOUT)
            deadline=time.monotonic()+30;markers=[]
            while time.monotonic()<deadline:
                job=getattr(process,'_tc_d1_job',None)
                if job is not None:job.observe()
                markers=list((root/'logs/interrupted/quick-dev').glob('*/0/scratch/owned-heartbeat'))
                if len(markers)==3 and heartbeat.exists():break
                assert process.poll() is None,'Native controller ended before three owned workers became active'
                time.sleep(.02)
            assert len(markers)==3 and heartbeat.exists()
            banks=list((root/'logs/workflow-unit-budgets/skill-baseline').glob('*.json'))
            active={path:path.read_bytes() for path in banks if 'active_attempt' in baseline.read_json(path)}
            leases={path:path.read_bytes() for path in (root/'logs/workflow-unit-budgets/skill-baseline/.leases').glob('*.json')}
            from skill_baseline_continuation import _scope_lease_key
            from skill_baseline_catalog import target_id
            targets={t for subject in enrolled['skills'].values() for t in subject['suite']['targets']}
            expected={p.stem for p in active}|{_scope_lease_key(baseline,t) for t in targets}|{'lineage-'+target_id(t) for t in targets}
            assert len(active)==3 and len(expected)==9
            assert {p.stem for p in leases}==expected
            close_owned(process);closed=True
            assert process.wait(timeout=5)!=0
        frozen={path:path.read_bytes() for path in markers};unrelated_before=heartbeat.read_bytes()
        time.sleep(.15)
        assert all(path.read_bytes()==raw for path,raw in frozen.items())
        assert unrelated.poll() is None and heartbeat.read_bytes()!=unrelated_before
        assert all(path.read_bytes()==raw for path,raw in active.items())
        assert all(path.read_bytes()==raw for path,raw in leases.items())
        assert not (root/'logs/interrupted/measurement.json').exists()
        session=baseline.read_json(root/'logs/interrupted/session.json')
        assert session['status']=='running'
        resumed=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),
            '--out','logs/restart','--resume-from','logs/interrupted/session.json','--workers','3','--defer-admission')
        assert resumed.returncode==1 and not (root/'logs/restart').exists()
        fresh=invoke(root,'test','--candidate',pointer.relative_to(root).as_posix(),
            '--out','logs/fresh','--frozen-session','--workers','3','--defer-admission')
        assert fresh.returncode==1 and not (root/'logs/fresh').exists()
        assert all(path.read_bytes()==raw for path,raw in active.items())
        assert all(path.read_bytes()==raw for path,raw in leases.items())
    finally:
        if process is not None and not closed:close_owned(process)
        if unrelated.poll() is None:unrelated.terminate()
        unrelated.wait(timeout=5)


# ADR-0041/ADR-0062: resource leases share the existing persistent owner.
def test_review_resource_lease_keeps_unknown_linked_bank(tmp_path):
    api=_api();folder=tmp_path/'logs/workflow-unit-budgets/skill-baseline'
    with scheduler.budget_lease(api,tmp_path,'resource-shared','one',retain_banks=['actual']):
        (folder/'actual.json').write_text(json.dumps({'spent':1,'failures':0,'active_attempt':{}}))
        with pytest.raises(FileExistsError):
            with scheduler.budget_lease(api,tmp_path,'resource-shared','two',retain_banks=['other']):
                raise AssertionError('resource overlapped')
    with pytest.raises(FileExistsError):
        with scheduler.budget_lease(api,tmp_path,'resource-shared','later',retain_banks=['actual']):
            raise AssertionError('unknown resource was released')



def test_review_periodic_observer_uses_300_second_clock_and_is_failure_isolated():
    times=iter([0,301,302,303]);triggers=[];completed=[]
    def observe(trigger):
        triggers.append(trigger)
        if trigger=='periodic':raise OSError('isolated notification failure')
    result=scheduler.execute(_jobs(['one']),lambda job,slot:'raw-passed',
        lambda job,value:completed.append(value),workers=1,parallel_targets=[],
        observe=observe,clock=lambda:next(times,303))
    assert completed==['raw-passed'] and triggers==['periodic','completion']
    assert result['observer_errors']==[{'trigger':'periodic','error_type':'OSError','delivery':'unconfirmed'}]



def test_r2_zero_jobs_observe_once_and_observer_failure_is_separate():
    seen=[]
    def observe(trigger):seen.append(trigger);raise OSError('fixture observer failure')
    result=scheduler.execute([],lambda *a:None,lambda *a:None,workers=1,parallel_targets=[],observe=observe)
    assert seen==['completed'] and result['peak_active_units']==0
    assert result['observer_errors']==[{'trigger':'completed','error_type':'OSError','delivery':'unconfirmed'}]
