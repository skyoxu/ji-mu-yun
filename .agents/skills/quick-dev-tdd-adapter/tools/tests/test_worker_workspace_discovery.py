"""ADR-0041: worker snapshots bind the selected workspace, never its ancestor."""
from pathlib import Path
import subprocess
import sys
import pytest
ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / '.agents/skills/quick-dev-tdd-adapter/tools'))
from worker_orchestrator import workspace_snapshot, changed_paths, _validate_delta

def init(root):
    root.mkdir(exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(root)], check=True)

def test_nested_workspace_does_not_inherit_parent_git_ignore(tmp_path):
    outer = tmp_path / 'outer'
    init(outer)
    (outer / '.gitignore').write_text('ignored/\n')
    root = outer / 'ignored' / 'task'
    root.mkdir(parents=True)
    source = root / 'subject.py'
    source.write_text('VALUE = 0\n')
    before = workspace_snapshot(root)
    assert before.get('subject.py') is not None
    source.write_text('VALUE = 1\n')
    delta = changed_paths(before, workspace_snapshot(root))
    assert delta == ['subject.py']
    with pytest.raises(ValueError, match='write-set violation'):
        _validate_delta(delta, allowed=['tests'], forbidden=['subject.py'], label='red-author')

def test_real_workspace_git_inventory_keeps_its_own_ignore_policy(tmp_path):
    init(tmp_path)
    (tmp_path / '.gitignore').write_text('ignored.py\n')
    (tmp_path / 'subject.py').write_text('VALUE = 0\n')
    (tmp_path / 'ignored.py').write_text('private test fixture, not an input\n')
    snapshot = workspace_snapshot(tmp_path)
    assert 'subject.py' in snapshot
    assert 'ignored.py' not in snapshot



def _snapshot_scope_fixture(root):
    import runtime_evidence as evidence
    init(root)
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=Fixture',
                    '-c', 'user.email=fixture@example.invalid', 'commit',
                    '--allow-empty', '-qm', 'fixture'], check=True)
    commit = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    paths = ['src', 'plan.json', 'contract.json', 'descriptor.json',
             'fixture.json', 'source.json', 'validator.json', 'transition.json']
    (root / 'src').mkdir()
    (root / 'src/a [literal] λ.py').write_text('VALUE = 1\n', encoding='utf-8')
    for path in paths[1:]:
        (root / path).write_text('{}\n', encoding='utf-8')
    # This is this test's new inert directory, never an existing denied object.
    (root / '.pytest_cache').mkdir()
    (root / '.pytest_cache/unrelated.txt').write_text('outside declared roots\n')
    roots = [{'root_kind': kind, 'repository_relative_posix_path': path,
              'inclusion_reason': 'exact fixture runtime input'}
             for kind, path in zip(evidence.ROOT_KINDS, paths)]
    return evidence, commit, roots, paths


def test_current_snapshot_bounds_untracked_discovery_before_git_runs(tmp_path, monkeypatch):
    evidence, commit, roots, paths = _snapshot_scope_fixture(tmp_path)
    original = subprocess.run
    observed = []

    def guarded(argv, *args, **kwargs):
        if 'ls-files' in argv and '--others' in argv:
            # The old implementation fails here without launching global Git.
            assert '--' in argv, 'Untracked discovery must be scoped before execution'
            assert '--literal-pathspecs' in argv
            assert '-z' in argv
            selected = argv[argv.index('--') + 1:]
            assert selected and set(selected) <= set(paths)
            observed.extend(selected)
        return original(argv, *args, **kwargs)

    monkeypatch.setattr(evidence.subprocess, 'run', guarded)
    snapshot = evidence.current_snapshot(tmp_path, roots, source_commit=commit)
    additions = {item['path'] for item in snapshot['git_delta']['additions']}
    assert set(observed) == set(paths)
    assert 'src/a [literal] λ.py' in additions
    assert '.pytest_cache/unrelated.txt' not in additions
    assert len(additions) == len(paths)


def test_current_snapshot_literal_file_root_is_not_a_git_pattern(tmp_path, monkeypatch):
    evidence, commit, roots, _ = _snapshot_scope_fixture(tmp_path)
    selected = 'src/a [literal] λ.py'
    roots[0]['repository_relative_posix_path'] = selected
    (tmp_path / 'src/a l λ.py').write_text('outside exact file scope\n', encoding='utf-8')
    original = subprocess.run

    def guarded(argv, *args, **kwargs):
        if 'ls-files' in argv and '--others' in argv:
            assert '--' in argv, 'No unscoped fallback is allowed'
            assert '--literal-pathspecs' in argv
        return original(argv, *args, **kwargs)

    monkeypatch.setattr(evidence.subprocess, 'run', guarded)
    snapshot = evidence.current_snapshot(tmp_path, roots, source_commit=commit)
    additions = {item['path'] for item in snapshot['git_delta']['additions']}
    assert selected in additions
    assert 'src/a l λ.py' not in additions



@pytest.mark.parametrize('failure', ['nonzero', 'warning', 'partial', 'outside'])
def test_scoped_untracked_snapshot_refuses_incomplete_git_results(tmp_path, monkeypatch, failure):
    import runtime_evidence as evidence
    outputs = {'nonzero': (1, b'', b''), 'warning': (0, b'src/file.py\0', b'warning'),
               'partial': (0, b'src/file.py', b''), 'outside': (0, b'outside.py\0', b'')}
    code, stdout, stderr = outputs[failure]
    calls = []
    def answer(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, code, stdout, stderr)
    monkeypatch.setattr(evidence.subprocess, 'run', answer)
    with pytest.raises(ValueError, match='untracked git delta'):
        evidence._scoped_untracked_paths(tmp_path, ['src'])
    assert len(calls) == 1
    assert calls[0][calls[0].index('--') + 1:] == ['src']


def test_scoped_untracked_snapshot_batches_exact_roots_without_global_fallback(tmp_path, monkeypatch):
    import runtime_evidence as evidence
    prefixes = ['src/' + str(index) + '-' + 'x' * 180 for index in range(120)]
    observed = []
    def answer(argv, **kwargs):
        selected = argv[argv.index('--') + 1:]
        assert selected
        assert len(subprocess.list2cmdline(argv).encode('utf-16-le')) // 2 <= 8192
        assert kwargs['timeout'] == 30
        observed.append(selected)
        output = b''.join((path + '/file.py').encode('utf-8') + b'\0' for path in selected)
        return subprocess.CompletedProcess(argv, 0, output, b'')
    monkeypatch.setattr(evidence.subprocess, 'run', answer)
    actual = evidence._scoped_untracked_paths(tmp_path, prefixes + prefixes[:3])
    assert len(observed) > 1
    assert sorted(path for batch in observed for path in batch) == sorted(prefixes)
    assert actual == sorted(path + '/file.py' for path in prefixes)


@pytest.mark.parametrize('prefixes', [[], ['x' * 9000], ['../outside']])
def test_scoped_untracked_snapshot_refuses_unsafe_or_unbounded_roots_before_git(tmp_path, monkeypatch, prefixes):
    import runtime_evidence as evidence
    def forbidden(*args, **kwargs):
        raise AssertionError('Invalid roots must not launch Git')
    monkeypatch.setattr(evidence.subprocess, 'run', forbidden)
    with pytest.raises(ValueError):
        evidence._scoped_untracked_paths(tmp_path, prefixes)



def _shared_inventory_scope_fixture(root, monkeypatch, *, log_name='logs', cache_name='.pytest_cache'):
    import shared_execution as shared
    init(root)
    values = {'.gitignore': 'ignored/\n', 'src/entry.py': 'VALUE = 1\n',
              'src/nested/helper.dat': 'untracked input\n', 'src/logs/kept.txt': 'nested logs are inputs\n',
              'tests/test_one.py': 'def test_value():\n    assert True\n',
              'ignored/kept.dat': 'ignored is still a dependency\n',
              log_name + '/declared.txt': 'explicit dependency\n', log_name + '/automatic.txt': 'log noise\n',
              cache_name + '/inert.txt': 'cache noise\n', 'src/__pycache__/noise.txt': 'cache noise\n',
              '.venv/noise.txt': 'environment noise\n', 'execution-plans/noise.txt': 'plan noise\n'}
    for relative, value in values.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value, encoding='utf-8')
    subprocess.run(['git', '-C', str(root), 'add', '--', 'src/entry.py', 'tests/test_one.py'], check=True)
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=Fixture',
                    '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
    (root / 'src/entry.py').unlink()
    monkeypatch.setattr(shared, 'environment_identity', lambda: {'fixture': 'no external runtime inventory'})
    bundle = {'slices': [{'production_owners': ['src/entry.py'], 'allowed_write_paths': [],
                          'execution_snapshot_paths': []}]}
    desc = {'argv': [sys.executable, '-m', 'pytest', 'tests/test_one.py', '-q'], 'cwd': '.',
            'target_refs': ['tests/test_one.py'], 'fixture_refs': [log_name + '/declared.txt']}
    return shared, bundle, desc


def test_shared_inventory_prunes_existing_exclusions_before_untracked_git(tmp_path, monkeypatch):
    shared, bundle, desc = _shared_inventory_scope_fixture(tmp_path, monkeypatch)
    original = subprocess.run
    observed = []
    def guarded(argv, *args, **kwargs):
        if 'ls-files' in argv and '--others' in argv:
            assert '--' in argv, 'Automatic inventory must select nonexcluded roots before traversal'
            assert '--literal-pathspecs' in argv
            selected = argv[argv.index('--') + 1:]
            assert selected and not {'logs', 'execution-plans', '.venv', '.pytest_cache', '.git'} & set(selected)
            for name in ('__pycache__', '.pytest_cache', '.venv', 'venv'):
                assert '--exclude=' + name + '/' in argv
            observed.extend(selected)
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(shared.subprocess, 'run', guarded)
    manifest = shared.input_manifest(tmp_path, bundle, desc)
    assert observed
    assert set(manifest['files']) == {'.gitignore', 'src/entry.py', 'src/nested/helper.dat',
        'src/logs/kept.txt', 'tests/test_one.py', 'ignored/kept.dat', 'logs/declared.txt'}
    assert manifest['files']['src/entry.py'] is None
    assert manifest['files']['logs/declared.txt']['sha256']
    assert manifest['files']['ignored/kept.dat']['sha256']


def test_shared_inventory_keeps_case_distinct_paths_and_ignored_inputs(tmp_path, monkeypatch):
    shared, bundle, desc = _shared_inventory_scope_fixture(tmp_path, monkeypatch,
        log_name='Logs', cache_name='.Pytest_cache')
    original = subprocess.run
    def guarded(argv, *args, **kwargs):
        if 'ls-files' in argv and '--others' in argv:
            assert '--' in argv, 'No whole-worktree fallback'
            assert 'core.ignoreCase=false' in argv
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(shared.subprocess, 'run', guarded)
    files = shared.input_manifest(tmp_path, bundle, desc)['files']
    assert 'Logs/automatic.txt' in files
    assert '.Pytest_cache/inert.txt' in files
    assert 'ignored/kept.dat' in files
    assert 'src/logs/kept.txt' in files
    assert 'src/__pycache__/noise.txt' not in files



def _scoped_q6_worker_fixture(root, monkeypatch, *, mutation='production'):
    evidence, commit, roots, _ = _snapshot_scope_fixture(root)
    import worker_orchestrator as worker
    source = 'src/a [literal] λ.py'
    scope = {'schema': 'quick-dev.worker-snapshot-scope.v1', 'roots': roots,
             'source_commit': commit, 'base_commit': commit,
             'required_readonly_paths': ['plan.json', 'descriptor.json']}
    payload = {'slice': {'production_owners': [source]}, 'worker_snapshot_scope': scope}
    calls = []
    def forbidden_global(*args, **kwargs):
        raise AssertionError('Explicit host-session scope must not request whole-workspace snapshot')
    def transport(**kwargs):
        calls.append(kwargs)
        path = {'production': source, 'fixture': 'fixture.json', 'authority': 'plan.json'}[mutation]
        with (root / path).open('a', encoding='utf-8') as stream:
            stream.write('\n# fixture mutation\n')
        kwargs['output_last_message'].write_text('Fixture caller completed its actual task.', encoding='utf-8')
        return 0, 'fixture host-session response', ['host-session', 'fixture-request']
    original = subprocess.run
    def scoped_git(argv, *args, **kwargs):
        if 'ls-files' in argv and ('--others' in argv or '-co' in argv):
            assert '--' in argv and '--literal-pathspecs' in argv
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(worker, 'workspace_snapshot', forbidden_global)
    monkeypatch.setattr(worker, 'inspect_llm_backend', lambda backend: {'available': True})
    monkeypatch.setattr(worker, 'run_llm_exec', transport)
    monkeypatch.setattr(evidence.subprocess, 'run', scoped_git)
    return worker, scope, payload, source, calls


def test_explicit_host_q6_scope_uses_native_bounded_snapshot_and_current_caller(tmp_path, monkeypatch):
    worker, scope, payload, source, calls = _scoped_q6_worker_fixture(tmp_path, monkeypatch)
    result = worker._invoke(root=tmp_path, stage='refactor', payload=payload, allowed=[source],
        forbidden=['fixture.json'], timeout_seconds=1800, backend='host-session', worker_mutator=None)
    assert result['status'] == 'worker-changes-valid'
    assert result['changed_paths'] == [source]
    assert result['snapshot_mode'] == 'declared-runtime-roots-v1'
    assert result['snapshot_scope_sha256'] == worker.sha256_value(scope)
    assert result['authorizes_evidence'] is False and result['authorizes'] == []
    assert len(calls) == 1 and calls[0]['codex_configs'] == []
    assert calls[0]['backend'] == 'host-session'


@pytest.mark.parametrize('mutation', ['fixture', 'authority'])
def test_explicit_host_q6_scope_rejects_frozen_test_or_authority_mutation(tmp_path, monkeypatch, mutation):
    worker, _, payload, source, calls = _scoped_q6_worker_fixture(tmp_path, monkeypatch, mutation=mutation)
    with pytest.raises(ValueError, match='write-set violation'):
        worker._invoke(root=tmp_path, stage='refactor', payload=payload, allowed=[source],
            forbidden=['fixture.json'], timeout_seconds=1800, backend='host-session', worker_mutator=None)
    assert len(calls) == 1


@pytest.mark.parametrize('defect', ['missing-root', 'uncovered-write', 'external-backend', 'injected-worker'])
def test_explicit_host_q6_scope_fails_before_transport_for_incomplete_or_wrong_mode(tmp_path, monkeypatch, defect):
    worker, scope, payload, source, calls = _scoped_q6_worker_fixture(tmp_path, monkeypatch)
    allowed = [source]
    backend = 'host-session'
    mutator = None
    if defect == 'missing-root':
        scope['roots'] = scope['roots'][:-1]
    elif defect == 'uncovered-write':
        allowed.append('uncovered/new.py')
    elif defect == 'external-backend':
        backend = 'codex-cli'
    else:
        mutator = lambda *args: (_ for _ in ()).throw(AssertionError('No injected worker may run'))
    with pytest.raises(ValueError, match='worker snapshot scope'):
        worker._invoke(root=tmp_path, stage='refactor', payload=payload, allowed=allowed,
            forbidden=['fixture.json'], timeout_seconds=1800, backend=backend, worker_mutator=mutator)
    assert calls == []



def test_executor_noise_probe_never_requests_unbounded_untracked_status(tmp_path, monkeypatch):
    _shared_inventory_scope_fixture(tmp_path, monkeypatch)
    import process_executor_v2 as executor
    original = subprocess.run
    def guarded(argv, *args, **kwargs):
        if 'status' in argv:
            assert '--' in argv and '--untracked-files=no' in argv, 'No global untracked status probe'
        if 'ls-files' in argv and '--others' in argv:
            assert '--' in argv and '--literal-pathspecs' in argv
            assert set(argv[argv.index('--') + 1:]).isdisjoint(
                {'logs', 'execution-plans', '.pytest_cache', '.venv', '.git'})
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(executor.subprocess, 'run', guarded)
    paths = executor._status_paths(tmp_path)
    assert paths == {'.gitignore', 'src/entry.py', 'src/nested/helper.dat', 'src/logs/kept.txt'}
    assert 'ignored/kept.dat' not in paths


def test_executor_noise_probe_keeps_new_source_directories_and_tracked_mutations(tmp_path, monkeypatch):
    _shared_inventory_scope_fixture(tmp_path, monkeypatch)
    import process_executor_v2 as executor
    original = subprocess.run
    def guarded(argv, *args, **kwargs):
        if 'status' in argv:
            assert '--' in argv and '--untracked-files=no' in argv, 'No broad fallback'
        if 'ls-files' in argv and '--others' in argv:
            assert '--' in argv and '--literal-pathspecs' in argv
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(executor.subprocess, 'run', guarded)
    before = executor._status_paths(tmp_path)
    fresh = tmp_path / 'new-source/value.py'
    fresh.parent.mkdir()
    fresh.write_text('VALUE = 3\n', encoding='utf-8')
    with (tmp_path / 'tests/test_one.py').open('a') as stream:
        stream.write('\n# changed tracked test input\n')
    after = executor._status_paths(tmp_path)
    assert after - before == {'new-source/value.py', 'tests/test_one.py'}
    assert 'src/entry.py' in after
