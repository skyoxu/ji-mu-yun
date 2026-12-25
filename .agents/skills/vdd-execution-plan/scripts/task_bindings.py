"""ADR-0041: explicit task data; no executable hooks or evidence authority."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import platform
import sys
from pathlib import Path, PurePosixPath
import re
import stat

_active = ContextVar('vdd_task_bindings', default=None)
_FIELDS = ('production_owners', 'allowed_write_paths', 'execution_snapshot_paths',
           'planned_new_files')


def _hash(raw):
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('task-bindings: duplicate JSON key')
        result[key] = value
    return result


def exact_path(root, name, *, required=False):
    """Reject aliases, traversal, secret roots and all Windows reparse points."""
    if (not isinstance(name, str) or not name or '\\' in name or ':' in name
            or '\x00' in name or any(c in name for c in '*?[]')):
        raise ValueError('task-bindings: invalid exact path')
    p = PurePosixPath(name)
    if (p.is_absolute() or str(p) != name or '..' in p.parts
            or p.parts[0].casefold() in {'.git', '.aws', '.ssh', '.codex', 'secrets'}
            or any(part.casefold().startswith('.env') for part in p.parts)):
        raise ValueError('task-bindings: excluded or noncanonical path')
    root = Path(root).resolve()
    target = root / name
    for item in (target, *target.parents):
        if not item.is_relative_to(root):
            continue
        if item.is_symlink() or (item.exists() and
                getattr(item.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('task-bindings: reparse path')
    if not target.resolve().is_relative_to(root):
        raise ValueError('task-bindings: escaped path')
    if target.exists() and not target.is_file():
        raise ValueError('task-bindings: file required')
    if any(p.exists() and not p.is_dir() for p in target.parents):
        raise ValueError('task-bindings: invalid parent')
    if required and not target.is_file():
        raise ValueError('task-bindings: missing input')
    return target


def validate_ref(value):
    if (not isinstance(value, dict)
            or set(value) != {'schema', 'version', 'path', 'sha256', 'inputs', 'authorizes'}
            or value['schema'] != 'vdd.task-bindings-ref.v1'
            or not isinstance(value['version'], str) or not value['version']
            or value['authorizes'] != [] or not isinstance(value['inputs'], list)):
        raise ValueError('task-bindings: malformed reference')
    seen = set()
    for row in [{'path': value['path'], 'sha256': value['sha256']}, *value['inputs']]:
        if (not isinstance(row, dict) or set(row) != {'path', 'sha256'}
                or not isinstance(row['path'], str) or row['path'] in seen
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(row['sha256']))):
            raise ValueError('task-bindings: invalid input identity')
        # Syntax-only validation also applies outside an active repository session.
        name = PurePosixPath(row['path'])
        if (name.is_absolute() or str(name) != row['path'] or '..' in name.parts
                or not name.parts or any(c in row['path'] for c in '\\:*?[]\x00')
                or name.parts[0].casefold() in {'.git', '.aws', '.ssh', '.codex', 'secrets'}
                or any(part.casefold().startswith('.env') for part in name.parts)):
            raise ValueError('task-bindings: invalid reference path')
        seen.add(row['path'])


@dataclass(frozen=True)
class TaskBindings:
    root: Path
    data: dict
    ref: dict


def extension_inputs(root, ref):
    """Freeze declared task artifacts; no external import or execution authority."""
    if not isinstance(ref, dict) or set(ref) != {'path', 'sha256'}:
        raise ValueError('task-bindings: malformed extension reference')
    raw = exact_path(root, ref['path'], required=True).read_bytes()
    if len(raw) > 262144 or _hash(raw) != ref['sha256']:
        raise ValueError('task-bindings: stale or oversized extension manifest')
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_object)
    if (not isinstance(value, dict) or set(value) != {'schema', 'version', 'authorizes',
            'inputs', 'environment', 'runtime_reuse_authority'}
            or value['schema'] != 'toolchain.task-extension.v1'
            or not isinstance(value['version'], str) or not value['version'].strip()
            or value['authorizes'] != [] or value['runtime_reuse_authority'] is not False
            or not isinstance(value['inputs'], list) or not value['inputs'] or len(value['inputs']) > 256
            or not isinstance(value['environment'], dict)):
        raise ValueError('task-bindings: invalid extension manifest')
    environment = {'platform': sys.platform, 'python_version': platform.python_version(),
                   'python_implementation': platform.python_implementation()}
    if (not set(value['environment']) <= set(environment)
            or any(environment[k] != v for k, v in value['environment'].items())):
        raise ValueError('task-bindings: unsupported or changed extension environment')
    inputs = [dict(ref)]; seen = {ref['path']}
    for item in value['inputs']:
        if (not isinstance(item, dict) or set(item) != {'path', 'sha256', 'kind'}
                or item['kind'] not in {'code', 'tool', 'config', 'data'} or item['path'] in seen):
            raise ValueError('task-bindings: invalid or cyclic extension input')
        target = exact_path(root, item['path'], required=True)
        if _hash(target.read_bytes()) != item['sha256']:
            raise ValueError('task-bindings: changed extension input')
        seen.add(item['path']); inputs.append({'path': item['path'], 'sha256': item['sha256']})
    from task_extension_inputs import validate_import_closure
    validate_import_closure(root, inputs, exact_path)
    return inputs


def _check_consumed_extension(root, ref):
    raw = exact_path(root, ref['path'], required=True).read_bytes()
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_object)
    if value.get('schema') == 'vdd.task-bindings.v2':
        expected = extension_inputs(root, value['extension'])
        if not all(row in ref['inputs'] for row in expected):
            raise ValueError('task-bindings: extension input not frozen')


def load(root, requirements, path, source_index, *, predecessor=None):
    root = Path(root).resolve()
    chosen = Path(path)
    chosen = chosen if chosen.is_absolute() else root / chosen
    name = chosen.relative_to(root).as_posix()
    source = exact_path(root, name, required=True)
    raw = source.read_bytes()
    if len(raw) > 262144:
        raise ValueError('task-bindings: input too large')
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_object)
    base_fields = {'schema', 'version', 'authorizes', 'requirements', 'source_index_sha256', 'predecessor', 'rules'}
    if (not isinstance(value, dict)
            or value.get('schema') not in {'vdd.task-bindings.v1', 'vdd.task-bindings.v2'}
            or set(value) != (base_fields | {'extension'} if value.get('schema') == 'vdd.task-bindings.v2' else base_fields)
            or value['authorizes'] != []
            or not isinstance(value['version'], str) or not value['version'].strip()
            or value['source_index_sha256'] != source_index.get('sha256')
            or not isinstance(value['rules'], list) or len(value['rules']) > 256):
        raise ValueError('task-bindings: unknown version, fields or stale source index')
    inputs = []
    def bind(row):
        if not isinstance(row, dict) or set(row) != {'path', 'sha256'}:
            raise ValueError('task-bindings: malformed input binding')
        target = exact_path(root, row['path'], required=True)
        if row['sha256'] != _hash(target.read_bytes()):
            raise ValueError('task-bindings: stale input bytes')
        inputs.append(dict(row))
        return target
    req = Path(requirements)
    req = req if req.is_absolute() else root / req
    if bind(value['requirements']) != req.resolve():
        raise ValueError('task-bindings: wrong requirements')
    # Freeze every actual source file, including companions used by the index.
    for entry in source_index['entries']:
        row = {'path': entry['repository_relative_source_path'],
               'sha256': entry['source_sha256']}
        if row not in inputs:
            bind(row)
    for companion in source_index.get('companions', []):
        row = {'path': companion['repository_relative_source_path'],
               'sha256': companion['source_sha256']}
        if row not in inputs:
            bind(row)
    if (value['predecessor'] is None) != (predecessor is None):
        raise ValueError('task-bindings: predecessor selection mismatch')
    if predecessor is not None:
        previous = Path(predecessor)
        previous = previous if previous.is_absolute() else root / previous
        if bind(value['predecessor']) != previous / 'semantic-plan-bundle.v1.json':
            raise ValueError('task-bindings: wrong predecessor')
    entries = {entry['source_ref']: entry for entry in source_index['entries']}
    seen = set()
    for rule in value['rules']:
        if (not isinstance(rule, dict) or set(rule) != {'source_ref', 'text_sha256',
                'path_replacements', 'planned_paths'} or rule['source_ref'] in seen
                or rule['source_ref'] not in entries):
            raise ValueError('task-bindings: unknown or duplicate rule source')
        seen.add(rule['source_ref'])
        entry = entries[rule['source_ref']]
        if (rule['text_sha256'] != entry['text_sha256']
                or not isinstance(rule['path_replacements'], dict)
                or not isinstance(rule['planned_paths'], list)
                or len(set(rule['planned_paths'])) != len(rule['planned_paths'])):
            raise ValueError('task-bindings: stale or malformed rule')
        for old, new in rule['path_replacements'].items():
            exact_path(root, old)
            if old == new:
                raise ValueError('task-bindings: redundant replacement')
        targets = [*rule['path_replacements'].values(), *rule['planned_paths']]
        for target in targets:
            exact_path(root, target)
            if re.search(r'(?<![A-Za-z0-9_./-])' + re.escape(target) +
                         r'(?![A-Za-z0-9_./-])', entry['source_text']) is None:
                raise ValueError('task-bindings: target not named by frozen source')
    if value['schema'] == 'vdd.task-bindings.v2':
        for row in extension_inputs(root, value['extension']):
            if row not in inputs:
                bind(row)
    if name in {row['path'] for row in inputs}:
        raise ValueError('task-bindings: cyclic input')
    ref = {'schema': 'vdd.task-bindings-ref.v1', 'version': value['version'],
           'path': name, 'sha256': _hash(raw), 'inputs': inputs, 'authorizes': []}
    validate_ref(ref)
    return TaskBindings(root, value, ref)


@contextmanager
def session(root, value):
    if _active.get() is not None or (value is not None and value.root != Path(root).resolve()):
        raise ValueError('task-bindings: overlapping or invalid session')
    token = _active.set(value)
    try:
        yield
    finally:
        _active.reset(token)


def description(root=None):
    value = _active.get()
    if value is None:
        return None
    if root is not None and value.root != Path(root).resolve():
        raise ValueError('task-bindings: repository mismatch')
    for row in [{'path': value.ref['path'], 'sha256': value.ref['sha256']}, *value.ref['inputs']]:
        if _hash(exact_path(value.root, row['path'], required=True).read_bytes()) != row['sha256']:
            raise ValueError('task-bindings: input changed during session')
    _check_consumed_extension(value.root, value.ref)
    return deepcopy(value.ref)


def selected_source_identity():
    value = _active.get()
    return value.data['source_index_sha256'] if value is not None else None


def validate_consumed(root, bundle):
    """Recheck a published task binding without selecting its rules."""
    ref = bundle.get('task_bindings_ref')
    if ref is None:
        return
    validate_ref(ref)
    for row in [{'path': ref['path'], 'sha256': ref['sha256']}, *ref['inputs']]:
        if _hash(exact_path(root, row['path'], required=True).read_bytes()) != row['sha256']:
            raise ValueError('task-bindings: published input is stale')
    _check_consumed_extension(root, ref)
    dependencies = {ref['path'], *(row['path'] for row in ref['inputs'])}
    contexts = {row['slice_id']: row for row in bundle.get('agent_contexts', [])}
    from semantic_phase_source_scope import conflict
    for row in bundle.get('slices', []):
        context = contexts.get(row['slice_id'], {})
        if not dependencies.issubset(row.get('execution_snapshot_paths', [])):
            raise ValueError('task-bindings: published input not frozen')
        writes = row.get('production_owners', []) + row.get('allowed_write_paths', []) + row.get('planned_new_files', []) + context.get('allowed_paths', [])
        forbidden = row.get('forbidden_paths', []) + context.get('forbidden_paths', [])
        if dependencies.intersection(writes) or any(conflict(p, forbidden) for p in dependencies):
            raise ValueError('task-bindings: published input conflicts with scope')


def apply(root, payload, candidate):
    """Project only exact source-bound paths; all normal gates still run."""
    ref = description(root)
    if ref is None:
        return candidate, []
    selected = _active.get()
    value = deepcopy(candidate)
    obligations = {row['obligation_id']: row for row in payload.get('obligations', [])}
    changes = []
    from semantic_phase_source_scope import conflict
    for index, hint in enumerate(value.get('slice_hints', [])):
        if not isinstance(hint, dict):
            continue
        ids = hint.get('obligation_ids', [])
        for rule in selected.data['rules']:
            if not ids or not all(rule['source_ref'] in obligations.get(oid, {}).get('source_refs', []) for oid in ids):
                continue
            before = deepcopy(hint)
            if any(conflict(p, hint.get('forbidden_paths', []))
                   for field in _FIELDS for p in hint.get(field, [])):
                raise ValueError('task-bindings: forbidden original path')
            replacements = rule['path_replacements']
            for field in _FIELDS:
                if isinstance(hint.get(field), list):
                    hint[field] = list(dict.fromkeys(replacements.get(p, p) for p in hint[field]))
            rollback = hint.get('rollback_scope', {})
            if isinstance(rollback, dict) and isinstance(rollback.get('production_paths'), list):
                rollback['production_paths'] = list(dict.fromkeys(
                    replacements.get(p, p) for p in rollback['production_paths']))
            if isinstance(hint.get('validation_commands'), list):
                hint['validation_commands'] = [[replacements.get(p, p) for p in argv]
                    if isinstance(argv, list) else argv for argv in hint['validation_commands']]
            for p in rule['planned_paths']:
                if p in hint.get('execution_snapshot_paths', []) or p in hint.get('allowed_write_paths', []):
                    hint['planned_new_files'] = list(dict.fromkeys([*hint.get('planned_new_files', []), p]))
            for field in _FIELDS:
                for p in hint.get(field, []):
                    if conflict(p, hint.get('forbidden_paths', [])):
                        raise ValueError('task-bindings: forbidden path')
                    exact_path(root, p)
            if hint != before:
                changes.append({'hint_index': index, 'source_ref': rule['source_ref'],
                                'before': before, 'after': deepcopy(hint)})
        dependencies = [ref['path'], *(row['path'] for row in ref['inputs'])]
        if any(p in hint.get(field, []) for field in ('production_owners', 'allowed_write_paths',
                'planned_new_files') for p in dependencies):
            raise ValueError('task-bindings: configuration input cannot be writable')
        if any(conflict(p, hint.get('forbidden_paths', [])) for p in dependencies):
            raise ValueError('task-bindings: forbidden input')
        hint['execution_snapshot_paths'] = list(dict.fromkeys([
            *hint.get('execution_snapshot_paths', []), *dependencies]))
    return value, changes


def validate_bundle(root, bundle):
    actual = description(root)
    if bundle.get('task_bindings_ref') != actual:
        raise ValueError('task-bindings: published input identity differs')
    if actual is None:
        return
    dependencies = {actual['path'], *(row['path'] for row in actual['inputs'])}
    contexts = {row['slice_id']: row for row in bundle.get('agent_contexts', [])}
    from semantic_phase_source_scope import conflict
    for row in bundle.get('slices', []):
        context = contexts.get(row['slice_id'], {})
        if not dependencies.issubset(row.get('execution_snapshot_paths', [])):
            raise ValueError('task-bindings: input not frozen')
        writes = set(row.get('production_owners', []) + row.get('allowed_write_paths', [])
                     + row.get('planned_new_files', []) + context.get('allowed_paths', []))
        forbidden = row.get('forbidden_paths', []) + context.get('forbidden_paths', [])
        if dependencies & writes or any(conflict(p, forbidden) for p in dependencies):
            raise ValueError('task-bindings: input conflicts with execution scope')
