"""Source-authored contracts; execution remains controlled by the user hold."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_ledger as ledger


def _store(root):
    plan = {'slices': [{'slice_id': 'arbitrary-zebra', 'depends_on': []},
                       {'slice_id': 'unrelated-widget', 'depends_on': []}]}
    rows = [{'slice_id': item['slice_id'], 'plan_slice_sha256': ledger.digest(ledger.wire(item).rstrip(b'\n')),
             'order': {'rank': rank, 'rationale': 'Imported task proposal; no formal edge.',
                       'source_version': 'task-proposal-v1', 'status': 'proposal-only'},
             'authorizes': [], 'native_status_authority': False}
            for rank, item in enumerate(plan['slices'], 1)]
    for name, raw in [('plan.json', ledger.wire(plan)),
                      ('task-data/rows.jsonl', b''.join(ledger.wire(r) for r in rows)),
                      ('task-data/analysis.json', ledger.wire({'version': 1}))]:
        target = root/name; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(raw)
    ledger.initialize(root, 'logs/task', 'plan.json', 'task-data/rows.jsonl', ['task-data/analysis.json'])
    return 'logs/task/ledger.v1.json'


def test_ledger_reads_imported_order_without_creating_dependencies_or_native_status(tmp_path):
    name = _store(tmp_path)
    original = (tmp_path/'plan.json').read_bytes()
    result = ledger.read(tmp_path, name)
    assert [r['slice_id'] for r in result['rows']] == ['arbitrary-zebra', 'unrelated-widget']
    assert result['index']['order_authority'] == 'proposal-only'
    assert result['native_status_authority'] is False and result['authorizes'] == []
    assert (tmp_path/'plan.json').read_bytes() == original


@pytest.mark.parametrize('changed', ['plan.json', 'task-data/rows.jsonl', 'task-data/analysis.json'])
def test_ledger_refuses_changed_plan_order_or_import_inputs(tmp_path, changed):
    name = _store(tmp_path)
    with (tmp_path/changed).open('ab') as stream: stream.write(b'\n')
    with pytest.raises(ValueError, match='content changed'):
        ledger.read(tmp_path, name)


def test_ledger_preserves_immutable_observations_and_reports_evidence_drift(tmp_path):
    name = _store(tmp_path)
    original = tmp_path/'receipt.json'; original.write_bytes(b'{"claimed":"pass"}')
    observation = {'kind': 'evidence-located', 'summary': 'Located an original; native owner has not validated it.',
                   'evidence': [{'path': 'receipt.json', 'sha256': ledger.digest(original.read_bytes()),
                                 'provenance': 'native-original', 'applicability': 'Candidate for the selected slice only.'}]}
    result = ledger.record(tmp_path, name, 'arbitrary-zebra', observation)
    first = (tmp_path/result['event']['path']).read_bytes()
    original.write_bytes(b'{"claimed":"different"}')
    current = ledger.read(tmp_path, name, 'arbitrary-zebra')
    assert current['evidence_freshness'][0]['freshness'] == 'changed'
    assert current['evidence_freshness'][0]['native_validity'] == 'not-established-by-ledger'
    assert current['native_status_authority'] is False
    ledger.record(tmp_path, name, 'unrelated-widget', {'kind': 'blocker', 'summary': 'Missing external original.', 'evidence': []})
    assert (tmp_path/result['event']['path']).read_bytes() == first
    assert ledger.read(tmp_path, name)['index']['event_count'] == 2


def test_ledger_rejects_receipt_replacement_and_event_tampering(tmp_path):
    name = _store(tmp_path)
    result = ledger.record(tmp_path, name, 'arbitrary-zebra', {'kind': 'decision', 'summary': 'No native completion claim.', 'evidence': []})
    event = tmp_path/result['event']['path']
    value = json.loads(event.read_text()); value['observation']['summary'] = 'Forged replacement'
    event.write_bytes(ledger.wire(value))
    with pytest.raises(ValueError, match='content changed'):
        ledger.read(tmp_path, name)


@pytest.mark.parametrize('path', ['../outside.json', '.aws/credentials', 'logs/../outside.json'])
def test_ledger_rejects_escaping_or_secret_evidence_inputs(tmp_path, path):
    name = _store(tmp_path)
    observation = {'kind': 'blocker', 'summary': 'Missing original.',
                   'evidence': [{'path': path, 'sha256': None, 'provenance': 'missing-original',
                                 'applicability': 'Unestablished.'}]}
    with pytest.raises(ValueError, match='unsafe path'):
        ledger.record(tmp_path, name, 'arbitrary-zebra', observation)
    assert ledger.read(tmp_path, name)['index']['event_count'] == 0


def test_ledger_missing_original_stays_missing_until_separate_observation(tmp_path):
    name = _store(tmp_path)
    observation = {'kind': 'blocker', 'summary': 'An original has not been located.',
                   'evidence': [{'path': 'missing.json', 'sha256': None, 'provenance': 'missing-original',
                                 'applicability': 'No executable proof.'}]}
    ledger.record(tmp_path, name, 'arbitrary-zebra', observation)
    assert ledger.read(tmp_path, name)['evidence_freshness'][0]['freshness'] == 'missing'
    (tmp_path/'missing.json').write_bytes(b'{}')
    current = ledger.read(tmp_path, name)
    assert current['evidence_freshness'][0]['freshness'] == 'present-unbound'
    assert current['events'][0]['observation'] == observation


def test_ledger_rejects_unknown_slice_without_updating_current_index(tmp_path):
    name = _store(tmp_path); before = (tmp_path/name).read_bytes()
    with pytest.raises(ValueError, match='unknown slice'):
        ledger.record(tmp_path, name, 'invented', {'kind': 'decision', 'summary': 'Unsupported slice.', 'evidence': []})
    assert (tmp_path/name).read_bytes() == before
