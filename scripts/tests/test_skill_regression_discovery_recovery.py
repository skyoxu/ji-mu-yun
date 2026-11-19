"""ADR-0041: a stopped historical owner must prove settlement in its exact scope."""
from contextlib import contextmanager
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import skill_baseline as api
import skill_baseline_continuation as continuation
import skill_baseline_evidence as evidence
import skill_baseline_recovery as recovery
from skill_baseline_scheduler import LEASE, LEASE_PROOF


@pytest.mark.parametrize('fault', ['none', 'live', 'owner', 'lease-proof', 'unregistered',
    'missing-request', 'cleanup', 'changed-budget'])
def test_retained_discovery_scope_requires_stopped_owner_and_registered_cleanup(tmp_path, monkeypatch, fault):
    root = tmp_path.resolve()
    out = root/'logs/original'
    unit = out/'attempt'
    unit.mkdir(parents=True)
    leases = root/'logs/banks/.leases'
    leases.mkdir(parents=True)
    lineage_lease = leases/'lineage-cycle-target.json'
    cycle = {'id':'cycle'}
    target = 'tests/test_scope.py'
    frozen = {'selectors':[target], 'budget_keys':['bank'], 'attempt_id':'attempt',
              'run_id':'id', 'candidate_sha256':'candidate', 'coverage_request_id':'coverage',
              'verification_cycle':cycle}
    owner = {'schema':LEASE, 'owner_root':str(root), 'pid':17, 'output':'logs/original',
             'acquisition_id':'a'*48, 'budget_key':lineage_lease.stem}
    coordinator = {**owner, 'acquisition_id':'b'*48, 'budget_key':'run-id'}
    api.atomic(lineage_lease, owner)
    api.atomic(leases/'run-id.json', {**coordinator,'pid':18} if fault=='owner' else coordinator)
    resources = [{**owner,'budget_key':'unrelated' if fault=='changed-budget' else 'bank'},
                 {**owner,'acquisition_id':'c'*48} if fault=='lease-proof' else owner, coordinator]
    request = {'nonce':'nonce', 'frozen':frozen, 'lease_acquisitions':{'schema':LEASE_PROOF,
        'nonce':'nonce', 'attempt_id':'attempt', 'leases':resources}}
    if fault!='missing-request':
        api.atomic(unit/'request.json', request)
    api.atomic(unit/'process.json', {'pid':20})
    api.atomic(unit/'exit.json', {'exit_code':0, 'reader_complete':True, 'timeout':None,
                                 'cleanup':'unknown' if fault=='cleanup' else 'confirmed'})
    exit_ref = continuation._reference(api,root,unit/'exit.json')
    attempt = {'binding':frozen,'artifacts':{'exit.json':exit_ref}}
    api.atomic(unit/'attempt.json', attempt)
    reference = continuation._reference(api,root,unit/'attempt.json')
    api.atomic(out/'run-origin.json', {'verification_cycle':cycle, 'run_id':'id',
        'candidate_sha256':'candidate', 'coverage_request_id':'coverage'})
    api.atomic(out/'lineage.json', {'attempts':[{'state':'passed','attempt_id':'attempt','reference':reference}]})
    state = {'run_id':'id', 'verification_cycle':cycle, 'candidate_ref':{'candidate_sha256':'candidate'},
             'plan':{'coverage_request_id':'coverage'}, 'process_owner':{'pid':17},
             'attempts':[] if fault=='unregistered' else [reference]}
    monkeypatch.setattr(continuation,'regression_status',lambda *args:state)
    monkeypatch.setattr(evidence,'verify_attempt',lambda *args:attempt)

    @contextmanager
    def stopped(api_, pid):
        assert pid==17
        if fault=='live':
            api_.fail('regression-recovery-process-still-active-or-unknown')
        yield {'state':'kernel-no-such-process','pid':pid}

    monkeypatch.setattr(recovery,'_stopped',stopped)
    row = {'lineage':continuation._reference(api,root,out/'lineage.json'),'bank_key':'bank'}
    retained = lineage_lease.read_bytes()
    if fault=='none':
        result = recovery.settled_discovery_lineage(api,root,target,cycle,row,lineage_lease)
        assert result['originals']==[reference] and result['reason']=='stopped-closed-discovery-scope-retained'
    else:
        with pytest.raises(ValueError,match='regression-(discovery|recovery)-'):
            recovery.settled_discovery_lineage(api,root,target,cycle,row,lineage_lease)
    assert lineage_lease.read_bytes()==retained


@pytest.mark.parametrize('fault', ['none', 'no-receipt', 'changed-receipt', 'failed-phase',
    'earlier-failure', 'unbound-bank', 'overlap', 'changed-plan'])
def test_quarantine_only_isolates_one_authenticated_cleanup_unknown(tmp_path, monkeypatch, fault):
    root = tmp_path.resolve()
    selector = 'tests/test_scope.py'
    cycle = {'id':'original-cycle'}
    out = root/'logs/original'
    unit = out/'unknown'
    unit.mkdir(parents=True)
    scope = out/'scope.json'
    lease = {'output':'logs/original'}
    api.atomic(scope, lease)
    api.atomic(unit/'request.json', {'frozen':{'selectors':[selector]}})
    api.atomic(unit/'attempt.json', {'original':True})
    attempt_ref = continuation._reference(api, root, unit/'attempt.json')
    bank = out/'bank.json'
    api.atomic(bank, {'active_attempt':{'reserved_seconds':1800},'spent':0,'failures':0})
    bank_ref = continuation._reference(api, root, bank)
    path = continuation._lineage_path(api, root, 'target', cycle)
    path.parent.mkdir(parents=True)
    history = {'schema':'toolchain.skill-regression-lineage.v1','target_id':'target',
        'selectors':[selector], 'banks':['bank','unbound'] if fault=='unbound-bank' else ['bank'],
        'attempts':[{'attempt_id':'old-attempt','state':'incomplete','reference':attempt_ref}]}
    if fault=='earlier-failure':
        history['attempts'].insert(0, {'attempt_id':'earlier','state':'failed','reference':attempt_ref})
    api.atomic(path, history)
    groups = {'group':{'selector':selector,'row':{'target_id':'target'}}}
    if fault=='overlap':
        other = continuation._lineage_path(api, root, 'alias', cycle)
        api.atomic(other,{**history,'target_id':'alias','selectors':[selector+'::test_case']})
        groups['alias']={'selector':selector+'::test_case','row':{'target_id':'alias'}}
    plan = {'execution_policy':{'mode':'fresh-shared'},'physical_groups':groups}
    plan_id = api.digest(api.wire(plan))
    plan['coverage_request_id'] = 'changed' if fault=='changed-plan' else plan_id
    api.atomic(out/'run-origin.json', {'run_id':'original','coverage_request_id':plan_id})
    state = {'run_id':'original','state':'terminal','terminal_reason':'unknown','verification_cycle':cycle,
        'attempts':[attempt_ref], 'plan':plan}
    exit_ = {'exit_code':0,'cleanup':'unconfirmed','reader_complete':True,'timeout':None}
    inspected = {'resource_proof':{'processes':[{'pid':27,'state':'kernel-no-such-process'}]},
        'leases_retained':[{'acquisition':lease,'reference':continuation._reference(api,root,scope)}],
        'units':[{'unit':'unknown','test_exit':exit_,'budget_charges':[{'bank':bank_ref,'historical_failures':0}]}]}
    receipt = root/'logs/skill-regression-recoveries/original/recovery.json'
    receipt.parent.mkdir(parents=True)
    if fault!='no-receipt':
        api.atomic(receipt,{**inspected,'changed':True} if fault=='changed-receipt' else inspected)
    monkeypatch.setattr(recovery,'_context',lambda *args:(root,out/'run.json',state,{},{}))
    monkeypatch.setattr(recovery,'_inspect',lambda *args:inspected)
    projection = {'evidence_state':'incomplete','reasons':['batch-incomplete-or-cleanup-unknown'],
        'phases':[{'outcome':'failed' if fault=='failed-phase' else 'passed'}]}
    monkeypatch.setattr(evidence,'verify_attempt',lambda *args:{'groups':{'group':groups['group']},
        'projections':{'group':projection},
        'binding':{'run_id':'original','coverage_request_id':plan_id}})
    original = {p:p.read_bytes() for p in root.rglob('*.json')}
    if fault=='none':
        result = recovery.quarantined_discovery_scope(api,root,selector,'target',scope)
        assert result['attempt']==attempt_ref and result['reserved_banks']==[bank_ref]
    elif fault=='no-receipt':
        assert recovery.quarantined_discovery_scope(api,root,selector,'target',scope) is None
    else:
        with pytest.raises(ValueError,match='regression-(discovery-quarantine|recovery-receipt)'):
            recovery.quarantined_discovery_scope(api,root,selector,'target',scope)
    assert all(p.read_bytes()==raw for p,raw in original.items())
