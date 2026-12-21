"""ADR-0061 AD19/20: observe ordinary restore admission for an empty local catalog."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s11_missing_package_leaves_owned_restore_queue_idle(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S11RestoreAdmissionTests.MissingPackageLeavesTheOwnedRestoreQueueIdle"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S11_RESTORE_ADMISSION:")
    assert observed == {
        "readOwnEmptyCatalog": True,
        "FailureCode": "package_not_found",
        "noOperation": True,
        "stableRepeat": True,
        "queueIdle": True,
        "noRunnerLock": True,
        "runCount": 0,
        "databaseUnchanged": True,
        "processCalls": 0,
    }
