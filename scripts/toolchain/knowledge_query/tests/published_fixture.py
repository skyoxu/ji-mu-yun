"""ADR-0048/0041: private publication fixtures shared by the native suites."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT / 'scripts/python') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts/python'))
from scripts.skill_baseline import _cleanup_io_path
import _knowledge_locator_core as core


_PUBLISHED_FIXTURE_MAIN = '25580d700da91d2702fd234a024a616d55419f90'


def _put(root, relative, payload):
    target = root / relative
    # ADR-0048/0041: retain the logical return value and every original byte.
    physical = _cleanup_io_path(target, force=True)
    physical.parent.mkdir(parents=True, exist_ok=True)
    physical.write_bytes(payload)
    return target


def _git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args],
                                   stderr=subprocess.PIPE, timeout=10).decode().strip()


def _copy_published_fixture(source, destination, **kwargs):
    """Share only the fixture index; Git writers replace it via index.lock."""
    logical_destination = destination
    source = _cleanup_io_path(source, force=True)
    destination = _cleanup_io_path(destination, force=True)
    index = Path(source) / '.git/index'
    def copy_file(src, dst):
        if Path(src) == index and not Path(src).is_symlink():
            try:
                os.link(src, dst)
                return str(dst)
            except OSError:
                pass
        return shutil.copy2(src, dst)
    shutil.copytree(source, destination, copy_function=copy_file, **kwargs)
    return logical_destination


def _prepare_published_main_fixture(root, *, current_controls=False):
    """Build genuine fixture-only data from immutable main, never device state."""
    root = Path(root).resolve()
    if root == ROOT.resolve() or (root / '.git').exists():
        raise ValueError('publication fixture requires a fresh non-repository root')
    import publish_knowledge_catalog as publication
    from _knowledge_catalog_builder import CommittedBlobBatch
    # ADR-0048: this fixture needs one published revision. A shared clone of
    # a shallow source falls back to packing every reachable historic object.
    # Git's standard read-only alternate gives the private ref/index access to
    # the original verified commit without transferring or downloading history.
    root.mkdir(parents=True,exist_ok=True)
    obj=Path(_git(ROOT,'rev-parse','--path-format=absolute','--git-path','objects')).resolve(strict=True)
    subprocess.run(['git','--no-lazy-fetch','-C',str(ROOT),'cat-file','-e',_PUBLISHED_FIXTURE_MAIN+'^{commit}'],
                   capture_output=True,check=True,timeout=15)
    subprocess.run(['git','init','--bare','--quiet',str(root/'.git')],
                   capture_output=True,check=True,timeout=15)
    (root/'.git/objects/info/alternates').write_text(obj.as_posix()+'\n',encoding='utf-8',newline='\n')
    _git(root, 'config', '--local', 'core.bare', 'false')
    _git(root, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    _git(root, 'update-ref', 'refs/heads/main', _PUBLISHED_FIXTURE_MAIN)
    _git(root, 'read-tree', 'refs/heads/main')
    names = {p.as_posix() for p in (*publication.CONTROL_PATHS, *publication.INPUT_PATHS.values())}
    names.update(('AGENTS.md', 'knowledge/planning-query.toml'))
    names.update(_git(root, 'ls-tree', '-r', '--name-only', _PUBLISHED_FIXTURE_MAIN,
                      'knowledge/contracts').splitlines())
    for name, payload in CommittedBlobBatch(ROOT, _PUBLISHED_FIXTURE_MAIN).read_many(sorted(names), timeout=10).items():
        _put(root, name, payload)
    fixture_main = _PUBLISHED_FIXTURE_MAIN
    if current_controls:
        # ADR-0041: only this fresh fixture may bind current native controls.
        # Commit their real bytes before the unchanged main-bound producer runs.
        controls = {relative: (ROOT / relative).read_bytes() for relative in publication.CONTROL_PATHS}
        changed = {relative.as_posix() for relative, payload in controls.items()
                   if (root / relative).read_bytes() != payload}
        for relative, payload in controls.items():
            _put(root, relative, payload)
        _git(root, 'add', '--', *(relative.as_posix() for relative in controls))
        staged = set(_git(root, 'diff', '--cached', '--name-only', _PUBLISHED_FIXTURE_MAIN).splitlines())
        assert staged == changed
        if changed:
            _git(root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'Fixture current publication controls')
            fixture_main = _git(root, 'rev-parse', 'refs/heads/main')
            assert _git(root, 'rev-parse', fixture_main + '^') == _PUBLISHED_FIXTURE_MAIN
            assert set(_git(root, 'diff-tree', '--no-commit-id', '--name-only', '-r',
                            fixture_main).splitlines()) == changed
        else:
            assert _git(root, 'rev-parse', 'refs/heads/main') == _PUBLISHED_FIXTURE_MAIN
        assert _git(root, 'rev-parse', 'HEAD') == fixture_main
        for relative, payload in controls.items():
            committed = subprocess.check_output(['git', '-C', str(root), 'show',
                fixture_main + ':' + relative.as_posix()], timeout=10)
            assert committed == (root / relative).read_bytes() == (ROOT / relative).read_bytes() == payload
    request_path = Path('logs/knowledge-context/publication-requests/pytest-fixture.json')
    # This operator record and generation exist only inside the fresh fixture.
    # Use the real preparer and producer: no private tokens, forged manifests,
    # replaced policy, publication bypass or mutation of the actual repository.
    command = [sys.executable, '-B', str(ROOT / '.agents/skills/maintain-knowledge-base/scripts/prepare_publication_request.py'),
        '--repository-root', str(root), '--request-id', 'pytest-fixture-only',
        '--trigger', 'operator-requested', '--target-plan',
        'execution-plans/2026-07-26-knowledge-locator-workflow-integration',
        '--output', request_path.as_posix(), '--ack-maintainer']
    subprocess.run(command, check=True, capture_output=True, text=True, timeout=20)
    result = publication.run(root, publish=True, repeat=1, publication_request=request_path)
    assert result['status'] == 'published', result
    if current_controls:
        assert result['main_commit'] == fixture_main
    else:
        assert result['main_commit'] == _PUBLISHED_FIXTURE_MAIN
    assert result['evaluation']['failed'] == result['evaluation']['protocol_failed'] == 0
    request = json.loads((root / request_path).read_bytes())
    pointer = json.loads((root / 'knowledge/indexes/current.json').read_bytes())
    manifest_bytes = (root / 'knowledge/indexes/generations' / pointer['generation_id'] / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    assert request['main_commit'] == pointer['main_commit'] == manifest['main_commit'] == fixture_main
    assert result['generation_id'] == pointer['generation_id'] == manifest['generation_id']
    assert result['generation_sha256'] == pointer['generation_sha256'] == 'sha256:' + hashlib.sha256(manifest_bytes).hexdigest()
    assert manifest['publication_request'] == publication._load_publication_request(
        root, request_path, expected_main=fixture_main).summary
    paths = [root / p for p in ('knowledge/catalogs/repository-knowledge-catalog.v2.json',
        'knowledge/policies/consumer-policies.v2.json', 'knowledge/projections/consumer-projections.v1.json')]
    assert core.verify_current_publication(root, catalog_path=paths[0], policy_path=paths[1],
                                           projections_path=paths[2])
    # Preload the genuine committed B bundle before any bounded query. The
    # switch callback must only read fixture bytes, never launch a large Git
    # subprocess inside the adapter's bounded transport scope.
    legacy_name = 'logs/quick-dev-s12-20261025/existing-generation-B-pointer.json'
    legacy_pointer = subprocess.check_output(['git', '-C', str(ROOT), 'show',
        _PUBLISHED_FIXTURE_MAIN + ':' + legacy_name], timeout=10)
    legacy = json.loads(legacy_pointer)
    generation = Path('knowledge/indexes/generations') / legacy['generation_id']
    manifest_bytes = subprocess.check_output(['git', '-C', str(ROOT), 'show',
        _PUBLISHED_FIXTURE_MAIN + ':' + (generation / 'manifest.json').as_posix()], timeout=10)
    manifest = json.loads(manifest_bytes)
    _put(root, 'fixtures/retained-generation-B-pointer.json', legacy_pointer)
    _put(root, generation / 'manifest.json', manifest_bytes)
    for metadata in manifest['artifacts'].values():
        relative = generation / metadata['bundle_path']
        payload = subprocess.check_output(['git', '-C', str(ROOT), 'show',
            _PUBLISHED_FIXTURE_MAIN + ':' + relative.as_posix()], timeout=10)
        assert 'sha256:' + hashlib.sha256(payload).hexdigest() == metadata['sha256']
        _put(root, relative, payload)
    return root


@pytest.fixture(scope='module')
def published_vdd_base(tmp_path_factory, request):
    """Prepare a valid current-policy fixture without reading device publication."""
    patch = pytest.MonkeyPatch()
    patch.setenv('GIT_OPTIONAL_LOCKS', '0')
    request.addfinalizer(patch.undo)
    return _prepare_published_main_fixture(tmp_path_factory.mktemp('published-vdd-base'))


def _switch_fixture_generation(root, paths, *, restrict_vdd):
    """Construct isolated content-bound input, never a production receipt.

    The native projection owner rebuilds membership and the real consumer
    verifies manifest/artifact bindings. No publication approval is invented or
    borrowed and no real repository generation or pointer is modified.
    """
    import _knowledge_catalog_builder as builder
    pointer_path = root / 'knowledge/indexes/current.json'
    old = json.loads(pointer_path.read_text())
    old_root = root / 'knowledge/indexes/generations' / old['generation_id']
    body = json.loads((old_root / 'manifest.json').read_text())
    body.pop('generation_id')
    body.pop('publication_request', None)
    policy = json.loads(paths[1].read_text())
    selected = next(p for p in policy['policies'] if p['consumer'] == ('vdd' if restrict_vdd else 'bootstrap'))
    if restrict_vdd:
        selected['path_prefixes'] = ['docs/']
        selected['exact_paths'] = ['README.md']
    else:
        selected['max_candidates'] = max(1, selected['max_candidates'] - 1)
    catalog = json.loads(paths[0].read_text())
    projection = builder.build_consumer_projections(catalog, policy)
    updates = {'policy': json.dumps(policy, sort_keys=True).encode(),
               'projections': json.dumps(projection, sort_keys=True).encode()}
    payloads = {}
    for name, item in body['artifacts'].items():
        payload = updates.get(name, (old_root / item['bundle_path']).read_bytes())
        payloads[item['bundle_path']] = payload
        item['sha256'] = 'sha256:' + hashlib.sha256(payload).hexdigest()
    generation = hashlib.sha256(builder.canonical_bytes(body)).hexdigest()
    manifest = {**body, 'generation_id': generation}
    generation_root = root / 'knowledge/indexes/generations' / generation
    for relative, payload in payloads.items():
        _put(generation_root, relative, payload)
    manifest_bytes = json.dumps(manifest, sort_keys=True).encode()
    _put(generation_root, 'manifest.json', manifest_bytes)
    paths[1].write_bytes(updates['policy'])
    paths[2].write_bytes(updates['projections'])
    pointer = {**old, 'generation_id': generation,
               'generation_sha256': 'sha256:' + hashlib.sha256(manifest_bytes).hexdigest()}
    pointer_path.write_text(json.dumps(pointer), encoding='utf-8')
    assert core.verify_current_publication(root, catalog_path=paths[0],
        policy_path=paths[1], projections_path=paths[2])
    return policy, projection, pointer
