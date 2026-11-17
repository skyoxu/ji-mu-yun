"""ADR-0041: independent owned skill identity and external qualification."""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import platform
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import skill_baseline as api
from scripts.tests.test_skill_baseline import small_root, put, candidate_file, invoke


@pytest.mark.parametrize('name', list(api.SKILLS))
@pytest.mark.parametrize('external', [
    'requirements/client-a/input.md', 'task-data/client-b/extension.json',
    'knowledge/projections/example.json', 'scripts/workflow_unit_budget.py',
    'scripts/vdd/compile_plan.py', 'scripts/quick_dev/run.py',
    'shared.py', 'tests/test_feature.py', api.POLICY])
def test_external_changes_do_not_change_owned_identity(tmp_path, name, external):
    root = small_root(tmp_path)
    before = api.fingerprint(root, name)
    p = root / external
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('ab') as stream:
        stream.write(b'\n# independent external bytes\n')
    assert api.fingerprint(root, name) == before


@pytest.mark.parametrize('name', list(api.SKILLS))
@pytest.mark.parametrize('owned', ['SKILL.md', 'references/rules.md', 'schemas/input.json',
                                  'tools/helper.py', 'tools/test_named_runtime.py'])
def test_real_owned_instructions_references_and_helpers_change_identity(tmp_path, name, owned):
    root = small_root(tmp_path)
    before = api.fingerprint(root, name)
    put(root, api.SKILLS[name] + '/' + owned, '# changed owned bytes\n')
    assert api.fingerprint(root, name) != before


def test_policy_cannot_shrink_core_and_runtime_cannot_import_excluded_tests(tmp_path):
    root = small_root(tmp_path)
    before = api.fingerprint(root, 'vdd')
    original_policy = (root / api.POLICY).read_bytes()
    (root / api.POLICY).write_text('{}', encoding='utf-8')
    assert api.fingerprint(root, 'vdd') == before
    (root / api.POLICY).write_bytes(original_policy)
    package = api.SKILLS['vdd']
    put(root, package + '/scripts/runtime.py', 'import hidden_case\n')
    put(root, package + '/scripts/tests/hidden_case.py', 'VALUE = 3\n')
    # An actual resolvable runtime import into excluded tests is rejected.
    put(root, package + '/scripts/runtime.py', 'from tests import hidden_case\n')
    assert api.fingerprint(root, 'vdd') != before
    with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:owned-runtime-imports-test-input'):
        api.runtime_fingerprint(root, 'vdd')


def test_broken_external_source_and_validation_bytes_cannot_break_core_check(tmp_path):
    root = small_root(tmp_path)
    put(root, api.SKILLS['vdd'] + '/scripts/entry.py', 'import shared\n')
    before = api.fingerprint(root, 'vdd')
    put(root, 'shared.py', 'def broken(:\n')
    put(root, api.SKILLS['vdd'] + '/scripts/tests/test_broken.py', 'def also_broken(:\n')
    assert api.fingerprint(root, 'vdd') == before


def test_runtime_import_named_like_a_test_remains_separately_bound(tmp_path):
    root = small_root(tmp_path)
    core = api.fingerprint(root, 'vdd')
    before = api.runtime_fingerprint(root, 'vdd')
    assert 'scripts/test_contract_migrations.py' in before['files']
    with (root / 'scripts/test_contract_migrations.py').open('a', encoding='utf-8') as stream:
        stream.write('\n# changed actual imported validator\n')
    assert api.runtime_fingerprint(root, 'vdd') != before
    assert api.fingerprint(root, 'vdd') == core


def _native_root(tmp_path):
    root = small_root(tmp_path)
    for relative in ('scripts/skill_baseline_continuation.py', 'scripts/sc/skill_replay_runtime.py',
                     'scripts/sc/skill_replay_windows_job.py'):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / relative).read_bytes())
    # Two genuine independent checks. Full bootstrap runs both; component
    # qualification runs only the explicitly declared runtime check.
    put(root, 'tests/test_feature.py', '''from pathlib import Path
def test_required_case():
    assert 2 + 2 == 4
def test_runtime_case():
    assert 'require_admission' in (Path.cwd()/'scripts/vdd/compile_plan.py').read_text()
''')
    policy = api.read_json(root / api.POLICY)
    checks = {'schema': 'toolchain.runtime-component-policy.v1', 'authority': 'private real-process fixture',
              'skills': {n: {'reviewed_paths': ['scripts/vdd/compile_plan.py'],
                             'targets': ['tests/test_feature.py::test_runtime_case']} for n in api.SKILLS}}
    for value in policy['skills'].values():
        value['suites'] = ['tests/test_feature.py::test_required_case',
                           'tests/test_feature.py::test_runtime_case']
    put(root, api.POLICY, json.dumps(policy))
    put(root, api.COMPONENT_POLICY, json.dumps(checks))
    location, _ = candidate_file(root, 'bootstrap.json')
    done = invoke(root, 'test', '--candidate', location.relative_to(root).as_posix(),
                  '--out', 'logs/bootstrap', '--bootstrap')
    assert done.returncode == 0, done.stdout + done.stderr
    return root


def test_real_admission_survives_external_changes_and_component_validation_is_independent(tmp_path, monkeypatch):
    root = _native_root(tmp_path)
    original_pointer = (root / api.STORE / 'current.json').read_bytes()
    original = {n: api.skill_identity(n, api.approved(root, n)['candidate_skill']) for n in api.SKILLS}
    # The real guarded public entry works under the original native proof.
    done = invoke(root, 'check')
    assert done.returncode == 0, done.stdout + done.stderr
    put(root, 'requirements/alpha/requirements.md', '# First independent task\n')
    put(root, 'task-data/beta/manifest.json', '{"authorizes":[]}\n')
    put(root, 'knowledge/projections/task-content.json', '{"content":"new"}\n')
    for n in api.SKILLS:
        assert api.skill_identity(n, api.approved(root, n)['candidate_skill']) == original[n]
    with (root / 'scripts/vdd/compile_plan.py').open('a', encoding='utf-8') as stream:
        stream.write('\n# independently changed runtime\n')
    # Core remains admitted; execution reports a runtime qualification issue.
    for n in api.SKILLS:
        assert api.skill_identity(n, api.approved(root, n)['candidate_skill']) == original[n]
    with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
        api.require_runtime_component(root, 'vdd', api.approved(root, 'vdd'))
    policy_path = root / api.COMPONENT_POLICY
    original_checks = policy_path.read_bytes()
    checks = api.read_json(policy_path)
    for row in checks['skills'].values():
        row['reviewed_paths'] = []
    policy_path.write_text(json.dumps(checks), encoding='utf-8')
    unreviewed, _ = candidate_file(root, 'unreviewed.json')
    denied = invoke(root, 'test', '--candidate', unreviewed.relative_to(root).as_posix(),
                    '--out', 'logs/unreviewed', '--component', 'runtime')
    assert denied.returncode != 0 and 'unreviewed-runtime-changes' in denied.stdout
    assert not (root / 'logs/unreviewed').exists()
    policy_path.write_bytes(original_checks)
    location, _ = candidate_file(root, 'runtime.json')
    done = invoke(root, 'test', '--candidate', location.relative_to(root).as_posix(),
                  '--out', 'logs/component', '--component', 'runtime', '--workers', '1')
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout.splitlines()[-1])['skill_admission_updated'] is False
    for n in api.SKILLS:
        api.require_runtime_component(root, n, api.approved(root, n))
    session = api.read_json(root / 'logs/component/session.json')
    assert session['status'] == 'partial'
    assert {u['target'] for u in session['units'].values() if u['state'] == 'passed'} == {
        'tests/test_feature.py::test_runtime_case'}
    assert any(u['state'] == 'pending' for u in session['units'].values())
    # New task/KB data cannot retroactively expire a component receipt either.
    put(root, 'knowledge/projections/task-content.json', '{"content":"newer"}\n')
    put(root, 'requirements/gamma/input.md', '# Third task\n')
    api.require_runtime_component(root, 'vdd', api.approved(root, 'vdd'))
    assert (root / api.STORE / 'current.json').read_bytes() == original_pointer
    with monkeypatch.context() as patch:
        patch.setattr(api, 'platform_key', lambda: 'different-runtime-platform')
        api.approved(root, 'vdd')
        with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
            api.require_runtime_component(root, 'vdd', api.approved(root, 'vdd'))
    pointer = api.read_json(root / api.COMPONENT_STORE / 'current.json')
    record = api.read_json(root / pointer['skills']['vdd']['path'])
    proof = record['proofs'][0]['attempts'][0]['source']['path']
    with (root / proof).open('ab') as stream:
        stream.write(b'\n')
    with pytest.raises(ValueError):
        api.require_runtime_component(root, 'vdd', api.approved(root, 'vdd'))
    # This is still an external evidence issue, never a core identity change.
    api.approved(root, 'vdd')
    put(root, api.SKILLS['vdd'] + '/SKILL.md', '# Real core change\n')
    with pytest.raises(ValueError, match='skill-core-changed'):
        api.approved(root, 'vdd')
    assert (root / api.STORE / 'current.json').read_bytes() == original_pointer


def test_legacy_identity_is_projected_without_rewriting_old_record():
    files = {api.SKILLS['vdd'] + '/SKILL.md': 'a' * 64, 'shared.py': 'b' * 64,
             api.SKILLS['vdd'] + '/scripts/tests/test_old.py': 'c' * 64}
    legacy = {'fingerprint': api._identity(files)}
    untouched = deepcopy(legacy)
    assert api.skill_identity('vdd', legacy) == api._identity({api.SKILLS['vdd'] + '/SKILL.md': 'a' * 64})
    assert legacy == untouched
    modern = {'fingerprint': api.skill_identity('vdd', legacy), 'validation_snapshot': legacy['fingerprint']}
    assert api.skill_identity('vdd', modern) == api.skill_identity('vdd', legacy)
    modern['fingerprint'] = api._identity({})
    with pytest.raises(ValueError, match='sealed-skill-boundary-mismatch'):
        api.skill_identity('vdd', modern)


@pytest.mark.parametrize('directory,label', [('requirements/client-alpha', 'FR-Alpha'),
                                             ('requirements/independent-beta', 'REQ-Beta')])
def test_two_real_task_extension_paths_without_owned_core_edit(tmp_path, directory, label):
    root = small_root(tmp_path)
    tools = ROOT / api.SKILLS['vdd'] / 'scripts'
    sys.path.insert(0, str(tools))
    import task_bindings as bindings
    before = {n: api.fingerprint(root, n) for n in api.SKILLS}
    req = directory + '/requirements.md'
    target = directory + '/implementation.py'
    old = 'src/placeholder.py'
    put(root, old, 'VALUE = 1\n')
    source_text = 'Implement ' + target
    put(root, req, '# ' + label + '\n' + source_text + '\n')
    entry = {'source_ref': req + '#' + label, 'repository_relative_source_path': req,
             'source_sha256': bindings._hash((root / req).read_bytes()),
             'text_sha256': bindings._hash(source_text.encode()), 'source_text': source_text}
    source = {'sha256': 'sha256:' + '1' * 64, 'entries': [entry]}
    config = {'schema': 'vdd.task-bindings.v1', 'version': label, 'authorizes': [],
              'requirements': {'path': req, 'sha256': entry['source_sha256']},
              'source_index_sha256': source['sha256'], 'predecessor': None,
              'rules': [{'source_ref': entry['source_ref'], 'text_sha256': entry['text_sha256'],
                         'path_replacements': {old: target}, 'planned_paths': [target]}]}
    path = 'task-data/' + label + '/binding.json'
    put(root, path, json.dumps(config))
    selected = bindings.load(root, req, path, source)
    hint = {'obligation_ids': ['OB-1'], 'production_owners': [old], 'allowed_write_paths': [old],
            'execution_snapshot_paths': [old], 'planned_new_files': [], 'forbidden_paths': [],
            'validation_commands': [['python', old]]}
    payload = {'obligations': [{'obligation_id': 'OB-1', 'source_refs': [entry['source_ref']]}]}
    with bindings.session(root, selected):
        result, changes = bindings.apply(root, payload, {'slice_hints': [hint]})
        assert changes and result['slice_hints'][0]['production_owners'] == [target]
        assert result['slice_hints'][0]['validation_commands'] == [['python', target]]
        assert set(selected.ref['inputs'][i]['path'] for i in range(len(selected.ref['inputs']))).issubset(
            result['slice_hints'][0]['execution_snapshot_paths'])
        broken = deepcopy(hint)
        broken['forbidden_paths'] = [target]
        with pytest.raises(ValueError, match='forbidden'):
            bindings.apply(root, payload, {'slice_hints': [broken]})
    assert {n: api.fingerprint(root, n) for n in api.SKILLS} == before
    assert not (root / api.STORE).exists()


def test_task_manifest_enforces_transitive_local_imports_without_loading_task_code(tmp_path):
    import task_extension_inputs
    tools = ROOT / api.SKILLS['vdd'] / 'scripts'
    sys.path.insert(0, str(tools))
    import task_bindings as bindings
    put(tmp_path, 'task-data/client/tool.py', 'import sibling\nraise RuntimeError("never load me")\n')
    put(tmp_path, 'task-data/client/sibling.py', 'import leaf\n')
    put(tmp_path, 'task-data/client/leaf.py', 'VALUE = 7\n')
    def rows(paths):
        return [{'path': p, 'sha256': bindings._hash((tmp_path / p).read_bytes())} for p in paths]
    with pytest.raises(ValueError, match='sibling.py'):
        task_extension_inputs.validate_import_closure(tmp_path,
            rows(['task-data/client/tool.py']), bindings.exact_path)
    with pytest.raises(ValueError, match='leaf.py'):
        task_extension_inputs.validate_import_closure(tmp_path,
            rows(['task-data/client/tool.py', 'task-data/client/sibling.py']), bindings.exact_path)
    task_extension_inputs.validate_import_closure(tmp_path,
        rows(['task-data/client/tool.py', 'task-data/client/sibling.py', 'task-data/client/leaf.py']),
        bindings.exact_path)


def _load_quick_module(stem):
    tools = ROOT / api.SKILLS['quick-dev'] / 'tools'
    sys.path.insert(0, str(tools))
    spec = importlib.util.spec_from_file_location('identity_test_' + stem, tools / (stem + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_terminal_lineage_is_task_data_for_two_independent_plans(tmp_path):
    loop = _load_quick_module('loop_plan_directory')
    for plan_name, first, last in [('alpha', 'API', 'SHIP'), ('beta', 'ONE', 'VERIFY')]:
        plan = tmp_path / 'execution-plans' / plan_name
        contract = {'plan_id': plan_name, 'slices': [{'slice_id': first, 'depends_on': []},
                    {'slice_id': last, 'depends_on': [first], 'terminal_lineage': [first]}]}
        put(tmp_path, plan.relative_to(tmp_path).as_posix() + '/implementation-contract.v1.json', json.dumps(contract))
        assert loop._terminal_lineage_selection(tmp_path, plan, contract, last) == ([first], None)
        contract['slices'][1]['terminal_lineage'] = ['UNDECLARED']
        with pytest.raises(RuntimeError, match='declared predecessor'):
            loop._terminal_lineage_selection(tmp_path, plan, contract, last)
    # An unrelated S6 must not acquire the old task's hidden preconditions.
    contract = {'slices': [{'slice_id': 'S6', 'depends_on': []}]}
    assert loop._terminal_lineage_selection(tmp_path, tmp_path, contract, 'S6') == ([], None)


def test_legacy_terminal_lineage_mapping_preserves_exact_contract_and_authority(tmp_path):
    loop = _load_quick_module('loop_plan_directory')
    contract = {'plan_id': 'old-plan', 'slices': [{'slice_id': 'FIRST', 'depends_on': []},
                {'slice_id': 'LAST', 'depends_on': ['FIRST']}]}
    plan = tmp_path / 'execution-plans' / 'legacy'
    location = put(tmp_path, 'execution-plans/legacy/implementation-contract.v1.json', json.dumps(contract))
    relative = 'scripts/task_extensions/terminal-lineage-compatibility.v1.json'
    config = {'schema': 'toolchain.terminal-lineage-compatibility.v1', 'authorizes': [],
              'contracts': {api.digest(location.read_bytes()): {'LAST': ['FIRST']}}}
    put(tmp_path, relative, json.dumps(config))
    ids, reference = loop._terminal_lineage_selection(tmp_path, plan, contract, 'LAST')
    assert ids == ['FIRST'] and reference['path'] == relative
    assert reference['sha256'] == 'sha256:' + api.digest((tmp_path / relative).read_bytes())
    config['authorizes'] = ['implementation-complete']
    put(tmp_path, relative, json.dumps(config))
    with pytest.raises(RuntimeError, match='configuration is invalid'):
        loop._terminal_lineage_selection(tmp_path, plan, contract, 'LAST')


def test_candidate_run_parameter_uses_declared_task_dependency_and_generic_plan_helpers(tmp_path):
    builder = _load_quick_module('build_slice_invocation')
    for name, provider in [('alpha-project', 'CANDIDATE-A'), ('beta-project', 'REVIEW-B')]:
        base = f'logs/tdd-adapter/{name}'
        put(tmp_path, base + '/' + provider + '/RUN-VALID/candidate-evidence.json',
            json.dumps({'predicate': 'implementation-candidate', 'status': 'pass'}))
        put(tmp_path, base + '/RMAP-S6/RUN-DECOY/candidate-evidence.json',
            json.dumps({'predicate': 'implementation-candidate', 'status': 'pass'}))
        assert builder._candidate_run_id(tmp_path, name, [provider]) == 'RUN-VALID'
        plan = tmp_path / 'execution-plans' / name
        put(tmp_path, f'execution-plans/{name}/tools/task_specific_helper.py', 'TOKEN = "bound-validator"\n')
        put(tmp_path, f'execution-plans/{name}/tools/validate_all.py',
            'from task_specific_helper import TOKEN\ndef current_candidate_identity(slice_id):\n'
            '    return {"validator_hash": TOKEN + slice_id}\n')
        assert builder._load_candidate_identity(plan, 'VERIFY')['validator_hash'] == 'bound-validatorVERIFY'
        assert 'task_specific_helper' not in sys.modules
    with pytest.raises(ValueError, match='path segment'):
        builder._candidate_run_id(tmp_path, 'alpha-project', ['../escape'])



@pytest.mark.parametrize('subject', sorted(api.policy(api.ROOT)['skills']))
def test_production_component_selectors_are_explicit_frozen_targets(subject):
    """ADR-0041: production component selection uses exact native suite targets."""
    declared = api.policy(api.ROOT)['skills'][subject]['suites']
    contract = api.component_policy(api.ROOT)['skills'][subject]
    assert set(contract['targets']) <= set(declared)
    # Declaring the narrow controls must not remove the existing full module.
    for target in contract['targets']:
        if '::' in target:
            assert target.split('::', 1)[0] in declared


def test_native_component_selector_with_full_module_also_declared(tmp_path):
    """ADR-0041: exercise the actual CLI with the production declaration shape."""
    root = _native_root(tmp_path)
    original_pointer = (root / api.STORE / 'current.json').read_bytes()
    original_cores = {n: api.skill_identity(n, api.approved(root, n)['candidate_skill']) for n in api.SKILLS}
    policy = api.read_json(root / api.POLICY)
    for value in policy['skills'].values():
        value['suites'].insert(0, 'tests/test_feature.py')
    put(root, api.POLICY, json.dumps(policy))
    with (root / 'scripts/vdd/compile_plan.py').open('a', encoding='utf-8') as stream:
        stream.write('\n# independently qualified external runtime\n')
    location, _ = candidate_file(root, 'component-with-module.json')
    done = invoke(root, 'test', '--candidate', location.relative_to(root).as_posix(),
                  '--out', 'logs/component-with-module', '--component', 'runtime', '--workers', '1')
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout.splitlines()[-1])['skill_admission_updated'] is False
    session = api.read_json(root / 'logs/component-with-module/session.json')
    assert session['status'] == 'partial'
    assert {u['target'] for u in session['units'].values() if u['state'] == 'passed'} == {
        'tests/test_feature.py::test_runtime_case'}
    assert any(u['target'] == 'tests/test_feature.py' and u['state'] == 'pending'
               for u in session['units'].values())
    for name in api.SKILLS:
        admission = api.approved(root, name)
        assert api.skill_identity(name, admission['candidate_skill']) == original_cores[name]
        api.require_runtime_component(root, name, admission)
    assert (root / api.STORE / 'current.json').read_bytes() == original_pointer
