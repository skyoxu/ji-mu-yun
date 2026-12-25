"""Content-bound task observations. No scheduling, execution or status authority."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import secrets
import stat

SCHEMA = 'toolchain.task-ledger.v1'
KINDS = {'source-change', 'evidence-located', 'blocker', 'decision', 'next-action'}


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8') + b'\n'


def digest(raw):
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def exact(root, name, *, exists=True):
    if (not isinstance(name, str) or not name or any(c in name for c in '\\:*?[]\x00')
            or PurePosixPath(name).is_absolute() or str(PurePosixPath(name)) != name
            or '..' in PurePosixPath(name).parts
            or PurePosixPath(name).parts[0].casefold() in {'.git', '.aws', '.ssh', '.codex', 'secrets'}
            or any(p.casefold().startswith('.env') for p in PurePosixPath(name).parts)):
        raise ValueError('task-ledger: unsafe path')
    root = Path(root).resolve()
    target = root / name
    for item in (target, *target.parents):
        if item.is_relative_to(root) and (item.is_symlink() or (item.exists() and
                getattr(item.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            raise ValueError('task-ledger: reparse path')
    if not target.resolve().is_relative_to(root) or (exists and not target.is_file()):
        raise ValueError('task-ledger: missing or escaped input')
    return target


def _object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('task-ledger: duplicate JSON key')
        value[key] = item
    return value


def load_json(raw):
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError('task-ledger: oversized input')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=_object)


def reference(root, name):
    return {'path': name, 'sha256': digest(exact(root, name).read_bytes())}


def _read_ref(root, ref):
    if not isinstance(ref, dict) or set(ref) != {'path', 'sha256'}:
        raise ValueError('task-ledger: invalid reference')
    raw = exact(root, ref['path']).read_bytes()
    if digest(raw) != ref['sha256']:
        raise ValueError('task-ledger: content changed: ' + ref['path'])
    return raw


def _write(target, raw, *, replace=False):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not replace:
        raise ValueError('task-ledger: immutable output exists')
    tmp = target.with_name('.l-' + secrets.token_hex(5))
    try:
        with tmp.open('xb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _rows(raw, plan):
    rows = [load_json(line) for line in raw.splitlines() if line.strip()]
    slices = {row['slice_id']: row for row in plan['slices']}
    if (len(slices) != len(plan['slices']) or len(rows) != len(slices)
            or {r['slice_id'] for r in rows} != set(slices)
            or {r['order']['rank'] for r in rows} != set(range(1, len(rows) + 1))):
        raise ValueError('task-ledger: plan/row/order coverage mismatch')
    for row in rows:
        if (row.get('authorizes') != [] or row.get('native_status_authority') is not False
                or row['order'].get('status') != 'proposal-only'
                or type(row['order']['rank']) is not int
                or not isinstance(row['order'].get('rationale'), str)
                or not row['order'].get('source_version')
                or row['plan_slice_sha256'] != digest(wire(slices[row['slice_id']]).rstrip(b'\n'))):
            raise ValueError('task-ledger: invalid slice identity/order authority')
    return sorted(rows, key=lambda row: row['order']['rank'])


def initialize(root, directory, plan, rows, inputs):
    """Task importer supplies data; this function never derives order or edges."""
    if not directory.startswith('logs/'):
        raise ValueError('task-ledger: logs store required')
    target = exact(root, directory + '/ledger.v1.json', exists=False)
    refs = [reference(root, name) for name in inputs]
    plan_ref, rows_ref = reference(root, plan), reference(root, rows)
    _rows(_read_ref(root, rows_ref), load_json(_read_ref(root, plan_ref)))
    value = {'schema': SCHEMA, 'authorizes': [], 'plan': plan_ref, 'rows': rows_ref,
             'inputs': refs, 'event_head': None, 'event_count': 0,
             'order_authority': 'proposal-only', 'native_status_authority': False}
    _write(target, wire(value))
    return value


def read(root, name, slice_id=None):
    raw = exact(root, name).read_bytes(); value = load_json(raw)
    if (not isinstance(value, dict) or set(value) != {'schema', 'authorizes', 'plan', 'rows',
            'inputs', 'event_head', 'event_count', 'order_authority', 'native_status_authority'}
            or value['schema'] != SCHEMA or value['authorizes'] != []
            or value['order_authority'] != 'proposal-only' or value['native_status_authority'] is not False
            or type(value['event_count']) is not int or not 0 <= value['event_count'] <= 10000
            or not isinstance(value['inputs'], list)):
        raise ValueError('task-ledger: invalid index')
    plan = load_json(_read_ref(root, value['plan']))
    rows = _rows(_read_ref(root, value['rows']), plan)
    for ref in value['inputs']:
        _read_ref(root, ref)
    events = []; current = value['event_head']; directory = str(PurePosixPath(name).parent)
    for sequence in range(value['event_count'], 0, -1):
        if not isinstance(current, dict) or not current.get('path', '').startswith(directory + '/events/'):
            raise ValueError('task-ledger: event outside store')
        event = load_json(_read_ref(root, current))
        if (not isinstance(event, dict) or set(event) != {'schema', 'sequence', 'previous', 'plan',
                'slice_id', 'slice_sha256', 'observation', 'environment', 'authorizes', 'native_status_authority'}
                or event['schema'] != 'toolchain.task-ledger-event.v1'
                or type(event['sequence']) is not int or event['sequence'] != sequence or event['plan'] != value['plan']
                or event['authorizes'] != [] or event['native_status_authority'] is not False
                or event['slice_id'] not in {r['slice_id'] for r in rows}
                or event['slice_sha256'] != next(r['plan_slice_sha256'] for r in rows if r['slice_id'] == event['slice_id'])):
            raise ValueError('task-ledger: invalid event chain')
        _observation(root, event['observation'], current_check=False)
        events.append(event); current = event['previous']
    if current is not None:
        raise ValueError('task-ledger: incorrect chain length')
    if slice_id is not None and slice_id not in {r['slice_id'] for r in rows}:
        raise ValueError('task-ledger: unknown slice')
    evidence = []
    for event in events:
        for ref in event['observation']['evidence']:
            target = exact(root, ref['path'], exists=False)
            freshness = ('missing' if not target.is_file() else 'present-unbound' if ref['sha256'] is None
                         else 'same-bytes' if digest(target.read_bytes()) == ref['sha256'] else 'changed')
            evidence.append({'slice_id': event['slice_id'], 'path': ref['path'], 'freshness': freshness,
                             'native_validity': 'not-established-by-ledger'})
    return {'index': value, 'index_sha256': digest(raw),
            'rows': [r for r in rows if slice_id is None or r['slice_id'] == slice_id],
            'events': [e for e in reversed(events) if slice_id is None or e['slice_id'] == slice_id],
            'evidence_freshness': [e for e in evidence if slice_id is None or e['slice_id'] == slice_id],
            'rows_are_imported_snapshot': True, 'authorizes': [], 'native_status_authority': False}


def _observation(root, value, *, current_check):
    if (not isinstance(value, dict) or set(value) != {'kind', 'summary', 'evidence'}
            or value['kind'] not in KINDS or not isinstance(value['summary'], str)
            or not value['summary'].strip() or len(value['summary']) > 8192
            or not isinstance(value['evidence'], list) or len(value['evidence']) > 256):
        raise ValueError('task-ledger: invalid observation')
    for ref in value['evidence']:
        if (not isinstance(ref, dict) or set(ref) != {'path', 'sha256', 'provenance', 'applicability'}
                or ref['provenance'] not in {'source', 'historical-original', 'native-original', 'missing-original'}
                or not isinstance(ref['applicability'], str) or not ref['applicability'].strip()
                or (ref['sha256'] is None) != (ref['provenance'] == 'missing-original')):
            raise ValueError('task-ledger: invalid evidence observation')
        target = exact(root, ref['path'], exists=False)
        if ref['sha256'] is not None:
            if not isinstance(ref['sha256'], str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', ref['sha256']):
                raise ValueError('task-ledger: invalid evidence digest')
            if current_check and (not target.is_file() or digest(target.read_bytes()) != ref['sha256']):
                raise ValueError('task-ledger: evidence changed or missing')
        elif current_check and target.exists():
            raise ValueError('task-ledger: missing-original observation names existing file')


def record(root, name, slice_id, observation):
    if not name.startswith('logs/'):
        raise ValueError('task-ledger: logs store required')
    current = read(root, name, slice_id)
    _observation(root, observation, current_check=True)
    index = current['index']; sequence = index['event_count'] + 1
    if sequence > 10000:
        raise ValueError('task-ledger: event limit reached')
    event = {'schema': 'toolchain.task-ledger-event.v1', 'sequence': sequence,
             'previous': index['event_head'], 'plan': index['plan'], 'slice_id': slice_id,
             'slice_sha256': current['rows'][0]['plan_slice_sha256'], 'observation': observation,
             'environment': {'platform': platform.platform(), 'python': platform.python_version()},
             'authorizes': [], 'native_status_authority': False}
    raw = wire(event); directory = str(PurePosixPath(name).parent)
    event_name = directory + '/events/' + str(sequence) + '-' + digest(raw)[7:23] + '.json'
    _write(exact(root, event_name, exists=False), raw)
    # The original event remains if interrupted before index publication.
    target = exact(root, name)
    if digest(target.read_bytes()) != current['index_sha256']:
        raise ValueError('task-ledger: index changed before append')
    _observation(root, observation, current_check=True)
    index['event_head'] = {'path': event_name, 'sha256': digest(raw)}
    index['event_count'] = sequence
    _write(target, wire(index), replace=True)
    return {'status': 'observation-recorded', 'event': index['event_head'], 'authorizes': [],
            'native_status_authority': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['show', 'record'])
    parser.add_argument('--repository-root', type=Path, default=Path.cwd())
    parser.add_argument('--ledger', required=True)
    parser.add_argument('--slice')
    parser.add_argument('--observation')
    args = parser.parse_args()
    try:
        root = args.repository_root.resolve()
        if args.command == 'show':
            if args.observation: raise ValueError('task-ledger: show accepts no observation')
            result = read(root, args.ledger, args.slice)
        else:
            if not args.slice or not args.observation:
                raise ValueError('task-ledger: record requires slice and observation input')
            result = record(root, args.ledger, args.slice, load_json(exact(root, args.observation).read_bytes()))
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, UnicodeError) as exc:
        print(json.dumps({'status': 'blocked', 'reason': str(exc), 'authorizes': []}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
