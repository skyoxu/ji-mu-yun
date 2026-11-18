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
from skill_regression_modes import (git_state,validate_execution_policy,current_cycle,output_path,
    execution_diagnostics,review,finish_run)


def registered_cycles(api,root):
    # The existing cycle manifests are the registry; never scan arbitrary runs.
    folder=api.path(root,'logs/skill-regression-cycles',exists=False)
    return [current_cycle(api,root,p.parent.name) for p in sorted(folder.glob('*/manifest.json'))] if folder.exists() else []


def guard_reuse_history(api,root,obligation,*,executing_cycle=False):
    """All related original owners remain authoritative across source cycles."""
    from skill_baseline_continuation import _related_v3_banks,known_banks,_scope_lease_key
    from skill_baseline_scheduler import LEASES
    selector=obligation['selector'];tid=obligation['target_id']
    scope=api.path(root,'logs/workflow-unit-budgets/skill-baseline/.leases/'+_scope_lease_key(api,selector)+'.json',exists=False)
    if scope.exists() and api.read_json(scope) not in LEASES.get():api.fail('regression-related-scope-owner-held')
    cycles=[None,*registered_cycles(api,root)]
    import skill_baseline_evidence as evidence
    known_selectors={r['target_id']:r['selector']
        for r in evidence.catalog_rows(api,root,list(api.registered_skills(root)))}
    for cycle in cycles:
        rows=_related_v3_banks(api,root,selector,tid,cycle=cycle,include_target=True,allow_owned=True,known_selectors=known_selectors)
        for row in rows:
            if row.get('owner_held'):api.fail('regression-related-history-owner-held')
            # Only the same original execution cycle may perform confirmations.
            if row.get('applicable_failure') and (executing_cycle is False or cycle!=executing_cycle):
                api.fail('regression-related-history-failure-needs-original-owner')
            from skill_baseline_continuation import _bank_path
            bank=_bank_path(api,root,row['bank_key'])
            if bank.exists() and 'active_attempt' in api.read_json(bank):api.fail('regression-related-history-unsettled')
    for row in known_banks(api,root,selector,tid):
        if row.get('read_only_failure') or row.get('applicable_failure') or row.get('owner_held'):
            api.fail('regression-related-original-failure-or-owner')
        # Frozen owner links predate v3 status flags. Read their actual bank and
        # lease instead of treating missing convenience fields as settlement.
        from skill_baseline_continuation import _bank_path
        bank=_bank_path(api,root,row['bank_key'])
        if not bank.exists():api.fail('regression-related-original-bank-unavailable')
        value=api.read_json(bank)
        lease=bank.parent/'.leases'/(row['bank_key']+'.json')
        if lease.exists() and api.read_json(lease) not in LEASES.get():
            api.fail('regression-related-original-owner-held')
        if 'active_attempt' in value:api.fail('regression-related-original-unsettled')
        if value.get('failures') and not row.get('resolved_by_original_owner'):
            api.fail('regression-related-original-failure-needs-original-owner')
        if row.get('session'):
            from skill_baseline_continuation import validate_session
            validate_session(api,root,row['session']['path'],historical=True,check_budgets=True)


def _source_references(api,root,locations,cycle,target_ids,*,target_selectors=None):
    from skill_baseline_continuation import regression_status,_lineage,_lineage_path
    import skill_baseline_evidence as evidence
    references={};sources=[];problems={}
    def add(tid,reference):
        if tid in target_ids and isinstance(reference,dict):
            references.setdefault(tid,{})[api.digest(api.wire(reference))]=reference
    for location in sorted(set(locations or [])):
        source=regression_status(api,root,location)
        if source.get('state')!='terminal' or source.get('terminal_reason') in {'unknown','blocked'}:
            api.fail('regression-evidence-source-not-terminal')
        sources.append({'path':api.path(root,location).relative_to(root).as_posix(),'run_id':source['run_id']})
        for oid,item in source.get('claims',{}).items():
            add(source.get('plan',{}).get('obligations',{}).get(oid,{}).get('target_id'),item.get('attempt'))
    # Exact registered target indexes discover old runs and all known cycles.
    for context in [None,*registered_cycles(api,root)]:
        for tid in sorted(target_ids):
            try:
                lineage=_lineage(api,root,tid,context)
                for item in reversed(lineage['attempts']):add(tid,item['reference'])
                if lineage['attempts']:sources.append({'path':_lineage_path(api,root,tid,context).relative_to(root).as_posix(),
                    'target_id':tid,'kind':'registered-target-lineage'})
            except (ValueError,OSError,KeyError,TypeError) as error:problems[tid]=str(error)
    # The requesting catalog identifies the target. A historical producer may
    # now register a narrower catalog without erasing its original histories.
    known=(target_selectors if target_selectors is not None else
        {row['target_id']:row['selector'] for row in evidence.catalog_rows(api,root,list(api.registered_skills(root)))})
    selected={tid:known[tid] for tid in sorted(target_ids) if tid in known}
    for tid in set(target_ids)-set(selected):problems[tid]='historical-target-metadata-missing'
    try:
        legacy=evidence.legacy_successes_many(api,root,list(selected.values()))
    except (ValueError,OSError,KeyError,TypeError):
        # Preserve per-target error attribution if one original is damaged.
        for tid,selector in selected.items():
            try:
                for reference in evidence.legacy_successes(api,root,selector):add(tid,reference)
            except (ValueError,OSError,KeyError,TypeError) as error:problems[tid]=str(error)
    else:
        for tid,selector in selected.items():
            for reference in legacy[selector]:add(tid,reference)
    return {tid:[rows[key] for key in sorted(rows)] for tid,rows in references.items()},sources,problems


def readonly_evidence_roots(api,root,locations):
    """Explicit original repositories; source dirt never grants target authority."""
    roots={}
    for location in locations or ():
        source=Path(location)
        if not source.is_absolute():source=Path(root)/source
        for entry in (source,*source.parents):
            physical=api._cleanup_io_path(entry,force=True)
            if physical.is_symlink() or getattr(physical,'is_junction',lambda:False)():
                api.fail('regression-evidence-root-reparse')
        source=source.resolve()
        state=git_state(api,source)
        if source!=root:roots[str(source)]=(source,state)
    return [roots[name] for name in sorted(roots)]


EXTERNAL_REFERENCE='toolchain.regression-external-attempt-reference.v1'


def original_reference(api,root,reference):
    """Resolve provenance, never relocate or rewrite an original native proof."""
    if reference.get('schema')!=EXTERNAL_REFERENCE:return Path(root),reference
    if (set(reference)!={'schema','source_root','reference'}
            or not isinstance(reference['source_root'],str)
            or not Path(reference['source_root']).is_absolute()
            or not isinstance(reference['reference'],dict)
            or reference['reference'].get('schema')==EXTERNAL_REFERENCE):
        api.fail('regression-external-reference-shape')
    sources=readonly_evidence_roots(api,Path(root),[reference['source_root']])
    producer=sources[0][0] if sources else Path(root).resolve()
    if str(producer)!=reference['source_root']:api.fail('regression-external-reference-root')
    return producer,reference['reference']


def external_claim(api,root,coverage,obligation,reference,*,live):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    if coverage.get('execution_policy',{}).get('mode')!='reuse':
        api.fail('regression-external-reference-reuse-only')
    producer,original=original_reference(api,root,reference)
    current=obligation['input_contract']
    if live:
        group=next(g for g in coverage['physical_groups'].values() if obligation['obligation_id'] in g['members'])
        current=evidence.input_contract(api,root,group['row'])
    if not current['complete']:api.fail('regression-external-reference-incomplete-inputs')
    guard_reuse_history(api,root,obligation)
    guard_reuse_history(api,producer,obligation)
    item=evidence.claim(api,producer,coverage,{**obligation,'input_contract':current},original,live=False,target_root=root)
    verify_lineage_claim(api,producer,obligation,item)
    return {**item,'attempt':reference,'references':[reference],'historical_evidence_root':str(producer)}


def applicable(api,root,coverage,obligation,references,*,source_root=None):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    producer=Path(source_root or root)
    external=producer!=root
    # A frozen-current observation in another root cannot establish unknown
    # target dependencies. Complete sealed contracts are compared verbatim.
    if external and not obligation['input_contract']['complete']:
        return None,list(obligation['input_contract']['reasons'] or ['historical-input-contract-incomplete'])
    rejected=[]
    for reference in references:
        try:
            selected=({'schema':EXTERNAL_REFERENCE,'source_root':str(producer),'reference':reference}
                if external else reference)
            # Planning authenticates the original projection and lineage once.
            # The plan's existing all-root pass checks live history for every
            # obligation afterward, including sources not selected. Live run
            # and review keep the external-claim checks unchanged.
            item=evidence.claim(api,producer,coverage,obligation,reference,live=not external,target_root=root)
            if item['evidence_state']!='passed':
                rejected.extend(item['reasons']);continue
            verify_lineage_claim(api,producer,obligation,item)
            if external:item={**item,'attempt':selected,'references':[selected],'historical_evidence_root':str(producer)}
            return item,sorted(set(rejected))
        except (ValueError,OSError,KeyError,TypeError) as error:rejected.append(str(error))
    return None,sorted(set(rejected))


def plan(api,root,names,selectors=None,*,mode='reuse',workers=3,batch=True,source_runs=(),cycle=None,evidence_roots=()):
    import skill_baseline_evidence as evidence
    git_state(api,root,require_clean=True)
    root=Path(root).resolve();names=sorted(names)
    if mode!='reuse':api.fail('regression-reuse-mode-required')
    external=readonly_evidence_roots(api,root,evidence_roots)
    selected_cycle=current_cycle(api,root,cycle) if cycle else None
    policy={'schema':POLICY,'mode':mode,'consumer_order':names}
    coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy,verification_cycle=selected_cycle,
        reuse_evidence_roots=[producer for producer,_ in external])
    target_ids={o['target_id'] for o in coverage['obligations'].values()}
    references={};sources=[];problems={}
    contexts=[(root,None),*external]
    for producer,state in contexts:
        selected_ids=(target_ids if producer==root else
            {o['target_id'] for o in coverage['obligations'].values() if o['input_contract']['complete']})
        if not selected_ids:continue
        found,registered,errors=_source_references(api,producer,
            source_runs if producer==root else (),selected_cycle if producer==root else None,selected_ids,
            target_selectors={o['target_id']:o['selector'] for o in coverage['obligations'].values()})
        for tid,rows in found.items():
            references.setdefault(tid,[]).extend((producer,ref) for ref in rows)
        sources.extend(({**row,'evidence_root':str(producer)} if producer!=root else row) for row in registered)
        for tid,error in errors.items():
            problems.setdefault(tid,[]).append((str(producer)+': ' if producer!=root else '')+error)
    actions={};accepted={}
    for oid,obligation in sorted(coverage['obligations'].items()):
        item=None;reasons=[]
        for producer,reference in references.get(obligation['target_id'],[]):
            candidate,rejected=applicable(api,root,coverage,obligation,[reference],source_root=producer)
            reasons.extend(rejected)
            if candidate is not None:item=candidate;break
        if evidence_roots and item is None and not obligation['input_contract']['complete']:
            # This read-only plan cannot authorize execution or reuse. Do not
            # authenticate foreign histories for a claim that cannot be used.
            actions[oid]={'action':'unavailable' if evidence.inputs_unavailable(api,obligation['input_contract'])
                else 'blocked' if obligation['execution_context'] else 'execute',
                'reasons':sorted(set(obligation['input_contract']['reasons'])|
                    {'historical-proof-not-evaluated-incomplete-inputs'}),'authorizes':[]}
            continue
        action='reuse' if item else 'execute'
        if evidence.inputs_unavailable(api,obligation['input_contract']):action='unavailable';item=None
        if obligation['execution_context']:action='blocked';item=None
        if obligation['target_id'] in problems:
            action='blocked';item=None;reasons.extend(problems[obligation['target_id']])
        # Every selected original registry remains authoritative for related
        # failures, reservations and owners, including sources not selected.
        for producer,state in contexts:
            try:guard_reuse_history(api,producer,obligation,
                executing_cycle=(selected_cycle or False) if producer==root else False)
            except (ValueError,OSError,KeyError,TypeError) as error:
                action='blocked';item=None;reasons.append((str(producer)+': ' if producer!=root else '')+str(error))
        if evidence_roots and not obligation['input_contract']['complete']:
            reasons.extend(obligation['input_contract']['reasons'] or ['historical-input-contract-incomplete'])
        if item is not None:accepted[oid]=item
        actions[oid]={'action':action,'reasons':sorted(set(reasons)),'authorizes':[]}
    # Greedy maximum same-round sharing, followed by stable generic IDs.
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
        coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy,verification_cycle=selected_cycle,
            reuse_evidence_roots=[producer for producer,_ in external])
    result={'schema':PLAN,'mode':mode,'git':git_state(api,root),'coverage':coverage,'verification_cycle':selected_cycle,
        'sources':sources,'actions':actions,'reusable_claims':accepted,
        'stages':[{'consumer':name,'batch_ids':[b['batch_id'] for b in coverage['batches']
            if b['consumer_stage']==name]} for name in order],
        'review_mode':'llm','status':'blocked' if any(x['action']=='blocked' for x in actions.values()) else coverage['status'],'authorizes':[]}
    if evidence_roots:
        summary={name:{'total':0,'reusable':0,'not_reusable':0,'pending':0} for name in names}
        for oid,obligation in coverage['obligations'].items():
            action=actions[oid]['action'];counts=summary[obligation['consumer']];counts['total']+=1
            category=('reusable' if action=='reuse' else 'pending' if
                action in {'blocked','unavailable'} or not obligation['input_contract']['complete'] else 'not_reusable')
            counts[category]+=1
        result.update(read_only=True,evidence_roots=[state for _,state in external],reuse_summary=summary)
    result['plan_id']=api.digest(api.wire(result))
    return result


def run(api,root,names,selectors,out_name,*,mode='reuse',workers=3,batch=True,source_runs=(),new_cycle=None,cycle=None,retry_review=None,evidence_roots=()):
    from skill_baseline_continuation import regression_run
    root=Path(root).resolve()
    checkout=git_state(api,root,require_clean=True)
    if not selectors or bool(new_cycle)==bool(cycle):api.fail('regression-orchestration-explicit-targets-and-cycle-required')
    if retry_review and (mode!='reuse' or not cycle):api.fail('regression-retry-review-requires-current-reuse-cycle')
    proposed=plan(api,root,names,selectors,mode=mode,workers=workers,batch=batch,source_runs=source_runs,cycle=cycle,evidence_roots=evidence_roots)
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
        reuse_references=sources,expected_checkout=checkout,retry_review=retry_review,
        reuse_evidence_roots=[state['root'] for state in proposed.get('evidence_roots',[])])
    return finish_run(api,root,out,proposed,checkout)


def main():
    # Retain canonical owner ancestry and Python options in a standalone call.
    argv=sys.argv[1:]
    if not argv or argv[0] not in {'plan','run','review'}:raise SystemExit('Use plan, run or review')
    if argv[0] in {'plan','run'}:
        requested=[argv[i+1] if part=='--mode' and i+1<len(argv) else part.split('=',1)[1]
            for i,part in enumerate(argv) if (part=='--mode' and i+1<len(argv)) or part.startswith('--mode=')]
        if any(mode!='reuse' for mode in requested):raise SystemExit('Use the canonical clean entry for clean execution')
        if not requested:argv += ['--mode','reuse']
    options=[part for key,value in sys._xoptions.items()
        for part in ('-X',key if value is True else key+'='+str(value))]
    return subprocess.run([sys.executable,'-B',*options,str(Path(__file__).with_name('skill_baseline.py')),
        'orchestrate-'+argv[0],*argv[1:]],shell=False).returncode


if __name__=='__main__':raise SystemExit(main())
