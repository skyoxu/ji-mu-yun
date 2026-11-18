"""ADR-0041: all physical executions sharing an old bank retain their cost."""
from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import skill_baseline as api
import skill_baseline_evidence as evidence
import skill_regression_orchestrator as owner
from scripts.tests.test_skill_baseline import put


@pytest.mark.parametrize('fault',['none','wrong-prior','missing-event','duplicate-event','reordered-event','changed-end',
    'pending-unstarted','pending-recorded-event','unknown-empty-unit','pending-active-reservation','malformed-event'])
def test_shared_frozen_bank_folds_every_authenticated_physical_execution(tmp_path,monkeypatch,fault):
    root=tmp_path.resolve();selector='tests/test_value.py';bank='shared-bank'
    def receipt(path,value):
        raw=api.wire(value);put(root,path,raw.decode());return {'path':path,'sha256':api.digest(raw)}
    session_ref=receipt('logs/old/session.json',{'fixture':'old-running-session'})
    units={};originals={}
    for index,name in enumerate(('first','second')):
        before={'spent':index,'failures':0}
        if index==1 and fault=='wrong-prior':before['spent']=0
        begin=receipt(f'logs/old/{name}/budget-start.json',{'prior':before})
        end=receipt(f'logs/old/{name}/budget-end.json',{'spent':index+1,'failures':0})
        record={'artifacts':{'budget-start.json':begin,'budget-end.json':end}}
        units[name]={'target':selector,'attempts':[record]}
        originals[name]={'artifacts':record['artifacts']}
    events=[['first',0],['second',0]]
    if fault=='missing-event':events.pop()
    elif fault=='duplicate-event':events.append(['second',0])
    elif fault=='reordered-event':events.reverse()
    elif fault=='malformed-event':events.append([])
    session={'schema':evidence.SESSION,'status':'running','candidate':{},'units':units,
        'events':events,'base_budgets':{bank:{'spent':0,'failures':0}}}
    if fault.startswith('pending-') or fault=='unknown-empty-unit':
        units['unstarted']={'target':selector,'state':'unknown' if fault=='unknown-empty-unit' else 'pending','attempts':[]}
        if fault=='pending-recorded-event':events.append(['unstarted',0])
    receipt('logs/workflow-unit-budgets/skill-baseline/'+bank+'.json',{'spent':3 if fault=='changed-end' else 2,'failures':0})
    if fault=='pending-active-reservation':
        receipt('logs/workflow-unit-budgets/skill-baseline/'+bank+'.json',{'spent':2,'failures':0,'active_attempt':{'unknown':True}})
    monkeypatch.setattr(evidence,'read_session',lambda *args:session)
    monkeypatch.setattr(evidence,'representatives',lambda *args:list(units))
    monkeypatch.setattr(evidence,'budget_keys',lambda *args:{selector:bank})
    calls=[]
    def verify(*args):
        reference=args[-1];calls.append(reference['unit']);return originals[reference['unit']]
    monkeypatch.setattr(evidence,'verify_legacy_success',verify)
    row={'session':session_ref,'selector':selector,'bank_key':bank}
    if fault in {'none','pending-unstarted'}:
        result=owner.verify_related_frozen_bank(api,root,row)
        assert len(result)==2 and calls==['first','second']
        if fault=='pending-unstarted':assert result[0]['unexecuted_related_units']==['unstarted']
    else:
        with pytest.raises(ValueError):owner.verify_related_frozen_bank(api,root,row)
