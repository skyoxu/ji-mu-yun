"""ADR-0041: explicit RED-role repair retains valid source/test bindings."""
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0,str(ROOT / 'scripts/vdd'))
from compile_plan import semantic_compiler as sc
from quick_dev_handoff import repair_runtime_red_bindings, semantic_projection
import quick_dev_handoff as handoff


def original():
    return json.loads((ROOT / 'execution-plans/2026-08-06-skill-authoring-standard/dependency-atomic-plan-03/semantic-plan-bundle.v1.json').read_text())


def test_explicit_runtime_role_keeps_current_0806_test_surface(tmp_path):
    prior=original()
    aids={'A-865B68436F68','A-95303CCF0FE6'}
    selected=[f['failure_intent_id'] for f in prior['failure_intents'] if set(f['acceptance_ids']) & aids and f['failure_family']!='expected-red']
    # Isolate the historical valid handoff from later deliberate assertion-ID
    # repairs. This fixture exercises static binding admission, not test proof.
    acceptance={a['acceptance_id']:a for a in prior['acceptances']}
    by_path={}
    for item in prior['slices']:
        for path in item['execution_snapshot_paths']:
            by_path.setdefault(path,set()).update(marker for aid in item['acceptance_ids'] for marker in acceptance[aid]['assertion_ids'])
    for relative,markers in by_path.items():
        path=tmp_path/relative;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('import pytest\n'+''.join('@pytest.mark.cer_assertion('+repr(marker)+')\ndef test_binding_'+str(index)+'(): pass\n' for index,marker in enumerate(sorted(markers))))
    result,delta=repair_runtime_red_bindings(prior,'scripts/sc/tests/skill-quality',tmp_path,selected)
    assert semantic_projection(result)==semantic_projection(prior)
    for before,after in zip(prior['slices'],result['slices']):
        assert before['execution_snapshot_paths']==after['execution_snapshot_paths']
        assert before['planned_new_files']==after['planned_new_files']
    assert [c['validation_commands'] for c in result['agent_contexts']]==[c['validation_commands'] for c in prior['agent_contexts']]
    old={f['failure_intent_id'] for f in prior['failure_intents']}
    added=[f for f in result['failure_intents'] if f['failure_intent_id'] not in old]
    assert len(added)==len(selected)
    assert all(set(f['acceptance_ids'])<=aids for f in added)
    assert delta['execution_binding_repair']['retained_current_bindings'] is True


def test_current_and_legacy_source_identity_shapes_remain_exact():
    entries=[{'source_ref':'req.md#A01'}]
    legacy={'entries':entries,'sha256':sc.sha256_value(entries)}
    current={'entries':entries,'companions':[]}
    current['sha256']=sc.sha256_value({'entries':entries,'companions':[]})
    assert handoff.source_index_identity(legacy)==legacy['sha256']
    assert handoff.source_index_identity(current)==current['sha256']
    changed=deepcopy(current);changed['companions']=[{'source_ref':'unreviewed.md'}]
    assert handoff.source_index_identity(changed)!=current['sha256']


def test_textual_prerequisites_are_not_invented_slice_edges():
    prior=original()
    result=handoff._project_slice_dependencies(deepcopy(prior))
    assert result['obligations']==prior['obligations']
    assert all(not s['depends_on'] for s in result['slices'])



def test_multi_file_partial_authoring_checks_each_files_own_markers(tmp_path):
    # Each file contains a known parameter from another slice sharing that file.
    # The current slice may still author its missing marker; a.py's marker must
    # never be compared against b.py's narrower marker domain.
    prior={'behavior_routing':{},'failure_intents':[], 'obligations':[],
           'acceptances':[], 'slices':[], 'agent_contexts':[]}
    for number,paths in [(1,['a.py','b.py']),(2,['a.py']),(3,['b.py'])]:
        oid='O-'+str(number);aid='A-'+str(number);sid='S'+str(number)
        prior['obligations'].append({'obligation_id':oid,'obligation_kind':'constraint','requirement_type':'Platform'})
        prior['acceptances'].append({'acceptance_id':aid,'obligation_ids':[oid],'assertion_ids':[aid],'red_intent_ids':[]})
        prior['slices'].append({'slice_id':sid,'acceptance_ids':[aid],'production_owners':[],
                               'planned_new_files':paths,'execution_snapshot_paths':paths})
        prior['agent_contexts'].append({'slice_id':sid,'validation_commands':[['python','-m','pytest',*paths]],'forbidden_paths':[]})
    for path,marker in [('a.py','A-2'),('b.py','A-3')]:
        (tmp_path/path).write_text('import pytest\n@pytest.mark.cer_assertion('+repr(marker)+')\ndef test_partial(): pass\n')
    assert handoff.handoff_findings(prior,tmp_path)==[]
    (tmp_path/'b.py').write_text('import pytest\n@pytest.mark.cer_assertion("UNKNOWN")\ndef test_partial(): pass\n')
    assert any('existing-test-assertion-mismatch:b.py' in f for f in handoff.handoff_findings(prior,tmp_path))


def _role_publication_fixture(tmp_path):
    """Anonymous unit publication made by the real native role transformer.

    These scratch review objects exercise provenance, not current admission
    or execution evidence. No slice identity controls the implementation.
    """
    prior = original()
    obligations = {o['obligation_id']: o for o in prior['obligations']}
    acceptances = {a['acceptance_id']: a for a in prior['acceptances']}
    for failure in prior['failure_intents']:
        if failure['failure_family'] == 'expected-red':
            continue
        acceptance = acceptances[failure['acceptance_ids'][0]]
        obligation = obligations[acceptance['obligation_ids'][0]]
        if obligation['obligation_kind'] != 'constraint' or obligation['requirement_type'] == 'Governance':
            continue
        try:
            current, delta = handoff.repair_runtime_red_roles(prior, [failure['failure_intent_id']])
            break
        except ValueError:
            continue
    else:
        raise AssertionError('fixture lacks executable native constraint guard')
    predecessor, publication = tmp_path / 'origin', tmp_path / 'publication'
    original_dir = ROOT / 'execution-plans/2026-08-06-skill-authoring-standard/dependency-atomic-plan-03'
    reviews = {name: json.loads((original_dir / name).read_text(encoding='utf-8')) for name in
               ('source-index.v1.json', 'semantic-alignment.v1.json', 'atomic-recall-alignment.v1.json')}
    for directory, bundle in ((predecessor, prior), (publication, current)):
        sc.atomic_json(directory / 'semantic-plan-bundle.v1.json', bundle)
        sc.atomic_json(directory / 'compiler-state.v1.json', {
            'state': 'plan-ready', 'semantic_plan_sha256': sc.sha256_value(bundle)})
    for name, value in reviews.items():
        sc.atomic_json(predecessor / name, value)
        sc.atomic_json(publication / name, value)
    sc.atomic_json(publication / 'handoff-repair.v1.json', {
        'schema': 'vdd.quick-dev-handoff-repair.v1', 'authorizes': [], 'model_called': False,
        'predecessor': 'origin', 'predecessor_sha256': sc.sha256_value(prior),
        'semantic_plan_sha256': sc.sha256_value(current),
        'semantic_projection_sha256': sc.sha256_value(handoff.semantic_projection(current)),
        'predecessor_review_sha256': {n: sc.sha256_bytes((predecessor / n).read_bytes()) for n in reviews},
        'checks': {name: {'valid': True} for name in
                   ('V0A', 'V2', 'V3A', 'V7', 'semantic-chain', 'final-validation', 'quick-dev-handoff')}, **delta})
    return publication, current, obligation['obligation_id']


def test_native_role_provenance_preserves_eligibility_and_cache_identity(tmp_path):
    import published_runtime_roles as provenance
    import semantic_v3_contract_repair as repair
    from semantic_worker_v3_expected_red_eligibility_patch import _expected_red_eligibility_findings
    publication, bundle, oid = _role_publication_fixture(tmp_path)
    raw = repair.project_published_v3(bundle)
    payload = {'obligations': bundle['obligations']}
    provenance.clear()
    unbound_key = sc._worker_cache_key('v3', payload)
    assert any(oid + '=' in f for f in _expected_red_eligibility_findings('v3', payload, raw))
    try:
        provenance.activate(tmp_path, publication, bundle)
        assert not any(oid + '=' in f for f in _expected_red_eligibility_findings('v3', payload, raw))
        assert sc._worker_cache_key('v3', payload) != unbound_key
        ordinary_v1 = sc._worker_cache_key('v1', payload)
        provenance.clear()
        assert sc._worker_cache_key('v1', payload) == ordinary_v1
        assert sc._worker_cache_key('v3', payload) == unbound_key
    finally:
        provenance.clear()


def test_native_role_provenance_rejects_tamper_missing_guard_and_changed_contract(tmp_path):
    import pytest
    import published_runtime_roles as provenance
    import semantic_v3_contract_repair as repair
    publication, bundle, oid = _role_publication_fixture(tmp_path)
    try:
        provenance.activate(tmp_path, publication, bundle)
        raw = repair.project_published_v3(bundle)
        runtime = next(f for f in raw['failure_intents'] if f['obligation_ids'] == [oid] and f['failure_family'] == 'expected-red')
        obligation = next(o for o in bundle['obligations'] if o['obligation_id'] == oid)
        assert provenance.permits(runtime, oid, raw, obligation)
        changed = deepcopy(raw)
        changed['failure_intents'] = [f for f in changed['failure_intents'] if not (
            f['obligation_ids'] == [oid] and f['failure_family'] != 'expected-red')]
        assert not provenance.permits(runtime, oid, changed, obligation)
        changed = deepcopy(raw)
        next(a for a in changed['acceptances'] if a['obligation_ids'] == [oid])['oracle']['observable'] += ' changed'
        assert not provenance.permits(runtime, oid, changed, obligation)
        changed = deepcopy(raw)
        next(h for h in changed['slice_hints'] if h['obligation_ids'] == [oid])['production_owners'] = ['unreviewed.py']
        assert not provenance.permits(runtime, oid, changed, obligation)
        receipt = publication / 'handoff-repair.v1.json'
        receipt.write_bytes(receipt.read_bytes() + b' ')
        with pytest.raises(ValueError, match='provenance bytes changed'):
            provenance.permits(runtime, oid, raw, obligation)
        with pytest.raises(ValueError, match='provenance bytes changed'):
            provenance.cache_identity()
    finally:
        provenance.clear()


def test_native_role_provenance_reconstruction_and_invocation_scope(tmp_path):
    import published_runtime_roles as provenance
    import semantic_v3_contract_repair as repair
    publication, bundle, oid = _role_publication_fixture(tmp_path)
    try:
        provenance.activate(tmp_path, publication, bundle)
        successor = tmp_path / 'successor'
        sc.atomic_json(successor / 'semantic-plan-bundle.v1.json', bundle)
        sc.atomic_json(successor / 'compiler-state.v1.json', {
            'state': 'plan-ready', 'semantic_plan_sha256': sc.sha256_value(bundle)})
        provenance.publish(successor, bundle)
        assert json.loads((successor / 'runtime-role-provenance.v1.json').read_text())['authorizes'] == []
        provenance.clear()
        provenance.activate(tmp_path, successor, bundle)
        assert provenance.cache_identity()
        @provenance.isolated
        def ordinary_invocation():
            assert provenance.cache_identity() is None
        ordinary_invocation()
        assert provenance.cache_identity()
        repair.reset_published_overlays()
        assert provenance.cache_identity() is None
    finally:
        provenance.clear()


def test_native_role_provenance_rejects_incomplete_native_checks_and_source_review(tmp_path):
    import pytest
    import published_runtime_roles as provenance
    publication, bundle, _oid = _role_publication_fixture(tmp_path)
    receipt = publication / 'handoff-repair.v1.json'
    original_receipt = receipt.read_bytes()
    try:
        value = json.loads(original_receipt)
        value['checks'].pop('V7')
        receipt.write_bytes(sc.canonical_bytes(value))
        with pytest.raises(ValueError, match='handoff receipt invalid'):
            provenance.activate(tmp_path, publication, bundle)
        assert provenance.cache_identity() is None
        receipt.write_bytes(original_receipt)
        review = tmp_path / 'origin' / 'atomic-recall-alignment.v1.json'
        review.write_bytes(review.read_bytes() + b' ')
        with pytest.raises(ValueError, match='review bytes changed'):
            provenance.activate(tmp_path, publication, bundle)
        assert provenance.cache_identity() is None
    finally:
        provenance.clear()


def test_second_native_handoff_retains_both_explicit_runtime_role_origins(tmp_path):
    import published_runtime_roles as provenance
    import semantic_v3_contract_repair as repair
    from semantic_worker_v3_expected_red_eligibility_patch import _expected_red_eligibility_findings
    first, prior, first_oid = _role_publication_fixture(tmp_path)
    obligations = {o['obligation_id']: o for o in prior['obligations']}
    acceptances = {a['acceptance_id']: a for a in prior['acceptances']}
    for failure in prior['failure_intents']:
        if failure['failure_family'] == 'expected-red':
            continue
        acceptance = acceptances[failure['acceptance_ids'][0]]
        obligation = obligations[acceptance['obligation_ids'][0]]
        if obligation['obligation_kind'] != 'constraint' or obligation['requirement_type'] == 'Governance':
            continue
        try:
            current, delta = handoff.repair_runtime_red_roles(prior, [failure['failure_intent_id']])
            break
        except ValueError:
            continue
    else:
        raise AssertionError('fixture lacks a second executable guard')
    second = tmp_path / 'second-publication'
    sc.atomic_json(second / 'semantic-plan-bundle.v1.json', current)
    sc.atomic_json(second / 'compiler-state.v1.json', {
        'state': 'plan-ready', 'semantic_plan_sha256': sc.sha256_value(current)})
    sc.atomic_json(second / 'handoff-repair.v1.json', {
        'schema': 'vdd.quick-dev-handoff-repair.v1', 'authorizes': [], 'model_called': False,
        'predecessor': first.relative_to(tmp_path).as_posix(),
        'predecessor_sha256': sc.sha256_value(prior), 'semantic_plan_sha256': sc.sha256_value(current),
        'semantic_projection_sha256': sc.sha256_value(handoff.semantic_projection(current)),
        'predecessor_review_sha256': {name: sc.sha256_bytes((first / name).read_bytes()) for name in
            ('source-index.v1.json', 'semantic-alignment.v1.json', 'atomic-recall-alignment.v1.json')},
        'checks': {name: {'valid': True} for name in
            ('V0A', 'V2', 'V3A', 'V7', 'semantic-chain', 'final-validation', 'quick-dev-handoff')}, **delta})
    try:
        provenance.activate(tmp_path, second, current)
        findings = _expected_red_eligibility_findings('v3', {'obligations': current['obligations']},
                                                       repair.project_published_v3(current))
        assert not any(first_oid + '=' in f or obligation['obligation_id'] + '=' in f for f in findings)
        assert provenance.cache_identity()
    finally:
        provenance.clear()


import pytest


@pytest.mark.parametrize('changed_input', ['recall-selector', 'obligations'])
def test_native_role_cache_seals_actual_published_recall_inputs(tmp_path, changed_input):
    import published_runtime_roles as provenance
    publication, bundle, _oid = _role_publication_fixture(tmp_path)
    origin = tmp_path / 'origin'
    before = json.loads((origin / 'semantic-plan-bundle.v1.json').read_text(encoding='utf-8'))
    source = json.loads((origin / 'source-index.v1.json').read_text(encoding='utf-8'))
    recall = json.loads((origin / 'atomic-recall-alignment.v1.json').read_text(encoding='utf-8'))
    sc.atomic_json(origin / 'obligations.v1.json', before['obligations'])
    sc.atomic_json(origin / 'reviews/current.json', recall)
    selector = origin / '.compiler-attempts' / ('v4-published-recall-' + sc.sha256_value(before)[7:] + '.json')
    sc.atomic_json(selector, {'semantic_plan_sha256': sc.sha256_value(before),
        'obligations_sha256': sc.sha256_value(before['obligations']),
        'source_index_sha256': source['sha256'],
        'alignment': {'path': 'reviews/current.json', 'sha256': sc.sha256_value(recall)}})
    receipt = publication / 'handoff-repair.v1.json'
    value = json.loads(receipt.read_text(encoding='utf-8'))
    value['predecessor_review_sha256'] = {name: sc.sha256_bytes((origin / name).read_bytes()) for name in
        ('source-index.v1.json', 'semantic-alignment.v1.json', 'reviews/current.json')}
    receipt.write_bytes(sc.canonical_bytes(value))
    try:
        provenance.activate(tmp_path, publication, bundle)
        assert provenance.cache_identity()
        changed = selector if changed_input == 'recall-selector' else origin / 'obligations.v1.json'
        changed.write_bytes(changed.read_bytes() + b' ')
        with pytest.raises(ValueError, match='provenance bytes changed'):
            provenance.cache_identity()
    finally:
        provenance.clear()



@pytest.mark.skipif(sys.platform != 'win32', reason='Win32 extended-path I/O regression')
def test_native_role_cache_seals_obligations_with_long_selector(tmp_path):
    # ADR-0041: the original defect hid a real selector beyond MAX_PATH.
    # Keep ordinary predecessor inputs readable while the selector needs extended I/O.
    long_root = tmp_path / ('x' * max(1, 195 - len(str(tmp_path))))
    long_root.mkdir()
    test_native_role_cache_seals_actual_published_recall_inputs(long_root, 'obligations')
    origin = long_root / 'origin'
    before = json.loads((origin / 'semantic-plan-bundle.v1.json').read_text(encoding='utf-8'))
    selector = origin / '.compiler-attempts' / ('v4-published-recall-' + sc.sha256_value(before)[7:] + '.json')
    assert len(str(selector)) > 260
    assert sc._artifact_io_path(selector).is_file()


def test_failed_published_predecessor_load_clears_previous_role_scope(tmp_path):
    import published_runtime_roles as provenance
    import semantic_v3_contract_repair as repair
    publication, bundle, _oid = _role_publication_fixture(tmp_path)
    try:
        provenance.activate(tmp_path, publication, bundle)
        assert provenance.cache_identity()
        with pytest.raises(ValueError, match='distinct empty successor'):
            repair.load_published_predecessor(publication, publication, tmp_path / 'req.md', tmp_path)
        assert provenance.cache_identity() is None
    finally:
        provenance.clear()


def test_native_role_cache_includes_validator_captured_normative_bytes(tmp_path):
    import published_runtime_roles as provenance
    publication, bundle, _oid = _role_publication_fixture(tmp_path)
    requirements = tmp_path / 'req.md'
    requirements.write_text('A frozen normative fixture.\n', encoding='utf-8')
    inputs = {}
    assert provenance.capture_bytes(tmp_path, requirements, inputs) == requirements.read_bytes()
    try:
        provenance.activate(tmp_path, publication, bundle, validated_inputs=inputs)
        assert provenance.cache_identity()
        requirements.write_text('Changed after native validation.\n', encoding='utf-8')
        with pytest.raises(ValueError, match='provenance bytes changed'):
            provenance.cache_identity()
    finally:
        provenance.clear()
