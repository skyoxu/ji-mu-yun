"""Bind S66 to ordinary readback across a disposable ADR-0061 project."""

from pathlib import Path
import subprocess

import pytest

from trx_support import read_observations


def read_ordinary_project_observations(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s66-results"
    results.mkdir()
    method = (
        "PhaseA.Platform.Tests.NodeIdentity.S66OrdinaryReadbackAuthorityTests."
        "OrdinaryReadersRequireCurrentProjectAndProductionScope"
    )
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx",
         "--results-directory", str(results)],
        cwd=root, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150,
    )
    return read_observations(completed, results, method, "S206_S66_OWNED_READBACK:")


@pytest.mark.cer_assertion(
    "S206_DESCRIPTIVE_READBACK_CANNOT_BE_USED_AS_OPERATIONAL_AUTHORITY_BOUNDARY",
    "S206_DESCRIPTIVE_READBACK_CANNOT_BE_USED_AS_OPERATIONAL_AUTHORITY_DECISION",
    "S206_PRIVATE_READBACK_CHECKS_CURRENT_NODE_AND_ROLE_BEFORE_EFFECT_BOUNDARY",
    "S206_PRIVATE_READBACK_CHECKS_CURRENT_NODE_AND_ROLE_BEFORE_EFFECT_DECISION",
)
def test_ordinary_readers_require_current_project_and_production_scope(tmp_path):
    observed = read_ordinary_project_observations(tmp_path)
    surfaces = {
        "project-list", "project-runs", "account-project-runs", "direct-run", "account-run",
        "artifact-list", "direct-artifact", "account-artifact", "route-state", "route-state-evidence",
        "route-state-artifacts", "asset-inventory", "cached-inventory", "gdd", "workflow",
    }
    assert observed["Allowed"] == dict.fromkeys(surfaces, "read")
    for state in ("Absent", "OtherOwner", "Stopped"):
        assert observed[state].keys() == surfaces
        assert all(value and value != "read" for value in observed[state].values())
    assert observed["RetainedFacts"] == {
        "project-snapshot": observed["Absent"]["route-state"],
        "artifact-record": observed["Absent"]["direct-artifact"],
        "inventory-cache": observed["Absent"]["cached-inventory"],
        "workflow-recommendation": observed["Absent"]["workflow"],
    }
    assert observed["DescriptorHash"] and observed["CacheBytes"] > 0
    assert observed["NoImplicitQueues"] == "explicit_production_consumers_required"
    assert observed["EntryDenied"] == "production_role_disabled"
    assert observed["ExplicitQueueCount"] == 4 and observed["OfflineCalls"] == 0
