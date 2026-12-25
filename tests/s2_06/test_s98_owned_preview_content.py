"""Bind S98 to the owned package and preview content readers."""

from pathlib import Path
import subprocess

import pytest

from trx_support import read_observations


@pytest.mark.cer_assertion(
    "S206_ALL_CONTENT_READS_RESOLVE_LOCAL_PROJECT_AND_ROLE_BEFORE_BYTES_BOUNDARY",
    "S206_ALL_CONTENT_READS_RESOLVE_LOCAL_PROJECT_AND_ROLE_BEFORE_BYTES_DECISION",
)
def test_package_and_preview_content_require_current_production_context(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s98-results"
    results.mkdir()
    method = (
        "PhaseA.Platform.Tests.Readback.ProjectWebPreviewServiceTests."
        "OwnedPackageAndPreviewContentRequireCurrentLocalProductionContext"
    )
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx",
         "--results-directory", str(results)],
        cwd=root, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150,
    )
    observed = read_observations(completed, results, method, "S206_S98_SCOPED_CONTENT:")
    assert observed["PackageBytes"] > 0
    assert observed["PreviewFiles"] == ["index.html", "index.js"]
    assert observed["ConverterCalls"] == 1
