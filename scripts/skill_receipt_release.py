"""ADR-0041/0062. Head-bound verification, immutable publication and formal readers."""
import json
import os
import time
import subprocess

import skill_receipt_native as native
import skill_baseline_evidence as evidence
from skill_receipt_plan import Projection, check_subject, identity, source
from skill_receipt_run import resource_issues
from skill_receipt_store import Journal


def state(journal):
    with journal.connection() as db:
        report=journal.status(db)
        report['resource_issues']=resource_issues(journal,db,report)
    return report


def blocked(report,reason,**extra):
    return {**{k:report[k] for k in ('run_id','source_version','input_fingerprint','head','pending','resource_issues')},
            'debts':report['active_or_unsettled'],'status':'blocked','reason':reason,**extra}


def decision(journal,report,projection):
    api,root=journal.api,journal.root
    if journal.version!=source(api,root,journal.manifest['names'],projection.policy):
        api.fail('receipt-release-subject-changed')
    selected=set(journal.manifest['members'])
    catalog=set(projection.instances)
    full=journal.manifest['all_members']
    gaps=sorted(catalog-selected) if full else []
    removed=sorted(selected-catalog)
    issues=report['resource_issues']
    if full and set(journal.manifest['names'])!=set(projection.names):
        issues.append({'cause':'registered-consumer-set-changed'})
    for oid,member in journal.manifest['members'].items():
        if oid not in removed and not projection.membership_matches(oid,member):
            issues.append({'instance':oid,'cause':'required-consumer-contract-changed'})
    if report['pending'] or report['active_or_unsettled'] or issues or gaps or removed:
        return blocked(report,'receipt-current-coverage-or-resources-incomplete',catalog_added=gaps,catalog_removed=removed)
    # Publication checks every required proof, including failed and superseded
    # attempts. Use one physical verification for all of its logical receipts.
    observed={}
    for attempt in report['attempts']:
        if attempt['state']=='unstarted':
            native.verify_unstarted(journal,attempt)
            continue
        loss=attempt['native_outcome']=='evidence-missing' or 'evidence_loss' in attempt['detail']
        if loss:
            verified=native.verify(journal,attempt['id'],attempt['proof'],evidence_loss=True,
                                   allow_restored='evidence_loss' in attempt['detail'])
        else:
            verified=native.verify(journal,attempt['id'],attempt['proof'])
        if (verified['end']!=attempt['end_bank'] or verified['prior']!=attempt['prior']
                or verified['end']['spent']-verified['prior']['spent']!=attempt['cost']):
            api.fail('receipt-release-native-cost-changed')
        observed[attempt['id']]=verified
    proofs={}
    runtime_keys={name:set() for name in journal.manifest['names']}
    source_candidates={}
    for gid,group in journal.manifest['groups'].items():
        consumers=[report['members'][oid] for oid in group['members']]
        if any(m['accepted_pass'] or m['waiver'] for m in consumers):
            projection.current_group(journal.manifest,gid,allow_missing=not any(m['accepted_pass'] for m in consumers))
    for oid,member in sorted(report['members'].items()):
        if not member['required']:
            continue
        for item in member['history']:
            proof=observed[item['attempt']]
            if (oid not in proof['members'] or item['outcome']!=proof['outcome']
                    or item['id']!='receipt-'+identity(api,[journal.id,item['attempt'],oid])):
                api.fail('receipt-release-logical-history-mismatch')
        if member['review']:
            journal.protection(member['review'])
        if member['accepted_pass']:
            gid=member['group']
            last=member['history'][-1]
            if observed[last['attempt']]['outcome']!='passed':
                api.fail('receipt-release-passing-evidence-required')
            original=observed[last['attempt']]['candidate']
            if original['sha256'] not in source_candidates:
                from skill_baseline_evidence import read_candidate
                source_candidates[original['sha256']]=read_candidate(api,root,original)
            sample=source_candidates[original['sha256']]
            name=member['consumer']
            runtime_keys[name].add(runtime_key(api,sample,name))
            proofs[oid]={'kind':'passed','receipt':last['id'],'attempt':last['attempt']}
        else:
            grant=member['waiver']
            if not grant:
                api.fail('receipt-release-uncovered-instance')
            event=next(e for e in report['events'] if e['request']==grant['request'])
            if not report['waiver_policy'] or event['actor']!=report['creator'] or event['instance']!=oid:
                api.fail('receipt-release-invalid-waiver')
            proofs[oid]={'kind':'waiver','request':event['request'],'target':event['target'],'actor':event['actor'],
                         'reason':event['reason'],'time':event['time'],'prior_state':event['original']['state']}
    return {'schema':'toolchain.current-run-admission.v1','status':'admitted-with-waivers' if report['waived'] else 'all-tested',
            'scope':'full' if full else 'targeted','head':report['head'],'run_id':journal.id,
            'source_version':journal.version,'input_fingerprint':journal.fingerprint,'proofs':proofs,
            'actual_passes':len(report['passes']),'waived':len(report['waived']),'required':report['required'],
            'tested_runtime':{name:sorted(keys) for name,keys in runtime_keys.items()},
            'physical_attempts_verified':len(observed),'settled_native_seconds':report['settled_native_seconds']}


def runtime_key(api,candidate,name):
    return identity(api,[api.runtime_identity(name,candidate['skills'][name]),
                         candidate['runtime_environment'],candidate['tool_versions']])


def _certificate(journal,reference):
    api,root=journal.api,journal.root
    path=api.path(root,reference['path'])
    expected=journal.directory/'certificates'/(reference['sha256']+'.json')
    if path!=expected:
        api.fail('receipt-release-certificate-corrupt')
    return native.continuation._read(api,root,reference)


def measured_decision(journal,report,stage,measurements,projection=None,candidate=None):
    before=sum(journal.verification_counts().values())
    start=time.perf_counter()
    try:
        with evidence.retained_candidate_views():
            result=decision(journal,report,projection or Projection(journal.api,journal.root))
            if candidate is not None:
                check_subject(journal,evidence.read_candidate(journal.api,journal.root,candidate))
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as error:
        result=blocked(report,str(error))
    measurements.append({'stage':stage,'head':result['head'],
                         'seconds':time.perf_counter()-start,
                         'native_deep_reads':sum(journal.verification_counts().values())-before})
    return result


def publish(journal):
    api,root=journal.api,journal.root
    measurements=[]
    for _ in range(3):
        report=state(journal)
        projection=Projection(api,root)
        certificate=measured_decision(journal,report,'certificate',measurements,projection)
        if certificate['status']=='blocked':
            with journal.connection() as db:
                if db.execute('SELECT head FROM run').fetchone()[0]!=report['head']:
                    continue
            return {**certificate,'verification':measurements}
        with journal.connection() as db:
            existing=db.execute('SELECT reference FROM certificate WHERE head=?',(certificate['head'],)).fetchone()
        if existing:
            previous=_certificate(journal,json.loads(existing[0]))
            if {k:v for k,v in previous.items() if k!='candidate'}!=certificate:
                api.fail('receipt-head-certificate-facts-changed')
            certificate['candidate']=previous['candidate']
        else:
            sample=projection.snapshot(journal.manifest['names'])
            check_subject(journal,sample)
            certificate['candidate']=native.store_candidate(journal,sample)
        raw=api.wire(certificate)+b'\n'
        digest=api.digest(raw)
        file=journal.directory/'certificates'/(digest+'.json')
        ref={'path':file.relative_to(root).as_posix(),'sha256':digest}
        with journal.connection(write=True) as db:
            if db.execute('SELECT head FROM run').fetchone()[0]!=certificate['head']:
                continue
            existing=db.execute('SELECT reference FROM certificate WHERE head=?',(certificate['head'],)).fetchone()
            if existing and json.loads(existing[0])!=ref:
                continue
            if not file.exists():
                api.atomic_bytes(file,raw)
            if _certificate(journal,ref)!=certificate:
                api.fail('receipt-release-certificate-write')
            db.execute('INSERT OR IGNORE INTO certificate VALUES(?,?)',(certificate['head'],json.dumps(ref)))
        if certificate['scope']=='targeted':
            return {**certificate,'reference':ref,'activation':'targeted-only','verification':measurements}
        activation=measured_decision(journal,state(journal),'activation',measurements)
        if activation!={k:v for k,v in certificate.items() if k!='candidate'}:
            continue
        with api.publication_lock(root),journal.connection(write=True) as db:
            if db.execute('SELECT head FROM run').fetchone()[0]!=certificate['head']:
                continue
            # Other resource and source owners may move without changing the
            # journal. Recheck them under the same lock as the official pointer.
            if resource_issues(journal,db,report):
                continue
            pointer=api.current(root) or {'schema':api.SCHEMA,'platforms':{}}
            pointer.setdefault('receipt_runs',{})[api.platform_key()]={'run_id':journal.id,'certificate':ref}
            destination=api.path(root,api.STORE+'/current.json',exists=False)
            api.atomic(destination,pointer,replace=destination.exists())
            return {**certificate,'reference':ref,'activation':'current','verification':measurements}
    api.fail('receipt-publication-head-or-current-inputs-changed')


def read(journal,expected=None):
    measurements=[]
    for _ in range(3):
        report=state(journal)
        head=report['head']
        with journal.connection() as db:
            row=db.execute('SELECT reference FROM certificate WHERE head=?',(head,)).fetchone()
        if not row:
            return blocked(report,'receipt-current-head-has-no-valid-certificate')
        reference=json.loads(row[0])
        if expected is not None and reference!=expected:
            return blocked(report,'receipt-current-certificate-stale')
        cert=_certificate(journal,reference)
        result=measured_decision(journal,report,'read',measurements,candidate=cert['candidate'])
        present=state(journal)
        if present['head']!=head:
            continue
        if present['resource_issues']:
            return blocked(present,'receipt-current-resources-unresolved')
        if result['status']=='blocked':
            return {**result,'verification':measurements}
        if result!={k:v for k,v in cert.items() if k!='candidate'}:
            return blocked(report,'receipt-current-evidence-no-longer-admissible')
        return {**cert,'reference':reference,'verification':measurements}
    return blocked(state(journal),'receipt-current-head-changed-during-read')


def approved(api, root, name, binding):
    journal=Journal(api,root,binding['run_id'])
    cert=read(journal,binding['certificate'])
    if cert['status']=='blocked':
        api.fail(cert['reason'])
    if cert['scope']!='full' or name not in journal.manifest['names']:
        api.fail('receipt-runtime-full-membership-required')
    from skill_baseline_evidence import read_candidate
    candidate=read_candidate(api,root,cert['candidate'])
    owned=candidate['skills'][name]
    if api.skill_identity(name,owned)!=api.fingerprint(root,name):
        api.fail('receipt-runtime-skill-changed')
    return {'candidate_skill':owned,'platform':api.platform_key(),'tool_versions':candidate['tool_versions'],
            'runtime_environment':candidate['runtime_environment'],'receipt_status':cert['status'],
            'receipt_runtime_matches':cert['tested_runtime'][name]==[runtime_key(api,candidate,name)],
            'receipt_exceptions':[oid for oid,p in cert['proofs'].items() if p['kind']=='waiver'
                                  and journal.manifest['members'][oid]['consumer']==name]}
