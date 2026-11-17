"""ADR-0041: real host transport still passes through native Q2 write guards."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import pytest
TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS.parents[3] / 'scripts/sc'))
import host_session as host
from worker_orchestrator import run_red_author
spec = importlib.util.spec_from_file_location('host_fixture', Path(__file__).with_name('test_ch456_worker_orchestration.py'))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.mark.parametrize('illegal', [False, True])
def test_actual_host_q2_worker_obeys_native_write_set(tmp_path, monkeypatch, illegal):
    plan, semantic, production = fixture._fixture(tmp_path)
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / '.gitignore').write_text('logs/\n')
    directory = tmp_path / 'logs/session'
    host.initialize(tmp_path, directory, 'test-caller')
    monkeypatch.setenv(host.ENV, str(directory))
    results, errors = [], []
    def run():
        try:
            results.append(run_red_author(workspace=tmp_path, plan_dir=plan,
                semantic_plan=semantic, slice_id='S1', backend='host-session', timeout_seconds=10))
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=run)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        requests = []
        while not requests and time.monotonic() < deadline:
            requests = host.pending(directory)
            time.sleep(.01)
        assert requests, errors
        request = host.read(Path(requests[0]['request_path']))
        assert request['mode'] == 'workspace-write'
        target = production if illegal else tmp_path / 'tests/test_subject.py'
        target.write_text('def test_subject():\n    assert 1 == 1\n')
        host.respond(directory, request['request_id'], host.digest(request), 'Authored requested file.')
    finally:
        thread.join(12)
    assert not thread.is_alive()
    if illegal:
        assert errors and 'write-set violation' in str(errors[0])
        assert not results
    else:
        assert not errors
        assert results[0]['status'] == 'worker-changes-valid'
        assert results[0]['changed_paths'] == ['tests/test_subject.py']
        assert results[0]['authorizes'] == []



def test_public_q6_dispatch_forwards_exact_explicit_scope(tmp_path, monkeypatch):
    import stable_runner as native
    semantic = tmp_path / 'plan.json'
    semantic.write_text('{}\n', encoding='utf-8')
    scopes = tmp_path / 'roots.json'
    scopes.write_text('[]\n', encoding='utf-8')
    captured = []
    monkeypatch.setattr(native, 'ROOT', tmp_path)
    monkeypatch.setattr(native, '_semantic_plan', lambda path: semantic)
    def dispatch(**kwargs):
        captured.append(kwargs)
        return {'status': 'fixture-dispatch-only', 'authorizes': []}
    monkeypatch.setattr(native, 'q6_refactor_worker_and_run', dispatch)
    monkeypatch.setattr(sys, 'argv', ['stable_runner.py', '--plan', str(tmp_path), '--slice', 'S1',
        '--action', 'run-refactor', '--run-dir', str(tmp_path / 'run'), '--llm-backend', 'host-session',
        '--snapshot-roots', str(scopes), '--source-commit', 'a' * 40, '--base-commit', 'b' * 40])
    assert native.main() == 0
    assert len(captured) == 1
    assert captured[0]['snapshot_roots'] == []
    assert captured[0]['snapshot_roots_path'] == scopes
    assert captured[0]['source_commit'] == 'a' * 40 and captured[0]['base_commit'] == 'b' * 40
    assert captured[0]['backend'] == 'host-session'


def test_real_scoped_host_q6_keeps_native_successor_and_required_regression(tmp_path, monkeypatch):
    import stable_runner as native
    from runtime_evidence import ROOT_KINDS, load_json
    from test_ch456_q6_regression_gate import _bundle, _prepare
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / '.gitignore').write_text('logs/\nruns/\n__pycache__/\n.pytest_cache/\n*.pyc\n')
    primary = [sys.executable, '-m', 'pytest', 'tests/test_behavior.py', '-q']
    bundle = _bundle([primary])
    semantic, run_root = _prepare(tmp_path, bundle)
    # _prepare creates an unused refactor fixture descriptor. Remove only that
    # new, unexecuted fixture input so the actual native owner must create it.
    (run_root / 'descriptors/refactor.json').unlink()
    context = tmp_path / 'agent-context/S1/agent-context.json'
    context.parent.mkdir(parents=True)
    context.write_text(json.dumps(bundle['agent_contexts'][0]), encoding='utf-8')
    for name in ('requirements.md', 'judge.txt', 'transition.txt'):
        (tmp_path / name).write_text('inert explicit fixture input\n', encoding='utf-8')
    paths = [['src/value.py', 'src/value.txt'], ['semantic-plan-bundle.v1.json'], ['tests/fixture.txt'],
             ['runs/R1/descriptors'], ['tests/test_behavior.py', 'tests/fixture.txt'],
             ['requirements.md'], ['judge.txt'], ['transition.txt']]
    roots = [{'root_kind': kind, 'repository_relative_posix_paths': values,
              'inclusion_reason': 'exact native integration fixture closure'}
             for kind, values in zip(ROOT_KINDS, paths)]
    scopes = tmp_path / 'q6-scope-roots.json'
    scopes.write_text(json.dumps(roots), encoding='utf-8')
    subprocess.run(['git', 'add', '.'], cwd=tmp_path, check=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture green inputs'], cwd=tmp_path, check=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=tmp_path, text=True).strip()
    directory = tmp_path / 'logs/q6-session'
    host.initialize(tmp_path, directory, 'unit-fixture-operator')
    monkeypatch.setenv(host.ENV, str(directory))
    monkeypatch.setattr(native, 'ROOT', tmp_path)
    import worker_orchestrator as worker
    monkeypatch.setattr(worker, 'workspace_snapshot', lambda *a, **kw: (_ for _ in ()).throw(
        AssertionError('Actual scoped host Q6 must not request global discovery')))
    results, errors = [], []
    def execute():
        try:
            results.append(native.q6_refactor_worker_and_run(semantic=semantic, slice_id='S1',
                run_dir=run_root, profile='standard', timeout_seconds=60, backend='host-session',
                snapshot_roots=roots, source_commit=commit, base_commit=commit, snapshot_roots_path=scopes))
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=execute)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        requests = []
        while not requests and not errors and time.monotonic() < deadline:
            requests = host.pending(directory)
            time.sleep(.02)
        assert requests, errors
        request = host.read(Path(requests[0]['request_path']))
        assert request['mode'] == 'workspace-write'
        assert 'q6-scope-roots.json' in request['prompt']
        assert 'canonical-evidence/green/stage-result.v2.json' in request['prompt']
        (tmp_path / 'src/value.py').write_text('from pathlib import Path\ndef current_value():\n'
            " content = Path(__file__).with_suffix('.txt').read_text(encoding='utf-8')\n return content.strip()\n",
            encoding='utf-8')
        host.respond(directory, request['request_id'], host.digest(request),
                     'Refactored the actual fixture value reader without changing its behavior.')
    finally:
        thread.join(120)
    assert not thread.is_alive()
    assert not errors, errors
    assert len(results) == 1 and results[0]['status'] == 'refactor-observed'
    assert results[0]['worker']['snapshot_mode'] == 'declared-runtime-roots-v1'
    assert results[0]['worker']['changed_paths'] == ['src/value.py']
    assert results[0]['worker']['authorizes'] == []
    descriptor = load_json(run_root / 'descriptors/refactor.json')
    assert descriptor['stage'] == 'refactor'
    result = load_json(run_root / 'canonical-evidence/refactor/stage-result.v2.json')
    assert result['predicate_result'] is True and result['verification_outcome'] == 'pass'
    gate = load_json(run_root / 'canonical-evidence/refactor/regression-gate.v1.json')
    assert gate['status'] == 'pass'
