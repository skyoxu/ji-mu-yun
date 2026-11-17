"""ADR-0041: Knowledge data binding maintenance, independent of Skill admission.

No Skill regression, candidate, admission or Knowledge publication is performed.
The existing native publisher remains the source/integrity/permission owner.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import sys

DERIVED_PROJECTION = 'knowledge/projections/consumer-projections.v1.json'
POINTER = '.agents/knowledge-bindings/current.v1.json'


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def digest(value):
    return 'sha256:' + hashlib.sha256(value).hexdigest()


def path(root, name, *, exists=True):
    if not isinstance(name, str) or not name or any(c in name for c in (chr(92), ':', '*', '?', '[', ']', chr(0))):
        raise ValueError('knowledge-binding: invalid path')
    p = Path(name)
    if p.is_absolute() or '..' in p.parts or p.as_posix() != name:
        raise ValueError('knowledge-binding: noncanonical path')
    root = Path(root).resolve()
    target = root / p
    for item in (target, *target.parents):
        if item.is_relative_to(root) and (item.is_symlink() or (item.exists() and
                getattr(item.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            raise ValueError('knowledge-binding: reparse path')
    if not target.resolve().is_relative_to(root) or (exists and not target.is_file()):
        raise ValueError('knowledge-binding: missing or escaped path')
    return target


def read_json(p):
    if p.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('knowledge-binding: oversized record')
    return json.loads(p.read_text(encoding='utf-8'))


def projection_contract(raw):
    """Only native content-location identities are data, never eligibility."""
    value = json.loads(raw.decode('utf-8'))
    if (not isinstance(value, dict) or set(value) != {'schema_version', 'source_snapshot_id',
            'catalog_sha256', 'policy_revision', 'policy_sha256', 'projections'}
            or value['schema_version'] != 'jimuyun.knowledge-consumer-projections.v1'
            or not isinstance(value['projections'], list)):
        raise ValueError('knowledge-binding: malformed projection')
    for key in ('source_snapshot_id', 'catalog_sha256'):
        item = value.pop(key)
        if not isinstance(item, str) or not item.startswith('sha256:') or len(item) != 71:
            raise ValueError('knowledge-binding: malformed content identity')
        try:
            int(item[7:], 16)
        except ValueError as exc:
            raise ValueError('knowledge-binding: malformed content identity') from exc
    return value


def projection_contract_digest(raw):
    return digest(wire(projection_contract(raw)))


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
    if DERIVED_PROJECTION not in fingerprint_files:
        return None
    try:
        directory = path(root, 'scripts/python/publish_knowledge_catalog.py').parent
        if str(directory) not in sys.path:
            sys.path.insert(0, str(directory))
        import publish_knowledge_catalog as owner
        pointer, _ = owner._load_pointer(path(root, 'knowledge/indexes/current.json'), 'admission-publication')
        generation = 'knowledge/indexes/generations/' + pointer['generation_id'] + '/'
        path(root, generation + 'manifest.json')
        manifest, payloads = owner._generation_payloads(root, pointer)
        for artifact in manifest['artifacts'].values():
            path(root, generation + artifact['bundle_path'])
        layers, _ = owner._validate_generation_payloads(manifest, payloads)
        owner._require_generation_compatible_with_main(root,
            generation_main=pointer['main_commit'], current_main=owner._main_commit(root),
            snapshot=layers['snapshot'], payloads=payloads)
        if not owner.verify_current_publication(root,
                catalog_path=path(root, owner.LAYER_PATHS['catalog_v2'].as_posix()),
                policy_path=path(root, owner.INPUT_PATHS['policy'].as_posix()),
                projections_path=path(root, DERIVED_PROJECTION)):
            return None
        projection = path(root, DERIVED_PROJECTION).read_bytes()
        if projection_contract_digest(projection) != fingerprint_files[DERIVED_PROJECTION]:
            return None
        authorization = None
        summary = manifest['publication_request']
        requests = root / 'logs/knowledge-context/publication-requests'
        for source in sorted(requests.rglob('*.json')):
            relative = source.relative_to(root).as_posix()
            try:
                source = path(root, relative)
                if read_json(source).get('request_id') != summary['request_id']:
                    continue
                actual = owner._load_publication_request(root, Path(relative), expected_main=pointer['main_commit'])
                if actual.summary == summary:
                    authorization = {'path': relative, 'sha256': digest(source.read_bytes()), 'summary': summary}
                    break
            except (OSError, ValueError, KeyError, TypeError):
                continue
        if authorization is None:
            return None
        return {'schema': 'toolchain.skill-derived-publication.v1', 'pointer': pointer,
            'projection_text': projection.decode('utf-8'),
            'scope_sha256': _publication_scope(layers['snapshot'], layers['catalog_v2']),
            'inputs_sha256': {k: manifest['artifacts'][k]['sha256'] for k in owner.INPUT_PATHS},
            'authorization': authorization}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError):
        return None


def inspect(root):
    raw = path(root, DERIVED_PROJECTION).read_bytes()
    semantic = projection_contract_digest(raw)
    publication = _publication_binding(root, {DERIVED_PROJECTION: semantic})
    if publication is None:
        raise ValueError('knowledge-binding: invalid, stale or unverified native publication')
    return {'schema': 'toolchain.knowledge-binding.v1', 'authorizes': [],
            'consumers': [], 'projection_contract_sha256': semantic,
            'projection_raw_sha256': digest(raw), 'publication': publication,
            'invalidation': 'Only executions that consumed changed read-set bytes need current dependent validation. No prior execution proof is upgraded.'}


def _atomic(target, raw, *, replace=False):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not replace:
        if target.read_bytes() != raw:
            raise ValueError('knowledge-binding: immutable record collision')
        return
    temporary = target.with_name(target.name + '.' + secrets.token_hex(8))
    try:
        with temporary.open('xb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _consumer_labels(value):
    # Legacy labels remain readable; no consumer registry participates in content identity.
    return (isinstance(value, list) and all(isinstance(name, str) and name for name in value)
            and len(set(value)) == len(value))


def _previous(root):
    target = path(root, POINTER, exists=False)
    if not target.exists():
        return None, None
    pointer = read_json(target)
    if (not isinstance(pointer, dict) or set(pointer) != {'schema', 'record', 'consumers', 'authorizes'}
            or pointer['schema'] != 'toolchain.knowledge-binding-pointer.v1'
            or pointer['authorizes'] != [] or not _consumer_labels(pointer['consumers'])):
        raise ValueError('knowledge-binding: invalid pointer')
    ref = pointer['record']
    if (not isinstance(ref, dict) or set(ref) != {'path', 'sha256'}
            or not isinstance(ref['path'], str) or not ref['path'].startswith('logs/knowledge-bindings/')):
        raise ValueError('knowledge-binding: invalid record reference')
    record = path(root, ref['path'])
    raw = record.read_bytes()
    if digest(raw) != ref['sha256']:
        raise ValueError('knowledge-binding: record hash mismatch')
    previous = json.loads(raw.decode('utf-8'))
    if (not isinstance(previous, dict) or previous.get('schema') != 'toolchain.knowledge-binding.v1' or previous.get('authorizes') != []
            or not _consumer_labels(previous.get('consumers'))):
        raise ValueError('knowledge-binding: invalid record')
    return ref, previous


def status(root):
    current = inspect(root)
    ref, previous = _previous(root)
    if previous is None:
        return {'status': 'unbound', 'current': current, 'authorizes': []}
    if (previous.get('projection_contract_sha256') != current['projection_contract_sha256']
            or previous['publication']['scope_sha256'] != current['publication']['scope_sha256']
            or previous['publication']['inputs_sha256'] != current['publication']['inputs_sha256']):
        raise ValueError('knowledge-binding: policy or source-selection change requires owning review')
    return {'status': 'current' if {k: v for k, v in previous.items() if k != 'consumers'} == {k: v for k, v in current.items() if k != 'consumers'} else 'stale-binding',
            'previous': ref, 'current': current, 'authorizes': []}


def check(root):
    """Report binding byte drift even when native verification cannot establish validity.

    A byte observation is not a freshness/safety approval. Update still requires
    complete native verification and never uses this diagnostic as an exemption.
    """
    try:
        return status(root)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {'status': 'blocked', 'reason': str(exc), 'authorizes': [],
                  'native_publication': 'unverified', 'binding_bytes': 'unknown'}
        try:
            ref, previous = _previous(root)
            if previous is None:
                result['binding_bytes'] = 'unbound'
            else:
                raw = path(root, DERIVED_PROJECTION).read_bytes()
                result['binding_bytes'] = ('same-bytes' if digest(raw) == previous['projection_raw_sha256']
                                           else 'changed')
                result['previous'] = ref
                result['observed_projection_raw_sha256'] = digest(raw)
        except (OSError, ValueError, KeyError, TypeError) as binding_exc:
            result['binding_integrity_error'] = str(binding_exc)
        return result


def update(root):
    observed = status(root)
    current = observed['current']
    raw = wire(current) + b'\n'
    relative = 'logs/knowledge-bindings/' + digest(raw)[7:] + '.json'
    # Recheck all native facts immediately before changing the non-authorizing pointer.
    if inspect(root) != current:
        raise ValueError('knowledge-binding: publication changed during update')
    _atomic(path(root, relative, exists=False), raw)
    pointer = {'schema': 'toolchain.knowledge-binding-pointer.v1',
               'record': {'path': relative, 'sha256': digest(raw)},
               'consumers': [], 'authorizes': []}
    _atomic(path(root, POINTER, exists=False), wire(pointer) + b'\n', replace=True)
    return {'status': 'bound', 'record': pointer['record'], 'authorizes': []}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['check', 'update'])
    parser.add_argument('--repository-root', type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        value = check(args.repository_root.resolve()) if args.command == 'check' else update(args.repository_root.resolve())
        print(json.dumps({key: item for key, item in value.items() if key != 'current'}, sort_keys=True))
        return 0 if value['status'] in {'current', 'bound'} else 1 if value['status'] == 'blocked' else 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'status': 'blocked', 'reason': str(exc), 'authorizes': []}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
