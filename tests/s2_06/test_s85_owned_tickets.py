"""Bind S85 issue and redemption to the current owned package and asset fixture."""

from pathlib import Path
import subprocess

import pytest

from trx_support import read_observations


@pytest.mark.cer_assertion(
    "S206_REDEMPTION_RECHECKS_OWNED_LOCAL_PROJECT_BOUNDARY",
    "S206_REDEMPTION_RECHECKS_OWNED_LOCAL_PROJECT_DECISION",
    "S206_TICKET_ISSUANCE_CHECKS_ACTUAL_LOCAL_PROJECT_FIRST_BOUNDARY",
    "S206_TICKET_ISSUANCE_CHECKS_ACTUAL_LOCAL_PROJECT_FIRST_DECISION",
)
def test_ordinary_tickets_check_current_project_at_issue_and_read(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s85-results"
    results.mkdir()
    method = (
        "PhaseA.Platform.Tests.NodeIdentity.S85OwnedTicketTests."
        "OrdinaryTicketFamiliesRequireCurrentProjectAtIssueAndRead"
    )
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx",
         "--results-directory", str(results)],
        cwd=root, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150,
    )
    observed = read_observations(completed, results, method, "S206_S85_TICKETS:")
    assert observed["PositiveReads"] == 2
    assert observed["DeniedRoleOrNodeContexts"] == 2
