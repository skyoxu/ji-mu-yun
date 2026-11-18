"""Accepted ADR-0041: bounded applicability preserves authentic input changes."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import skill_baseline_evidence as evidence
import skill_regression_applicability as applicability
import skill_regression_orchestrator as orchestrator


def contract():
    return {'schema':evidence.INPUT_CONTRACT,'complete':True,'reasons':[],'contract_revision':'unit.v1',
        'selector':'tests/test_value.py','declaration':{'status':'complete','reason':'Reviewed source.',
            'services':[],'collector_rules':[]},'profile':{'status':'complete','reason':'Reviewed environment.'},
        'environment':{'flags':{'utf8':1},'executable_sha256':'python'},
        'namespaces':{},'cases':{'tests/test_value.py::test_value':{'body':['assert value == 1']}},
        'files':{'tests/test_value.py':'test','owner.py':'owner','scripts/skill_case_collector.py':'collector'},
        'target_files':{'tests/test_value.py':'test','owner.py':'owner'},
        'collector_semantics_version':'module.v1','collector_semantics':'collector-behavior'}


@pytest.mark.parametrize('section',['declaration','profile'])
def test_explanation_changes_do_not_change_execution_identity(section):
    old=contract();new=deepcopy(old);new[section]['reason']='Clarified review explanation.'
    assert evidence.contracts_compatible(SimpleNamespace(),Path('.'),old,new,old)
    assert old[section]['reason']!='Clarified review explanation.'


@pytest.mark.parametrize('change',['implementation','service','case','runtime'])
def test_explanation_projection_retains_real_input_changes(change):
    old=contract();new=deepcopy(old);new['declaration']['reason']='Clarified explanation.'
    if change=='implementation':new['files']['owner.py']=new['target_files']['owner.py']='changed'
    elif change=='service':new['declaration']['services']=['actual-service']
    elif change=='case':new['cases']['tests/test_value.py::test_value']['body']=['assert value == 2']
    else:new['environment']['executable_sha256']='changed'
    assert not evidence.contracts_compatible(SimpleNamespace(),Path('.'),old,new,old)


def bounded_pair():
    old=contract();old['declaration'].update(data=[],dynamic_inputs=[])
    old['environment'].update(environment_sha256='old-context',flags={'optimize':0,'utf8':0})
    new=deepcopy(old)
    new['declaration']['applicability']={'schema':applicability.SCHEMA,'historical':'complete',
        'text_io':'explicit-or-generated-ascii','ambient_environment':'unused','local_imports':'sealed-files',
        'file_operations':[],'reason':'Reviewed private fixture source; no ambient reads.'}
    startup={key:None for key in evidence.STARTUP_ENVIRONMENT}
    startup['PYTHONDONTWRITEBYTECODE']='1'
    new['applicability_observations']={'startup':dict(startup),'file_operations':{}}
    new['environment']['environment_sha256']='new-root-context';new['environment']['flags']['utf8']=1
    return old,new,startup


def compare(old,new,startup,**kwargs):
    return evidence.compare_contracts(SimpleNamespace(),Path('.'),old,new,old,
        source_startup=startup,**kwargs)


def test_reviewed_context_projection_keeps_original_observations_immutable():
    old,new,startup=bounded_pair();saved=deepcopy((old,new,startup))
    value=compare(old,new,startup)
    assert value['compatible'] and value['projections'][0]['runtime_and_distribution_bytes_equal']
    assert (old,new,startup)==saved


@pytest.mark.parametrize('fault',['image','plugin','optimize','critical-startup','missing-startup','declared-env','implementation','case'])
def test_reviewed_context_projection_does_not_ignore_executable_differences(fault):
    old,new,startup=bounded_pair()
    if fault=='image':new['environment']['executable_sha256']='other-image'
    elif fault=='plugin':new['environment']['distributions']={'changed-plugin':{'version':'2'}}
    elif fault=='optimize':new['environment']['flags']['optimize']=1
    elif fault=='critical-startup':new['applicability_observations']['startup']['PYTEST_ADDOPTS']='-k selected'
    elif fault=='missing-startup':startup.pop('PYTEST_PLUGINS')
    elif fault=='declared-env':new['profile']['environment_keys']=['BUSINESS_MODE'];old['profile']['environment_keys']=['BUSINESS_MODE']
    elif fault=='implementation':new['files']['owner.py']=new['target_files']['owner.py']='new-owner'
    else:new['cases']['tests/test_value.py::test_value']['body']=['assert value == 2']
    value=compare(old,new,startup)
    assert not value['compatible'] and value['reasons']


@pytest.mark.parametrize('shadow',[False,True,'Owner'])
def test_namespace_projection_is_limited_to_reviewed_unused_entries(shadow,monkeypatch):
    monkeypatch.setattr(applicability,'imported_names',lambda *args:{'owner'})
    old,new,startup=bounded_pair()
    ns={'declaration':{'path':'scripts','recursive':False,'kind':'python'},
        'entries':[['owner.py','file'],['unused_package','dir']]}
    old['namespaces']={'namespace':ns}
    new['namespaces']={'namespace':{**ns,'entries':[['owner.py','file']]+([[shadow if isinstance(shadow,str) else 'owner','dir']] if shadow else [])}}
    assert compare(old,new,startup)['compatible'] is (not shadow)


def test_resolution_names_are_read_from_bound_sources_without_importing_them(tmp_path):
    (tmp_path/'owner.py').write_text("raise RuntimeError('must not import')\nfrom provider.child import value\n",encoding='utf-8')
    api=SimpleNamespace(path=lambda root,relative:root/relative)
    names=applicability.imported_names(api,tmp_path,{'target_files':{'owner.py':'sealed'},
        'environment':{'distributions':{'plugin':{'files':{'actual_plugin/__init__.py':'sealed'}}}}})
    assert {'owner','provider','child','value','conftest','actual_plugin'}<=names


@pytest.mark.parametrize('fault',['none','deleted','missing-old-observation'])
def test_existence_operation_preserves_type_and_existence_without_binding_unread_content(fault):
    old,new,startup=bounded_pair();path='docs/reference.md'
    for view in (old,new):
        view['declaration']['data']=[path];view['files'][path]='old-content';view['target_files'][path]='old-content'
    new['files'][path]=new['target_files'][path]='changed-unread-content'
    new['declaration']['applicability']['file_operations']=[{'path':path,'operation':'is_file'}]
    new['applicability_observations']['file_operations']={path:{'operation':'is_file','value':fault!='deleted'}}
    if fault=='missing-old-observation':old['files'].pop(path)
    value=compare(old,new,startup)
    assert value['compatible'] is (fault=='none')
    if fault=='none':assert old['files'][path]=='old-content'


@pytest.mark.parametrize('fault',['none','missing-original-file','changed-original-file','changed-case','dropped-dependency'])
def test_new_local_closure_uses_only_authentic_original_file_facts(fault):
    old,new,startup=bounded_pair();old.update(complete=False,reasons=['unknown-dependencies'])
    old['declaration']['status']='unknown';old['profile']['status']='unknown'
    new['declaration']['applicability']['historical']='sealed-source-closure'
    old['files'].pop('owner.py');facts={'owner.py':'owner'}
    if fault=='missing-original-file':facts={}
    elif fault=='changed-original-file':facts={'owner.py':'changed'}
    elif fault=='changed-case':new['cases']['tests/test_value.py::test_value']['body']=['assert value == 2']
    elif fault=='dropped-dependency':old['declaration']['dynamic_inputs']=['missing.json']
    value=compare(old,new,startup,source_files=facts)
    assert value['compatible'] is (fault=='none')
    if fault=='none':assert value['projections'][0]['original_complete'] is False


def test_scope_declaration_cannot_convert_a_service_contract_to_closed_local():
    old,new,startup=bounded_pair();new['declaration']['services']=['live-service']
    with pytest.raises(ValueError,match='dynamic-inputs'):compare(old,new,startup)


def test_unrecorded_transitive_runtime_input_is_not_invented_from_current_packages():
    old,new,startup=bounded_pair()
    new['environment']['distributions']={'required-plugin-dependency':{'version':'1','files':{'owner.py':'bytes'}}}
    result=compare(old,new,startup)
    assert result['reasons']==['historical-runtime-dependency-identity-missing:required-plugin-dependency']
    assert not result['compatible']


@pytest.mark.parametrize('status',['needs-review','needs-current-validation','insufficient-information'])
def test_per_obligation_audit_notes_keep_unknown_evidence_pending(status):
    current=contract();current.update(complete=False,reasons=['unknown-dependencies'])
    obligation={'input_contract':current,'execution_context':{}}
    value=orchestrator.decision(obligation,{'action':'execute','reasons':['unknown-dependencies']},
        audit={'status':status,'reason':'The exact original dynamic read remains unproven.'})
    assert value['status']==status and not value['adoption_permitted']
    assert value['evidence']['status']=='not-established'


def test_compatible_original_remains_visible_when_related_resources_block_adoption():
    obligation={'input_contract':contract(),'execution_context':{}}
    item={'attempt':{'path':'logs/original/attempt.json','sha256':'sealed'}}
    history=[{'evidence_root':'original-root','status':'blocked','reasons':['unsettled-original-budget']}]
    value=orchestrator.decision(obligation,{'action':'blocked','reasons':['unsettled-original-budget']},
        candidate=item,history=history,source_count=1)
    assert value['status']=='needs-review' and value['evidence']['status']=='compatible-authenticated-original'
    assert value['history']['status']=='blocked' and not value['adoption_permitted']


def test_audit_note_cannot_grant_reuse_or_hide_an_unavailable_input():
    obligation={'input_contract':contract(),'execution_context':{}}
    with pytest.raises(ValueError,match='review-declaration'):
        orchestrator.decision(obligation,{'action':'execute','reasons':[]},
            audit={'status':'reusable','reason':'A model opinion is not a native proof.'})
    obligation['input_contract'].update(schema=evidence.INPUT_UNAVAILABLE,complete=False,reasons=['declared-input-missing:data.json'])
    result=orchestrator.decision(obligation,{'action':'unavailable','reasons':['declared-input-missing:data.json']},
        audit={'status':'needs-review','reason':'Older audit note.'})
    assert result['status']=='insufficient-information' and not result['adoption_permitted']


@pytest.mark.parametrize('fault',['none','changed-input','held-owner','corrupt-proof','independent-owner','independent-reservation','shadowed-source'])
def test_real_cli_bounded_original_reuse_keeps_native_resource_and_input_denials(tmp_path,fault,monkeypatch):
    import json
    import skill_baseline as api
    from scripts.tests.test_skill_baseline import invoke,put
    from scripts.tests.test_skill_regression_orchestrator import external_target,git,TARGETS,fixture,command
    # Match the canonical native environment when this unit is run directly.
    monkeypatch.setenv('PYTHONUTF8','1')
    source,target,state=external_target(tmp_path,complete_runtime=True)
    put(target,'scripts/skill_regression_applicability.py',Path(applicability.__file__).read_text(encoding='utf-8'))
    policy=api.read_json(target/api.POLICY)
    for row in policy['catalog']['targets']:
        row['dependency_contract']['applicability']=deepcopy(bounded_pair()[1]['declaration']['applicability'])
    put(target,api.POLICY,json.dumps(policy))
    if fault=='changed-input':put(target,'shared.py','VALUE=2\n')
    git(target,'add','.');git(target,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','review bounded local path')
    original=evidence.verify_attempt(api,source,state['attempts'][0])
    extra=[]
    if fault in {'held-owner','shadowed-source'}:
        if fault=='shadowed-source':
            again=command(source,'clean','producer-again','--skill','quick-dev')
            assert json.loads(again.stdout.splitlines()[-1])['status']=='review-required'
        held=next(iter(original['groups'].values()))
        tid=held['row']['target_id']
        put(source,'logs/workflow-unit-budgets/skill-baseline/.leases/lineage-producer-'+tid+'.json',
            json.dumps({'schema':'toolchain.skill-baseline-unit-lease.v1','owner_root':str(source),
                'pid':99999999,'acquisition_id':'original-owner-not-settled','output':'logs/producer/native'}))
        if fault=='shadowed-source':
            other,_,_=external_target(tmp_path/'z-ready',complete_runtime=True)
            extra=['--evidence-root',str(other)]
    elif fault=='corrupt-proof':put(source,original['artifacts']['stdout.log']['path'],'tampered fixture proof')
    elif fault in {'independent-owner','independent-reservation'}:
        other=fixture(tmp_path/'independent-owner');extra=['--evidence-root',str(other)]
        if fault=='independent-owner':
            from skill_baseline_continuation import _scope_lease_key
            put(other,'logs/workflow-unit-budgets/skill-baseline/.leases/'+_scope_lease_key(api,TARGETS[0])+'.json',
                json.dumps({'schema':'toolchain.skill-baseline-unit-lease.v1','owner_root':str(other),
                    'pid':99999999,'acquisition_id':'retained-independent-owner','output':'logs/unselected'}))
        else:
            produced=command(other,'clean','other','--skill','quick-dev')
            assert json.loads(produced.stdout.splitlines()[-1])['status']=='review-required'
            other_state=api.read_json(other/'logs/other/native/run.json')
            attempt=evidence.verify_attempt(api,other,other_state['attempts'][0])
            from skill_baseline_continuation import _bank_path
            bank=_bank_path(api,other,next(iter(attempt['budget_keys'].values())))
            value=api.read_json(bank)
            value['active_attempt']=api.read_json(other/attempt['artifacts']['budget-start.json']['path'])['active_attempt']
            bank.write_bytes(api.wire(value))
    result=invoke(target,'orchestrate-plan','--mode','reuse','--evidence-root',str(source),
        *extra,*[value for selector in TARGETS for value in ['--target',selector]])
    planned=json.loads(result.stdout)
    assert set(planned['decisions'])==set(planned['coverage']['obligations'])
    if fault in {'none','independent-owner','shadowed-source'}:
        assert len(planned['reusable_claims'])==4,planned['actions']
        assert all(x['status']=='reusable' and x['adoption_permitted'] for x in planned['decisions'].values())
        assert all(x['evidence']['comparison']['compatible'] for x in planned['decisions'].values())
        if fault=='shadowed-source':
            assert all(Path(x['historical_evidence_root'])==other for oid,x in planned['reusable_claims'].items()
                if planned['coverage']['obligations'][oid]['selector']==held['selector'])
            assert any(x['status']=='compatible-authenticated-original' and x.get('source_history',{}).get('status')=='blocked'
                for decision in planned['decisions'].values() for x in decision['evidence']['reference_checks'])
            assert any(x['status']=='not-evaluated-source-history-blocked'
                for decision in planned['decisions'].values() for x in decision['evidence']['reference_checks'])
        if fault=='independent-owner':
            assert any(x['history']['status']=='independent-owners-retained' for x in planned['decisions'].values())
            lease=other/'logs/workflow-unit-budgets/skill-baseline/.leases'/(_scope_lease_key(api,TARGETS[0])+'.json')
            retained=lease.read_bytes()
            reused=command(target,'reuse','independent-reuse','--evidence-root',str(source),*extra)
            candidate=json.loads(reused.stdout.splitlines()[-1])
            assert candidate['status']=='review-required',candidate
            native=api.read_json(target/candidate['run'])
            assert native['metrics']['process_starts']==0 and native['metrics']['reused_claims']==4
            # Synthetic protocol fixture only; this is not a real LLM review or admission.
            path=target/'logs/independent-reuse/orchestration-result.json'
            assessment={'schema':orchestrator.REVIEW,'authorizes':[],'plan_id':candidate['plan_id'],
                'result_sha256':api.digest(path.read_bytes()),'git_head':candidate['git']['head'],
                'decision':'accept-candidate','reviewer':{'kind':'llm','model':'protocol-fixture-only',
                    'run_reference':'synthetic-test-not-a-real-review'},'rationale':'Exercise native guard parity only.',
                'obligations':sorted(native['plan']['obligations'])}
            put(target,'logs/protocol-review.json',json.dumps(assessment))
            reviewed=invoke(target,'orchestrate-review','--result','logs/independent-reuse/orchestration-result.json',
                '--review','logs/protocol-review.json')
            assert reviewed.returncode==0,reviewed.stdout+reviewed.stderr
            assert json.loads(reviewed.stdout)['authorizes']==[] and lease.read_bytes()==retained
    elif fault=='changed-input':
        assert not planned['reusable_claims']
        assert all(x['status']=='needs-current-validation' for x in planned['decisions'].values())
    else:
        assert result.returncode==1
        assert any(not x['adoption_permitted'] for x in planned['decisions'].values())
        assert any(x['history']['status']=='blocked' for x in planned['decisions'].values())


@pytest.mark.parametrize('fault',['none','selected','destination','resource','isolation','input','service'])
def test_only_a_proven_independent_unselected_owner_domain_can_be_passive(monkeypatch,fault):
    current=bounded_pair()[1]
    obligation={'input_contract':current,'resource_keys':[],'execution_context':{},
        'isolation':{'state_completeness':'complete'}}
    target=Path('destination');producer=Path('independent');selected=Path('selected')
    if fault=='selected':producer=selected
    elif fault=='destination':producer=target
    elif fault=='resource':obligation['resource_keys']=['shared-host-state']
    elif fault=='isolation':obligation['isolation']['state_completeness']='unknown'
    elif fault=='input':current['complete']=False
    elif fault=='service':current['declaration']['services']=['external-service']
    calls=[]
    monkeypatch.setattr(orchestrator,'guard_reuse_history',lambda *args,**kwargs:calls.append(kwargs))
    orchestrator.guard_related_root(SimpleNamespace(),target,producer,obligation,selected_source=selected)
    assert calls[0].get('independent_owner',False) is (fault=='none')

@pytest.mark.parametrize('fault',['none','selected','destination','nested','resource','isolation','input',
    'service','dynamic','context','unreviewed','missing-source'])
def test_explicit_history_isolation_preserves_input_and_owner_boundaries(tmp_path,monkeypatch,fault):
    current=bounded_pair()[1]
    current['declaration'].pop('applicability')
    obligation={'input_contract':current,'resource_keys':[],'execution_context':{},
        'isolation':{'state_completeness':'complete','historical_owner_scope':'independent-workspace'}}
    target=tmp_path/'target';producer=tmp_path/'discovery';selected=tmp_path/'selected'
    if fault=='selected':producer=selected
    elif fault=='destination':producer=target
    elif fault=='nested':producer=target/'nested'
    elif fault=='resource':obligation['resource_keys']=['shared-host-state']
    elif fault=='isolation':obligation['isolation']['state_completeness']='unknown'
    elif fault=='input':current['complete']=False
    elif fault=='service':current['declaration']['services']=['external-service']
    elif fault=='dynamic':current['declaration']['dynamic_inputs']=['shared.json']
    elif fault=='context':obligation['execution_context']={'owner':'consumer'}
    elif fault=='unreviewed':obligation['isolation'].pop('historical_owner_scope')
    elif fault=='missing-source':selected=None
    calls=[]
    monkeypatch.setattr(orchestrator,'guard_reuse_history',lambda *args,**kwargs:calls.append(kwargs))
    orchestrator.guard_related_root(SimpleNamespace(),target,producer,obligation,selected_source=selected)
    assert calls[0].get('independent_owner',False) is (fault=='none')


def test_historical_owner_declaration_does_not_change_execution_isolation():
    previous={'state_completeness':'complete','parallel_safe':False,'mode':'private-fixture'}
    updated={**previous,'historical_owner_scope':'independent-workspace'}
    assert evidence._execution_isolation(previous)==evidence._execution_isolation(updated)
    assert evidence._execution_isolation(previous)!=evidence._execution_isolation({**updated,'parallel_safe':True})
    assert evidence._execution_isolation(previous)!=evidence._execution_isolation({**updated,'state_completeness':'unknown'})


def test_clean_scoped_measurement_records_inputs_without_loading_reuse_or_sharing_results(tmp_path,monkeypatch):
    import json
    import skill_baseline as api
    from scripts.tests.test_skill_baseline import put
    from scripts.tests.test_skill_regression_orchestrator import fixture,git,command
    monkeypatch.setenv('PYTHONUTF8','1')
    root=fixture(tmp_path/'clean')
    put(root,'scripts/skill_regression_applicability.py',Path(applicability.__file__).read_text(encoding='utf-8'))
    put(root,'scripts/skill_regression_orchestrator.py',"raise AssertionError('Clean mode imported the reuse planner')\n")
    policy=api.read_json(root/api.POLICY)
    for row in policy['catalog']['targets']:
        row['dependency_contract']['applicability']=deepcopy(bounded_pair()[1]['declaration']['applicability'])
    put(root,api.POLICY,json.dumps(policy));git(root,'add','.')
    git(root,'-c','user.name=Regression Fixture','-c','user.email=fixture@example.invalid','commit','-m','closed measurement fixture')
    result=command(root,'clean','closed-clean')
    value=json.loads(result.stdout.splitlines()[-1]);assert value['status']=='review-required',value
    native=api.read_json(root/value['run'])
    # Two assertions batch inside each consumer; consumers keep separate processes.
    assert native['metrics']['process_starts']==2 and native['metrics']['reused_claims']==0
    assert len(native['plan']['physical_groups'])==4
    assert all(len(g['members'])==1 for g in native['plan']['physical_groups'].values())
    owners={name:{c['attempt']['path'] for oid,c in native['claims'].items()
        if native['plan']['obligations'][oid]['consumer']==name} for name in ('quick-dev','vdd')}
    assert owners['quick-dev'].isdisjoint(owners['vdd'])
    assert all(c['origin']=='fresh' and c['evidence_state']=='passed' for c in native['claims'].values())


@pytest.mark.parametrize('fault',['none','changed-end','changed-base','missing-attempt','missing-unit','bad-original'])
def test_independent_related_bank_requires_authenticated_unit_and_exact_settlement(tmp_path,monkeypatch,fault):
    import json
    import skill_baseline as api
    import skill_baseline_continuation as continuation
    from scripts.tests.test_skill_baseline import put
    root=tmp_path.resolve();selector='tests/test_value.py';bank='fixture-bank'
    session_bytes=api.wire({'fixture':'session'})
    session_ref={'path':'logs/original/session.json','sha256':api.digest(session_bytes)}
    put(root,session_ref['path'],session_bytes.decode())
    start_ref={'path':'logs/original/budget-start.json','sha256':api.digest(api.wire({'prior':{'spent':0,'failures':0}}))}
    put(root,start_ref['path'],api.wire({'prior':{'spent':0,'failures':0}}).decode())
    end={'spent':2,'failures':0};end_ref={'path':'logs/original/budget-end.json','sha256':api.digest(api.wire(end))}
    put(root,end_ref['path'],api.wire(end).decode())
    put(root,'logs/workflow-unit-budgets/skill-baseline/'+bank+'.json',json.dumps(end if fault!='changed-end' else {'spent':3,'failures':0}))
    unit={'target':selector,'attempts':[{'artifacts':{'budget-start.json':start_ref,'budget-end.json':end_ref}}]}
    session={'schema':evidence.SESSION,'status':'running','candidate':{},'units':{'physical':unit},'events':[['physical',0]],
        'base_budgets':{bank:{'spent':1 if fault=='changed-base' else 0,'failures':0}}}
    if fault=='missing-attempt':unit['attempts']=[]
    monkeypatch.setattr(evidence,'read_session',lambda *args:session)
    monkeypatch.setattr(evidence,'representatives',lambda *args:[] if fault=='missing-unit' else ['physical'])
    monkeypatch.setattr(evidence,'budget_keys',lambda *args:{selector:bank})
    calls=[]
    def verify(*args):
        if fault=='bad-original':raise ValueError('original-authentication-failed')
        calls.append(args[-1]);return {'artifacts':{'budget-end.json':end_ref}}
    monkeypatch.setattr(evidence,'verify_legacy_success',verify)
    row={'session':session_ref,'selector':selector,'bank_key':bank}
    if fault=='none':
        result=orchestrator.verify_related_frozen_bank(api,root,row)
        assert len(result)==1 and result[0]['session_status']=='running'
        assert calls[0]['attempt']==0 and calls[0]['unit']=='physical'
        assert (root/session_ref['path']).read_bytes()==session_bytes
    else:
        with pytest.raises(ValueError):orchestrator.verify_related_frozen_bank(api,root,row)
