"""Bounded native unit scheduling; no result or admission authority."""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
import json
import os
import secrets
from pathlib import Path
import threading
import time

CANCELLATION = ContextVar('native_regression_cancellation', default=None)
LEASES = ContextVar('native_regression_leases', default=())
REUSE_RECEIPT_CHECK = ContextVar('native_regression_reuse_receipt_check', default=None)
ADMISSION_SUPPLEMENT = ContextVar('native_admission_supplement', default=None)
LEASE = 'toolchain.skill-unit-lease.v2'
LEASE_PROOF = 'toolchain.native-lease-acquisitions.v1'


def native_leases(nonce, attempt_id):
    # ADR-0041: capture actual exclusive acquisitions, never caller declarations.
    return {'schema':LEASE_PROOF,'nonce':nonce,'attempt_id':attempt_id,
            'leases':list(LEASES.get())}


@contextmanager
def inherit_owner_leases(acquisitions, keys):
    """ADR-0041: carry only the actual owner locks for this worker's scope."""
    token = LEASES.set((*LEASES.get(), *(row for row in acquisitions if row['budget_key'] in keys)))
    try:
        yield
    finally:
        LEASES.reset(token)


def verify_native_leases(api,request,attempt_id):
    # Historical requests without acquisition facts retain their old meaning.
    if 'lease_acquisitions' not in request:return
    proof=request['lease_acquisitions']
    if (not isinstance(proof,dict) or set(proof)!={'schema','nonce','attempt_id','leases'}
            or proof.get('schema')!=LEASE_PROOF or proof['nonce']!=request['nonce']
            or proof['attempt_id']!=attempt_id or not isinstance(proof['leases'],list)):
        api.fail('regression-native-lease-proof-binding')
    for lease in proof['leases']:
        if (not isinstance(lease,dict) or set(lease)!={'schema','acquisition_id','owner_root','pid','output','budget_key'}
                or lease.get('schema')!=LEASE or not isinstance(lease.get('acquisition_id'),str)
                or len(lease['acquisition_id'])!=48):api.fail('regression-native-lease-proof-binding')


def release_lease(physical):
    # The actual owner is the only release point; no takeover or timeout.
    physical.unlink()


@contextmanager
def budget_lease(api, root, budget_key, output, *, retain_banks=(), retain_paths=()):
    """All native entry paths share one fail-closed OS-exclusive bank lease."""
    folder = Path(root) / 'logs/workflow-unit-budgets/skill-baseline'
    logical = folder / '.leases' / (budget_key + '.json')
    logical = api.path(Path(root), logical.relative_to(root).as_posix(), exists=False)
    physical = api._cleanup_io_path(logical, force=True)
    physical.parent.mkdir(parents=True, exist_ok=True)
    with physical.open('xb') as stream:
        acquisition={'schema':LEASE,'acquisition_id':secrets.token_hex(24),
            'owner_root':str(Path(root).resolve()),'pid':os.getpid(),
            'output':str(output),'budget_key':budget_key}
        stream.write(api.wire(acquisition) + b'\n')
        stream.flush(); os.fsync(stream.fileno())
    token=LEASES.set((*LEASES.get(),acquisition))
    try:
        yield acquisition
    finally:
        LEASES.reset(token)
        from skill_baseline_native_bridge import bank_root
        banks = [api._cleanup_io_path((Path(root) if key.startswith('receipt-') else bank_root(api,Path(root),key)) /
                 'logs/workflow-unit-budgets/skill-baseline' / (key + '.json'), force=True)
                 for key in {budget_key,*retain_banks}]
        # A crash never reaches here. Unknown reservations retain the lease;
        # there is deliberately no timeout, takeover, reset or PID-only unlock.
        if not any(bank.exists() and 'active_attempt' in api.read_json(bank) for bank in [*banks,*retain_paths]):
            release_lease(physical)


def execution_profile(api, root, enrolled, workers):
    if type(workers) is not int or workers not in (1, 3):
        api.fail('regression-workers-must-be-one-or-three')
    policy = api.policy(root).get('regression_execution', {})
    if policy and (policy.get('schema') != 'toolchain.regression-execution.v1'
                   or policy.get('workers') != 3):
        api.fail('regression-execution-policy')
    targets = {target for value in enrolled['skills'].values() for target in value['suite']['targets']}
    registered = policy.get('parallel_targets', [])
    if not isinstance(registered, list) or len(set(registered)) != len(registered):
        api.fail('regression-parallel-targets')
    # Unknown/unreviewed targets remain global serial barriers. A partial Skill
    # candidate may legitimately omit other registered targets.
    parallel = sorted(targets.intersection(registered))
    dedup = policy.get('deduplicate_targets', [])
    if not isinstance(dedup,list) or len(set(dedup))!=len(dedup):api.fail('regression-dedup-policy')
    independent=policy.get('independent_targets',[])
    if (not isinstance(independent,list) or len(set(independent))!=len(independent)
            or not set(independent)<=set(registered)):
        api.fail('regression-independent-targets-must-be-reviewed-parallel')
    return {'schema':'toolchain.regression-execution.v1', 'workers':workers,
            'parallel_targets':parallel, 'deduplicate_targets':sorted(targets.intersection(dedup)),
            'independent_targets':[target for target in independent if target in targets],
            'execution_contract':2,'unknown_targets':'global-serial-barrier'}


def execute(jobs, worker, completed, *, workers, parallel_targets, independent_targets=(), stage_order=None, event=None, control=None, observe=None, clock=time.monotonic):
    """Only this calling thread mutates shared results/events; workers own IO."""
    if type(workers) is not int or workers not in (1, 3):
        raise ValueError('Only one or three native workers are supported')
    receipt_check=REUSE_RECEIPT_CHECK.get()
    if receipt_check is not None and workers!=1:
        raise ValueError('The reuse receipt check requires one native worker')
    receipt_members={}
    independent=list(independent_targets)
    if len(set(independent))!=len(independent) or not set(independent)<=set(parallel_targets):
        raise ValueError('Independent targets require explicit reviewed parallel registration')
    priority={target:index for index,target in enumerate(independent)}
    pending = list(jobs)
    supplement = ADMISSION_SUPPLEMENT.get()
    if supplement:
        oid = supplement['parent']['identity']['obligation_id']
        pending = [job for job in pending if len(job['groups'])==1
                   and next(iter(job['groups'].values()))['members']==[oid]]
        if len(pending)!=1 or workers!=1:
            raise ValueError('SKILL_ADMISSION:regression-admission-supplement-dispatch-scope')
        pending[0]['binding']['admission_supplement']=supplement
    # Only independently reviewed tasks may move ahead of original barriers.
    # Unreviewed/serial tasks keep their order and never overlap any worker.
    pending=sorted([job for job in pending if job['target'] in priority],key=lambda job:priority[job['target']])+[
        job for job in pending if job['target'] not in priority]
    if stage_order is not None:
        if (len(set(stage_order))!=len(stage_order) or
                any(job.get('consumer_stage') not in stage_order for job in pending)):
            raise ValueError('Every staged job requires an explicit consumer stage')
        pending.sort(key=lambda job:stage_order.index(job['consumer_stage']))
    running = {}; held = set()
    def resources(job):
        return set(job.get('budget_keys',[job['budget_key']])) | set(job.get('resource_keys',[]))
    cancellation = threading.Event(); first_error = None
    parallel = set(parallel_targets)
    slots = list(range(workers)); started = time.monotonic()
    maximum = 0;observer_errors=[];next_observation=clock()+300
    def observe_safely(trigger):
        if observe is not None:
            try:observe(trigger)
            except Exception as error:
                observer_errors.append({'trigger':trigger,'error_type':type(error).__name__,'delivery':'unconfirmed'})
    def announce(kind, job, slot):
        if event:
            event({'event':kind, 'unit':job['unit'], 'target':job['target'],
                   'budget_key':job['budget_key'], 'worker':slot,
                   'at_monotonic':time.monotonic(), 'authorizes':[]})
    def invoke(job, slot):
        token = CANCELLATION.set(cancellation)
        try:
            return worker(job, slot)
        finally:
            CANCELLATION.reset(token)
    if not pending:observe_safely('completed')
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='native-regression') as pool:
        while pending or running:
            if clock()>=next_observation:
                observe_safely('periodic');next_observation=clock()+300
            try:
                if control is not None and control():
                    cancellation.set(); pending.clear()
                if first_error is None and not cancellation.is_set():
                    while (pending and slots and not any(
                            job['target'] not in parallel for job, _ in running.values())):
                        # Drain a consumer stage before dispatching the next one.
                        if stage_order is not None and running and any(
                                j['consumer_stage']!=pending[0]['consumer_stage'] for j,_ in running.values()):break
                        stage_end=next((i for i,j in enumerate(pending) if stage_order is not None
                            and j['consumer_stage']!=pending[0]['consumer_stage']),len(pending))
                        # Never move work across an unreviewed serial barrier.
                        barrier = next((i for i,j in enumerate(pending[:stage_end])
                                        if j['target'] not in parallel), stage_end)
                        if barrier == 0:
                            if running:
                                break
                            index = 0
                        else:
                            index = next((i for i in range(barrier)
                                          if not resources(pending[i]).intersection(held)), None)
                            if index is None:
                                break
                        job = pending.pop(index); slot = slots.pop(0)
                        announce('unit-starting', job, slot)
                        held.update(resources(job))
                        if receipt_check is not None:
                            members=tuple(sorted(oid for group in job['groups'].values() for oid in group['members']))
                        future = pool.submit(invoke, job, slot)
                        if receipt_check is not None:receipt_members[future]=members
                        running[future] = (job, slot)
                        maximum = max(maximum, len(running))
                        if job['target'] not in parallel:
                            break
                if not running:
                    break
                done, _ = wait(running, timeout=.2, return_when=FIRST_COMPLETED)
                for future in sorted(done, key=lambda item: running[item][0]['order']):
                    job, slot = running.pop(future)
                    try:
                        result = future.result()
                        completion_error=None
                        try:
                            completed(job, result)
                        except (OSError,ValueError,KeyError,TypeError) as error:
                            if receipt_check is None:raise
                            completion_error=error
                        # ADR-0041: verify the saved result before another native submit.
                        if receipt_check is not None and not receipt_check(
                                job, receipt_members.pop(future), completion_error):
                            cancellation.set()
                            pending.clear()
                        observe_safely('completion')
                        announce('unit-recorded', job, slot)
                    except BaseException as error:
                        if first_error is None:
                            first_error = error
                        cancellation.set()
                    finally:
                        held.difference_update(resources(job)); slots.append(slot); slots.sort()
            except BaseException as error:
                if first_error is None:
                    first_error = error
                cancellation.set()
            if first_error is not None:
                # Running owned trees observe cancellation themselves. Drain
                # every future before returning; never abandon cleanup threads.
                pending.clear()
    if first_error is not None:
        raise first_error
    return {'workers':workers, 'peak_active_units':maximum,
            'elapsed_seconds':time.monotonic()-started, 'observer_errors':observer_errors,'authorizes':[]}


def owned_job_resources(process):
    """Read only the already-owned Job; metrics never change its limits."""
    job = getattr(process, '_tc_d1_job', None)
    if job is None or not getattr(job, 'handle', None):
        return {'status':'unavailable', 'reason':'owned-job-metrics-not-supported'}
    from sc.skill_replay_windows_job import Accounting, ExtendedLimits, IoCounters
    accounting, limits = Accounting(), ExtendedLimits()
    for kind, value in ((1, accounting), (9, limits)):
        if not job.api.QueryInformationJobObject(job.handle, kind, ctypes.byref(value),
                                                ctypes.sizeof(value), None):
            return {'status':'unavailable', 'reason':'owned-job-query-failed',
                    'winerror':ctypes.get_last_error()}
    class BasicAndIo(ctypes.Structure):
        _fields_=[('BasicInfo',Accounting),('IoInfo',IoCounters)]
    io=BasicAndIo()
    io_ok=bool(job.api.QueryInformationJobObject(job.handle,8,ctypes.byref(io),ctypes.sizeof(io),None))
    # ExtendedLimits.IoInfo is reserved, not IO accounting. Query class 8
    # includes actual cumulative counters for current and exited Job members.
    return {'status':'measured', 'cpu_seconds':(accounting.TotalUserTime+accounting.TotalKernelTime)/10000000,
            'peak_job_memory_bytes':int(limits.PeakJobMemoryUsed),
            'peak_process_memory_bytes':int(limits.PeakProcessMemoryUsed),
            'active_processes':int(accounting.ActiveProcesses),
            'total_processes':int(accounting.TotalProcesses),
            'io_accounting_status':'measured' if io_ok else 'unavailable',
            'read_transfer_bytes':int(io.IoInfo.ReadTransferCount) if io_ok else None,
            'write_transfer_bytes':int(io.IoInfo.WriteTransferCount) if io_ok else None}
