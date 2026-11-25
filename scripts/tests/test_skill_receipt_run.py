"""ADR-0041/0062. Same-run accounting, hard boundaries and actual released-reader proofs."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import pytest

from test_skill_baseline import baseline as api, put, small_root
import skill_baseline_catalog as catalog
import skill_receipt_native as native
import skill_receipt_release as release
import skill_receipt_run as runner
import skill_receipt_store as store
from skill_receipt_plan import Projection, identity


def tiny_plan():
    groups={'g':{'members':['a','b'],'selector':'tests/test_a.py','parallel':True,'resource_keys':[],
                 'signature':'same','unavailable':[],'unsupported_context':False},
            'q':{'members':['c'],'selector':'tests/test_c.py','parallel':True,'resource_keys':[],
                 'signature':'other','unavailable':[],'unsupported_context':False}}
    scope={'names':['quick-dev','vdd'],'all_members':False,'groups':groups,
           'members':{oid:{'required':True,'role':'primary','consumer':'quick-dev' if oid=='a' else 'vdd',
                      'group':gid,'selector':group['selector']} for gid,group in groups.items() for oid in group['members']}}
    return {**scope,'source_version':'v','input_fingerprint':identity(api,scope)}


def journal(root, name='first', waivers=False):
    return store.Journal.create(api,root,name,tiny_plan(),{'git_revision':'fixture'},waivers)


def audit(j):
    with j.connection() as db:
        return j.status(db)


def simulate_end(j,aid, *, members=('a','b'), outcome='passed', gid='g', during=None):
    """Unit-only mapped native verdict. Released-reader tests below run a genuine child."""
    assert j.reserve(aid,gid,members)==list(members)
    j.phase(aid,'reserved','launching')
    if during:
        during()
    j.phase(aid,'launching','returned')
    with j.connection() as db:
        before=j.expected_bank(db,gid)
    end={'spent':before['spent']+1.25,'failures':before['failures']+int(outcome=='failed')}
    bank=j.bank_key(gid)
    from skill_baseline_continuation import _bank_path
    path=_bank_path(api,j.root,bank)
    api.atomic(path,end,replace=path.exists())
    proof={'run_id':j.id,'source_version':j.version,'input_fingerprint':j.fingerprint,'attempt_id':aid,
           'group_id':gid,'members':list(members),'bank_key':bank,'prior':before,'end':end,'outcome':outcome,
           'reference':{'path':'unit-observation/'+aid,'sha256':'unit-only'},'detail':{}}
    assert j.settle(aid,proof)
    return proof


def test_same_source_cycles_isolate_heads_banks_and_confirmations(tmp_path):
    a,b=journal(tmp_path),journal(tmp_path,'second')
    proof=simulate_end(a,'physical')
    assert not a.settle('physical',proof)
    assert a.fingerprint==b.fingerprint and a.bank_key('g')!=b.bank_key('g')
    assert b.reserve('physical','g',['a','b'])
    before=[audit(j) for j in (a,b)]
    with pytest.raises(ValueError,match='cross-run'):
        b.settle('physical',proof)
    assert before==[audit(j) for j in (a,b)]
    assert before[0]['passes']==['a','b'] and before[0]['settled_native_seconds']==1.25


def test_zero_launch_fence_reentry_and_unknown_owner(tmp_path):
    j=journal(tmp_path)
    aid='reserved'
    work,_=native.locations(j,aid)
    with store.fence(work/'dispatch.lock'):
        assert j.reserve(aid,'g',['a','b'])
        assert runner.recover(j)[aid]=='active-owner'
    assert runner.recover(j)[aid]=='verified-unstarted'
    proof=api.read_json(work/'zero-dispatch.json')
    assert (proof['dispatch_count'],proof['native_delta'])==(0,0)
    assert j.reserve('next','g',['a','b'])
    j.phase('next','reserved','launching')
    j.debt('next','PermissionError: temporary sharing violation',due=False)
    assert runner.recover(j)['next']=='owner-or-execution-unknown'
    assert audit(j)['control']=='running'
    assert audit(j)['attempts'][1]['detail']['first_error']=='PermissionError: temporary sharing violation'
    assert j.reserve('sibling','q',['c'])
    with j.connection() as db:
        row=j.attempt('next',db)
    assert row['state']=='debt' and not j.reserve('collision','g',['a'])


def test_missing_returned_receipt_stops_new_work_and_preserves_inflight_settlement(tmp_path):
    j=journal(tmp_path)
    assert j.reserve('lost','g',['a','b'])
    j.phase('lost','reserved','launching')
    j.phase('lost','launching','returned')
    runner.recover(j)
    assert audit(j)['control']=='receipt-due'
    assert not j.reserve('later','q',['c'])
    assert audit(j)['settled_native_seconds']==0


def test_resource_conflicts_are_scoped_across_processes_and_runs(tmp_path):
    a,b=journal(tmp_path),journal(tmp_path,'second')
    x=native.owner_fact(a,'first-attempt','g')
    y=native.owner_fact(b,'conflict','g')
    z=native.owner_fact(b,'independent','q')
    assert native.registry(a,x,'acquire') and not native.registry(b,y,'acquire')
    assert native.registry(b,z,'acquire')
    assert not native.registry(a,{**y,'parallel':False},'acquire')
    native.registry(a,x,'release')
    assert native.registry(b,y,'acquire')


def test_operator_exact_scope_concurrent_idempotency_and_late_pass(tmp_path,monkeypatch):
    j=journal(tmp_path,waivers=True)
    slot=j.slot('a')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _:j.event('waive','one',slot,'reason'),range(2)))
    assert audit(j)['waived']==['a'] and audit(j)['pending']==['b','c'] and len(audit(j)['events'])==1
    j.event('skip','two','b','operator skipped a single instance')
    assert 'b' in audit(j)['pending']
    with pytest.raises(ValueError,match='id-conflict'):
        j.event('waive','one','b','different')
    with pytest.raises(ValueError,match='revocation-target'):
        j.event('revoke','bad','b','wrong member',data={'grant':'one'})
    j.event('revoke','rev1','a','withdraw',data={'grant':'one'})
    j.event('revoke','rev2','b','withdraw',data={'grant':'two'})
    proof=simulate_end(j,'paid')
    actual_id=audit(j)['members']['a']['history'][0]['id']
    j.event('waive','late',actual_id,'previous native pass remains visible')
    j.event('revoke','undo',actual_id,'recheck',data={'grant':'late'})
    value=audit(j)
    assert value['passes']==['a','b'] and not value['waived'] and not j.settle('paid',proof)
    simulate_end(j,'late-native',gid='q',members=('c',),
                 during=lambda:j.event('waive','in-flight','c','decision while executing'))
    assert audit(j)['events'][-1]['original']['state']=='executing'
    j.event('revoke','after-exit','c','recompute real observations',data={'grant':'in-flight'})
    assert audit(j)['passes']==['a','b','c'] and not audit(j)['waived']
    monkeypatch.setattr(store,'caller',lambda:'some-other-token')
    with pytest.raises(ValueError,match='authorization'):
        j.event('waive','intruder','c','self-assertion')


def test_failure_is_per_consumer_and_needs_two_greens_and_bound_review(tmp_path):
    j=journal(tmp_path,waivers=True)
    simulate_end(j,'red',members=['a'],outcome='failed')
    simulate_end(j,'green1')
    report=audit(j)
    assert report['passes']==['b'] and report['members']['a']['state']=='passed'
    j.event('waive','except','a','approved exception for this failed lineage')
    assert audit(j)['waived']==['a']
    j.event('revoke','withdraw','a','verify fix',data={'grant':'except'})
    simulate_end(j,'green2',members=['a'])
    history=audit(j)['members']['a']['history']
    file=put(tmp_path,'logs/protection.json','{"fixture":"unit evidence"}')
    data={'prefix':identity(api,history),'impact':'Exact member reviewed.',
          'protection':[{'path':'logs/protection.json','sha256':api.digest(file.read_bytes())}]}
    with pytest.raises(ValueError,match='prefix'):
        j.event('review','wrong','a','closure',data={**data,'prefix':'wrong'})
    for impact in ('   ',True):
        with pytest.raises(ValueError,match='prefix'):
            j.event('review','bad-impact','a','closure',data={**data,'impact':impact})
    j.event('review','approved','a','closure',data=data)
    assert audit(j)['passes']==['a','b']
    assert [r['outcome'] for r in audit(j)['members']['a']['history']]==['failed','passed','passed']
    assert not audit(j)['members']['b']['failure_open']


def test_large_typed_report_has_bounded_reader_and_damaged_payload_fails(tmp_path):
    file=tmp_path/'receipt-runs'/'test'/'case-report.json'
    file.parent.mkdir(parents=True)
    value={'schema':'toolchain.skill-baseline-case-report.v1','selected':['node-'+str(i) for i in range(664)],
           'events':[{'node_id':'node-'+str(i),'phase':p,'raw':'A'*8700} for i in range(664)
                     for p in ('setup','call','teardown')]}
    api.atomic(file,value)
    assert file.stat().st_size>api.JSON_RECORD_BYTES and api.read_json(file)==value
    with file.open('r+b') as stream:
        stream.truncate(file.stat().st_size-128)
    with pytest.raises(ValueError):
        api.read_json(file)


@pytest.mark.parametrize(('filename','schema','byte_count'),[
    ('case-report.json','toolchain.skill-baseline-case-report.v1',1076966),
    ('attempt.json','toolchain.skill-regression-attempt.v3',1485127)])
def test_calibrated_native_report_geometry(tmp_path,filename,schema,byte_count):
    nodes=['tests/test_load.py::test_case['+str(i)+']' for i in range(664)]
    events=[{'node_id':n,'phase':p,'outcome':'passed'} for n in nodes for p in ('setup','call','teardown')]
    value={'schema':schema,'selected':nodes,'events':events,'padding':''}
    value['padding']='x'*(byte_count-len(api.wire(value))-1)
    file=tmp_path/'receipt-runs'/'fixture'/filename
    api.atomic(file,value)
    assert file.stat().st_size==byte_count and api.read_json(file)==value
    assert len(events)==1992


def test_large_ledger_history_is_incremental_and_hot_does_not_open_artifacts(tmp_path,monkeypatch):
    j=journal(tmp_path)
    with j.connection(write=True) as db:
        # Independent synthetic accounting history above the historical outer
        # run-report size. No bytes originate from any prior regression run.
        original='x'*(1024*1024)
        for n in range(62):
            db.execute('INSERT INTO event VALUES(?,?,?,?,?,?,?,?,?)',(str(n),'skip','fixture','t','a','a',
                       'large synthetic event',json.dumps(original),'{}'))
        j.touch(db)
    assert j.file.stat().st_size>=64469364
    monkeypatch.setattr(native,'verify',lambda *a,**k:pytest.fail('old artifact opened on hot accounting'))
    assert j.event('skip','last','b','bounded decision') is None
    with j.connection() as db:
        assert db.execute('SELECT head FROM run').fetchone()[0]==2


def fixture_policy(root, *, shared=True):
    """A tiny source-owned policy; no real project full run is selected in this suite."""
    policy=json.loads((root/api.POLICY).read_text(encoding='utf-8'))
    selector='tests/test_feature.py'
    target=catalog.target_id(selector)
    policy['schema']=catalog.POLICY_V2
    for definition in policy['skills'].values():
        definition.pop('suites',None)
    policy['regression_execution']={'parallel_targets':[selector],'deduplicate_targets':[],
        'independent_targets':[], 'schema':'toolchain.regression-execution.v1','workers':3}
    row={'target_id':target,'selector':selector,'actual_owner':'shared','contract_revision':'controlled-fixture.v1',
         'required_by':list(api.SKILLS),'consumers':[{'consumer':n,'obligation_id':catalog.obligation_id(target,n),
             'role':'primary','relationship':'required','rationale':'Test fixture.'} for n in api.SKILLS],
         'dependency_contract':{'status':'complete','implementation':['shared.py'],'fixtures':[],'configuration':[],
             'data':[],'dynamic_inputs':[],'namespace_roots':['tests'],'services':[]},
         'environment_profile':{'status':'complete','execution_mode':'controlled-pytest.v2','environment_keys':[]},
         'resource_keys':[],'grouping_constraints':{},'isolation':{'state_completeness':'complete','parallel_safe':True}}
    if not shared:
        row['consumers'][0]['execution_context']={'resource_keys':['protected-fixture']}
    policy['catalog']={'schema':catalog.CATALOG_V1,'targets':[row],
        'components':{'schema':catalog.COMPONENT_V1,'authority':'fixture','skills':{}}}
    (root/api.POLICY).write_text(json.dumps(policy),encoding='utf-8')
    return row


def cli(root,*args,release_entry=False,ok=True):
    entry='skill_admission_release.py' if release_entry else 'skill_baseline.py'
    result=subprocess.run([sys.executable,'-X','utf8','-B',str(root/'scripts'/entry),*args],cwd=root,
                          capture_output=True,encoding='utf-8',timeout=150)
    assert result.returncode==(0 if ok else 1),result.stdout[-2200:]+result.stderr[-500:]
    return json.loads(result.stdout.splitlines()[-1])


@pytest.fixture
def actual_root(tmp_path):
    root=small_root(tmp_path/'repo')
    put(root,'tests/test_feature.py','def test_native():\n    assert 2 + 2 == 4\n')
    fixture_policy(root)
    subprocess.run(['git','init','-q','-b','main'],cwd=root,check=True)
    subprocess.run(['git','config','core.autocrlf','false'],cwd=root,check=True)
    subprocess.run(['git','add','.'],cwd=root,check=True)
    subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                    'commit','-qm','bounded fixture'],cwd=root,check=True)
    return root


@pytest.mark.skipif(os.name!='nt',reason='Native evidence requires Windows Job and exclusive socket probes')
def test_actual_small_catalog_head_bound_release_and_exceptions(actual_root,record_property):
    root=actual_root
    create=cli(root,'orchestrate-run','--new-run','tiny','--all-members','--allow-waivers','--receipt-action','create')
    version=create['source_version']
    a,b=sorted(create['members'])
    mode=['--resume-run','tiny','--expect-version',version]
    event=['orchestrate-run',*mode,'--receipt-action']
    cli(root,*event,'waive','--request-id','first','--exception-target',a,'--reason','authorized scoped fixture')
    gap=cli(root,'admit',*mode,release_entry=True,ok=False)
    assert gap['pending']==[b]
    result=cli(root,'orchestrate-run',*mode,'--instance',b,'--workers','1')
    assert result['physical_executions']==1 and result['passes']==[b]
    published=cli(root,'admit',*mode,release_entry=True)
    assert (published['scope'],published['status'],published['actual_passes'],published['waived'])==('full','admitted-with-waivers',1,1)
    assert [(m['stage'],m['native_deep_reads']) for m in published['verification']]==[('certificate',1),('activation',1)]
    record_property('formal_publication',json.dumps(published['verification']))
    def runtime(oid):
        script=("from pathlib import Path; import sys; sys.path.insert(0,str(Path.cwd()/'scripts')); "
                "from skill_admission_release import require_admission; require_admission(Path.cwd(),sys.argv[1],[])")
        clean_env={k:v for k,v in os.environ.items() if k!=api.CHANNEL}
        return subprocess.run([sys.executable,'-X','utf8','-B','-c',script,create['members'][oid]['consumer']],
                              cwd=root,env=clean_env,capture_output=True,encoding='utf-8',timeout=60)
    assert runtime(b).returncode==0
    refused=runtime(a)
    assert refused.returncode!=0 and 'COMPONENT_VALIDATION:runtime:qualification-required' in refused.stderr
    for released in (False,True):
        read=cli(root,'check',release_entry=released)
        assert read['head']==published['head'] and read['verification'][0]['native_deep_reads']==1
        record_property('formal_read_'+('released' if released else 'fixed'),json.dumps(read['verification']))
    cli(root,*event,'revoke','--request-id','undo','--exception-target',a,'--revoke-request','first','--reason','retest')
    assert 'no-valid-certificate' in cli(root,'check',release_entry=True,ok=False)['reason']
    repaired=cli(root,'orchestrate-run',*mode,'--workers','1')
    assert len(repaired['passes'])==2 and repaired['physical_executions']==2
    clean=cli(root,'admit',*mode,release_entry=True)
    assert clean['status']=='all-tested' and clean['waived']==0
    assert runtime(a).returncode==runtime(b).returncode==0
    assert cli(root,'check',release_entry=True)['head']==clean['head']
    record=next((root/'logs/receipt-runs/tiny/attempts').glob('*/case-report.json'))
    record.write_bytes(record.read_bytes()[:-12])
    assert cli(root,'check',release_entry=True,ok=False)['status']=='blocked'


@pytest.mark.skipif(os.name!='nt',reason='Requires the Windows native runner')
def test_non_equivalent_consumers_really_run_twice_and_wrong_source_refuses(actual_root):
    root=actual_root
    wrong=subprocess.run([sys.executable,'-X','utf8','-B',str(root/'scripts/skill_baseline.py'),'orchestrate-run',
        '--new-run','wrong-root','--target','tests/test_feature.py'],cwd=root.parent,capture_output=True,encoding='utf-8')
    assert wrong.returncode==1 and 'requires-repository-root' in wrong.stdout
    assert not (root/'logs/receipt-runs/wrong-root').exists()
    fixture_policy(root,shared=False)
    result=cli(root,'orchestrate-run','--new-run','separate','--target','tests/test_feature.py','--workers','1')
    assert len(result['passes'])==2 and result['physical_executions']==2
    before=result['head']
    other=cli(root,'orchestrate-run','--new-run','other','--target','tests/test_feature.py','--receipt-action','create')
    assert other['input_fingerprint']==result['input_fingerprint'] and not other['attempts']
    assert 'needs-one-compatible' in cli(root,'orchestrate-run','--resume-current',ok=False)['reason']
    assert 'mismatch' in cli(root,'orchestrate-run','--resume-run','separate','--expect-fingerprint','wrong',ok=False)['reason']
    assert cli(root,'orchestrate-run','--resume-run','separate','--receipt-action','status')['head']==before
    put(root,api.SKILLS['vdd']+'/SKILL.md','# changed test subject\n')
    assert 'mismatch' in cli(root,'orchestrate-run','--resume-run','separate',ok=False)['reason']


@pytest.mark.skipif(os.name!='nt',reason='Paid native evidence requires Windows process ownership')
def test_paid_run_relocation_executor_drift_and_member_input_revalidation(actual_root,tmp_path):
    root=actual_root
    result=cli(root,'orchestrate-run','--new-run','travels','--all-members','--workers','1')
    target=['--resume-run','travels','--expect-version',result['source_version'],
            '--expect-fingerprint',result['input_fingerprint']]
    baseline=(result['head'],result['settled_native_seconds'])
    assert len(result['passes'])==2 and result['physical_executions']==result['new_evidence_deep_reads']==1
    fresh=cli(root,'orchestrate-run','--new-run','neighbour','--all-members','--receipt-action','create')
    assert fresh['input_fingerprint']==result['input_fingerprint'] and fresh['source_version']==result['source_version']
    original=store.Journal(api,root,'travels')
    other=store.Journal(api,root,'neighbour')
    attempt=result['attempts'][0]
    observed=native.verify(original,attempt['id'],attempt['proof'])
    assert other.reserve(attempt['id'],attempt['gid'],attempt['members'])
    prior=audit(other)
    with pytest.raises(ValueError,match='foreign-attempt-path'):
        native.verify(other,attempt['id'],attempt['proof'])
    with pytest.raises(ValueError,match='cross-run-or-attempt'):
        other.settle(attempt['id'],observed)
    assert not original.settle(attempt['id'],observed) and prior==audit(other)
    assert audit(original)['head']==baseline[0] and audit(other)['settled_native_seconds']==0

    moved=tmp_path/'relocated'
    assert root.resolve().parent==moved.resolve().parent==tmp_path.resolve()
    root.rename(moved)
    executor=moved/'scripts/skill_receipt_run.py'
    with executor.open('a',encoding='utf-8') as out:
        out.write('\n# Independent fixture release with the same execution semantics.\n')
    fixture_reader_pin(moved)
    subprocess.run(['git','add','scripts/skill_receipt_run.py','scripts/skill_admission_release.py'],cwd=moved,check=True)
    subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                    'commit','-qm','Fixture executor update'],cwd=moved,check=True)
    hot=cli(moved,'orchestrate-run',*target,'--workers','1')
    assert hot['provenance']['root']==str(root) and not root.exists()
    assert (hot['head'],hot['settled_native_seconds'])==baseline and hot['old_evidence_deep_reads']==0
    released=cli(moved,'admit',*target,release_entry=True)
    assert released['actual_passes']==2 and cli(moved,'check',release_entry=True)['head']==baseline[0]

    source_file=moved/'shared.py'
    info=source_file.stat()
    os.utime(source_file,ns=(info.st_atime_ns,info.st_mtime_ns+2_000_000_000))
    for expected in (1,0):
        hot=cli(moved,'orchestrate-run',*target,'--workers','1')
        assert hot['retained_groups_input_rechecks']==expected and hot['old_evidence_deep_reads']==0
        assert (hot['head'],hot['settled_native_seconds'])==baseline
    put(moved,'shared.py','changed_feature = True\n')
    hot=cli(moved,'orchestrate-run',*target,'--workers','1',ok=False)
    assert hot['changed_inputs'] and (hot['head'],hot['settled_native_seconds'])==baseline
    assert 'member-input-changed' in cli(moved,'check',*target,release_entry=True,ok=False)['reason']
    old=native.verify(store.Journal(api,moved,'travels'),attempt['id'],attempt['proof'])
    assert old['outcome']=='passed' and old['end']==observed['end']


def test_real_query_cli_policy_denial_and_missing_configuration(tmp_path,monkeypatch):
    """ADR-0048. Use the actual adapter process and pinned local publication fixture."""
    repo=api.ROOT
    monkeypatch.syspath_prepend(str(repo/'scripts/toolchain/knowledge_query/tests'))
    from test_planning_query import _prepare_published_main_fixture, _switch_fixture_generation, _s7_write_config
    root=tmp_path/'query'
    _prepare_published_main_fixture(root)
    paths=[root/p for p in ('knowledge/catalogs/repository-knowledge-catalog.v2.json',
           'knowledge/policies/consumer-policies.v2.json','knowledge/projections/consumer-projections.v1.json')]
    _s7_write_config((root,paths,{}))
    put(root,'execution-plans/example/request.md','Inspect the current workflow.\n')
    payload={'stage':'vdd-create','operation':'create','task_id':'fixture','inputs':['execution-plans/example/request.md'],
             'scope':['AGENTS.md'],'query':'AGENTS.md','record_path':'execution-plans/example/execution-record.md',
             'narrow_overrides':{'max_candidates':1}}
    def invoke():
        child=subprocess.run([sys.executable,'-X','utf8','-B',str(repo/'scripts/toolchain/knowledge_query/adapter.py'),
            'prepare-consumption','--repository-root',str(root)],cwd=repo,input=json.dumps(payload),
            encoding='utf-8',capture_output=True,timeout=50)
        return child.returncode,json.loads(child.stdout)
    code,positive=invoke()
    assert (code,positive['query_result']['outcome'])==(0,'hit') and positive['query_result']['candidates']
    _switch_fixture_generation(root,paths,restrict_vdd=True)
    code,denied=invoke()
    result=denied['query_result']
    assert (code,denied['status'],result['reason_code'])==(2,'blocked','policy_denied')
    assert not result['candidates'] and not result['read_set'] and not denied['authorizes']
    (root/'knowledge/planning-query.toml').unlink()
    payload['task_id']='missing-config'
    code,missing=invoke()
    result=missing['query_result']
    assert (code,result['outcome'],result['reason_code'])==(0,'unavailable','config_missing')
    assert not result['candidates'] and not result['read_set']


@pytest.mark.skipif(os.name!='nt',reason='Uses the actual Windows supervised Git and pytest entries')
def test_declared_git_blobs_tools_and_dynamic_file_have_verified_hot_watch(actual_root,monkeypatch):
    root=actual_root
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=root,encoding='utf-8').strip()
    commit=git('rev-parse','HEAD')
    tree=git('rev-parse','HEAD:tests')
    put(root,'fixture_version.py',f"COMMIT='{commit}'\nSUBTREE='tests'\nTREE='{tree}'\n")
    put(root,'dynamic.json','{"fixture":1}')
    policy=api.read_json(root/api.POLICY)
    row=policy['catalog']['targets'][0]
    origin=lambda name:{'source':'fixture_version.py','constant':name}
    row['environment_profile'].update(executables=[{'name':'git','probe_args':['--version'],'stdout_prefix':'git version'}],
        git_refs=[{'commit_from':origin('COMMIT'),'path':path} for path in ('shared.py','tests/test_feature.py')]+
                 [{'ref':'refs/heads/main','path_from':origin('SUBTREE'),'tree_from':origin('TREE')}])
    row['dependency_contract']['dynamic_inputs']=['dynamic.json']
    api.atomic(root/api.POLICY,policy,replace=True)
    trace=root/'logs/git-reads.trace'
    trace.parent.mkdir(exist_ok=True)
    monkeypatch.setenv('GIT_TRACE2_EVENT',str(trace))
    result=cli(root,'orchestrate-run','--new-run','known-git','--target','tests/test_feature.py','--workers','1')
    # The explicit dynamic input prevents sharing. Each real consumer runs once.
    assert len(result['passes'])==result['physical_executions']==2
    with store.Journal(api,root,'known-git').connection() as db:
        assert db.execute('SELECT count(*) FROM input_watch').fetchone()[0]==2
    target=['orchestrate-run','--resume-run','known-git','--workers','1']
    def hot(ok=True):
        before=trace.stat().st_size
        run=cli(root,*target,ok=ok)
        with trace.open('rb') as stream:
            stream.seek(before)
            commands=[json.loads(line).get('argv',[]) for line in stream if line.strip()]
        assert (run['head'],run['settled_native_seconds'])==(result['head'],result['settled_native_seconds'])
        return run,commands
    unchanged,commands=hot()
    assert unchanged['retained_groups_input_rechecks']==0 and unchanged['new_evidence_deep_reads']==0
    assert not any('show' in a or '--batch' in a for a in commands)
    assert any('cat-file' in a and any(v.startswith('--batch-check') for v in a) for a in commands)
    info=(root/'dynamic.json').stat()
    os.utime(root/'dynamic.json',ns=(info.st_atime_ns,info.st_mtime_ns+2_000_000_000))
    same,commands=hot()
    assert same['retained_groups_input_rechecks']==2 and any('--batch' in a for a in commands)
    assert hot()[0]['retained_groups_input_rechecks']==0
    # Both paths remain in Git. Replacement alters actual bytes read for one
    # of them, while the named original blob ID and its ordinary path survive.
    original=git('rev-parse','HEAD:shared.py')
    new=git('rev-parse','HEAD:tests/test_feature.py')
    git('replace',original,new)
    replaced,commands=hot(ok=False)
    assert len(replaced['changed_inputs'])==2 and any('--batch' in a for a in commands)
    git('replace','-d',original)
    git('branch','-m','held-in-fixture')
    missing,_=hot(ok=False)
    assert len(missing['changed_inputs'])==2 and missing['old_evidence_deep_reads']==0


@pytest.mark.skipif(os.name!='nt',reason='Measures a real large scoped native pytest process')
def test_actual_664_nodes_settle_one_member_while_outer_run_is_partial(actual_root):
    root=actual_root
    put(root,'tests/test_feature.py',"import pytest\n"
        "@pytest.mark.parametrize('index',range(664),ids=lambda n:'case-'+str(n)+'-'+'x'*310)\n"
        "def test_native(index):\n    assert index>=0\n")
    created=cli(root,'orchestrate-run','--new-run','large','--all-members','--allow-waivers','--receipt-action','create')
    a,b=sorted(created['members'])
    target=['--resume-run','large','--expect-version',created['source_version']]
    returned=cli(root,'orchestrate-run',*target,'--instance',a,'--workers','1',ok=False)
    detail=returned['attempts'][0]['detail']
    assert returned['status']=='partial' and returned['passes']==[a] and returned['pending']==[b]
    assert detail['exit']['exit_code']==0 and detail['nodes']==664
    assert detail['phases']==dict.fromkeys(('setup','call','teardown'),664)
    assert returned['physical_executions']==returned['new_evidence_deep_reads']==1 and detail['report_bytes']>1_000_000
    assert cli(root,'admit',*target,release_entry=True,ok=False)['pending']==[b]
    cli(root,'orchestrate-run',*target,'--receipt-action','waive','--exception-target',b,
        '--request-id','fixture-exception','--reason','Explicitly measure only the first consumer')
    approved=cli(root,'admit',*target,release_entry=True)
    assert approved['actual_passes']==approved['waived']==1 and approved['status']=='admitted-with-waivers'
    assert cli(root,'check',release_entry=True)['head']==approved['head']
    report=next((root/'logs/receipt-runs/large/attempts').glob('*/case-report.json'))
    report.write_bytes(report.read_bytes()[:-13])
    assert cli(root,'check',release_entry=True,ok=False)['status']=='blocked'


@pytest.mark.skipif(os.name!='nt',reason='Uses genuine native pytest error states')
@pytest.mark.parametrize('phase',['collection','setup','teardown'])
def test_native_environment_errors_preserve_exit_and_settle_without_assertion_credit(actual_root,phase):
    root=actual_root
    if phase=='collection':
        source="raise RuntimeError('fixture collection failure')\n"
    else:
        statements="    yield\n" if phase=='teardown' else ''
        source="import pytest\n@pytest.fixture(autouse=True)\ndef broken():\n"+statements+"    raise RuntimeError('fixture error')\n"
    put(root,'tests/test_feature.py',source+"def test_native():\n    assert True\n")
    run=cli(root,'orchestrate-run','--new-run','errors','--target','tests/test_feature.py','--workers','1',ok=False)
    assert not run['passes'] and not run['active_or_unsettled']
    first=run['attempts'][0]
    assert first['native_outcome']=='execution-error' and first['detail']['cause']=='pytest-'+phase
    assert first['detail']['exit']['exit_code']==(2 if phase=='collection' else 1) and first['cost']>0
    assert all(not m['failure_open'] for m in run['members'].values())


def cut_fixture(root):
    """Instrument only the disposable repository. No fault switch in the real CLI."""
    file=root/'scripts/skill_baseline.py'
    marker="if __name__ == '__main__':\n    if len(sys.argv)"
    inject="""if __name__ == '__main__' and sys.argv[1:2]==['orchestrate-run'] and os.getenv('RECEIPT_FIXTURE_CUT'):
    from skill_receipt_store import Journal
    cut=os.environ['RECEIPT_FIXTURE_CUT']
    ordinary_atomic=atomic
    def cut_atomic(path,*args,**kwargs):
        if cut=='observation-write-error' and path.name=='end-inputs.json':
            raise PermissionError('private end-input witness write denied')
        result=ordinary_atomic(path,*args,**kwargs)
        if cut=='interrupted-budget-end' and path.name=='process.json':
            from skill_baseline_scheduler import CANCELLATION
            CANCELLATION.get().set()
        if cut=='interrupted-budget-end' and path.name=='budget-end.json':
            os._exit(71)
        if path.name==cut:
            os._exit(71)
        return result
    atomic=cut_atomic
    if cut=='observation-hard-stop':
        import skill_receipt_native
        def stop_observation(*args):
            os._exit(72)
        skill_receipt_native.observe_end=stop_observation
    if cut in ('reserve','settle'):
        original=getattr(Journal,cut)
        def interrupted(self,*args,**kwargs):
            original(self,*args,**kwargs)
            os._exit(71)
        setattr(Journal,cut,interrupted)
"""
    text=file.read_text(encoding='utf-8')
    assert text.count(marker)==1
    file.write_text(text.replace(marker,inject+'\n'+marker),encoding='utf-8',newline='\n')
    fixture_reader_pin(root)


def fixture_reader_pin(root):
    import hashlib
    from skill_admission_release import READER_FILES
    digest=hashlib.sha256()
    for name in READER_FILES:
        digest.update(name.encode()+b'\0'+hashlib.sha256((root/'scripts'/name).read_bytes()).digest())
    import re
    pin=root/'scripts/skill_admission_release.py'
    pin.write_text(re.sub(r"READER_SHA256 = '[a-f0-9]{64}'","READER_SHA256 = '"+digest.hexdigest()+"'",
                   pin.read_text(encoding='utf-8')),encoding='utf-8',newline='\n')


@pytest.mark.skipif(os.name!='nt',reason='Authenticates genuine Windows supervisor and native charge')
@pytest.mark.parametrize('failure',['observation-write-error','observation-hard-stop','supervision.json','corrupt-terminal','corrupt-charge'])
def test_supervised_exit_survives_failed_end_observation_without_pass(actual_root,failure):
    root=actual_root
    cut_fixture(root)
    cut='observation-hard-stop' if failure.startswith('corrupt-') else failure
    proc=subprocess.run([sys.executable,'-X','utf8','-B',str(root/'scripts/skill_baseline.py'),'orchestrate-run',
                         '--new-run','lost-probe','--target','tests/test_feature.py','--workers','1'],
                        cwd=root,env={**os.environ,'RECEIPT_FIXTURE_CUT':cut},capture_output=True,encoding='utf-8',timeout=120)
    assert proc.returncode=={'observation-hard-stop':72,'supervision.json':71}.get(cut,1)
    target=['orchestrate-run','--resume-run','lost-probe']
    first=cli(root,*target,'--receipt-action','status')['attempts'][0]
    output=root/'logs/receipt-runs/lost-probe/attempts'/first['id']
    supervision=api.read_json(output/'supervision.json')
    terminal=supervision['terminal']
    if cut=='supervision.json':
        assert terminal['resources'] and not (output/'resources.json').exists()
    assert terminal['exit']['exit_code']==0 and terminal['exit']['native_charge']['spent']>0
    assert (terminal['attempt'],terminal['run'],terminal['nonce'])==(first['id'],'lost-probe',api.read_json(output/'request.json')['nonce'])
    assert all(supervision[k] for k in ('job_drained','job_handle_closed','reader_complete'))
    if failure.startswith('corrupt-'):
        if failure=='corrupt-terminal':
            terminal['nonce']='unrelated observation'
        else:
            terminal['exit']['native_charge']['prior']={'spent':-1,'failures':0}
        api.atomic(output/'supervision.json',supervision,replace=True)
        blocked=cli(root,*target,'--receipt-action','recover')
        assert blocked['active_or_unsettled']==[first['id']] and not blocked['passes']
        assert not (output/'exit.json').exists() and blocked['settled_native_seconds']==0
        return
    reconciled=cli(root,*target,'--receipt-action','recover')
    original=reconciled['attempts'][0]
    assert not reconciled['passes'] and not reconciled['active_or_unsettled']
    assert original['native_outcome']=='inadmissible' and original['detail']['cause']=='end-input-observation-unavailable'
    assert original['detail']['exit']==terminal['exit']==api.read_json(output/'exit.json')
    assert original['cost']==terminal['exit']['native_charge']['spent'] and original['end_bank']['failures']==0
    assert original['detail']['scratch']=='removed' and original['detail']['channel_closed']['state']=='exclusive-bind-confirmed'
    if failure=='observation-write-error':
        assert original['detail']['end_input_error']['error_type']=='PermissionError'
    second=cli(root,*target,'--receipt-action','recover')
    assert second['head']==reconciled['head'] and second['settled_native_seconds']==original['cost']
    complete=cli(root,*target,'--workers','1')
    assert len(complete['passes'])==2 and len(complete['attempts'])==2
    assert complete['attempts'][1]['prior']==original['end_bank'] and complete['attempts'][1]['id']!=first['id']


@pytest.mark.skipif(os.name!='nt',reason='Uses real native receipts and the released publication entry')
def test_publication_crash_after_staging_and_revoke_before_activation(actual_root):
    root=actual_root
    module=root/'scripts/skill_receipt_release.py'
    marker="        if certificate['scope']=='targeted':"
    intervention="""        cut=os.getenv('FIXTURE_PUBLICATION_BOUNDARY')
        if cut=='stop':
            os._exit(74)
        if cut=='wait':
            (root/'logs/staged.fixture').touch()
            limit=time.monotonic()+60
            while not (root/'logs/continue.fixture').exists():
                if time.monotonic()>=limit:raise ValueError('fixture-publication-timeout')
                time.sleep(.03)
"""
    code=module.read_text(encoding='utf-8')
    assert code.count(marker)==1
    module.write_text(code.replace(marker,intervention+marker),encoding='utf-8',newline='\n')
    fixture_reader_pin(root)
    initial=cli(root,'orchestrate-run','--new-run','stage','--all-members','--allow-waivers','--receipt-action','create')
    a,b=sorted(initial['members'])
    target=['--resume-run','stage','--expect-version',initial['source_version']]
    event=['orchestrate-run',*target,'--receipt-action']
    cli(root,*event,'waive','--exception-target',a,'--request-id','grant','--reason','Exact fixture exception')
    paid=cli(root,'orchestrate-run',*target,'--instance',b,'--workers','1')
    journal=store.Journal(api,root,'stage')
    cmd=[sys.executable,'-X','utf8','-B',str(root/'scripts/skill_admission_release.py'),'admit',*target]
    stopped=subprocess.run(cmd,cwd=root,env={**os.environ,'FIXTURE_PUBLICATION_BOUNDARY':'stop'},timeout=60)
    assert stopped.returncode==74 and not api.current(root)
    with journal.connection() as db:
        first_ref=json.loads(db.execute('SELECT reference FROM certificate WHERE head=?',(paid['head'],)).fetchone()[0])
    repaired=cli(root,'admit',*target,release_entry=True)
    assert repaired['reference']==first_ref and repaired['head']==paid['head']
    with journal.connection() as db:
        assert db.execute('SELECT count(*) FROM certificate').fetchone()[0]==1
    with subprocess.Popen(cmd,cwd=root,env={**os.environ,'FIXTURE_PUBLICATION_BOUNDARY':'wait'},
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8') as controller:
        try:
            deadline=time.monotonic()+45
            while not (root/'logs/staged.fixture').exists():
                assert controller.poll() is None and time.monotonic()<deadline
                time.sleep(.03)
            revoked=cli(root,*event,'revoke','--exception-target',a,'--revoke-request','grant',
                        '--request-id','withdraw','--reason','Recheck with the actual instance')
        finally:
            (root/'logs/continue.fixture').touch()
        stdout,stderr=controller.communicate(timeout=60)
        result=json.loads(stdout.splitlines()[-1])
        assert controller.returncode==1 and result['status']=='blocked' and result['head']==revoked['head'],stderr
    assert result['pending']==[a] and paid['settled_native_seconds']==audit(journal)['settled_native_seconds']
    assert cli(root,'check',release_entry=True,ok=False)['status']=='blocked'
    finished=cli(root,'orchestrate-run',*target,'--workers','1')
    final=cli(root,'admit',*target,release_entry=True)
    assert final['head']==finished['head'] and final['actual_passes']==2 and final['reference']!=first_ref
    assert cli(root,'check',release_entry=True)['head']==final['head']


def test_crashed_creation_is_invisible_and_same_id_has_one_publisher(actual_root):
    root=actual_root
    implementation=root/'scripts/skill_receipt_store.py'
    source=implementation.read_text(encoding='utf-8')
    marker='                    db.executescript(DDL)'
    assert source.count(marker)==1
    cut="                    if os.getenv('FIXTURE_CREATION_STOP'):\n                        os._exit(72)\n"
    implementation.write_text(source.replace(marker,cut+marker),encoding='utf-8',newline='\n')
    fixture_reader_pin(root)
    opts=['--target','tests/test_feature.py','--receipt-action','create']
    live=cli(root,'orchestrate-run','--new-run','visible',*opts)
    command=[sys.executable,'-X','utf8','-B',str(root/'scripts/skill_baseline.py'),'orchestrate-run','--new-run','interrupted',*opts]
    failed=subprocess.run(command,cwd=root,env={**os.environ,'FIXTURE_CREATION_STOP':'1'},timeout=60)
    assert failed.returncode==72 and not (root/'logs/receipt-runs/interrupted').exists()
    assert list((root/'logs/receipt-run-creation/pending').glob('interrupted-*/journal.sqlite'))
    current=cli(root,'orchestrate-run','--resume-current','--receipt-action','status')
    assert (current['run_id'],current['head'])==('visible',live['head'])
    def compete(_):
        return subprocess.run(command,cwd=root,capture_output=True,encoding='utf-8',timeout=60)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results=list(workers.map(compete,range(2)))
    assert sorted(r.returncode for r in results)==[0,1]
    refused=next(r for r in results if r.returncode)
    assert 'receipt-run-id-already-published' in refused.stdout
    new=cli(root,'orchestrate-run','--resume-run','interrupted','--receipt-action','status')
    assert new['head']==0 and not new['attempts'] and new['settled_native_seconds']==0
    assert 'needs-one-compatible' in cli(root,'orchestrate-run','--resume-current','--receipt-action','status',ok=False)['reason']
    file=root/'logs/receipt-runs/interrupted/journal.sqlite'
    file.rename(file.with_name('damaged-fixture.sqlite'))
    assert 'current-unreadable' in cli(root,'orchestrate-run','--resume-current','--receipt-action','status',ok=False)['reason']
    assert cli(root,'orchestrate-run','--resume-run','visible','--receipt-action','status')['head']==live['head']


@pytest.mark.skipif(os.name!='nt',reason='Verifies the Windows operator token')
def test_operator_sid_ignores_current_directory_and_path(tmp_path,monkeypatch):
    import ctypes
    directory=ctypes.create_unicode_buffer(32768)
    assert 0<ctypes.windll.kernel32.GetSystemDirectoryW(directory,len(directory))<len(directory)
    powershell=Path(directory.value)/'WindowsPowerShell/v1.0/powershell.exe'
    expected=subprocess.check_output([str(powershell),'-NoProfile','-NonInteractive','-Command',
        '[Security.Principal.WindowsIdentity]::GetCurrent().User.Value'],encoding='ascii').strip()
    assert store.caller()==expected
    (tmp_path/'whoami.exe').write_bytes(b'private search-path decoy')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH',str(tmp_path))
    assert store.caller()==expected


@pytest.mark.skipif(os.name!='nt',reason='Requires one settled real Windows receipt')
def test_named_exception_respects_requested_scope_after_resolving_instance_slot_or_receipt(actual_root):
    root=actual_root
    created=cli(root,'orchestrate-run','--new-run','restricted','--all-members','--allow-waivers','--receipt-action','create')
    ids={m['consumer']:oid for oid,m in created['members'].items()}
    quick,vdd=ids['quick-dev'],ids['vdd']
    mode=['orchestrate-run','--resume-run','restricted','--expect-version',created['source_version']]
    event=['--receipt-action','waive','--request-id','scope-test','--reason','Exact audit scope']
    restricted=['--skill','quick-dev','--instance',quick]
    before=cli(root,*mode,*restricted,*event,'--exception-target',vdd,ok=False)
    assert 'outside-requested-scope' in before['reason']
    assert cli(root,*mode,'--receipt-action','status')['head']==created['head']==0
    native=cli(root,*mode,'--instance',vdd,'--workers','1',ok=False)
    member=native['members'][vdd]
    for target in (vdd,member['slot'],member['history'][0]['id']):
        refused=cli(root,*mode,*restricted,*event,'--exception-target',target,ok=False)
        assert 'outside-requested-scope' in refused['reason']
    after=cli(root,*mode,'--receipt-action','status')
    assert (after['head'],after['settled_native_seconds'],after['events'])==(native['head'],native['settled_native_seconds'],[])
    allowed=cli(root,*mode,*event,'--exception-target',member['history'][0]['id'])
    assert allowed['events'][0]['instance']==vdd and allowed['passes']==[vdd]


@pytest.mark.skipif(os.name!='nt',reason='Exercises the actual private Windows Job')
@pytest.mark.parametrize('boundary',['reserve','process.json','exit.json','budget-end.json','scratch-cleanup.json','settle',
                                      'interrupted-budget-end'])
def test_actual_process_death_and_reentry_at_native_boundaries(actual_root,boundary):
    root=actual_root
    cut_fixture(root)
    entry=root/'scripts/skill_baseline.py'
    cut=subprocess.run([sys.executable,'-X','utf8','-B',str(entry),'orchestrate-run','--new-run','cut',
                        '--target','tests/test_feature.py','--workers','1'],cwd=root,capture_output=True,
                       encoding='utf-8',timeout=120,env={**os.environ,'RECEIPT_FIXTURE_CUT':boundary})
    assert cut.returncode==71,cut.stdout[-1200:]+cut.stderr[-300:]
    mode=['orchestrate-run','--resume-run','cut']
    before=cli(root,*mode,'--receipt-action','status')
    first=before['attempts'][0]['id']
    recovery=cli(root,*mode,'--receipt-action','recover')
    if boundary=='process.json':
        assert recovery['active_or_unsettled']==[first] and not recovery['passes']
        assert len(cli(root,*mode,ok=False)['attempts'])==1
        return
    if boundary=='interrupted-budget-end':
        assert recovery['recovery'][first]=='settled-interruption'
        original=recovery['attempts'][0]
        assert original['state']=='settled' and original['native_outcome']=='interrupted'
        assert original['detail']['exit']['timeout']=='controller-cancelled'
        assert not recovery['passes'] and not recovery['active_or_unsettled']
        assert 0<original['cost']<1800 and original['end_bank']['failures']==1
        assert not (root/'logs/receipt-runs/cut/operations'/first/'end-inputs.json').exists()
        after=cli(root,*mode,'--workers','1')
        assert len(after['attempts'])==2 and after['attempts'][1]['id']!=first
        assert after['attempts'][1]['prior']==original['end_bank'] and len(after['passes'])==2
        assert after['settled_native_seconds']==sum(a['cost'] for a in after['attempts'])
        return
    after=cli(root,*mode,'--workers','1')
    assert after['physical_executions']==1 and len(after['passes'])==2
    if boundary=='reserve':
        assert after['attempts'][0]['state']=='unstarted' and after['attempts'][0]['cost']==0
        assert len(after['attempts'])==2 and after['attempts'][1]['id']!=first
    else:
        assert [a['id'] for a in after['attempts']]==[first]
        assert recovery['settled_native_seconds']==after['settled_native_seconds']>0
    assert not after['active_or_unsettled'] and not after['resource_issues']


@pytest.mark.skipif(os.name!='nt',reason='Exercises the Windows native collector and both released readers')
def test_actual_failed_member_two_confirmations_and_protected_readback(actual_root):
    root=actual_root
    # This fixture's deliberate transient failure is isolated from production.
    put(root,'tests/test_feature.py',"from pathlib import Path\ndef test_native():\n"
        "    marker=Path('logs/fixture-transient')\n    first=not marker.exists()\n"
        "    marker.touch()\n    assert not first\n")
    run=cli(root,'orchestrate-run','--new-run','protected','--all-members','--allow-waivers','--receipt-action','create')
    a,b=sorted(run['members'])
    mode=['--resume-run','protected','--expect-version',run['source_version']]
    red=cli(root,'orchestrate-run',*mode,'--instance',a,ok=False)
    assert red['members'][a]['state']=='failed' and red['members'][b]['state']=='unexecuted'
    green=cli(root,'orchestrate-run',*mode,ok=False)
    assert green['passes']==[b] and green['members'][a]['failure_open']
    assert cli(root,'admit',*mode,release_entry=True,ok=False)['pending']==[a]
    cli(root,'orchestrate-run',*mode,'--receipt-action','waive','--exception-target',a,'--request-id','exp','--reason','Scoped exception')
    assert cli(root,'admit',*mode,release_entry=True)['status']=='admitted-with-waivers'
    cli(root,'orchestrate-run',*mode,'--receipt-action','revoke','--exception-target',a,'--request-id','revoke',
        '--revoke-request','exp','--reason','Confirm the original failure')
    second=cli(root,'orchestrate-run',*mode,ok=False)
    assert second['members'][a]['review_eligible']
    ref=second['attempts'][-1]['proof']
    put(root,'logs/review.json',json.dumps({'prefix':second['members'][a]['history_sha256'],
        'impact':'Inspected the original failed member and its two distinct subsequent passes.','protection':[ref]}))
    closed=cli(root,'orchestrate-run',*mode,'--receipt-action','review','--exception-target',a,
               '--request-id','reviewed','--reason','Reviewed exact member','--review-file','logs/review.json')
    assert len(closed['passes'])==2 and closed['physical_executions']==3
    assert cli(root,'admit',*mode,release_entry=True)['status']=='all-tested'
    assert cli(root,'check',release_entry=True)['actual_passes']==2


def update_row(root,edit):
    policy=api.read_json(root/api.POLICY)
    edit(policy['catalog']['targets'][0])
    api.atomic(root/api.POLICY,policy,replace=True)


@pytest.mark.skipif(os.name!='nt', reason='Runs the released Windows collector')
def test_first_receipt_creates_owned_logs_without_changing_root_namespace(actual_root):
    root = actual_root
    (root/'logs/history-fixture.json').rename(root/'fixture-history.json')
    (root/'logs').rmdir()
    history_file = root / api.policy(root)['bootstrap_history']
    history = api.read_json(history_file)
    for skill in history['skills'].values():
        skill['source_analysis']['path'] = 'fixture-history.json'
    api.atomic(history_file, history, replace=True)
    update_row(root, lambda row: row['dependency_contract']['namespace_roots'].append(
        {'path':'.', 'recursive':False, 'kind':'python'}))
    target = ['--target','tests/test_feature.py']
    preview = cli(root,'orchestrate-run','--new-run','first',*target,'--receipt-action','preview')
    assert not (root/'logs').exists()
    result = cli(root,'orchestrate-run','--new-run','first',*target,'--workers','1')
    assert result['input_fingerprint']==preview['input_fingerprint'] and len(result['passes'])==2
    put(root,'added_import.py','VALUE = 3\n')
    changed = cli(root,'orchestrate-run','--resume-run','first',*target,ok=False)
    assert 'member-input-changed' in changed['changed_inputs'][0]['cause']
    assert changed['physical_executions']==result['physical_executions']==1


@pytest.mark.skipif(os.name!='nt', reason='Requires authenticated Windows terminal and charge')
def test_missing_returned_report_needs_confirmed_owner_and_a_new_attempt(actual_root):
    root = actual_root
    marker = "    result=output/'attempt.json'"
    private_edit(root,'skill_receipt_native.py',marker,
        "    if (journal.root/'logs/drop-report').exists():\n        (output/'case-report.json').unlink(missing_ok=True)\n"+marker)
    fault = put(root,'logs/drop-report','1')
    mode = ['--resume-run','missing-return']
    first = cli(root,'orchestrate-run','--new-run','missing-return','--target','tests/test_feature.py',ok=False)
    old = first['attempts'][0]
    assert first['control']=='receipt-due' and first['active_or_unsettled']==[old['id']]
    fault.unlink()
    output = root/store.AREA/'missing-return'/'attempts'/old['id']
    terminal = output/'supervision.json'
    original = terminal.read_bytes()
    altered = json.loads(original)
    altered['terminal']['attempt'] = 'unrelated'
    api.atomic(terminal,altered,replace=True)
    held = cli(root,'orchestrate-run',*mode,'--receipt-action','recover')
    assert held['active_or_unsettled']==[old['id']] and len(held['attempts'])==1 and not held['passes']
    terminal.write_bytes(original)
    recovered = cli(root,'orchestrate-run',*mode,'--receipt-action','recover')
    assert recovered['recovery'][old['id']]=='settled-evidence-missing'
    assert recovered['settled_native_seconds']==api.read_json(output/'exit.json')['native_charge']['spent']>0
    assert not recovered['resource_issues'] and not recovered['passes']
    cli(root,'orchestrate-run',*mode,'--receipt-action','continue')
    retry = cli(root,'orchestrate-run',*mode,'--workers','1')
    assert len(retry['passes'])==2 and retry['old_evidence_deep_reads']==0
    assert retry['attempts'][1]['id']!=old['id'] and retry['attempts'][1]['prior']==recovered['attempts'][0]['end_bank']
    assert cli(root,'admit',*mode,release_entry=True)['physical_attempts_verified']==2


@pytest.mark.skipif(os.name!='nt', reason='Runs the released Windows collector and admission reader')
def test_lost_paid_report_retires_pass_without_recharging(actual_root):
    root = actual_root
    mode = ['--resume-run','lost-paid']
    first = cli(root,'orchestrate-run','--new-run','lost-paid','--target','tests/test_feature.py')
    assert cli(root,'admit',*mode,release_entry=True)['status']=='all-tested'
    assert cli(root,'orchestrate-run',*mode)['old_evidence_deep_reads']==0
    old = first['attempts'][0]
    report = root/store.AREA/'lost-paid'/'attempts'/old['id']/'case-report.json'
    original = report.read_bytes()
    report.unlink()
    assert cli(root,'check',*mode,release_entry=True,ok=False)['status']=='blocked'
    lost = cli(root,'orchestrate-run',*mode,ok=False)
    assert not lost['passes'] and len(lost['attempts'])==1 and lost['settled_native_seconds']==old['cost']
    assert all(m['history'][0]['original_outcome']=='passed' and m['state']=='evidence-missing' for m in lost['members'].values())
    retry = cli(root,'orchestrate-run',*mode)
    assert retry['old_evidence_deep_reads']==0 and retry['attempts'][1]['prior']==old['end_bank']
    assert cli(root,'admit',*mode,release_entry=True)['physical_attempts_verified']==2
    assert cli(root,'check',*mode,release_entry=True)['actual_passes']==2 and not report.exists()
    report.write_bytes(original)
    assert cli(root,'check',*mode,release_entry=True)['head']==retry['head']


def private_edit(root,module,before,after):
    file=root/'scripts'/module
    source=file.read_text(encoding='utf-8')
    assert source.count(before)==1,before
    file.write_text(source.replace(before,after),encoding='utf-8',newline='\n')
    fixture_reader_pin(root)


def test_current_variants_match_real_inputs_and_equal_metadata_changes(actual_root):
    root=actual_root
    put(root,'reason','before')
    update_row(root,lambda row:row['dependency_contract'].update(data=['reason']))
    args=['orchestrate-run','--all-members','--receipt-action','create']
    a=cli(root,*args,'--new-run','variant-a')
    (root/'reason').write_bytes(b'second')
    b=cli(root,*args,'--new-run','variant-b')
    assert a['source_version']==b['source_version'] and a['input_fingerprint']!=b['input_fingerprint']
    current=cli(root,'orchestrate-run','--resume-current','--receipt-action','status')
    assert current['run_id']=='variant-b'
    group=cli(root,'orchestrate-run','--resume-run','variant-a',ok=False)['groups_observed'][0]
    assert 'member-input-changed' in group['reason']
    target=['orchestrate-run','--resume-run','variant-b']
    result=cli(root,*target)
    assert len(result['observed_process_starts'])==result['settled_physical_proofs']==1
    file=root/'reason'
    metadata=file.stat()
    file.write_bytes(b'edited')
    os.utime(file,ns=(metadata.st_atime_ns,metadata.st_mtime_ns))
    changed=cli(root,*target,ok=False)
    assert changed['head']==result['head'] and changed['changed_inputs'] and changed['old_evidence_deep_reads']==0
    file.write_bytes(b'second')
    put(root,'conftest.py','def pytest_configure(config):\n    pass\n')
    assert cli(root,*target,ok=False)['changed_inputs']
    (root/'conftest.py').unlink()
    assert not cli(root,*target)['changed_inputs']


def test_middle_of_observation_cannot_certify_later_bytes(actual_root):
    root=actual_root
    put(root,'description','before')
    update_row(root,lambda row:row['dependency_contract'].update(data=['description']))
    marker="        facts['signature']=input_identity(api,current)"
    private_edit(root,'skill_receipt_native.py',marker,marker+
        "\n        file=root/'description'\n        stamp=file.stat()\n        file.write_bytes(b'edited')"
        "\n        os.utime(file,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))")
    earned=cli(root,'orchestrate-run','--new-run','middle','--all-members',ok=False)
    assert earned['attempts'][0]['native_outcome']=='inadmissible' and not earned['passes']
    journal=store.Journal(api,root,'middle')
    with journal.connection() as db:
        assert not db.execute('SELECT * FROM input_watch').fetchall()
    changed=cli(root,'orchestrate-run','--resume-run','middle',ok=False)
    assert 'input-changed' in changed['groups_observed'][0]['reason']
    assert changed['head']==earned['head'] and changed['physical_executions']==1
    assert cli(root,'admit','--resume-run','middle',release_entry=True,ok=False)['pending']==earned['pending']


def test_unreserved_waiver_native_lease_and_operator_flags(actual_root):
    root=actual_root
    entry=['orchestrate-run','--new-run','waiver','--all-members','--allow-waivers']
    assert cli(root,*entry,'--reason','actionless typo',ok=False)['status']=='blocked'
    assert not (root/store.AREA/'waiver').exists()
    run=cli(root,*entry,'--receipt-action','create')
    a,b=sorted(run['members'])
    mode=['--resume-run','waiver','--expect-version',run['source_version']]
    assert cli(root,'orchestrate-run',*mode,'--receipt-action','cancel','--instance',a,ok=False)['status']=='blocked'
    for oid in (a,b):
        grant=cli(root,'orchestrate-run',*mode,'--receipt-action','waive','--exception-target',run['members'][oid]['slot'],
            '--request-id',oid,'--reason','Exact authorized fixture slot')
    assert grant['head']==2 and not grant['attempts']
    j=store.Journal(api,root,'waiver')
    from skill_baseline_scheduler import budget_lease
    key=j.bank_key(run['members'][a]['group'])
    with budget_lease(api,root,key,root/'logs/private-owner'):
        for command in (('orchestrate-run',*mode),('admit',*mode)):
            result=cli(root,*command,release_entry=command[0]=='admit',ok=False)
            assert result['resource_issues'] and result['head']==2 and not result.get('attempts')
    assert cli(root,'admit',*mode,release_entry=True)['waived']==2
    put(root,'shared.py','changed_dependency=True\n')
    assert cli(root,'orchestrate-run',*mode,ok=False)['changed_inputs']
    assert 'input-changed' in cli(root,'check',release_entry=True,ok=False)['reason']


def test_unknown_input_needs_exact_current_broad_snapshot_and_incidental_source(actual_root):
    root=actual_root
    update_row(root,lambda row:row['dependency_contract'].update(status='unknown'))
    result=cli(root,'orchestrate-run','--new-run','fresh-unknown','--all-members')
    assert result['physical_executions']==result['settled_physical_proofs']==len(result['passes'])==2
    assert cli(root,'admit','--resume-run','fresh-unknown',release_entry=True)['actual_passes']==2
    # The rule for incomplete declarations binds the original broad candidate,
    # including the actual orchestration source used by the public collector.
    with (root/'scripts/skill_baseline.py').open('a',encoding='utf-8') as stream:
        stream.write('\n# A new fixture candidate\n')
    fixture_reader_pin(root)
    drift=cli(root,'orchestrate-run','--resume-run','fresh-unknown',ok=False)
    assert len(drift['changed_inputs'])==2 and drift['old_evidence_deep_reads']==0
    file=put(root,'incidental.txt','fixture proof')
    def incidental(row):
        c=row['consumers'][0]
        row['required_by'].remove(c['consumer'])
        c.update(role='incidental',relationship='unrelated',unrelated_evidence={'source':'incidental.txt',
            'source_sha256':api.digest(file.read_bytes()),'reason':'Actual fixture evidence'})
    update_row(root,incidental)
    initial=cli(root,'orchestrate-run','--new-run','incidental','--all-members','--receipt-action','create')
    assert initial['required']==1 and len(initial['members'])==2
    file.write_text('different bytes',encoding='utf-8')
    assert 'incidental-evidence-changed' in cli(root,'orchestrate-run','--resume-run','incidental',
                                               '--receipt-action','status',ok=False)['reason']
    assert 'incidental-evidence-changed' in cli(root,'orchestrate-run','--new-run','changed','--all-members',
                                               '--receipt-action','preview',ok=False)['reason']


def test_fixed_git_preview_and_repair_requires_original_digest(actual_root):
    root=actual_root
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=root,encoding='utf-8').strip()
    asset=put(root,'payload.txt','private fixture bytes')
    git('add','payload.txt')
    git('-c','user.name=Fixture','-c','user.email=f@invalid','commit','-qm','fixture source')
    commit=git('rev-parse','HEAD')
    oid=git('rev-parse','HEAD:payload.txt')
    put(root,'revision.py',f"REV='{commit}'\n")
    declaration={'commit_from':{'source':'revision.py','constant':'REV'},'path':'payload.txt',
                 'sha256':'sha256:'+api.digest(asset.read_bytes())}
    spec=lambda row:row['environment_profile'].update(git_refs=[declaration])
    update_row(root,spec)
    blob=root/'.git/objects'/oid[:2]/oid[2:]
    hidden=root/'stored-private-fixture-object'
    blob.rename(hidden)
    try:
        mode=['orchestrate-run','--new-run','original-pin','--all-members']
        preview=cli(root,*mode,'--receipt-action','preview')
        issue=preview['preflight']['issues'][0]
        assert issue['cause']=='git-blob-unavailable' and commit+':payload.txt'==issue['detail']
        run=cli(root,*mode,'--receipt-action','create')
        blocked=cli(root,'orchestrate-run','--resume-run','original-pin',ok=False)
        assert not blocked['observed_process_starts'] and 'launch' in blocked['groups_observed'][0]['reason']
        del declaration['sha256']
        update_row(root,spec)
        unpinned=cli(root,'orchestrate-run','--new-run','unbound','--all-members','--receipt-action','create')
    finally:
        hidden.rename(blob)
    changed=cli(root,'orchestrate-run','--resume-run','unbound',ok=False)
    assert not changed['attempts'] and changed['required']==unpinned['required']==2
    declaration['sha256']='sha256:'+api.digest(asset.read_bytes())
    update_row(root,spec)
    good=cli(root,'orchestrate-run','--resume-run','original-pin')
    assert good['input_fingerprint']==run['input_fingerprint'] and good['required']==len(good['passes'])==2
    assert good['physical_executions']==1


def test_primary_prelaunch_error_and_owned_scratch_retry(actual_root):
    root=actual_root
    start='            return _run_unit_leased(root, target, out, channel, budget_key, recovery=recovery, frozen=frozen)'
    private_edit(root,'skill_baseline.py',start,
        "            if (root/'logs/force-no-dispatch').is_file():\n                raise ValueError('actual prelaunch fault')\n"+start)
    fail=put(root,'logs/force-no-dispatch','1')
    entry=['orchestrate-run','--resume-run','private-recovery']
    bad=cli(root,'orchestrate-run','--new-run','private-recovery','--all-members',ok=False)
    original=bad['attempts'][0]
    assert bad['physical_executions']==bad['settled_physical_proofs']==bad['settled_native_seconds']==0
    assert original['detail']['first_error']=='actual prelaunch fault' and not original['detail']['receipt_due']
    fail.unlink()
    cleared=cli(root,*entry,'--receipt-action','recover')
    assert cleared['attempts'][0]['id']==original['id'] and cleared['attempts'][0]['state']=='unstarted'
    marker='                api._remove_owned_scratch_tree(owner,owner)'
    private_edit(root,'skill_baseline_continuation.py',marker,
        "                if (root/'logs/refuse-scratch').is_file():\n                    raise PermissionError('private scratch is busy')\n"+marker)
    fail=put(root,'logs/refuse-scratch','1')
    debt=cli(root,*entry,ok=False)
    paid=debt['attempts'][1]
    out=root/store.AREA/'private-recovery'/'attempts'/paid['id']
    before=(out/'scratch-cleanup.json').read_bytes()
    refused=json.loads(before)
    assert refused['state']=='retained-cleanup-refused' and not (out/'attempt.json').exists()
    charge=api.read_json(out/'exit.json')['native_charge']['spent']
    assert debt['physical_executions']==1 and debt['settled_physical_proofs']==0 and charge>0
    fail.unlink()
    owner=Path(refused['owned_scratch']['owner_root'])
    tag=owner/'owner.json'
    original_tag=tag.read_bytes()
    api.atomic(tag,{'foreign':'private negative control'},replace=True)
    wrong=cli(root,*entry,'--receipt-action','recover')
    assert wrong['active_or_unsettled']==[paid['id']] and tag.exists()
    tag.write_bytes(original_tag)
    completed=cli(root,*entry,'--receipt-action','recover')
    assert len(completed['passes'])==2 and completed['attempts'][1]['id']==paid['id']
    assert completed['settled_native_seconds']==paid['prior']['spent']+charge and len(completed['attempts'])==2
    assert (out/'scratch-cleanup.json').read_bytes()==before and not owner.exists()
    assert api.read_json(out/'scratch-cleanup-retry.json')['original']['sha256']==api.digest(before)
    assert cli(root,'admit','--resume-run','private-recovery',release_entry=True)['actual_passes']==2


def wait_marker(path,proc):
    until=time.monotonic()+60
    while not path.exists():
        assert proc.poll() is None and time.monotonic()<until,path
        time.sleep(.025)


def test_competing_controllers_do_not_spend_stale_retry(actual_root):
    root=actual_root
    marker="                members=journal.reserve(aid,gid,job['members'],generation=job['generation'])"
    private_edit(root,'skill_receipt_run.py',marker,
        "                if __import__('os').environ.get('FIXTURE_WAIT_TO_RESERVE'):\n"
        "                    (root/'logs/waiter-ready').touch()\n"
        "                    until=time.monotonic()+90\n"
        "                    while not (root/'logs/release-waiter').exists():\n"
        "                        if time.monotonic()>until: raise ValueError('private-wait-timeout')\n"
        "                        time.sleep(.025)\n"+marker)
    put(root,'tests/test_feature.py',"import time\nfrom pathlib import Path\ndef test_native():\n"
        "    Path('logs/child-started').touch()\n    until=time.monotonic()+90\n"
        "    while not Path('logs/finish-child').exists():\n        assert time.monotonic()<until\n        time.sleep(.025)\n"
        "    assert False, 'controlled native assertion'\n")
    initial=cli(root,'orchestrate-run','--new-run','race','--all-members','--receipt-action','create')
    target=['orchestrate-run','--resume-run','race']
    cmd=[sys.executable,'-X','utf8','-B',str(root/'scripts/skill_baseline.py'),*target]
    kwargs={'cwd':root,'stdout':subprocess.PIPE,'stderr':subprocess.PIPE,'encoding':'utf-8'}
    with subprocess.Popen(cmd,env={**os.environ,'FIXTURE_WAIT_TO_RESERVE':'1'},**kwargs) as waiting:
        try:
            wait_marker(root/'logs/waiter-ready',waiting)
            with subprocess.Popen(cmd,**kwargs) as owner:
                try:
                    wait_marker(root/'logs/child-started',owner)
                    live=cli(root,*target,'--receipt-action','pause')
                    assert live['physical_executions']==1 and live['settled_physical_proofs']==0
                    started=live['observed_process_starts'][0]
                    assert live['active_or_unsettled']==[started['attempt']]
                finally:
                    (root/'logs/finish-child').touch()
                stdout,stderr=owner.communicate(timeout=60)
                paid=json.loads(stdout.splitlines()[-1])
                assert owner.returncode==1 and paid['attempts'][0]['native_outcome']=='failed',stderr
            resumed=cli(root,*target,'--receipt-action','continue')
        finally:
            (root/'logs/release-waiter').touch()
        stdout,stderr=waiting.communicate(timeout=60)
        result=json.loads(stdout.splitlines()[-1])
        assert waiting.returncode==1 and result['head']==resumed['head']>initial['head'],stderr
    assert len(result['attempts'])==1 and result['observed_process_starts']==[started]
    assert result['settled_native_seconds']==paid['settled_native_seconds']>0
    assert result['groups_observed'][0]['state']=='already-claimed-or-controlled'


def test_paid_a_then_distinct_b_has_separate_owner_charge_and_no_historical_read(actual_root):
    root=actual_root
    second='tests/test_second.py'
    put(root,second,'def test_second():\n    assert 2 + 3 == 5\n')
    policy=api.read_json(root/api.POLICY)
    row=deepcopy(policy['catalog']['targets'][0])
    row.update(selector=second,target_id=catalog.target_id(second))
    for c in row['consumers']:
        c['obligation_id']=catalog.obligation_id(row['target_id'],c['consumer'])
    policy['catalog']['targets'].append(row)
    api.atomic(root/api.POLICY,policy,replace=True)
    initial=cli(root,'orchestrate-run','--new-run','distinct','--all-members','--receipt-action','create')
    mode=['orchestrate-run','--resume-run','distinct']
    first=cli(root,*mode,'--target','tests/test_feature.py',ok=False)
    assert first['required']==4 and first['physical_executions']==len(first['attempts'])==1
    final=cli(root,*mode)
    a,b=final['attempts']
    assert a==first['attempts'][0] and (a['bank'],a['id'])!=(b['bank'],b['id'])
    assert a['bank']!=b['bank'] and a['id']!=b['id'] and a['gid']!=b['gid']
    assert b['prior']==a['prior']==store.EMPTY_BANK and a['cost']>0 and b['cost']>0
    assert final['settled_native_seconds']==a['cost']+b['cost'] and len(final['observed_process_starts'])==2
    assert final['old_evidence_deep_reads']==0 and final['new_evidence_deep_reads']==1 and len(final['passes'])==4
    assert cli(root,'admit','--resume-run','distinct',release_entry=True)['actual_passes']==initial['required']


def test_exact_receipt_grant_not_transferred_to_later_failure_and_exhausted_stops(actual_root):
    root=actual_root
    put(root,'tests/test_feature.py',"def test_native():\n    assert False, 'private native failure'\n")
    failed=cli(root,'orchestrate-run','--new-run','receipt-target','--all-members','--allow-waivers',ok=False)
    a,b=sorted(failed['members'])
    mode=['--resume-run','receipt-target','--expect-version',failed['source_version']]
    entry=['orchestrate-run',*mode]
    old=failed['members'][a]['history'][0]['id']
    # Issue the exact old-receipt decision after a new genuine outcome landed.
    fresh=cli(root,*entry,ok=False)
    assert fresh['physical_executions']==2 and fresh['members'][a]['budget_exhausted']
    granted=cli(root,*entry,'--receipt-action','waive','--exception-target',old,
        '--request-id','historical','--reason','Only the first private fixture result')
    assert not granted['waived'] and not granted['members'][a]['dispatchable'] and not granted['members'][b]['dispatchable']
    assert granted['events'][-1]['target']==old and len(granted['members'][a]['history'])==2
    blocked=cli(root,'admit',*mode,release_entry=True,ok=False)
    assert blocked['head']==granted['head'] and sorted(blocked['pending'])==[a,b]


def test_revocation_completes_during_deep_publication_and_reader_reports_current_head(actual_root):
    root=actual_root
    marker="        verified=native.verify(journal,attempt['id'],attempt['proof'])"
    private_edit(root,'skill_receipt_release.py',marker,
        "        if os.getenv('FIXTURE_DEEP_PUBLICATION'):\n"
        "            (root/'logs/deep-started').touch()\n"
        "            until=time.monotonic()+75\n"
        "            while not (root/'logs/finish-deep').exists():\n"
        "                if time.monotonic()>until:raise ValueError('private deep wait')\n"
        "                time.sleep(.025)\n"+marker)
    run=cli(root,'orchestrate-run','--new-run','release-race','--all-members','--allow-waivers','--receipt-action','create')
    a,b=sorted(run['members'])
    mode=['--resume-run','release-race','--expect-version',run['source_version']]
    cli(root,'orchestrate-run',*mode,'--receipt-action','waive','--exception-target',a,'--request-id','grant','--reason','Only a')
    paid=cli(root,'orchestrate-run',*mode,'--instance',b)
    cli(root,'admit',*mode,release_entry=True)
    cmd=[sys.executable,'-X','utf8','-B',str(root/'scripts/skill_admission_release.py'),'admit',*mode]
    with subprocess.Popen(cmd,cwd=root,env={**os.environ,'FIXTURE_DEEP_PUBLICATION':'1'},
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8') as writer:
        try:
            wait_marker(root/'logs/deep-started',writer)
            revoked=cli(root,'orchestrate-run',*mode,'--receipt-action','revoke','--exception-target',a,
                        '--request-id','withdraw','--revoke-request','grant','--reason','Exact withdrawal')
            assert writer.poll() is None and revoked['head']==paid['head']+1
        finally:
            (root/'logs/finish-deep').touch()
        out,err=writer.communicate(timeout=60)
        refused=json.loads(out.splitlines()[-1])
        assert writer.returncode==1 and refused['head']==revoked['head'] and refused['pending']==[a],err
    current=cli(root,'check',release_entry=True,ok=False)
    assert current['head']==revoked['head'] and current['pending']==[a] and current['debts']==[] and current['resource_issues']==[]


def test_due_transition_while_paused_and_uncertain_reservation_is_local(tmp_path):
    j=journal(tmp_path)
    assert j.reserve('uncertain','g',['a'])
    work,out=native.locations(j,'uncertain')
    out.mkdir(parents=True)
    assert runner.recover(j)['uncertain']=='owner-or-execution-unknown'
    assert j.reserve('sibling','q',['c'])
    j.phase('sibling','reserved','launching')
    j.debt('sibling','same diagnostic',due=False)
    with j.connection(write=True) as db:
        db.execute("UPDATE run SET control='paused'")
        j.touch(db)
    j.debt('sibling','same diagnostic',due=True)
    result=audit(j)
    assert result['control']=='paused' and result['attempts'][1]['detail']['receipt_due']
    assert result['attempts'][0]['id']=='uncertain' and list(work.glob('zero-dispatch.json'))==[]


def test_formal_candidate_bytes_are_shared_within_each_boundary(actual_root,monkeypatch):
    root=actual_root
    fixture_policy(root,shared=False)
    marker="    with file.open('rb') as stream:\n        size=os.fstat(stream.fileno()).st_size"
    private_edit(root,'skill_baseline_evidence.py',marker,
        "    if 'receipt_run' in reference and os.getenv('PRIVATE_COUNT_CANDIDATES'):\n"
        "        with (root/'logs/candidate-count').open('a') as counter:counter.write(reference['sha256']+'\\n')\n"+marker)
    actual=cli(root,'orchestrate-run','--new-run','candidate-cache','--all-members')
    assert actual['physical_executions']==2
    monkeypatch.setenv('PRIVATE_COUNT_CANDIDATES','1')
    released=cli(root,'admit','--resume-run','candidate-cache',release_entry=True)
    counter=root/'logs/candidate-count'
    counts=counter.read_text().splitlines()
    assert [m['native_deep_reads'] for m in released['verification']]==[2,2] and len(counts)==2 and len(set(counts))==1
    assert cli(root,'check',release_entry=True)['actual_passes']==2 and len(counter.read_text().splitlines())==3
    from skill_baseline_evidence import retained_candidate_views,read_candidate
    with retained_candidate_views():
        ref=released['candidate']
        read_candidate(api,root,ref)
        file=root/ref['path']
        stamp=file.stat()
        payload=file.read_bytes()
        file.write_bytes(b' '+payload[1:])
        os.utime(file,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        with pytest.raises(ValueError,match='shared-candidate-corrupt'):
            read_candidate(api,root,ref)


def test_actual_captured_subject_mismatch_never_starts_or_publishes(actual_root):
    root=actual_root
    marker='    return out\n\n\ndef bootstrap_history(root, enrolled):'
    private_edit(root,'skill_baseline.py',marker,
        "    if (root/'logs/wrong-subject').exists():\n"
        "        next(iter(out['skills'].values()))['fingerprint']['sha256']='0'*64\n"+marker)
    run=cli(root,'orchestrate-run','--new-run','subject','--all-members','--allow-waivers','--receipt-action','create')
    mode=['--resume-run','subject','--expect-version',run['source_version']]
    put(root,'logs/wrong-subject','private injected producer mismatch')
    assert 'captured-subject-mismatch' in cli(root,'orchestrate-run',*mode,ok=False)['reason']
    assert not cli(root,'orchestrate-run',*mode,'--receipt-action','status')['attempts']
    for member in run['members']:
        cli(root,'orchestrate-run',*mode,'--receipt-action','waive','--exception-target',member,
            '--request-id',member,'--reason','Private missing slot')
    assert 'captured-subject-mismatch' in cli(root,'admit',*mode,release_entry=True,ok=False)['reason']
    assert not api.current(root)
