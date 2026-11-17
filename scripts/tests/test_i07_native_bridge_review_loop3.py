"""ADR-0041/0062: bounded loop-3 local observations and damaged scope witnesses."""
import copy
import json
import shutil
from pathlib import Path
import pytest
from scripts.tests.test_i07_native_bridge import api,c,e,bridge,catalog,pair,put,TARGET,originals


@pytest.fixture(scope='module')
def scope_template(tmp_path_factory):
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    return orchestration_root(tmp_path_factory.mktemp('loop3-scope-template')/'root')


@pytest.mark.parametrize('fault',['null-hints','integer-hints','damaged-json','array','selectors-null','legacy-array'])
def test_loop3_malformed_associations_block_only_known_scope(tmp_path,scope_template,fault):
    root=tmp_path/'current';shutil.copytree(scope_template,root)
    a,b=api.policy(root)['catalog']['targets'];parent=a['selector'].split('::')[0]
    if fault in {'null-hints','integer-hints','damaged-json'}:
        value={'schema':bridge.INTENT,'target_id':a['target_id'],'target':a['selector'],
            '_scope_hints':None if fault=='null-hints' else 17}
        file=bridge.index_path(api,root,a['target_id'])
        put(root,file.relative_to(root).as_posix(),'{damaged' if fault=='damaged-json' else json.dumps(value))
        guard=lambda s,t:bridge.guard_linked_failures(api,root,s,t)
    else:
        value=[] if fault=='array' else {'schema':bridge.LINEAGE,'target_id':a['target_id'],
            'banks':[],'attempts':[],'selectors':None if fault=='selectors-null' else [a['selector']],
            'legacy_origin':[] if fault=='legacy-array' else {},'authorizes':[]}
        put(root,'logs/skill-regression-lineages/'+a['target_id']+'.json',json.dumps(value))
        guard=lambda s,t:c._related_v3_banks(api,root,s,t)
    guard(b['selector'],b['target_id'])
    for selector in (a['selector'],parent):
        # A different stable ID must still match the catalog-proven parent scope.
        with pytest.raises((ValueError,KeyError,TypeError)):
            guard(selector,'target-'+'c'*64)
    assert not list((root/'logs').glob('*/process.json'))


@pytest.mark.parametrize('error',['',0,False,[],{},'ValueError',None])
def test_loop3_stable_success_requires_null_error(tmp_path,error):
    file=put(tmp_path,'logs/context.json',json.dumps({'snapshot':{'fixture':'sealed'}}))
    reference=c._reference(api,tmp_path,file)
    digest=api.digest(api.wire({'fixture':'sealed'}))
    boundary={'schema':bridge.STABILITY,'context':reference,'availability':'observed',
        'expected_sha256':digest,'observed_sha256':digest,'stable':True,'error':error,'authorizes':[]}
    attempt={'execution_stability':boundary,'binding':{'frozen_current':{'context':reference}}}
    if error is None:bridge.verify_execution_stability(api,tmp_path,attempt,{'input-stability.json':boundary})
    else:
        with pytest.raises(ValueError,match='execution-stability-binding'):
            bridge.verify_execution_stability(api,tmp_path,attempt,{'input-stability.json':boundary})


def add_independent(current):
    policy=api.read_json(current/api.POLICY);other=copy.deepcopy(policy['catalog']['targets'][0])
    selector='tests/test_independent_c.py';put(current,selector,'def test_c():\n    assert 7 * 7 == 49\n')
    other.update(selector=selector,target_id=catalog.target_id(selector))
    other['dependency_contract'].update(status='complete',implementation=[])
    for consumer in other['consumers']:
        name=consumer['consumer']
        index=max(c['legacy_index'] for row in policy['catalog']['targets'] for c in row['consumers'] if c['consumer']==name)+1
        consumer.update(obligation_id=catalog.obligation_id(other['target_id'],name),
            legacy_index=index,legacy_key=name+':'+str(index))
    policy['catalog']['targets'].append(other);put(current,api.POLICY,json.dumps(policy))
    return selector


@pytest.mark.parametrize('fault',['missing','unreadable'])
def test_loop3_unverified_end_retains_attempt_cost_and_independent_execution(tmp_path,monkeypatch,fault):
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path,metadata='unknown');independent=add_independent(current)
    incidental=fault=='missing'
    if incidental:
        policy=api.read_json(current/api.POLICY);row=policy['catalog']['targets'][0];row['required_by']=[]
        for consumer in row['consumers']:
            consumer.update(role='incidental',relationship='unrelated',rationale='No dependency on the independent primary C interface.',
                unrelated_evidence={'source':independent+'::test_c','source_sha256':api.digest((current/independent).read_bytes()),
                    'reason':'C is a source-bound pure assertion with no A imports, data, service or execution dependency.'})
        put(current,api.POLICY,json.dumps(policy))
    expected='ready' if incidental else 'partial'
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    protected=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);prior=api.read_json(bank)
    context_file=current/d['context_slot'];saved=None;cut=False
    atomic=api.atomic;read=bridge.read_current_context;execute=scheduler.execute
    def disappear(file,value,**kwargs):
        nonlocal saved,cut
        result=atomic(file,value,**kwargs)
        if file.name=='resources.json' and file.is_relative_to(current/'logs/mixed-unavailable'):
            request=api.read_json(file.parent/'request.json')
            if request['frozen']['selectors']==[TARGET]:
                saved=context_file.read_bytes();cut=True
                if fault=='missing':context_file.unlink()
        return result
    def unavailable(api_,root,reference):
        if cut and fault=='unreadable' and root==current and reference.get('path')==d['context_slot']:
            raise PermissionError('synthetic-end-context-read-denied')
        return read(api_,root,reference)
    def ordered(jobs,*args,**kwargs):
        # Keep C pending when the native A end-context fault is injected.
        jobs.sort(key=lambda job:job['selectors']!=[TARGET])
        for index,job in enumerate(jobs):job['order']=index
        return execute(jobs,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',disappear);patch.setattr(bridge,'read_current_context',unavailable);patch.setattr(scheduler,'execute',ordered)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,independent],'logs/mixed-unavailable',workers=1)
        assert result['status']==expected
        state=c.regression_status(api,current,result['run']);assert len(state['attempts'])==2
        observations=list((current/'logs/mixed-unavailable').glob('*/observation.json'));assert len(observations)==1
        observation=api.read_json(observations[0]);assert observation['schema']==e.OBSERVATION and observation['authorizes']==[]
        assert isinstance(observation['error']['type'],str) and observation['error']['type']
        assert isinstance(observation['error']['message'],str) and observation['error']['message']
        assert all(item['next_action']=='diagnose-attempt-authentication' for oid,item in state['claims'].items()
            if state['plan']['obligations'][oid]['selector']==TARGET)
        with pytest.raises((ValueError,OSError)):e.verify_attempt(api,current,observation['attempt'])
        with pytest.raises((ValueError,OSError)):e.verify_attempt(api,current,c._reference(api,current,observations[0]))
        c.regression_observe(api,current,result['run'],'explicit-check')
        if incidental:
            assert state['views']['primary']['state']=='ready' and state['views']['incidental']['state']=='incomplete'
            measurement=api.read_json(current/result['measurement'])
            e.verify_coverage(api,current,measurement['coverage'],measurement['candidate'],live=True)
            assert all(obligation['selector']==independent for oid,obligation in measurement['coverage']['plan']['obligations'].items()
                if oid in measurement['coverage']['claims'])
            api.admit_measurement(current,result['measurement'])
            for subject in ('quick-dev','vdd'):
                admission=api.approved(current,subject)
                e.read_coverage_certificate(api,current,admission,live=True)
        replay=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,independent],'logs/pending-context',workers=1,resume_from=result['run'])
        assert replay['status']==expected and not api.read_json(current/replay['run'])['attempts']
    assert cut and saved is not None
    history=c._lineage(api,current,tid);assert len(history['attempts'])==1
    row=history['attempts'][0];assert row['state']=='incomplete' and row['observation']==c._reference(api,current,observations[0])
    directory=(current/row['reference']['path']).parent
    raw_exit=api.read_json(directory/'exit.json');report=api.read_json(directory/'case-report.json')
    end=api.read_json(directory/'budget-end.json');boundary=api.read_json(directory/'input-stability.json')
    assert raw_exit['exit_code']==0 and raw_exit['cleanup']=='confirmed' and raw_exit['reader_complete'] is True
    assert all(event['outcome']=='passed' for event in report['events'])
    assert boundary['availability']=='unavailable' and boundary['stable'] is False
    assert api.read_json(bank)==end and end['spent']>prior['spent'] and end['failures']==prior['failures']==1
    for oid,item in state['claims'].items():
        selector=state['plan']['obligations'][oid]['selector']
        assert item['evidence_state']==('incomplete' if selector==TARGET else 'passed')
    assert state['metrics']['process_starts']==state['process_owner']['processes_started']==2
    assert state['metrics']['fresh_attempts']==2 and state['metrics']['observation_accounting']=={'schema':e.OBSERVATION_ACCOUNTING,'authenticated_attempts':1,'unverified_attempts':1,'authorizes':[]}
    assert state['metrics']['collected_nodes']==len(report['selected'])+1
    assert state['metrics']['phase_events']==len(report['events'])+3
    assert (current/'logs/mixed-unavailable/measurement.json').exists()==incidental
    context_file.write_bytes(saved)
    authenticated=e.verify_attempt(api,current,row['reference']);gid=next(iter(authenticated['groups']))
    assert not e.group_inputs_stable(authenticated,gid)
    obligation=next(o for o in state['plan']['obligations'].values() if o['selector']==TARGET)
    claim=e.claim(api,current,state['plan'],obligation,row['reference'],live=True)
    assert claim['evidence_state']=='incomplete'
    with pytest.raises(ValueError,match='awaiting-authentication'):
        c.verify_lineage_claim(api,current,obligation,claim)
    again=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,independent],'logs/restored-context',workers=1,resume_from=result['run'])
    assert again['status']==expected and not api.read_json(current/again['run'])['attempts']
    assert api.read_json(bank)==end and len(c._lineage(api,current,tid)['attempts'])==1
    assert all((owner/name).read_bytes()==raw for name,raw in protected.items())


@pytest.mark.parametrize('fault',['end','ledger'])
def test_loop3_secondary_batch_settlement_failure_retains_lease_and_no_recharge(tmp_path,monkeypatch,fault):
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'current');policy=api.read_json(root/api.POLICY)
    selectors=[r['selector'] for r in policy['catalog']['targets']];independent=add_independent(root)
    atomic=api.atomic;cut=False;secondary=None
    def fail_extra(file,value,**kwargs):
        nonlocal cut,secondary
        if file.name.startswith('budget-end-') and file.name.endswith('.json'):
            request=api.read_json(file.parent/'request.json');keys=request['frozen']['budget_keys']
            if len(keys)>1 and set(request['frozen']['selectors'])==set(selectors):
                secondary=keys[1]
                if fault=='end':cut=True;raise OSError('synthetic-secondary-end-failure')
        if fault=='ledger' and file.parent.name=='skill-baseline' and file.stem==secondary and 'active_attempt' not in value:
            cut=True;raise OSError('synthetic-secondary-ledger-failure')
        return atomic(file,value,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',fail_extra)
        result=c.regression_run(api,root,['quick-dev','vdd'],[*selectors,independent],'logs/batch-fault',workers=1)
    assert cut and result['status']=='partial'
    state=api.read_json(root/result['run']);assert len(state['attempts'])==2
    original=next(e.verify_attempt(api,root,ref) for ref in state['attempts'] if len(e.verify_attempt(api,root,ref)['binding']['selectors'])>1)
    directory=(root/next(ref['path'] for ref in state['attempts'] if e.verify_attempt(api,root,ref)==original)).parent
    keys=original['binding']['budget_keys'];assert secondary==keys[1]
    primary_bank=c._bank_path(api,root,keys[0]);bank=c._bank_path(api,root,secondary)
    primary=primary_bank.read_bytes();held=bank.read_bytes()
    assert 'active_attempt' not in api.read_json(primary_bank) and 'active_attempt' in api.read_json(bank)
    assert (bank.parent/'.leases'/(secondary+'.json')).exists()
    assert api.read_json(directory/'exit.json')['cleanup']=='confirmed'
    if fault=='end':assert not (directory/('budget-end-'+secondary+'.json')).exists()
    else:assert (directory/('budget-end-'+secondary+'.json')).exists()
    for oid,item in state['claims'].items():
        selector=state['plan']['obligations'][oid]['selector']
        if selector==independent:assert item['evidence_state']=='passed'
        if any(original['budget_keys'][gid]==secondary and g['selector']==selector for gid,g in original['groups'].items()):
            assert item['evidence_state']=='incomplete'
    replay=c.regression_run(api,root,['quick-dev','vdd'],[*selectors,independent],'logs/batch-no-recharge',workers=1,resume_from=result['run'])
    assert replay['status']=='partial' and not api.read_json(root/replay['run'])['attempts']
    assert primary_bank.read_bytes()==primary and bank.read_bytes()==held
    assert not (root/'logs/batch-fault/measurement.json').exists()


def test_loop3_distinct_current_root_cannot_claim_original_child(tmp_path):
    owner,current,old,tid=pair(tmp_path)
    other=tmp_path/'other-current';shutil.copytree(current,other)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    protected=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);before=bank.read_bytes()
    child=owner/'logs/failure/continuation-claim.json';child_bytes=child.read_bytes()
    with pytest.raises((ValueError,FileExistsError)):
        bridge.prepare(api,other,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    assert child.read_bytes()==child_bytes and bank.read_bytes()==before
    descriptor=api.read_json(bridge.index_path(api,other,tid));assert descriptor['schema']==bridge.INTENT
    assert list((other/'logs/skill-regression-bank-links').glob('*.jsonl'))
    blocked=c.regression_run(api,other,['quick-dev','vdd'],[TARGET],'logs/no-successor',workers=1)
    state=api.read_json(other/blocked['run']);assert blocked['status']=='partial' and state['attempts']==[]
    assert state['process_owner']['processes_started']==0 and child.read_bytes()==child_bytes and bank.read_bytes()==before
    assert all((owner/name).read_bytes()==raw for name,raw in protected.items())



def test_loop3_required_snapshots_exclude_corrupt_incidental_lineage(tmp_path):
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'current');policy=api.read_json(root/api.POLICY)
    a,primary=policy['catalog']['targets'];a['required_by']=[]
    for consumer in a['consumers']:
        consumer.update(role='incidental',relationship='unrelated',
            rationale='The primary beta assertion does not call or require alpha.',
            unrelated_evidence={'source':primary['selector'],
                'source_sha256':api.digest((root/primary['selector'].split('::',1)[0]).read_bytes()),
                'reason':'Source-bound beta is a pure assertion independent of alpha and its lineage state.'})
    put(root,api.POLICY,json.dumps(policy))
    file=put(root,'logs/skill-regression-lineages/'+a['target_id']+'.json','[]\n');corrupt=file.read_bytes()
    result=c.regression_run(api,root,['quick-dev','vdd'],[a['selector'],primary['selector']],
        'logs/corrupt-incidental',workers=1,batch=False)
    assert result['status']=='ready'
    state=c.regression_status(api,root,result['run'])
    assert state['views']['primary']['state']=='ready' and state['views']['incidental']['state']=='incomplete'
    assert len(state['attempts'])==state['process_owner']['processes_started']==1
    original=e.verify_attempt(api,root,state['attempts'][0]);assert original['binding']['selectors']==[primary['selector']]
    for oid,item in state['claims'].items():
        selector=state['plan']['obligations'][oid]['selector']
        assert item['evidence_state']==('incomplete' if selector==a['selector'] else 'passed')
    ready=api.read_json(root/'logs/corrupt-incidental/primary-ready.json')
    measurement=api.read_json(root/result['measurement'])
    for proof in (ready,measurement['coverage']):
        assert set(proof['lineages'])=={primary['target_id']}
        assert all(state['plan']['obligations'][oid]['required'] for oid in proof['claims'])
    e.verify_coverage(api,root,measurement['coverage'],measurement['candidate'],live=True)
    api.admit_measurement(root,result['measurement'])
    for subject in ('quick-dev','vdd'):
        e.read_coverage_certificate(api,root,api.approved(root,subject),live=True)
    assert file.read_bytes()==corrupt
    assert not list((root/'logs/corrupt-incidental').glob('*/observation.json'))
