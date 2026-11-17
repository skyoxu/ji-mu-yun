"""ADR-0041: exercise the real caller-session transport without a fake CLI."""
import json
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import host_session as host
import _llm_backend as backend


class HostSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / 'logs/session'
        host.initialize(self.root, self.directory, 'test-caller')
        self.env = patch.dict(os.environ, {host.ENV: str(self.directory)})
        self.env.start()
        os.environ.pop(host.TIMEOUT_ENV, None)
        self.addCleanup(self.env.stop)

    def start(self, mode='read-only', timeout=5):
        self.result = []
        self.output = self.root / 'output.txt'
        thread = threading.Thread(target=lambda: self.result.append(backend.run_llm_exec(
            backend='host-session', root=self.root, prompt='Real test request',
            output_last_message=self.output, timeout_sec=timeout, codex_sandbox=mode)))
        thread.start()
        self.addCleanup(thread.join, 6)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            requests = host.pending(self.directory)
            if requests:
                self.request = host.read(Path(requests[0]['request_path']))
                self.call = Path(requests[0]['request_path']).parent
                return thread
            time.sleep(.01)
        self.fail('transport did not publish request')

    def answer(self, text='{"answer": 1}'):
        return host.respond(self.directory, self.request['request_id'], host.digest(self.request), text)

    def test_actual_read_only_exchange_and_one_shot_binding(self):
        thread = self.start()
        self.assertEqual('read-only', self.request['mode'])
        self.answer()
        thread.join(3)
        self.assertEqual(0, self.result[0][0])
        self.assertEqual({'answer': 1}, json.loads(self.output.read_text()))
        self.assertEqual([], host.read(self.call / 'result.json')['authorizes'])
        with self.assertRaises(ValueError):
            self.answer()

    def test_workspace_write_returns_only_after_caller_edits(self):
        thread = self.start('workspace-write')
        target = self.root / 'production.py'
        target.write_text('value = 1\n')
        self.answer('Edited declared production path; native guards must validate.')
        thread.join(3)
        self.assertEqual(0, self.result[0][0])
        self.assertEqual('workspace-write', self.request['mode'])
        self.assertEqual('value = 1\n', target.read_text())

    def test_wrong_hash_is_rejected_without_consuming_request(self):
        thread = self.start()
        with self.assertRaises(ValueError):
            host.respond(self.directory, self.request['request_id'], 'wrong', 'answer')
        self.assertFalse((self.call / 'response.json').exists())
        self.answer()
        thread.join(3)
        self.assertEqual(0, self.result[0][0])

    def test_tampered_response_does_not_write_native_output(self):
        thread = self.start()
        host.create(self.call / 'response.json', {'output_text': 'pass', 'authorizes': ['plan-ready']})
        thread.join(3)
        self.assertEqual(2, self.result[0][0])
        self.assertFalse(self.output.exists())

    def test_cancel_and_late_response_rejected(self):
        thread = self.start()
        host.create(self.call / 'cancel.json', {'authorizes': []})
        thread.join(3)
        self.assertEqual(130, self.result[0][0])
        with self.assertRaises(ValueError):
            self.answer()
        self.assertFalse(self.output.exists())

    def test_timeout_preserves_request_and_has_no_output(self):
        thread = self.start(timeout=.2)
        thread.join(3)
        self.assertEqual(124, self.result[0][0])
        self.assertTrue((self.call / 'request.json').exists())
        with self.assertRaises(ValueError):
            self.answer()
        self.assertFalse(self.output.exists())

    def test_default_budget_is_native_and_explicit_budget_is_recorded(self):
        with patch.dict(os.environ, {host.TIMEOUT_ENV: '2'}):
            thread = self.start(timeout=.2)
            self.assertEqual(.2, self.request['native_timeout_seconds'])
            self.assertEqual(2, self.request['effective_timeout_seconds'])
            self.assertEqual('explicit-host-override', self.request['timeout_source'])
            # The caller opted into a longer budget before this request began.
            time.sleep(.25)
            self.answer()
            thread.join(3)
            self.assertEqual(0, self.result[0][0])

    def test_absent_override_never_extends_the_native_budget(self):
        thread = self.start(timeout=.2)
        self.assertEqual(.2, self.request['effective_timeout_seconds'])
        self.assertEqual('native-worker', self.request['timeout_source'])
        thread.join(3)
        self.assertEqual(124, self.result[0][0])

    def test_explicit_budget_can_shorten_but_cannot_be_unbounded(self):
        self.assertEqual(1, host.timeout_budget(600, '1'))
        self.assertEqual(host.MAX_TIMEOUT_SECONDS, host.timeout_budget(180, str(host.MAX_TIMEOUT_SECONDS)))
        for value in ('0', '-1', '3601', '1.5', 'nan', 'inf', '', ' 5', True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                host.timeout_budget(180, value)
        for value in (0, -1, float('nan'), float('inf'), True):
            with self.subTest(native=value), self.assertRaises(ValueError):
                host.timeout_budget(value)
        with patch.dict(os.environ, {host.TIMEOUT_ENV: '3601'}):
            code, _, _ = backend.run_llm_exec(
                backend='host-session', root=self.root, prompt='must not launch',
                output_last_message=self.root / 'unused', timeout_sec=180)
        self.assertEqual(2, code)
        self.assertEqual([], host.pending(self.directory))

    def test_wrapper_requires_explicit_budget_and_retains_native_exit(self):
        specification = importlib.util.spec_from_file_location(
            'host_wrapper_under_test', Path(__file__).resolve().parents[2] / 'workflow_host.py')
        wrapper = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(wrapper)
        for options, expected in (([], None), (['--host-timeout-seconds', '900'], '900')):
            argv = ['workflow_host.py', '--session', str(self.directory), *options, 'vdd', '--', '--help']
            with patch.object(wrapper, 'ROOT', self.root), patch.object(sys, 'argv', argv), \
                    patch.dict(os.environ, {host.TIMEOUT_ENV: '3600'}), \
                    patch.object(wrapper.subprocess, 'call', return_value=7) as launch:
                self.assertEqual(7, wrapper.main())
            self.assertEqual(expected, launch.call_args.kwargs['env'].get(host.TIMEOUT_ENV))
            self.assertFalse(launch.call_args.kwargs['shell'])
            self.assertEqual('host-session', launch.call_args.kwargs['env']['SC_LLM_BACKEND'])

    def test_repository_and_log_containment_fail_closed(self):
        with self.assertRaises(ValueError):
            host.session(self.directory, self.root / 'other')
        with self.assertRaises(ValueError):
            host.initialize(self.root, self.root / 'production', 'test')
        with self.assertRaises(ValueError):
            host.respond(self.directory, '../outside', 'hash', 'text')

    def test_backend_default_and_missing_configuration(self):
        with patch.dict(os.environ, {'SC_LLM_BACKEND': ''}):
            self.assertEqual('codex-cli', backend.resolve_llm_backend(None))
        self.assertTrue(backend.inspect_llm_backend('host-session')['available'])
        with patch.dict(os.environ, {host.ENV: str(self.root / 'missing')}):
            self.assertFalse(backend.inspect_llm_backend('host-session')['available'])


if __name__ == '__main__':
    unittest.main()



import pytest


@pytest.mark.parametrize('form', ['external', 'equals', 'abbreviated', 'duplicate'])
def test_candidate_host_q6_scope_path_cannot_escape_or_ambiguous_parse(tmp_path, form):
    from skill_baseline import fixture_command
    root = tmp_path / 'repository'
    scratch = root / 'logs/unit/scratch'
    plan = scratch / 'plan'
    plan.mkdir(parents=True)
    (plan / 'semantic-plan-bundle.v1.json').write_text('{}\n', encoding='utf-8')
    local = scratch / 'roots.json'
    local.write_text('[]\n', encoding='utf-8')
    base = ['--plan', str(plan), '--action', 'run-refactor', '--llm-backend', 'host-session']
    variants = {'external': ['--snapshot-roots', str(root / 'unapproved-roots.json')],
                'equals': ['--snapshot-roots=' + str(local)],
                'abbreviated': ['--snapshot-r', str(local)],
                'duplicate': ['--snapshot-roots', str(local), '--snapshot-roots', str(local)]}
    assert fixture_command(root, scratch, 'quick-dev', [*base, '--snapshot-roots', str(local)])
    assert not fixture_command(root, scratch, 'quick-dev', [*base, *variants[form]])
    assert not (root / 'unapproved-roots.json').exists()



def _native_budget_fixture(path):
    import skill_baseline as baseline
    root = path / 'repo'
    root.mkdir()
    # ADR-0041: exercise real bank association with a complete private policy.
    # These budget-boundary tests must stop before the declared test executes.
    owned = '.agents/skills/budget-fixture'
    skill = root / owned
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('# Budget fixture\n', encoding='utf-8')
    target = root / 'tests/test_sample.py'
    target.parent.mkdir()
    target.write_text("raise AssertionError('Budget fixture target must not execute')\n", encoding='utf-8')
    baseline.atomic(root / baseline.POLICY, {
        'schema': baseline.catalog.POLICY_V1,
        'skills': {'budget-fixture': {'owned_root': owned, 'roots': [owned],
            'suites': ['tests/test_sample.py'], 'entry': 'tests/test_sample.py'}},
    })
    ledger = root / 'logs/workflow-unit-budgets/skill-baseline/owned-key.json'
    baseline.atomic(ledger, {'spent': 7.5, 'failures': 1})
    return baseline, root, ledger


def test_native_module_persists_budget_reservation_before_child_start(tmp_path, monkeypatch):
    import pytest
    baseline, root, ledger = _native_budget_fixture(tmp_path)
    observed = []
    class SimulatedHardStop(BaseException):
        pass
    def stop_before_child(*args, **kwargs):
        observed.append(baseline.read_json(ledger))
        raise SimulatedHardStop()
    monkeypatch.setattr(baseline.subprocess, 'Popen', stop_before_child)
    out = root / 'logs/unit'
    with pytest.raises(SimulatedHardStop):
        baseline.run_unit(root, 'tests/test_sample.py', out, '', 'owned-key')
    state = observed[0]
    assert state['spent'] == 7.5 and state['failures'] == 1
    assert state['active_attempt']['out'] == 'logs/unit'
    assert state['active_attempt']['reserved_seconds'] == 1792.5
    assert state['active_attempt']['nonce'] == baseline.read_json(out / 'request.json')['nonce']
    assert baseline.read_json(ledger) == state


def test_native_module_refuses_unsettled_attempt_before_output_or_spawn(tmp_path, monkeypatch):
    import pytest
    baseline, root, ledger = _native_budget_fixture(tmp_path)
    state = baseline.read_json(ledger)
    state['active_attempt'] = {'schema': 'toolchain.skill-unit-reservation.v1', 'out': 'logs/interrupted',
                              'nonce': 'f' * 48, 'reserved_seconds': 1792.5}
    baseline.atomic(ledger, state, replace=True)
    old = ledger.read_bytes()
    def forbidden(*args, **kwargs):
        raise AssertionError('unsettled unit launched a process')
    monkeypatch.setattr(baseline.subprocess, 'Popen', forbidden)
    out = root / 'logs/retry'
    with pytest.raises(ValueError, match='unsettled-regression-unit'):
        baseline.run_unit(root, 'tests/test_sample.py', out, '', 'owned-key')
    assert not out.exists()
    assert ledger.read_bytes() == old


def test_native_failed_module_settles_measured_cost_and_keeps_start_record(tmp_path):
    import pytest
    baseline, root, ledger = _native_budget_fixture(tmp_path)
    script = root / 'scripts/skill_baseline.py'
    script.parent.mkdir()
    script.write_text('raise SystemExit(1)\n', encoding='utf-8')
    out = root / 'logs/failed'
    with pytest.raises(ValueError, match='regression-failed'):
        baseline.run_unit(root, 'tests/test_sample.py', out, '', 'owned-key')
    state = baseline.read_json(ledger)
    assert state['failures'] == 2 and state['spent'] > 7.5
    assert 'active_attempt' not in state
    start = baseline.read_json(out / 'budget-start.json')
    assert start['prior'] == {'spent': 7.5, 'failures': 1}
    assert start['active_attempt']['reserved_seconds'] == 1792.5
    assert baseline.read_json(out / 'exit.json')['exit_code'] == 1



def test_native_collector_selects_current_python_without_parent_path_mutation(tmp_path, monkeypatch):
    # ADR-0041: one selected Python/pytest environment for the whole candidate.
    import shutil
    import pytest
    baseline, root, ledger = _native_budget_fixture(tmp_path)
    unrelated = str(tmp_path / 'unrelated-tools')
    monkeypatch.setenv('PATH', unrelated)
    captured = []
    class StopBeforeSpawn(BaseException):
        pass
    def observe_spawn(*args, **kwargs):
        captured.append(kwargs['env'])
        raise StopBeforeSpawn()
    monkeypatch.setattr(baseline.subprocess, 'Popen', observe_spawn)
    with pytest.raises(StopBeforeSpawn):
        baseline.run_unit(root, 'tests/test_sample.py', root / 'logs/unit', '', 'owned-key')
    child = captured[0]
    assert Path(child['PATH'].split(os.pathsep)[0]).resolve() == Path(sys.executable).parent.resolve()
    resolved = shutil.which(Path(sys.executable).name, path=child['PATH'])
    assert resolved is not None and Path(resolved).resolve() == Path(sys.executable).resolve()
    assert os.environ['PATH'] == unrelated
    assert baseline.read_json(ledger)['active_attempt']['reserved_seconds'] == 1792.5


import subprocess


def test_public_q2_dispatch_forwards_exact_explicit_scope(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / '.agents/skills/quick-dev-tdd-adapter/tools'))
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
    monkeypatch.setattr(native, 'q2_author_red', dispatch)
    monkeypatch.setattr(sys, 'argv', ['stable_runner.py', '--plan', str(tmp_path), '--slice', 'S1',
        '--action', 'author-red', '--run-dir', str(tmp_path / 'run'), '--llm-backend', 'host-session',
        '--snapshot-roots', str(scopes), '--source-commit', 'a' * 40, '--base-commit', 'b' * 40])
    assert native.main() == 0
    assert len(captured) == 1
    assert captured[0]['snapshot_roots'] == []
    assert captured[0]['snapshot_roots_path'] == scopes
    assert captured[0]['source_commit'] == 'a' * 40 and captured[0]['base_commit'] == 'b' * 40
    assert captured[0]['backend'] == 'host-session'


def _shared_q2_plan_fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    root = tmp_path
    (root / "src").mkdir()
    (root / "tests").mkdir()
    plan = root / "plan"
    (plan / "agent-context" / "S1").mkdir(parents=True)
    production = root / "src" / "subject.py"
    target = root / "tests" / "test_subject.py"
    fixture = root / "tests" / "fixture.json"
    production.write_text("def value():\n    return 0\n", encoding="utf-8")
    fixture.write_text('{}\n', encoding="utf-8")
    bundle = {
        "plan_id": "PLAN-X",
        "slices": [{
            "slice_id": "S1",
            "acceptance_ids": ["A-X"],
            "failure_intent_ids": ["FI-X"],
            "production_owners": ["src/subject.py"],
            "allowed_write_paths": ["src/subject.py"],
            "execution_snapshot_paths": ["tests/test_subject.py", "tests/fixture.json"],
            "planned_new_files": ["tests/test_subject.py"],
        }],
        "acceptances": [{"acceptance_id": "A-X", "source_refs": ["requirements.md#FR-1"], "assertion_ids": ["ASSERT-X"]}],
        "failure_intents": [{"failure_intent_id": "FI-X", "acceptance_ids": ["A-X"], "failure_family": "expected-red", "selector_intent": "tests/test_subject.py", "failure_id": "EXPECTED-X"}],
    }
    semantic = plan / "semantic-plan-bundle.v1.json"
    semantic.write_text(json.dumps(bundle), encoding="utf-8")
    context = {
        "slice_id": "S1",
        "requirement_ids": ["FR-1"],
        "obligation_ids": ["O-X"],
        "acceptance_ids": ["A-X"],
        "source_refs": ["requirements.md#FR-1"],
        "contracts": ["vdd.semantic-plan-bundle.v1"],
        "allowed_paths": ["src/subject.py"],
        "forbidden_paths": ["tests/test_subject.py", "tests/fixture.json"],
        "selector_intents": ["tests/test_subject.py"],
        "validation_commands": [[sys.executable, "-m", "pytest", "tests/test_subject.py", "-q"]],
    }
    (plan / "agent-context" / "S1" / "agent-context.json").write_text(json.dumps(context), encoding="utf-8")
    return plan, semantic, production


def _q2_scope_fixture(tmp_path):
    from runtime_evidence import ROOT_KINDS
    plan, semantic, production = _shared_q2_plan_fixture(tmp_path)
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / '.gitignore').write_text('logs/\nruns/\n__pycache__/\n.pytest_cache/\n*.pyc\n', encoding='utf-8')
    run_root = tmp_path / 'runs/R1'
    (run_root / 'descriptors').mkdir(parents=True)
    for name in ('requirements.md', 'judge.txt', 'transition.txt'):
        (tmp_path / name).write_text('inert explicit fixture input\n', encoding='utf-8')
    paths = [['src/subject.py'], ['plan'], ['plan/agent-context/S1/agent-context.json'],
             ['runs/R1/descriptors'], ['tests'], ['requirements.md'], ['judge.txt'], ['transition.txt']]
    roots = [{'root_kind': kind, 'repository_relative_posix_paths': values,
              'inclusion_reason': 'exact native author integration fixture closure'}
             for kind, values in zip(ROOT_KINDS, paths)]
    scopes = tmp_path / 'q2-scope-roots.json'
    scopes.write_text(json.dumps(roots), encoding='utf-8')
    subprocess.run(['git', 'add', '.'], cwd=tmp_path, check=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture author inputs'], cwd=tmp_path, check=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=tmp_path, text=True).strip()
    return plan, semantic, production, run_root, roots, scopes, commit


@pytest.mark.parametrize('illegal', [None, 'production', 'context', 'fixture', 'scope'])
def test_real_scoped_host_q2_keeps_author_audit_and_native_descriptor(tmp_path, monkeypatch, illegal):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / '.agents/skills/quick-dev-tdd-adapter/tools'))
    import stable_runner as native
    import worker_orchestrator as worker
    plan, semantic, production, run_root, roots, scopes, commit = _q2_scope_fixture(tmp_path)
    directory = tmp_path / 'logs/q2-session'
    host.initialize(tmp_path, directory, 'unit-fixture-author')
    monkeypatch.setenv(host.ENV, str(directory))
    monkeypatch.setattr(native, 'ROOT', tmp_path)
    monkeypatch.setattr(worker, 'workspace_snapshot', lambda *a, **kw: (_ for _ in ()).throw(
        AssertionError('Actual scoped Q2 must not request global discovery')))
    original = subprocess.run
    def bounded_git(argv, *a, **kw):
        if 'ls-files' in argv and ('--others' in argv or '-co' in argv):
            assert '--literal-pathspecs' in argv and '--' in argv
        return original(argv, *a, **kw)
    monkeypatch.setattr(subprocess, 'run', bounded_git)
    results, errors = [], []
    def execute():
        try:
            results.append(native.q2_author_red(semantic=semantic, slice_id='S1', run_dir=run_root,
                profile='standard', timeout_seconds=30, backend='host-session',
                snapshot_roots=roots, source_commit=commit, base_commit=commit, snapshot_roots_path=scopes))
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=execute)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        requests = []
        while not requests and not errors and time.monotonic() < deadline:
            requests = host.pending(directory)
            time.sleep(.02)
        assert requests, errors
        request = host.read(Path(requests[0]['request_path']))
        assert request['mode'] == 'workspace-write'
        assert 'q2-scope-roots.json' in request['prompt']
        assert 'plan/agent-context/S1/agent-context.json' in request['prompt']
        target = {None: tmp_path / 'tests/test_subject.py', 'production': production,
                  'context': plan / 'agent-context/S1/agent-context.json',
                  'fixture': tmp_path / 'tests/fixture.json', 'scope': scopes}[illegal]
        if illegal is None:
            target.write_text("import pytest\nfrom src.subject import value\n"
                "@pytest.mark.cer_assertion('ASSERT-X')\n"
                "def test_subject():\n    assert value() == 0\n", encoding='utf-8')
        else:
            with target.open('a', encoding='utf-8') as stream:
                stream.write('\n ')
        host.respond(directory, request['request_id'], host.digest(request),
                     'Completed the actual isolated fixture author task.')
    finally:
        thread.join(35)
    assert not thread.is_alive()
    descriptor = run_root / 'descriptors/red.json'
    if illegal:
        assert errors and 'write-set violation' in str(errors[0])
        assert not results and not descriptor.exists()
    else:
        assert not errors, errors
        assert results[0]['status'] == 'red-materialized'
        assert results[0]['worker']['snapshot_mode'] == 'declared-runtime-roots-v1'
        assert results[0]['worker']['changed_paths'] == ['tests/test_subject.py']
        assert results[0]['worker']['authorizes'] == []
        frozen = json.loads(descriptor.read_bytes())
        assert frozen['stage'] == 'red' and frozen['target_refs'] == ['tests/test_subject.py']
        assert not (run_root / 'canonical-evidence/red/stage-result.v2.json').exists()


@pytest.mark.parametrize('defect', ['missing-source', 'missing-root', 'external-backend'])
def test_scoped_q2_invalid_inputs_stop_before_author_transport(tmp_path, monkeypatch, defect):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / '.agents/skills/quick-dev-tdd-adapter/tools'))
    import stable_runner as native
    import worker_orchestrator as worker
    plan, semantic, production, run_root, roots, scopes, commit = _q2_scope_fixture(tmp_path)
    monkeypatch.setattr(native, 'ROOT', tmp_path)
    monkeypatch.setattr(worker, 'workspace_snapshot', lambda *a, **kw: (_ for _ in ()).throw(
        AssertionError('Invalid Q2 scope must never fall back to global discovery')))
    monkeypatch.setattr(worker, 'run_llm_exec', lambda **kw: (_ for _ in ()).throw(
        AssertionError('Invalid scope must stop before a model request')))
    if defect == 'missing-root':
        roots = roots[:-1]
    with pytest.raises(ValueError, match='source-commit|worker snapshot scope'):
        native.q2_author_red(semantic=semantic, slice_id='S1', run_dir=run_root,
            profile='standard', timeout_seconds=30,
            backend='codex-cli' if defect == 'external-backend' else 'host-session',
            snapshot_roots=roots, source_commit=None if defect == 'missing-source' else commit,
            base_commit=commit, snapshot_roots_path=scopes)
    assert not (run_root / 'descriptors/red.json').exists()
