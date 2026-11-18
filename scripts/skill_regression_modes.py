"""ADR-0041: shared regression execution contracts; no evidence discovery."""
from pathlib import Path
import json
import subprocess

POLICY='toolchain.regression-orchestration.v1'
PLAN='toolchain.regression-orchestration-plan.v1'
RESULT='toolchain.regression-orchestration-result.v1'
REVIEW='toolchain.regression-orchestration-review.v1'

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
            or value.get('schema')!=POLICY or value.get('mode') not in {'clean','reuse'}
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
    with api._cleanup_io_path(file.parent/'orchestration-plan.json',force=True).open('rb') as stream:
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
    state=regression_status(api,root,value['run'])
    if state['state']!='terminal' or state['terminal_reason']!='completed':api.fail('regression-candidate-not-completed')
    if state['plan']!=proposed['coverage']:api.fail('regression-orchestration-plan-binding')
    enrolled=evidence.read_candidate(api,root,state['candidate_ref'])
    if enrolled!=api.candidate(root,list(enrolled['skills'])):api.fail('regression-orchestration-current-candidate')
    if assessment.get('obligations')!=sorted(state['plan']['obligations']):api.fail('regression-orchestration-review-coverage')
    origin=api.read_json(api.path(root,value['run']).parent/'run-origin.json')
    if (origin.get('run_id')!=state['run_id'] or origin.get('coverage_request_id')!=state['plan']['coverage_request_id']
            or state['plan']['coverage_request_id']!=api.digest(api.wire({k:v for k,v in state['plan'].items() if k!='coverage_request_id'}))):
        api.fail('regression-orchestration-plan-binding')
    for oid,obligation in state['plan']['obligations'].items():
        if state['plan'].get('reuse_evidence_roots'):
            from skill_regression_orchestrator import readonly_evidence_roots,guard_reuse_history
            for producer,_ in readonly_evidence_roots(api,root,state['plan']['reuse_evidence_roots']):
                guard_reuse_history(api,producer,obligation)
        item=state['claims'].get(oid,{})
        actual=evidence.claim(api,root,state['plan'],obligation,item['attempt'],current_run=origin,live=True)
        if actual!=item or item['evidence_state']!='passed':api.fail('regression-orchestration-review-native-proof')
        verify_lineage_claim(api,root,obligation,item)
    # A review is a candidate outcome, not publisher or admission authority.
    return {'schema':RESULT,'status':'reviewed-candidate','plan_id':value['plan_id'],
        'result':result_location,'review':review_location,'authorizes':[]}


def clean_plan(api,root,names,selectors=None,*,workers=3,batch=True,source_runs=(),cycle=None,mode='clean'):
    import skill_baseline_evidence as evidence
    if mode!='clean':api.fail('regression-clean-mode-required')
    if source_runs or cycle:api.fail('regression-clean-forbids-evidence-sources')
    root=Path(root).resolve();names=sorted(names)
    policy={'schema':POLICY,'mode':'clean','consumer_order':names}
    coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy)
    result={'schema':PLAN,'mode':'clean','git':git_state(api,root),'coverage':coverage,'verification_cycle':None,
        'sources':[],'actions':{oid:{'action':'unavailable' if evidence.inputs_unavailable(api,o['input_contract']) else
            'blocked' if o['execution_context'] else 'execute','reasons':[],'authorizes':[]}
            for oid,o in coverage['obligations'].items()},'reusable_claims':{},
        'stages':[{'consumer':name,'batch_ids':[b['batch_id'] for b in coverage['batches'] if b['consumer_stage']==name]}
            for name in names],'review_mode':'llm','status':coverage['status'],'authorizes':[]}
    result['plan_id']=api.digest(api.wire(result));return result


def finish_run(api,root,out,proposed,checkout):
    from skill_baseline_continuation import regression_status
    state=regression_status(api,root,(out/'native/run.json').relative_to(root).as_posix())
    api.atomic(out/'orchestration-plan.json',proposed)
    result={'schema':RESULT,'mode':proposed['mode'],'plan_id':proposed['plan_id'],'git':checkout,
        'run':(out/'native/run.json').relative_to(root).as_posix(),
        'status':'review-required' if state['terminal_reason']=='completed' else
            'blocked' if state['terminal_reason'] in {'unknown','blocked'} else 'partial',
        'native_state':state['state'],'native_terminal_reason':state['terminal_reason'],
        'review_mode':'llm','execution_diagnostics':execution_diagnostics(api,root,state),'authorizes':[]}
    api.atomic(out/'orchestration-result.json',result);return result


def clean_run(api,root,names,selectors,out_name,*,workers=3,batch=True,new_cycle=None,source_runs=(),cycle=None,retry_review=None,mode='clean'):
    from skill_baseline_continuation import regression_run
    root=Path(root).resolve()
    if mode!='clean':api.fail('regression-clean-mode-required')
    if not selectors or not new_cycle:api.fail('regression-orchestration-explicit-targets-and-cycle-required')
    if retry_review:api.fail('regression-clean-forbids-retry-review')
    proposed=clean_plan(api,root,names,selectors,workers=workers,batch=batch,source_runs=source_runs,cycle=cycle)
    if proposed['coverage']['unknown_selectors']:api.fail('regression-orchestration-unknown-selectors')
    out=output_path(api,root,new_cycle,'clean',out_name)
    if out.exists():api.fail('regression-fresh-logs-output-required')
    regression_run(api,root,names,selectors,(out/'native').relative_to(root).as_posix(),workers=workers,
        batch=batch,new_cycle=new_cycle,execution_policy=proposed['coverage']['execution_policy'],expected_checkout=proposed['git'])
    return finish_run(api,root,out,proposed,proposed['git'])


# Canonical clean actions share execution/reporting contracts, not discovery.
plan=clean_plan
run=clean_run
