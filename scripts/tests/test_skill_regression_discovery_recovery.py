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
