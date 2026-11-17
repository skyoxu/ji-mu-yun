"""Real native enrollment and consumer independence beyond legacy aliases."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import skill_baseline as api
import knowledge_binding as kb
import test_contract_migrations as migrations
from scripts.tests.test_skill_baseline import small_root, put, invoke


def _candidate(root, name, relative):
    value = api.candidate(root, [name])
    api.atomic(root / relative, value)
    return value


def _register(root, name):
    directory = '.agents/skills/' + name
    entry = 'consumers/' + name + '/run.py'
    put(root, directory + '/SKILL.md', '# Independent ' + name + '\n')
    put(root, entry, "from pathlib import Path\nimport sys\n"
        "root=Path(__file__).resolve().parents[2]\nsys.path.insert(0,str(root/'scripts'))\n"
        "from skill_baseline import require_admission\n"
        f"require_admission(root,{name!r},sys.argv[1:])\nprint('future-entry-admitted')\n")
    target = 'tests/test_' + name.replace('-', '_') + '.py'
    put(root, target, f'''import os
from pathlib import Path
import subprocess
import sys

def test_public_scoped_entry():
    scratch = Path(os.environ['TMPDIR'])
    for directory in ('requirements/independent-alpha', 'client-beta/task-inputs'):
        source = scratch / directory / 'input.md'
        source.parent.mkdir(parents=True)
        source.write_text('# Different task requirement', encoding='utf-8')
        command = [sys.executable, '-B', str(Path.cwd() / {entry!r}),
                   '--input', str(source), '--out', str(source.parent / 'result')]
        passed = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert passed.returncode == 0, passed.stdout + passed.stderr
        assert 'future-entry-admitted' in passed.stdout
        command[-1] = str(Path.cwd() / 'formal-output')
        refused = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert refused.returncode != 0
        assert 'future-entry-admitted' not in refused.stdout
''')
    value = api.read_json(root / api.POLICY)
    value['skills'][name] = {
        'owned_root': directory, 'entry': entry, 'roots': [directory, entry],
        'suites': [target], 'fixture': {'profile': 'paths',
            'path_options': ['--input', '--out'], 'required_paths': ['--input', '--out']},
    }
    put(root, api.POLICY, json.dumps(value))
    return directory, entry, target


@pytest.fixture(scope='module')
def native_repo(tmp_path_factory):
    root = small_root(tmp_path_factory.mktemp('generic'))
    policy = api.read_json(root / api.POLICY)
    for row in policy['skills'].values():
        row['suites'] = ['tests/test_feature.py::test_required_case']
    put(root, api.POLICY, json.dumps(policy))
    initial = api.candidate(root, list(api.SKILLS))
    api.atomic(root / 'logs/bootstrap-candidate.json', initial)
    done = invoke(root, 'test', '--candidate', 'logs/bootstrap-candidate.json',
                  '--out', 'logs/bootstrap', '--bootstrap')
    assert done.returncode == 0, done.stdout + done.stderr
    genesis = (root / api.STORE / 'bootstrap.json').read_bytes()
    pointer = api.current(root)
    original_refs = deepcopy(pointer['platforms'])
    added = {}
    for name in ('future-alpha', 'independent-beta'):
        added[name] = _register(root, name)
        _candidate(root, name, 'logs/' + name + '-candidate.json')
        refused = invoke(root, 'test', '--candidate', 'logs/' + name + '-candidate.json',
                         '--out', 'logs/no-enroll-' + name)
        assert refused.returncode != 0 and 'explicit-enroll-required' in refused.stdout
        done = invoke(root, 'test', '--candidate', 'logs/' + name + '-candidate.json',
                      '--out', 'logs/enroll-' + name, '--enroll', '--defer-admission')
        assert done.returncode == 0, done.stdout + done.stderr
        assert name not in api.current(root)['platforms'][api.platform_key()]
        admitted = invoke(root, 'admit', '--measurement', 'logs/enroll-' + name + '/measurement.json')
        assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    return root, genesis, original_refs, added


def test_native_enrollment_keeps_original_genesis_and_existing_admissions(native_repo):
    root, genesis, refs, added = native_repo
    assert (root / api.STORE / 'bootstrap.json').read_bytes() == genesis
    pointer = api.current(root)
    for platform, rows in refs.items():
        for name, reference in rows.items():
            assert pointer['platforms'][platform][name] == reference
            assert api.approved(root, name)['skill'] == name
    for name, (directory, _, _) in added.items():
        admitted = api.approved(root, name)
        assert admitted['bootstrap'] is False and admitted['initial_enrollment'] is True
        assert admitted['predecessor'] is None
        assert admitted['candidate_skill']['owned_root'] == directory


@pytest.mark.parametrize('name', ['future-alpha', 'independent-beta'])
def test_future_admission_is_independent_of_external_consumer_registry_and_tasks(native_repo, name):
    root, _, _, added = native_repo
    admitted = api.approved(root, name)
    pointer = (root / api.STORE / 'current.json').read_bytes()
    original_policy = (root / api.POLICY).read_bytes()
    directory, entry, _ = added[name]
    original_entry = (root / entry).read_bytes()
    try:
        for relative, content in (
            ('requirements/third-client/input.md', '# A different requirement\n'),
            ('task-data/different-task/extension.json', '{"authorizes":[]}\n'),
            ('knowledge/projections/different-source.json', '{"content":"changed"}\n'),
            ('scripts/independent-runner.py', '# changed external runner\n'),
        ):
            put(root, relative, content)
            assert api.approved(root, name) == admitted
        put(root, entry, '# changed consumer implementation\n')
        assert api.approved(root, name) == admitted
        with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
            api.require_runtime_component(root, name, admitted)
        value = api.read_json(root / api.POLICY)
        value['skills'].pop(name)
        put(root, api.POLICY, json.dumps(value))
        assert api.approved(root, name) == admitted
        checked = invoke(root, 'check', '--skill', name)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        put(root, directory + '/references/new-rule.md', '# Actual owned change\n')
        with pytest.raises(ValueError, match='skill-core-changed'):
            api.approved(root, name)
    finally:
        (root / api.POLICY).write_bytes(original_policy)
        (root / entry).write_bytes(original_entry)
        (root / directory / 'references/new-rule.md').unlink(missing_ok=True)
    assert (root / api.STORE / 'current.json').read_bytes() == pointer


def test_future_subject_succession_uses_existing_lineage(native_repo):
    root, genesis, _, added = native_repo
    name = 'future-alpha'
    directory, _, target = added[name]
    before = api.current(root)
    anchor = deepcopy(before['enrollments'])
    put(root, directory + '/references/successor.md', '# New owned rule\n')
    with (root / target).open('a', encoding='utf-8') as stream:
        stream.write('\ndef test_successor_rule():\n    from pathlib import Path\n'
                     f'    text = (Path.cwd() / {directory + "/references/successor.md"!r}).read_text()\n'
                     '    assert "New owned rule" in text\n')
    _candidate(root, name, 'logs/future-successor.json')
    done = invoke(root, 'test', '--candidate', 'logs/future-successor.json',
                  '--out', 'logs/future-successor')
    assert done.returncode == 0, done.stdout + done.stderr
    current = api.approved(root, name)
    assert current['predecessor'] == before['platforms'][api.platform_key()][name]
    assert current['bootstrap'] is False and not current.get('initial_enrollment')
    assert api.current(root)['enrollments'] == anchor
    assert (root / api.STORE / 'bootstrap.json').read_bytes() == genesis


def test_future_anchor_cannot_be_replaced_by_unlinked_claim(native_repo):
    root, _, _, _ = native_repo
    name = 'independent-beta'
    pointer = deepcopy(api.current(root))
    ref = pointer['platforms'][api.platform_key()][name]
    admission = api.record(root, ref)
    pointer['enrollments'][api.platform_key()][name] = {'path': ref['path'], 'sha256': '0' * 64}
    with pytest.raises(ValueError, match='invalid-bootstrap-lineage'):
        api.lineage(root, name, pointer, ref, admission)


def test_check_all_uses_sealed_admissions_when_external_registry_is_broken(native_repo):
    root, _, _, _ = native_repo
    original = (root / api.POLICY).read_bytes()
    pointer = (root / api.STORE / 'current.json').read_bytes()
    try:
        put(root, api.POLICY, '{not valid registry JSON')
        done = invoke(root, 'check')
        assert done.returncode == 0, done.stdout + done.stderr
        assert {'future-alpha', 'independent-beta', *api.SKILLS} == set(json.loads(done.stdout)['skills'])
    finally:
        (root / api.POLICY).write_bytes(original)
    assert (root / api.STORE / 'current.json').read_bytes() == pointer


@pytest.mark.parametrize('arguments', [
    ['--input', 'outside.md', '--out', 'elsewhere'],
    ['--input=x', '--out', 'x'], ['--in', 'x', '--out', 'x'],
    ['--input', 'x', '--out', 'x', '--out', 'y'],
    ['--input', 'x', '--out', 'x', '--unknown', 'z'], ['x'],
])
def test_generic_fixture_profile_keeps_path_and_argument_boundaries(native_repo, tmp_path, arguments):
    root, _, _, _ = native_repo
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    assert not api.fixture_command(root, scratch, 'independent-beta', arguments)


def test_generic_fixture_requires_a_declared_profile(native_repo, tmp_path):
    root, _, _, _ = native_repo
    original = (root / api.POLICY).read_bytes()
    try:
        policy = api.read_json(root / api.POLICY)
        policy['skills']['independent-beta'].pop('fixture')
        put(root, api.POLICY, json.dumps(policy))
        assert not api.fixture_command(root, tmp_path, 'independent-beta', ['--input', str(tmp_path), '--out', str(tmp_path)])
    finally:
        (root / api.POLICY).write_bytes(original)


def test_current_history_mapping_accepts_future_subject_ids():
    path = ROOT / migrations.REGISTRY
    value = json.loads(path.read_text(encoding='utf-8'))
    value['entries'][0]['skills'] = ['future-alpha']
    assert migrations._registry(json.dumps(value))['entries'][0]['skills'] == ['future-alpha']
    value['entries'][0]['skills'] = ['../not-a-subject']
    with pytest.raises(ValueError, match='entry shape'):
        migrations._registry(json.dumps(value))


def test_legacy_knowledge_consumer_labels_do_not_expire_content_binding(tmp_path, monkeypatch):
    value = {'schema': 'toolchain.knowledge-binding.v1', 'authorizes': [],
        'consumers': ['vdd', 'quick-dev'], 'projection_contract_sha256': 'semantic',
        'projection_raw_sha256': 'raw', 'publication': {'scope_sha256': 'scope', 'inputs_sha256': 'inputs'}}
    raw = kb.wire(value) + b'\n'
    record_path = 'logs/knowledge-bindings/legacy.json'
    record = tmp_path / record_path
    record.parent.mkdir(parents=True)
    record.write_bytes(raw)
    pointer = {'schema': 'toolchain.knowledge-binding-pointer.v1',
        'record': {'path': record_path, 'sha256': kb.digest(raw)},
        'consumers': ['vdd', 'quick-dev'], 'authorizes': []}
    put(tmp_path, kb.POINTER, json.dumps(pointer))
    current = {**value, 'consumers': []}
    monkeypatch.setattr(kb, 'inspect', lambda root: current)
    before = (tmp_path / kb.POINTER).read_bytes()
    assert kb.status(tmp_path)['status'] == 'current'
    put(tmp_path, api.POLICY, '{"skills":{"future-alpha":{}}}')
    assert kb.status(tmp_path)['status'] == 'current'
    assert (tmp_path / kb.POINTER).read_bytes() == before
    assert record.read_bytes() == raw


def test_future_only_repository_bootstraps_without_legacy_owned_collector(tmp_path):
    root = small_root(tmp_path)
    name = 'future-only'
    directory, _, target = _register(root, name)
    policy = api.read_json(root / api.POLICY)
    policy['skills'] = {name: policy['skills'][name]}
    put(root, api.POLICY, json.dumps(policy))
    history = api.read_json(root / policy['bootstrap_history'])
    row = deepcopy(history['skills']['vdd'])
    row['families'][0]['tests'] = [target + '::test_public_scoped_entry']
    history['skills'] = {name: row}
    put(root, policy['bootstrap_history'], json.dumps(history))
    (root / api.SKILLS['quick-dev'] / 'tools/pytest_case_collector.py').unlink()
    candidate = _candidate(root, name, 'logs/future-only.json')
    files = candidate['skills'][name]['validation_snapshot']['files']
    assert 'scripts/skill_case_collector.py' in files
    assert not any(path.startswith(api.SKILLS['quick-dev'] + '/') for path in files)
    done = invoke(root, 'test', '--candidate', 'logs/future-only.json',
                  '--out', 'logs/future-only', '--bootstrap')
    assert done.returncode == 0, done.stdout + done.stderr
    assert api.approved(root, name)['candidate_skill']['owned_root'] == directory


def test_sealed_physical_certificate_uses_own_subjects_not_current_registry(monkeypatch):
    from scripts.tests import test_skill_baseline_evidence as cases
    import skill_baseline_evidence as evidence
    original = cases.candidate()
    monkeypatch.setattr(cases, 'candidate', lambda: {'skills': {'future-subject': original['skills']['vdd']}})
    fake_api, sealed = cases.session()
    # Synthetic protocol unit fixture; this is not a real execution receipt.
    evidence.verify_certificate(fake_api, sealed)
    fake_api.SKILLS = {}
    evidence.verify_certificate(fake_api, sealed)
    sealed['coverage_subjects']['../invalid-subject'] = sealed['coverage_subjects'].pop('future-subject')
    with pytest.raises(ValueError, match='skill-domain'):
        evidence.verify_certificate(fake_api, sealed)


@pytest.mark.parametrize('name', ['future-alpha', 'independent-beta'])
def test_future_public_entry_uses_real_admission_without_candidate_channel(native_repo, name):
    root, _, _, added = native_repo
    _, entry, _ = added[name]
    env = dict(os.environ)
    env.pop(api.CHANNEL, None)
    # ADR-0041: keep the native interpreter option bound by real admission.
    command = [sys.executable, '-B']
    prefix = sys._xoptions.get('pycache_prefix')
    if prefix:
        command += ['-X', 'pycache_prefix=' + str(prefix)]
    done = subprocess.run([*command, str(root / entry), '--help'],
                          cwd=root, env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr
    assert 'future-entry-admitted' in done.stdout


@pytest.mark.parametrize('name', ['future-alpha', 'independent-beta'])
def test_external_registration_relocation_cannot_rebind_candidate_core(native_repo, name):
    root, _, _, added = native_repo
    directory, entry, _ = added[name]
    sealed = api.approved(root, name)
    core = api.fingerprint(root, name)
    original = (root / api.POLICY).read_bytes()
    pointer = (root / api.STORE / 'current.json').read_bytes()
    try:
        decoy = 'task-data/registry-decoy/' + name
        put(root, decoy + '/SKILL.md', '# External registration bytes\n')
        policy = api.read_json(root / api.POLICY)
        policy['skills'][name]['owned_root'] = decoy
        policy['skills'][name]['roots'] = [decoy, entry]
        put(root, api.POLICY, json.dumps(policy))
        candidate = api.candidate(root, [name])
        current = candidate['skills'][name]
        assert current['owned_root'] == directory
        assert current['fingerprint'] == core
        assert api.skill_identity(name, current) == api.skill_identity(name, sealed['candidate_skill'])
        assert directory + '/SKILL.md' in current['validation_snapshot']['files']
        assert decoy + '/SKILL.md' in current['validation_snapshot']['files']
        assert api.approved(root, name) == sealed
    finally:
        (root / api.POLICY).write_bytes(original)
    assert (root / api.STORE / 'current.json').read_bytes() == pointer
