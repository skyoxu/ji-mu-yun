"""ADR-0041: execution-only repair of an already reviewed CER plan.

No semantic worker, implementation, execution receipt, or approval is created.
Only the public compiler CLI may invoke publish_repair to publish a successor.
"""
from __future__ import annotations

from copy import deepcopy
import ast
import json
from pathlib import Path, PurePosixPath
import shlex
import re
import sys


def _artifact_path(path):
    """Defer compiler import; keep logical artifact identities unchanged."""
    from semantic_compiler import _artifact_io_path
    return _artifact_io_path(path)


def repair_static_primary_bindings(bundle, workspace, slice_ids):
    """ADR-0041: drop only a proven redundant primary pytest OR filter.

    This is planning admission, not execution proof. Q6/terminal retain the
    entire module; the existing CER reader selects every required slice case.
    """
    selected = list(slice_ids)
    if not selected or len(set(selected)) != len(selected):
        raise ValueError('static-primary repair requires unique explicit slices')
    slices = {s['slice_id']: s for s in bundle['slices']}
    contexts = {c['slice_id']: c for c in bundle['agent_contexts']}
    acceptances = {a['acceptance_id']: a for a in bundle['acceptances']}
    if not set(selected) <= slices.keys() or not set(selected) <= contexts.keys():
        raise ValueError('unknown static-primary slice')
    tools = Path(workspace) / '.agents/skills/quick-dev-tdd-adapter/tools'
    sys.path.insert(0, str(tools))
    try:
        from case_selection import literal_nodes
    finally:
        sys.path.pop(0)
    repaired = deepcopy(bundle)
    target_contexts = {c['slice_id']: c for c in repaired['agent_contexts']}
    changes = []
    for sid in selected:
        item, context = slices[sid], contexts[sid]
        commands = context.get('validation_commands', [])
        argv = commands[0] if commands else []
        offset = 2 if argv[:2] == ['py', '-3'] else 1
        if not argv or (offset == 1 and argv[0] not in {'python', 'python3'}):
            raise ValueError('unsupported static-primary launcher')
        if argv[offset:offset+1] == ['-B']:
            offset += 1
        tail = argv[offset:]
        if len(tail) != 6 or tail[:2] != ['-m', 'pytest'] or tail[3:5] != ['-q', '-k']:
            raise ValueError('static-primary requires one module and a simple OR filter')
        path, expression = tail[2], tail[5]
        relative = PurePosixPath(path)
        if (not isinstance(path, str) or relative.is_absolute() or relative.as_posix() != path
                or any(p in {'..', '.', '.git', '.codex', '.aws'} for p in relative.parts)
                or '\\' in path or ':' in path or not relative.name.startswith('test_')
                or relative.suffix != '.py'):
            raise ValueError('unsafe static-primary test path')
        current = Path(workspace)
        for part in relative.parts:
            current = current / part
            if _artifact_path(current).is_symlink():
                raise ValueError('static-primary symlink refused')
        if not _artifact_path(current).is_file() or not current.resolve().is_relative_to(Path(workspace).resolve()):
            raise ValueError('static-primary module missing or outside workspace')
        forbidden = (context.get('forbidden_paths', []) + item.get('production_owners', [])
                     + item.get('rollback_scope', {}).get('production_paths', []))
        if path not in item.get('execution_snapshot_paths', []) or any(_inside(path, f) for f in forbidden):
            raise ValueError('static-primary target is not an owned frozen test')
        if not isinstance(expression, str) or not re.fullmatch(r'test_[A-Za-z0-9_]+(?: or test_[A-Za-z0-9_]+)*', expression):
            raise ValueError('unsupported static-primary filter expression')
        required = {m for aid in item['acceptance_ids'] for m in acceptances[aid]['assertion_ids']}
        nodes, reason = literal_nodes(workspace, [path], required)
        terms = expression.split(' or ')
        if nodes is None or not nodes or any(not any(t in n.split('::')[-1].split('[')[0] for t in terms) for n in nodes):
            raise ValueError('static-primary filter does not cover complete CER mapping: ' + reason)
        replacement = argv[:offset] + tail[:3] + ['-q']
        target_contexts[sid]['validation_commands'][0] = replacement
        changes.append({'slice_id': sid, 'before': argv, 'after': replacement,
                        'required_nodes': nodes, 'selection_reason': reason})
    return repaired, {'repair_mode': 'static-primary-bindings-only',
                      'affected_slices': selected, 'command_dispositions': changes,
                      'added_expected_red_intents': []}


def _eligible(acceptance, obligations):
    bound = [obligations[oid] for oid in acceptance['obligation_ids']]
    return bool(bound) and all(o['obligation_kind'] in {'behavior', 'quality'}
                               and o['requirement_type'] != 'Governance' for o in bound)


def _inside(path, parent):
    return path == parent or path.startswith(parent.rstrip('/') + '/')


def _declared_cer_assertions(path):
    """Return literal CER assertion markers from an already-existing test file."""
    try:
        tree = ast.parse(_artifact_path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        return None
    constants = {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }
    declared = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        # The repository's CER tests conventionally use
        # ``pytest.mark.cer_assertion(...)``.  Keep accepting the direct
        # ``cer_assertion(...)`` form, but inspect the nested marker name too;
        # otherwise existing authorable tests are falsely reported as having
        # no assertion binding during handoff repair.
        if node.func.attr != "cer_assertion":
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                declared.add(arg.value)
            elif isinstance(arg, ast.Name) and arg.id in constants:
                declared.add(constants[arg.id])
    return declared


def handoff_findings(bundle, workspace=None):
    """Check actual Quick Dev write/selector roles, without observing behavior."""
    if 'behavior_routing' not in bundle:
        return []
    findings = []
    obligations = {o['obligation_id']: o for o in bundle['obligations']}
    acceptances = {a['acceptance_id']: a for a in bundle['acceptances']}
    failures = {f['failure_intent_id']: f for f in bundle['failure_intents']}
    contexts = {c['slice_id']: c for c in bundle['agent_contexts']}
    assertions_by_test = {}
    for planned_slice in bundle['slices']:
        for test_path in planned_slice.get('execution_snapshot_paths', []):
            assertions_by_test.setdefault(test_path, set()).update(
                assertion for aid in planned_slice['acceptance_ids']
                for assertion in acceptances[aid]['assertion_ids'])
    for item in bundle['slices']:
        sid = item['slice_id']
        context = contexts.get(sid, {})
        owners, snapshots = set(item['production_owners']), set(item['execution_snapshot_paths'])
        if any(_inside(a, b) or _inside(b, a) for a in owners for b in snapshots):
            findings.append(f'{sid}:production-frozen-by-execution-snapshot')
        commands = context.get('validation_commands', [])
        # The current CER adapter is single-process pytest. Other adapters need
        # their own explicit contract, not a file-extension fallback.
        command = [v for v in commands[0] if v != '-B'] if commands else []
        offset = 2 if command[:2] == ['py', '-3'] else 1
        targets = command[offset + 2:] if command[offset:offset + 2] == ['-m', 'pytest'] else []
        paths = [v.split('::', 1)[0] for v in targets if v.endswith('.py') or '.py::' in v]
        authorable = set(item.get('planned_new_files', [])) | snapshots
        if not paths or any(p not in snapshots or p not in authorable or p in owners for p in paths):
            findings.append(f'{sid}:missing-authorable-pytest-entry')
        expected = {assertion for aid in item['acceptance_ids']
                    for assertion in acceptances[aid]['assertion_ids']}
        declared_for_slice = set()
        primary_declared = None
        if workspace is not None:
            # Acceptance coverage may intentionally be distributed across the
            # slice's frozen test surface.  Require exact slice-wide marker
            # coverage, not an impossible copy of every marker into each
            # individual pytest entry file.
            for raw_command in commands:
                other_command = [v for v in raw_command if v != '-B']
                other_offset = 2 if other_command[:2] == ['py', '-3'] else 1
                other_targets = (other_command[other_offset + 2:]
                                 if other_command[other_offset:other_offset + 2] == ['-m', 'pytest'] else [])
                for path in other_targets:
                    path = path.split('::', 1)[0]
                    if not (path.endswith('.py') or '.py::' in path):
                        continue
                    declared = _declared_cer_assertions(Path(workspace) / path)
                    if declared is not None:
                        declared_for_slice.update(declared)
            if paths:
                primary_declared = _declared_cer_assertions(Path(workspace) / paths[0])
        for p in paths:
            path_declared = (_declared_cer_assertions(Path(workspace) / p)
                             if workspace is not None else None)
            if any(_inside(p, f) for f in context.get('forbidden_paths', [])):
                findings.append(f'{sid}:test-entry-forbidden:{p}')
            # Q2 can incrementally author a shared planned test module. Existing
            # markers must all belong to this plan AND this exact test surface.
            # Unknown/empty/unrelated mappings still require binding repair.
            # This is authoring admission only, never runtime assertion proof.
            partial_planned = (p in item.get('planned_new_files', [])
                               and bool(path_declared)
                               and path_declared <= assertions_by_test.get(p, set()))
            if (workspace is not None and path_declared is not None
                    and not expected.issubset(path_declared)
                    and not expected.issubset(declared_for_slice)
                    and not partial_planned):
                findings.append(f'{sid}:existing-test-assertion-mismatch:{p}')
            if workspace is not None and p.endswith('_cer.py'):
                sibling = Path(workspace) / (p[:-7] + '.py')
                sibling_declared = _declared_cer_assertions(sibling) if _artifact_path(sibling).exists() else set()
                # A dedicated CER successor is the repaired binding.  A
                # legacy sibling carrying another slice's marker must not
                # invalidate that explicit successor; it remains untouched
                # regression surface for its original owner.
                if any(marker == 'other-slice' for marker in sibling_declared) and not paths:
                    findings.append(f'{sid}:existing-test-assertion-mismatch:{sibling.as_posix()}')
        for aid in item['acceptance_ids']:
            acceptance = acceptances[aid]
            if _eligible(acceptance, obligations) and not any(
                failures[fid]['failure_family'] == 'expected-red' for fid in acceptance['red_intent_ids']
            ):
                findings.append(f'{sid}:missing-behavior-red-route:{aid}')
    return findings


def _regression(command, *, windows_launcher=False):
    """Retain test runners; CLI/negative-fixture invocations need bound oracles."""
    argv = shlex.split(command[0]) if len(command) == 1 else list(command)
    argv = [v for v in argv if v != '-B']
    if windows_launcher and argv[:3] == ['python', '-m', 'pytest']:
        argv = ['py', '-3', *argv[1:]]
    argv = [v.replace('.agents/skills/vdd-execution-plan/tests',
                      '.agents/skills/vdd-execution-plan/scripts/tests') for v in argv]
    python_prefix = ['py', '-3'] if argv[:2] == ['py', '-3'] else ['python']
    offset = len(python_prefix)
    if argv[offset:offset + 2] == ['-m', 'unittest']:
        if 'discover' in argv:
            root = argv[argv.index('-s') + 1]
            pattern = argv[argv.index('-p') + 1] if '-p' in argv else 'test*.py'
            argv = [*python_prefix, '-m', 'pytest', root if '*' in pattern else root + '/' + pattern]
        else:
            target = argv[3]
            if '/' not in target:
                target = target.replace('.', '/') + '.py'
            argv = [*python_prefix, '-m', 'pytest', target]
    if len(argv) == offset + 1 and argv[:offset] == python_prefix and Path(argv[offset]).name.startswith('test_'):
        argv = [*python_prefix, '-m', 'pytest', argv[offset]]
    if argv[offset:offset + 2] == ['-m', 'pytest'] and not any('/validators' in v for v in argv):
        return argv, 'retained-regression'
    return None, 'bound-test-oracle-required'


def repair_bundle(bundle, test_root, workspace=None, windows_launcher_slices=()):
    import semantic_compiler as sc
    from semantic_behavior_contract import SCHEMA, project_intents, project_deferred
    if test_root is not None:
        from execution_contract import is_test_path
        selected_root = PurePosixPath(test_root)
        if (selected_root.is_absolute() or '..' in selected_root.parts or str(selected_root) != test_root
                or not is_test_path(test_root + '/test_probe.py')):
            raise ValueError('handoff test root must be an explicit normalized task test directory')
    result = deepcopy(bundle)
    launcher_slices = set(windows_launcher_slices)
    known_slices = {item['slice_id'] for item in result['slices']}
    if not launcher_slices <= known_slices:
        raise ValueError('Windows launcher repair references unknown slice')
    obligations = {o['obligation_id']: o for o in result['obligations']}
    failures = {f['failure_intent_id']: f for f in result['failure_intents']}
    added = []
    for acceptance in result['acceptances']:
        if not _eligible(acceptance, obligations) or any(
            failures[fid]['failure_family'] == 'expected-red' for fid in acceptance['red_intent_ids']
        ):
            continue
        # Add a test-failure role. Never relabel the existing guard/diagnostic,
        # nor treat a subject's intended rejection as an expected test failure.
        raw = {
            'acceptance_ids': [acceptance['acceptance_id']], 'failure_family': 'expected-red',
            'failure_id': 'CER-' + acceptance['acceptance_id'] + '-BEHAVIOR',
            'expected_outcome': 'fail',
            'selector_intent': 'Exercise the bound Given/When against the real production entry. '
                'Only a failing assertion of the unchanged observable and expected outcome may emit this marker. '
                'Expected subject rejection is a passing test when the oracle requires rejection. '
                'Import, setup, process launch, timeout and infrastructure faults must never emit this marker. '
                'Observable: ' + acceptance['oracle']['observable'] + ' Expected: ' + acceptance['oracle']['expected'],
        }
        raw['failure_intent_id'] = sc._stable_failure_intent_id(raw)
        result['failure_intents'].append(raw)
        failures[raw['failure_intent_id']] = raw
        acceptance['red_intent_ids'] = sorted([*acceptance['red_intent_ids'], raw['failure_intent_id']])
        added.append(raw['failure_intent_id'])
    dispositions = []
    contexts = {c['slice_id']: c for c in result['agent_contexts']}
    for item in result['slices']:
        sid = item['slice_id']
        # A V3 correction may already declare the sole real pytest file for
        # this slice.  Preserve that semantic binding; ordinal filenames are
        # only a deterministic fallback for plans with no declared test.
        declared_tests = sorted(
            p for p in item['planned_new_files']
            if p.endswith('.py') and p not in item['production_owners']
        )
        if len(declared_tests) == 1:
            test = declared_tests[0]
        elif test_root is not None:
            test = test_root + '/test_' + sid.lower() + '.py'
        else:
            raise ValueError(sid + ':unique declared test or explicit task test root required')
        if workspace is not None:
            expected = {assertion for aid in item['acceptance_ids']
                        for assertion in result['acceptances'][next(i for i, a in enumerate(result['acceptances']) if a['acceptance_id'] == aid)]['assertion_ids']}
            existing = _declared_cer_assertions(Path(workspace) / test)
            # A legacy test with another slice's literal markers is regression
            # only.  Allocate a new, stable CER target rather than changing
            # its marker or silently treating it as this slice's oracle.
            if existing is not None and not expected.issubset(existing):
                # A legacy fallback with another assertion cannot be reused as
                # the authorable entry. Allocate a deterministic fresh sibling
                # instead of repeatedly rebinding the same mismatched file.
                if test_root is None:
                    raise ValueError(sid + ':conflicting test markers require an explicit task test root')
                base = test_root + '/test_' + sid.lower() + '_cer'
                candidates = [base + '.py'] + [base + '_repair' + str(index) + '.py'
                    for index in range(2, 100)]
                for candidate in candidates:
                    candidate_path = Path(workspace) / candidate
                    declared_candidate = _declared_cer_assertions(candidate_path)
                    if not _artifact_path(candidate_path).exists() or declared_candidate is None or expected.issubset(declared_candidate):
                        test = candidate
                        break
                else:
                    raise ValueError(f'{sid}:no-dedicated-test-entry-available')
        context = contexts[sid]
        if any(_inside(test, p) for p in context.get('forbidden_paths', [])):
            raise ValueError(f'{sid}:planned-test-forbidden')
        item['execution_snapshot_paths'] = sorted({test, *(p for p in item['execution_snapshot_paths']
            if not any(_inside(p, owner) or _inside(owner, p) for owner in item['production_owners']))})
        item['planned_new_files'] = sorted({test, *item['planned_new_files']})
        item['allowed_write_paths'] = sorted({test, *item['allowed_write_paths']})
        related = [f for f in result['failure_intents'] if set(f['acceptance_ids']) & set(item['acceptance_ids'])]
        item['failure_intent_ids'] = sorted(f['failure_intent_id'] for f in related)
        selectors = sorted({f['selector_intent'] for f in related})
        item['proof']['selector_intents'] = selectors
        item['slice_input_hash'] = sc.sha256_value({k: v for k, v in item.items() if k != 'slice_input_hash'})
        launcher = sid in launcher_slices
        commands = [['py', '-3', '-m', 'pytest', test, '-q']] if launcher else [['python', '-m', 'pytest', test, '-q']]
        for command in context['validation_commands']:
            normalized, disposition = _regression(command, windows_launcher=launcher)
            dispositions.append({'slice_id': sid, 'original': command, 'disposition': disposition,
                                 'replacement': normalized or commands[0]})
            if normalized and normalized not in commands:
                commands.append(normalized)
            elif not normalized:
                context['contracts'].append('The dedicated assertion tests must cover the observable intent of '
                    + json.dumps(command, ensure_ascii=True) + ' using bounded fixtures, explicit arguments and '
                    'expected exit/verdict assertions. Help output, a schema document alone, or an unstarted '
                    'validator cannot prove the bound acceptance. Do not invoke live backends or mutate the real repository in a negative fixture.')
        context['validation_commands'] = commands
        context['allowed_paths'] = list(item['allowed_write_paths'])
        context['selector_intents'] = selectors
        context['contracts'].append('Each declared assertion needs a cer_assertion mapping and a meaningful '
            'independent oracle. Tests must invoke the real production entry. The plan is not a behavior '
            'observation. Keep governance/constraint failures non-authorizing; do not emit expected-red '
            'for them. Preserve all bound Given/When/Then and forbidden outcomes. No placeholder pass or synthetic RED.')
    result['pre_slice_coverage'] = sc.exact_cover(result['obligations'], result['acceptances'], result['failure_intents'])
    result['final_plan_coverage'] = sc.final_cover(result['pre_slice_coverage'], result['slices'])
    result['behavior_routing'] = {'schema': SCHEMA, 'intents': project_intents(result), 'deferred': project_deferred(result)}
    return result, {'added_expected_red_intents': added, 'command_dispositions': dispositions}


def declare_planned_tests(bundle, workspace, paths):
    """Declare already-bound absent Q2 tests, without new targets or write scope."""
    import subprocess
    import semantic_compiler as sc
    root = Path(workspace).resolve()
    if not paths or any(not isinstance(raw, str) or not raw for raw in paths):
        raise ValueError('planned-test declarations must contain non-empty strings')
    requested = set(paths)
    if len(requested) != len(paths):
        raise ValueError('planned-test declarations must be non-empty and unique')
    contexts = {item['slice_id']: item for item in bundle['agent_contexts']}
    owners = {p for item in bundle['slices'] for p in
              [*item['production_owners'], *item['rollback_scope']['production_paths']]}
    affected = {}
    for raw in sorted(requested):
        path = PurePosixPath(raw)
        if (not path.parts or path.is_absolute() or '..' in path.parts
                or str(path) != raw or '\\' in raw or ':' in raw
                or path.parts[0].casefold() in {'.git', '.codex', '.aws', '.ssh'}
                or 'tests' not in path.parts[:-1] or path.suffix != '.py'
                or not path.name.startswith('test_')):
            raise ValueError('planned-test path must be a normalized repository pytest file')
        if any(_inside(raw, owner) or _inside(owner, raw) for owner in owners):
            raise ValueError('planned-test cannot declare a production owner or rollback path')
        full = root / raw
        if any(_artifact_path(p).is_symlink() for p in (full, *full.parents) if p.is_relative_to(root)):
            raise ValueError('planned-test symlinks are forbidden')
        if any(_artifact_path(p).exists() and not _artifact_path(p).is_dir() for p in full.parents if p.is_relative_to(root)):
            raise ValueError('planned-test ancestor must be a directory')
        if not full.resolve().is_relative_to(root) or _artifact_path(full).exists():
            raise ValueError('planned-test must be absent inside the repository')
        # Both HEAD and index matter: staged deletion is not a genuinely new file.
        tracked = subprocess.run(['git','-C',str(root),'ls-files','--error-unmatch','--',raw],
                                 capture_output=True, check=False)
        prior = subprocess.run(['git','-C',str(root),'ls-tree','HEAD','--',raw],
                               capture_output=True, check=False)
        if tracked.returncode not in {0, 1} or prior.returncode != 0:
            raise ValueError('planned-test Git identity unavailable')
        if tracked.returncode == 0 or prior.stdout.strip():
            raise ValueError('planned-test cannot resurrect a tracked-deleted path')
        selected = [item for item in bundle['slices'] if raw in item['execution_snapshot_paths']]
        if not selected:
            raise ValueError('planned-test path is not referenced by any slice snapshot')
        for item in selected:
            context = contexts[item['slice_id']]
            if any(_inside(raw, p) for p in context.get('forbidden_paths', [])):
                raise ValueError('planned-test path is forbidden by the frozen context')
            commands = context.get('validation_commands', [])
            pytest_targets = {part.split('::',1)[0] for argv in commands
                              if isinstance(argv,list) and '-m' in argv
                              and argv.index('-m')+1 < len(argv) and argv[argv.index('-m')+1]=='pytest'
                              for part in argv[argv.index('-m')+2:]}
            if raw not in pytest_targets or not any(raw in text for text in context['selector_intents']):
                raise ValueError('planned-test must already bind pytest argv and selector intent')
            affected.setdefault(item['slice_id'], set()).add(raw)
    # A declaration-only successor must not retain another undeclared missing
    # fixture: otherwise it would repeat the original Q1 publication defect.
    for item in bundle['slices']:
        planned = set(item['planned_new_files']) | requested
        if any(not (_artifact_path(root / ref)).is_file() and ref not in planned
               for ref in item['execution_snapshot_paths']):
            raise ValueError('planned-test repair leaves an undeclared missing snapshot')
    # Validate every declaration before changing the copy. No original is mutated.
    result = deepcopy(bundle)
    for item in result['slices']:
        if item['slice_id'] not in affected:
            continue
        item['planned_new_files'] = sorted(set(item['planned_new_files']) | affected[item['slice_id']])
        item['slice_input_hash'] = sc.sha256_value({k:v for k,v in item.items() if k!='slice_input_hash'})
    return result, {'repair_mode':'declare-planned-tests-only',
                    'declared_planned_tests':sorted(requested),
                    'affected_slices':sorted(affected),
                    'added_expected_red_intents':[], 'command_dispositions':[]}


def repair_runtime_red_roles(bundle, failure_intent_ids):
    """Bind explicitly reviewed machine assertions, never infer human approval.

    Governance is a requirement category, not an execution outcome. An operator
    may select an existing intent after reviewing its machine oracle. Existing
    diagnostics remain intact; only real case-bound AssertionError can use the
    added role. No automatic conversion of governance/constraint intents occurs.
    """
    import semantic_compiler as sc
    from semantic_behavior_contract import SCHEMA, project_intents
    result = deepcopy(bundle)
    requested = set(failure_intent_ids)
    if not requested or len(requested) != len(failure_intent_ids):
        raise ValueError('runtime RED repair requires unique explicit failure intent IDs')
    index = {f['failure_intent_id']: f for f in result['failure_intents']}
    if not requested <= index.keys():
        raise ValueError('runtime RED repair references unknown failure intent')
    affected = set()
    additions = []
    for fid in sorted(requested):
        original = index[fid]
        if original['failure_family'] == 'expected-red' or len(original['acceptance_ids']) != 1:
            raise ValueError('runtime RED repair requires one non-RED Acceptance intent')
        aid = original['acceptance_ids'][0]
        acceptance = next(a for a in result['acceptances'] if a['acceptance_id'] == aid)
        selected = [item for item in result['slices'] if aid in item['acceptance_ids']]
        if len(selected) != 1 or acceptance.get('verification_lane') not in {'unit', 'integration', 'matrix', 'runtime'}:
            raise ValueError('runtime RED repair requires an executable slice oracle')
        item = selected[0]
        if not item['production_owners'] or not acceptance['assertion_ids'] or not acceptance['oracle']['observable']:
            raise ValueError('runtime RED repair lacks production/assertion/observable binding')
        if any(f['failure_family'] == 'expected-red' and aid in f['acceptance_ids'] for f in result['failure_intents']):
            raise ValueError('runtime RED role already exists for Acceptance')
        added = {**original, 'failure_family': 'expected-red',
            'selector_intent': original['selector_intent'] +
                ' Runtime test role: emit the existing failure ID only when a real assertion of this '
                'Acceptance oracle fails after invoking the production entry. A required subject rejection '
                'is a passing test. Human approval, Trust Approval, Consumer exceptions, setup/import '
                'errors, timeouts and harness binding errors cannot satisfy this role.'}
        added['failure_intent_id'] = sc._stable_failure_intent_id(added)
        result['failure_intents'].append(added)
        acceptance['red_intent_ids'] = sorted([*acceptance['red_intent_ids'], added['failure_intent_id']])
        item['failure_intent_ids'] = sorted([*item['failure_intent_ids'], added['failure_intent_id']])
        item['proof']['selector_intents'] = sorted([*item['proof']['selector_intents'], added['selector_intent']])
        item['slice_input_hash'] = sc.sha256_value({k: v for k, v in item.items() if k != 'slice_input_hash'})
        context = next(c for c in result['agent_contexts'] if c['slice_id'] == item['slice_id'])
        context['selector_intents'] = list(item['proof']['selector_intents'])
        context['contracts'].append('Explicit runtime RED role for ' + fid + ': only the bound executable '
            'assertion may emit ' + original['failure_id'] + '. The Governance requirement classification '
            'and all approval boundaries remain unchanged. This role is not an approval or observed RED.')
        affected.add(item['slice_id'])
        additions.append({'original_failure_intent_id': fid, 'runtime_failure_intent_id': added['failure_intent_id'],
                          'acceptance_id': aid, 'failure_id': original['failure_id']})
    result['pre_slice_coverage'] = sc.exact_cover(result['obligations'], result['acceptances'], result['failure_intents'])
    result['final_plan_coverage'] = sc.final_cover(result['pre_slice_coverage'], result['slices'])
    result['behavior_routing'] = {**result['behavior_routing'], 'schema': SCHEMA, 'intents': project_intents(result)}
    return result, {'runtime_red_role_bindings': additions, 'affected_slices': sorted(affected),
                    'unaffected_slices': [s['slice_id'] for s in result['slices'] if s['slice_id'] not in affected],
                    'command_dispositions': [], 'added_expected_red_intents': [a['runtime_failure_intent_id'] for a in additions]}


def repair_runtime_red_bindings(bundle, test_root, workspace, failure_intent_ids):
    """Retain handoff test rebinding while adding only reviewed runtime RED roles.

    A runtime-role repair may encounter an existing local CER test owned by a
    different slice.  Reuse the normal handoff's dedicated-test allocation,
    but discard its broad automatic RED additions before adding the explicitly
    selected runtime role.  This keeps the repair execution-only and local to
    the reviewed intent.
    """
    binding_findings = [finding for finding in handoff_findings(bundle, workspace)
                        if ':missing-behavior-red-route:' not in finding]
    if not binding_findings:
        repaired, delta = repair_runtime_red_roles(bundle, failure_intent_ids)
        delta['execution_binding_repair'] = {
            'command_dispositions': [], 'rebound_test_entries': False,
            'retained_current_bindings': True,
        }
        return repaired, delta
    rebound, handoff_delta = repair_bundle(bundle, test_root, workspace=workspace)
    generated = set(handoff_delta['added_expected_red_intents'])
    if generated:
        rebound['failure_intents'] = [item for item in rebound['failure_intents']
                                      if item['failure_intent_id'] not in generated]
        for acceptance in rebound['acceptances']:
            acceptance['red_intent_ids'] = [item for item in acceptance['red_intent_ids']
                                             if item not in generated]
        for item in rebound['slices']:
            item['failure_intent_ids'] = [value for value in item['failure_intent_ids']
                                          if value not in generated]
            failure_by_id = {failure['failure_intent_id']: failure for failure in rebound['failure_intents']}
            item['proof']['selector_intents'] = sorted(
                {failure_by_id[fid]['selector_intent'] for fid in item['failure_intent_ids']
                 if fid in failure_by_id}
            )
            item['slice_input_hash'] = __import__('semantic_compiler').sha256_value(
                {key: value for key, value in item.items() if key != 'slice_input_hash'})
    repaired, delta = repair_runtime_red_roles(rebound, failure_intent_ids)
    delta['execution_binding_repair'] = {
        'command_dispositions': handoff_delta['command_dispositions'],
        'rebound_test_entries': True,
        'retained_current_bindings': False,
    }
    return repaired, delta


def semantic_projection(bundle):
    """Fields that this execution repair is not authorized to change."""
    return {
        'obligations': bundle['obligations'],
        'acceptances': [{k: v for k, v in a.items() if k != 'red_intent_ids'} for a in bundle['acceptances']],
        'slices': [{**{k: v for k, v in s.items() if k not in {
            'slice_input_hash', 'failure_intent_ids', 'proof', 'planned_new_files',
            'allowed_write_paths', 'execution_snapshot_paths'}},
            'depends_on': sorted(s.get('depends_on', []))} for s in bundle['slices']],
        'proof_assertions': [s['proof']['assertion_ids'] for s in bundle['slices']],
        'deferred': bundle['behavior_routing'].get('deferred', []),
    }


def _project_slice_dependencies(bundle, expected=None):
    """ADR-0041: preserve explicit fields; fill only verified legacy omissions."""
    from execution_contract import derive_slice_dependencies, bind_slice_dependencies
    if expected is None:
        expected = derive_slice_dependencies(bundle['obligations'], bundle['slices'])
    missing = {s['slice_id'] for s in bundle['slices'] if 'depends_on' not in s}
    bind_slice_dependencies(bundle['slices'], expected)
    import semantic_compiler as sc
    for item in bundle['slices']:
        if item['slice_id'] in missing:
            item['slice_input_hash'] = sc.sha256_value({k: v for k, v in item.items() if k != 'slice_input_hash'})
    return bundle


def source_index_identity(source):
    """Hash the producer's exact legacy or case-section identity shape."""
    import semantic_compiler as sc
    value = ({'entries': source['entries'], 'companions': source['companions']}
             if 'companions' in source else source['entries'])
    return sc.sha256_value(value)


def publish_repair(*, root, requirements, predecessor, out_dir, test_root, runtime_red_intents=(), windows_launcher_slices=(), planned_tests=(), static_primary_slices=()):
    import semantic_compiler as sc
    from semantic_plan_contract import validate_semantic_bundle
    from semantic_chain_audit import audit_bundle
    root, predecessor, out_dir = root.resolve(), predecessor.resolve(), out_dir.resolve()
    for path in (predecessor, out_dir, requirements.resolve()):
        path.relative_to(root)
    if out_dir == predecessor or predecessor in out_dir.parents or (_artifact_path(out_dir).exists() and any(out_dir.iterdir())):
        raise ValueError('handoff successor must be a distinct empty sibling scope')
    def read(name):
        return json.loads((_artifact_path(predecessor / name)).read_text(encoding='utf-8'))
    original = read('semantic-plan-bundle.v1.json')
    from semantic_phase_source_scope import validate_bundle
    validate_bundle(root, original)
    from task_bindings import validate_consumed
    validate_consumed(root, original)
    state = read('compiler-state.v1.json')
    pending = state.get('state') == 'semantic-validated-pending-handoff'
    if state.get('state') not in {'plan-ready', 'semantic-validated-pending-handoff'} or state.get('semantic_plan_sha256') != sc.sha256_value(original):
        raise ValueError('handoff predecessor is not a hash-bound reviewed semantic bundle')
    if pending:
        receipt = read('semantic-handoff-pending.v1.json')
        if (receipt.get('schema') != 'vdd.semantic-handoff-pending.v1' or receipt.get('authorizes') != []
                or receipt.get('semantic_plan_sha256') != state['semantic_plan_sha256']):
            raise ValueError('handoff pending predecessor receipt is invalid')
        origin = root / receipt.get('origin_out_dir', '')
        try:
            out_dir.relative_to(origin.parent)
        except ValueError:
            raise ValueError('handoff pending successor is outside its originating repair scope')
        if not _artifact_path(origin).is_dir():
            raise ValueError('handoff pending predecessor origin is unavailable')
    else:
        # A published predecessor retains the established sibling-only rule.
        out_dir.relative_to(predecessor.parent)
    valid, errors = validate_semantic_bundle(original)
    if not valid or not audit_bundle(original)['valid']:
        raise ValueError('handoff predecessor contract invalid: ' + str(errors))
    source = read('source-index.v1.json')
    if source['sha256'] != source_index_identity(source):
        raise ValueError('handoff source index identity invalid')
    sources = set()
    source_rebindings = []
    source = deepcopy(source)
    for entry in source['entries']:
        path = root / entry['repository_relative_source_path']
        path.resolve().relative_to(root)
        sources.add(path.resolve())
        actual_hash = sc.sha256_bytes(_artifact_path(path).read_bytes())
        if actual_hash != entry['source_sha256']:
            frozen = '\n'.join(e['source_text'] for e in source['entries']
                if e['repository_relative_source_path'] == entry['repository_relative_source_path'])
            # Rebind bytes only if the ENTIRE text is reproduced by the frozen
            # source entries. No discarded preamble, changed requirement, or
            # unreviewed execution context may pass this equivalence test.
            if _artifact_path(path).read_text(encoding='utf-8').strip() != frozen.strip():
                raise ValueError('handoff source drift')
            source_rebindings.append({'source_ref': entry['source_ref'],
                'previous_sha256': entry['source_sha256'], 'current_sha256': actual_hash,
                'reason': 'entire-source-text-equals-frozen-entries'})
            entry['source_sha256'] = actual_hash
    if requirements.resolve() not in sources:
        raise ValueError('handoff requirements not in predecessor source identity')
    source['sha256'] = source_index_identity(source)
    recall_path = sc.published_recall_path(predecessor)
    alignment = read('semantic-alignment.v1.json')
    recall = json.loads(_artifact_path(recall_path).read_text(encoding='utf-8'))
    active = {o['obligation_id'] for o in original['obligations'] if o.get('status') == 'active'}
    if alignment.get('valid') is not True or recall.get('valid') is not True or set(recall['worker']['supported_obligation_ids']) != active:
        raise ValueError('handoff predecessor lacks complete independent semantic review')
    # Bind expected edges to the immutable predecessor BEFORE any repair.
    # Successor-written edges are never used as the expected graph.
    from execution_contract import derive_slice_dependencies
    expected_dependencies = derive_slice_dependencies(original['obligations'], original['slices'])
    expected_original = _project_slice_dependencies(deepcopy(original), expected_dependencies)
    if runtime_red_intents and windows_launcher_slices:
        raise ValueError('runtime RED role repair cannot combine Windows launcher repair')
    if planned_tests and (runtime_red_intents or windows_launcher_slices):
        raise ValueError('planned-test declarations cannot combine role or launcher repair')
    if static_primary_slices and (planned_tests or runtime_red_intents or windows_launcher_slices
                                 or test_root is not None):
        raise ValueError('static-primary repair cannot combine other handoff repairs')
    if static_primary_slices:
        repaired, delta = repair_static_primary_bindings(original, root, static_primary_slices)
    elif planned_tests:
        repaired, delta = declare_planned_tests(original, root, planned_tests)
    else:
        repaired, delta = (repair_runtime_red_bindings(original, test_root, root, runtime_red_intents)
                           if runtime_red_intents else repair_bundle(original, test_root, workspace=root,
                                                                     windows_launcher_slices=windows_launcher_slices))
    repaired = _project_slice_dependencies(repaired, expected_dependencies)
    validate_bundle(root, repaired)
    validate_consumed(root, repaired)
    repaired['plan_id'] = 'PLAN-' + sc.sha256_value({'source': source['sha256'], 'profile': original['profile']})[7:19].upper()
    if semantic_projection(expected_original) != semantic_projection(repaired):
        raise ValueError('handoff repair changed semantic scope')
    if not all(f in repaired['failure_intents'] for f in original['failure_intents']):
        raise ValueError('handoff repair changed historical failure intent')
    context_by_aid = {aid: c for c in repaired['agent_contexts'] for aid in c['acceptance_ids']}
    checks = {
        'V0A': sc.source_preflight(root, source),
        'V2': sc.guard_obligations(source, repaired['obligations']),
        'V3A': sc.semantic_preflight(repaired['obligations'], repaired['acceptances'], repaired['failure_intents']),
        'V7': sc.feasibility(root, repaired['slices'], repaired['acceptances'], repaired['failure_intents'], context_by_aid),
        'semantic-chain': audit_bundle(repaired),
    }
    valid, errors = validate_semantic_bundle(repaired)
    checks['final-validation'] = {'valid': valid, 'findings': errors}
    errors = handoff_findings(repaired, workspace=root)
    checks['quick-dev-handoff'] = {'valid': not errors, 'findings': errors}
    if any(not value['valid'] for value in checks.values()):
        return {'status': 'repair-vdd', 'checks': checks}
    report = {
        'schema': 'vdd.quick-dev-handoff-repair.v1', 'authorizes': [],
        'predecessor': predecessor.relative_to(root).as_posix(),
        'predecessor_sha256': sc.sha256_value(original), 'semantic_plan_sha256': sc.sha256_value(repaired),
        'semantic_projection_sha256': sc.sha256_value(semantic_projection(repaired)),
        'source_byte_rebindings': source_rebindings,
        'reused_stages': ['V1', 'V4'], 'repartitioned': False, 'model_called': False,
        'predecessor_review_sha256': {name: sc.sha256_bytes((_artifact_path(predecessor / name)).read_bytes()) for name in
            ['source-index.v1.json', 'semantic-alignment.v1.json', recall_path.relative_to(predecessor).as_posix()]},
        'checks': checks, **delta,
    }
    projections = {'obligations': 'obligations', 'acceptances': 'acceptances', 'failure-intents': 'failure_intents',
                   'pre-slice-coverage': 'pre_slice_coverage', 'slices': 'slices', 'final-plan-coverage': 'final_plan_coverage'}
    for name, key in projections.items():
        sc.atomic_json(out_dir / (name + '.v1.json'), repaired[key])
    for context in repaired['agent_contexts']:
        sc.atomic_json(out_dir / 'agent-context' / context['slice_id'] / 'agent-context.json', context)
    for name, value in [('source-index', source), ('semantic-alignment', alignment),
                        ('atomic-recall-alignment', recall), ('semantic-chain-audit', checks['semantic-chain']),
                        ('feasibility', checks['V7']), ('handoff-repair', report), ('semantic-plan-bundle', repaired)]:
        sc.atomic_json(out_dir / (name + '.v1.json'), value)
    sc.atomic_json(out_dir / 'compiler-state.v1.json', {**state,
        'plan_id': repaired['plan_id'],
        'state': 'plan-ready',
        'semantic_plan_sha256': sc.sha256_value(repaired),
        'execution_repair': 'handoff-repair.v1.json', 'reused_stages': ['V1', 'V4'],
        'completed_stages': ['V0', 'V0A', 'V2', 'V3A', 'V5', 'V6A', 'V7', 'final-validation', 'quick-dev-handoff']})
    return {'status': 'plan-ready', 'semantic_plan_sha256': sc.sha256_value(repaired),
            'slices': len(repaired['slices']), 'authorizes': [], 'model_called': False}
