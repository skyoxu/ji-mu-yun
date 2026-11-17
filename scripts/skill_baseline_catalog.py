"""ADR-0041/ADR-0062: source-owned regression catalog and compatibility views.

Catalog declarations describe required coverage. They do not execute tests,
certify dependency completeness, reuse evidence, or grant admission.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path, PurePosixPath

POLICY_PATH = '.agents/skill-baselines/policy.v1.json'
POLICY_V1 = 'toolchain.skill-baseline-policy.v1'
POLICY_V2 = 'toolchain.skill-baseline-policy.v2'
CATALOG_V1 = 'toolchain.skill-regression-catalog.v1'
COMPONENT_V1 = 'toolchain.runtime-component-policy.v1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _fail(reason):
    raise ValueError('CATALOG:' + reason)


def target_id(selector):
    """Seed a new semantic target; persisted IDs survive selector relocation."""
    return 'target-' + hashlib.sha256(('regression-target.v1\0' + selector).encode('utf-8')).hexdigest()


def obligation_id(target, consumer):
    return 'obligation-' + hashlib.sha256(('regression-obligation.v1\0' + target + '\0' + consumer).encode('utf-8')).hexdigest()


def _strings(value, field, *, empty=False):
    if (not isinstance(value, list) or (not value and not empty)
            or any(not isinstance(v, str) or not v for v in value)
            or len(set(value)) != len(value)):
        _fail('invalid-' + field)
    return value


def _canonical_source(source):
    return (isinstance(source, str) and bool(source) and source == source.strip()
            and source not in {'.', '..'} and '\\' not in source and ':' not in source
            and '\x00' not in source and not PurePosixPath(source).is_absolute()
            and '..' not in PurePosixPath(source).parts
            and PurePosixPath(source).as_posix() == source)


def _unrelated_evidence(value):
    """Validate a locator declaration only; consumers must verify bytes/applicability."""
    if (not isinstance(value, dict) or set(value) != {'source', 'source_sha256', 'reason'}
            or not isinstance(value['source'], str) or not isinstance(value['source_sha256'], str)
            or re.fullmatch(r'[0-9a-f]{64}', value['source_sha256']) is None
            or not isinstance(value['reason'], str) or not value['reason'].strip()):
        return False
    parts = value['source'].split('::')
    return (_canonical_source(parts[0])
            and all(re.fullmatch(r'[A-Za-z_]\w*(?:\[.+\])?', part) for part in parts[1:]))


def _source(selector):
    if not isinstance(selector, str) or not selector:
        _fail('invalid-selector')
    parts = selector.split('::')
    source = parts[0]
    if (not _canonical_source(source) or not source.endswith('.py')
            or 'test' not in PurePosixPath(source).name or any(not p for p in parts)):
        _fail('unsafe-selector:' + selector)
    return source


def _catalog(raw):
    if not isinstance(raw, dict) or raw.get('schema') != POLICY_V2:
        _fail('unsupported-policy-version')
    catalog = raw.get('catalog')
    if not isinstance(catalog, dict) or catalog.get('schema') != CATALOG_V1:
        _fail('unsupported-catalog-version')
    skills = raw.get('skills')
    targets = catalog.get('targets')
    if (not isinstance(skills, dict) or not skills or not isinstance(targets, list) or not targets
            or any(not isinstance(s, dict) or 'suites' in s for s in skills.values())):
        _fail('parallel-or-invalid-inventory')
    seen_targets, seen_selectors, seen_obligations = set(), set(), set()
    legacy, component_positions = set(), set()
    for row in targets:
        if not isinstance(row, dict):
            _fail('invalid-target')
        selector = row.get('selector')
        _source(selector)
        identity = row.get('target_id')
        if (not isinstance(identity, str) or re.fullmatch(r'target-[0-9a-f]{64}', identity) is None
                or identity in seen_targets):
            _fail('duplicate-or-invalid-target-id')
        if selector in seen_selectors:
            _fail('duplicate-selector')
        seen_targets.add(identity)
        seen_selectors.add(selector)
        if not isinstance(row.get('contract_revision'), str) or not row['contract_revision']:
            _fail('missing-contract-revision')
        if not isinstance(row.get('actual_owner'), str) or not row['actual_owner']:
            _fail('missing-owner')
        required = _strings(row.get('required_by'), 'required-by', empty=True)
        consumers = row.get('consumers')
        if not isinstance(consumers, list) or not consumers:
            _fail('missing-consumers')
        names = set()
        for claim in consumers:
            if not isinstance(claim, dict):
                _fail('invalid-obligation')
            name = claim.get('consumer')
            oid = claim.get('obligation_id')
            if (name not in skills or name in names or not isinstance(oid, str)
                    or re.fullmatch(r'obligation-[0-9a-f]{64}', oid) is None or oid in seen_obligations):
                _fail('duplicate-or-invalid-obligation')
            names.add(name)
            seen_obligations.add(oid)
            role, relationship = claim.get('role'), claim.get('relationship')
            if (role not in {'primary', 'component', 'incidental'}
                    or relationship not in {'required', 'unknown', 'unrelated'}
                    or not isinstance(claim.get('rationale'), str) or not claim['rationale']):
                _fail('unclassified-obligation')
            if relationship in {'required', 'unknown'}:
                if name not in required or role == 'incidental':
                    _fail('unknown-or-required-edge-cannot-be-incidental')
            elif role != 'incidental' or name in required or not _unrelated_evidence(claim.get('unrelated_evidence')):
                _fail('unproved-incidental-edge')
            index = claim.get('legacy_index')
            if index is not None:
                key = (name, index)
                if (type(index) is not int or index < 0 or key in legacy
                        or claim.get('legacy_key') != name + ':' + str(index)):
                    _fail('duplicate-or-invalid-legacy-index')
                legacy.add(key)
            elif 'legacy_key' in claim:
                _fail('legacy-key-without-index')
            if 'component_index' in claim:
                index = claim['component_index']
                key = (name, index)
                if type(index) is not int or index < 0 or key in component_positions or name not in required:
                    _fail('duplicate-or-invalid-component-index')
                component_positions.add(key)
        if set(required).intersection(skills) - names:
            _fail('required-consumer-without-obligation')
    components = catalog.get('components')
    if (not isinstance(components, dict) or set(components) != {'schema', 'authority', 'skills'}
            or components.get('schema') != COMPONENT_V1 or not isinstance(components.get('authority'), str)
            or not isinstance(components.get('skills'), dict)):
        _fail('unsupported-component-version')
    for name, row in components['skills'].items():
        if name not in skills or not isinstance(row, dict) or set(row) != {'reviewed_paths'}:
            _fail('parallel-component-inventory')
        for source in _strings(row['reviewed_paths'], 'reviewed-paths', empty=True):
            if not _canonical_source(source):
                _fail('unsafe-component-source')
        if not any(n == name for n, _ in component_positions):
            _fail('missing-component-obligations')
    if any(n not in components['skills'] for n, _ in component_positions):
        _fail('missing-component-consumer')
    execution = raw.get('regression_execution', {})
    for field in ('parallel_targets', 'independent_targets', 'deduplicate_targets'):
        if not set(_strings(execution.get(field, []), field, empty=True)) <= seen_selectors:
            _fail('unknown-execution-target:' + field)
    return catalog


def _ordered(catalog, consumer, *, component=False):
    rows = [(target, claim) for target in catalog['targets'] for claim in target['consumers']
            if claim['consumer'] == consumer and (not component or 'component_index' in claim)]
    field = 'component_index' if component else 'legacy_index'
    return sorted(rows, key=lambda pair: (pair[1].get(field, float('inf')), pair[0]['target_id']))


def load_policy(raw):
    """Derive the legacy API without mutating the sole persisted inventory."""
    if isinstance(raw, dict) and raw.get('schema') == POLICY_V1:
        return deepcopy(raw)
    catalog = _catalog(raw)
    result = deepcopy(raw)
    for name, row in result['skills'].items():
        row['suites'] = [target['selector'] for target, _ in _ordered(catalog, name)]
    result['catalog']['targets'].sort(key=lambda r: r['target_id'])
    for row in result['catalog']['targets']:
        row['consumers'].sort(key=lambda c: c['obligation_id'])
    return result


def component_policy(raw):
    """Return the original public component shape, with no independent targets."""
    catalog = _catalog(raw)
    result = deepcopy(catalog['components'])
    for name, row in result['skills'].items():
        row['targets'] = [target['selector'] for target, _ in _ordered(catalog, name, component=True)]
    return result


def obligations(raw, consumer):
    """Query explicit required edges and roles; ownership never decides them."""
    catalog = _catalog(raw)
    if consumer not in raw['skills']:
        _fail('unknown-consumer:' + str(consumer))
    return [dict(deepcopy(claim), target_id=target['target_id'], selector=target['selector'],
                 actual_owner=target['actual_owner'], required=consumer in target['required_by'])
            for target, claim in _ordered(catalog, consumer)]


def diagnostics(raw, root, *, include_unknown=False):
    """Static presence diagnostics only; never import or execute test sources.

    Unknown dynamic inputs remain visible on request and cannot prove reuse.
    Parameterized runtime collection remains the existing collector's authority.
    """
    catalog = _catalog(raw)
    root = Path(root).resolve()
    result, parsed = [], {}
    def report(row, code, detail):
        result.append({'target_id': row['target_id'], 'selector': row['selector'],
                       'code': code, 'detail': detail, 'required_by': list(row['required_by'])})
    for row in sorted(catalog['targets'], key=lambda r: r['target_id']):
        source = _source(row['selector'])
        physical = root / source
        if not physical.resolve().is_relative_to(root) or not physical.is_file():
            report(row, 'missing-source', source)
            continue
        if source not in parsed:
            try:
                parsed[source] = ast.parse(physical.read_text(encoding='utf-8-sig'))
            except (OSError, SyntaxError, UnicodeError):
                parsed[source] = None
        tree = parsed[source]
        if tree is None:
            report(row, 'unreadable-source', source)
        else:
            nodes = tree.body
            scope = tree
            for name in row['selector'].split('::')[1:]:
                name = name.split('[', 1)[0]
                node = next((n for n in nodes if isinstance(n, (ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)) and n.name == name), None)
                if node is None:
                    if isinstance(scope, ast.ClassDef) and scope.bases:
                        report(row, 'unresolved-selector', 'Native collection required for inherited selector: ' + row['selector'])
                    else:
                        report(row, 'missing-selector', row['selector'])
                    break
                scope, nodes = node, node.body
        if include_unknown:
            dependency = row.get('dependency_contract')
            if not isinstance(dependency, dict) or dependency.get('status') != 'complete':
                report(row, 'unknown-dependencies', 'Dynamic read completeness is not established')
            environment = row.get('environment_profile')
            if not isinstance(environment, dict) or environment.get('status') in {None, 'unknown'}:
                report(row, 'unknown-environment', 'Environment profile completeness is not established')
            isolation = row.get('isolation')
            if not isinstance(isolation, dict) or isolation.get('state_completeness') in {None, 'unknown'}:
                report(row, 'unknown-isolation', 'Isolation state completeness is not established')
            for field in ('dependency_contract', 'environment_profile', 'resource_keys', 'isolation',
                          'grouping_constraints', 'discovery'):
                if field not in row:
                    report(row, 'missing-metadata', field)
    return result
