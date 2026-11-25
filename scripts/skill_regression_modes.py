"""ADR-0041: shared regression execution contracts; no evidence discovery."""
from pathlib import Path,PurePosixPath
import json
import hashlib
import io
import subprocess
import ast,codecs,importlib.metadata,os,re,shutil,sys,tempfile,time

POLICY='toolchain.regression-orchestration.v1'
PLAN='toolchain.regression-orchestration-plan.v1'
RESULT='toolchain.regression-orchestration-result.v1'
REVIEW='toolchain.regression-orchestration-review.v1'
FRESH_MODES={'clean','fresh-shared'}

def git_state(api, root, *, require_clean=False):
    root=Path(root).resolve()
    def git(*args):
        value=subprocess.run(['git','--no-optional-locks','-c','safe.directory='+str(root),'-C',str(root),*args],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False,shell=False)
        if value.returncode:api.fail('regression-target-git-unavailable')
        return value.stdout
    top=Path(git('rev-parse','--show-toplevel').decode('utf-8').strip()).resolve()
    if top!=root:api.fail('regression-target-must-be-git-root')
    head=git('rev-parse','HEAD').decode('ascii').strip()
    raw=git('status','--porcelain=v1','-z','--untracked-files=all','--ignore-submodules=none')
    if raw and require_clean:api.fail('regression-target-worktree-dirty')
    return {'root':str(root),'head':head,'clean':not bool(raw),
        'dirty_entries':len([part for part in raw.split(b'\0') if part]),'authorizes':[]}


def validate_execution_policy(api, value, names):
    if (not isinstance(value,dict) or set(value)!={'schema','mode','consumer_order'}
            or value.get('schema')!=POLICY or value.get('mode') not in FRESH_MODES|{'reuse'}
            or not isinstance(value.get('consumer_order'),list)
            or len(set(value['consumer_order']))!=len(value['consumer_order'])
            or set(value['consumer_order'])!=set(names)):
        api.fail('regression-orchestration-policy')


def current_cycle(api,root,name):
    """Read one registered execution cost domain; source applicability is separate."""
    import re
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):
        api.fail('regression-cycle-name')
    from skill_baseline_continuation import _reference
    file=api.path(root,'logs/skill-regression-cycles/'+name+'/manifest.json')
    value=api.read_json(file)
    if (not isinstance(value,dict) or value.get('schema')!='toolchain.skill-verification-cycle.v1' or value.get('id')!=name
            or value.get('root')!=str(Path(root).resolve())
            or value.get('budget_policy',{}).get('unit') not in {None,'obligation-group.v1'}):
        api.fail('regression-current-cycle-binding')
    result={'id':name,'manifest':_reference(api,root,file)}
    if value.get('budget_policy',{}).get('unit'):result['budget_unit']=value['budget_policy']['unit']
    return result


def output_path(api,root,cycle,mode,requested=None):
    """All new result locations are rooted by code, not caller concatenation."""
    import re
    if not isinstance(cycle,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',cycle):
        api.fail('regression-cycle-name')
    location=requested or 'logs/skill-regression/'+cycle+'/'+mode+'/'+api.secrets.token_hex(8)
    result=api.path(root,location,exists=False)
    if not result.is_relative_to(Path(root)/'logs'):api.fail('regression-output-outside-logs')
    return result


def execution_diagnostics(api,root,state):
    """Execution facts do not invent causal attribution from a failed phase."""
    import skill_baseline_evidence as evidence
    facts=[];seen=set()
    for item in state.get('claims',{}).values():
        reference=item.get('attempt')
        if not reference or api.digest(api.wire(reference)) in seen:continue
        seen.add(api.digest(api.wire(reference)))
        try:
            attempt=evidence.verify_attempt(api,root,reference)
            producer=Path(root)
            if reference.get('schema'):
                from skill_regression_orchestrator import original_reference
                producer,_=original_reference(api,root,reference)
            exit_=api.read_json(api.path(producer,attempt['artifacts']['exit.json']['path']))
            report=api.read_json(api.path(producer,attempt['artifacts']['case-report.json']['path'])) if 'case-report.json' in attempt['artifacts'] else {}
            phases={phase:sum(event.get('phase')==phase and event.get('outcome')=='failed'
                for event in report.get('events',[])) for phase in ('setup','call','teardown')}
            selected=report.get('selected',[])
            called={event.get('node_id') for event in report.get('events',[]) if event.get('phase')=='call'}
            reasons=sorted({reason for projection in attempt['projections'].values() for reason in projection['reasons']})
            facts.append({'attempt':reference,'authentication':'verified','process_executed':True,
                'exit_code':exit_.get('exit_code'),'timeout':exit_.get('timeout'),
                'cleanup':exit_.get('cleanup'),'selected_nodes':len(selected),'call_nodes':len(called),
                'missing_call_nodes':sorted(set(selected)-called),'failed_phases':phases,
                'collector_error_count':len(report.get('errors',[])),'projection_reasons':reasons,
                'failure_scope':'shared-or-unknown' if 'shared-failure-scope-unknown' in reasons else
                    'call-assertions' if phases['call'] else 'unassigned' if reasons else 'none',
                'cause':'unassigned' if reasons else 'none','authorizes':[]})
        except (ValueError,OSError,KeyError,TypeError) as error:
            facts.append({'attempt':reference,'authentication':'unavailable','reason':str(error),
                'process_executed':'unconfirmed','cause':'unassigned','authorizes':[]})
    return facts


def review(api,root,result_location,review_location):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import regression_status,verify_lineage_claim
    root=Path(root).resolve();file=api.path(root,result_location)
    value=api.read_json(file);assessment=api.read_json(api.path(root,review_location))
    if not isinstance(value,dict) or value.get('schema')!=RESULT:api.fail('regression-orchestration-result-schema')
    # A partial result can never be promoted, even by an accepting reviewer.
    if value.get('status') == 'partial':
        api.fail('regression-candidate-not-completed')
    successor = isinstance(value.get('run'), str) and value['run'].startswith('logs/skill-regression-receipt-successors/')
    if successor:
        state = regression_status(api,root,value['run'])
        native = api.path(root,state['parent']['path']).parent
        parent_result = api.read_json(native.parent / 'orchestration-result.json')
        expected = {'schema':RESULT, 'mode':'reuse', 'git':parent_result['git'], 'plan_id':parent_result['plan_id'],
                    'run':value['run'], 'status':'partial' if state['missing'] else 'review-required', 'authorizes':[]}
        if value != expected or file != api.path(root,value['run']).parent/'orchestration-result.json':
            api.fail('regression-receipt-successor-result-binding')
        plan_file = native.parent / 'orchestration-plan.json'
    else:
        plan_file = file.parent/'orchestration-plan.json'
        native = api.path(root,value['run']).parent
    with api._cleanup_io_path(plan_file,force=True).open('rb') as stream:
        raw=stream.read(64*1024*1024+1)
    if len(raw)>64*1024*1024:api.fail('regression-orchestration-plan-oversized')
    proposed=json.loads(raw)
    if (not isinstance(proposed,dict) or proposed.get('schema')!=PLAN or proposed.get('plan_id')!=value['plan_id'] or proposed.get('mode')!=value.get('mode')
            or api.digest(api.wire({k:v for k,v in proposed.items() if k!='plan_id'}))!=value['plan_id']):
        api.fail('regression-orchestration-plan-binding')
    if (not isinstance(assessment,dict) or not isinstance(assessment.get('reviewer'),dict)
            or assessment.get('schema')!=REVIEW or assessment.get('authorizes')!=[]
            or assessment.get('plan_id')!=value['plan_id']
            or assessment.get('result_sha256')!=api.digest(api._cleanup_io_path(file,force=True).read_bytes())
            or assessment.get('git_head')!=value['git']['head']
            or assessment.get('decision')!='accept-candidate'
            or assessment.get('reviewer',{}).get('kind')!='llm'
            or not all(isinstance(assessment.get('reviewer',{}).get(k),str)
                and assessment['reviewer'][k].strip() for k in ('model','run_reference'))
            or not isinstance(assessment.get('rationale'),str) or not assessment['rationale'].strip()):
        api.fail('regression-orchestration-review-binding')
    if git_state(api,root,require_clean=value['mode']=='reuse')!=value['git']:api.fail('regression-orchestration-checkout-changed')
    if successor:
        if state['missing']:api.fail('regression-candidate-not-completed')
    else:
        state=regression_status(api,root,value['run'])
        if state['state']!='terminal' or state['terminal_reason']!='completed':api.fail('regression-candidate-not-completed')
    if state['plan']!=proposed['coverage']:api.fail('regression-orchestration-plan-binding')
    if value['mode']=='reuse' and not successor:
        from skill_regression_orchestrator import verify_composition_generation
        verify_composition_generation(api,root,value['run'],state)
    enrolled=evidence.read_candidate(api,root,state['candidate_ref'])
    if enrolled!=api.candidate(root,list(enrolled['skills'])):api.fail('regression-orchestration-current-candidate')
    if assessment.get('obligations')!=sorted(state['plan']['obligations']):api.fail('regression-orchestration-review-coverage')
    origin=api.read_json(native/'run-origin.json')
    if ((not successor and origin.get('run_id')!=state['run_id']) or origin.get('coverage_request_id')!=state['plan']['coverage_request_id']
            or state['plan']['coverage_request_id']!=api.digest(api.wire({k:v for k,v in state['plan'].items() if k!='coverage_request_id'}))):
        api.fail('regression-orchestration-plan-binding')
    from skill_baseline_continuation import _reference
    successor_ref = _reference(api, root, api.path(root, value['run'])) if successor else None
    for oid,obligation in state['plan']['obligations'].items():
        item=state['claims'].get(oid,{})
        actual = evidence.publication_claim(api, root, state['plan'], obligation, item, origin,
            candidate_sha256=state['candidate_ref']['candidate_sha256'], successor=successor_ref, live=True)
        if actual!=item or item['evidence_state']!='passed':api.fail('regression-orchestration-review-native-proof')
        verify_lineage_claim(api,root,obligation,item,separate_members=value['mode']=='fresh-shared')
    # A review is a candidate outcome, not publisher or admission authority.
    return {'schema':RESULT,'status':'reviewed-candidate','plan_id':value['plan_id'],
        'result':result_location,'review':review_location,'authorizes':[]}


MATERIALIZATION='toolchain.reviewed-regression-materialization.v1'


def _materialization_input(api, root, reference):
    from skill_baseline_continuation import _reference, _run_read, regression_status
    file = api.path(root, reference['path'])
    if reference['path'].startswith('logs/skill-regression-receipt-successors/'):
        if reference != _reference(api,root,file):api.fail('regression-materialization-run-binding')
        state = regression_status(api,root,reference['path'])
        return state, api.path(root,state['parent']['path']).parent
    return _run_read(api,root,reference=reference), file.parent


def verify_materialization(api,root,measured):
    """ADR-0041: review provenance is rechecked by the existing admit entry."""
    from skill_baseline_continuation import _read, _run_read
    binding=measured.get('reviewed_materialization')
    if (not isinstance(binding,dict) or set(binding)!={'schema','result','review','run','authorizes'}
            or binding.get('schema')!=MATERIALIZATION or binding.get('authorizes')!=[]):
        api.fail('regression-materialization-binding')
    result=_read(api,root,binding['result']);_read(api,root,binding['review'])
    state,native=_materialization_input(api,root,binding['run'])
    if result.get('run')!=binding['run']['path']:api.fail('regression-materialization-run-binding')
    review(api,root,binding['result']['path'],binding['review']['path'])
    from skill_baseline_continuation import _reference
    origin=_reference(api,root,native/'run-origin.json')
    coverage=measured.get('coverage',{})
    required={k:v for k,v in state['claims'].items() if state['plan']['obligations'][k]['required']}
    if (coverage.get('reviewed_materialization')!=binding
            or ('receipt_successor' in coverage and coverage['receipt_successor'] != binding['run'])
            or coverage.get('plan')!=state['plan'] or coverage.get('claims')!=required
            or coverage.get('run_origin')!=origin or measured.get('predecessor')!=state['predecessor']):
        api.fail('regression-materialization-coverage-binding')
    return binding


def materialize(api,root,result_location,review_location,output,*,bootstrap=False):
    """ADR-0041: explicitly seal verified combined evidence; never publish."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _reference,_read,_ready_measurement,_run_read
    from skill_regression_orchestrator import original_reference
    root=Path(root).resolve();out=api.path(root,output,exists=False)
    if not out.is_relative_to(root/'logs') or out==root/'logs':api.fail('regression-output-outside-logs')
    if out.exists():api.fail('record-already-exists')
    references={}
    for key,location in [('result',result_location),('review',review_location)]:
        file=api.path(root,location)
        if not file.is_relative_to(root/'logs'):api.fail('regression-materialization-source-outside-logs')
        references[key]=_reference(api,root,file)
    result=_read(api,root,references['result'])
    references['run']=_reference(api,root,api.path(root,result['run']))
    state,native=_materialization_input(api,root,references['run'])
    review(api,root,result_location,review_location)
    if state['plan'].get('execution_policy',{}).get('mode') not in FRESH_MODES|{'reuse'}:
        api.fail('regression-materialization-mode')
    enrolled=evidence.read_candidate(api,root,state['candidate_ref']);pointer=state['predecessor']
    if pointer!=api.current(root):api.fail('measurement-candidate-or-predecessor-changed')
    if bootstrap:
        store=api.path(root,api.STORE,exists=False)
        if (pointer is not None or set(enrolled['skills'])!=set(api.registered_skills(root))
                or (store.exists() and any(store.iterdir()))):api.fail('measurement-bootstrap-invalid')
        history=api.bootstrap_history(root,enrolled)
    else:
        if pointer is None:api.fail('measurement-predecessor-missing')
        if not set(enrolled['skills'])<=set(pointer.get('platforms',{}).get(api.platform_key(),{})):
            api.fail('measurement-platform-baseline-missing')
        history=None
    from skill_regression_orchestrator import FRESH_VDD_OID, EXTERNAL_REFERENCE, RECEIPT_SUCCESSOR
    independent = state.get('claims',{}).get(FRESH_VDD_OID,{}).get('attempt',{})
    successor = (references['run'] if state.get('schema') == RECEIPT_SUCCESSOR
                 and independent.get('schema') == EXTERNAL_REFERENCE else None)
    measured=_ready_measurement(api,root,native,enrolled,pointer,state['plan'],state['claims'],receipt_successor=successor)
    if measured is None:api.fail('regression-materialization-incomplete-coverage')
    measured.update(bootstrap=bootstrap,history=history,
        reviewed_materialization={'schema':MATERIALIZATION,**references,'authorizes':[]})
    measured['coverage']['reviewed_materialization']=measured['reviewed_materialization']
    if bootstrap:measured['increments']={}
    # Keep exact native bytes for transport; coverage retains original producers,
    # environments, failures, budgets and attempt references without relabeling.
    payloads=[]
    for name,units in measured['units'].items():
        for index,unit in enumerate(units):
            claim=measured['coverage']['claims'][unit['coverage_obligation']]
            original=evidence.verify_attempt(api,root,claim['attempt'])
            producer,_=original_reference(api,root,claim['attempt'])
            directory=out/name/str(index)
            for filename in ('case-report.json','exit.json','request.json'):
                ref=original['artifacts'][filename];raw=api.path(producer,ref['path']).read_bytes()
                if api.digest(raw)!=ref['sha256']:api.fail('regression-materialization-artifact-changed')
                payloads.append((directory/filename,raw))
            unit['source']=(directory/'case-report.json').relative_to(root).as_posix()
    verify_materialization(api,root,measured)
    if enrolled!=api.candidate(root,list(enrolled['skills'])) or pointer!=api.current(root):
        api.fail('measurement-candidate-or-predecessor-changed')
    measurement_bytes=api.composed_proof_bytes(
        measured,error='regression-measurement-oversized',newline=True)
    # Exclusive directory creation prevents overwriting prior or racing evidence.
    physical=api._cleanup_io_path(out,force=True);physical.mkdir(parents=True,exist_ok=False)
    for file,raw in payloads:
        file=api._cleanup_io_path(file,force=True);file.parent.mkdir(parents=True,exist_ok=True)
        with file.open('xb') as stream:stream.write(raw)
    api.atomic_bytes(out/'measurement.json',measurement_bytes)
    return {'status':'measured-only','measurement':(out/'measurement.json').relative_to(root).as_posix(),
            'authorizes':[]}


def clean_plan(api,root,names,selectors=None,*,workers=3,batch=True,source_runs=(),cycle=None,mode='clean',
               require_composable_inputs=False):
    import skill_baseline_evidence as evidence
    if mode not in FRESH_MODES:api.fail('regression-clean-mode-required')
    if source_runs or cycle:api.fail('regression-'+mode+'-forbids-evidence-sources')
    root=Path(root).resolve();names=sorted(names)
    policy={'schema':POLICY,'mode':mode,'consumer_order':names}
    coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy)
    if require_composable_inputs:
        if coverage['unknown_selectors']:
            api.fail('regression-orchestration-unknown-selectors')
        issues=[{'selector':o['selector'],'consumer':o['consumer'],
            'reasons':sorted(set(o['input_contract']['reasons']) |
                ({'unsupported-execution-context'} if o['execution_context'] else set()))}
            for o in coverage['obligations'].values() if not o['input_contract']['complete'] or o['execution_context']]
        if issues:
            raise PreflightFailure({'schema':'toolchain.regression-composable-input-preflight.v1',
                'status':'blocked','mode':mode,'issues':issues,'authorizes':[]},
                reason='regression-composable-inputs-required')
    result={'schema':PLAN,'mode':mode,'git':git_state(api,root),'coverage':coverage,'verification_cycle':None,
        'sources':[],'actions':{oid:{'action':'unavailable' if evidence.inputs_unavailable(api,o['input_contract']) else
            'blocked' if o['execution_context'] else 'execute-or-same-run-reuse' if oid in coverage.get('same_run_sources',{})
            else 'execute','reasons':[],'authorizes':[]}
            for oid,o in coverage['obligations'].items()},'reusable_claims':{},
        'stages':[{'consumer':name,'batch_ids':[b['batch_id'] for b in coverage['batches'] if b['consumer_stage']==name]}
            for name in names],'review_mode':'llm','status':coverage['status'],'authorizes':[]}
    result['plan_id']=api.digest(api.wire(result));return result


def finish_run(api,root,out,proposed,checkout,*,retained_preflight=None):
    from skill_baseline_continuation import regression_status
    state=regression_status(api,root,(out/'native/run.json').relative_to(root).as_posix())
    api.atomic(out/'orchestration-plan.json',proposed)
    result={'schema':RESULT,'mode':proposed['mode'],'plan_id':proposed['plan_id'],'git':checkout,
        'run':(out/'native/run.json').relative_to(root).as_posix(),
        'status':'review-required' if state['terminal_reason']=='completed' else
            'blocked' if state['terminal_reason'] in {'unknown','blocked'} else 'partial',
        'native_state':state['state'],'native_terminal_reason':state['terminal_reason'],
        'review_mode':'llm','execution_diagnostics':execution_diagnostics(api,root,state),'authorizes':[]}
    if proposed.get('decision_mode')=='deterministic':result['decision_mode']='deterministic'
    if state.get('composition_start'):
        result['scoped_start']={**state['composition_start'],
            'native_starts':state['process_owner'].get('processes_started')}
    if proposed['mode']=='reuse' and result['status']=='partial':
        from skill_regression_orchestrator import retention_ledger
        origin=api.read_json(out/'native/run-origin.json')
        source_facts=(retained_preflight['source_facts'] if retained_preflight is not None
                      else {row['root']:row for row in proposed.get('evidence_roots',[])})
        result['retention_ledger']=retention_ledger(api,root,state,origin,result['execution_diagnostics'],source_facts)
    if retained_preflight is not None:
        result['retained_preflight']={k:v for k,v in retained_preflight.items() if k!='source_facts'}
    api.atomic(out/'orchestration-result.json',result);return result


def clean_run(api,root,names,selectors,out_name,*,workers=3,batch=True,new_cycle=None,source_runs=(),cycle=None,
              retry_review=None,mode='clean',require_composable_inputs=False):
    from skill_baseline_continuation import regression_run
    root=Path(root).resolve()
    if mode not in FRESH_MODES:api.fail('regression-clean-mode-required')
    if not selectors or not new_cycle:api.fail('regression-orchestration-explicit-targets-and-cycle-required')
    if retry_review:api.fail('regression-'+mode+'-forbids-retry-review')
    require_ready(api,root,names,selectors)
    proposed=clean_plan(api,root,names,selectors,mode=mode,workers=workers,batch=batch,source_runs=source_runs,cycle=cycle,
        require_composable_inputs=require_composable_inputs)
    if proposed['coverage']['unknown_selectors']:api.fail('regression-orchestration-unknown-selectors')
    out=output_path(api,root,new_cycle,mode,out_name)
    if out.exists():api.fail('regression-fresh-logs-output-required')
    regression_run(api,root,names,selectors,(out/'native').relative_to(root).as_posix(),workers=workers,
        batch=batch,new_cycle=new_cycle,execution_policy=proposed['coverage']['execution_policy'],expected_checkout=proposed['git'])
    return finish_run(api,root,out,proposed,proposed['git'])


# Canonical clean actions share execution/reporting contracts, not discovery.
plan=clean_plan
run=clean_run


SCHEMA='toolchain.regression-launch-preflight.v1'

class PreflightFailure(ValueError):
    def __init__(self,report,*,reason='regression-launch-preflight-failed'):
        self.preflight=report
        super().__init__('SKILL_ADMISSION:'+reason)

def _capture(command,root,environment,*,input_data=None,binary=False,stdout_limit=None,hash_exact=False):
    from sc.skill_replay_runtime import start_owned,close_owned
    with tempfile.TemporaryDirectory(prefix='sr-pf-') as directory:
        base=Path(directory);out=base/'stdout';err=base/'stderr';data=base/'stdin'
        data.write_bytes(input_data or b'')
        def check_size():
            output_size=out.stat().st_size
            error_size=err.stat().st_size
            if stdout_limit is None:
                if output_size+error_size>65536:raise ValueError('preflight-probe-output-limit')
            else:
                if output_size>stdout_limit:raise ValueError('regression-impact-source-output-limit')
                if error_size>65536:raise ValueError('preflight-probe-output-limit')

        with out.open('wb') as stdout,err.open('wb') as stderr,data.open('rb') as stdin:
            options={'cwd':root,'env':environment,'stdin':stdin,'stdout':stdout,'stderr':stderr,'shell':False}
            process=start_owned(command,**options)
            deadline=time.monotonic()+10
            try:
                while process.poll() is None:
                    check_size()
                    if time.monotonic()>=deadline:raise subprocess.TimeoutExpired(command,10)
                    job=getattr(process,'_tc_d1_job',None)
                    if job is not None:job.observe()
                    try:process.wait(timeout=.01 if job is not None else .05)
                    except subprocess.TimeoutExpired:pass
            finally:close_owned(process)
        check_size()
        if hash_exact and process.returncode == 0:
            if out.stat().st_size != stdout_limit:
                raise ValueError('regression-git-blob-size-mismatch')
            with out.open('rb') as stream:
                output = hashlib.file_digest(stream, 'sha256').digest()
        elif hash_exact:
            output = b''
        else:
            output = out.read_bytes()
        errors=err.read_bytes()
        if not binary:output=output.decode('utf-8');errors=errors.decode('utf-8')
        return subprocess.CompletedProcess(command,process.returncode,output,errors)

def _constant(api,root,reference,cache=None):
    if not isinstance(reference,dict) or set(reference)!={'source','constant'}:api.fail('regression-preflight-source-constant-shape')
    key=(reference['source'],reference['constant'])
    if cache is not None and key in cache:
        return cache[key]
    file=api.path(root,reference['source']);tree=ast.parse(file.read_text(encoding='utf-8'))
    values=[n.value.value for n in tree.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant)
        and isinstance(n.value.value,str) and any(isinstance(t,ast.Name) and t.id==reference['constant'] for t in n.targets)]
    if len(values)!=1:api.fail('regression-preflight-source-constant-unavailable')
    if cache is not None:
        cache[key]=values[0]
    return values[0]

_HISTORY_REGISTRY = '.agents/skill-baselines/capability-coverage.v1.json'
_HISTORY_LEDGER_LIMIT = 8 * 1024 * 1024


def source_inputs(profile):
    result=set()
    for item in profile.get('git_refs',[]):
        if item.get('ledger_registry') == _HISTORY_REGISTRY:
            result.add(_HISTORY_REGISTRY)
        for key in ('path_from','tree_from','commit_from'):
            value=item.get(key,{})
            if isinstance(value,dict) and isinstance(value.get('source'),str):result.add(value['source'])
    for item in profile.get('python_requirements',[]):
        if isinstance(item,dict) and isinstance(item.get('source'),str):result.add(item['source'])
    return result

def _git_spec(api,root,value,constants=None):
    if value == {'ledger_registry': _HISTORY_REGISTRY}:
        return value
    if isinstance(value,dict) and set(value) in ({'commit_from','path'},{'commit_from','path','sha256'}):
        commit=_constant(api,root,value['commit_from'],constants);path=value['path']
        if (not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',commit)
                or not isinstance(path,str) or not path or PurePosixPath(path).is_absolute()
                or PurePosixPath(path).as_posix()!=path
                or any(part in {'','.','..'} for part in path.split('/'))
                or any(char in path for char in ('\\',':','\x00','\n','\r'))):
            api.fail('regression-preflight-git-blob-input')
        spec = {'commit':commit,'path':path}
        if 'sha256' in value:
            expected = value['sha256']
            if not isinstance(expected,str) or not re.fullmatch(r'sha256:[0-9a-f]{64}',expected):
                api.fail('regression-preflight-git-blob-input')
            spec['sha256'] = expected
        return spec
    if (not isinstance(value,dict) or set(value)!={'ref','path_from','tree_from'}
        or not isinstance(value.get('ref'),str) or not re.fullmatch(r'refs/(?:heads|tags|remotes)/[A-Za-z0-9][A-Za-z0-9._/-]*',value['ref'])):
        api.fail('regression-preflight-git-reference-shape')
    path=_constant(api,root,value['path_from'],constants);expected=_constant(api,root,value['tree_from'],constants)
    if (not path or PurePosixPath(path).is_absolute() or '..' in PurePosixPath(path).parts or chr(92) in path
        or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',expected)):api.fail('regression-preflight-git-reference-input')
    return {'ref':value['ref'],'path':path,'expected_tree':expected}

def _git(git,root,environment,*args,input_data=None,binary=False,stdout_limit=None,hash_exact=False):
    return _capture([git,'--no-optional-locks','-c','safe.directory='+str(root),'-C',str(root),*args],
        root,environment,input_data=input_data,binary=binary,stdout_limit=stdout_limit,
        **({'hash_exact':True} if hash_exact else {}))

def _git_blob(api,git,root,environment,spec,*,stdout_limit=None):
    """Resolve the actual blob and require its bytes to be locally available."""
    if not git:return None
    commit=spec['commit'];revision=commit+':'+spec['path']
    # A partial clone must not contact a promisor to satisfy an evidence check.
    environment={**environment,'GIT_NO_LAZY_FETCH':'1'}
    result=_git(git,root,environment,'cat-file','--batch-check=%(objectname) %(objecttype) %(objectsize)',
        input_data=(commit+'^{commit}\n'+revision+'\n').encode('utf-8'))
    lines=result.stdout.splitlines()
    if result.returncode or len(lines)!=2 or not re.fullmatch(commit+r' commit [0-9]+',lines[0]):return None
    match=re.fullmatch(r'([0-9a-f]{40}|[0-9a-f]{64}) blob ([0-9]+)',lines[1])
    if not match:return None
    # Record what the native `git show` actually reads, including a local
    # replacement of the named blob, without logging its bytes.
    size = int(match.group(2))
    # The published VDD bundles are up to 16,884,757 bytes. Their existing
    # compiler-state digests authenticate the exact stream before admission.
    limit = stdout_limit
    if limit is None:
        limit = 17 * 1024 * 1024 if 'sha256' in spec else _HISTORY_LEDGER_LIMIT
    if size > limit:
        raise ValueError('regression-impact-source-output-limit')
    contents=_git(git,root,environment,'show',revision,binary=True,stdout_limit=size,hash_exact=True)
    if contents.returncode:return None
    digest = contents.stdout.hex()
    if 'sha256' in spec and spec['sha256'] != 'sha256:'+digest:
        return None
    return {'object_id':match.group(1),'sha256':digest}


def _blob_key(spec):
    return spec['commit'],spec['path'],spec.get('sha256')


def _git_blobs(api,git,root,environment,specs):
    """Authenticate each requested blob, streaming bounded groups through the owned Git probe."""
    unique={_blob_key(spec):spec for spec in specs if 'commit' in spec}
    if len(unique)<2 or not git:
        return {key:_git_blob(api,git,root,environment,spec) for key,spec in unique.items()}
    env={**environment,'GIT_NO_LAZY_FETCH':'1'}
    result=dict.fromkeys(unique)
    requests=sorted({expr for commit,path,_ in unique for expr in (commit+'^{commit}',commit+':'+path)})
    query=('\n'.join(requests)+'\n').encode()
    check=_git(git,root,env,'cat-file','--batch-check=%(objectname) %(objecttype) %(objectsize)',
               input_data=query,binary=True,stdout_limit=len(query)+100*len(requests))
    lines=check.stdout.splitlines()
    if check.returncode or len(lines)!=len(requests):
        return {key:_git_blob(api,git,root,env,spec) for key,spec in unique.items()}
    observed=dict(zip(requests,lines))
    bound=[]
    for key,spec in unique.items():
        commit,path,expected=key
        if not re.fullmatch(commit.encode()+br' commit [0-9]+',observed[commit+'^{commit}']):
            continue
        revision=commit+':'+path
        header=observed[revision]
        blob=re.fullmatch(br'([a-f0-9]{40}|[a-f0-9]{64}) blob ([0-9]+)',header)
        if not blob:
            continue
        size=int(blob[2])
        if size>(17*1024*1024 if expected else _HISTORY_LEDGER_LIMIT):
            raise ValueError('regression-impact-source-output-limit')
        bound.append((key,revision,header,size))
    while bound:
        group=[]
        limit=0
        while bound and (not group or limit+bound[-1][3]<4*1024*1024) and len(group)<128:
            item=bound.pop()
            group.append(item)
            limit+=len(item[2])+2+item[3]
        query=('\n'.join(item[1] for item in group)+'\n').encode()
        raw=_git(git,root,env,'cat-file','--batch',input_data=query,binary=True,stdout_limit=limit)
        stream=io.BytesIO(raw.stdout)
        for key,_,header,size in group:
            if raw.returncode or stream.readline()!=header+b'\n':
                raise ValueError('regression-git-blob-size-mismatch')
            payload=stream.read(size)
            if len(payload)!=size or stream.read(1)!=b'\n':
                raise ValueError('regression-git-blob-size-mismatch')
            digest=hashlib.sha256(payload).hexdigest()
            if key[2] is None or key[2]=='sha256:'+digest:
                result[key]={'object_id':header.split(b' ',1)[0].decode('ascii'),'sha256':digest}
        if stream.read(1):
            raise ValueError('regression-git-blob-size-mismatch')
    return result

def _git_history_ledger(api, git, root, environment):
    """Bind a tracked coverage input to the exact commit set the tests inspect."""
    registry = api.read_json(api.path(root, _HISTORY_REGISTRY))
    reference = registry.get('historical_ledger', {})
    relative = reference.get('path', '')
    if not re.fullmatch(r'logs/toolchain-skill-baseline-[0-9]{8}/history-completion/classified-ledger\.json', relative):
        api.fail('regression-history-ledger-location')
    ledger_file = api.path(root, relative)
    with api._cleanup_io_path(ledger_file, force=True).open('rb') as stream:
        raw = stream.read(_HISTORY_LEDGER_LIMIT + 1)
    if len(raw) > _HISTORY_LEDGER_LIMIT:
        api.fail('regression-history-ledger-oversized')
    ledger_sha = api.digest(raw)
    if ledger_sha != reference.get('sha256'):
        api.fail('regression-history-ledger-digest')
    ledger = json.loads(raw)
    revision_range = registry['scope']['range']
    pattern = r'[0-9a-f]{40}'
    if (ledger.get('schema') != 'toolchain.history-classified-ledger.v1'
            or ledger.get('range') != revision_range
            or not re.fullmatch(pattern + r'\^\.\.' + pattern, revision_range)):
        api.fail('regression-history-ledger-range')
    environment = {**environment, 'GIT_NO_LAZY_FETCH': '1'}
    tracked = _git(git, root, environment, 'rev-parse', '--verify', 'HEAD:' + relative)
    working = _git(git, root, environment, 'hash-object', '--stdin', input_data=raw)
    if tracked.returncode or working.returncode or tracked.stdout != working.stdout:
        api.fail('regression-history-ledger-not-tracked-at-head')
    listing = _git(git, root, environment, 'rev-list', revision_range, '--')
    commits = sorted(row['commit'] for row in ledger['commits'])
    if (listing.returncode or not commits or len(commits) != len(set(commits))
            or sorted(listing.stdout.splitlines()) != commits):
        api.fail('regression-history-ledger-commit-set')
    return {'path': relative, 'blob': tracked.stdout.strip(), 'sha256': ledger_sha,
            'range': revision_range, 'commit_count': len(commits),
            'commit_set_sha256': api.digest(api.wire(commits))}


def _prepare_refs(api,root,source,specs,git,environment):
    from skill_regression_modes import git_state
    source=Path(source).resolve();git_state(api,root,require_clean=True);git_state(api,source)
    if source==root or source.is_relative_to(root) or root.is_relative_to(source):api.fail('regression-reference-preparation-independent-root-required')
    def common(base):
        result=_git(git,base,environment,'rev-parse','--git-common-dir')
        if result.returncode:api.fail('regression-reference-preparation-git-unavailable')
        path=Path(result.stdout.strip());return (path if path.is_absolute() else base/path).resolve()
    if common(root)==common(source):api.fail('regression-reference-preparation-shared-git-directory')
    changes={}
    for spec in specs:
        current=_git(git,root,environment,'rev-parse','--verify',spec['ref'])
        if current.returncode==0:
            tree=_git(git,root,environment,'rev-parse','--verify',spec['ref']+':'+spec['path'])
            if tree.returncode or tree.stdout.strip()!=spec['expected_tree']:
                api.fail('regression-preflight-git-reference-tree-mismatch')
            continue  # Existing references are never reset.
        supplied=_git(git,source,environment,'rev-parse','--verify',spec['ref']+'^{commit}')
        tree=_git(git,source,environment,'rev-parse','--verify',spec['ref']+':'+spec['path'])
        if supplied.returncode or tree.returncode or tree.stdout.strip()!=spec['expected_tree']:
            api.fail('regression-reference-preparation-source-mismatch')
        oid=supplied.stdout.strip()
        if _git(git,root,environment,'cat-file','-e',oid+'^{commit}').returncode:
            api.fail('regression-reference-preparation-object-unavailable-copy-history-first')
        if spec['ref'] in changes and changes[spec['ref']]!=oid:api.fail('regression-reference-preparation-conflict')
        changes[spec['ref']]=oid
    if changes:
        transaction=chr(10).join(['start',*['create '+ref+' '+oid for ref,oid in sorted(changes.items())],'prepare','commit',''])
        result=_git(git,root,environment,'update-ref','--stdin',input_data=transaction.encode('ascii'))
        if result.returncode:api.fail('regression-reference-preparation-atomic-create-failed')
    return [{'ref':ref,'commit':oid} for ref,oid in sorted(changes.items())]

def _runtime_probe(api,root,profile,modules):
    from skill_baseline_evidence import native_environment,CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST
    environment=native_environment(api,root,profile,os.environ);environment.pop(api.CHANNEL,None)
    with tempfile.TemporaryDirectory(prefix='sr-utf8-') as directory:
        base=Path(directory);payload=base/'payload.txt';payload.write_text(''.join(chr(value) for value in [0x4e2d,0x6587,32,0x2014]),encoding='utf-8')
        child="import json,locale,sys;from pathlib import Path;print(json.dumps({'utf8':sys.flags.utf8_mode,'encoding':locale.getpreferredencoding(False),'text_ok':Path(sys.argv[1]).read_text()=="+repr(payload.read_text(encoding='utf-8'))+"}))"
        code=("import importlib,json,locale,subprocess,sys;from pathlib import Path;"
              "[importlib.import_module(name) for name in json.loads(sys.argv[2])];"
              "nested=json.loads(subprocess.check_output([sys.executable,'-B','-c',"+repr(child)+",sys.argv[1]],text=True));"
              "print(json.dumps({'utf8':sys.flags.utf8_mode,'encoding':locale.getpreferredencoding(False),"
              "'stdout':sys.stdout.encoding,'stderr':sys.stderr.encoding,'text_ok':Path(sys.argv[1]).read_text()=="+repr(payload.read_text(encoding='utf-8'))+",'descendant':nested}))")
        flags=['-B','-X','pycache_prefix='+str(base/'cache')]
        if profile.get('execution_mode') in {CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}:flags.append('-S')
        result=_capture([sys.executable,*flags,'-c',code,str(payload),json.dumps(sorted(modules))],root,environment)
        if result.returncode:return {'ready':False,'cause':'python-runtime-import-or-decoding-failed','detail':result.stderr[-3000:]}
        observed=json.loads(result.stdout)
        def utf8(value):
            try:return codecs.lookup(value).name=='utf-8'
            except (LookupError,TypeError):return False
        ready=(observed.get('utf8')==1 and observed.get('text_ok') is True
            and all(utf8(observed.get(k)) for k in ('encoding','stdout','stderr'))
            and observed.get('descendant',{}).get('utf8')==1 and observed['descendant'].get('text_ok') is True
            and utf8(observed['descendant'].get('encoding')))
        return {'ready':ready,'cause':None if ready else 'python-utf8-runtime-mismatch','observed':observed}

def inspect(api,root,names,selectors,*,prepare_git_from=None):
    from skill_baseline_evidence import catalog_rows,native_environment
    root=Path(root).resolve();selected=set(selectors or [])
    rows=[r for r in catalog_rows(api,root,names) if not selected or r['selector'] in selected]
    from skill_baseline_evidence import declared_rows
    rows=declared_rows(api,rows)
    report={'schema':SCHEMA,'status':'ready','selectors':sorted(r['selector'] for r in rows),'checks':[],
        'issues':[],'prepared_refs':[],'unknown_reuse_contracts':sum(r.get('dependency_contract',{}).get('status')!='complete' for r in rows),'authorizes':[]}
    def issue(selector,cause,detail):report['issues'].append({'selector':selector,'cause':cause,'detail':detail})
    if selected-set(report['selectors']):issue(None,'unknown-selector',sorted(selected-set(report['selectors'])))
    if sys.flags.utf8_mode!=1:
        issue(None,'python-utf8-startup-required','Restart this fixed owner with python -X utf8 -B; setting an environment variable after startup does not change sys.flags.utf8_mode.')
    if report['issues']:report['status']='blocked';return report
    environment=native_environment(api,root,{},os.environ);environment.pop(api.CHANNEL,None)
    git=shutil.which('git',path=environment.get('PATH'))
    if not git:issue(None,'executable-unavailable','git')
    profiles={};specs=[];tools={};constants={}
    for row in rows:
        profile=row.get('environment_profile',{});modules={'pytest'}
        for name in profile.get('distributions',['pytest','pluggy']):
            try:importlib.metadata.distribution(name)
            except importlib.metadata.PackageNotFoundError:issue(row['selector'],'python-distribution-unavailable',name)
        for requirement in profile.get('python_requirements',[]):
            if not isinstance(requirement,dict) or set(requirement)!={'requirement','module','source'}:api.fail('regression-preflight-python-requirement-shape')
            text=api.path(root,requirement['source']).read_text(encoding='utf-8')
            if requirement['requirement'] not in text:api.fail('regression-preflight-python-requirement-source-drift')
            from packaging.requirements import Requirement
            request=Requirement(requirement['requirement']);modules.add(requirement['module'])
            try:
                version=importlib.metadata.version(request.name)
                if not request.specifier.contains(version,prereleases=True):issue(row['selector'],'python-distribution-version-mismatch',request.name+' '+version)
            except importlib.metadata.PackageNotFoundError:issue(row['selector'],'python-distribution-unavailable',request.name)
        for tool in profile.get('executables',[]):
            if (not isinstance(tool,dict) or set(tool)!={'name','probe_args','stdout_prefix'} or not isinstance(tool['name'],str)
                or not tool['name'] or '/' in tool['name'] or chr(92) in tool['name'] or not isinstance(tool['probe_args'],list)
                or any(not isinstance(arg,str) for arg in tool['probe_args']) or not isinstance(tool['stdout_prefix'],str) or not tool['stdout_prefix']):
                api.fail('regression-preflight-executable-shape')
            key=json.dumps(tool,sort_keys=True);tools.setdefault(key,{'declaration':tool,'selectors':[]})['selectors'].append(row['selector'])
        for value in profile.get('git_refs',[]):specs.append((_git_spec(api,root,value,constants),row['selector']))
        key=json.dumps({'mode':profile.get('execution_mode'),'distributions':sorted(profile.get('distributions',[])),'modules':sorted(modules)},sort_keys=True);profiles.setdefault(key,(profile,modules,[]))[2].append(row['selector'])
    for entry in tools.values():
        tool=entry['declaration'];resolved=shutil.which(tool['name'],path=environment.get('PATH'))
        if not resolved:issue(entry['selectors'],'executable-unavailable',tool['name']);continue
        try:
            result=_capture([resolved,*tool['probe_args']],root,environment)
            if result.returncode or not result.stdout.startswith(tool['stdout_prefix']):issue(entry['selectors'],'executable-probe-failed',tool['name'])
            else:report['checks'].append({'kind':'executable','name':tool['name'],'path':str(Path(resolved).resolve()),'version':result.stdout.splitlines()[0],'selectors':entry['selectors']})
        except (OSError,ValueError,subprocess.SubprocessError) as error:issue(entry['selectors'],'executable-probe-failed',tool['name']+': '+str(error))
    if not report['issues']:
        for profile,modules,scope in profiles.values():
            try:
                check=_runtime_probe(api,root,profile,modules);report['checks'].append({'kind':'python-runtime','selectors':scope,**check})
                if not check['ready']:issue(scope,check['cause'],check.get('detail',check.get('observed')))
            except (OSError,ValueError,ImportError,subprocess.SubprocessError) as error:issue(scope,'python-runtime-probe-failed',str(error))
    if git and not report['issues'] and prepare_git_from:
        report['prepared_refs']=_prepare_refs(api,root,prepare_git_from,[spec for spec,_ in specs if 'ref' in spec],git,environment)
    if git:
        blobs=_git_blobs(api,git,root,environment,(spec for spec,_ in specs))
        for spec,selector in specs:
            if 'ledger_registry' in spec:
                try:
                    ledger = _git_history_ledger(api, git, root, environment)
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                    issue(selector, 'git-history-ledger-unavailable', str(error))
                else:
                    report['checks'].append({'kind': 'git-history-ledger', 'selector': selector, **spec, **ledger})
                continue
            if 'commit' in spec:
                blob=blobs[_blob_key(spec)]
                if not blob:issue(selector,'git-blob-unavailable',spec['commit']+':'+spec['path'])
                else:report['checks'].append({'kind':'git-blob','selector':selector,**spec,'blob':blob})
                continue
            result=_git(git,root,environment,'rev-parse','--verify',spec['ref']+':'+spec['path'])
            if result.returncode:issue(selector,'git-reference-unavailable',spec['ref']+':'+spec['path'])
            elif result.stdout.strip()!=spec['expected_tree']:issue(selector,'git-reference-tree-mismatch',spec['ref']+':'+spec['path'])
            else:report['checks'].append({'kind':'git-reference','selector':selector,**spec})
    if report['issues']:report['status']='blocked'
    return report

def require_ready(api,root,names,selectors):
    from skill_baseline_scheduler import ADMISSION_SUPPLEMENT
    supplement=ADMISSION_SUPPLEMENT.get()
    if supplement:
        selector=supplement['parent']['identity']['selector']
        if selector not in selectors:
            api.fail('regression-admission-supplement-preflight-scope')
        selectors=[selector]
    report=inspect(api,root,names,selectors)
    if report['status']!='ready':raise PreflightFailure(report)
    return report


def input_snapshot(api,root,profile):
    """Bind executable bytes and the declared Git subtrees or historical blobs."""
    from skill_baseline_evidence import native_environment
    environment=native_environment(api,root,profile,os.environ);environment.pop(api.CHANNEL,None)
    snapshot={'executables':[],'git_refs':[]};reasons=[]
    for tool in profile.get('executables',[]):
        resolved=shutil.which(tool['name'],path=environment.get('PATH'))
        if not resolved:
            snapshot['executables'].append({'name':tool['name'],'unavailable':True});reasons.append('launch-executable-unavailable:'+tool['name'])
        else:snapshot['executables'].append({'name':tool['name'],'path':str(Path(resolved).resolve()),'sha256':api.digest(Path(resolved).read_bytes())})
    git=shutil.which('git',path=environment.get('PATH'))
    constants={}
    specs=[_git_spec(api,root,requirement,constants) for requirement in profile.get('git_refs',[])]
    blobs=_git_blobs(api,git,root,environment,specs)
    for spec in specs:
        if 'ledger_registry' in spec:
            try:
                ledger = _git_history_ledger(api, git, root, environment) if git else None
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                ledger = None
            snapshot['git_refs'].append({**spec, 'ledger': ledger})
            if not ledger:
                reasons.append('launch-git-history-ledger-unavailable')
            continue
        if 'commit' in spec:
            blob=blobs[_blob_key(spec)]
            snapshot['git_refs'].append({**spec,'blob':blob})
            if not blob:reasons.append('launch-git-blob-unavailable:'+spec['commit']+':'+spec['path'])
            continue
        result=_git(git,root,environment,'rev-parse','--verify',spec['ref']+':'+spec['path']) if git else None
        actual=result.stdout.strip() if result is not None and result.returncode==0 else None
        snapshot['git_refs'].append({**spec,'actual_tree':actual})
        if actual!=spec['expected_tree']:reasons.append('launch-git-reference-unavailable-or-mismatched:'+spec['ref'])
    return snapshot,reasons
