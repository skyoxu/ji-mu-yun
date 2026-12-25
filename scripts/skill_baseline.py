"""ADR-0041: owned Skill admission and independent consumer qualification.

This is a trusted single-maintainer check, not a sandbox or a signature service.
The temporary authenticated test channel admits fixture commands only.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import contextmanager
from functools import lru_cache
from contextvars import ContextVar
from copy import deepcopy
import gzip
import hashlib
import importlib.metadata
import json
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
import os
from pathlib import Path
import platform
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time

if __package__:
    from . import skill_baseline_catalog as catalog
    from . import skill_baseline_evidence as evidence_contract
else:
    import skill_baseline_catalog as catalog
    import skill_baseline_evidence as evidence_contract

ROOT = Path(__file__).resolve().parents[1]
POLICY = '.agents/skill-baselines/policy.v1.json'
STORE = '.agents/skill-baselines/admissions'
CHANNEL = 'JIMUYUN_REGRESSION_CHANNEL'
SCHEMA = 'toolchain.skill-admission.v1'
# Legacy aliases are compatibility data, never the domain of future subjects.
SKILLS = {'vdd': '.agents/skills/vdd-execution-plan',
          'quick-dev': '.agents/skills/quick-dev-tdd-adapter'}
SKIP_PARTS = {'__pycache__', '.pytest_cache', '.venv', 'venv', '.git'}
DERIVED_PROJECTION = 'knowledge/projections/consumer-projections.v1.json'


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def digest(value):
    return hashlib.sha256(value).hexdigest()


def fail(reason):
    raise ValueError('SKILL_ADMISSION:' + reason)


def path(root, relative, *, exists=True):
    if not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative:
        fail('unsafe-path')
    p = Path(relative)
    if p.is_absolute() or '..' in p.parts:
        fail('unsafe-path')
    target = root / p
    for item in (target, *target.parents):
        if item == root:
            break
        physical = _cleanup_io_path(item, force=True)
        if physical.is_symlink() or getattr(physical, 'is_junction', lambda: False)():
            fail('symlink-path')
    physical = _cleanup_io_path(target, force=True)
    if (not physical.resolve().is_relative_to(_cleanup_io_path(root, force=True).resolve())
            or (exists and not physical.exists())):
        fail('missing-or-external-path:' + relative)
    return target


JSON_RECORD_BYTES = 16 * 1024 * 1024
# ADR-0041: a complete composed proof embeds both the frozen candidate
# and the coverage plan. Their observed combined size exceeds 64 MiB.
COMPOSED_PROOF_BYTES = 128 * 1024 * 1024


def read_json(p):
    p = _cleanup_io_path(p, force=True)
    if p.stat().st_size > JSON_RECORD_BYTES:
        if ('receipt-runs' not in p.parts or p.name not in {'case-report.json','attempt.json','prepared.json'}
                or p.stat().st_size>COMPOSED_PROOF_BYTES):
            fail('oversized-record')
        with p.open('rb') as stream:
            raw=stream.read(COMPOSED_PROOF_BYTES+1)
        if len(raw)>COMPOSED_PROOF_BYTES:fail('oversized-receipt-record')
        value=json.loads(raw)
        kinds={'case-report.json':'toolchain.skill-baseline-case-report.v1',
               'attempt.json':evidence_contract.ATTEMPT,'prepared.json':'toolchain.receipt-preparation.v1'}
        if value.get('schema')!=kinds[p.name]:fail('receipt-large-record-shape')
        return value
    return json.loads(p.read_text(encoding='utf-8'))


def _read_candidate_json(p, *, expected_sha256=None):
    """ADR-0041: bounded typed candidate; generic records remain at 16 MiB."""
    with _cleanup_io_path(p,force=True).open('rb') as stream:
        raw=stream.read(64*1024*1024+1)
    if len(raw)>64*1024*1024:fail('oversized-candidate')
    value=json.loads(raw.decode('utf-8'))
    if (not isinstance(value,dict) or value.get('schema')!='toolchain.skill-baseline-candidate.v1'
            or not isinstance(value.get('skills'),dict)):
        fail('candidate-schema')
    if expected_sha256 is not None and digest(wire(value))!=expected_sha256:
        fail('test-channel-candidate-changed')
    return value


def _read_measurement_json(p):
    physical = _cleanup_io_path(p, force=True)
    if physical.stat().st_size <= JSON_RECORD_BYTES:
        return read_json(p)
    with physical.open('rb') as stream:
        raw = stream.read(COMPOSED_PROOF_BYTES + 1)
    if len(raw) > COMPOSED_PROOF_BYTES:
        fail('regression-measurement-oversized')
    value = json.loads(raw.decode('utf-8'))
    if (not isinstance(value, dict) or value.get('schema') != 'toolchain.skill-baseline-measurement.v2'
            or not isinstance(value.get('reviewed_materialization'), dict)):
        fail('oversized-record')
    return value


def composed_proof_bytes(value, *, error, newline=False):
    raw = wire(value) + (b'\n' if newline else b'')
    if len(raw) > COMPOSED_PROOF_BYTES:
        fail(error)
    return raw


def atomic(p, value, *, replace=False):
    atomic_bytes(p, wire(value) + b'\n', replace=replace)


def atomic_bytes(p, raw, *, replace=False):
    physical = _cleanup_io_path(p, force=True)
    physical.parent.mkdir(parents=True, exist_ok=True)
    if physical.is_symlink() or (physical.exists() and not replace):
        fail('record-already-exists')
    temporary = physical.with_name('.sb-' + secrets.token_hex(8))
    owned = False
    try:
        with temporary.open('xb') as stream:
            owned = True
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # ADR-0041: ordinary Windows status readers briefly deny replacement.
        # Retry only that OS conflict; retain the same commit and final error.
        for attempt in range(5):
            try:os.replace(temporary, physical);break
            except OSError as error:
                if os.name!='nt' or getattr(error,'winerror',None) not in {5,32} or attempt==4:raise
                time.sleep(.05*(2**attempt))
    finally:
        if owned:
            temporary.unlink(missing_ok=True)


def subject_name(name):
    return isinstance(name, str) and re.fullmatch(r'[a-z][a-z0-9-]*', name) is not None


def registered_skills(root, p=None):
    p = p if p is not None else read_json(path(root, POLICY))
    rows = p.get('skills', {})
    if not isinstance(rows, dict) or not rows or any(not subject_name(n) for n in rows):
        fail('policy-shape')
    result = {}
    for name, row in rows.items():
        directory = row.get('owned_root', SKILLS.get(name))
        if not isinstance(directory, str) or not directory:
            fail('policy-owned-root-required')
        path(root, directory + '/SKILL.md')
        result[name] = directory
    return result


def consumer_entry(root, name, p=None):
    row = (p if p is not None else policy(root))['skills'][name]
    legacy = {'vdd': 'scripts/vdd/compile_plan.py', 'quick-dev': 'scripts/quick_dev/run.py'}
    entry = row.get('entry', legacy.get(name))
    if not isinstance(entry, str):
        fail('policy-consumer-entry-required')
    path(root, entry)
    return entry


def owned_directory(root, name, p=None):
    """Read the existing sealed ownership; registration cannot rebind a core."""
    if name in SKILLS:
        return SKILLS[name]
    pointer = current(root)
    scopes = (pointer or {}).get('platforms', {})
    for _, scope in sorted(scopes.items(), key=lambda item: item[0] != platform_key()):
        if name in scope:
            value = record(root, scope[name])
            directory = value['candidate_skill'].get('owned_root')
            if value.get('skill') != name or not directory:
                fail('sealed-owned-root-missing')
            return directory
    return registered_skills(root, p)[name]


def policy(root):
    return _validate_policy(root, read_json(path(root, POLICY)))


def _validate_policy(root, raw, *, checked_paths=None):
    if raw.get('schema') not in {catalog.POLICY_V1, catalog.POLICY_V2}:
        fail('policy-shape')
    p = catalog.load_policy(raw)
    for name, directory in registered_skills(root, p).items():
        row = p['skills'][name]
        if directory not in row['roots'] or not row.get('suites'):
            fail('policy-required-skill-or-suite')
        entry = consumer_entry(root, name, p)
        if checked_paths is not None:
            checked_paths.update((directory + '/SKILL.md', entry))
        for target in row['suites']:
            source = target.split('::', 1)[0]
            if not source.endswith('.py') or 'test' not in Path(source).name:
                fail('policy-test-target')
            path(root, source)
            if checked_paths is not None:
                checked_paths.add(source)
    return p


def files(root, roots):
    result = {}
    for relative in roots:
        base = path(root, relative)
        for p in sorted(base.rglob('*')) if base.is_dir() else [base]:
            if set(p.relative_to(base if base.is_dir() else base.parent).parts) & SKIP_PARTS:
                continue
            if p.suffix in {'.pyc', '.pyo'}:
                continue
            if p.name.startswith('.env') or p.name.endswith('.user.toml'):
                continue
            if p.is_symlink() or getattr(p, 'is_junction', lambda: False)():
                fail('fingerprint-symlink')
            if p.is_file():
                name = p.relative_to(root).as_posix()
                if name.startswith(('logs/', STORE + '/', COMPONENT_STORE + '/')):
                    fail('circular-or-private-input')
                result[name] = digest(p.read_bytes())
    return dict(sorted(result.items()))


def test_configuration(root, targets):
    """Bind repository-owned pytest discovery inputs, never device configuration."""
    found = set()
    for target in targets:
        directory = path(root, target.split('::', 1)[0]).parent
        while directory.is_relative_to(root):
            for filename in ('conftest.py', 'pytest.ini', '.pytest.ini', 'pytest.toml', '.pytest.toml', 'pyproject.toml', 'tox.ini', 'setup.cfg'):
                item = directory / filename
                if item.is_file():
                    found.add(item.relative_to(root).as_posix())
            if directory == root:
                break
            directory = directory.parent
    return found


def suite_files(root, targets):
    sources = {target.split('::', 1)[0] for target in targets}
    return files(root, sorted(sources | test_configuration(root, targets)))


def _dependency_import_nodes(tree):
    """ADR-0041: imports are statements; expression subtrees cannot add any."""
    pending = [tree]
    for node in pending:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        if not isinstance(node, ast.expr):
            pending.extend(ast.iter_child_nodes(node))


@lru_cache(maxsize=512)
def _dependency_import_records(text):
    """Cache only a pure parse of exact current text, never an FS decision."""
    records = []
    for node in _dependency_import_nodes(ast.parse(text)):
        if isinstance(node, ast.Import):
            records.append(('import', 0, '', tuple(n.name for n in node.names)))
        else:
            records.append(('from', node.level, node.module or '', tuple(n.name for n in node.names)))
    return tuple(records)


def dependency_closure(root, inventory):
    """Conservative static local-import closure plus explicit policy data roots."""
    search = {root, root / 'scripts', root / 'scripts/sc', root / 'scripts/python'}
    if (root / POLICY).is_file():
        for directory in registered_skills(root).values():
            search.update(root / directory / folder for folder in ('scripts', 'tools'))
    search.update((root / p).parent for p in inventory if p.casefold().endswith('.py'))
    default_bases = frozenset(search)
    pending, seen = list(inventory), set()
    # Per-call resolution only. Never retain a filesystem decision across starts.
    resolutions = {}
    directories = {}
    def namespace(directory):
        # ADR-0041: index only actual directories within this fresh scan.
        # A missing parent stops resolution without probing every child path.
        if directory not in directories:
            try:
                with os.scandir(directory) as entries:
                    directories[directory] = {(entry.name.casefold() if os.name=='nt' else entry.name):
                        (entry.name,entry.is_file(),entry.is_dir()) for entry in entries}
            except (FileNotFoundError, NotADirectoryError):
                directories[directory] = {}
        return directories[directory]
    def entry(base,name):
        return namespace(base).get(name.casefold() if os.name=='nt' else name,('',False,False))
    def module_files(base,name):
        parts=name.split('.')
        for segment in parts[:-1]:
            actual,_,directory=entry(base,segment)
            if not directory:return []
            base=base/actual
        leaf=parts[-1];found=[]
        actual,file,_=entry(base,leaf+'.py')
        if file:found.append(base/actual)
        actual,_,directory=entry(base,leaf)
        initializer,is_file,_=entry(base/actual,'__init__.py') if directory else ('',False,False)
        if is_file:found.append(base/actual/initializer)
        return found
    while pending:
        relative = pending.pop()
        if relative in seen or not relative.casefold().endswith('.py'):
            continue
        seen.add(relative)
        source = path(root, relative)
        # Importing a module (and pytest package collection) executes parent
        # initializers too. Enqueue them so their own imports are also bound.
        for parent in source.parents:
            if parent == root or not parent.is_relative_to(root):
                break
            initializer = parent / '__init__.py'
            if initializer.is_file():
                dependency = initializer.relative_to(root).as_posix()
                if dependency not in inventory:
                    inventory.update(files(root, [dependency]))
                    pending.append(dependency)
        for kind, level, module, aliases in _dependency_import_records(source.read_text(encoding='utf-8-sig')):
            modules = []
            bases = search
            if kind == 'import':
                modules = list(aliases)
            else:
                name = module
                modules = [name, *[(name + '.' if name else '') + alias for alias in aliases if alias != '*']]
                if level:
                    base = source.parent
                    for _ in range(level - 1):
                        base = base.parent
                    bases = {base}
            base_key = default_bases if bases is search else frozenset(bases)
            for name in modules:
                if not name:
                    continue
                key = (name, base_key)
                if key not in resolutions:
                    found = []
                    for base in bases:
                        for p in module_files(base,name):
                            if p.is_relative_to(root) and p.relative_to(root).parts[0] not in {'logs', 'execution-plans'}:
                                found.append(p.relative_to(root).as_posix())
                    resolutions[key] = found
                for dependency in resolutions[key]:
                    if dependency not in inventory:
                        inventory.update(files(root, [dependency]))
                        pending.append(dependency)
    return dict(sorted(inventory.items()))




def validation_snapshot(root, name, p=None):
    p = p or policy(root)
    # ADR-0041: v2 component declarations are sealed inside the source policy.
    legacy_component = p['schema'] == catalog.POLICY_V1 and (root / COMPONENT_POLICY).is_file()
    required = [POLICY, *([COMPONENT_POLICY] if legacy_component else []), p['bootstrap_history'], 'scripts/skill_baseline.py', 'scripts/workflow_unit_budget.py',
                consumer_entry(root, name, p)]
    directory = owned_directory(root, name, p)
    if directory not in p['skills'][name]['roots']:
        required.append(directory)
    test_sources = {t.split('::', 1)[0] for t in p['skills'][name]['suites']}
    inventory = files(root, [*required, *p['shared_roots'], *p['skills'][name]['roots'],
                             *sorted(test_sources | test_configuration(root, p['skills'][name]['suites']))])
    inventory = dependency_closure(root, inventory)
    if DERIVED_PROJECTION in inventory:
        from knowledge_binding import projection_contract_digest
        inventory[DERIVED_PROJECTION] = projection_contract_digest(path(root, DERIVED_PROJECTION).read_bytes())
    return {'sha256': digest(wire(inventory)), 'files': inventory}


# ADR-0041: owned skill identity is independent of validation/execution context.
COMPONENT_POLICY = '.agents/skill-baselines/component-checks.v1.json'
COMPONENT_STORE = '.agents/skill-baselines/runtime-components'


def _owned_skill_file(name, relative, owned_root=None):
    prefix = (owned_root or SKILLS[name]) + '/'
    if not relative.startswith(prefix):
        return False
    parts = Path(relative[len(prefix):]).parts
    return not (set(parts) & (SKIP_PARTS | {'tests', 'test', 'test-data'})
                or Path(relative).suffix in {'.pyc', '.pyo'})


def _identity(inventory):
    inventory = dict(sorted(inventory.items()))
    return {'sha256': digest(wire(inventory)), 'files': inventory}


def validation_identity(skill):
    """Read old immutable records without rewriting or reclassifying evidence."""
    return skill.get('validation_snapshot', skill['fingerprint'])


def skill_identity(name, skill):
    owned_root = skill.get('owned_root', SKILLS.get(name))
    if not owned_root:
        fail('sealed-owned-root-missing')
    if 'validation_snapshot' in skill:
        result = skill['fingerprint']
        if result != _identity({p: h for p, h in validation_identity(skill)['files'].items()
                                if _owned_skill_file(name, p, owned_root)}):
            fail('sealed-skill-boundary-mismatch')
        return result
    return _identity({p: h for p, h in skill['fingerprint']['files'].items()
                      if _owned_skill_file(name, p, owned_root)})


def fingerprint(root, name, p=None, *, owned_root=None):
    """All owned package bytes; external imports stay separate components.

    Policy roots cannot redefine or shrink this boundary. Tests and their
    configuration remain in the complete, independently sealed validation
    snapshot. Internal references/schemas/assets/runtime helpers remain owned.
    """
    # Approved records supply their sealed directory, independently of live policy.
    package_root = owned_root or owned_directory(root, name, p)
    base = path(root, package_root)
    physical = _cleanup_io_path(base, force=True)
    inventory = {}
    def unreadable(error):
        raise error
    for directory, dirs, names in os.walk(physical, followlinks=False, onerror=unreadable):
        # Excluded validation inputs must not be read/parsed or followed while
        # deciding owned Skill identity. Their own validation gate owns them.
        dirs[:] = [d for d in dirs if d not in SKIP_PARTS | {'tests', 'test', 'test-data'}]
        parent = Path(directory)
        for leaf in [*dirs, *names]:
            item = parent / leaf
            relative = package_root + '/' + item.relative_to(physical).as_posix()
            if (item.name.startswith('.env') or item.name.endswith('.user.toml')
                    or not _owned_skill_file(name, relative, package_root)):
                continue
            metadata = item.lstat()
            if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                fail('owned-skill-reparse-input')
            if stat.S_ISREG(metadata.st_mode):
                inventory[relative] = digest(item.read_bytes())
            elif not stat.S_ISDIR(metadata.st_mode):
                fail('owned-skill-object-type')
    if package_root + '/SKILL.md' not in inventory:
        fail('missing-owned-skill-instructions')
    return _identity(inventory)


def _runtime_file(relative):
    parts = Path(relative).parts
    return (not set(parts) & {'tests', 'test', 'test-data', '__pycache__'}
            and not Path(relative).name.startswith('conftest.')
            and not relative.startswith(('knowledge/', 'execution-plans/', 'task-data/',
                'requirements/', 'scripts/task_extensions/', 'docs/', '.github/',
                '.agents/skill-baselines/'))
            and relative != '.gitignore')


def runtime_identity(name, skill):
    if 'runtime_fingerprint' in skill:
        return skill['runtime_fingerprint']
    return _identity({p: h for p, h in validation_identity(skill)['files'].items()
                      if not _owned_skill_file(name, p, skill.get('owned_root')) and _runtime_file(p)})


def runtime_fingerprint(root, name):
    # Use the actual static import closure plus explicit shared data roots.
    # Exclusion applies after closure: an extension can never hide its imports.
    p = policy(root)
    directory = owned_directory(root, name, p)
    roots = ['scripts/skill_baseline.py', 'scripts/workflow_unit_budget.py',
             consumer_entry(root, name, p),
             *p['skills'][name]['roots'], *p['shared_roots']]
    if directory not in roots:
        roots.append(directory)
    roots = [item for item in roots if _runtime_file(item)]
    inventory = {item: sha for item, sha in files(root, roots).items()
                 if _runtime_file(item)}
    inventory = dependency_closure(root, inventory)
    if any(p.startswith(directory + '/') and not _owned_skill_file(name, p, directory)
           for p in inventory):
        _component_fail('owned-runtime-imports-test-input')
    return _identity({item: sha for item, sha in inventory.items()
                      if _runtime_file(item) and not _owned_skill_file(name, item, directory)})


def _component_fail(reason):
    raise ValueError('COMPONENT_VALIDATION:runtime:' + reason)


def component_policy(root):
    """ADR-0041: v2 derives components; legacy fixtures keep their file contract."""
    raw = read_json(path(root, POLICY))
    if raw.get('schema') == catalog.POLICY_V2:
        return catalog.component_policy(raw)
    if raw.get('schema') != catalog.POLICY_V1:
        fail('policy-shape')
    return read_json(path(root, COMPONENT_POLICY))


def _component_contract(root, name):
    raw = component_policy(root)
    if (set(raw) != {'schema', 'authority', 'skills'}
            or raw['schema'] != 'toolchain.runtime-component-policy.v1'
            or name not in raw['skills']):
        _component_fail('policy-shape')
    targets = raw['skills'][name].get('targets')
    reviewed = raw['skills'][name].get('reviewed_paths')
    declared = policy(root)['skills'][name]['suites']
    if (set(raw['skills'][name]) != {'targets', 'reviewed_paths'} or not isinstance(targets, list)
            or not targets or len(set(targets)) != len(targets)
            or any(t not in declared and t.split('::', 1)[0] not in declared for t in targets)):
        _component_fail('mandatory-targets-not-declared')
    if (not isinstance(reviewed, list) or len(set(reviewed)) != len(reviewed)
            or any(not _runtime_file(p) or _owned_skill_file(name, p, owned_directory(root, name)) for p in reviewed)):
        _component_fail('reviewed-runtime-scope')
    for relative in reviewed:
        path(root, relative, exists=False)
    return {'policy_sha256': digest(wire(raw)), 'targets': targets,
            'reviewed_paths': reviewed,
            'test_files': dependency_closure(root, suite_files(root, targets)),
            'cases': test_inventory(root, targets)}


def _component_subject(root, name, enrolled):
    return {'skill': name, 'skill_core': skill_identity(name, enrolled['skills'][name]),
            'runtime': runtime_identity(name, enrolled['skills'][name]),
            'contract': _component_contract(root, name), 'tools': tool_versions(),
            'environment': enrolled['runtime_environment']}


def _component_environment():
    """Fresh interpreter and installed-input identity, independent of task data.

    The full original environment is retained in the native frozen context.
    Task options/environment continue through their own native execution gate.
    No installed-file, interpreter, permission or timestamp cache is used.
    """
    installed = {}
    for distribution in importlib.metadata.distributions():
        for relative in distribution.files or ():
            if str(relative).endswith(('.pyc', '.pyo')):
                continue
            item = Path(distribution.locate_file(relative)).resolve()
            key = str(item)
            if key not in installed:
                installed[key] = digest(item.read_bytes()) if item.is_file() else None
    images = {str(Path(p).resolve()): digest(Path(p).read_bytes())
              for p in {sys.executable, getattr(sys, '_base_executable', sys.executable)}}
    return {'images': images, 'installed_inputs_sha256': digest(wire(installed)),
            'platform': platform.platform(), 'optimize': sys.flags.optimize,
            'utf8_mode': sys.flags.utf8_mode, 'xoptions': sys._xoptions}


def _verify_component_record(root, reference, expected):
    location = path(root, reference['path'])
    if (not location.is_relative_to(root / COMPONENT_STORE)
            or digest(_cleanup_io_path(location, force=True).read_bytes()) != reference['sha256']):
        _component_fail('record-integrity')
    value = read_json(location)
    if (value.get('schema') != 'toolchain.runtime-component-validation.v1'
            or value.get('subject') != expected or value.get('authorizes') != ['runtime-component']):
        _component_fail('record-subject')
    # The native session was fully checked at qualification. Recheck sealed
    # history bytes and every real attempt; do not require today's unrelated
    # Knowledge/task inputs to equal that historical validation context.
    for artifact in value['history']:
        item = path(root, artifact['path'])
        if digest(_cleanup_io_path(item, force=True).read_bytes()) != artifact['sha256']:
            _component_fail('history-integrity')
    from skill_baseline_continuation import attempt
    if [row['target'] for row in value['proofs']] != expected['contract']['targets']:
        _component_fail('incomplete-targets')
    for row in value['proofs']:
        for observation in row['attempts']:
            actual = attempt(sys.modules[__name__], root, row['target'],
                path(root, observation['source']['path']).parent, observation['binding'])
            if actual != observation or actual['outcome'] != 'passed':
                _component_fail('failed-or-changed-attempt')
        if not row['attempts']:
            _component_fail('unobserved-target')
    return value


def require_runtime_component(root, name, admission):
    """A runtime defect never becomes a skill-core expiration diagnostic."""
    try:
        current_runtime = runtime_fingerprint(root, name)
        environment = _component_environment()
        if (not admission.get('receipt_exceptions') and admission.get('receipt_runtime_matches',True)
                and admission['platform'] == platform_key() and admission['tool_versions'] == tool_versions()
                and admission.get('runtime_environment') == environment
                and runtime_identity(name, admission['candidate_skill']) == current_runtime):
            return  # Actual historical passing proof still covers these bytes.
        pointer = read_json(path(root, COMPONENT_STORE + '/current.json'))
        if pointer.get('schema') != 'toolchain.runtime-component-pointer.v1':
            _component_fail('pointer-shape')
        # Compute only the relevant core/runtime/check inputs, not a new full
        # suite candidate. A knowledge/task edit cannot invalidate this record.
        subject = {'skill': name, 'skill_core': fingerprint(root, name),
                   'runtime': current_runtime, 'contract': _component_contract(root, name),
                   'tools': tool_versions(), 'environment': environment}
        _verify_component_record(root, pointer['skills'][name], subject)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        if str(exc).startswith('COMPONENT_VALIDATION:'):
            raise
        _component_fail('qualification-required:' + str(exc).removeprefix('SKILL_ADMISSION:'))


def validate_runtime_component(root, enrolled, out, *, workers=None):
    """Native owned-process partial validation; never publishes skill records.

    The full candidate still binds evidence, nonces, cumulative budget and
    all execution inputs. Only explicitly mandatory component targets run.
    Their passing results remain reusable by this same frozen candidate.
    """
    names = list(enrolled['skills'])
    subjects = {n: _component_subject(root, n, enrolled) for n in names}
    for name in names:
        reference = (current(root) or {}).get('platforms', {}).get(platform_key(), {}).get(name)
        if reference:
            previous = record(root, reference)
            _verify_admission_proofs(root, previous)
            before = runtime_identity(name, previous['candidate_skill'])['files']
        else:
            before = {}
        pointer = path(root, COMPONENT_STORE + '/current.json', exists=False)
        if pointer.exists():
            ref = read_json(pointer).get('skills', {}).get(name)
            if ref:
                old_location = path(root, ref['path'])
                if (not old_location.is_relative_to(root / COMPONENT_STORE)
                        or digest(_cleanup_io_path(old_location, force=True).read_bytes()) != ref['sha256']):
                    _component_fail('previous-record-integrity')
                previous = read_json(old_location)
                _verify_component_record(root, ref, previous['subject'])
                before = previous['subject']['runtime']['files']
        after = subjects[name]['runtime']['files']
        changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
        if not changed <= set(subjects[name]['contract']['reviewed_paths']):
            _component_fail('unreviewed-runtime-changes:' + ','.join(sorted(changed - set(subjects[name]['contract']['reviewed_paths']))))
    targets = sorted({t for value in subjects.values() for t in value['contract']['targets']})
    from skill_baseline_continuation import run, validate_session
    result = run(sys.modules[__name__], root, enrolled, out, workers=workers, frozen_targets=targets)
    session = validate_session(sys.modules[__name__], root, result['session'], live=True)
    proofs = {}
    for name in names:
        selected = []
        for target in subjects[name]['contract']['targets']:
            rows = [u for u in session['units'].values() if u['skill'] == name and u['target'] == target]
            if (len(rows) != 1 or rows[0]['state'] != 'passed' or not rows[0]['attempts']
                    or any(a['outcome'] != 'passed' for a in rows[0]['attempts'])):
                _component_fail('failed-unconfirmed-or-unobserved:' + target)
            selected.append({'target': target, 'attempts': rows[0]['attempts']})
        proofs[name] = selected
    fresh = candidate(root, names)
    if subjects != {n: _component_subject(root, n, fresh) for n in names}:
        _component_fail('inputs-changed')
    store = path(root, COMPONENT_STORE, exists=False)
    _cleanup_io_path(store, force=True).mkdir(parents=True, exist_ok=True)
    lock = _cleanup_io_path(store / 'publishing.lock', force=True)
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        pointer_path = store / 'current.json'
        pointer = (read_json(pointer_path) if pointer_path.exists() else
                   {'schema': 'toolchain.runtime-component-pointer.v1', 'skills': {}})
        history = [dict(path=result['session'], sha256=digest(
            _cleanup_io_path(path(root, result['session']), force=True).read_bytes())), session['context']]
        for name in names:
            value = {'schema': 'toolchain.runtime-component-validation.v1', 'subject': subjects[name],
                     'history': history, 'proofs': proofs[name], 'authorizes': ['runtime-component']}
            relative = COMPONENT_STORE + '/' + name + '/' + digest(wire(value)) + '.json'
            destination = path(root, relative, exists=False)
            if not _cleanup_io_path(destination, force=True).exists():
                atomic(destination, value)
            reference = {'path': relative, 'sha256': digest(_cleanup_io_path(destination, force=True).read_bytes())}
            _verify_component_record(root, reference, subjects[name])
            pointer['skills'][name] = reference
        atomic(pointer_path, pointer, replace=pointer_path.exists())
    finally:
        os.close(fd)
        lock.unlink()
    return {'status': 'component-qualified', 'skills': names, 'session': result['session'],
            'skill_admission_updated': False, 'authorizes': ['runtime-component']}


def platform_key():
    return platform.system().lower() + '-py' + '.'.join(map(str, sys.version_info[:2]))


def tool_versions():
    return {'platform': platform_key(), 'python': platform.python_version(),
            'pytest': importlib.metadata.version('pytest')}


def _strip_doc(body):
    return [n for n in body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                                   and isinstance(n.value.value, str))]


class _TestDisplayLabels(ast.NodeTransformer):
    """Normalize only declared pytest display/CER metadata, not test inputs."""
    def visit_Call(self, node):
        node = self.generic_visit(node)
        name = ast.unparse(node.func)
        if name == 'pytest.mark.parametrize':
            node.keywords = [kw for kw in node.keywords if kw.arg != 'ids']
        elif name == 'pytest.param':
            keywords = []
            for kw in node.keywords:
                if kw.arg == 'id':
                    continue
                if kw.arg == 'marks':
                    value = kw.value
                    if isinstance(value, (ast.List, ast.Tuple)):
                        value.elts = [mark for mark in value.elts if not self._cer(mark)]
                        if not value.elts:
                            continue
                    elif self._cer(value):
                        continue
                keywords.append(kw)
            node.keywords = keywords
        return node

    @staticmethod
    def _cer(node):
        return isinstance(node, ast.Call) and ast.unparse(node.func) == 'pytest.mark.cer_assertion'


def test_inventory_source(text, relative, selected=()):
    """ADR-0041: cache only exact source parses, with defensive result copies.

    Callers still read current source bytes on every invocation. Filesystem
    identity, candidate, environment, evidence and admission are never cached.
    """
    inventory = _test_inventory_source_cached(text, relative)
    selected = tuple(tuple(s) for s in selected)
    if selected and all(selected):
        keys = {relative + '::' + '::'.join(s) for s in selected}
        inventory = {key:value for key,value in inventory.items() if key in keys}
    return deepcopy(inventory)


def _literal_assertion_helpers(tree):
    """Recognize only a local direct assert with an optional failure print."""
    bindings = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [value.asname or value.name.split('.')[0] for value in node.names]
        else:
            names = [value.id for value in ast.walk(node) if isinstance(value, ast.Name)
                     and isinstance(value.ctx, (ast.Store, ast.Del))]
        for name in names: bindings[name] = bindings.get(name, 0) + 1
    helpers = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.decorator_list or bindings.get(node.name) != 1:
            continue
        args = node.args
        if (args.posonlyargs or args.vararg or args.kwarg or args.kwonlyargs or args.defaults
                or not args.args or len(args.args) > 2):
            continue
        parameter = args.args[0].arg
        body = _strip_doc(node.body)
        if len(body) not in (1, 2): continue
        guard = body[-1]
        if (not isinstance(guard, ast.Assert) or not isinstance(guard.test, ast.Name)
                or guard.test.id != parameter
                or (guard.msg is not None and not isinstance(guard.msg, ast.Constant))):
            continue
        if len(body) == 2:
            branch = body[0]
            if (not isinstance(branch, ast.If) or branch.orelse or len(branch.body) != 1
                    or not isinstance(branch.test, ast.UnaryOp) or not isinstance(branch.test.op, ast.Not)
                    or not isinstance(branch.test.operand, ast.Name) or branch.test.operand.id != parameter):
                continue
            statement = branch.body[0]
            if (not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call)
                    or not isinstance(statement.value.func, ast.Name) or statement.value.func.id != 'print'):
                continue
            call = statement.value
            allowed = (ast.Call, ast.Name, ast.Load, ast.Constant, ast.BinOp, ast.Add, ast.keyword)
            if (any(not isinstance(value, allowed) for value in ast.walk(call))
                    or any(isinstance(value, ast.Call) and value is not call for value in ast.walk(call))
                    or any(isinstance(value, ast.Name) and value.id not in {a.arg for a in args.args} | {'print'}
                           for value in ast.walk(call))):
                continue
        helpers[node.name] = len(args.args)
    return helpers


@lru_cache(maxsize=128)
def _test_inventory_source_cached(text, relative):
    """Parse only source text; historical archives are never imported or collected."""
    result = {}
    tree = ast.parse(text.lstrip('\ufeff'))
    literal_helpers = _literal_assertion_helpers(tree)
    def visit(nodes, prefix=''):
        for node in nodes:
            if isinstance(node, ast.ClassDef):
                visit(node.body, prefix + node.name + '::')
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
                key = prefix + node.name
                clean = deepcopy(node)
                clean.name = 'test'
                clean.body = _strip_doc(clean.body)
                for n in ast.walk(clean):
                    if isinstance(n, ast.Assert):
                        n.msg = None
                clean.body = [n for n in clean.body if not (isinstance(n, ast.Expr)
                    and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                    and n.value.func.id == 'print')]
                # Assertion labels and comments do not constitute new behavior.
                clean.decorator_list = [d for d in clean.decorator_list
                    if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                            and d.func.attr == 'cer_assertion')]
                clean.decorator_list = [_TestDisplayLabels().visit(d) for d in clean.decorator_list]
                body = [ast.dump(n, include_attributes=False) for n in clean.body]
                assertions = [ast.dump(n.test, include_attributes=False) for n in ast.walk(clean)
                    if isinstance(n, ast.Assert) and not isinstance(n.test, ast.Constant)
                    and any(isinstance(v, ast.Name) for v in ast.walk(n.test))
                    and not (isinstance(n.test, ast.Compare) and len(n.test.comparators) == 1
                             and ast.dump(n.test.left) == ast.dump(n.test.comparators[0]))]
                assertions += [ast.dump(n, include_attributes=False) for n in ast.walk(clean)
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and ((isinstance(n.func.value, ast.Name)
                          and ((n.func.value.id == 'self' and n.func.attr.startswith('assert'))
                               or (n.func.value.id == 'pytest' and n.func.attr == 'raises')))
                         or (n.func.attr == 'raises' and isinstance(n.func.value, ast.Call)
                             and isinstance(n.func.value.func, ast.Name)
                             and n.func.value.func.id == '__import__'
                             and len(n.func.value.args) == 1 and not n.func.value.keywords
                             and isinstance(n.func.value.args[0], ast.Constant)
                             and n.func.value.args[0].value == 'pytest'))]
                shadowed = {value.arg for value in ast.walk(clean.args) if isinstance(value, ast.arg)}
                shadowed.update(value.id for value in ast.walk(clean) if isinstance(value, ast.Name)
                                and isinstance(value.ctx, (ast.Store, ast.Del)))
                shadowed.update(value.name for value in ast.walk(clean)
                                if isinstance(value, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                                and value is not clean)
                for value in ast.walk(clean):
                    if (not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name)
                            or value.func.id not in literal_helpers or value.func.id in shadowed
                            or value.keywords or len(value.args) != literal_helpers[value.func.id]):
                        continue
                    predicate = value.args[0]
                    if (not isinstance(predicate, ast.Constant)
                            and any(isinstance(part, ast.Name) for part in ast.walk(predicate))):
                        assertions.append(ast.dump(predicate, include_attributes=False))
                result[relative + '::' + key] = {
                    'semantic_sha256': digest(ast.dump(clean, include_attributes=False).encode()),
                    'body': body, 'assertions': assertions,
                    'can_append_assertions': not any(isinstance(n, (ast.Return, ast.Raise)) for n in clean.body),
                    'signature': ast.dump(clean.args, include_attributes=False),
                    'decorators': [ast.dump(d, include_attributes=False) for d in clean.decorator_list]}
    visit(tree.body)
    return result


def test_inventory(root, targets):
    result = {}
    for relative in sorted({t.split('::', 1)[0] for t in targets}):
        selected = [t.split('::')[1:] for t in targets if t.split('::', 1)[0] == relative]
        result.update(test_inventory_source(path(root, relative).read_text(encoding='utf-8-sig'), relative, selected))
    return result


def check_increment(old, new, *, migration_proof=None, fingerprint_files=None, predecessor_files=None):
    transitions = {}
    if migration_proof is not None:
        from test_contract_migrations import validate_proof
        try:
            transitions = validate_proof(migration_proof, new, fingerprint_files or {}, test_inventory_source)
        except (ValueError, KeyError, TypeError) as exc:
            fail('test-contract-migration-invalid:' + str(exc))
    old_values = {v['semantic_sha256'] for v in old.values()}
    incremental = []
    consumed = set()
    for key, previous in old.items():
        matches = [k for k, v in new.items() if k not in consumed
                   and previous['semantic_sha256'] == v['semantic_sha256']]
        if matches:
            consumed.add(key if key in matches else matches[0])
            continue
        successor = transitions.get((key, previous['semantic_sha256']))
        if successor is not None:
            if (predecessor_files or {}).get(successor['source_path']) != successor['archive_sha256']:
                fail('test-contract-migration-predecessor-source-mismatch:' + key)
            successor = successor['key']
            if successor in consumed:
                fail('test-contract-migration-successor-reused:' + key)
            incremental.append(successor)
            consumed.add(successor)
            continue
        current = new.get(key)
        if (not current or key in consumed or not previous.get('can_append_assertions', False)
                or current['signature'] != previous['signature']
                or current['decorators'] != previous['decorators']
                or current['body'][:len(previous['body'])] != previous['body']
                or not set(previous['assertions']) < set(current['assertions'])):
            fail('test-removed-or-nonadditive-change:' + key)
        incremental.append(key)
        consumed.add(key)
    incremental += [k for k, v in new.items()
                    if v['semantic_sha256'] not in old_values and v['assertions']]
    if not incremental:
        fail('no-substantive-test-increment')
    return sorted(set(incremental))


def candidate(root, names):
    p = policy(root)
    out = {'schema': 'toolchain.skill-baseline-candidate.v1', 'policy_sha256': digest(wire(p)),
           'runner_sha256': digest(path(root, 'scripts/skill_baseline.py').read_bytes()),
           'tool_versions': tool_versions(),
           'runtime_environment': _component_environment(),
           'skills': {}}
    for name in names:
        targets = p['skills'][name]['suites']
        inventory = test_inventory(root, targets)
        suite = {'targets': targets, 'files': suite_files(root, targets),
                 'cases': inventory}
        if not inventory:
            fail('empty-test-inventory')
        content = validation_snapshot(root, name, p)
        from test_contract_migrations import build_proof
        proof = build_proof(root, name, inventory, content['files'], test_inventory_source)
        if proof is not None:
            suite['contract_migrations'] = proof
        out['skills'][name] = {**({'owned_root': owned_directory(root, name, p)} if name not in SKILLS else {}), 'fingerprint': fingerprint(root, name), 'validation_snapshot': content, 'runtime_fingerprint': runtime_fingerprint(root, name),
                               'suite_sha256': digest(wire(suite)), 'suite': suite}
    return out


def bootstrap_history(root, enrolled):
    """Bind first admission to retained source analysis and runnable case mappings."""
    history = read_json(path(root, policy(root)['bootstrap_history']))
    if (history.get('schema') != 'toolchain.skill-bootstrap-history.v1'
            or not set(enrolled['skills']) <= set(history.get('skills', {}))
            or not history.get('fixed_main') or not history.get('scope_start_exclusive')
            or (set(enrolled['skills']) & set(SKILLS) and set(history.get('merge_boundaries', {})) != {'8-24', '8-05'})):
        fail('bootstrap-history-shape')
    for name in enrolled['skills']:
        row = history['skills'][name]
        source = row['source_analysis']
        if digest(path(root, source['path']).read_bytes()) != source['sha256']:
            fail('bootstrap-history-source-mismatch')
        families = row.get('families', [])
        if not families or len({f['id'] for f in families}) != len(families):
            fail('bootstrap-history-families')
        available = enrolled['skills'][name]['suite']['cases']
        for family in families:
            if (not family.get('intent') or not family.get('commits')
                    or not family.get('implementation') or not family.get('replacement_basis')
                    or not family.get('tests') or not set(family['tests']) <= set(available)):
                fail('bootstrap-history-uncovered-family:' + family['id'])
    return history


def validate_report(report, nonce):
    if (report.get('schema') != 'toolchain.skill-baseline-case-report.v1'
            or report.get('stage') != 'baseline-regression'
            or report.get('nonce') != nonce or report.get('complete') is not True
            or report.get('exit_code') != 0 or report.get('errors') != [] or not report.get('selected')):
        fail('missing-or-failed-case-report')
    events = {}
    for row in report.get('events', []):
        key = (row['node_id'], row['phase'])
        if key in events:
            fail('ambiguous-case-report')
        events[key] = row
    selected = report['selected']
    if len(set(selected)) != len(selected) or set(selected) != set(report.get('collected', {})):
        fail('invalid-selection')
    for node in selected:
        for phase in ('setup', 'call', 'teardown'):
            row = events.get((node, phase), {})
            if row.get('outcome') != 'passed' or row.get('xfail'):
                fail('failed-skipped-or-unobserved-case:' + node)
    return len(selected)


def current(root):
    p = path(root, STORE + '/current.json', exists=False)
    if not p.exists():
        return None
    value = read_json(p)
    if value.get('schema') != SCHEMA:
        fail('current-record-shape')
    return value


def record(root, reference):
    if not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}:
        fail('admission-reference-shape')
    p = path(root, reference['path'])
    if not p.is_relative_to(root / STORE) or digest(_cleanup_io_path(p, force=True).read_bytes()) != reference['sha256']:
        fail('admission-record-corrupt')
    value = read_json(p)
    if value.get('schema') not in {SCHEMA,evidence_contract.ADMISSION}:
        fail('admission-record-shape')
    if (value['schema']==evidence_contract.ADMISSION)!=bool(value.get('coverage')):
        fail('admission-coverage-schema')
    if value.get('continuation'):
        from skill_baseline_continuation import validate_certificate
        validate_certificate(sys.modules[__name__], root, value['continuation'], admission=value)
    return value


def _publication_scope(snapshot, catalog):
    """Exclude only indexed content/positions, never eligibility or source scope."""
    semantic = deepcopy(catalog)
    semantic.pop('source_snapshot', None)
    for module in semantic['modules']:
        for field in ('source_sha256', 'content', 'anchor', 'anchors', 'title'):
            module.pop(field, None)
        for resource in module.get('resources', []):
            resource.pop('source_sha256', None)
    sources = [{k: row[k] for k in ('path', 'source_role')} for row in snapshot['sources']]
    return digest(wire({'catalog': semantic, 'sources': sources}))


def _publication_binding(root, fingerprint_files):
    """Seal native producer evidence, not a caller-provided exemption flag.

    Ordinary code changes retain their existing admission path when Knowledge
    is absent/stale. Such a record cannot authorize a later data-only refresh.
    """
    from knowledge_binding import _publication_binding as owner_binding
    return owner_binding(root, fingerprint_files)



def _publication_bindings(root, enrolled):
    result, observed = {}, {}
    for name, skill in enrolled['skills'].items():
        files_ = validation_identity(skill)['files']
        version = files_.get(DERIVED_PROJECTION)
        if version and version not in observed:
            observed[version] = _publication_binding(root, files_)
        if version and observed[version] is not None:
            result[name] = observed[version]
    return result


def _projection_certificate_matches(text, expected):
    from knowledge_binding import projection_contract_digest
    raw = text.encode('utf-8')
    # Raw certificates remain immutable historical inputs, never current admission.
    return expected in {digest(raw), projection_contract_digest(raw)}


def _sealed_projection(value):
    """Historical certificates are hash-sealed by native admission records.

    They do not depend on retaining every old Knowledge generation forever.
    New measurements must separately match freshly validated native evidence.
    """
    try:
        binding = value['derived_publication']
        if (set(binding) != {'schema', 'pointer', 'projection_text', 'scope_sha256', 'inputs_sha256', 'authorization'}
                or binding['schema'] != 'toolchain.skill-derived-publication.v1'
                or not _projection_certificate_matches(binding['projection_text'], validation_identity(value['candidate_skill'])['files'][DERIVED_PROJECTION])):
            return None
        projection = json.loads(binding['projection_text'])
        if (set(projection) != {'schema_version', 'source_snapshot_id', 'catalog_sha256', 'policy_revision', 'policy_sha256', 'projections'}
                or projection['source_snapshot_id'] != binding['pointer']['source_snapshot_id']
                or binding['authorization']['summary']['caller'] != 'maintain-knowledge-base'
                or set(binding['inputs_sha256']) != {'policy', 'exclusions', 'query_suite'}):
            return None
        for key in ('source_snapshot_id', 'catalog_sha256'):
            projection.pop(key)
        return projection
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _derived_refresh(previous, successor):
    try:
        old, new = previous['candidate_skill'], successor['candidate_skill']
        a, b = validation_identity(old)['files'], validation_identity(new)['files']
        if ({p for p in a.keys() | b.keys() if a.get(p) != b.get(p)} != {DERIVED_PROJECTION}
                or old['suite'] != new['suite'] or old['suite_sha256'] != new['suite_sha256']
                or any(previous[k] != successor[k] for k in ('policy_sha256', 'runner_sha256', 'tool_versions'))):
            return False
        old_projection, new_projection = _sealed_projection(previous), _sealed_projection(successor)
        if old_projection is None or new_projection is None or old_projection != new_projection:
            return False
        a, b = previous['derived_publication'], successor['derived_publication']
        return (a['scope_sha256'] == b['scope_sha256'] and a['inputs_sha256'] == b['inputs_sha256']
                and a['pointer']['generation_id'] != b['pointer']['generation_id'])
    except (KeyError, TypeError):
        return False


def _transition_increment(root, previous, enrolled, name, bindings):
    successor = {k: enrolled[k] for k in ('policy_sha256', 'runner_sha256', 'tool_versions')}
    successor.update(candidate_skill=enrolled['skills'][name], derived_publication=bindings.get(name))
    if _derived_refresh(previous, successor):
        _verify_admission_proofs(root, previous)
        return []
    return check_increment(previous['candidate_skill']['suite']['cases'], successor['candidate_skill']['suite']['cases'],
        migration_proof=successor['candidate_skill']['suite'].get('contract_migrations'),
        fingerprint_files=validation_identity(successor['candidate_skill'])['files'],
        predecessor_files=previous['candidate_skill']['suite']['files'])


def _verify_admission_proofs(root, value):
    targets = value['candidate_skill']['suite']['targets']
    sealed = None
    coverage = None
    if value.get('coverage'):
        from skill_baseline_evidence import read_coverage_certificate
        coverage=read_coverage_certificate(sys.modules[__name__],root,value,live=False)
    if value.get('continuation'):
        from skill_baseline_continuation import validate_certificate
        sealed = validate_certificate(sys.modules[__name__],root,value['continuation'],value)
    for index, unit in enumerate(value['results']):
        proof = path(root, unit['proof'])
        physical = _cleanup_io_path(proof, force=True)
        if digest(physical.read_bytes()) != unit['proof_sha256']:
            fail('regression-proof-corrupt')
        with gzip.open(physical, 'rb') as stream:
            raw = stream.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            fail('oversized-regression-proof')
        observed = json.loads(raw)
        if coverage:
            from skill_baseline_evidence import verify_current_proof
            verify_current_proof(sys.modules[__name__],root,coverage,value,index,unit,observed)
        else:validate_report(observed, unit['nonce'])
        if sealed and sealed.get('schema')=='toolchain.frozen-regression-certificate.v2':
            from skill_baseline_evidence import verify_proof_claim
            verify_proof_claim(sys.modules[__name__],sealed,value,index,unit,observed)
    if coverage:
        from skill_baseline_evidence import required_targets
        targets=required_targets(sys.modules[__name__],root,
            {'skills':{value['skill']:value['candidate_skill']}},coverage['policy'])[value['skill']]
    if [u['target'] for u in value['results']] != targets:
        fail('incomplete-mandatory-suite')


def lineage(root, name, pointer, reference, value):
    genesis = path(root, STORE + '/bootstrap.json')
    if digest(genesis.read_bytes()) != pointer.get('bootstrap_sha256'):
        fail('bootstrap-record-corrupt')
    initial = read_json(genesis)['initial']['platforms']
    visited = set()
    while True:
        if reference['sha256'] in visited or value.get('skill') != name:
            fail('admission-lineage-cycle-or-skill')
        visited.add(reference['sha256'])
        previous = value.get('predecessor')
        if previous is None:
            original = (value.get('bootstrap') is True and initial.get(value['platform'], {}).get(name) == reference)
            added = (value.get('bootstrap') is False and value.get('initial_enrollment') is True
                     and pointer.get('enrollments', {}).get(value['platform'], {}).get(name) == reference)
            if not (original or added):
                fail('invalid-bootstrap-lineage')
            return
        if value.get('bootstrap') is not False:
            fail('repeated-bootstrap')
        old = record(root, previous)
        changed = (old['candidate_skill']['fingerprint'] != value['candidate_skill']['fingerprint']
                   if 'validation_snapshot' not in value['candidate_skill'] else
                   skill_identity(name, old['candidate_skill']) != skill_identity(name, value['candidate_skill']))
        refreshed = _derived_refresh(old, value)
        if refreshed:
            _verify_admission_proofs(root, old)
        expected = ([] if refreshed else
                    check_increment(old['candidate_skill']['suite']['cases'],
                                    value['candidate_skill']['suite']['cases'],
                        migration_proof=value['candidate_skill']['suite'].get('contract_migrations'),
                        fingerprint_files=validation_identity(value['candidate_skill'])['files'],
                        predecessor_files=old['candidate_skill']['suite']['files'])) if changed else []
        if expected != value.get('incremental_tests'):
            fail('test-increment-lineage-mismatch')
        reference, value = previous, old


def approved(root, name):
    """ADR-0041: historical proof integrity plus current owned skill bytes only.

    Runtime/platform/knowledge/task qualification is a separate execution check.
    Legacy records retain their original bytes and full validation snapshots.
    """
    pointer = current(root)
    if pointer is None:
        fail('no-approved-baseline')
    receipt_run=pointer.get('receipt_runs',{}).get(platform_key())
    if receipt_run:
        from skill_receipt_release import approved as receipt_approved
        return receipt_approved(sys.modules[__name__],root,name,receipt_run)
    scopes = pointer.get('platforms', {})
    references = [scope[name] for key, scope in sorted(scopes.items(),
        key=lambda item: item[0] != platform_key()) if name in scope]
    if not references:
        fail('skill-not-tested')
    for ref in references:
        value = record(root, ref)
        lineage(root, name, pointer, ref, value)
        sealed = value['candidate_skill']
        if sealed['suite_sha256'] != digest(wire(sealed['suite'])):
            fail('sealed-suite-corrupt')
        _verify_admission_proofs(root, value)
        expected = fingerprint(root, name, owned_root=sealed.get('owned_root', SKILLS.get(name)))
        if skill_identity(name, sealed) == expected:
            if value.get('coverage'):
                from skill_baseline_evidence import read_coverage_certificate
                read_coverage_certificate(sys.modules[__name__],root,value,live=True)
            return value
    fail('skill-core-changed')


def _inside(raw, root, scratch):
    p = Path(raw)
    p = p if p.is_absolute() else root / p
    if p.is_symlink() or not p.resolve().is_relative_to(scratch.resolve()):
        return False
    return True


def fixture_command(root, scratch, name, argv, *, contract=None):
    """The candidate channel cannot run a formal task outside its test fixture."""
    if any(x in argv for x in ('--help', '-h')):
        return len(argv) == 1
    if contract is None:
        raw_policy = read_json(root / POLICY) if (root / POLICY).is_file() else {}
        contract = raw_policy.get('skills', {}).get(name, {}).get('fixture', {})
    profile = contract.get('profile', {'vdd': 'plan', 'quick-dev': 'implementation'}.get(name))
    if profile not in {'plan', 'implementation', 'paths'}:
        return False
    protected = (tuple(contract.get('path_options', [])) if profile == 'paths' else
                 (('--requirements', '--out-dir', '--result-json', '--task-bindings') if profile == 'plan' else
                 ('--plan', '--run-dir', '--out', '--first-use-contract', '--execution-request', '--snapshot-roots')))
    if profile == 'paths' and (not protected or any(not isinstance(flag, str) or not flag.startswith('--') for flag in protected)
            or not contract.get('required_paths') or not set(contract['required_paths']) <= set(protected)):
        return False
    if profile == 'paths' and (len(argv) % 2 or any(argv[i] not in protected for i in range(0, len(argv), 2))):
        return False
    values = {}
    for i, arg in enumerate(argv):
        option = arg.partition('=')[0]
        # Native argparse permits equals/abbreviated forms and last-value
        # repeats. The candidate channel deliberately accepts only one exact,
        # separated occurrence of each protected path option.
        if option.startswith('--') and option not in protected and any(
                flag.startswith(option) for flag in protected):
            return False
        if option in protected:
            if (arg != option or option in values or i + 1 == len(argv)
                    or argv[i + 1].startswith('--')):
                return False
            values[option] = argv[i + 1]
    if profile == 'paths':
        return (set(contract.get('required_paths', [])) <= set(values)
                and all(_inside(value, root, scratch) for value in values.values()))
    if profile == 'plan':
        if '--out-dir' not in values or not _inside(values['--out-dir'], root, scratch):
            return False
        readonly = '--admission-only' in argv or '--recommendation-only' in argv
        if not readonly and ('--requirements' not in values
                             or not _inside(values['--requirements'], root, scratch)):
            return False
        return all(field not in values or _inside(values[field], root, scratch)
                   for field in ('--result-json', '--task-bindings'))
    if '--plan' not in values or not _inside(values['--plan'], root, scratch):
        return False
    for field in ('--run-dir', '--out', '--first-use-contract', '--execution-request', '--snapshot-roots'):
        if field in values and not _inside(values[field], root, scratch):
            return False
    if '--execution-request' in values:
        value = read_json(Path(values['--execution-request']) if Path(values['--execution-request']).is_absolute()
                          else root / values['--execution-request'])
        if not _inside(value['out'], root, scratch):
            return False
        if any(not _inside(s['run_dir'], root, scratch) or not _inside(s['ready_path'], root, scratch)
               for s in value['slices']):
            return False
    bundle_path = Path(values['--plan'])
    bundle_path = bundle_path if bundle_path.is_absolute() else root / bundle_path
    if bundle_path.is_dir():
        bundle_path /= 'semantic-plan-bundle.v1.json'
    if bundle_path.is_file():
        bundle = read_json(bundle_path)
        for row in bundle.get('slices', []):
            for key in ('production_owners', 'allowed_write_paths', 'planned_new_files'):
                if any(not _inside(p, root, scratch) for p in row.get(key, [])):
                    return False
    return True


# ADR-0041: a query context lives for one actual ancestry check only. It is
# not a cached approval and never survives success, rejection or an exception.
_process_query = ContextVar("skill_baseline_process_query", default=None)


def _windows_process_snapshot():
    """Read one current OS-owned table instead of starting a shell per parent."""
    command = ('[Console]::OutputEncoding=[Text.UTF8Encoding]::new();'
               'ConvertTo-Json -InputObject @(Get-CimInstance Win32_Process -ErrorAction Stop | '
               'Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine) -Compress')
    done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', command],
                          capture_output=True, encoding='utf-8', timeout=10, shell=False, check=True)
    values = json.loads(done.stdout)
    if not isinstance(values, list):
        raise ValueError('OS process snapshot is not a table')
    records = {}
    for value in values:
        if (not isinstance(value, dict) or type(value.get('ProcessId')) is not int
                or value['ProcessId'] < 0 or value['ProcessId'] in records):
            raise ValueError('OS process snapshot has an invalid or ambiguous identity')
        records[value['ProcessId']] = value
    return records


def _process(pid):
    """Read OS-owned ancestry, never trust a PID or argv claimed by the ticket."""
    if platform.system() == 'Linux':
        base = Path('/proc') / str(pid)
        status = (base / 'status').read_text()
        parent = int(next(line.split(':', 1)[1] for line in status.splitlines() if line.startswith('PPid:')))
        argv = [v.decode('utf-8') for v in (base / 'cmdline').read_bytes().split(b'\0') if v]
        return parent, argv, (base / 'cwd').resolve(), (base / 'exe').resolve()
    if platform.system() == 'Windows':
        query = _process_query.get()
        if query is None:
            # Preserve the standalone helper's one-PID interface.
            command = ('[Console]::OutputEncoding=[Text.UTF8Encoding]::new();'
                       f'Get-CimInstance Win32_Process -Filter "ProcessId = {int(pid)}" | '
                       'Select-Object ParentProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress')
            done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', command],
                                  capture_output=True, encoding='utf-8', timeout=10, shell=False, check=True)
            value = json.loads(done.stdout)
        else:
            if 'records' not in query:
                query['records'] = _windows_process_snapshot()
            value = query['records'].get(int(pid))
            if value is None:
                raise ValueError('OS process is absent from the current snapshot')
        argv = [s.strip('"') for s in shlex.split(value['CommandLine'], posix=False)]
        return int(value['ParentProcessId']), argv, ROOT, Path(value['ExecutablePath']).resolve()
    fail('unsupported-test-channel-platform')



def _interpreter_image():
    """ADR-0041: bind the OS image of this trusted runtime, not its launcher."""
    if platform.system() == 'Windows':
        base = getattr(sys, '_base_executable', None)
        if not base or not Path(base).is_absolute():
            return None
        image = Path(base).resolve()
        if image.parent != Path(sys.base_prefix).resolve():
            return None
        return image
    return Path(sys.executable).resolve()


def _runner_ancestor(root, pid):
    token = _process_query.set({})
    try:
        cursor = os.getpid()
        for _ in range(32):
            parent, argv, cwd, executable = _process(cursor)
            if cursor == pid:
                rest = argv[1:]; cache_prefix_seen = False; utf8_seen = False
                while rest:
                    if rest[0] in ('-B', '-u'):
                        rest = rest[1:]; continue
                    # ADR-0041: explicit UTF-8 changes decoding, never caller authority.
                    if (not utf8_seen and len(rest)>=2 and rest[0]=='-X' and rest[1] in {'utf8','utf8=1'}):
                        utf8_seen=True;rest=rest[2:];continue
                    # Keep the native two-token cache prefix in addition to
                    # the explicit UTF-8 form; other -X forms still refuse.
                    if (not cache_prefix_seen and len(rest) >= 2 and rest[0] == '-X'
                            and rest[1].startswith('pycache_prefix=')):
                        prefix = rest[1].split('=', 1)[1]
                        if not prefix or not Path(prefix).is_absolute():return False
                        cache_prefix_seen = True; rest = rest[2:]; continue
                    break
                if len(rest) < 2 or rest[1] not in {'test','run','resume','orchestrate-run'} or executable != _interpreter_image():
                    return False
                # A redirected Windows runtime must also belong to this exact venv.
                if platform.system() == 'Windows' and executable != Path(sys.executable).resolve():
                    if parent <= 0 or _process(parent)[3] != Path(sys.executable).resolve():
                        return False
                entry = Path(rest[0])
                return (entry if entry.is_absolute() else cwd / entry).resolve() == root / 'scripts/skill_baseline.py'
            if parent <= 0 or parent == cursor:
                break
            cursor = parent
        return False
    finally:
        _process_query.reset(token)


class TestChannel:
    def __init__(self, root, scratch, enrolled, *, candidate_path=None):
        self.root, self.scratch, self.enrolled = root, scratch, enrolled
        self.candidate_path = candidate_path
        self.key = secrets.token_bytes(32)
        self.listener = Listener(('127.0.0.1', 0), authkey=self.key)
        self.listener._listener._socket.settimeout(.2)
        self.stopped = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.context = scratch / 'test-channel.json'

    def serve(self):
        while not self.stopped:
            request_active = False
            try:
                with self.listener.accept() as connection:
                    request_active = True
                    # ADR-0041: accept has completed the authenticated handshake.
                    # Diagnostics never assert delivery or grant execution authority.
                    request_started = time.monotonic()
                    refused, timings = [], []
                    okay, name, diagnostic_skill, failure_stage, error_type = None, None, None, None, None
                    stage, send_status, error_code = 'request-poll', 'not-attempted', None
                    def _timed(label, operation):
                        nonlocal stage
                        stage = label
                        began = time.monotonic()
                        try:
                            return operation()
                        finally:
                            timings.append({'stage': label, 'elapsed_seconds': time.monotonic() - began})
                    def _checked(label, condition):
                        if not condition:
                            refused.append(label)
                        return condition
                    try:
                        if not _timed('request-poll', lambda: connection.poll(5)):
                            failure_stage, error_code = 'request-poll', 'channel-timeout'
                            continue
                        value = _timed('request-receive', lambda: json.loads(connection.recv_bytes(65536)))
                        stage = 'request-validation'
                        if not isinstance(value, dict):
                            raise TypeError('Broker request must be an object')
                        name = value.get('skill')
                        execution_root = Path(value.get('root', ''))
                        entry = Path(value.get('entry', ''))
                        relative_entry = consumer_entry(self.root, name) if name in self.enrolled['skills'] else ''
                        okay = (
                            _checked('skill', name in self.enrolled['skills'])
                            and _checked('root', execution_root == self.root or _inside(str(execution_root), self.root, self.scratch))
                            and _checked('entry-name', entry == execution_root / relative_entry)
                            and _checked('entry-file', entry.is_file())
                            and _checked('entry-not-link', not entry.is_symlink())
                            and _checked('entry-bytes', digest(entry.read_bytes()) == validation_identity(self.enrolled['skills'][name])['files'][relative_entry])
                            and _checked('declared-fingerprint', value.get('fingerprint') == self.enrolled['skills'][name]['fingerprint']['sha256'])
                            and _checked('live-fingerprint', _timed('live-fingerprint',lambda:fingerprint(self.root, name)['sha256'] == value.get('fingerprint')))
                            and _checked('live-validation-inputs', _timed('live-validation-inputs',lambda:validation_snapshot(self.root, name) == validation_identity(self.enrolled['skills'][name])))
                            and _checked('fixture-command', _timed('fixture-command',lambda:fixture_command(execution_root, self.scratch, name, value.get('argv', []),
                                contract=policy(self.root)['skills'][name].get('fixture', {}))))
                        )
                        if not okay:
                            failure_stage = refused[0]
                            print('SKILL_ADMISSION_TEST_BROKER_REFUSED:' + refused[0], file=sys.stderr, flush=True)
                        send_status = 'started'
                        _timed('send', lambda: connection.send_bytes(wire(bool(okay))))
                        send_status = 'completed'
                    except BaseException as exc:
                        failure_stage, error_code = stage, _channel_rejection_code(exc)
                        if send_status == 'started':
                            send_status = 'failed'
                        safe_types = {OSError, EOFError, ValueError, KeyError, TypeError,
                                      PermissionError, BrokenPipeError, TimeoutError, RuntimeError,
                                      AuthenticationError, json.JSONDecodeError,
                                      subprocess.TimeoutExpired, subprocess.CalledProcessError}
                        error_type = (type(exc).__name__ if type(exc) in safe_types else
                                      'Exception' if isinstance(exc, Exception) else 'BaseException')
                        raise
                    finally:
                        try:
                            # Only source-enrolled labels are safe, never arbitrary client fields.
                            if isinstance(name, str) and name in self.enrolled['skills']:
                                diagnostic_skill = name
                            with _cleanup_io_path(self.context.parent / 'broker-timing.jsonl', force=True).open('ab') as stream:
                                stream.write(wire({'schema': 'toolchain.fixture-broker-timing.v2',
                                    'skill': diagnostic_skill, 'request_started_monotonic': request_started,
                                    'elapsed_seconds': time.monotonic() - request_started, 'stages': timings,
                                    'accepted': None if okay is None else bool(okay), 'send_status': send_status,
                                    'failure_stage': failure_stage, 'exception_type': error_type,
                                    'reason': refused[0] if refused else error_code,
                                    'error_code': error_code, 'authorizes': []}) + b'\n')
                        except Exception:
                            # Best-effort diagnostics cannot mask the request's result or error.
                            pass
            except (OSError, EOFError, ValueError, KeyError, TypeError, AuthenticationError) as exc:
                if not self.stopped and (request_active or not isinstance(exc, TimeoutError)):
                    print('SKILL_ADMISSION_TEST_BROKER_REFUSED:' + _channel_rejection_code(exc),
                          file=sys.stderr, flush=True)
                continue

    def __enter__(self):
        atomic(self.context, {'schema': 'toolchain.skill-test-channel.v1', 'runner_pid': os.getpid(),
                             'address': self.listener.address, 'key_sha256': digest(self.key),
                             'candidate_sha256': digest(wire(self.enrolled)),
                             'candidate_path': (self.candidate_path or (self.context.parent / 'candidate.json')).relative_to(self.root).as_posix()})
        self.thread.start()
        return json.dumps({'context': self.context.relative_to(self.root).as_posix(), 'key': self.key.hex()})

    def __exit__(self, *_):
        self.stopped = True
        self.listener.close()
        self.thread.join(timeout=2)


def _test_runner_preflight(root):
    """Use the unchanged OS-owned channel identity before any unit reservation."""
    try:
        supported = _runner_ancestor(root, os.getpid())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        supported = False
    if not supported:
        fail('unsupported-test-runner-invocation')


def _channel_rejection_code(error):
    """Bounded diagnostic vocabulary: never echo a ticket, path or secret."""
    if isinstance(error, ValueError):
        value = str(error)
        if value.startswith('SKILL_ADMISSION:'):
            code = value.split(':', 2)[1]
            if code in {'test-channel-location', 'test-channel-runner-not-ancestor',
                        'test-channel-key', 'test-channel-candidate-changed', 'test-channel-address',
                        'unsafe-path', 'unsafe-symlink-path', 'missing-input'}:
                return code
        known = {'OS process snapshot is not a table': 'os-snapshot-shape',
                 'OS process snapshot has an invalid or ambiguous identity': 'os-snapshot-identity',
                 'OS process is absent from the current snapshot': 'os-snapshot-missing'}
        if value in known:
            return known[value]
    if isinstance(error, OSError) and not isinstance(error, TimeoutError):
        for field in ('winerror', 'errno'):
            number = getattr(error, field, None)
            if type(number) is int and 0 <= number <= 65535:
                return 'channel-os-' + field + '-' + str(number)
    for kind, code in ((TimeoutError, 'channel-timeout'),
                       (json.JSONDecodeError, 'channel-json'),
                       (subprocess.TimeoutExpired, 'os-query-timeout'),
                       (subprocess.CalledProcessError, 'os-query-failed'),
                       (AuthenticationError, 'channel-authentication'), (EOFError, 'channel-eof'),
                       (KeyError, 'channel-shape'), (TypeError, 'channel-type'), (OSError, 'channel-os')):
        if isinstance(error, kind):
            return code
    return 'channel-error'


def require_admission(root, name, argv, *, candidate_only=False):
    root = Path(root).resolve()
    # A valid candidate channel delegates the live scan to its authenticated
    # actual ancestor broker. Do not first rescan a known stale approval, or
    # duplicate the broker scan in each public entry and supervisor child.
    ticket = os.environ.get(CHANNEL)
    ticket_failure = None
    if ticket:
        try:
            trusted_root = ROOT
            context = json.loads(ticket)
            location = path(trusted_root, context['context'])
            if not location.is_relative_to(trusted_root / 'logs') or location.name != 'test-channel.json':
                fail('test-channel-location')
            actual = read_json(location)
            if actual.get('schema') != 'toolchain.skill-test-channel.v1' or not _runner_ancestor(trusted_root, actual['runner_pid']):
                fail('test-channel-runner-not-ancestor')
            key = bytes.fromhex(context['key'])
            if digest(key) != actual['key_sha256']:
                fail('test-channel-key')
            enrolled = _read_candidate_json(path(trusted_root, actual['candidate_path']),
                expected_sha256=actual['candidate_sha256'])
            if name not in enrolled['skills']:
                fail('test-channel-candidate-changed')
            # This declared fingerprint is only a claim. The authenticated
            # actual ancestor broker independently recomputes the live hash
            # before accepting it; the client need not scan it a second time.
            address = actual['address']
            if not (isinstance(address, list) and len(address) == 2 and address[0] == '127.0.0.1'):
                fail('test-channel-address')
            with Client(tuple(address), authkey=key) as connection:
                connection.send_bytes(wire({'root': str(root), 'skill': name, 'argv': list(argv),
                                           'entry': str(Path(sys.argv[0]).resolve()),
                                           'fingerprint': enrolled['skills'][name]['fingerprint']['sha256']}))
                if connection.poll(5):
                    if json.loads(connection.recv_bytes(1024)) is True:
                        return
                    ticket_failure = 'broker-refused'
                else:
                    ticket_failure = 'broker-reply-timeout'
        except (OSError, ValueError, KeyError, EOFError, TypeError, AuthenticationError, subprocess.SubprocessError) as exc:
            ticket_failure = _channel_rejection_code(exc)
    if candidate_only:
        if ticket_failure is not None:
            print('SKILL_ADMISSION_TEST_CHANNEL_REFUSED:' + ticket_failure, file=sys.stderr, flush=True)
        fail('reader-subject-root')
    try:
        value = approved(root, name)
        require_runtime_component(root, name, value)
        return
    except (OSError, ValueError, KeyError, TypeError) as original:
        if ticket_failure is not None:
            print('SKILL_ADMISSION_TEST_CHANNEL_REFUSED:' + ticket_failure, file=sys.stderr, flush=True)
        raise original


def collect_unit(request_path, report_path, args):
    """Reuse the native case observer, without a second nested read auditor.

    Regression identity is bound before/after the suite. These reports cannot
    substitute for a task's native dependency-observed execution receipt.
    """
    sys.path[:0] = [str(ROOT / 'scripts'), str(Path.cwd())]
    from skill_case_collector import Collector
    import pytest
    request = read_json(Path(request_path))
    if request.get('stage') != 'baseline-regression':
        fail('invalid-regression-measurement-request')
    collector = Collector()
    code = int(pytest.main(args, plugins=[collector]))
    atomic(Path(report_path), {**request, 'schema': 'toolchain.skill-baseline-case-report.v1',
        'complete': True, 'exit_code': code, 'collected': collector.collected,
        'selected': collector.selected, 'events': collector.events, 'errors': collector.errors,
        'runtime':collector.runtime})
    return code


class ResourceRecovery:
    """ADR-0041: one owner-approved batch after two proven disk interruptions.

    This is a local maintainer operation, not independent review authority.
    The original ledger remains authoritative; a successor never gets a new
    budget for the stopped unit. A claim is consumed even if its process dies.
    """
    CHANGES = {'scripts/skill_baseline.py', 'scripts/tests/test_skill_baseline.py',
               'scripts/vdd/compiler_watchdog.py',
               '.agents/skills/vdd-execution-plan/scripts/tests/test_ch456_compile_watchdog.py',
               'docs/workflows/toolchain-skill-baseline.md',
               'docs/adr/ADR-0041-bootstrap-review-execution-control-plane-ownership.md',
               '.agents/skill-baselines/capability-coverage.v1.json'}
    MIN_FREE = 512 * 1024 * 1024

    def __init__(self, root, enrolled, output, request_path):
        self.root, self.enrolled = root, enrolled
        self.request_path = path(root, request_path)
        if not self.request_path.is_relative_to(root / 'logs'):
            fail('resource-recovery-request-location')
        self.request_bytes = self.request_path.read_bytes()
        self.request = value = read_json(self.request_path)
        if (value.get('schema') != 'toolchain.skill-resource-recovery.v1'
                or value.get('owner_confirmation', {}).get('operation') != 'one-disk-recovery-batch'
                or not value.get('owner_confirmation', {}).get('message_id')
                or value.get('candidate_sha256') != digest(wire(enrolled))
                or value.get('output') != output
                or value.get('platform') != platform_key()
                or set(enrolled['skills']) != set(registered_skills(root))):
            fail('resource-recovery-request-binding')
        origin_path = path(root, value['origin_candidate']['path'])
        if (not origin_path.is_relative_to(root / 'logs')
                or digest(origin_path.read_bytes()) != value['origin_candidate']['sha256']):
            fail('resource-recovery-origin-identity')
        self.origin = old = read_json(origin_path)
        if (old.get('schema') != enrolled['schema'] or old['tool_versions'] != enrolled['tool_versions']
                or old['policy_sha256'] != enrolled['policy_sha256']
                or set(old['skills']) != set(enrolled['skills'])):
            fail('resource-recovery-origin-contract')
        changed = set()
        for name in enrolled['skills']:
            before, after = old['skills'][name], enrolled['skills'][name]
            if before['suite']['targets'] != after['suite']['targets']:
                fail('resource-recovery-suite-targets-changed')
            check_increment(before['suite']['cases'], after['suite']['cases'])
            a, b = validation_identity(before)['files'], validation_identity(after)['files']
            changed.update(p for p in set(a) | set(b) if a.get(p) != b.get(p))
        if not changed or not changed <= self.CHANGES or 'scripts/skill_baseline.py' not in changed:
            fail('resource-recovery-successor-scope')
        self.target = value['target']
        self.expected_uses = sum(s['suite']['targets'].count(self.target) for s in old['skills'].values())
        self.key = digest(wire({'candidate': old, 'target': self.target, 'platform': platform_key()}))
        if not self.expected_uses or value['unit_key'] != self.key:
            fail('resource-recovery-unit-identity')
        self.ledger = path(root, 'logs/workflow-unit-budgets/skill-baseline/' + self.key + '.json')
        self.before_bytes = self.expected_ledger = self.ledger.read_bytes()
        prior = read_json(self.ledger)
        if (digest(self.before_bytes) != value['ledger_sha256'] or prior.get('failures') != 2
                or not isinstance(prior.get('spent'), (float, int)) or isinstance(prior['spent'], bool)
                or not 0 < prior['spent'] < 1800):
            fail('resource-recovery-ledger-identity')
        failures = value['failures']
        if not isinstance(failures, list) or len(failures) != 2:
            fail('resource-recovery-two-disk-failures-required')
        seen, nonces, elapsed = set(), set(), 0
        for proof in failures:
            directory = path(root, proof['directory'])
            if not directory.is_relative_to(root / 'logs') or directory in seen:
                fail('resource-recovery-distinct-failure-location')
            seen.add(directory)
            if set(proof['files']) != {'argv.json', 'request.json', 'exit.json', 'stdout.log'}:
                fail('resource-recovery-raw-evidence-required')
            for name, identity in proof['files'].items():
                if digest(path(root, (directory / name).relative_to(root).as_posix()).read_bytes()) != identity:
                    fail('resource-recovery-evidence-changed')
            exit_result = read_json(directory / 'exit.json')
            if (exit_result.get('timeout') != 'insufficient-disk-during-unit'
                    or not isinstance(exit_result.get('exit_code'), int) or not exit_result['exit_code']
                    or not isinstance(exit_result.get('elapsed_seconds'), (int, float))
                    or not 0 < exit_result['elapsed_seconds'] < 1800):
                fail('resource-recovery-not-disk-interruption')
            if (directory / 'case-report.json').exists():
                fail('resource-recovery-completed-result-not-interruption')
            elapsed += exit_result['elapsed_seconds']
            request = read_json(directory / 'request.json')
            argv = read_json(directory / 'argv.json')
            if (request.get('stage') != 'baseline-regression' or request.get('run_id') != directory.name
                    or not isinstance(request.get('nonce'), str) or len(request['nonce']) != 48
                    or request['nonce'] in nonces
                    or argv != [sys.executable, '-u', '-B', str(root / 'scripts/skill_baseline.py'),
                        '_collect', str(directory / 'request.json'), str(directory / 'case-report.json'),
                        self.target, '-v', '-p', 'no:cacheprovider', '--basetemp', str(directory / 'scratch'),
                        '-o', 'tmp_path_retention_policy=failed', '-o', 'tmp_path_retention_count=1',
                        '--junitxml', str(directory / 'junit.xml')]):
                fail('resource-recovery-failed-command-binding')
            nonces.add(request['nonce'])
            # Diagnostic inventories also retain the full all-skill candidate.
            if _read_candidate_json(path(root, (directory.parent.parent / 'candidate.json').relative_to(root).as_posix())) != old:
                fail('resource-recovery-failed-candidate-binding')
        if elapsed > prior['spent']:
            fail('resource-recovery-cost-history')
        if shutil.disk_usage(root).free < self.MIN_FREE:
            fail('resource-recovery-space-not-restored')
        self.receipt = path(root, 'logs/workflow-unit-budgets/skill-baseline/resource-recoveries/' + self.key + '.json', exists=False)
        self.state = {'schema': 'toolchain.skill-resource-recovery-receipt.v1',
                      'request_sha256': digest(self.request_bytes), 'candidate_sha256': digest(wire(enrolled)),
                      'origin_candidate_sha256': digest(wire(old)), 'unit_key': self.key,
                      'output': output, 'platform': platform_key(), 'target': self.target,
                      'prior': prior, 'expected_uses': self.expected_uses, 'uses': [], 'status': 'claimed'}

    def claim(self, out):
        self.receipt.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation, not atomic(replace=False), closes simultaneous
        # claims. Never remove a consumed claim to retry a failed batch.
        with self.receipt.open('xb') as stream:
            stream.write(wire(self.state) + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        (out / 'resource-recovery-request.json').write_bytes(self.request_bytes)
        (out / 'resource-recovery-ledger-preimage.json').write_bytes(self.before_bytes)

    def authorize(self, target, key, out):
        if (target != self.target or key != self.key or self.state['status'] != 'claimed'
                or len(self.state['uses']) >= self.expected_uses
                or self.ledger.read_bytes() != self.expected_ledger
                or self.request_path.read_bytes() != self.request_bytes
                or read_json(self.receipt) != self.state):
            fail('resource-recovery-use-or-ledger-mismatch')
        if shutil.disk_usage(self.root).free < self.MIN_FREE:
            fail('resource-recovery-space-not-restored')
        self.state['uses'].append({'out': out.relative_to(self.root).as_posix(), 'status': 'started',
                                   'prior': read_json(self.ledger)})
        atomic(self.receipt, self.state, replace=True)

    def end_unit(self, target, success):
        if target != self.target:
            if not success:
                self.state['status'] = 'failed'
                atomic(self.receipt, self.state, replace=True)
            return
        self.state['status'] = 'claimed' if success else 'failed'
        if self.state['uses'] and self.state['uses'][-1]['status'] == 'started':
            self.state['uses'][-1].update(status='passed' if success else 'failed', ledger=read_json(self.ledger))
        self.expected_ledger = self.ledger.read_bytes()
        atomic(self.receipt, self.state, replace=True)

    def complete(self, out):
        if (self.state['status'] != 'claimed' or len(self.state['uses']) != self.expected_uses
                or any(row['status'] != 'passed' for row in self.state['uses'])
                or self.ledger.read_bytes() != self.expected_ledger):
            fail('resource-recovery-incomplete-batch')
        self.state.update(status='complete', final_ledger=read_json(self.ledger))
        atomic(self.receipt, self.state, replace=True)
        return {'receipt': self.receipt.relative_to(self.root).as_posix(), 'sha256': digest(self.receipt.read_bytes()),
                'request_sha256': digest((out / 'resource-recovery-request.json').read_bytes())}


def run_unit(root, target, out, channel, budget_key, recovery=None, frozen=None):
    from skill_baseline_scheduler import budget_lease
    from skill_baseline_continuation import legacy_bank_link
    from contextlib import nullcontext
    from skill_baseline_native_bridge import execution_owner
    with execution_owner(sys.modules[__name__], root, frozen, budget_key=budget_key) as owner:
        lease = nullcontext() if owner != root else budget_lease(sys.modules[__name__], root, budget_key, out)
        with lease, legacy_bank_link(sys.modules[__name__],root,target,budget_key,out,frozen):
            return _run_unit_leased(root, target, out, channel, budget_key, recovery=recovery, frozen=frozen)


def _run_unit_leased(root, target, out, channel, budget_key, recovery=None, frozen=None):
    if frozen is not None:
        if recovery is not None:
            fail('frozen-resource-recovery-conflict')
        from skill_baseline_continuation import run_unit as controlled_unit
        return controlled_unit(sys.modules[__name__], root, target, out, channel, budget_key, frozen)
    from workflow_unit_budget import Budget, terminate_tree
    ledger = root / 'logs/workflow-unit-budgets/skill-baseline' / (budget_key + '.json')
    ledger_io = _cleanup_io_path(ledger, force=True)
    prior = read_json(ledger) if ledger_io.exists() else {'spent': 0, 'failures': 0}
    # A killed collector cannot settle its real cost. Never renew that allowance.
    if 'active_attempt' in prior:
        fail('unsettled-regression-unit:' + target)
    out.mkdir(parents=True, exist_ok=False)
    scratch = out / 'scratch'
    scratch.mkdir()
    nonce = secrets.token_hex(24)
    request = out / 'request.json'
    atomic(request, {'nonce': nonce, 'run_id': out.name, 'stage': 'baseline-regression'})
    report = out / 'case-report.json'
    argv = [sys.executable, '-u', '-B', str(root / 'scripts/skill_baseline.py'),
            '_collect', str(request), str(report), target,
            '-v', '-p', 'no:cacheprovider', '--basetemp', str(scratch),
            '-o', 'tmp_path_retention_policy=failed', '-o', 'tmp_path_retention_count=1',
            '--junitxml', str(out / 'junit.xml')]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
    # Public-entry fixture copies use the same trusted gate; no fixture-local
    # approval store or copied policy can grant candidate admission.
    env['PYTHONPATH'] = str(root / 'scripts') + os.pathsep + env.get('PYTHONPATH', '')
    env[CHANNEL] = channel
    for key in ('TMPDIR', 'TMP', 'TEMP'):
        env[key] = str(scratch)
    atomic(out / 'argv.json', argv)
    if prior['failures'] >= 2:
        if recovery is None:
            fail('repeated-unchanged-regression-failure:' + target)
        recovery.authorize(target, budget_key, out)
    started = time.monotonic()
    budget = Budget(total=1800, idle=600, spent={budget_key: prior['spent']}, now=started)
    budget.apply({'event': 'start', 'at': started, 'call': 'regression',
                  'key': budget_key, 'label': target})
    monitor_lock = threading.Lock()
    active = {'schema': 'toolchain.skill-unit-reservation.v1',
              'out': out.relative_to(root).as_posix(), 'nonce': nonce,
              'reserved_seconds': max(0, 1800 - prior['spent'])}
    atomic(out / 'budget-start.json', {'prior': prior, 'active_attempt': active})
    # Reserve the remaining allowance before Popen. This is not measured time.
    # Only normal measured settlement below removes this unresolved reservation.
    atomic(ledger, {**prior, 'active_attempt': active}, replace=ledger_io.exists())
    with (out / 'stdout.log').open('wb') as log:
        child = subprocess.Popen(argv, cwd=root, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, start_new_session=os.name != 'nt')
        def drain():
            while block := child.stdout.readline():
                log.write(block)
                log.flush()
                sys.stdout.buffer.write(block)
                sys.stdout.buffer.flush()
                with monitor_lock:
                    budget.apply({'event': 'progress', 'at': time.monotonic(),
                                  'call': 'regression', 'digest': digest(block)})
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        timeout = None
        while child.poll() is None:
            with monitor_lock:
                violation = budget.tick(time.monotonic())
            if shutil.disk_usage(root).free < 120 * 1024 * 1024:
                timeout = 'insufficient-disk-during-unit'
                terminate_tree(child)
                break
            if violation:
                timeout = violation['reason']
                terminate_tree(child)
                break
            time.sleep(.1)
        code = child.wait()
        reader.join(timeout=5)
    exit_record = {'exit_code': code, 'timeout': timeout,
                   'elapsed_seconds': time.monotonic() - started}
    if recovery:
        exit_record['resource_recovery'] = {'unit_key': budget_key,
                                            'request_sha256': digest(recovery.request_bytes)}
    atomic(out / 'exit.json', exit_record)
    budget.apply({'event': 'end', 'at': time.monotonic(), 'call': 'regression'})
    atomic(ledger, {'spent': budget.spent.get(budget_key, prior['spent']),
                    'failures': prior['failures'] + int(bool(code or timeout))}, replace=ledger_io.exists())
    if code or timeout or not report.is_file():
        fail('regression-failed:' + target)
    try:
        value = read_json(report)
        validate_report(value, nonce)
        definitions = test_inventory(root, [target])
        observed = {n.split('[', 1)[0] for n in value['selected']}
        if not set(definitions) <= observed:
            fail('mandatory-test-definition-not-executed:' + target)
    except (OSError, ValueError, KeyError, TypeError):
        state = read_json(ledger)
        state['failures'] += 1
        atomic(ledger, state, replace=True)
        raise
    return {'target': target, 'nonce': nonce, 'source': report}


def _cleanup_io_path(target, *, force=False):
    """Preserve lexical cleanup boundaries; extend only physical Win32 I/O."""
    if os.name != 'nt':
        return target
    text = os.path.abspath(target)
    # Preserve Win32's documented directory/8.3 headroom, including the native
    # enumerator's implicit search pattern and terminator (ADR-0041).
    if text.startswith('\\\\?\\') or (not force and len(text.encode('utf-16-le')) // 2 < 248):
        return target
    if text.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + text[2:])
    return Path('\\\\?\\' + text)


def _cleanup_metadata(target):
    value = _cleanup_io_path(target).lstat()
    if (stat.S_ISLNK(value.st_mode) or
            getattr(value, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        fail('scratch-cleanup-reparse-point')
    if not (stat.S_ISDIR(value.st_mode) or stat.S_ISREG(value.st_mode)):
        fail('scratch-cleanup-object-type')
    return value


def _cleanup_local_path(value, *, parent=None):
    """Compare local alias names lexically; never resolve a reparse target."""
    text = os.fspath(value)
    if os.name == 'nt' and text.startswith('\\\\?\\'):
        local = text[4:]
        if len(local) < 3 or not ('a' <= local[0].lower() <= 'z') or local[1:3] != ':\\':
            fail('scratch-cleanup-reparse-point:unsafe-alias-target')
        text = local
    if text.startswith(('\\\\', '//')):
        fail('scratch-cleanup-reparse-point:unsafe-alias-target')
    target = Path(text)
    if '..' in target.parts:
        fail('scratch-cleanup-reparse-point:unsafe-alias-target')
    if not target.is_absolute():
        if parent is None or target.anchor or target.drive:
            fail('scratch-cleanup-reparse-point:unsafe-alias-target')
        target = parent / target
    return target


def _remove_successful_scratch(root, out, skill, index):
    """ADR-0041: remove only a completed unit's private disposable fixture."""
    root, out = Path(root), Path(out)
    if (not subject_name(skill) or isinstance(index, bool) or not isinstance(index, int) or index < 0 or
            not out.is_relative_to(root / 'logs') or '..' in out.parts):
        fail('scratch-cleanup-boundary')
    scratch = out / skill / str(index) / 'scratch'
    return _remove_owned_scratch_tree(root,scratch)


def _remove_owned_scratch_tree(root,scratch):
    """ADR-0041: shared private-tree cleanup; caller authenticates its owner."""
    needs_extended_cleanup = False

    def reparse(metadata):
        return (stat.S_ISLNK(metadata.st_mode) or
                bool(getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))

    def identity(metadata):
        return (metadata.st_dev, metadata.st_ino, metadata.st_mode,
                getattr(metadata, 'st_file_attributes', 0), getattr(metadata, 'st_reparse_tag', None))

    def checked(target, *, allow_alias=False):
        if not target.is_relative_to(scratch) or '..' in target.parts:
            fail('scratch-cleanup-boundary')
        # These are exclusive, trusted-maintainer fixtures, not an OS sandbox
        # against concurrent path replacement. Never follow a reparse object.
        for ancestor in reversed((target, *target.parents)):
            if ancestor == root or ancestor.is_relative_to(root):
                value = _cleanup_io_path(ancestor).lstat() if allow_alias and ancestor == target and target != scratch else None
                if value is not None and reparse(value):
                    # Only standard symlinks/junctions are inspectable aliases.
                    if ((os.name == 'nt' or getattr(value, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                            and getattr(value, 'st_reparse_tag', None) not in (0xA000000C, 0xA0000003)):
                        fail('scratch-cleanup-reparse-point')
                else:
                    value = _cleanup_metadata(ancestor)
                if ancestor != target and not stat.S_ISDIR(value.st_mode):
                    fail('scratch-cleanup-object-type')
        return value

    def inventory(*, allow_alias):
        nonlocal needs_extended_cleanup
        pending = [scratch]
        while pending:
            target = pending.pop()
            needs_extended_cleanup |= _cleanup_io_path(target) != target
            metadata = checked(target, allow_alias=allow_alias)
            yield target, metadata
            if stat.S_ISDIR(metadata.st_mode) and not reparse(metadata):
                with os.scandir(_cleanup_io_path(target)) as children:
                    pending.extend(target / child.name for child in children)

    ordinary, aliases = {}, []
    for target, metadata in inventory(allow_alias=True):
        if reparse(metadata):
            aliases.append((target, metadata, os.readlink(_cleanup_io_path(target))))
        else:
            ordinary[_cleanup_local_path(target)] = (target, metadata)
    scratch_name = _cleanup_local_path(scratch)
    verified = []
    for alias, metadata, raw_target in aliases:
        alias_name = _cleanup_local_path(alias)
        target_name = _cleanup_local_path(raw_target, parent=_cleanup_local_path(alias.parent))
        if (not target_name.is_relative_to(scratch_name) or target_name == scratch_name or
                alias_name.is_relative_to(target_name)):
            fail('scratch-cleanup-reparse-point:unsafe-alias-target')
        components = []
        component = target_name
        while True:
            if component not in ordinary:
                fail('scratch-cleanup-reparse-point:unsafe-alias-target')
            entry = ordinary[component]
            if component != target_name and not stat.S_ISDIR(entry[1].st_mode):
                fail('scratch-cleanup-reparse-point:unsafe-alias-target')
            components.append(entry)
            if component == scratch_name:
                break
            component = component.parent
        verified.append((alias, metadata, raw_target, components))

    def recheck_alias(record):
        alias, before, raw_target, components = record
        if identity(checked(alias, allow_alias=True)) != identity(before) or os.readlink(_cleanup_io_path(alias)) != raw_target:
            fail('scratch-cleanup-reparse-point:alias-changed')
        for target, metadata in components:
            if identity(checked(target)) != identity(metadata):
                fail('scratch-cleanup-reparse-point:alias-target-changed')

    # Validate every alias before deleting any object. Targets must be existing
    # ordinary inventory entries; external, missing and chained targets fail.
    for record in verified:
        recheck_alias(record)
    for record in verified:
        recheck_alias(record)
        alias, metadata = record[:2]
        if os.name == 'nt' and getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_DIRECTORY:
            _cleanup_io_path(alias).rmdir()
        else:
            _cleanup_io_path(alias).unlink()
    if verified:
        for _ in inventory(allow_alias=False):
            pass

    def retry_readonly(function, filename, error_info):
        error = error_info[1]
        if function not in (os.unlink, os.remove) or not isinstance(error, PermissionError):
            raise error.with_traceback(error_info[2])
        target = _cleanup_local_path(filename)
        before = checked(target)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or
                not getattr(before, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_READONLY):
            raise error.with_traceback(error_info[2])
        # Windows chmod changes the read-only attribute, never the object's ACL.
        os.chmod(_cleanup_io_path(target), before.st_mode | stat.S_IWRITE)
        try:
            function(filename)
        except OSError as retry_error:
            try:
                after = checked(target)
                if (after.st_dev, after.st_ino, after.st_nlink) == (before.st_dev, before.st_ino, 1):
                    os.chmod(_cleanup_io_path(target), before.st_mode)
                else:
                    retry_error.add_note('Read-only restoration refused: fixture object identity changed.')
            except (OSError, ValueError) as restore_error:
                retry_error.add_note('Read-only restoration failed: ' + str(restore_error))
            raise

    shutil.rmtree(_cleanup_io_path(scratch, force=needs_extended_cleanup), onerror=retry_readonly)


def run_tests(root, enrolled, out, *, bootstrap=False, diagnostic_target=None, defer_admission=False,
              resource_recovery=None, frozen_session=False, resume_from=None, retry_target=None,
              retry_review=None, frozen_inputs=None, workers=None, frozen_targets=None, enroll=False):
    if (workers is not None or frozen_targets is not None) and not (frozen_session or resume_from):
        fail('workers-require-frozen-session')
    names = list(enrolled['skills'])
    if enrolled != candidate(root, names):
        fail('candidate-changed-before-tests')
    pointer = current(root)
    store = path(root, STORE, exists=False)
    if diagnostic_target:
        if bootstrap or not any(diagnostic_target==t or diagnostic_target.startswith(t+'::')
                for n in names for t in enrolled['skills'][n]['suite']['targets']):
            fail('diagnostic-requires-declared-target-and-no-bootstrap')
    elif bootstrap:
        if enroll:
            fail('bootstrap-enrollment-conflict')
        if set(names) != set(registered_skills(root)) or pointer is not None or (store.exists() and any(store.iterdir())):
            fail('bootstrap-already-used-or-incomplete')
        history = bootstrap_history(root, enrolled)
    elif pointer is None:
        fail('explicit-first-bootstrap-required')
    bindings = {} if diagnostic_target else _publication_bindings(root, enrolled)
    increments = {}
    for name in names:
        if diagnostic_target:
            continue
        previous = (pointer or {}).get('platforms', {}).get(platform_key(), {}).get(name)
        if previous:
            old = record(root, previous)
            lineage(root, name, pointer, previous, old)
            if skill_identity(name, old['candidate_skill']) != skill_identity(name, enrolled['skills'][name]):
                increments[name] = _transition_increment(root, old, enrolled, name, bindings)
        elif not bootstrap and not enroll:
            fail('platform-baseline-missing:explicit-enroll-required')
    if frozen_session or resume_from:
        if bootstrap or diagnostic_target or resource_recovery or not defer_admission:
            fail('frozen-requires-ordinary-deferred-measurement')
        from skill_baseline_continuation import run as frozen_run, measurement as frozen_measurement
        result = frozen_run(sys.modules[__name__], root, enrolled, out, resume_from=resume_from,
                            retry_target=retry_target, retry_review=retry_review, extra_inputs=frozen_inputs, workers=workers, frozen_targets=frozen_targets)
        if result['status'] != 'frozen-measured-only':
            return result
        units, binding = frozen_measurement(sys.modules[__name__], root, result['session'])
        measured = {'schema': 'toolchain.skill-baseline-measurement.v1', 'candidate': enrolled,
                    'predecessor': pointer, 'bootstrap': False, 'increments': increments,
                    'history': None, 'units': units, 'continuation': binding, **({'enroll': True} if enroll else {})}
        if bindings: measured['derived_publications'] = bindings
        atomic(path(root, out + '/measurement.json', exists=False), measured)
        return {'status': 'measured-only', 'authorizes': [], 'measurement': out + '/measurement.json',
                'prior_failed_attempts': binding['prior_failed_attempts']}
    if retry_target or retry_review or frozen_inputs:
        fail('frozen-options-require-session')
    if not bootstrap and not diagnostic_target:
        if path(root, 'logs/frozen-regression-origins/' + digest(wire({'candidate': enrolled, 'platform': platform_key()})) + '.json', exists=False).exists():
            fail('frozen-origin-requires-continuation')
    recovery = None
    if resource_recovery:
        if bootstrap or diagnostic_target or set(names) != set(registered_skills(root)) or not defer_admission:
            fail('resource-recovery-requires-complete-successor-measurement')
        recovery = ResourceRecovery(root, enrolled, out, resource_recovery)
    out = path(root, out, exists=False)
    if not out.is_relative_to(root / 'logs') or out.exists():
        fail('fresh-logs-output-required')
    out.mkdir(parents=True)
    atomic(out / 'candidate.json', enrolled)
    if recovery:
        recovery.claim(out)
    results, failures = {}, []
    broker = TestChannel(root, out, enrolled)
    with broker as channel:
        for name in names:
            results[name] = []
            for i, target in enumerate(enrolled['skills'][name]['suite']['targets']):
                if diagnostic_target:
                    if target!=diagnostic_target and not diagnostic_target.startswith(target+'::'):continue
                    target=diagnostic_target
                if shutil.disk_usage(root).free < 192 * 1024 * 1024:
                    fail('insufficient-disk-before-unit')
                broker.scratch = out / name / str(i) / 'scratch'
                key = digest(wire({'candidate': recovery.origin if recovery else enrolled,
                                   'target': target, 'platform': platform_key()}))
                try:
                    if recovery and target == recovery.target:
                        result = run_unit(root, target, out / name / str(i), channel, key, recovery=recovery)
                    else:
                        # Preserve the ordinary five-argument interface exactly.
                        result = run_unit(root, target, out / name / str(i), channel, key)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    if recovery:
                        recovery.end_unit(target, False)
                    failures.append({'skill': name, 'target': target, 'reason': str(exc)})
                    atomic(out / 'failed-units.json', failures, replace=len(failures) > 1)
                    print(json.dumps({'status': 'failed-unit', **failures[-1]}), flush=True)
                    if recovery:
                        fail('resource-recovery-batch-failed:' + target)
                    continue
                if recovery:
                    recovery.end_unit(target, True)
                results[name].append(result)
                # Tests own this disposable directory; raw stdout/JUnit/case
                # reports remain outside it. Never clean other task directories.
                _remove_successful_scratch(root, out, name, i)
    if failures:
        fail('mandatory-regression-units-failed:' + str(len(failures)))
    if enrolled != candidate(root, names):
        fail('candidate-changed-during-tests')
    if diagnostic_target:
        result = {'status': 'diagnostic-only', 'authorizes': [], 'target': diagnostic_target}
        atomic(out / 'diagnostic.json', result)
        return result
    if bindings != _publication_bindings(root, enrolled):
        fail('derived-publication-changed-during-tests')
    if defer_admission:
        units = {name: [{**{k: row[k] for k in ('target', 'nonce')},
            'source': row['source'].relative_to(root).as_posix(),
            'sha256': digest(row['source'].read_bytes())} for row in rows]
            for name, rows in results.items()}
        measurement = {'schema': 'toolchain.skill-baseline-measurement.v1', 'candidate': enrolled,
            'predecessor': pointer, 'bootstrap': bootstrap, 'increments': increments,
            'history': history if bootstrap else None, 'units': units, **({'enroll': True} if enroll else {})}
        if bindings:
            measurement['derived_publications'] = bindings
        if recovery:
            measurement['resource_recovery'] = recovery.complete(out)
        atomic(out / 'measurement.json', measurement)
        return {'status': 'measured-only', 'authorizes': [],
                'measurement': (out / 'measurement.json').relative_to(root).as_posix()}
    return publish_admission(root, enrolled, results, pointer, bootstrap, increments,
                             history if bootstrap else None, publication_bindings=bindings, enroll=enroll)


@contextmanager
def publication_lock(root):
    store = path(root, STORE, exists=False)
    _cleanup_io_path(store, force=True).mkdir(parents=True, exist_ok=True)
    lock = store / 'publishing.lock'
    temporary=getattr(os,'O_TEMPORARY',0)
    fd = os.open(_cleanup_io_path(lock, force=True), os.O_CREAT | os.O_EXCL | os.O_WRONLY | temporary, 0o600)
    try:
        yield
    finally:
        os.close(fd)
        if not temporary:
            _cleanup_io_path(lock, force=True).unlink()


def publish_admission(root, enrolled, results, pointer, bootstrap, increments, history, *, publication_bindings=None,
                      continuation=None, enroll=False, coverage=None):
    names = list(enrolled['skills'])
    store = path(root, STORE, exists=False)
    with publication_lock(root):
        if current(root) != pointer:
            fail('admission-concurrent-update')
        if enrolled != candidate(root,names):fail('candidate-changed-before-publication')
        certificate_payload = None
        if coverage:
            from skill_baseline_evidence import verify_coverage
            verify_coverage(sys.modules[__name__],root,coverage,enrolled)
            certificate_payload = composed_proof_bytes(
                {'schema':evidence_contract.CURRENT_CERTIFICATE,'candidate':enrolled,'coverage':coverage},
                error='regression-certificate-oversized')
        bindings = _publication_bindings(root, enrolled)
        if publication_bindings is not None and bindings != publication_bindings:
            fail('measurement-derived-publication-changed')
        updated = deepcopy(pointer or {'schema': SCHEMA, 'platforms': {}})
        scope = updated['platforms'].setdefault(platform_key(), {})
        for name in names:
            if not bootstrap and name not in scope and not enroll:
                fail('platform-baseline-missing:explicit-enroll-required')
            version = enrolled['skills'][name]['fingerprint']['sha256']
            directory = store / name / version / platform_key() / secrets.token_hex(12)
            _cleanup_io_path(directory, force=True).mkdir(parents=True)
            proofs = []
            for i, result in enumerate(results[name]):
                proof = directory / (str(i) + '.json.gz')
                physical = _cleanup_io_path(proof, force=True)
                with gzip.open(physical, 'xb') as stream:
                    stream.write(_cleanup_io_path(result['source'], force=True).read_bytes())
                proofs.append({k: result[k] for k in ('target', 'nonce')} | {
                    'proof': proof.relative_to(root).as_posix(), 'proof_sha256': digest(physical.read_bytes()),
                    **({key:result[key] for key in ('physical_execution_id','coverage_obligation')} if result.get('physical_execution_id') else {})})
            admission = {'schema': evidence_contract.ADMISSION if coverage else SCHEMA, 'skill': name, 'platform': platform_key(), 'bootstrap': bootstrap,
                'candidate_skill': enrolled['skills'][name], 'policy_sha256': enrolled['policy_sha256'],
                'runner_sha256': enrolled['runner_sha256'], 'results': proofs,
                'tool_versions': enrolled['tool_versions'],
                'runtime_environment': enrolled.get('runtime_environment'),
                'predecessor': scope.get(name), 'incremental_tests': increments.get(name, [])}
            if not bootstrap and name not in scope:
                admission['initial_enrollment'] = True
            if certificate_payload is not None:
                proof=directory/'coverage.json.gz'
                with gzip.open(_cleanup_io_path(proof,force=True),'xb') as stream:
                    stream.write(certificate_payload)
                admission['coverage']={'path':proof.relative_to(root).as_posix(),'sha256':digest(_cleanup_io_path(proof,force=True).read_bytes())}
            if continuation:
                from skill_baseline_continuation import certificate
                admission['continuation'] = certificate(sys.modules[__name__], root, continuation, directory)
            if name in bindings:
                admission['derived_publication'] = bindings[name]
            p = directory / 'admission.json'
            atomic(p, admission)
            scope[name] = {'path': p.relative_to(root).as_posix(), 'sha256': digest(_cleanup_io_path(p, force=True).read_bytes())}
            if admission.get('initial_enrollment'):
                updated.setdefault('enrollments', {}).setdefault(platform_key(), {})[name] = scope[name]
        if bootstrap:
            atomic(store / 'bootstrap.json', {'schema': SCHEMA, 'initial': updated,
                                              'history': history, 'history_sha256': digest(wire(history))})
            updated['bootstrap_sha256'] = digest(_cleanup_io_path(store / 'bootstrap.json', force=True).read_bytes())
        if bindings != _publication_bindings(root, enrolled):
            fail('derived-publication-changed-before-activation')
        if current(root)!=pointer or enrolled!=candidate(root,names):fail('admission-current-identity-changed-before-activation')
        if coverage:verify_coverage(sys.modules[__name__],root,coverage,enrolled)
        atomic(store / 'current.json', updated, replace=pointer is not None)
    return {'status': 'admitted', 'platform': platform_key(), 'skills': names,
            'fingerprints': {n: enrolled['skills'][n]['fingerprint']['sha256'] for n in names}}



def admit_measurement(root, measurement_path):
    location = path(root, measurement_path)
    if not location.is_relative_to(root / 'logs'):
        fail('measurement-location')
    value = _read_measurement_json(location)
    enrolled = value['candidate']
    names = list(enrolled['skills'])
    if (value.get('schema') not in {'toolchain.skill-baseline-measurement.v1','toolchain.skill-baseline-measurement.v2'}
            or enrolled != candidate(root, names) or current(root) != value['predecessor']):
        fail('measurement-candidate-or-predecessor-changed')
    bootstrap = value['bootstrap']
    if not isinstance(bootstrap, bool):
        fail('measurement-bootstrap-shape')
    pointer = current(root)
    store = path(root, STORE, exists=False)
    bindings = _publication_bindings(root, enrolled)
    if bindings != value.get('derived_publications', {}):
        fail('measurement-derived-publication-changed')
    if bootstrap:
        if (set(names) != set(registered_skills(root)) or pointer is not None
                or (store.exists() and any(store.iterdir())) or value['increments'] != {}
                or value['history'] != bootstrap_history(root, enrolled)):
            fail('measurement-bootstrap-invalid')
    else:
        if pointer is None:
            fail('measurement-predecessor-missing')
        increments = {}
        for name in names:
            ref = pointer.get('platforms', {}).get(platform_key(), {}).get(name)
            if not ref:
                if value.get('enroll') is True:
                    continue
                fail('measurement-platform-baseline-missing')
            old = record(root, ref)
            lineage(root, name, pointer, ref, old)
            if skill_identity(name, old['candidate_skill']) != skill_identity(name, enrolled['skills'][name]):
                increments[name] = _transition_increment(root, old, enrolled, name, bindings)
        if increments != value['increments']:
            fail('measurement-increment-mismatch')
    if set(value['units']) != set(names):
        fail('measurement-incomplete-skills')
    if (location.parent / 'resource-recovery-request.json').exists() != bool(value.get('resource_recovery')):
        fail('measurement-resource-recovery-binding-missing')
    if value.get('resource_recovery'):
        binding = value['resource_recovery']
        receipt = path(root, binding['receipt'])
        state = read_json(receipt)
        request_bytes = (location.parent / 'resource-recovery-request.json').read_bytes()
        recovery_request = json.loads(request_bytes)
        preimage = (location.parent / 'resource-recovery-ledger-preimage.json').read_bytes()
        if (digest(receipt.read_bytes()) != binding['sha256'] or state.get('status') != 'complete'
                or state.get('candidate_sha256') != digest(wire(enrolled))
                or state.get('output') != location.parent.relative_to(root).as_posix()
                or state.get('platform') != platform_key()
                or state.get('request_sha256') != digest(request_bytes) or digest(request_bytes) != binding['request_sha256']
                or digest(preimage) != recovery_request['ledger_sha256'] or json.loads(preimage) != state['prior']
                or len(state['uses']) != state['expected_uses']
                or any(row['status'] != 'passed' for row in state['uses'])
                or read_json(path(root, 'logs/workflow-unit-budgets/skill-baseline/' + state['unit_key'] + '.json')) != state['final_ledger']
                or state['final_ledger']['failures'] != state['prior']['failures']
                or state['final_ledger']['spent'] <= state['prior']['spent']):
            fail('measurement-resource-recovery-invalid')
        expected_uses = [(location.parent / name / str(i)).relative_to(root).as_posix()
                         for name in names for i, target in enumerate(enrolled['skills'][name]['suite']['targets'])
                         if target == state['target']]
        if [row['out'] for row in state['uses']] != expected_uses:
            fail('measurement-resource-recovery-units')
    coverage=value.get('coverage')
    if (value['schema']=='toolchain.skill-baseline-measurement.v2') != bool(coverage):
        fail('measurement-coverage-schema')
    if coverage:
        from skill_baseline_evidence import verify_coverage
        verify_coverage(sys.modules[__name__],root,coverage,enrolled)
        if coverage['plan'].get('execution_policy'):
            from skill_regression_modes import verify_materialization
            verify_materialization(sys.modules[__name__],root,value)
    continued_units = value['units'] if coverage else None
    if not value.get('continuation') and not coverage:
        if path(root, 'logs/frozen-regression-origins/' + digest(wire({'candidate': enrolled, 'platform': platform_key()})) + '.json', exists=False).exists():
            fail('frozen-origin-requires-bound-measurement')
    if value.get('continuation'):
        if bootstrap or value.get('resource_recovery'):
            fail('frozen-measurement-mode-conflict')
        from skill_baseline_continuation import measurement as frozen_measurement
        continued_units, binding = frozen_measurement(sys.modules[__name__], root, value['continuation']['session']['path'])
        if binding != value['continuation'] or continued_units != value['units']:
            fail('frozen-measurement-units-changed')
    results = {}
    for name in names:
        targets = enrolled['skills'][name]['suite']['targets']
        if coverage:
            from skill_baseline_evidence import required_targets
            targets=required_targets(sys.modules[__name__],root,enrolled,coverage['policy'])[name]
        rows = value['units'][name]
        if [r['target'] for r in rows] != targets:
            fail('measurement-incomplete-suite')
        results[name] = []
        for i, row in enumerate(rows):
            expected = location.parent / name / str(i) / 'case-report.json'
            report = path(root, row['source'])
            if (continued_units is None and report != expected) or digest(report.read_bytes()) != row['sha256']:
                fail('measurement-proof-changed')
            exit_result = read_json(report.parent / 'exit.json')
            if not coverage and (exit_result.get('exit_code') != 0 or exit_result.get('timeout') is not None):
                fail('measurement-unit-not-successful')
            recovery_exit = exit_result.get('resource_recovery')
            if recovery_exit and (not value.get('resource_recovery')
                    or recovery_exit != {'unit_key': state['unit_key'], 'request_sha256': state['request_sha256']}
                    or row['target'] != state['target']):
                fail('measurement-resource-recovery-exit-binding')
            if value.get('resource_recovery') and row['target'] == state['target'] and not recovery_exit:
                fail('measurement-resource-recovery-exit-missing')
            request = read_json(report.parent / 'request.json')
            if request.get('nonce') != row['nonce']:
                fail('measurement-request-mismatch')
            observed = read_json(report)
            if coverage:
                from skill_baseline_evidence import verify_current_proof
                verify_current_proof(sys.modules[__name__],root,coverage,
                    {'skill':name,'candidate_skill':enrolled['skills'][name]},i,row,observed)
            else:validate_report(observed, row['nonce'])
            if not set(test_inventory(root, [row['target']])) <= {n.split('[', 1)[0] for n in observed['selected']}:
                fail('measurement-mandatory-case-not-observed')
            results[name].append({'target':row['target'],'nonce':row['nonce'],'source':report,
                **({key:row[key] for key in ('physical_execution_id','coverage_obligation')} if row.get('physical_execution_id') else {})})
    return publish_admission(root, enrolled, results, pointer, bootstrap, value['increments'],
                             value['history'], publication_bindings=bindings, continuation=value.get('continuation'), enroll=value.get('enroll') is True, coverage=coverage)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['candidate', 'test', 'check', 'admit', 'plan', 'status', 'run', 'resume', 'control', 'orchestrate-plan', 'orchestrate-run', 'orchestrate-review', 'orchestrate-materialize', 'recover', 'preflight'])
    parser.add_argument('--prepare-git-from',type=Path)
    parser.add_argument('--skill', default='all', help='Registered subject ID, or all current subjects.')
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--out', required=False)
    parser.add_argument('--bootstrap', action='store_true')
    parser.add_argument('--enroll', action='store_true', help='First admission of a new subject/platform; retain existing genesis and other subjects.')
    parser.add_argument('--defer-admission', action='store_true')
    parser.add_argument('--measurement')
    parser.add_argument('--component', choices=['runtime'], help='Validate external runtime components without publishing skill admission.')
    parser.add_argument('--diagnostic-target', help='One declared module, measured without any admission.')
    parser.add_argument('--resource-recovery', help='Owner-approved one-batch disk recovery request under logs/.')
    parser.add_argument('--frozen-session', action='store_true', help='Freeze input/environment identity and retain resumable real attempts.')
    parser.add_argument('--resume-from', help='Prior terminal frozen session or composed native run under logs/.')
    parser.add_argument('--resume-obligation', action='append', default=[],
                        help='Exact pending obligation in a frozen reuse composition; repeat per group member.')
    parser.add_argument('--admission-gaps-only', action='store_true',
        help='Resume verified reuse coverage, dispatch only non-overlapping required gaps, and stop on an invalid receipt.')
    parser.add_argument('--retry-target', help='One exact declared failed target; bounded under the original cumulative key.')
    parser.add_argument('--retry-review', help='Bound explicit impact/evidence review after two consecutive confirmations.')
    parser.add_argument('--workers', type=int, choices=(1,3), help='Frozen unit workers; defaults to three with unknown targets serial.')
    parser.add_argument('--frozen-target', action='append', help='A pending declared target in this frozen batch; full coverage is still required for admission.')
    parser.add_argument('--frozen-inputs', help='Additional readonly ignored/log input roots; not a permission grant.')
    parser.add_argument('--target', action='append', help='Exact catalog selector; execution requires an explicit scope.')
    parser.add_argument('--run', help='Persisted v3 run.json under logs/.')
    parser.add_argument('--control', choices=['pause','cancel'])
    parser.add_argument('--no-batch', action='store_true')
    parser.add_argument('--stop-on-invalid-receipt', action='store_true',
        help='In a reuse run, use one worker and stop before dispatching again if a batch has no valid passing receipt.')
    parser.add_argument('--fresh-baseline', action='store_true', help='New run only: execute eligible targets now; resume inherits only this baseline completed proof.')
    parser.add_argument('--new-cycle', help='New run only: named independent bounded verification cycle; preserves all historical results and costs.')
    parser.add_argument('--mode', choices=['clean','fresh-shared','reuse'])
    parser.add_argument('--prospective-parent', help='Bind one reviewed missing obligation to a sealed receipt successor.')
    parser.add_argument('--cycle', help='Continue one explicit existing cycle in new reuse mode; never reset its costs.')
    parser.add_argument('--source-run', action='append', help='Explicit terminal evidence source for reuse mode.')
    parser.add_argument('--evidence-root', action='append', type=Path, help='Original repository root of readonly registered historical evidence; reuse plan or run.')
    parser.add_argument('--result', help='Orchestration candidate result under logs/.')
    parser.add_argument('--review', help='Bound LLM candidate-result review under logs/.')
    parser.add_argument('--interruption-recovery', help='Original quarantined interruption receipt for one isolated clean successor.')
    parser.add_argument('--require-composable-inputs', action='store_true',
        help='For clean or fresh-shared evidence collection, refuse incomplete input contracts before running tests.')
    from skill_receipt_run import arguments as receipt_arguments, handle as receipt_handle, selected as receipt_selected
    receipt_arguments(parser)
    args = parser.parse_args()
    try:
        if receipt_selected(args):
            import sqlite3
            try:
                result=receipt_handle(sys.modules[__name__],ROOT,args)
            except sqlite3.Error as error:
                fail('receipt-journal-unavailable:'+str(error))
            print(json.dumps(result, sort_keys=True))
            return int(result.get('status') in {'blocked','partial'})
        if args.prospective_parent and (args.action not in {'orchestrate-run','orchestrate-plan'}
                or args.mode != 'reuse' or args.workers != 1 or not args.no_batch):
            fail('regression-prospective-scope-mismatch')
        if args.admission_gaps_only and (args.action!='orchestrate-run' or args.mode!='reuse'
                or not args.resume_from or args.resume_obligation or args.workers not in (None,1)):
            fail('regression-admission-gaps-requires-composition-parent')
        if args.resume_obligation and (args.action!='orchestrate-run' or args.mode!='reuse' or not args.resume_from):
            fail('regression-composition-continuation-options')
        if args.stop_on_invalid_receipt and (args.action!='orchestrate-run' or args.mode!='reuse'
                or args.workers not in (None, 1)):
            fail('regression-receipt-stop-requires-serial-reuse-run')
        if args.require_composable_inputs and (args.action not in {'orchestrate-plan','orchestrate-run'}
                or (args.mode or 'clean') not in {'clean','fresh-shared'} or args.interruption_recovery):
            fail('regression-composable-inputs-fresh-collection-only')
        composable={'require_composable_inputs':True} if args.require_composable_inputs else {}
        if args.prospective_parent:
            composable['prospective_parent'] = args.prospective_parent
        if args.interruption_recovery and (args.action!='orchestrate-run' or (args.mode or 'clean')!='clean'):
            fail('regression-interruption-recovery-clean-run-only')
        if args.evidence_root and (args.action not in {'orchestrate-plan','orchestrate-run'} or (args.mode or 'clean')!='reuse'):
            fail('regression-evidence-roots-reuse-plan-or-run-only')
        if not args.action.startswith('orchestrate-') and any((args.mode,args.source_run,args.result,args.review,args.cycle)):
            fail('regression-orchestration-options-require-mode-entry')
        if args.new_cycle and (args.action not in {'run','orchestrate-run'} or args.resume_from):fail('regression-cycle-new-run-only')
        if args.fresh_baseline and (args.action!='run' or args.resume_from):fail('regression-fresh-baseline-new-run-only')
        if args.skill != 'all':
            names = [args.skill]
        elif args.action == 'check':
            pointer = current(ROOT)
            names = sorted({name for scope in (pointer or {}).get('platforms', {}).values() for name in scope})
            if (pointer or {}).get('receipt_runs',{}).get(platform_key()):
                names=list(registered_skills(ROOT))
            if not names:
                fail('no-approved-baseline')
        else:
            names = list(registered_skills(ROOT))
        if any(not subject_name(n) for n in names):
            fail('invalid-skill-name')
        if args.prepare_git_from and args.action!='preflight':fail('reference-preparation-preflight-only')
        if args.action=='preflight':
            if any((args.out,args.run,args.candidate,args.resume_from,args.retry_review,args.retry_target,args.frozen_inputs,args.frozen_target,args.bootstrap,args.enroll,args.defer_admission,args.measurement,args.component,args.diagnostic_target,args.resource_recovery,args.frozen_session,args.control,args.no_batch,args.interruption_recovery)) or args.workers is not None:
                fail('regression-preflight-scope-options-only')
            from skill_regression_modes import inspect
            result=inspect(sys.modules[__name__],ROOT,names,args.target,prepare_git_from=args.prepare_git_from)
        elif args.action=='recover':
            if not args.run or any((args.out,args.target,args.mode,args.new_cycle,args.cycle,args.resume_from,args.source_run,args.evidence_root)):
                fail('regression-recovery-original-run-only')
            from skill_baseline_recovery import recover
            result=recover(sys.modules[__name__],args.run)
        elif args.action.startswith('orchestrate-'):
            if args.action in {'orchestrate-review','orchestrate-materialize'} or args.mode!='reuse':
                import skill_regression_modes as orchestrator
            else:
                import skill_regression_orchestrator as orchestrator
            api=sys.modules[__name__]
            if args.action=='orchestrate-plan':
                result=orchestrator.plan(api,ROOT,names,args.target,mode=args.mode or 'clean',workers=args.workers or 3,
                    batch=not args.no_batch,source_runs=args.source_run,cycle=args.cycle,
                    **composable,**({'evidence_roots':args.evidence_root} if args.evidence_root else {}))
            elif args.action=='orchestrate-review':
                if not args.result or not args.review:fail('regression-result-and-review-required')
                result=orchestrator.review(api,ROOT,args.result,args.review)
            elif args.action=='orchestrate-materialize':
                if not args.result or not args.review or not args.out:fail('regression-result-review-and-output-required')
                if any((args.target,args.mode,args.source_run,args.cycle,args.new_cycle,args.resume_from,args.fresh_baseline,
                        args.retry_target,args.retry_review,args.frozen_session,args.frozen_target,args.frozen_inputs,
                        args.component,args.enroll,args.defer_admission,args.diagnostic_target,args.resource_recovery,
                        args.run,args.control,args.candidate,args.measurement,args.no_batch)) or args.workers is not None:
                    fail('regression-materialization-options-conflict')
                result=orchestrator.materialize(api,ROOT,args.result,args.review,args.out,bootstrap=args.bootstrap)
            else:
                composed_resume=bool(args.resume_from and args.mode=='reuse' and
                                     (args.resume_obligation or args.admission_gaps_only))
                if any((args.resume_from and not composed_resume,args.fresh_baseline,args.retry_target,args.frozen_session,
                        args.frozen_target,args.frozen_inputs,args.component,args.bootstrap,args.enroll,
                        args.defer_admission,args.diagnostic_target,args.resource_recovery)):
                    fail('regression-orchestration-options-conflict')
                if not (args.target or composed_resume):fail('regression-explicit-targets-required')
                _test_runner_preflight(ROOT)
                if args.interruption_recovery:
                    from skill_baseline_recovery import claim_successor
                    claim_successor(sys.modules[__name__],args.interruption_recovery,ROOT,args.target,names,args.new_cycle,args.out)
                workers=args.workers or (1 if args.stop_on_invalid_receipt or composed_resume else 3)
                receipt_stop={'stop_on_invalid_receipt':True} if args.stop_on_invalid_receipt else {}
                compose={'resume_from':args.resume_from,'resume_obligations':args.resume_obligation} if composed_resume else {}
                if args.admission_gaps_only:compose['admission_gaps_only']=True
                result=orchestrator.run(api,ROOT,names,args.target,args.out,mode=args.mode or 'clean',workers=workers,
                    batch=not (args.no_batch or args.admission_gaps_only),source_runs=args.source_run,new_cycle=args.new_cycle,cycle=args.cycle,retry_review=args.retry_review,
                    **composable,**receipt_stop,**compose,**({'evidence_roots':args.evidence_root} if args.evidence_root else {}))
        elif args.action in {'plan','status','run','resume','control'}:
            from skill_baseline_continuation import regression_run, regression_status, regression_control
            from skill_baseline_evidence import plan
            api = sys.modules[__name__]
            if args.action=='plan':
                result=plan(api,ROOT,names,args.target,workers=args.workers or 3,batch=not args.no_batch)
            elif args.action=='status':
                if not args.run:fail('regression-run-required')
                result=regression_status(api,ROOT,args.run)
            elif args.action=='control':
                if not args.run or not args.control:fail('regression-run-and-control-required')
                result=regression_control(api,ROOT,args.run,args.control)
            else:
                if not args.out or not args.target:fail('regression-output-and-exact-targets-required')
                if args.action=='resume' and not args.resume_from:fail('regression-resume-source-required')
                _test_runner_preflight(ROOT)
                result=regression_run(api,ROOT,names,args.target,args.out,resume_from=args.resume_from,
                    workers=args.workers or 3,batch=not args.no_batch,retry_review=args.retry_review,fresh_baseline=args.fresh_baseline,new_cycle=args.new_cycle)
        elif args.action == 'candidate':
            if not args.out:
                fail('candidate-output-required')
            value = candidate(ROOT, names)
            atomic(path(ROOT, args.out, exists=False), value)
            result = {'status': 'candidate-only', 'out': args.out,
                      'fingerprints': {n: value['skills'][n]['fingerprint']['sha256'] for n in names}}
        elif args.action == 'test':
            if not args.candidate or not args.out:
                fail('candidate-and-test-output-required')
            _test_runner_preflight(ROOT)
            value = _read_candidate_json(path(ROOT, args.candidate.as_posix()))
            if args.skill != 'all':
                if args.skill not in value['skills']:
                    fail('selected-skill-absent-from-candidate')
                value = {**value, 'skills': {args.skill: value['skills'][args.skill]}}
            if args.component:
                if any((args.bootstrap, args.enroll, args.defer_admission, args.diagnostic_target, args.resource_recovery,
                        args.frozen_session, args.resume_from, args.retry_target, args.retry_review, args.frozen_inputs, args.frozen_target)):
                    fail('component-options-conflict')
                result = validate_runtime_component(ROOT, value, args.out, workers=args.workers)
            else:
                result = run_tests(ROOT, value, args.out, bootstrap=args.bootstrap,
                               diagnostic_target=args.diagnostic_target, defer_admission=args.defer_admission,
                               resource_recovery=args.resource_recovery, frozen_session=args.frozen_session,
                               resume_from=args.resume_from, retry_target=args.retry_target,
                               retry_review=args.retry_review, frozen_inputs=args.frozen_inputs, workers=args.workers, frozen_targets=args.frozen_target, enroll=args.enroll)
        elif args.action == 'admit':
            if not args.measurement:
                fail('measurement-required')
            result = admit_measurement(ROOT, args.measurement)
        else:
            binding=(current(ROOT) or {}).get('receipt_runs',{}).get(platform_key())
            if binding:
                from skill_receipt_store import Journal
                from skill_receipt_release import read
                result=read(Journal(sys.modules[__name__],ROOT,binding['run_id']),binding['certificate'])
            else:
                result = {'status': 'approved', 'skills': {n: skill_identity(n, approved(ROOT, n)['candidate_skill'])['sha256'] for n in names}}
        print(json.dumps(result, sort_keys=True))
        return 1 if result.get('status') in {'failed', 'blocked', 'partial', 'confirmation-required', 'review-required'} else 0
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        blocked={'status':'blocked','reason':str(exc)}
        if hasattr(exc,'preflight'):blocked['preflight']=exc.preflight
        print(json.dumps(blocked))
        return 1


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '_collect':
        raise SystemExit(collect_unit(*sys.argv[2:4], sys.argv[4:]))
    raise SystemExit(main())
