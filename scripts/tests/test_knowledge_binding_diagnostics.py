import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knowledge_binding as binding


def _bound(root):
    projection = root/binding.DERIVED_PROJECTION
    projection.parent.mkdir(parents=True); projection.write_bytes(b'previous projection')
    record = {'schema': 'toolchain.knowledge-binding.v1', 'authorizes': [],
              'consumers': ['vdd', 'quick-dev'], 'projection_raw_sha256': binding.digest(projection.read_bytes())}
    name = 'logs/knowledge-bindings/prior.json'
    target = root/name; target.parent.mkdir(parents=True); target.write_bytes(binding.wire(record))
    pointer = root/binding.POINTER; pointer.parent.mkdir(parents=True)
    pointer.write_bytes(binding.wire({'schema': 'toolchain.knowledge-binding-pointer.v1', 'authorizes': [],
        'consumers': ['vdd', 'quick-dev'], 'record': {'path': name, 'sha256': binding.digest(target.read_bytes())}}))
    return projection, target, pointer


@pytest.mark.parametrize('change,expected', [(False, 'same-bytes'), (True, 'changed')])
def test_unverified_publication_check_reports_only_byte_drift_without_pointer_change(tmp_path, monkeypatch, change, expected):
    projection, record, pointer = _bound(tmp_path)
    original = pointer.read_bytes()
    monkeypatch.setattr(binding, 'inspect', lambda root: (_ for _ in ()).throw(ValueError('native publication unverified')))
    if change: projection.write_bytes(b'changed but unverified projection')
    result = binding.check(tmp_path)
    assert result['status'] == 'blocked' and result['native_publication'] == 'unverified'
    assert result['binding_bytes'] == expected and result['authorizes'] == []
    assert pointer.read_bytes() == original
    with pytest.raises(ValueError, match='unverified'):
        binding.update(tmp_path)
    assert pointer.read_bytes() == original


def test_corrupt_prior_binding_never_becomes_a_safe_staleness_result(tmp_path, monkeypatch):
    projection, record, pointer = _bound(tmp_path)
    record.write_bytes(b'forged prior record')
    monkeypatch.setattr(binding, 'inspect', lambda root: (_ for _ in ()).throw(ValueError('native publication unverified')))
    result = binding.check(tmp_path)
    assert result['status'] == 'blocked' and result['binding_bytes'] == 'unknown'
    assert 'record hash mismatch' in result['binding_integrity_error']
    assert result['authorizes'] == []
