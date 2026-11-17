from copy import deepcopy
import json
from pathlib import Path
import platform
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_bindings as bindings


def _extension(root):
    (root/'requirements.md').write_text('# FR-1\nExplicit inputs only.\n', encoding='utf-8')
    (root/'tool.py').write_text('raise RuntimeError("manifest must never import task code")\n', encoding='utf-8')
    manifest = {'schema': 'toolchain.task-extension.v1', 'version': 'unrelated-v1',
                'authorizes': [], 'runtime_reuse_authority': False,
                'environment': {'platform': sys.platform, 'python_version': platform.python_version()},
                'inputs': [{'path': 'tool.py', 'sha256': bindings._hash((root/'tool.py').read_bytes()), 'kind': 'code'}]}
    (root/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    source = {'sha256': 'sha256:'+'1'*64, 'entries': [{
        'source_ref': 'requirements.md#FR-1', 'repository_relative_source_path': 'requirements.md',
        'source_sha256': bindings._hash((root/'requirements.md').read_bytes())}]}
    config = {'schema': 'vdd.task-bindings.v2', 'version': 'unrelated-v2', 'authorizes': [],
              'requirements': {'path': 'requirements.md', 'sha256': source['entries'][0]['source_sha256']},
              'source_index_sha256': source['sha256'], 'predecessor': None, 'rules': [],
              'extension': {'path': 'manifest.json', 'sha256': bindings._hash((root/'manifest.json').read_bytes())}}
    (root/'binding.json').write_text(json.dumps(config), encoding='utf-8')
    return config, source, manifest


def test_manifest_freezes_task_code_without_importing_it_or_granting_reuse(tmp_path):
    config, source, manifest = _extension(tmp_path)
    selected = bindings.load(tmp_path, 'requirements.md', 'binding.json', source)
    assert {'tool.py', 'manifest.json', 'requirements.md'} == {r['path'] for r in selected.ref['inputs']}
    with bindings.session(tmp_path, selected):
        ref = bindings.description(tmp_path)
        assert ref['authorizes'] == []
        assert manifest['runtime_reuse_authority'] is False
    assert bindings.description() is None


@pytest.mark.parametrize('changed', ['tool.py', 'manifest.json'])
def test_manifest_input_change_invalidates_active_and_published_bindings(tmp_path, changed):
    config, source, manifest = _extension(tmp_path)
    selected = bindings.load(tmp_path, 'requirements.md', 'binding.json', source)
    with (tmp_path/changed).open('ab') as stream: stream.write(b'\n')
    with bindings.session(tmp_path, selected), pytest.raises(ValueError, match='input changed'):
        bindings.description(tmp_path)
    with pytest.raises(ValueError, match='published input is stale'):
        bindings.validate_consumed(tmp_path, {'task_bindings_ref': selected.ref})


def test_manifest_environment_change_is_checked_on_published_consumption(tmp_path, monkeypatch):
    config, source, manifest = _extension(tmp_path)
    selected = bindings.load(tmp_path, 'requirements.md', 'binding.json', source)
    monkeypatch.setattr(bindings.platform, 'python_version', lambda: 'different-version')
    with pytest.raises(ValueError, match='extension environment'):
        bindings.validate_consumed(tmp_path, {'task_bindings_ref': selected.ref})


@pytest.mark.parametrize('defect', ['authority', 'hook', 'secret-input', 'unknown-environment', 'unfrozen-input'])
def test_manifest_rejects_grants_hooks_unsafe_inputs_and_missing_snapshot_closure(tmp_path, defect):
    config, source, manifest = _extension(tmp_path)
    if defect == 'authority': manifest['runtime_reuse_authority'] = True
    elif defect == 'hook': manifest['load_module'] = 'tool.py'
    elif defect == 'secret-input': manifest['inputs'][0]['path'] = '.aws/credentials'
    elif defect == 'unknown-environment': manifest['environment']['access_token'] = 'unsupported'
    else:
        selected = bindings.load(tmp_path, 'requirements.md', 'binding.json', source)
        ref = deepcopy(selected.ref); ref['inputs'] = [r for r in ref['inputs'] if r['path'] != 'tool.py']
        with pytest.raises(ValueError, match='extension input not frozen'):
            bindings.validate_consumed(tmp_path, {'task_bindings_ref': ref})
        return
    (tmp_path/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    config['extension']['sha256'] = bindings._hash((tmp_path/'manifest.json').read_bytes())
    (tmp_path/'binding.json').write_text(json.dumps(config), encoding='utf-8')
    with pytest.raises(ValueError):
        bindings.load(tmp_path, 'requirements.md', 'binding.json', source)
