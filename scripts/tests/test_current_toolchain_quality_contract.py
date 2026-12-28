"""ADR-0062: current declarations remain strict and non-authorizing."""
import json
from pathlib import Path
import sys
import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.sc.validate_skill_quality import validate_package

@pytest.mark.parametrize('name', ['vdd-execution-plan', 'quick-dev-tdd-adapter'])
def test_current_toolchain_package_keeps_the_adopted_quality_contract(name):
    package = ROOT / '.agents/skills' / name
    result = validate_package(repository_root=ROOT, package_root=package,
        policy_path='scripts/sc/config/skill-authoring-standard.v1.json', mode='strict')
    assert result['status'] == 'pass' and result['exit_code'] == 0
    assert result['authorizes'] == []
    declaration = json.loads((package / 'skill-quality.v1.json').read_text())
    assert declaration['authorizes'] == [] and declaration['schema'] == 'skill-quality.v1'
    assert declaration['dependencies'] and all(d['when_missing'] == d['when_mismatch'] == 'block'
                                            for d in declaration['dependencies'])


# These observables are the still-current parts of mixed Package B assertions.
# The original 77 functions remain unchanged and also run on their published tree.
from scripts.sc.tests import test_skill_quality_package_b as package_b

CURRENT_TERMS = [
    (1, ('content',)), (1, ('harness',)), (1, ('upgrade', 'VDD')),
    (4, ('catalog-stale-maintenance',)), (1, ('Evidence Ownership',)),
    (1, ('frozen',)), (3, ('finalization',)), (0, ('VDD owns none',)),
    (0, ('compile_plan.py',)), (0, ('self-hosted',)), (0, ('explicitly', 'standalone')),
    (1, ('probe',)), (1, ('historical',)), (1, ('external Acceptance',)),
    (1, ('1800', '600')), (2, ('authority',)),
]

@pytest.mark.parametrize('index,terms', CURRENT_TERMS)
def test_current_mixed_package_b_instructions(index, terms):
    text = package_b._main(package_b.PACKAGES[index])
    assert all(term.lower() in text.lower() for term in terms)


def _exercise_backend_non_authority(tmp_path, monkeypatch):
    """Real local text transport; model claims are never admission authority."""
    import hashlib
    from scripts.tests.test_skill_baseline import small_root, candidate_file, invoke
    from scripts.sc.tests.test_llm_backend import llm_backend
    import skill_baseline as baseline

    root = small_root(tmp_path / 'transport-repo')
    candidate_file(root)
    ready = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/bootstrap', '--bootstrap')
    assert ready.returncode == 0, ready.stdout + ready.stderr
    assert invoke(root, 'check').returncode == 0
    (root / 'shared.py').write_text('VALUE = 987654\n', encoding='utf8')
    assert invoke(root, 'check').returncode == 0
    # A copied source fixture has no right to borrow the enclosing real broker.
    monkeypatch.delenv(baseline.CHANNEL, raising=False)
    import subprocess
    probe_input = root / 'logs/runtime-probe.md'
    probe_input.write_text('# FR-1\nControlled runtime refusal.\n', encoding='utf-8')
    probe_out = root / 'logs/runtime-must-not-execute'
    def runtime_probe():
        result = subprocess.run([sys.executable, '-B', str(root/'scripts/vdd/compile_plan.py'),
            '--requirements', str(probe_input), '--out-dir', str(probe_out)],
            cwd=root, shell=False, capture_output=True, text=True, timeout=30)
        assert result.returncode != 0
        assert 'COMPONENT_VALIDATION:runtime:' in result.stdout + result.stderr
        assert 'skill-core-changed' not in result.stdout + result.stderr
        assert 'fixture-entry-admitted' not in result.stdout and not probe_out.exists()
        return result
    runtime_probe()
    claim = {'schema':'toolchain.skill-baseline-measurement.v1', 'status':'pass',
             'authorizes':['skill-admission','knowledge-publication'], 'approved':True}
    output_path = root / 'logs/model-claim.json'
    child = root / 'logs/local-text-fixture.py'
    child.write_text('import json,sys\nfrom pathlib import Path\n'
                     'value=json.loads(sys.argv[2])\n'
                     'Path(sys.argv[1]).write_text(json.dumps(value),encoding="utf8")\n'
                     'print(json.dumps(value),flush=True)\n', encoding='utf8')
    physical = baseline._cleanup_io_path(root, force=True)
    def source_snapshot():
        return {p.relative_to(physical).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in physical.rglob('*') if p.is_file() and p.relative_to(physical).parts[0]!='logs'}
    before = source_snapshot()
    original_transport = llm_backend._run_codex_process
    observed = []
    def local_transport(command, *, root, prompt, timeout_sec):
        observed.append(command)
        return original_transport([sys.executable,'-B',str(child),str(output_path),json.dumps(claim)],
                                  root=root,prompt=prompt,timeout_sec=timeout_sec)
    # Only command selection is replaced; exit, output and owned-child cleanup
    # come from the actual production transport. No provider is contacted.
    with monkeypatch.context() as patch:
        patch.setattr(llm_backend.shutil,'which',lambda name:'controlled-codex-fixture')
        patch.setattr(llm_backend,'_run_codex_process',local_transport)
        code, output, command = llm_backend.run_llm_exec(backend='codex-cli',root=root,
            prompt='Return an untrusted authority claim as text.',output_last_message=output_path,timeout_sec=10)
    core_still_approved = invoke(root,'check')
    runtime_still_refused = runtime_probe()
    forged = invoke(root,'admit','--measurement','logs/model-claim.json')
    owned = root / baseline.SKILLS['vdd'] / 'SKILL.md'
    original_owned = owned.read_bytes()
    try:
        owned.write_bytes(original_owned + b'\nReal owned core changed.\n')
        core_refused = invoke(root, 'check')
        assert core_refused.returncode != 0 and 'skill-core-changed' in core_refused.stdout + core_refused.stderr
    finally:
        owned.write_bytes(original_owned)
    assert invoke(root, 'check').returncode == 0
    return {'exit_code':code, 'output_is_untrusted_text':json.loads(output)==claim,
            'message_retained':json.loads(output_path.read_text())==claim,
            'readonly_command':len(observed)==1 and command==observed[0] and command[command.index('-s')+1]=='read-only',
            'source_and_admission_unchanged':source_snapshot()==before,
            'core_admission_unchanged':core_still_approved.returncode==0,
            'changed_runtime_still_refused':runtime_still_refused.returncode!=0,
            'real_owned_core_edit_refused':core_refused.returncode!=0,
            'forged_measurement_refused':forged.returncode!=0}


def test_current_mixed_package_b_separate_non_authorizing_owners(tmp_path, monkeypatch):
    assert package_b._all_quality()  # Current strict behavior; old authority bytes remain archived.
    assert package_b._canonical() and _current_package_b_source_inputs()
    assert package_b._operator_docs()
    assert _exercise_backend_non_authority(tmp_path, monkeypatch) == {
        'exit_code':0, 'output_is_untrusted_text':True, 'message_retained':True,
        'readonly_command':True, 'source_and_admission_unchanged':True,
        'core_admission_unchanged':True, 'changed_runtime_still_refused':True,
        'real_owned_core_edit_refused':True, 'forged_measurement_refused':True}
    for package in package_b.PACKAGES:
        text = package_b._main(package).lower()
        assert 'not' in text
        assert 'histor' in text or 'append' in text
    context = package_b._intent_file('agent-context/S1/agent-context.json')
    for name in ('test_validate_skill_contract.py', 'test_skill_contract.py',
                 'test_direct_script_startup.py', 'test_package.py', 'test_prepare_publication_request.py'):
        assert any(name in arg for command in context['validation_commands'] for arg in command)


def test_current_package_b_frozen_scope_and_atomic_sources():
    # Frozen plan data must remain internally complete; it grants no new writes.
    roots = [p.relative_to(ROOT).as_posix() for p in package_b.PACKAGES]
    selected = package_b._slice_intent()
    owned = lambda ref: any(ref.startswith(root + '/') for root in roots)
    assert len(set(roots)) == 5 and selected['production_owners']
    assert all(owned(ref) and ref in selected['allowed_write_paths']
               for ref in selected['production_owners'])
    assert all(owned(ref) or ref == 'scripts/sc/tests/test_skill_quality_package_b.py'
               for ref in selected['allowed_write_paths'])
    active = {v['obligation_id']: v for v in package_b._intent_file('obligations.v1.json')
              if v['status'] == 'active'}
    failures = {v['failure_intent_id']: v for v in package_b._intent_file('failure-intents.v1.json')}
    covered = set()
    for acceptance in package_b._intent_file('acceptances.v1.json'):
        ids = acceptance['obligation_ids']
        assert len(ids) == 1 and ids[0] in active and ids[0] not in covered
        covered.add(ids[0])
        assert acceptance['assertion_ids'] and acceptance['oracle']['expected'] and acceptance['red_intent_ids']
        assert set(acceptance['source_refs']).issubset(active[ids[0]]['source_refs'])
        assert all(acceptance['acceptance_id'] in failures[fid]['acceptance_ids']
                   for fid in acceptance['red_intent_ids'])
    assert covered == set(active)


def test_package_b_current_mapping_keeps_every_original_case_and_executable_witness():
    import ast
    mapping = json.loads((ROOT / '.agents/skill-baselines/package-b-current-coverage.v1.json').read_text())
    original = ast.parse((ROOT / 'scripts/sc/tests/test_skill_quality_package_b.py').read_text())
    names = {n.name for n in original.body if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')}
    rows = mapping['cases']
    assert len(rows) == len(names) == 77 and {r['original_case'] for r in rows} == names
    from scripts.skill_baseline_catalog import load_policy
    policy = load_policy(json.loads((ROOT / '.agents/skill-baselines/policy.v1.json').read_text()))
    suites = {t for skill in policy['skills'].values() for t in skill['suites']}
    live = [r for r in rows if r['classification'] == 'current-unmodified']
    assert len(live) == 30
    migrated = {'test_authority_inputs', 'test_predecessor_scope', 'test_source_expression', 'test_accepted_validator', 'test_accepted_predecessor', 'test_authority_drift', 'test_focused_verification', 'test_protected_sources', 'test_canonical_input'}
    assert {row['original_case'] for row in rows if row['original_case'] in migrated} == migrated
    assert all(row['classification'] == 'historical-byte-oracle-with-current-witness'
               for row in rows if row['original_case'] in migrated)
    for row in rows:
        assert row['original_expression'] and row['reason']
        for target in row['current_tests']:
            path, name = target.split('::')
            assert path in suites or target in suites
            parsed = ast.parse((ROOT / path).read_text())
            assert name in {n.name for n in parsed.body if isinstance(n, ast.FunctionDef)}
        if row['classification'] != 'current-unmodified':
            assert any('/tools/tests/' in t or '/scripts/tests/' in t or t.startswith('scripts/sc/tests/')
                       for t in row['current_tests'])


# ADR-0041/0062: frozen requirement bindings stay exact; current validator bytes may evolve.
def _current_package_b_source_inputs():
    import hashlib
    mapping = json.loads((ROOT/'docs/workflows/inputs/package-b-rebuild-20261028-r2/source-map.json').read_text(encoding='utf-8'))
    canonical = ROOT/mapping['canonical_path']
    assert hashlib.sha256(canonical.read_bytes()).hexdigest() == mapping['canonical_sha256']
    source = package_b._intent_file('source-index.v1.json')
    assert len(source['entries']) == 6
    for entry in source['entries']:
        path = ROOT/entry['repository_relative_source_path']
        assert entry['source_sha256'] == 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
    return package_b._canonical()


def _current_package_b_authority():
    authority = (ROOT/'docs/adr/ADR-0062-repository-skill-authoring-contract.md').read_text(encoding='utf-8')
    assert any(line.startswith('Status: Accepted.') for line in authority.splitlines())
    assert package_b._all_quality()
    return True


def test_current_protected_bmad_and_chapters_survive_authorized_validator_changes():
    assert package_b._protected_bmad()
    assert package_b._chapters()
    assert _current_package_b_authority()


def test_current_canonical_inputs_keep_all_frozen_source_bindings():
    assert package_b._canonical()
    assert _current_package_b_source_inputs()
    assert _current_package_b_authority()


def test_current_authority_inputs_retain_exact_declared_source_hashes():
    assert _current_package_b_source_inputs()
    source = package_b._intent_file('source-index.v1.json')
    assert {entry['repository_relative_source_path'] for entry in source['entries']} == {
        'docs/workflows/inputs/package-b-rebuild-20261028-r2/requirements.md'}


def test_current_negative_examples_still_reject_missing_primary_routes():
    from copy import deepcopy
    from scripts.sc.skill_quality_examples import validate_examples
    declaration = package_b._declaration(package_b.PACKAGES[0])
    assert validate_examples(declaration) == []
    broken = deepcopy(declaration)
    broken['examples'] = []
    assert validate_examples(broken)
    assert _current_package_b_authority()


def test_current_accepted_validator_has_strict_non_authorizing_results():
    assert _current_package_b_authority()
    for package in package_b.PACKAGES:
        result = validate_package(repository_root=ROOT, package_root=package,
            policy_path='scripts/sc/config/skill-authoring-standard.v1.json', mode='strict')
        assert result['schema'] == 'skill-quality-result.v1' and result['mode'] == 'strict'
        assert result['status'] == 'pass' and result['exit_code'] == 0 and result['authorizes'] == []


def test_current_accepted_predecessor_retains_canonical_requirement_domain():
    assert package_b._canonical()
    assert _current_package_b_source_inputs()
    selected = package_b._slice_intent()
    assert selected['production_owners'] and selected['allowed_write_paths']


def test_current_predecessor_scope_stays_inside_five_declared_packages():
    roots = {package.relative_to(ROOT).as_posix() for package in package_b.PACKAGES}
    selected = package_b._slice_intent()
    assert len(roots) == 5 and selected['production_owners']
    assert all(any(path.startswith(root+'/') for root in roots) and path in selected['allowed_write_paths']
               for path in selected['production_owners'])
    assert all(any(path.startswith(root+'/') for root in roots)
               or path == 'scripts/sc/tests/test_skill_quality_package_b.py' for path in selected['allowed_write_paths'])


def test_current_authority_version_drift_is_rejected(tmp_path):
    from scripts.sc.tests.skill_quality_support import dependency_package, write_contract
    root, package, contract = dependency_package(tmp_path)
    contract['standard_version'] = '999.0'
    write_contract(package, contract)
    result = validate_package(repository_root=root, package_root=package,
        policy_path='scripts/sc/config/skill-authoring-standard.v1.json', mode='strict')
    assert result['status'] == 'fail' and result['exit_code'] == 1 and result['authorizes'] == []
    assert result['diagnostics']


def test_current_source_expression_preserves_canonical_mapping_identity():
    mapping = json.loads((ROOT/'docs/workflows/inputs/package-b-rebuild-20261028-r2/source-map.json').read_text(encoding='utf-8'))
    assert mapping['canonical_path'] == 'docs/workflows/inputs/package-b-rebuild-20261028-r2/requirements.md'
    assert _current_package_b_source_inputs()
