"""ADR-0041: regression admission integrity and fixture-only candidate execution."""
from copy import deepcopy
import ast
import gzip
import json
import os
from pathlib import Path
import shutil
import shlex
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import skill_baseline as baseline



@pytest.mark.parametrize('system,image_kind,entry_kind,base_kind,expected', [
    ('Windows', 'base', 'runner', 'valid', True),
    ('Windows', 'launcher', 'runner', 'valid', False),
    ('Windows', 'foreign', 'runner', 'valid', False),
    ('Windows', 'other_venv', 'runner', 'valid', False),
    ('Windows', 'base', 'other', 'valid', False),
    ('Windows', 'base', 'runner', 'missing', False),
    ('Windows', 'base', 'runner', 'foreign', False),
    ('Windows', 'base', 'runner', 'relative', False),
    ('Linux', 'launcher', 'runner', 'missing', True),
    ('Linux', 'base', 'runner', 'valid', False),
])
def test_runner_ancestor_binds_exact_runtime_image(tmp_path, monkeypatch, system, image_kind, entry_kind, base_kind, expected):
    # ADR-0041: neither an arbitrary interpreter nor a claimed ticket grants trust.
    runtime = tmp_path / 'runtime'
    base = runtime / 'python.exe'
    launcher = tmp_path / 'venv/Scripts/python.exe'
    foreign = tmp_path / 'foreign/python.exe'
    claimed_base = {'valid':str(base), 'missing':None, 'foreign':str(foreign), 'relative':'python.exe'}[base_kind]
    monkeypatch.setattr(baseline, 'sys', SimpleNamespace(executable=str(launcher), _base_executable=claimed_base, base_prefix=str(runtime)))
    monkeypatch.setattr(baseline, 'platform', SimpleNamespace(system=lambda:system))
    image = {'base':base,'launcher':launcher,'foreign':foreign,'other_venv':base}[image_kind].resolve()
    entry = 'scripts/skill_baseline.py' if entry_kind == 'runner' else 'scripts/other.py'
    argv = [str(launcher), '-u', '-B', str(tmp_path / entry), 'test']
    parent_pid = os.getpid() + 2000000
    def process(pid):
        if pid == parent_pid:
            return 0, argv, tmp_path, (foreign if image_kind == 'other_venv' else launcher).resolve()
        return parent_pid, argv, tmp_path, image
    monkeypatch.setattr(baseline, '_process', process)
    assert baseline._runner_ancestor(tmp_path, os.getpid()) is expected
    assert not baseline._runner_ancestor(tmp_path, os.getpid() + 1000000)


def _successful_scratch_fixture(tmp_path, *, skill='quick-dev'):
    root = tmp_path / 'repository'
    out = root / 'logs' / 'measurement'
    scratch = out / skill / '0' / 'scratch'
    scratch.mkdir(parents=True)
    payload = scratch / 'payload.bin'
    payload.write_bytes(b'fixture payload')
    report = scratch.parent / 'stdout.log'
    report.write_bytes(b'raw report retained')
    return root, out, scratch, payload, report


def _make_cleanup_alias(alias, target, *, junction=False):
    if junction and os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(target), str(alias))
    else:
        alias.symlink_to(target, target_is_directory=True)


def _remove_cleanup_alias(alias):
    try:
        metadata = alias.lstat()
    except FileNotFoundError:
        return
    if os.name == 'nt' and getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_DIRECTORY:
        alias.rmdir()
    else:
        alias.unlink()


def test_successful_scratch_accepts_real_pytest_current_aliases(tmp_path, monkeypatch):
    """ADR-0041: pytest's retained numbered-directory aliases are private fixtures."""
    from _pytest.pathlib import make_numbered_dir
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    targets = [make_numbered_dir(scratch, prefix='test_first_'),
               make_numbered_dir(scratch, prefix='test_second_')]
    aliases = [scratch / 'test_first_current', scratch / 'test_second_current']
    for target in targets:
        put(target, 'proof.txt', 'ordinary owned target')
    assert all(stat.S_ISLNK(alias.lstat().st_mode) for alias in aliases)
    real_tree = baseline.shutil.rmtree
    observed = []

    def checked_tree(target, **kwargs):
        for alias in aliases:
            with pytest.raises(FileNotFoundError):
                alias.lstat()
        assert all((entry / 'proof.txt').read_text() == 'ordinary owned target' for entry in targets)
        observed.append(target)
        real_tree(target, **kwargs)

    monkeypatch.setattr(baseline.shutil, 'rmtree', checked_tree)
    baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
    assert observed == [scratch]
    assert not scratch.exists()
    assert report.read_bytes() == b'raw report retained'


@pytest.mark.parametrize('form', ['absolute', 'relative', 'junction', 'verbatim'])
def test_successful_scratch_accepts_only_proven_internal_alias_forms(tmp_path, monkeypatch, form):
    """ADR-0041: namespace spelling does not turn an internal link into a target traversal."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    target = scratch / 'ordinary-target'
    put(target, 'proof.txt', 'ordinary owned target')
    alias = scratch / 'targetcurrent'
    raw_target = target.name if form == 'relative' else str(target)
    if form == 'verbatim' and os.name == 'nt':
        raw_target = '\\\\?\\' + str(target)
    _make_cleanup_alias(alias, raw_target, junction=form == 'junction')
    real_tree = baseline.shutil.rmtree

    def checked_tree(path, **kwargs):
        with pytest.raises(FileNotFoundError):
            alias.lstat()
        assert (target / 'proof.txt').read_text() == 'ordinary owned target'
        real_tree(path, **kwargs)

    monkeypatch.setattr(baseline.shutil, 'rmtree', checked_tree)
    baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
    assert not scratch.exists()
    assert report.read_bytes() == b'raw report retained'


@pytest.mark.parametrize('invalid', ['external', 'chain', 'ancestor', 'missing', 'network'])
def test_successful_scratch_preserves_all_aliases_when_any_target_is_unproven(tmp_path, monkeypatch, invalid):
    """ADR-0041: a safe-looking alias name cannot permit external or chained cleanup."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    target = scratch / 'ordinary-target'
    put(target, 'proof.txt', 'ordinary owned target')
    outside = tmp_path / 'outside'
    put(outside, 'proof.txt', 'outside data')
    good, bad = scratch / 'goodcurrent', scratch / 'badcurrent'
    _make_cleanup_alias(good, target)
    destinations = {'external': os.path.relpath(outside, scratch), 'chain': good,
                    'ancestor': scratch, 'missing': scratch / 'missing-target', 'network': target}
    _make_cleanup_alias(bad, destinations[invalid])
    real_readlink, real_metadata = os.readlink, baseline._cleanup_metadata

    def read_alias(path):
        if invalid == 'network' and Path(path) == bad:
            return r'\\unreachable.invalid\share\target'
        return real_readlink(path)

    def private_metadata(path):
        assert path == root or path.is_relative_to(root), 'External target metadata must never be read.'
        return real_metadata(path)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(baseline.os, 'readlink', read_alias)
            patch.setattr(baseline, '_cleanup_metadata', private_metadata)
            with pytest.raises(ValueError, match='scratch-cleanup-reparse-point'):
                baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
        assert stat.S_ISLNK(good.lstat().st_mode)
        assert stat.S_ISLNK(bad.lstat().st_mode)
        assert payload.read_bytes() == b'fixture payload'
        assert (target / 'proof.txt').read_text() == 'ordinary owned target'
        assert (outside / 'proof.txt').read_text() == 'outside data'
        assert report.read_bytes() == b'raw report retained'
    finally:
        _remove_cleanup_alias(bad)
        _remove_cleanup_alias(good)


def test_successful_scratch_rejects_alias_target_string_drift_before_deletion(tmp_path, monkeypatch):
    """ADR-0041: cleanup rereads the original link string before removing an alias."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    first, second = scratch / 'first-target', scratch / 'second-target'
    put(first, 'proof.txt', 'first target')
    put(second, 'proof.txt', 'second target')
    alias = scratch / 'targetcurrent'
    _make_cleanup_alias(alias, first)
    real_readlink = os.readlink
    reads = []

    def changed_readlink(path):
        value = real_readlink(path)
        if Path(path) == alias:
            reads.append(value)
            return value if len(reads) == 1 else str(second)
        return value

    try:
        with monkeypatch.context() as patch:
            patch.setattr(baseline.os, 'readlink', changed_readlink)
            with pytest.raises(ValueError, match='scratch-cleanup-reparse-point:alias-changed'):
                baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
        assert len(reads) >= 2
        assert stat.S_ISLNK(alias.lstat().st_mode)
        assert (first / 'proof.txt').read_text() == 'first target'
        assert (second / 'proof.txt').read_text() == 'second target'
        assert report.read_bytes() == b'raw report retained'
    finally:
        _remove_cleanup_alias(alias)


def test_successful_scratch_rejects_unknown_reparse_tags(tmp_path, monkeypatch):
    """ADR-0041: arbitrary reparse behavior is never inferred from an internal target."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    target = scratch / 'ordinary-target'
    put(target, 'proof.txt', 'ordinary owned target')
    alias = scratch / 'targetcurrent'
    _make_cleanup_alias(alias, target)
    real_lstat = Path.lstat

    def unknown_metadata(path):
        value = real_lstat(path)
        if path == alias:
            return SimpleNamespace(st_mode=value.st_mode, st_dev=value.st_dev, st_ino=value.st_ino,
                                   st_nlink=value.st_nlink, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                                   st_reparse_tag=0x8000000A)
        return value

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, 'lstat', unknown_metadata)
            with pytest.raises(ValueError, match='scratch-cleanup-reparse-point'):
                baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
        assert stat.S_ISLNK(alias.lstat().st_mode)
        assert payload.read_bytes() == b'fixture payload'
        assert (target / 'proof.txt').read_text() == 'ordinary owned target'
        assert report.read_bytes() == b'raw report retained'
    finally:
        _remove_cleanup_alias(alias)


def test_successful_scratch_removes_readonly_files_and_preserves_reports(tmp_path, monkeypatch):
    """ADR-0041: Windows Git-style read-only payloads cannot abort a successful unit."""
    root = small_root(tmp_path / 'repository')
    _, enrolled = candidate_file(root)
    retained = []

    def passed_unit(repository, target, unit, channel, key):
        scratch = unit / 'scratch'
        payload = put(scratch, 'repo/.git/objects/ab/fixture-object', 'owned fixture')
        os.chmod(payload, stat.S_IREAD)
        report = put(unit, 'stdout.log', 'raw successful unit report')
        retained.append((scratch, report))
        return {'target': target, 'nonce': 'fixture-only', 'source': report}

    monkeypatch.setattr(baseline, 'run_unit', passed_unit)
    result = baseline.run_tests(root, enrolled, 'logs/measurement',
                                diagnostic_target='tests/test_feature.py')
    assert result['status'] == 'diagnostic-only'
    assert result['authorizes'] == []
    assert len(retained) == 2
    assert all(not scratch.exists() for scratch, _ in retained)
    assert all(report.read_text() == 'raw successful unit report' for _, report in retained)
    assert not (root / baseline.STORE / 'current.json').exists()


@pytest.mark.parametrize('skill', ['unregistered-skill', 'future-consumer'])
def test_successful_scratch_accepts_generic_subject_and_preserves_neighbors(tmp_path, skill):
    """ADR-0041: generic subjects own only their completed unit's private scratch."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path, skill=skill)
    neighbor = out / 'another-consumer' / '0' / 'scratch' / 'payload.bin'
    neighbor.parent.mkdir(parents=True)
    neighbor.write_bytes(b'unrelated private fixture')
    baseline._remove_successful_scratch(root, out, skill, 0)
    assert not scratch.exists()
    assert report.read_bytes() == b'raw report retained'
    assert neighbor.read_bytes() == b'unrelated private fixture'


@pytest.mark.parametrize('invalid', ['outside-logs', 'parent-traversal', 'skill', 'index'])
def test_successful_scratch_rejects_other_cleanup_boundaries(tmp_path, invalid):
    """ADR-0041: a unit cleanup cannot become a general directory deleter."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    skill, index = 'quick-dev', 0
    if invalid == 'outside-logs':
        out = root / 'outside'
    elif invalid == 'parent-traversal':
        out = out / '..' / 'elsewhere'
    elif invalid == 'skill':
        # Generic subjects are valid; the cleanup boundary rejects path escape.
        skill = '../quick-dev'
    else:
        index = True
    with pytest.raises(ValueError, match='scratch-cleanup-boundary'):
        baseline._remove_successful_scratch(root, out, skill, index)
    assert payload.read_bytes() == b'fixture payload'
    assert report.read_bytes() == b'raw report retained'


@pytest.mark.parametrize('placement', ['ancestor', 'root', 'descendant'])
def test_successful_scratch_rejects_reparse_objects_before_removing_payload(tmp_path, placement):
    """ADR-0041: real Windows junctions and POSIX links never widen cleanup."""
    root = tmp_path / 'repository'
    out = root / 'logs' / 'measurement'
    out.mkdir(parents=True)
    outside = tmp_path / 'outside'
    outside.mkdir()
    sentinel = put(outside, 'sentinel.txt', 'outside data')
    scratch = out / 'quick-dev' / '0' / 'scratch'
    if placement == 'ancestor':
        put(outside, '0/scratch/owned.txt', 'retained private payload')
        link = out / 'quick-dev'
    elif placement == 'root':
        scratch.parent.mkdir(parents=True)
        link = scratch
    else:
        scratch.mkdir(parents=True)
        put(scratch, 'owned.txt', 'retained private payload')
        link = scratch / 'linked'
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    try:
        with pytest.raises(ValueError, match='scratch-cleanup-reparse-point'):
            baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
        assert sentinel.read_text() == 'outside data'
        if placement != 'root':
            assert (scratch / 'owned.txt').read_text() == 'retained private payload'
    finally:
        if os.name == 'nt':
            link.rmdir()
        else:
            link.unlink()
    assert sentinel.read_text() == 'outside data'


@pytest.mark.parametrize('failure_kind', ['acl', 'other-error', 'directory'])
def test_successful_scratch_preserves_unrelated_permission_errors(tmp_path, monkeypatch, failure_kind):
    """ADR-0041: only a regular file's actual read-only attribute permits a retry."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    error = PermissionError('fixture access denied') if failure_kind != 'other-error' else OSError('fixture I/O error')

    def failed_tree(target, *, onerror):
        function = os.rmdir if failure_kind == 'directory' else os.unlink
        onerror(function, str(payload), (type(error), error, None))

    def forbidden_attribute_change(*args, **kwargs):
        raise AssertionError('An unrelated denial must not change file attributes.')

    monkeypatch.setattr(baseline.shutil, 'rmtree', failed_tree)
    monkeypatch.setattr(baseline.os, 'chmod', forbidden_attribute_change)
    with pytest.raises(type(error)) as caught:
        baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
    assert caught.value is error
    assert payload.read_bytes() == b'fixture payload'
    assert report.read_bytes() == b'raw report retained'


def test_successful_scratch_restores_readonly_when_delete_retry_is_denied(tmp_path, monkeypatch):
    """ADR-0041: clearing a read-only bit cannot swallow a real ACL denial."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    real_metadata, real_chmod = baseline._cleanup_metadata, os.chmod
    original_mode = payload.stat().st_mode
    real_chmod(payload, original_mode & ~stat.S_IWRITE)
    before = payload.stat()
    changes = []
    denied = PermissionError('fixture ACL still denies deletion')

    def readonly_metadata(target):
        value = real_metadata(target)
        if target == payload:
            return SimpleNamespace(st_mode=value.st_mode, st_nlink=value.st_nlink,
                                   st_dev=value.st_dev, st_ino=value.st_ino,
                                   st_file_attributes=stat.FILE_ATTRIBUTE_READONLY)
        return value

    def denied_unlink(filename):
        raise denied

    def failed_tree(target, *, onerror):
        onerror(os.unlink, str(payload), (PermissionError, denied, None))

    def record_attribute_change(target, mode):
        changes.append(mode)
        real_chmod(target, mode)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(baseline, '_cleanup_metadata', readonly_metadata)
            patch.setattr(baseline.os, 'unlink', denied_unlink)
            patch.setattr(baseline.os, 'chmod', record_attribute_change)
            patch.setattr(baseline.shutil, 'rmtree', failed_tree)
            with pytest.raises(PermissionError) as caught:
                baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
        assert caught.value is denied
        assert changes == [before.st_mode | stat.S_IWRITE, before.st_mode]
        assert payload.stat().st_mode == before.st_mode
        assert payload.read_bytes() == b'fixture payload'
        assert report.read_bytes() == b'raw report retained'
    finally:
        real_chmod(payload, original_mode)


def test_successful_scratch_refuses_readonly_hardlink_attribute_changes(tmp_path, monkeypatch):
    """ADR-0041: a scratch link must not change an object's outside alias attributes."""
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    outside = tmp_path / 'outside-alias.bin'
    os.link(payload, outside)
    real_metadata = baseline._cleanup_metadata
    denied = PermissionError('fixture read-only hardlink')

    def readonly_metadata(target):
        value = real_metadata(target)
        if target == payload:
            return SimpleNamespace(st_mode=value.st_mode, st_nlink=value.st_nlink,
                                   st_dev=value.st_dev, st_ino=value.st_ino,
                                   st_file_attributes=stat.FILE_ATTRIBUTE_READONLY)
        return value

    def failed_tree(target, *, onerror):
        onerror(os.unlink, str(payload), (PermissionError, denied, None))

    def forbidden_attribute_change(*args, **kwargs):
        raise AssertionError('Hardlinked object attributes must remain unchanged.')

    monkeypatch.setattr(baseline, '_cleanup_metadata', readonly_metadata)
    monkeypatch.setattr(baseline.shutil, 'rmtree', failed_tree)
    monkeypatch.setattr(baseline.os, 'chmod', forbidden_attribute_change)
    with pytest.raises(PermissionError) as caught:
        baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
    assert caught.value is denied
    assert payload.stat().st_ino == outside.stat().st_ino
    assert payload.read_bytes() == outside.read_bytes() == b'fixture payload'
    assert report.read_bytes() == b'raw report retained'


def test_successful_scratch_cleanup_never_runs_for_failed_units(tmp_path, monkeypatch):
    """ADR-0041: failed scratch and raw reports retain their original locations."""
    root = small_root(tmp_path / 'repository')
    _, enrolled = candidate_file(root)
    retained = []

    def failed_unit(repository, target, unit, channel, key):
        payload = put(unit, 'scratch/failure.txt', 'original failed fixture')
        report = put(unit, 'stdout.log', 'original failed report')
        retained.append((payload, report))
        raise ValueError('fixture unit failed')

    def forbidden_cleanup(*args, **kwargs):
        raise AssertionError('Failed units must retain their fixture.')

    monkeypatch.setattr(baseline, 'run_unit', failed_unit)
    monkeypatch.setattr(baseline, '_remove_successful_scratch', forbidden_cleanup)
    with pytest.raises(ValueError, match='mandatory-regression-units-failed:2'):
        baseline.run_tests(root, enrolled, 'logs/measurement', diagnostic_target='tests/test_feature.py')
    assert len(retained) == 2
    assert all(payload.read_text() == 'original failed fixture' for payload, _ in retained)
    assert all(report.read_text() == 'original failed report' for _, report in retained)
    failures = json.loads((root / 'logs/measurement/failed-units.json').read_text())
    assert len(failures) == 2
    assert all(row['reason'] == 'fixture unit failed' for row in failures)
    assert not (root / baseline.STORE / 'current.json').exists()


@pytest.mark.parametrize('required_case_passes', [True, False])
def test_actual_ci_admission_sequence_runs_complete_candidate_and_stops_on_failure(tmp_path, required_case_passes):
    """ADR-0041: replay the checked-in CI commands through the real small runner."""
    workflow = (ROOT / '.github/workflows/ch456-capability.yml').read_text(encoding='utf-8')
    lines = workflow.splitlines()
    commands = []
    for index, line in enumerate(lines):
        if line.strip().startswith('py -3 -B scripts/skill_baseline.py '):
            assert lines[index + 1].strip() == 'if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }'
            commands.append(shlex.split(line.strip())[4:])
    assert [command[0] for command in commands] == ['candidate', 'test', 'admit', 'check']
    assert '--bootstrap' in commands[1] and '--defer-admission' in commands[1]
    assert not any('--diagnostic-target' in command for command in commands)
    assert all('--skill' not in command or command[command.index('--skill') + 1] == 'all'
               for command in commands)
    # The parsed CI contract is unchanged. Short fixture-only root/output names
    # leave room for atomic record suffixes on Windows without system changes.
    fixture_prefix = 'logs/ch456-skill-baseline'
    commands = [[('logs/b' + value[len(fixture_prefix):])
                 if value.startswith(fixture_prefix + '/') else value for value in command]
                for command in commands]
    root = small_root(tmp_path / 'r')
    if not required_case_passes:
        target = root / 'tests/test_feature.py'
        target.write_text(target.read_text().replace('assert 2 + 2 == 4', 'assert 2 + 2 == 5'), encoding='utf-8')
    executed = []
    for command in commands:
        result = invoke(root, *command)
        executed.append((command[0], result.returncode))
        if result.returncode:
            break
    pointer = root / baseline.STORE / 'current.json'
    if required_case_passes:
        assert executed == [('candidate', 0), ('test', 0), ('admit', 0), ('check', 0)]
        assert pointer.is_file()
        for entry in ['scripts/vdd/compile_plan.py', 'scripts/quick_dev/run.py']:
            allowed = subprocess.run([sys.executable, *native_python_flags(), str(root / entry), '--help'],
                                     cwd=root, capture_output=True, text=True, timeout=30)
            assert allowed.returncode == 0, allowed.stdout + allowed.stderr
            assert 'fixture-entry-admitted' in allowed.stdout
    else:
        assert executed == [('candidate', 0), ('test', 1)]
        assert not pointer.exists()
        assert not (root / 'execution-plans/formal-task').exists()


def test_complete_history_registry_has_no_missing_commit_or_unbound_current_witness():
    registry = json.loads((ROOT / '.agents/skill-baselines/capability-coverage.v1.json').read_text())
    ref = registry['historical_ledger']
    ledger_bytes = (ROOT / ref['path']).read_bytes()
    assert baseline.digest(ledger_bytes) == ref['sha256']
    ledger = json.loads(ledger_bytes)
    actual = subprocess.check_output(['git', 'rev-list', registry['scope']['range']], cwd=ROOT, text=True)
    rows = ledger['commits']
    assert len({row['commit'] for row in rows}) == len(rows)
    assert {row['commit'] for row in rows} == set(actual.splitlines())
    assert not any('pending' in row['classification'] for row in rows)
    families = registry['capabilities']
    ids = {family['id'] for family in families}
    assert len(ids) == len(families)
    shared = ['policy.v1.json', 'bootstrap-history.v1.json',
              'package-b-current-coverage.v1.json', 'capability-coverage.v1.json']
    for name in shared:
        result = subprocess.run(['git', 'check-ignore', '--no-index', '.agents/skill-baselines/' + name],
                                cwd=ROOT, capture_output=True, text=True)
        assert result.returncode == 1, name
    for private in ['admissions/current.json', 'device.user.toml', 'scratch/private.json']:
        result = subprocess.run(['git', 'check-ignore', '--no-index', '.agents/skill-baselines/' + private],
                                cwd=ROOT, capture_output=True, text=True)
        assert result.returncode == 0, private
    policies = baseline.policy(ROOT)['skills']
    inventories = {}
    for row in rows:
        assert set(row.get('capabilities', [])).issubset(ids)
        if row['classification'] == 'capability-owner-and-contract-mapped':
            assert row['file_dispositions'] and row['capabilities']
    for family in families:
        assert family['intent'] and family['replacement_basis'] and family['tests']
        skills = ['vdd', 'quick-dev'] if family['skill'] == 'both' else [family['skill']]
        for item in family['implementation']:
            path = item['path'] if isinstance(item, dict) else item.split(':', 1)[0]
            assert (ROOT / path).is_file(), path
            if isinstance(item, dict) and item.get('sha256'):
                assert baseline.digest((ROOT / path).read_bytes()) == item['sha256'], path
        for node in family['tests']:
            source = node.split('::', 1)[0]
            if source not in inventories:
                inventories[source] = baseline.test_inventory(ROOT, [source])
            assert node in inventories[source], node
            assert any(any(node == target or node.startswith(target + '::')
                           for target in policies[skill]['suites']) for skill in skills), node


def put(root, name, content):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding='utf-8')
    return p


def small_root(root):
    for name, folder in baseline.SKILLS.items():
        put(root, folder + '/SKILL.md', '# ' + name + '\n')
    runner = root / 'scripts/skill_baseline.py'
    runner.parent.mkdir(parents=True)
    runner.write_bytes((ROOT / 'scripts/skill_baseline.py').read_bytes())
    (root / 'scripts/skill_baseline_recovery.py').write_bytes((ROOT / 'scripts/skill_baseline_recovery.py').read_bytes())
    (root / 'scripts/skill_regression_modes.py').write_bytes((ROOT / 'scripts/skill_regression_modes.py').read_bytes())
    (root / 'scripts/skill_baseline_scheduler.py').write_bytes((ROOT / 'scripts/skill_baseline_scheduler.py').read_bytes())
    (root / 'scripts/skill_baseline_evidence.py').write_bytes((ROOT / 'scripts/skill_baseline_evidence.py').read_bytes())
    (root / 'scripts/skill_baseline_native_bridge.py').write_bytes((ROOT / 'scripts/skill_baseline_native_bridge.py').read_bytes())
    (root / 'scripts/skill_baseline_continuation.py').write_bytes((ROOT / 'scripts/skill_baseline_continuation.py').read_bytes())
    (root / 'scripts/skill_baseline_catalog.py').write_bytes((ROOT / 'scripts/skill_baseline_catalog.py').read_bytes())
    (root / 'scripts/knowledge_binding.py').write_bytes((ROOT / 'scripts/knowledge_binding.py').read_bytes())
    (root / 'scripts/test_contract_migrations.py').write_bytes((ROOT / 'scripts/test_contract_migrations.py').read_bytes())
    (root / 'scripts/workflow_unit_budget.py').write_bytes((ROOT / 'scripts/workflow_unit_budget.py').read_bytes())
    (root / 'scripts/skill_case_collector.py').write_bytes((ROOT / 'scripts/skill_case_collector.py').read_bytes())
    collector = root / baseline.SKILLS['quick-dev'] / 'tools/pytest_case_collector.py'
    collector.parent.mkdir(parents=True)
    collector.write_bytes((ROOT / baseline.SKILLS['quick-dev'] / 'tools/pytest_case_collector.py').read_bytes())
    for name, entry in [('vdd', 'scripts/vdd/compile_plan.py'), ('quick-dev', 'scripts/quick_dev/run.py')]:
        put(root, entry, "from pathlib import Path\nimport sys\n"
            "root=Path(__file__).resolve().parents[2]\nsys.path.insert(0,str(root/'scripts'))\n"
            "from skill_baseline import require_admission\n"
            f"require_admission(root,{name!r},sys.argv[1:])\nprint('fixture-entry-admitted')\n")
    put(root, 'shared.py', 'VALUE = 1\n')
    put(root, 'tests/test_feature.py', r'''import os
from pathlib import Path
import subprocess
import sys

def test_required_case():
    assert 2 + 2 == 4

def test_guarded_candidate_fixture_and_formal_task_denial():
    root = Path.cwd()
    scratch = Path(os.environ['TMPDIR'])
    source = scratch / 'input.md'
    source.write_text('# FR-1\nFixture behavior\n', encoding='utf-8')
    entry = root / 'scripts/vdd/compile_plan.py'
    okay = subprocess.run([sys.executable, '-B', str(entry), '--requirements', str(source),
        '--out-dir', str(scratch / 'native-out')], capture_output=True, text=True, shell=False)
    assert okay.returncode == 0, okay.stdout + okay.stderr
    assert 'fixture-entry-admitted' in okay.stdout
    copied = scratch / 'isolated-repo/scripts/vdd/compile_plan.py'
    copied.parent.mkdir(parents=True)
    copied.write_bytes(entry.read_bytes())
    result = subprocess.run([sys.executable, '-B', str(copied), '--requirements', str(source),
        '--out-dir', str(scratch / 'isolated-repo/plan')], capture_output=True, text=True, shell=False)
    assert result.returncode == 0, result.stdout + result.stderr
    copied.write_text(copied.read_text() + '\n# tampered entry bytes\n')
    changed = subprocess.run([sys.executable, '-B', str(copied), '--requirements', str(source),
        '--out-dir', str(scratch / 'isolated-repo/plan')], capture_output=True, text=True, shell=False)
    assert changed.returncode != 0
    # The source may already have a valid ordinary admission after a data-only
    # refresh. The candidate-only counterexample must remain unadmitted.
    copied.write_bytes(entry.read_bytes())
    assert copied.read_bytes() == entry.read_bytes()
    assert not (copied.parents[2] / '.agents/skill-baselines/admissions/current.json').exists()
    restored = subprocess.run([sys.executable, '-B', str(copied), '--requirements', str(source),
        '--out-dir', str(scratch / 'isolated-repo/restored-plan')], capture_output=True, text=True, shell=False)
    assert restored.returncode == 0, restored.stdout + restored.stderr
    denied = subprocess.run([sys.executable, '-B', str(copied), '--requirements', str(source),
        '--out-dir', str(root / 'execution-plans/formal-task')], capture_output=True, text=True, shell=False)
    assert denied.returncode != 0
    assert not (root / 'execution-plans/formal-task').exists()

def test_live_broker_rejects_changed_shared_dependency():
    root = Path.cwd()
    scratch = Path(os.environ['TMPDIR'])
    source = scratch / 'dependency-input.md'
    source.write_text('# FR-1\nFixture behavior\n')
    dependency = root / 'shared.py'
    before = dependency.read_bytes()
    try:
        dependency.write_bytes(before + b'\nVALUE = 99\n')
        result = subprocess.run([sys.executable, '-B', str(root / 'scripts/vdd/compile_plan.py'),
            '--requirements', str(source), '--out-dir', str(scratch / 'must-not-run')],
            capture_output=True, text=True, shell=False)
        assert result.returncode != 0
        assert 'fixture-entry-admitted' not in result.stdout
        assert not (scratch / 'must-not-run').exists()
    finally:
        dependency.write_bytes(before)
''')
    policy = {'schema': 'toolchain.skill-baseline-policy.v1', 'shared_roots': ['shared.py'],
              'bootstrap_history': '.agents/skill-baselines/bootstrap-history.v1.json',
              'skills': {name: {'roots': [folder], 'suites': ['tests/test_feature.py']}
                         for name, folder in baseline.SKILLS.items()}}
    analysis = put(root, 'logs/history-fixture.json', '{"fixture_only":true}')
    family = {'id': 'fixture-behavior', 'intent': 'Tiny runner fixture, not repository history.',
              'commits': ['fixture-only'], 'implementation': ['shared.py'],
              'replacement_basis': 'Fixture has no historical predecessor.',
              'tests': ['tests/test_feature.py::test_required_case']}
    put(root, policy['bootstrap_history'], json.dumps({
        'schema': 'toolchain.skill-bootstrap-history.v1', 'fixed_main': 'fixture-only',
        'scope_start_exclusive': 'fixture-only', 'merge_boundaries': {'8-24': 'fixture', '8-05': 'fixture'},
        'skills': {name: {'source_analysis': {'path': 'logs/history-fixture.json',
                    'sha256': baseline.digest(analysis.read_bytes())}, 'families': [family]}
                   for name in baseline.SKILLS}}))
    put(root, baseline.POLICY, json.dumps(policy))
    return root


def candidate_file(root, name='candidate.json'):
    value = baseline.candidate(root, list(baseline.SKILLS))
    p = root / 'logs' / name
    baseline.atomic(p, value)
    return p, value


def native_python_flags():
    # ADR-0041: preserve the existing supported native startup identity.
    flags=['-B']
    if 'pycache_prefix' in sys._xoptions:
        flags+=['-X','pycache_prefix='+str(sys._xoptions['pycache_prefix'])]
    return flags


def invoke(root, *args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env.pop(baseline.CHANNEL, None)
    flags=native_python_flags()
    return subprocess.run([sys.executable, *flags, str(root / 'scripts/skill_baseline.py'), *args],
                          cwd=root, env=env, capture_output=True, text=True, timeout=180, shell=False)


def disk_stopped_fixture(tmp_path, monkeypatch):
    """Real child launches interrupted by simulated fixture-only disk pressure."""
    root = small_root(tmp_path)
    target = 'scripts/tests/test_skill_baseline.py'
    put(root, target, 'def test_required_case():\n    assert 2 + 2 == 4\n')
    p = json.loads((root / baseline.POLICY).read_text())
    h = json.loads((root / p['bootstrap_history']).read_text())
    for name in baseline.SKILLS:
        p['skills'][name]['suites'] = [target]
        h['skills'][name]['families'][0]['tests'] = [target + '::test_required_case']
    put(root, baseline.POLICY, json.dumps(p))
    put(root, p['bootstrap_history'], json.dumps(h))
    initial, _ = candidate_file(root, 'initial.json')
    boot = invoke(root, 'test', '--candidate', str(initial.relative_to(root)),
                  '--out', 'logs/bootstrap', '--bootstrap')
    assert boot.returncode == 0, boot.stdout + boot.stderr
    with (root / target).open('a') as f:
        f.write('\ndef test_first_increment():\n    assert {1, 2} != {1}\n'
                '    from pathlib import Path\n    import time\n'
                '    marker = Path(__file__).parents[2] / "disk-pressure-live-fixture"\n'
                '    deadline = time.monotonic() + 5\n'
                '    while marker.exists() and time.monotonic() < deadline:\n'
                '        time.sleep(.01)\n'
                '    assert not marker.exists(), "controlled disk interruption did not stop live work"\n')
    origin_file, origin = candidate_file(root, 'origin.json')
    key = baseline.digest(baseline.wire({'candidate': origin, 'target': target,
                                         'platform': baseline.platform_key()}))
    proofs = []
    for n in (1, 2):
        batch = root / f'logs/disk-failure-{n}'
        baseline.atomic(batch / 'candidate.json', origin)
        unit = batch / 'quick-dev/0'
        marker = put(root, 'disk-pressure-live-fixture', 'controlled fixture only')
        try:
            with monkeypatch.context() as m:
                m.setattr(baseline.shutil, 'disk_usage', lambda _: SimpleNamespace(free=0))
                with pytest.raises(ValueError, match='regression-failed'):
                    baseline.run_unit(root, target, unit, '', key)
        finally:
            marker.unlink(missing_ok=True)
        interruption = baseline.read_json(unit / 'exit.json')
        assert interruption['timeout'] == 'insufficient-disk-during-unit'
        assert interruption['exit_code'] != 0
        assert not (unit / 'case-report.json').exists()
        proofs.append({'directory': unit.relative_to(root).as_posix(), 'files': {
            name: baseline.digest((unit / name).read_bytes())
            for name in ('argv.json', 'request.json', 'exit.json', 'stdout.log')}})
    ledger = root / 'logs/workflow-unit-budgets/skill-baseline' / (key + '.json')
    prior = ledger.read_bytes()
    assert baseline.read_json(ledger)['failures'] == 2
    with (root / 'scripts/skill_baseline.py').open('a') as f:
        f.write('\n# Fixture successor: repaired resource runner identity.\n')
    with (root / target).open('a') as f:
        f.write('\ndef test_second_increment():\n    assert len({1, 2, 3}) == 3\n')
    successor_file, successor = candidate_file(root, 'successor.json')
    request = {'schema': 'toolchain.skill-resource-recovery.v1',
        'owner_confirmation': {'operation': 'one-disk-recovery-batch', 'message_id': 'fixture-only-explicit-owner'},
        'origin_candidate': {'path': origin_file.relative_to(root).as_posix(),
                             'sha256': baseline.digest(origin_file.read_bytes())},
        'candidate_sha256': baseline.digest(baseline.wire(successor)),
        'output': 'logs/recovered', 'platform': baseline.platform_key(), 'target': target,
        'unit_key': key, 'ledger_sha256': baseline.digest(prior), 'failures': proofs}
    request_file = put(root, 'logs/recovery-request.json', json.dumps(request))
    return root, successor_file, successor, request_file, request, ledger, prior


def test_resource_recovery_real_cli_preserves_two_failures_costs_and_all_skill_uses(tmp_path, monkeypatch):
    root, candidate, successor, request, value, ledger, prior = disk_stopped_fixture(tmp_path, monkeypatch)
    before_pointer = (root / baseline.STORE / 'current.json').read_bytes()
    result = invoke(root, 'test', '--candidate', str(candidate.relative_to(root)), '--out', value['output'],
                    '--resource-recovery', request.relative_to(root).as_posix(), '--defer-admission')
    assert result.returncode == 0, result.stdout + result.stderr
    state = baseline.read_json(ledger)
    assert state['failures'] == 2
    assert state['spent'] > json.loads(prior)['spent']
    measured = baseline.read_json(root / value['output'] / 'measurement.json')
    receipt = baseline.read_json(root / measured['resource_recovery']['receipt'])
    assert receipt['status'] == 'complete' and receipt['expected_uses'] == 2
    assert [row['status'] for row in receipt['uses']] == ['passed', 'passed']
    assert [row['out'] for row in receipt['uses']] == [
        value['output'] + '/' + name + '/0' for name in measured['candidate']['skills']]
    assert receipt['unit_key'] == value['unit_key'] and receipt['prior'] == json.loads(prior)
    assert (root / value['output'] / 'resource-recovery-ledger-preimage.json').read_bytes() == prior
    assert (root / baseline.STORE / 'current.json').read_bytes() == before_pointer
    # Both real skill units execute every mandatory case; old failures do not
    # become successful proof records and a repeated claim cannot run again.
    for rows in measured['units'].values():
        report = baseline.read_json(root / rows[0]['source'])
        assert len(report['selected']) == 3 and report['exit_code'] == 0
    measurement_path = root / value['output'] / 'measurement.json'
    original_measurement = measurement_path.read_bytes()
    stripped = deepcopy(measured); stripped.pop('resource_recovery')
    measurement_path.write_bytes(baseline.wire(stripped))
    denied = invoke(root, 'admit', '--measurement', value['output'] + '/measurement.json')
    assert denied.returncode != 0 and 'measurement-resource-recovery-binding-missing' in denied.stdout
    measurement_path.write_bytes(original_measurement)
    receipt_path = root / measured['resource_recovery']['receipt']; receipt_bytes = receipt_path.read_bytes()
    receipt_path.write_bytes(receipt_bytes + b' ')
    assert invoke(root, 'admit', '--measurement', value['output'] + '/measurement.json').returncode != 0
    receipt_path.write_bytes(receipt_bytes)
    repeated = invoke(root, 'test', '--candidate', str(candidate.relative_to(root)), '--out', value['output'],
                      '--resource-recovery', request.relative_to(root).as_posix(), '--defer-admission')
    assert repeated.returncode != 0
    assert 'resource-recovery-ledger-identity' in repeated.stdout and 'unsafe-path' not in repeated.stdout
    renewed = deepcopy(value)
    renewed.update(output='logs/reuse-forbidden', ledger_sha256=baseline.digest(ledger.read_bytes()))
    renewed_file = put(root, 'logs/renewed-request.json', json.dumps(renewed))
    second_claim = baseline.ResourceRecovery(root, successor, renewed['output'], renewed_file.relative_to(root).as_posix())
    second_out = root / renewed['output']; second_out.mkdir()
    with pytest.raises(FileExistsError): second_claim.claim(second_out)
    admitted = invoke(root, 'admit', '--measurement', value['output'] + '/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    assert invoke(root, 'check').returncode == 0
    # Mutation after measurement still fails normal source validation.
    put(root, 'shared.py', 'VALUE = 999\n')
    assert invoke(root, 'check').returncode == 0
    with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
        baseline.require_runtime_component(root, 'vdd', baseline.approved(root, 'vdd'))


@pytest.fixture
def stopped_recovery(tmp_path, monkeypatch):
    return disk_stopped_fixture(tmp_path, monkeypatch)


@pytest.mark.parametrize('defect', ['backslash', 'wrong-unit', 'reordered'])
def test_resource_recovery_admission_rejects_rebound_noncanonical_unit_paths(stopped_recovery, defect):
    """ADR-0041: real recovery admission compares canonical ordered unit paths."""
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    before_pointer = (root / baseline.STORE / 'current.json').read_bytes()
    measured = invoke(root, 'test', '--candidate', candidate.relative_to(root).as_posix(),
                      '--out', value['output'], '--resource-recovery', request.relative_to(root).as_posix(),
                      '--defer-admission')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    measurement_path = root / value['output'] / 'measurement.json'
    measurement_bytes = measurement_path.read_bytes()
    measurement = json.loads(measurement_bytes)
    receipt_path = root / measurement['resource_recovery']['receipt']
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    expected = [value['output'] + '/' + name + '/0' for name in measurement['candidate']['skills']]
    assert [row['out'] for row in receipt['uses']] == expected
    if defect == 'backslash':
        receipt['uses'][0]['out'] = receipt['uses'][0]['out'].replace('/', '\\')
    elif defect == 'wrong-unit':
        receipt['uses'][0]['out'] += '-different'
    else:
        receipt['uses'].reverse()
    receipt_path.write_bytes(baseline.wire(receipt))
    # Rebind the raw hash so rejection must reach the ordered unit-path guard.
    measurement['resource_recovery']['sha256'] = baseline.digest(receipt_path.read_bytes())
    measurement_path.write_bytes(baseline.wire(measurement))
    refused = invoke(root, 'admit', '--measurement', value['output'] + '/measurement.json')
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert 'measurement-resource-recovery-units' in refused.stdout and 'unsafe-path' not in refused.stdout
    assert (root / baseline.STORE / 'current.json').read_bytes() == before_pointer
    assert baseline.read_json(ledger)['failures'] == json.loads(prior)['failures'] == 2
    receipt_path.write_bytes(receipt_bytes)
    measurement_path.write_bytes(measurement_bytes)
    admitted = invoke(root, 'admit', '--measurement', value['output'] + '/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    assert invoke(root, 'check').returncode == 0


@pytest.mark.parametrize('defect', ['assertion', 'ordinary-timeout', 'wrong-key', 'wrong-platform',
    'wrong-candidate', 'missing-owner', 'ledger-tamper', 'raw-tamper', 'duplicate-failure',
    'scope-growth', 'space', 'no-case-growth', 'completed-assertion', 'duplicate-nonce'])
def test_resource_recovery_rejects_nonresource_forgery_scope_and_unrestored_space(stopped_recovery, monkeypatch, defect):
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    if defect in {'assertion', 'ordinary-timeout'}:
        raw = root / value['failures'][0]['directory'] / 'exit.json'
        state = baseline.read_json(raw)
        state.update(exit_code=1, timeout=None if defect == 'assertion' else 'idle-timeout')
        raw.write_bytes(baseline.wire(state))
        value['failures'][0]['files']['exit.json'] = baseline.digest(raw.read_bytes())
    elif defect == 'wrong-key': value['unit_key'] = '0' * 64
    elif defect == 'wrong-platform': value['platform'] = 'not-this-platform'
    elif defect == 'wrong-candidate': value['candidate_sha256'] = '0' * 64
    elif defect == 'missing-owner': value.pop('owner_confirmation')
    elif defect == 'ledger-tamper': ledger.write_text('{"failures":0,"spent":0}')
    elif defect == 'raw-tamper': (root / value['failures'][0]['directory'] / 'stdout.log').write_text('changed')
    elif defect == 'duplicate-failure': value['failures'][1] = value['failures'][0]
    elif defect == 'completed-assertion':
        put(root, value['failures'][0]['directory'] + '/case-report.json', '{"exit_code":1}')
    elif defect == 'duplicate-nonce':
        first = baseline.read_json(root / value['failures'][0]['directory'] / 'request.json')
        second = root / value['failures'][1]['directory'] / 'request.json'
        second.write_bytes(baseline.wire(first))
        value['failures'][1]['files']['request.json'] = baseline.digest(second.read_bytes())
    elif defect == 'scope-growth':
        successor = deepcopy(successor)
        successor['skills']['vdd']['validation_snapshot']['files']['shared.py'] = 'unapproved-change'
        value['candidate_sha256'] = baseline.digest(baseline.wire(successor))
    elif defect == 'no-case-growth':
        successor = deepcopy(successor)
        origin = baseline.read_json(root / value['origin_candidate']['path'])
        for name in baseline.SKILLS:
            successor['skills'][name]['suite']['cases'] = origin['skills'][name]['suite']['cases']
        value['candidate_sha256'] = baseline.digest(baseline.wire(successor))
    else: monkeypatch.setattr(baseline.shutil, 'disk_usage', lambda _: SimpleNamespace(free=511 * 1024 * 1024))
    request.write_bytes(baseline.wire(value))
    with pytest.raises((ValueError, KeyError)):
        baseline.ResourceRecovery(root, successor, value['output'], request.relative_to(root).as_posix())
    assert not (root / value['output']).exists()


def test_resource_recovery_claim_is_once_only_and_failure_cannot_authorize(stopped_recovery):
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    recovery = baseline.ResourceRecovery(root, successor, value['output'], request.relative_to(root).as_posix())
    out = root / value['output']; out.mkdir()
    recovery.claim(out)
    with pytest.raises(FileExistsError): recovery.claim(out)
    recovery.authorize(value['target'], value['unit_key'], out / 'vdd/0')
    assert ledger.read_bytes() == prior
    state = json.loads(prior); state['failures'] += 1; state['spent'] += 1
    ledger.write_bytes(baseline.wire(state))
    recovery.end_unit(value['target'], False)
    with pytest.raises(ValueError, match='resource-recovery-use-or-ledger-mismatch'):
        recovery.authorize(value['target'], value['unit_key'], out / 'quick-dev/0')
    with pytest.raises(ValueError, match='resource-recovery-incomplete-batch'): recovery.complete(out)
    assert baseline.read_json(ledger)['failures'] == 3
    assert not (root / baseline.STORE / 'bootstrap.json').read_bytes() == b''


def test_resource_recovery_real_failed_assertion_keeps_third_failure_and_stops_second_use(stopped_recovery):
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    target = root / value['target']
    target.write_text(target.read_text().replace('assert len({1, 2, 3}) == 3', 'assert len({1, 2, 3}) == 4'))
    successor = baseline.candidate(root, list(baseline.SKILLS))
    candidate.write_bytes(baseline.wire(successor))
    value['candidate_sha256'] = baseline.digest(baseline.wire(successor))
    request.write_bytes(baseline.wire(value))
    result = invoke(root, 'test', '--candidate', str(candidate.relative_to(root)), '--out', value['output'],
                    '--resource-recovery', request.relative_to(root).as_posix(), '--defer-admission')
    assert result.returncode != 0
    assert 'resource-recovery-batch-failed:' + value['target'] in result.stdout
    assert 'unsafe-path' not in result.stdout
    state = baseline.read_json(ledger)
    assert state['failures'] == 3 and state['spent'] > json.loads(prior)['spent']
    receipt = baseline.read_json(root / 'logs/workflow-unit-budgets/skill-baseline/resource-recoveries' / (value['unit_key'] + '.json'))
    assert receipt['status'] == 'failed' and len(receipt['uses']) == 1
    assert not (root / value['output'] / 'measurement.json').exists()


def test_resource_recovery_rechecks_live_space_after_claim(stopped_recovery, monkeypatch):
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    recovery = baseline.ResourceRecovery(root, successor, value['output'], request.relative_to(root).as_posix())
    out = root / value['output']; out.mkdir(); recovery.claim(out)
    monkeypatch.setattr(baseline.shutil, 'disk_usage', lambda _: SimpleNamespace(free=511 * 1024 * 1024))
    with pytest.raises(ValueError, match='resource-recovery-space-not-restored'):
        recovery.authorize(value['target'], value['unit_key'], out / 'vdd/0')
    assert ledger.read_bytes() == prior and recovery.state['uses'] == []


def test_ordinary_batch_keeps_five_arguments_and_never_passes_resource_keywords(tmp_path, monkeypatch):
    root = small_root(tmp_path)
    _, enrolled = candidate_file(root)
    observed = []
    def ordinary(*args, **kwargs):
        assert len(args) == 5 and kwargs == {}
        observed.append(args[1])
        raise ValueError('ordinary-unit-boundary-reached')
    monkeypatch.setattr(baseline, 'run_unit', ordinary)
    with pytest.raises(ValueError, match='mandatory-regression-units-failed:2'):
        baseline.run_tests(root, enrolled, 'logs/ordinary', bootstrap=True)
    assert observed == ['tests/test_feature.py', 'tests/test_feature.py']
    failures = baseline.read_json(root / 'logs/ordinary/failed-units.json')
    assert all(row['reason'] == 'ordinary-unit-boundary-reached' for row in failures)


def test_resource_recovery_any_batch_unit_failure_blocks_unused_stopped_unit(stopped_recovery):
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    recovery = baseline.ResourceRecovery(root, successor, value['output'], request.relative_to(root).as_posix())
    out = root / value['output']; out.mkdir(); recovery.claim(out)
    recovery.end_unit('another-declared-unit.py', False)
    with pytest.raises(ValueError, match='resource-recovery-use-or-ledger-mismatch'):
        recovery.authorize(value['target'], value['unit_key'], out / 'vdd/0')
    assert recovery.state['status'] == 'failed' and recovery.state['uses'] == []
    assert ledger.read_bytes() == prior


def test_fingerprint_is_relative_and_tracks_shared_imported_code(tmp_path):
    a = small_root(tmp_path / 'a')
    b = tmp_path / 'b'
    shutil.copytree(a, b)
    before = {n: baseline.validation_snapshot(a, n) for n in baseline.SKILLS}
    assert before == {n: baseline.validation_snapshot(b, n) for n in baseline.SKILLS}
    put(a, 'logs/ignored.txt', 'time and arbitrary run bytes')
    put(a, baseline.STORE + '/ignored.json', '{}')
    put(a, baseline.SKILLS['vdd'] + '/device.user.toml', 'private="not fingerprinted"')
    assert before == {n: baseline.validation_snapshot(a, n) for n in baseline.SKILLS}
    put(a, 'scripts/sc/unrelated_dashboard.py', 'VALUE = 1\n')
    assert before == {n: baseline.validation_snapshot(a, n) for n in baseline.SKILLS}
    put(a, 'shared.py', 'VALUE = 2\n')
    assert all(before[n] != baseline.validation_snapshot(a, n) for n in baseline.SKILLS)
    put(a, 'shared.py', 'from imported import VALUE\n')
    put(a, 'imported.py', 'VALUE = 1\n')
    first = baseline.validation_snapshot(a, 'vdd')
    assert 'imported.py' in first['files']
    put(a, 'imported.py', 'VALUE = 2\n')
    assert first != baseline.validation_snapshot(a, 'vdd')


@pytest.mark.parametrize('kind', ['rename', 'copy', 'comment', 'delete', 'weaken'])
def test_no_semantic_test_growth_or_old_case_loss_is_rejected(tmp_path, kind):
    root = small_root(tmp_path)
    p = root / 'tests/test_feature.py'
    old = baseline.test_inventory(root, ['tests/test_feature.py'])
    text = p.read_text()
    if kind == 'rename':
        text = text.replace('test_required_case', 'test_renamed_case')
    elif kind == 'copy':
        text += '\ndef test_copied_case():\n    assert 2 + 2 == 4\n'
    elif kind == 'comment':
        text += '\n# New test coverage is only a comment.\n'
    elif kind == 'delete':
        text = text.replace('def test_required_case():\n    assert 2 + 2 == 4\n', '')
        text += '\ndef test_distinct_case():\n    assert sum([1, 2]) == 3\n'
    else:
        text = text.replace('assert 2 + 2 == 4', 'assert True')
        text += '\ndef test_distinct_case():\n    assert sum([1, 2]) == 3\n'
    p.write_text(text, encoding='utf-8')
    with pytest.raises(ValueError, match='increment|nonadditive|removed'):
        baseline.check_increment(old, baseline.test_inventory(root, ['tests/test_feature.py']))


def test_real_added_case_and_appended_assertion_are_supported(tmp_path):
    root = small_root(tmp_path)
    p = root / 'tests/test_feature.py'
    old = baseline.test_inventory(root, ['tests/test_feature.py'])
    with p.open('a', encoding='utf-8') as stream:
        stream.write('\ndef test_distinct_case():\n    from shared import VALUE\n    assert VALUE == 1\n')
    assert baseline.check_increment(old, baseline.test_inventory(root, ['tests/test_feature.py']))
    p.write_text(p.read_text().replace('assert 2 + 2 == 4', 'assert 2 + 2 == 4\n    from shared import VALUE\n    assert VALUE == 1'), encoding='utf-8')
    assert baseline.check_increment(old, baseline.test_inventory(root, ['tests/test_feature.py']))


@pytest.mark.parametrize('mutation', ['skip', 'failed', 'missing', 'nonce', 'xfail', 'deselected'])
def test_case_report_cannot_admit_non_success(mutation):
    row = {'schema': 'toolchain.skill-baseline-case-report.v1', 'stage': 'baseline-regression',
           'nonce': 'n', 'complete': True, 'exit_code': 0, 'errors': [],
           'selected': ['test.py::test_one'], 'collected': {'test.py::test_one': []},
           'events': [{'node_id': 'test.py::test_one', 'phase': p, 'outcome': 'passed', 'xfail': False}
                      for p in ['setup', 'call', 'teardown']]}
    assert baseline.validate_report(row, 'n') == 1
    if mutation == 'skip': row['events'][1]['outcome'] = 'skipped'
    elif mutation == 'failed': row['exit_code'] = 1
    elif mutation == 'missing': row['events'].pop()
    elif mutation == 'nonce': row['nonce'] = 'wrong'
    elif mutation == 'xfail': row['events'][1]['xfail'] = True
    else: row['collected']['test.py::test_omitted'] = []
    with pytest.raises(ValueError):
        baseline.validate_report(row, 'n')


def test_arbitrary_environment_channel_cannot_bypass_entry(tmp_path, monkeypatch):
    root = small_root(tmp_path)
    candidate_path, enrolled = candidate_file(root)
    out = candidate_path.parent
    with baseline.TestChannel(root, out, enrolled) as ticket:
        monkeypatch.setenv(baseline.CHANNEL, ticket)
        # This process is pytest, not the actual regression runner ancestor.
        with pytest.raises(ValueError, match='SKILL_ADMISSION'):
            baseline.require_admission(root, 'vdd', ['--help'])


def test_actual_public_entries_reject_before_native_import_or_launch(tmp_path):
    root = small_root(tmp_path)
    env = dict(os.environ)
    env.pop(baseline.CHANNEL, None)
    env['JIMUYUN_SKIP_SKILL_HASH'] = '1'
    for relative in ['scripts/vdd/compile_plan.py', 'scripts/quick_dev/run.py']:
        (root / relative).write_bytes((ROOT / relative).read_bytes())
        done = subprocess.run([sys.executable, '-B', str(root / relative), '--help'],
                              cwd=root, env=env, capture_output=True, text=True, timeout=20, shell=False)
        assert done.returncode == 1
        assert json.loads(done.stdout)['status'] == 'blocked'
        assert 'SKILL_ADMISSION' in done.stdout


def test_real_runner_bootstrap_integrity_and_increment_rejection(tmp_path, monkeypatch):
    root = small_root(tmp_path)
    candidate_file(root)
    done = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/run', '--bootstrap')
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout.splitlines()[-1])['status'] == 'admitted'
    for name in baseline.SKILLS:
        assert baseline.approved(root, name)['bootstrap'] is True
    actual_versions = baseline.tool_versions()
    monkeypatch.setattr(baseline, 'tool_versions', lambda: actual_versions | {'pytest': 'changed-version'})
    assert baseline.approved(root, 'vdd')['bootstrap'] is True
    with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
        baseline.require_runtime_component(root, 'vdd', baseline.approved(root, 'vdd'))
    monkeypatch.undo()
    denied = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/reset', '--bootstrap')
    assert denied.returncode != 0 and 'bootstrap-already' in denied.stdout
    put(root, 'shared.py', 'VALUE = 2\n')
    for name in baseline.SKILLS:
        assert baseline.approved(root, name)['bootstrap'] is True
        with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
            baseline.require_runtime_component(root, name, baseline.approved(root, name))
    originals = {}
    for name, directory in baseline.SKILLS.items():
        originals[name] = (root / directory / 'SKILL.md').read_bytes()
        put(root, directory + '/SKILL.md', '# Real owned-core change\n')
    new = baseline.candidate(root, list(baseline.SKILLS))
    with pytest.raises(ValueError, match='no-substantive-test-increment'):
        baseline.run_tests(root, new, 'logs/no-increment')
    assert not (root / 'logs/no-increment').exists()
    put(root, 'shared.py', 'VALUE = 1\n')
    for name, directory in baseline.SKILLS.items():
        (root / directory / 'SKILL.md').write_bytes(originals[name])
    pointer = baseline.current(root)
    ref = pointer['platforms'][baseline.platform_key()]['vdd']
    admission = root / ref['path']
    original = admission.read_bytes()
    admission.write_bytes(original + b' ')
    with pytest.raises(ValueError, match='corrupt'):
        baseline.approved(root, 'vdd')
    admission.write_bytes(original)
    proof = root / baseline.record(root, ref)['results'][0]['proof']
    proof.write_bytes(proof.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='proof-corrupt'):
        baseline.approved(root, 'vdd')


def test_measured_candidate_drift_prevents_admission(tmp_path, monkeypatch):
    root = small_root(tmp_path)
    _, enrolled = candidate_file(root)
    calls = []
    def measured(r, target, out, channel, key):
        calls.append(target)
        (out / 'scratch').mkdir(parents=True)
        put(r, 'shared.py', 'VALUE = 999\n')
        return {'target': target, 'nonce': 'n', 'source': root / 'unused.json'}
    monkeypatch.setattr(baseline, 'run_unit', measured)
    with pytest.raises(ValueError, match='changed-during-tests'):
        baseline.run_tests(root, enrolled, 'logs/drift', bootstrap=True)
    assert calls and baseline.current(root) is None


@pytest.mark.parametrize('mutation', ['source', 'coverage', 'missing'])
def test_bootstrap_requires_intact_history_and_actual_mandatory_cases(tmp_path, mutation):
    root = small_root(tmp_path)
    history_path = root / baseline.policy(root)['bootstrap_history']
    history = baseline.read_json(history_path)
    if mutation == 'source':
        put(root, 'logs/history-fixture.json', '{"changed":true}')
    elif mutation == 'coverage':
        history['skills']['vdd']['families'][0]['tests'] = ['tests/test_feature.py::test_not_required']
    else:
        history['skills']['vdd']['families'] = []
    history_path.write_text(json.dumps(history))
    enrolled = baseline.candidate(root, list(baseline.SKILLS))
    with pytest.raises(ValueError, match='bootstrap-history'):
        baseline.run_tests(root, enrolled, 'logs/uncovered', bootstrap=True)
    assert baseline.current(root) is None and not (root / 'logs/uncovered').exists()


def test_real_timed_out_unit_keeps_failure_and_cannot_admit(tmp_path, monkeypatch):
    import workflow_unit_budget
    root = small_root(tmp_path)
    put(root, 'tests/test_hanging.py',
        'import time\ndef test_hang():\n    time.sleep(30)\n    assert False\n')
    original = workflow_unit_budget.Budget
    monkeypatch.setattr(workflow_unit_budget, 'Budget',
        lambda **kw: original(**(kw | {'total': .5, 'idle': .3})))
    out = root / 'logs/timeout'
    with pytest.raises(ValueError, match='regression-failed'):
        baseline.run_unit(root, 'tests/test_hanging.py', out, '{}', 'timeout-fixture')
    result = baseline.read_json(out / 'exit.json')
    assert result['timeout'] and result['exit_code'] != 0
    assert result['elapsed_seconds'] < 10
    assert baseline.current(root) is None
    assert baseline.read_json(root / 'logs/workflow-unit-budgets/skill-baseline/timeout-fixture.json')['failures'] == 1


def test_failed_required_unit_never_admits_even_if_other_units_pass(tmp_path, monkeypatch):
    root = small_root(tmp_path)
    _, enrolled = candidate_file(root)
    calls = []
    def measured(r, target, out, channel, key):
        calls.append(target)
        (out / 'scratch').mkdir(parents=True)
        if len(calls) == 1:
            raise ValueError('fixture-required-unit-failed')
        return {'target': target, 'nonce': 'n', 'source': root / 'unused.json'}
    monkeypatch.setattr(baseline, 'run_unit', measured)
    with pytest.raises(ValueError, match='mandatory-regression-units-failed:1'):
        baseline.run_tests(root, enrolled, 'logs/partial', bootstrap=True)
    assert len(calls) == 2 and baseline.current(root) is None
    assert baseline.read_json(root / 'logs/partial/failed-units.json')[0]['reason'] == 'fixture-required-unit-failed'


def test_low_space_stops_owned_unit_without_success_or_admission(tmp_path, monkeypatch):
    from types import SimpleNamespace
    root = small_root(tmp_path)
    monkeypatch.setattr(baseline.shutil, 'disk_usage', lambda p: SimpleNamespace(free=80 * 1024 * 1024))
    out = root / 'logs/resource-stop'
    with pytest.raises(ValueError, match='regression-failed'):
        baseline.run_unit(root, 'tests/test_feature.py', out, '{}', 'resource-fixture')
    result = baseline.read_json(out / 'exit.json')
    assert result['timeout'] == 'insufficient-disk-during-unit'
    assert result['exit_code'] != 0 and baseline.current(root) is None


def test_real_diagnostic_channel_cannot_issue_an_admission(tmp_path):
    root = small_root(tmp_path)
    candidate_file(root)
    done = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/diagnostic',
        '--diagnostic-target', 'tests/test_feature.py', '--skill', 'vdd')
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout.splitlines()[-1])['status'] == 'diagnostic-only'
    assert baseline.current(root) is None and not (root / baseline.STORE).exists()
    assert set(baseline.read_json(root / 'logs/diagnostic/candidate.json')['skills']) == {'vdd'}
    rejected = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/undeclared',
        '--diagnostic-target', 'tests/not_in_policy.py')
    assert rejected.returncode != 0 and baseline.current(root) is None


def test_deferred_real_measurement_requires_intact_current_proofs_before_admission(tmp_path):
    root = small_root(tmp_path)
    candidate_file(root)
    done = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/measured',
        '--bootstrap', '--defer-admission')
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout.splitlines()[-1])['status'] == 'measured-only'
    assert baseline.current(root) is None
    measurement = 'logs/measured/measurement.json'
    value = baseline.read_json(root / measurement)
    proof = root / value['units']['vdd'][0]['source']
    original = proof.read_bytes()
    proof.write_bytes(original + b' ')
    rejected = invoke(root, 'admit', '--measurement', measurement)
    assert rejected.returncode != 0 and 'proof-changed' in rejected.stdout
    assert baseline.current(root) is None
    proof.write_bytes(original)
    put(root, 'shared.py', 'VALUE = 2\n')
    rejected = invoke(root, 'admit', '--measurement', measurement)
    assert rejected.returncode != 0 and 'candidate' in rejected.stdout
    assert baseline.current(root) is None
    put(root, 'shared.py', 'VALUE = 1\n')
    accepted = invoke(root, 'admit', '--measurement', measurement)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert baseline.approved(root, 'vdd')['bootstrap'] is True


@pytest.mark.parametrize('kind', ['constant-only', 'after-return'])
def test_obviously_nonbehavioral_test_growth_is_rejected(tmp_path, kind):
    root = small_root(tmp_path)
    p = root / 'tests/test_feature.py'
    if kind == 'after-return':
        p.write_text(p.read_text().replace('assert 2 + 2 == 4', 'assert 2 + 2 == 4\n    return'))
    old = baseline.test_inventory(root, ['tests/test_feature.py'])
    if kind == 'constant-only':
        with p.open('a') as stream:
            stream.write('\ndef test_constant_arithmetic():\n    assert 6 * 7 == 42\n')
    else:
        p.write_text(p.read_text().replace('    return\n', '    return\n    from shared import VALUE\n    assert VALUE == 1\n'))
    with pytest.raises(ValueError, match='increment|nonadditive'):
        baseline.check_increment(old, baseline.test_inventory(root, ['tests/test_feature.py']))


def test_approved_startup_rechecks_bytes_without_reparsing_sealed_ast(tmp_path, monkeypatch):
    root = small_root(tmp_path)
    candidate_file(root)
    done = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/full', '--bootstrap')
    assert done.returncode == 0, done.stdout + done.stderr
    def unexpected_reparse(*args):
        raise AssertionError('Unchanged sealed test AST must not be rebuilt at startup')
    monkeypatch.setattr(baseline, 'test_inventory', unexpected_reparse)
    assert baseline.approved(root, 'vdd')['bootstrap'] is True
    put(root, 'shared.py', 'VALUE = 2\n')
    assert baseline.approved(root, 'vdd')['bootstrap'] is True
    with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
        baseline.require_runtime_component(root, 'vdd', baseline.approved(root, 'vdd'))


def test_controlled_entry_does_not_duplicate_the_brokers_live_check(tmp_path):
    root = small_root(tmp_path)
    entry = root / 'scripts/vdd/compile_plan.py'
    source = entry.read_text()
    source = source.replace('require_admission(root,',
        'import skill_baseline\n'
        'def forbidden_candidate_rebuild(*args):\n'
        '    raise AssertionError("Child must delegate live content check to actual broker")\n'
        'skill_baseline.candidate=forbidden_candidate_rebuild\nrequire_admission(root,')
    entry.write_text(source)
    candidate_file(root)
    measured = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/full',
                      '--bootstrap', '--defer-admission')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    assert baseline.current(root) is None
    admitted = invoke(root, 'admit', '--measurement', 'logs/full/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    entry_result = subprocess.run([sys.executable, *native_python_flags(), str(entry)], cwd=root,
                                 capture_output=True, text=True, timeout=10)
    assert entry_result.returncode == 0 and 'fixture-entry-admitted' in entry_result.stdout


def test_authenticated_fixture_startup_delegates_both_old_approval_and_live_scan_to_broker(tmp_path):
    """The actual authenticated broker remains the one current-content reader."""
    root = small_root(tmp_path)
    entry = root / 'scripts/vdd/compile_plan.py'
    source = entry.read_text().replace('require_admission(root,',
        'import os, skill_baseline\n'
        'if os.environ.get(skill_baseline.CHANNEL):\n'
        '    def forbidden_duplicate_scan(*args, **kwargs):\n'
        '        raise AssertionError("Authenticated fixture must use broker live hash, not duplicate child scans")\n'
        '    skill_baseline.approved=forbidden_duplicate_scan\n'
        '    skill_baseline.fingerprint=forbidden_duplicate_scan\n'
        'require_admission(root,')
    entry.write_text(source)
    candidate_file(root)
    result = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/broker-only',
                    '--bootstrap', '--defer-admission')
    # The unchanged tiny suite also makes a real shared-dependency mutation
    # and a formal-task request: both must still be refused by the broker.
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (root / 'execution-plans/formal-task').exists()
    assert baseline.current(root) is None
    admitted = invoke(root, 'admit', '--measurement', 'logs/broker-only/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    env = dict(os.environ); env.pop(baseline.CHANNEL, None)
    ordinary = subprocess.run([sys.executable, *native_python_flags(), str(entry), '--help'], cwd=root,
                              env=env, capture_output=True, text=True, timeout=10)
    assert ordinary.returncode == 0, ordinary.stdout + ordinary.stderr
    put(root, 'shared.py', 'VALUE = 999\n')
    drift = subprocess.run([sys.executable, *native_python_flags(), str(entry), '--help'], cwd=root,
                           env=env, capture_output=True, text=True, timeout=10)
    assert drift.returncode != 0 and 'fixture-entry-admitted' not in drift.stdout


def test_repeated_import_resolution_has_no_cross_call_filesystem_cache(tmp_path):
    root = small_root(tmp_path)
    put(root, 'shared.py', 'import optional_fixture_dependency\n' * 40 + 'VALUE = 1\n')
    first = baseline.validation_snapshot(root, 'vdd')
    extra = put(root, 'optional_fixture_dependency.py', 'VALUE = 2\n')
    changed = baseline.validation_snapshot(root, 'vdd')
    assert 'optional_fixture_dependency.py' not in first['files']
    assert changed['files']['optional_fixture_dependency.py'] == baseline.digest(extra.read_bytes())
    assert changed['sha256'] != first['sha256']
    extra.unlink()
    assert baseline.validation_snapshot(root, 'vdd') == first


def test_dependency_import_nodes_preserve_all_statement_containers(monkeypatch):
    # ADR-0041: expression pruning must retain every statically bound import.
    source = '''
import top
from package import member
def ordinary():
    import function_body
    if condition:
        from conditional import member
    else:
        import alternate
    for item in values:
        import loop_body
    else:
        import loop_else
    while condition:
        import while_body
    else:
        import while_else
    with resource():
        import context_body
    try:
        import try_body
    except Exception:
        import handler_body
    else:
        import try_else
    finally:
        import final_body
    try:
        import group_try
    except* Exception:
        import group_handler
    match value:
        case {'key': item} if item:
            import match_body
    return [str(item + 1) for item in values if item]
class Container:
    import class_body
    async def asynchronous(self):
        async for item in stream:
            import async_loop
        else:
            import async_else
        async with manager():
            import async_context
        return await operation()
'''
    tree = ast.parse(source)
    expected = [ast.dump(node) for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    original = ast.iter_child_nodes
    def children(node):
        assert not isinstance(node, ast.expr), 'dependency traversal must not descend expression trees'
        return original(node)
    with monkeypatch.context() as context:
        context.setattr(ast, 'iter_child_nodes', children)
        actual = [ast.dump(node) for node in baseline._dependency_import_nodes(tree)]
    assert len(expected) == 21
    assert actual == expected


def test_dependency_import_nodes_match_full_walk_for_current_sources():
    # ADR-0041: compare against the original full AST walk on actual source bytes.
    inventory = baseline.validation_snapshot(ROOT, 'vdd')['files']
    compared = 0
    for relative in inventory:
        if relative.endswith('.py'):
            tree = ast.parse((ROOT / relative).read_text(encoding='utf-8-sig'))
            expected = [ast.dump(node) for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
            assert [ast.dump(node) for node in baseline._dependency_import_nodes(tree)] == expected, relative
            compared += 1
    assert compared > 100


@pytest.mark.parametrize('kind', ['parametrize-ids', 'param-id', 'cer-param-mark'])
def test_param_display_labels_cannot_turn_a_copy_into_substantive_growth(tmp_path, kind):
    test = tmp_path / 'test_values.py'
    forms = {
        'parametrize-ids': "@pytest.mark.parametrize('value', [1], ids=['LABEL'])",
        'param-id': "@pytest.mark.parametrize('value', [pytest.param(1, id='LABEL')])",
        'cer-param-mark': "@pytest.mark.parametrize('value', [pytest.param(1, marks=pytest.mark.cer_assertion('LABEL'))])",
    }
    decorator = forms[kind]
    original = 'import pytest\n' + decorator.replace('LABEL', 'original-label') + '\ndef test_original(value):\n    assert value > 0\n'
    test.write_text(original)
    old = baseline.test_inventory(tmp_path, ['test_values.py'])
    original_bytes = test.read_bytes()
    copy = decorator.replace('LABEL', 'renamed-label') + '\ndef test_copy(value):\n    assert value > 0\n'
    test.write_text(original + '\n' + copy)
    assert baseline.digest(test.read_bytes()) != baseline.digest(original_bytes)
    with pytest.raises(ValueError, match='increment|nonadditive'):
        baseline.check_increment(old, baseline.test_inventory(tmp_path, ['test_values.py']))
    with test.open('a') as out:
        out.write("\n@pytest.mark.parametrize('value', [-1])\ndef test_actual_negative_value(value):\n    assert value < 0\n")
    assert baseline.check_increment(old, baseline.test_inventory(tmp_path, ['test_values.py'])) == ['test_values.py::test_actual_negative_value']


@pytest.mark.parametrize('skill', ['vdd', 'quick-dev'])
@pytest.mark.parametrize('style', ['equals', 'abbreviation', 'mixed', 'duplicate'])
def test_candidate_path_options_refuse_noncanonical_or_ambiguous_forms(tmp_path, skill, style):
    root = tmp_path
    scratch = root / 'scratch'
    scratch.mkdir()
    put(root, 'scratch/input.md', '# Fixture input')
    put(root, 'scratch/plan.json', '{}')
    if skill == 'vdd':
        args = ['--requirements', str(scratch / 'input.md'), '--out-dir', str(scratch / 'plan')]
        flag, short = '--result-json', '--result-j'
    else:
        args = ['--plan', str(scratch / 'plan.json')]
        flag, short = '--run-dir', '--run-d'
    outside = str(root / 'formal-output')
    inside = str(scratch / 'result')
    assert baseline.fixture_command(root, scratch, skill, [*args, flag, inside])
    variants = {'equals': [flag + '=' + outside], 'abbreviation': [short, outside],
                'mixed': [flag, inside, flag + '=' + outside],
                'duplicate': [flag, outside, flag, inside]}
    assert not baseline.fixture_command(root, scratch, skill, [*args, *variants[style]])


def test_parent_package_initializers_and_their_imports_are_fingerprinted(tmp_path):
    root = small_root(tmp_path)
    put(root, 'shared.py', 'from support.deep.worker import VALUE\n')
    put(root, 'support/__init__.py', 'from . import state\nVALUE = 1\n')
    put(root, 'support/state.py', 'STATE = 1\n')
    put(root, 'support/deep/__init__.py', 'VALUE = 1\n')
    put(root, 'support/deep/worker.py', 'VALUE = 1\n')
    before = baseline.validation_snapshot(root, 'vdd')
    for relative in ['support/__init__.py', 'support/state.py', 'support/deep/__init__.py']:
        assert relative in before['files']
        original = (root / relative).read_bytes()
        (root / relative).write_bytes(original + b'\nCHANGED = True\n')
        assert baseline.validation_snapshot(root, 'vdd') != before
        (root / relative).write_bytes(original)


@pytest.mark.parametrize('configuration', ['conftest.py', 'pytest.ini'])
def test_applicable_pytest_configuration_changes_both_candidate_and_suite(tmp_path, configuration):
    root = small_root(tmp_path)
    original = 'VALUE = 1\n' if configuration.endswith('.py') else '[pytest]\naddopts =\n'
    put(root, configuration, original)
    before = baseline.candidate(root, list(baseline.SKILLS))
    for row in before['skills'].values():
        assert configuration in row['validation_snapshot']['files']
        assert configuration in row['suite']['files']
    put(root, configuration, original + ('CHANGED = True\n' if configuration.endswith('.py') else 'testpaths = tests\n'))
    after = baseline.candidate(root, list(baseline.SKILLS))
    for name in baseline.SKILLS:
        assert after['skills'][name]['validation_snapshot'] != before['skills'][name]['validation_snapshot']
        assert after['skills'][name]['fingerprint'] == before['skills'][name]['fingerprint']
        assert after['skills'][name]['suite_sha256'] != before['skills'][name]['suite_sha256']


def test_parent_initializer_and_test_configuration_drift_refuse_real_approval(tmp_path):
    root = small_root(tmp_path)
    put(root, 'shared.py', 'from support.deep.worker import VALUE\n')
    for relative in ['support/__init__.py', 'support/deep/__init__.py', 'support/deep/worker.py', 'conftest.py']:
        put(root, relative, 'VALUE = 1\n')
    put(root, 'pytest.ini', '[pytest]\naddopts =\n')
    candidate_file(root)
    measured = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/run', '--bootstrap')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    original_candidate = baseline.candidate(root, list(baseline.SKILLS))
    for relative in ['support/__init__.py', 'support/deep/__init__.py', 'conftest.py', 'pytest.ini']:
        original = (root / relative).read_bytes()
        (root / relative).write_bytes(original + (b'\nCHANGED = True\n' if relative.endswith('.py') else b'\ntestpaths = tests\n'))
        for name in baseline.SKILLS:
            assert baseline.approved(root, name)['bootstrap'] is True
            if relative.startswith('support/'):
                with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
                    baseline.require_runtime_component(root, name, baseline.approved(root, name))
        assert invoke(root, 'check').returncode == 0
        with pytest.raises(ValueError, match='candidate-changed-before-tests'):
            baseline.run_tests(root, original_candidate, 'logs/must-not-run')
        assert not (root / 'logs/must-not-run').exists()
        (root / relative).write_bytes(original)


def test_live_candidate_broker_rejects_initializer_and_pytest_configuration_drift(tmp_path):
    root = small_root(tmp_path)
    put(root, 'shared.py', 'from support.worker import VALUE\n')
    put(root, 'support/__init__.py', 'VALUE = 1\n')
    put(root, 'support/worker.py', 'VALUE = 1\n')
    put(root, 'conftest.py', 'VALUE = 1\n')
    put(root, 'tests/test_package_drift.py', r'''import os
from pathlib import Path
import subprocess
import sys

def test_changed_package_or_collection_input_cannot_run():
    root = Path.cwd()
    scratch = Path(os.environ['TMPDIR'])
    source = scratch / 'input.md'
    source.write_text('# Fixture input')
    for relative in ['support/__init__.py', 'conftest.py']:
        path = root / relative
        original = path.read_bytes()
        try:
            path.write_bytes(original + b'\nCHANGED = True\n')
            result = subprocess.run([sys.executable, '-B', str(root / 'scripts/vdd/compile_plan.py'),
                '--requirements', str(source), '--out-dir', str(scratch / 'blocked')],
                cwd=root, capture_output=True, text=True, timeout=20)
            assert result.returncode != 0
            assert 'fixture-entry-admitted' not in result.stdout
            assert not (scratch / 'blocked').exists()
        finally:
            path.write_bytes(original)
''')
    policy = baseline.policy(root)
    for row in policy['skills'].values():
        row['suites'].append('tests/test_package_drift.py')
    put(root, baseline.POLICY, json.dumps(policy))
    candidate_file(root)
    result = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/diagnostic',
                    '--diagnostic-target', 'tests/test_package_drift.py', '--skill', 'vdd')
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.splitlines()[-1])['status'] == 'diagnostic-only'
    assert baseline.current(root) is None


def test_published_guard_fixture_is_self_contained_and_preserves_all_failure_roles():
    """ADR-0041: generic published regressions contain no business-task source payload."""
    relative = '.agents/skills/vdd-execution-plan/scripts/tests/fixtures/expected_red_guard_returned.json'
    fixture = json.loads((ROOT / relative).read_text(encoding='utf-8'))
    provenance = fixture['provenance']
    assert provenance.get('kind') == 'self-contained-synthetic-contract-fixture'
    assert provenance['runtime_sources_required'] == [] and provenance['authorizes'] == []
    assert len(fixture['cases']) == 16
    assert len({c['obligation']['obligation_id'] for c in fixture['cases']}) == 16
    assert all(c['obligation']['source_refs'] == [
        f'fixtures/generic-requirements.md#FR-{index}']
        for index, c in enumerate(fixture['cases'], 1))
    assert all('returned_response' not in c for c in fixture['cases'])
    text = json.dumps(fixture, sort_keys=True)
    assert not any(value in text for value in (
        'logs/', 'execution-plans/', '/workspace/', 'PhaseA.Platform',
        'S2-06', 's2-06', 's2_06', 'home_node_id'))
    families = [[f['failure_family'] for f in c['raw_failure_intents']]
                for c in fixture['cases']]
    assert sum(set(row) <= {'artifact-integrity', 'semantic-contract-gap'}
               for row in families) == 14
    assert sum(row.count('task-implementation-failure') for row in families) == 1
    assert sum(row.count('expected-red') for row in families) == 1
    assert sum(row.count('test-harness-failure') for row in families) == 1
    preparer = '.agents/skills/maintain-knowledge-base/scripts/prepare_publication_request.py'
    assert all(preparer in baseline.validation_snapshot(ROOT, skill)['files']
               for skill in ('quick-dev', 'vdd'))


# ADR-0041, owner-approved 2026-10-31: native publication-only readmission.
@pytest.fixture(scope='module')
def native_refresh_pair(tmp_path_factory):
    from scripts.toolchain.knowledge_query.tests.test_planning_query import _prepare_published_main_fixture
    import publish_knowledge_catalog as publication
    root = _prepare_published_main_fixture(tmp_path_factory.mktemp('baseline-publication-base'), current_controls=True)
    tooling = small_root(tmp_path_factory.mktemp('tiny-baseline-tooling'))
    for source in tooling.rglob('*'):
        if source.is_file():
            target = root / source.relative_to(tooling)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    policy = baseline.read_json(root / baseline.POLICY)
    policy['shared_roots'].append('knowledge/projections')
    (root / baseline.POLICY).write_text(json.dumps(policy), encoding='utf-8')
    # Native validation code is actual source, not a replacement verifier.
    for relative in publication.CONTROL_PATHS:
        assert (root / relative).read_bytes() == (ROOT / relative).read_bytes()
    seed_main = subprocess.check_output(['git', 'rev-parse', 'refs/heads/main'], cwd=root, text=True).strip()
    seed_publication = baseline.read_json(root / 'knowledge/indexes/current.json')
    assert seed_publication['main_commit'] == seed_main
    _, seed_candidate = candidate_file(root, 'seed.json')
    seed = invoke(root, 'test', '--candidate', 'logs/seed.json', '--out', 'logs/seed',
                  '--bootstrap', '--defer-admission')
    assert seed.returncode == 0, seed.stdout + seed.stderr
    admitted = invoke(root, 'admit', '--measurement', 'logs/seed/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    before = baseline.current(root)
    for name in baseline.SKILLS:
        record = baseline.record(root, before['platforms'][baseline.platform_key()][name])
        assert record['bootstrap'] is True and record['predecessor'] is None
        assert record['derived_publication']['pointer'] == seed_publication
        baseline._verify_admission_proofs(root, record)
    agents = root / 'AGENTS.md'
    agents.write_bytes(agents.read_bytes() + b'\nRead-only fixture source refresh.\n')
    _refresh_fixture_commit(root, ['AGENTS.md'])
    refresh_main = subprocess.check_output(['git', 'rev-parse', 'refs/heads/main'], cwd=root, text=True).strip()
    assert subprocess.check_output(['git', 'rev-parse', refresh_main + '^'], cwd=root, text=True).strip() == seed_main
    changed = subprocess.check_output(['git', 'diff-tree', '--no-commit-id', '--name-only', '-r', refresh_main],
                                     cwd=root, text=True).splitlines()
    assert changed == ['AGENTS.md']
    # Seed and successor differ only in derived publication, never execution inputs.
    assert baseline.candidate(root, list(baseline.SKILLS)) == seed_candidate
    for relative in publication.CONTROL_PATHS:
        assert (root / relative).read_bytes() == (ROOT / relative).read_bytes()
    refreshed = _native_fixture_publish(root, 'refresh')
    current_publication = baseline.read_json(root / 'knowledge/indexes/current.json')
    assert refreshed['main_commit'] == current_publication['main_commit'] == refresh_main
    assert refreshed['generation_id'] == current_publication['generation_id'] != seed_publication['generation_id']
    assert baseline.current(root) == before
    successor = baseline.candidate(root, list(baseline.SKILLS))
    assert {key: successor[key] for key in ('policy_sha256', 'runner_sha256', 'tool_versions')} == {
        key: seed_candidate[key] for key in ('policy_sha256', 'runner_sha256', 'tool_versions')}
    for name in baseline.SKILLS:
        assert successor['skills'][name]['suite'] == seed_candidate['skills'][name]['suite']
        previous = baseline.record(root, before['platforms'][baseline.platform_key()][name])
        assert previous['derived_publication']['pointer'] == seed_publication
        baseline._verify_admission_proofs(root, previous)
    return root


def _refresh_fixture_commit(root, paths):
    subprocess.run(['git', 'add', '--', *paths], cwd=root, check=True, capture_output=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'Fixture publication source update'], cwd=root, check=True, capture_output=True)


def _native_fixture_publish(root, name):
    import publish_knowledge_catalog as publication
    relative = 'logs/knowledge-context/publication-requests/' + name + '.json'
    command = [sys.executable, '-B', str(ROOT / '.agents/skills/maintain-knowledge-base/scripts/prepare_publication_request.py'),
        '--repository-root', str(root), '--request-id', 'fixture-' + name, '--trigger', 'operator-requested',
        '--target-plan', 'execution-plans/2026-07-26-knowledge-locator-workflow-integration',
        '--output', relative, '--ack-maintainer']
    subprocess.run(command, check=True, capture_output=True, timeout=20)
    result = publication.run(root, publish=True, repeat=1, publication_request=Path(relative))
    assert result['status'] == 'published', result
    main = subprocess.check_output(['git', 'rev-parse', 'refs/heads/main'], cwd=root, text=True).strip()
    request = baseline.read_json(root / relative)
    pointer = baseline.read_json(root / 'knowledge/indexes/current.json')
    manifest_path = root / 'knowledge/indexes/generations' / pointer['generation_id'] / 'manifest.json'
    manifest = baseline.read_json(manifest_path)
    assert result['main_commit'] == request['main_commit'] == pointer['main_commit'] == manifest['main_commit'] == main
    assert result['generation_id'] == pointer['generation_id'] == manifest['generation_id']
    assert result['generation_sha256'] == pointer['generation_sha256'] == 'sha256:' + baseline.digest(manifest_path.read_bytes())
    assert manifest['publication_request'] == publication._load_publication_request(
        root, Path(relative), expected_main=main).summary
    assert result['evaluation']['failed'] == result['evaluation']['protocol_failed'] == 0
    return result


def _refresh_copy(base, path):
    from scripts.toolchain.knowledge_query.tests.test_planning_query import _copy_published_fixture
    return _copy_published_fixture(base, path)


def test_native_publication_refresh_requires_full_remeasurement_and_activates_both_skills(native_refresh_pair, tmp_path_factory):
    """Versioned contract succession: validated data refresh keeps core admission."""
    import knowledge_binding as binding
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('r') / 'refresh')
    before = baseline.current(root)
    _, enrolled = candidate_file(root)
    for name, skill in enrolled['skills'].items():
        old = baseline.record(root, before['platforms'][baseline.platform_key()][name])['candidate_skill']
        assert old['suite'] == skill['suite']
        assert old['fingerprint'] == skill['fingerprint']
    checked = invoke(root, 'check')
    assert checked.returncode == 0, checked.stdout + checked.stderr
    updated = binding.update(root)
    assert updated['status'] == 'bound' and updated['authorizes'] == []
    assert binding.status(root)['status'] == 'current'
    assert baseline.current(root) == before
    assert not (root / 'logs/refreshed').exists()
    bound = baseline.read_json(root / updated['record']['path'])
    assert bound['publication']['pointer']['generation_id'] == baseline.read_json(root / 'knowledge/indexes/current.json')['generation_id']
    for name in baseline.SKILLS:
        assert baseline.approved(root, name)['candidate_skill']['fingerprint'] == enrolled['skills'][name]['fingerprint']
    previous = baseline.record(root, before['platforms'][baseline.platform_key()]['vdd'])
    proof = root / previous['results'][0]['proof']
    proof.write_bytes(proof.read_bytes() + b'changed')
    refused = invoke(root, 'check')
    assert refused.returncode != 0 and 'proof-corrupt' in refused.stdout


@pytest.mark.parametrize('defect', ['code', 'test-bytes', 'unknown-derived', 'projection-permission',
    'corrupt-layer', 'corrupt-manifest', 'missing-request', 'corrupt-predecessor', 'missing-predecessor',
    'missing-predecessor-proof', 'corrupt-predecessor-proof'])
def test_native_publication_refresh_exception_refuses_unproved_or_mixed_change(native_refresh_pair, tmp_path_factory, defect):
    """Keep every corruption/control; enforce it at its actual owning boundary."""
    import knowledge_binding as binding
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('r') / 'negative')
    if defect == 'code': put(root, 'shared.py', 'VALUE = 2\n')
    elif defect == 'test-bytes':
        target = root / 'tests/test_feature.py'; target.write_bytes(target.read_bytes() + b'\n# no semantic growth\n')
    elif defect == 'unknown-derived': put(root, 'knowledge/projections/unrecognized.json', '{}')
    elif defect == 'projection-permission':
        target = root / 'knowledge/projections/consumer-projections.v1.json'; value = baseline.read_json(target)
        value['projections'][0]['eligible_module_ids'] = []; target.write_text(json.dumps(value), encoding='utf-8')
    elif defect == 'corrupt-layer':
        pointer = baseline.read_json(root / 'knowledge/indexes/current.json')
        target = root / 'knowledge/indexes/generations' / pointer['generation_id'] / 'layers/repository-knowledge-catalog.v2.json'
        target.write_bytes(target.read_bytes() + b' ')
    elif defect == 'corrupt-manifest':
        pointer = baseline.read_json(root / 'knowledge/indexes/current.json')
        target = root / 'knowledge/indexes/generations' / pointer['generation_id'] / 'manifest.json';target.write_bytes(target.read_bytes() + b' ')
    elif defect == 'missing-request':
        (root / 'logs/knowledge-context/publication-requests/refresh.json').unlink()
    elif defect == 'corrupt-predecessor':
        ref = baseline.current(root)['platforms'][baseline.platform_key()]['vdd']; target = root / ref['path'];target.write_bytes(target.read_bytes() + b' ')
    elif defect == 'missing-predecessor': (root / baseline.STORE / 'current.json').unlink()
    elif defect in {'missing-predecessor-proof', 'corrupt-predecessor-proof'}:
        ref = baseline.current(root)['platforms'][baseline.platform_key()]['vdd']
        proof = root / baseline.record(root, ref)['results'][0]['proof']
        if defect == 'missing-predecessor-proof': proof.unlink()
        else: proof.write_bytes(proof.read_bytes() + b'changed')
    before = (root / baseline.STORE / 'current.json').read_bytes() if (root / baseline.STORE / 'current.json').exists() else None
    checked = invoke(root, 'check')
    if defect in {'code', 'test-bytes', 'unknown-derived', 'projection-permission',
                  'corrupt-layer', 'corrupt-manifest', 'missing-request'}:
        assert checked.returncode == 0, checked.stdout + checked.stderr
        if defect == 'code':
            with pytest.raises(ValueError, match='COMPONENT_VALIDATION:runtime:'):
                baseline.require_runtime_component(root, 'vdd', baseline.approved(root, 'vdd'))
        elif defect == 'test-bytes':
            sealed = baseline.approved(root, 'vdd')['candidate_skill']['suite']['files']
            assert sealed != baseline.suite_files(root, baseline.policy(root)['skills']['vdd']['suites'])
        elif defect == 'projection-permission':
            assert binding.check(root)['status'] == 'blocked'
    if defect in {'corrupt-layer', 'corrupt-manifest', 'missing-request'}:
        assert checked.returncode == 0, checked.stdout + checked.stderr
        with pytest.raises(ValueError, match='unverified'):
            binding.update(root)
        assert not (root / binding.POINTER).exists()
    elif defect in {'missing-pointer', 'missing-predecessor-proof', 'corrupt-predecessor-proof'}:
        assert checked.returncode != 0 and 'SKILL_ADMISSION' in checked.stdout
    assert not (root / 'logs/must-not-run').exists()
    assert ((root / baseline.STORE / 'current.json').read_bytes() if before is not None else None) == before


@pytest.mark.parametrize('kind', ['policy', 'scope'])
def test_native_valid_publication_cannot_hide_policy_or_scope_change(native_refresh_pair, tmp_path_factory, kind):
    import knowledge_binding as binding
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('r') / 'semantic-change')
    binding.update(root)
    before = baseline.current(root)
    if kind == 'policy':
        target = root / 'knowledge/policies/consumer-policies.v2.json'; value = baseline.read_json(target)
        next(p for p in value['policies'] if p['consumer'] == 'vdd')['max_candidates'] = 19
        target.write_text(json.dumps(value, sort_keys=True), encoding='utf-8'); paths = ['knowledge/policies/consumer-policies.v2.json']
    else:
        relative = 'docs/adr/ADR-9998-fixture-scope.md'
        put(root, relative, '# ADR-9998 Fixture-only additional scope\n\nStatus: Accepted\n\nRead-only fixture scope.\n'); paths = [relative]
    _refresh_fixture_commit(root, paths)
    _native_fixture_publish(root, 'semantic-' + kind)
    assert invoke(root, 'check').returncode == 0
    with pytest.raises(ValueError, match='policy or source-selection'):
        binding.update(root)
    assert baseline.current(root) == before
    assert not (root / 'logs/semantic-denied').exists()


@pytest.mark.parametrize('defect', ['incomplete', 'other-publication', 'post-measure-code'])
def test_native_refresh_measurement_cannot_approve_other_or_partial_content(native_refresh_pair, tmp_path_factory, defect):
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('r') / 'measurement')
    candidate_file(root)
    measured = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/measured', '--defer-admission')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    pointer_before = baseline.current(root)
    target = root / 'logs/measured/measurement.json'; value = baseline.read_json(target)
    if defect == 'incomplete': value['units']['vdd'] = []
    elif defect == 'other-publication': value['derived_publications']['vdd']['pointer']['generation_id'] = '0' * 64
    else: put(root, 'shared.py', 'VALUE = 100\n')
    target.write_bytes(baseline.wire(value))
    refused = invoke(root, 'admit', '--measurement', 'logs/measured/measurement.json')
    assert refused.returncode != 0 and 'SKILL_ADMISSION' in refused.stdout
    assert baseline.current(root) == pointer_before


# ADR-0041 2026-11-08: current data-only binding owner, separate from the
# retained historical full-remeasurement assertions above.
def test_content_binding_changes_do_not_change_projection_contract():
    import knowledge_binding as binding
    first = {'schema_version': 'jimuyun.knowledge-consumer-projections.v1',
             'source_snapshot_id': 'sha256:' + '1' * 64,
             'catalog_sha256': 'sha256:' + '2' * 64,
             'policy_revision': 'fixture-v1', 'policy_sha256': 'sha256:' + '3' * 64,
             'projections': [{'consumer': 'vdd', 'eligible_module_ids': ['module-a']}]}
    second = deepcopy(first)
    second.update(source_snapshot_id='sha256:' + '4' * 64, catalog_sha256='sha256:' + '5' * 64)
    assert binding.digest(binding.wire(first)) != binding.digest(binding.wire(second))
    assert binding.projection_contract_digest(binding.wire(first)) == binding.projection_contract_digest(binding.wire(second))
    second['projections'][0]['eligible_module_ids'] = ['different-module']
    assert binding.projection_contract_digest(binding.wire(first)) != binding.projection_contract_digest(binding.wire(second))


@pytest.mark.parametrize('field', ['policy_revision', 'policy_sha256', 'projections'])
def test_projection_semantic_changes_remain_core_content(field):
    import knowledge_binding as binding
    value = {'schema_version': 'jimuyun.knowledge-consumer-projections.v1',
             'source_snapshot_id': 'sha256:' + '1' * 64, 'catalog_sha256': 'sha256:' + '2' * 64,
             'policy_revision': 'policy-v1', 'policy_sha256': 'sha256:' + '3' * 64, 'projections': []}
    changed = deepcopy(value)
    changed[field] = [{'consumer': 'vdd'}] if field == 'projections' else 'changed'
    assert binding.projection_contract_digest(binding.wire(value)) != binding.projection_contract_digest(binding.wire(changed))


def test_independent_binding_uses_native_publication_without_new_skill_admission(native_refresh_pair, tmp_path_factory):
    import knowledge_binding as binding
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('independent') / 'binding')
    original = (root / baseline.STORE / 'current.json').read_bytes()
    assert binding.status(root)['status'] == 'unbound'
    result = binding.update(root)
    assert result['status'] == 'bound' and result['authorizes'] == []
    assert binding.status(root)['status'] == 'current'
    assert (root / baseline.STORE / 'current.json').read_bytes() == original
    for name in baseline.SKILLS:
        assert baseline.approved(root, name)['candidate_skill']['fingerprint'] == baseline.fingerprint(root, name)


def test_independent_binding_refuses_corrupt_native_generation_without_replacing_pointer(native_refresh_pair, tmp_path_factory):
    import knowledge_binding as binding
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('independent-corrupt') / 'binding')
    binding.update(root)
    original = (root / binding.POINTER).read_bytes()
    pointer = baseline.read_json(root / 'knowledge/indexes/current.json')
    generation = root / 'knowledge/indexes/generations' / pointer['generation_id'] / 'manifest.json'
    generation.write_bytes(generation.read_bytes() + b'corrupt')
    with pytest.raises(ValueError, match='unverified'):
        binding.update(root)
    assert (root / binding.POINTER).read_bytes() == original


def _contract_migration_fixture(root):
    import test_contract_migrations as migration
    old_source = 'raise RuntimeError("archive must never execute")\ndef test_contract():\n    value = subject()\n    assert value is not None\n    assert value == 1\n'
    new_source = 'def test_contract():\n    value = subject()\n    assert value is not None\n    assert value == 2\n'
    source_path = 'tests/test_contract.py'
    key = source_path + '::test_contract'
    old = baseline.test_inventory_source(old_source, source_path)
    new = baseline.test_inventory_source(new_source, source_path)
    archive = migration.HISTORY + 'fixture/original.py.txt'
    authority_path = 'docs/adr/ADR-9999-test-succession.md'
    authority = '# ADR-9999\n\n- Status: Accepted\n\n### Explicit contract succession\nThe former content-specific result is superseded; non-null behavior remains mandatory.\n'
    entry = {'id': 'fixture-explicit-result-succession', 'skills': ['vdd'],
             'old': {'key': key, 'semantic_sha256': old[key]['semantic_sha256'], 'archive': archive},
             'new': {'key': key, 'semantic_sha256': new[key]['semantic_sha256']},
             'rationale': 'An explicit requirement changes the result from one to two.',
             'preserved_protections': ['A real non-null result is still required.'], 'assertion_map': []}
    witness = {'key': key, 'semantic_sha256': new[key]['semantic_sha256'],
               'assertions': [migration.digest(a.encode()) for a in new[key]['assertions']]}
    for index, assertion in enumerate(old[key]['assertions']):
        entry['assertion_map'].append({'old_assertion_sha256': migration.digest(assertion.encode()),
            'disposition': 'preserved' if index == 0 else 'superseded',
            'reason': 'Retain the non-null guard.' if index == 0 else 'Explicitly changed result contract.',
            'witnesses': [witness]})
    registry = {'schema': 'toolchain.test-contract-migrations.v1', 'version': 'fixture-v1', 'authorizes': [],
                'authority': {'path': authority_path, 'sha256': migration.digest(authority.encode()),
                              'section': '### Explicit contract succession'},
                'archives': [{'path': archive, 'source_path': source_path, 'sha256': migration.digest(old_source.encode())}],
                'entries': [entry]}
    for path, text in [(authority_path, authority), (archive, old_source),
                       (migration.REGISTRY, json.dumps(registry, sort_keys=True))]:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode('utf-8'))
    files = {name: migration.digest((root / name).read_bytes()) for name in [authority_path, archive, migration.REGISTRY]}
    proof = migration.build_proof(root, 'vdd', new, files, baseline.test_inventory_source)
    return old, new, files, proof


def test_explicit_contract_migration_binds_old_new_authority_and_each_assertion(tmp_path):
    old, new, files, proof = _contract_migration_fixture(tmp_path)
    original = deepcopy(old)
    with pytest.raises(ValueError, match='nonadditive'):
        baseline.check_increment(old, new)
    assert baseline.check_increment(old, new, migration_proof=proof, fingerprint_files=files, predecessor_files=_migration_origin_files(proof)) == ['tests/test_contract.py::test_contract']
    assert old == original
    assert proof['authorizes'] == []


@pytest.mark.parametrize('defect', ['registry-hash', 'authority', 'archive', 'missing-assertion', 'witness', 'predecessor'])
def test_contract_migration_refuses_unbound_incomplete_or_different_contract(tmp_path, defect):
    import test_contract_migrations as migration
    old, new, files, proof = _contract_migration_fixture(tmp_path)
    if defect == 'registry-hash': proof['registry_sha256'] = 'sha256:' + '0' * 64
    elif defect == 'authority': proof['authority_text'] = proof['authority_text'].replace('Accepted', 'Proposed')
    elif defect == 'archive':
        name = next(iter(proof['archive_texts'])); proof['archive_texts'][name] += '# drift\n'
    elif defect == 'missing-assertion':
        value = json.loads(proof['registry_text']); value['entries'][0]['assertion_map'].pop()
        proof['registry_text'] = json.dumps(value, sort_keys=True)
        proof['registry_sha256'] = migration.digest(proof['registry_text'].encode())
        files[migration.REGISTRY] = proof['registry_sha256']
    elif defect == 'witness': new['tests/test_contract.py::test_contract']['semantic_sha256'] = 'sha256:' + '1' * 64
    else: old['tests/test_contract.py::test_contract']['semantic_sha256'] = 'sha256:' + '2' * 64
    with pytest.raises(ValueError):
        baseline.check_increment(old, new, migration_proof=proof, fingerprint_files=files, predecessor_files=_migration_origin_files(proof))


def test_one_migrated_contract_cannot_remove_unrelated_behavior_guard(tmp_path):
    old, new, files, proof = _contract_migration_fixture(tmp_path)
    other = baseline.test_inventory_source('def test_guard():\n    result = subject()\n    assert result.safe\n', 'tests/test_other.py')
    old.update(other)
    with pytest.raises(ValueError, match='test_other'):
        baseline.check_increment(old, new, migration_proof=proof, fingerprint_files=files, predecessor_files=_migration_origin_files(proof))


def test_sealed_contract_migration_remains_historical_without_live_registry_rebinding(tmp_path):
    import test_contract_migrations as migration
    old, new, files, proof = _contract_migration_fixture(tmp_path)
    (tmp_path / migration.REGISTRY).write_text('corrupt live registry', encoding='utf-8')
    assert baseline.check_increment(old, new, migration_proof=proof, fingerprint_files=files, predecessor_files=_migration_origin_files(proof)) == ['tests/test_contract.py::test_contract']
    with pytest.raises(ValueError):
        migration.build_proof(tmp_path, 'vdd', new, files, baseline.test_inventory_source)


def test_candidate_channel_contains_explicit_task_binding_input(tmp_path):
    root = tmp_path / 'repo'
    scratch = root / 'logs/fixture'
    scratch.mkdir(parents=True)
    base = ['--requirements', str(scratch / 'input.md'), '--out-dir', str(scratch / 'plan')]
    assert baseline.fixture_command(root, scratch, 'vdd', base + ['--task-bindings', str(scratch / 'binding.json')])
    assert not baseline.fixture_command(root, scratch, 'vdd', base + ['--task-bindings', str(root / 'task-data/formal.json')])
    assert not baseline.fixture_command(root, scratch, 'vdd', base + ['--task-bindings=' + str(scratch / 'binding.json')])
    assert not baseline.fixture_command(root, scratch, 'vdd', base + ['--task-bindings', str(scratch / 'one.json'), '--task-bindings', str(scratch / 'two.json')])


def test_real_runner_contract_succession_keeps_complete_measurement_and_sealed_lineage(tmp_path):
    import test_contract_migrations as migration
    root = small_root(tmp_path / 'native-succession')
    source_path = 'tests/test_feature.py'
    test_file = root / source_path
    with test_file.open('a', encoding='utf-8') as stream:
        stream.write('\ndef test_value_contract():\n    from shared import VALUE\n    assert VALUE is not None\n    assert VALUE == 1\n')
    candidate_file(root, 'seed.json')
    measured = invoke(root, 'test', '--candidate', 'logs/seed.json', '--out', 'logs/seed', '--bootstrap', '--defer-admission')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    admitted = invoke(root, 'admit', '--measurement', 'logs/seed/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    before = baseline.current(root)
    original_raw = test_file.read_bytes()
    original_source = original_raw.decode('utf-8')
    old = baseline.test_inventory_source(original_source, source_path)
    test_file.write_bytes(original_source.replace('assert VALUE == 1', 'assert VALUE == 2').encode('utf-8'))
    put(root, 'shared.py', 'VALUE = 2\n')
    current = baseline.test_inventory_source(test_file.read_text(encoding='utf-8'), source_path)
    key = source_path + '::test_value_contract'
    authority_path = 'docs/adr/ADR-9997-native-test-succession.md'
    authority = '# ADR-9997\n\n- Status: Accepted\n\n### Explicit value contract\nChange the value to two and retain non-null behavior.\n'
    archive = migration.HISTORY + 'native/original.py.txt'
    put(root, authority_path, authority)
    archive_file = root / archive
    archive_file.parent.mkdir(parents=True, exist_ok=True)
    archive_file.write_bytes(original_raw)
    witnesses = [{'key': key, 'semantic_sha256': current[key]['semantic_sha256'],
                  'assertions': [migration.digest(a.encode()) for a in current[key]['assertions']]}]
    entry = {'id': 'native-value-contract-succession', 'skills': list(baseline.SKILLS),
        'old': {'key': key, 'semantic_sha256': old[key]['semantic_sha256'], 'archive': archive},
        'new': {'key': key, 'semantic_sha256': current[key]['semantic_sha256']},
        'rationale': 'Explicitly changed value with the non-null guard preserved.',
        'preserved_protections': ['All original fixture guards still execute; non-null behavior remains.'],
        'assertion_map': [{'old_assertion_sha256': migration.digest(a.encode()),
            'disposition': 'preserved' if index == 0 else 'superseded',
            'reason': 'Retain non-null behavior; apply the approved new value.', 'witnesses': witnesses}
            for index,a in enumerate(old[key]['assertions'])]}
    registry = {'schema': 'toolchain.test-contract-migrations.v1', 'version': 'native-v1', 'authorizes': [],
        'authority': {'path': authority_path, 'sha256': migration.digest((root / authority_path).read_bytes()), 'section': '### Explicit value contract'},
        'archives': [{'path': archive, 'source_path': source_path, 'sha256': migration.digest(original_raw)}],
        'entries': [entry]}
    put(root, migration.REGISTRY, json.dumps(registry))
    policy = baseline.policy(root)
    policy['shared_roots'] += [migration.REGISTRY, migration.HISTORY.rstrip('/'), authority_path]
    (root / baseline.POLICY).write_text(json.dumps(policy), encoding='utf-8')
    for directory in baseline.SKILLS.values():
        put(root, directory + '/SKILL.md', '# Updated core with migrated behavior protection\n')
    _, candidate = candidate_file(root, 'successor.json')
    assert all(v['suite']['contract_migrations']['entry_ids'] == [entry['id']] for v in candidate['skills'].values())
    measured = invoke(root, 'test', '--candidate', 'logs/successor.json', '--out', 'logs/successor', '--defer-admission')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    assert baseline.current(root) == before
    measurement = baseline.read_json(root / 'logs/successor/measurement.json')
    assert set(measurement['units']) == set(baseline.SKILLS)
    assert all(len(v) == len(candidate['skills'][name]['suite']['targets']) for name,v in measurement['units'].items())
    accepted = invoke(root, 'admit', '--measurement', 'logs/successor/measurement.json')
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    pointer = baseline.current(root)
    for name in baseline.SKILLS:
        record = baseline.approved(root, name)
        assert record['predecessor'] == before['platforms'][baseline.platform_key()][name]
        assert key in record['incremental_tests']
        assert record['candidate_skill']['suite']['contract_migrations']['entry_ids'] == [entry['id']]
    (root / migration.REGISTRY).write_text('corrupt live registry', encoding='utf-8')
    for name in baseline.SKILLS:
        reference = pointer['platforms'][baseline.platform_key()][name]
        baseline.lineage(root, name, pointer, reference, baseline.record(root, reference))
    assert invoke(root, 'check').returncode == 0
    with pytest.raises(json.JSONDecodeError):
        baseline.candidate(root, list(baseline.SKILLS))
    assert baseline.current(root) == pointer


def test_contract_migration_source_data_is_versionable_and_admission_stays_private():
    import test_contract_migrations as migration
    registry = json.loads((ROOT / migration.REGISTRY).read_text(encoding='utf-8'))
    for name in [migration.REGISTRY, *(row['path'] for row in registry['archives'])]:
        result = subprocess.run(['git', 'check-ignore', '--no-index', name], cwd=ROOT, capture_output=True)
        assert result.returncode == 1, name
    private = subprocess.run(['git', 'check-ignore', '--no-index', baseline.STORE + '/current.json'], cwd=ROOT, capture_output=True)
    assert private.returncode == 0


def _migration_origin_files(proof):
    registry = json.loads(proof['registry_text'])
    return {row['source_path']: row['sha256'] for row in registry['archives']}


def test_contract_migration_requires_exact_native_predecessor_module_bytes(tmp_path):
    old, new, files, proof = _contract_migration_fixture(tmp_path)
    originals = _migration_origin_files(proof)
    originals['tests/test_contract.py'] = '0' * 64
    with pytest.raises(ValueError, match='predecessor-source-mismatch'):
        baseline.check_increment(old, new, migration_proof=proof, fingerprint_files=files, predecessor_files=originals)

@pytest.mark.parametrize('receiver,expected', [
    ('pytest', 1), ("__import__('pytest')", 1),
    ("__import__('other')", 0), ('__import__(module_name)', 0),
    ("__import__('pytest', globals())", 0),
])
def test_inventory_recognizes_only_explicit_pytest_raises_forms(receiver, expected):
    source = ('def test_guard():\n    with ' + receiver
              + '.raises(ValueError, match="unsafe"):\n        subject()\n')
    cases = baseline.test_inventory_source(source, 'tests/test_guard.py')
    assert len(cases['tests/test_guard.py::test_guard']['assertions']) == expected


def test_contract_migration_refuses_unrecognized_original_behavior(tmp_path):
    import test_contract_migrations as migration
    old, new, files, proof = _contract_migration_fixture(tmp_path)
    registry = json.loads(proof['registry_text'])
    entry = registry['entries'][0]
    archive = entry['old']['archive']
    source = 'def test_contract():\n    check_safety(subject())\n'
    inventory = baseline.test_inventory_source(source, 'tests/test_contract.py')
    key = entry['old']['key']
    assert inventory[key]['assertions'] == []
    entry['old']['semantic_sha256'] = inventory[key]['semantic_sha256']
    entry['assertion_map'] = []
    registry['archives'][0]['sha256'] = migration.digest(source.encode())
    proof['archive_texts'][archive] = source
    files[archive] = registry['archives'][0]['sha256']
    proof['registry_text'] = json.dumps(registry, sort_keys=True)
    proof['registry_sha256'] = migration.digest(proof['registry_text'].encode())
    files[migration.REGISTRY] = proof['registry_sha256']
    with pytest.raises(ValueError, match='original behavior assertions not recognized'):
        migration.validate_proof(proof, new, files, baseline.test_inventory_source)


def test_successful_scratch_cleanup_handles_long_owned_tree_and_preserves_boundaries(tmp_path):
    root, out, scratch, payload, report = _successful_scratch_fixture(tmp_path)
    outside = tmp_path / "outside-control.txt"
    outside.write_bytes(b"outside data must remain")
    leaf = scratch
    while len(str(leaf)) < 310:
        leaf /= "bounded-component"
    physical = baseline._cleanup_io_path(leaf)
    physical.mkdir(parents=True)
    (physical / "proof.bin").write_bytes(b"long owned fixture bytes")
    with pytest.raises(ValueError, match="scratch-cleanup-boundary"):
        baseline._remove_successful_scratch(root, tmp_path / "outside", "quick-dev", 0)
    assert (physical / "proof.bin").read_bytes() == b"long owned fixture bytes"
    baseline._remove_successful_scratch(root, out, "quick-dev", 0)
    assert not scratch.exists()
    assert outside.read_bytes() == b"outside data must remain"
    assert report.read_bytes() == b"raw report retained"


def test_native_atomic_record_accepts_long_valid_filename_and_keeps_existing_record_guard(tmp_path):
    padding = max(16, min(180, 250 - len(str(tmp_path)) - 1 - len("state-.json")))
    destination = tmp_path / ("state-" + "x" * padding + ".json")
    before = {"value": 1, "text": "Unicode fixture \u2603"}
    baseline.atomic(destination, before)
    assert destination.read_bytes() == baseline.wire(before) + b"\n"
    with pytest.raises(ValueError, match="record-already-exists"):
        baseline.atomic(destination, {"value": "unapproved replacement"})
    assert destination.read_bytes() == baseline.wire(before) + b"\n"
    after = {"value": 2}
    baseline.atomic(destination, after, replace=True)
    assert destination.read_bytes() == baseline.wire(after) + b"\n"
    assert list(tmp_path.iterdir()) == [destination]


def test_native_atomic_record_does_not_delete_an_unowned_staging_collision(tmp_path, monkeypatch):
    destination = tmp_path / "record.json"
    actual_open = Path.open
    attempted = []
    def collide(path, mode="r", *args, **kwargs):
        if mode == "xb":
            with actual_open(path, "wb") as stream:
                stream.write(b"another private staging owner")
            attempted.append(path)
        return actual_open(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", collide)
    with pytest.raises(FileExistsError):
        baseline.atomic(destination, {"value": "new"})
    assert len(attempted) == 1
    assert baseline._cleanup_local_path(attempted[0].parent) == tmp_path
    assert attempted[0].read_bytes() == b"another private staging owner"
    assert not destination.exists()


def test_existing_core_admission_and_unadmitted_fixture_refusal_remain_independent(native_refresh_pair, tmp_path_factory):
    root = _refresh_copy(native_refresh_pair, tmp_path_factory.mktemp('r') / 'admitted-control')
    before = baseline.current(root)
    approved = baseline.approved(root, 'vdd')
    assert approved['candidate_skill']['fingerprint']['sha256'] == baseline.fingerprint(root, 'vdd')['sha256']
    entry = root / 'scripts/vdd/compile_plan.py'
    env = dict(os.environ)
    env.pop(baseline.CHANNEL, None)
    env['PYTHONPATH'] = str(root / 'scripts') + os.pathsep + env.get('PYTHONPATH', '')
    ordinary = subprocess.run([sys.executable, *native_python_flags(), str(entry), '--requirements', str(root / 'AGENTS.md'),
        '--out-dir', str(root / 'execution-plans/ordinary-control')], cwd=root, env=env,
        capture_output=True, text=True, shell=False)
    assert ordinary.returncode == 0, ordinary.stdout + ordinary.stderr
    assert 'fixture-entry-admitted' in ordinary.stdout
    unadmitted = tmp_path_factory.mktemp('u')
    copied = unadmitted / 'scripts/vdd/compile_plan.py'
    copied.parent.mkdir(parents=True)
    copied.write_bytes(entry.read_bytes())
    assert copied.read_bytes() == entry.read_bytes()
    assert not (unadmitted / baseline.STORE / 'current.json').exists()
    refused = subprocess.run([sys.executable, *native_python_flags(), str(copied), '--requirements', str(root / 'AGENTS.md'),
        '--out-dir', str(unadmitted / 'execution-plans/formal-control')], cwd=unadmitted, env=env,
        capture_output=True, text=True, shell=False)
    assert refused.returncode != 0 and 'SKILL_ADMISSION' in refused.stdout + refused.stderr
    assert 'fixture-entry-admitted' not in refused.stdout
    assert not (unadmitted / 'execution-plans/formal-control').exists()
    assert baseline.current(root) == before


def test_native_admission_long_record_paths_preserve_proof_integrity_and_logical_references(tmp_path):
    # ADR-0041: genuine fixture measurement/admit/check, without shortening records.
    root = tmp_path / ("admission-" + "x" * max(12, 155 - len(str(tmp_path)) - 11))
    small_root(root)
    candidate_file(root)
    measured = invoke(root, 'test', '--candidate', 'logs/candidate.json', '--out', 'logs/seed',
                      '--bootstrap', '--defer-admission')
    assert measured.returncode == 0, measured.stdout + measured.stderr
    admitted = invoke(root, 'admit', '--measurement', 'logs/seed/measurement.json')
    assert admitted.returncode == 0, admitted.stdout + admitted.stderr
    pointer = baseline.current(root)
    assert invoke(root, 'check').returncode == 0
    for name in baseline.SKILLS:
        reference = pointer['platforms'][baseline.platform_key()][name]
        assert not reference['path'].startswith(('\\\\', '//'))
        assert ':' not in reference['path'] and '..' not in Path(reference['path']).parts
        value = baseline.approved(root, name)
        proof = baseline.path(root, value['results'][0]['proof'])
        assert len(str(proof)) > 300
        baseline._verify_admission_proofs(root, value)
    physical = baseline._cleanup_io_path(proof, force=True)
    physical.write_bytes(physical.read_bytes() + b'corrupt')
    refused = invoke(root, 'check')
    assert refused.returncode != 0 and 'regression-proof-corrupt' in refused.stdout
    assert baseline.current(root) == pointer
    with pytest.raises(ValueError, match='unsafe-path'):
        baseline.path(root, '../outside/admission.json')


def test_native_runner_preflight_rejects_unsupported_launcher_before_any_budget(tmp_path):
    # ADR-0041: keep strict ancestry; correct the launcher rather than exempt it.
    root = small_root(tmp_path / 'launcher-preflight')
    candidate_file(root)
    command = [sys.executable, '-X', 'dev', '-B', str(root / 'scripts/skill_baseline.py'),
               'test', '--candidate', 'logs/candidate.json', '--out', 'logs/unsupported',
               '--bootstrap', '--defer-admission']
    refused = subprocess.run(command, cwd=root, capture_output=True, text=True, shell=False)
    assert refused.returncode != 0 and 'unsupported-test-runner-invocation' in refused.stdout
    assert not (root / 'logs/unsupported').exists()
    assert not (root / 'logs/workflow-unit-budgets').exists()
    assert baseline.current(root) is None
    # Freeze and execute through the same real UTF-8 startup, including any
    # observational native cache prefix. Do not synthesize candidate xoptions.
    startup = [sys.executable, '-X', 'utf8', *native_python_flags(), str(root / 'scripts/skill_baseline.py')]
    enrolled = subprocess.run([*startup, 'candidate', '--out', 'logs/utf8-candidate.json'],
                              cwd=root, capture_output=True, text=True, shell=False)
    assert enrolled.returncode == 0, enrolled.stdout + enrolled.stderr
    accepted = subprocess.run([*startup, 'test', '--candidate', 'logs/utf8-candidate.json',
                               '--out', 'logs/supported', '--bootstrap', '--defer-admission'],
                              cwd=root, capture_output=True, text=True, shell=False)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    measurement = baseline.read_json(root / 'logs/supported/measurement.json')
    assert set(measurement['units']) == set(baseline.SKILLS)
    assert baseline.current(root) is None


def test_runner_preflight_refuses_unverifiable_os_identity(monkeypatch, tmp_path):
    def unavailable(*_): raise subprocess.SubprocessError('OS identity unavailable')
    monkeypatch.setattr(baseline, '_runner_ancestor', unavailable)
    with pytest.raises(ValueError, match='unsupported-test-runner-invocation'):
        baseline._test_runner_preflight(tmp_path)


@pytest.mark.parametrize('length', [248, 252, 255, 258, 259])
def test_successful_cleanup_handles_search_pattern_headroom_before_max_path(tmp_path, length):
    root, out, scratch, _, report = _successful_scratch_fixture(tmp_path)
    leaf = scratch
    while len(str(leaf)) < 225:
        leaf /= 'bounded'
    leaf /= 'x' * (length - len(str(leaf)) - 1)
    assert len(str(leaf)) == length
    physical = baseline._cleanup_io_path(leaf, force=True)
    physical.mkdir(parents=True)
    (physical / 'proof.bin').write_bytes(b'owned near-boundary bytes')
    baseline._remove_successful_scratch(root, out, 'quick-dev', 0)
    assert not scratch.exists()
    assert report.read_bytes() == b'raw report retained'


@pytest.mark.parametrize('kind', ['unsettled', 'two-failures'])
def test_long_native_budget_lookup_preserves_existing_cost_and_refuses_launch(tmp_path, kind):
    root = tmp_path / ('budget-' + 'x' * max(12, 155 - len(str(tmp_path)) - 8))
    small_root(root)
    key = '7' * 64  # Persisted unit key supplied by the trusted caller.
    ledger = root / 'logs/workflow-unit-budgets/skill-baseline' / (key + '.json')
    assert len(str(ledger)) > 260
    state = {'spent': 22.5, 'failures': 2 if kind == 'two-failures' else 0}
    if kind == 'unsettled':
        state['active_attempt'] = {'schema': 'toolchain.skill-unit-reservation.v1',
            'out': 'logs/original/quick-dev/0', 'nonce': 'a' * 48, 'reserved_seconds': 1777.5}
    baseline.atomic(ledger, state)
    physical = baseline._cleanup_io_path(ledger, force=True)
    before = physical.read_bytes()
    target = root / 'tests/must_not_run.py'
    target.write_text("from pathlib import Path\ndef test_must_not_run():\n    Path('executed.marker').write_text('unexpected')\n", encoding='utf8')
    reason = 'unsettled-regression-unit' if kind == 'unsettled' else 'repeated-unchanged-regression-failure'
    with pytest.raises(ValueError, match=reason):
        baseline.run_unit(root, 'tests/must_not_run.py', root / 'logs/forbidden-attempt', 'unused', key)
    assert physical.read_bytes() == before
    assert not (root / 'executed.marker').exists()
    assert not (root / baseline.STORE / 'current.json').exists()


def _compatibility_git_fixture(root):
    # Real owned Git data for this narrow content guard, not a forged publication.
    import publish_knowledge_catalog as publication
    root.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-c', 'gc.auto=0', '-c', 'core.autocrlf=false', *args], cwd=root, stderr=subprocess.PIPE).decode('utf8').strip()
    git('init', '-q', '-b', 'main', '--object-format=sha1')
    documents = {'docs/first.md': b'first committed source', 'docs/source-\u6e90.md': b'second committed source'}
    payloads = {name: b'{}' for name in publication.INPUT_PATHS}
    for relative, raw in [*documents.items(), *((path.as_posix(), payloads[name]) for name, path in publication.INPUT_PATHS.items()),
                          *((path.as_posix(), (ROOT / path).read_bytes()) for path in publication.CONTROL_PATHS)]:
        target = root / relative; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(raw)
    def commit():
        git('add', '--all')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Owned compatibility fixture')
        return git('rev-parse', 'HEAD')
    main = commit()
    snapshot = {'sources': [{'path': p, 'sha256': baseline.digest(raw)} for p, raw in documents.items()]}
    return publication, git, commit, main, snapshot, payloads


def test_native_main_compatibility_batch_rechecks_changed_committed_source(tmp_path):
    root = tmp_path / 'compatibility'
    publication, _, commit, main, snapshot, payloads = _compatibility_git_fixture(root)
    publication._require_generation_compatible_with_main(root, generation_main=main, current_main=main,
                                                        snapshot=snapshot, payloads=payloads)
    (root / 'docs/first.md').write_bytes(b'changed committed source')
    after = commit()
    with pytest.raises(ValueError, match='lkg_source_drift:docs/first.md'):
        publication._require_generation_compatible_with_main(root, generation_main=main, current_main=after,
                                                            snapshot=snapshot, payloads=payloads)


@pytest.mark.parametrize('kind', ['input', 'working-control', 'non-blob'])
def test_native_main_compatibility_batch_retains_input_control_and_type_guards(tmp_path, kind):
    root = tmp_path / 'compatibility'
    publication, _, commit, main, snapshot, payloads = _compatibility_git_fixture(root)
    current = main
    if kind == 'input':
        (root / publication.INPUT_PATHS['policy']).write_bytes(b'{"changed":true}')
        current = commit(); expected = 'lkg_input_drift'
    elif kind == 'working-control':
        control = root / publication.CONTROL_PATHS[0]
        control.write_bytes(control.read_bytes() + b'\n# Changed owned fixture control.\n')
        expected = 'dirty_or_stale_publication_control'
    else:
        snapshot['sources'] = [{'path': 'docs', 'sha256': '0' * 64}]
        expected = 'main_input_unavailable:docs'
    with pytest.raises(ValueError, match=expected):
        publication._require_generation_compatible_with_main(root, generation_main=main, current_main=current,
                                                            snapshot=snapshot, payloads=payloads)


def test_native_main_compatibility_batch_does_not_cache_prior_git_object_success(tmp_path):
    root = tmp_path / 'compatibility'
    publication, git, _, main, snapshot, payloads = _compatibility_git_fixture(root)
    publication._require_generation_compatible_with_main(root, generation_main=main, current_main=main,
                                                        snapshot=snapshot, payloads=payloads)
    oid = git('rev-parse', main + ':docs/first.md')
    source = root / '.git/objects' / oid[:2] / oid[2:]
    retained = root / 'retained-source-blob'
    assert source.resolve().is_relative_to(root.resolve()) and not retained.exists()
    source.rename(retained)
    with pytest.raises(ValueError, match='main_input_unavailable:docs/first.md'):
        publication._require_generation_compatible_with_main(root, generation_main=main, current_main=main,
                                                            snapshot=snapshot, payloads=payloads)
    assert retained.is_file()



def test_query_cli_batches_preserve_order_repetitions_raw_failures_and_bound(monkeypatch):
    """ADR-0044: concurrency changes transport timing, never query evidence."""
    import threading
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/python'))
    import evaluate_knowledge_queries as evaluation
    barrier = threading.Barrier(4, timeout=10)
    lock = threading.Lock()
    calls, active, peak, per_request = {}, 0, 0, {}
    requests = [{'request_id': str(i)} for i in range(9)]
    original = deepcopy(requests)

    def locator(root, request, catalog, policies, projections):
        nonlocal active, peak
        key = int(request['request_id'])
        with lock:
            active += 1
            peak = max(peak, active)
            per_request[key] = per_request.get(key, 0) + 1
            assert per_request[key] == 1
            ordinal = calls.get(key, 0)
            calls[key] = ordinal + 1
        try:
            if key < 4 and ordinal == 0:
                barrier.wait()
            return key, f'{key}:{ordinal}'.encode(), f'raw-error-{key}:{ordinal}'
        finally:
            with lock:
                active -= 1
                per_request[key] -= 1

    monkeypatch.setattr(evaluation, '_run_locator', locator)
    actual = list(evaluation._ordered_locator_runs(Path('.'), requests, Path('c'), Path('p'), Path('x'), 3))
    assert actual == [[(i, f'{i}:{j}'.encode(), f'raw-error-{i}:{j}') for j in range(3)] for i in range(9)]
    assert calls == {i: 3 for i in range(9)}
    assert peak == 4 and active == 0 and all(value == 0 for value in per_request.values())
    assert requests == original


def test_query_cli_launch_error_propagates_after_join_without_scheduling_next_batch(monkeypatch):
    """ADR-0044: launch failures cannot become an empty successful result."""
    import threading
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/python'))
    import evaluate_knowledge_queries as evaluation
    barrier = threading.Barrier(4, timeout=10)
    lock = threading.Lock()
    active, seen = 0, set()

    def locator(root, request, *paths):
        nonlocal active
        key = request['request_id']
        with lock:
            active += 1
            seen.add(key)
        try:
            barrier.wait()
            if key == '0':
                raise OSError('native launch unavailable')
            return 0, b'raw', ''
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(evaluation, '_run_locator', locator)
    requests = [{'request_id': str(i)} for i in range(12)]
    with pytest.raises(OSError, match='native launch unavailable'):
        list(evaluation._ordered_locator_runs(Path('.'), requests, Path('c'), Path('p'), Path('x'), 1))
    assert seen == {'0', '1', '2', '3'} and active == 0


def test_query_cli_early_consumer_close_joins_only_current_bounded_batch(monkeypatch):
    """ADR-0044: an interrupted evaluator leaves no queued later batches."""
    import threading
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/python'))
    import evaluate_knowledge_queries as evaluation
    lock = threading.Lock()
    seen = []

    def locator(root, request, *paths):
        with lock:
            seen.append(request['request_id'])
        return 0, b'raw', ''

    monkeypatch.setattr(evaluation, '_run_locator', locator)
    requests = [{'request_id': str(i)} for i in range(12)]
    runs = evaluation._ordered_locator_runs(Path('.'), requests, Path('c'), Path('p'), Path('x'), 2)
    assert next(runs) == [(0, b'raw', ''), (0, b'raw', '')]
    runs.close()
    assert sorted(seen) == sorted(['0', '1', '2', '3'] * 2)


def test_windows_ancestry_uses_one_os_snapshot_and_refreshes_between_checks(tmp_path, monkeypatch):
    # The exact runtime image, argv, ancestor, venv and root checks still run.
    monkeypatch.setattr(baseline, 'platform', SimpleNamespace(system=lambda: 'Windows'))
    current, parent = os.getpid(), os.getpid() + 2000000
    image = str(Path(sys.executable).resolve())
    monkeypatch.setattr(baseline, '_interpreter_image', lambda: Path(image))
    entry = str(tmp_path / 'scripts/skill_baseline.py')
    snapshots = []
    current_row = {'ProcessId': current, 'ParentProcessId': parent,
                   'ExecutablePath': image, 'CommandLine': subprocess.list2cmdline([image, '-B', 'child.py'])}
    parent_row = {'ProcessId': parent, 'ParentProcessId': 0,
                  'ExecutablePath': image, 'CommandLine': subprocess.list2cmdline([image, '-u', '-B', entry, 'test'])}
    def snapshot():
        snapshots.append(True)
        return {current: dict(current_row), parent: dict(parent_row)}
    monkeypatch.setattr(baseline, '_windows_process_snapshot', snapshot)
    assert baseline._runner_ancestor(tmp_path, parent)
    assert snapshots == [True]
    assert baseline._process_query.get() is None
    parent_row['CommandLine'] = subprocess.list2cmdline([image, '-B', 'different.py', 'test'])
    assert not baseline._runner_ancestor(tmp_path, parent)
    assert snapshots == [True, True]
    assert baseline._process_query.get() is None


def test_windows_missing_snapshot_identity_fails_closed_and_clears_context(tmp_path, monkeypatch):
    monkeypatch.setattr(baseline, 'platform', SimpleNamespace(system=lambda: 'Windows'))
    monkeypatch.setattr(baseline, '_windows_process_snapshot', lambda: {})
    with pytest.raises(ValueError, match='absent'):
        baseline._runner_ancestor(tmp_path, os.getpid())
    assert baseline._process_query.get() is None


@pytest.mark.parametrize('values', [None, {}, [{'ProcessId': True}],
    [{'ProcessId': 123}, {'ProcessId': 123}]])
def test_windows_process_snapshot_rejects_malformed_or_duplicate_os_identity(monkeypatch, values):
    observed = []
    def run(argv, **kwargs):
        observed.append((argv, kwargs))
        return SimpleNamespace(stdout=json.dumps(values))
    monkeypatch.setattr(baseline.subprocess, 'run', run)
    with pytest.raises(ValueError, match='snapshot'):
        baseline._windows_process_snapshot()
    assert len(observed) == 1
    assert observed[0][1]['timeout'] == 10 and observed[0][1]['shell'] is False
    assert observed[0][1]['check'] is True


def test_failed_optional_fixture_channel_keeps_denial_and_redacts_diagnostic(tmp_path, monkeypatch, capsys):
    secret = 'never-echo-this-ticket-secret'
    monkeypatch.setenv(baseline.CHANNEL, '{' + secret)
    checked = []
    def refused(root, skill):
        checked.append((root, skill))
        raise ValueError('SKILL_ADMISSION:no-approved-baseline')
    monkeypatch.setattr(baseline, 'approved', refused)
    with pytest.raises(ValueError, match='no-approved-baseline'):
        baseline.require_admission(tmp_path, 'vdd', [])
    output = capsys.readouterr()
    assert output.out == '' and output.err == 'SKILL_ADMISSION_TEST_CHANNEL_REFUSED:channel-json\n'
    assert secret not in output.err and len(checked) == 1
    assert baseline._channel_rejection_code(ValueError('SKILL_ADMISSION:missing-input:' + secret)) == 'missing-input'
    assert baseline._channel_rejection_code(ValueError(secret)) == 'channel-error'


def test_valid_core_approval_survives_failed_optional_fixture_channel(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(baseline.CHANNEL, '{invalid-ticket')
    checked = []
    approval = object()
    runtime_checked = []
    monkeypatch.setattr(baseline, 'approved', lambda root, skill: checked.append((root, skill)) or approval)
    monkeypatch.setattr(baseline, 'require_runtime_component',
                        lambda root, skill, value: runtime_checked.append((root, skill, value)))
    assert baseline.require_admission(tmp_path, 'vdd', []) is None
    assert checked == [(tmp_path.resolve(), 'vdd')]
    assert runtime_checked == [(tmp_path.resolve(), 'vdd', approval)]
    output = capsys.readouterr()
    assert output.out == output.err == ''


def test_content_parse_cache_does_not_cache_live_dependency_files(tmp_path):
    main = tmp_path/'main.py'; main.write_text('import child\n')
    child = tmp_path/'child.py'; child.write_text('VALUE = 1\n')
    initial = {'main.py':baseline.digest(main.read_bytes())}
    first = baseline.dependency_closure(tmp_path, dict(initial))
    assert first['child.py'] == baseline.digest(child.read_bytes())
    child.write_text('import fresh_dependency\n')
    fresh = tmp_path/'fresh_dependency.py'; fresh.write_text('VALUE = 2\n')
    second = baseline.dependency_closure(tmp_path, dict(initial))
    assert second['child.py'] == baseline.digest(child.read_bytes())
    assert second['fresh_dependency.py'] == baseline.digest(fresh.read_bytes())
    fresh.unlink()
    third = baseline.dependency_closure(tmp_path, dict(initial))
    assert 'fresh_dependency.py' not in third


def test_content_parse_cache_rechecks_parent_initializer_text(tmp_path):
    package = tmp_path/'pkg'; package.mkdir()
    main = tmp_path/'main.py'; main.write_text('import pkg.module\n')
    (package/'module.py').write_text('VALUE = 1\n')
    initializer = package/'__init__.py'; initializer.write_text('from . import first\n')
    (package/'first.py').write_text('FIRST = True\n')
    (package/'second.py').write_text('SECOND = True\n')
    inputs = {'main.py':baseline.digest(main.read_bytes())}
    before = baseline.dependency_closure(tmp_path, dict(inputs))
    assert 'pkg/first.py' in before and 'pkg/second.py' not in before
    initializer.write_text('from . import second\n')
    after = baseline.dependency_closure(tmp_path, dict(inputs))
    assert after['pkg/__init__.py'] == baseline.digest(initializer.read_bytes())
    assert 'pkg/second.py' in after and 'pkg/first.py' not in after


def test_invalid_current_source_never_reuses_previous_content_parse(tmp_path):
    main = tmp_path/'main.py'; main.write_text('import child\n')
    child = tmp_path/'child.py'; child.write_text('VALUE = 1\n')
    assert 'child.py' in baseline.dependency_closure(tmp_path, {'main.py':baseline.digest(main.read_bytes())})
    main.write_text('from broken import (\n')
    for _ in range(2):
        with pytest.raises(SyntaxError):
            baseline.dependency_closure(tmp_path, {'main.py':baseline.digest(main.read_bytes())})
    main.write_text('import child\n');child.write_text('VALUE = 99\n')
    result = baseline.dependency_closure(tmp_path, {'main.py':baseline.digest(main.read_bytes())})
    assert result['child.py'] == baseline.digest(child.read_bytes())


def test_idle_listener_timeout_is_not_a_request_refusal(tmp_path, capsys):
    channel = baseline.TestChannel.__new__(baseline.TestChannel);channel.stopped = False
    channel.context = tmp_path / 'test-channel.json'
    class Listener:
        calls = 0
        def accept(self):
            self.calls += 1
            if self.calls == 1:raise TimeoutError('normal idle polling')
            channel.stopped = True
            raise OSError('normal close')
    channel.listener = Listener();channel.serve()
    assert channel.listener.calls == 2 and capsys.readouterr().err == ''
    assert not (tmp_path / 'broker-timing.jsonl').exists()


def test_accepted_request_os_failure_retains_only_numeric_reason(tmp_path, capsys):
    channel = baseline.TestChannel.__new__(baseline.TestChannel);channel.stopped = False
    channel.context = tmp_path / 'test-channel.json'
    class Connection:
        def __enter__(self):return self
        def __exit__(self, *args):pass
        def poll(self, seconds):
            assert seconds == 5
            raise PermissionError(13, 'private-path-and-ticket-must-not-leak')
    class Listener:
        calls = 0
        def accept(self):
            self.calls += 1
            if self.calls == 1:return Connection()
            channel.stopped = True
            raise OSError('normal close')
    channel.listener = Listener();channel.serve()
    output = capsys.readouterr()
    assert output.out == ''
    assert output.err == 'SKILL_ADMISSION_TEST_BROKER_REFUSED:channel-os-errno-13\n'
    assert 'private-path' not in output.err and 'ticket' not in output.err
    row = _broker_timing(channel)
    assert row['accepted'] is None and row['failure_stage'] == 'request-poll'
    assert row['send_status'] == 'not-attempted' and row['reason'] == 'channel-os-errno-13'


def test_resource_recovery_rejects_zero_exit_even_with_disk_label(stopped_recovery):
    root, candidate, successor, request, value, ledger, prior = stopped_recovery
    first = value['failures'][0]
    result_path = root / first['directory'] / 'exit.json'
    result = baseline.read_json(result_path)
    assert result['exit_code'] != 0 and result['timeout'] == 'insufficient-disk-during-unit'
    result['exit_code'] = 0
    result_path.write_bytes(baseline.wire(result))
    first['files']['exit.json'] = baseline.digest(result_path.read_bytes())
    request.write_bytes(baseline.wire(value))
    with pytest.raises(ValueError, match='resource-recovery-not-disk-interruption'):
        baseline.ResourceRecovery(root, successor, value['output'], request.relative_to(root).as_posix())
    assert ledger.read_bytes() == prior and not (root / value['output']).exists()


def test_inventory_pure_cache_binds_source_path_selection_and_copies_results():
    """ADR-0041: a parse cache cannot authorize stale or caller-mutated tests."""
    baseline._test_inventory_source_cached.cache_clear()
    source = 'def test_first(value):\n    assert value == 1\n\ndef test_second(value):\n    assert value == 2\n'
    first = baseline.test_inventory_source(source, 'tests/a.py', [['test_first']])
    again = baseline.test_inventory_source(source, 'tests/a.py', [['test_first']])
    assert first == again
    assert baseline._test_inventory_source_cached.cache_info().hits == 1
    key = 'tests/a.py::test_first'
    first[key]['body'].append('caller mutation')
    first[key]['assertions'].clear()
    assert baseline.test_inventory_source(source, 'tests/a.py', [['test_first']]) == again
    assert set(baseline.test_inventory_source(source, 'tests/a.py', [['test_second']])) == {'tests/a.py::test_second'}
    assert set(baseline.test_inventory_source(source, 'tests/b.py', [['test_first']])) == {'tests/b.py::test_first'}
    changed = baseline.test_inventory_source(source.replace('== 1', '== 3'), 'tests/a.py', [['test_first']])
    assert changed[key]['semantic_sha256'] != again[key]['semantic_sha256']


def test_inventory_cache_rereads_changed_file_without_trusting_metadata(tmp_path):
    """ADR-0041: unchanged size/mtime cannot reuse a filesystem trust decision."""
    baseline._test_inventory_source_cached.cache_clear()
    source = tmp_path / 'test_live.py'
    source.write_text('def test_live(value):\n    assert value == 1\n', encoding='utf8')
    metadata = source.stat()
    before = baseline.test_inventory(tmp_path, ['test_live.py'])
    source.write_text('def test_live(value):\n    assert value == 2\n', encoding='utf8')
    os.utime(source, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
    assert source.stat().st_size == metadata.st_size
    after = baseline.test_inventory(tmp_path, ['test_live.py'])
    assert after['test_live.py::test_live']['semantic_sha256'] != before['test_live.py::test_live']['semantic_sha256']


def test_distinct_selectors_share_only_exact_module_parse_and_keep_results_isolated():
    # ADR-0041: selection does not authorize a parse of another source or path.
    baseline._test_inventory_source_cached.cache_clear()
    source='def test_a(value):\n    assert value == 1\n\ndef test_b(value):\n    assert value == 2\n'
    first=baseline.test_inventory_source(source,'tests/shared.py',[['test_a']])
    second=baseline.test_inventory_source(source,'tests/shared.py',[['test_b']])
    assert set(first)=={'tests/shared.py::test_a'} and set(second)=={'tests/shared.py::test_b'}
    assert baseline._test_inventory_source_cached.cache_info().misses==1
    second['tests/shared.py::test_b']['assertions'].clear()
    all_cases=baseline.test_inventory_source(source,'tests/shared.py')
    assert all_cases['tests/shared.py::test_b']['assertions']
    assert baseline.test_inventory_source(source,'tests/shared.py',[['missing']])=={}
    assert baseline.test_inventory_source(source,'tests/shared.py',[[],['missing']])==all_cases
    changed=baseline.test_inventory_source(source.replace('== 2','== 3'),'tests/shared.py',[['test_b']])
    assert changed['tests/shared.py::test_b']['semantic_sha256']!=all_cases['tests/shared.py::test_b']['semantic_sha256']


@pytest.mark.parametrize('channel', [None, '{invalid-ticket'])
def test_valid_core_cannot_bypass_failed_independent_runtime_qualification(tmp_path, monkeypatch, capsys, channel):
    if channel is None:
        monkeypatch.delenv(baseline.CHANNEL, raising=False)
    else:
        monkeypatch.setenv(baseline.CHANNEL, channel)
    approval = object()
    checked = []
    runtime_checked = []
    refusal = ValueError('COMPONENT_VALIDATION:runtime:controlled-unqualified-component')
    monkeypatch.setattr(baseline, 'approved', lambda root, skill: checked.append((root, skill)) or approval)
    def unqualified(root, skill, value):
        runtime_checked.append((root, skill, value))
        raise refusal
    monkeypatch.setattr(baseline, 'require_runtime_component', unqualified)
    with pytest.raises(ValueError, match='^COMPONENT_VALIDATION:runtime:') as observed:
        baseline.require_admission(tmp_path, 'vdd', [])
    assert observed.value is refusal
    assert checked == [(tmp_path.resolve(), 'vdd')]
    assert runtime_checked == [(tmp_path.resolve(), 'vdd', approval)]
    output = capsys.readouterr()
    assert output.out == ''
    assert output.err == ('' if channel is None else 'SKILL_ADMISSION_TEST_CHANNEL_REFUSED:channel-json\n')


# ADR-0041: a literal local assertion wrapper is syntax, not an authorization bypass.
def test_literal_assertion_wrapper_preserves_predicate_and_legacy_semantic_identity():
    source = "def guarded(value, label):\n    if not value:\n        print('failure:' + label)\n    assert value, 'guard'\n\ndef test_original():\n    guarded(left == right, 'CONTROL')\n"
    observed = baseline.test_inventory_source(source, 'test_fixture.py')['test_fixture.py::test_original']
    assert observed['assertions'] == [ast.dump(ast.parse('left == right', mode='eval').body, include_attributes=False)]
    assert observed['semantic_sha256'] == '151b9ea596ea46e0c3e53fa4a81471f7ff2cb74f3f2fe79075f54723b8b899db'
    assert len(observed['body']) == 1 and 'guarded' in observed['body'][0]


@pytest.mark.parametrize('helper', [
    'def guarded(value, label):\n    return True\n',
    'def guarded(value, label):\n    assert different_value\n',
    'def guarded(value, *labels):\n    assert value\n',
    'def guarded(value, label):\n    if not value:\n        print(run_external())\n    assert value\n',
    '@decorator\ndef guarded(value, label):\n    assert value\n',
])
def test_unrecognized_assertion_wrapper_remains_unmappable(helper):
    observed = baseline.test_inventory_source(helper + '\ndef test_original():\n    guarded(left == right, "CONTROL")\n', 'test_fixture.py')
    assert observed['test_fixture.py::test_original']['assertions'] == []


@pytest.mark.parametrize('variant', ['argument', 'local', 'module'])
def test_shadowed_literal_assertion_wrapper_is_not_trusted(variant):
    source = "def guarded(value, label):\n    if not value:\n        print('failure:' + label)\n    assert value, 'guard'\n\ndef test_original():\n    guarded(left == right, 'CONTROL')\n"
    if variant == 'argument':
        source = source.replace('def test_original():', 'def test_original(guarded):')
    elif variant == 'local':
        source = source.replace('def test_original():', 'def test_original():\n    guarded = replacement')
    else:
        source += '\nguarded = replacement\n'
    assert baseline.test_inventory_source(source, 'test_fixture.py')['test_fixture.py::test_original']['assertions'] == []



def test_catalog_public_loaders_and_snapshot_ignore_private_component_copy(tmp_path, monkeypatch):
    """ADR-0041/ADR-0062: source-only delivery preserves public v1 views."""
    root = small_root(tmp_path)
    legacy = baseline.policy(root)
    component = {'schema': 'toolchain.runtime-component-policy.v1', 'authority': 'fixture',
                 'skills': {n: {'targets': ['tests/test_feature.py'], 'reviewed_paths': ['shared.py']}
                            for n in baseline.SKILLS}}
    put(root, baseline.COMPONENT_POLICY, json.dumps(component))
    legacy_contracts = {n: baseline._component_contract(root, n) for n in baseline.SKILLS}
    raw = deepcopy(legacy)
    raw['schema'] = baseline.catalog.POLICY_V2
    target = 'tests/test_feature.py'
    tid = baseline.catalog.target_id(target)
    consumers = []
    for name, row in raw['skills'].items():
        del row['suites']
        consumers.append({'consumer': name, 'obligation_id': baseline.catalog.obligation_id(tid, name),
                          'legacy_index': 0, 'legacy_key': name + ':0', 'component_index': 0,
                          'role': 'component', 'relationship': 'unknown',
                          'rationale': 'The existing required fixture remains necessary.'})
    metadata = deepcopy(component)
    for row in metadata['skills'].values():
        del row['targets']
    raw['catalog'] = {'schema': baseline.catalog.CATALOG_V1, 'components': metadata,
                      'targets': [{'target_id': tid, 'selector': target, 'contract_revision': 'fixture.v1',
                                   'actual_owner': 'unknown', 'required_by': list(baseline.SKILLS),
                                   'consumers': consumers}]}
    put(root, baseline.POLICY, json.dumps(raw))
    (root / baseline.COMPONENT_POLICY).unlink()
    assert baseline.component_policy(root) == component
    loaded = baseline.policy(root)
    assert {n: row['suites'] for n, row in loaded['skills'].items()} == {
        n: row['suites'] for n, row in legacy['skills'].items()}
    for name in baseline.SKILLS:
        assert baseline._component_contract(root, name) == legacy_contracts[name]
    before = {n: baseline.validation_snapshot(root, n) for n in baseline.SKILLS}
    put(root, baseline.COMPONENT_POLICY, 'invalid obsolete private copy')
    assert before == {n: baseline.validation_snapshot(root, n) for n in baseline.SKILLS}
    assert all(baseline.COMPONENT_POLICY not in value['files'] for value in before.values())
    raw['catalog']['targets'][0]['selector'] += '::test_missing_case'
    row = raw['catalog']['targets'][0]
    row['target_id'] = baseline.catalog.target_id(row['selector'])
    for consumer in row['consumers']:
        consumer['obligation_id'] = baseline.catalog.obligation_id(row['target_id'], consumer['consumer'])
    put(root, baseline.POLICY, json.dumps(raw))
    # Query diagnostics explicitly; a missing selector adds no global entry gate.
    assert baseline.policy(root)['skills']['vdd']['suites'] == [row['selector']]
    assert {d['code'] for d in baseline.catalog.diagnostics(raw, root)} == {'missing-selector'}


def test_catalog_public_policy_keeps_legacy_errors_and_rejects_future_versions(tmp_path):
    """ADR-0041: legacy public APIs never silently downgrade new formats."""
    root = small_root(tmp_path)
    original = baseline.policy(root)
    assert original == baseline.read_json(root / baseline.POLICY)
    with pytest.raises(ValueError, match='missing-or-external-path'):
        baseline._component_contract(root, 'vdd')
    for version in ('toolchain.skill-baseline-policy.v0', 'toolchain.skill-baseline-policy.v99'):
        raw = deepcopy(original)
        raw['schema'] = version
        put(root, baseline.POLICY, json.dumps(raw))
        with pytest.raises(ValueError, match='SKILL_ADMISSION:policy-shape'):
            baseline.policy(root)
        with pytest.raises(ValueError, match='SKILL_ADMISSION:policy-shape'):
            baseline.component_policy(root)



def test_catalog_review_script_and_package_imports_preserve_dependency_errors(tmp_path):
    """ADR-0041: both public Python import forms use the same catalog dependency."""
    root = small_root(tmp_path)
    commands = ['import scripts.skill_baseline as m; print(m.catalog.POLICY_V2)',
                'import sys; sys.path.insert(0, "scripts"); import skill_baseline as m; print(m.catalog.POLICY_V2)']
    for code in commands:
        done = subprocess.run([sys.executable, '-B', '-c', code], cwd=root,
                              capture_output=True, text=True, timeout=15)
        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == baseline.catalog.POLICY_V2
    module = root / 'scripts/skill_baseline_catalog.py'
    module.rename(module.with_suffix('.hidden'))
    missing = subprocess.run([sys.executable, '-B', '-c', commands[0]], cwd=root,
                             capture_output=True, text=True, timeout=15)
    assert missing.returncode != 0 and 'skill_baseline_catalog' in missing.stderr
    module.write_text('import controlled_missing_catalog_dependency\n', encoding='utf-8')
    nested = subprocess.run([sys.executable, '-B', '-c', commands[0]], cwd=root,
                            capture_output=True, text=True, timeout=15)
    assert nested.returncode != 0 and 'controlled_missing_catalog_dependency' in nested.stderr


@pytest.mark.skipif(os.name!='nt',reason='Win32 import resolution contract')
def test_review_case_insensitive_namespace_binds_actual_import_bytes(tmp_path,monkeypatch):
    # ADR-0041: per-call acceleration must preserve actual Win32 resolution.
    root=tmp_path/'repo';root.mkdir()
    put(root,'MixedHelper.PY','from Downstream import VALUE\n')
    put(root,'Downstream.py','VALUE = 1\n')
    put(root,'entry.py','import mixedhelper\nassert mixedhelper.VALUE == 1\n')
    env=dict(os.environ,PYTHONCASEOK='1',PYTHONDONTWRITEBYTECODE='1')
    actual=subprocess.run([sys.executable,'-B','entry.py'],cwd=root,env=env,capture_output=True,text=True)
    assert actual.returncode==0,actual.stdout+actual.stderr
    first=baseline.dependency_closure(root,baseline.files(root,['entry.py']))
    assert 'MixedHelper.PY' in first and 'mixedhelper.py' not in first
    assert 'Downstream.py' in first
    put(root,'Downstream.py','VALUE = 2\n')
    second=baseline.dependency_closure(root,baseline.files(root,['entry.py']))
    assert second['Downstream.py']!=first['Downstream.py']
    changed=subprocess.run([sys.executable,'-B','entry.py'],cwd=root,env=env,capture_output=True,text=True)
    assert changed.returncode!=0



def _broker_protocol_fixture(tmp_path, *, argv=None, poll=True, send_error=None, request_values=None):
    """ADR-0041: injected protocol fixture, never native owner evidence."""
    root = small_root(tmp_path / 'repo')
    _, enrolled = candidate_file(root)
    channel = baseline.TestChannel.__new__(baseline.TestChannel)
    channel.root, channel.scratch, channel.enrolled = root, root / 'logs', enrolled
    channel.context, channel.stopped = root / 'logs/test-channel.json', False
    sent = []
    request = {'root': str(root), 'entry': str(root / 'scripts/vdd/compile_plan.py'),
               'skill': 'vdd', 'fingerprint': enrolled['skills']['vdd']['fingerprint']['sha256'],
               'argv': ['--help'] if argv is None else argv,
               'private-client-field': 'private-ticket-must-not-leak'}
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def poll(self, seconds):
            assert seconds == 5
            return poll
        def recv_bytes(self, limit):
            assert limit == 65536
            value = request if request_values is None else request_values[channel.listener.calls - 1]
            return baseline.wire(request if value == "valid-request" else value)
        def send_bytes(self, raw):
            sent.append(json.loads(raw))
            if send_error is not None: raise send_error
    class Listener:
        calls = 0
        def accept(self):
            self.calls += 1
            if self.calls <= (1 if request_values is None else len(request_values)): return Connection()
            channel.stopped = True
            raise OSError('normal close')
    channel.listener = Listener()
    return channel, sent


def _broker_timing(channel):
    raw = (channel.context.parent / 'broker-timing.jsonl').read_text(encoding='utf-8')
    assert 'private-ticket' not in raw and 'private-path' not in raw
    row = json.loads(raw.splitlines()[-1])
    assert row['schema'] == 'toolchain.fixture-broker-timing.v2'
    assert row['request_started_monotonic'] > 0 and row['elapsed_seconds'] >= 0
    assert row['authorizes'] == []
    return row


@pytest.mark.parametrize('error', [PermissionError(13, 'private-path-and-ticket'),
                                   RuntimeError('private-path-and-ticket')])
def test_broker_timing_retains_validation_failure(tmp_path, monkeypatch, error):
    """ADR-0041: unknown decision and partial stages survive original errors."""
    channel, sent = _broker_protocol_fixture(tmp_path)
    def broken_validation(*args): raise error
    monkeypatch.setattr(baseline, 'validation_snapshot', broken_validation)
    if isinstance(error, RuntimeError):
        with pytest.raises(RuntimeError) as caught: channel.serve()
        assert caught.value is error
    else: channel.serve()
    row = _broker_timing(channel)
    assert row['accepted'] is None and row['send_status'] == 'not-attempted'
    assert row['failure_stage'] == 'live-validation-inputs'
    assert row['exception_type'] == type(error).__name__
    assert row['reason'] == ('channel-os-errno-13' if isinstance(error, OSError) else 'channel-error')
    assert [stage['stage'] for stage in row['stages']][-2:] == ['live-fingerprint', 'live-validation-inputs']
    assert sent == []


@pytest.mark.parametrize('accepted', [True, False])
def test_broker_timing_distinguishes_send_failure(tmp_path, accepted):
    """ADR-0041: a formed decision is not proof of client receipt."""
    channel, sent = _broker_protocol_fixture(tmp_path, argv=['--help'] if accepted else [],
                                            send_error=BrokenPipeError(32, 'private-path-and-ticket'))
    channel.serve()
    row = _broker_timing(channel)
    assert row['accepted'] is accepted and row['send_status'] == 'failed'
    assert row['failure_stage'] == 'send' and row['exception_type'] == 'BrokenPipeError'
    assert row['reason'] == ('channel-os-errno-32' if accepted else 'fixture-command')
    assert sent == [accepted]
    assert row['error_code'] == 'channel-os-errno-32'


@pytest.mark.parametrize('mode', ['allow', 'refuse', 'poll-timeout'])
def test_broker_timing_controls_preserve_v1_and_fresh_checks(tmp_path, monkeypatch, mode):
    """ADR-0041: additive v2 diagnostics preserve v1 bytes and live checks."""
    channel, sent = _broker_protocol_fixture(tmp_path, argv=[] if mode == 'refuse' else ['--help'],
                                            poll=mode != 'poll-timeout')
    prefix = b'{"schema":"toolchain.fixture-broker-timing.v1","accepted":true}\n'
    (channel.context.parent / 'broker-timing.jsonl').write_bytes(prefix)
    calls = []
    for name in ['fingerprint', 'validation_snapshot']:
        actual = getattr(baseline, name)
        def observed(*args, _name=name, _actual=actual):
            calls.append(_name)
            return _actual(*args)
        monkeypatch.setattr(baseline, name, observed)
    channel.serve()
    row = _broker_timing(channel)
    assert (channel.context.parent / 'broker-timing.jsonl').read_bytes().startswith(prefix)
    if mode == 'poll-timeout':
        assert row['accepted'] is None and row['send_status'] == 'not-attempted'
        assert row['failure_stage'] == 'request-poll' and calls == [] and sent == []
    else:
        assert row['accepted'] is (mode == 'allow') and row['send_status'] == 'completed'
        assert row['failure_stage'] == (None if mode == 'allow' else 'fixture-command')
        assert sent == [mode == 'allow']
        assert row['reason'] == (None if mode == 'allow' else 'fixture-command')
        assert calls == ['fingerprint', 'validation_snapshot']
        channel.stopped = False; channel.listener.calls = 0
        channel.serve()
        assert calls == ['fingerprint', 'validation_snapshot'] * 2


@pytest.mark.parametrize('original_error', [False, True])
def test_broker_timing_logger_failure_preserves_processing(tmp_path, monkeypatch, original_error):
    """ADR-0041: logger faults do not change decisions, errors, or sends."""
    channel, sent = _broker_protocol_fixture(tmp_path)
    actual = baseline._cleanup_io_path
    def broken_log(path, **kwargs):
        if Path(path).name == 'broker-timing.jsonl': raise RuntimeError('logger fault')
        return actual(path, **kwargs)
    monkeypatch.setattr(baseline, '_cleanup_io_path', broken_log)
    if original_error:
        error = RuntimeError('original validation error')
        def broken_validation(*args): raise error
        monkeypatch.setattr(baseline, 'validation_snapshot', broken_validation)
        with pytest.raises(RuntimeError) as caught: channel.serve()
        assert caught.value is error and sent == []
    else:
        channel.serve()
        assert sent == [True]


def test_broker_timing_real_authenticated_reply_window(tmp_path, monkeypatch):
    """ADR-0041: controlled slow-stage mechanism; not historical causation."""
    import threading
    import time
    from multiprocessing.connection import Client
    root = small_root(tmp_path / 'repo')
    _, enrolled = candidate_file(root)
    actual = baseline.validation_snapshot
    entered, released = threading.Event(), threading.Event()
    def controlled_validation(*args):
        entered.set()
        assert released.wait(8), 'bounded fault fixture release missing'
        return actual(*args)
    monkeypatch.setattr(baseline, 'validation_snapshot', controlled_validation)
    channel = baseline.TestChannel(root, root / 'logs', enrolled)
    with channel:
        with Client(channel.listener.address, authkey=channel.key) as connection:
            connection.send_bytes(baseline.wire({'root': str(root), 'entry': str(root / 'scripts/vdd/compile_plan.py'),
                'skill': 'vdd', 'fingerprint': enrolled['skills']['vdd']['fingerprint']['sha256'], 'argv': ['--help']}))
            began = time.monotonic()
            try:
                assert entered.wait(2)
                assert connection.poll(5) is False
                elapsed = time.monotonic() - began
                assert elapsed >= 5
            finally: released.set()
            # Drain the single original send to keep transport failure separate.
            assert connection.poll(3) and json.loads(connection.recv_bytes(1024)) is True
        deadline = time.monotonic() + 3
        while not (root / 'logs/broker-timing.jsonl').exists() and time.monotonic() < deadline:
            time.sleep(.01)
    row = _broker_timing(channel)
    assert row['accepted'] is True and row['send_status'] == 'completed'
    assert row['failure_stage'] is None
    assert next(s for s in row['stages'] if s['stage'] == 'live-validation-inputs')['elapsed_seconds'] >= 5
    assert row['request_started_monotonic'] <= began + elapsed
    assert baseline.current(root) is None and not (root / baseline.STORE).exists()



def _broker_timing_real_public_source_cache_interfaces(tmp_path, *, short_tmp_path):
    """ADR-0041: two exact original interfaces under a new native fixture owner.

    No original owner/bank/history, copied approval, ancestry mock or publication.
    The two source tests and direct helper retain their exact current bytes.
    """
    import skill_baseline_catalog as catalog
    import skill_baseline_evidence as evidence
    import tempfile
    temp_parent = Path(os.environ['SystemRoot']) / 'Temp' if os.name == 'nt' else Path(tempfile.gettempdir())
    root = small_root(Path(tempfile.mkdtemp(prefix='i', dir=temp_parent)))
    put(tmp_path, 'native-root.json', json.dumps({'root': str(root), 'authorizes': []}))
    for relative in ['.agents/skills/vdd-execution-plan',
                     '.agents/skills/quick-dev-tdd-adapter/tools',
                     'scripts/sc', 'scripts/quick_dev', 'scripts/vdd']:
        shutil.copytree(ROOT / relative, root / relative, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache', 'tests'))
    module = '.agents/skills/vdd-execution-plan/scripts/tests/test_public_source_cache_resume.py'
    helper = '.agents/skills/vdd-execution-plan/scripts/tests/test_ch456_compiler_closure.py'
    for relative in [module, helper]:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
        assert target.read_bytes() == (ROOT / relative).read_bytes()
    selectors = [module + '::test_public_resume_preserves_native_v1_and_source_checks',
                 module + '::test_public_changed_anchor_only_reextracts_that_anchor_and_git_only_reuses']
    policy = baseline.read_json(root / baseline.POLICY)
    policy['schema'] = catalog.POLICY_V2
    policy['skills'] = {'vdd': {key: value for key, value in policy['skills']['vdd'].items() if key != 'suites'}}
    rows = []
    for index, selector in enumerate(selectors):
        tid = catalog.target_id(selector)
        rows.append({'target_id': tid, 'selector': selector, 'contract_revision': 'isolated-i07-1',
            'actual_owner': 'vdd-public-interface-fixture', 'required_by': ['vdd'],
            'consumers': [{'consumer': 'vdd', 'obligation_id': catalog.obligation_id(tid, 'vdd'),
                'role': 'primary', 'relationship': 'required', 'rationale': 'Exact isolated I07 interface witness',
                'legacy_index': index, 'legacy_key': 'vdd:' + str(index)}],
            'dependency_contract': {'status': 'complete',
                'implementation': ['.agents/skills/vdd-execution-plan',
                    '.agents/skills/quick-dev-tdd-adapter/tools', 'scripts'],
                'fixtures': [helper], 'configuration': ['conftest.py'], 'data': [], 'dynamic_inputs': [],
                'namespace_roots': ['.agents/skills/vdd-execution-plan/scripts', 'scripts'], 'services': []},
            'environment_profile': {'status': 'complete', 'distributions': ['pytest', 'pluggy'], 'environment_keys': []},
            'isolation': {'state_completeness': 'complete', 'parallel_safe': False, 'scope': 'private-fixture'},
            'resource_keys': [], 'grouping_constraints': {'batch': 'unknown', 'order_independent': False,
                'state_contract': 'private-new-root-only'}})
    policy['catalog'] = {'schema': catalog.CATALOG_V1, 'targets': rows,
        'components': {'schema': catalog.COMPONENT_V1, 'authority': 'ADR-0041', 'skills': {}}}
    put(root, baseline.POLICY, json.dumps(policy))
    if short_tmp_path:
        # Retain the prior short fixture witness as its own explicit geometry.
        configuration = 'import pytest\n@pytest.fixture\ndef tmp_path(tmp_path_factory):\n    return tmp_path_factory.mktemp("p")\n'
    else:
        # Use original pytest node basenames, preserving the production03 geometry.
        configuration = _i07_capture_configuration()
    put(root, 'conftest.py', configuration)
    original_sources = {relative: baseline.digest((root / relative).read_bytes()) for relative in [module, helper]}
    enrolled = baseline.candidate(root, ['vdd'])
    candidate_path = root / 'logs/candidate.json'
    baseline.atomic(candidate_path, enrolled)
    assert set(enrolled['skills']) == {'vdd'}
    assert enrolled['skills']['vdd']['suite']['targets'] == selectors
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    env.pop(baseline.CHANNEL, None)
    argv = [sys.executable, '-u', '-B', str(root / 'scripts/skill_baseline.py'),
            'run', '--out', 'logs/n', '--skill', 'vdd', '--workers', '1', '--no-batch',
            *[arg for selector in selectors for arg in ['--target', selector]]]
    put(root, 'logs/native-argv.json', json.dumps(argv))
    result = subprocess.run(argv, cwd=root, env=env, capture_output=True, encoding='utf-8',
                            errors='replace', timeout=180, shell=False)
    put(root, 'logs/native-stdout.log', result.stdout)
    put(root, 'logs/native-stderr.log', result.stderr)
    put(root, 'logs/native-exit.json', json.dumps({'exit_code': result.returncode}))
    assert result.returncode == 0, result.stdout + result.stderr
    observation = _verify_broker_public_source_cache_interfaces(root, selectors=selectors,
        enrolled=enrolled, original_sources=original_sources, short_tmp_path=short_tmp_path,
        configuration=configuration)
    put(root, 'logs/geometry-observation.json', json.dumps(observation))
    return root


def _verify_broker_public_source_cache_interfaces(root, *, selectors, enrolled, original_sources,
                                                short_tmp_path, configuration):
    """Read actual immutable native facts; zero execution, writes or authority."""
    import skill_baseline_evidence as evidence
    candidate_path = root / 'logs/candidate.json'
    state = baseline.read_json(root / 'logs/n/run.json')
    assert state['state'] == 'terminal' and state['process_owner']['state'] == 'cleanup-confirmed'
    assert len(state['attempts']) == 2 and all(c['evidence_state'] == 'passed' for c in state['claims'].values())
    observed = []
    banks = []
    for reference in state['attempts']:
        attempt = evidence.verify_attempt(baseline, root, reference)
        directory = (root / attempt['artifacts']['request.json']['path']).parent
        exit_record = baseline.read_json(directory / 'exit.json')
        assert exit_record['exit_code'] == 0 and exit_record['cleanup'] == 'confirmed'
        assert exit_record['reader_complete'] is True
        assert (directory / 'resources.json').is_file() and (directory / 'junit.xml').is_file()
        report = baseline.read_json(directory / 'case-report.json')
        observed.extend(report['selected'])
        assert len(report['selected']) == 1 and len(report['events']) == 3
        assert {event['phase'] for event in report['events']} == {'setup', 'call', 'teardown'}
        assert all(event['outcome'] == 'passed' for event in report['events'])
        assert (directory / 'argv.json').is_file() and (directory / 'budget-end.json').is_file()
        banks.extend(attempt['budget_keys'].values())
    assert sorted(observed) == sorted(selectors) and len(set(banks)) == 2
    timing_paths = list((root / 'logs/n/channels').rglob('broker-timing.jsonl'))
    timing = [json.loads(line) for path in timing_paths for line in path.read_text(encoding='utf-8').splitlines()]
    assert len(timing_paths) == 2 and len(timing) >= 10
    assert all(row['schema'] == 'toolchain.fixture-broker-timing.v2' and row['accepted'] is True
               and row['send_status'] == 'completed' and row['failure_stage'] is None
               and row['authorizes'] == [] for row in timing)
    assert original_sources == {relative: baseline.digest((root / relative).read_bytes()) for relative in original_sources}
    assert baseline.read_json(candidate_path) == enrolled
    assert baseline.current(root) is None and not (root / baseline.STORE).exists()
    assert (root / 'conftest.py').read_text(encoding='utf-8') == configuration
    if not short_tmp_path:
        geometry = []
        for reference in state['attempts']:
            attempt = evidence.verify_attempt(baseline, root, reference)
            for group in attempt['groups'].values():
                contract = group['input_contract']
                assert 'conftest.py' in json.dumps(contract)
                assert baseline.digest((root / 'conftest.py').read_bytes()) in json.dumps(contract)
            directory = (root / attempt['artifacts']['request.json']['path']).parent
            node = attempt['binding']['selectors'][0].split('::')[-1]
            snapshot = root / 'logs/public-evidence' / node
            manifest = _verify_i07_capture(root, attempt)
            audit = _audit_i07_nested_budget(root, manifest)
            rows = [row for row in manifest['files'] if row['kind'] == 'events']
            assert len(rows) >= 2
            observed_lengths = []
            for row in rows:
                logical = Path(row['logical_path'])
                assert row['utf16_units'] >= 263
                assert logical.parents[4].name.startswith('test_public_')
                observed_lengths.append(row['utf16_units'])
            geometry.append({'attempt': reference, 'events_utf16_units': observed_lengths,
                             'snapshot': str(snapshot.relative_to(root)), 'nested_budget_audit': audit,
                             'configuration_sha256': baseline.digest((root / 'conftest.py').read_bytes())})
        return {'rows': geometry, 'authorizes': []}

    return {'attempts': state['attempts'], 'authorizes': []}


def test_broker_timing_real_public_source_cache_interfaces(tmp_path):
    """ADR-0041: retain the previously passed short disposable fixture witness."""
    root = _broker_timing_real_public_source_cache_interfaces(tmp_path, short_tmp_path=True)
    assert baseline.read_json(root / 'logs/n/run.json')['terminal_reason'] == 'completed'


def test_budget_long_paths_real_public_source_cache_interfaces(tmp_path):
    """ADR-0041: both unchanged original nodes at the production03 path length."""
    root = _broker_timing_real_public_source_cache_interfaces(tmp_path, short_tmp_path=False)
    observed = baseline.read_json(root / 'logs/geometry-observation.json')
    assert len(observed['rows']) == 2
    assert all(length >= 263 for row in observed['rows'] for length in row['events_utf16_units'])


def _budget_witness_filesystem_path(path):
    # ADR-0041: fixture observation only; identities retain ordinary spelling.
    return Path('\\\\?\\' + str(path.resolve())) if os.name == 'nt' else path


@pytest.mark.parametrize('geometry', ['short', 'events', 'ledger'])
def test_budget_physical_io_lifecycle_preserves_logical_identity_and_cost(tmp_path, geometry):
    """ADR-0041: real standalone supervisor/child I/O and cumulative ledger reads."""
    import workflow_unit_budget as budget
    directory = tmp_path / 'budget'
    # Original03 had a 217-unit parent and a 263-unit event filename.
    minimum = 217 if geometry == 'events' else 270 if geometry == 'ledger' else 0
    while len(str(directory).encode('utf-16-le')) // 2 < minimum:
        directory /= 'budget-physical-io'
    physical = _budget_witness_filesystem_path(directory)
    ledger = physical / 'budget-ledger.json'
    worker = put(tmp_path, 'worker.py',
        'import json,os,sys,time\nfrom pathlib import Path\n'
        f'sys.path.insert(0,{str(ROOT / "scripts")!r})\n'
        'from workflow_unit_budget import EVENT_ENV,TOTAL_ENV,IDLE_ENV,unit,progress\n'
        f'observed=Path({str(tmp_path / "child-environment.jsonl")!r})\n'
        'with observed.open("a",encoding="utf-8") as stream:\n'
        '    stream.write(json.dumps({key:os.environ[key] for key in (EVENT_ENV,TOTAL_ENV,IDLE_ENV)})+"\\n")\n'
        'with unit({"witness":"budget-physical-io"},"real child work") as call:\n'
        '    progress(call,b"actual distinct subprocess output")\n'
        '    time.sleep(.03)\n')
    child_argv = [sys.executable, '-I', '-S', '-B', str(worker)]
    supervisor = put(tmp_path, 'supervisor.py',
        f'import sys\nsys.path.insert(0,{str(ROOT / "scripts")!r})\n'
        'from workflow_unit_budget import supervise\n'
        f'raise SystemExit(supervise({child_argv!r},cwd={str(tmp_path)!r},'
        f'directory={str(directory)!r}))\n')
    argv = [sys.executable, '-I', '-S', '-B', str(supervisor)]
    env = {key: value for key, value in os.environ.items()
           if key not in (budget.EVENT_ENV, budget.TOTAL_ENV, budget.IDLE_ENV)}
    put(tmp_path, 'argv.json', json.dumps(argv))
    observations = []
    for index in range(2):
        result = subprocess.run(argv, cwd=tmp_path, env=env, input=b'', capture_output=True,
                                timeout=15, shell=False)
        (tmp_path / f'stdout-{index}.bin').write_bytes(result.stdout)
        (tmp_path / f'stderr-{index}.bin').write_bytes(result.stderr)
        put(tmp_path, f'exit-{index}.json', json.dumps({'exit_code': result.returncode}))
        assert result.returncode == 0, result.stderr.decode('utf-8', errors='replace')
        current = ledger.read_bytes()
        (tmp_path / f'ledger-{index}.json').write_bytes(current)
        observations.append(json.loads(current)['spent'])
    assert set(observations[1]) == set(observations[0])
    key = budget.identity({'witness': 'budget-physical-io'})
    assert observations[1][key] > observations[0][key] > 0
    assert observations[1][budget.identity(child_argv)] > observations[0][budget.identity(child_argv)] > 0
    reports = [json.loads(path.read_text(encoding='utf-8')) for path in physical.glob('*.json')
               if path.name != 'budget-ledger.json']
    event_paths = list(physical.glob('*.events.jsonl'))
    assert len(reports) == len(event_paths) == 2
    assert all(report['exit_code'] == 0 and report['reason'] is None and report['authorizes'] == []
               and report['argv'] == child_argv and report['unit_seconds'] == 1800
               and report['idle_seconds'] == 600 for report in reports)
    assert not (physical / 'budget-ledger.tmp').exists()
    environment = [json.loads(line) for line in (tmp_path / 'child-environment.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(environment) == 2
    for path, values in zip(sorted(event_paths), sorted(environment, key=lambda row: row[budget.EVENT_ENV])):
        logical = directory.resolve() / path.name
        assert values == {budget.EVENT_ENV: str(logical), budget.TOTAL_ENV: '1800', budget.IDLE_ENV: '600'}
        assert not values[budget.EVENT_ENV].startswith('\\\\?\\')
        events = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        assert [row['event'] for row in events] == ['start', 'progress', 'end']
        assert events[0]['key'] == key and events[0]['label'] == 'real child work'
        assert events[0]['call'] == events[1]['call'] == events[2]['call']
        if geometry != 'short':
            assert len(str(logical).encode('utf-16-le')) // 2 >= 263
    if geometry == 'ledger':
        assert len(str(directory / 'budget-ledger.json').encode('utf-16-le')) // 2 > 260
    put(tmp_path, 'geometry.json', json.dumps({'geometry': geometry, 'directory': str(directory),
        'ledger_utf16_units': len(str(directory / 'budget-ledger.json').encode('utf-16-le')) // 2,
        'events_utf16_units': [len(str(directory / path.name).encode('utf-16-le')) // 2 for path in event_paths],
        'cumulative_spent': observations, 'authorizes': []}))


def test_budget_event_emitter_does_not_create_missing_owner(tmp_path):
    """ADR-0041: child append must propagate I/O failure, never create an owner."""
    import workflow_unit_budget as budget
    owner = tmp_path / 'missing-owner'
    path = owner / 'events.jsonl'
    source = (f'import sys\nsys.path.insert(0,{str(ROOT / "scripts")!r})\n'
              'from workflow_unit_budget import event\nevent("must-fail",call="fixture")\n')
    argv = [sys.executable, '-I', '-S', '-B', '-c', source]
    result = subprocess.run(argv, env=dict(os.environ, **{budget.EVENT_ENV: str(path)}),
                            input=b'', capture_output=True, timeout=5, shell=False)
    put(tmp_path, 'argv.json', json.dumps(argv))
    (tmp_path / 'stdout.bin').write_bytes(result.stdout)
    (tmp_path / 'stderr.bin').write_bytes(result.stderr)
    put(tmp_path, 'exit.json', json.dumps({'exit_code': result.returncode}))
    assert result.returncode != 0 and b'FileNotFoundError' in result.stderr
    assert not owner.exists() and not path.exists()


def test_budget_checkpoint_replaces_ledger_link_without_following_final_target(tmp_path):
    """ADR-0041: physical spelling preserves the final ledger directory entry."""
    import workflow_unit_budget as budget
    outside = tmp_path / 'outside'
    outside.mkdir()
    target = outside / 'original.json'
    target.write_text(json.dumps({'spent': {'retained': 1.25}}), encoding='utf-8')
    original = target.read_bytes()
    directory = tmp_path / 'budget'
    directory.mkdir()
    ledger = directory / 'budget-ledger.json'
    ledger.symlink_to(target)
    worker = put(tmp_path, 'empty-worker.py', 'print("actual child output")\n')
    argv = [sys.executable, '-I', '-S', '-B', str(worker)]
    supervisor = put(tmp_path, 'link-supervisor.py',
        f'import sys\nsys.path.insert(0,{str(ROOT / "scripts")!r})\n'
        'from workflow_unit_budget import supervise\n'
        f'raise SystemExit(supervise({argv!r},cwd={str(tmp_path)!r},directory={str(directory)!r}))\n')
    command = [sys.executable, '-I', '-S', '-B', str(supervisor)]
    env = {k: v for k, v in os.environ.items() if k not in (budget.EVENT_ENV, budget.TOTAL_ENV, budget.IDLE_ENV)}
    result = subprocess.run(command, env=env, input=b'', capture_output=True, timeout=15, shell=False)
    put(tmp_path, 'argv.json', json.dumps(command))
    (tmp_path / 'stdout.bin').write_bytes(result.stdout)
    (tmp_path / 'stderr.bin').write_bytes(result.stderr)
    put(tmp_path, 'exit.json', json.dumps({'exit_code': result.returncode}))
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == original
    assert not ledger.is_symlink() and json.loads(ledger.read_bytes())['spent']['retained'] == 1.25
    assert {p.name for p in outside.iterdir()} == {'original.json'}
    assert not (directory / 'budget-ledger.tmp').exists()


@pytest.mark.parametrize('value', [None, [], 3, 'secret-non-object', True])
def test_broker_non_object_json_retains_service_for_next_request(tmp_path, capsys, value):
    """ADR-0041: invalid JSON shapes use the existing safe TypeError path."""
    channel, sent = _broker_protocol_fixture(tmp_path, request_values=[value, 'valid-request'])
    channel.serve()
    rows = [json.loads(line) for line in (channel.context.parent / 'broker-timing.jsonl').read_text().splitlines()]
    assert len(rows) == 2 and sent == [True]
    assert rows[0]['accepted'] is None and rows[0]['exception_type'] == 'TypeError'
    assert rows[0]['send_status'] == 'not-attempted' and rows[0]['skill'] is None
    assert rows[1]['accepted'] is True and rows[1]['send_status'] == 'completed'
    assert 'secret-non-object' not in json.dumps(rows) + capsys.readouterr().err


def test_broker_unknown_skill_is_redacted_from_diagnostics(tmp_path, capsys):
    """ADR-0041: an unregistered client label cannot enter diagnostics."""
    secret = 'private-unregistered-skill-token'
    channel, sent = _broker_protocol_fixture(tmp_path, request_values=[{'skill': secret}])
    channel.serve()
    raw = (channel.context.parent / 'broker-timing.jsonl').read_text(encoding='utf-8')
    row = json.loads(raw)
    assert sent == [False] and row['accepted'] is False and row['skill'] is None
    assert row['reason'] == 'skill' and row['authorizes'] == []
    assert secret not in raw + capsys.readouterr().err


def _i07_capture_configuration():
    """ADR-0041: candidate-bound fixture hook, no production proof protocol."""
    return r'''
# ADR-0041: observation copies are bound to this testcase's sealed JUnit.
import hashlib
import json
import os
from pathlib import Path
import shutil
import pytest
ROOT = Path(__file__).resolve().parent
PROPERTY = "i07_capture_manifest_sha256"


@pytest.fixture
def tmp_path(tmp_path_factory, request):
    # Preserve the original 263 UTF-16-unit event boundary with minimum padding.
    tail = Path('logs/workflow-unit-budgets/vdd') / ('0' * 64) / ('0' * 32 + '.events.jsonl')
    prefix = request.node.name + '_'
    probe = tmp_path_factory.getbasetemp() / (prefix + '0') / tail
    padding = max(0, 263 - len(str(probe).encode('utf-16-le')) // 2)
    return tmp_path_factory.mktemp(prefix + 'g' * padding)

def physical(path):
    return Path("\\\\?\\" + os.path.abspath(path)) if os.name == "nt" else Path(path)

def capture(item):
    source = item.funcargs["tmp_path"] / "logs"
    destination = ROOT / "logs/public-evidence" / item.name
    manifest = {"schema": "toolchain.i07-local-capture.v1", "nodeid": item.nodeid,
                "attempt_scratch": str(item.config.option.basetemp),
                "logical_logs": str(source), "complete": False, "files": [], "authorizes": []}
    try:
        shutil.copytree(physical(source), physical(destination / "logs"))
        for path in physical(source).rglob("*"):
            relative = path.relative_to(physical(source))
            if not path.is_file():
                continue
            kind = ("events" if path.name.endswith(".events.jsonl") else
                    "ledger" if path.name == "budget-ledger.json" else
                    "report" if relative.parts[0] == "workflow-unit-budgets" and path.suffix == ".json" else
                    "native" if path.name == "native.json" else None)
            if kind is None:
                continue
            logical, copied = source / relative, destination / "logs" / relative
            raw = path.read_bytes()
            if physical(copied).read_bytes() != raw:
                raise ValueError("Capture bytes differ")
            manifest["files"].append({"kind": kind, "logical_path": str(logical),
                "copy": copied.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(raw).hexdigest(),
                "utf16_units": len(str(logical).encode("utf-16-le")) // 2})
        manifest["complete"] = True
    except Exception:
        manifest["error_code"] = "capture-incomplete"
    try:
        physical(destination).mkdir(parents=True, exist_ok=True)
        raw = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        physical(destination / "capture-manifest.json").write_bytes(raw)
        item.user_properties.append((PROPERTY, hashlib.sha256(raw).hexdigest()))
    except Exception:
        item.user_properties.append(("i07_capture_incomplete", "manifest-unavailable"))

@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    try:
        return (yield)
    finally:
        # Capture must never replace the original call outcome, even without logs.
        try:
            capture(item)
        except Exception:
            item.user_properties.append(("i07_capture_incomplete", "capture-unavailable"))
'''


def _verify_i07_capture(root, attempt):
    """ADR-0041: caller first authenticates Attempt; sealed JUnit binds copies."""
    import xml.etree.ElementTree as ET
    import skill_baseline_evidence as evidence
    nodeid = attempt['binding']['selectors'][0]
    directory = (root / attempt['artifacts']['request.json']['path']).parent
    scratch = evidence.native_scratch(attempt['binding'], directory)
    snapshot = root / 'logs/public-evidence' / nodeid.split('::')[-1]
    manifest_path = _budget_witness_filesystem_path(snapshot / 'capture-manifest.json')
    raw = manifest_path.read_bytes()
    junit = ET.fromstring((root / attempt['artifacts']['junit.xml']['path']).read_bytes())
    cases = list(junit.iter('testcase'))
    assert len(cases) == 1 and cases[0].get('name') == nodeid.split('::')[-1]
    digests = [p.get('value') for p in cases[0].iter('property') if p.get('name') == 'i07_capture_manifest_sha256']
    assert digests == [baseline.digest(raw)], 'Capture differs from sealed JUnit'
    manifest = json.loads(raw)
    assert manifest['schema'] == 'toolchain.i07-local-capture.v1' and manifest['authorizes'] == []
    assert manifest['complete'] is True and 'error_code' not in manifest
    assert manifest['nodeid'] == nodeid and Path(manifest['attempt_scratch']) == scratch
    source = Path(manifest['logical_logs'])
    assert source.is_relative_to(scratch) and source.name == 'logs'
    assert source.parent.parent == scratch and source.parent.name.startswith('test_public_')
    assert manifest['files'] and len({r['copy'] for r in manifest['files']}) == len(manifest['files'])
    for row in manifest['files']:
        logical = Path(row['logical_path'])
        assert logical.is_relative_to(source) and '..' not in logical.parts
        expected = snapshot / 'logs' / logical.relative_to(source)
        assert root / row['copy'] == expected
        assert baseline.digest(_budget_witness_filesystem_path(expected).read_bytes()) == row['sha256']
        assert row['utf16_units'] == len(str(logical).encode('utf-16-le')) // 2
    assert {'events', 'report', 'ledger', 'native'} <= {r['kind'] for r in manifest['files']}
    return manifest


def _audit_i07_nested_budget(root, manifest):
    """ADR-0041: one owner's observed event order, actual exits and cumulative cost."""
    import math
    files = manifest['files']
    def read(row):
        return json.loads(_budget_witness_filesystem_path(root / row['copy']).read_bytes())
    events = [r for r in files if r['kind'] == 'events']
    reports = {r['logical_path']: read(r) for r in files if r['kind'] == 'report'}
    ledgers = [r for r in files if r['kind'] == 'ledger']
    native = {r['logical_path']: read(r) for r in files if r['kind'] == 'native'}
    expected_exits = ([130, 0] if manifest['nodeid'].endswith('test_public_resume_preserves_native_v1_and_source_checks')
                      else [130, 130, 130])
    assert len(ledgers) == 1 and len(events) == len(reports) == len(native) == len(expected_exits)
    assert {Path(r['logical_path']).parent for r in events} == {Path(ledgers[0]['logical_path']).parent}
    ordered = []
    for row in events:
        raw = _budget_witness_filesystem_path(root / row['copy']).read_text(encoding='utf-8')
        records = [json.loads(line) for line in raw.splitlines()]
        assert raw.endswith('\n') and records and all(math.isfinite(r['at']) for r in records)
        assert records[0]['event'] == 'start' and all(b['at'] >= a['at'] for a, b in zip(records, records[1:]))
        report_path = row['logical_path'].removesuffix('.events.jsonl') + '.json'
        ordered.append((records[0]['at'], records[-1]['at'], reports[report_path]))
    ordered.sort(key=lambda item: item[0])  # Actual monotonic observation, never UUID order.
    assert len({first for first, _, _ in ordered}) == len(ordered)
    # Only observed event windows in this finite serial witness, not process lifetimes.
    assert all(previous[1] <= current[0] for previous, current in zip(ordered, ordered[1:]))
    prior = {}
    for (_, _, report), expected_exit in zip(ordered, expected_exits):
        assert report['schema'] == 'workflow.unit-budget-run.v1' and report['authorizes'] == []
        assert report['unit_seconds'] == 1800 and report['idle_seconds'] == 600
        assert report['exit_code'] == expected_exit and report['reason'] is None
        assert type(report['elapsed_seconds']) in (int, float) and math.isfinite(report['elapsed_seconds']) and report['elapsed_seconds'] > 0
        spent = report['spent']
        assert spent and all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in spent.values())
        assert all(key in spent and spent[key] >= value for key, value in prior.items())
        assert sum(spent.values()) > sum(prior.values())
        args = report['argv']
        result_path = args[args.index('--result-json') + 1]
        result = native.pop(result_path)
        assert result['status'] == ('plan-ready' if expected_exit == 0 else 'repair-vdd')
        if expected_exit or 'transport_exit_code' in result:
            assert result['transport_exit_code'] == expected_exit
        prior = spent
    assert not native and read(ledgers[0])['spent'] == prior
    return {'ordered_exits': expected_exits, 'final_spent': prior, 'authorizes': []}


def _i07_capture_local_fixture(tmp_path, name='a'):
    """Local capture/reader controls only; these are not native Attempts."""
    root = tmp_path / name
    directory = root / 'logs/n' / name
    scratch = directory / 'scratch'
    node = 'test_public_capture_control'
    source = scratch / 'test_public_capture0'
    source.mkdir(parents=True)
    namespace = {'__file__': str(root / 'conftest.py')}
    exec(compile(_i07_capture_configuration(), str(root / 'conftest.py'), 'exec'), namespace)
    item = SimpleNamespace(funcargs={'tmp_path': source}, name=node, nodeid='tests/test_local.py::' + node,
        user_properties=[], config=SimpleNamespace(option=SimpleNamespace(basetemp=scratch)))
    attempt = {'binding': {'selectors': [item.nodeid]}, 'artifacts': {
        'request.json': {'path': str((directory / 'request.json').relative_to(root))},
        'junit.xml': {'path': str((directory / 'junit.xml').relative_to(root))}}}
    return root, item, attempt, namespace


def _seal_i07_local_junit(root, item, attempt):
    """Synthetic unit control; actual native seals are produced by the collector."""
    import xml.etree.ElementTree as ET
    suite = ET.Element('testsuite')
    properties = ET.SubElement(ET.SubElement(suite, 'testcase', name=item.name), 'properties')
    for name, value in item.user_properties:
        ET.SubElement(properties, 'property', name=name, value=value)
    (root / attempt['artifacts']['junit.xml']['path']).write_bytes(ET.tostring(suite))


@pytest.mark.parametrize('original_failure', [True, False])
def test_capture_failure_preserves_original_call_outcome(tmp_path, monkeypatch, original_failure):
    """ADR-0041: missing logs/copy faults never mask the original call result."""
    root, item, attempt, namespace = _i07_capture_local_fixture(tmp_path)
    if not original_failure:
        put(item.funcargs['tmp_path'], 'logs/observed.txt', 'actual fixture bytes')
        def failed_copy(*args, **kwargs):
            raise OSError('injected capture failure')
        monkeypatch.setattr(namespace['shutil'], 'copytree', failed_copy)
    hook = namespace['pytest_runtest_call'](item)
    next(hook)
    if original_failure:
        original = RuntimeError('original call failure')
        with pytest.raises(RuntimeError) as caught:
            hook.throw(original)
        assert caught.value is original
    else:
        with pytest.raises(StopIteration) as caught:
            hook.send('original call result')
        assert caught.value.value == 'original call result'
    _seal_i07_local_junit(root, item, attempt)
    manifest = baseline.read_json(root / 'logs/public-evidence' / item.name / 'capture-manifest.json')
    assert manifest['complete'] is False and manifest['error_code'] == 'capture-incomplete'
    with pytest.raises(AssertionError):
        _verify_i07_capture(root, attempt)


def _complete_i07_local_capture(tmp_path, name):
    root, item, attempt, namespace = _i07_capture_local_fixture(tmp_path, name)
    logs = item.funcargs['tmp_path'] / 'logs'
    for relative in ['workflow-unit-budgets/vdd/scope/a.events.jsonl',
                     'workflow-unit-budgets/vdd/scope/a.json',
                     'workflow-unit-budgets/vdd/scope/budget-ledger.json', 'first/native.json']:
        put(logs, relative, '{}\n')
    namespace['capture'](item)
    _seal_i07_local_junit(root, item, attempt)
    assert _verify_i07_capture(root, attempt)['complete'] is True
    return root, item, attempt


@pytest.mark.parametrize('replacement', ['copies-and-manifest', 'other-attempt', 'logical-source'])
def test_capture_sealed_junit_rejects_replacement(tmp_path, replacement):
    """ADR-0041: self-reported hashes cannot replace the sealed observation."""
    root, item, attempt = _complete_i07_local_capture(tmp_path, 'first')
    manifest_path = root / 'logs/public-evidence' / item.name / 'capture-manifest.json'
    junit_path = root / attempt['artifacts']['junit.xml']['path']
    original_junit = junit_path.read_bytes()
    manifest = json.loads(manifest_path.read_bytes())
    if replacement == 'other-attempt':
        other, other_item, _ = _complete_i07_local_capture(tmp_path, 'other')
        manifest_path.write_bytes((other / 'logs/public-evidence' / other_item.name / 'capture-manifest.json').read_bytes())
    else:
        if replacement == 'copies-and-manifest':
            row = manifest['files'][0]
            (root / row['copy']).write_bytes(b'replaced together')
            row['sha256'] = baseline.digest(b'replaced together')
        else:
            manifest['logical_logs'] = str(tmp_path / 'foreign/logs')
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(AssertionError, match='sealed JUnit'):
        _verify_i07_capture(root, attempt)
    assert junit_path.read_bytes() == original_junit
    if replacement == 'logical-source':
        # Even a locally constructed matching digest cannot bypass source containment.
        item.user_properties = [('i07_capture_manifest_sha256', baseline.digest(manifest_path.read_bytes()))]
        _seal_i07_local_junit(root, item, attempt)
        with pytest.raises(AssertionError):
            _verify_i07_capture(root, attempt)


def test_budget_physical_spelling_preserves_lexical_final_name(tmp_path):
    """ADR-0041: Win32 prefix conversion performs no target resolution."""
    import workflow_unit_budget as budget
    path = tmp_path / 'relative/../budget-ledger.json'
    if os.name == 'nt':
        assert budget._filesystem_path(path) == Path('\\\\?\\' + os.path.abspath(path))
        unc = Path(r'\\server\share\folder\budget-ledger.json')
        assert str(budget._filesystem_path(unc)) == r'\\?\UNC\server\share\folder\budget-ledger.json'
        extended = Path('\\\\?\\' + os.path.abspath(tmp_path / 'ledger.json'))
        assert budget._filesystem_path(extended) == extended
    else:
        assert budget._filesystem_path(path) == path


@pytest.mark.parametrize('mutation', ['reason', 'cost', 'continuity', 'exit', 'ledger',
    'overlap', 'equal-boundary', 'native-nonzero-success', 'native-absent-success', 'native-cancellation'])
def test_nested_budget_audit_rejects_inconsistent_cost_or_outcome(tmp_path, mutation):
    """ADR-0041: local reader controls; actual native evidence is separate."""
    source = tmp_path / 'scratch/test_public_fixture0/logs'
    rows = []
    nodeid = 'test_public_resume_preserves_native_v1_and_source_checks'
    def record(relative, kind, value):
        logical = source / relative
        copied = put(tmp_path, 'copies/' + relative, json.dumps(value) + '\n')
        row = {'kind': kind, 'logical_path': str(logical), 'copy': str(copied.relative_to(tmp_path))}
        rows.append(row)
        return copied
    reports = []
    # UUID spelling deliberately opposes observed call order.
    for index, name in enumerate(['z', 'a']):
        result = source / ['first/native.json', 'resume/native.json'][index]
        record('workflow-unit-budgets/vdd/scope/' + name + '.events.jsonl', 'events',
               {'event': 'start', 'at': 10 + index * 10, 'call': name})
        reports.append(record('workflow-unit-budgets/vdd/scope/' + name + '.json', 'report',
            {'schema': 'workflow.unit-budget-run.v1', 'argv': ['entry', '--result-json', str(result)],
             'exit_code': [130, 0][index], 'reason': None, 'elapsed_seconds': .5,
             'unit_seconds': 1800, 'idle_seconds': 600, 'spent': {'same-unit': index + 1}, 'authorizes': []}))
        record(str(result.relative_to(source)), 'native',
               {'status': ['repair-vdd', 'plan-ready'][index], 'transport_exit_code': [130, 0][index]})
    ledger = record('workflow-unit-budgets/vdd/scope/budget-ledger.json', 'ledger', {'spent': {'same-unit': 2}})
    manifest = {'nodeid': nodeid, 'files': rows}
    assert _audit_i07_nested_budget(tmp_path, manifest)['ordered_exits'] == [130, 0]
    if mutation in ('overlap', 'equal-boundary'):
        first_events = tmp_path / 'copies/workflow-unit-budgets/vdd/scope/z.events.jsonl'
        first_events.write_text(first_events.read_text(encoding='utf-8') + json.dumps(
            {'event': 'end', 'at': 21 if mutation == 'overlap' else 20, 'call': 'z'}) + '\n', encoding='utf-8')
    elif mutation in ('native-nonzero-success', 'native-absent-success'):
        native_path = tmp_path / 'copies/resume/native.json'
        native_result = json.loads(native_path.read_bytes())
        if mutation == 'native-absent-success': native_result.pop('transport_exit_code')
        else: native_result['transport_exit_code'] = 1
        native_path.write_text(json.dumps(native_result), encoding='utf-8')
    elif mutation == 'native-cancellation':
        assert json.loads((tmp_path / 'copies/first/native.json').read_bytes())['transport_exit_code'] == 130
    elif mutation == 'ledger':
        ledger.write_text(json.dumps({'spent': {'same-unit': 9}}), encoding='utf-8')
    else:
        report = json.loads(reports[-1].read_bytes())
        if mutation == 'reason': report['reason'] = {'reason': 'unit-total'}
        elif mutation == 'cost': report['spent']['same-unit'] = float('nan')
        elif mutation == 'continuity': report['spent']['same-unit'] = .5
        elif mutation == 'exit': report['exit_code'] = 130
        reports[-1].write_text(json.dumps(report), encoding='utf-8')
    if mutation in ('equal-boundary', 'native-absent-success', 'native-cancellation'):
        assert _audit_i07_nested_budget(tmp_path, manifest)['ordered_exits'] == [130, 0]
    else:
        with pytest.raises(AssertionError):
            _audit_i07_nested_budget(tmp_path, manifest)


# ADR-0041: a status reader may hold the old snapshot during atomic publication.
def test_status_json_reader_retries_transient_atomic_replace(tmp_path,monkeypatch):
    import io,threading
    file=tmp_path/'run.json';baseline.atomic(file,{'generation':0})
    opened=threading.Event();release=threading.Event();values=[];errors=[]
    original_open=io.open
    class HeldReader:
        def __init__(self,stream):self.stream=stream
        def __enter__(self):self.stream.__enter__();return self
        def __exit__(self,*args):return self.stream.__exit__(*args)
        def read(self,*args,**kwargs):
            opened.set();assert release.wait(5);return self.stream.read(*args,**kwargs)
    def open_stream(*args,**kwargs):
        stream=original_open(*args,**kwargs)
        mode=args[1] if len(args)>1 else kwargs.get('mode','r')
        return HeldReader(stream) if threading.current_thread().name=='held-status-reader' and 'r' in mode else stream
    monkeypatch.setattr(io,'open',open_stream)
    original_replace=baseline.os.replace;sharing_seen=threading.Event()
    def replace(source,destination):
        try:return original_replace(source,destination)
        except OSError as error:
            if getattr(error,'winerror',None) in {5,32}:sharing_seen.set();release.set()
            raise
    monkeypatch.setattr(baseline.os,'replace',replace)
    def read():
        try:values.append(baseline.read_json(file))
        except BaseException as error:errors.append(error)
    thread=threading.Thread(target=read,name='held-status-reader');thread.start();assert opened.wait(5)
    try:baseline.atomic(file,{'generation':1},replace=True)
    finally:release.set();thread.join(5)
    assert not thread.is_alive() and errors==[] and values==[{'generation':0}]
    assert baseline.read_json(file)=={'generation':1}
    if baseline.os.name=='nt':assert sharing_seen.is_set()


def test_fresh_baseline_cli_routes_new_run_only(monkeypatch,capsys,tmp_path):
    import skill_baseline_continuation as continuation
    calls=[]
    monkeypatch.setattr(baseline,'registered_skills',lambda *args:{'future':'owned'})
    monkeypatch.setattr(baseline,'_test_runner_preflight',lambda *args:None)
    monkeypatch.setattr(continuation,'regression_run',lambda *args,**kwargs:calls.append(kwargs) or {'status':'route-control-only'})
    monkeypatch.setattr(sys,'argv',[str(baseline.__file__),'run','--skill','all','--out','logs/route-control','--target','tests/test_one.py','--fresh-baseline'])
    assert baseline.main()==0 and calls[-1]['fresh_baseline'] is True
    calls.clear()
    monkeypatch.setattr(sys,'argv',[str(baseline.__file__),'resume','--skill','all','--out','logs/route-control','--target','tests/test_one.py','--resume-from','logs/previous/run.json','--fresh-baseline'])
    assert baseline.main()==1 and not calls
    assert 'fresh-baseline-new-run-only' in capsys.readouterr().out


def test_atomic_replace_keeps_persistent_permission_refusal_bounded(tmp_path,monkeypatch):
    file=tmp_path/'run.json';baseline.atomic(file,{'generation':0});before=file.read_bytes();calls=[];delays=[]
    error=PermissionError('Controlled persistent denial');error.winerror=5
    def denied(*args):calls.append(args);raise error
    monkeypatch.setattr(baseline.os,'replace',denied);monkeypatch.setattr(baseline.time,'sleep',delays.append)
    with pytest.raises(PermissionError) as caught:baseline.atomic(file,{'generation':1},replace=True)
    assert caught.value is error and file.read_bytes()==before
    assert len(calls)==(5 if baseline.os.name=='nt' else 1)
    assert delays==([.05,.1,.2,.4] if baseline.os.name=='nt' else [])
    assert not list(tmp_path.glob('.sb-*'))


# ADR-0041: fixture freeze and child execution keep the same Python -X inputs.
@pytest.mark.parametrize('options',[{}, {'pycache_prefix':'C:/Windows/Temp/fixture-cache'}, {'dev':True}, {'utf8':'0','pycache_prefix':'C:/Windows/Temp/fixture-cache'}])
def test_fixture_invoke_preserves_only_parent_pycache_route(tmp_path,monkeypatch,options):
    seen=[]
    monkeypatch.setattr(sys,'_xoptions',options)
    monkeypatch.setenv(baseline.CHANNEL,'fixture-control-channel')
    def child(argv,**kwargs):seen.append((argv,kwargs));return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess,'run',child)
    assert invoke(tmp_path,'candidate','--out','logs/unused.json').returncode==0
    argv,kwargs=seen[0];expected=[sys.executable,'-B']
    if 'pycache_prefix' in options:expected+=['-X','pycache_prefix='+str(options['pycache_prefix'])]
    assert argv==[*expected,str(tmp_path/'scripts/skill_baseline.py'),'candidate','--out','logs/unused.json']
    assert kwargs['cwd']==tmp_path and kwargs['shell'] is False
    assert baseline.CHANNEL not in kwargs['env'] and kwargs['env']['PYTHONDONTWRITEBYTECODE']=='1'


def test_fixture_invoke_candidate_matches_parent_and_keeps_drift_refusal(tmp_path):
    root=small_root(tmp_path/'repo');file,parent=candidate_file(root,'parent.json')
    child=invoke(root,'candidate','--out','logs/child.json')
    assert child.returncode==0,child.stdout+child.stderr
    assert baseline.read_json(root/'logs/child.json')==parent
    changed=deepcopy(parent);changed['runtime_environment']['xoptions']={'fixture-controlled-drift':True}
    with pytest.raises(ValueError,match='candidate-changed-before-tests'):
        baseline.run_tests(root,changed,'logs/never-started',bootstrap=True)
    assert not (root/'logs/never-started').exists()


@pytest.mark.parametrize('flags,expected',[
    (['-B','-X','pycache_prefix={cache}'],True),
    (['-u','-B','-X','pycache_prefix={cache}'],True),
    (['-B','-X','pycache_prefix='],False),
    (['-B','-X','pycache_prefix'],False),
    (['-B','-X'],False),
    (['-B','-X','pycache_prefix=relative/cache'],False),
    (['-B','-X','utf8'],True),
    (['-B','-X','utf8=1'],True),
    (['-X','utf8','-B','-X','pycache_prefix={cache}'],True),
    (['-B','-X','utf8=0'],False),
    (['-B','-Xutf8'],False),
    (['-B','-X','utf8','-X','utf8=1'],False),
    (['-B','-X','dev'],False),
    (['-B','-Xpycache_prefix={cache}'],False),
    (['-B','-X','pycache_prefix={cache}','-X','utf8'],True),
    (['-B','-X','pycache_prefix={cache}','-X','pycache_prefix={cache}'],False),
    (['-B','-S','-X','pycache_prefix={cache}'],False),
])
def test_runner_ancestor_only_accepts_complete_absolute_pycache_prefix(tmp_path,monkeypatch,flags,expected):
    image=tmp_path/'runtime/python.exe';cache=tmp_path/'cache with spaces'
    monkeypatch.setattr(baseline,'sys',SimpleNamespace(executable=str(image),_base_executable=str(image),base_prefix=str(image.parent)))
    argv=[str(image),*[flag.format(cache=cache) for flag in flags],str(tmp_path/'scripts/skill_baseline.py'),'test']
    monkeypatch.setattr(baseline,'_process',lambda pid:(0,argv,tmp_path,image.resolve()))
    assert baseline._runner_ancestor(tmp_path,os.getpid()) is expected


# ADR-0041: candidate capacity is typed; channel content identity remains exact.
def test_typed_candidate_large_payload_keeps_generic_limit_and_content_binding(tmp_path):
    file=tmp_path/'candidate.json'
    value={'schema':'toolchain.skill-baseline-candidate.v1','skills':{},'capacity_fixture':'x'*(17*1024*1024)}
    baseline.atomic(file,value);expected=baseline.digest(baseline.wire(value))
    assert baseline._read_candidate_json(file,expected_sha256=expected)==value
    with pytest.raises(ValueError,match='oversized-record'):baseline.read_json(file)
    value['capacity_fixture']='y'+value['capacity_fixture'][1:]
    baseline.atomic(file,value,replace=True)
    with pytest.raises(ValueError,match='test-channel-candidate-changed'):
        baseline._read_candidate_json(file,expected_sha256=expected)


def test_typed_candidate_exact_capacity_and_overflow_refusal(tmp_path):
    file=tmp_path/'candidate.json';capacity=64*1024*1024
    baseline.atomic(file,{'schema':'toolchain.skill-baseline-candidate.v1','skills':{}})
    with file.open('ab') as stream:stream.write(b' '*(capacity-file.stat().st_size))
    assert baseline._read_candidate_json(file)['skills']=={}
    with file.open('ab') as stream:stream.write(b' ')
    with pytest.raises(ValueError,match='oversized-candidate'):baseline._read_candidate_json(file)


@pytest.mark.parametrize('raw',[b'{',b'[]',b'{"schema":"unrelated","skills":{}}',b'{"schema":"toolchain.skill-baseline-candidate.v1","skills":[]}'])
def test_typed_candidate_refuses_malformed_or_wrong_schema(tmp_path,raw):
    file=tmp_path/'candidate.json';file.write_bytes(raw)
    with pytest.raises(ValueError):baseline._read_candidate_json(file)
