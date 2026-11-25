"""Physical executions and logical coverage cannot silently substitute each other."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import hashlib,json,sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import skill_baseline as baseline
import skill_baseline_evidence as evidence

def api():
    def fail(message):raise ValueError(message)
    def path(root,logical,**kwargs):
        physical=Path(root)/logical
        if not physical.resolve().is_relative_to(Path(root).resolve()):fail('outside')
        return physical
    def atomic(path,value,**kwargs):
        Path(path).write_bytes(json.dumps(value,sort_keys=True).encode())
    # ADR-0041: use the production bound when reading fixture-owned evidence.
    return SimpleNamespace(SKILLS={'quick-dev':None,'vdd':None},fail=fail,path=path,
        JSON_RECORD_BYTES=baseline.JSON_RECORD_BYTES,
        wire=lambda value:json.dumps(value,sort_keys=True).encode(),
        digest=lambda raw:hashlib.sha256(raw).hexdigest(),atomic=atomic,
        read_json=lambda path:json.loads(Path(path).read_bytes()),_cleanup_io_path=lambda path,**kw:Path(path))

def candidate():
    return {'skills':{name:{'fingerprint':{'sha256':name},'suite_sha256':'suite',
        'suite':{'targets':['tests/test_a.py','tests/test_b.py'],
                 'cases':{'tests/test_a.py::test_case':{'sha':'one'},'tests/test_b.py::test_case':{'sha':'two'}}}}
        for name in ('quick-dev','vdd')}}

def session():
    a=api();c=candidate();profile={'deduplicate_targets':['tests/test_a.py']}
    s={'schema':evidence.SESSION,'candidate':c,'candidate_sha256':a.digest(a.wire(c)),
       'context_sha256':'context','units':{},'execution':profile,'producer_root':'root','executable':'python'}
    s['physical_groups']=evidence.groups(a,c,'context',profile)
    s['coverage_subjects']=evidence.coverage_subjects(a,c)
    s['skills']={k:a.digest(a.wire(v)) for k,v in c['skills'].items()}
    for name,value in c['skills'].items():
        for i,target in enumerate(value['suite']['targets']):
            s['units'][name+':'+str(i)]={'skill':name,'index':i,'target':target,'attempts':[],'state':'pending'}
    for key in s['physical_groups']:
        binding=evidence.binding(a,s,{'root':'root','executable':'python'},key,0)
        s['units'][key].update(attempts=[{'binding':binding,'outcome':'passed','nonce':key}],state='passed')
    evidence.synchronize(s);s['prior_failed_attempts']=0
    return a,s

def test_one_physical_execution_covers_only_exact_declared_obligations():
    a,s=session()
    assert len(s['physical_groups'])==3 and len(s['units'])==4
    assert s['units']['quick-dev:0']['attempts']==s['units']['vdd:0']['attempts']
    assert evidence.verify_certificate(a,s)==s

@pytest.mark.parametrize('tamper',['missing','alias','nonce','binding','case'])
def test_physical_contract_refuses_forged_coverage_or_identity(tamper):
    a,s=session()
    if tamper=='missing':del s['units']['vdd:0']
    elif tamper=='alias':s['units']['vdd:0']['attempts']=[]
    elif tamper=='nonce':s['units']['quick-dev:1']['attempts'][0]['nonce']='quick-dev:0'
    elif tamper=='binding':s['units']['vdd:1']['attempts'][0]['binding']['coverage_obligations']+=['invented:1']
    elif tamper=='case':s['coverage_subjects']['vdd']['case_digests']['tests/test_a.py']='different'
    with pytest.raises(ValueError):evidence.verify_certificate(a,s)

def test_immutable_shared_candidate_and_compact_session_are_bound(tmp_path):
    a,s=session();reference=evidence.store_candidate(a,tmp_path,s['candidate'])
    assert evidence.store_candidate(a,tmp_path,s['candidate'])==reference
    s['candidate_ref']=reference
    evidence.write_session(a,tmp_path,tmp_path/'session.json',s)
    assert 'candidate' not in a.read_json(tmp_path/'session.json')
    assert evidence.read_session(a,tmp_path,'session.json')['candidate']==s['candidate']
    (tmp_path/reference['path']).write_text('{}')
    with pytest.raises(ValueError,match='shared-candidate-corrupt'):evidence.read_session(a,tmp_path,'session.json')

def test_failures_are_counted_physically_and_proof_claims_bind_each_obligation():
    a,s=session();attempt=s['units']['quick-dev:0']['attempts'][0]
    attempt['outcome']='failed'
    evidence.synchronize(s)
    assert evidence.failed_count(s)==1
    row={'target':'tests/test_a.py','nonce':attempt['nonce'],
         'physical_execution_id':attempt['binding']['physical_execution_id'],'coverage_obligation':'vdd:0'}
    assert evidence.verify_proof_claim(a,s,{'skill':'vdd'},0,row,{'frozen':attempt['binding']}) is None
    row['coverage_obligation']='quick-dev:0'
    with pytest.raises(ValueError):evidence.verify_proof_claim(a,s,{'skill':'vdd'},0,row,{'frozen':attempt['binding']})


# ADR-0041/ADR-0062, Story 1.1: catalog declarations confer no admission.
def catalog_api():
    import skill_baseline_catalog
    return skill_baseline_catalog


def assert_catalog_historical_mapping(catalog, raw, consumer):
    originals = [o for o in catalog.obligations(raw, consumer) if 'legacy_key' in o]
    selectors = [o['legacy_selector'] for o in originals]
    expected = raw['catalog']['migration']['suite_sha256'][consumer]
    # ADR-0041: migration hashes bind the immutable original suite prefix.
    # Later append-only legacy aliases retain IDs without rewriting provenance.
    assert any(hashlib.sha256(catalog.canonical(selectors[:size])).hexdigest() == expected
               for size in range(len(selectors) + 1))
    assert {o['legacy_key'] for o in originals} == {
        consumer + ':' + str(i) for i in range(len(selectors))}
    return originals



@pytest.mark.parametrize('consumer', ['quick-dev', 'vdd'])
@pytest.mark.parametrize('defect', ['rewrite', 'drop', 'reorder'])
def test_catalog_historical_mapping_rejects_changed_original_aliases(consumer, defect):
    # ADR-0041: source provenance remains strict when current aliases grow.
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    claims = sorted((claim for row in raw['catalog']['targets'] for claim in row['consumers']
                     if claim['consumer'] == consumer and 'legacy_key' in claim),
                    key=lambda claim: claim['legacy_index'])
    if defect == 'rewrite':
        claims[0]['legacy_selector'] = 'tests/test_rebound_original.py'
    elif defect == 'drop':
        for field in ('legacy_key', 'legacy_index', 'legacy_selector'):
            claims[0].pop(field)
    else:
        claims[0]['legacy_selector'], claims[1]['legacy_selector'] = (
            claims[1]['legacy_selector'], claims[0]['legacy_selector'])
    with pytest.raises(AssertionError):
        assert_catalog_historical_mapping(catalog, raw, consumer)


def test_catalog_source_delivery_preserves_every_legacy_obligation():
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    assert raw['schema'] == catalog.POLICY_V2
    assert all('suites' not in row for row in raw['skills'].values())
    loaded = catalog.load_policy(raw)
    for consumer in raw['catalog']['migration']['suite_sha256']:
        # Provenance covers immutable historical aliases, not current locations.
        assert_catalog_historical_mapping(catalog, raw, consumer)
        # Current roles may evolve with explicit evidence; history stays locatable.
    components = catalog.component_policy(raw)
    for consumer, component in components['skills'].items():
        expected = [o['selector'] for o in catalog.obligations(raw, consumer) if 'component_index' in o]
        assert set(component['targets']) == set(expected)
        assert 'targets' not in raw['catalog']['components']['skills'][consumer]
    assert not catalog.diagnostics(raw, root)


def test_catalog_reordering_preserves_ids_and_compatibility_views():
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    reordered = deepcopy(raw)
    reordered['catalog']['targets'].reverse()
    for row in reordered['catalog']['targets']:
        row['consumers'].reverse()
    assert catalog.load_policy(raw) == catalog.load_policy(reordered)
    assert catalog.component_policy(raw) == catalog.component_policy(reordered)
    assert catalog.obligations(raw, 'vdd') == catalog.obligations(reordered, 'vdd')


@pytest.mark.parametrize('defect', ['target-id', 'selector', 'obligation', 'legacy-index',
                                  'unknown-version', 'parallel-inventory', 'unclassified',
                                  'invalid-id', 'unknown-component-version'])
def test_catalog_rejects_ambiguous_or_unversioned_declarations(defect):
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    rows = raw['catalog']['targets']
    if defect == 'target-id':
        rows[1]['target_id'] = rows[0]['target_id']
    elif defect == 'selector':
        rows[1]['selector'] = rows[0]['selector']
    elif defect == 'obligation':
        rows[1]['consumers'][0]['obligation_id'] = rows[0]['consumers'][0]['obligation_id']
    elif defect == 'legacy-index':
        owner = rows[0]['consumers'][0]['consumer']
        other = next(r for r in rows[1:] if any(c['consumer'] == owner for c in r['consumers']))
        obligation = next(c for c in other['consumers'] if c['consumer'] == owner)
        obligation['legacy_index'] = rows[0]['consumers'][0]['legacy_index']
        obligation['legacy_key'] = rows[0]['consumers'][0]['legacy_key']
    elif defect == 'unknown-version':
        raw['schema'] = 'toolchain.skill-baseline-policy.v99'
    elif defect == 'invalid-id':
        rows[0]['target_id'] = 'unstable-array-position-0'
    elif defect == 'unknown-component-version':
        raw['catalog']['components']['schema'] = 'toolchain.runtime-component-policy.v99'
    elif defect == 'parallel-inventory':
        raw['skills']['vdd']['suites'] = ['another/source.py']
    else:
        rows[0]['consumers'][0]['role'] = 'unclassified'
    with pytest.raises(ValueError, match='CATALOG:'):
        catalog.load_policy(raw)


def test_catalog_unknown_and_mixed_owners_cannot_remove_required_edges():
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    row = next(r for r in raw['catalog']['targets'] if len(r['consumers']) == 2)
    consumer = row['consumers'][0]['consumer']
    expected = catalog.obligations(raw, consumer)
    row['actual_owner'] = 'unknown'
    row['dependency_contract']['status'] = 'unknown'
    row['consumers'][0]['relationship'] = 'unknown'
    actual = catalog.obligations(raw, consumer)
    assert all(o['required'] for o in actual)
    assert {o['obligation_id'] for o in actual} == {o['obligation_id'] for o in expected}
    row['required_by'].remove(consumer)
    with pytest.raises(ValueError, match='CATALOG:'):
        catalog.load_policy(raw)


def test_catalog_reports_new_missing_and_unknown_sources_without_pruning(tmp_path):
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    row = deepcopy(raw['catalog']['targets'][0])
    raw['catalog']['targets'].append(row)
    row['selector'] = 'tests/test_new.py::test_missing'
    row['target_id'] = catalog.target_id(row['selector'])
    for c in row['consumers']:
        c['obligation_id'] = catalog.obligation_id(row['target_id'], c['consumer'])
        c.pop('legacy_index', None)
        c.pop('legacy_key', None)
        c.pop('component_index', None)
    row['dependency_contract']['assertion_sources'] = ['tests/test_new.py']
    loaded = catalog.load_policy(raw)
    assert len(catalog.obligations(raw, row['consumers'][0]['consumer'])) > len({
        o['legacy_key'] for o in catalog.obligations(raw, row['consumers'][0]['consumer']) if 'legacy_key' in o})
    assert row['selector'] in loaded['skills'][row['consumers'][0]['consumer']]['suites']
    assert 'missing-source' in {d['code'] for d in catalog.diagnostics(raw, tmp_path)}
    source = tmp_path / 'tests/test_new.py'
    source.parent.mkdir()
    source.write_text('def test_present(): pass\n', encoding='utf-8')
    assert 'missing-selector' in {d['code'] for d in catalog.diagnostics(raw, tmp_path)}
    source.write_text('def test_missing(): pass\n', encoding='utf-8')
    assert 'missing-selector' not in {d['code'] for d in catalog.diagnostics(raw, tmp_path)}
    assert 'unknown-dependencies' in {d['code'] for d in catalog.diagnostics(raw, tmp_path, include_unknown=True)}


def test_catalog_legacy_policy_is_unchanged_and_unknown_component_version_fails():
    catalog = catalog_api()
    legacy = {'schema': catalog.POLICY_V1, 'skills': {'fixture': {'suites': ['tests/test_a.py']}}}
    assert catalog.load_policy(legacy) == legacy
    assert catalog.load_policy(legacy) is not legacy
    with pytest.raises(ValueError, match='CATALOG:'):
        catalog.load_policy({'schema': catalog.POLICY_V2, 'catalog': {'schema': 'unknown'}})



def test_catalog_semantic_identity_survives_selector_relocation():
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    row = next(r for r in raw['catalog']['targets']
               if r['selector'] not in raw['regression_execution']['parallel_targets']
               and r['selector'] not in raw['regression_execution']['deduplicate_targets'])
    ids = (row['target_id'], [c['obligation_id'] for c in row['consumers']])
    historical = [(c.get('legacy_key'), c.get('legacy_selector')) for c in row['consumers']]
    migration = deepcopy(raw['catalog']['migration'])
    row['selector'] = 'tests/test_relocated_semantics.py::test_same_contract'
    loaded = catalog.load_policy(raw)
    assert (row['target_id'], [c['obligation_id'] for c in row['consumers']]) == ids
    for c in row['consumers']:
        current = next(o for o in catalog.obligations(raw, c['consumer'])
                       if o['obligation_id'] == c['obligation_id'])
        assert current['target_id'] == ids[0] and current['selector'] == row['selector']
        assert row['selector'] in loaded['skills'][c['consumer']]['suites']
        # Run the same permanent provenance assertion after current relocation.
        assert_catalog_historical_mapping(catalog, raw, c['consumer'])
    assert [(c.get('legacy_key'), c.get('legacy_selector')) for c in row['consumers']] == historical
    assert raw['catalog']['migration'] == migration



def test_catalog_evidenced_role_change_keeps_historical_obligations_locatable():
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    row = next(r for r in raw['catalog']['targets']
               if all('component_index' not in c for c in r['consumers']))
    claim = row['consumers'][0]
    consumer = claim['consumer']
    identity = claim['obligation_id']
    source = 'scripts/tests/test_skill_baseline_evidence.py'
    claim.update(role='incidental', relationship='unrelated', unrelated_evidence={
        'source': source + '::test_catalog_evidenced_role_change_keeps_historical_obligations_locatable',
        'source_sha256': hashlib.sha256((root / source).read_bytes()).hexdigest(),
        'reason': 'Controlled declaration fixture; no production classification is changed.'})
    row['required_by'].remove(consumer)
    loaded = catalog.load_policy(raw)
    current = next(o for o in catalog.obligations(raw, consumer) if o['obligation_id'] == identity)
    assert current['role'] == 'incidental' and not current['required']
    assert row['selector'] in loaded['skills'][consumer]['suites']
    assert_catalog_historical_mapping(catalog, raw, consumer)
    del claim['unrelated_evidence']
    with pytest.raises(ValueError, match='CATALOG:unproved-incidental-edge'):
        catalog.load_policy(raw)



def review_catalog():
    catalog = catalog_api()
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / catalog.POLICY_PATH).read_bytes())
    execution = raw['regression_execution']
    registered = set().union(*(set(execution[k]) for k in
                              ('parallel_targets', 'deduplicate_targets', 'independent_targets')))
    row = next(r for r in raw['catalog']['targets'] if r['selector'] not in registered
               and all('component_index' not in c for c in r['consumers']))
    return catalog, raw, row


def test_catalog_review_registered_required_edge_needs_claim_but_interfaces_are_allowed():
    catalog, raw, row = review_catalog()
    other = next(n for n in raw['skills'] if n not in row['required_by'])
    row['required_by'].append('interface:collector-interpretation')
    catalog.load_policy(raw)
    row['required_by'].append(other)
    with pytest.raises(ValueError, match='CATALOG:required-consumer-without-obligation'):
        catalog.load_policy(raw)


@pytest.mark.parametrize('defect', ['boolean', 'text', 'blank-reason', 'remote-source',
                                  'parent-source', 'empty-selector', 'invalid-hash'])
def test_catalog_review_incidental_evidence_requires_source_hash_and_reason(defect):
    catalog, raw, row = review_catalog()
    root = Path(__file__).resolve().parents[2]
    claim = row['consumers'][0]
    claim.update(role='incidental', relationship='unrelated')
    row['required_by'].remove(claim['consumer'])
    source = 'scripts/tests/test_skill_baseline_evidence.py'
    declaration = {'source': source,
                   'source_sha256': hashlib.sha256((root / source).read_bytes()).hexdigest(),
                   'reason': 'Controlled source-bound classification declaration.'}
    claim['unrelated_evidence'] = declaration
    catalog.load_policy(raw)
    if defect == 'boolean':
        claim['unrelated_evidence'] = True
    elif defect == 'text':
        claim['unrelated_evidence'] = 'arbitrary prose is not a source locator'
    elif defect == 'blank-reason':
        declaration['reason'] = '   '
    elif defect == 'remote-source':
        declaration['source'] = 'https://example.invalid/test.py'
    elif defect == 'parent-source':
        declaration['source'] = '../test_outside.py'
    elif defect == 'empty-selector':
        declaration['source'] += '::'
    else:
        declaration['source_sha256'] = 'not-a-source-hash'
    with pytest.raises(ValueError, match='CATALOG:unproved-incidental-edge'):
        catalog.load_policy(raw)


def test_catalog_review_unknown_environment_and_isolation_are_informational(tmp_path):
    catalog, raw, row = review_catalog()
    row['selector'] = 'tests/test_profile_boundary.py'
    row['dependency_contract']['status'] = 'complete'
    source = tmp_path / row['selector']
    source.parent.mkdir(parents=True)
    source.write_text('def test_present(): pass\n', encoding='utf-8')
    selected = lambda reports: [d for d in reports if d['target_id'] == row['target_id']]
    assert selected(catalog.diagnostics(raw, tmp_path)) == []
    codes = {d['code'] for d in selected(catalog.diagnostics(raw, tmp_path, include_unknown=True))}
    assert codes == {'unknown-environment', 'unknown-isolation'}
    assert row['selector'] in catalog.load_policy(raw)['skills'][row['consumers'][0]['consumer']]['suites']


def test_catalog_review_inherited_selector_requires_native_confirmation(tmp_path):
    catalog, raw, row = review_catalog()
    source = tmp_path / 'tests/test_inherited_boundary.py'
    source.parent.mkdir(parents=True)
    source.write_text('raise RuntimeError("must not import diagnostics source")\n'
                      'class Base:\n    def test_inherited(self): pass\n'
                      'class TestInherited(Base): pass\nclass TestPlain: pass\n', encoding='utf-8')
    row['selector'] = 'tests/test_inherited_boundary.py::TestInherited::test_inherited'
    selected = lambda: [d for d in catalog.diagnostics(raw, tmp_path) if d['target_id'] == row['target_id']]
    assert [(d['code'], d['selector']) for d in selected()] == [('unresolved-selector', row['selector'])]
    row['selector'] = 'tests/test_inherited_boundary.py::TestPlain::test_absent'
    assert {d['code'] for d in selected()} == {'missing-selector'}
    row['selector'] = 'tests/test_inherited_boundary.py::TestAbsent::test_absent'
    assert {d['code'] for d in selected()} == {'missing-selector'}


@pytest.mark.parametrize('alias', ['./tests/test_alias.py', 'tests//test_alias.py',
                                'tests/./test_alias.py'])
def test_catalog_review_rejects_noncanonical_source_aliases(alias):
    catalog, raw, row = review_catalog()
    row['selector'] = 'tests/test_alias.py::test_case'
    catalog.load_policy(raw)
    row['selector'] = alias + '::test_case'
    with pytest.raises(ValueError, match='CATALOG:unsafe-selector'):
        catalog.load_policy(raw)


# ADR-0041: even an exact fresh or FROZEN identity cannot excuse known absence.
@pytest.mark.parametrize('mode', ['fresh','frozen','reused'])
def test_unavailable_inputs_reject_broad_snapshot_fallbacks(monkeypatch, mode):
    a=api()
    contract={'schema':evidence.INPUT_UNAVAILABLE,'complete':False,
        'reasons':['distribution-unavailable:absent'],
        'unavailable':[{'kind':'distribution','name':'absent','cause':'environment'}]}
    obligation={'obligation_id':'o','target_id':'t','required_by':['quick-dev'],
        'input_contract':contract,'execution_context':{}}
    binding={'run_id':'r','candidate_sha256':'c','coverage_request_id':'p','attempt_id':'a'}
    row={'target_id':'t','required_by':['quick-dev'],
         'consumers':[{'consumer':'quick-dev','obligation_id':'o','execution_context':{}}]}
    value={'schema':evidence.ATTEMPT,'binding':binding,
           'groups':{'g':{'members':['o'],'row':row,'input_contract':contract}}}
    if mode=='frozen':
        from skill_baseline_native_bridge import ATTEMPT,FROZEN
        value['schema']=ATTEMPT;binding['budget_owner']={'origin':{'current_mode':FROZEN}}
    monkeypatch.setattr(evidence,'verify_attempt',lambda *args:value)
    plan={'coverage_request_id':'p'}
    run={'run_id':'r','candidate_sha256':'c'} if mode!='reused' else None
    result=evidence.claim(a,Path('.'),plan,obligation,{'path':'attempt','sha256':'sealed'},current_run=run)
    assert result['evidence_state']=='incomplete' and result['cause']=='environment'
    assert result['reasons']==contract['reasons'] and result['next_action']=='restore-declared-inputs'
    assert result['origin']==('reused' if mode=='reused' else 'fresh')
    assert result['references'][0]=={'path':'attempt','sha256':'sealed'}


@pytest.mark.parametrize('schema', ['toolchain.regression-input-unavailable.v99','toolchain.regression-input-contract.v99'])
def test_input_availability_rejects_unknown_versions(schema):
    with pytest.raises(ValueError,match='unknown-input-schema'):
        evidence.inputs_unavailable(api(),{'schema':schema,'complete':False})


# ADR-0041: extraction metadata alone cannot become new executable behavior.
def test_legacy_assertion_representation_keeps_semantic_and_body_identity():
    old={'semantic_sha256':'same','body':['helper(value)'],'signature':'args',
        'decorators':[],'can_append_assertions':True,'assertions':[]}
    new=dict(old,assertions=['value'])
    assert evidence.case_inputs_equal(old,new)
    assert not evidence.case_inputs_equal(old,dict(new,body=['helper(other)']))
    assert not evidence.case_inputs_equal(old,dict(new,semantic_sha256='changed'))


@pytest.mark.parametrize('reads_owner',[False,True])
def test_legacy_applicability_retains_real_owner_dependencies(tmp_path,reads_owner):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    if reads_owner:
        source=root/'tests/test_feature.py'
        source.write_text(source.read_text(encoding='utf-8')+chr(10)+'import skill_baseline_evidence'+chr(10),encoding='utf-8')
    row=baseline.read_json(root/baseline.POLICY)['catalog']['targets'][1]
    old=evidence.input_contract(baseline,root,row)
    owner=root/'scripts/skill_baseline_evidence.py'
    owner.write_text(owner.read_text(encoding='utf-8')+chr(10)+'# reader-only successor'+chr(10),encoding='utf-8')
    current=evidence.input_contract(baseline,root,row)
    assert old!=current
    assert evidence.contracts_compatible(baseline,root,old,current,row) is (not reads_owner)


def test_legacy_success_unknown_reference_version_refuses_before_read():
    import skill_baseline as baseline
    with pytest.raises(ValueError,match='unknown-original-reference'):
        evidence.verify_attempt(baseline,Path('.'),{'schema':'toolchain.legacy-success-reference.v99'})


def test_legacy_collector_projection_rejects_changed_result_or_observer():
    root=Path(__file__).resolve().parents[2]
    source=(root/'scripts/skill_case_collector.py').read_text(encoding='utf-8')
    original=evidence._collector_semantics(source)
    assert original
    assert evidence._collector_semantics(source.replace('self._finished = False','self._finished = True'))!=original
    assert evidence._collector_semantics(source.replace('import os,sys','import os,sys,time')) is None
    assert evidence._collector_semantics(source.replace('import re','import re as changed_re'))!=original
    assert evidence._collector_semantics(source.replace('except ImportError:','except Exception:'))!=original
    owned=(root/'.agents/skills/quick-dev-tdd-adapter/tools/pytest_case_collector.py').read_text(encoding='utf-8')
    assert evidence._collector_semantics(owned)==original


def test_complete_contract_without_collector_declaration_still_checks_collector(tmp_path):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    row=baseline.read_json(root/baseline.POLICY)['catalog']['targets'][1]
    assert row['dependency_contract']['status']=='complete'
    assert not row['dependency_contract'].get('collector_rules')
    old=evidence.input_contract(baseline,root,row)
    collector=root/'scripts/skill_case_collector.py'
    source=collector.read_text(encoding='utf-8')
    collector.write_text(source.replace('self._finished = False','self._finished = True'),encoding='utf-8')
    current=evidence.input_contract(baseline,root,row)
    assert not evidence.contracts_compatible(baseline,root,old,current,row)


@pytest.mark.parametrize('mutation',['arguments','location'])
def test_legacy_collector_projection_preserves_unapproved_runtime_calls(mutation):
    root=Path(__file__).resolve().parents[2]
    source=(root/'scripts/skill_case_collector.py').read_text(encoding='utf-8')
    original=evidence._collector_semantics(source)
    if mutation=='arguments':
        changed=source.replace('self._runtime(config)','self._runtime(config.pluginmanager.unregister(None) or config)')
    else:
        changed=source.replace('        self._runtime(config)'+chr(10),'').replace(
            '        self._runtime(session.config)',
            '        self._runtime(config)'+chr(10)+'        self._runtime(session.config)')
    assert changed!=source
    assert evidence._collector_semantics(changed)!=original


@pytest.mark.parametrize('selection',['addopts','plugins','absent'])
def test_legacy_real_original_requires_proven_startup_environment(monkeypatch,selection,legacy_success_original):
    import skill_baseline as baseline
    fixture=legacy_success_original;root=fixture['root'];selector=fixture['selector'];reference=fixture['reference']
    monkeypatch.delenv('PYTEST_ADDOPTS',raising=False);monkeypatch.delenv('PYTEST_PLUGINS',raising=False)
    if selection=='addopts':monkeypatch.setenv('PYTEST_ADDOPTS','--maxfail=1')
    if selection=='plugins':monkeypatch.setenv('PYTEST_PLUGINS','controlled_unknown_plugin')
    assert evidence.verify_attempt(baseline,root,reference)['outcome']=='passed'
    plan=evidence.plan(baseline,root,['quick-dev','vdd'],[selector],workers=1,batch=False)
    obligation=next(iter(plan['obligations'].values()))
    item=evidence.claim(baseline,root,plan,obligation,reference,live=True)
    if selection=='absent':assert item['evidence_state']=='passed'
    else:assert item['evidence_state']=='incomplete' and 'legacy-startup-environment-changed' in item['reasons']


@pytest.mark.parametrize('observation',['same','changed','absent','partial'])
def test_legacy_startup_environment_uses_bound_selected_values(tmp_path,observation):
    values={key:None for key in ('PYTEST_DISABLE_PLUGIN_AUTOLOAD','PYTEST_ADDOPTS',
        'PYTEST_PLUGINS','PYTHONPATH','PYTHONHOME','PYTHONHASHSEED','PYTHONCASEOK','PATH')}
    values['PATH']='source-controlled-path'
    current={'profile':{'environment_keys':[]},
        'environment':{'environment_sha256':api().digest(api().wire(values))}}
    import os
    binding={'producer_root':str(tmp_path/'producer'),'executable':sys.executable}
    observed=dict(values)
    observed['PATH']=str(Path(binding['executable']).parent)+os.pathsep+values['PATH']
    observed['PYTHONPATH']=str(Path(binding['producer_root'])/'scripts')+os.pathsep
    if observation=='changed':observed['PYTEST_PLUGINS']='different_plugin'
    if observation=='partial':del observed['PYTEST_ADDOPTS']
    report={} if observation=='absent' else {'runtime':{
        'schema':'toolchain.pytest-runtime-observation.v1','startup_environment':observed}}
    file=tmp_path/'logs/report.json';file.parent.mkdir();file.write_bytes(api().wire(report))
    original={'binding':binding,'artifacts':{'case-report.json':{'path':'logs/report.json',
        'sha256':api().digest(file.read_bytes())}}}
    result=evidence._legacy_startup_environment(api(),tmp_path,original,current)
    assert result==([] if observation=='same' else ['legacy-startup-environment-changed']
        if observation=='changed' else ['legacy-environment-metadata-insufficient'])
    file.write_bytes(api().wire({'runtime':{}}))
    with pytest.raises(ValueError,match='frozen-reference-changed'):
        evidence._legacy_startup_environment(api(),tmp_path,original,current)


# ADR-0041: interface controls are not native proof substitutes.
@pytest.mark.parametrize('tail',[None,'','parent-tail'])
def test_legacy_startup_recipe_compares_parent_stage_without_live_reads(tmp_path,tail):
    import os
    binding={'producer_root':str(tmp_path/'old-producer'),'executable':str(tmp_path/'old-python/python.exe')}
    values={key:None for key in ('PYTEST_DISABLE_PLUGIN_AUTOLOAD','PYTEST_ADDOPTS',
        'PYTEST_PLUGINS','PYTHONPATH','PYTHONHOME','PYTHONHASHSEED','PYTHONCASEOK','PATH')}
    values.update(PATH=tail,PYTHONPATH=tail)
    child=dict(values)
    for key,prefix in [('PATH',str(Path(binding['executable']).parent)),
        ('PYTHONPATH',str(Path(binding['producer_root'])/'scripts'))]:
        child[key]=prefix+os.pathsep+(tail or '')
    report={'runtime':{'schema':'toolchain.pytest-runtime-observation.v1','startup_environment':child}}
    file=tmp_path/'logs/report.json';file.parent.mkdir();file.write_bytes(api().wire(report))
    original={'binding':binding,'artifacts':{'case-report.json':{'path':'logs/report.json','sha256':api().digest(file.read_bytes())}}}
    current={'profile':{'environment_keys':[]},'environment':{'environment_sha256':api().digest(api().wire(values))}}
    assert evidence._legacy_startup_environment(api(),tmp_path,original,current)==[]
    child['PATH']='unbound-prefix'+os.pathsep+child['PATH']
    file.write_bytes(api().wire(report));original['artifacts']['case-report.json']['sha256']=api().digest(file.read_bytes())
    assert evidence._legacy_startup_environment(api(),tmp_path,original,current)==['legacy-startup-environment-changed']


@pytest.mark.parametrize('change',['delete','new-import'])
def test_contract_compatibility_uses_sealed_closure_after_source_changes(tmp_path,change):
    import skill_baseline as baseline
    from scripts.tests.test_skill_baseline_physical_native import orchestration_root
    root=orchestration_root(tmp_path/'repo',bootstrap=False)
    row=baseline.read_json(root/baseline.POLICY)['catalog']['targets'][1]
    old=evidence.input_contract(baseline,root,row)
    owner=root/'scripts/skill_baseline_evidence.py'
    owner.write_text(owner.read_text(encoding='utf-8')+chr(10)+'# producer-only provenance'+chr(10),encoding='utf-8')
    sealed=evidence.input_contract(baseline,root,row)
    assert old!=sealed
    if change=='delete':(root/'tests/test_feature.py').unlink()
    else:
        source=root/'tests/test_feature.py'
        source.write_text(source.read_text(encoding='utf-8')+chr(10)+'import newly_local'+chr(10),encoding='utf-8')
        (root/'tests/newly_local.py').write_text('VALUE=1'+chr(10),encoding='utf-8')
    assert evidence.contracts_compatible(baseline,root,old,sealed,row)
    legacy=dict(sealed);legacy.pop('target_files')
    assert not evidence.contracts_compatible(baseline,root,old,legacy,row)


def test_legacy_discovery_skips_unrelated_missing_candidate_but_refuses_relevant(tmp_path):
    import skill_baseline as baseline
    folder=tmp_path/'logs/frozen-regression-origins';folder.mkdir(parents=True)
    reference={'path':'logs/frozen-regression-inputs/missing.json','sha256':'missing','candidate_sha256':'missing'}
    raw={'schema':evidence.SESSION,'candidate_ref':reference,'units':{'unrelated:0':{'target':'tests/test_other.py'}}}
    session=tmp_path/'logs/session.json';session.write_bytes(baseline.wire(raw))
    (folder/'origin.json').write_bytes(baseline.wire({'session':'logs/session.json'}))
    assert evidence.legacy_successes(baseline,tmp_path,'tests/test_selected.py')==[]
    raw['units']['unrelated:0']['target']='tests/test_selected.py';session.write_bytes(baseline.wire(raw))
    with pytest.raises((ValueError,OSError)):
        evidence.legacy_successes(baseline,tmp_path,'tests/test_selected.py')


@pytest.mark.parametrize('missing',['definition','configure-call','finish-call','initialization'])
def test_legacy_collector_requires_complete_observation_structure(missing):
    import ast
    source=(Path(__file__).resolve().parents[2]/'scripts/skill_case_collector.py').read_text(encoding='utf-8')
    original=evidence._collector_semantics(source);tree=ast.parse(source)
    klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Collector')
    if missing=='definition':klass.body=[n for n in klass.body if getattr(n,'name',None)!='_runtime']
    else:
        method=next(n for n in klass.body if getattr(n,'name',None)=={'configure-call':'pytest_configure','finish-call':'pytest_sessionfinish','initialization':'__init__'}[missing])
        if missing=='initialization':method.body=[n for n in method.body if not (isinstance(n,ast.Assign) and any(isinstance(t,ast.Attribute) and t.attr=='runtime' for t in n.targets))]
        else:method.body=[n for n in method.body if not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and getattr(n.value.func,'attr',None)=='_runtime')]
    assert evidence._collector_semantics(ast.unparse(tree))!=original


def test_legacy_claim_preserves_nonempty_execution_context_refusal(tmp_path,monkeypatch):
    contract={'schema':evidence.INPUT_CONTRACT,'complete':True,'cases':{}}
    obligation={'obligation_id':'o','selector':'tests/test_selected.py','input_contract':contract,'execution_context':{'different':True}}
    report=tmp_path/'report.json';report.write_text('{}',encoding='utf-8')
    original={'binding':{'physical_execution_id':'physical'},'source':{},'artifacts':{n:{'path':'report.json'} for n in ['case-report.json','exit.json']}}
    monkeypatch.setattr(evidence,'verify_legacy_success',lambda *a:original)
    monkeypatch.setattr(evidence,'_legacy_applicability',lambda *a,**k:[])
    monkeypatch.setattr(evidence,'project',lambda *a:{'evidence_state':'passed','nodes':['node'],'phases':['phase'],'reasons':[]})
    plan={'coverage_request_id':'request','physical_groups':{'g':{'members':['o'],'row':{}}}}
    result=evidence.legacy_claim(api(),tmp_path,plan,obligation,{},live=False)
    assert result['evidence_state']=='incomplete' and 'unsupported-execution-context' in result['reasons']


def test_legacy_applicability_binds_extra_declared_collector_rules(tmp_path,monkeypatch):
    source=(Path(__file__).resolve().parents[2]/'scripts/skill_case_collector.py').read_text(encoding='utf-8')
    current={'complete':True,'target_files':{},'files':{'extra_rule.py':'changed'},'cases':{},'namespaces':{},'collector_semantics_version':'module.v1','collector_semantics':evidence._collector_semantics(source),'environment':{'python':'p','platform':'p','executable_sha256':'image','flags':{'optimize':0,'utf8':1},'distributions':{}}}
    original={'legacy_snapshot':{'inputs':{'extra_rule.py':{'sha256':'original'}},'python':'p','platform':'p','python_binaries':{'python':'image'},'flags':{'optimize':0,'utf8_mode':1},'distributions':{},'installed_files':{}},'legacy_cases':{},'legacy_reference':{'collector_source':{'text':source}}}
    row={'environment_profile':{'environment_keys':[]},'dependency_contract':{'collector_rules':['scripts/skill_case_collector.py','extra_rule.py']}}
    monkeypatch.setattr(evidence,'_legacy_startup_environment',lambda *a:[])
    assert 'legacy-collector-rule-changed:extra_rule.py' in evidence._legacy_applicability(api(),tmp_path,original,current,row)


# The session fixture produces one isolated genuine original; no untracked K66
# files are required by default tests. Explicit K66 integration logs are retained.
from scripts.tests.test_skill_baseline_physical_native import legacy_success_original
