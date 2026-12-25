"""ADR-0061 AD25: verify an ordinary notice stays separate from private fixture data."""
from pathlib import Path
import subprocess

from trx_support import read_observations

pytest_plugins = ["trx_support"]


def test_s44_notice_keeps_private_fixture_values_out_of_rows_and_readback(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S44NoticePersistenceTests.OrdinaryNoticeKeepsFixturePrivateValuesOutOfFactsAndProjection"
    results = tmp_path / "trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S44_NOTICE_PERSISTENCE:")
    assert observed == {
        "literalInFact": True,
        "literalInReadback": True,
        "projectionShape": ["change_ref", "change_revision", "is_visible", "node_id", "notice_id", "source_revision"],
        "projectedRevision": 1,
        "projectedChange": "ordinary-review",
        "factExcludesPrivateFixtureValues": True,
        "projectionExcludesPrivateFixtureValues": True,
        "readbackIsFreeOfPrivateValues": True,
        "outsideAudienceAbsent": True,
        "readDidNotWrite": True,
        "privateNoteUnchanged": True,
    }
