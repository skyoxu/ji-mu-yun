"""ADR-0041: deterministic regression modes and live evidence applicability.

This component plans and verifies. The baseline owner alone starts native units.
No checkout mutation, admission publication or model call occurs here.
"""
from __future__ import annotations
import json
from pathlib import Path
import subprocess
import sys

POLICY='toolchain.regression-orchestration.v1'
PLAN='toolchain.regression-orchestration-plan.v1'
RESULT='toolchain.regression-orchestration-result.v1'
REVIEW='toolchain.regression-orchestration-review.v1'


def git_state(api, root, *, require_clean=False):
    root=Path(root).resolve()
    def git(*args):
        value=subprocess.run(['git','-c','safe.directory='+str(root),'-C',str(root),*args],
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
    """Continue one explicit existing round; never discover a historical round."""
    import re
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):
        api.fail('regression-cycle-name')
    from skill_baseline_continuation import _reference
    file=api.path(root,'logs/skill-regression-cycles/'+name+'/manifest.json')
    value=api.read_json(file)
    if (not isinstance(value,dict) or value.get('schema')!='toolchain.skill-verification-cycle.v1' or value.get('id')!=name
            or value.get('root')!=str(Path(root).resolve())
            or value.get('budget_policy',{}).get('unit')!='obligation-group.v1'):
        api.fail('regression-current-cycle-binding')
    return {'id':name,'manifest':_reference(api,root,file),'budget_unit':'obligation-group.v1'}


def _source_references(api,root,locations,cycle,target_ids):
    from skill_baseline_continuation import regression_status,_lineage,_lineage_path
    references={};sources=[];problems={}
    def add(tid,reference):
        if tid in target_ids and isinstance(reference,dict):
            references.setdefault(tid,{})[api.digest(api.wire(reference))]=reference
    for location in sorted(set(locations or [])):
        source=regression_status(api,root,location)
        if source.get('verification_cycle')!=cycle:api.fail('regression-reuse-source-outside-current-cycle')
        if source.get('state')!='terminal' or source.get('terminal_reason') in {'unknown','blocked'}:
            api.fail('regression-evidence-source-not-terminal')
        sources.append({'path':api.path(root,location).relative_to(root).as_posix(),'run_id':source['run_id']})
        for oid,item in source.get('claims',{}).items():
            add(source.get('plan',{}).get('obligations',{}).get(oid,{}).get('target_id'),item.get('attempt'))
    # Only this round's exact registered target lineages are discovery inputs.
    # Index by target before authenticating; unrelated evidence is never scanned.
    for tid in sorted(target_ids):
        try:
            lineage=_lineage(api,root,tid,cycle)
            for item in reversed(lineage['attempts']):add(tid,item['reference'])
            if lineage['attempts']:sources.append({'path':_lineage_path(api,root,tid,cycle).relative_to(root).as_posix(),
                'target_id':tid,'kind':'current-cycle-lineage'})
        except (ValueError,OSError,KeyError,TypeError) as error:problems[tid]=str(error)
    return {tid:[rows[key] for key in sorted(rows)] for tid,rows in references.items()},sources,problems


def applicable(api,root,coverage,obligation,references):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    rejected=[]
    for reference in references:
        try:
            item=evidence.claim(api,root,coverage,obligation,reference,live=True)
            if item['evidence_state']!='passed':
                rejected.extend(item['reasons']);continue
            verify_lineage_claim(api,root,obligation,item)
            return item,sorted(set(rejected))
        except (ValueError,OSError,KeyError,TypeError) as error:rejected.append(str(error))
    return None,sorted(set(rejected))


def plan(api,root,names,selectors=None,*,mode='clean',workers=3,batch=True,source_runs=(),cycle=None):
    import skill_baseline_evidence as evidence
    root=Path(root).resolve();names=sorted(names)
    if mode not in {'clean','reuse'}:api.fail('regression-orchestration-mode')
    if mode=='clean' and (source_runs or cycle):api.fail('regression-clean-forbids-evidence-sources')
    if source_runs and not cycle:api.fail('regression-reuse-cycle-required')
    selected_cycle=current_cycle(api,root,cycle) if cycle else None
    policy={'schema':POLICY,'mode':mode,'consumer_order':names}
    coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy,verification_cycle=selected_cycle)
    references,sources,problems=_source_references(api,root,source_runs,selected_cycle,
        {o['target_id'] for o in coverage['obligations'].values()}) if selected_cycle else ({},[],{})
    actions={};accepted={}
    for oid,obligation in sorted(coverage['obligations'].items()):
        candidates=references.get(obligation['target_id'],[])
        item,reasons=applicable(api,root,coverage,obligation,candidates) if candidates else (None,[])
        action='reuse' if item else 'execute'
        if evidence.inputs_unavailable(api,obligation['input_contract']):action='unavailable'
        if obligation['execution_context']:action='blocked'
        if obligation['target_id'] in problems:
            action='blocked';item=None;reasons.append(problems[obligation['target_id']])
        actions[oid]={'action':action,'reasons':reasons,'authorizes':[]}
        if item:accepted[oid]=item
    # Greedy maximum same-round sharing, followed by stable generic IDs. No Skill
    # name or historical duration is a priority rule. Unknown contracts stay split.
    remaining=set(names);produced=set();order=[]
    while remaining:
        scores={}
        for name in remaining:
            score=0
            for gid,g in coverage['physical_groups'].items():
                needed={coverage['obligations'][oid]['consumer'] for oid in g['members']
                    if actions[oid]['action']=='execute'}
                if gid not in produced and name in needed:score+=max(0,len(needed)-1)
            scores[name]=score
        selected=min(remaining,key=lambda name:(-scores[name],name));order.append(selected);remaining.remove(selected)
        produced.update(gid for gid,g in coverage['physical_groups'].items()
            if any(coverage['obligations'][oid]['consumer']==selected for oid in g['members']))
    if policy['consumer_order']!=order:
        policy={**policy,'consumer_order':order}
        coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy,verification_cycle=selected_cycle)
    result={'schema':PLAN,'mode':mode,'git':git_state(api,root),'coverage':coverage,'verification_cycle':selected_cycle,
        'sources':sources,'actions':actions,'reusable_claims':accepted,
        'stages':[{'consumer':name,'batch_ids':[b['batch_id'] for b in coverage['batches']
            if b['consumer_stage']==name]} for name in order],
        'review_mode':'llm','status':coverage['status'],'authorizes':[]}
    result['plan_id']=api.digest(api.wire(result))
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


def run(api,root,names,selectors,out_name,*,mode='clean',workers=3,batch=True,source_runs=(),new_cycle=None,cycle=None,retry_review=None):
    from skill_baseline_continuation import regression_run
    root=Path(root).resolve()
    checkout=git_state(api,root,require_clean=True)
    if not selectors or bool(new_cycle)==bool(cycle):api.fail('regression-orchestration-explicit-targets-and-cycle-required')
    if mode=='clean' and cycle:api.fail('regression-clean-requires-new-cycle')
    if retry_review and (mode!='reuse' or not cycle):api.fail('regression-retry-review-requires-current-reuse-cycle')
    proposed=plan(api,root,names,selectors,mode=mode,workers=workers,batch=batch,source_runs=source_runs,cycle=cycle)
    if proposed['coverage']['unknown_selectors']:api.fail('regression-orchestration-unknown-selectors')
    if retry_review:
        from skill_baseline_continuation import _reference
        proposed['retry_review']=_reference(api,root,api.path(root,retry_review))
        proposed['plan_id']=api.digest(api.wire({k:v for k,v in proposed.items() if k!='plan_id'}))
    out=output_path(api,root,new_cycle or cycle,mode,out_name)
    if not out.is_relative_to(root/'logs') or out.exists():api.fail('regression-fresh-logs-output-required')
    policy=proposed['coverage']['execution_policy']
    sources={oid:item['attempt'] for oid,item in proposed['reusable_claims'].items()}
    # The owner repeats Git, input, source-claim and lineage checks before IO.
    regression_run(api,root,names,selectors,(out/'native').relative_to(root).as_posix(),
        workers=workers,batch=batch,new_cycle=new_cycle,existing_cycle=cycle,execution_policy=policy,
        reuse_references=sources,expected_checkout=checkout,retry_review=retry_review)
    from skill_baseline_continuation import regression_status
    state=regression_status(api,root,(out/'native/run.json').relative_to(root).as_posix())
    api.atomic(out/'orchestration-plan.json',proposed)
    result={'schema':RESULT,'mode':mode,'plan_id':proposed['plan_id'],'git':checkout,
        'run':(out/'native/run.json').relative_to(root).as_posix(),
        'status':'review-required' if state['terminal_reason']=='completed' else
            'blocked' if state['terminal_reason'] in {'unknown','blocked'} else 'partial',
        'native_state':state['state'],'native_terminal_reason':state['terminal_reason'],
        'review_mode':'llm','execution_diagnostics':execution_diagnostics(api,root,state),'authorizes':[]}
    api.atomic(out/'orchestration-result.json',result)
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
            exit_=api.read_json(api.path(root,attempt['artifacts']['exit.json']['path']))
            report=api.read_json(api.path(root,attempt['artifacts']['case-report.json']['path'])) if 'case-report.json' in attempt['artifacts'] else {}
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
    if (not isinstance(proposed,dict) or proposed.get('schema')!=PLAN or proposed.get('plan_id')!=value['plan_id']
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
    if git_state(api,root,require_clean=True)!=value['git']:api.fail('regression-orchestration-checkout-changed')
    state=regression_status(api,root,value['run'])
    if state['state']!='terminal' or state['terminal_reason']!='completed':api.fail('regression-candidate-not-completed')
    if state['plan']!=proposed['coverage']:api.fail('regression-orchestration-plan-binding')
    enrolled=evidence.read_candidate(api,root,state['candidate_ref'])
    if enrolled!=api.candidate(root,list(enrolled['skills'])):api.fail('regression-orchestration-current-candidate')
    if assessment.get('obligations')!=sorted(state['plan']['obligations']):api.fail('regression-orchestration-review-coverage')
    origin=api.read_json(api.path(root,value['run']).parent/'run-origin.json')
    for oid,obligation in state['plan']['obligations'].items():
        item=state['claims'].get(oid,{})
        actual=evidence.claim(api,root,state['plan'],obligation,item['attempt'],current_run=origin,live=True)
        if actual!=item or item['evidence_state']!='passed':api.fail('regression-orchestration-review-native-proof')
        verify_lineage_claim(api,root,obligation,item)
    # A review is a candidate outcome, not publisher or admission authority.
    return {'schema':RESULT,'status':'reviewed-candidate','plan_id':value['plan_id'],
        'result':result_location,'review':review_location,'authorizes':[]}


def main():
    # Retain canonical owner ancestry and Python options in a standalone call.
    argv=sys.argv[1:]
    if not argv or argv[0] not in {'plan','run','review'}:raise SystemExit('Use plan, run or review')
    options=[part for key,value in sys._xoptions.items()
        for part in ('-X',key if value is True else key+'='+str(value))]
    return subprocess.run([sys.executable,'-B',*options,str(Path(__file__).with_name('skill_baseline.py')),
        'orchestrate-'+argv[0],*argv[1:]],shell=False).returncode


if __name__=='__main__':raise SystemExit(main())
