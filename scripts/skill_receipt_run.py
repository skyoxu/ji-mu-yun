"""ADR-0041/0062. Public current-run plan, execution, controls and readback."""
import json
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import time

from skill_receipt_plan import InputWatch, Projection, check_subject, provenance, source
from skill_receipt_store import ACTIVE, AREA, Journal, directory, fence, slot_id
import skill_receipt_native as native


def arguments(parser):
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--new-run',metavar='ID',help='Create an independent receipt run with this unique ID.')
    mode.add_argument('--resume-current',action='store_true',help='Resolve exactly one compatible current receipt run.')
    mode.add_argument('--resume-run',metavar='ID',help='Bind this exact existing receipt run.')
    parser.add_argument('--receipt-action',choices=['preview','create','execute','status','recover','pause','continue',
        'cancel','skip','waive','revoke','review','publish','read'])
    parser.add_argument('--all-members',action='store_true',help='Explicit full catalog scope at creation.')
    parser.add_argument('--instance',action='append',default=[],help='Exact catalog consumer obligation ID.')
    parser.add_argument('--expect-version',help='Expected tested subject source version.')
    parser.add_argument('--expect-fingerprint',help='Expected immutable full-run input fingerprint.')
    parser.add_argument('--allow-waivers',action='store_true',help='Enable creator-authorized, per-consumer waivers at creation.')
    parser.add_argument('--exception-target',help='One exact instance, receipt ID or run-bound expected slot.')
    parser.add_argument('--request-id',help='Operator request idempotency key.')
    parser.add_argument('--reason',help='Reason for this operator decision.')
    parser.add_argument('--revoke-request',help='The exact earlier waiver or skip request to revoke.')
    parser.add_argument('--review-file',help='Review with prefix, impact and protected evidence under repository logs.')


def selected(args):
    return any((args.new_run,args.resume_current,args.resume_run,args.receipt_action,args.instance,args.all_members,
                args.allow_waivers,args.expect_version,args.expect_fingerprint,args.exception_target,args.request_id,
                args.reason,args.revoke_request,args.review_file))


def group_scope(journal,targets,instances):
    members=journal.manifest['members']
    selected=set(instances)
    if selected-members.keys():
        journal.api.fail('receipt-instance-outside-run')
    for selector in targets:
        found={oid for oid,m in members.items() if m['selector']==selector}
        if not found:
            journal.api.fail('receipt-selector-outside-run')
        selected.update(found)
    return selected or set(members)


def resolve(api,root,projection,args):
    if args.resume_run:
        journal=Journal(api,root,args.resume_run)
        names=journal.manifest['names']
        if (args.skill!='all' and args.skill not in names or journal.version!=source(api,root,names,projection.policy)
                or args.expect_version and journal.version!=args.expect_version
                or args.expect_fingerprint and journal.fingerprint!=args.expect_fingerprint):
            api.fail('receipt-run-source-version-or-fingerprint-mismatch')
        return journal
    if not args.resume_current:
        api.fail('receipt-explicit-mode-required')
    base=api.path(root,AREA,exists=False)
    compatible,other=[],[]
    subjects={}
    for folder in sorted(base.glob('*')):
        if not folder.is_dir():
            continue
        # An unfinished creation is a distinct visible diagnostic. Never guess
        # current when there is an unreadable possibly compatible candidate.
        try:
            item=Journal(api,root,folder.name)
        except (ValueError,OSError,sqlite3.Error) as error:
            api.fail('receipt-current-unreadable:'+folder.name+':'+str(error))
        names=tuple(item.manifest['names'])
        if names not in subjects:
            subjects[names]=source(api,root,names,projection.policy)
        if (item.version==subjects[names] and (args.skill=='all' or args.skill in names)
                and (not args.expect_version or args.expect_version==item.version)
                and (not args.expect_fingerprint or args.expect_fingerprint==item.fingerprint)):
            compatible.append(item)
        else:
            other.append(item.id)
    # Compare materially different inputs for identical membership. Two IDs
    # frozen at the same applicable inputs remain an actual ambiguity.
    by_scope={}
    for item in compatible:
        key=(tuple(item.manifest['names']),tuple(sorted(item.manifest['members'])),item.manifest['all_members'])
        by_scope.setdefault(key,[]).append(item)
    for variants in by_scope.values():
        if len({item.fingerprint for item in variants})<=1:
            continue
        for item in variants:
            try:
                for gid in item.manifest['groups']:
                    projection.current_group(item.manifest,gid,allow_missing=True)
            except (ValueError,OSError,KeyError,subprocess.SubprocessError):
                compatible.remove(item)
                other.append(item.id)
    if len(compatible)!=1:
        api.fail('receipt-current-needs-one-compatible-run:'+json.dumps(
                 {'compatible':[j.id for j in compatible],'incompatible':other}))
    return compatible[0]


def status(journal):
    start=time.monotonic()
    before=sum(journal.verification_counts().values())
    with journal.connection() as db:
        report=journal.status(db)
        # Always check present bank heads and current leases. Historical native
        # artifact traversal belongs to settlement and formal admission.
        report['resource_issues']=resource_issues(journal,db,report)
    return {**report,'status':'observed','read_seconds':time.monotonic()-start,
            'old_evidence_deep_reads':sum(journal.verification_counts().values())-before,
            'journal':journal.file.relative_to(journal.root).as_posix()}


def resource_issues(journal,db,report):
    issues=[]
    starts=[]
    for row in report['attempts']:
        observed=row['detail'].get('supervision')
        if row['native_outcome']=='passed' and 'evidence_loss' not in row['detail']:
            try:
                if native.report_absent(journal,row['id']):
                    issues.append({'group':row['gid'],'attempt':row['id'],'cause':'retained-case-report-missing'})
            except (OSError,ValueError) as error:
                issues.append({'group':row['gid'],'attempt':row['id'],'cause':'unreadable-retained-case-report','detail':str(error)})
        if row['state'] in ACTIVE:
            _,output=native.locations(journal,row['id'])
            try:
                proc=journal.api.read_json(output/'process.json')
                observed=proc if proc.get('schema')=='toolchain.native-process-start.v1' and proc.get('state')=='started' else None
            except FileNotFoundError:
                pass
            except (OSError,ValueError,KeyError,TypeError) as error:
                issues.append({'group':row['gid'],'cause':'unreadable-process-observation','detail':str(error)})
        if observed and type(observed.get('pid')) is int and observed['pid']>0:
            starts.append({'attempt':row['id'],'pid':observed['pid']})
    report['observed_process_starts']=starts
    report['physical_executions']=len(starts)
    for gid in journal.manifest['groups']:
        key=journal.bank_key(gid)
        active=[r for r in report['attempts'] if r['gid']==gid and r['state'] in ACTIVE]
        try:
            if not active and (journal.bank(key)!=journal.expected_bank(db,gid) or journal.lease(key).exists()):
                issues.append({'group':gid,'cause':'unexpected-current-bank-or-lease'})
        except (ValueError,OSError,KeyError,TypeError) as error:
            issues.append({'group':gid,'cause':'unreadable-current-bank-or-lease','detail':str(error)})
    folder=journal.api.path(journal.root,'logs/receipt-active-resources',exists=False)
    for file in folder.glob('*.json'):
        try:
            marker=journal.api.read_json(file)
        except FileNotFoundError:
            continue
        if marker['run']==journal.id:
            issues.append({'group':marker['group'],'cause':'current-resource-owner','attempt':marker['attempt']})
    return issues


def recover(journal):
    with journal.connection() as db:
        rows=[dict(row) for row in db.execute("SELECT * FROM attempt WHERE state IN ('reserved','launching','returned','debt')")]
    results={}
    for row in rows:
        try:
            results[row['id']]=native.recover(journal,row)
        except (ValueError,OSError,KeyError,TypeError) as error:
            results[row['id']]='owner-or-execution-unknown:'+str(error)
    # A controller can die after committing a verified settlement but before
    # retiring its public resource marker. Inspect only present owner markers.
    base=journal.api.path(journal.root,'logs/receipt-active-resources',exists=False)
    for file in base.glob('*.json'):
        try:
            fact=journal.api.read_json(file)
        except FileNotFoundError:
            continue
        if fact['run']!=journal.id:
            continue
        try:
            with journal.connection() as db:
                row=journal.attempt(fact['attempt'],db)
            if row['state'] in ('settled','unstarted'):
                native.registry(journal,native.held_fact(journal,row['id'],row['gid']),'release')
        except (ValueError,OSError,KeyError,TypeError) as error:
            results[fact['attempt']]='resource-marker-refused:'+str(error)
    return results


def dispatch(journal,requested,workers):
    from skill_baseline_scheduler import execute
    from skill_regression_modes import require_ready
    api,root=journal.api,journal.root
    start=time.monotonic()
    before_reads=journal.verification_counts()
    with journal.connection() as db:
        previously_settled={r[0] for r in db.execute('SELECT id FROM attempt WHERE proof IS NOT NULL')}
    recovered=recover(journal)
    prior=status(journal)
    groups=journal.manifest['groups']
    resource_blocked={issue['group'] for issue in prior['resource_issues']}
    losses=[]
    attempts={row['id']:row for row in prior['attempts']}
    for issue in prior['resource_issues']:
        if issue['cause']!='retained-case-report-missing':
            continue
        row=attempts[issue['attempt']]
        try:
            if native.report_absent(journal,row['id']):
                verified=native.verify(journal,row['id'],row['proof'],evidence_loss=True)
                journal.record_report_loss(verified)
                losses.append({**issue,'state':'evidence-missing'})
        except (OSError,ValueError,KeyError,TypeError) as error:
            losses.append({**issue,'state':'unverified','reason':str(error)})
    changed=[]
    deep_input_checks=0
    watch=InputWatch(api,root)
    live=Projection(api,root)
    with journal.connection() as db:
        previous_watches={r['gid']:r for r in db.execute('SELECT * FROM input_watch')}
    for gid,group in groups.items():
        selected=[prior['members'][oid] for oid in group['members'] if oid in requested]
        if not any(m['accepted_pass'] or m['waiver'] for m in selected):
            continue
        cached=previous_watches.get(gid)
        try:
            description=json.loads(cached['description']) if cached else None
            observed=watch.signature(description)
            if not cached or observed!=cached['stamp']:
                deep_input_checks+=1
                live.current_group(journal.manifest,gid,allow_missing=not any(m['accepted_pass'] for m in selected))
                if cached and observed is not None and InputWatch(api,root).signature(description)==observed:
                    with journal.connection(write=True) as db:
                        # A hint changes only when the same group, journal head
                        # and previous observation survived the authoritative check.
                        db.execute('UPDATE input_watch SET stamp=? WHERE gid=? AND stamp=? AND description=? '
                                   'AND (SELECT head FROM run)=?',
                                   (observed,gid,cached['stamp'],cached['description'],prior['head']))
        except (OSError,ValueError,KeyError,TypeError,ImportError,subprocess.SubprocessError) as error:
            changed.append({'group':gid,'cause':str(error),'members':group['members']})
            resource_blocked.add(gid)
    jobs=[]
    for gid,group in groups.items():
        members=sorted(oid for oid in group['members'] if oid in requested and prior['members'][oid]['dispatchable'])
        if members and prior['control']=='running' and gid not in resource_blocked:
            jobs.append({'target':group['selector'],'budget_key':journal.bank_key(gid),
                         'resource_keys':[group['selector'].split('::',1)[0],*group['resource_keys']],
                         'unit':gid,'order':len(jobs),'members':members,
                         'generation':sum(r['gid']==gid for r in prior['attempts'])})
    enrolled=candidate=executor=None
    if jobs:
        api._test_runner_preflight(root)
        enrolled=live.snapshot(journal.manifest['names'])
        check_subject(journal,enrolled)
        candidate=native.store_candidate(journal,enrolled)
        executor=provenance(api,root)
    preparation=time.monotonic()-start
    diagnostics=[]
    def worker(job,slot):
        gid=job['unit']
        t=time.monotonic()
        try:
            projection=Projection(api,root)
            group=projection.current_group(journal.manifest,gid,enrolled=enrolled)
            require_ready(api,root,journal.manifest['names'],[group['selector']])
            aid=secrets.token_hex(16)
            work,_=native.locations(journal,aid)
            with fence(work/'dispatch.lock'):
                members=journal.reserve(aid,gid,job['members'],generation=job['generation'])
                if not members:
                    return {'group':gid,'state':'already-claimed-or-controlled'}
                fact=native.owner_fact(journal,aid,gid,parallel=projection.parallel(group['row']))
                api.atomic(work/'resource-owner.json',fact)
                if not native.registry(journal,fact,'acquire'):
                    with journal.connection() as db:
                        row=journal.attempt(aid,db)
                    native.unstarted(journal,row)
                    return {'group':gid,'state':'conflicting-resource-held'}
                group={**group,'members':members,
                       'execution_contexts':{oid:group['execution_contexts'][oid] for oid in members}}
                ready=time.monotonic()
                try:
                    native.launch(journal,aid,group,enrolled,candidate,executor)
                    assembly_start=time.monotonic()
                    reference=native.assemble(journal,aid)
                    verify_start=time.monotonic()
                    verified=native.verify(journal,aid,reference,retain_watch=True)
                    write_start=time.monotonic()
                    journal.settle(aid,verified)
                    submitted=time.monotonic()
                    native.registry(journal,fact,'release')
                    return {'group':gid,'attempt':aid,'state':verified['outcome'],
                            'prepare_seconds':ready-t,'settlement_seconds':write_start-assembly_start,
                            'assembly_seconds':verify_start-assembly_start,'verification_seconds':write_start-verify_start,
                            'write_seconds':submitted-write_start,'release_seconds':time.monotonic()-submitted,
                            **verified['detail']}
                except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,subprocess.SubprocessError) as error:
                    primary=str(error)
                    if (work/'native-error.json').is_file():
                        primary=api.read_json(work/'native-error.json')['message']
                    with journal.connection() as db:
                        row=journal.attempt(aid,db)
                    if row['state']=='reserved':
                        try:
                            native.unstarted(journal,row)
                        except (OSError,ValueError,KeyError,TypeError):
                            journal.debt(aid,primary,due=False)
                    elif row['state'] in ACTIVE:
                        _,output=native.locations(journal,aid)
                        journal.debt(aid,primary,due=row['state']=='returned' or (output/'exit.json').exists())
                    raise
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,ImportError,subprocess.SubprocessError) as error:
            result={'group':gid,'state':'blocked','reason':str(error),'error_type':type(error).__name__,'stage':'prepare-or-settle'}
            if hasattr(error,'preflight'):
                result['preflight']=error.preflight
            return result
    parallel={g['selector'] for g in groups.values() if g['parallel'] and g['selector'] in live.rows
              and live.parallel(live.rows[g['selector']])}
    # Reservation rechecks control under its write transaction. Do not pass
    # cancellation to the older scheduler: paused runs drain existing owners.
    schedule=execute(jobs,worker,lambda job,result:diagnostics.append(result),workers=workers,parallel_targets=parallel)
    report=status(journal)
    checks={aid:n-before_reads.get(aid,0) for aid,n in journal.verification_counts().items()}
    complete=not (report['pending'] or report['active_or_unsettled'] or report['resource_issues'] or changed or losses)
    return {**report,'status':'scope-complete' if complete else 'partial','recovery':recovered,'groups_observed':diagnostics,
            'changed_inputs':changed,'evidence_losses':losses,'retained_groups_input_rechecks':deep_input_checks,
            'new_evidence_deep_reads':sum(n for aid,n in checks.items() if aid not in previously_settled),
            'old_evidence_deep_reads':sum(n for aid,n in checks.items() if aid in previously_settled),
            'prepare_seconds':preparation,'wall_seconds':time.monotonic()-start,'scheduler':schedule}


def handle(api,root,args):
    from skill_regression_modes import git_state
    if Path.cwd().resolve()!=root:
        api.fail('receipt-entry-requires-repository-root')
    if args.action not in ('orchestrate-run','admit','check'):
        api.fail('receipt-options-require-orchestrate-run-or-release')
    legacy={'action','skill','target','workers','new_run','resume_current','resume_run','receipt_action','all_members',
            'instance','expect_version','expect_fingerprint','allow_waivers','exception_target','request_id','reason',
            'revoke_request','review_file'}
    if any(value for key,value in vars(args).items() if key not in legacy):
        api.fail('receipt-legacy-options-conflict')
    git_state(api,root)
    t=time.monotonic()
    projection=Projection(api,root)
    names=projection.names if args.skill=='all' else [args.skill]
    action=args.receipt_action or {'admit':'publish','check':'read'}.get(args.action,'execute')
    if args.action in ('admit','check') and action!={'admit':'publish','check':'read'}[args.action]:
        api.fail('receipt-release-action-mismatch')
    event=action in ('skip','waive','revoke','review')
    if (not event and any((args.exception_target,args.reason,args.request_id,args.review_file,args.revoke_request))
            or args.review_file and action!='review' or args.revoke_request and action!='revoke'
            or event and (not args.exception_target or not args.reason or not args.request_id)
            or action=='review' and not args.review_file or action=='revoke' and not args.revoke_request
            or args.workers and action!='execute'):
        api.fail('receipt-action-option-mismatch')
    if action in ('pause','cancel','continue','recover','publish','read') and (args.target or args.instance or args.skill!='all'):
        api.fail('receipt-run-wide-action-cannot-narrow-scope')
    if action in ('publish','read'):
        from skill_admission_release import selected_reader
        selected_reader()
    if args.new_run:
        directory(api,root,args.new_run)
        if action not in ('preview','create','execute'):
            api.fail('receipt-new-run-action')
        manifest=projection.manifest(names,args.target or [],args.instance,args.all_members)
        if (args.expect_version and args.expect_version!=manifest['source_version']
                or args.expect_fingerprint and args.expect_fingerprint!=manifest['input_fingerprint']):
            api.fail('receipt-creation-identity-mismatch')
        if action=='preview':
            from skill_regression_modes import inspect
            selectors=sorted({g['selector'] for g in manifest['groups'].values()})
            try:
                preflight=inspect(api,root,names,selectors)
            except subprocess.SubprocessError:
                issues=[]
                for selector in selectors:
                    try:
                        issues.extend(inspect(api,root,names,[selector])['issues'])
                    except subprocess.SubprocessError as error:
                        issues.append({'selector':selector,'cause':'launch-probe-failed','detail':str(error)})
                preflight={'status':'blocked','issues':issues,'selectors':selectors}
            slots={oid:slot_id(api,args.new_run,manifest['source_version'],oid) for oid in manifest['members']}
            return {**manifest,'run_id':args.new_run,'status':'planned','slots':slots,'preflight':preflight,
                    'prepare_seconds':time.monotonic()-t}
        journal=Journal.create(api,root,args.new_run,manifest,provenance(api,root),args.allow_waivers)
    else:
        if args.allow_waivers or args.all_members or action=='create':
            api.fail('receipt-creation-only-option')
        journal=resolve(api,root,projection,args)
    requested=group_scope(journal,args.target or [],args.instance)
    if args.skill!='all':
        requested={oid for oid in requested if journal.manifest['members'][oid]['consumer']==args.skill}
        if not requested or set(args.instance)-requested:
            api.fail('receipt-scope-consumer-mismatch')
    if action in ('status','create','preview'):
        report=status(journal)
        for oid,member in journal.manifest['members'].items():
            if not member['required'] and not projection.membership_matches(oid,member):
                api.fail('receipt-incidental-catalog-membership-changed:'+oid)
        return {**report,'prepare_seconds':time.monotonic()-t,'selected_instances':sorted(requested)}
    if action=='execute':
        result=dispatch(journal,requested,args.workers or 3)
        result['total_prepare_seconds']=time.monotonic()-t-result.get('wall_seconds',0)+result.get('prepare_seconds',0)
        return result
    if action=='recover':
        observed=recover(journal)
        return {**status(journal),'recovery':observed}
    if action in ('skip','waive','revoke','review'):
        if not args.resume_run or not args.expect_version or not args.exception_target:
            api.fail('receipt-exception-needs-named-run-version-and-exact-target')
        data={}
        if action=='revoke':
            data['grant']=args.revoke_request
        if action=='review':
            file=api.path(root,args.review_file)
            if not file.is_relative_to(root/'logs'):
                api.fail('receipt-review-under-logs-required')
            data=api.read_json(file)
        journal.event(action,args.request_id,args.exception_target,args.reason,data=data,scope=requested)
    elif action in ('pause','cancel','continue'):
        with journal.connection(write=True) as db:
            value=db.execute('SELECT control FROM run').fetchone()[0]
            due=db.execute("SELECT 1 FROM attempt WHERE state='debt' AND json_extract(detail,'$.receipt_due')=1").fetchone()
            if value=='cancelled' and action!='cancel' or action=='continue' and due:
                api.fail('receipt-control-unresolved-or-cancelled')
            choice={'pause':'paused','continue':'running','cancel':'cancelled'}[action]
            if choice!=value:
                db.execute('UPDATE run SET control=?',(choice,))
                journal.touch(db)
    elif action in ('publish','read'):
        from skill_receipt_release import publish, read
        return publish(journal) if action=='publish' else read(journal)
    return status(journal)
