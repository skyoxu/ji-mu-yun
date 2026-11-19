"""ADR-0041/0062: sealed legacy failure prefix and original-bank ownership.

No CLI root override, terminal-observation synthesis, takeover or new runner.
Preparation verifies native originals; the existing executor acquires the actual
original leases again before every launch. Historical originals stay immutable.
"""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from pathlib import Path
import json
import subprocess

SCHEMA = 'toolchain.native-regression-bridge.v1'
CHILD = 'toolchain.native-regression-bridge-child.v1'
INTENT_V1 = 'toolchain.native-regression-bridge-intent.v1'
INTENT = 'toolchain.native-regression-bridge-intent.v2'
STABILITY_V1 = 'toolchain.native-bridge-execution-stability.v1'
STABILITY = 'toolchain.native-bridge-execution-stability.v2'
BLOCKER = 'toolchain.native-bridge-plan-blocker.v1'
FAILURE_LINK = 'toolchain.native-regression-failure-link.v1'
OWNER = 'toolchain.native-regression-budget-owner.v1'
ATTEMPT = 'toolchain.skill-regression-attempt.v4'
LINEAGE = 'toolchain.skill-regression-lineage.v2'
LOCAL = 'toolchain.native-bridge-current-inputs.v1'
FROZEN = 'toolchain.native-bridge-frozen-current.v1'
EQUIVALENCE = 'toolchain.native-bridge-frozen-equivalence.v1'


class PrelaunchBlocked(ValueError):
    """ADR-0041: execution owner refused before handing control to native code."""


@dataclass(frozen=True)
class Origin:
    root: Path
    session: str
    target: str
    current_inputs: str | None = None


def checked_root(api, value):
    root = Path(value)
    if not root.is_absolute() or root != root.resolve():
        api.fail('bridge-canonical-root-required')
    for part in (root, *root.parents):
        if part.is_symlink() or getattr(part.stat(), 'st_file_attributes', 0) & 0x400:
            api.fail('bridge-reparse-root')
    return root


def index_path(api, root, target_id):
    return api.path(root, 'logs/skill-regression-bridges/' + target_id + '.json', exists=False)


def descriptors(api, root, *, target_id=None):
    """Read scope hints without granting unknown formats any authority."""
    directory=root/'logs/skill-regression-bridges'
    if not directory.exists():return []
    import skill_baseline_evidence as e
    known={r['target_id']:r['selector'] for r in e.catalog_rows(api,root,list(api.registered_skills(root)))}
    values=[]
    files=[directory/(target_id+'.json')] if target_id else sorted(directory.glob('*.json'))
    for file in files:
        if not file.exists():continue
        try:
            value=api.read_json(api.path(root,file.relative_to(root).as_posix()))
            if not isinstance(value,dict):value={}
        except (OSError,ValueError,KeyError,TypeError):value={}
        if (not isinstance(value.get('schema'),str) or value.get('schema') not in {SCHEMA,INTENT,INTENT_V1}
                or value.get('target_id')!=file.stem):
            value={**value,'_invalid':True,'_claimed_target_id':value.get('target_id'),'target_id':file.stem}
            history=root/'logs/skill-regression-lineages'/(file.stem+'.json')
            try:old=api.read_json(api.path(root,history.relative_to(root).as_posix())) if history.exists() else {}
            except (OSError,ValueError,KeyError,TypeError):old={}
            if not isinstance(old,dict):old={}
            banks=old.get('banks',[]);selectors=old.get('selectors',[])
            legacy=old.get('legacy_origin',{})
            value['_related_banks']=banks if isinstance(banks,list) else []
            hints=value.get('_scope_hints',[])
            value['_scope_hints']=[*(hints if isinstance(hints,list) else []),
                known.get(file.stem),*(selectors if isinstance(selectors,list) else []),
                legacy.get('target') if isinstance(legacy,dict) else None]
        if value.get('schema') in (INTENT,INTENT_V1) or not isinstance(value.get('target'),str) or not value['target']:
            # Incomplete known intents retain filename scope, never descriptor authority.
            hints=value.get('_scope_hints',[])
            value['_scope_hints']=[*(hints if isinstance(hints,list) else []),known.get(file.stem)]
        values.append(value)
    return values


def require_ready(api,d):
    if not isinstance(d.get('schema'),str):api.fail('bridge-unknown-version')
    if d.get('schema') in {INTENT,INTENT_V1} and not d.get('_invalid'):
        api.fail('bridge-origin-preparing-or-blocked')
    if d.get('schema')!=SCHEMA or d.get('_invalid'):api.fail('bridge-unknown-version')


def related(d, *, selector=None, target_ids=(), bank_key=None):
    scopes=d.get('affected_scopes',[])
    if isinstance(scopes,list):
        for scope in scopes:
            if isinstance(scope,dict) and related(scope,selector=selector,target_ids=target_ids,bank_key=bank_key):return True
    if any(isinstance(t,str) and t in target_ids for t in (d.get('target_id'),d.get('_claimed_target_id'))):return True
    banks=d.get('_related_banks',[])
    if bank_key is not None and (d.get('bank_key')==bank_key or (isinstance(banks,list) and bank_key in banks)):return True
    if selector is not None:
        from skill_baseline_continuation import _scope_overlaps
        hints=d.get('_scope_hints',[])
        return any(isinstance(s,str) and s and _scope_overlaps(s,selector)
            for s in [d.get('target'),*(hints if isinstance(hints,list) else [])])
    return False


def bank_root(api, root, key):
    """Only a sealed typed index can route an exact original key elsewhere."""
    matches = [d for d in descriptors(api, root) if related(d,bank_key=key)]
    if not matches:
        return root
    if len(matches) != 1:
        api.fail('bridge-ambiguous-original-bank')
    d = matches[0]
    require_ready(api,d)
    if d.get('schema') != SCHEMA or d.get('current_root') != str(root):
        api.fail('bridge-index-version-or-root')
    reject_local_owner_collision(api,root,key)
    owner = checked_root(api, d['owner_root'])
    from skill_baseline_continuation import _read
    _read(api, owner, d['session'])
    claim = _read(api, owner, d['child'])
    if claim != child_value(api,d):
        api.fail('bridge-child-binding')
    return owner


def child_value(api,d):
    return {'schema': CHILD, 'session': d['session'], 'current_root': d['current_root'],
            'candidate_sha256': d['candidate_sha256'], 'target': d['target'],
            'current_row_sha256':api.digest(api.wire(d['current_row'])),
            'current_input_sha256':api.digest(api.wire(d['current_input_contract'])),
            'current_mode':d['current_mode'],'context_slot':d['context_slot'],
            'legacy_nodes_sha256':api.digest(api.wire(d['legacy_nodes'])),
            'current_inputs':d['current_inputs'],
            'target_id': d['target_id'], 'bank_key': d['bank_key'], 'authorizes': []}


def verify(api, root, d):
    """Original authenticity is independent of current source applicability."""
    import skill_baseline_continuation as c
    import skill_baseline_evidence as e
    fields={'schema','owner_root','current_root','session','target','target_id','bank_key',
            'candidate_sha256','subjects','origin_subjects','current_row','current_input_contract','current_mode','context_slot','current_inputs','base_banks','legacy_attempts','legacy_nodes','authorizes','child'}
    if set(d)!=fields or d.get('schema') != SCHEMA or d.get('authorizes') != []:
        api.fail('bridge-unknown-version')
    current = checked_root(api, root)
    owner = checked_root(api, d['owner_root'])
    if (str(current) != d.get('current_root') or owner.is_relative_to(current)
            or current.is_relative_to(owner)):
        api.fail('bridge-disjoint-roots-required')
    c._read(api, owner, d['session'])
    old = c.validate_session(api, owner, d['session']['path'], historical=True, check_budgets=False)
    snapshot = c._context_read(api, owner, old['context'])
    if old['schema'] != e.SESSION or Path(snapshot['root']) != owner:
        api.fail('bridge-original-native-owner-required')
    for unit in old['units'].values():
        for attempt in unit['attempts']:
            if Path(attempt['binding']['producer_root']) != owner:
                api.fail('bridge-original-native-owner-required')
    keys = e.budget_keys(api, old['candidate'], {u['target'] for u in old['units'].values()}, api.platform_key())
    units = [u for u in old['units'].values() if u['target'] == d['target']]
    if d['current_mode'] not in {LOCAL,FROZEN}:api.fail('bridge-unknown-current-contract')
    if not isinstance(d['current_input_contract'],dict) or not isinstance(d['current_row'],dict):
        api.fail('bridge-current-contract-shape')
    if d['current_mode']==LOCAL and d['current_input_contract'].get('complete') is not True:
        api.fail('bridge-current-contract-mode-binding')
    expected_slot='logs/skill-regression-bridges/'+d['target_id']+'/frozen-current.json' if d['current_mode']==FROZEN else None
    if d['context_slot']!=expected_slot:api.fail('bridge-current-context-location')
    if d['current_inputs'] is not None and (not isinstance(d['current_inputs'],dict)
            or set(d['current_inputs'])!={'path','sha256'} or d['current_mode']!=FROZEN):
        api.fail('bridge-current-input-reference-shape')
    if (not units or d['current_row']['target_id']!=d['target_id']
            or d['current_row']['selector']!=d['target'] or keys[d['target']] != d['bank_key']):
        api.fail('bridge-original-target-binding')
    attempts = units[0]['attempts']
    if (not attempts or units[0]['state'] != 'failed' or attempts[-1]['outcome'] != 'failed'
            or len(attempts)+2 > c.MAX_ATTEMPTS or any(u['attempts'] != attempts for u in units)):
        api.fail('bridge-observed-unresolved-failure-required')
    report=c._read(api,owner,attempts[-1]['artifacts']['case-report.json'])
    if d['legacy_nodes']!=report['selected']:api.fail('bridge-original-node-inventory-binding')
    folded = dict(old['base_budgets'])
    for key, index in old['events']:
        record = old['units'][key]['attempts'][index]
        folded[keys[record['target']]] = c._read(api, owner, record['artifacts']['budget-end.json'])
    selected={u['skill'] for u in units}
    current_subjects=sorted(c['consumer'] for c in d['current_row']['consumers'])
    if (d['origin_subjects']!=list(old['candidate']['skills']) or d['subjects']!=current_subjects
            or not selected<=set(current_subjects) or d['base_banks'] != folded or d['legacy_attempts'] != attempts):
        api.fail('bridge-legacy-prefix-changed')
    if (c._read(api, owner, d['child']) != child_value(api,d)
            or index_path(api, current, d['target_id']).read_bytes() != api.wire(d) + b'\n'):
        api.fail('bridge-child-or-index-binding')
    return old


def idle(api, root, d, *, held=()):
    """All original run banks, including lease-only serial units, must be known."""
    import skill_baseline_continuation as c
    verify(api, root, d)
    owner = Path(d['owner_root'])
    for key, baseline in d['base_banks'].items():
        bank = api.path(owner, 'logs/workflow-unit-budgets/skill-baseline/' + key + '.json', exists=False)
        actual = api.read_json(bank) if bank.exists() else {'spent': 0, 'failures': 0}
        if 'active_attempt' in actual:
            api.fail('bridge-original-run-active-reservation:' + key)
        if key != d['bank_key'] and actual != baseline:
            api.fail('bridge-original-run-bank-changed:' + key)
        lease = bank.parent / '.leases' / (key + '.json')
        if lease.exists() and key not in held:
            api.fail('bridge-original-owner-lease-held:' + key)
    folder=owner/'logs/workflow-unit-budgets/skill-baseline/.leases'
    if folder.exists() and any(p.stem not in held and not independent_lease(api,owner,p,d['target'],d['current_row'])
            for p in folder.glob('*.json')):
        api.fail('bridge-original-unknown-resource-lease-held')
    history = c._lineage(api, root, d['target_id'])
    if history.get('schema')!=LINEAGE or history.get('legacy_origin')!=d:
        api.fail('bridge-current-lineage-prefix-missing')
    expected = d['base_banks'][d['bank_key']]
    for row in history['attempts']:
        c._require_authenticated_attempt(api,row)
        original = c.evidence.verify_attempt(api, root, row['reference'])
        if original['schema']!=ATTEMPT:
            continue
        if original['binding']['budget_owner']['origin']!=d:
            api.fail('bridge-original-charge-owner-conflict')
        start = c._read(api, root, original['artifacts']['budget-start.json'])
        end = c._read(api, root, original['artifacts']['budget-end.json'])
        if start['prior'] != expected:
            api.fail('bridge-original-budget-chain-broken')
        expected = end
    bank = api.path(owner, 'logs/workflow-unit-budgets/skill-baseline/' + d['bank_key'] + '.json')
    if api.read_json(bank) != expected:
        api.fail('bridge-original-budget-changed')


def prepare(api, root, origin):
    """Explicit native-owner API; caller descriptors alone never grant launch."""
    if type(origin) is not Origin:
        api.fail('bridge-typed-origin-required')
    import skill_baseline_continuation as c
    import skill_baseline_evidence as e
    from skill_baseline_scheduler import budget_lease
    root = checked_root(api, root)
    owner = checked_root(api, origin.root)
    if owner.is_relative_to(root) or root.is_relative_to(owner):
        api.fail('bridge-disjoint-roots-required')
    # Complete original validation happens before any claim or index write.
    old = c.validate_session(api, owner, origin.session, historical=True)
    snapshot = c._context_read(api, owner, old['context'])
    if old['schema'] != e.SESSION or Path(snapshot['root']) != owner:
        api.fail('bridge-original-native-owner-required')
    keys = e.budget_keys(api, old['candidate'], {u['target'] for u in old['units'].values()}, api.platform_key())
    if origin.target not in keys:
        api.fail('bridge-original-target-binding')
    selected_units=[u for u in old['units'].values() if u['target']==origin.target]
    selected_subjects={u['skill'] for u in selected_units}
    rows=[row for row in e.catalog_rows(api,root,list(api.registered_skills(root))) if row['selector']==origin.target]
    if len(rows)!=1:api.fail('bridge-current-exact-unit-required')
    row=rows[0];tid=row['target_id']
    subjects=sorted(c['consumer'] for c in row['consumers'])
    if not selected_subjects<=set(subjects):api.fail('bridge-original-unit-consumer-missing')
    planned=e.plan(api,root,subjects,[origin.target],workers=1,batch=False)
    groups=list(planned['physical_groups'].values())
    if (not groups or planned['unknown_selectors'] or any(any(g['execution_contexts'].values()) for g in groups)
            or any(g['row']!=row or g['input_contract']!=groups[0]['input_contract'] for g in groups)):
        api.fail('bridge-current-unit-context-unsupported')
    group=groups[0]
    mode=LOCAL if group['input_contract'].get('complete') is True and origin.current_inputs is None else FROZEN
    current_inputs=None
    if origin.current_inputs is not None:
        location=api.path(root,origin.current_inputs)
        current_inputs=c._reference(api,root,location)
        read_current_inputs(api,root,current_inputs)
    if mode==FROZEN and snapshot.get('extra_inputs') is not None and current_inputs is None:
        api.fail('bridge-current-explicit-inputs-required')
    if mode==LOCAL and len(groups)!=1:api.fail('bridge-current-unit-context-unsupported')
    for name in sorted(selected_subjects):
        original_cases=e.target_cases(old['candidate']['skills'][name],origin.target)
        if not set(original_cases)<=set(group['input_contract']['cases']):
            api.fail('bridge-current-original-inventory-missing')
    units = [u for u in old['units'].values() if u['target'] == origin.target]
    attempts = units[0]['attempts']
    if (not attempts or units[0]['state'] != 'failed' or attempts[-1]['outcome'] != 'failed'
            or len(attempts)+2>c.MAX_ATTEMPTS or any(u['attempts']!=attempts for u in units)):
        api.fail('bridge-observed-unresolved-failure-required')
    legacy_nodes=c._read(api,owner,attempts[-1]['artifacts']['case-report.json'])['selected']
    banks = dict(old['base_budgets'])
    for key, index in old['events']:
        a = old['units'][key]['attempts'][index]
        banks[keys[a['target']]] = c._read(api, owner, a['artifacts']['budget-end.json'])
    if banks[keys[origin.target]]['failures']>=2 or banks[keys[origin.target]]['spent']>=1800:
        api.fail('bridge-original-budget-exhausted')
    reject_local_owner_collision(api,root,keys[origin.target])
    current_conflicts(api,root,origin.target,keys[origin.target],target_id=tid)
    enrolled = api.candidate(root, subjects)
    d = {'schema': SCHEMA, 'owner_root': str(owner), 'current_root': str(root),
         'session': c._reference(api, owner, api.path(owner, origin.session)),
         'target': origin.target, 'target_id': tid, 'bank_key': keys[origin.target],
         'candidate_sha256': api.digest(api.wire(enrolled)), 'subjects':subjects,
         'origin_subjects':list(old['candidate']['skills']), 'base_banks': banks,
         'legacy_attempts': attempts, 'legacy_nodes':legacy_nodes, 'current_row':row, 'current_input_contract':group['input_contract'],
         'current_mode':mode,'current_inputs':current_inputs,'context_slot':'logs/skill-regression-bridges/'+tid+'/frozen-current.json' if mode==FROZEN else None,
         'authorizes': []}
    failures=other_failure_links(api,root,owner,origin.session,old,origin.target)
    index = index_path(api, root, tid)
    child = api.path(owner, origin.session).parent / 'continuation-claim.json'
    if index.exists():api.fail('bridge-current-scope-already-registered')
    # Existing current scope/lineage mutexes close the empty-history race.
    with ExitStack() as stack:
        scopes={c._scope_lease_key(api,origin.target),*[c._scope_lease_key(api,r['selector']) for r in failures]}
        identities={tid,*[r['target_id'] for r in failures]}
        for scope in sorted(scopes):stack.enter_context(budget_lease(api,root,scope,'native-bridge-prepare'))
        for identity in sorted(identities):
            stack.enter_context(budget_lease(api,root,'lineage-'+identity,'native-bridge-prepare'))
        for key in sorted(banks):
            stack.enter_context(budget_lease(api, owner, key, 'native-bridge-prepare'))
        c.validate_session(api, owner, origin.session, historical=True)
        folder=owner/'logs/workflow-unit-budgets/skill-baseline/.leases'
        if any(p.stem not in banks and not independent_lease(api,owner,p,origin.target,row)
                for p in folder.glob('*.json')):
            api.fail('bridge-original-unknown-resource-lease-held')
        if (e.input_contract(api,root,row)!=group['input_contract']
                or [r for r in e.catalog_rows(api,root,d['subjects']) if r['selector']==origin.target]!=[row]):
            api.fail('bridge-current-source-changed-before-claim')
        reject_local_owner_collision(api,root,keys[origin.target])
        current_conflicts(api,root,origin.target,keys[origin.target],target_id=tid)
        if c._lineage(api, root, tid)['attempts']:
            api.fail('bridge-current-history-already-exists')
        if mode==FROZEN:
            if api.candidate(root,subjects)!=enrolled:api.fail('bridge-frozen-current-candidate-changed-before-claim')
            read_current_inputs(api,root,current_inputs)
        # First durable publication covers every verified affected scope. A partial
        # link append cannot hide any known failure from dispatch or live readers.
        scopes=[{'target_id':tid,'target':origin.target,'bank_key':keys[origin.target]},
            *[{'target_id':r['target_id'],'target':r['selector'],'bank_key':r['bank_key']} for r in failures]]
        c._exclusive(api,index,{**d,'schema':INTENT,'state':'preparing','affected_scopes':scopes})
        for failure in failures:persist_failure_link(api,root,failure)
        c._exclusive(api, child, child_value(api,d))
        d['child'] = c._reference(api, owner, child)
        api.atomic(index, d, replace=True)
        history = {'schema': LINEAGE, 'target_id': tid, 'banks': [d['bank_key']],
                   'primary_bank': d['bank_key'], 'attempts': [], 'legacy_origin': d,
                   'selectors': [origin.target], 'authorizes': []}
        api.atomic(c._lineage_path(api, root, tid), history)
        verify(api, root, d)
    return d


@contextmanager
def execution_owner(api, root, binding, *, budget_key):
    """The existing executor locks original banks before reserve/start/settle."""
    handed_off=False
    try:
        descriptor = (binding or {}).get('budget_owner')
        if descriptor is None:
            if (binding or {}).get('schema')==ATTEMPT:api.fail('bridge-budget-owner-required')
            if binding and 'admission_supplement' in binding:
                from skill_regression_orchestrator import lock_admission_supplement
                with lock_admission_supplement(api,root,binding,budget_key):
                    handed_off=True
                    yield root
                return
            handed_off=True
            yield root
            return
        if (binding.get('schema') != ATTEMPT or descriptor.get('schema') != OWNER
                or set(descriptor)!={'schema','execution_root','origin'}):
            api.fail('bridge-unknown-budget-owner-version')
        d = descriptor['origin']
        if descriptor.get('execution_root') != str(root):
            api.fail('bridge-execution-root-binding')
        verify(api, root, d)
        import sys
        import skill_baseline_evidence as evidence
        if (binding.get('producer_root')!=str(root) or binding.get('executable')!=sys.executable
                or binding.get('execution_recipe')!=evidence.EXECUTION_RECIPE
                or binding.get('budget_keys')!=[d['bank_key']] or budget_key!=d['bank_key']
                or binding.get('selectors')!=[d['target']]
                or binding.get('budget_selectors')!={d['bank_key']:[d['target']]}
                or binding.get('selector_cases')!={d['target']:d['current_input_contract']['cases']}):
            api.fail('bridge-dispatch-unit-budget-binding')
        rows=[row for row in evidence.catalog_rows(api,root,d['subjects']) if row['selector']==d['target']]
        if rows!=[d['current_row']]:api.fail('bridge-current-unit-source-changed')
        if evidence.input_contract(api,root,d['current_row'])!=d['current_input_contract']:
            api.fail('bridge-current-source-changed-before-dispatch')
        from skill_baseline_scheduler import budget_lease
        owner = Path(d['owner_root'])
        with ExitStack() as stack:
            # All actual original banks are held through native cleanup/settlement.
            for key in sorted(d['base_banks']):
                stack.enter_context(budget_lease(api, owner, key, 'native-bridge-execute'))
            idle(api, root, d, held=d['base_banks'])
            # ADR-0041: validate the same local contract after actual acquisition.
            rows=[row for row in evidence.catalog_rows(api,root,d['subjects']) if row['selector']==d['target']]
            if rows!=[d['current_row']]:api.fail('bridge-current-unit-source-changed')
            if evidence.input_contract(api,root,d['current_row'])!=d['current_input_contract']:
                api.fail('bridge-current-source-changed-before-dispatch')
            if d['current_mode']==FROZEN:
                capture_current_context(api,root,d,binding)
            elif 'frozen_current' in binding:api.fail('bridge-unexpected-frozen-current-context')
            handed_off=True
            yield owner
    except (OSError,ValueError,KeyError,TypeError) as error:
        if handed_off:raise
        raise PrelaunchBlocked(str(error)) from error



def equivalence(api,d):
    return {'schema':EQUIVALENCE,'session':d['session'],'target_id':d['target_id'],
        'original_physical_id':d['legacy_attempts'][-1]['binding']['physical_execution_id'],
        'current_candidate_sha256':d['candidate_sha256'],
        'current_cases_sha256':api.digest(api.wire(d['current_input_contract']['cases'])),
        'current_consumers_sha256':api.digest(api.wire(d['current_row']['consumers']))}


def current_equivalence(api,root,row,contract):
    """Only the proven original physical membership plus a frozen current scope."""
    matches=descriptors(api,root,target_id=row['target_id'])
    if not matches:return None
    if len(matches)!=1:api.fail('bridge-ambiguous-current-unit')
    d=matches[0]
    require_ready(api,d)
    if d['current_mode']!=FROZEN:return None
    verify(api,root,d)
    import skill_baseline_continuation as c
    history=c._lineage(api,root,d['target_id'])
    if history.get('schema')!=LINEAGE or history.get('legacy_origin')!=d:
        api.fail('bridge-current-lineage-prefix-missing')
    if c._reviewed_prefix(api,root,history):return None
    if row!=d['current_row'] or contract!=d['current_input_contract']:return None
    if api.digest(api.wire(api.candidate(root,d['subjects'])))!=d['candidate_sha256']:return None
    return equivalence(api,d)


CONTEXT_SNAPSHOT_LIMIT = 64 * 1024 * 1024


def _current_context_bytes(api,payload):
    # ADR-0041: the existing snapshot allowance excludes its fixed v1 envelope.
    if len(api.wire(payload['snapshot']))>CONTEXT_SNAPSHOT_LIMIT:
        api.fail('bridge-current-context-oversized')
    return api.wire(payload)


def read_current_context(api,root,reference):
    "Read only the typed v1 context with the existing snapshot capacity."
    if not isinstance(reference,dict) or set(reference)!={'path','sha256'}:
        api.fail('frozen-reference-shape')
    location=api.path(root,reference['path'])
    if not location.is_relative_to(root/'logs'):api.fail('frozen-reference-changed')
    envelope={'schema':FROZEN,'bridge_sha256':'0'*64,'snapshot':{},'authorizes':[]}
    overhead=len(api.wire(envelope))-len(api.wire({}))+1  # Native trailing newline.
    with api._cleanup_io_path(location,force=True).open('rb') as stream:
        raw=stream.read(CONTEXT_SNAPSHOT_LIMIT+overhead+1)
    if len(raw)>CONTEXT_SNAPSHOT_LIMIT+overhead:api.fail('bridge-current-context-oversized')
    if api.digest(raw)!=reference['sha256']:api.fail('frozen-reference-changed')
    payload=json.loads(raw)
    _current_context_bytes(api,payload)
    return payload


def capture_current_context(api,root,d,binding):
    """First native owner seals the existing full frozen context, not metadata."""
    import skill_baseline_continuation as c
    current=api.candidate(root,d['subjects'])
    if api.digest(api.wire(current))!=d['candidate_sha256']:
        api.fail('bridge-frozen-current-candidate-changed')
    proof=binding.get('frozen_current',{})
    if proof.get('schema')!=FROZEN or proof.get('workers') not in (1,3):
        api.fail('bridge-frozen-current-contract-required')
    extra=read_current_inputs(api,root,d['current_inputs'])
    snapshot=c.context(api,root,current,extra,execution={'schema':FROZEN,'workers':proof['workers']})
    if (snapshot.get('extra_inputs')!=extra or (extra is not None
            and snapshot.get('inputs',{}).get(extra,{}).get('sha256')!=d['current_inputs']['sha256'])):
        api.fail('bridge-current-explicit-input-binding')
    payload={'schema':FROZEN,'bridge_sha256':api.digest(api.wire(d)),'snapshot':snapshot,'authorizes':[]}
    location=api.path(root,d['context_slot'],exists=False)
    _current_context_bytes(api,payload)
    if location.exists():
        if read_current_context(api,root,c._reference(api,root,location))!=payload:
            api.fail('bridge-frozen-current-context-changed')
    else:c._exclusive(api,location,payload)
    reference=c._reference(api,root,location)
    if read_current_context(api,root,reference)!=payload:api.fail('bridge-frozen-current-context-changed')
    binding['frozen_current']={**proof,'context':reference}


def frozen_current(api,root,attempt,*,live):
    """A current native frozen proof, never an upgrade of an old success."""
    import skill_baseline_continuation as c
    binding=attempt['binding'];d=binding['budget_owner']['origin'];proof=binding.get('frozen_current',{})
    if d['current_mode']!=FROZEN:return False
    if (set(proof)!={'schema','workers','context'} or proof.get('schema')!=FROZEN
            or proof['workers'] not in (1,3) or proof['context']['path']!=d['context_slot']):
        api.fail('bridge-frozen-current-proof-binding')
    payload=read_current_context(api,root,proof['context']);snapshot=payload.get('snapshot',{})
    if (payload.get('schema')!=FROZEN or payload.get('authorizes')!=[]
            or payload.get('bridge_sha256')!=api.digest(api.wire(d))
            or snapshot.get('candidate_sha256')!=d['candidate_sha256']
            or snapshot.get('root')!=str(root)
            or snapshot.get('execution')!={'schema':FROZEN,'workers':proof['workers']}):
        api.fail('bridge-frozen-current-proof-binding')
    raw=c.evidence.read_candidate(api,root,attempt['origin_candidate'])
    if not set(d['subjects'])<=set(raw['skills']):api.fail('bridge-current-unit-consumer-missing')
    projected={**raw,'skills':{name:raw['skills'][name] for name in d['subjects']}}
    if api.digest(api.wire(projected))!=d['candidate_sha256']:
        api.fail('bridge-frozen-current-candidate-binding')
    extra=d['current_inputs']['path'] if d['current_inputs'] else None
    if (snapshot.get('extra_inputs')!=extra or (extra is not None
            and snapshot.get('inputs',{}).get(extra,{}).get('sha256')!=d['current_inputs']['sha256'])):
        api.fail('bridge-current-explicit-input-binding')
    if not live:return True
    try:
        read_current_inputs(api,root,d['current_inputs'])
        current=api.candidate(root,d['subjects'])
        return (api.digest(api.wire(current))==d['candidate_sha256']
            and c.context(api,root,current,extra,execution=snapshot['execution'])==snapshot)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        # Historical proof above stays strict; current read errors are local misses.
        return False


def review_context_sha(api,attempt):
    groups={g:v['input_contract'] for g,v in attempt['groups'].items()}
    if attempt['binding'].get('frozen_current'):
        return api.digest(api.wire({'groups':groups,'frozen_current':attempt['binding']['frozen_current']}))
    return api.digest(api.wire(groups))



def independent_lease(api,owner,location,target,current_row):
    """Retain a foreign lease; only native, current, explicitly isolated proof can exclude it."""
    import skill_baseline_continuation as c
    import skill_baseline_evidence as e
    try:
        location=api.path(owner,location.relative_to(owner).as_posix())
        lease=api.read_json(location)
        from skill_baseline_scheduler import LEASE
        if not isinstance(lease,dict) or lease.get('schema')!=LEASE or lease.get('budget_key')!=location.stem or lease.get('owner_root')!=str(owner):
            return False
        output=Path(lease['output'])
        relative=output.relative_to(owner).as_posix() if output.is_absolute() else lease['output']
        directory=api.path(owner,relative)
        if not directory.is_relative_to(owner/'logs') or not (directory/'attempt.json').is_file():return False
        original=e.verify_attempt(api,owner,c._reference(api,owner,directory/'attempt.json'))
        if original['schema']!=e.ATTEMPT:return False
        request=c._read(api,owner,original['artifacts']['request.json'])
        acquisitions=request.get('lease_acquisitions',{}).get('leases',[])
        if lease not in acquisitions:return False
        resource_keys={'resource-'+api.digest(api.wire(resource)) for group in original['groups'].values()
            for resource in group['row'].get('resource_keys',[])}
        if location.stem not in set(original['binding']['budget_keys'])|resource_keys:return False
        state=api.read_json(directory.parent/'run.json')
        if (not isinstance(state,dict) or not isinstance(state.get('process_owner'),dict)
                or not isinstance(state.get('plan'),dict)):return False
        if (state.get('schema')!=e.RUN or state.get('state')!='terminal'
                or state.get('process_owner',{}).get('state')!='cleanup-confirmed'
                or state['process_owner'].get('pid')!=lease.get('pid')
                or state.get('plan',{}).get('schema')!=e.PLAN):return False
        plan=state['plan']
        if api.digest(api.wire({k:v for k,v in plan.items() if k!='coverage_request_id'}))!=plan['coverage_request_id']:
            return False
        if (original['binding']['run_id']!=state['run_id']
                or c._reference(api,owner,directory/'attempt.json') not in state['attempts']):return False
        rows=e.catalog_rows(api,owner,list(api.registered_skills(owner)))
        registered=api.policy(owner).get('regression_execution',{}).get('parallel_targets',[])
        for gid,group in original['groups'].items():
            row=group['row'];isolation=row.get('isolation',{})
            if (c._scope_overlaps(target,group['selector']) or row['selector'] not in registered
                    or isolation.get('parallel_safe') is not True or isolation.get('state_completeness')!='complete'
                    or set(row.get('resource_keys',[]))&set(current_row.get('resource_keys',[]))
                    or row not in rows or not group['input_contract']['complete']
                    or e.input_contract(api,owner,row)!=group['input_contract']
                    or not e.group_inputs_stable(original,gid)
                    or original['projections'][gid]['evidence_state'] not in {'passed','failed'}):return False
        for key in original['binding']['budget_keys']:
            first=key==original['binding']['budget_keys'][0]
            name='budget-end.json' if first else 'budget-end-'+key+'.json'
            bank=api.path(owner,'logs/workflow-unit-budgets/skill-baseline/'+key+'.json')
            if api.read_json(bank)!=c._read(api,owner,original['artifacts'][name]):return False
        return True
    except (OSError,ValueError,KeyError,TypeError):
        return False



def reject_local_owner_collision(api,root,key):
    """Equal keys/bytes across roots never establish a shared budget owner."""
    bank=api.path(root,'logs/workflow-unit-budgets/skill-baseline/'+key+'.json',exists=False)
    lease=api.path(root,'logs/workflow-unit-budgets/skill-baseline/.leases/'+key+'.json',exists=False)
    if bank.exists() or lease.exists():api.fail('bridge-local-bank-owner-conflict')


def current_conflicts(api,root,target,handoff,*,target_id):
    """One selected Origin cannot discharge another still-applicable history."""
    import skill_baseline_continuation as c
    for row in c.known_banks(api,root,target,target_id):
        key=row['bank_key']
        if row.get('read_only_failure'):
            api.fail('bridge-other-current-original-owner-unresolved')
        if key==handoff:continue
        bank=c._bank_path(api,root,key)
        value=api.read_json(bank) if bank.exists() else {'spent':0,'failures':0}
        lease=root/'logs/workflow-unit-budgets/skill-baseline/.leases'/(key+'.json')
        unknown=False
        if row.get('session'):
            session=c._read(api,root,row['session'])
            unknown=session.get('status') not in {'failed','partial','review-required','complete'}
        if ('active_attempt' in value or lease.exists() or row.get('owner_held') or unknown
                or (value.get('failures',0) and row.get('resolved_by_original_owner') is not True)):
            api.fail('bridge-other-current-original-owner-unresolved')



def inventory_reasons(report):
    """Preserve original observed parameter nodes, not merely static definitions."""
    binding=report.get('frozen',{})
    if binding.get('schema')!=ATTEMPT:return []
    d=binding['budget_owner']['origin']
    if not set(d['legacy_nodes'])<=set(report.get('selected',[])):
        return ['bridge-original-parameter-inventory-missing']
    return []



def read_current_inputs(api,root,reference):
    if reference is None:return None
    if set(reference)!={'path','sha256'}:api.fail('bridge-current-input-reference-shape')
    file=api.path(root,reference['path'])
    from skill_baseline_continuation import _input_declaration_bytes
    raw=_input_declaration_bytes(api,file)
    if api.digest(raw)!=reference['sha256']:api.fail('bridge-current-input-declaration-changed')
    value=json.loads(raw.decode('utf-8'))
    if not isinstance(value,dict) or value.get('schema')!='toolchain.regression-inputs.v1' or not isinstance(value.get('roots'),list):
        api.fail('frozen-inputs-shape')
    for name in value['roots']:api.path(root,name)
    return reference['path']



def other_failure_links(api,root,owner,location,old,selected):
    import skill_baseline_continuation as c
    import skill_baseline_catalog as catalog
    rows=c.evidence.catalog_rows(api,root,list(api.registered_skills(root)))
    targets={u['target'] for u in old['units'].values() if u['target']!=selected
        and any(a['outcome']=='failed' for a in u['attempts'])}
    keys=c.evidence.budget_keys(api,old['candidate'],targets,api.platform_key())
    result=[]
    for selector in sorted(targets):
        units=sorted(k for k,u in old['units'].items() if u['target']==selector)
        exact=[r for r in rows if r['selector']==selector]
        if len(exact)>1:api.fail('bridge-ambiguous-related-current-unit')
        identity=exact[0]['target_id'] if exact else catalog.target_id(selector)
        result.append({'schema':FAILURE_LINK,'selector':selector,'target_id':identity,
            'budget_owner_root':str(owner),'session':c._reference(api,owner,api.path(owner,location)),
            'unit_keys':units,'attempts_sha256':api.digest(api.wire({k:old['units'][k]['attempts'] for k in units})),
            'bank_key':keys[selector],'authorizes':[]})
    return result


def persist_failure_link(api,root,row):
    import os
    file=api.path(root,'logs/skill-regression-bank-links/'+row['target_id']+'.jsonl',exists=False)
    raw=api.wire(row)+b'\n'
    physical=api._cleanup_io_path(file,force=True);physical.parent.mkdir(parents=True,exist_ok=True)
    if physical.exists() and raw in physical.read_bytes().splitlines(keepends=True):return
    with physical.open('ab') as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())


def verify_failure_link(api,root,row):
    import skill_baseline_continuation as c
    if row.get('schema')!=FAILURE_LINK or row.get('authorizes')!=[]:
        api.fail('regression-related-original-failure-link-invalid')
    owner=checked_root(api,row['budget_owner_root'])
    c._read(api,owner,row['session'])
    old=c.validate_session(api,owner,row['session']['path'],historical=True,check_budgets=False)
    snapshot=c._context_read(api,owner,old['context'])
    units=sorted(k for k,u in old['units'].items() if u['target']==row['selector'])
    if (old['schema']!=c.evidence.SESSION or Path(snapshot['root'])!=owner or not units
            or row['unit_keys']!=units
            or not any(a['outcome']=='failed' for k in units for a in old['units'][k]['attempts'])
            or row['attempts_sha256']!=api.digest(api.wire({k:old['units'][k]['attempts'] for k in units}))):
        api.fail('regression-related-original-failure-link-invalid')
    for k in units:
        if any(Path(a['binding']['producer_root'])!=owner for a in old['units'][k]['attempts']):
            api.fail('regression-related-original-failure-owner-invalid')
    key=c.evidence.budget_keys(api,old['candidate'],[row['selector']],api.platform_key())[row['selector']]
    if key!=row['bank_key']:api.fail('regression-related-original-failure-bank-invalid')
    file=api.path(owner,'logs/workflow-unit-budgets/skill-baseline/'+key+'.json',exists=False)
    state=api.read_json(file) if file.exists() else {'state':'missing-original-bank'}
    return {**row,'read_only_failure':True,'resolved_by_original_owner':False,'budget_state':state}


def scoped_bank_links(api,root,selector,target_id):
    """Shared local association: filename, row ID and selector each retain scope."""
    import json
    from skill_baseline_continuation import _scope_overlaps
    folder=root/'logs/skill-regression-bank-links'
    physical_folder=api._cleanup_io_path(folder,force=True)
    if not physical_folder.exists():return
    known={r['target_id']:r['selector'] for r in __import__('skill_baseline_evidence').catalog_rows(
        api,root,list(api.registered_skills(root)))} if (root/api.POLICY).exists() else {}
    for physical_file in sorted(physical_folder.glob('*.jsonl')):
        file=folder/physical_file.name
        associated=(file.stem==target_id or (file.stem in known and _scope_overlaps(known[file.stem],selector)))
        try:
            text=api._cleanup_io_path(api.path(root,file.relative_to(root).as_posix()),force=True).read_text(encoding='utf-8')
        except (OSError,ValueError):
            if associated:api.fail('regression-related-original-failure-link-invalid')
            continue
        if not text.strip() and associated:api.fail('regression-related-original-failure-link-invalid')
        for line in text.splitlines():
            try:row=json.loads(line)
            except ValueError:
                if associated:api.fail('regression-related-original-failure-link-invalid')
                continue
            if not isinstance(row,dict):
                if associated:api.fail('regression-related-original-failure-link-invalid')
                continue
            if not (associated or related({'target_id':row.get('target_id'),'target':row.get('selector')},
                    selector=selector,target_ids={target_id} if target_id else set())):continue
            if row.get('schema') not in {FAILURE_LINK,'toolchain.skill-regression-bank-link.v1'}:
                api.fail('regression-bank-link-schema')
            if row['schema']==FAILURE_LINK and row.get('target_id')!=file.stem:
                api.fail('regression-related-original-failure-link-invalid')
            yield row


def guard_linked_failures(api,root,selector,target_id):
    """Current consumption only; historical originals never acquire today's gate."""
    for d in descriptors(api,root):
        if related(d,selector=selector,target_ids={target_id}):require_ready(api,d)
    for row in scoped_bank_links(api,root,selector,target_id):
        if row['schema']=='toolchain.skill-regression-bank-link.v1':continue
        verify_failure_link(api,root,row)
        api.fail('regression-related-original-failure-needs-owner-confirmation')


def seal_execution_context(api,root,binding):
    """Native end boundary is immutable even if an input is later restored."""
    if 'frozen_current' not in binding:return None
    import skill_baseline_continuation as c
    proof=binding['frozen_current'];d=binding['budget_owner']['origin']
    expected=None;observed=None;error=None;availability='unavailable'
    try:
        payload=read_current_context(api,root,proof['context']);snapshot=payload['snapshot']
        expected=api.digest(api.wire(snapshot));availability='observed'
        extra=read_current_inputs(api,root,d['current_inputs'])
        current=api.candidate(root,d['subjects'])
        observed=api.digest(api.wire(c.context(api,root,current,extra,execution=snapshot['execution'])))
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as failure:error=type(failure).__name__+': '+str(failure)
    return {'schema':STABILITY,'context':proof['context'],'availability':availability,'expected_sha256':expected,
        'observed_sha256':observed,'stable':availability=='observed' and observed==expected and error is None,
        'error':error,'authorizes':[]}


def verify_execution_stability(api,root,attempt,facts):
    boundary=attempt.get('execution_stability')
    if boundary is None:
        if 'input-stability.json' in facts:api.fail('bridge-execution-stability-binding')
        return
    fields={'schema','context','expected_sha256','observed_sha256','stable','error','authorizes'}
    if isinstance(boundary,dict) and boundary.get('schema')==STABILITY:fields.add('availability')
    if (not isinstance(boundary,dict) or set(boundary)!=fields or boundary.get('schema') not in {STABILITY_V1,STABILITY}
            or boundary.get('authorizes')!=[] or type(boundary.get('stable')) is not bool
            or boundary!=facts.get('input-stability.json')
            or boundary['context']!=attempt['binding'].get('frozen_current',{}).get('context')
            or (boundary['stable'] and boundary['error'] is not None)
            or (boundary.get('availability','observed')=='observed'
                and boundary['stable']!=(boundary['observed_sha256']==boundary['expected_sha256']))):
        api.fail('bridge-execution-stability-binding')
    import skill_baseline_continuation as c
    payload=read_current_context(api,root,boundary['context'])
    if boundary.get('availability','observed')=='unavailable':
        if (boundary['schema']!=STABILITY or boundary['stable'] or not boundary['error']
                or boundary['expected_sha256'] is not None or boundary['observed_sha256'] is not None):
            api.fail('bridge-execution-stability-binding')
    elif boundary.get('availability','observed')!='observed':api.fail('bridge-execution-stability-binding')
    elif boundary['expected_sha256']!=api.digest(api.wire(payload['snapshot'])):
        api.fail('bridge-execution-stability-context-binding')
