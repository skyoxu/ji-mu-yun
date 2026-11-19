"""ADR-0041/0058: quarantine hard interruptions; never manufacture test exits.

Only the existing sealed Windows recipe is supported. Its unnamed, private,
non-inheritable kill-on-close Job is assigned before candidate execution. A
proven dead owner closes that sole Job handle. The collector and broker must
also be stopped. Original reservations, leases and results remain untouched.
"""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import ctypes
import os
import socket

SCHEMA = 'toolchain.skill-regression-interruption-recovery.v1'
CLAIM = 'toolchain.skill-regression-interruption-successor.v1'
CONTROL_FILES = ('scripts/skill_baseline_continuation.py',
                 'scripts/sc/skill_replay_runtime.py',
                 'scripts/sc/skill_replay_windows_job.py')


def _root(api, location):
    file = Path(location).absolute()
    if file != file.resolve():api.fail('regression-recovery-canonical-path-required')
    # ADR-0041: derive argv geometry from canonical OS spelling, not caller case.
    file = file.resolve()
    for logs in file.parents:
        if logs.name == 'logs':
            root = logs.parent
            from skill_baseline_native_bridge import checked_root
            checked_root(api, root)
            checked = api.path(root, file.relative_to(root).as_posix())
            if checked != file:api.fail('regression-recovery-run-location')
            return root, file
    api.fail('regression-recovery-run-location')


def _ref(api, root, path):
    from skill_baseline_continuation import _reference
    return _reference(api, root, path)


def _read_ref(api, root, ref):
    path = api.path(root, ref['path'])
    if api.digest(api._cleanup_io_path(path, force=True).read_bytes()) != ref['sha256']:
        api.fail('regression-recovery-original-changed')


def _same(left, right):
    # A pinned terminated process may later become an absent PID. Both are
    # kernel-verified stopped observations; original identities stay exact.
    def stable(value):
        value = dict(value); proof = dict(value['resource_proof'])
        proof['processes'] = [row['pid'] for row in proof['processes']]
        value['resource_proof'] = proof
        return value
    return stable(left) == stable(right)


@contextmanager
def _stopped(api, identifier):
    """Pin a signaled identity, or require the kernel's no-such-process result."""
    if os.name != 'nt':api.fail('regression-recovery-windows-recipe-required')
    if type(identifier) is not int or identifier <= 0:
        api.fail('regression-recovery-process-identity')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.restype = ctypes.c_int
    handle = kernel.OpenProcess(0x100000 | 0x1000, False, identifier)
    if not handle:
        if ctypes.get_last_error() != 87:api.fail('regression-recovery-process-inspection-unknown')
        yield {'pid':identifier, 'state':'kernel-no-such-process'}
        return
    try:
        if kernel.WaitForSingleObject(handle, 0) != 0:
            api.fail('regression-recovery-process-still-active-or-unknown')
        yield {'pid':identifier, 'state':'pinned-terminated-process'}
    finally:
        if not kernel.CloseHandle(handle):raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def _closed_channel(api, address):
    if (not isinstance(address, list) or len(address) != 2 or address[0] != '127.0.0.1'
            or type(address[1]) is not int or not 0 < address[1] < 65536):
        api.fail('regression-recovery-channel-address')
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:probe.bind(tuple(address))
        except OSError:api.fail('regression-recovery-channel-still-active-or-unknown')
        yield {'address':address, 'state':'exclusive-bind-confirmed'}


def _context(api, location):
    from skill_baseline_continuation import regression_status
    import skill_baseline_evidence as evidence
    root, file = _root(api, location)
    state = regression_status(api, root, file.relative_to(root).as_posix())
    if state['state'] == 'terminal' and state.get('terminal_reason') != 'unknown':
        api.fail('regression-recovery-not-an-unknown-interruption')
    if state['plan'].get('execution_policy', {}).get('mode') not in {'clean','fresh-shared'}:
        api.fail('regression-recovery-fresh-execution-only')
    if not state.get('verification_cycle'):api.fail('regression-recovery-cycle-required')
    candidate = evidence.read_candidate(api, root, state['candidate_ref'])
    return root, file, state, candidate, _bound_controls(api, root, candidate)


def _bound_controls(api, root, candidate):
    # Reuse the native frozen runtime bindings, with no extra hash allowlist.
    # Comparing the actual owner implementation establishes the known Job
    # semantics; a caller's declaration of containment grants no authority.
    controls = {}
    for name in CONTROL_FILES:
        expected = {skill.get('runtime_fingerprint', {}).get('files', {}).get(name)
                    for skill in candidate['skills'].values()}
        original = api._cleanup_io_path(root/name, force=True).read_bytes()
        current = Path(__file__).resolve().parent.parent/name
        if expected != {api.digest(original)} or original != current.read_bytes():
            api.fail('regression-recovery-containment-binding-unknown')
        controls[name] = api.digest(original)
    return controls


def settled_discovery_lineage(api, root, selector, cycle, row, lease_path):
    """ADR-0041: verify a closed scope while retaining its interrupted owner's lease."""
    from skill_baseline_continuation import _read, _scope_overlaps, regression_status
    from skill_baseline_scheduler import LEASE, verify_native_leases
    from skill_baseline_evidence import verify_attempt

    lease = api.read_json(lease_path)
    if (lease.get('schema') != LEASE or lease_path.stem != lease.get('budget_key')
            or lease.get('owner_root') != str(root)):
        api.fail('regression-discovery-lease-binding')
    out = api.path(root, lease['output'])
    run_path = (out/'run.json').relative_to(root).as_posix()
    run = regression_status(api, root, run_path)
    origin = api.read_json(out/'run-origin.json')
    digest = run['candidate_ref']['candidate_sha256']
    owner = lease['pid']
    if (run['verification_cycle'] != cycle or origin['verification_cycle'] != cycle
            or origin['run_id'] != run['run_id'] or origin['candidate_sha256'] != digest
            or origin['coverage_request_id'] != run['plan']['coverage_request_id']
            or run['process_owner']['pid'] != owner):
        api.fail('regression-discovery-owner-binding')
    # The run-wide lease is a second, independently acquired owner record.
    coordinator = api.read_json(lease_path.parent/('run-'+run['run_id']+'.json'))
    if (coordinator.get('schema') != LEASE or coordinator.get('pid') != owner
            or coordinator.get('owner_root') != str(root) or coordinator.get('output') != lease['output']
            or coordinator.get('budget_key') != 'run-'+run['run_id']):
        api.fail('regression-discovery-owner-binding')
    history = _read(api, root, row['lineage'])
    registered = {entry['attempt_id']:entry['reference'] for entry in history['attempts']
                  if entry['state']=='passed' and entry['reference'] in run['attempts']}
    matched = {}
    with _stopped(api, owner) as process:
        if any(not path.with_name('request.json').is_file() for path in out.glob('*/process.json')):
            api.fail('regression-discovery-request-unavailable')
        for request_path in sorted(out.glob('*/request.json')):
            request = api.read_json(request_path)
            frozen = request['frozen']
            selectors = frozen['selectors']
            if (not isinstance(selectors,list) or not selectors
                    or any(not isinstance(s,str) or not s for s in selectors)):
                api.fail('regression-discovery-request-scope')
            if row['bank_key'] not in frozen['budget_keys'] and not any(_scope_overlaps(s,selector) for s in selectors):
                continue
            attempt_id = request_path.parent.name
            if attempt_id not in registered:
                api.fail('regression-discovery-related-attempt-unsettled')
            reference = registered[attempt_id]
            original = verify_attempt(api,root,reference)
            verify_native_leases(api,request,attempt_id)
            acquisitions = request.get('lease_acquisitions',{}).get('leases',[])
            owners = {lease['budget_key']:lease, coordinator['budget_key']:coordinator}
            if (root/reference['path'] != request_path.with_name('attempt.json')
                    or original['binding'] != frozen or frozen['attempt_id'] != attempt_id
                    or frozen['run_id'] != run['run_id'] or frozen.get('verification_cycle') != cycle
                    or frozen['candidate_sha256'] != digest or frozen['coverage_request_id'] != origin['coverage_request_id']
                    or any(a['budget_key'] in owners and a!=owners[a['budget_key']] for a in acquisitions)
                    or not any(a['budget_key']==row['bank_key'] and a['pid']==owner
                        and a['owner_root']==str(root) for a in acquisitions)):
                api.fail('regression-discovery-attempt-binding')
            exit_ = _read(api,root,original['artifacts']['exit.json'])
            if (exit_['exit_code'] != 0 or exit_['cleanup']!='confirmed'
                    or exit_['reader_complete'] is not True or exit_['timeout'] is not None):
                api.fail('regression-discovery-related-attempt-unsettled')
            matched[attempt_id]=reference
        if not matched or matched!=registered:
            api.fail('regression-discovery-related-attempt-unavailable')
        if api.read_json(lease_path) != lease:
            api.fail('regression-discovery-lease-changed')
    return {'path':lease_path.relative_to(root).as_posix(),'reason':'stopped-closed-discovery-scope-retained',
            'owner_run':run_path,'process':process,'originals':list(matched.values())}


def _inspect(api, root, file, state, candidate, controls, stack):
    import skill_baseline_evidence as evidence
    from skill_baseline_scheduler import verify_native_leases
    from skill_baseline_continuation import _scope_lease_key
    directory = file.parent
    origin = api.read_json(directory/'run-origin.json')
    if (origin.get('run_id') != state['run_id']
            or origin.get('candidate_sha256') != state['candidate_ref']['candidate_sha256']
            or origin.get('verification_cycle') != state['verification_cycle']):
        api.fail('regression-recovery-run-origin-binding')
    original = [_ref(api, root, file), state['candidate_ref'],
                _ref(api, root, directory/'run-origin.json')]
    owner = state['process_owner']['pid']
    processes = [stack.enter_context(_stopped(api, owner))]
    units = []; channels = []; banks = set(); selectors = set()
    for request_file in sorted(directory.glob('*/request.json')):
        unit = request_file.parent
        if (unit/'exit.json').exists():
            exit_ = api.read_json(unit/'exit.json')
            if exit_.get('cleanup') == 'confirmed' and exit_.get('reader_complete') is True:
                continue
        api.path(root, request_file.relative_to(root).as_posix())
        request = api.read_json(request_file); frozen = request['frozen']
        verify_native_leases(api, request, unit.name)
        acquisitions = request.get('lease_acquisitions', {}).get('leases', [])
        if not set(frozen['budget_keys']) <= {row['budget_key'] for row in acquisitions}:
            api.fail('regression-recovery-native-acquisitions-missing')
        for acquired in acquisitions:
            live = root/'logs/workflow-unit-budgets/skill-baseline/.leases'/(acquired['budget_key']+'.json')
            if api.read_json(live) != acquired or acquired['pid'] != owner:
                api.fail('regression-recovery-native-acquisition-changed')
        start = api.read_json(unit/'process.json')
        if (request.get('stage') != 'baseline-regression' or frozen.get('run_id') != state['run_id']
                or frozen.get('execution_recipe') != 'toolchain.pytest-execution-recipe.v2'
                or Path(frozen['producer_root']).resolve() != root
                or frozen.get('budget_owner') is not None
                or frozen.get('attempt_id') != unit.name
                or frozen['candidate_sha256'] != state['candidate_ref']['candidate_sha256']
                or frozen.get('verification_cycle') != state['verification_cycle']
                or start.get('schema') != 'toolchain.native-process-start.v1'
                or start.get('state') != 'started'):
            api.fail('regression-recovery-original-owner-binding')
        if api.read_json(unit/'argv.json') != evidence.native_argv(frozen, unit):
            api.fail('regression-recovery-original-command-binding')
        processes.append(stack.enter_context(_stopped(api, start['pid'])))
        owned = frozen.get('owned_scratch')
        if not owned:api.fail('regression-recovery-scratch-owner-missing')
        from skill_baseline_native_bridge import checked_root
        checked_root(api, Path(owned['owner_root']))
        scratch = evidence.native_scratch(frozen, unit)
        scratch_owner = Path(owned['owner_root'])/'owner.json'
        api._cleanup_metadata(scratch_owner)
        if (api.read_json(unit/'scratch-owner.json') != owned
                or api.read_json(scratch_owner) != owned or scratch != Path(owned['path'])):
            api.fail('regression-recovery-scratch-owner-binding')
        channel_file = directory/'channels'/unit.name/'test-channel.json'
        channel = api.read_json(channel_file)
        if channel.get('runner_pid') != owner or channel.get('candidate_sha256') != frozen['candidate_sha256']:
            api.fail('regression-recovery-channel-owner-binding')
        channels.append(stack.enter_context(_closed_channel(api, channel['address'])))
        charges = []
        for key in frozen['budget_keys']:
            if key in banks:api.fail('regression-recovery-duplicate-active-bank')
            banks.add(key)
            begin = api.read_json(unit/('budget-start.json' if key == frozen['budget_keys'][0] else 'budget-start-'+key+'.json'))
            bank = root/'logs/workflow-unit-budgets/skill-baseline'/(key+'.json')
            value = api.read_json(bank)
            active = begin['active_attempt']; prior = begin['prior']
            if (value != {**prior, 'active_attempt':active} or active['nonce'] != request['nonce']
                    or active['out'] != unit.relative_to(root).as_posix()
                    or active['reserved_seconds'] != 1800-prior['spent']
                    or not 0 <= prior['spent'] < 1800):
                api.fail('regression-recovery-reservation-binding')
            charges.append({'bank':_ref(api, root, bank), 'prior_settled_seconds':prior['spent'],
                'actual_interrupted_seconds':None, 'conservative_charge_seconds':active['reserved_seconds'],
                'conservative_total_seconds':1800, 'remaining_seconds':0,
                'historical_failures':prior['failures'], 'interrupted_observation_count':1})
        selectors.update(frozen['selectors'])
        artifacts = [_ref(api, root, p) for p in sorted(unit.iterdir()) if p.is_file()]
        original.extend([*artifacts, _ref(api, root, channel_file)])
        units.append({'unit':unit.name, 'state':'interrupted-incomplete',
            'test_exit':api.read_json(unit/'exit.json') if (unit/'exit.json').exists() else None,
            'raw_exit_present':(unit/'exit.json').exists(), 'normal_cleanup_confirmed':False,
            'scratch_owner':owned, 'scratch_owner_sha256':api.digest(scratch_owner.read_bytes()),
            'budget_charges':charges, 'raw_artifacts':artifacts})
    if not units:api.fail('regression-recovery-no-started-unknown-unit')
    leases = []
    for lease_file in sorted((root/'logs/workflow-unit-budgets/skill-baseline/.leases').glob('*.json')):
        lease = api.read_json(lease_file)
        if lease.get('pid') == owner and Path(lease.get('owner_root', '')).resolve() == root:
            leases.append({'reference':_ref(api, root, lease_file), 'acquisition':lease})
    required = {'run-'+state['run_id'], *banks,
                *(_scope_lease_key(api, selector) for selector in selectors)}
    required.update('lineage-'+state['verification_cycle']['id']+'-'+group['row']['target_id']
                    for group in state['plan']['physical_groups'].values() if group['selector'] in selectors)
    if not required <= {row['acquisition']['budget_key'] for row in leases}:
        api.fail('regression-recovery-owner-acquisitions-missing')
    original.extend(row['reference'] for row in leases)
    for row in units:original.extend(charge['bank'] for charge in row['budget_charges'])
    return {'schema':SCHEMA, 'run_id':state['run_id'], 'original_root':str(root),
        'original_run':_ref(api, root, file), 'status':'quarantined-interruption',
        'original_state_preserved':state['state'], 'result_state':'incomplete',
        'resource_proof':{'basis':'sealed-private-noninheritable-kill-on-close-job',
            'control_bindings':controls, 'processes':processes, 'channels':channels,
            'historical_job_handle_reopened':False, 'normal_drain_receipt_synthesized':False},
        'units':units, 'leases_retained':leases, 'original_references':original,
        'selectors':sorted(selectors), 'consumers':sorted(candidate['skills']),
        'original_cycle':state['verification_cycle']['id'],
        'followup':'one-explicit-isolated-clean-cycle-with-fresh-finite-banks',
        'original_reservations_cleared':False, 'tests_reusable':False, 'authorizes':[]}


def _recover_unstarted_supplement(api, root, file, state):
    """Archive coordinator-only leases after proving dispatch never began."""
    import re
    from skill_baseline_continuation import _exclusive, _owned_terminal_facts, _scope_lease_key, regression_status
    from skill_baseline_scheduler import LEASE, budget_lease

    import skill_baseline_evidence as evidence

    plan=state['plan']
    owner=state['process_owner']
    run_id=state['run_id']
    if (state['state']!='planned' or state['terminal_reason'] is not None or state['attempts']
            or owner['state']!='not-started' or owner['processes_started']!=0
            or not re.fullmatch(r'[0-9a-f]{48}',run_id)):
        api.fail('regression-recovery-supplement-dispatch-not-excluded')
    directory=file.parent
    expected={'run.json','run-origin.json','plan.json','launch-preflight.json'}
    if ({p.name for p in directory.iterdir()} != expected
            or _owned_terminal_facts(api,root,directory)['raw_requests']!=0):
        api.fail('regression-recovery-supplement-native-artifacts-present')
    origin=api.read_json(directory/'run-origin.json')
    cycle=state['verification_cycle']
    encoded_plan=api.wire(plan)+b'\n'
    with api._cleanup_io_path(directory/'plan.json',force=True).open('rb') as stream:
        published_plan=stream.read(len(encoded_plan)+1)
    if (origin['run_id']!=run_id or origin['verification_cycle']!=cycle
            or origin['candidate_sha256']!=state['candidate_ref']['candidate_sha256']
            or origin['coverage_request_id']!=plan['coverage_request_id']
            or api.digest(api.wire({k:v for k,v in plan.items() if k!='coverage_request_id'}))!=plan['coverage_request_id']
            or plan['execution_policy']['mode']!='reuse' or plan['consumers']!=['quick-dev','vdd']
            or published_plan!=encoded_plan):
        api.fail('regression-recovery-run-origin-binding')
    from skill_regression_orchestrator import _VDD_SUPPLEMENT_APPROVAL, _supplement_allowance
    supplement=plan['admission_supplement']
    parent=supplement['parent']
    producer=Path(parent['root']).resolve()
    if (supplement.get('budget_approval')!=_VDD_SUPPLEMENT_APPROVAL
            or producer==root or _supplement_allowance(api,producer,supplement)!=1200):
        api.fail('regression-recovery-supplement-approval-binding')
    parent_scope=producer/'logs/skill-regression-cycles'/parent['cycle']['id']/'admission-supplements'
    if (parent_scope/(parent['budget']['key']+'.json')).exists():
        api.fail('regression-recovery-supplement-already-dispatched')

    candidate=evidence.read_candidate(api,root,state['candidate_ref'])
    controls=_bound_controls(api,root,candidate)
    output=root/'logs/skill-regression-recoveries'/run_id
    archive=output/'unstarted-leases'
    receipt=output/'unstarted-recovery.json'
    leases=root/'logs/workflow-unit-budgets/skill-baseline/.leases'
    relative=directory.relative_to(root).as_posix()
    permitted={'run-'+run_id}
    permitted.update(_scope_lease_key(api,g['selector']) for g in plan['physical_groups'].values())
    permitted.update('lineage-'+cycle['id']+'-'+g['row']['target_id'] for g in plan['physical_groups'].values())
    with _stopped(api,owner['pid']) as stopped, budget_lease(api,root,'recover-'+run_id,relative):
        if (regression_status(api,root,file.relative_to(root).as_posix())!=state
                or {p.name for p in directory.iterdir()}!=expected
                or (parent_scope/(parent['budget']['key']+'.json')).exists()):
            api.fail('regression-recovery-supplement-dispatch-not-excluded')
        api.path(root,archive.relative_to(root).as_posix(),exists=False)
        for bank in leases.parent.glob('*.json'):
            active=api.read_json(bank).get('active_attempt')
            if active:
                active_out=api.path(root,active['out'],exists=False)
                if active_out.is_relative_to(directory) or directory.is_relative_to(active_out):
                    api.fail('regression-recovery-supplement-active-budget')
        rows={}
        for lease in (*sorted(leases.glob('*.json')),*sorted(archive.glob('*.json'))):
            acquisition=api.read_json(lease)
            if acquisition.get('pid')!=owner['pid']:
                continue
            key=acquisition['budget_key']
            if (acquisition['schema']!=LEASE or acquisition['owner_root']!=str(root)
                    or acquisition['output']!=relative or key not in permitted
                    or lease.name!=key+'.json' or key in rows
                    or not re.fullmatch(r'[0-9a-f]{48}',acquisition['acquisition_id'])):
                api.fail('regression-recovery-supplement-lease-binding')
            rows[key]=(lease,api.digest(api._cleanup_io_path(lease,force=True).read_bytes()),acquisition)
        if 'run-'+run_id not in rows:
            api.fail('regression-recovery-owner-acquisitions-missing')
        archive.mkdir(parents=True,exist_ok=True)
        binding={'schema':'toolchain.regression-unstarted-supplement-recovery.v1',
            'status':'archived-unstarted-coordinator-leases','run_id':run_id,
            'original_run':_ref(api,root,file),'run_origin':_ref(api,root,directory/'run-origin.json'),
            'process':stopped,'native_dispatches':0,'budget_charged':False,
            'control_bindings':controls,
            'leases':{key:{'sha256':row[1],'original':row[2]} for key,row in sorted(rows.items())},
            'original_run_updated':False,'tests_reusable':False,'authorizes':[]}
        if receipt.exists():
            previous=api.read_json(receipt)
            if {**binding,'process':previous.get('process')}!=previous:
                api.fail('regression-recovery-receipt-changed')
        else:
            _exclusive(api,receipt,binding)
        for key,(lease,digest,_) in sorted(rows.items()):
            if lease.parent==leases:
                if api.digest(api._cleanup_io_path(lease,force=True).read_bytes())!=digest:
                    api.fail('regression-recovery-original-changed')
                source=api._cleanup_io_path(lease,force=True)
                target=api._cleanup_io_path(archive/(key+'.json'),force=True)
                source.rename(target)
        if len(list(archive.glob('*.json')))!=len(rows):
            api.fail('regression-recovery-supplement-archive-incomplete')
    return {'status':binding['status'],'recovery':str(receipt),'archived_leases':len(rows),
        'native_dispatches':0,'originals_retained':True,'authorizes':[]}


def recover(api, location):
    from skill_baseline_continuation import regression_status
    root,file=_root(api,location)
    state=regression_status(api,root,file.relative_to(root).as_posix())
    if state['plan'].get('admission_supplement',{}).get('budget_approval'):
        return _recover_unstarted_supplement(api,root,file,state)
    root, file, state, candidate, controls = _context(api, location)
    output = root/'logs/skill-regression-recoveries'/state['run_id']/'recovery.json'
    with ExitStack() as stack:
        value = _inspect(api, root, file, state, candidate, controls, stack)
        if output.exists():
            if not _same(api.read_json(output), value):api.fail('regression-recovery-receipt-changed')
        else:
            for reference in value['original_references']:_read_ref(api, root, reference)
            api._cleanup_io_path(output.parent, force=True).mkdir(parents=True, exist_ok=True)
            from skill_baseline_continuation import _exclusive
            _exclusive(api, output, value)
    return {'status':value['status'], 'recovery':str(output), 'result_state':'incomplete',
            'unknown_cost_charged_to_full_reserved_allowance':True,
            'originals_retained':True, 'tests_reusable':False, 'authorizes':[]}


def quarantined_discovery_scope(api, root, selector, target_id, scope_path):
    """Recheck a retained cleanup-only interruption before using independent evidence."""
    from skill_baseline_continuation import (_active_v3_bank_scopes, _lineage, _lineage_path,
        _scope_overlaps, _verify_lineage_budgets)
    from skill_baseline_evidence import verify_attempt

    lease = api.read_json(scope_path)
    directory = api.path(root, lease['output'])
    origin_file = directory/'run-origin.json'
    if not origin_file.is_file():return None
    origin = api.read_json(origin_file)
    run_id = origin['run_id']
    receipt_file = api.path(root, f'logs/skill-regression-recoveries/{run_id}/recovery.json', exists=False)
    if not receipt_file.is_file():return None
    source, file, state, candidate, controls = _context(api, directory/'run.json')
    plan = state['plan']
    plan_id = api.digest(api.wire({key:value for key,value in plan.items() if key!='coverage_request_id'}))
    if (source != root or state['run_id'] != run_id or state['state'] != 'terminal'
            or state['terminal_reason'] != 'unknown' or plan['execution_policy']['mode'] != 'fresh-shared'
            or plan.get('coverage_request_id') != plan_id or origin.get('coverage_request_id') != plan_id):
        api.fail('regression-discovery-quarantine-scope')
    with ExitStack() as stack:
        actual = _inspect(api, root, file, state, candidate, controls, stack)
        if not _same(actual, api.read_json(receipt_file)):
            api.fail('regression-recovery-receipt-changed')
        if not any(row['acquisition'] == lease and row['reference'] == _ref(api, root, scope_path)
                   for row in actual['leases_retained']):
            api.fail('regression-discovery-quarantine-lease')
        units = [unit for unit in actual['units'] if
                 api.read_json(directory/unit['unit']/'request.json')['frozen']['selectors'] == [selector]]
        if len(units) != 1:api.fail('regression-discovery-quarantine-scope')
        unit, = units
        attempt_path = (directory/unit['unit']/'attempt.json').relative_to(root).as_posix()
        references = [ref for ref in state['attempts'] if ref['path'] == attempt_path]
        if len(references) != 1:api.fail('regression-discovery-quarantine-attempt')
        reference, = references
        attempt = verify_attempt(api, root, reference)
        if (attempt['binding']['coverage_request_id'] != plan_id
                or attempt['binding']['run_id'] != run_id):
            api.fail('regression-discovery-quarantine-attempt')
        if len(attempt['groups']) != 1:api.fail('regression-discovery-quarantine-scope')
        group_id, = attempt['groups']
        group = attempt['groups'][group_id]
        exit_ = unit['test_exit'] or {}
        projection = attempt['projections'][group_id]
        if (group['selector'] != selector or group['row']['target_id'] != target_id
                or exit_.get('exit_code') != 0 or exit_.get('cleanup') != 'unconfirmed'
                or exit_.get('reader_complete') is not True or exit_.get('timeout') is not None
                or projection['evidence_state'] != 'incomplete'
                or projection['reasons'] != ['batch-incomplete-or-cleanup-unknown']
                or not projection['phases'] or any(e['outcome'] != 'passed' for e in projection['phases'])
                or any(row['historical_failures'] for row in unit['budget_charges'])):
            api.fail('regression-discovery-quarantine-not-cleanup-only')
        cycle = state['verification_cycle']
        history = _lineage(api, root, target_id, cycle)
        if [(row['state'], row['reference']) for row in history['attempts'] if row['state'] != 'passed'] != [('incomplete', reference)]:
            api.fail('regression-discovery-quarantine-related-failure')
        # The normal history verifier requires budget-end, which is genuinely
        # absent for this one row. Verify approved siblings normally and account
        # for the absent end solely through the revalidated original reservation.
        passed = [row for row in history['attempts'] if row['state'] == 'passed']
        _verify_lineage_budgets(api, root, {**history, 'attempts':passed}, target_id)
        reserved = [row['bank'] for row in unit['budget_charges']]
        for bank in reserved:_read_ref(api, root, bank)
        accounted_banks = {Path(bank['path']).stem for bank in reserved}
        for row in passed:
            if row['reference'] not in state['attempts']:
                api.fail('regression-discovery-quarantine-unregistered-sibling')
            old = verify_attempt(api, root, row['reference'])
            for gid, member in old['groups'].items():
                if member['row']['target_id'] == target_id:
                    accounted_banks.add(old['budget_keys'][gid])
        if set(history['banks']) != accounted_banks:
            api.fail('regression-discovery-quarantine-unbound-bank')
        lineage_path = _lineage_path(api, root, target_id, cycle)
        known = {g['row']['target_id']:g['selector'] for g in state['plan']['physical_groups'].values()}
        other_banks = set()
        for sibling in lineage_path.parent.glob('*.json'):
            if sibling == lineage_path:continue
            original_scope = known.get(sibling.stem)
            if not original_scope:api.fail('regression-discovery-quarantine-unregistered-sibling')
            other = _lineage(api, root, sibling.stem, cycle)
            if any(_scope_overlaps(name, selector) for name in (original_scope, *other.get('selectors', []))):
                api.fail('regression-discovery-quarantine-overlap')
            other_banks.update(other['banks'])
        active = _active_v3_bank_scopes(api, root, other_banks, known_only=True)
        if active is None or any(_scope_overlaps(name, selector) for name in active):
            api.fail('regression-discovery-quarantine-overlap')
        return {'reason':'stopped-incomplete-discovery-scope-quarantined', 'cycle':cycle,
                'lineage':_ref(api, root, lineage_path),
                'recovery':_ref(api, root, receipt_file), 'attempt':reference,
                'reserved_banks':reserved}


def claim_successor(api, location, target_root, selectors, consumers, cycle, output):
    root, receipt_file = _root(api, location)
    receipt = api.read_json(receipt_file)
    if receipt.get('schema') != SCHEMA:api.fail('regression-recovery-unknown-receipt')
    original_run = root/receipt['original_run']['path']
    source_root, file, state, candidate, controls = _context(api, original_run)
    if source_root != root:api.fail('regression-recovery-root-binding')
    target_root = Path(target_root).resolve()
    from skill_baseline_native_bridge import checked_root
    checked_root(api, target_root)
    if (target_root == root or target_root.is_relative_to(root) or root.is_relative_to(target_root)
            or sorted(selectors) != receipt['selectors'] or sorted(consumers) != receipt['consumers']
            or not cycle or cycle == receipt['original_cycle']):
        api.fail('regression-recovery-independent-scope-required')
    if any((target_root/'logs'/name).exists() for name in (
            'workflow-unit-budgets/skill-baseline','skill-regression-cycles','skill-regression-lineages')):
        api.fail('regression-recovery-fresh-runtime-root-required')
    with ExitStack() as stack:
        actual = _inspect(api, root, file, state, candidate, controls, stack)
        if not _same(actual, receipt):api.fail('regression-recovery-original-changed')
        for reference in receipt['original_references']:_read_ref(api, root, reference)
        claim = {'schema':CLAIM, 'recovery':_ref(api, root, receipt_file),
            'target_root':str(target_root), 'selectors':sorted(selectors), 'consumers':sorted(consumers),
            'new_cycle':cycle, 'output':output, 'mode':'clean', 'result_reuse':False, 'authorizes':[]}
        claim_file = receipt_file.parent/'successor-claim.json'
        from skill_baseline_continuation import _exclusive
        try:_exclusive(api, claim_file, claim)
        except FileExistsError:api.fail('regression-recovery-successor-already-claimed')
        return claim
