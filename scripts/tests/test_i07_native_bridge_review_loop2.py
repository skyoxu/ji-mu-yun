"""ADR-0041/0062: local mixed requests and honest native end accounting."""
import copy
import json
from contextlib import contextmanager
from pathlib import Path
import pytest
from scripts.tests.test_i07_native_bridge import api,c,e,bridge,catalog,pair,put,TARGET,originals


@pytest.mark.parametrize('fault',['scope-list','scope-dict','scope-scalar','schema-list','decode','read','empty'])
def test_loop2_scope_hints_and_link_io_remain_local(tmp_path,monkeypatch,fault):
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'current',bootstrap=False)
    a,b=api.policy(root)['catalog']['targets']
    if fault.startswith('scope-') or fault=='schema-list':
        hint={'scope-list':[],'scope-dict':{},'scope-scalar':17,'schema-list':a['target_id']}[fault]
        file=bridge.index_path(api,root,a['target_id'])
        put(root,file.relative_to(root).as_posix(),json.dumps({'schema':[] if fault=='schema-list' else 'unknown','target_id':hint,'target':a['selector']}))
        # Invalid hint types cannot poison an unrelated catalog target.
        bridge.guard_linked_failures(api,root,b['selector'],b['target_id'])
        with pytest.raises(ValueError,match='bridge-unknown-version'):
            bridge.guard_linked_failures(api,root,a['selector'],a['target_id'])
        plan=e.plan(api,root,['quick-dev','vdd'],[a['selector'],b['selector']],workers=1)
        assert any(g.get('bridge_blocker',{}).get('schema')==bridge.BLOCKER for g in plan['physical_groups'].values() if g['row']['target_id']==a['target_id'])
    else:
        file=put(root,'logs/skill-regression-bank-links/'+a['target_id']+'.jsonl','')
        if fault=='decode':file.write_bytes(b'\xff\xfe')
        original_read=Path.read_text
        def deny(path,*args,**kwargs):
            if path==file:raise PermissionError('synthetic-link-read-denied')
            return original_read(path,*args,**kwargs)
        with monkeypatch.context() as patch:
            if fault=='read':patch.setattr(Path,'read_text',deny)
            for guard in (lambda s,t:c.known_banks(api,root,s,t),lambda s,t:bridge.guard_linked_failures(api,root,s,t)):
                guard(b['selector'],b['target_id'])
                with pytest.raises(ValueError,match='related-original-failure-link-invalid'):guard(a['selector'],a['target_id'])
    assert not list((root/'logs').glob('*/request.json'))


@pytest.mark.parametrize('fault',['source','catalog'])
def test_loop2_local_rechecks_after_actual_original_bank_acquisition(tmp_path,monkeypatch,fault):
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    retained=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);before=bank.read_bytes()
    plan=e.plan(api,current,['quick-dev','vdd'],[TARGET],workers=1,batch=False)
    group=next(iter(plan['physical_groups'].values()))
    binding={'schema':bridge.ATTEMPT,'budget_owner':{'schema':bridge.OWNER,'execution_root':str(current),'origin':d},
        'producer_root':str(current),'executable':__import__('sys').executable,'execution_recipe':e.EXECUTION_RECIPE,
        'budget_keys':[d['bank_key']],'selectors':[TARGET],'budget_selectors':{d['bank_key']:[TARGET]},
        'selector_cases':{TARGET:group['input_contract']['cases']}}
    lease=scheduler.budget_lease;changed=False
    file=current/('shared.py' if fault=='source' else api.POLICY);raw=file.read_bytes()
    @contextmanager
    def change_when_acquired(api_,root,key,out,**kwargs):
        nonlocal changed
        with lease(api_,root,key,out,**kwargs) as acquired:
            if root==owner and not changed:
                changed=True
                if fault=='source':file.write_bytes(raw+b'# held source mutation\n')
                else:
                    policy=json.loads(raw);policy['catalog']['targets'][0]['contract_revision']='held-change'
                    file.write_bytes(api.wire(policy)+b'\n')
            yield acquired
    with monkeypatch.context() as patch:
        patch.setattr(scheduler,'budget_lease',change_when_acquired)
        with pytest.raises(ValueError,match='bridge-current-(source|unit-source)-changed'):
            with bridge.execution_owner(api,current,binding,budget_key=d['bank_key']):
                pytest.fail('Changed local contract must refuse before reservation')
    file.write_bytes(raw)
    assert changed and bank.read_bytes()==before
    assert all((owner/name).read_bytes()==content for name,content in retained.items())
    assert not (current/'logs/held-output').exists()


@pytest.mark.parametrize('fault',['missing','unreadable'])
def test_loop2_unavailable_end_context_settles_real_cost_once(tmp_path,monkeypatch,fault):
    owner,current,old,tid=pair(tmp_path,metadata='unknown')
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    retained=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);prior=api.read_json(bank)
    context_file=current/d['context_slot'];saved=None;cut=False
    atomic=api.atomic;read=bridge.read_current_context
    def disappear_after_resources(file,value,**kwargs):
        nonlocal saved,cut
        result=atomic(file,value,**kwargs)
        if file.name=='resources.json' and file.is_relative_to(current/'logs/end-unavailable'):
            assert api.read_json(file.parent/'exit.json')['cleanup']=='confirmed'
            saved=context_file.read_bytes();cut=True
            if fault=='missing':context_file.unlink()
        return result
    def unavailable(api_,root,reference):
        if cut and fault=='unreadable' and root==current and reference.get('path')==d['context_slot']:
            raise PermissionError('synthetic-context-end-read-denied')
        return read(api_,root,reference)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',disappear_after_resources);patch.setattr(bridge,'read_current_context',unavailable)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/end-unavailable',workers=1)
        assert result['status']=='partial'
        state=api.read_json(current/result['run']);assert len(state['attempts'])==1
        assert all(item['evidence_state']=='incomplete' for item in state['claims'].values())
    assert cut and saved is not None
    directory=next((current/'logs/end-unavailable').glob('*/exit.json')).parent
    exit_=api.read_json(directory/'exit.json');report=api.read_json(directory/'case-report.json')
    boundary=api.read_json(directory/'input-stability.json');end=api.read_json(directory/'budget-end.json')
    assert exit_['exit_code']==0 and exit_['cleanup']=='confirmed' and exit_['reader_complete'] is True
    assert all(event['outcome']=='passed' for event in report['events'])
    assert boundary['schema']==bridge.STABILITY and boundary['availability']=='unavailable'
    assert boundary['stable'] is False and boundary['expected_sha256'] is None and boundary['observed_sha256'] is None
    assert boundary['error'] and boundary['context']['path']==d['context_slot']
    assert boundary['context']['sha256']==api.digest(saved)
    assert api.read_json(bank)==end and end['spent']>prior['spent'] and end['failures']==prior['failures']==1
    if fault=='missing':
        with pytest.raises((ValueError,OSError)):e.verify_attempt(api,current,c._reference(api,current,directory/'attempt.json'))
    context_file.write_bytes(saved)
    original=e.verify_attempt(api,current,c._reference(api,current,directory/'attempt.json'))
    gid=next(iter(original['groups']));assert original['projections'][gid]['evidence_state']=='passed'
    assert not e.group_inputs_stable(original,gid)
    plan=api.read_json(current/'logs/end-unavailable/plan.json');origin=api.read_json(current/'logs/end-unavailable/run-origin.json')
    obligation=next(iter(plan['obligations'].values()))
    claim=e.claim(api,current,plan,obligation,c._reference(api,current,directory/'attempt.json'),current_run=origin,live=True)
    assert claim['evidence_state']=='incomplete' and 'inputs-changed-during-execution' in claim['reasons']
    again=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/no-second-charge',workers=1)
    assert again['status']=='partial' and api.read_json(current/'logs/no-second-charge/run.json')['attempts']==[]
    assert api.read_json(bank)==end and all((owner/name).read_bytes()==content for name,content in retained.items())


@pytest.mark.parametrize('fault',['end','ledger'])
def test_loop2_settlement_persistence_failure_retains_accounting_constraint(tmp_path,monkeypatch,fault):
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'current');targets=[r['selector'] for r in api.policy(root)['catalog']['targets']]
    target,independent=targets
    atomic=api.atomic;cut=False
    def fail_settle(file,value,**kwargs):
        nonlocal cut
        selected=False
        if fault=='end' and file.name=='budget-end.json':
            selected=api.read_json(file.parent/'request.json')['frozen']['selectors']==[target]
        elif fault=='ledger' and file.parent.name=='skill-baseline' and 'active_attempt' not in value and file.exists():
            reservation=api.read_json(file).get('active_attempt',{})
            if reservation.get('out'):
                selected=api.read_json(root/reservation['out']/'request.json')['frozen']['selectors']==[target]
        if selected:
            cut=True;raise OSError('synthetic-settlement-persistence-failure')
        return atomic(file,value,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',fail_settle)
        result=c.regression_run(api,root,['quick-dev','vdd'],targets,'logs/unsettled-end',workers=1,batch=False)
    assert cut and result['status']=='partial'
    state=api.read_json(root/'logs/unsettled-end/run.json');assert len(state['attempts'])==2
    for oid,item in state['claims'].items():
        if state['plan']['obligations'][oid]['selector']==target:
            assert item['evidence_state']=='incomplete' and any('budget-proof-missing' in r or 'budget-changed-or-unsettled' in r for r in item['reasons'])
        else:assert item['evidence_state']=='passed'
    assert any(e.verify_attempt(api,root,ref)['binding']['selectors']==[independent] for ref in state['attempts'])
    directory=next(p.parent for p in (root/'logs/unsettled-end').glob('*/exit.json')
        if api.read_json(p.parent/'request.json')['frozen']['selectors']==[target])
    assert api.read_json(directory/'exit.json')['cleanup']=='confirmed'
    request=api.read_json(directory/'request.json');key=request['frozen']['budget_keys'][0]
    bank=c._bank_path(api,root,key);assert 'active_attempt' in api.read_json(bank)
    assert (bank.parent/'.leases'/(key+'.json')).exists()
    assert not (root/'logs/unsettled-end/measurement.json').exists()
    if fault=='end':assert not (directory/'budget-end.json').exists()


def test_loop2_stability_success_error_contradiction_is_rejected():
    reference={'path':'logs/context.json','sha256':'a'*64}
    boundary={'schema':bridge.STABILITY_V1,'context':reference,'expected_sha256':'b'*64,
        'observed_sha256':'b'*64,'stable':True,'error':'ValueError','authorizes':[]}
    with pytest.raises(ValueError,match='execution-stability-binding'):
        bridge.verify_execution_stability(api,Path.cwd(),{'execution_stability':boundary,
            'binding':{'frozen_current':{'context':reference}}},{'input-stability.json':boundary})


def test_loop2_old_missing_end_boundary_is_only_historical_fixture_variant(tmp_path):
    owner,current,old,tid=pair(tmp_path,metadata='unknown')
    bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/real-frozen',workers=1)
    state=api.read_json(current/'logs/real-frozen/run.json');reference=state['attempts'][0]
    original=e.verify_attempt(api,current,reference);original_bytes=(current/reference['path']).read_bytes()
    variant=copy.deepcopy(original);variant.pop('execution_stability');variant['artifacts'].pop('input-stability.json')
    file=put(current,'logs/real-frozen/'+Path(reference['path']).parent.name+'/old-format-variant.json',json.dumps(variant))
    put(current,'logs/old-format-variant-label.json',json.dumps({'fixture_variant':True,'native_historical_execution':False,'original':reference}))
    ref=c._reference(api,current,file);e.verify_attempt(api,current,ref)
    old_boundary=copy.deepcopy(original['execution_stability']);old_boundary.pop('availability')
    old_boundary['schema']=bridge.STABILITY_V1
    boundary_file=put(current,Path(reference['path']).parent.as_posix()+'/stability-v1-variant.json',json.dumps(old_boundary))
    v1=copy.deepcopy(original);v1['execution_stability']=old_boundary
    v1['artifacts']['input-stability.json']=c._reference(api,current,boundary_file)
    v1_file=put(current,Path(reference['path']).parent.as_posix()+'/v1-boundary-variant.json',json.dumps(v1))
    e.verify_attempt(api,current,c._reference(api,current,v1_file))
    obligation=next(iter(state['plan']['obligations'].values()))
    historical=e.claim(api,current,state['plan'],obligation,ref,live=False)
    assert historical['evidence_state']=='passed'
    live=e.claim(api,current,state['plan'],obligation,ref,live=True)
    assert live['evidence_state']!='passed' and 'frozen-current-end-boundary-missing' in live['reasons']
    assert (current/reference['path']).read_bytes()==original_bytes


@pytest.mark.parametrize('fault',['unknown','owner-busy','late-owner-busy'])
def test_loop2_mixed_bridge_blocker_does_not_stop_independent_native(tmp_path,monkeypatch,fault):
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path)
    policy=api.read_json(current/api.POLICY);other=copy.deepcopy(policy['catalog']['targets'][0])
    selector='tests/test_mixed_c.py';put(current,selector,'def test_c():\n    assert 7 * 7 == 49\n')
    other.update(selector=selector,target_id=catalog.target_id(selector));other['dependency_contract']['implementation']=[]
    for consumer in other['consumers']:
        consumer.update(obligation_id=catalog.obligation_id(other['target_id'],consumer['consumer']),legacy_index=1,legacy_key=consumer['consumer']+':1')
    policy['catalog']['targets'].append(other);put(current,api.POLICY,json.dumps(policy))
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    retained=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);before=bank.read_bytes()
    index=bridge.index_path(api,current,tid);saved=index.read_bytes()
    if fault=='unknown':
        malformed=json.loads(saved);malformed['schema']='toolchain.native-regression-bridge.v99';index.write_bytes(api.wire(malformed)+b'\n')
    from contextlib import nullcontext
    lease=scheduler.budget_lease(api,owner,d['bank_key'],'synthetic-held-owner') if fault=='owner-busy' else nullcontext()
    original_lease=scheduler.budget_lease
    @contextmanager
    def late_conflict(api_,root,key,output,**kwargs):
        if root==owner and output=='native-bridge-execute':
            raise FileExistsError('synthetic-late-original-owner-busy')
        with original_lease(api_,root,key,output,**kwargs) as acquired:yield acquired
    with monkeypatch.context() as patch,lease:
        if fault=='late-owner-busy':patch.setattr(scheduler,'budget_lease',late_conflict)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,selector],'logs/mixed-blocker',workers=1)
    state=api.read_json(current/'logs/mixed-blocker/run.json')
    assert result['status']=='partial' and len(state['attempts'])==1
    assert e.verify_attempt(api,current,state['attempts'][0])['binding']['selectors']==[selector]
    for oid,item in state['claims'].items():
        target=state['plan']['obligations'][oid]['selector']
        if target==TARGET:
            assert item['evidence_state']=='incomplete'
            reason={'unknown':'bridge-unknown-version','owner-busy':'original-owner-lease-held',
                'late-owner-busy':'synthetic-late-original-owner-busy'}[fault]
            assert any(reason in message for message in item['reasons'])
        else:assert item['evidence_state']=='passed'
    assert bank.read_bytes()==before and all((owner/name).read_bytes()==content for name,content in retained.items())
    if fault=='unknown':assert index.read_bytes()!=saved


def test_loop2_execution_handoff_never_relabels_post_start_errors_as_prelaunch(tmp_path):
    error=FileNotFoundError('synthetic-post-handoff-missing-artifact')
    with pytest.raises(FileNotFoundError) as failure:
        with bridge.execution_owner(api,tmp_path,{},budget_key='unused'):
            raise error
    assert failure.value is error and not isinstance(failure.value,bridge.PrelaunchBlocked)
