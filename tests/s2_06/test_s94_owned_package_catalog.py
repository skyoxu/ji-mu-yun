"""Bind S94 to the production package and preview catalog in an owned fixture."""

from pathlib import Path
import subprocess

import pytest

from trx_support import read_observations


@pytest.mark.cer_assertion(
    "S206_LIST_ROUTES_CHECK_CURRENT_LOCAL_PROJECT_BEFORE_READ_BOUNDARY",
    "S206_LIST_ROUTES_CHECK_CURRENT_LOCAL_PROJECT_BEFORE_READ_DECISION",
)
def test_catalog_checks_current_local_project_before_listing(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s94-results"
    results.mkdir()
    method = (
        "PhaseA.Platform.Tests.NodeIdentity.S94PackageListingTests."
        "CatalogListsOnlyForCurrentLocalProductionOwner"
    )
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx",
         "--results-directory", str(results)],
        cwd=root, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
    )
    observed = read_observations(completed, results, method, "S206_S94_CATALOG:")
    assert observed["FileName"] == "fixture-v0.1.20261213.001.zip"
    assert observed["SizeBytes"] == len(b"Disposable package catalog fixture.")
    assert observed["PreviewStatus"] == "queued"
    assert observed["OwnerDenial"] and observed["NodeDenial"]
    assert observed["RoleDenial"] == "production_role_disabled"
