"""Bind the ADR-0061 creation stages to owned local fixtures and production guard placement."""

import re
from pathlib import Path
import subprocess

import pytest

from test_node_role_closure_cer import (
    test_creation_and_import_gate_before_ordinary_admission as _creation_admission,
)
from trx_support import read_observations


CASE_CLASS = "PhaseA.Platform.Tests.NodeIdentity."


def read_creation_observation(tmp_path, test, prefix):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s72-results"
    results.mkdir()
    method = CASE_CLASS + test
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx",
         "--results-directory", str(results)],
        cwd=root, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180,
    )
    return read_observations(completed, results, method, prefix)


@pytest.mark.cer_assertion(
    "S206_CREATION_AND_IMPORT_CHECK_PHYSICAL_AUTHORITY_BEFORE_SEED_BOUNDARY",
    "S206_CREATION_AND_IMPORT_CHECK_PHYSICAL_AUTHORITY_BEFORE_SEED_DECISION",
    "S206_CREATION_IMPORT_AND_LIMITER_USE_CURRENT_AUTHORITY_BEFORE_METADATA_BOUNDARY",
    "S206_CREATION_IMPORT_AND_LIMITER_USE_CURRENT_AUTHORITY_BEFORE_METADATA_DECISION",
)
def test_creation_and_import_keep_current_authority_before_effects(tmp_path):
    _creation_admission(tmp_path)


@pytest.mark.cer_assertion(
    "S206_ROLE_CHANGE_COMPENSATES_ORDINARY_FIXTURE_ALLOCATIONS_BOUNDARY",
    "S206_ROLE_CHANGE_COMPENSATES_ORDINARY_FIXTURE_ALLOCATIONS_DECISION",
)
def test_provisioning_denial_compensates_new_fixture_resources(tmp_path):
    observed = read_creation_observation(
        tmp_path,
        "S72WorkspaceCompensationTests.CreationCompensatesDisposableWorkspaceAfterProvisioningDenial",
        "S206_S72_DISPOSABLE_COMPENSATION:",
    )
    assert observed == {
        "ControlApproved": 1,
        "DeniedNativeAdapterCalls": 0,
        "SeedCalls": 1,
        "Denial": "production_role_disabled",
        "FailureRecorded": True,
        "PreviousProjectRetained": True,
    }


def _publication_guarded_in_creation_service(source):
    creation = source.split("public async Task<ProjectCreationResult> CreateProjectAsync(", 1)[1]
    creation = creation.split("private async Task RecordGameTypeMatchRecordBestEffortAsync(", 1)[0]
    creation = re.sub(r"/\*.*?\*/|//[^\n]*", "", creation, flags=re.S)
    current_project = re.compile(
        r"_metadataStore\.DemandCurrent\(\s*(?:accountId\s*:\s*)?accountId\s*,\s*"
        r"(?:projectId\s*:\s*)?projectId\s*,\s*write\s*:\s*true\s*\)\s*;"
    )
    seed = creation.index("_workspaceSeeder.EnsureSeeded(")
    provision = creation.index("_runnerProvisioner?.Provision(", seed)
    return current_project.search(creation, seed, provision) is not None


@pytest.mark.cer_assertion(
    "S206_CREATION_CHECKS_EACH_REACHED_STAGE_BEFORE_EFFECTS_BOUNDARY",
    "S206_CREATION_CHECKS_EACH_REACHED_STAGE_BEFORE_EFFECTS_DECISION",
)
def test_creation_rechecks_current_project_before_runner_handoff(tmp_path):
    observed = read_creation_observation(
        tmp_path, "NodeRoleClosureTests.S3OrdinaryCreationAfterHostWait", "S206_S3_CREATION_WAIT:",
    )
    cases = {item["mode"]: item for item in observed}
    assert cases.keys() == {"connected", "role-closed", "disconnected"}
    control = cases["connected"]
    assert control["succeeded"] and control["ownerMatches"] and control["projectDelta"] == 1
    assert control["seedCalls"] == control["provisionCalls"] == 1
    assert cases["role-closed"]["denial"] == "production_admission_closed"
    assert cases["disconnected"]["cancelled"] is True
    for state in ("role-closed", "disconnected"):
        assert all(cases[state][counter] == 0 for counter in ("projectDelta", "runDelta", "seedCalls", "provisionCalls"))
        assert cases[state]["slotReleased"] and cases[state]["workspaceUnchanged"]

    root = Path(__file__).resolve().parents[2]
    source = (root / "PhaseA.Platform/Projects/ProjectCreationService.cs").read_text(encoding="utf-8-sig")
    # Source-only check at the native boundary. The fixture never exercises a rejected
    # call against the Windows provisioner or changes an operating-system identity.
    guard_found = _publication_guarded_in_creation_service(source)
    if not guard_found:
        print("FAILURE_ID:S206_CREATION_CHECKS_EACH_REACHED_STAGE_BEFORE_EFFECTS")
    assert guard_found, "The creation service has no current project permission check at Runner handoff."
