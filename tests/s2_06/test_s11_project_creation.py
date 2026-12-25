"""ADR-0061 AD20: verify ordinary project creation uses role before workspace effects."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s11_project_creation_checks_role_before_workspace_effects(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S11ProjectCreationTests.LocalProjectCreationUsesTheRoleBeforeCallingWorkspaceConsumers"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S11_PROJECT_CREATION:")
    assert observed == {
        "ownedProject": True,
        "expectedWorkspace": True,
        "entryFailure": "production_role_disabled",
        "entrySeederCalls": 0,
        "entryProvisionerCalls": 0,
        "databaseUnchanged": True,
        "workspaceUnchanged": True,
        "runCount": 0,
    }
