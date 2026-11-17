"""ADR-0041: explicit, sealed test-contract succession; never a test skip.

This is a single-maintainer traceability gate. Assertion mappings are reviewed
semantic claims, not a mechanical proof of logical equivalence. Mandatory real
execution and all native admission/evidence checks remain independently required.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat

REGISTRY = '.agents/skill-baselines/test-contract-migrations.v1.json'
HISTORY = '.agents/skill-baselines/test-contract-history/'
def subject_name(value):
    return isinstance(value, str) and re.fullmatch(r'[a-z][a-z0-9-]*', value) is not None


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('contract-migration: duplicate JSON key')
        value[key] = item
    return value


def _json(raw):
    return json.loads(raw, object_pairs_hook=_object)


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _path(name):
    if not isinstance(name, str) or not name or any(c in name for c in (chr(92), ':', '*', '?', '[', ']', chr(0))):
        raise ValueError('contract-migration: unsafe path')
    p = PurePosixPath(name)
    if p.is_absolute() or str(p) != name or '..' in p.parts:
        raise ValueError('contract-migration: noncanonical path')
    return name


def _read(root, name):
    root = Path(root).resolve()
    target = root / _path(name)
    for item in (target, *target.parents):
        if item.is_relative_to(root) and (item.is_symlink() or (item.exists() and
                getattr(item.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            raise ValueError('contract-migration: reparse input')
    if not target.resolve().is_relative_to(root) or not target.is_file() or target.stat().st_size > 2 * 1024 * 1024:
        raise ValueError('contract-migration: missing, escaped or oversized input')
    return target.read_bytes().decode('utf-8')


def _registry(text):
    value = _json(text)
    if (not isinstance(value, dict) or set(value) != {'schema', 'version', 'authorizes', 'authority', 'archives', 'entries'}
            or value['schema'] != 'toolchain.test-contract-migrations.v1' or value['authorizes'] != []
            or not isinstance(value['version'], str) or not value['version']
            or not isinstance(value['archives'], list) or not isinstance(value['entries'], list)
            or len(value['entries']) > 256):
        raise ValueError('contract-migration: registry shape')
    authority = value['authority']
    if (not isinstance(authority, dict) or set(authority) != {'path', 'sha256', 'section'}
            or not _path(authority['path']).startswith('docs/adr/ADR-') or not _sha(authority['sha256'])
            or not isinstance(authority['section'], str) or not authority['section'].startswith('### ')):
        raise ValueError('contract-migration: Accepted ADR binding required')
    archives = {}
    for row in value['archives']:
        if (not isinstance(row, dict) or set(row) != {'path', 'source_path', 'sha256'}
                or not _path(row['path']).startswith(HISTORY) or not row['path'].endswith('.py.txt')
                or not _path(row['source_path']).endswith('.py') or not _sha(row['sha256'])
                or row['path'] in archives):
            raise ValueError('contract-migration: archive shape')
        archives[row['path']] = row
    seen = set()
    for entry in value['entries']:
        if (not isinstance(entry, dict) or set(entry) != {'id', 'skills', 'old', 'new', 'rationale',
                'preserved_protections', 'assertion_map'}
                or not isinstance(entry['id'], str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{2,95}', entry['id'])
                or entry['id'] in seen or not isinstance(entry['skills'], list) or not entry['skills']
                or len(set(entry['skills'])) != len(entry['skills']) or not all(subject_name(name) for name in entry['skills'])
                or not isinstance(entry['rationale'], str) or not entry['rationale'].strip()
                or not isinstance(entry['preserved_protections'], list) or not entry['preserved_protections']
                or any(not isinstance(s, str) or not s.strip() for s in entry['preserved_protections'])
                or not isinstance(entry['assertion_map'], list)):
            raise ValueError('contract-migration: entry shape')
        seen.add(entry['id'])
        for role, fields in [('old', {'key', 'semantic_sha256', 'archive'}), ('new', {'key', 'semantic_sha256'})]:
            row = entry[role]
            if (not isinstance(row, dict) or set(row) != fields or not isinstance(row['key'], str)
                    or '::' not in row['key'] or not _sha(row['semantic_sha256'])):
                raise ValueError('contract-migration: case identity')
            _path(row['key'].split('::', 1)[0])
        if entry['old']['archive'] not in archives or entry['old']['semantic_sha256'] == entry['new']['semantic_sha256']:
            raise ValueError('contract-migration: missing archive or unchanged successor')
        if entry['old']['key'].split('::', 1)[0] != archives[entry['old']['archive']]['source_path']:
            raise ValueError('contract-migration: archive source mismatch')
        for mapping in entry['assertion_map']:
            if (not isinstance(mapping, dict) or set(mapping) != {'old_assertion_sha256', 'disposition', 'reason', 'witnesses'}
                    or not _sha(mapping['old_assertion_sha256']) or mapping['disposition'] not in {'preserved', 'superseded'}
                    or not isinstance(mapping['reason'], str) or not mapping['reason'].strip()
                    or not isinstance(mapping['witnesses'], list) or not mapping['witnesses']):
                raise ValueError('contract-migration: assertion mapping shape')
            for witness in mapping['witnesses']:
                if (not isinstance(witness, dict) or set(witness) != {'key', 'semantic_sha256', 'assertions'}
                        or not isinstance(witness['key'], str) or '::' not in witness['key']
                        or not _sha(witness['semantic_sha256']) or not isinstance(witness['assertions'], list)
                        or not witness['assertions'] or any(not _sha(s) for s in witness['assertions'])):
                    raise ValueError('contract-migration: witness identity')
    return value


def _matches(entry, cases):
    current = cases.get(entry['new']['key'], {})
    if current.get('semantic_sha256') != entry['new']['semantic_sha256']:
        return False
    return all(cases.get(w['key'], {}).get('semantic_sha256') == w['semantic_sha256']
               for m in entry['assertion_map'] for w in m['witnesses'])


def build_proof(root, skill, cases, fingerprint_files, inventory_source):
    if REGISTRY not in fingerprint_files:
        return None
    text = _read(root, REGISTRY)
    value = _registry(text)
    if any(fingerprint_files.get(row['path']) != row['sha256'] for row in value['archives']):
        raise ValueError('contract-migration: original archive inventory changed')
    selected = [entry for entry in value['entries'] if skill in entry['skills'] and _matches(entry, cases)]
    if not selected:
        return None
    needed = {entry['old']['archive'] for entry in selected}
    proof = {'schema': 'toolchain.test-contract-migration-proof.v1', 'skill': skill,
             'registry_text': text, 'registry_sha256': digest(text.encode('utf-8')),
             'authority_text': _read(root, value['authority']['path']),
             'archive_texts': {name: _read(root, name) for name in sorted(needed)},
             'entry_ids': [entry['id'] for entry in selected], 'authorizes': []}
    validate_proof(proof, cases, fingerprint_files, inventory_source)
    return proof


def validate_proof(proof, cases, fingerprint_files, inventory_source):
    """Validate sealed historical data without importing or executing archives."""
    if (not isinstance(proof, dict) or set(proof) != {'schema', 'skill', 'registry_text', 'registry_sha256',
            'authority_text', 'archive_texts', 'entry_ids', 'authorizes'}
            or proof['schema'] != 'toolchain.test-contract-migration-proof.v1' or not subject_name(proof['skill'])
            or proof['authorizes'] != [] or not isinstance(proof['archive_texts'], dict)
            or not isinstance(proof['entry_ids'], list) or len(set(proof['entry_ids'])) != len(proof['entry_ids'])
            or not proof['entry_ids']):
        raise ValueError('contract-migration: proof shape')
    if digest(proof['registry_text'].encode('utf-8')) != proof['registry_sha256'] or fingerprint_files.get(REGISTRY) != proof['registry_sha256']:
        raise ValueError('contract-migration: registry not bound by candidate')
    value = _registry(proof['registry_text'])
    authority = value['authority']
    if (digest(proof['authority_text'].encode('utf-8')) != authority['sha256']
            or fingerprint_files.get(authority['path']) != authority['sha256']
            or not re.search(r'^- Status: Accepted\s*$', proof['authority_text'], re.M)
            or proof['authority_text'].splitlines().count(authority['section']) != 1):
        raise ValueError('contract-migration: authority bytes or Accepted section mismatch')
    by_id = {entry['id']: entry for entry in value['entries']}
    if not set(proof['entry_ids']) <= set(by_id):
        raise ValueError('contract-migration: unknown entry')
    selected = [by_id[name] for name in proof['entry_ids']]
    if set(proof['archive_texts']) != {entry['old']['archive'] for entry in selected}:
        raise ValueError('contract-migration: archive closure mismatch')
    archive_specs = {row['path']: row for row in value['archives']}
    inventories = {}
    for name, text in proof['archive_texts'].items():
        spec = archive_specs[name]
        if digest(text.encode('utf-8')) != spec['sha256'] or fingerprint_files.get(name) != spec['sha256']:
            raise ValueError('contract-migration: archive not content-bound')
        inventories[name] = inventory_source(text, spec['source_path'])
    transitions = {}
    for entry in selected:
        if proof['skill'] not in entry['skills'] or not _matches(entry, cases):
            raise ValueError('contract-migration: current mandatory witness changed or missing')
        old = entry['old']
        archived = inventories[old['archive']].get(old['key'])
        if not archived or archived['semantic_sha256'] != old['semantic_sha256']:
            raise ValueError('contract-migration: original test semantic identity mismatch')
        expected = {digest(a.encode('utf-8')) for a in archived['assertions']}
        if not expected:
            raise ValueError('contract-migration: original behavior assertions not recognized')
        mapped = [row['old_assertion_sha256'] for row in entry['assertion_map']]
        if len(set(mapped)) != len(mapped) or set(mapped) != expected:
            raise ValueError('contract-migration: original assertion coverage incomplete')
        for mapping in entry['assertion_map']:
            for witness in mapping['witnesses']:
                actual = {digest(a.encode('utf-8')) for a in cases[witness['key']]['assertions']}
                if not set(witness['assertions']) <= actual:
                    raise ValueError('contract-migration: successor assertion changed or missing')
        if not cases[entry['new']['key']]['assertions']:
            raise ValueError('contract-migration: successor has no behavior assertions')
        key = (old['key'], old['semantic_sha256'])
        if key in transitions:
            raise ValueError('contract-migration: ambiguous predecessor mapping')
        transitions[key] = {'key': entry['new']['key'], 'source_path': old['key'].split('::', 1)[0],
                            'archive_sha256': archive_specs[old['archive']]['sha256']}
    return transitions
