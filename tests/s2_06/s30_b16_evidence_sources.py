from pathlib import Path
from hashlib import sha256
import json
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "execution-plans/2026-12-20-s2-06-unified-controls-b15-r10/semantic-plan-bundle.v1.json"
RUNS = ROOT / "logs/s206-b16/scoped6"

def digest(path):
    return 'sha256:' + sha256(path.read_bytes()).hexdigest()

def document(path):
    return json.loads(path.read_bytes())

def intake(consumer):
    assert consumer == 'S30-R1-2'
    path=RUNS.parent / 'before-s30-after-terminal-refresh.json'
    row=document(path)
    assert row['plan_sha256']==digest(PLAN) and row['total']==130
    assert row['q8_submitted'] is False and consumer not in row['ready_pairs']
    assert len(row['ready_pairs'])+len(row['gaps'])==130
    planned={s['slice_id'] for s in document(PLAN)['slices']}
    assert len(planned)==130 and planned==set(row['ready_pairs']).union(row['gaps'])
    assert set(row['ready_pairs']).isdisjoint(row['gaps'])
    return row

def verified_pair(sid,consumer):
    audit=intake(consumer)
    assert sid in audit['dependency_complete']
    expected=audit['ready_pairs'][sid]
    plan_hash = digest(PLAN)
    state = document(PLAN.with_name('compiler-state.v1.json'))
    assert state['state']=='plan-ready' and state['semantic_plan_sha256']==plan_hash
    head = subprocess.check_output(['git','rev-parse','--verify','HEAD'],cwd=ROOT,text=True).strip()
    candidates = []
    pair_root = RUNS.resolve()
    assert pair_root.is_relative_to(RUNS.resolve())
    for path in pair_root.glob('*/'+sid+'/formal-pair.json'):
        assert path.resolve().is_relative_to(RUNS.resolve())
        pair = document(path)
        if pair['plan_sha256']!=plan_hash or pair!=expected:
            continue
        assert pair['slice_id']==sid
        q, end = [(ROOT/pair[key]).resolve() for key in ('result_ref','terminal_ref')]
        assert q.is_relative_to(ROOT) and end.is_relative_to(ROOT)
        assert digest(q)==pair['q7_bytes_sha256'] and digest(end)==pair['terminal_bytes_sha256']
        ready, terminal = document(q), document(end)
        assert ready['source_commit']==head
        assert ready['slice_id']==terminal['slice_id']==sid
        assert ready['plan_sha256']==terminal['plan_hash']==plan_hash
        assert ready['candidate_hash']==terminal['candidate_hash'] and ready['run_id']==terminal['run_id']
        assert ready['status']==terminal['verification_outcome']=='pass' and terminal['predicate_result'] is True
        for name, production_hash in terminal['production_hashes'].items():
            source=(ROOT/name).resolve()
            assert source.is_relative_to(ROOT) and digest(source)==production_hash
        candidates.append(dict(plan=PLAN.relative_to(ROOT).as_posix(),plan_sha256=plan_hash,
            q7=pair['result_ref'],terminal=pair['terminal_ref'],q7_sha256=digest(q),terminal_sha256=digest(end)))
    assert len(candidates)==1, (sid,len(candidates))
    return candidates[0]
