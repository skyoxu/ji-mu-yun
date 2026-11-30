"""ADR-0041: release-selected admission implementation for CI and public consumers."""
import hashlib
import importlib.metadata
import json
import os
import platform
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
READER_FILES = (
    'knowledge_binding.py',
    'sc/skill_replay_runtime.py',
    'sc/skill_replay_windows_job.py',
    'skill_baseline.py',
    'skill_baseline_catalog.py',
    'skill_baseline_continuation.py',
    'skill_baseline_evidence.py',
    'skill_baseline_native_bridge.py',
    'skill_baseline_recovery.py',
    'skill_baseline_scheduler.py',
    'skill_case_collector.py',
    'skill_receipt_plan.py',
    'skill_receipt_store.py',
    'skill_receipt_native.py',
    'skill_receipt_run.py',
    'skill_receipt_release.py',
    'skill_regression_applicability.py',
    'skill_regression_current_scopes.py',
    'skill_regression_modes.py',
    'skill_regression_orchestrator.py',
    'skill_regression_original_reader.py',
    'skill_regression_receipt_retention.py',
    'skill_regression_s2_frozen_dispatch.py',
    'skill_regression_s2_stopped_scope.py',
    'skill_regression_scheduler_017.py',
    'test_contract_migrations.py',
    'workflow_unit_budget.py',
)
READER_SHA256 = '3466fc1d34f17092d7ab781f6135d6a28f1f571fed11b74dad9b6b03a6a95b2b'

def selected_reader():
    """Verify installed bytes before importing the released reader implementation."""
    identity = hashlib.sha256()
    for name in READER_FILES:
        file = SCRIPTS / name
        if file.resolve() != file:
            raise ValueError('SKILL_ADMISSION:reader-release-path')
        identity.update(name.encode() + b'\0' + hashlib.sha256(file.read_bytes()).digest())
    if identity.hexdigest() != READER_SHA256:
        raise ValueError('SKILL_ADMISSION:reader-release-changed')
    import skill_baseline
    if Path(skill_baseline.__file__).resolve() != SCRIPTS / 'skill_baseline.py':
        raise ValueError('SKILL_ADMISSION:reader-release-path')
    return skill_baseline


def require_admission(root, name, argv):
    reader=selected_reader()
    if Path(root).resolve()!=SCRIPTS.parent:
        # An independently copied fixture can only use its canonical live
        # ancestor broker. Never consult approval records in that other tree.
        return reader.require_admission(root,name,argv,candidate_only=True)
    return reader.require_admission(root,name,argv)


# ADR-0041: the trusted Git release selects a read-only projection of the
# publisher's original receipts. A checkout cannot nominate a receipt or root.
PUBLIC_RELEASES = {
    'windows-py3.12': 'ed18033001d3ca52b11aae2841f6a880c7ef5ba038af57a77a956046bad939f3',
}
PUBLIC_ENTRIES = {'vdd': 'scripts/vdd/compile_plan.py', 'quick-dev': 'scripts/quick_dev/run.py'}
READER = 'scripts/skill_admission_release.py'
PIN_MARKER = b'RELEASE_READER_SHA256'


def _split_startup_files(files, startup):
    """Keep membership as well as every byte digest outside the startup adapter."""
    return {'startup': sorted(files.keys() & startup),
            'payload': {path: sha for path, sha in files.items() if path not in startup}}


def _portable_environment(api):
    """Address installed bytes by distribution and RECORD member, and images by role."""
    packages = []
    hashed = {}
    for dist in importlib.metadata.distributions():
        members = {}
        for member in dist.files or ():
            if member.suffix in {'.pyc', '.pyo'}:
                continue
            if member.is_absolute():
                raise ValueError('COMPONENT_VALIDATION:runtime:absolute-distribution-member')
            path = Path(dist.locate_file(member)).resolve()
            if path not in hashed:
                hashed[path] = api.digest(path.read_bytes()) if path.is_file() else None
            members[member.as_posix()] = hashed[path]
        name = dist.metadata['Name']
        packages.append([name, dist.version, importlib.metadata.version(name), api.digest(api.wire(members))])
    images = {'executable': sys.executable, 'base': getattr(sys, '_base_executable', sys.executable)}
    return {'images': {role: api.digest(Path(path).read_bytes()) for role, path in images.items()},
            'packages': api.digest(api.wire(sorted(packages))), 'platform': platform.platform(),
            'optimize': sys.flags.optimize, 'utf8_mode': sys.flags.utf8_mode, 'xoptions': sys._xoptions}


def _release_receipt(api, root, name, platform_key):
    relative = PUBLIC_ENTRIES[name]
    manifest = api.path(root, 'scripts/skill-releases/' + platform_key + '.json').read_bytes()
    if api.digest(manifest) != PUBLIC_RELEASES[platform_key]:
        api.fail('public-release-manifest-changed')
    release = json.loads(manifest)
    subject = release['skills'][name]
    entry = api.path(root, relative).read_bytes()
    reader_sha = api.digest(api.path(root, READER).read_bytes()).encode('ascii')
    if entry.count(reader_sha) != 1 or api.digest(entry.replace(reader_sha, PIN_MARKER)) != subject['entry_template_sha256']:
        api.fail('public-entry-changed')
    if api.fingerprint(root, name)['sha256'] != subject['core_sha256']:
        api.fail('skill-core-changed')
    # The Git-distributed adapter above has its own identity. The remaining
    # runtime closure and component contract come from the original qualification.
    startup = {relative, READER}
    runtime = api.runtime_fingerprint(root, name)['files']
    if api.digest(api.wire(_split_startup_files(runtime, startup))) != subject['runtime_payload_sha256']:
        raise ValueError('COMPONENT_VALIDATION:runtime:release-runtime-changed')
    contract = api._component_contract(root, name)
    contract['test_files'] = _split_startup_files(contract['test_files'], startup)
    if api.digest(api.wire(contract)) != subject['contract_sha256']:
        raise ValueError('COMPONENT_VALIDATION:runtime:release-contract-changed')
    if api.tool_versions() != release['tools'] or _portable_environment(api) != release['environment']:
        raise ValueError('COMPONENT_VALIDATION:runtime:release-environment-changed')
    return {**subject['source_receipt'], 'admission_subject': 'skill-content',
            'core_sha256': subject['core_sha256'], 'startup_reader_sha256': reader_sha.decode('ascii'),
            'runtime_qualification_sha256': release['source_qualification_sha256']}


def public_startup(root, name, argv):
    """Return the original skill receipt on request, or admit this normal invocation."""
    api = selected_reader()
    receipt_only = argv == ['--admission-receipt']
    if root != SCRIPTS.parent:
        # A copied fixture can use the pinned parent reader only through its
        # authenticated runner. A normal command must use its own checkout.
        if receipt_only:
            api.fail('reader-subject-root')
        api.require_admission(root, name, argv, candidate_only=True)
        return
    if not receipt_only and os.environ.get(api.CHANNEL):
        try:
            api.require_admission(root, name, argv, candidate_only=True)
            return
        except ValueError:
            pass  # A refused fixture still has to satisfy the ordinary release.
    key = api.platform_key()
    if key not in PUBLIC_RELEASES:
        require_admission(root, name, argv)
        if receipt_only:
            api.fail('current-full-certificate-required')
        return
    result = _release_receipt(api, root, name, key)
    if receipt_only:
        print(json.dumps(result, sort_keys=True))
        raise SystemExit(0)


if __name__ == '__main__':
    if sys.argv[1:2] not in (['admit'], ['check'], ['orchestrate-review'], ['orchestrate-materialize']):
        raise SystemExit('SKILL_ADMISSION:unsupported-release-action')
    try:
        raise SystemExit(selected_reader().main())
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
