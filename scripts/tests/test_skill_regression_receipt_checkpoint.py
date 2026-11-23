"""ADR-0041. Compare two serial publishers over the same native toy executions."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import pytest
from copy import copy, deepcopy
from time import perf_counter
from unittest.mock import patch


def test_committed_native_checkpoint(tmp_path):
    from scripts.tests.test_skill_regression_orchestrator import fixture, git
    import skill_baseline_catalog as catalog

    owner = fixture(tmp_path / 'owner')
    reader = tmp_path / 'reader'
    scripts = Path(__file__).resolve().parents[1]
    # Use actual clean reader code, independently of developer checkout dirt.
    for src in scripts.glob('skill_*.py'):
        if src.name.startswith(('skill_regression_', 'skill_baseline')):
            shutil.copyfile(src, owner / 'scripts' / src.name)
    shutil.copytree(owner / 'scripts', reader / 'scripts')
    git(reader, 'init', '-q')
    git(reader, 'add', 'scripts')
    git(reader, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@invalid',
        'commit', '-qm', 'Fixed toy admission reader')
    policy = owner / '.agents/skill-baselines/policy.v1.json'
    data = json.loads(policy.read_bytes())
    beta = data['catalog']['targets'][1]
    beta['required_by'] = ['vdd']
    beta['consumers'] = [c for c in beta['consumers'] if c['consumer'] == 'vdd']
    feature = owner / 'tests/test_feature.py'
    feature.write_text(feature.read_text().replace('assert sum([1,2]) == 3',
                       "from pathlib import Path\n    assert not (Path(__file__).parents[1] / 'logs' / 'fail-beta').exists()"),
                       encoding='utf-8')
    for index, name in enumerate(('gamma', 'delta', 'epsilon', 'zeta'), 2):
        selector = 'tests/test_feature.py::test_' + name
        row = deepcopy(beta)
        row.update(selector=selector, target_id=catalog.target_id(selector))
        row['consumers'][0].update(obligation_id=catalog.obligation_id(row['target_id'], 'vdd'),
                                   legacy_index=index, legacy_key='vdd:' + str(index))
        data['catalog']['targets'].append(row)
        with feature.open('a', encoding='utf-8') as stream:
            stream.write(f'\ndef test_{name}():\n    assert len("{name}") == {len(name)}\n')
    policy.write_text(json.dumps(data), encoding='utf-8')
    git(owner, 'add', '.')
    git(owner, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@invalid',
        'commit', '-qm', 'Declare single-member toy inputs')
    env = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1',
               PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    result = subprocess.run([sys.executable, '-X', 'utf8', '-B', __file__, str(reader)],
                            cwd=owner, env=env, text=True, capture_output=True, timeout=300)
    assert result.returncode == 0, result.stderr + result.stdout
    print('\n'.join(line for line in result.stdout.splitlines() if line.startswith(('comparison', 'refusal', 'interruption'))))


def exercise(reader):
    sys.path.insert(0, str(reader / 'scripts'))
    import skill_baseline as api
    import skill_baseline_continuation as cont
    import skill_baseline_evidence as evidence
    import skill_regression_orchestrator as orch
    import skill_regression_s2_frozen_dispatch as fresh
    from skill_regression_receipt_retention import ReceiptRetention

    root = Path.cwd()
    targets = [r['selector'] for r in api.policy(root)['catalog']['targets']]
    targets.sort(key=lambda t: (not t.endswith('::test_alpha'), t))
    names = ['quick-dev', 'vdd']
    proposed = orch.plan(api, root, names, targets, workers=1, batch=False)
    paid = [k for k, v in proposed['coverage']['obligations'].items() if v['selector'] == targets[0]]
    os.environ[orch.COMPOSITION_START_OPTION] = json.dumps({'plan_id':proposed['plan_id'], 'obligations':paid})
    try:
        orch.run(api, root, names, targets, 'logs/base', workers=1, batch=False,
                 new_cycle='toy-base', stop_on_invalid_receipt=True)
    finally:
        os.environ.pop(orch.COMPOSITION_START_OPTION, None)
    ref = cont._reference(api, root, root/'logs/base/native/run.json')
    fresh.DESTINATION = root
    fresh.PARENT = ref['sha256']
    fresh.SCOPES.update({sel:('vdd', f'toy-{n}') for n,sel in enumerate(targets[1:])})
    journal = root/'logs/toy-journal.json'

    def read_head(directory):
        assert directory == root
        return json.loads(journal.read_bytes())['head']

    def commit(head):
        tmp = journal.with_suffix('.tmp')
        tmp.write_bytes(api.wire({'head':head}))
        tmp.replace(journal)
        assert read_head(root) == head

    commit(ref)
    chains = [ReceiptRetention(secrets.token_bytes(32)),
              ReceiptRetention(secrets.token_bytes(32), admission_journal=journal)]
    attempts = []
    for number, sel in enumerate(targets[1:]):
        fresh.dispatch(api, root, ref, sel)  # The CLI returns review-required for a valid native pass.
        path = fresh.fresh_path(sel)
        state = cont._run_read(api, root, path)
        member, = state['claims']
        attempt, = state['attempts']
        attempts.append(attempt)
        assert state['terminal_reason'] == 'completed'
        if number == 2:
            old_sel, old_path, old_member, old_state, old_attempt = first
            native = evidence.verify_attempt(api, root, old_attempt)
            artifact = root/native['artifacts']['case-report.json']['path']
            raw = artifact.read_bytes()
            lease = root/'logs/workflow-unit-budgets/skill-baseline/.leases'/(cont._scope_lease_key(api,old_sel)+'.json')
            assert not lease.exists()
            before = orch.git_state(api,root)
            for file, change, expected in [(artifact, bytes([raw[0]^1])+raw[1:], 'changed'),
                                           (lease, b'{}', 'held')]:
                original = file.read_bytes() if file.exists() else None
                try:
                    file.parent.mkdir(parents=True,exist_ok=True)
                    file.write_bytes(change)
                    assert orch.git_state(api,root) == before
                    errors = []
                    for chain in chains:
                        with pytest.raises(ValueError, match=expected) as denied:
                            orch.save_receipt_successor(api, root, ref, [member], [path],
                                                        scoped_parent=True, retention=chain)
                        errors.append(str(denied.value))
                    assert errors[0] == errors[1]
                    print('refusal', file.name, errors[1], flush=True)
                    assert read_head(root) == ref
                finally:
                    if original is None:
                        file.unlink()
                    else:
                        file.write_bytes(original)
            # A byte change to an otherwise valid ignored descriptor invalidates
            # precisely that old witness. Interrupt the real seal before it can
            # publish an acknowledgement or cause a journal update.
            descriptor = (root / old_path).parents[1] / 'orchestration-plan.json'
            original = descriptor.read_bytes()
            domain = root / orch.RECEIPT_SUCCESSORS
            fresh_members = set(fresh.retained_head(api, root, ref)[2])
            existing = set(domain.iterdir())
            interrupted = copy(chains[1])
            try:
                descriptor.write_bytes(original + b' ')
                assert orch.git_state(api, root) == before
                with patch.object(orch, '_supplement_observation', wraps=orch._supplement_observation) as deep:
                    with patch.object(interrupted, 'publish', side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
                        orch.save_receipt_successor(api, root, ref, [member], [path],
                                                    scoped_parent=True, retention=interrupted)
                assert sorted(c.args[2] for c in deep.call_args_list) == sorted([old_path, path])
                assert interrupted.ack['binding']['head'] == ref and read_head(root) == ref
                orphan, = set(domain.iterdir()) - existing
                sealed = cont._reference(api, root, orphan / 'successor.json')
                assert set(fresh.retained_head(api, root, sealed)[2]) == fresh_members | {member}
                with pytest.raises(ValueError, match='stale-head'):
                    fresh.retained_head(api, root, ref)
                print('interruption', 'journal preserved; one old descriptor reverified', flush=True)
                # Restore the toy publication boundary for the paired measurements.
                orphan.rename(root/'logs'/'interrupted-seal')
            finally:
                descriptor.write_bytes(original)
        if number == 4:
            (root/'logs'/'fail-beta').touch()
            failed = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(root/'scripts/skill_baseline.py'),
                    'orchestrate-run','--mode','clean','--skill','vdd','--workers','1','--no-batch',
                    '--target',first[0],'--new-cycle','later-failure','--out','logs/later-failure'],
                    cwd=root, capture_output=True, text=True, timeout=45)
            bad = cont._run_read(api, root, 'logs/later-failure/native/run.json')
            assert failed.returncode and bad['terminal_reason'] == 'partial'
            assert bad['claims'][first[2]]['evidence_state'] == 'failed'
            errors = []
            for chain in chains:
                with pytest.raises(ValueError, match='failure') as denied:
                    orch.save_receipt_successor(api,root,ref,[member],[path],scoped_parent=True,retention=chain)
                errors.append(str(denied.value))
            assert errors[0] == errors[1] and read_head(root) == ref
            print('refusal later native failure', errors[1], flush=True)
            break
        results = {}
        order = (1, 0) if number % 2 else (0, 1)
        for position, arm in enumerate(order):
            chain = chains[arm]
            stats = dict(candidate=0, old_child_deep=0, input_contract=0, old_projection=0, old_attempt_reads=0)
            project, native_read = fresh.project, orch._retained_native

            def project_item(*args, **kwargs):
                if kwargs.get('prior') is not None:
                    stats['old_projection'] += 1
                return project(*args, **kwargs)

            def native_item(*args, **kwargs):
                if args[2] in attempts[:-1]:
                    stats['old_attempt_reads'] += 1
                return native_read(*args, **kwargs)

            candidate, claim, contract = api.candidate, evidence.claim, evidence.input_contract

            def build(*a, **kw):
                stats['candidate'] += 1
                return candidate(*a, **kw)

            def classify(*a, **kw):
                if (kw.get('live') and a[4] in attempts[:-1]
                        and a[2]['execution_policy']['mode'] == 'clean'):
                    stats['old_child_deep'] += 1
                return claim(*a, **kw)

            def inputs(*a, **kw):
                stats['input_contract'] += 1
                return contract(*a, **kw)

            start = perf_counter()
            with (patch.object(api, 'candidate', build), patch.object(evidence, 'claim', classify),
                  patch.object(fresh, 'project', project_item), patch.object(orch, '_retained_native', native_item),
                  patch.object(evidence, 'input_contract', inputs)):
                saved = orch.save_receipt_successor(api, root, ref, [member], [path], scoped_parent=True, retention=chain)
            assert saved['passed'] == len(paid) + number + 1 and not chain.publication_error
            stats['seconds'] = round(perf_counter()-start, 3)
            print('comparison', number, arm, json.dumps(stats), flush=True)
            folder = (root/saved['run']['path']).parent
            results[arm] = (saved, [p.read_bytes() for p in sorted(folder.iterdir())], stats)
            if position == 0:
                folder.rename(root/'logs'/f'comparison-{number}')
        assert results[0][:2] == results[1][:2]
        assert results[0][2]['old_child_deep'] == number
        assert results[1][2]['old_child_deep'] == 0
        if number == 3:
            assert results[1][2]['candidate'] < results[0][2]['candidate']
        if number:
            assert chains[1].reused == number
        # An unpublished acknowledgement cannot advance the serial journal.
        head = saved['run']
        try:
            orch.save_receipt_successor(api,root,head,[member],[path],retention=chains[1])
        except ValueError as err:
            assert 'stale-head' in str(err)
        else:
            raise AssertionError('Used a sealed but uncommitted head')
        assert read_head(root) == ref
        _, _, covered = fresh.retained_head(api,root,head)
        assert len(covered) == saved['passed']
        commit(head)
        if number == 0:
            first = (sel, path, member, state, attempt)
        if number:
            try:
                fresh.retained_head(api,root,ref)
            except ValueError as err:
                assert 'stale-head' in str(err)
            else:
                raise AssertionError('Reopened old journal position')
        try:
            fresh.select_one(api,root,head,sel)
        except ValueError as err:
            assert 'already-accepted' in str(err)
        else:
            raise AssertionError('Dispatched a credited member twice')
        ref = head
    assert len(attempts) == len({v['sha256'] for v in attempts}) == 5


def test_final_read_rechecks_only_consumers_of_changed_contract(tmp_path, monkeypatch):
    from scripts.tests.test_skill_regression_orchestrator import api, evidence
    from skill_regression_receipt_retention import ReceiptTransaction

    def current_contract(module, root, row):
        return (root / row['file']).read_bytes()

    monkeypatch.setattr(evidence, 'input_contract', current_contract)
    transaction = ReceiptTransaction(api, tmp_path)
    checked = []
    for member, relative in [('a', 'shared'), ('b', 'shared'), ('c', 'other')]:
        (tmp_path / relative).write_bytes(b'first')
        transaction.obligation = member
        assert transaction.contract({'file':relative}) == b'first'
        transaction.recheck[member] = lambda entries, member=member: checked.append(member) is None
    assert transaction.current({}) and not checked
    (tmp_path / 'shared').write_bytes(b'other')
    assert transaction.current({}) and checked == ['a', 'b']


if __name__ == '__main__':
    exercise(Path(sys.argv[1]))
