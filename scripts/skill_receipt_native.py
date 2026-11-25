"""ADR-0041/0062. The current-run adapter to the released native collector and budget."""
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import stat
import sys
import time

import skill_baseline_continuation as continuation
import skill_baseline_evidence as evidence
from skill_receipt_plan import InputWatch, Projection, check_subject, identity, input_identity, watch_description
from skill_receipt_store import ACTIVE, fence


def locations(journal, aid):
    return journal.directory/'operations'/aid, journal.directory/'attempts'/aid


def owner_fact(journal, aid, gid, *, parallel=None):
    group = journal.manifest['groups'][gid]
    return {'run': journal.id, 'attempt': aid, 'group': gid, 'parallel': group['parallel'] and parallel is not False,
            'keys': sorted({group['selector'].split('::',1)[0], *group['resource_keys']})}


def held_fact(journal,aid,gid):
    work,_=locations(journal,aid)
    file=work/'resource-owner.json'
    if not file.exists():
        return owner_fact(journal,aid,gid)
    fact=journal.api.read_json(file)
    expected=owner_fact(journal,aid,gid,parallel=fact['parallel'])
    if fact!=expected:
        journal.api.fail('receipt-retained-resource-binding')
    return expected


def registry(journal, fact, action):
    """Cross-process/cross-run arbitration only inspects currently held resources."""
    api = journal.api
    base = api.path(journal.root, 'logs/receipt-active-resources', exists=False)
    location = base/(fact['attempt']+'.json')
    with fence(base/'registry.lock', wait=15):
        if location.exists() and api.read_json(location) != fact:
            api.fail('receipt-resource-owner-mismatch')
        if action=='release':
            location.unlink(missing_ok=True)
            return True
        if action=='owned':
            return location.exists()
        for path in base.glob('*.json'):
            actual = api.read_json(path)
            if actual==fact:
                continue
            if not fact['parallel'] or not actual['parallel'] or set(fact['keys']) & set(actual['keys']):
                return False
        if not location.exists():
            api.atomic(location, fact)
        return True


def store_candidate(journal, enrolled):
    api = journal.api
    raw = api.wire(enrolled) + b'\n'
    digest = api.digest(raw)
    path = journal.directory/'inputs'/(digest+'.json')
    # Same-run immutable source material may serve concurrent independent workers.
    with fence(journal.directory/'inputs'/'candidate.lock', wait=20):
        if not path.exists():
            api.atomic_bytes(path, raw)
        elif path.stat().st_size!=len(raw) or continuation.file_sha256(api,path)!=digest:
            api.fail('receipt-run-candidate-conflict')
    return {'receipt_run': journal.id, 'path': path.relative_to(journal.root).as_posix(),
            'sha256': digest, 'candidate_sha256': identity(api, enrolled)}


def _binding(journal, aid, group, enrolled, executor):
    api, root = journal.api, journal.root
    gid, selector = group['group_id'], group['selector']
    profile = group['row']['environment_profile']
    key = journal.bank_key(gid)
    binding = {'schema': evidence.ATTEMPT, 'run_id': journal.id, 'attempt_id': aid,
        'receipt_run': {'source_version': journal.version,'input_fingerprint': journal.fingerprint},
        'receipt_group_id': gid,
        'executor':executor,
        'candidate_sha256': identity(api,enrolled), 'coverage_request_id': journal.fingerprint,
        'execution_recipe': evidence.EXECUTION_RECIPE, 'pytest_configuration': group['input_contract']['pytest_configuration'],
        'producer_root': str(root),'executable': sys.executable,'selectors':[selector],
        'budget_keys':[key], 'budget_selectors':{key:[selector]}, 'selector_cases':{selector:group['input_contract']['cases']},
        'group_contract_sha256': identity(api,{gid:group}), 'execution_profile':profile}
    env = evidence.native_environment(api,root,profile,os.environ)
    binding['startup_environment'] = {k:env.get(k) for k in evidence.STARTUP_ENVIRONMENT}
    return binding


def _close_channel(journal, channel_dir, broker=None):
    api = journal.api
    context = api.read_json(channel_dir/'test-channel.json')
    if broker is not None and broker.thread.is_alive():
        api.fail('receipt-channel-thread-still-active')
    from skill_baseline_recovery import _closed_channel
    with _closed_channel(api,context['address']) as observation:
        proof = {'runner_pid':context['runner_pid'], 'context':continuation._reference(api,journal.root,
                 channel_dir/'test-channel.json'), 'socket':observation,'checked_by_pid':os.getpid()}
        if not (channel_dir/'closed.json').exists():
            api.atomic(channel_dir/'closed.json',proof)


def launch(journal, aid, group, enrolled, candidate, executor):
    api, root = journal.api, journal.root
    work, output = locations(journal, aid)
    gid = group['group_id']
    check_subject(journal,enrolled)
    broad=journal.manifest['groups'][gid].get('broad_candidate')
    if broad and (len(group['members'])!=1 or candidate['candidate_sha256']!=broad):
        api.fail('receipt-fresh-broad-candidate-mismatch')
    binding = _binding(journal,aid,group,enrolled,executor)
    api.atomic(work/'prepared.json', {'schema':'toolchain.receipt-preparation.v1','groups':{gid:group},
               'origin_candidate':candidate, 'binding':dict(binding)})
    journal.phase(aid,'reserved','launching')
    channel_dir = work/'channel'
    channel_dir.mkdir()
    repository_scoped = group['row']['isolation'].get('fixture_location') == 'repository'
    native_error=None
    with continuation.owned_native_scratch(api, root, output, binding, repository_scoped=repository_scoped) as scratch:
        api.atomic(work/'dispatch-guard.json',{'run':journal.id,'attempt':aid,'group':gid,
                   'owner':binding.get('owned_scratch'),'spawn_boundary':'spawn-intent.json'})
        broker = api.TestChannel(root,channel_dir,enrolled,candidate_path=api.path(root,candidate['path']))
        broker.scratch = scratch
        with broker as channel:
            try:
                api.run_unit(root,[group['selector']],output,channel,journal.bank_key(gid),frozen=binding)
            except (OSError, ValueError, KeyError, TypeError) as error:
                # A genuine native assertion also returns here. Keep the error
                # outside the scratch-cleanup decision and classify its real facts.
                api.atomic(work/'native-error.json',{'type':type(error).__name__, 'message':str(error)})
                native_error=error
            finally:
                cleanup_started=time.perf_counter()
        _close_channel(journal,channel_dir,broker)
    api.atomic(work/'controller-cleanup.json',{'attempt':aid,'seconds':time.perf_counter()-cleanup_started})
    if native_error and not (output/'exit.json').exists():
        raise native_error
    journal.phase(aid,'launching','returned')


def _owner(journal, aid, request):
    binding=request['frozen']
    if (request['run_id'] != aid or binding['run_id']!=journal.id or binding['attempt_id']!=aid
            or binding.get('receipt_run') != {'source_version':journal.version,'input_fingerprint':journal.fingerprint}):
        journal.api.fail('receipt-native-run-binding')
    return binding


def assemble(journal, aid):
    api,root=journal.api,journal.root
    work,output=locations(journal,aid)
    result=output/'attempt.json'
    if result.exists():
        return continuation._reference(api,root,result)
    request=api.read_json(output/'request.json')
    binding=_owner(journal,aid,request)
    prepared=api.read_json(work/'prepared.json')
    if {k:v for k,v in binding.items() if k!='owned_scratch'}!=prepared['binding']:
        api.fail('receipt-durable-dispatch-binding')
    groups=prepared['groups']
    gid,group=next(iter(groups.items()))
    report=api.read_json(output/'case-report.json') if (output/'case-report.json').exists() else {}
    exit_=api.read_json(output/'exit.json')
    # End-of-execution applicability is a durable observation. If a controller
    # died before this check, a later read cannot establish its prior contents.
    stability=work/'end-inputs.json'
    end=api.read_json(stability) if stability.exists() else None
    stable=(_end_matches(journal,aid,gid,end)
            and not (output/'end-observation-error.json').exists())
    cleanup=api.read_json(output/'scratch-cleanup.json')
    if cleanup.get('state')!='removed' and not (output/'scratch-cleanup-retry.json').is_file():
        api.fail('receipt-owned-scratch-cleanup-pending:'+str(cleanup.get('error',cleanup['state'])))
    references={n:continuation._reference(api,root,output/n) for n in (
        *continuation.ARTIFACTS,'resources.json','supervision.json','process.json','scratch-owner.json','scratch-cleanup.json',
        'pytest.ini','end-observation-error.json','scratch-cleanup-retry.json') if (output/n).is_file()}
    for name, file in (('channel-context.json',work/'channel/test-channel.json'),
                       ('channel-close.json',work/'channel/closed.json')):
        references[name]=continuation._reference(api,root,file)
    if stability.exists():
        references['end-inputs.json']=continuation._reference(api,root,stability)
    if (work/'controller-cleanup.json').is_file():
        references['controller-cleanup.json']=continuation._reference(api,root,work/'controller-cleanup.json')
    value={'schema':evidence.ATTEMPT,'binding':binding,'nonce':request['nonce'],'groups':groups,
           'budget_keys':{gid:journal.bank_key(gid)},'origin_candidate':prepared['origin_candidate'],
           'artifacts':references,'inputs_stable':stable,'group_inputs_stable':{gid:stable},
           'projections':{gid:evidence.project(api,report,exit_,group['selector'],group['input_contract']['cases'])}}
    api.atomic(result,value)
    return continuation._reference(api,root,result)


def report_absent(journal, aid):
    _, output = locations(journal, aid)
    file = journal.api.path(journal.root, (output/'case-report.json').relative_to(journal.root).as_posix(), exists=False)
    try:
        mode = file.lstat().st_mode
    except FileNotFoundError:
        return True
    if not stat.S_ISREG(mode):
        journal.api.fail('receipt-case-report-not-regular')
    return False


def verify(journal, aid, reference, *, retain_watch=False, evidence_loss=False, allow_restored=False):
    api,root=journal.api,journal.root
    work,output=locations(journal,aid)
    if reference.get('path')!=(output/'attempt.json').relative_to(root).as_posix():
        api.fail('receipt-foreign-attempt-path')
    journal.record_verification(aid)
    missing = evidence_loss and report_absent(journal, aid)
    if evidence_loss and not missing and not allow_restored:
        api.fail('receipt-case-report-present')
    value=(evidence._verify_original_attempt(api,root,reference,absent_receipt_report=True)
           if missing else evidence.verify_attempt(api,root,reference))
    binding=value['binding']
    if len(value['groups'])!=1:
        api.fail('receipt-native-physical-group')
    gid,group=next(iter(value['groups'].items()))
    with journal.connection() as db:
        reservation=journal.attempt(aid,db)
    frozen=journal.manifest['groups'][gid]
    origin=evidence.read_candidate(api,root,value['origin_candidate'])
    check_subject(journal,origin)
    if (not group['input_contract']['complete'] and
            (len(group['members'])!=1 or binding['candidate_sha256']!=frozen.get('broad_candidate'))):
        api.fail('receipt-fresh-broad-candidate-mismatch')
    producer=Path(binding['producer_root'])
    key=journal.bank_key(gid)
    if (binding.get('run_id')!=journal.id or binding.get('attempt_id')!=aid
            or binding.get('receipt_run')!={'source_version':journal.version,'input_fingerprint':journal.fingerprint}
            or reservation['gid']!=gid or group['selector']!=frozen['selector']
            or group['members']!=json.loads(reservation['members']) or not set(group['members'])<=set(frozen['members'])
            or value['origin_candidate'].get('receipt_run')!=journal.id or binding['budget_keys']!=[key]
            or input_identity(api,group['input_contract'])!=frozen['signature']):
        api.fail('receipt-native-frozen-scope')
    refs=value['artifacts']
    special={'channel-context.json':work/'channel/test-channel.json','channel-close.json':work/'channel/closed.json',
             'end-inputs.json':work/'end-inputs.json','controller-cleanup.json':work/'controller-cleanup.json'}
    for name,ref in refs.items():
        if ref['path']!=special.get(name,output/name).relative_to(root).as_posix():
            api.fail('receipt-artifact-owner-directory')
    required={'request.json','argv.json','exit.json','supervision.json','process.json','resources.json','stdout.log',
              'budget-start.json','budget-end.json','scratch-owner.json','scratch-cleanup.json',
              'channel-context.json','channel-close.json'}
    if not required<=refs.keys():
        api.fail('receipt-native-mandatory-facts-missing')
    read=lambda name:api.read_json(api.path(root,refs[name]['path']))
    request,exit_,start,end=(read(n) for n in ('request.json','exit.json','budget-start.json','budget-end.json'))
    _owner(journal,aid,request)
    active=start['active_attempt']
    prior=start['prior']
    acquired=request['lease_acquisitions']['leases']
    if (active['nonce']!=request['nonce'] or active['out']!=output.relative_to(root).as_posix()
            or active['reserved_seconds']!=1800-prior['spent'] or prior!=json.loads(reservation['prior'])
            or len(acquired)!=1 or acquired[0]['budget_key']!=key or Path(acquired[0]['output'])!=producer/output.relative_to(root)
            or not math.isfinite(end['spent']) or end['spent']<prior['spent']
            or end['failures']-prior['failures'] not in (0,1)):
        api.fail('receipt-native-reservation-or-budget')
    charge=exit_.get('native_charge')
    if charge!={'bank_key':key,'prior':prior,'spent':end['spent']}:
        api.fail('receipt-native-observed-charge-mismatch')
    proc,supervision,scratch=read('process.json'),read('supervision.json'),read('scratch-cleanup.json')
    first_cleanup=scratch
    if 'scratch-cleanup-retry.json' in refs:
        retry=read('scratch-cleanup-retry.json')
        if (scratch.get('state') not in ('retained','retained-cleanup-refused') or
                scratch.get('owned_scratch')!=binding['owned_scratch'] or retry.get('original')!=refs['scratch-cleanup.json']):
            api.fail('receipt-scratch-retry-owner')
        scratch={k:v for k,v in retry.items() if k!='original'}
    if 'terminal' in supervision and supervision['terminal'].get('resources')!=read('resources.json'):
        api.fail('receipt-supervisor-resource-mismatch')
    context,closed=read('channel-context.json'),read('channel-close.json')
    if (exit_['cleanup']!='confirmed' or exit_['reader_complete'] is not True or supervision['os']!='nt'
            or not all(supervision.get(k) is True for k in ('job_drained','job_handle_closed','reader_complete'))
            or supervision['pid']!=proc['pid'] or scratch!={'owned_scratch':binding['owned_scratch'],'state':'removed'}
            or closed['context']!=refs['channel-context.json'] or closed['runner_pid']!=context['runner_pid']
            or context['runner_pid']!=acquired[0]['pid'] or context['candidate_sha256']!=binding['candidate_sha256']
            or context['candidate_path']!=value['origin_candidate']['path']
            or closed['socket']!={'state':'exclusive-bind-confirmed','address':context['address']}):
        api.fail('receipt-native-job-channel-or-scratch-cleanup')
    projection=value['projections'][gid]
    outcome=projection['evidence_state']
    cause='native-assertion' if outcome=='failed' else ''
    report=read('case-report.json') if 'case-report.json' in refs and not missing else {}
    collection_errors=[]
    if report:
        selected=report.get('selected',[])
        events=report.get('events',[])
        phases=[(p.get('node_id'),p.get('phase')) for p in events]
        errors=report.get('errors',[])
        if (isinstance(errors,list) and exit_['exit_code']==2 and all(
                isinstance(e,str) and e.startswith('collection-error:') and e.split(':',1)[1] for e in errors)):
            collection_errors=errors
        if (report.get('schema')!='toolchain.skill-baseline-case-report.v1' or report.get('complete') is not True
                or report.get('stage')!='baseline-regression' or report.get('exit_code')!=exit_['exit_code']
                or not isinstance(selected,list) or len(selected)!=len(set(selected)) or len(phases)!=len(set(phases))
                or set(selected)!=set(report.get('collected',{})) or errors!=collection_errors
                or any(n not in selected or p not in ('setup','call','teardown') for n,p in phases)):
            api.fail('receipt-returned-case-report-unauthenticated')
    elif exit_.get('timeout') is None and not missing:
        api.fail('receipt-due-case-report-missing')
    interrupted=confirmed_interruption(exit_,key)
    terminal=supervisor_exit(journal,aid,supervision,request,proc,prior)
    if terminal is not None and terminal!=exit_:
        api.fail('receipt-supervisor-terminal-exit-mismatch')
    end_input=None
    if 'end-inputs.json' in refs:
        end_input=read('end-inputs.json')
        if (end_input.get('run'),end_input.get('attempt'),end_input.get('group'))!=(journal.id,aid,gid):
            api.fail('receipt-end-observation-owner')
    elif not interrupted and terminal is None:
        api.fail('receipt-end-observation-owner')
    matched=_end_matches(journal,aid,gid,end_input)
    error=read('end-observation-error.json') if 'end-observation-error.json' in refs else None
    if (error and error.get('attempt')!=aid or value['inputs_stable']!=(matched and not error)
            or value['group_inputs_stable']!={gid:value['inputs_stable']}):
        api.fail('receipt-end-observation-binding')
    if exit_['timeout']:
        outcome,cause='interrupted',exit_['timeout']
    elif outcome=='incomplete':
        failed=[p for p in projection['phases'] if p['outcome']=='failed']
        outcome='execution-error'
        cause=('pytest-collection' if collection_errors else
               'pytest-'+failed[0]['phase'] if failed else 'pytest-exit-'+str(exit_['exit_code']))
    if not value['inputs_stable'] and not interrupted:
        missing=end_input is None or end_input.get('state')=='unavailable' or error
        outcome,cause='inadmissible','end-input-observation-unavailable' if missing else 'member-inputs-changed-during-execution'
    if outcome=='passed':
        api.validate_report(report,request['nonce'])
        if exit_['exit_code']!=0 or end['failures']!=prior['failures'] or end['spent']>=1800 or 'junit.xml' not in refs:
            api.fail('receipt-pass-native-exit-or-budget')
    if evidence_loss:
        # Account for native work exactly once. An absent case report cannot
        # establish any case outcome, even if pytest returned zero.
        if (terminal is None or exit_['exit_code']!=0 or exit_.get('timeout') is not None
                or end['spent']<=prior['spent'] or acquired[0]['pid']!=reservation['pid']
                or not (work/'resource-owner.json').is_file()):
            api.fail('receipt-loss-native-owner-or-cost-unconfirmed')
        held_fact(journal,aid,gid)
        outcome,cause='evidence-missing','case-report-missing'
    watch={}
    cleanup_time=None
    if 'controller-cleanup.json' in refs:
        timing=read('controller-cleanup.json')
        if timing['attempt']!=aid or not math.isfinite(timing['seconds']) or timing['seconds']<0:
            api.fail('receipt-cleanup-timing-owner')
        cleanup_time=timing['seconds']
    if retain_watch and outcome=='passed':
        description=watch_description(api,group['input_contract'])
        if description is not None:
            stamp=InputWatch(api,root).signature(description)
            if stamp is not None and stamp==end_input.get('verified_watch_stamp'):
                watch={'input_watch':description,'input_stamp':stamp}
    return {'run_id':journal.id,'source_version':journal.version,'input_fingerprint':journal.fingerprint,
            'attempt_id':aid,'group_id':gid,'bank_key':key,'prior':prior,'end':end,'reference':reference,
            'members':group['members'],'candidate':value['origin_candidate'],'outcome':outcome,'detail':{'cause':cause,'exit':exit_,
            'executor':binding.get('executor'),
            'phases':{p:sum(e['phase']==p for e in projection['phases']) for p in ('setup','call','teardown')},
            'nodes':len(projection['nodes']),'supervision':supervision,'channel_closed':closed['socket'],
            'collection_errors':collection_errors,'end_input_error':error,'native_evidence_state':projection['evidence_state'],
            'channel_and_scratch_cleanup_seconds':cleanup_time,
            'scratch':scratch['state'],'initial_scratch_cleanup':first_cleanup['state'],
            'report_bytes':(output/'case-report.json').stat().st_size if report else 0},
            **watch}


def unstarted(journal, row):
    """Called only while holding the same per-attempt dispatch fence."""
    api=journal.api
    aid=row['id']
    work,output=locations(journal,aid)
    if (row['state']!='reserved' or output.exists() or (work/'channel').exists()
            or journal.bank(row['bank'])!=json.loads(row['prior']) or journal.lease(row['bank']).exists()):
        api.fail('receipt-zero-dispatch-not-established')
    fact=held_fact(journal,aid,row['gid'])
    registry(journal,fact,'release')
    proof={'attempt':aid,'fence':'exclusive','state':'reserved','dispatch_count':0,
           'native_delta':0,'prior':json.loads(row['prior']),'resources':'clear'}
    file=work/'zero-dispatch.json'
    if not file.exists():
        api.atomic(file,proof)
    if api.read_json(file)!=proof:
        api.fail('receipt-zero-dispatch-facts-changed')
    with journal.connection(write=True) as db:
        detail={'zero_dispatch':continuation._reference(api,journal.root,file)}
        if db.execute("UPDATE attempt SET state='unstarted',diagnostic='verified-zero-dispatch',detail=? "
                      "WHERE id=? AND state='reserved'",(json.dumps(detail),aid)).rowcount!=1:
            api.fail('receipt-attempt-phase-conflict')
        journal.touch(db)


def verify_unstarted(journal,row):
    api=journal.api
    work,output=locations(journal,row['id'])
    file=work/'zero-dispatch.json'
    expected={'attempt':row['id'],'fence':'exclusive','state':'reserved','dispatch_count':0,
              'native_delta':0,'prior':row['prior'],'resources':'clear'}
    if row['detail'].get('prelaunch'):
        guard=api.read_json(work/'dispatch-guard.json')
        if (guard.get('run'),guard.get('attempt'),guard.get('group'),guard.get('spawn_boundary'))!=(
                journal.id,row['id'],row['gid'],'spawn-intent.json'):
            api.fail('receipt-prelaunch-guard-mismatch')
        expected.update(state='prelaunch',guard=continuation._reference(api,journal.root,work/'dispatch-guard.json'),
                        channel=continuation._reference(api,journal.root,work/'channel/closed.json'))
        no_native=not any((output/name).exists() for name in ('spawn-intent.json','process.json','supervision.json','exit.json'))
    else:
        no_native=not output.exists() and not (work/'channel').exists()
    if (row['detail'].get('zero_dispatch')!=continuation._reference(api,journal.root,file)
            or api.read_json(file)!=expected or not no_native
            or row['cost']!=0 or row['end_bank'] is not None or row['proof'] is not None):
        api.fail('receipt-release-invalid-zero-dispatch')


def remove_owned_scratch(journal,owned,out):
    api,root=journal.api,journal.root
    binding={'producer_root':str(root),'owned_scratch':owned}
    owner=evidence.native_scratch(binding,out).parent
    if (owner.parent.resolve() not in {(root/'logs/.native-scratch').resolve(),Path(os.environ['TEMP']).resolve()}
            or not owner.name.startswith('sb-')):
        api.fail('receipt-recovery-scratch-owner')
    if owner.exists():
        api._cleanup_metadata(owner)
        if api.read_json(owner/'owner.json')!=owned:
            api.fail('receipt-recovery-scratch-changed')
        api._remove_owned_scratch_tree(owner,owner)


def clear_prelaunch(journal,row):
    api,root=journal.api,journal.root
    work,out=locations(journal,row['id'])
    guard_file=work/'dispatch-guard.json'
    guard=api.read_json(guard_file)
    if ((guard.get('run'),guard.get('attempt'),guard.get('group'),guard.get('spawn_boundary'))!=
            (journal.id,row['id'],row['gid'],'spawn-intent.json') or
            any((out/name).exists() for name in ('spawn-intent.json','process.json','supervision.json','exit.json','attempt.json'))):
        api.fail('receipt-prelaunch-guard-mismatch')
    from skill_baseline_recovery import _stopped
    prior=json.loads(row['prior'])
    with _stopped(api,row['pid']):
        channel=work/'channel'
        if api.read_json(channel/'test-channel.json')['runner_pid']!=row['pid']:
            api.fail('receipt-prelaunch-channel-owner')
        _close_channel(journal,channel)
        bank=journal.bank(row['bank'])
        lease=journal.lease(row['bank'])
        if bank!=prior or lease.exists():
            request=api.read_json(out/'request.json')
            _owner(journal,row['id'],request)
            acquisitions=request['lease_acquisitions']['leases']
            if (len(acquisitions)!=1 or acquisitions[0]['pid']!=row['pid'] or
                    acquisitions[0]['budget_key']!=row['bank'] or Path(acquisitions[0]['output'])!=out
                    or lease.exists() and api.read_json(lease)!=acquisitions[0]):
                api.fail('receipt-prelaunch-lease-owner')
            if bank!=prior:
                start=api.read_json(out/'budget-start.json')
                if (start['prior']!=prior or start['active_attempt']['nonce']!=request['nonce']
                        or start['active_attempt']['out']!=out.relative_to(root).as_posix()
                        or bank!={**prior,'active_attempt':start['active_attempt']}):
                    api.fail('receipt-prelaunch-bank-owner')
                api.atomic(continuation._bank_path(api,root,row['bank']),prior,replace=True)
            if lease.exists():
                lease.unlink()
        remove_owned_scratch(journal,guard['owner'],out)
        registry(journal,held_fact(journal,row['id'],row['gid']),'release')
    proof={'attempt':row['id'],'fence':'exclusive','state':'prelaunch','dispatch_count':0,'native_delta':0,
           'prior':prior,'resources':'clear','guard':continuation._reference(api,root,guard_file),
           'channel':continuation._reference(api,root,channel/'closed.json')}
    file=work/'zero-dispatch.json'
    if not file.exists():
        api.atomic(file,proof)
    if api.read_json(file)!=proof:
        api.fail('receipt-zero-dispatch-facts-changed')
    with journal.connection(write=True) as db:
        detail={**json.loads(row['detail']),'prelaunch':True,'zero_dispatch':continuation._reference(api,root,file)}
        db.execute("UPDATE attempt SET state='unstarted',detail=? WHERE id=?",(json.dumps(detail),row['id']))
        journal.touch(db)


def observe_end(api, root, binding):
    from skill_receipt_store import Journal
    journal=Journal(api,root,binding['run_id'])
    aid,gid=binding['attempt_id'],binding['receipt_group_id']
    group=journal.manifest['groups'][gid]
    work,_=locations(journal,aid)
    facts={'run':journal.id,'attempt':aid,'group':gid}
    try:
        projection=Projection(api,root)
        initial=api.read_json(work/'prepared.json')['groups'][gid]['input_contract']
        description=watch_description(api,initial)
        before=InputWatch(api,root).signature(description)
        current=projection.contract(projection.rows[group['selector']])
        facts['signature']=input_identity(api,current)
        if group.get('broad_candidate'):
            facts['broad_candidate']=identity(api,projection.snapshot(journal.manifest['names']))
        if before is not None:
            after=InputWatch(api,root).signature(description)
            if after==before:
                facts['verified_watch_stamp']=before
            elif after is not None:
                facts['changed_during_observation']=True
    except (OSError,ValueError,KeyError,ImportError) as error:
        # The child already returned. Preserve its exit and measured charge
        # even when the end-of-run dependency observation is unavailable.
        facts.update(state='unavailable',error=str(error),error_type=type(error).__name__)
    api.atomic(work/'end-inputs.json',facts)


def _end_matches(journal,aid,gid,facts):
    group=journal.manifest['groups'][gid]
    return bool(facts and not facts.get('changed_during_observation') and
            (facts.get('run'),facts.get('attempt'),facts.get('group'),facts.get('signature'),
            facts.get('broad_candidate'))==(journal.id,aid,gid,group['signature'],group.get('broad_candidate')))


def stopped(journal, pid):
    from skill_baseline_recovery import _stopped
    try:
        with _stopped(journal.api,pid):
            return True
    except (OSError, ValueError):
        return False


def confirmed_interruption(exit_,key):
    charge=exit_.get('native_charge')
    return (isinstance(charge,dict)
            and exit_.get('timeout') in {'controller-cancelled','insufficient-disk-during-unit','unit-idle','unit-total'}
            and exit_.get('cleanup')=='confirmed' and exit_.get('reader_complete') is True
            and type(exit_.get('exit_code')) is int and charge.get('bank_key')==key
            and isinstance(charge.get('spent'),(int,float)) and math.isfinite(charge['spent']))


def supervisor_exit(journal,aid,supervision,request,process,prior):
    if 'terminal' not in supervision:
        return None
    terminal=supervision['terminal']
    binding=_owner(journal,aid,request)
    if (not isinstance(terminal,dict) or
            (terminal.get('run'),terminal.get('attempt'),terminal.get('nonce'),supervision['pid'])!=
            (journal.id,aid,request['nonce'],process['pid']) or not isinstance(terminal.get('exit'),dict)):
        journal.api.fail('receipt-supervisor-terminal-binding')
    observed=terminal['exit']
    charge=observed.get('native_charge')
    spent=charge.get('spent') if isinstance(charge,dict) else None
    if (type(observed.get('exit_code')) is not int or observed.get('cleanup')!='confirmed'
            or observed.get('reader_complete') is not True or not all(
                supervision.get(k) is True for k in ('job_drained','job_handle_closed','reader_complete'))
            or type(spent) not in (int,float) or not math.isfinite(spent) or spent<prior['spent']
            or charge.get('prior')!=prior or binding['budget_keys']!=[charge.get('bank_key')]):
        journal.api.fail('receipt-supervisor-terminal-charge-or-cleanup')
    return observed


def recover(journal, row):
    """Only a proven unstarted record or actual ended native work can advance."""
    api,root=journal.api,journal.root
    aid=row['id']
    work,output=locations(journal,aid)
    try:
        with fence(work/'dispatch.lock'):
            with journal.connection() as db:
                row=journal.attempt(aid,db)
            if row['state'] not in ACTIVE:
                registry(journal,held_fact(journal,aid,row['gid']),'release')
                return 'already-settled'
            due=row['state']=='returned' or (output/'exit.json').exists()
            if row['state']=='debt' and (work/'end-inputs.json').exists():
                due=True
            try:
                if row['state']=='reserved':
                    unstarted(journal,row)
                    return 'verified-unstarted'
                if (work/'dispatch-guard.json').exists() and not (output/'spawn-intent.json').exists():
                    clear_prelaunch(journal,row)
                    return 'verified-unstarted'
                exit_file=output/'exit.json'
                witnessed=None
                if (output/'supervision.json').is_file():
                    supervision=api.read_json(output/'supervision.json')
                    if 'terminal' in supervision:
                        due=True
                        witnessed=supervisor_exit(journal,aid,supervision,api.read_json(output/'request.json'),
                                                  api.read_json(output/'process.json'),json.loads(row['prior']))
                        if not exit_file.exists():
                            # Copy the original facts. No current process exit
                            # code, clock or estimated cost is substituted.
                            api.atomic(exit_file,witnessed)
                        elif api.read_json(exit_file)!=witnessed:
                            api.fail('receipt-supervisor-terminal-exit-mismatch')
                        resources=output/'resources.json'
                        actual=supervision['terminal'].get('resources')
                        if not isinstance(actual,dict) or not actual:
                            api.fail('receipt-supervisor-resources-unobserved')
                        if not resources.exists():
                            api.atomic(resources,actual)
                        elif api.read_json(resources)!=actual:
                            api.fail('receipt-supervisor-resource-mismatch')
                interrupted=exit_file.exists() and confirmed_interruption(api.read_json(exit_file),row['bank'])
                if not (work/'end-inputs.json').exists() and not interrupted and witnessed is None:
                    api.fail('receipt-execution-end-unobserved')
                recover_cleanup(journal,row)
                loss = (witnessed is not None and witnessed['exit_code']==0 and witnessed.get('timeout') is None
                        and report_absent(journal,aid))
                if loss and (not (output/'budget-end.json').is_file()
                        or not registry(journal,held_fact(journal,aid,row['gid']),'owned')):
                    api.fail('receipt-loss-native-owner-or-cost-unconfirmed')
                repair_settlement(journal,row,evidence_loss=loss)
                reference=assemble(journal,aid)
                verified=verify(journal,aid,reference,evidence_loss=loss)
                journal.settle(aid,verified)
                registry(journal,held_fact(journal,aid,row['gid']),'release')
                if verified['outcome']=='evidence-missing':
                    return 'settled-evidence-missing'
                if verified['outcome']=='inadmissible':
                    return 'settled-inadmissible'
                return 'settled-interruption' if interrupted else 'settled-original'
            except (OSError,ValueError,KeyError,TypeError) as error:
                if not due and time.time()>=row['deadline'] and stopped(journal,row['pid']):
                    proc=output/'process.json'
                    due=proc.exists() and stopped(journal,api.read_json(proc)['pid'])
                journal.debt(aid,str(error),due=due)
                return 'due-unverified' if due else 'owner-or-execution-unknown'
    except BlockingIOError:
        return 'active-owner'


def recover_cleanup(journal,row):
    """Finish outstanding private cleanup against this supervisor's actual observations."""
    api,root=journal.api,journal.root
    aid=row['id']
    work,out=locations(journal,aid)
    channel=work/'channel'
    file=out/'scratch-cleanup.json'
    previous=api.read_json(file) if file.exists() else None
    if ((channel/'closed.json').exists() and previous and
            (previous.get('state')=='removed' or (out/'scratch-cleanup-retry.json').exists())):
        return
    request=api.read_json(out/'request.json')
    binding=_owner(journal,aid,request)
    supervision=api.read_json(out/'supervision.json')
    exit_=api.read_json(out/'exit.json')
    if (not all(supervision.get(k) is True for k in ('job_drained','job_handle_closed','reader_complete'))
            or exit_['cleanup']!='confirmed' or not exit_['reader_complete']
            or supervision['pid']!=api.read_json(out/'process.json')['pid']):
        api.fail('receipt-recovery-job-or-pipe-unconfirmed')
    from skill_baseline_recovery import _stopped
    with _stopped(api,row['pid']),_stopped(api,supervision['pid']):
        if api.read_json(channel/'test-channel.json')['runner_pid']!=row['pid']:
            api.fail('receipt-recovery-channel-owner')
        _close_channel(journal,channel)
        if previous and previous.get('state')=='removed':
            return
        owned=binding['owned_scratch']
        if (owned!=api.read_json(out/'scratch-owner.json') or previous and (
                previous.get('owned_scratch')!=owned or previous.get('state') not in ('retained','retained-cleanup-refused'))):
            api.fail('receipt-recovery-scratch-owner')
        remove_owned_scratch(journal,owned,out)
        record={'owned_scratch':owned,'state':'removed'}
        if previous:
            record['original']=continuation._reference(api,root,file)
            file=out/'scratch-cleanup-retry.json'
        api.atomic(file,record)


def repair_settlement(journal,row,*,evidence_loss=False):
    """Finish only the exact measured native end/start pair after a dead owner."""
    api,root=journal.api,journal.root
    aid=row['id']
    work,output=locations(journal,aid)
    key=row['bank']
    bank=journal.bank(key)
    lease=journal.lease(key)
    if 'active_attempt' not in bank and not lease.exists():
        return
    from skill_baseline_recovery import _stopped, _closed_channel
    request=api.read_json(output/'request.json')
    _owner(journal,aid,request)
    start=api.read_json(output/'budget-start.json')
    end_file=output/'budget-end.json'
    if end_file.exists():
        end=api.read_json(end_file)
    else:
        exit_=api.read_json(output/'exit.json')
        charge=exit_.get('native_charge')
        if (not charge or charge.get('bank_key')!=key or charge.get('prior')!=start['prior']
                or not math.isfinite(charge['spent']) or charge['spent']<start['prior']['spent']):
            api.fail('receipt-recovery-no-observed-native-charge')
        report=api.read_json(output/'case-report.json') if (output/'case-report.json').exists() else {}
        selector=request['frozen']['selectors'][0]
        result=evidence.project(api,report,exit_,selector,request['frozen']['selector_cases'][selector])
        end={'spent':charge['spent'],'failures':start['prior']['failures']+int(result['evidence_state']!='passed')}
    active={**start['prior'],'active_attempt':start['active_attempt']}
    if (bank not in (active,end) or start['prior']!=json.loads(row['prior'])
            or start['active_attempt']['nonce']!=request['nonce']
            or start['active_attempt']['out']!=output.relative_to(root).as_posix()):
        api.fail('receipt-recovery-bank-owner')
    with ExitStack() as stack:
        stack.enter_context(_stopped(api,row['pid']))
        stack.enter_context(_stopped(api,api.read_json(output/'process.json')['pid']))
        stack.enter_context(_closed_channel(api,api.read_json(work/'channel/test-channel.json')['address']))
        acquired=request['lease_acquisitions']['leases']
        if lease.exists() and (len(acquired)!=1 or api.read_json(lease)!=acquired[0]):
            api.fail('receipt-recovery-lease-owner')
        if not end_file.exists():
            api.atomic(end_file,end)
        # Authenticate actual reported phases, drain, cleanup and native ends
        # before either bank replacement or releasing this exact original lease.
        reference=assemble(journal,aid)
        verify(journal,aid,reference,evidence_loss=evidence_loss)
        if bank!=end:
            api.atomic(continuation._bank_path(api,root,key),end,replace=True)
        if lease.exists():
            lease.unlink()
