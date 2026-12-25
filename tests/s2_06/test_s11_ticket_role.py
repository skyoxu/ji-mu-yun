"""ADR-0061 AD19/20: exercise ordinary ticket readback and local role decisions."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s11_owned_ticket_readback_requires_current_production_role(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S11TicketRoleTests.OwnedTicketReadbackRequiresTheCurrentProductionRole"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S11_TICKET_ROLE:")
    assert observed == {
        "ownedAssetScope": True,
        "ownedPackageScope": True,
        "entryAssetIssueDenied": True,
        "entryPackageIssueDenied": True,
        "entryAssetReadDenied": True,
        "entryPackageReadDenied": True,
        "readScopeReleased": True,
        "databaseUnchanged": True,
    }
