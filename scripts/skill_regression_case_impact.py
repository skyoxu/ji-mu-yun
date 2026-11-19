"""ADR-0041: read-only, source-bound node impact alongside the reuse plan."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import skill_baseline_evidence as evidence
from skill_baseline_continuation import regression_status
from skill_baseline_recovery import _root
from skill_regression_modes import _capture
from skill_regression_orchestrator import guard_reuse_history, git_state


def collect_nodes(api, root, selector, profile):
    """Collect with the normal native observer, without running test phases."""
    env = evidence.native_environment(api, root, profile, os.environ)
    env.pop(api.CHANNEL, None)
    with TemporaryDirectory(prefix='sr-collect-') as location:
        scratch = Path(location)
        request = scratch/'request.json'
        request.write_bytes(api.wire({'stage':'baseline-regression'}))
        output = scratch/'cases.json'
        configuration = evidence.pytest_configuration(api,root,[selector])
        if configuration:
            config = root/configuration['path']
        else:
            config = scratch/'pytest.ini'
            config.write_bytes(b'[pytest]\n')
        flags = ['-B','-X','pycache_prefix='+str(scratch/'cache')]
        if profile.get('execution_mode') in {evidence.CONTROLLED_PYTEST,evidence.LEGACY_CONTROLLED_PYTEST}:
            flags.append('-S')
        recorded = _capture([sys.executable,*flags,str(root/'scripts/skill_baseline.py'),'_collect',
            str(request),str(output),selector,'--collect-only','-qq','-p','no:cacheprovider','-c',str(config),
            '--rootdir',str(root),'--confcutdir',str(root)],root,env)
        if recorded.returncode or not output.is_file():api.fail('regression-impact-collection-failed:'+selector)
        report=api.read_json(output)
        nodes=report.get('selected',[])
        if (not report.get('complete') or not nodes or len(nodes)!=len(set(nodes))
                or report.get('events')!=[] or report.get('errors')!=[] or set(nodes)!=set(report.get('collected',{}))):
            api.fail('regression-impact-invalid-collection:'+selector)
        return nodes


def classify(nodes, approved, before, old_failed, changed, *, reasons):
    """Keep exact reusable module proof, or report independent confirmation gaps."""
    if not nodes or len(nodes)!=len(set(nodes)) or len(before)!=len(set(before)):
        raise ValueError('regression-impact-duplicate-or-empty-node-inventory')
    if approved and approved.get('evidence_state')=='passed' and approved['nodes']==nodes:
        return {'status':'reuse','reference':approved['attempt'],'nodes':nodes,
                'minimum_confirmation_nodeids':[],'other_unproven_nodeids':[],'reasons':[]}
    minimum=set(nodes)-set(before) | set(old_failed) | set(changed)
    why=set(reasons)
    if approved:why.add('native-node-order-or-coverage-differs')
    return {'status':'blocked','reference':None,'nodes':nodes,
            'minimum_confirmation_nodeids':[node for node in nodes if node in minimum],
            'other_unproven_nodeids':[node for node in nodes if node not in minimum],
            'reasons':sorted(why)}


def _git(api,root,*args):
    env=dict(os.environ,GIT_OPTIONAL_LOCKS='0',GIT_NO_LAZY_FETCH='1')
    result=_capture(['git',*args],root,env,binary=True)
    if result.returncode:api.fail('regression-impact-git-evidence-unavailable')
    return result.stdout


def _changed_definitions(api,root,base,source,changed):
    if source not in changed:return set()
    old=api.test_inventory_source(_git(api,root,'show',base+':'+source).decode('utf-8'),source)
    new=api.test_inventory_source(api.path(root,source).read_text(encoding='utf-8'),source)
    return {name for name,current in new.items()
            if name not in old or not evidence.case_inputs_equal(old[name],current)}


def case_impact(api,root,plan,location):
    """Observe authentic history without granting a mixed-module certificate."""
    checkout=git_state(api,root,require_clean=True)
    if checkout!=plan['git']:api.fail('regression-impact-checkout-changed')
    source, file=_root(api,location)
    if source!=root and str(source) not in {row['root'] for row in plan.get('evidence_roots',[])}:
        api.fail('regression-impact-source-root-not-declared')
    historical=regression_status(api,source,file.relative_to(source).as_posix())
    if historical['state']!='terminal':api.fail('regression-impact-source-run-not-terminal')
    source_result=api.read_json(file.parent.parent/'orchestration-result.json')
    if source_result.get('run')!=file.relative_to(source).as_posix():api.fail('regression-impact-source-run-binding')
    base=source_result['git']['head']
    if (len(base) not in (40,64) or any(c not in '0123456789abcdef' for c in base)
            or _git(api,root,'rev-parse','--verify',base+'^{commit}').decode().strip()!=base):
        api.fail('regression-impact-git-base-unavailable')
    paths=_git(api,root,'diff','--name-only','-z',base,checkout['head']).decode('utf-8')
    changed=set(paths.split('\0'))-{''}
    collected={};definitions={};rows=[]
    for oid, ob in sorted(plan['coverage']['obligations'].items()):
        selector=ob['selector'];contract=ob['input_contract']
        profile=contract['profile'];source_path=selector.split('::',1)[0]
        key=(selector,api.digest(api.wire(profile)))
        if key not in collected:collected[key]=collect_nodes(api,root,selector,profile)
        if source_path not in definitions:
            definitions[source_path]=_changed_definitions(api,root,base,source_path,changed)
        nodes=collected[key]
        impacted=[node for node in nodes if node.split('[',1)[0] in definitions[source_path]]
        old=None;before=[];failed=[];reference=None
        reasons=set(plan['actions'][oid]['reasons'])
        # An authenticated old observation can identify an explicit failed
        # node. It cannot by itself authorize a passing part of the old batch.
        if oid in historical['claims']:
            reference=historical['claims'][oid].get('attempt')
            if reference:
                original=evidence.verify_attempt(api,source,reference)
                matches=[g for g in original['groups'].values() if g['selector']==selector]
                if len(matches)!=1:api.fail('regression-impact-original-selector-binding')
                group,=matches
                old=original['projections'][group['group_id']]
                before=old['nodes']
                if old['evidence_state']=='failed':
                    failed=[event['node_id'] for event in old['phases'] if event['outcome']=='failed']
                if not group['input_contract']['complete']:reasons.add('historical-input-contract-incomplete')
                if old['evidence_state']=='incomplete':reasons.add('original-batch-outcome-incomplete')
                try:guard_reuse_history(api,source,ob)
                except (OSError,ValueError,KeyError,TypeError) as error:reasons.add(str(error))
        if not contract['complete']:reasons.add('current-input-contract-incomplete')
        approved=plan['reusable_claims'].get(oid)
        if not approved:reasons.add('independent-node-applicability-unproved')
        item=classify(nodes,approved,before,failed,impacted,reasons=reasons)
        rows.append({'consumer':ob['consumer'],'selector':selector,'original_reference':reference,
            'original_state':old['evidence_state'] if old else None,'original_nodes':len(before),
            'removed_nodeids':sorted(set(before)-set(nodes)),**item})
    if git_state(api,root,require_clean=True)!=checkout:api.fail('regression-impact-checkout-changed')
    return {'schema':'toolchain.regression-case-impact-plan.v1','status':
        'ready' if rows and all(row['status']=='reuse' for row in rows) else 'blocked',
        'base':base,'git':checkout,'changed_paths':sorted(changed),'ordinary_plan_id':plan['plan_id'],
        'original_run':str(file),'obligations':rows,'test_cases_executed':0,'authorizes':[]}
