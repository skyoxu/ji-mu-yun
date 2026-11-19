"""ADR-0041: node impact output cannot turn an unknown module into admission."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skill_regression_case_impact import classify


def test_approved_module_retains_exact_native_parameter_order():
    nodes=['tests/test_scope.py::test_a[1]','tests/test_scope.py::test_a[2]']
    proof={'path':'logs/known/attempt.json','sha256':'a'*64}
    approved={'attempt':proof,'nodes':nodes,'evidence_state':'passed'}
    actual=classify(nodes,approved,nodes,[],[],reasons=[])
    assert actual['status']=='reuse' and actual['reference']==proof
    assert not actual['minimum_confirmation_nodeids'] and not actual['other_unproven_nodeids']


def test_partial_history_preserves_changed_failed_and_unproven_cases_separately():
    nodes=['a[1]','a[2]','b','c']
    reasons=['historical-input-contract-incomplete','regression-related-history-failure-needs-original-owner']
    actual=classify(nodes,None,['a[1]','b','c'],['b'],['a[1]'],reasons=reasons)
    assert actual['status']=='blocked' and actual['reference'] is None
    assert actual['minimum_confirmation_nodeids']==['a[1]','a[2]','b']
    assert actual['other_unproven_nodeids']==['c'] and sorted(reasons)==actual['reasons']


@pytest.mark.parametrize('other',[['b','a'],['a'],['a','b','c']])
def test_complete_module_proof_does_not_cover_changed_collection(other):
    approved={'attempt':{'path':'logs/known/attempt.json'},'nodes':other,'evidence_state':'passed'}
    actual=classify(['a','b'],approved,other,[],[],reasons=[])
    assert actual['status']=='blocked' and actual['reference'] is None
    assert 'native-node-order-or-coverage-differs' in actual['reasons']


@pytest.mark.parametrize('current,original',[([],[]),(['a','a'],['a']),(['a'],['a','a'])])
def test_malformed_node_set_fails_closed(current,original):
    with pytest.raises(ValueError,match='duplicate-or-empty-node-inventory'):
        classify(current,None,original,[],[],reasons=[])
