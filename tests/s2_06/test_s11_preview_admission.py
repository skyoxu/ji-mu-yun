"""ADR-0061 AD20: measure keyed preview admission and a delayed missing package."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s11_keyed_preview_rechecks_the_queued_package_before_process_start(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S11PreviewAdmissionTests.QueuedPreviewOfARemovedPackageEndsBeforeStartingAProcess"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S11_PREVIEW_ADMISSION:")
    assert observed == {
        "missingQueue": "explicit_production_consumers_required",
        "entryDenial": "production_role_disabled",
        "noEntryRuns": True,
        "initializationDenial": "project_busy",
        "delayedFailure": "package_not_found",
        "retainedFailedRun": True,
        "noArtifact": True,
        "noRunnerLock": True,
        "keyedIdle": True,
        "unkeyedIdle": True,
        "processCalls": 0,
    }
