"""ADR-0041: release-selected admission implementation for CI and public consumers."""
import hashlib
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
READER_SHA256 = '1298e37bc909e0311ce8879350d5633ee38bd3716888005e41f4050f357d5224'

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
    if Path(root).resolve() != SCRIPTS.parent:
        raise ValueError('SKILL_ADMISSION:reader-subject-root')
    return selected_reader().require_admission(root, name, argv)


if __name__ == '__main__':
    if sys.argv[1:2] not in (['admit'], ['check'], ['orchestrate-review'], ['orchestrate-materialize']):
        raise SystemExit('SKILL_ADMISSION:unsupported-release-action')
    try:
        raise SystemExit(selected_reader().main())
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
