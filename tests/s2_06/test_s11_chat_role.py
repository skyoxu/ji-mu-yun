"""ADR-0061 AD20: measure role handling in the normal deterministic local chat mode."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s11_local_chat_keeps_only_the_current_production_role_run(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S11ChatRoleTests.OrdinaryChatRetainsOnlyTheProductionRoleRun"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S11_CHAT_ROLE:")
    assert observed == {
        "controlSucceeded": True,
        "keptOnlyLocalRun": True,
        "entryDenial": "production_role_disabled",
        "databaseUnchangedOnDenial": True,
        "noWorkspaceCreated": True,
        "downstreamCalls": 0,
    }
