"""ADR-0061 AD20: observe normal replay of a completed owned initialization."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s11_completed_initialization_does_not_enqueue_duplicate_work(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S11BootstrapReadbackTests.CompletedBootstrapReadbackDoesNotScheduleDuplicateWork"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S11_BOOTSTRAP_READBACK:")
    assert observed == {
        "replayStatus": "already_succeeded",
        "replaySameRun": True,
        "entryDenial": "production_role_disabled",
        "omittedQueueDenial": "explicit_production_consumers_required",
        "onlyOriginalSuccessfulRun": True,
        "noRunnerLock": True,
        "dedicatedIdle": True,
        "ordinaryIdle": True,
        "databaseUnchanged": True,
        "noWorkspaceCreated": True,
        "effectCalls": 0,
    }
