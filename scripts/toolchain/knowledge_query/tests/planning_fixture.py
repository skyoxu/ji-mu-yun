"""ADR-0048: planning fixtures shared by query and reference tests."""

import json
from pathlib import Path
import subprocess

import pytest

from scripts.toolchain.knowledge_query.tests.published_fixture import (
    ROOT, _copy_published_fixture, _put, core,
)
from scripts.toolchain.knowledge_query import adapter

diagnose = adapter.diagnose


def _s7_inputs(published_vdd_base, tmp_path):
    import shutil
    root = tmp_path / 'admission-copy'
    _copy_published_fixture(published_vdd_base, root)
    paths = [root / p for p in (
        'knowledge/catalogs/repository-knowledge-catalog.v2.json',
        'knowledge/policies/consumer-policies.v2.json',
        'knowledge/projections/consumer-projections.v1.json')]
    catalog, policy, projection = [json.loads(p.read_text(encoding='utf-8')) for p in paths]
    request = {'schema_version': 'jimuyun.knowledge-locator-request.v1',
        'request_id': 'S7-admission', 'consumer': 'vdd', 'query': 'AGENTS.md',
        'snapshot': {k: catalog['source_snapshot'][k] for k in ('ref', 'commit')},
        'policy_revision': policy['policy_revision'], 'stage': 'vdd-create',
        'operation': 'create', 'task_id': 'S7', 'scope': ['AGENTS.md'],
        'narrow_overrides': {'max_candidates': 1}}
    return root, paths, catalog, policy, projection, request


def _materialize_planning_sources(source_root, destination, commit, paths):
    # ADR-0044/0048: preserve every byte and the original ten-second read bound.
    # One bounded transport per fixture; no source data is cached across cases.
    names = sorted(paths)
    if not names:
        return
    if (len(commit) != 40 or any(c not in '0123456789abcdef' for c in commit)
            or any(any(c in name for c in '\r\n\0') for name in names)):
        raise ValueError('invalid fixture Git request')
    wire = ''.join(commit+':'+name+'\n' for name in names).encode('utf-8')
    data = subprocess.check_output(['git','-C',str(source_root),'cat-file','--batch'],
                                  input=wire, stderr=subprocess.PIPE, timeout=10)
    offset, objects = 0, []
    for name in names:
        end = data.find(b'\n',offset,offset+512)
        parts = data[offset:end].split(b' ') if end >= 0 else []
        if (len(parts) != 3 or len(parts[0]) != 40
                or any(c not in b'0123456789abcdef' for c in parts[0])
                or parts[1] != b'blob' or not parts[2].isdigit()):
            raise ValueError('invalid fixture Git blob header')
        start = end+1
        stop = start+int(parts[2])
        if stop >= len(data) or data[stop:stop+1] != b'\n':
            raise ValueError('truncated fixture Git blob')
        objects.append((name,data[start:stop]))
        offset = stop+1
    if offset != len(data):
        raise ValueError('unexpected fixture Git output')
    for name, raw in objects:
        _put(destination,name,raw)


@pytest.fixture
def published_planning(published_vdd_base, tmp_path):
    root, paths, catalog, policy, _, envelope = _s7_inputs(published_vdd_base, tmp_path)
    pointer = json.loads((root/'knowledge/indexes/current.json').read_text(encoding='utf-8'))
    generation = Path('knowledge/indexes/generations') / pointer['generation_id']
    manifest = json.loads((root/generation/'manifest.json').read_text(encoding='utf-8'))
    # Keep real frozen layer originals for the switch/data-attribution check.
    for metadata in manifest['artifacts'].values():
        relative = generation / metadata['bundle_path']
        _put(root, relative, (published_vdd_base/relative).read_bytes())
    vdd = next(p for p in policy['policies'] if p['consumer']=='vdd')
    needed = {'AGENTS.md', 'README.md'}
    for query in ('AGENTS.md', 'repository knowledge authority'):
        rows = core.locate({'consumer':'vdd', 'query':query}, catalog, policy=vdd,
            max_candidates=20, eligible_module_ids=core._projection_for(envelope,catalog,policy,
                json.loads(paths[2].read_text(encoding='utf-8'))))['candidates']
        needed.update(r['path'] for r in rows)
    _materialize_planning_sources(ROOT, root, pointer['main_commit'], needed)
    (root/'execution-plans/example').mkdir(parents=True, exist_ok=True)
    (root/'knowledge/planning-query.toml').unlink()
    request = {k:v for k,v in envelope.items() if k in {
        'schema_version','request_id','consumer','query','snapshot','policy_revision','stage'}}
    assert request['consumer']=='vdd' and request['stage']=='vdd-create'
    return root, paths, request


def _planning_operation(fixture, **options):
    __tracebackhide__ = True  # Presentation only; collector retains every exception and case.
    root, paths, base = fixture
    request = {**base, 'operation': 'create', 'task_id': 'bounded-planning',
               'scope': ['AGENTS.md'], 'relevant_inputs': {}, 'narrow_overrides': {'max_candidates':1}, **options}
    return diagnose(request, root, *paths)


def _s7_write_config(fixture, suffix='', **settings):
    __tracebackhide__ = True  # Presentation only; collector retains every exception and case.
    root, _, _ = fixture
    settings = {'enabled': True, 'stages': ['prd', 'spec', 'architecture', 'vdd-create', 'vdd-repair'],
                'max_candidates': 12, 'max_output_bytes': 65536, 'max_calls': 3,
                'timeout_seconds': 30, **settings}
    path = root / 'knowledge/planning-query.toml'
    path.write_text('[query]\n' + '\n'.join(f'{k} = {json.dumps(v)}' for k, v in settings.items()) + '\n' + suffix,
                    encoding='utf-8')
    return path
