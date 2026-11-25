"""ADR-0041: explicit bounded continuation of one frozen regression context.

Trusted-maintainer evidence control, not an adversarial signing service.
Original attempts remain immutable; continuation never edits their outcomes.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import gzip
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import threading
import time

_OUTPUT_LOCK = threading.Lock()

from skill_baseline_evidence import SESSION as SCHEMA
import skill_baseline_evidence as evidence
REVIEW = 'toolchain.regression-retry-review.v1'
ARTIFACTS = ('request.json', 'argv.json', 'exit.json', 'case-report.json',
             'stdout.log', 'junit.xml', 'budget-start.json', 'budget-end.json')
MAX_ATTEMPTS = 3


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _input_declaration_bytes(api, location):
    """ADR-0041: retain the exact bounded declaration bytes used for parsing."""
    with api._cleanup_io_path(location, force=True).open('rb') as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024: api.fail('oversized-record')
    return raw


def context(api, root, enrolled, extra_inputs=None, *, execution=None):
    """Fresh content snapshot, never a timestamp/approval cache.

    All ordinary repository files are included, including ignored inputs.
    Run logs/admission records and interpreter caches are derived outputs.
    Historical analysis and explicit ignored/log fixtures are separately bound.
    This is an explicit repository input scope, not a filesystem read auditor.
    """
    root = Path(root)
    source = {}
    skipped = api.SKIP_PARTS | {'logs', '.mypy_cache', '.ruff_cache'}
    physical = api._cleanup_io_path(root, force=True)
    def unreadable(error):
        raise error
    for directory, dirs, names in os.walk(physical, followlinks=False, onerror=unreadable):
        # ADR-0041: os.walk names are single actual directory entries. Build
        # their relative spelling from the already verified directory prefix;
        # keep every lstat, reparse/object guard and fresh content read below.
        directory_path = Path(directory)
        relative = directory_path.relative_to(physical)
        relative_directory = relative.as_posix()
        prefix = '' if relative_directory == '.' else relative_directory + '/'
        dirs[:] = [d for d in dirs if d not in skipped and prefix + d not in (api.STORE, getattr(api, 'COMPONENT_STORE', '.agents/skill-baselines/runtime-components'))]
        for name in dirs:
            value = (directory_path / name).lstat()
            if stat.S_ISLNK(value.st_mode) or getattr(value, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                api.fail('frozen-context-reparse:' + prefix + name)
        for name in [None, *names]:
            item = directory_path if name is None else directory_path / name
            relative_name = relative_directory if name is None else prefix + name
            if item.name.endswith(('.pyc', '.pyo')):
                continue
            value = item.lstat()
            if stat.S_ISLNK(value.st_mode) or getattr(value, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                api.fail('frozen-context-reparse:' + relative_name)
            if not (stat.S_ISDIR(value.st_mode) or stat.S_ISREG(value.st_mode)):
                api.fail('frozen-context-object:' + relative_name)
            source[relative_name] = {'mode': value.st_mode,
                'attributes': getattr(value, 'st_file_attributes', 0),
                'sha256': _sha(item.read_bytes()) if stat.S_ISREG(value.st_mode) else None}
    extras = set()
    history_path = api.policy(root)['bootstrap_history']
    history = api.read_json(api.path(root, history_path))
    extras.update(row['source_analysis']['path'] for row in history['skills'].values())
    if extra_inputs is not None:
        specification = api.path(root, extra_inputs)
        declaration_bytes = _input_declaration_bytes(api, specification)
        declaration = json.loads(declaration_bytes.decode('utf-8'))
        if not isinstance(declaration, dict) or declaration.get('schema') != 'toolchain.regression-inputs.v1' or not isinstance(declaration.get('roots'), list):
            api.fail('frozen-inputs-shape')
        extras.add(extra_inputs)
        for name in declaration['roots']:
            entry = api.path(root, name)
            if entry.is_dir():
                extras.add(name)
                for directory, dirs, names in os.walk(entry, followlinks=False, onerror=unreadable):
                    for name in dirs + names:
                        child = Path(directory) / name
                        metadata = child.lstat()
                        if (stat.S_ISLNK(metadata.st_mode) or
                                getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                            api.fail('frozen-input-reparse')
                        if not (stat.S_ISREG(metadata.st_mode) or stat.S_ISDIR(metadata.st_mode)):
                            api.fail('frozen-input-object')
                        extras.add(child.relative_to(root).as_posix())
            else:
                extras.add(name)
    for name in sorted(extras):
        item = api.path(root, name)
        source[name] = {'mode': api._cleanup_io_path(item, force=True).stat().st_mode,
                        'sha256': _sha(declaration_bytes if name == extra_inputs else api._cleanup_io_path(item, force=True).read_bytes()) if api._cleanup_io_path(item, force=True).is_file() else None}
    # Secrets never leave the process: record only the digest, not values.
    environment = dict(os.environ)
    environment.pop(api.CHANNEL, None)  # Per-attempt authenticated channel.
    tools = {}
    installed_files = {}
    for distribution in importlib.metadata.distributions():
        name = distribution.metadata.get('Name', '')
        if not name:
            continue
        for relative_file in distribution.files or ():
            if str(relative_file).endswith(('.pyc', '.pyo')):
                continue
            installed = Path(distribution.locate_file(relative_file)).resolve()
            identity = str(installed)
            if identity not in installed_files:
                installed_files[identity] = _sha(installed.read_bytes()) if installed.is_file() else None
        record = distribution.read_text('RECORD')
        base = str(Path(distribution.locate_file('')).resolve())
        key = name.lower() + '|' + distribution.version + '|' + base
        value = {'name': name.lower(), 'version': distribution.version, 'location': base,
                 'selected_version': importlib.metadata.version(name),
                 'record_sha256': _sha(record.encode()) if record else None}
        if key in tools and tools[key] != value:
            api.fail('frozen-ambiguous-tool-distribution')
        tools[key] = value
    git = None
    if api._cleanup_io_path(root / '.git', force=True).exists():
        done = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD', 'refs/heads/main'],
                              capture_output=True, text=True, timeout=20, check=True)
        git = done.stdout.splitlines()
    binaries = {}
    for executable in {sys.executable, getattr(sys, '_base_executable', sys.executable)}:
        binaries[str(Path(executable).resolve())] = _sha(Path(executable).read_bytes())
    result = {'root': str(root.resolve()), 'candidate_sha256': api.digest(api.wire(enrolled)),
            'inputs': source, 'extra_inputs': extra_inputs, 'git': git,
            'environment_sha256': api.digest(api.wire(environment)), 'python_binaries': binaries,
            'executable': sys.executable,
            'python': platform.python_version(), 'platform': platform.platform(),
            'flags': {'optimize': sys.flags.optimize, 'utf8_mode': sys.flags.utf8_mode,
                      'dont_write_bytecode': sys.dont_write_bytecode, 'xoptions': sys._xoptions},
            'distributions': tools, 'installed_files': installed_files, 'import_search_path': list(sys.path)}
    if execution is not None:
        result['execution'] = execution
    return result


def file_sha256(api,file):
    h=hashlib.sha256()
    with api._cleanup_io_path(file,force=True).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def _reference(api, root, file):
    return {'path': file.relative_to(root).as_posix(),
            'sha256': file_sha256(api,file)}


def _read(api, root, reference):
    if not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}:
        api.fail('frozen-reference-shape')
    location = api.path(root, reference['path'])
    if not location.is_relative_to(root / 'logs'):
        api.fail('frozen-reference-changed')
    types={'case-report.json':'toolchain.skill-baseline-case-report.v1','attempt.json':evidence.ATTEMPT,
           'prepared.json':'toolchain.receipt-preparation.v1'}
    extended='receipt-runs' in location.parts and location.name in types
    limit=api.COMPOSED_PROOF_BYTES if extended else api.JSON_RECORD_BYTES
    with api._cleanup_io_path(location,force=True).open('rb') as stream:
        size=os.fstat(stream.fileno()).st_size
        if size>limit:api.fail('oversized-record')
        raw=stream.read(size+1)
    if len(raw)!=size or api.digest(raw)!=reference['sha256']:
        api.fail('frozen-reference-changed')
    value=json.loads(raw)
    if size>api.JSON_RECORD_BYTES and value.get('schema')!=types[location.name]:
        api.fail('receipt-large-record-shape')
    return value


def _context_read(api, root, reference):
    location = api.path(root, reference['path'])
    raw = api._cleanup_io_path(location, force=True).read_bytes()
    if not location.is_relative_to(root / 'logs') or api.digest(raw) != reference['sha256']:
        api.fail('frozen-context-proof-changed')
    with gzip.open(api._cleanup_io_path(location, force=True), 'rb') as stream:
        decoded = stream.read(64 * 1024 * 1024 + 1)
    if len(decoded) > 64 * 1024 * 1024:
        api.fail('frozen-context-proof-oversized')
    return json.loads(decoded)


def _exclusive(api, file, value):
    physical = api._cleanup_io_path(file, force=True)
    physical.parent.mkdir(parents=True, exist_ok=True)
    with physical.open('xb') as stream:
        stream.write(api.wire(value) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def owned_native_scratch(api,root,directory,binding,*,repository_scoped=False):
    """ADR-0041: exclusive short Windows fixture owner, never a shared temp root."""
    if os.name!='nt':
        yield directory/'scratch';return
    import tempfile
    if repository_scoped:
        base=api.path(Path(root),'logs/.native-scratch',exists=False)
        api._cleanup_io_path(base,force=True).mkdir(parents=True,exist_ok=True)
    elif 'receipt_run' in binding:base=Path(os.environ['TEMP']).resolve(strict=True)
    else:base=Path(os.environ['SystemRoot'])/'Temp'
    api._cleanup_metadata(base)
    owner=Path(tempfile.mkdtemp(prefix='sb-',dir=base))
    owned={'schema':'toolchain.native-owned-scratch.v2','owner_root':str(owner),
        'path':str(owner/'t'),'owner_nonce':api.secrets.token_hex(24),
        'execution_root':str(root),'output':directory.relative_to(root).as_posix()}
    api.atomic(owner/'owner.json',owned)
    binding['owned_scratch']=owned
    try:
        yield evidence.native_scratch(binding,directory)
    finally:
        exit_file=directory/'exit.json'
        exit_=api.read_json(exit_file) if exit_file.exists() else {}
        receipt_run='receipt_run' in binding
        removable=((receipt_run or exit_.get('exit_code')==0) and exit_.get('cleanup')=='confirmed'
            and exit_.get('reader_complete') is True and (receipt_run or exit_.get('timeout') is None)
            and (directory/'budget-end.json').exists()
            and not (directory/'controller-error.json').exists())
        state='retained';error=None
        if removable:
            try:
                api._cleanup_metadata(owner)
                if api.read_json(owner/'owner.json')!=owned:api.fail('regression-owned-scratch-owner-changed')
                api._remove_owned_scratch_tree(owner,owner)
                state='removed'
            except (OSError,ValueError) as failure:
                # Disposable-tree housekeeping is local; never weaken its guard
                # or cancel unrelated native jobs after process cleanup settled.
                state='retained-cleanup-refused'
                error={'type':type(failure).__name__,'message':str(failure)}
        if directory.exists():
            record={'owned_scratch':owned,'state':state}
            if error is not None:record['error']=error
            api.atomic(directory/'scratch-cleanup.json',record)


def run_unit(api, root, target, out, channel, budget_key, frozen):
    """Same native collector/budget key; private containment is confirmed first."""
    from workflow_unit_budget import Budget
    from skill_baseline_scheduler import CANCELLATION, owned_job_resources
    from sc.skill_replay_runtime import start_owned, close_owned
    selectors = list(target) if isinstance(target,list) else [target]
    label = ','.join(selectors)
    ledger = _bank_path(api, root, budget_key)
    extra_keys = [key for key in frozen.get('budget_keys',[]) if key!=budget_key]
    extra_priors = {}
    for key in extra_keys:
        bank = _bank_path(api,root,key)
        previous = api.read_json(bank) if bank.exists() else {'spent':0,'failures':0}
        if 'active_attempt' in previous or previous['failures']>=2 or previous['spent']>=1800:
            api.fail('regression-budget-unsettled-or-exhausted')
        extra_priors[key] = previous
    prior = api.read_json(ledger) if api._cleanup_io_path(ledger, force=True).exists() else {'spent': 0, 'failures': 0}
    if 'active_attempt' in prior or prior['failures'] >= 2 or prior['spent'] >= 1800:
        api.fail('frozen-budget-unsettled-or-exhausted')
    api._cleanup_io_path(out, force=True).mkdir(parents=True, exist_ok=False)
    scratch = evidence.native_scratch(frozen,out); api._cleanup_io_path(scratch, force=True).mkdir()
    if frozen.get('owned_scratch') is not None:api.atomic(out/'scratch-owner.json',frozen['owned_scratch'])
    nonce = api.secrets.token_hex(24)
    request, report = out / 'request.json', out / 'case-report.json'
    from skill_baseline_scheduler import native_leases
    api.atomic(request, {'nonce': nonce, 'run_id': out.name, 'stage': 'baseline-regression',
        'frozen': frozen,'lease_acquisitions':native_leases(nonce,frozen.get('attempt_id',out.name))})
    argv = [sys.executable, '-u', '-B', str(root / 'scripts/skill_baseline.py'), '_collect',
            str(request), str(report), *selectors, '-v', '-p', 'no:cacheprovider', '--basetemp', str(scratch),
            '-o', 'tmp_path_retention_policy=failed', '-o', 'tmp_path_retention_count=1', '--junitxml', str(out / 'junit.xml')]
    if frozen.get('execution_recipe') is not None:
        api._cleanup_io_path(evidence.native_cache(frozen,out),force=True).mkdir()
        if not frozen.get('pytest_configuration'):
            file=api._cleanup_io_path(out/'pytest.ini',force=True)
            file.write_bytes(b'[pytest]\n')
        argv=evidence.native_argv(frozen,out)
    env=evidence.native_environment(api,root,frozen.get('execution_profile',{}),os.environ)
    env[api.CHANNEL] = channel
    for key in ('TMPDIR', 'TMP', 'TEMP'): env[key] = str(scratch)
    api.atomic(out / 'argv.json', argv)
    active = {'schema': 'toolchain.skill-unit-reservation.v1', 'out': out.relative_to(root).as_posix(),
              'nonce': nonce, 'reserved_seconds': max(0, 1800 - prior['spent'])}
    if frozen.get('budget_owner') is not None:
        active.update(schema='toolchain.skill-unit-reservation.v2', execution_root=str(root))
    api.atomic(out / 'budget-start.json', {'prior': prior, 'active_attempt': active})
    api.atomic(ledger, {**prior, 'active_attempt': active}, replace=api._cleanup_io_path(ledger, force=True).exists())
    for key, previous in extra_priors.items():
        api.atomic(out / ('budget-start-'+key+'.json'), {'prior':previous,'active_attempt':active})
        bank = _bank_path(api,root,key)
        api.atomic(bank,{**previous,'active_attempt':active},replace=bank.exists())
    remaining = min([1800-prior['spent'],*[1800-p['spent'] for p in extra_priors.values()],
        *frozen.get('linked_budget_remaining',{}).values()])
    started = time.monotonic(); budget = Budget(total=prior['spent']+remaining, idle=600, spent={budget_key: prior['spent']}, now=started)
    budget.apply({'event': 'start', 'at': started, 'call': 'regression', 'key': budget_key, 'label': label})
    lock = threading.Lock(); timeout = None; cleanup = 'unconfirmed'; reader_complete = False
    resources = {'status':'not-sampled', 'sampling':'Owned Job sampled every .5s and before cleanup; cleanup CPU may be excluded'}
    sample_at = 0.0
    receipt_charge = None
    cancellation = CANCELLATION.get()
    with api._cleanup_io_path(out / 'stdout.log', force=True).open('wb') as log:
        if 'receipt_run' in frozen:
            api.atomic(out/'spawn-intent.json',{'run':frozen['run_id'],'attempt':frozen['attempt_id'],'nonce':nonce})
        child = start_owned(argv, cwd=root, env=env, stdout=api.subprocess.PIPE, stderr=api.subprocess.STDOUT)
        launched = time.monotonic()
        if frozen.get('execution_recipe') is not None:
            api.atomic(out/'process.json',{'schema':'toolchain.native-process-start.v1','pid':child.pid,'state':'started','authorizes':[]})
        def drain():
            while block := child.stdout.readline():
                log.write(block); log.flush()
                with _OUTPUT_LOCK:
                    sys.stdout.buffer.write(block); sys.stdout.buffer.flush()
                with lock: budget.apply({'event': 'progress', 'at': time.monotonic(), 'call': 'regression', 'digest': api.digest(block)})
        reader = threading.Thread(target=drain, daemon=True); reader.start()
        stopped = False
        try:
            while child.poll() is None:
                job = getattr(child, '_tc_d1_job', None)
                if job is not None:
                    job.observe()
                now = time.monotonic()
                if now >= sample_at:
                    resources.update(owned_job_resources(child)); sample_at = now + .5
                with lock: violation = budget.tick(time.monotonic())
                if cancellation is not None and cancellation.is_set():
                    timeout = 'controller-cancelled'
                elif api.shutil.disk_usage(root).free < 120 * 1024 * 1024:
                    timeout = 'insufficient-disk-during-unit'
                elif violation: timeout = violation['reason']
                if timeout:
                    stopped = True
                    resources.update(owned_job_resources(child))
                    cleanup_started=time.monotonic()
                    close_owned(child)
                    break
                time.sleep(.005 if job is not None else .1)
            code = child.wait(timeout=5)
            if not stopped:
                resources.update(owned_job_resources(child))
                cleanup_started=time.monotonic()
                close_owned(child)
            cleanup = 'confirmed'
        finally:
            if cleanup != 'confirmed' and not stopped:
                try: close_owned(child)
                except (OSError, api.subprocess.SubprocessError): pass
            reader.join(timeout=5)
            reader_complete = not reader.is_alive()
            receipt_run='receipt_run' in frozen
            if receipt_run:
                job = getattr(child, '_tc_d1_job', None)
                supervision={'pid':child.pid,'os':os.name,
                    'job_drained':getattr(job,'_drained',False), 'job_handle_closed':job is not None and job.handle is None,
                    'reader_complete':reader_complete,'launch_seconds':launched-started,
                    'native_seconds':max(0,locals().get('cleanup_started',time.monotonic())-launched),
                    'cleanup_seconds':time.monotonic()-locals().get('cleanup_started',time.monotonic())}
                if cleanup=='confirmed' and reader_complete:
                    # The supervisor closes its own physical interval. Witnesses
                    # are durable before announcing exit; a later reader never
                    # supplies an estimated duration or a replacement exit code.
                    budget.apply({'event':'end','at':time.monotonic(),'call':'regression'})
                    if timeout is None and budget.violation:
                        timeout=budget.violation['reason']
                    receipt_charge={'bank_key':budget_key,'prior':prior,'spent':budget.spent[budget_key]}
            exit_fact={'exit_code': child.poll(), 'timeout': timeout,
                'elapsed_seconds': time.monotonic() - started, 'cleanup': cleanup, 'reader_complete': reader_complete,
                **({'native_charge':receipt_charge} if receipt_charge is not None else {})}
            if receipt_run:
                # This is the supervisor's actual terminal observation. Retain
                # it before the separate, potentially fallible input probe.
                supervision['terminal']={'run':frozen['run_id'],'attempt':frozen['attempt_id'],'nonce':nonce,
                                         'exit':exit_fact,'resources':resources}
                api.atomic(out/'supervision.json',supervision)
            try:
                if receipt_charge is not None:
                    api.atomic(out/'resources.json',resources)
                    if timeout is None:
                        from skill_receipt_native import observe_end
                        try:
                            observe_end(api,root,frozen)
                        except Exception as error:
                            # An observer failure contributes no passing proof.
                            # Preserve the separate operational error even if
                            # the normal end-inputs location cannot be written.
                            api.atomic(out/'end-observation-error.json',{'attempt':frozen['attempt_id'],
                                'error_type':type(error).__name__,'message':str(error)})
            finally:
                api.atomic(out/'exit.json',exit_fact)
    if receipt_charge is None:
        api.atomic(out / 'resources.json', resources)
    from skill_baseline_native_bridge import seal_execution_context
    stability=seal_execution_context(api,root,frozen)
    if stability is not None:api.atomic(out/'input-stability.json',stability)
    if cleanup != 'confirmed' or not reader_complete:
        # Preserve the original active reservation; unknown cleanup never
        # renews allowance or creates a settled successful unit.
        api.fail('frozen-cleanup-unconfirmed')
    invalid = False
    try:
        value = api.read_json(report)
        from skill_baseline_native_bridge import inventory_reasons
        if inventory_reasons(value):api.fail('bridge-original-parameter-inventory-missing')
        if not code and not timeout:
            api.validate_report(value, nonce)
            if not set(api.test_inventory(root, selectors)) <= {n.split('[', 1)[0] for n in value['selected']}:
                api.fail('mandatory-test-definition-not-executed:' + label)
    except (OSError, ValueError, KeyError, TypeError): invalid = True
    if receipt_charge is None:
        budget.apply({'event': 'end', 'at': time.monotonic(), 'call': 'regression'})
    failure_by_bank={}
    for key, member_selectors in frozen.get('budget_selectors',{}).items():
        local_exit={'exit_code':code,'timeout':timeout,'cleanup':cleanup,'reader_complete':reader_complete}
        failure_by_bank[key]=int(invalid or any(evidence.project(api,value if not invalid else {},local_exit,selector,
            frozen['selector_cases'][selector])['evidence_state']!='passed' for selector in member_selectors))
    settled = {'spent': budget.spent.get(budget_key, prior['spent']),
               'failures': prior['failures'] + failure_by_bank.get(budget_key,int(bool(code or timeout or invalid)))}
    # ADR-0041: end publication must succeed before clearing its reservation.
    api.atomic(out / 'budget-end.json', settled); api.atomic(ledger, settled, replace=True)
    elapsed = settled['spent']-prior['spent']
    for key, previous in extra_priors.items():
        end = {'spent':min(1800,previous['spent']+elapsed),
               'failures':previous['failures']+failure_by_bank.get(key,int(bool(code or timeout or invalid)))}
        api.atomic(out / ('budget-end-'+key+'.json'),end)
        api.atomic(_bank_path(api,root,key),end,replace=True)
    if code or timeout or invalid: api.fail('regression-failed:' + label)
    return {'target': target, 'nonce': nonce, 'source': report}


def attempt(api, root, target, directory, binding, *, expected_cases=None):
    """Validate real success or real complete pytest failure; unknown blocks."""
    references = {name: _reference(api, root, directory / name) for name in ARTIFACTS}
    resource_file = directory / 'resources.json'
    if api._cleanup_io_path(resource_file, force=True).exists():
        references['resources.json'] = _reference(api, root, resource_file)
    error_file = directory / 'controller-error.json'
    if api._cleanup_io_path(error_file, force=True).exists():
        references['controller-error.json'] = _reference(api, root, error_file)
    values = {name: _read(api, root, ref) for name, ref in references.items()
              if name.endswith('.json')}
    request, report, exit_ = (values[n] for n in ('request.json', 'case-report.json', 'exit.json'))
    from skill_baseline_scheduler import verify_native_leases
    verify_native_leases(api,request,directory.name)
    if (request.get('frozen') != binding or report.get('frozen') != binding or
            report.get('nonce') != request['nonce'] or report.get('run_id') != request['run_id'] or
            report.get('complete') is not True or report.get('exit_code') != exit_['exit_code'] or
            exit_.get('cleanup') != 'confirmed' or exit_.get('reader_complete') is not True or
            exit_.get('timeout') is not None):
        api.fail('frozen-attempt-unconfirmed')
    argv = values['argv.json']
    producer = Path(binding['producer_root']) / directory.relative_to(root)
    expected = [binding['executable'], '-u', '-B', str(Path(binding['producer_root']) / 'scripts/skill_baseline.py'),
                '_collect', str(producer / 'request.json'), str(producer / 'case-report.json'), target,
                '-v', '-p', 'no:cacheprovider', '--basetemp', str(producer / 'scratch'),
                '-o', 'tmp_path_retention_policy=failed', '-o', 'tmp_path_retention_count=1', '--junitxml', str(producer / 'junit.xml')]
    if argv != expected:
        api.fail('frozen-attempt-target')
    selected = report.get('selected', [])
    if (report.get('schema') != 'toolchain.skill-baseline-case-report.v1' or
            report.get('stage') != 'baseline-regression' or
            not isinstance(request.get('nonce'), str) or len(request['nonce']) != 48 or
            request.get('run_id') != directory.name or
            not selected or len(set(selected)) != len(selected) or
            set(selected) != set(report.get('collected', {})) or report.get('errors') or
            not set(api.test_inventory(root, [target]) if expected_cases is None else expected_cases) <= {n.split('[', 1)[0] for n in selected}):
        api.fail('frozen-attempt-incomplete-inventory')
    if exit_['exit_code'] == 0:
        api.validate_report(report, request['nonce'])
        outcome = 'passed'
    else:
        events = {(e['node_id'], e['phase']): e for e in report.get('events', [])}
        if (exit_['exit_code'] != 1 or len(events) != len(report.get('events', [])) or
                any(n not in selected or phase not in {'setup', 'call', 'teardown'} for n, phase in events) or
                any(e.get('outcome') not in {'passed', 'failed'} or e.get('xfail') for e in events.values()) or
                any((n, 'setup') not in events or (n, 'teardown') not in events or
                    (events[(n, 'setup')]['outcome'] == 'passed' and (n, 'call') not in events) for n in selected) or
                not any(e['outcome'] == 'failed' for e in events.values())):
            api.fail('frozen-attempt-unobserved-failure')
        outcome = 'failed'
    return {'binding': binding, 'outcome': outcome, 'artifacts': references,
            'target': target, 'nonce': request['nonce'], 'source': references['case-report.json']}


def _state(attempts):
    if not attempts:
        return 'pending'
    if not any(row['outcome'] == 'failed' for row in attempts):
        return 'passed'
    if len(attempts) >= 3 and [a['outcome'] for a in attempts[-2:]] == ['passed', 'passed']:
        return 'review-required'
    return 'failed' if attempts[-1]['outcome'] == 'failed' else 'confirmation-required'


def _review(api, root, session, location):
    needed = {k: session['units'][k] for k in evidence.representatives(session)
              if any(a['outcome'] == 'failed' for a in session['units'][k]['attempts'])}
    if not needed:
        return None
    if location is None:
        return None
    file = api.path(root, location)
    value = api.read_json(file)
    if (value.get('schema') != REVIEW or value.get('candidate_sha256') != session['candidate_sha256'] or
            value.get('context_sha256') != session['context_sha256'] or value.get('authorizes') != [] or
            set(value.get('units', {})) != set(needed)):
        api.fail('frozen-retry-review-binding')
    for key, unit in needed.items():
        row = value['units'][key]
        if (_state(unit['attempts']) != 'review-required' or
                row.get('attempts_sha256') != api.digest(api.wire(unit['attempts'])) or
                row.get('decision') != 'accept-recorded-intermittency' or
                not isinstance(row.get('impact_assessment'), str) or not row['impact_assessment'].strip() or
                not isinstance(row.get('protection_evidence'), list) or not row['protection_evidence']):
            api.fail('frozen-retry-review-incomplete')
        for protection in row['protection_evidence']:
            _read(api, root, protection)
    return _reference(api, root, file)


def validate_session(api, root, location, *, live=False, check_budgets=True, historical=False):
    session_file = api.path(root, location)
    if not session_file.is_relative_to(root / 'logs'):
        api.fail('frozen-session-location')
    session = evidence.read_session(api, root, location)
    if (session.get('schema') not in {SCHEMA, 'toolchain.frozen-regression-session.v1'} or session.get('status') not in {'failed', 'partial', 'review-required', 'complete'} or
            (not historical and session.get('candidate') != api.candidate(root, list(session['candidate']['skills']))) or
            (not historical and session.get('predecessor') != api.current(root)) or
            session.get('candidate_sha256') != api.digest(api.wire(session['candidate']))):
        api.fail('frozen-session-identity-or-unknown-state')
    snapshot = _context_read(api, root, session['context'])
    if api.digest(api.wire(snapshot)) != session['context_sha256']:
        api.fail('frozen-context-proof-identity')
    if live and context(api, root, session['candidate'], snapshot['extra_inputs'], execution=snapshot.get('execution')) != snapshot:
        api.fail('frozen-context-changed')
    expected = {name + ':' + str(i): (name, i, target) for name, value in session['candidate']['skills'].items()
                for i, target in enumerate(value['suite']['targets'])}
    if set(session['units']) != set(expected): api.fail('frozen-incomplete-units')
    parent = None
    if session['parent']:
        _read(api, root, session['parent'])
        parent = validate_session(api, root, session['parent']['path'], check_budgets=False,historical=historical)
        if parent['candidate'] != session['candidate'] or parent['context_sha256'] != session['context_sha256']:
            api.fail('frozen-parent-identity')
        claim = api.read_json(api.path(root, session['parent']['path']).parent / 'continuation-claim.json')
        if claim['child'] != session_file.parent.relative_to(root).as_posix(): api.fail('frozen-parent-claim')
    if session['schema']==SCHEMA:
        physical=evidence.validate_groups(api,session,snapshot)
    else:
        if 'physical_groups' in session:api.fail('legacy-session-cannot-claim-physical-coverage')
        physical=session['units']
    nonces = set()
    records = {}
    for key, unit in session['units'].items():
        if (unit['skill'], unit['index'], unit['target']) != expected[key]: api.fail('frozen-unit-identity')
        if len(unit['attempts']) > MAX_ATTEMPTS or unit['state'] != _state(unit['attempts']):
            api.fail('frozen-unit-history-shape')
        if parent and unit['attempts'][:len(parent['units'][key]['attempts'])] != parent['units'][key]['attempts']:
            api.fail('frozen-parent-history-rewritten')
        if key not in physical:
            continue
        for index, record in enumerate(unit['attempts']):
            expected_binding = (evidence.binding(api, session, snapshot, key, index) if session.get('physical_groups') else
                {'candidate_sha256':session['candidate_sha256'],'context_sha256':session['context_sha256'],
                 'unit':key,'attempt':index,'producer_root':snapshot['root'],'executable':snapshot['executable']})
            if record['binding'] != expected_binding or record['nonce'] in nonces:
                api.fail('frozen-attempt-binding')
            nonces.add(record['nonce'])
            source = api.path(root, record['source']['path']).parent
            actual = attempt(api, root, unit['target'], source, record['binding'],
                expected_cases=evidence.target_cases(session['candidate']['skills'][unit['skill']],unit['target']) if historical else None)
            if actual != record:
                api.fail('frozen-unit-history-changed')
            records[(key, index)] = record
    if (parent and (session.get('base_budgets') != parent.get('base_budgets') or
                    session.get('events', [])[:len(parent.get('events', []))] != parent.get('events', []))):
        api.fail('frozen-budget-history-rewritten')
    order = [tuple(row) for row in session.get('events', [])]
    if len(order) != len(set(order)) or set(order) != set(records):
        api.fail('frozen-attempt-order')
    # ADR-0041: share only immutable canonical bytes, not any trust decision.
    bank_keys = evidence.budget_keys(api, session['candidate'],
        {target for _, _, target in expected.values()}, api.platform_key())
    required_banks = set(bank_keys.values())
    if set(session['base_budgets']) != required_banks:
        api.fail('frozen-budget-domain')
    for base in session['base_budgets'].values():
        if (set(base) != {'spent', 'failures'} or type(base['spent']) not in (int, float) or
                not 0 <= base['spent'] < 1800 or base['failures'] != 0):
            api.fail('frozen-base-budget-shape')
    folded = dict(session['base_budgets'])
    for key, index in order:
        item = records[(key, index)]
        bank_key = bank_keys[item['target']]
        begin = _read(api, root, item['artifacts']['budget-start.json'])
        end = _read(api, root, item['artifacts']['budget-end.json'])
        if (set(begin) != {'prior', 'active_attempt'} or begin['prior'] != folded[bank_key] or
                begin['active_attempt'] != {'schema': 'toolchain.skill-unit-reservation.v1',
                    'out': str(Path(item['source']['path']).parent).replace('\\', '/'),
                    'nonce': item['nonce'], 'reserved_seconds': max(0, 1800-begin['prior']['spent'])} or
                'active_attempt' in end or
                set(end) != {'spent', 'failures'} or type(end['spent']) not in (int, float) or
                begin['prior']['failures'] >= 2 or begin['prior']['spent'] >= 1800 or
                not begin['prior']['spent'] <= end['spent'] <= 1800 or
                end['failures'] != begin['prior']['failures'] + int(item['outcome']=='failed')):
            api.fail('frozen-budget-lineage')
        folded[bank_key] = end
    if check_budgets:
        for key, value in folded.items():
            file = root / 'logs/workflow-unit-budgets/skill-baseline' / (key + '.json')
            actual = api.read_json(file) if api._cleanup_io_path(file, force=True).exists() else {'spent': 0, 'failures': 0}
            if actual != value: api.fail('frozen-budget-changed-or-unsettled')
    origin = _read(api, root, session['origin'])
    if (origin['context_sha256'] != session['context_sha256'] or
            (parent and parent['origin'] != session['origin']) or
            (not parent and origin['session'] != session_file.relative_to(root).as_posix())):
        api.fail('frozen-origin-identity')
    return session



def run(api, root, enrolled, out_name, *, resume_from=None, retry_target=None,
        retry_review=None, extra_inputs=None, workers=None, frozen_targets=None):
    from skill_baseline_scheduler import execution_profile
    root = Path(root)
    if enrolled != api.candidate(root, list(enrolled['skills'])):
        api.fail('frozen-candidate-changed')
    out = api.path(root, out_name, exists=False)
    if not out.is_relative_to(root / 'logs') or api._cleanup_io_path(out, force=True).exists():
        api.fail('frozen-fresh-output-required')
    previous = None
    if resume_from:
        previous = validate_session(api, root, resume_from, live=True)
        snapshot = _context_read(api, root, previous['context'])
        saved_execution = snapshot.get('execution')
        if not saved_execution:
            api.fail('frozen-execution-profile-missing')
        profile = execution_profile(api, root, enrolled, saved_execution['workers'] if workers is None else workers)
        if profile != saved_execution:
            api.fail('frozen-execution-profile-changed')
        if previous['candidate'] != enrolled or extra_inputs not in (None, snapshot['extra_inputs']):
            api.fail('frozen-resume-candidate-or-inputs')
        units = {k: {**u, 'attempts': list(u['attempts'])} for k, u in previous['units'].items()}
    else:
        if retry_target or retry_review:
            api.fail('frozen-retry-requires-session')
        profile = execution_profile(api, root, enrolled, 3 if workers is None else workers)
        snapshot = context(api, root, enrolled, extra_inputs, execution=profile)
        units = {name + ':' + str(index): {'skill': name, 'index': index, 'target': target,
                  'attempts': [], 'state': 'pending'}
                 for name, value in enrolled['skills'].items()
                 for index, target in enumerate(value['suite']['targets'])}
    selected = [k for k, u in units.items() if (u['target'] == retry_target and
                u['state'] in {'failed', 'confirmation-required'})] if retry_target else [k for k, u in units.items() if u['state'] == 'pending']
    if retry_target and not selected:
        api.fail('frozen-no-retryable-target')
    base_budgets = dict(previous['base_budgets']) if previous else {}
    bank_keys = evidence.budget_keys(api, enrolled, {u['target'] for u in units.values()}, api.platform_key())
    for key, unit in units.items():
        if key in selected and len(unit['attempts']) >= MAX_ATTEMPTS:
            api.fail('frozen-retry-limit')
        bank_key = bank_keys[unit['target']]
        bank = root / 'logs/workflow-unit-budgets/skill-baseline' / (bank_key + '.json')
        if api._cleanup_io_path(bank, force=True).exists():
            value = api.read_json(bank)
            if 'active_attempt' in value or (key in selected and (value['failures'] >= 2 or value['spent'] >= 1800)):
                api.fail('frozen-budget-unsettled-or-exhausted')
            if not previous and value['failures']:
                api.fail('frozen-prior-failure-without-history')
        else: value = {'spent': 0, 'failures': 0}
        if not previous: base_budgets[bank_key] = value
    if frozen_targets is not None and (not frozen_targets or not set(frozen_targets) <= {unit['target'] for unit in units.values()}):
        api.fail('frozen-selected-target-not-declared')
    api._cleanup_io_path(out, force=True).mkdir(parents=True)
    candidate_reference = evidence.store_candidate(api, root, enrolled)
    if previous:
        # A crashed/unknown child consumes this branch. Never fork the same
        # parent to hide an attempted retry or an unsettled reservation.
        _exclusive(api, api.path(root, resume_from).parent / 'continuation-claim.json',
                   {'child': out_name, 'candidate_sha256': api.digest(api.wire(enrolled)),
                    'context_sha256': api.digest(api.wire(snapshot))})
    else:
        origin = root / 'logs/frozen-regression-origins' / (api.digest(api.wire({'candidate': enrolled, 'platform': api.platform_key()})) + '.json')
        _exclusive(api, origin, {'session': (out / 'session.json').relative_to(root).as_posix(),
                                'context_sha256': api.digest(api.wire(snapshot))})
    context_file = out / 'context.json.gz'
    with gzip.open(api._cleanup_io_path(context_file, force=True), 'xb') as stream: stream.write(api.wire(snapshot))
    session = {'schema': SCHEMA, 'candidate': enrolled, 'candidate_sha256': api.digest(api.wire(enrolled)),
               'predecessor': api.current(root), 'context': _reference(api, root, context_file), 'context_sha256': api.digest(api.wire(snapshot)),
               'parent': _reference(api, root, api.path(root, resume_from)) if previous else None,
               'origin': previous['origin'] if previous else _reference(api, root, origin),
               'base_budgets': base_budgets, 'events': list(previous['events']) if previous else [],
               'units': units, 'status': 'running', 'authorizes': []}
    session['candidate_ref'] = candidate_reference
    session['physical_groups'] = evidence.groups(api, enrolled, session['context_sha256'], profile)
    evidence.synchronize(session)
    selected = [key for key in selected if key in session['physical_groups'] and
                (frozen_targets is None or units[key]['target'] in frozen_targets)]
    if frozen_targets is not None and not selected:
        api.fail('frozen-no-pending-selected-target')
    session['batch_selection'] = list(selected)
    evidence.write_session(api, root, out / 'session.json', session)
    from skill_baseline_scheduler import execute
    jobs = []
    for order, key in enumerate(selected):
        unit = units[key]
        directory = out / unit['skill'] / str(unit['index']) / str(len(unit['attempts']))
        binding = evidence.binding(api, session, snapshot, key, len(unit['attempts']))
        bank_key = bank_keys[unit['target']]
        jobs.append({'unit':key, 'target':unit['target'], 'directory':directory,
                     'binding':binding, 'budget_key':bank_key, 'order':order})
    def worker(job, slot):
        directory, binding = job['directory'], job['binding']
        channel_root = out / 'channels' / job['unit'].replace(':', '-')
        api._cleanup_io_path(channel_root, force=True).mkdir(parents=True, exist_ok=False)
        broker = api.TestChannel(root, channel_root, enrolled, candidate_path=api.path(root, candidate_reference['path']))
        broker.scratch = directory / 'scratch'
        refused = None
        with broker as channel:
            try:
                api.run_unit(root, job['target'], directory, channel, job['budget_key'], frozen=binding)
            except (OSError, ValueError, KeyError, TypeError) as error:
                # The historical session scan precedes output creation and
                # native reservation. Leave only this unit pending if its
                # leases unwound without a dispatch.
                if isinstance(error, evidence.SessionReadRefused) and not directory.exists():
                    bank = _bank_path(api, root, job['budget_key'])
                    lease = bank.parent/'.leases'/(job['budget_key']+'.json')
                    if not lease.exists() and (not bank.exists() or 'active_attempt' not in api.read_json(bank)):
                        refused = str(error)
                api._cleanup_io_path(directory, force=True).mkdir(parents=True, exist_ok=True)
                api.atomic(directory / 'controller-error.json', {
                    'schema':'toolchain.regression-controller-error.v1', 'unit':job['unit'],
                    'attempt':binding['attempt'], 'exception_type':type(error.__cause__ if isinstance(error,evidence.SessionReadRefused) else error).__name__,
                    'message':str(error)})
                if not refused and not (directory/'request.json').exists():
                    raise
        return directory, binding, refused
    def completed(job, result):
        directory, binding, refused = result
        if refused:
            session.setdefault('controller_errors', []).append({
                'unit':job['unit'], 'attempt':binding['attempt'], 'reason':refused,
                'source':_reference(api, root, directory/'controller-error.json')})
            evidence.write_session(api, root, out / 'session.json', session, replace=True)
            return
        unit = units[job['unit']]
        row = attempt(api, root, unit['target'], directory, binding)
        unit['attempts'].append(row)
        session['events'].append([job['unit'], len(unit['attempts'])-1])
        unit['state'] = _state(unit['attempts'])
        evidence.synchronize(session)
        evidence.write_session(api, root, out / 'session.json', session, replace=True)
        with _OUTPUT_LOCK:
            print(api.wire({'status':'frozen-unit', 'unit':job['unit'], 'outcome':row['outcome'],
                            'state':unit['state'], 'attempt':binding['attempt']}).decode(), flush=True)
    def scheduling_event(row):
        with api._cleanup_io_path(out / 'scheduling.jsonl', force=True).open('ab') as stream:
            stream.write(api.wire(row) + b'\n'); stream.flush(); os.fsync(stream.fileno())
    try:
        summary = execute(jobs, worker, completed, workers=profile['workers'],
                          parallel_targets=profile['parallel_targets'],
                          independent_targets=profile['independent_targets'],event=scheduling_event)
        api.atomic(out / 'scheduling-summary.json', summary)
    except BaseException:
        session['status'] = 'blocked'
        evidence.write_session(api, root, out / 'session.json', session, replace=True)
        raise
    if (evidence.read_candidate(api,root,session['candidate_ref']) != enrolled or
            context(api, root, enrolled, snapshot['extra_inputs'], execution=snapshot.get('execution')) != snapshot):
        session['status'] = 'blocked'
        evidence.write_session(api, root, out / 'session.json', session, replace=True)
        api.fail('frozen-context-changed-during-run')
    states = {u['state'] for u in units.values()}
    session['status'] = ('failed' if states & {'failed', 'confirmation-required'} else
                         'partial' if 'pending' in states else
                         'review-required' if 'review-required' in states else 'complete')
    evidence.write_session(api, root, out / 'session.json', session, replace=True)
    review = _review(api, root, session, retry_review)
    if review:
        session['retry_review'] = review
        if states <= {'passed', 'review-required'}:
            session['status'] = 'complete'
    evidence.write_session(api, root, out / 'session.json', session, replace=True)
    if session['status'] != 'complete':
        return {'status': session['status'], 'session': (out / 'session.json').relative_to(root).as_posix(),
                **({'controller_errors':session['controller_errors']} if session.get('controller_errors') else {}), 'authorizes': []}
    return {'status': 'frozen-measured-only', 'session': (out / 'session.json').relative_to(root).as_posix(), 'authorizes': []}


def measurement(api, root, location):
    session = validate_session(api, root, location, live=True)
    if session['status'] != 'complete' or any(u['state'] not in {'passed', 'review-required'} for u in session['units'].values()):
        api.fail('frozen-measurement-incomplete')
    review = _review(api, root, session, session.get('retry_review', {}).get('path'))
    if any(a['outcome']=='failed' for u in session['units'].values() for a in u['attempts']) and review is None:
        api.fail('frozen-retry-review-required')
    if review != session.get('retry_review'):
        api.fail('frozen-retry-review-changed')
    rows = {name: [] for name in session['candidate']['skills']}
    for name, skill in session['candidate']['skills'].items():
        for index, target in enumerate(skill['suite']['targets']):
            unit = session['units'][name + ':' + str(index)]
            last = unit['attempts'][-1]
            if last['outcome'] != 'passed': api.fail('frozen-final-attempt-not-successful')
            rows[name].append({'target':target,'nonce':last['nonce'],'source':last['source']['path'],
                               'sha256':last['source']['sha256'],'physical_execution_id':last['binding'].get('physical_execution_id'),
                               'coverage_obligation':name+':'+str(index)})
    return rows, {'session': _reference(api, root, api.path(root, location)),
                  'context_sha256': session['context_sha256'],
                  'prior_failed_attempts': evidence.failed_count(session),
                  'review': review}


def certificate(api, root, binding, destination):
    """Seal truthful prior-failure history alongside the normal success proofs."""
    rows, actual = measurement(api, root, binding['session']['path'])
    if actual != binding: api.fail('frozen-measurement-binding-changed')
    session = evidence.read_session(api, root, binding['session']['path'])
    payload = {'schema': evidence.CERTIFICATE,
               'candidate_sha256': session['candidate_sha256'], 'context_sha256': session['context_sha256'],
               'prior_failed_attempts': binding['prior_failed_attempts'], 'review': binding['review'],
               'review_payload': _read(api, root, binding['review']) if binding['review'] else None,
               'skills': {k: api.digest(api.wire(v)) for k,v in session['candidate']['skills'].items()},
               'units': session['units'], 'quality': 'prior-failures-retained' if binding['prior_failed_attempts'] else 'clean'}
    snapshot = _context_read(api, root, session['context'])
    payload.update(physical_groups=session['physical_groups'],coverage_subjects=evidence.coverage_subjects(api,session['candidate']),
                   execution=snapshot['execution'],producer_root=snapshot['root'],executable=snapshot['executable'])
    target = destination / 'continuation.json.gz'
    with gzip.open(api._cleanup_io_path(target, force=True), 'xb') as stream: stream.write(api.wire(payload))
    return {'path': target.relative_to(root).as_posix(), 'sha256': api.digest(api._cleanup_io_path(target, force=True).read_bytes()),
            'prior_failed_attempts': binding['prior_failed_attempts'], 'quality': payload['quality']}


def validate_certificate(api, root, value, admission=None):
    location = api.path(root, value['path'])
    if not location.is_relative_to(root / api.STORE) or api.digest(api._cleanup_io_path(location, force=True).read_bytes()) != value['sha256']:
        api.fail('frozen-certificate-corrupt')
    with gzip.open(api._cleanup_io_path(location, force=True), 'rb') as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024: api.fail('frozen-certificate-oversized')
    data = json.loads(raw)
    if (data.get('schema') not in {'toolchain.frozen-regression-certificate.v1', evidence.CERTIFICATE} or
            data.get('prior_failed_attempts') != value['prior_failed_attempts'] or data.get('quality') != value['quality']):
        api.fail('frozen-certificate-shape')
    if admission and data['skills'].get(admission['skill']) != api.digest(api.wire(admission['candidate_skill'])):
        api.fail('frozen-certificate-subject')
    if data.get('schema')==evidence.CERTIFICATE:
        evidence.verify_certificate(api,data,admission)
    if evidence.failed_count(data) != data['prior_failed_attempts']:
        api.fail('frozen-certificate-failure-count')
    for unit in data['units'].values():
        if len(unit['attempts']) > MAX_ATTEMPTS or _state(unit['attempts']) not in {'passed','review-required'}:
            api.fail('frozen-certificate-unconfirmed-history')

    failed = {k:data['units'][k] for k in evidence.representatives(data) if any(a['outcome']=='failed' for a in data['units'][k]['attempts'])}
    expected_quality = 'prior-failures-retained' if failed else 'clean'
    if data['quality'] != expected_quality:
        api.fail('frozen-certificate-quality')
    if failed:
        review = data.get('review_payload') or {}
        if (review.get('schema') != REVIEW or review.get('candidate_sha256') != data['candidate_sha256'] or
                review.get('context_sha256') != data['context_sha256'] or review.get('authorizes') != [] or
                set(review.get('units', {})) != set(failed) or not data.get('review')):
            api.fail('frozen-certificate-review')
        for key, unit in failed.items():
            row = review['units'][key]
            if (row.get('attempts_sha256') != api.digest(api.wire(unit['attempts'])) or
                    row.get('decision') != 'accept-recorded-intermittency' or
                    (not isinstance(row.get('impact_assessment'),str) or not row['impact_assessment'].strip()) or not row.get('protection_evidence')):
                api.fail('frozen-certificate-review-incomplete')

    return data


# ADR-0041/ADR-0062: current coverage orchestration, separate from frozen v1/v2.
def _bank_path(api, root, key):
    from skill_baseline_native_bridge import bank_root
    owner = root if key.startswith(('cycle-', 'receipt-')) else bank_root(api, root, key)
    return api.path(owner,'logs/workflow-unit-budgets/skill-baseline/'+key+'.json',exists=False)


def _cycle_bank_key(api,cycle,selector,group=None):
    identity={'cycle':cycle['id'],'manifest':cycle['manifest'],'selector':selector}
    if cycle.get('budget_unit')=='obligation-group.v1':
        if group is None:api.fail('regression-cycle-budget-group-required')
        # Stable members survive candidate edits; equivalent consumers share one bank.
        identity['members']=sorted(group['members'])
    return 'cycle-'+api.digest(api.wire(identity))


def _cycle_manifest(api,root,name):
    """ADR-0041: explicit new cost domain; old records are associations only."""
    import re
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):
        api.fail('regression-cycle-name')
    destination=api.path(root,'logs/skill-regression-cycles/'+name+'/manifest.json',exists=False)
    if destination.parent.exists():api.fail('regression-cycle-already-exists')
    sources=[];owners={str(root.resolve())}
    def owner_roots(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in {'producer_root','owner_root','budget_owner_root'} and isinstance(item,str):
                    path=Path(item)
                    if path.is_absolute() and path.exists():owners.add(str(path.resolve()))
                owner_roots(item)
        elif isinstance(value,list):
            for item in value:owner_roots(item)
    for directory,pattern in [('logs/frozen-regression-origins','*.json'),('logs/skill-regression-lineages','*.json'),
            ('logs/skill-regression-bank-links','*.jsonl'),('logs/skill-regression-bridges','*.json')]:
        for file in sorted((root/directory).glob(pattern)):
            sources.append(_reference(api,root,file))
            try:
                raw=api.read_json(file) if file.suffix=='.json' else [json.loads(line) for line in file.read_text(encoding='utf-8').splitlines() if line]
                owner_roots(raw)
                if isinstance(raw,dict) and directory.endswith('origins') and raw.get('session'):
                    session=api.path(root,raw['session']);sources.append(_reference(api,root,session));owner_roots(api.read_json(session))
            except (ValueError,OSError,KeyError,TypeError):
                # Old result metadata is retained, not promoted into this cycle.
                continue
    banks=[]
    for owner in sorted(owners):
        for file in sorted((Path(owner)/'logs/workflow-unit-budgets/skill-baseline').glob('*.json')):
            banks.append({'owner_root':owner,'path':file.relative_to(Path(owner)).as_posix(),'sha256':api.digest(file.read_bytes())})
    for file in sorted((root/'logs/skill-regression-cycles').glob('*/manifest.json')):sources.append(_reference(api,root,file))
    value={'schema':'toolchain.skill-verification-cycle.v1','id':name,'root':str(root),
        'budget_policy':{'unit':'obligation-group.v1','seconds_per_target':1800,'failures_per_target':2,'attempts_per_target':MAX_ATTEMPTS},
        'historical_sources':sources,'historical_banks':banks,'historical_owner_roots':sorted(owners),'authorizes':[]}
    api.atomic(destination,value)
    return {'id':name,'manifest':_reference(api,root,destination),'budget_unit':'obligation-group.v1'}


def _cycle_resource_guard(api,root,cycle,selector,resource_keys=()):
    """Only an actual shared resource lock crosses isolated execution roots."""
    manifest=_read(api,root,cycle['manifest'])
    if manifest.get('schema')!='toolchain.skill-verification-cycle.v1' or manifest.get('id')!=cycle['id'] or manifest.get('root')!=str(root) or manifest.get('budget_policy',{}).get('unit')!=cycle.get('budget_unit'):
        api.fail('regression-cycle-manifest-binding')
    # Same-root module/bank/resource ownership is acquired by the unchanged
    # coordinator and worker. A remote old reservation alone is not a conflict
    # with this root's private process, scratch directory or new cost domain.
    for owner in map(Path,manifest['historical_owner_roots']):
        if owner==root:continue
        folder=owner/'logs/workflow-unit-budgets/skill-baseline/.leases'
        for resource in resource_keys:
            if (folder/('resource-'+api.digest(api.wire(resource))+'.json')).exists():
                api.fail('regression-cycle-shared-resource-owner-held:'+resource)


def _lineage_path(api, root, target_id, cycle=None):
    folder='logs/skill-regression-cycles/'+cycle['id']+'/lineages/' if cycle else 'logs/skill-regression-lineages/'
    return api.path(root,folder+target_id+'.json',exists=False)


def _lineage(api, root, target_id, cycle=None):
    p=_lineage_path(api,root,target_id,cycle)
    if not p.exists():return {'schema':'toolchain.skill-regression-lineage.v1','target_id':target_id,
        'banks':[],'attempts':[],'authorizes':[]}
    value=api.read_json(p)
    from skill_baseline_native_bridge import LINEAGE, verify
    if not isinstance(value,dict) or (not isinstance(value.get('schema'),str) or value.get('schema') not in {'toolchain.skill-regression-lineage.v1', LINEAGE}) or value.get('target_id')!=target_id:
        api.fail('regression-lineage-shape')
    if ('selectors' in value and (not isinstance(value['selectors'],list) or any(not isinstance(s,str) for s in value['selectors']))):
        api.fail('regression-lineage-shape')
    attempts=value.get('attempts');banks=value.get('banks')
    if (not isinstance(attempts,list) or any(not isinstance(a,dict) or not isinstance(a.get('attempt_id'),str) or not isinstance(a.get('reference'),dict) or set(a['reference'])!={'path','sha256'} for a in attempts)
            or not isinstance(banks,list) or any(not isinstance(key,str) for key in banks)):
        api.fail('regression-lineage-shape')
    if value['schema']==LINEAGE:
        if not isinstance(value.get('legacy_origin'),dict):api.fail('regression-lineage-shape')
        verify(api,root,value['legacy_origin'])
    elif 'legacy_origin' in value:api.fail('regression-unversioned-legacy-prefix')
    if len({a['attempt_id'] for a in value['attempts']})!=len(value['attempts']):api.fail('regression-lineage-duplicate-attempt')
    return value


def _legacy_reviewed_prefix(api,root,history,review,*,live=True):
    from skill_baseline_native_bridge import verify,review_context_sha,ATTEMPT,FROZEN
    verify(api,root,history['legacy_origin'])
    value=_read(api,root,review);rows=history['attempts']
    if (value.get('schema')!='toolchain.regression-retry-review.v2'
            or value.get('authorizes')!=[] or value.get('target_id')!=history['target_id']
            or value.get('legacy_origin_sha256')!=api.digest(api.wire(history['legacy_origin']))
            or (not isinstance(value.get('impact_assessment'),str) or not value['impact_assessment'].strip()) or not value.get('protection_evidence')):
        api.fail('bridge-retry-review-binding')
    for ref in value['protection_evidence']:_read(api,root,ref)
    for count in range(2,len(rows)+1):
        prefix=rows[:count]
        if value.get('attempts_sha256')==api.digest(api.wire(prefix)):
            confirmations=[]
            for row in prefix[-2:]:
                _require_authenticated_attempt(api,row)
                original=evidence.verify_attempt(api,root,row['reference'])
                if (original['schema']!=ATTEMPT or row['attempt_id']!=original['binding']['attempt_id']
                        or original['binding']['budget_owner']['origin']!=history['legacy_origin']):
                    api.fail('bridge-confirmation-original-owner-binding')
                for gid,group in original['groups'].items():
                    if (group['row']['target_id']!=history['target_id']
                            or original['projections'][gid]['evidence_state']!='passed'
                            or not evidence.group_inputs_stable(original,gid)):
                        api.fail('bridge-confirmation-incomplete')
                if (live and history['legacy_origin']['current_mode']==FROZEN
                        and 'execution_stability' not in original):
                    api.fail('bridge-confirmation-frozen-end-boundary-missing')
                confirmations.append(original)
            if len({a['binding']['attempt_id'] for a in confirmations})!=2:
                api.fail('bridge-two-distinct-confirmations-required')
            last=confirmations[-1]
            if ([r['state'] for r in prefix[-2:]]!=['passed','passed']
                    or value.get('candidate_sha256')!=last['binding']['candidate_sha256']
                    or value.get('context_sha256')!=review_context_sha(api,last)):
                api.fail('bridge-two-confirmations-or-current-review-binding')
            return count
    api.fail('bridge-retry-review-binding')


def _reviewed_prefix(api,root,history,*,live=True):
    """Immutable bridge closure precedes ordinary independent v3 event reviews."""
    review=history.get('review');rows=history['attempts'];closed=0
    if 'legacy_origin' in history:
        legacy_review=history.get('legacy_review')
        if legacy_review:closed=_legacy_reviewed_prefix(api,root,history,legacy_review,live=live)
        if review and _read(api,root,review).get('schema')=='toolchain.regression-retry-review.v2':
            if legacy_review and review!=legacy_review:api.fail('bridge-closed-review-replacement')
            return _legacy_reviewed_prefix(api,root,history,review,live=live)
        if review and not closed:api.fail('bridge-retry-review-binding')
    if not review:return closed
    value=_read(api,root,review)
    if (value.get('schema')!=REVIEW or value.get('authorizes')!=[]
        or value.get('target_id')!=history['target_id']
        or (not isinstance(value.get('impact_assessment'),str) or not value['impact_assessment'].strip())
        or not value.get('protection_evidence')):api.fail('regression-retry-review-binding')
    for ref in value['protection_evidence']:_read(api,root,ref)
    for count in range(closed+3,len(rows)+1):
        prefix=rows[:count]
        if value.get('attempts_sha256')==api.digest(api.wire(prefix)):
            if [r['state'] for r in prefix[-2:]]!=['passed','passed'] or not any(r['state']!='passed' for r in prefix[closed:]):
                api.fail('regression-two-confirmations-required')
            return count
    api.fail('regression-retry-review-binding')


def _require_authenticated_attempt(api,row):
    # ADR-0041: observations reserve history; only the shared verifier grants proof.
    if 'observation' in row:api.fail('regression-attempt-awaiting-authentication')


def _logical_scope(api,root,history,candidate_sha256,*,members=None):
    """ADR-0041: archive identity does not grant lifetime budget authority.

    A new candidate cannot hide a still-unresolved failure. Completed distinct
    logical units retain their banks and costs without consuming the new unit.
    """
    rows=history['attempts']
    for row in rows:_require_authenticated_attempt(api,row)
    originals=[evidence.read_lineage_attempt(api,root,r['reference']) for r in rows]
    for row,original in zip(rows,originals):
        group=next((g for g in original['groups'].values() if g['row']['target_id']==history['target_id']),None)
        if (group is None or row['attempt_id']!=original['binding']['attempt_id']
            or row['state']!=('incomplete' if not evidence.group_inputs_stable(original,group['group_id'])
                else original['projections'][group['group_id']]['evidence_state'])):
            api.fail('regression-lineage-projection')
    closed=_reviewed_prefix(api,root,history)
    if 'legacy_origin' in history and not closed:
        prefix=history['legacy_origin']
        legacy=[{'state':a['outcome'],'attempt_id':a['nonce'],'legacy_schema':'frozen-v2'} for a in prefix['legacy_attempts']]
        return legacy+rows,{prefix['bank_key']},0
    eligible={i for i,original in enumerate(originals) if members is None or any(
        g['row']['target_id']==history['target_id'] and set(g['members']).intersection(members)
        for g in original['groups'].values())}
    bad=next((i for i in range(closed,len(rows)) if i in eligible and rows[i]['state']!='passed'),None)
    if bad is not None:
        origin=originals[bad]['binding']['candidate_sha256']
        start=closed if history.get('legacy_origin') else 0
        selected=[i for i in range(start,bad) if originals[i]['binding']['candidate_sha256']==origin]+list(range(bad,len(rows)))
    else:
        start=closed if history.get('legacy_origin') else 0
        selected=[i for i,a in enumerate(originals) if i>=start and a['binding']['candidate_sha256']==candidate_sha256]
    selected=[i for i in selected if i in eligible]
    banks=set()
    for i in selected:
        original=originals[i]
        for gid,group in original['groups'].items():
            if group['row']['target_id']==history['target_id']:banks.add(original['budget_keys'][gid])
    return [rows[i] for i in selected],banks,bad



def _legacy_success_owner_guard(api,root,obligation,item):
    original=evidence.verify_legacy_success(api,root,item['attempt'])
    session=original['legacy_session'];selector=obligation['selector']
    if obligation['consumer'] not in {m['skill'] for m in session['physical_groups'][item['attempt']['unit']]['members']}:
        api.fail('legacy-success-consumer-missing')
    selected_key=evidence.budget_keys(api,session['candidate'],[original['target']],api.platform_key())[original['target']]
    if _bank_path(api,root,selected_key).exists():
        unit=session['units'][item['attempt']['unit']]
        end_ref=(unit['attempts'][-1]['artifacts']['budget-end.json'] if any(
            a['outcome']=='failed' for a in unit['attempts']) else original['artifacts']['budget-end.json'])
        end=_read(api,root,end_ref)
        if api.read_json(_bank_path(api,root,selected_key))!=end:api.fail('legacy-success-budget-changed-or-unsettled')
    else:api.fail('legacy-success-current-bank-unavailable')
    lease=root/'logs/workflow-unit-budgets/skill-baseline/.leases'/(selected_key+'.json')
    if lease.exists():api.fail('legacy-success-original-owner-held')
    for link in known_banks(api,root,selector,obligation['target_id']):
        if link.get('read_only_failure') or link.get('applicable_failure') or link.get('owner_held'):
            api.fail('legacy-success-related-failure-or-owner')
        file=_bank_path(api,root,link['bank_key'])
        if not file.exists():api.fail('legacy-success-associated-bank-unavailable')
        bank=api.read_json(file)
        if 'active_attempt' in bank or (bank.get('failures') and not link.get('resolved_by_original_owner')):
            api.fail('legacy-success-related-failure-or-reservation')

def _verify_lineage_budgets(api,root,history,target_id,*,live=True,required_cycle=None,verified_attempt=None):
    """Verify original chains without granting reuse or closing a failure."""
    rows=history['attempts'];legacy=history.get('legacy_origin');original=None
    folded={legacy['bank_key']:legacy['base_banks'][legacy['bank_key']]} if legacy else {}
    for row in rows:
        _require_authenticated_attempt(api,row)
        original=(verified_attempt[1] if verified_attempt and row['reference']==verified_attempt[0]
                  else evidence.read_lineage_attempt(api,root,row['reference']))
        if required_cycle is not None and (original['binding'].get('verification_cycle')!=required_cycle
                or original['binding'].get('producer_root')!=str(root)):
            api.fail('regression-adopted-lineage-cycle')
        if row['attempt_id']!=original['binding']['attempt_id']:api.fail('regression-lineage-attempt-binding')
        group=next((g for g in original['groups'].values() if g['row']['target_id']==target_id),None)
        if group is None or row['state']!=('incomplete' if not evidence.group_inputs_stable(original,group['group_id']) else original['projections'][group['group_id']]['evidence_state']):
            api.fail('regression-lineage-projection')
        key=original['budget_keys'][group['group_id']]
        first=key==original['binding']['budget_keys'][0]
        start_name='budget-start.json' if first else 'budget-start-'+key+'.json'
        end_name='budget-end.json' if first else 'budget-end-'+key+'.json'
        if not {start_name,end_name}<=set(original['artifacts']):api.fail('regression-budget-proof-missing')
        start=_read(api,root,original['artifacts'][start_name]);end=_read(api,root,original['artifacts'][end_name])
        previous=start['prior']
        if key in folded and previous!=folded[key]:api.fail('regression-budget-chain-broken')
        if (set(previous)!={'spent','failures'} or set(end)!={'spent','failures'}
            or not 0<=previous['spent']<=end['spent']<=1800
            or previous['failures']>=2 or previous['spent']>=1800
            or end['failures'] not in {previous['failures'],previous['failures']+1}
            or start['active_attempt']['nonce']!=original['nonce']):api.fail('regression-budget-proof-invalid')
        folded[key]=end
    if live:
        for key,end in folded.items():
            if api.read_json(_bank_path(api,root,key))!=end:api.fail('regression-budget-changed-or-unsettled')
    return original


def verify_lineage_claim(api, root, obligation, item, *, live=True, sealed=None,sealed_origin=None,separate_members=False,verified_attempt=None):
    """A later failure/unknown beats an earlier green; no candidate reset."""
    if item['attempt'].get('schema')=='toolchain.regression-external-attempt-reference.v1':
        from skill_regression_orchestrator import original_reference,guard_reuse_history
        producer,original=original_reference(api,root,item['attempt'])
        guard_reuse_history(api,producer,obligation)
        return verify_lineage_claim(api,producer,obligation,{**item,'attempt':original},live=live)
    native=(verified_attempt[1] if verified_attempt and item['attempt']==verified_attempt[0]
            else evidence.read_lineage_attempt(api,root,item['attempt']))
    cycle=native.get('binding',{}).get('verification_cycle')
    if live and cycle:_cycle_resource_guard(api,root,cycle,obligation['selector'])
    if live and not cycle:
        from skill_baseline_native_bridge import guard_linked_failures
        guard_linked_failures(api,root,obligation.get('selector'),obligation['target_id'])
    legacy_success=item['attempt'].get('schema')==evidence.LEGACY_SUCCESS_REFERENCE
    if legacy_success and live:_legacy_success_owner_guard(api,root,obligation,item)
    if sealed_origin is not None:
        from skill_regression_modes import current_cycle
        if (not isinstance(sealed_origin,dict) or
                set(sealed_origin)!={'cycle','target_id','attempt','attempt_id','lineage'}
                or not cycle or sealed_origin['cycle']!=cycle or current_cycle(api,root,cycle['id'])!=cycle
                or native['binding'].get('producer_root')!=str(root)
                or sealed_origin['target_id']!=obligation['target_id']
                or sealed_origin['attempt']!=item['attempt'] or sealed_origin['attempt_id']!=item['attempt_id']):
            api.fail('regression-adopted-lineage-binding')
        history=sealed_origin['lineage']
        if (not isinstance(history,dict) or history.get('target_id')!=obligation['target_id']
                or not any(row.get('attempt_id')==item['attempt_id'] and row.get('reference')==item['attempt']
                           for row in history.get('attempts',[]))
                or (live and _lineage(api,root,obligation['target_id'],cycle)!=history)):
            api.fail('regression-adopted-lineage-proof')
    else:
        history=_lineage(api,root,obligation['target_id'],cycle) if sealed is None else sealed
    rows=history['attempts']
    legacy=history.get('legacy_origin')
    if legacy:
        from skill_baseline_native_bridge import verify, idle
        verify(api,root,legacy)
        if live:idle(api,root,legacy)
    original=_verify_lineage_budgets(api,root,history,obligation['target_id'],live=live,
        required_cycle=cycle if sealed_origin is not None else None,verified_attempt=verified_attempt)
    if separate_members and cycle and cycle.get('budget_unit')=='obligation-group.v1' and any(
            row['state']!='passed' for row in rows):
        member=item.get('equivalent_source_obligation',obligation['obligation_id'])
        rows=[row for row in rows if any(member in group['members'] for group in
            evidence.read_lineage_attempt(api,root,row['reference'])['groups'].values())]
    matching=[i for i,row in enumerate(rows) if row['attempt_id']==item['attempt_id']]
    if not matching and not legacy_success:api.fail('regression-claim-lineage-missing')
    position=matching[-1] if matching else -1
    if any(row['state']!='passed' for row in rows[position+1:]):api.fail('regression-later-failure-or-unknown')
    closed=_reviewed_prefix(api,root,history,live=live) if rows is history['attempts'] else 0
    if (legacy and not closed) or any(r['state']!='passed' for r in rows[closed:]):
        if len(rows)<(2 if legacy else 3) or [r['state'] for r in rows[-2:]]!=['passed','passed']:
            api.fail('regression-two-confirmations-required')
        api.fail('regression-retry-review-required')
    if live and not cycle:
        related=_related_v3_banks(api,root,(obligation.get('selector') or next((g['selector'] for g in original['groups'].values() if g['row']['target_id']==obligation['target_id']),'')),obligation['target_id'])
        if any(r.get('applicable_failure') or r.get('owner_held') or (_bank_path(api,root,r['bank_key']).exists() and 'active_attempt' in api.read_json(_bank_path(api,root,r['bank_key']))) for r in related):
            api.fail('regression-overlapping-v3-failure-or-owner')
        for key in history['banks']:
            file=_bank_path(api,root,key)
            if not file.exists():continue
            bank=api.read_json(file)
            if 'active_attempt' in bank:api.fail('regression-unsettled-lineage')
    return native


def _run_read(api,root,location=None,*,reference=None):
    """ADR-0041: bounded full-catalog RUN payload, not a generic JSON limit."""
    if reference is not None and (not isinstance(reference,dict) or set(reference)!={'path','sha256'}):
        api.fail('frozen-reference-shape')
    if location is None and reference is not None:location=reference['path']
    root=Path(root);file=api.path(root,location)
    if not file.is_relative_to(root/'logs'):api.fail('regression-run-location')
    with api._cleanup_io_path(file,force=True).open('rb') as stream:
        raw=stream.read(64*1024*1024+1)
    if len(raw)>64*1024*1024:api.fail('regression-run-oversized')
    if reference is not None and api.digest(raw)!=reference['sha256']:
        api.fail('frozen-reference-changed')
    value=json.loads(raw.decode('utf-8'))
    if not isinstance(value,dict) or value.get('schema')!=evidence.RUN:
        api.fail('regression-unknown-run-schema')
    return value


def regression_status(api, root, location):
    if isinstance(location, str) and location.startswith('logs/skill-regression-receipt-successors/'):
        from skill_regression_orchestrator import read_receipt_successor
        return read_receipt_successor(api, Path(root).resolve(), location)
    return _run_read(api,root,location)


def regression_observe(api,root,location,trigger):
    """Read the same new-run state and persist notification dedup separately."""
    state=regression_status(api,root,location)
    file=api.path(root,str(Path(location).parent/'observation.json').replace('\\','/'),exists=False)
    prior=api.read_json(file) if file.exists() else {'ready_event_ids':[],'checks':0}
    if prior.get('run_id',state['run_id'])!=state['run_id']:api.fail('regression-observer-run-mismatch')
    ready=state['notifications']['ready_event_id'];ids=list(prior['ready_event_ids'])
    if ready is not None and ready not in ids:ids.append(ready)
    value={'schema':'toolchain.skill-regression-observation.v1','run_id':state['run_id'],
        'ready_event_ids':ids,'checks':prior['checks']+1,'last_trigger':trigger,
        'delivery':'not-configured','authorizes':[]}
    api.atomic(file,value,replace=file.exists())
    return value


def regression_control(api, root, location, action):
    if action not in {'pause','cancel'}:api.fail('regression-control-action')
    state=regression_status(api,root,location)
    if state['state']=='terminal':return {'status':'already-terminal','reason':state['terminal_reason'],'authorizes':[]}
    control=api.path(root,str(Path(location).parent/'control.json').replace('\\','/'),exists=False)
    request={'schema':'toolchain.skill-regression-control.v1','run_id':state['run_id'],'action':action,'authorizes':[]}
    if control.exists():
        if api.read_json(control)!=request:api.fail('regression-control-already-requested')
    else:_exclusive(api,control,request)
    return {'status':'stopping','action':action,'run_id':state['run_id'],'authorizes':[]}


def _result_views(plan_, claims):
    views={role:{'state':'ready','obligations':[],'results':{}} for role in ('primary','component','incidental')}
    for oid,obligation in plan_['obligations'].items():
        result=claims.get(oid,{'evidence_state':'incomplete','origin':'none','cause':'unknown',
            'affected_obligations':[oid],'references':[],'next_action':'run-associated-target'})
        view=views[obligation['role']];view['obligations'].append(oid);view['results'][oid]=result
        if result['evidence_state']!='passed':
            view['state']='failed' if result['evidence_state']=='failed' or view['state']=='failed' else 'incomplete'
    ready=all(v['state']=='ready' for role,v in views.items() if role!='incidental')
    return views, ready


class _TargetBlocked(ValueError):
    pass


def _scope_lease_key(api,selector):
    # Every new entry path uses the existing exclusive owner for module scope.
    return 'scope-'+api.digest(api.wire(selector.split('::',1)[0]))


def _owned_terminal_facts(api,root,out):
    requests=list(out.glob('*/request.json'))
    unknown=False;started=0
    for request in requests:
        directory=request.parent;exit_file=directory/'exit.json'
        if (directory/'process.json').exists():started+=1
        if not exit_file.exists():unknown=True;continue
        value=api.read_json(exit_file)
        if value.get('cleanup')!='confirmed' or value.get('reader_complete') is not True:unknown=True
    return {'state':'unknown' if unknown else 'cleanup-confirmed' if requests else 'not-started',
        'processes_started':started,'raw_requests':len(requests)}


@contextmanager
def _finalize_coordinator(api,root,out,state):
    """Every persisted coordinator exit has an honest terminal/owner record."""
    try:yield
    except BaseException as error:
        try:facts=_owned_terminal_facts(api,root,out)
        except (OSError,ValueError,KeyError,TypeError):facts={'state':'unknown','processes_started':None}
        state.update(state='terminal',terminal_reason='unknown' if facts['state']=='unknown' else 'coordinator-error')
        state['process_owner'].update(facts);state['coordinator_error']={'type':type(error).__name__}
        state['views'],_= _result_views(state['plan'],state['claims'])
        api.atomic(out/'run.json',state,replace=(out/'run.json').exists())
        raise


def regression_run(api, root, names, selectors, out_name, *, resume_from=None, workers=3,
                   batch=True, retry_review=None, fresh_baseline=False, new_cycle=None,
                   execution_policy=None, reuse_references=None, expected_checkout=None, existing_cycle=None,
                   reuse_evidence_roots=(), composition_continuation=None, composition_start=None):
    """Single coordinator writer; ordinary controls never require an LLM."""
    from contextlib import ExitStack
    from skill_baseline_scheduler import LEASES, budget_lease, execute, inherit_owner_leases
    root=Path(root)
    mode=(execution_policy or {}).get('mode')
    composition=composition_continuation
    seed=composition_start
    scoped=composition or seed
    if seed and (mode!='reuse' or workers!=1 or batch or not new_cycle or
                 any((composition,resume_from,existing_cycle,retry_review))):
        api.fail('regression-composition-start-options')
    if composition and (mode!='reuse' or workers!=1 or batch or resume_from or new_cycle
                        or existing_cycle or retry_review or reuse_references):
        api.fail('regression-composition-continuation-options')
    if execution_policy is not None:
        from skill_regression_modes import git_state,validate_execution_policy
        validate_execution_policy(api,execution_policy,names)
        checkout=git_state(api,root,require_clean=execution_policy['mode']=='reuse')
        if expected_checkout is not None and checkout!=expected_checkout:api.fail('regression-orchestration-checkout-changed')
        if resume_from or (not composition and bool(new_cycle)==bool(existing_cycle)):
            api.fail('regression-orchestration-cycle-required')
        if mode in {'clean','fresh-shared'} and existing_cycle:api.fail('regression-'+mode+'-requires-new-cycle')
        if mode in {'clean','fresh-shared'} and reuse_references:api.fail('regression-'+mode+'-forbids-evidence-sources')
    elif reuse_references or expected_checkout is not None or existing_cycle:api.fail('regression-orchestration-policy-required')
    if reuse_evidence_roots:
        if not execution_policy or execution_policy['mode']!='reuse':api.fail('regression-external-reference-reuse-only')
        from skill_regression_orchestrator import readonly_evidence_roots
        reuse_evidence_roots=[producer for producer,_ in readonly_evidence_roots(api,root,reuse_evidence_roots)]
    selected_cycle=None
    if existing_cycle:
        from skill_regression_modes import current_cycle
        selected_cycle=current_cycle(api,root,existing_cycle)
    if not selectors:api.fail('regression-explicit-targets-required')
    from skill_baseline_native_bridge import descriptors, idle, related, require_ready, ATTEMPT as BRIDGE_ATTEMPT, OWNER
    if composition:
        saved=composition['run']
        plan_=saved['plan']
    else:
        plan_=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=execution_policy,
            verification_cycle=selected_cycle,reuse_evidence_roots=reuse_evidence_roots)
    if scoped:
        scoped_groups=composition['marker']['groups'] if composition else seed['groups']
        selected_groups={gid:plan_['physical_groups'][gid] for gid in scoped_groups}
        chosen={oid for group in selected_groups.values() for oid in group['members']}
    if seed:
        if (plan_['coverage_request_id']!=seed['coverage_request_id']
                or {oid:c['attempt'] for oid,c in seed['retained'].items()}!=(reuse_references or {})):
            api.fail('regression-composition-start-plan-drift')
        from skill_regression_orchestrator import validate_composition_retained
        validate_composition_retained(api,root,plan_,seed['retained'],None)
    launch_preflight=None
    if execution_policy is not None:
        fresh_selectors=sorted({o['selector'] for oid,o in plan_['obligations'].items()
            if (oid in chosen if scoped else oid not in (reuse_references or {}))})
        if execution_policy['mode']=='clean' or fresh_selectors:
            from skill_regression_modes import require_ready
            launch_preflight=require_ready(api,root,names,fresh_selectors or selectors)
    enrolled=api.candidate(root,names);pointer=api.current(root)
    previous=regression_status(api,root,resume_from) if resume_from else None
    if previous and previous.get('plan',{}).get('execution_policy') and execution_policy is None:
        api.fail('regression-orchestration-resume-requires-mode-owner')
    if previous and previous['state']!='terminal':api.fail('regression-previous-owner-not-terminal')
    if previous and previous['terminal_reason'] in {'unknown','blocked'}:
        api.fail('regression-previous-process-or-cleanup-unknown')
    # Resume preserves its baseline mode and existing parent-bound proof chain.
    if previous and new_cycle:api.fail('regression-cycle-new-run-only')
    cycle=previous.get('verification_cycle') if previous else (_cycle_manifest(api,root,new_cycle) if new_cycle else selected_cycle)
    if composition:cycle=saved['verification_cycle']
    if previous:fresh_baseline=previous.get('fresh_baseline',False)
    if cycle:fresh_baseline=True
    if existing_cycle:fresh_baseline=False  # Reuse only this cycle's native lineage.
    if composition:fresh_baseline=saved['fresh_baseline']
    def read_lineage(tid):return _lineage(api,root,tid,cycle)
    def lineage_path(tid):return _lineage_path(api,root,tid,cycle)
    baseline_run_ids=set();cursor=previous
    while fresh_baseline and cursor and cursor.get('fresh_baseline'):
        baseline_run_ids.add(cursor['run_id'])
        cursor=_run_read(api,root,reference=cursor['parent']) if cursor.get('parent') else None
    out=api.path(root,out_name,exists=False)
    if not out.is_relative_to(root/'logs') or out.exists():api.fail('regression-fresh-logs-output-required')
    if execution_policy is not None and git_state(api,root,require_clean=execution_policy['mode']=='reuse')!=checkout:
        api.fail('regression-orchestration-checkout-changed')
    api._cleanup_io_path(out,force=True).mkdir(parents=True)
    if launch_preflight is not None:api.atomic(out/'launch-preflight.json',launch_preflight)
    run_id=saved['run_id'] if composition else api.secrets.token_hex(24)
    candidate_ref=saved['candidate_ref'] if composition else evidence.store_candidate(api,root,enrolled)
    if composition and (pointer!=saved['predecessor'] or evidence.read_candidate(api,root,candidate_ref)!=enrolled):
        api.fail('regression-composition-candidate-drift')
    origin={'schema':'toolchain.skill-regression-run-origin.v1','run_id':run_id,
        'candidate_sha256':api.digest(api.wire(enrolled)),'coverage_request_id':plan_['coverage_request_id'],
        'predecessor':pointer,'fresh_baseline':fresh_baseline,'verification_cycle':cycle,'authorizes':[]}
    if composition:
        if composition['origin']!=origin:api.fail('regression-composition-origin-drift')
        api.atomic_bytes(out/'run-origin.json',composition['origin_bytes'])
    else:
        api.atomic(out/'run-origin.json',origin)
    api.atomic(out/'plan.json',plan_)
    claims={oid:{'evidence_state':'incomplete','origin':'none','cause':'unknown',
        'affected_obligations':[oid],'references':[],'reasons':['unsupported-execution-context'],
        'next_action':'diagnose-execution-context','authorizes':[]}
        for oid,o in plan_['obligations'].items() if o['execution_context']}
    claims.update({oid:evidence.unavailable_claim(api,o) for oid,o in plan_['obligations'].items()
        if evidence.inputs_unavailable(api,o['input_contract'])})
    if composition:
        claims={oid:claim for oid,claim in saved['claims'].items() if oid not in chosen}
        claims.update({oid:evidence.unavailable_claim(api,plan_['obligations'][oid]) for oid in chosen
            if evidence.inputs_unavailable(api,plan_['obligations'][oid]['input_contract'])})
    if seed:claims.update(seed['retained'])
    groups=selected_groups if scoped else plan_['physical_groups']
    new_attempts=[];physical_observations=[];authenticated_attempts=[]
    state={'schema':evidence.RUN,'run_id':run_id,'state':'planned','terminal_reason':None,'fresh_baseline':fresh_baseline,'verification_cycle':cycle,
        'plan':plan_,'candidate_ref':candidate_ref,'predecessor':pointer,
        'parent':_reference(api,root,api.path(root,resume_from)) if previous else None,
        'claims':claims,'attempts':new_attempts,'process_owner':{'pid':os.getpid(),'state':'not-started','processes_started':0},
        'notifications':{'delivery':'not-configured','fallback_interval_seconds':300,'ready_event_id':None},
        'upload':{'status':'not-applicable','reason':'No upload chain exists'},'authorizes':[]}
    if seed:
        state['composition_start']={key:seed[key] for key in ('plan_id','coverage_request_id','groups')}
    control_timing={'run_state_write_seconds':0.0,'result_processing_inclusive_seconds':0.0,
                    'attempt_and_lineage_inclusive_seconds':0.0,
                    'observer_seconds':0.0}
    def save():
        state['views'],ready=_result_views(plan_,claims)
        ready=ready and not plan_['unknown_selectors']
        if ready and not execution_policy and state['notifications']['ready_event_id'] is None:
            state['notifications']['ready_event_id']=api.digest(api.wire({'run':run_id,'claims':claims}))
            # A persisted independent result is available while incidental work runs.
            api.atomic(out/'primary-ready.json',{'schema':evidence.SCOPED_RESULT,'plan':plan_,
                'candidate_sha256':api.digest(api.wire(enrolled)),
                'run_origin':_reference(api,root,out/'run-origin.json'),'policy':api.policy(root),'claims':{k:v for k,v in claims.items() if plan_['obligations'][k]['required']},
                'lineages':{tid:read_lineage(tid) for tid in {o['target_id'] for o in plan_['obligations'].values() if o['required']}},'authorizes':[]})
        # ADR-0041: persist backing claims before advertising their measurement.
        started=time.monotonic()
        api.atomic(out/'run.json',state,replace=(out/'run.json').exists())
        control_timing['run_state_write_seconds']+=time.monotonic()-started
        if ready and not execution_policy:_write_ready_measurement(api,root,out,enrolled,pointer,plan_,claims)
    # The controller claim is never stolen by PID or time. A crash keeps it.
    state['views'],_=_result_views(plan_,claims)
    if not composition:api.atomic(out/'run.json',state)
    with _finalize_coordinator(api,root,out,state), ExitStack() as ownership:
        owned_banks=set();module_banks={};blocked_tids=set()
        ownership.enter_context(budget_lease(api,root,'run-'+run_id,out_name,retain_banks=owned_banks))
        if composition:
            marker=composition['marker']
            parent=api.path(root,marker['parent']['path'])
            result=api.path(root,marker['parent_result']['path'])
            if (_reference(api,root,parent)!=marker['parent']
                    or _reference(api,root,result)!=marker['parent_result']
                    or api.digest((parent.parent/'run-origin.json').read_bytes())!=marker['origin_sha256']
                    or (out/'run.json').relative_to(root).as_posix()!=marker['run']):
                api.fail('regression-composition-parent-drift')
            marker_file=out.parent/'continuation.json'
            _exclusive(api,marker_file,marker)
            state['composition_continuation']=_reference(api,root,marker_file)
            api.atomic(out/'run.json',state)
        def block(gid,reason):
            group=groups[gid]
            affected=[oid for g in groups.values() if g['row']['target_id']==group['row']['target_id'] for oid in g['members']]
            for oid in affected:
                if claims.get(oid,{}).get('evidence_state')=='unavailable':
                    claims[oid]['reasons']=sorted(set(claims[oid]['reasons'])|{reason})
                    continue
                claims[oid]={'evidence_state':'incomplete','origin':'none','cause':'unknown',
                    'affected_obligations':affected,'references':[],'reasons':[reason],
                    'next_action':'diagnose-associated-blocker','authorizes':[]}
        for selector in sorted({g['selector'].split('::',1)[0] for g in groups.values()}):
            keys=module_banks.setdefault(selector,set())
            try:ownership.enter_context(budget_lease(api,root,_scope_lease_key(api,selector),out_name,retain_banks=keys))
            except FileExistsError:
                for gid,g in groups.items():
                    if g['selector'].split('::',1)[0]==selector:
                        block(gid,'overlapping-scope-owner-held');blocked_tids.add(g['row']['target_id'])
        lineages={}
        for group in groups.values():
            tid=group['row']['target_id']
            if tid in lineages or tid in blocked_tids or evidence.inputs_unavailable(api,group['input_contract']):continue
            try:
                if not cycle and group.get('bridge_blocker'):api.fail(group['bridge_blocker']['reasons'][0])
                for d in ([] if cycle else descriptors(api,root)):
                    if not related(d,target_ids={tid},selector=group['selector']):continue
                    require_ready(api,d)
                    history=read_lineage(d['target_id'])
                    if not _reviewed_prefix(api,root,history) and (d['target'] not in selectors or any(
                            s!=d['target'] and _scope_overlaps(d['target'],s) for s in selectors)):
                        api.fail('bridge-exact-original-unit-required')
                    if not set(d['subjects'])<=set(names):api.fail('bridge-original-consumer-domain-required')
                    idle(api,root,d)
                if execution_policy and execution_policy['mode']=='reuse':
                    from skill_regression_orchestrator import guard_reuse_history
                    guard_reuse_history(api,root,next(plan_['obligations'][oid] for oid in group['members']),executing_cycle=cycle)
                    from skill_regression_orchestrator import guard_related_root,original_reference
                    originals={str(original_reference(api,root,reuse_references[oid])[0])
                        for oid in group['members'] if oid in (reuse_references or {})}
                    selected_source=(next(iter(originals)) if len(originals)==1
                        and all(oid in (reuse_references or {}) for oid in group['members']) else None)
                    for producer in reuse_evidence_roots:
                        guard_related_root(api,root,producer,next(plan_['obligations'][oid] for oid in group['members']),
                            selected_source=selected_source)
                lineage=read_lineage(tid)
                retained=set()
                try:ownership.enter_context(budget_lease(api,root,'lineage-'+(cycle['id']+'-' if cycle else '')+tid,out_name,retain_banks=retained))
                except FileExistsError:
                    block(group['group_id'],'overlapping-scope-owner-held');blocked_tids.add(tid);continue
                if retry_review:
                    try:
                        review=api.path(root,retry_review);value=api.read_json(review)
                        if value.get('target_id')==tid:
                            candidate_view={**lineage,'review':_reference(api,root,review)}
                            if ('legacy_origin' in lineage and lineage.get('review')
                                    and _read(api,root,lineage['review']).get('schema')=='toolchain.regression-retry-review.v2'):
                                candidate_view['legacy_review']=lineage['review']
                            _logical_scope(api,root,candidate_view,api.digest(api.wire(enrolled)))
                            _reviewed_prefix(api,root,candidate_view)
                            lineage=candidate_view
                    except (OSError,ValueError,KeyError,TypeError):
                        block(group['group_id'],'regression-retry-review-binding');blocked_tids.add(tid);continue
                linked=[] if cycle else known_banks(api,root,group['selector'],tid)
                if cycle:_cycle_resource_guard(api,root,cycle,group['selector'])
                if any(r.get('read_only_failure') for r in linked):
                    api.fail('regression-related-original-failure-needs-owner-confirmation')
                if 'primary_bank' not in lineage:
                    exact=next((row['bank_key'] for row in linked if row['selector']==group['selector']),None)
                    lineage['primary_bank']=(_cycle_bank_key(api,cycle,group['selector'],group) if cycle else exact) or evidence.budget_keys(api,enrolled,[group['selector']],api.platform_key())[group['selector']]
                banks=list(dict.fromkeys([lineage['primary_bank'],*lineage['banks'],*[row['bank_key'] for row in linked]]))
                lineage['banks']=banks;lineage['original_bank_links']=linked
                lineage['selectors']=sorted(set(lineage.get('selectors',[]))|{group['selector']})
                lineage['_retained_banks']=retained
                # Runtime-only lease tracking never enters a persistent lineage.
                payload={k:v for k,v in lineage.items() if k!='_retained_banks'}
                api.atomic(lineage_path(tid),payload,replace=lineage_path(tid).exists())
                lineages[tid]=lineage
            except (ValueError,OSError,KeyError,TypeError) as error:
                block(group['group_id'],str(error));blocked_tids.add(tid);continue
        for oid,obligation in plan_['obligations'].items():
            if scoped or oid in claims or obligation['execution_context'] or obligation['target_id'] in blocked_tids:continue
            lineage=lineages[obligation['target_id']]
            if oid in (reuse_references or {}):
                item=evidence.claim(api,root,plan_,obligation,reuse_references[oid],live=True)
                if item['evidence_state']!='passed':api.fail('regression-reuse-source-no-longer-applicable')
                verify_lineage_claim(api,root,obligation,item)
                claims[oid]=item;continue
            if fresh_baseline:
                prior=previous.get('claims',{}).get(oid,{}) if previous else {}
                references=[prior['attempt']] if prior.get('evidence_state')=='passed' and not prior['attempt'].get('schema') else []
            else:references=[old['reference'] for old in reversed(lineage['attempts'])]
            for reference in references:
                try:
                    if fresh_baseline and _read(api,root,reference).get('binding',{}).get('run_id') not in baseline_run_ids:continue
                    item=evidence.claim(api,root,plan_,obligation,reference,live=True)
                    if item['evidence_state']=='passed':
                        verify_lineage_claim(api,root,obligation,item)
                        claims[oid]=item;break
                except (ValueError,OSError,KeyError,TypeError):
                    continue
            if oid not in claims and not fresh_baseline and not execution_policy:
                try:references=evidence.legacy_successes(api,root,obligation['selector'])
                except (ValueError,OSError,KeyError,TypeError) as error:
                    group=next(g for g in groups.values() if oid in g['members'])
                    block(group['group_id'],str(error));blocked_tids.add(obligation['target_id']);continue
                for reference in references:
                    try:
                        item=evidence.claim(api,root,plan_,obligation,reference,live=True)
                        if item['evidence_state']=='passed':
                            verify_lineage_claim(api,root,obligation,item)
                            claims[oid]=item;break
                    except (ValueError,OSError,KeyError,TypeError):
                        continue
        save();state['state']='running';save()
        dispatch_started=time.monotonic();jobs=[]
        for entry in plan_['batches']:
            pending=[gid for gid in entry['groups'] if gid in groups
                and groups[gid]['row']['target_id'] not in blocked_tids
                and any(oid not in claims for oid in groups[gid]['members'])]
            if not pending:continue
            targets=list(dict.fromkeys(groups[gid]['selector'] for gid in pending))
            keys={};scoped_banks={}
            eligible=[]
            for gid in pending:
                try:
                    tid=groups[gid]['row']['target_id'];lineage=lineages[tid]
                    scoped_attempts,scope_banks,unresolved=_logical_scope(api,root,lineage,api.digest(api.wire(enrolled)),
                        members=groups[gid]['members'] if cycle and cycle.get('budget_unit') else None)
                    if len(scoped_attempts)>=MAX_ATTEMPTS:
                        raise _TargetBlocked('regression-retry-limit')
                    # Once created, the target's original bank survives aliases/candidates/batches.
                    key=(next((k for k in lineage['banks'] if k in scope_banks),None) if unresolved is not None else None)
                    key=key or (_cycle_bank_key(api,cycle,groups[gid]['selector'],groups[gid]) if cycle else evidence.budget_keys(api,enrolled,[groups[gid]['selector']],api.platform_key())[groups[gid]['selector']])
                    scope_banks.add(key)
                    bank=_bank_path(api,root,key)
                    prior=api.read_json(bank) if bank.exists() else {'spent':0,'failures':0}
                    archived={k:api.read_json(_bank_path(api,root,k)) for k in lineage['banks'] if k!=key and _bank_path(api,root,k).exists()}
                    others={k:p for k,p in archived.items() if k in scope_banks}
                    if any('active_attempt' in p for p in archived.values()):
                        raise _TargetBlocked('regression-linked-budget-unsettled-or-exhausted')
                    related=[] if cycle else known_banks(api,root,groups[gid]['selector'],tid)
                    if any(r.get('v3_scope') and (r.get('applicable_failure') or r.get('owner_held')) for r in related):
                        raise _TargetBlocked('regression-overlapping-v3-failure-or-owner')
                    resolved={r['bank_key'] for r in related if r.get('resolved_by_original_owner') is True}
                    handoff=lineage.get('legacy_origin',{}).get('bank_key')
                    if lineage.get('legacy_origin'):
                        from skill_baseline_native_bridge import current_conflicts
                        current_conflicts(api,root,groups[gid]['selector'],handoff,target_id=tid)
                    if not lineage['attempts'] and ((prior['failures'] and key not in resolved and key!=handoff) or any(
                            p.get('failures') and k not in resolved and k!=handoff for k,p in archived.items())):
                        raise _TargetBlocked('regression-historical-failure-needs-original-owner-confirmation-and-review')
                    if any('active_attempt' in p for p in others.values()) or sum(p['spent'] for p in others.values())+prior['spent']>=1800:
                        raise _TargetBlocked('regression-linked-budget-unsettled-or-exhausted')
                    if 'active_attempt' in prior or prior['failures']>=2 or prior['spent']>=1800:
                        raise _TargetBlocked('regression-budget-unsettled-or-exhausted')
                    keys[gid]=key;scoped_banks[gid]=sorted(scope_banks)
                    if key not in lineage['banks']:
                        lineage['banks'].append(key);api.atomic(lineage_path(tid),{k:v for k,v in lineage.items() if k!='_retained_banks'},
                            replace=lineage_path(tid).exists())
                    eligible.append(gid)
                    lineage['_retained_banks'].update(scope_banks)
                    module_banks[groups[gid]['selector'].split('::',1)[0]].update(scope_banks)
                    owned_banks.update(scope_banks)
                except (ValueError,OSError,KeyError,TypeError) as error:
                    block(gid,str(error));continue
            pending=eligible
            if not pending:continue
            targets=list(dict.fromkeys(groups[gid]['selector'] for gid in pending))
            attempt_id=api.secrets.token_hex(24)
            frozen={'schema':evidence.ATTEMPT,'run_id':run_id,'candidate_sha256':api.digest(api.wire(enrolled)),
                'coverage_request_id':plan_['coverage_request_id'],'attempt_id':attempt_id,
                'execution_recipe':evidence.EXECUTION_RECIPE,'pytest_configuration':evidence.pytest_configuration(api,root,targets),
                'producer_root':str(root),'executable':sys.executable,'selectors':targets,
                'budget_keys':sorted(set(keys.values())),
                'budget_selectors':{key:list(dict.fromkeys(groups[gid]['selector'] for gid,k in keys.items() if k==key)) for key in set(keys.values())},
                'selector_cases':{groups[gid]['selector']:groups[gid]['input_contract']['cases'] for gid in pending},
                'linked_budget_remaining':{key:1800-sum(api.read_json(_bank_path(api,root,k))['spent']
                    for gid,k0 in keys.items() if k0==key for k in scoped_banks[gid]
                    if _bank_path(api,root,k).exists()) for key in set(keys.values())},
                'group_contract_sha256':api.digest(api.wire({gid:groups[gid] for gid in pending}))}
            if cycle:frozen['verification_cycle']=cycle
            bridge_origins=[(lineages[groups[gid]['row']['target_id']].get('legacy_origin')
                if keys[gid]==lineages[groups[gid]['row']['target_id']].get('legacy_origin',{}).get('bank_key') else None) for gid in pending]
            if any(bridge_origins):
                if len(pending)!=1 or not bridge_origins[0]:api.fail('bridge-single-original-unit-required')
                frozen.update(schema=BRIDGE_ATTEMPT,budget_owner={'schema':OWNER,
                    'execution_root':str(root),'origin':bridge_origins[0]})
                from skill_baseline_native_bridge import FROZEN
                if bridge_origins[0]['current_mode']==FROZEN:
                    frozen['frozen_current']={'schema':FROZEN,'workers':workers}
            profiles=[groups[gid]['row'].get('environment_profile',{}) for gid in pending]
            if any(p.get('execution_mode') for p in profiles):
                if any(p!=profiles[0] for p in profiles):api.fail('regression-incompatible-execution-profiles')
                frozen['execution_profile']=profiles[0]
            jobs.append({**({'consumer_stage':entry['consumer_stage']} if execution_policy else {}),
                'unit':attempt_id,'order':len(jobs),'target':entry['batch_id'],
                'selectors':targets,'groups':{gid:groups[gid] for gid in pending},'keys':keys,'scoped_banks':scoped_banks,
                'budget_key':frozen['budget_keys'][0], 'budget_keys':frozen['budget_keys'],
                'resource_keys':entry['resource_keys'],'binding':frozen,'parallel':entry['parallel'],
                'directory':out/attempt_id})
        def control():
            p=out/'control.json'
            if not p.exists():return None
            value=api.read_json(p)
            if value.get('run_id')!=run_id or value.get('action') not in {'pause','cancel'}:return 'cancel'
            return value['action']
        control_timing['dispatch_preparation_seconds']=time.monotonic()-dispatch_started
        coordinator_acquisitions=LEASES.get()
        same_run_sources=plan_.get('same_run_sources',{})
        def worker(job,slot):
            input_started=time.monotonic()
            try:
                # Recheck before any native reservation. A missing member cannot
                # suppress independent members of its previously planned batch.
                job['unavailable_groups']={}
                job['same_run_claims']={}
                for gid,group in list(job['groups'].items()):
                    current=evidence.input_contract(api,root,group['row'])
                    if evidence.inputs_unavailable(api,current):
                        job['unavailable_groups'][gid]={'group':group,'input_contract':current}
                        del job['groups'][gid]
                        continue
                    oid=group['members'][0]
                    source=claims.get(same_run_sources.get(oid),{})
                    if source.get('origin')=='fresh' and source.get('evidence_state')=='passed':
                        try:
                            item=evidence.claim(api,root,plan_,plan_['obligations'][oid],source['attempt'],
                                current_run=origin,live=True)
                            if item['evidence_state']=='passed' and item['origin']=='same-run-reused':
                                verify_lineage_claim(api,root,plan_['obligations'][oid],item,separate_members=True)
                                job['same_run_claims'][oid]=item
                                del job['groups'][gid]
                        except (ValueError,OSError,KeyError,TypeError):
                            # The second consumer retains its own dispatch and budget when proof cannot transfer.
                            pass
                if job['unavailable_groups'] or job['same_run_claims']:
                    if not job['groups']:return {'unavailable':True}
                    job['keys']={gid:key for gid,key in job['keys'].items() if gid in job['groups']}
                    job['selectors']=list(dict.fromkeys(g['selector'] for g in job['groups'].values()))
                    job['budget_keys']=sorted(set(job['keys'].values()));job['budget_key']=job['budget_keys'][0]
                    binding=job['binding']
                    binding.update(selectors=job['selectors'],budget_keys=job['budget_keys'],
                        budget_selectors={key:list(dict.fromkeys(job['groups'][gid]['selector']
                            for gid,k in job['keys'].items() if k==key)) for key in job['budget_keys']},
                        selector_cases={g['selector']:g['input_contract']['cases'] for g in job['groups'].values()},
                        linked_budget_remaining={k:v for k,v in binding['linked_budget_remaining'].items() if k in job['budget_keys']},
                        group_contract_sha256=api.digest(api.wire(job['groups'])))
                profile=job['binding'].get('execution_profile')
                if profile:
                    env=evidence.native_environment(api,root,profile,os.environ)
                    job['binding']['startup_environment']={k:env.get(k) for k in evidence.STARTUP_ENVIRONMENT}
                for group in job['groups'].values():
                    if cycle:_cycle_resource_guard(api,root,cycle,group['selector'],job['resource_keys'])
                    latest=read_lineage(group['row']['target_id'])
                    scoped,_,_=_logical_scope(api,root,latest,api.digest(api.wire(enrolled)),
                        members=group['members'] if cycle and cycle.get('budget_unit') else None)
                    if len(scoped)>=MAX_ATTEMPTS:raise _TargetBlocked('regression-retry-limit-before-dispatch')
                    # ADR-0041: disjoint consumers in this owned cycle may run together.
                    # Own scoped reservations remain mandatory barriers below.
                    if not (cycle and cycle.get('budget_unit')=='obligation-group.v1'):
                        archived=[api.read_json(_bank_path(api,root,k)) for k in latest['banks'] if _bank_path(api,root,k).exists()]
                        if any('active_attempt' in b for b in archived):raise _TargetBlocked('regression-budget-unsettled-or-exhausted-before-dispatch')
                    banks=[api.read_json(_bank_path(api,root,k)) for k in job['scoped_banks'][group['group_id']] if _bank_path(api,root,k).exists()]
                    if any('active_attempt' in b for b in banks) or sum(b['spent'] for b in banks)>=1800:
                        raise _TargetBlocked('regression-budget-unsettled-or-exhausted-before-dispatch')
                    key=job['keys'][group['group_id']]
                    if api.read_json(_bank_path(api,root,key)).get('failures',0)>=2 if _bank_path(api,root,key).exists() else False:
                        raise _TargetBlocked('regression-budget-exhausted-before-dispatch')
                    job['binding']['linked_budget_remaining'][key]=1800-sum(b['spent'] for b in banks)
            except (ValueError,OSError,KeyError,TypeError) as error:
                return {'blocked':str(error),'resource_keys':[]}
            finally:job['input_preparation_seconds']=time.monotonic()-input_started
            repository_scoped=any(g['row'].get('isolation',{}).get('fixture_location')=='repository'
                for g in job['groups'].values())
            with owned_native_scratch(api,root,job['directory'],job['binding'],repository_scoped=repository_scoped) as scratch:
                channel_dir=out/'channels'/job['unit'];channel_dir.mkdir(parents=True)
                broker=api.TestChannel(root,channel_dir,enrolled,candidate_path=api.path(root,candidate_ref['path']))
                broker.scratch=scratch
                owner_keys={'run-'+run_id,*(_scope_lease_key(api,s) for s in job['selectors'])}
                owner_keys.update('lineage-'+(cycle['id']+'-' if cycle else '')+g['row']['target_id']
                                  for g in job['groups'].values())
                with inherit_owner_leases(coordinator_acquisitions,owner_keys), ExitStack() as leases:
                    # Persistent resource keys coordinate independent run owners.
                    # Unknown cleanup retains them against the actual reserved banks.
                    for resource in sorted(job['resource_keys']):
                        key='resource-'+api.digest(api.wire(resource))
                        try:leases.enter_context(budget_lease(api,root,key,job['directory'],retain_banks=job['budget_keys']))
                        except FileExistsError:
                            return {'blocked':'resource-lease-held','resource_keys':[resource]}
                    for key in job['budget_keys'][1:]:leases.enter_context(budget_lease(api,root,key,job['directory']))
                    with broker as channel:
                        from skill_baseline_native_bridge import PrelaunchBlocked
                        try:api.run_unit(root,job['selectors'],job['directory'],channel,job['budget_key'],frozen=job['binding'])
                        except PrelaunchBlocked as error:
                            job['directory'].mkdir(exist_ok=True)
                            api.atomic(job['directory']/'controller-error.json',{'type':type(error).__name__,'message':str(error),
                                'stage':'execution-owner-prelaunch'})
                            return {'blocked':str(error),'resource_keys':job['resource_keys']}
                        except (OSError,ValueError,KeyError,TypeError) as error:
                            job['directory'].mkdir(exist_ok=True)
                            api.atomic(job['directory']/'controller-error.json',{'type':type(error).__name__,'message':str(error)})
                return job['directory']
        def completed(job,directory):
            claims.update(job.get('same_run_claims',{}))
            for item in job.get('unavailable_groups',{}).values():
                for oid in item['group']['members']:
                    claims[oid]=evidence.unavailable_claim(api,{**plan_['obligations'][oid],'input_contract':item['input_contract']})
            if isinstance(directory,dict) and directory.get('unavailable'):
                save();return
            if isinstance(directory,dict) and directory.get('blocked'):
                affected=[oid for group in job['groups'].values() for oid in group['members']]
                for oid in affected:
                    claims[oid]={'evidence_state':'incomplete','origin':'none','cause':'component',
                        'affected_obligations':affected,'references':[],'reasons':[directory['blocked']],
                        'resource_keys':directory['resource_keys'],'next_action':'await-existing-resource-owner','authorizes':[]}
                save();return
            references={n:_reference(api,root,directory/n) for n in ARTIFACTS if (directory/n).exists()}
            for name in ('pytest.ini','process.json','resources.json','controller-error.json','input-stability.json','scratch-owner.json','scratch-cleanup.json'):
                if (directory/name).exists():references[name]=_reference(api,root,directory/name)
            for extra in directory.glob('budget-*-*.json'):
                references[extra.name]=_reference(api,root,extra)
            request=api.read_json(directory/'request.json')
            report=api.read_json(directory/'case-report.json') if (directory/'case-report.json').exists() else {}
            exit_=api.read_json(directory/'exit.json')
            current={gid:evidence.input_contract(api,root,g['row']) for gid,g in job['groups'].items()}
            value={'schema':job['binding']['schema'],'binding':job['binding'],'nonce':request['nonce'],
                'groups':job['groups'],'budget_keys':job['keys'],'origin_candidate':candidate_ref,'artifacts':references,
                'inputs_stable':all(current[gid]==g['input_contract'] for gid,g in job['groups'].items()),
                'group_inputs_stable':{gid:current[gid]==g['input_contract'] for gid,g in job['groups'].items()},
                'projections':{gid:evidence.project(api,report,exit_,g['selector'],g['input_contract']['cases'])
                    for gid,g in job['groups'].items()}}
            unavailable={gid:c for gid,c in current.items() if evidence.inputs_unavailable(api,c)}
            if unavailable:value['end_input_unavailable']=unavailable
            if 'input-stability.json' in references:
                value['execution_stability']=_read(api,root,references['input-stability.json'])
            api.atomic(directory/'attempt.json',value);ref=_reference(api,root,directory/'attempt.json')
            authentication_started=time.monotonic()
            observation=None
            try:
                evidence.verify_attempt(api,root,ref)
            except (OSError,ValueError,KeyError,TypeError) as error:
                # Only this native negative end boundary is a local observation.
                # Its Attempt still cannot pass the shared authenticity verifier.
                boundary=value.get('execution_stability',{})
                from skill_baseline_native_bridge import STABILITY
                if (boundary.get('schema')!=STABILITY or boundary.get('availability')!='unavailable'
                        or boundary.get('stable') is not False):raise
                observed={'schema':evidence.OBSERVATION,'attempt':ref,'attempt_id':job['unit'],
                    'authentication':'unavailable','error':{'type':type(error).__name__,'message':str(error)},
                    'artifacts':references,'authorizes':[]}
                api.atomic(directory/'observation.json',observed)
                observation=_reference(api,root,directory/'observation.json')
            else:authenticated_attempts.append(ref)
            new_attempts.append(ref);physical_observations.append(value)
            for gid,group in job['groups'].items():
                tid=group['row']['target_id'];lineage=lineages[tid]
                # One physical attempt appears once even with several equivalent obligations.
                if not any(a['attempt_id']==job['unit'] for a in lineage['attempts']):
                    row={'attempt_id':job['unit'],'reference':ref,
                        'state':value['projections'][gid]['evidence_state'] if evidence.group_inputs_stable(value,gid) else 'incomplete',
                        'failure_id':api.digest(api.wire({'target_id':tid,'attempt':job['unit']}))}
                    if observation:row.update(state='incomplete',observation=observation)
                    lineage['attempts'].append(row)
                    api.atomic(lineage_path(tid),{k:v for k,v in lineage.items() if k!='_retained_banks'},replace=True)
                for oid in group['members']:
                    if observation:
                        claims[oid]={'evidence_state':'incomplete','origin':'fresh','cause':'component',
                            'attempt_id':job['unit'],'attempt':ref,'references':[ref,observation],
                            'affected_obligations':list(group['members']),
                            'reasons':['regression-attempt-awaiting-authentication'],
                            'next_action':'diagnose-attempt-authentication','authorizes':[]}
                        continue
                    item=evidence.claim(api,root,plan_,plan_['obligations'][oid],ref,current_run=origin,live=True)
                    if item['evidence_state']=='passed':
                        try:verify_lineage_claim(api,root,plan_['obligations'][oid],item,separate_members=mode=='fresh-shared')
                        except ValueError as error:
                            item.update(evidence_state='incomplete',reasons=[str(error)],next_action='confirm-and-review-original-failure')
                    claims[oid]=item
            control_timing['attempt_and_lineage_inclusive_seconds']+=time.monotonic()-authentication_started
            save()
        # ADR-0041: legacy selector priorities apply only to eligible whole batches.
        priorities={selector:index for index,selector in enumerate(
            api.policy(root).get('regression_execution',{}).get('independent_targets',[]))}
        independent=sorted((j for j in jobs if j['parallel'] and
            all(selector in priorities for selector in j['selectors'])),
            key=lambda j:min(priorities[selector] for selector in j['selectors']))
        def timed_completed(job,output):
            started=time.monotonic()
            try:completed(job,output)
            finally:control_timing['result_processing_inclusive_seconds']+=time.monotonic()-started
        def timed_observe(trigger):
            started=time.monotonic()
            try:regression_observe(api,root,(out/'run.json').relative_to(root).as_posix(),trigger)
            finally:control_timing['observer_seconds']+=time.monotonic()-started
        if scoped and {gid for job in jobs for gid in job['groups']}!=set(groups):
            # Do not send a later job if an earlier requested group could not
            # reach trusted dispatch preparation.
            regression_control(api,root,(out/'run.json').relative_to(root).as_posix(),'pause')
        summary=execute(jobs,worker,timed_completed,workers=workers,
            parallel_targets=[j['target'] for j in jobs if j['parallel']],
            independent_targets=[j['target'] for j in independent],
            stage_order=execution_policy['consumer_order'] if execution_policy else None,
            control=control,observe=timed_observe)
        control_timing['worker_input_preparation_sum_seconds']=sum(job.get('input_preparation_seconds',0) for job in jobs)
        summary['control_timing']={k:round(v,6) for k,v in control_timing.items()}
        # Metrics count actual owner observations, never authenticate missing context.
        physical=physical_observations
        unique_reused={c['attempt_id'] for c in claims.values() if c['origin']=='reused'}
        summary.update(logical_obligations=len(plan_['obligations']),physical_groups=len(groups),
            historical_attempts=len(unique_reused),fresh_attempts=len(new_attempts),
            reused_claims=sum(c['origin']=='reused' for c in claims.values()),
            batch_starts=len(new_attempts),process_starts=len(new_attempts),
            observation_accounting={'schema':evidence.OBSERVATION_ACCOUNTING,
                'authenticated_attempts':len(authenticated_attempts),
                'unverified_attempts':len(new_attempts)-len(authenticated_attempts),'authorizes':[]},
            case_accounting='Observed native reports; authentication counts are separate',
            collected_nodes=sum(len(api.read_json(api.path(root,a['artifacts']['case-report.json']['path']))['selected'])
                for a in physical if 'case-report.json' in a['artifacts']),
            phase_events=sum(len(api.read_json(api.path(root,a['artifacts']['case-report.json']['path']))['events'])
                for a in physical if 'case-report.json' in a['artifacts']),
            model_interventions=0,nested_case_accounting='Only directly collected nodes; inner fixtures remain raw originals')
        if mode=='fresh-shared':
            summary['same_run_reused_claims']=sum(c['origin']=='same-run-reused' for c in claims.values())
        state['metrics']=summary
        if enrolled!=api.candidate(root,names) or (pointer!=api.current(root) and not _published_run(api,root,out,enrolled)):
            api.fail('regression-current-identity-changed')
        _,ready=_result_views(plan_,claims)
        state['state']='terminal';state['terminal_reason']=control() or ('completed' if ready and not plan_['unknown_selectors'] else 'partial')
        facts=_owned_terminal_facts(api,root,out);state['process_owner'].update(facts)
        if facts['state']=='unknown':state['terminal_reason']='unknown'
        save()
    return {'status':'ready' if not plan_['unknown_selectors'] and state['views']['primary']['state']=='ready' and state['views']['component']['state']=='ready' else 'partial',
        'run':(out/'run.json').relative_to(root).as_posix(),'views':state['views'],
        'measurement':(out/'measurement.json').relative_to(root).as_posix() if (out/'measurement.json').exists() else None,
        'authorizes':[]}



def _write_ready_measurement(api,root,out,enrolled,pointer,plan_,claims):
    """Publish immutable current measurement as soon as necessary work is ready."""
    if plan_.get('execution_policy'):return  # New modes produce reviewed candidates only.
    measured=_ready_measurement(api,root,out,enrolled,pointer,plan_,claims)
    if measured is not None and not (out/'measurement.json').exists():api.atomic(out/'measurement.json',measured)


def _ready_measurement(api,root,out,enrolled,pointer,plan_,claims,*,receipt_successor=None):
    """ADR-0041: assemble verified coverage without publication or execution."""
    if plan_['unknown_selectors']:return
    required={k:v for k,v in claims.items() if plan_['obligations'][k]['required']}
    origin=_reference(api,root,out/'run-origin.json')
    cycle=_read(api,root,origin).get('verification_cycle')
    coverage={'schema':evidence.COVERAGE,'plan':plan_,'candidate_sha256':api.digest(api.wire(enrolled)),
        'run_origin':origin,'policy':api.policy(root),'claims':required,
        'lineages':{tid:_lineage(api,root,tid,cycle) for tid in {o['target_id'] for o in plan_['obligations'].values() if o['required']}},
        'authorizes':[]}
    if receipt_successor is not None:
        coverage['receipt_successor']=receipt_successor
    domain=evidence.required_targets(api,root,enrolled,coverage['policy'])
    all_targets={(n,t) for n,targets in domain.items() for t in targets}
    scoped={(o['consumer'],o['selector']) for o in plan_['obligations'].values() if o['required']}
    if not all_targets<=scoped or set(required)!={k for k,o in plan_['obligations'].items() if o['required']}:
        return
    if not all(c['evidence_state']=='passed' for c in required.values()):return
    if cycle and plan_.get('execution_policy',{}).get('mode')=='reuse':
        adopted={}
        for oid,item in required.items():
            if item['origin']!='reused' or item['attempt'].get('schema'):continue
            source=evidence.verify_attempt(api,root,item['attempt'])['binding'].get('verification_cycle')
            if source is None or source==cycle:continue
            target=plan_['obligations'][oid]['target_id']
            adopted[oid]={'cycle':source,'target_id':target,'attempt':item['attempt'],'attempt_id':item['attempt_id'],
                'lineage':_lineage(api,root,target,source)}
        if adopted:coverage['adopted_lineages']=adopted
    evidence.verify_coverage(api,root,coverage,enrolled)
    if enrolled!=api.candidate(root,list(enrolled['skills'])) or (pointer!=api.current(root) and not _published_run(api,root,out,enrolled)):
        api.fail('regression-current-identity-changed-before-measurement')
    increments={};bindings=api._publication_bindings(root,enrolled)
    for name in enrolled['skills']:
        ref=(pointer or {}).get('platforms',{}).get(api.platform_key(),{}).get(name)
        if ref:
            old=api.record(root,ref);api.lineage(root,name,pointer,ref,old)
            if api.skill_identity(name,old['candidate_skill'])!=api.skill_identity(name,enrolled['skills'][name]):
                increments[name]=api._transition_increment(root,old,enrolled,name,bindings)
    units={name:[] for name in enrolled['skills']}
    for name in units:
        for target in domain[name]:
            oid=next(k for k,o in plan_['obligations'].items() if o['consumer']==name and o['selector']==target)
            item=claims[oid];original=evidence.verify_attempt(api,root,item['attempt'])
            source=original['artifacts']['case-report.json']
            units[name].append({'target':target,'nonce':original['nonce'],'source':source['path'],
                'sha256':source['sha256'],'coverage_obligation':oid,'physical_execution_id':item['attempt_id']})
    measured={'schema':evidence.MEASUREMENT,'candidate':enrolled,'predecessor':pointer,'bootstrap':False,
        'increments':increments,'history':None,'units':units,'coverage':coverage}
    if bindings:measured['derived_publications']=bindings
    return measured


def _scope_overlaps(left,right):
    return left==right or left.startswith(right+'::') or right.startswith(left+'::')


def _active_v3_bank_scopes(api,root,banks,*,known_only=False):
    """Retain actual active request scope before classifying damaged history."""
    scopes=[]
    for key in banks:
        bank=_bank_path(api,root,key)
        if not bank.exists():continue
        value=api.read_json(bank)
        if known_only and not isinstance(value,dict):return None
        reservation=value.get('active_attempt')
        if not reservation:continue
        if known_only and not isinstance(reservation,dict):return None
        request=api.read_json(api.path(root,reservation['out']+'/request.json'))
        if known_only and not isinstance(request,dict):return None
        frozen=request.get('frozen',{})
        if known_only and (not isinstance(frozen,dict) or frozen.get('schema')!=evidence.ATTEMPT):return None
        if frozen.get('schema')!=evidence.ATTEMPT:continue
        if request.get('nonce')!=reservation.get('nonce') or key not in frozen.get('budget_keys',[]):
            api.fail('regression-related-active-scope-binding')
        selectors=frozen.get('selectors',[])
        if known_only and (not isinstance(selectors,list) or not selectors or any(not isinstance(s,str) for s in selectors)):return None
        scopes.extend(selectors)
    return scopes


def _lineage_hints(raw, catalog_selector):
    hints=[catalog_selector]
    malformed=not isinstance(raw,dict)
    if isinstance(raw,dict):
        selectors=raw.get('selectors',[]);legacy=raw.get('legacy_origin',{})
        if isinstance(selectors,list):hints.extend(s for s in selectors if isinstance(s,str) and s)
        if isinstance(legacy,dict) and isinstance(legacy.get('target'),str):hints.append(legacy['target'])
        attempts=raw.get('attempts');banks=raw.get('banks')
        malformed=(not isinstance(attempts,list) or any(not isinstance(a,dict) or not isinstance(a.get('attempt_id'),str) or not isinstance(a.get('reference'),dict) or set(a['reference'])!={'path','sha256'} for a in attempts)
            or not isinstance(banks,list) or any(not isinstance(key,str) for key in banks)
            or not isinstance(selectors,list) or any(not isinstance(s,str) for s in selectors)
            or not isinstance(legacy,dict) or not isinstance(raw.get('schema'),str)
            or raw.get('schema') not in {'toolchain.skill-regression-lineage.v1','toolchain.skill-regression-lineage.v2'})
    return hints, malformed


def _scoped_lineages(api,root,selector,target_id,cycle,known,*,include_target,allow_owned,current_scopes=None):
    """Route lineage files only. The owner verifier handles each possible overlap."""
    folder=root/('logs/skill-regression-cycles/'+cycle['id']+'/lineages' if cycle else 'logs/skill-regression-lineages')
    if current_scopes is not None and cycle is not None and allow_owned:
        files=current_scopes.candidates(root,folder,selector,known)
    else:
        files=sorted(folder.glob('*.json')) if folder.exists() else []
    for file in files:
        tid=file.stem
        if tid==target_id and not include_target:continue
        try:raw=api.read_json(file)
        except (OSError,ValueError):
            if tid in known and not _scope_overlaps(known[tid],selector):continue
            raise
        hints,malformed=_lineage_hints(raw,known.get(tid,''))
        if malformed or raw.get('schema')=='toolchain.skill-regression-lineage.v2':
            if any(hints) and not any(_scope_overlaps(s,selector) for s in hints if s):
                banks=raw.get('banks',[]) if isinstance(raw,dict) else []
                active=_active_v3_bank_scopes(api,root,[k for k in banks if isinstance(k,str)],known_only=True) if malformed and isinstance(banks,list) else []
                if active is not None and not any(_scope_overlaps(s,selector) for s in active):continue
        if allow_owned and not malformed and raw.get('selectors') and any(hints) and not any(
                _scope_overlaps(hint,selector) for hint in hints if hint):
            # Scope-indexed history avoids authenticating unrelated original trees.
            # Retained selectors survive relocation; active reservations remain live.
            active=_active_v3_bank_scopes(api,root,raw['banks'],known_only=True)
            if active is not None and not any(_scope_overlaps(scope,selector) for scope in active):continue
        yield file


def _related_v3_banks(api,root,selector,target_id,*,cycle=None,include_target=False,allow_owned=False,known_selectors=None,current_scopes=None):
    """Read owner-indexed original scopes; ordinary sibling assertions stay local."""
    if known_selectors is None:
        catalog_rows=evidence.catalog_rows(api,root,list(api.registered_skills(root)))
        known={r['target_id']:r['selector'] for r in catalog_rows}
    else:
        known=known_selectors
    results=[]
    for file in _scoped_lineages(api,root,selector,target_id,cycle,known,include_target=include_target,
                                  allow_owned=allow_owned,current_scopes=current_scopes):
        tid=file.stem
        history=_lineage(api,root,tid,cycle)
        originals=[];states=[];banks=set()
        scopes=[known.get(tid,''),*history.get('selectors',[])]
        scopes.extend(_active_v3_bank_scopes(api,root,history['banks']))
        overlaps=any(_scope_overlaps(scope,selector) for scope in scopes if scope)
        for row in history['attempts']:
            _require_authenticated_attempt(api,row)
            original=evidence.read_lineage_attempt(api,root,row['reference'])
            group=next((g for g in original['groups'].values() if g['row']['target_id']==tid),None)
            if group is None:api.fail('regression-related-scope-binding')
            if not _scope_overlaps(group['selector'],selector):continue
            overlaps=True
            report=_read(api,root,original['artifacts']['case-report.json']) if 'case-report.json' in original['artifacts'] else {}
            exit_=_read(api,root,original['artifacts']['exit.json'])
            scope=selector if selector.startswith(group['selector']+'::') else group['selector']
            cases={k:v for k,v in group['input_contract']['cases'].items() if k==scope or k.startswith(scope+'::') or k.startswith(scope+'[')}
            projected=evidence.project(api,report,exit_,scope,cases)
            state=projected['evidence_state'] if evidence.group_inputs_stable(original,group['group_id']) else 'incomplete'
            states.append((row,state));originals.append(original);banks.add(original['budget_keys'][group['group_id']])
        if not overlaps:continue
        # Verify the actual original-owner history before consuming its review.
        if originals:_logical_scope(api,root,history,originals[-1]['binding']['candidate_sha256'])
        if allow_owned:_verify_lineage_budgets(api,root,history,tid)
        closed=_reviewed_prefix(api,root,history)
        bad=[row for row,state in states if state!='passed']
        unresolved=any(state!='passed' and history['attempts'].index(row)>=closed for row,state in states)
        active={key for key in history['banks'] if _bank_path(api,root,key).exists() and 'active_attempt' in api.read_json(_bank_path(api,root,key))}
        lease=root/'logs/workflow-unit-budgets/skill-baseline/.leases'/('lineage-'+(cycle['id']+'-' if cycle else '')+tid+'.json')
        owner_held=lease.exists()
        if owner_held and allow_owned:
            from skill_baseline_scheduler import LEASES
            owner_held=api.read_json(lease) not in LEASES.get()
        if not bad and not active and not owner_held:continue
        for key in banks|active:
            results.append({'schema':'toolchain.skill-regression-bank-link.v1','selector':known.get(tid,selector),
                'target_id':tid,'bank_key':key,'v3_scope':True,'applicable_failure':unresolved,
                'resolved_by_original_owner':bool(bad and not unresolved),'owner_held':owner_held,
                'lineage':_reference(api,root,file),'authorizes':[]})
        if owner_held and not banks and not active:
            results.append({'schema':'toolchain.skill-regression-bank-link.v1','selector':known.get(tid,selector),
                'target_id':tid,'bank_key':'lineage-'+tid,'v3_scope':True,'applicable_failure':False,
                'resolved_by_original_owner':False,'owner_held':True,'lineage':_reference(api,root,file),'authorizes':[]})
    return results


def known_banks(api,root,selector,target_id=None,*,known_selectors=None):
    """Read only registered origins and owner indexes, never arbitrary log trees."""
    results={}
    from skill_baseline_native_bridge import scoped_bank_links,FAILURE_LINK,verify_failure_link
    readonly=[]
    for row in scoped_bank_links(api,root,selector,target_id):
        if row['schema']==FAILURE_LINK:readonly.append(verify_failure_link(api,root,row))
        else:results[row['bank_key']]={**row,'resolved_by_original_owner':False}
    origins=root/'logs/frozen-regression-origins'
    if origins.exists():
        for file in sorted(origins.glob('*.json')):
            origin=api.read_json(file)
            session_file=api.path(root,origin['session'])
            raw_session=evidence.read_session_file(session_file,api.read_json)
            relevant=[unit for unit in raw_session.get('units',{}).values() if _scope_overlaps(unit['target'],selector)]
            if not relevant:continue
            latest,session,chain=latest_origin_session(api,root,origin)
            relevant=[unit for unit in session['units'].values() if _scope_overlaps(unit['target'],selector)]
            # The sealed origin candidate determines its original exact key.
            keys=evidence.budget_keys(api,session['candidate'],{u['target'] for u in relevant},api.platform_key())
            for unit in relevant:
                key=keys[unit['target']]
                if not unit['attempts'] and not _bank_path(api,root,key).exists():continue
                results[key]={'schema':'toolchain.skill-regression-bank-link.v1','selector':unit['target'],
                    'bank_key':key,'origin':_reference(api,root,file),'session':chain[-1]['session'],
                    'child_chain':chain,'resolved_by_original_owner':historical_resolution(api,root,latest,unit['target'])}
    from skill_baseline_native_bridge import descriptors, verify, related, require_ready
    for d in descriptors(api,root):
        if related(d,target_ids={target_id} if target_id else set(),selector=selector):
            require_ready(api,d)
            verify(api,root,d)
            history=_lineage(api,root,d['target_id'])
            resolved=bool(_reviewed_prefix(api,root,history))
            results[d['bank_key']]={'schema':'toolchain.skill-regression-bank-link.v2',
                'selector':d['target'],'target_id':d['target_id'],'bank_key':d['bank_key'],
                'bridge_origin':d,'resolved_by_original_owner':resolved,'authorizes':[]}
    for row in _related_v3_banks(api,root,selector,target_id,known_selectors=known_selectors):
        results[row['bank_key']]=row
    return sorted([*results.values(),*readonly],key=lambda r:(r['bank_key'],r.get('budget_owner_root',''),api.digest(api.wire(r))))


def legacy_bank_link(api,root,target,key,out,frozen):
    """Existing process owner records a link before launch; no old bank is edited.

    New v3 lineages cannot be bypassed with an older public execution action.
    Original v1/v2 readers and their exact candidate-key bytes stay unchanged.
    """
    from contextlib import contextmanager
    from skill_baseline_scheduler import budget_lease
    import skill_baseline_catalog as catalog
    @contextmanager
    def linked():
        if isinstance(target,list) or (frozen and frozen.get('schema')==evidence.ATTEMPT):
            yield;return
        rows=evidence.catalog_rows(api,root,list(api.registered_skills(root)))
        exact=next((r for r in rows if r['selector']==target),None)
        tid=exact['target_id'] if exact else catalog.target_id(target)
        from contextlib import ExitStack
        overlapping={tid,*[r['target_id'] for r in rows if _scope_overlaps(r['selector'],target)]}
        with ExitStack() as leases:
            leases.enter_context(budget_lease(api,root,_scope_lease_key(api,target),out,retain_banks=[key]))
            for identity in sorted(overlapping):
                leases.enter_context(budget_lease(api,root,'lineage-'+identity,out))
            if any(_lineage(api,root,identity)['attempts'] for identity in overlapping):
                api.fail('regression-stable-history-requires-current-coverage-route')
            for row in known_banks(api,root,target,tid):
                if row.get('read_only_failure'):api.fail('regression-related-original-failure-needs-owner-confirmation')
                bank=_bank_path(api,root,row['bank_key'])
                prior=api.read_json(bank) if bank.exists() else None
                if row['bank_key']!=key and prior and ('active_attempt' in prior or (
                        prior['failures'] and row.get('resolved_by_original_owner') is not True)):
                    api.fail('regression-related-original-bank-requires-owner-recovery')
            folder=api.path(root,'logs/skill-regression-bank-links',exists=False)
            api._cleanup_io_path(folder,force=True).mkdir(parents=True,exist_ok=True)
            row={'schema':'toolchain.skill-regression-bank-link.v1','selector':target,'target_id':tid,
                'bank_key':key,'output':out.relative_to(root).as_posix(),'authorizes':[]}
            file=folder/(tid+'.jsonl')
            with api._cleanup_io_path(file,force=True).open('ab') as stream:
                stream.write(api.wire(row)+b'\n');stream.flush();os.fsync(stream.fileno())
            yield
    return linked()



def _published_run(api,root,out,enrolled):
    """Only the existing publisher's exact current successor can advance it."""
    pointer=api.current(root)
    if pointer is None or not (out/'measurement.json').exists():return False
    origin=_reference(api,root,out/'run-origin.json')
    for name,skill in enrolled['skills'].items():
        ref=pointer.get('platforms',{}).get(api.platform_key(),{}).get(name)
        if not ref:return False
        admission=api.record(root,ref)
        if admission.get('candidate_skill')!=skill or not admission.get('coverage'):return False
        coverage=evidence.read_coverage_certificate(api,root,admission,live=True)
        if coverage['run_origin']!=origin:return False
    return True


def latest_origin_session(api,root,origin):
    """Follow the existing exclusive child chain, preserving every parent."""
    current=origin['session'];visited=set();chain=[]
    while True:
        if current in visited:api.fail('regression-origin-child-cycle')
        visited.add(current)
        file=api.path(root,current)
        if not file.is_relative_to(root/'logs'):api.fail('regression-origin-child-location')
        session=evidence.read_session(api,root,current)
        subject=(session['candidate_ref']['candidate_sha256'] if session.get('schema')==evidence.SESSION
            else api.digest(api.wire(session['candidate'])))
        if (session.get('candidate_sha256')!=subject
            or session.get('context_sha256')!=origin.get('context_sha256')
            or _read(api,root,session['origin'])!=origin):api.fail('regression-related-origin-integrity')
        item={'session':evidence.read_session_file(file,lambda p:_reference(api,root,p))}
        claim_file=file.parent/'continuation-claim.json'
        if not claim_file.exists():chain.append(item);return current,session,chain
        claim=api.read_json(claim_file)
        from skill_baseline_native_bridge import CHILD
        if claim.get('schema')==CHILD:api.fail('regression-origin-has-native-bridge-child')
        child=api.path(root,claim['child']+'/session.json')
        child_session=evidence.read_session(api,root,child.relative_to(root).as_posix())
        if (child_session.get('parent')!=item['session'] or child_session.get('candidate')!=session['candidate']
            or child_session.get('context_sha256')!=session['context_sha256']
            or claim.get('candidate_sha256')!=session['candidate_sha256']
            or claim.get('context_sha256')!=session['context_sha256']):api.fail('regression-origin-child-binding')
        for key,unit in session['units'].items():
            if child_session['units'][key]['attempts'][:len(unit['attempts'])]!=unit['attempts']:
                api.fail('regression-origin-child-history-rewritten')
        item['child_claim']=_reference(api,root,claim_file);chain.append(item)
        current=child.relative_to(root).as_posix()


def historical_resolution(api,root,location,target):
    """Only the original owner's complete confirmations/review close failure."""
    try:
        if evidence.read_session_file(api.path(root,location),api.read_json).get('status')!='complete':return False
        session=validate_session(api,root,location,historical=True,check_budgets=True)
        selected=[u for u in session['units'].values() if u['target']==target]
        if not selected or session['status']!='complete':return False
        if any(u['state'] not in {'passed','review-required'} for u in selected):return False
        if any(a['outcome']=='failed' for u in selected for a in u['attempts']):
            review=_review(api,root,session,session.get('retry_review',{}).get('path'))
            return bool(review and review==session.get('retry_review'))
        return False
    except evidence.SessionReadRefused:raise
    except (ValueError,OSError,KeyError,TypeError):return False
