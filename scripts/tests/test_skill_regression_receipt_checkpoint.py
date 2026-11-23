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
    for index, name in enumerate(('gamma', 'dual', 'epsilon', 'zeta'), 2):
        selector = 'tests/test_feature.py::test_' + name
        row = deepcopy(beta)
        row.update(selector=selector, target_id=catalog.target_id(selector))
        row['consumers'][0].update(obligation_id=catalog.obligation_id(row['target_id'], 'vdd'),
                                   legacy_index=index, legacy_key='vdd:' + str(index))
        if name == 'dual':
            other = deepcopy(next(c for c in data['catalog']['targets'][0]['consumers'] if c['consumer']=='quick-dev'))
            other.update(obligation_id=catalog.obligation_id(row['target_id'],'quick-dev'),
                         legacy_index=1, legacy_key='quick-dev:1')
            row['required_by'] = ['quick-dev','vdd']
            row['consumers'].insert(0,other)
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
    from skill_regression_receipt_retention import ReceiptRetention, ReceiptTransaction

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
    admitted = 0
    strict_members = 0
    for number, sel in enumerate(targets[1:]):
        group, = [g for g in proposed['coverage']['physical_groups'].values() if g['selector']==sel]
        members = group['members']
        if len(members)>1:
            fresh.SETTLED[sel] = members
        fresh.dispatch(api, root, ref, sel)  # The CLI returns review-required for a valid native pass.
        path = fresh.fresh_path(sel)
        state = cont._run_read(api, root, path)
        member, = state['claims']
        attempt, = state['attempts']
        attempts.append(attempt)
        assert state['terminal_reason'] == 'completed'
        if number == 2:
            # Both A members now have committed proofs. Remove only A2's node
            # coverage at the member validator input; leave its signed ledger
            # and the shared physical attempt untouched.
            check_members = orch.validate_composition_retained
            received = []
            def incomplete_coverage(module, directory, plan, claims, origin, **options):
                if set(claims) == {attempt_members[1]}:
                    sibling = attempt_members[1]
                    assert claims[sibling]['nodes'] and options['ledger_entries']
                    claims = {sibling:{**claims[sibling], 'nodes':[]}}
                    received.append(sibling)
                return check_members(module,directory,plan,claims,origin,**options)
            ack = chains[1].ack
            with (patch.object(orch,'validate_composition_retained',incomplete_coverage),
                  patch.object(fresh,'project',wraps=fresh.project) as projects,
                  pytest.raises(ValueError,match='retained-proof-drift')):
                orch.save_receipt_successor(api,root,ref,members,[path],scoped_parent=True,retention=chains[1])
            assert [c.args[6] for c in projects.call_args_list] == [attempt_members[0],first[2],attempt_members[1]]
            assert received == [attempt_members[1]] and chains[1].ack == ack and read_head(root) == ref
            print('refusal warm A1,B,A2 missing A2 node coverage; journal and acknowledgement unchanged',flush=True)
            old_sel, old_path, old_member, old_state, old_attempt = first
            native = evidence.verify_attempt(api, root, old_attempt)
            artifact = root/native['artifacts']['case-report.json']['path']
            raw = artifact.read_bytes()
            lease = root/'logs/workflow-unit-budgets/skill-baseline/.leases'/(cont._scope_lease_key(api,old_sel)+'.json')
            assert not lease.exists()
            gate_file = (root/old_path).parents[1].with_suffix('.launch.json')
            bad_gate = {**json.loads(gate_file.read_bytes()), 'native_plan_id':'wrong'}
            before = orch.git_state(api,root)
            for file, change, expected in [(artifact, bytes([raw[0]^1])+raw[1:], 'changed'),
                                           (lease, b'{}', 'held'), (gate_file, api.wire(bad_gate), 'launch-binding')]:
                original = file.read_bytes() if file.exists() else None
                try:
                    file.parent.mkdir(parents=True,exist_ok=True)
                    file.write_bytes(change)
                    assert orch.git_state(api,root) == before
                    errors = []
                    for chain in chains:
                        with pytest.raises(ValueError, match=expected) as denied:
                            orch.save_receipt_successor(api, root, ref, members, [path],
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
            # Change this one launch after projection and before sealing. Closing
            # reads must find the change and retry only the dependent static check.
            raw_gate = gate_file.read_bytes()
            check = ReceiptTransaction.current
            def changed_at_seal(transaction, entries):
                gate_file.write_bytes(api.wire(bad_gate))
                return check(transaction, entries)
            old_ack = chains[1].ack
            try:
                with (patch.object(ReceiptTransaction, 'current', changed_at_seal),
                      patch.object(fresh, '_check_static_projection', wraps=fresh._check_static_projection) as binds,
                      pytest.raises(ValueError,match='launch-binding')):
                    orch.save_receipt_successor(api,root,ref,members,[path],scoped_parent=True,retention=chains[1])
                assert binds.call_args_list[-1].args[5] == old_member
                assert sum(call.args[5] == old_member for call in binds.call_args_list) == 1
                assert chains[1].ack == old_ack and read_head(root) == ref
                print('refusal changed launch at seal',flush=True)
            finally:
                gate_file.write_bytes(raw_gate)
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
                        orch.save_receipt_successor(api, root, ref, members, [path],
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
                    orch.save_receipt_successor(api,root,ref,members,[path],scoped_parent=True,retention=chain)
                errors.append(str(denied.value))
            assert errors[0] == errors[1] and read_head(root) == ref
            print('refusal later native failure', errors[1], flush=True)
            break
        if len(members)==2:
            # Only the sibling gets incompatible coverage. Exercise the real
            # comparator against the same authenticated attempt for both members.
            sibling, = set(members)-{member}
            attempt_members = (member,sibling)
            real_claim = evidence.claim
            def incompatible_member(module, directory, plan, ob, ref_, **kw):
                if ob['obligation_id']==sibling and kw.get('live') is False:
                    ob = {**ob,'execution_context':{'fixture':'uncovered member'}}
                    item = real_claim(module,directory,plan,ob,ref_,**kw)
                    assert item['evidence_state'] != 'passed'
                    return item
                return real_claim(module,directory,plan,ob,ref_,**kw)
            with patch.object(evidence,'claim',incompatible_member):
                for chain in chains:
                    prior_ack = chain.ack
                    with (patch.object(fresh, 'project', wraps=fresh.project) as projects,
                          pytest.raises(ValueError,match='released-native-projection')):
                        orch.save_receipt_successor(api,root,ref,members,[path],scoped_parent=True,retention=chain)
                    assert [c.args[6] for c in projects.call_args_list] == [member, first[2], sibling]
                    assert chain.ack == prior_ack and read_head(root) == ref
            print('refusal A1,B,A2 sibling coverage; journal and acknowledgement unchanged',flush=True)
        results = {}
        order = (1, 0) if number % 2 else (0, 1)
        for position, arm in enumerate(order):
            chain = chains[arm]
            stats = dict(candidate=0, old_child_deep=0, input_contract=0, old_projection=0, old_attempt_reads=0, old_static=0, shared_run=0, shared_native=0, shared_original=0, shared_member=0, shared_passed=0, final_run=0, final_native=0,
                         old_static_skipped=0, old_source_guards=0, old_observations=0)
            project, native_read = fresh.project, orch._retained_native

            static = fresh._check_static_projection
            read_run = cont._run_read
            in_shared = False
            old_member_active = False
            order_seen = []
            evaluating = False
            evaluate = orch._evaluate_successor_record
            def eval_item(*a, **kw):
                nonlocal evaluating
                evaluating = True
                try:
                    return evaluate(*a, **kw)
                finally:
                    evaluating = False
            def static_item(*args, **kw):
                if args[6] != path:
                    stats['old_static'] += 1
                return static(*args, **kw)

            def run_item(*args, **kw):
                if evaluating and entry_run is not None and kw.get('reference') == entry_run:
                    stats['shared_run'] += 1
                return read_run(*args, **kw)

            shared_sel = next(s for s in targets if s.endswith('::test_dual'))
            shared_path = fresh.fresh_path(shared_sel)
            entry_run = (cont._reference(api,root,root/shared_path) if (root/shared_path).exists() else None)
            def project_item(*args, **kwargs):
                nonlocal in_shared, old_member_active
                old_member_active = args[7]!=path
                order_seen.append(args[6])
                in_shared = args[7] == shared_path
                if in_shared:
                    stats['shared_member'] += 1
                if kwargs.get('prior') is not None:
                    stats['old_projection'] += 1
                try:
                    projected = project(*args, **kwargs)
                    if in_shared:
                        assert projected['obligation_id'] == args[6] and projected['evidence_state'] == 'passed'
                        assert projected['affected_obligations'] == [args[6]]
                        stats['shared_passed'] += 1
                    return projected
                finally:
                    in_shared = False
                    old_member_active = False

            def dynamic(fn, count):
                def measured(*a, **kw):
                    if old_member_active:
                        stats[count] += 1
                    return fn(*a, **kw)
                return measured

            verify_file = orch._verify_retained_file
            closing = False
            close = ReceiptTransaction.current
            def close_item(*a, **kw):
                nonlocal closing
                closing = True
                try:
                    return close(*a, **kw)
                finally:
                    closing = False
            def file_item(*a, **kw):
                if closing and a[2] == entry_run:
                    stats['final_run'] += 1
                return verify_file(*a, **kw)

            original_verify = evidence._verify_original_attempt
            def verify_item(*a, **kw):
                if in_shared and a[2]==attempts[1]:
                    stats['shared_original'] += 1
                return original_verify(*a, **kw)

            def native_item(*args, **kwargs):
                if closing and len(attempts)>1 and args[2]==attempts[1]:
                    stats['final_native'] += 1
                if in_shared and args[2]==attempts[1]:
                    stats['shared_native'] += 1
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
                  patch.object(fresh,'_check_static_projection',static_item),patch.object(cont,'_run_read',run_item),
                  patch.object(evidence,'_verify_original_attempt',verify_item),patch.object(orch,'_evaluate_successor_record',eval_item),
                  patch.object(evidence, 'input_contract', inputs),patch.object(ReceiptTransaction,'current',close_item),
                  patch.object(orch,'_verify_retained_file',file_item),
                  patch.object(fresh,'guard_sources',dynamic(fresh.guard_sources,'old_source_guards')),
                  patch.object(fresh,'_current_observation',dynamic(fresh._current_observation,'old_observations'))):
                saved = orch.save_receipt_successor(api, root, ref, members, [path], scoped_parent=True, retention=chain)
            assert saved['passed'] == len(paid) + admitted + len(members) and not chain.publication_error
            stats['seconds'] = round(perf_counter()-start, 3)
            if number>=1:
                assert order_seen.index(attempt_members[0]) < order_seen.index(first[2]) < order_seen.index(attempt_members[1])
            stats['old_static_skipped'] = admitted - stats['old_static']
            assert stats['old_source_guards'] == stats['old_observations'] == admitted
            print('comparison', number, arm, json.dumps(stats), flush=True)
            folder = (root/saved['run']['path']).parent
            results[arm] = (saved, [p.read_bytes() for p in sorted(folder.iterdir())], stats)
            if position == 0:
                folder.rename(root/'logs'/f'comparison-{number}')
        assert results[0][:2] == results[1][:2]
        assert results[0][2]['old_child_deep'] == admitted
        assert results[1][2]['old_child_deep'] == strict_members
        assert results[0][2]['old_static'] == admitted
        assert results[1][2]['old_static'] == strict_members
        if number>=1:
            assert results[1][2]['shared_member'] == results[1][2]['shared_passed'] == 2
            assert results[1][2]['shared_run'] == 1
            assert results[1][2]['final_native'] == results[1][2]['final_run'] == 1
            assert results[1][2]['shared_native'] + results[1][2]['shared_original'] == 1
        if number == 3:
            assert results[1][2]['candidate'] < results[0][2]['candidate']
        if number:
            assert chains[1].reused == admitted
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
        admitted += len(members)
        if len(members)>1:
            strict_members += len(members)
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
