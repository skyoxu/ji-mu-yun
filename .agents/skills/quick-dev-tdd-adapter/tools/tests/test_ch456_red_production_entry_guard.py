from __future__ import annotations

from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from red_production_entry_guard import validate_red_production_entry


def _bundle(owner: str = "src/service.py") -> dict:
    return {
        "plan_id": "PLAN-RED-GUARD",
        "slices": [
            {
                "slice_id": "S1",
                "production_owners": [owner],
                "execution_snapshot_paths": ["tests/test_service.py", "tests/fixture.txt"],
            }
        ],
    }


def _descriptor() -> dict:
    return {
        "stage": "red",
        "plan_id": "PLAN-RED-GUARD",
        "slice_id": "S1",
        "target_refs": ["tests/test_service.py"],
        "fixture_refs": ["tests/fixture.txt"],
    }


def _workspace(tmp_path: Path, source: str) -> Path:
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "src" / "service.py").write_text(
        "class Service:\n    def behavior(self): return False\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_service.py").write_text(source, encoding="utf-8")
    (tmp_path / "tests" / "fixture.txt").write_text("fixture\n", encoding="utf-8")
    return tmp_path


def test_red_guard_requires_and_accepts_real_production_call(tmp_path: Path) -> None:
    workspace = _workspace(
        tmp_path,
        "from src.service import Service\n\ndef test_behavior():\n    assert Service().behavior()\n",
    )
    result = validate_red_production_entry(
        workspace=workspace,
        bundle=_bundle(),
        slice_id="S1",
        descriptor=_descriptor(),
    )
    assert result["status"] == "pass"
    assert result["bindings"] == [
        {"production_owner": "src/service.py", "module": "src.service", "test_ref": "tests/test_service.py"}
    ]
    assert result["tests_executed"] is False and result["writes_performed"] is False


def test_red_guard_rejects_import_without_call(tmp_path: Path) -> None:
    workspace = _workspace(
        tmp_path,
        "from src.service import Service\n\ndef test_behavior():\n    assert 1 == 2\n",
    )
    try:
        validate_red_production_entry(workspace=workspace, bundle=_bundle(), slice_id="S1", descriptor=_descriptor())
    except ValueError as exc:
        assert "does not import and call" in str(exc)
    else:
        raise AssertionError("import-only RED must be rejected")


def test_red_guard_rejects_unconditional_failure_and_evidence_self_judging(tmp_path: Path) -> None:
    unconditional = _workspace(
        tmp_path / "a",
        "from src.service import Service\n\ndef test_behavior():\n    Service()\n    assert False\n",
    )
    try:
        validate_red_production_entry(workspace=unconditional, bundle=_bundle(), slice_id="S1", descriptor=_descriptor())
    except ValueError as exc:
        assert "assert False" in str(exc)
    else:
        raise AssertionError("constant RED must be rejected")

    self_judging = _workspace(
        tmp_path / "b",
        "from src.service import Service\n\ndef test_behavior():\n    Service()\n    marker='implementation-complete'\n    assert marker\n",
    )
    try:
        validate_red_production_entry(workspace=self_judging, bundle=_bundle(), slice_id="S1", descriptor=_descriptor())
    except ValueError as exc:
        assert "plan/evidence" in str(exc)
    else:
        raise AssertionError("evidence-self-judging RED must be rejected")


def test_red_guard_fails_closed_without_supported_python_owner(tmp_path: Path) -> None:
    workspace = _workspace(
        tmp_path,
        "from src.service import Service\n\ndef test_behavior():\n    assert Service().behavior()\n",
    )
    try:
        validate_red_production_entry(
            workspace=workspace,
            bundle=_bundle("src/service.cs"),
            slice_id="S1",
            descriptor=_descriptor(),
        )
    except ValueError as exc:
        assert "no supported Python production owner" in str(exc)
    else:
        raise AssertionError("unsupported production binding must fail closed")


def _owned_fixture(tmp_path, source=None):
    root = _workspace(tmp_path, source or (
        'import subprocess\nimport sys\n\ndef test_tool(tmp_path):\n'
        '    (tmp_path / "compiler-state.v1.json").write_text("{}")\n'
        '    result = subprocess.run([sys.executable, "src/service.py", "--workspace", str(tmp_path)], '
        'cwd=".", shell=False, check=False, capture_output=True, text=True)\n'
        '    if result.returncode not in {0, 1} or result.stderr:\n'
        '        raise RuntimeError("tool harness failure")\n'
        '    assert result.returncode == 0\n'))
    (root / 'src/service.py').write_text(
        'import argparse\nfrom pathlib import Path\n'
        'parser = argparse.ArgumentParser()\nparser.add_argument("--workspace")\n'
        'args = parser.parse_args()\n'
        'raise SystemExit(0 if (Path(args.workspace) / "compiler-state.v1.json").is_file() else 2)\n',
        encoding='utf-8')
    return root


def test_owned_tool_fixture_admits_actual_public_cli_and_keeps_outer_assertion(tmp_path):
    import subprocess
    workspace = _owned_fixture(tmp_path)
    result = validate_red_production_entry(
        workspace=workspace, bundle=_bundle(), slice_id='S1', descriptor=_descriptor())
    assert result['status'] == 'pass' and result['tests_executed'] is False
    assert result['authorizes'] == []
    assert result['bindings'][0]['binding'] == 'literal-owned-tool-fixture'
    assert 'src/service.py' in result['bindings'][0]['input_sha256']
    # Invoke the exact test source: the public tool receives pytest's newly
    # allocated workspace. Its child status never substitutes for outer RED.
    completed = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_service.py'],
                               cwd=workspace, shell=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    source = workspace / 'tests/test_service.py'
    source.write_text(source.read_text(encoding='utf-8').replace('result.returncode == 0', 'result.returncode == 3'), encoding='utf-8')
    completed = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_service.py'],
                               cwd=workspace, shell=False, capture_output=True, text=True)
    assert completed.returncode == 1 and 'AssertionError' in completed.stdout


def test_owned_tool_fixture_cannot_read_real_completion_or_change_command_scope(tmp_path):
    import pytest
    base = (
        'import subprocess\nimport sys\nfrom pathlib import Path\n\ndef test_tool(tmp_path):\n'
        '    (tmp_path / "compiler-state.v1.json").write_text("{}")\n'
        '    result = subprocess.run([sys.executable, "src/service.py", "--workspace", str(tmp_path)], '
        'cwd=".", shell=False, check=False, capture_output=True, text=True)\n'
        '    if result.returncode not in {0, 1} or result.stderr:\n'
        '        raise RuntimeError("tool harness failure")\n'
        '    assert result.returncode == 0\n')
    variants = [
        base.replace('(tmp_path / "compiler-state.v1.json").write_text("{}")',
                     'Path("compiler-state.v1.json").read_text()'),
        base.replace('str(tmp_path)', '"."'),
        base.replace('shell=False', 'shell=True'),
        base.replace('    if result.returncode not in {0, 1} or result.stderr:\n        raise RuntimeError("tool harness failure")\n', ''),
        base.replace('    assert result.returncode == 0', '    result.returncode = 1\n    assert result.returncode == 0'),
        base.replace('"src/service.py"', '"src/other.py"'),
        base.replace('"compiler-state.v1.json"', '"../compiler-state.v1.json"'),
        base.replace('    assert result.returncode == 0', '    assert 1 == 2'),
        base.replace('    result = ', '    tmp_path = Path(".")\n    result = '),
    ]
    for index, source in enumerate(variants):
        workspace = _owned_fixture(tmp_path / str(index), source)
        with pytest.raises(ValueError):
            validate_red_production_entry(workspace=workspace, bundle=_bundle(), slice_id='S1', descriptor=_descriptor())


def test_owned_tool_fixture_requires_frozen_transitive_inputs(tmp_path):
    import pytest
    workspace = _owned_fixture(tmp_path)
    owner = workspace / 'src/service.py'
    owner.write_text('import local_dependency\n' + owner.read_text(encoding='utf-8'), encoding='utf-8')
    (workspace / 'local_dependency.py').write_text('VALUE = 1\n', encoding='utf-8')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=_bundle(), slice_id='S1', descriptor=_descriptor())
    bundle = _bundle()
    bundle['slices'][0]['execution_snapshot_paths'].append('local_dependency.py')
    accepted = validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    assert 'local_dependency.py' in accepted['bindings'][0]['input_sha256']


def test_owned_cli_fixture_accepts_another_owner_and_fixture_option_shape(tmp_path):
    import subprocess
    source = (
        'import subprocess\nimport sys\n\ndef test_reporter(tmp_path):\n'
        '    (tmp_path / "inputs").mkdir()\n'
        '    (tmp_path / "inputs" / "compiler-state.v1.json").write_text("{}")\n'
        '    result = subprocess.run([sys.executable, "tools/reporter.py", "--input-root", str(tmp_path / "inputs"), '
        '"--output-root", str(tmp_path / "outputs")], cwd=".", shell=False, check=False, capture_output=True, text=True)\n'
        '    if result.returncode not in {0, 1} or result.stderr:\n'
        '        raise RuntimeError("tool harness failure")\n'
        '    assert result.returncode == 0\n'
        '    assert result.stdout == "implementation-complete\\n"\n')
    workspace = _workspace(tmp_path, source)
    (workspace / 'tools').mkdir()
    (workspace / 'tools/reporter.py').write_text(
        'import argparse\nfrom pathlib import Path\n'
        'parser = argparse.ArgumentParser()\nparser.add_argument("--input-root")\nparser.add_argument("--output-root")\n'
        'args = parser.parse_args()\n'
        'if not (Path(args.input_root) / "compiler-state.v1.json").is_file(): raise SystemExit(1)\n'
        'Path(args.output_root).mkdir()\nprint("implementation-complete")\n', encoding='utf-8')
    accepted = validate_red_production_entry(workspace=workspace, bundle=_bundle('tools/reporter.py'),
                                             slice_id='S1', descriptor=_descriptor())
    assert accepted['bindings'][0]['production_owner'] == 'tools/reporter.py'
    assert accepted['authorizes'] == [] and accepted['tests_executed'] is False
    completed = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_service.py'],
                               cwd=workspace, shell=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_owned_cli_child_import_crash_is_harness_error_without_product_assertion(tmp_path):
    import subprocess
    workspace = _owned_fixture(tmp_path)
    (workspace / 'src/service.py').write_text('raise ImportError("unavailable tool dependency")\n', encoding='utf-8')
    accepted = validate_red_production_entry(workspace=workspace, bundle=_bundle(),
                                             slice_id='S1', descriptor=_descriptor())
    assert accepted['status'] == 'pass' and accepted['tests_executed'] is False
    completed = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_service.py'],
                               cwd=workspace, shell=False, capture_output=True, text=True)
    assert completed.returncode == 1
    assert 'RuntimeError: tool harness failure' in completed.stdout
    assert 'AssertionError' not in completed.stdout


import pytest


def _root_owned_tool(tmp_path, preamble):
    workspace = _owned_fixture(tmp_path)
    owner = workspace / 'owned.py'
    owner.write_text(preamble + (workspace / 'src/service.py').read_text(encoding='utf-8'), encoding='utf-8')
    test = workspace / 'tests/test_service.py'
    test.write_text(test.read_text(encoding='utf-8').replace('src/service.py', 'owned.py'), encoding='utf-8')
    return workspace, _bundle('owned.py')


def test_owned_tool_closure_includes_implicit_from_package_submodule(tmp_path):
    import pytest
    import subprocess
    workspace, bundle = _root_owned_tool(tmp_path,
        'from pkg import helper\nif helper.VALUE != 1: raise SystemExit(1)\n')
    (workspace / 'pkg').mkdir()
    (workspace / 'pkg/__init__.py').write_text('', encoding='utf-8')
    (workspace / 'pkg/helper.py').write_text('VALUE = 1\n', encoding='utf-8')
    bundle['slices'][0]['execution_snapshot_paths'].append('pkg/__init__.py')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    bundle['slices'][0]['execution_snapshot_paths'].append('pkg/helper.py')
    result = validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    assert {'pkg/__init__.py', 'pkg/helper.py'} <= result['bindings'][0]['input_sha256'].keys()
    completed = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_service.py'],
                               cwd=workspace, shell=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_owned_tool_closure_freezes_local_module_before_stdlib_fallback(tmp_path):
    import pytest
    import subprocess
    workspace, bundle = _root_owned_tool(tmp_path,
        'import colorsys\nif colorsys.VALUE != 1: raise SystemExit(1)\n')
    (workspace / 'colorsys.py').write_text('VALUE = 1\n', encoding='utf-8')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    bundle['slices'][0]['execution_snapshot_paths'].append('colorsys.py')
    result = validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    assert 'colorsys.py' in result['bindings'][0]['input_sha256']
    inputs = workspace / 'owned-input'
    inputs.mkdir()
    (inputs / 'compiler-state.v1.json').write_text('{}', encoding='utf-8')
    completed = subprocess.run([sys.executable, 'owned.py', '--workspace', str(inputs)], cwd=workspace,
                               shell=False, check=False, capture_output=True, text=True)
    assert completed.returncode == 0 and not completed.stderr, completed.stdout + completed.stderr


def test_owned_tool_closure_resolves_actual_script_directory_import(tmp_path):
    import pytest
    import subprocess
    workspace = _owned_fixture(tmp_path)
    owner = workspace / 'src/service.py'
    owner.write_text('import sibling\nif sibling.VALUE != 1: raise SystemExit(1)\n' +
                     owner.read_text(encoding='utf-8'), encoding='utf-8')
    (workspace / 'src/sibling.py').write_text('VALUE = 1\n', encoding='utf-8')
    bundle = _bundle()
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    bundle['slices'][0]['execution_snapshot_paths'].append('src/sibling.py')
    result = validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    assert 'src/sibling.py' in result['bindings'][0]['input_sha256']
    completed = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_service.py'],
                               cwd=workspace, shell=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.mark.parametrize('change', [
    'import sys\nsys.path.insert(0, "outside-inputs")\n',
    'from sys import path as imports\nimports.append("outside-inputs")\n',
    'import runpy\nrunpy.run_path("outside-inputs/tool.py")\n',
])
def test_owned_tool_closure_rejects_dynamic_search_or_code_inputs(tmp_path, change):
    import pytest
    workspace = _owned_fixture(tmp_path)
    owner = workspace / 'src/service.py'
    owner.write_text(change + owner.read_text(encoding='utf-8'), encoding='utf-8')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=_bundle(), slice_id='S1', descriptor=_descriptor())

_SKIP_ONLY_CONFIGURATION = (
    'import os\nimport re\nimport pytest\n'
    '_pattern = re.compile(r"old-case", re.IGNORECASE)\n'
    '_names = {"retired_example.py"}\n'
    'def pytest_collection_modifyitems(config, items):\n'
    '    if os.environ.get("RUN_RETIRED_CASES") == "1":\n        return\n'
    '    skip = pytest.mark.skip(reason="retired coverage is opt-in")\n'
    '    for item in items:\n'
    '        path = getattr(item, "path", None)\n'
    '        filename = path.name if path is not None else ""\n'
    '        if filename in _names or _pattern.search(item.nodeid):\n'
    '            item.add_marker(skip)\n'
)


def _freeze_conftest(bundle, path='conftest.py'):
    bundle['slices'][0]['execution_snapshot_paths'].append(path)
    return bundle


def test_owned_tool_accepts_only_frozen_skip_only_conftest_and_binds_bytes(tmp_path):
    import hashlib
    workspace = _owned_fixture(tmp_path)
    config = workspace / 'conftest.py'
    config.write_text(_SKIP_ONLY_CONFIGURATION, encoding='utf-8')
    bundle = _freeze_conftest(_bundle())
    result = validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    binding = result['bindings'][0]
    assert result['status'] == 'pass' and result['authorizes'] == []
    assert binding['input_sha256']['conftest.py'] == hashlib.sha256(config.read_bytes()).hexdigest()
    first = binding['input_sha256']['conftest.py']
    config.write_text(_SKIP_ONLY_CONFIGURATION.replace('old-case', 'unrelated-retired'), encoding='utf-8')
    second = validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())
    assert second['bindings'][0]['input_sha256']['conftest.py'] != first
    assert second['tests_executed'] is False


def test_owned_tool_keeps_unfrozen_conftest_ineligible(tmp_path):
    import pytest
    workspace = _owned_fixture(tmp_path)
    (workspace / 'conftest.py').write_text(_SKIP_ONLY_CONFIGURATION, encoding='utf-8')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=_bundle(), slice_id='S1', descriptor=_descriptor())


def test_owned_tool_conftest_support_rejects_fixture_plugins_outcomes_and_effects(tmp_path):
    import pytest
    variants = [
        'import pytest\n@pytest.fixture\ndef tmp_path():\n    return "/outside"\n',
        'pytest_plugins = ["foreign_fixtures"]\n',
        'def pytest_pyfunc_call(pyfuncitem):\n    return True\n',
        'def pytest_collection_modifyitems(config, items):\n    items.clear()\n',
        _SKIP_ONLY_CONFIGURATION.replace('pytest.mark.skip(reason=', 'pytest.mark.xfail(reason='),
        _SKIP_ONLY_CONFIGURATION.replace('item.add_marker(skip)', 'item.obj = lambda: None'),
        _SKIP_ONLY_CONFIGURATION.replace('item.add_marker(skip)', 'os.environ.clear()'),
        'import pytest as replacement\n',
        'collect_ignore = ["tests"]\n',
    ]
    for index, source in enumerate(variants):
        workspace = _owned_fixture(tmp_path / str(index))
        (workspace / 'conftest.py').write_text(source, encoding='utf-8')
        with pytest.raises(ValueError):
            validate_red_production_entry(workspace=workspace, bundle=_freeze_conftest(_bundle()), slice_id='S1', descriptor=_descriptor())


def test_owned_tool_requires_every_ancestor_conftest_to_be_bounded_and_frozen(tmp_path):
    import pytest
    workspace = _owned_fixture(tmp_path)
    (workspace / 'conftest.py').write_text(_SKIP_ONLY_CONFIGURATION, encoding='utf-8')
    (workspace / 'tests/conftest.py').write_text('pytest_plugins = ["unknown"]\n', encoding='utf-8')
    bundle = _freeze_conftest(_freeze_conftest(_bundle()), 'tests/conftest.py')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=bundle, slice_id='S1', descriptor=_descriptor())


def test_owned_tool_rejects_shadowed_import_in_frozen_skip_configuration(tmp_path):
    import pytest
    workspace = _owned_fixture(tmp_path)
    (workspace / 'conftest.py').write_text(_SKIP_ONLY_CONFIGURATION, encoding='utf-8')
    (workspace / 're.py').write_text('raise RuntimeError("must not import")\n', encoding='utf-8')
    with pytest.raises(ValueError):
        validate_red_production_entry(workspace=workspace, bundle=_freeze_conftest(_bundle()), slice_id='S1', descriptor=_descriptor())



def test_owned_tool_fixture_rejects_windows_root_and_drive_resets(tmp_path, monkeypatch):
    """ADR-0041: literal fixture operands must stay under pytest's fresh root."""
    from pathlib import PureWindowsPath
    import pytest
    import owned_tool_fixture_binding as fixture_binding
    monkeypatch.setattr(fixture_binding, 'Path', PureWindowsPath)
    source = (
        'import subprocess\nimport sys\n\ndef test_tool(tmp_path):\n'
        '    (tmp_path / "compiler-state.v1.json").write_text("{}")\n'
        '    result = subprocess.run([sys.executable, "src/service.py", "--workspace", str(tmp_path)], '
        'cwd=".", shell=False, check=False, capture_output=True, text=True)\n'
        '    if result.returncode not in {0, 1} or result.stderr:\n'
        '        raise RuntimeError("tool harness failure")\n'
        '    assert result.returncode == 0\n')
    resets = [r'\Windows\TEMP', '/Windows/TEMP', r'C:Windows\TEMP',
              r'D:Windows\TEMP', r'C:\Windows\TEMP',
              r'\\server\share\fixture', r'\\?\C:\Windows\TEMP']
    for index, segment in enumerate(resets):
        operand = 'tmp_path / ' + repr(segment)
        variants = [
            source.replace('tmp_path / "compiler-state.v1.json"', operand + ' / "compiler-state.v1.json"'),
            source.replace('str(tmp_path)', 'str(' + operand + ')'),
        ]
        for boundary, text in enumerate(variants):
            workspace = _owned_fixture(tmp_path / str(index) / str(boundary), text)
            with pytest.raises(ValueError, match='plan/evidence'):
                validate_red_production_entry(
                    workspace=workspace, bundle=_bundle(), slice_id='S1', descriptor=_descriptor())


def test_owned_tool_fixture_keeps_relative_windows_operands(monkeypatch):
    """The Windows rejection must preserve ordinary contained relative paths."""
    import ast
    from pathlib import PureWindowsPath
    import owned_tool_fixture_binding as fixture_binding
    monkeypatch.setattr(fixture_binding, 'Path', PureWindowsPath)
    for segment in ['fixture', 'nested/fixture', r'nested\fixture']:
        expression = ast.parse('tmp_path / ' + repr(segment), mode='eval').body
        assert fixture_binding._path(expression)
