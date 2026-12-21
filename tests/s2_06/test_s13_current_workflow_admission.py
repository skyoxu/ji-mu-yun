"""ADR-0061 AD19/20: verify ordinary workflow admission and rechecks after queue wait."""

import os
from pathlib import Path
import subprocess
from tempfile import mkdtemp

import pytest

from test_node_persistence_cer import test_current_route_recovery_keeps_original_execution_owners as check_route_owners
from trx_support import read_observations


ROLE_CASE = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests."
COMMAND_CASE = (
    "PhaseA.Platform.Tests.NodeIdentity.S13CommandAdmissionTests."
    "ActualCommandAndBootstrapConsumersRecheckCurrentRole"
)
EXPECTED_DIRECT = {
    "workflow-run", "workflow-queue", "workflow-gdd", "workflow-repair", "workflow-validate",
    "workflow-validate-skeleton", "workflow-progress", "quick-fix", "ui-optimization", "iteration-goal",
    "feedback-iteration", "gdd-create", "gdd-read", "gdd-outline-read", "gdd-outline-export",
    "question-form", "skill-action", "chat", "route-artifacts",
}


def observe(results, case, prefix):
    repository = Path(__file__).resolve().parents[2]
    fixture = Path(mkdtemp(prefix="s13-", dir=repository / "logs"))
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--configuration", "Debug", "-p:BuildProjectReferences=false", "--filter", f"FullyQualifiedName={case}",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=repository, shell=False, check=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
        env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(fixture), "PHASEA_SNAPSHOT_KEY_ROOT": str(fixture / "keys")},
    )
    return read_observations(completed, results, case, prefix)


@pytest.mark.cer_assertion(
    "S206_WORKFLOW_CONSUMERS_RECHECK_AFTER_WAIT_CONTROL",
    "S206_WORKFLOW_CONSUMERS_RECHECK_AFTER_WAIT_RESULT",
)
def test_workflow_consumers_recheck_after_wait(tmp_path):
    direct = observe(tmp_path / "entry", ROLE_CASE + "S24EntryOnlyWorkflowAndContentObservations",
                     "S206_S24_WORKFLOW_AND_CONTENT_ROLES:")
    commands = observe(tmp_path / "commands", COMMAND_CASE, "S206_S13_ACTUAL_COMMAND_QUEUE:")
    ready = observe(tmp_path / "ready", ROLE_CASE + "S43DispatchUsesCurrentFactsAfterOrdinaryWait",
                    "S206_S43_DISPATCH_CURRENT:")

    assert direct["ownedRouteReadControl"] and direct["fixtureDatabaseUnchanged"], direct
    assert set(direct["decisions"]) == EXPECTED_DIRECT, direct
    assert set(direct["decisions"].values()) == {"production_role_disabled"}, direct
    assert all(direct[name] == 0 for name in ("seederCalls", "runnerCalls", "modelCalls", "networkCalls")), direct
    modes = {
        "entry-only": ("production_role_disabled", 0),
        "owned-after-wait": (None, 1),
        "stopped-after-wait": ("production_admission_closed", 0),
    }
    assert len(commands) == 9 and {
        (row["Family"], row["Mode"]) for row in commands
    } == {(family, mode) for family in ("tdd", "scene", "chapter2") for mode in modes}, commands
    for row in commands:
        denial, effects = modes[row["Mode"]]
        assert (row["Refusal"], row["SeedCalls"], row["RunnerCalls"]) == (denial, effects, effects), row
        assert row["Waited"] is (row["Mode"] != "entry-only"), row
        assert row["IterationPlanDenied"] is (row["Mode"] == "entry-only"), row
        assert row["Status"] == ("succeeded" if effects else None), row

    decisions = {
        "matching": None,
        "role": "production_admission_closed",
        "home": "current_node_authority_required",
        "project": "project_ownership_mismatch",
        "node": "node_binding_unavailable",
    }
    assert len(ready) == len(decisions) and {row["mode"] for row in ready} == set(decisions), ready
    for row in ready:
        allowed = row["mode"] == "matching"
        assert row["waitingCount"] == 1 and row["drained"] and row["homeUnchanged"], row
        assert row["denial"] == decisions[row["mode"]], row
        assert row["beforeCheck"] == row["beforeCall"] == int(allowed), row
        assert row["result"] == (1 if allowed else None), row
    check_route_owners()
