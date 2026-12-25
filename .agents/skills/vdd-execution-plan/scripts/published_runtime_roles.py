"""ADR-0041: preserve native handoff roles without widening V3 eligibility.

Only an explicit, byte-bound native publication chain supplies this context.
Worker output and task input cannot declare an exception. This is provenance,
never observed RED, execution approval, or a substitute for current V4.
"""
from contextvars import ContextVar
from functools import wraps
import hashlib
import json
from pathlib import Path
import re

_active = ContextVar('published_runtime_roles', default=None)
_PROJECTION = 'runtime-role-provenance.v1.json'


def clear():
    _active.set(None)


def isolated(function):
    @wraps(function)
    def run(*args, **kwargs):
        token = _active.set(None)
        try:
            return function(*args, **kwargs)
        finally:
            _active.reset(token)
    return run


def capture_bytes(root, path, watched):
    """Seal the exact bytes consulted by the native predecessor validator."""
    import semantic_compiler as sc
    # ADR-0041: physical Win32 I/O matches the validator; watch keys stay logical.
    path = Path(path)
    for part in (path, *path.parents):
        if part == root:
            break
        physical = sc._artifact_io_path(part)
        if physical.is_symlink() or getattr(physical, 'is_junction', lambda: False)():
            raise ValueError('unsafe runtime role provenance path')
    path.resolve().relative_to(root)
    data = sc._artifact_io_path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if path in watched and watched[path] != digest:
        raise ValueError('runtime role provenance bytes changed during validation')
    watched[path] = digest
    return data


def _read(root, path, watched):
    data = capture_bytes(root, path, watched)
    value = json.loads(data.decode('utf-8'))
    if not isinstance(value, dict):
        raise ValueError('runtime role provenance must be an object')
    return value


capture_json = _read


def published_recall_path(root, plan_dir, watched):
    """Retain the selector's input closure as well as its selected review."""
    import semantic_compiler as sc
    state = _read(root, plan_dir / 'compiler-state.v1.json', watched)
    plan_hash = state.get('semantic_plan_sha256')
    if isinstance(plan_hash, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', plan_hash):
        binding = plan_dir / '.compiler-attempts' / ('v4-published-recall-' + plan_hash[7:] + '.json')
        if sc._artifact_io_path(binding).exists():
            _read(root, binding, watched)
            capture_bytes(root, plan_dir / 'obligations.v1.json', watched)
            _read(root, plan_dir / 'source-index.v1.json', watched)
    result = sc.published_recall_path(plan_dir)
    _unchanged({'root': root, 'watched': watched})
    return result


def _unchanged(context):
    import semantic_compiler as sc
    for path, digest in context['watched'].items():
        for part in (path, *path.parents):
            if part == context['root']:
                break
            physical = sc._artifact_io_path(part)
            if physical.is_symlink() or getattr(physical, 'is_junction', lambda: False)():
                raise ValueError('unsafe runtime role provenance path')
        path.resolve().relative_to(context['root'])
        if hashlib.sha256(sc._artifact_io_path(path).read_bytes()).hexdigest() != digest:
            raise ValueError('runtime role provenance bytes changed')


def _contracts(bundle, bindings):
    import semantic_v3_contract_repair as repair
    raw = repair.project_published_v3(bundle)
    acceptances = {a['acceptance_id']: a for a in raw['acceptances']}
    published = {f['failure_intent_id']: f for f in bundle['failure_intents']}
    contracts = []
    for binding in bindings:
        runtime = published[binding['runtime_failure_intent_id']]
        guard = published[binding['original_failure_intent_id']]
        aid = binding['acceptance_id']
        if (runtime['acceptance_ids'] != [aid] or guard['acceptance_ids'] != [aid]
                or runtime['failure_id'] != binding['failure_id']):
            raise ValueError('runtime role binding mismatch')
        acceptance = acceptances[aid]
        oid = acceptance['obligation_ids'][0]
        def failure(value):
            return {'obligation_ids': [oid], **{key: value[key] for key in
                    ('failure_family', 'selector_intent', 'expected_outcome', 'failure_id')}}
        hint = next(h for h in raw['slice_hints'] if h['obligation_ids'] == [oid])
        obligation = next(o for o in bundle['obligations'] if o['obligation_id'] == oid)
        contracts.append({'runtime': failure(runtime), 'guard': failure(guard),
                          'acceptance': acceptance, 'hint': hint, 'obligation': obligation})
    return contracts


def activate(root, predecessor, bundle, *, validated_inputs=None):
    """Load an explicit chain only; absence of a receipt grants no exception."""
    import semantic_compiler as sc
    import quick_dev_handoff as handoff
    clear()
    root, predecessor = Path(root).resolve(), Path(predecessor).resolve()
    watched, visiting = dict(validated_inputs or {}), set()
    _unchanged({'root': root, 'watched': watched})

    def load(directory, current, *, inherited=False):
        if directory in visiting:
            raise ValueError('runtime role provenance cycle')
        visiting.add(directory)
        saved = _read(root, directory / 'semantic-plan-bundle.v1.json', watched)
        state = _read(root, directory / 'compiler-state.v1.json', watched)
        if (saved != current or state.get('state') not in (
                {'plan-ready', 'semantic-validated-pending-handoff'} if inherited else {'plan-ready'})
                or state.get('semantic_plan_sha256') != sc.sha256_value(saved)):
            raise ValueError('runtime role publication identity mismatch')
        if state.get('state') == 'semantic-validated-pending-handoff':
            pending = _read(root, directory / 'semantic-handoff-pending.v1.json', watched)
            if (pending.get('schema') != 'vdd.semantic-handoff-pending.v1'
                    or pending.get('authorizes') != []
                    or pending.get('semantic_plan_sha256') != sc.sha256_value(current)):
                raise ValueError('runtime role pending predecessor invalid')
        projection = directory / _PROJECTION
        receipt = directory / 'handoff-repair.v1.json'
        if projection.exists():
            proof = _read(root, projection, watched)
            if (proof.get('schema') != 'vdd.runtime-role-provenance.v1' or proof.get('authorizes') != []
                    or proof.get('semantic_plan_sha256') != sc.sha256_value(current)):
                raise ValueError('runtime role projection identity mismatch')
            prior = (root / sc.safe_relative(proof['predecessor'])).absolute()
            prior.resolve().relative_to(root)
            old = _read(root, prior / 'semantic-plan-bundle.v1.json', watched)
            if proof.get('predecessor_sha256') != sc.sha256_value(old):
                raise ValueError('runtime role predecessor identity mismatch')
            contracts = load(prior, old, inherited=True)
            if proof.get('roles_sha256') != sc.sha256_value(contracts):
                raise ValueError('runtime role projection contract mismatch')
            return contracts
        if not receipt.exists():
            return []
        proof = _read(root, receipt, watched)
        bindings = proof.get('runtime_red_role_bindings', [])
        if not bindings:
            return []
        required_checks = {'V0A', 'V2', 'V3A', 'V7', 'semantic-chain',
                           'final-validation', 'quick-dev-handoff'}
        checks = proof.get('checks')
        if (proof.get('schema') != 'vdd.quick-dev-handoff-repair.v1'
                or proof.get('authorizes') != [] or proof.get('model_called') is not False
                or proof.get('semantic_plan_sha256') != sc.sha256_value(current)
                or not isinstance(checks, dict) or not required_checks <= checks.keys()
                or any(not isinstance(c, dict) or c.get('valid') is not True for c in checks.values())):
            raise ValueError('native runtime role handoff receipt invalid')
        prior = (root / sc.safe_relative(proof['predecessor'])).absolute()
        prior.resolve().relative_to(root)
        if prior == directory:
            raise ValueError('runtime role provenance cycle')
        old = _read(root, prior / 'semantic-plan-bundle.v1.json', watched)
        old_state = _read(root, prior / 'compiler-state.v1.json', watched)
        if (proof.get('predecessor_sha256') != sc.sha256_value(old)
                or old_state.get('semantic_plan_sha256') != sc.sha256_value(old)
                or old_state.get('state') not in {'plan-ready', 'semantic-validated-pending-handoff'}):
            raise ValueError('native runtime role predecessor invalid')
        from semantic_plan_contract import validate_semantic_bundle
        from semantic_chain_audit import audit_bundle
        if not validate_semantic_bundle(old)[0] or audit_bundle(old).get('valid') is not True:
            raise ValueError('native runtime role predecessor contract invalid')
        reviews = proof.get('predecessor_review_sha256', {})
        recall = published_recall_path(root, prior, watched).relative_to(prior).as_posix()
        if set(reviews) != {'source-index.v1.json', 'semantic-alignment.v1.json', recall}:
            raise ValueError('native runtime role review closure incomplete')
        for name, expected in reviews.items():
            path = prior / sc.safe_relative(name)
            review = _read(root, path, watched)
            if sc.sha256_bytes(path.read_bytes()) != expected:
                raise ValueError('native runtime role review bytes changed')
            if name != 'source-index.v1.json' and review.get('valid') is not True:
                raise ValueError('native runtime role review invalid')
            if name == 'source-index.v1.json' and review.get('sha256') != handoff.source_index_identity(review):
                raise ValueError('native runtime role source identity invalid')
            if name == recall and set(review.get('worker', {}).get('supported_obligation_ids', [])) != {
                    o['obligation_id'] for o in old['obligations'] if o.get('status') == 'active'}:
                raise ValueError('native runtime role review coverage incomplete')
        expected, delta = handoff.repair_runtime_red_roles(
            old, [b['original_failure_intent_id'] for b in bindings])
        if (delta['runtime_red_role_bindings'] != bindings
                or handoff.semantic_projection(current) != handoff.semantic_projection(old)
                or proof.get('semantic_projection_sha256') != sc.sha256_value(handoff.semantic_projection(current))):
            raise ValueError('native runtime role semantic scope changed')
        for key in ('failure_intents', 'acceptances'):
            if current[key] != expected[key]:
                raise ValueError('native runtime role contract changed')
        prior_contracts = load(prior, old, inherited=True)
        import semantic_v3_contract_repair as repair
        raw = repair.project_published_v3(current)
        for contract in prior_contracts:
            if (contract['runtime'] not in raw['failure_intents']
                    or contract['guard'] not in raw['failure_intents']
                    or contract['acceptance'] not in raw['acceptances']
                    or contract['hint'] not in raw['slice_hints']
                    or contract['obligation'] not in current['obligations']):
                raise ValueError('inherited native runtime role contract changed')
        return prior_contracts + _contracts(current, bindings)

    try:
        contracts = load(predecessor, bundle)
    except (KeyError, TypeError, StopIteration) as exc:
        raise ValueError('runtime role provenance malformed') from exc
    if contracts:
        context = {'root': root, 'predecessor': predecessor, 'bundle': bundle,
                   'watched': watched, 'contracts': contracts}
        _active.set(context)


def permits(raw, oid, value, obligation):
    context = _active.get()
    if context is None:
        return False
    _unchanged(context)
    for contract in context['contracts']:
        if contract['runtime'] != raw or contract['obligation'] != obligation:
            continue
        if raw.get('obligation_ids') != [oid] or contract['guard'] not in value.get('failure_intents', []):
            continue
        if contract['acceptance'] not in value.get('acceptances', []):
            continue
        if contract['hint'] not in value.get('slice_hints', []):
            continue
        return True
    return False


def cache_identity():
    context = _active.get()
    if context is None:
        return None
    _unchanged(context)
    import semantic_compiler as sc
    return sc.sha256_value({'contracts': context['contracts'], 'files': {
        str(p.relative_to(context['root'])): d for p, d in context['watched'].items()},
        'validator_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})


def publish(out_dir, bundle):
    context = _active.get()
    if context is None:
        return
    _unchanged(context)
    import semantic_compiler as sc
    import semantic_v3_contract_repair as repair
    raw = repair.project_published_v3(bundle)
    # A repaired Acceptance cannot retain a stale exception. Only unchanged
    # role contracts survive; targeted changes must obtain a fresh handoff.
    for c in context['contracts']:
        oid = c['runtime']['obligation_ids'][0]
        obligation = next((o for o in bundle['obligations'] if o['obligation_id'] == oid), None)
        if not permits(c['runtime'], oid, raw, obligation):
            raise ValueError('published runtime role changed; fresh handoff required')
    sc.atomic_json(Path(out_dir) / _PROJECTION, {
        'schema': 'vdd.runtime-role-provenance.v1', 'authorizes': [],
        'semantic_plan_sha256': sc.sha256_value(bundle),
        'predecessor': context['predecessor'].relative_to(context['root']).as_posix(),
        'predecessor_sha256': sc.sha256_value(context['bundle']),
        'roles_sha256': sc.sha256_value(context['contracts'])})
