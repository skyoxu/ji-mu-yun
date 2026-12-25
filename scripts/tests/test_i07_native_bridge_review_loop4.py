"""ADR-0041/0062: legacy confirmation qualification and typed context capacity."""
import copy
from contextlib import contextmanager
import gzip
import json
from pathlib import Path
import subprocess
import shutil
import pytest
from scripts.tests.test_i07_native_bridge import api,c,e,bridge,catalog,pair,put,TARGET,originals
from scripts.tests.test_i07_native_bridge_review_loop3 import scope_template


def review_value(history,last):
    return {'schema':'toolchain.regression-retry-review.v2','target_id':history['target_id'],
        'legacy_origin_sha256':api.digest(api.wire(history['legacy_origin'])),
        'attempts_sha256':api.digest(api.wire(history['attempts'])),
        'candidate_sha256':last['binding']['candidate_sha256'],
        'context_sha256':bridge.review_context_sha(api,last),
        'impact_assessment':'The original failure and two complete native confirmations are retained.',
        'protection_evidence':[r['reference'] for r in history['attempts']], 'authorizes':[]}


@pytest.fixture(scope='module')
def closures(tmp_path_factory):
    """Two bounded real chains, shared by read-only/isolated reference variants."""
    cache={}
    def get(metadata):
        if metadata in cache:return cache[metadata]
        owner,current,old,tid=pair(tmp_path_factory.mktemp('loop4-'+metadata),metadata=metadata)
        origin=bridge.Origin(owner,'logs/failure/session.json',TARGET,
            current_inputs='logs/inputs.json' if metadata=='unknown' else None)
        d=bridge.prepare(api,current,origin);protected=originals(owner,old)
        for label in ('one','two'):
            result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/'+label,workers=1)
            assert result['status']=='partial'
        history=c._lineage(api,current,tid)
        assert [r['state'] for r in history['attempts']]==['passed','passed']
        last=e.verify_attempt(api,current,history['attempts'][-1]['reference'])
        review=review_value(history,last);put(current,'logs/review.json',json.dumps(review))
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/reviewed',workers=1,retry_review='logs/review.json')
        assert result['status']=='ready' and not api.read_json(current/result['run'])['attempts']
        measured=api.read_json(current/result['measurement'])
        e.verify_coverage(api,current,measured['coverage'],measured['candidate'],live=True)
        api.admit_measurement(current,result['measurement'])
        admissions={name:api.approved(current,name) for name in ('quick-dev','vdd')}
        for admission in admissions.values():e.read_coverage_certificate(api,current,admission,live=True)
        assert all((owner/p).read_bytes()==raw for p,raw in protected.items())
        cache[metadata]={'owner':owner,'current':current,'old':old,'tid':tid,'d':d,
            'history':c._lineage(api,current,tid),'last':last,'review':review,'measured':measured,
            'admissions':admissions,'bank':c._bank_path(api,owner,d['bank_key']).read_bytes(),
            'protected':protected}
        return cache[metadata]
    return get


def test_loop4_local_two_confirmations_and_real_consumers_keep_local_applicability(closures):
    f=closures('complete');root=f['current']
    assert f['d']['current_mode']==bridge.LOCAL
    before=api.digest(api.wire(api.candidate(root,['quick-dev','vdd'])))
    file=root/'audited-unrelated.json';raw=file.read_bytes()
    try:
        file.write_bytes(b'{"audit":4}')
        assert api.digest(api.wire(api.candidate(root,['quick-dev','vdd'])))!=before
        assert c._reviewed_prefix(api,root,f['history'])==2
        obligation=next(iter(f['measured']['coverage']['plan']['obligations'].values()))
        item=e.claim(api,root,f['measured']['coverage']['plan'],obligation,f['history']['attempts'][-1]['reference'],live=True)
        assert item['evidence_state']=='passed'
        c.verify_lineage_claim(api,root,obligation,item,live=True)
    finally:file.write_bytes(raw)
    assert c._bank_path(api,f['owner'],f['d']['bank_key']).read_bytes()==f['bank']


def test_loop4_ordinary_v3_cannot_confirm_legacy_failure(closures):
    f=closures('complete');root=f['current'];source=root/'shared.py';raw=source.read_bytes()
    try:
        source.write_bytes(raw+b'# A distinct ordinary current event.\n')
        result=c.regression_run(api,root,['quick-dev','vdd'],[TARGET],'logs/ordinary-event',workers=1)
        state=api.read_json(root/result['run']);assert len(state['attempts'])==1
        borrowed=e.verify_attempt(api,root,state['attempts'][0]);assert borrowed['schema']==e.ATTEMPT
        assert all(p['evidence_state']=='passed' for p in borrowed['projections'].values())
        variant=copy.deepcopy(f['history']);variant['attempts'][0]=copy.deepcopy(c._lineage(api,root,f['tid'])['attempts'][-1])
        review=review_value(variant,f['last']);ref=c._reference(api,root,put(root,'logs/ordinary-borrow-review.json',json.dumps(review)))
        with pytest.raises(ValueError,match='bridge-confirmation-original-owner-binding'):
            c._legacy_reviewed_prefix(api,root,variant,ref)
        put(root,'logs/ordinary-borrow-label.json',json.dumps({'fixture_variant':True,'genuine_borrowed_attempt':state['attempts'][0],
            'native_legacy_confirmation':False,'authorizes':[]}))
        # A later ordinary failure still closes through its existing v1 review.
        source.write_bytes(b'VALUE = 0\n# A distinct ordinary current event.\n')
        failed=c.regression_run(api,root,['quick-dev','vdd'],[TARGET],'logs/later-failure',workers=1)
        assert failed['status']=='partial'
        source.write_bytes(raw+b'# A distinct ordinary current event.\n')
        for label in ('later-one','later-two'):
            confirmation=c.regression_run(api,root,['quick-dev','vdd'],[TARGET],'logs/'+label,workers=1)
            assert confirmation['status']=='partial' and len(api.read_json(root/confirmation['run'])['attempts'])==1
        history=c._lineage(api,root,f['tid']);assert [r['state'] for r in history['attempts'][-3:]]==['failed','passed','passed']
        assert all(e.verify_attempt(api,root,r['reference'])['schema']==e.ATTEMPT for r in history['attempts'][-3:])
        legacy_review=history['review']
        normal={'schema':c.REVIEW,'target_id':f['tid'],'attempts_sha256':api.digest(api.wire(history['attempts'])),
            'impact_assessment':'Later ordinary failure repaired with two complete native confirmations.',
            'protection_evidence':[r['reference'] for r in history['attempts'][-3:]],'authorizes':[]}
        put(root,'logs/later-review.json',json.dumps(normal))
        accepted=c.regression_run(api,root,['quick-dev','vdd'],[TARGET],'logs/later-reviewed',workers=1,retry_review='logs/later-review.json')
        assert accepted['status']=='ready' and not api.read_json(root/accepted['run'])['attempts']
        closed=c._lineage(api,root,f['tid']);assert closed['legacy_review']==legacy_review
        assert c._reviewed_prefix(api,root,closed)==len(closed['attempts'])
    finally:source.write_bytes(raw)
    assert c._bank_path(api,f['owner'],f['d']['bank_key']).read_bytes()==f['bank']


def test_loop4_other_native_origin_cannot_confirm_legacy_failure(closures,tmp_path):
    from scripts.tests.test_skill_baseline_continuation import _root,_run
    from scripts.tests.test_skill_baseline import candidate_file
    f=closures('complete');root=f['current'];owner,_,_=_root(tmp_path/'other-owner')
    other='tests/test_other_origin.py';text='from shared import VALUE\ndef test_other():\n    assert VALUE == 1\n'
    put(owner,other,text);put(owner,'shared.py','VALUE = 0\n')
    policy=api.read_json(owner/api.POLICY)
    for skill in policy['skills'].values():skill['suites']=[other]
    policy['regression_execution']={'schema':'toolchain.regression-execution.v1','workers':3,'parallel_targets':[],'deduplicate_targets':[other]}
    put(owner,api.POLICY,json.dumps(policy));candidate,_=candidate_file(owner,'other-origin.json')
    failed=_run(owner,candidate,'other-failure','--frozen-target',other);assert failed.returncode==1,failed.stdout+failed.stderr
    protected=originals(owner,c.validate_session(api,owner,'logs/other-failure/session.json',historical=True),'logs/other-failure/session.json')
    policy_file=root/api.POLICY;policy_raw=policy_file.read_bytes();put(root,other,text)
    try:
        policy=json.loads(policy_raw);row=copy.deepcopy(policy['catalog']['targets'][0]);tid=catalog.target_id(other)
        row.update(target_id=tid,selector=other)
        for consumer in row['consumers']:
            name=consumer['consumer'];consumer.update(obligation_id=catalog.obligation_id(tid,name),legacy_index=1,legacy_key=name+':1')
        policy['catalog']['targets'].append(row);put(root,api.POLICY,json.dumps(policy))
        d=bridge.prepare(api,root,bridge.Origin(owner,'logs/other-failure/session.json',other))
        result=c.regression_run(api,root,['quick-dev','vdd'],[other],'logs/other-confirmation',workers=1)
        state=api.read_json(root/result['run']);assert len(state['attempts'])==1
        borrowed=e.verify_attempt(api,root,state['attempts'][0]);assert borrowed['schema']==bridge.ATTEMPT
        assert borrowed['binding']['budget_owner']['origin']==d and d!=f['d']
        variant=copy.deepcopy(f['history']);variant['attempts'][0]=copy.deepcopy(c._lineage(api,root,tid)['attempts'][0])
        ref=c._reference(api,root,put(root,'logs/other-origin-borrow-review.json',json.dumps(review_value(variant,f['last']))))
        with pytest.raises(ValueError,match='bridge-confirmation-original-owner-binding'):
            c._legacy_reviewed_prefix(api,root,variant,ref)
        put(root,'logs/other-origin-borrow-label.json',json.dumps({'fixture_variant':True,'genuine_borrowed_attempt':state['attempts'][0],
            'native_legacy_confirmation':False,'authorizes':[]}))
    finally:policy_file.write_bytes(policy_raw)
    assert all((owner/p).read_bytes()==raw for p,raw in protected.items())
    assert c._bank_path(api,f['owner'],f['d']['bank_key']).read_bytes()==f['bank']


def test_loop4_first_frozen_boundary_is_live_qualification_and_history_stays_readable(closures):
    f=closures('unknown');root=f['current'];history=copy.deepcopy(f['history']);row=history['attempts'][0]
    original=e.verify_attempt(api,root,row['reference']);original_path=root/row['reference']['path'];raw=original_path.read_bytes()
    variant=copy.deepcopy(original);variant.pop('execution_stability');variant['artifacts'].pop('input-stability.json')
    file=put(root,original_path.parent.relative_to(root).as_posix()+'/old-no-end-variant.json',json.dumps(variant))
    row['reference']=c._reference(api,root,file)
    e.verify_attempt(api,root,row['reference'])
    review=review_value(history,f['last']);history['review']=c._reference(api,root,put(root,'logs/old-no-end-review-variant.json',json.dumps(review)))
    put(root,'logs/old-no-end-label.json',json.dumps({'fixture_variant':True,'native_historical_execution':False,
        'original':f['history']['attempts'][0]['reference'],'authorizes':[]}))
    assert c._reviewed_prefix(api,root,history,live=False)==2
    with pytest.raises(ValueError,match='bridge-confirmation-frozen-end-boundary-missing'):
        c._reviewed_prefix(api,root,history,live=True)
    coverage=copy.deepcopy(f['measured']['coverage']);coverage['lineages'][f['tid']]=history
    e.verify_coverage(api,root,coverage,f['measured']['candidate'],live=False)
    admission=copy.deepcopy(f['admissions']['quick-dev'])
    certificate=root/api.STORE/'loop4-history-fixture.json.gz'
    with gzip.open(certificate,'xb') as stream:
        stream.write(api.wire({'schema':e.CURRENT_CERTIFICATE,'candidate':f['measured']['candidate'],'coverage':coverage}))
    admission['coverage']=c._reference(api,root,certificate)
    assert e.read_coverage_certificate(api,root,admission,live=False)==coverage
    lineage_file=c._lineage_path(api,root,f['tid']);lineage_raw=lineage_file.read_bytes();pointer=(root/api.STORE/'current.json').read_bytes()
    try:
        lineage_file.write_bytes(api.wire(history)+b'\n')
        obligation=next(iter(coverage['plan']['obligations'].values()));item=coverage['claims'][obligation['obligation_id']]
        with pytest.raises(ValueError,match='bridge-confirmation-frozen-end-boundary-missing'):
            c.verify_lineage_claim(api,root,obligation,item,live=True)
        for consumer in (lambda:api.admit_measurement(root,'logs/reviewed/measurement.json'),lambda:api.approved(root,'quick-dev'),
                         lambda:e.read_coverage_certificate(api,root,admission,live=True)):
            with pytest.raises(ValueError):consumer()
        assert (root/api.STORE/'current.json').read_bytes()==pointer
    finally:lineage_file.write_bytes(lineage_raw)
    assert original_path.read_bytes()==raw and c._bank_path(api,f['owner'],f['d']['bank_key']).read_bytes()==f['bank']
    # Both supported end-boundary versions preserve complete closure eligibility.
    v1=copy.deepcopy(original);boundary=v1['execution_stability'];boundary.pop('availability');boundary['schema']=bridge.STABILITY_V1
    boundary_file=put(root,original_path.parent.relative_to(root).as_posix()+'/v1-boundary.json',json.dumps(boundary))
    v1['artifacts']['input-stability.json']=c._reference(api,root,boundary_file)
    v1_file=put(root,original_path.parent.relative_to(root).as_posix()+'/v1-attempt.json',json.dumps(v1))
    history=copy.deepcopy(f['history']);history['attempts'][0]['reference']=c._reference(api,root,v1_file)
    history['review']=c._reference(api,root,put(root,'logs/v1-boundary-review.json',json.dumps(review_value(history,f['last']))))
    assert c._reviewed_prefix(api,root,history,live=True)==2
    for admission in f['admissions'].values():e.read_coverage_certificate(api,root,admission,live=True)


@pytest.mark.parametrize('assessment',[None,0,False,{},[],17])
def test_loop4_review_assessment_requires_actual_nonempty_string(closures,assessment):
    f=closures('complete');root=f['current'];review={**f['review'],'impact_assessment':assessment}
    ref=c._reference(api,root,put(root,'logs/nonstring-assessment-review.json',json.dumps(review)))
    with pytest.raises(ValueError,match='bridge-retry-review-binding'):c._legacy_reviewed_prefix(api,root,f['history'],ref)
    ordinary={**review,'schema':c.REVIEW};ordinary_ref=c._reference(api,root,put(root,'logs/nonstring-ordinary-review.json',json.dumps(ordinary)))
    with pytest.raises(ValueError,match='regression-retry-review-binding'):
        c._reviewed_prefix(api,root,{'target_id':f['tid'],'attempts':[],'review':ordinary_ref})


def test_loop4_typed_context_preserves_snapshot_capacity_and_original_json(monkeypatch,tmp_path):
    from scripts.tests.test_skill_baseline import small_root
    root=small_root(tmp_path/'storage-protocol');enrolled=api.candidate(root,['quick-dev','vdd'])
    snapshot=c.context(api,root,enrolled,execution={'schema':bridge.FROZEN,'workers':1})
    d={'subjects':['quick-dev','vdd'],'candidate_sha256':api.digest(api.wire(enrolled)),
        'context_slot':'logs/storage-context.json','current_inputs':None,'current_mode':bridge.FROZEN}
    path=str(root/'protocol-fixture'/('a'*170));snapshot['import_search_path']=[path]*(17*1024*1024//len(path))
    assert 16*1024*1024<len(api.wire(snapshot))<64*1024*1024
    binding={'budget_owner':{'origin':d},'frozen_current':{'schema':bridge.FROZEN,'workers':1}}
    put(root,'logs/storage-fixture-label.json',json.dumps({'storage_protocol_fixture':True,'native_execution':False,'authorizes':[]}))
    with monkeypatch.context() as patch:
        patch.setattr(c,'context',lambda *args,**kwargs:snapshot)
        bridge.capture_current_context(api,root,d,binding)
        reference=binding['frozen_current']['context'];payload=bridge.read_current_context(api,root,reference)
        assert payload['snapshot']==snapshot
        assert (root/reference['path']).read_bytes()==api.wire(payload)+b'\n'
        bridge.capture_current_context(api,root,d,binding)
        attempt={'binding':binding,'origin_candidate':e.store_candidate(api,root,enrolled)}
        assert bridge.frozen_current(api,root,attempt,live=False)
        assert bridge.frozen_current(api,root,attempt,live=True)
        boundary=bridge.seal_execution_context(api,root,binding)
        assert boundary['stable'] is True
        bridge.verify_execution_stability(api,root,{**attempt,'execution_stability':boundary},{'input-stability.json':boundary})
        with pytest.raises(ValueError,match='oversized'):api.read_json(root/reference['path'])
        with pytest.raises(ValueError,match='frozen-reference-changed'):
            bridge.read_current_context(api,root,{**reference,'sha256':'0'*64})
        # This literal pins the contract independently of the implementation limit.
        literal_limit=64*1024*1024
        exact=copy.deepcopy(snapshot);exact['import_search_path']=[]
        token='C:/storage-fixture/'+'\u00e9'*64
        assert b'\xc3\xa9' in api.wire(token)
        unit=len(api.wire(token))+1
        exact['import_search_path']=[token]*((literal_limit-len(api.wire(exact)))//unit)
        remaining=literal_limit-len(api.wire(exact))
        if remaining<3:
            exact['import_search_path'].pop();remaining=literal_limit-len(api.wire(exact))
        exact['import_search_path'].append('x'*(remaining-3))
        assert len(api.wire(exact))==literal_limit
        assert len(api.wire(exact).decode('utf-8'))<literal_limit
        patch.setattr(c,'context',lambda *args,**kwargs:exact)
        exact_d={**d,'context_slot':'logs/exact64-context.json'}
        exact_binding={'frozen_current':{'schema':bridge.FROZEN,'workers':1}}
        bridge.capture_current_context(api,root,exact_d,exact_binding)
        exact_ref=exact_binding['frozen_current']['context']
        exact_payload=bridge.read_current_context(api,root,exact_ref)
        assert exact_payload['snapshot']==exact
        raw=(root/exact_ref['path']).read_bytes()
        envelope={'schema':bridge.FROZEN,'bridge_sha256':'0'*64,'snapshot':{},'authorizes':[]}
        assert len(raw)==literal_limit+len(api.wire(envelope))-len(api.wire({}))+1 and raw.endswith(b'\n')
        oversized=copy.deepcopy(exact);oversized['import_search_path'][-1]+='x'
        assert len(api.wire(oversized))==literal_limit+1
        patch.setattr(c,'context',lambda *args,**kwargs:oversized)
        fresh={**d,'context_slot':'logs/oversized-context.json'}
        with pytest.raises(ValueError,match='bridge-current-context-oversized'):
            bridge.capture_current_context(api,root,fresh,{'frozen_current':{'schema':bridge.FROZEN,'workers':1}})
        assert not (root/fresh['context_slot']).exists()
        bad_payload={**exact_payload,'snapshot':oversized}
        bad=put(root,'logs/oversized-reader-context.json',api.wire(bad_payload).decode('utf-8')+'\n')
        with pytest.raises(ValueError,match='bridge-current-context-oversized'):
            bridge.read_current_context(api,root,c._reference(api,root,bad))
    small={'schema':bridge.FROZEN,'bridge_sha256':'0'*64,'snapshot':{'fixture':'old-v1'},'authorizes':[]}
    file=put(root,'logs/small-v1-context.json',json.dumps(small));assert bridge.read_current_context(api,root,c._reference(api,root,file))==small
    outside=put(root,'outside-context.json',json.dumps(small))
    with pytest.raises(ValueError,match='frozen-reference-changed'):bridge.read_current_context(api,root,c._reference(api,root,outside))


@pytest.mark.parametrize('fault',['intent-missing-target','intent-v1-wrong-target','lineage-schema-array','lineage-schema-object','lineage-selector-number','lineage-attempts-null','lineage-attempt-row','lineage-banks-null','lineage-banks-scalar','lineage-bank-row'])
def test_loop4_malformed_known_scope_is_local(tmp_path,scope_template,fault):
    root=tmp_path/'current';shutil.copytree(api._cleanup_io_path(scope_template,force=True),api._cleanup_io_path(root,force=True))
    a,b=api.policy(root)['catalog']['targets'];parent=a['selector'].split('::')[0]
    if fault in {'intent-missing-target','intent-v1-wrong-target'}:
        value={'schema':bridge.INTENT,'target_id':a['target_id']}
        if fault=='intent-v1-wrong-target':value.update(schema=bridge.INTENT_V1,target='tests/test_wrong_target.py')
        file=put(root,'logs/skill-regression-bridges/'+a['target_id']+'.json',json.dumps(value))
        guard=lambda s,t:bridge.guard_linked_failures(api,root,s,t)
    elif fault.startswith('lineage-'):
        schema=[] if fault=='lineage-schema-array' else {} if fault=='lineage-schema-object' else 'toolchain.skill-regression-lineage.v1'
        value={'schema':schema,'target_id':a['target_id'],'selectors':[17] if fault=='lineage-selector-number' else [a['selector']],
            'attempts':[],'banks':[],'authorizes':[]}
        if fault=='lineage-attempts-null':value['attempts']=None
        elif fault=='lineage-attempt-row':value['attempts']=[17]
        elif fault=='lineage-banks-null':value['banks']=None
        elif fault=='lineage-banks-scalar':value['banks']=17
        elif fault=='lineage-bank-row':value['banks']=[17]
        file=put(root,'logs/skill-regression-lineages/'+a['target_id']+'.json',json.dumps(value))
        guard=lambda s,t:c._related_v3_banks(api,root,s,t)
    raw=file.read_bytes();guard(b['selector'],b['target_id'])
    for selector in (a['selector'],parent):
        with pytest.raises(ValueError):guard(selector,'target-'+'c'*64)
    if fault=='intent-v1-wrong-target':
        with pytest.raises(ValueError,match='bridge-origin-preparing-or-blocked'):
            guard('tests/test_wrong_target.py','target-'+'d'*64)
    assert file.read_bytes()==raw and not list((root/'logs').glob('*/process.json'))


def test_loop4_null_nested_contract_blocks_target_without_cancelling_independent_native(tmp_path):
    from scripts.tests.test_i07_native_bridge_review_loop3 import add_independent
    owner,current,old,tid=pair(tmp_path);other=add_independent(current)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    file=bridge.index_path(api,current,tid);bad={**d,'current_input_contract':None};file.write_bytes(api.wire(bad)+b'\n')
    protected=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']).read_bytes()
    plan=e.plan(api,current,['quick-dev','vdd'],[TARGET,other],workers=1,batch=False)
    assert len(plan['physical_groups'])==2
    with pytest.raises(ValueError,match='bridge-current-contract-shape'):bridge.verify(api,current,bad)
    result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,other],'logs/null-contract',workers=1,batch=False)
    state=api.read_json(current/result['run']);assert len(state['attempts'])==1
    assert e.verify_attempt(api,current,state['attempts'][0])['binding']['selectors']==[other]
    assert c._bank_path(api,owner,d['bank_key']).read_bytes()==bank
    assert all((owner/p).read_bytes()==raw for p,raw in protected.items())


@pytest.mark.parametrize('fault',['git-nonzero','git-timeout'])
def test_loop4_git_end_error_settles_native_cost_and_keeps_independent_work(tmp_path,monkeypatch,fault):
    from scripts.tests.test_i07_native_bridge_review_loop3 import add_independent
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path,metadata='unknown');other=add_independent(current)
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    protected=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);prior=api.read_json(bank)
    atomic=api.atomic;run=subprocess.run;execute=scheduler.execute;ended=False;injected=False
    def after_resources(file,value,**kwargs):
        nonlocal ended
        result=atomic(file,value,**kwargs)
        if file.name=='resources.json' and file.is_relative_to(current/'logs/git-end'):
            ended=api.read_json(file.parent/'request.json')['frozen']['selectors']==[TARGET]
            if ended:(current/'.git').mkdir()
        return result
    def git_failure(argv,*args,**kwargs):
        nonlocal injected
        if ended and not injected and argv[:3]==['git','-C',str(current)]:
            injected=True
            try:
                # Nonzero is a real Git process in an empty disposable .git;
                # timeout is injected at the actual Git subprocess caller.
                if fault=='git-timeout':raise subprocess.TimeoutExpired(argv,kwargs['timeout'],stderr='synthetic-git-end-timeout')
                return run(argv,*args,**kwargs)
            except subprocess.SubprocessError as error:
                put(current,'logs/git-end-fault.json',json.dumps({'argv':argv,'timeout':kwargs['timeout'],
                    'type':type(error).__name__,'message':str(error),'stderr':error.stderr,
                    'actual_git_process':fault=='git-nonzero','timeout_fault_injection':fault=='git-timeout','authorizes':[]}))
                raise
            finally:(current/'.git').rmdir()
        return run(argv,*args,**kwargs)
    def ordered(jobs,*args,**kwargs):
        jobs.sort(key=lambda job:job['selectors']!=[TARGET])
        for index,job in enumerate(jobs):job['order']=index
        return execute(jobs,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',after_resources);patch.setattr(c.subprocess,'run',git_failure);patch.setattr(scheduler,'execute',ordered)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,other],'logs/git-end',workers=1,batch=False)
    state=api.read_json(current/result['run']);assert injected and result['status']=='partial' and len(state['attempts'])==2
    record=c._lineage(api,current,tid)['attempts'][0];native=e.verify_attempt(api,current,record['reference'])
    boundary=native['execution_stability'];assert boundary['stable'] is False and boundary['availability']=='observed'
    assert ('CalledProcessError' if fault=='git-nonzero' else 'TimeoutExpired') in boundary['error']
    diagnostic=api.read_json(current/'logs/git-end-fault.json')
    assert diagnostic['timeout']==20 and diagnostic['actual_git_process']==(fault=='git-nonzero')
    assert diagnostic['timeout_fault_injection']==(fault=='git-timeout') and not (current/'.git').exists()
    raw_exit=c._read(api,current,native['artifacts']['exit.json']);report=c._read(api,current,native['artifacts']['case-report.json'])
    assert raw_exit['exit_code']==0 and raw_exit['cleanup']=='confirmed' and raw_exit['reader_complete'] is True
    assert all(event['outcome']=='passed' for event in report['events'])
    end=c._read(api,current,native['artifacts']['budget-end.json'])
    assert api.read_json(bank)==end and end['spent']>prior['spent'] and end['failures']==prior['failures']==1
    assert any(e.verify_attempt(api,current,ref)['binding']['selectors']==[other] for ref in state['attempts'])
    for oid,item in state['claims'].items():
        selector=state['plan']['obligations'][oid]['selector'];assert item['evidence_state']==('incomplete' if selector==TARGET else 'passed')
    assert state['metrics']['process_starts']==2 and all((owner/p).read_bytes()==raw for p,raw in protected.items())


def test_loop4_corrupt_live_declaration_stays_local_while_primary_consumers_pass(tmp_path,monkeypatch):
    from scripts.tests.test_i07_native_bridge_review_loop3 import add_independent
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path,metadata='unknown');independent=add_independent(current)
    policy=api.read_json(current/api.POLICY);row=policy['catalog']['targets'][0];row['required_by']=[]
    for consumer in row['consumers']:
        consumer.update(role='incidental',relationship='unrelated',rationale='No dependency on the independent primary C interface.',
            unrelated_evidence={'source':independent+'::test_c','source_sha256':api.digest((current/independent).read_bytes()),
                'reason':'C has no A import, declaration, data, service or execution dependency.'})
    put(current,api.POLICY,json.dumps(policy))
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    protected=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);prior=api.read_json(bank)
    declaration=current/'logs/inputs.json';before=declaration.read_bytes();damaged=b'{"schema":'
    put(current,'logs/p20-before-declaration.json',before.decode('utf-8'))
    atomic=api.atomic;execute=scheduler.execute;cut=False
    def damage_after_resources(file,value,**kwargs):
        nonlocal cut
        result=atomic(file,value,**kwargs)
        if file.name=='resources.json' and file.is_relative_to(current/'logs/live-declaration'):
            request=api.read_json(file.parent/'request.json')
            if request['frozen']['selectors']==[TARGET]:
                assert api.read_json(file.parent/'exit.json')['cleanup']=='confirmed'
                assert declaration.read_bytes()==before
                declaration.write_bytes(damaged);cut=True
                put(current,'logs/p20-declaration-fault.json',json.dumps({'fault_injection':True,'after_native_resources':True,
                    'declaration_path':'logs/inputs.json','before_sha256':api.digest(before),
                    'damaged_sha256':api.digest(damaged),'restored':False,'authorizes':[]}))
        return result
    def ordered(jobs,*args,**kwargs):
        jobs.sort(key=lambda job:job['selectors']!=[TARGET])
        for index,job in enumerate(jobs):job['order']=index
        return execute(jobs,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(api,'atomic',damage_after_resources);patch.setattr(scheduler,'execute',ordered)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,independent],'logs/live-declaration',workers=1,batch=False)
    assert cut and declaration.read_bytes()==damaged and result['status']=='ready'
    state=api.read_json(current/result['run']);assert len(state['attempts'])==2
    assert state['views']['primary']['state']=='ready' and state['views']['incidental']['state']=='incomplete'
    history=c._lineage(api,current,tid);assert len(history['attempts'])==1 and history['attempts'][0]['state']=='incomplete'
    native=e.verify_attempt(api,current,history['attempts'][0]['reference'])
    assert 'observation' not in history['attempts'][0]
    boundary=native['execution_stability'];assert boundary['availability']=='observed' and boundary['stable'] is False
    assert 'bridge-current-input-declaration-changed' in boundary['error']
    raw_exit=c._read(api,current,native['artifacts']['exit.json']);report=c._read(api,current,native['artifacts']['case-report.json'])
    assert raw_exit['exit_code']==0 and raw_exit['cleanup']=='confirmed' and raw_exit['reader_complete'] is True
    assert all(event['outcome']=='passed' for event in report['events'])
    assert all(p['evidence_state']=='passed' for p in native['projections'].values())
    end=c._read(api,current,native['artifacts']['budget-end.json'])
    assert api.read_json(bank)==end and end['spent']>prior['spent'] and end['failures']==prior['failures']==1
    for oid,item in state['claims'].items():
        selector=state['plan']['obligations'][oid]['selector']
        assert item['evidence_state']==('incomplete' if selector==TARGET else 'passed')
        if selector==TARGET:assert 'frozen-current-context-changed' in item['reasons']
    assert state['metrics']['process_starts']==2 and state['metrics']['fresh_attempts']==2
    measured=api.read_json(current/result['measurement'])
    assert all(measured['coverage']['plan']['obligations'][oid]['selector']==independent for oid in measured['coverage']['claims'])
    e.verify_coverage(api,current,measured['coverage'],measured['candidate'],live=True)
    api.admit_measurement(current,result['measurement'])
    for subject in ('quick-dev','vdd'):
        admission=api.approved(current,subject)
        e.read_coverage_certificate(api,current,admission,live=True)
    assert declaration.read_bytes()==damaged
    again=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,independent],'logs/still-damaged',workers=1,resume_from=result['run'])
    assert again['status']=='ready' and not api.read_json(current/again['run'])['attempts']
    assert declaration.read_bytes()==damaged and api.read_json(bank)==end
    assert len(c._lineage(api,current,tid)['attempts'])==1
    assert all((owner/p).read_bytes()==raw for p,raw in protected.items())


def test_loop5_declaration_hash_parse_and_context_use_the_same_bounded_bytes(tmp_path,monkeypatch):
    from scripts.tests.test_skill_baseline import small_root
    root=small_root(tmp_path/'declaration-protocol')
    a='logs/input-a.json';b='logs/input-b.json';put(root,a,'{"fixture":"A"}');put(root,b,'{"fixture":"B"}')
    declaration=root/'logs/inputs.json'
    first=api.wire({'schema':'toolchain.regression-inputs.v1','roots':[a],'note':'\u00e9'})
    second=api.wire({'schema':'toolchain.regression-inputs.v1','roots':[b],'note':'replacement'})
    declaration.write_bytes(first);reference=c._reference(api,root,declaration)
    original_open=Path.open;original_path=api.path;reads=[];validated=[];swapped=False
    physical=api._cleanup_io_path(declaration,force=True)
    @contextmanager
    def swapping_stream(path,mode,*args,**kwargs):
        nonlocal swapped
        with original_open(path,mode,*args,**kwargs) as stream:yield stream
        if not swapped:
            swapped=True
            with original_open(physical,'wb') as stream:stream.write(second)
    def opened(path,mode='r',*args,**kwargs):
        if mode in {'r','rb'} and api._cleanup_io_path(path,force=True)==physical:
            reads.append(mode)
            return swapping_stream(path,mode,*args,**kwargs)
        return original_open(path,mode,*args,**kwargs)
    def tracked_path(root_,name,*args,**kwargs):
        validated.append(name);return original_path(root_,name,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'open',opened);patch.setattr(api,'path',tracked_path)
        assert bridge.read_current_inputs(api,root,reference)=='logs/inputs.json'
    assert reads==['rb'] and a in validated and b not in validated and declaration.read_bytes()==second
    declaration.write_bytes(first);reads.clear();validated.clear();swapped=False
    enrolled=api.candidate(root,['quick-dev','vdd'])
    with monkeypatch.context() as patch:
        patch.setattr(Path,'open',opened)
        snapshot=c.context(api,root,enrolled,'logs/inputs.json')
    assert reads==['rb'] and declaration.read_bytes()==second
    assert snapshot['inputs']['logs/inputs.json']['sha256']==api.digest(first)
    assert a in snapshot['inputs'] and b not in snapshot['inputs']
    put(root,'logs/same-byte-label.json',json.dumps({'storage_protocol_fixture':True,'native_execution':False,
        'parsed_and_recorded_sha256':api.digest(first),'subsequent_file_sha256':api.digest(second),'authorizes':[]}))
    oversized=b' '*(16*1024*1024+1);declaration.write_bytes(oversized)
    with pytest.raises(ValueError,match='oversized-record'):
        bridge.read_current_inputs(api,root,c._reference(api,root,declaration))


@pytest.mark.parametrize('fault',['normal','declaration-swap'])
def test_loop5_declaration_binding_is_checked_before_reservation_and_native(tmp_path,monkeypatch,fault):
    owner,current,old,tid=pair(tmp_path,metadata='unknown')
    put(current,'logs/replacement-data.json','{"value":1}')
    d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET,current_inputs='logs/inputs.json'))
    protected=originals(owner,old);bank=c._bank_path(api,owner,d['bank_key']);prior=bank.read_bytes()
    declaration=current/'logs/inputs.json';reader=c._input_declaration_bytes;reads=0
    def swap_before_context_read(api_,location):
        nonlocal reads
        if api._cleanup_io_path(location,force=True)==api._cleanup_io_path(declaration,force=True):
            reads+=1
            if fault=='declaration-swap' and reads==2:
                declaration.write_bytes(api.wire({'schema':'toolchain.regression-inputs.v1','roots':['logs/replacement-data.json']}))
        return reader(api_,location)
    with monkeypatch.context() as patch:
        patch.setattr(c,'_input_declaration_bytes',swap_before_context_read)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET],'logs/prelaunch-declaration',workers=1)
    state=api.read_json(current/result['run']);assert reads>=2 and result['status']=='partial'
    if fault=='declaration-swap':
        assert not state['attempts'] and state['metrics']['process_starts']==0
        assert bank.read_bytes()==prior and not (current/d['context_slot']).exists()
        assert not list((current/'logs/prelaunch-declaration').glob('*/request.json'))
        assert all(any('bridge-current-explicit-input-binding' in r for r in item['reasons']) for item in state['claims'].values())
    else:
        assert len(state['attempts'])==1 and state['metrics']['process_starts']==1
        original=e.verify_attempt(api,current,state['attempts'][0])
        payload=bridge.read_current_context(api,current,original['binding']['frozen_current']['context'])
        assert payload['snapshot']['extra_inputs']=='logs/inputs.json'
        assert payload['snapshot']['inputs']['logs/inputs.json']['sha256']==d['current_inputs']['sha256']
        obligation=next(iter(state['plan']['obligations'].values()))
        origin=api.read_json(current/'logs/prelaunch-declaration/run-origin.json')
        assert e.claim(api,current,state['plan'],obligation,state['attempts'][0],current_run=origin,live=True)['evidence_state']=='passed'
        assert api.read_json(bank)['spent']>json.loads(prior)['spent'] and api.read_json(bank)['failures']==1
    assert all((owner/p).read_bytes()==raw for p,raw in protected.items())


@pytest.fixture(scope='module')
def loop5_foreign_owner(tmp_path_factory):
    from scripts.tests.test_i07_native_bridge_review_loop3 import add_independent
    import skill_baseline_scheduler as scheduler
    owner,current,old,tid=pair(tmp_path_factory.mktemp('round5-foreign'))
    independent=add_independent(current)
    policy=api.read_json(current/api.POLICY);policy['catalog']['targets'][0]['resource_keys']=['bridge-private-resource']
    put(current,api.POLICY,json.dumps(policy));d=bridge.prepare(api,current,bridge.Origin(owner,'logs/failure/session.json',TARGET))
    own_policy=api.read_json(owner/api.POLICY);own_policy['schema']=catalog.POLICY_V2
    for value in own_policy['skills'].values():value.pop('suites')
    selector='tests/test_native_independent.py';put(owner,selector,'def test_independent():\n    assert 4 * 4 == 16\n')
    row=copy.deepcopy(policy['catalog']['targets'][0]);row.update(selector=selector,target_id=catalog.target_id(selector))
    row['dependency_contract']['implementation']=[];row['isolation']['parallel_safe']=True;row['resource_keys']=['foreign-private-resource']
    for claim in row['consumers']:
        name=claim['consumer'];claim.update(obligation_id=catalog.obligation_id(row['target_id'],name),legacy_index=1,legacy_key=name+':1')
    own_policy['catalog']=copy.deepcopy(policy['catalog'])
    own_policy['catalog']['targets']=[r for r in own_policy['catalog']['targets'] if r['selector']!=independent]
    own_policy['catalog']['targets'].append(row)
    own_policy['regression_execution']['parallel_targets']=[selector];own_policy['regression_execution']['deduplicate_targets']=[TARGET]
    put(owner,api.POLICY,json.dumps(own_policy));release=scheduler.release_lease;retained={}
    def retain(file):
        acquisition=api.read_json(file);key=acquisition['budget_key']
        if 'native-independent' in acquisition['output'] and (key.startswith('resource-') or len(key)==64):
            retained[file]=file.read_bytes();return
        release(file)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(scheduler,'release_lease',retain)
        actual=c.regression_run(api,owner,['quick-dev','vdd'],[selector],'logs/native-independent',workers=1)
    assert actual['status']=='ready' and len(retained)==2
    run_file=owner/'logs/native-independent/run.json';state=api.read_json(run_file)
    original=e.verify_attempt(api,owner,state['attempts'][0]);key=next(iter(original['budget_keys'].values()))
    lease=owner/'logs/workflow-unit-budgets/skill-baseline/.leases'/(key+'.json')
    assert bridge.independent_lease(api,owner,lease,TARGET,d['current_row'])
    banks={p:p.read_bytes() for p in (owner/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')}
    return owner,current,d,independent,lease,run_file,retained,banks


@pytest.mark.parametrize('fault',['lease-array','state-array','process-owner-null','plan-array'])
def test_loop5_malformed_foreign_mapping_refuses_locally_and_independent_work_remains(loop5_foreign_owner,fault):
    owner,current,d,independent,lease,run_file,retained,banks=loop5_foreign_owner
    file=lease if fault=='lease-array' else run_file;before=file.read_bytes();state=json.loads(before)
    if fault in {'lease-array','state-array'}:bad=[]
    elif fault=='process-owner-null':bad={**state,'process_owner':None}
    else:bad={**state,'plan':[]}
    file.write_bytes(api.wire(bad)+b'\n');damaged=file.read_bytes()
    put(current,'logs/foreign-mapping-'+fault+'.json',json.dumps({'fixture_variant':True,'fault':fault,
        'before_sha256':api.digest(before),'damaged_sha256':api.digest(damaged),'authorizes':[]}))
    try:
        assert bridge.independent_lease(api,owner,lease,TARGET,d['current_row']) is False
        with pytest.raises(ValueError,match='bridge-original-unknown-resource-lease-held'):bridge.idle(api,current,d)
        result=c.regression_run(api,current,['quick-dev','vdd'],[TARGET,independent],'logs/foreign-'+fault,workers=1,batch=False)
        run=api.read_json(current/result['run']);assert result['status']=='partial'
        for oid,item in run['claims'].items():
            selector=run['plan']['obligations'][oid]['selector']
            assert item['evidence_state']==('incomplete' if selector==TARGET else 'passed')
        assert all(e.verify_attempt(api,current,ref)['binding']['selectors']==[independent] for ref in run['attempts'])
        assert file.read_bytes()==damaged and all(p.read_bytes()==raw for p,raw in banks.items())
        assert all(p.read_bytes()==raw for p,raw in retained.items()
            if api._cleanup_io_path(p,force=True)!=api._cleanup_io_path(file,force=True))
    finally:file.write_bytes(before)
    assert all(p.read_bytes()==raw for p,raw in retained.items())
    assert bridge.independent_lease(api,owner,lease,TARGET,d['current_row']) is True


@pytest.mark.parametrize('scope',['unrelated','associated','active-shared'])
def test_loop5_missing_reference_preserves_known_and_active_scope(tmp_path,scope_template,scope):
    root=tmp_path/'current';shutil.copytree(api._cleanup_io_path(scope_template,force=True),api._cleanup_io_path(root,force=True))
    a,b=api.policy(root)['catalog']['targets']
    value={'schema':'toolchain.skill-regression-lineage.v1','target_id':a['target_id'],
        'selectors':[a['selector']],'attempts':[{'attempt_id':'valid-string'}],'banks':[],'authorizes':[]}
    if scope=='active-shared':
        key='a'*64;nonce='b'*48;value['banks']=[key]
        put(root,'logs/workflow-unit-budgets/skill-baseline/'+key+'.json',json.dumps({'spent':0,'failures':0,
            'active_attempt':{'nonce':nonce,'out':'logs/active-scope'}}))
        put(root,'logs/active-scope/request.json',json.dumps({'nonce':nonce,'frozen':{'schema':e.ATTEMPT,
            'budget_keys':[key],'selectors':[a['selector'],b['selector']]}}))
    file=put(root,'logs/skill-regression-lineages/'+a['target_id']+'.json',json.dumps(value))
    put(root,'logs/missing-reference-label.json',json.dumps({'protocol_fault_fixture':True,'native_execution':False,
        'scope':scope,'authorizes':[]}))
    protected={p:p.read_bytes() for p in (root/'logs').rglob('*') if p.is_file()}
    if scope=='unrelated':assert c._related_v3_banks(api,root,b['selector'],b['target_id'])==[]
    elif scope=='associated':
        for selector in (a['selector'],a['selector'].split('::')[0]):
            with pytest.raises(ValueError,match='regression-lineage-shape'):
                c._related_v3_banks(api,root,selector,'target-'+'f'*64)
    else:
        with pytest.raises(ValueError,match='regression-lineage-shape'):
            c._related_v3_banks(api,root,b['selector'],b['target_id'])
    assert all(p.read_bytes()==raw for p,raw in protected.items())
    assert not list((root/'logs').glob('*/process.json'))
