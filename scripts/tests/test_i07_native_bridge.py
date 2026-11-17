"""ADR-0041/0062: real v2 failure to current native original-bank consumers."""
from pathlib import Path
import copy
import json
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]
import skill_baseline as api
import skill_baseline_continuation as c
import skill_baseline_evidence as e
import skill_baseline_native_bridge as bridge
import skill_baseline_catalog as catalog
from scripts.tests.test_skill_baseline import candidate_file, invoke, put
from scripts.tests.test_skill_baseline_continuation import _root, _run

TARGET = 'tests/test_feature.py'


def recorded_invoke(root,*args):
    result=invoke(root,*args)
    file=root/'logs/native-bridge-cli-receipts.jsonl'
    with file.open('ab') as stream:
        stream.write(api.wire({'argv':list(args),'exit_code':result.returncode,
            'stdout':result.stdout,'stderr':result.stderr,'authorizes':[]})+b'\n')
    return result


def pair(directory,*,metadata='complete',parameterized=False,single_consumer=False):
    owner, _, _ = _root(directory/'owner')
    current, _, _ = _root(directory/'current')
    # Identical permanent assertions: only the implementation differs.
    for root in (owner, current):
        feature=root/TARGET
        feature.write_bytes(feature.read_bytes()+b'    from shared import VALUE\n    assert VALUE == 1\n')
    assert (owner/TARGET).read_bytes()==(current/TARGET).read_bytes()
    extra=[]
    if metadata=='unknown':
        for root in (owner,current):
            feature=root/TARGET
            feature.write_bytes(feature.read_bytes()+b"    assert json.loads((Path.cwd()/'logs/input-data.json').read_text())['value'] == 1\n")
            put(root,'logs/input-data.json','{"value":1}')
            put(root,'logs/inputs.json',json.dumps({'schema':'toolchain.regression-inputs.v1','roots':['logs/input-data.json']}))
        extra=['--frozen-inputs','logs/inputs.json']
    put(owner,'shared.py','VALUE = 0\n')
    if parameterized:
        for root in (owner,current):
            feature=root/TARGET
            source=feature.read_text(encoding='utf-8')
            source='import pytest\nfrom shared import VALUES\n'+source.replace(
                'def test_actual_fixture():',
                "@pytest.mark.parametrize('value', VALUES)\ndef test_actual_fixture(value):")+'    assert value == 1\n'
            feature.write_text(source,encoding='utf-8',newline='\n')
        put(owner,'shared.py','VALUE = 1\nVALUES = [0,1]\n')
        put(current,'shared.py','VALUE = 1\nVALUES = [1]\n')
        assert (owner/TARGET).read_bytes()==(current/TARGET).read_bytes()
    put(owner,'tests/test_barrier.py','def test_serial_barrier():\n    assert True\n')
    p=api.read_json(owner/api.POLICY)
    for row in p['skills'].values():row['suites'].append('tests/test_barrier.py')
    if single_consumer:
        p['skills']['quick-dev']['suites']=['tests/test_barrier.py']
        p['skills']['vdd']['suites']=[TARGET]
    p['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[],'deduplicate_targets':[TARGET,'tests/test_barrier.py']}
    put(owner,api.POLICY,json.dumps(p))
    candidate,_=candidate_file(owner,'failed-candidate.json')
    result=_run(owner,candidate,'failure','--frozen-target',TARGET,*extra)
    assert result.returncode==1 and (owner/'logs/failure/session.json').exists(),result.stdout+result.stderr
    old=c.validate_session(api,owner,'logs/failure/session.json',historical=True)
    assert len(old['events'])==1
    a=next(u for u in old['units'].values() if u['target']==TARGET)['attempts'][0]
    report=c._read(api,owner,a['artifacts']['case-report.json'])
    assert any(v['phase']=='call' and v['outcome']=='failed' for v in report['events'])
    p=api.read_json(current/api.POLICY)
    p['shared_roots'].append('audited-unrelated.json')
    put(current,'audited-unrelated.json','{"audit":1}')
    p['schema']=catalog.POLICY_V2
    for v in p['skills'].values():v.pop('suites')
    tid='target-'+'a'*64
    row={'target_id':tid,'selector':TARGET,'contract_revision':'native-bridge-fixture-1',
        'actual_owner':'test-component','required_by':['quick-dev','vdd'],
        'consumers':[{'consumer':name,'obligation_id':catalog.obligation_id(tid,name),
            'role':'primary','relationship':'required','rationale':'Complete original unit',
            'legacy_index':0,'legacy_key':name+':0'} for name in (['vdd'] if single_consumer else ['quick-dev','vdd'])],
        'dependency_contract':{'status':'complete','implementation':['shared.py'],'fixtures':[],
            'configuration':[],'data':[],'dynamic_inputs':[],'namespace_roots':['tests'],'services':[]},
        'environment_profile':{'status':'complete','distributions':['pytest','pluggy'],'environment_keys':[]},
        'isolation':{'state_completeness':'complete','parallel_safe':False,'scope':'private-fixture'},
        'resource_keys':[],'grouping_constraints':{'batch':'compatible','order_independent':True,
            'state_contract':'no-shared-mutable-state'}}
    if metadata=='unknown':row['dependency_contract']['status']='unknown'
    rows=[row]
    if single_consumer:
        row['required_by']=['vdd']
        put(current,'tests/test_barrier.py','def test_serial_barrier():\n    assert True\n')
        other=copy.deepcopy(row);other['selector']='tests/test_barrier.py'
        other['target_id']=catalog.target_id(other['selector']);other['required_by']=['quick-dev']
        other['consumers']=[{**row['consumers'][0],'consumer':'quick-dev',
            'obligation_id':catalog.obligation_id(other['target_id'],'quick-dev'),'legacy_key':'quick-dev:0'}]
        other['dependency_contract']['implementation']=[];rows.append(other)
    p['catalog']={'schema':catalog.CATALOG_V1,'targets':rows,
        'components':{'schema':catalog.COMPONENT_V1,'authority':'ADR-0041','skills':{}}}
    put(current,api.POLICY,json.dumps(p))
    return owner,current,old,tid


def originals(owner, old, session='logs/failure/session.json'):
    refs=[old['context'],old['origin']]
    for unit in old['units'].values():
        for a in unit['attempts']:refs.extend(a['artifacts'].values())
    result={r['path']:(owner/r['path']).read_bytes() for r in refs}
    result[session]=(owner/session).read_bytes()
    return result


@pytest.mark.parametrize('metadata',['complete','unknown'])
def test_native_v2_failure_current_execution_original_bank_and_real_consumers(tmp_path,monkeypatch,metadata):
    owner,current,old,tid=pair(tmp_path,metadata=metadata)
    retained=originals(owner,old)
    if metadata=='unknown':
        with pytest.raises(ValueError,match='current-explicit-inputs-required') as missing:
            bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
        assert not (owner/'logs/failure/continuation-claim.json').exists()
        assert all((owner/name).read_bytes()==data for name,data in retained.items())
        put(current,'logs/missing-current-inputs-proof.json',json.dumps({'reason':str(missing.value),
            'original_child_created':False,'native_started':False,'authorizes':[]}))
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,
        current_inputs='logs/inputs.json' if metadata=='unknown' else None))
    bank=c._bank_path(api,current,d['bank_key'])
    assert bank.parent.parent.parent==owner/'logs'
    before=api.read_json(bank)
    alias=recorded_invoke(current,'run','--out','logs/alias','--target',TARGET+'::test_actual_fixture')
    assert alias.returncode==1 and api.read_json(bank)==before
    args=['--target',TARGET,'--workers','1']
    one=recorded_invoke(current,'run','--out','logs/one',*args)
    assert one.returncode==1,one.stdout+one.stderr
    state=api.read_json(current/'logs/one/run.json')
    assert len(state['attempts'])==1 and not (current/'logs/one/measurement.json').exists()
    assert any('two-confirmations' in str(v.get('reasons')) for v in state['claims'].values())
    first=e.verify_attempt(api,current,state['attempts'][0])
    assert first['schema']==bridge.ATTEMPT
    assert first['binding']['producer_root']==str(current)
    assert first['binding']['budget_owner']['origin']==d
    assert all(v['evidence_state']=='passed' for v in first['projections'].values())
    after_one=api.read_json(bank)
    if metadata=='unknown':
        held=bank.read_bytes()
        put(current,'logs/input-data.json','{"value":2}')
        denied=recorded_invoke(current,'run','--out','logs/unknown-input-drift',*args)
        assert denied.returncode==1 and bank.read_bytes()==held
        assert api.read_json(current/'logs/unknown-input-drift/run.json')['attempts']==[]
        put(current,'logs/input-data.json','{"value":1}')
    assert after_one['spent']>before['spent'] and after_one['failures']==before['failures']==1
    assert not (current/'logs/workflow-unit-budgets/skill-baseline'/(d['bank_key']+'.json')).exists()
    # A real whole-candidate change outside this unit's effective inputs is local.
    initial_candidate=api.digest(api.wire(api.candidate(current,['quick-dev','vdd'])))
    put(current,'audited-unrelated.json','{"audit":2}')
    assert api.digest(api.wire(api.candidate(current,['quick-dev','vdd'])))!=initial_candidate
    assert e.input_contract(api,current,d['current_row'])==d['current_input_contract']
    if metadata=='unknown':
        # Unknown metadata retains the strict existing frozen scope rather than claiming local independence.
        retained_bank=bank.read_bytes()
        denied=recorded_invoke(current,'run','--out','logs/unknown-candidate-drift',*args)
        assert denied.returncode==1 and bank.read_bytes()==retained_bank
        assert api.read_json(current/'logs/unknown-candidate-drift/run.json')['attempts']==[]
        put(current,'audited-unrelated.json','{"audit":1}')
    two=recorded_invoke(current,'run','--out','logs/two',*args)
    assert two.returncode==1,two.stdout+two.stderr
    state=api.read_json(current/'logs/two/run.json')
    assert len(state['attempts'])==1 and not (current/'logs/two/measurement.json').exists()
    assert any('review-required' in str(v.get('reasons')) for v in state['claims'].values())
    history=c._lineage(api,current,tid)
    assert [v['state'] for v in history['attempts']]==['passed','passed']
    assert history['attempts'][0]['attempt_id']!=history['attempts'][1]['attempt_id']
    second=e.verify_attempt(api,current,history['attempts'][1]['reference'])
    assert second['nonce']!=first['nonce']
    review={'schema':'toolchain.regression-retry-review.v2','target_id':tid,
        'legacy_origin_sha256':api.digest(api.wire(d)),
        'attempts_sha256':api.digest(api.wire(history['attempts'])),
        'candidate_sha256':second['binding']['candidate_sha256'],
        'context_sha256':bridge.review_context_sha(api,second),
        'impact_assessment':'Original implementation value repaired; identical full-unit assertions and both native confirmations retained.',
        'protection_evidence':[history['attempts'][0]['reference'],history['attempts'][1]['reference']],
        'authorizes':[]}
    settled=bank.read_bytes()
    if metadata=='unknown':
        assert d['current_mode']==bridge.FROZEN and not d['current_input_contract']['complete']
        assert first['binding']['frozen_current']['context']==second['binding']['frozen_current']['context']
        assert all(g.get('bridge_equivalence',{}).get('schema')==bridge.EQUIVALENCE for g in second['groups'].values())
        monkeypatch.setenv('JMY_NATIVE_BRIDGE_CONTEXT_DRIFT','changed')
        denied=recorded_invoke(current,'run','--out','logs/unknown-context-drift',*args)
        assert denied.returncode==1 and bank.read_bytes()==settled
        assert api.read_json(current/'logs/unknown-context-drift/run.json')['attempts']==[]
        monkeypatch.delenv('JMY_NATIVE_BRIDGE_CONTEXT_DRIFT')
    wrong={**review,'candidate_sha256':'0'*64}
    put(current,'logs/wrong-review.json',json.dumps(wrong))
    rejected=recorded_invoke(current,'resume','--resume-from','logs/two/run.json','--out','logs/wrong-review',
        '--retry-review','logs/wrong-review.json',*args)
    assert rejected.returncode==1 and bank.read_bytes()==settled
    assert api.read_json(current/'logs/wrong-review/run.json')['attempts']==[]
    wrong_context={**review,'context_sha256':'0'*64}
    put(current,'logs/wrong-context-review.json',json.dumps(wrong_context))
    rejected_context=recorded_invoke(current,'resume','--resume-from','logs/two/run.json','--out','logs/wrong-context-review',
        '--retry-review','logs/wrong-context-review.json',*args)
    assert rejected_context.returncode==1 and bank.read_bytes()==settled
    assert api.read_json(current/'logs/wrong-context-review/run.json')['attempts']==[]
    put(current,'logs/review.json',json.dumps(review))
    accepted=recorded_invoke(current,'resume','--resume-from','logs/two/run.json','--out','logs/reviewed',
        '--retry-review','logs/review.json',*args)
    assert accepted.returncode==0,accepted.stdout+accepted.stderr
    reviewed=api.read_json(current/'logs/reviewed/run.json')
    assert reviewed['attempts']==[] and bank.read_bytes()==settled
    assert reviewed['metrics']['process_starts']==0
    measurement=current/'logs/reviewed/measurement.json'
    measured=api.read_json(measurement)
    assert all(x['evidence_state']=='passed' for x in measured['coverage']['claims'].values())
    e.verify_coverage(api,current,measured['coverage'],measured['candidate'],live=metadata=='complete')
    # Real publisher rejection controls on this same bridge chain.
    raw=measurement.read_bytes();pointer=(current/api.STORE/'current.json').read_bytes()
    for fault in ('missing-obligation','wrong-predecessor'):
        forged=copy.deepcopy(measured)
        if fault=='missing-obligation':forged['coverage']['claims'].pop(next(iter(forged['coverage']['claims'])))
        else:forged['predecessor']=None
        measurement.write_bytes(api.wire(forged))
        refused=recorded_invoke(current,'admit','--measurement','logs/reviewed/measurement.json')
        assert refused.returncode==1,refused.stdout+refused.stderr
        assert (current/api.STORE/'current.json').read_bytes()==pointer
    measurement.write_bytes(raw)
    admitted=recorded_invoke(current,'admit','--measurement','logs/reviewed/measurement.json')
    assert admitted.returncode==0,admitted.stdout+admitted.stderr
    assert recorded_invoke(current,'check').returncode==0
    if metadata=='unknown':
        put(current,'logs/input-data.json','{"value":2}')
        assert recorded_invoke(current,'check').returncode==1
        assert recorded_invoke(current,'admit','--measurement','logs/reviewed/measurement.json').returncode==1
        put(current,'logs/input-data.json','{"value":1}')
        assert recorded_invoke(current,'check').returncode==0
        monkeypatch.setenv('JMY_NATIVE_BRIDGE_CONTEXT_DRIFT','changed')
        assert recorded_invoke(current,'check').returncode==1
        assert recorded_invoke(current,'admit','--measurement','logs/reviewed/measurement.json').returncode==1
        assert bank.read_bytes()==settled
        monkeypatch.delenv('JMY_NATIVE_BRIDGE_CONTEXT_DRIFT')
        assert recorded_invoke(current,'check').returncode==0
    assert bank.read_bytes()==settled
    # Idempotent reuse does not create another physical Attempt or charge.
    again=recorded_invoke(current,'run','--out','logs/reentry',*args)
    assert again.returncode==0,again.stdout+again.stderr
    assert api.read_json(current/'logs/reentry/run.json')['attempts']==[] and bank.read_bytes()==settled
    for name,data in retained.items():assert (owner/name).read_bytes()==data
    # Both shared historical/startup and current consumers reject original damage.
    original=owner/old['units']['quick-dev:0']['attempts'][0]['artifacts']['stdout.log']['path']
    old_raw=original.read_bytes();original.write_bytes(old_raw+b'corrupt')
    assert recorded_invoke(current,'check').returncode==1
    original.write_bytes(old_raw)
    assert recorded_invoke(current,'check').returncode==0
    if metadata=='unknown':
        proof=current/second['binding']['frozen_current']['context']['path'];proof_raw=proof.read_bytes()
        proof.write_bytes(proof_raw+b' ')
        assert recorded_invoke(current,'check').returncode==1
        assert recorded_invoke(current,'admit','--measurement','logs/reviewed/measurement.json').returncode==1
        proof.write_bytes(proof_raw)
        assert recorded_invoke(current,'check').returncode==0
    put(current,'shared.py','VALUE = 2\n')
    assert recorded_invoke(current,'check').returncode==1
    assert recorded_invoke(current,'admit','--measurement','logs/reviewed/measurement.json').returncode==1
    assert bank.read_bytes()==settled
    if metadata=='unknown':
        # After closure, context-only drift requires real ordinary v3 execution.
        put(current,'shared.py','VALUE = 1\n')
        identity=api.digest(api.wire(api.candidate(current,d['subjects'])))
        put(current,'logs/input-data.json','{"value":2}')
        assert api.digest(api.wire(api.candidate(current,d['subjects'])))==identity
        fresh=recorded_invoke(current,'run','--out','logs/new-context-event',*args)
        assert fresh.returncode==1,fresh.stdout+fresh.stderr
        latest=api.read_json(current/'logs/new-context-event/run.json')
        assert latest['attempts'] and latest['metrics']['process_starts']>=1
        attempts=[e.verify_attempt(api,current,ref) for ref in latest['attempts']]
        assert all(a['schema']==e.ATTEMPT for a in attempts)
        assert all(item['origin']=='fresh' and item['evidence_state']=='failed' for item in latest['claims'].values())
        assert bank.read_bytes()==settled
        assert c._lineage(api,current,tid)['attempts'][:2]==history['attempts']
        assert all((owner/name).read_bytes()==raw for name,raw in retained.items())
        return
    # A closed legacy event does not consume the lifetime allowance of a new unit.
    put(current,'shared.py','VALUE = 1\n# Independent implementation revision.\n')
    p=api.read_json(current/api.POLICY)
    independent='tests/test_independent.py'
    put(current,independent,'def test_independent():\n    assert 3 * 3 == 9\n')
    row=copy.deepcopy(p['catalog']['targets'][0]);row['selector']=independent
    row['target_id']=catalog.target_id(independent)
    for consumer in row['consumers']:
        consumer['obligation_id']=catalog.obligation_id(row['target_id'],consumer['consumer'])
        consumer['legacy_index']=1;consumer['legacy_key']=consumer['consumer']+':1'
    p['catalog']['targets'].append(row)
    put(current,api.POLICY,json.dumps(p))
    independent_result=recorded_invoke(current,'run','--out','logs/independent',*args,'--target',independent)
    assert independent_result.returncode==0,independent_result.stdout+independent_result.stderr
    independent_state=api.read_json(current/'logs/independent/run.json')
    assert len(independent_state['attempts'])==2 and bank.read_bytes()==settled
    assert all(e.verify_attempt(api,current,ref)['schema']==e.ATTEMPT for ref in independent_state['attempts'])
    later=c._lineage(api,current,tid)
    assert len(later['attempts'])==3 and later['attempts'][:2]==history['attempts']
    newest=e.verify_attempt(api,current,later['attempts'][-1]['reference'])
    new_key=next(iter(newest['budget_keys'].values()))
    assert new_key!=d['bank_key'] and c._bank_path(api,current,new_key).is_relative_to(current)
    assert api.read_json(c._bank_path(api,current,new_key))['failures']==0
    assert all((owner/name).read_bytes()==data for name,data in retained.items())


    # A later ordinary event closes with the existing v1 review, while its
    # immutable legacy v2 closure and original-bank charges remain unchanged.
    put(current,'shared.py','VALUE = 0\n# Independent implementation revision.\n')
    failed=recorded_invoke(current,'run','--out','logs/ordinary-failure',*args)
    assert failed.returncode==1
    failure_state=api.read_json(current/'logs/ordinary-failure/run.json')
    assert len(failure_state['attempts'])==1
    assert e.verify_attempt(api,current,failure_state['attempts'][0])['schema']==e.ATTEMPT
    put(current,'shared.py','VALUE = 1\n# Independent implementation revision.\n')
    for name in ('ordinary-one','ordinary-two'):
        confirmation=recorded_invoke(current,'run','--out','logs/'+name,*args)
        assert confirmation.returncode==1,confirmation.stdout+confirmation.stderr
        assert len(api.read_json(current/('logs/'+name+'/run.json'))['attempts'])==1
    ordinary=c._lineage(api,current,tid)
    assert [r['state'] for r in ordinary['attempts'][-3:]]==['failed','passed','passed']
    legacy_review=ordinary['review'];assert c._read(api,current,legacy_review)['schema']=='toolchain.regression-retry-review.v2'
    normal={'schema':c.REVIEW,'target_id':tid,'attempts_sha256':api.digest(api.wire(ordinary['attempts'])),
        'impact_assessment':'Independent later ordinary event repaired; both complete native confirmations retained.',
        'protection_evidence':[r['reference'] for r in ordinary['attempts'][-3:]],'authorizes':[]}
    put(current,'logs/ordinary-review.json',json.dumps(normal))
    accepted=recorded_invoke(current,'run','--out','logs/ordinary-reviewed','--retry-review','logs/ordinary-review.json',
        *args,'--target',independent)
    assert accepted.returncode==0,accepted.stdout+accepted.stderr
    assert api.read_json(current/'logs/ordinary-reviewed/run.json')['attempts']==[]
    closed=c._lineage(api,current,tid)
    assert closed['legacy_review']==legacy_review and c._read(api,current,closed['review'])==normal
    assert c._reviewed_prefix(api,current,closed)==len(closed['attempts'])
    assert bank.read_bytes()==settled
    assert recorded_invoke(current,'admit','--measurement','logs/ordinary-reviewed/measurement.json').returncode==0
    assert recorded_invoke(current,'check').returncode==0
    assert all((owner/name).read_bytes()==data for name,data in retained.items())


@pytest.fixture(scope='module')
def failure_pair(tmp_path_factory):
    return pair(tmp_path_factory.mktemp('native-bridge-negative-origin'))


@pytest.fixture
def fault_pair(failure_pair,tmp_path):
    owner,current,old,tid=failure_pair
    before={p:p.read_bytes() for root in (owner,current) for p in root.rglob('*')
        if p.is_file() and '__pycache__' not in p.parts}
    try:
        yield failure_pair
    finally:
        after={p:p.read_bytes() for root in (owner,current) for p in root.rglob('*')
            if p.is_file() and '__pycache__' not in p.parts}
        changed={p:raw for p,raw in after.items() if before.get(p)!=raw}
        archive=tmp_path/'synthetic-inputs';archive.mkdir()
        for index,(p,raw) in enumerate(changed.items()):
            (archive/(str(index)+'.bin')).write_bytes(raw)
            if p in before:p.write_bytes(before[p])
            else:p.unlink()
        (archive/'facts.json').write_text(json.dumps({'fact_kind':'synthetic-protocol-fault',
            'native_execution':False,'paths':[str(p) for p in changed],'authorizes':[]}),encoding='utf-8')


@pytest.mark.parametrize('fault',['running','active','lease-only','cleanup','unknown-version','missing-current-unit','unindexed-lease'])
def test_native_bridge_unknown_original_never_claims_or_starts(fault_pair,fault):
    owner,current,old,tid=fault_pair
    selected='tests/test_barrier.py' if fault in {'active','lease-only'} else TARGET
    key=e.budget_keys(api,old['candidate'],[selected],api.platform_key())[selected]
    bank=c._bank_path(api,owner,key)
    session=owner/'logs/failure/session.json'
    if fault=='missing-current-unit':
        value=api.read_json(current/api.POLICY);value['catalog']['targets']=[]
        put(current,api.POLICY,json.dumps(value))
    elif fault=='unindexed-lease':
        lease=bank.parent/'.leases'/'unknown-serial-owner.json';lease.parent.mkdir(exist_ok=True)
        lease.write_bytes(b'{"pid":999999,"unknown":true}')
    elif fault in {'running','unknown-version'}:
        value=api.read_json(session)
        if fault=='running':value['status']='running'
        else:value['schema']='toolchain.frozen-regression-session.v99'
        session.write_bytes(api.wire(value))
    elif fault=='active':
        value=api.read_json(bank) if bank.exists() else {'spent':0,'failures':0};value['active_attempt']={'nonce':'unknown','out':'logs/unknown'}
        bank.write_bytes(api.wire(value))
    elif fault=='lease-only':
        lease=bank.parent/'.leases'/(key+'.json');lease.parent.mkdir(exist_ok=True)
        lease.write_bytes(b'{"pid":999999,"unknown":true}')
    elif fault=='cleanup':
        a=old['units']['quick-dev:0']['attempts'][0]
        file=owner/a['artifacts']['exit.json']['path'];value=api.read_json(file)
        value['cleanup']='unknown';file.write_bytes(api.wire(value))
    protected={p:p.read_bytes() for p in owner.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    with pytest.raises((ValueError,FileExistsError)):
        bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert all(p.read_bytes()==raw for p,raw in protected.items())
    assert not bridge.index_path(api,current,tid).exists()
    assert not (owner/'logs/failure/continuation-claim.json').exists()


def test_native_bridge_actual_origin_lease_competition_and_single_child(tmp_path):
    owner,current,old,tid=pair(tmp_path)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    bank=c._bank_path(api,current,d['bank_key']);raw=bank.read_bytes()
    index=bridge.index_path(api,current,tid);index_bytes=index.read_bytes()
    child=owner/'logs/failure/continuation-claim.json';child_bytes=child.read_bytes()
    from skill_baseline_scheduler import budget_lease
    script="from pathlib import Path;import skill_baseline as a;from skill_baseline_scheduler import budget_lease;" \
        "ctx=budget_lease(a,Path(__import__('sys').argv[1]),__import__('sys').argv[2],'second-root');ctx.__enter__()"
    with budget_lease(api,owner,d['bank_key'],'first-root'):
        result=subprocess.run([sys.executable,'-B','-c',script,str(owner),d['bank_key']],
            cwd=ROOT/'scripts',capture_output=True,text=True)
        put(current,'logs/lease-competition.json',json.dumps({'argv':result.args,
            'exit_code':result.returncode,'stdout':result.stdout,'stderr':result.stderr,'authorizes':[]}))
        assert result.returncode!=0 and 'FileExistsError' in result.stderr
        blocked=recorded_invoke(current,'run','--out','logs/busy','--target',TARGET)
        assert blocked.returncode==1
        run=api.read_json(current/'logs/busy/run.json')
        assert run['attempts']==[] and run['process_owner']['processes_started']==0
        assert run['claims'] and all(item['evidence_state']=='incomplete' and any(
            'bridge-original-owner-lease-held' in reason for reason in item['reasons']) for item in run['claims'].values())
        assert not (current/'logs/busy/measurement.json').exists()
        assert index.read_bytes()==index_bytes and child.read_bytes()==child_bytes
    assert bank.read_bytes()==raw
    # A persistent child, rather than nonce/path/PID inference, bars another owner.
    with pytest.raises((ValueError,FileExistsError)):
        bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert bank.read_bytes()==raw
    assert index.read_bytes()==index_bytes and child.read_bytes()==child_bytes


@pytest.mark.parametrize('fault',['active','lease-only','settled-bank-drift'])
def test_native_bridge_rechecks_later_original_serial_barrier(tmp_path,fault):
    owner,current,old,tid=pair(tmp_path)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    key=next(k for k in d['base_banks'] if k!=d['bank_key'])
    bank=c._bank_path(api,owner,key)
    if fault=='active':
        put(owner,bank.relative_to(owner).as_posix(),json.dumps({'spent':0,'failures':0,
            'active_attempt':{'nonce':'unknown','out':'logs/unknown'}}))
    elif fault=='settled-bank-drift':
        put(owner,bank.relative_to(owner).as_posix(),json.dumps({'spent':1,'failures':0}))
    else:
        put(owner,(bank.parent/'.leases'/(key+'.json')).relative_to(owner).as_posix(),
            json.dumps({'pid':999999,'unknown':True}))
    protected={p:p.read_bytes() for p in owner.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    index=bridge.index_path(api,current,tid);index_bytes=index.read_bytes()
    blocked=recorded_invoke(current,'run','--out','logs/later','--target',TARGET)
    assert blocked.returncode==1
    run=api.read_json(current/'logs/later/run.json')
    assert run['attempts']==[] and run['process_owner']['processes_started']==0
    reason={'active':'bridge-original-run-active-reservation','lease-only':'bridge-original-owner-lease-held',
        'settled-bank-drift':'bridge-original-run-bank-changed'}[fault]
    assert run['claims'] and all(item['evidence_state']=='incomplete' and any(
        reason in detail for detail in item['reasons']) for item in run['claims'].values())
    assert not (current/'logs/later/measurement.json').exists()
    assert index.read_bytes()==index_bytes
    assert all(p.read_bytes()==raw for p,raw in protected.items())


def test_native_bridge_real_cancel_spends_original_budget_and_stops(tmp_path):
    import os,time
    owner,current,old,tid=pair(tmp_path)
    put(current,'shared.py',"import os,time\nfrom pathlib import Path\n(Path(os.environ['TMPDIR'])/'ready').write_text('started')\ntime.sleep(30)\nVALUE = 1\n")
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    bank=c._bank_path(api,current,d['bank_key']);before=api.read_json(bank)
    argv=[sys.executable,'-B',str(current/'scripts/skill_baseline.py'),'run',
        '--out','logs/cancelled','--target',TARGET,'--workers','1']
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1');env.pop(api.CHANNEL,None)
    # ADR-0041: resolve the real owned scratch from the producer's request.
    def started():
        for request_file in (current/'logs/cancelled').glob('*/request.json'):
            request = api.read_json(request_file)
            if (Path(request['frozen']['owned_scratch']['path'])/'ready').is_file():
                return True
        return False
    with (current/'logs/cancel.stdout').open('wb') as stream:
        child=subprocess.Popen(argv,cwd=current,env=env,stdout=stream,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+45
            while not started() and child.poll() is None and time.monotonic()<deadline:
                time.sleep(.02)
            assert started() and child.poll() is None
            stopped=recorded_invoke(current,'control','--run','logs/cancelled/run.json','--control','cancel')
            assert stopped.returncode==0,stopped.stdout+stopped.stderr
            child.wait(timeout=40)
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
    state=api.read_json(current/'logs/cancelled/run.json')
    assert state['terminal_reason']=='cancel' and state['process_owner']['state']=='cleanup-confirmed'
    assert len(state['attempts'])==1 and not (current/'logs/cancelled/measurement.json').exists()
    a=e.verify_attempt(api,current,state['attempts'][0])
    assert all(v['evidence_state']=='incomplete' for v in a['projections'].values())
    after=api.read_json(bank)
    assert after['spent']>before['spent'] and after['failures']==2 and 'active_attempt' not in after
    raw=bank.read_bytes()
    blocked=recorded_invoke(current,'resume','--resume-from','logs/cancelled/run.json',
        '--out','logs/after-cancel','--target',TARGET,'--workers','1')
    assert blocked.returncode==1 and bank.read_bytes()==raw
    assert api.read_json(current/'logs/after-cancel/run.json')['attempts']==[]


def test_native_bridge_unknown_cleanup_keeps_original_reservation_and_lease(tmp_path,monkeypatch):
    owner,current,old,tid=pair(tmp_path)
    p=api.read_json(current/api.POLICY);p['catalog']['targets'][0]['resource_keys']=['native-bridge-shared-resource']
    put(current,api.POLICY,json.dumps(p))
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    bank=c._bank_path(api,current,d['bank_key']);before=api.read_json(bank)
    import sc.skill_replay_runtime as runtime
    actual=runtime.close_owned
    def unknown(child):
        actual(child)
        raise OSError('synthetic-native-cleanup-observation-loss-after-real-close')
    monkeypatch.setattr(runtime,'close_owned',unknown)
    state=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/unknown',workers=1)
    assert state['status']=='partial'
    run=api.read_json(current/'logs/unknown/run.json')
    assert run['terminal_reason']=='unknown' and run['process_owner']['state']=='unknown'
    assert len(run['attempts'])==1 and not (current/'logs/unknown/measurement.json').exists()
    active=api.read_json(bank)
    assert active['spent']==before['spent'] and active['failures']==before['failures']
    assert active['active_attempt']['schema']=='toolchain.skill-unit-reservation.v2'
    assert active['active_attempt']['execution_root']==str(current)
    assert (bank.parent/'.leases'/(d['bank_key']+'.json')).exists()
    resource='resource-'+api.digest(api.wire('native-bridge-shared-resource'))
    assert (current/'logs/workflow-unit-budgets/skill-baseline/.leases'/(resource+'.json')).exists()
    assert (current/'logs/workflow-unit-budgets/skill-baseline/.leases'/('lineage-'+tid+'.json')).exists()
    protected={p:p.read_bytes() for p in owner.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    lease_folder=current/'logs/workflow-unit-budgets/skill-baseline/.leases'
    local_paths=[bridge.index_path(api,current,tid),c._lineage_path(api,current,tid),*lease_folder.glob('*.json')]
    local_protected={p:p.read_bytes() for p in local_paths}
    blocked=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/no-takeover',workers=1)
    assert blocked['status']=='partial'
    stopped=api.read_json(current/'logs/no-takeover/run.json')
    assert stopped['attempts']==[] and stopped['process_owner']['processes_started']==0
    assert stopped['claims'] and all(item['evidence_state']=='incomplete' and any(
        'active-reservation' in reason or 'overlapping-scope-owner-held' in reason
        for reason in item['reasons']) for item in stopped['claims'].values())
    assert not (current/'logs/no-takeover/measurement.json').exists()
    assert all(p.read_bytes()==raw for p,raw in local_protected.items())
    assert all(p.read_bytes()==raw for p,raw in protected.items())



def test_native_bridge_rejects_incomplete_dispatch_before_bank_changes(tmp_path):
    owner,current,old,tid=pair(tmp_path)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    binding={'schema':bridge.ATTEMPT,'budget_owner':{'schema':bridge.OWNER,
        'execution_root':str(current),'origin':d},'producer_root':str(current),
        'executable':sys.executable,'execution_recipe':e.EXECUTION_RECIPE,
        'budget_keys':[d['bank_key']],'budget_selectors':{d['bank_key']:[TARGET]},
        'selectors':[TARGET],'selector_cases':{TARGET:d['current_input_contract']['cases']}}
    protected={p:p.read_bytes() for p in owner.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    for fault in ('missing-owner','unknown-version','wrong-owner-version','wrong-key','alias','executable'):
        invalid=copy.deepcopy(binding);key=d['bank_key']
        if fault=='missing-owner':invalid.pop('budget_owner')
        elif fault=='unknown-version':invalid['schema']='toolchain.skill-regression-attempt.v99'
        elif fault=='wrong-owner-version':invalid['budget_owner']['schema']='toolchain.native-regression-budget-owner.v99'
        elif fault=='wrong-key':key='0'*64
        elif fault=='alias':invalid['selectors']=[TARGET+'::test_actual_fixture']
        else:invalid['executable']='unknown-interpreter.exe'
        with pytest.raises(ValueError,match='bridge-'):
            with bridge.execution_owner(api,current,invalid,budget_key=key):
                pytest.fail('Invalid dispatch cannot acquire native execution authority')
        assert all(p.read_bytes()==raw for p,raw in protected.items())



def test_native_bridge_native_independent_foreign_lease_is_retained_without_blocking(tmp_path,monkeypatch):
    owner,current,old,tid=pair(tmp_path)
    p=api.read_json(current/api.POLICY);p['catalog']['targets'][0]['resource_keys']=['bridge-private-resource']
    put(current,api.POLICY,json.dumps(p))
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    p=api.read_json(current/api.POLICY)
    own_policy=api.read_json(owner/api.POLICY)
    own_policy['schema']=catalog.POLICY_V2
    for value in own_policy['skills'].values():value.pop('suites')
    selector='tests/test_native_independent.py'
    put(owner,selector,'def test_native_independent():\n    assert 4 * 4 == 16\n')
    row=copy.deepcopy(p['catalog']['targets'][0]);row['selector']=selector;row['target_id']=catalog.target_id(selector)
    row['dependency_contract']['implementation']=[]
    row['isolation']['parallel_safe']=True
    row['resource_keys']=['foreign-private-resource']
    for claim in row['consumers']:
        claim['obligation_id']=catalog.obligation_id(row['target_id'],claim['consumer'])
        claim['legacy_index']=1;claim['legacy_key']=claim['consumer']+':1'
    own_policy['catalog']=copy.deepcopy(p['catalog']);own_policy['catalog']['targets'].append(row)
    own_policy['regression_execution']['parallel_targets']=[selector]
    own_policy['regression_execution']['deduplicate_targets']=[TARGET]
    put(owner,api.POLICY,json.dumps(own_policy))
    import skill_baseline_scheduler as scheduler
    release=scheduler.release_lease
    retained_leases={}
    def retain_at_actual_owner_release(file):
        acquisition=api.read_json(file)
        key=acquisition['budget_key']
        if 'native-independent' in acquisition['output'] and (key.startswith('resource-') or len(key)==64):
            retained_leases[key]=file.read_bytes()
            return
        release(file)
    with monkeypatch.context() as patch:
        patch.setattr(scheduler,'release_lease',retain_at_actual_owner_release)
        actual=c.regression_run(api,owner,['quick-dev','vdd'],[selector],'logs/native-independent',workers=1)
    assert actual['status']=='ready'
    native=api.read_json(owner/'logs/native-independent/run.json')
    assert native['process_owner']['state']=='cleanup-confirmed' and len(native['attempts'])==1
    original=e.verify_attempt(api,owner,native['attempts'][0])
    key=next(iter(original['budget_keys'].values()))
    assert key not in d['base_banks']
    directory=(owner/native['attempts'][0]['path']).parent
    other=c._bank_path(api,owner,key);raw=other.read_bytes()
    foreign_resource='resource-'+api.digest(api.wire('foreign-private-resource'))
    assert set(retained_leases)=={key,foreign_resource}
    request=c._read(api,owner,original['artifacts']['request.json'])
    for resource in (key,foreign_resource):
        lease=other.parent/'.leases'/(resource+'.json')
        assert lease.read_bytes()==retained_leases[resource]
        assert api.read_json(lease) in request['lease_acquisitions']['leases']
        assert bridge.independent_lease(api,owner,lease,TARGET,d['current_row'])
        shared=copy.deepcopy(d['current_row']);shared['resource_keys']=['foreign-private-resource']
        assert not bridge.independent_lease(api,owner,lease,TARGET,shared)
    request_file=owner/original['artifacts']['request.json']['path']
    attempt_file=owner/native['attempts'][0]['path'];run_file=owner/'logs/native-independent/run.json'
    preserved={f:f.read_bytes() for f in (request_file,attempt_file,run_file)}
    for fault in ('schema','nonce','attempt'):
        variant=copy.deepcopy(request)
        field={'schema':'schema','nonce':'nonce','attempt':'attempt_id'}[fault]
        variant['lease_acquisitions'][field]='invalid-'+fault
        request_file.write_bytes(api.wire(variant)+b'\n')
        bad=copy.deepcopy(original);bad['artifacts']['request.json']=c._reference(api,owner,request_file)
        attempt_file.write_bytes(api.wire(bad)+b'\n')
        changed=copy.deepcopy(native);changed['attempts']=[c._reference(api,owner,attempt_file)]
        run_file.write_bytes(api.wire(changed)+b'\n')
        ref=c._reference(api,owner,attempt_file)
        with pytest.raises(ValueError,match='native-lease-proof-binding'):e.verify_attempt(api,owner,ref)
        for resource in (key,foreign_resource):
            assert not bridge.independent_lease(api,owner,other.parent/'.leases'/(resource+'.json'),TARGET,d['current_row'])
        (directory/('receipt-variant-'+fault+'.json')).write_bytes(api.wire({'fixture_variant':True,'request':variant,'attempt':bad,'run':changed})+b'\n')
        for file,content in preserved.items():file.write_bytes(content)
    assert e.verify_attempt(api,owner,native['attempts'][0])==original
    bridge.idle(api,current,d)
    one=recorded_invoke(current,'run','--out','logs/with-independent-lease','--target',TARGET,'--workers','1')
    assert one.returncode==1,one.stdout+one.stderr
    run=api.read_json(current/'logs/with-independent-lease/run.json')
    assert len(run['attempts'])==1 and run['process_owner']['state']=='cleanup-confirmed'
    for resource in (key,foreign_resource):
        lease=other.parent/'.leases'/(resource+'.json');assert lease.read_bytes()==retained_leases[resource]
        # Actual owner's retained incarnation is explicitly removed only in this
        # disposable fault fixture, then genuine acquisition gets a distinct ID.
        lease.unlink()
        with scheduler.budget_lease(api,owner,resource,directory) as acquired:
            assert acquired['acquisition_id']!=json.loads(retained_leases[resource])['acquisition_id']
            assert not bridge.independent_lease(api,owner,lease,TARGET,d['current_row'])
        legacy=json.loads(retained_leases[resource]);legacy={'schema':'toolchain.skill-unit-lease.v1',
            **{k:legacy[k] for k in ('pid','output','budget_key')}}
        lease.write_bytes(api.wire(legacy))
        assert not bridge.independent_lease(api,owner,lease,TARGET,d['current_row'])
        lease.unlink()
    assert other.read_bytes()==raw




@pytest.mark.parametrize('kind',['bank','lease'])
def test_native_bridge_same_key_in_current_root_never_implies_same_owner(fault_pair,kind):
    owner,current,old,tid=fault_pair
    key=e.budget_keys(api,old['candidate'],[TARGET],api.platform_key())[TARGET]
    if kind=='bank':
        location=current/'logs/workflow-unit-budgets/skill-baseline'/(key+'.json')
        # Even byte equality is insufficient provenance for another physical bank.
        raw=c._bank_path(api,owner,key).read_bytes()
    else:
        location=current/'logs/workflow-unit-budgets/skill-baseline/.leases'/(key+'.json')
        raw=b'{"unknown":true}'
    put(current,location.relative_to(current).as_posix(),raw.decode())
    protected={p:p.read_bytes() for root in (owner,current) for p in root.rglob('*')
        if p.is_file() and '__pycache__' not in p.parts}
    with pytest.raises(ValueError,match='local-bank-owner-conflict'):
        bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert all(p.read_bytes()==value for p,value in protected.items())
    assert not (owner/'logs/failure/continuation-claim.json').exists()


def test_native_bridge_selected_origin_never_erases_another_real_local_failure(tmp_path):
    owner,current,old,tid=pair(tmp_path)
    p=api.read_json(current/api.POLICY)
    p['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[],'deduplicate_targets':[TARGET]}
    put(current,api.POLICY,json.dumps(p))
    put(current,'shared.py','VALUE = 0\n')
    candidate,_=candidate_file(current,'local-failure-candidate.json')
    failed=_run(current,candidate,'local-failure','--frozen-target',TARGET)
    assert failed.returncode==1,failed.stdout+failed.stderr
    local=c.validate_session(api,current,'logs/local-failure/session.json',historical=True)
    assert len(local['events'])==1 and local['units']['quick-dev:0']['state']=='failed'
    put(current,'shared.py','VALUE = 1\n')
    protected={p:p.read_bytes() for root in (owner,current) for p in root.rglob('*')
        if p.is_file() and '__pycache__' not in p.parts}
    with pytest.raises(ValueError,match='other-current-original-owner-unresolved'):
        bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert all(p.read_bytes()==value for p,value in protected.items())
    assert not (owner/'logs/failure/continuation-claim.json').exists()
    assert not bridge.index_path(api,current,tid).exists()



def test_native_bridge_removed_original_parameter_is_verification_incomplete(tmp_path):
    owner,current,old,tid=pair(tmp_path,parameterized=True)
    original=old['units']['quick-dev:0']['attempts'][0]
    old_report=c._read(api,owner,original['artifacts']['case-report.json'])
    assert len(old_report['selected'])==2
    assert sum(v['phase']=='call' and v['outcome']=='failed' for v in old_report['events'])==1
    retained=originals(owner,old)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert d['legacy_nodes']==old_report['selected']
    bank=c._bank_path(api,current,d['bank_key']);before=api.read_json(bank)
    first=recorded_invoke(current,'run','--out','logs/missing-param','--target',TARGET,'--workers','1')
    assert first.returncode==1,first.stdout+first.stderr
    state=api.read_json(current/'logs/missing-param/run.json')
    assert len(state['attempts'])==1 and not (current/'logs/missing-param/measurement.json').exists()
    current_attempt=e.verify_attempt(api,current,state['attempts'][0])
    report=c._read(api,current,current_attempt['artifacts']['case-report.json'])
    assert report['exit_code']==0 and len(report['selected'])==1
    assert all(v['outcome']=='passed' for v in report['events'])
    assert all(v['evidence_state']=='incomplete' and 'bridge-original-parameter-inventory-missing' in v['reasons']
        for v in current_attempt['projections'].values())
    after=api.read_json(bank)
    assert after['spent']>before['spent'] and after['failures']==2
    raw=bank.read_bytes()
    again=recorded_invoke(current,'run','--out','logs/missing-param-confirm','--target',TARGET,'--workers','1')
    assert again.returncode==1 and bank.read_bytes()==raw
    assert api.read_json(current/'logs/missing-param-confirm/run.json')['attempts']==[]
    assert not (current/'logs/missing-param-confirm/measurement.json').exists()
    assert all((owner/name).read_bytes()==data for name,data in retained.items())



def test_native_bridge_two_subject_origin_single_actual_consumer(tmp_path):
    owner,current,old,tid=pair(tmp_path,single_consumer=True)
    assert set(old['candidate']['skills'])=={'quick-dev','vdd'}
    assert [u['skill'] for u in old['units'].values() if u['target']==TARGET]==['vdd']
    retained=originals(owner,old)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert d['origin_subjects']==['quick-dev','vdd'] and d['subjects']==['vdd']
    bank=c._bank_path(api,current,d['bank_key']);before=api.read_json(bank)
    args=['--skill','vdd','--target',TARGET,'--workers','1']
    for name in ('single-one','single-two'):
        result=recorded_invoke(current,'run','--out','logs/'+name,*args)
        assert result.returncode==1,result.stdout+result.stderr
        state=api.read_json(current/('logs/'+name+'/run.json'))
        assert len(state['attempts'])==1 and len(state['claims'])==1
    history=c._lineage(api,current,tid);last=e.verify_attempt(api,current,history['attempts'][-1]['reference'])
    review={'schema':'toolchain.regression-retry-review.v2','target_id':tid,
        'legacy_origin_sha256':api.digest(api.wire(d)),'attempts_sha256':api.digest(api.wire(history['attempts'])),
        'candidate_sha256':last['binding']['candidate_sha256'],'context_sha256':bridge.review_context_sha(api,last),
        'impact_assessment':'Only VDD owns this original unit; full two-subject origin and every bank remain verified.',
        'protection_evidence':[r['reference'] for r in history['attempts']],'authorizes':[]}
    put(current,'logs/single-review.json',json.dumps(review));settled=bank.read_bytes()
    ready=recorded_invoke(current,'resume','--resume-from','logs/single-two/run.json',
        '--out','logs/single-reviewed','--retry-review','logs/single-review.json',*args)
    assert ready.returncode==0,ready.stdout+ready.stderr
    assert api.read_json(current/'logs/single-reviewed/run.json')['attempts']==[] and bank.read_bytes()==settled
    admitted=recorded_invoke(current,'admit','--measurement','logs/single-reviewed/measurement.json')
    assert admitted.returncode==0,admitted.stdout+admitted.stderr
    assert recorded_invoke(current,'check','--skill','vdd').returncode==0
    assert api.read_json(bank)['spent']>before['spent'] and api.read_json(bank)['failures']==before['failures']==1
    assert all((owner/name).read_bytes()==raw for name,raw in retained.items())


@pytest.mark.parametrize('cut_point',['active-index','lineage'])
def test_native_bridge_failed_index_commit_keeps_local_fence_and_independent_work(tmp_path,monkeypatch,cut_point):
    owner,current,old,tid=pair(tmp_path)
    policy=api.read_json(current/api.POLICY);row=copy.deepcopy(policy['catalog']['targets'][0])
    selector='tests/test_after_prepare.py';put(current,selector,'def test_after_prepare():\n    assert 5 * 5 == 25\n')
    row.update(target_id=catalog.target_id(selector),selector=selector);row['dependency_contract']['implementation']=[]
    for consumer in row['consumers']:
        consumer['obligation_id']=catalog.obligation_id(row['target_id'],consumer['consumer'])
        consumer['legacy_index']=1;consumer['legacy_key']=consumer['consumer']+':1'
    policy['catalog']['targets'].append(row);put(current,api.POLICY,json.dumps(policy))
    retained=originals(owner,old);key=e.budget_keys(api,old['candidate'],[TARGET],api.platform_key())[TARGET]
    bank=c._bank_path(api,owner,key);before=bank.read_bytes();index=bridge.index_path(api,current,tid);real=api.atomic
    def cut(file,value,**kwargs):
        if ((cut_point=='active-index' and file==index and value.get('schema')==bridge.SCHEMA)
                or (cut_point=='lineage' and file==c._lineage_path(api,current,tid))):
            raise OSError('synthetic-after-original-child-publication-cut')
        return real(file,value,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',cut)
        with pytest.raises(OSError,match='synthetic-after-original-child'):
            bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert (owner/'logs/failure/continuation-claim.json').exists()
    intent=api.read_json(index)
    assert intent['schema']==(bridge.INTENT if cut_point=='active-index' else bridge.SCHEMA)
    if cut_point=='active-index':assert intent['state']=='preparing'
    assert bank.read_bytes()==before and all((owner/name).read_bytes()==raw for name,raw in retained.items())
    blocked=recorded_invoke(current,'run','--out','logs/fence-blocked','--target',TARGET)
    assert blocked.returncode==1 and ('origin-preparing-or-blocked' if cut_point=='active-index' else 'lineage-prefix-missing') in blocked.stdout
    blocked_state=api.read_json(current/'logs/fence-blocked/run.json')
    assert blocked_state['attempts']==[] and bank.read_bytes()==before
    assert all(v['evidence_state']=='incomplete' for v in blocked_state['claims'].values())
    separate=recorded_invoke(current,'run','--out','logs/fence-independent','--target',TARGET,'--target',selector,'--workers','1')
    assert separate.returncode==1,separate.stdout+separate.stderr
    run=api.read_json(current/'logs/fence-independent/run.json')
    assert len(run['attempts'])==1 and not (current/'logs/fence-independent/measurement.json').exists()
    assert e.verify_attempt(api,current,run['attempts'][0])['binding']['selectors']==[selector]
    assert all(v['evidence_state']=='incomplete' for oid,v in run['claims'].items() if run['plan']['obligations'][oid]['selector']==TARGET)
    assert bank.read_bytes()==before and api.read_json(index)==intent


@pytest.mark.parametrize('fault',['unknown-version','invalid-json'])
def test_native_bridge_bad_unrelated_descriptor_is_local(tmp_path,fault):
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    current=orchestration_root(tmp_path/'current');policy=api.read_json(current/api.POLICY);a,b=policy['catalog']['targets']
    index=bridge.index_path(api,current,a['target_id'])
    value={'schema':'toolchain.native-regression-bridge.v99','target_id':a['target_id'],
        'target':a['selector'],'bank_key':'a'*64,'current_root':str(current)}
    put(current,index.relative_to(current).as_posix(),json.dumps(value) if fault=='unknown-version' else '{invalid-json')
    original=index.read_bytes();assert c._bank_path(api,current,'b'*64).is_relative_to(current)
    separate=recorded_invoke(current,'run','--out','logs/unrelated','--target',b['selector'],'--workers','1')
    assert separate.returncode==0,separate.stdout+separate.stderr
    assert len(api.read_json(current/'logs/unrelated/run.json')['attempts'])==1 and index.read_bytes()==original
    banks={p:p.read_bytes() for p in (current/'logs/workflow-unit-budgets/skill-baseline').rglob('*.json')}
    blocked=recorded_invoke(current,'run','--out','logs/associated','--target',a['selector'])
    assert blocked.returncode==1 and 'bridge-unknown-version' in blocked.stdout
    run=api.read_json(current/'logs/associated/run.json')
    assert run['attempts']==[] and run['process_owner']['processes_started']==0
    assert run['claims'] and all(item['evidence_state']=='incomplete' and
        any('bridge-unknown-version' in reason for reason in item['reasons']) for item in run['claims'].values())
    assert not (current/'logs/associated/measurement.json').exists()
    assert index.read_bytes()==original and all(p.read_bytes()==raw for p,raw in banks.items())



def test_native_bridge_retains_other_original_failure_across_consumers_and_bad_index(tmp_path):
    from scripts.tests.test_skill_baseline import small_root
    owner,_,_=_root(tmp_path/'owner');current=small_root(tmp_path/'current')
    for relative in ('scripts/sc/skill_replay_runtime.py','scripts/sc/skill_replay_windows_job.py'):
        put(current,relative,(ROOT/relative).read_text(encoding='utf-8'))
    a=TARGET;b='tests/test_original_b.py';independent='tests/test_independent_c.py'
    feature=(owner/a).read_bytes()+b'    from shared import VALUE\n    assert VALUE == 1\n'
    b_source='from shared import VALUE\ndef test_original_b():\n    assert VALUE == 1\n'
    for root in (owner,current):
        (root/a).write_bytes(feature);put(root,b,b_source)
    put(owner,'shared.py','VALUE = 0\n')
    policy=api.read_json(owner/api.POLICY)
    policy['skills']['quick-dev']['suites']=[a];policy['skills']['vdd']['suites']=[b]
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[],'deduplicate_targets':[]}
    put(owner,api.POLICY,json.dumps(policy));candidate,_=candidate_file(owner,'ab-original.json')
    failed=_run(owner,candidate,'ab-failed')
    assert failed.returncode==1,failed.stdout+failed.stderr
    old=c.validate_session(api,owner,'logs/ab-failed/session.json',historical=True)
    assert len(old['events'])==2 and all(u['state']=='failed' for u in old['units'].values())
    retained=originals(owner,old,'logs/ab-failed/session.json')
    retained['logs/ab-failed/session.json']=(owner/'logs/ab-failed/session.json').read_bytes()
    keys=e.budget_keys(api,old['candidate'],[a,b],api.platform_key())
    old_b=c._bank_path(api,owner,keys[b]);b_before=old_b.read_bytes()
    policy=api.read_json(current/api.POLICY)
    policy['skills']['quick-dev']['suites']=[a];policy['skills']['vdd']['suites']=[b]
    history=api.read_json(current/policy['bootstrap_history'])
    history['skills']['quick-dev']['families'][0]['tests']=[a+'::test_actual_fixture']
    history['skills']['vdd']['families'][0]['tests']=[b+'::test_original_b']
    put(current,policy['bootstrap_history'],json.dumps(history));put(current,api.POLICY,json.dumps(policy))
    boot_candidate,_=candidate_file(current,'ab-bootstrap.json')
    boot=recorded_invoke(current,'test','--candidate',boot_candidate.relative_to(current).as_posix(),
        '--out','logs/ab-bootstrap','--bootstrap')
    assert boot.returncode==0,boot.stdout+boot.stderr
    policy['schema']=catalog.POLICY_V2
    for value in policy['skills'].values():value.pop('suites')
    put(current,independent,'def test_independent_c():\n    assert 7 * 7 == 49\n')
    rows=[]
    for selector,consumer in ((a,'quick-dev'),(b,'vdd'),(independent,'quick-dev')):
        tid=catalog.target_id(selector)
        rows.append({'target_id':tid,'selector':selector,'contract_revision':'other-failure-fixture-1',
            'actual_owner':'toolchain-component','required_by':[consumer],
            'consumers':[{'consumer':consumer,'obligation_id':catalog.obligation_id(tid,consumer),
                'role':'primary','relationship':'required','rationale':'Explicit isolated required consumer',
                'legacy_index':0 if selector!=independent else 1,'legacy_key':consumer+(':'+str(0 if selector!=independent else 1))}],
            'dependency_contract':{'status':'complete','implementation':['shared.py'] if selector!=independent else [],
                'fixtures':[],'configuration':[],'data':[],'dynamic_inputs':[],'namespace_roots':['tests'],'services':[]},
            'environment_profile':{'status':'complete','distributions':['pytest','pluggy'],'environment_keys':[]},
            'isolation':{'state_completeness':'complete','parallel_safe':False,'scope':'private-fixture'},
            'resource_keys':[],'grouping_constraints':{'batch':'compatible','order_independent':True,'state_contract':'private'}})
    policy['catalog']={'schema':catalog.CATALOG_V1,'targets':rows,
        'components':{'schema':catalog.COMPONENT_V1,'authority':'ADR-0041','skills':{}}}
    put(current,api.POLICY,json.dumps(policy))
    bargs=['--skill','vdd','--target',b,'--workers','1']
    first=recorded_invoke(current,'run','--out','logs/b-green',*bargs)
    assert first.returncode==0,first.stdout+first.stderr
    admitted=recorded_invoke(current,'admit','--measurement','logs/b-green/measurement.json')
    assert admitted.returncode==0,admitted.stdout+admitted.stderr
    assert recorded_invoke(current,'check','--skill','vdd').returncode==0
    pending=recorded_invoke(current,'run','--out','logs/b-pending',*bargs)
    assert pending.returncode==0 and api.read_json(current/'logs/b-pending/run.json')['attempts']==[]
    measured=api.read_json(current/'logs/b-pending/measurement.json')
    pointer=(current/api.STORE/'current.json').read_bytes();current_candidate=api.candidate(current,['vdd'])
    assert measured['predecessor']==api.current(current)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/ab-failed/session.json',a))
    assert api.candidate(current,['vdd'])==current_candidate and (current/api.STORE/'current.json').read_bytes()==pointer
    linked=c.known_banks(api,current,b,catalog.target_id(b))
    proof=next(r for r in linked if r.get('read_only_failure'))
    assert proof['budget_owner_root']==str(owner) and proof['bank_key']==keys[b] and proof['budget_state']['failures']==1
    assert not (current/'logs/workflow-unit-budgets/skill-baseline'/(keys[b]+'.json')).exists()
    # Direct real consumers reject unknown related versions before any B run.
    link=current/'logs/skill-regression-bank-links'/(catalog.target_id(b)+'.jsonl')
    link_bytes=link.read_bytes();future=[json.loads(line) for line in link_bytes.splitlines()]
    for row in future:
        if row['schema']==bridge.FAILURE_LINK:row['schema']='toolchain.native-regression-failure-link.v99'
    link.write_bytes(b''.join(api.wire(row)+b'\n' for row in future))
    for action in (('admit','--measurement','logs/b-pending/measurement.json'),('check','--skill','vdd')):
        denied=recorded_invoke(current,*action)
        assert denied.returncode==1 and 'regression-bank-link-schema' in denied.stdout
        assert api.candidate(current,['vdd'])==current_candidate and (current/api.STORE/'current.json').read_bytes()==pointer
    link.write_bytes(link_bytes)
    # Direct real consumers reject, without first running B after discovery.
    denied=recorded_invoke(current,'admit','--measurement','logs/b-pending/measurement.json')
    assert denied.returncode==1 and 'related-original-failure-needs-owner-confirmation' in denied.stdout
    denied=recorded_invoke(current,'check','--skill','vdd')
    assert denied.returncode==1 and 'related-original-failure-needs-owner-confirmation' in denied.stdout
    assert (current/api.STORE/'current.json').read_bytes()==pointer
    e.verify_coverage(api,current,measured['coverage'],measured['candidate'],live=False)
    admission=api.record(current,api.current(current)['platforms'][api.platform_key()]['vdd'])
    e.read_coverage_certificate(api,current,admission,live=False)
    mixed=['--target',a,'--target',b,'--target',independent,'--workers','1']
    for name in ('ab-one','ab-two'):
        result=recorded_invoke(current,'run','--out','logs/'+name,*mixed)
        assert result.returncode==1,result.stdout+result.stderr
        state=api.read_json(current/('logs/'+name+'/run.json'))
        assert all(b not in e.verify_attempt(api,current,ref)['binding']['selectors'] for ref in state['attempts'])
        bitems=[v for k,v in state['claims'].items() if state['plan']['obligations'][k]['selector']==b]
        assert bitems and all('related-original-failure' in str(v['reasons']) for v in bitems)
        assert old_b.read_bytes()==b_before
    history=c._lineage(api,current,d['target_id']);last=e.verify_attempt(api,current,history['attempts'][-1]['reference'])
    review={'schema':'toolchain.regression-retry-review.v2','target_id':d['target_id'],
        'legacy_origin_sha256':api.digest(api.wire(d)),'attempts_sha256':api.digest(api.wire(history['attempts'])),
        'candidate_sha256':last['binding']['candidate_sha256'],'context_sha256':bridge.review_context_sha(api,last),
        'impact_assessment':'Only A is confirmed and reviewed; B keeps its own original failure and bank.',
        'protection_evidence':[r['reference'] for r in history['attempts']],'authorizes':[]}
    put(current,'logs/a-review.json',json.dumps(review))
    result=recorded_invoke(current,'run','--out','logs/a-reviewed','--skill','quick-dev',
        '--target',a,'--target',independent,'--retry-review','logs/a-review.json','--workers','1')
    assert result.returncode==0,result.stdout+result.stderr
    assert api.read_json(current/'logs/a-reviewed/run.json')['attempts']==[]
    assert recorded_invoke(current,'check','--skill','vdd').returncode==1
    index=bridge.index_path(api,current,d['target_id']);broken=api.read_json(index);broken['schema']='toolchain.native-regression-bridge.v99'
    index.write_bytes(api.wire(broken));raw=index.read_bytes()
    blocked=recorded_invoke(current,'run','--out','logs/b-after-bad-a',*bargs)
    assert blocked.returncode==1 and api.read_json(current/'logs/b-after-bad-a/run.json')['attempts']==[]
    separate=recorded_invoke(current,'run','--out','logs/c-after-bad-a','--skill','quick-dev',
        '--target',independent,'--workers','1')
    assert separate.returncode==0,separate.stdout+separate.stderr
    assert index.read_bytes()==raw and old_b.read_bytes()==b_before
    assert (current/api.STORE/'current.json').read_bytes()==pointer
    assert all((owner/name).read_bytes()==value for name,value in retained.items())


@pytest.mark.parametrize('association',['selector','file'])
def test_native_bridge_related_unknown_failure_link_rejects_locally_without_native(tmp_path,association):
    root=tmp_path/'current';selector='tests/test_original_b.py';tid=catalog.target_id(selector)
    other='tests/test_unrelated_a.py';other_id=catalog.target_id(other)
    file_id=tid if association=='file' else other_id
    row={'schema':'toolchain.native-regression-failure-link.v99',
        'selector':other if association=='file' else selector,
        'target_id':other_id if association=='file' else tid,'authorizes':[]}
    put(root,'logs/skill-regression-bank-links/'+file_id+'.jsonl',json.dumps(row)+'\n')
    with pytest.raises(ValueError,match='regression-bank-link-schema'):
        bridge.guard_linked_failures(api,root,selector,tid)
    if association=='selector':
        with pytest.raises(ValueError,match='regression-bank-link-schema'):
            bridge.guard_linked_failures(api,root,selector+'::test_original_b',catalog.target_id(selector+'::test_original_b'))
    independent='tests/test_independent_c.py'
    bridge.guard_linked_failures(api,root,independent,catalog.target_id(independent))
    assert not (root/'logs/workflow-unit-budgets').exists()
