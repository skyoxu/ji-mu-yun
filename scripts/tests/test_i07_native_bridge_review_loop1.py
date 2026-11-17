"""ADR-0041/0062: bounded loop-1 native bridge regression witnesses."""
import copy
import json
from pathlib import Path
import pytest
from scripts.tests.test_i07_native_bridge import api,c,e,bridge,catalog,pair,put,recorded_invoke,TARGET,originals


@pytest.mark.parametrize('fault',['invalid-json','scalar','filename','row-id'])
def test_local_bank_link_parser_matches_dispatch_and_live_consumers(tmp_path,fault):
    from scripts.tests.test_skill_baseline import small_root
    root=small_root(tmp_path/'current');a='tests/test_a.py';b='tests/test_b.py'
    aid=catalog.target_id(a);bid=catalog.target_id(b)
    row={'schema':'toolchain.native-regression-failure-link.v99','target_id':aid if fault=='row-id' else bid,'selector':b}
    raw='{invalid' if fault=='invalid-json' else '17' if fault=='scalar' else json.dumps(row)
    file_id=catalog.target_id('tests/test_other.py') if fault=='row-id' else aid
    file=put(root,'logs/skill-regression-bank-links/'+file_id+'.jsonl',raw+'\n')
    for guard in (lambda s,t:c.known_banks(api,root,s,t),lambda s,t:bridge.guard_linked_failures(api,root,s,t)):
        guard('tests/test_c.py',catalog.target_id('tests/test_c.py'))
        with pytest.raises(ValueError,match='regression-.*(link-invalid|link-schema)'):guard(a,aid)
        if fault in {'filename','row-id'}:
            with pytest.raises(ValueError,match='regression-bank-link-schema'):guard(b,bid)
    assert file.read_text(encoding='utf-8')==raw+'\n'
    assert not (root/'logs/workflow-unit-budgets').exists()


@pytest.mark.parametrize('mode',['complete-inputs','services','drift'])
def test_frozen_native_end_boundary_and_explicit_current_contracts(tmp_path,mode):
    owner,current,old,tid=pair(tmp_path,metadata='unknown' if mode=='drift' else 'complete')
    retained=originals(owner,old)
    if mode!='drift':
        put(current,'logs/input-data.json','{"value":1}')
        put(current,'logs/inputs.json',json.dumps({'schema':'toolchain.regression-inputs.v1','roots':['logs/input-data.json']}))
    if mode=='services':
        policy=api.read_json(current/api.POLICY)
        policy['catalog']['targets'][0]['dependency_contract']['services']=['current-fixture-interface']
        put(current,api.POLICY,json.dumps(policy))
    if mode=='drift':
        feature=current/TARGET
        feature.write_bytes(feature.read_bytes()+b"    (Path.cwd()/'logs/input-data.json').write_text('{\"value\":2}')\n")
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    assert d['current_mode']==bridge.FROZEN
    assert d['current_input_contract']['complete']==(mode=='complete-inputs')
    before=c._bank_path(api,current,d['bank_key']).read_bytes()
    result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/boundary',workers=1)
    assert result['status']=='partial'
    state=api.read_json(current/'logs/boundary/run.json');assert len(state['attempts'])==1
    original=e.verify_attempt(api,current,state['attempts'][0])
    raw_exit=c._read(api,current,original['artifacts']['exit.json'])
    assert raw_exit['exit_code']==0 and raw_exit['cleanup']=='confirmed'
    assert all(p['evidence_state']=='passed' for p in original['projections'].values())
    boundary=original['execution_stability'];assert boundary['schema']==bridge.STABILITY
    assert boundary['stable']==(mode!='drift')
    after=c._bank_path(api,current,d['bank_key']).read_bytes()
    assert after!=before and json.loads(after)['failures']==1
    obligation=next(iter(state['plan']['obligations'].values()))
    run_origin=api.read_json(current/'logs/boundary/run-origin.json')
    fresh=e.claim(api,current,state['plan'],obligation,state['attempts'][0],current_run=run_origin,live=True)
    if mode=='drift':
        assert fresh['evidence_state']=='incomplete' and 'inputs-changed-during-execution' in fresh['reasons']
        put(current,'logs/input-data.json','{"value":1}')
        restored=e.claim(api,current,state['plan'],obligation,state['attempts'][0],current_run=run_origin,live=True)
        assert restored['evidence_state']=='incomplete' and 'inputs-changed-during-execution' in restored['reasons']
        assert not e.group_inputs_stable(e.verify_attempt(api,current,state['attempts'][0]),next(iter(original['groups'])))
        again=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/restored',workers=1)
        subsequent=api.read_json(current/'logs/restored/run.json')
        assert again['status']=='partial' and len(subsequent['attempts'])==1
        assert subsequent['attempts'][0]!=state['attempts'][0]
        assert all(item['origin']=='fresh' for item in subsequent['claims'].values())
        assert c._lineage(api,current,tid)['attempts'][0]['state']=='incomplete'
        assert json.loads(c._bank_path(api,current,d['bank_key']).read_bytes())['spent']>json.loads(after)['spent']
    else:
        assert fresh['evidence_state']=='passed',fresh
        reused=e.claim(api,current,state['plan'],obligation,state['attempts'][0],live=True)
        if mode=='services':
            assert reused['evidence_state']=='incomplete' and 'service-requires-current-execution' in reused['reasons']
        else:assert reused['evidence_state']=='passed'
    assert all((owner/name).read_bytes()==raw for name,raw in retained.items())


def test_frozen_prepublication_rechecks_candidate_and_input_reference_while_held(tmp_path,monkeypatch):
    from contextlib import contextmanager
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path)
    put(current,'logs/inputs.json',json.dumps({'schema':'toolchain.regression-inputs.v1','roots':[]}))
    original_lease=scheduler.budget_lease
    retained=originals(owner,old)
    for mode in ('candidate','declaration'):
        file=current/('audited-unrelated.json' if mode=='candidate' else 'logs/inputs.json');raw=file.read_bytes()
        changed=False
        @contextmanager
        def change_at_locked_owner(api_,root,key,output,**kwargs):
            nonlocal changed
            with original_lease(api_,root,key,output,**kwargs) as acquired:
                if root==owner and not changed:
                    changed=True;file.write_bytes(raw+b' ')
                yield acquired
        with monkeypatch.context() as patch:
            patch.setattr(scheduler,'budget_lease',change_at_locked_owner)
            with pytest.raises(ValueError,match='(candidate-changed-before-claim|declaration-changed)'):
                bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
        assert changed and not bridge.index_path(api,current,tid).exists()
        assert not (owner/'logs/failure/continuation-claim.json').exists()
        file.write_bytes(raw)
    assert all((owner/name).read_bytes()==raw for name,raw in retained.items())



def test_interrupted_second_failure_link_retains_complete_local_prepare_scope(tmp_path,monkeypatch):
    from scripts.tests.test_skill_baseline_continuation import _root,_run
    from scripts.tests.test_skill_baseline import candidate_file
    owner,_,_=_root(tmp_path/'owner');current,_,_=_root(tmp_path/'current')
    a=TARGET;b='tests/test_original_b.py';d='tests/test_original_d.py';independent='tests/test_independent_c.py'
    sources={a:(owner/a).read_text(encoding='utf-8')+'    from shared import VALUE\n    assert VALUE == 1\n',
        b:'from shared import VALUE\ndef test_b():\n    assert VALUE == 1\n',
        d:'from shared import VALUE\ndef test_d():\n    assert VALUE == 1\n'}
    for root in (owner,current):
        for selector,text in sources.items():put(root,selector,text)
    put(owner,'shared.py','VALUE = 0\n')
    policy=api.read_json(owner/api.POLICY)
    policy['skills']['quick-dev']['suites']=[a];policy['skills']['vdd']['suites']=[b,d]
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,
        'parallel_targets':[],'deduplicate_targets':[]}
    put(owner,api.POLICY,json.dumps(policy));candidate,_=candidate_file(owner,'abd-original.json')
    failed=_run(owner,candidate,'abd-failed');assert failed.returncode==1,failed.stdout+failed.stderr
    old=c.validate_session(api,owner,'logs/abd-failed/session.json',historical=True)
    assert len(old['events'])==3 and all(u['state']=='failed' for u in old['units'].values())
    retained=originals(owner,old,'logs/abd-failed/session.json')
    keys=e.budget_keys(api,old['candidate'],[a,b,d],api.platform_key())
    banks={key:c._bank_path(api,owner,key).read_bytes() for key in keys.values()}
    put(current,independent,'def test_c():\n    assert 7 * 7 == 49\n')
    policy=api.read_json(current/api.POLICY);policy['schema']=catalog.POLICY_V2
    for row in policy['skills'].values():row.pop('suites')
    template={'contract_revision':'prepare-scope-loop-1','actual_owner':'toolchain-component',
        'dependency_contract':{'status':'complete','implementation':['shared.py'],'fixtures':[],
            'configuration':[],'data':[],'dynamic_inputs':[],'namespace_roots':['tests'],'services':[]},
        'environment_profile':{'status':'complete','distributions':['pytest','pluggy'],'environment_keys':[]},
        'isolation':{'state_completeness':'complete','parallel_safe':False,'scope':'private-fixture'},
        'resource_keys':[],'grouping_constraints':{'batch':'compatible','order_independent':True,'state_contract':'private'}}
    rows=[]
    for selector,consumer,index in ((a,'quick-dev',0),(b,'vdd',0),(d,'vdd',1),(independent,'quick-dev',1)):
        tid=catalog.target_id(selector);row=copy.deepcopy(template)
        row.update(target_id=tid,selector=selector,required_by=[consumer],consumers=[{'consumer':consumer,
            'obligation_id':catalog.obligation_id(tid,consumer),'role':'primary','relationship':'required',
            'rationale':'Explicit isolated required consumer','legacy_index':index,'legacy_key':consumer+':'+str(index)}])
        if selector==independent:row['dependency_contract']['implementation']=[]
        rows.append(row)
    policy['catalog']={'schema':catalog.CATALOG_V1,'targets':rows,
        'components':{'schema':catalog.COMPONENT_V1,'authority':'ADR-0041','skills':{}}}
    put(current,api.POLICY,json.dumps(policy))
    green=c.regression_run(api,current,['vdd'],[b,d],'logs/bd-green',workers=1)
    assert green['status']=='ready'
    assert recorded_invoke(current,'admit','--measurement','logs/bd-green/measurement.json').returncode==0
    assert recorded_invoke(current,'check','--skill','vdd').returncode==0
    pending=c.regression_run(api,current,['vdd'],[b,d],'logs/bd-pending',workers=1)
    assert pending['status']=='ready'
    measured=api.read_json(current/'logs/bd-pending/measurement.json')
    pointer=(current/api.STORE/'current.json').read_bytes()
    append=bridge.persist_failure_link;count=0
    def cut_second(api_,root,row):
        nonlocal count
        count+=1
        if count==2:raise OSError('synthetic-second-readonly-failure-link-cut')
        append(api_,root,row)
    with monkeypatch.context() as patch:
        patch.setattr(bridge,'persist_failure_link',cut_second)
        with pytest.raises(OSError,match='second-readonly-failure-link-cut'):
            bridge.prepare(api,current,bridge.Origin(owner,'logs/abd-failed/session.json',a))
    assert count==2 and not (owner/'logs/abd-failed/continuation-claim.json').exists()
    index=bridge.index_path(api,current,catalog.target_id(a));intent=index.read_bytes();payload=json.loads(intent)
    assert payload['schema']==bridge.INTENT and {v['target'] for v in payload['affected_scopes']}=={a,b,d}
    assert len(list((current/'logs/skill-regression-bank-links').glob('*.jsonl')))>0
    mixed=c.regression_run(api,current,['quick-dev','vdd'],[a,b,d,independent],'logs/mixed-local',workers=1)
    mixed_state=api.read_json(current/'logs/mixed-local/run.json')
    assert mixed['status']=='partial' and len(mixed_state['attempts'])==1
    executed=e.verify_attempt(api,current,mixed_state['attempts'][0])
    assert executed['binding']['selectors']==[independent]
    for obligation in mixed_state['plan']['obligations'].values():
        item=mixed_state['claims'][obligation['obligation_id']]
        if obligation['selector']==independent:assert item['evidence_state']=='passed'
        else:assert item['evidence_state']=='incomplete' and any('origin-preparing-or-blocked' in r for r in item['reasons'])
    with pytest.raises(ValueError,match='origin-preparing-or-blocked'):
        e.verify_coverage(api,current,measured['coverage'],measured['candidate'])
    e.verify_coverage(api,current,measured['coverage'],measured['candidate'],live=False)
    for action in (('admit','--measurement','logs/bd-pending/measurement.json'),('check','--skill','vdd')):
        denied=recorded_invoke(current,*action)
        assert denied.returncode==1 and 'origin-preparing-or-blocked' in denied.stdout
    separate=c.regression_run(api,current,['quick-dev'],[independent],'logs/c-independent',workers=1)
    assert separate['status']=='ready' and api.read_json(current/'logs/c-independent/run.json')['attempts']==[]
    assert index.read_bytes()==intent and (current/api.STORE/'current.json').read_bytes()==pointer
    assert all(c._bank_path(api,owner,key).read_bytes()==raw for key,raw in banks.items())
    assert all((owner/name).read_bytes()==raw for name,raw in retained.items())


def test_readonly_failure_owners_survive_equal_key_and_local_link(tmp_path):
    owner,current,old,tid=pair(tmp_path/'first')
    other,_,old_other,_=pair(tmp_path/'second')
    first=bridge.other_failure_links(api,current,owner,'logs/failure/session.json',old,'not-selected')[0]
    second=bridge.other_failure_links(api,current,other,'logs/failure/session.json',old_other,'not-selected')[0]
    assert first['bank_key']==second['bank_key']
    for row in (first,second):bridge.persist_failure_link(api,current,row)
    bridge.persist_failure_link(api,current,{'schema':'toolchain.skill-regression-bank-link.v1',
        'selector':TARGET,'target_id':tid,'bank_key':first['bank_key'],'authorizes':[]})
    linked=c.known_banks(api,current,TARGET,tid)
    readonly=[r for r in linked if r.get('read_only_failure')]
    assert len(readonly)==2 and {r['budget_owner_root'] for r in readonly}=={str(owner),str(other)}
    assert len([r for r in linked if r['bank_key']==first['bank_key']])>=3
    with pytest.raises(ValueError,match='other-current-original-owner-unresolved'):
        bridge.current_conflicts(api,current,TARGET,first['bank_key'],target_id=tid)
    assert not bridge.index_path(api,current,tid).exists()



def test_native_acquisition_readers_reject_unknown_nested_versions():
    import skill_baseline_scheduler as scheduler
    request={'nonce':'a'*48,'lease_acquisitions':{'schema':scheduler.LEASE_PROOF,'nonce':'a'*48,
        'attempt_id':'native-attempt','leases':[{'schema':scheduler.LEASE,'acquisition_id':'b'*48,
            'owner_root':'fixture-owner','pid':1,'output':'fixture-output','budget_key':'fixture-key'}]}}
    scheduler.verify_native_leases(api,request,'native-attempt')
    scheduler.verify_native_leases(api,{'nonce':'a'*48},'historical-attempt')
    for fault in ('proof-version','lease-version','nonce','attempt'):
        bad=copy.deepcopy(request)
        if fault=='proof-version':bad['lease_acquisitions']['schema']='toolchain.native-lease-acquisitions.v99'
        elif fault=='lease-version':bad['lease_acquisitions']['leases'][0]['schema']='toolchain.skill-unit-lease.v1'
        elif fault=='nonce':bad['lease_acquisitions']['nonce']='c'*48
        else:bad['lease_acquisitions']['attempt_id']='another-attempt'
        with pytest.raises(ValueError,match='native-lease-proof-binding'):
            scheduler.verify_native_leases(api,bad,'native-attempt')



def test_unknown_preparing_version_preserves_only_declared_local_scope(tmp_path):
    from scripts.tests.test_skill_baseline import small_root
    root=small_root(tmp_path/'current');a='tests/test_a.py';b='tests/test_b.py';tid=catalog.target_id(a)
    put(root,'logs/skill-regression-bridges/'+tid+'.json',json.dumps({
        'schema':'toolchain.native-regression-bridge-intent.v99','target_id':tid,'target':a,
        'affected_scopes':[{'target_id':catalog.target_id(b),'target':b,'bank_key':'b'*64}]}))
    with pytest.raises(ValueError,match='bridge-unknown-version'):
        bridge.guard_linked_failures(api,root,b,catalog.target_id(b))
    bridge.guard_linked_failures(api,root,'tests/test_c.py',catalog.target_id('tests/test_c.py'))
