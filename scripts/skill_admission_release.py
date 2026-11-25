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
READER_SHA256 = '65df271881939e0b0a48610808ab937fb7563a13dfeea262b7164b6e712eeb6b'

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


if __name__ == '__main__':
    if sys.argv[1:2] not in (['admit'], ['check'], ['orchestrate-review'], ['orchestrate-materialize']):
        raise SystemExit('SKILL_ADMISSION:unsupported-release-action')
    try:
        raise SystemExit(selected_reader().main())
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
