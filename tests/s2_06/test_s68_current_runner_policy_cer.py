"""Preserve the S68 local Runner assertions against current sealed evidence."""
from hashlib import sha256
import json
from pathlib import Path
import re

import pytest

from _s22_s68_current_evidence import CANDIDATE, managed_fact, native_checked, read_checked
from test_node_role_closure_cer import s60_scoped_grants, s60_clean_native_grants

ROOT = Path.cwd()
CREATION = "S206_S11_PROJECT_CREATION:"
COMMANDS = "S206_S13_ACTUAL_COMMAND_QUEUE:"
PHYSICAL = "S206_S44_ORDINARY_QUEUE:"
QUEUES = "S206_S11_QUEUE_OWNER_MATRIX:"


def local_policy_observations():
    return CANDIDATE, {marker: managed_fact(marker) for marker in (CREATION, COMMANDS, PHYSICAL, QUEUES)}


def grants():
    declared = managed_fact("S206_S27_ORDINARY_GRANTS:")
    native = json.loads(native_checked("S68/result.json"))
    cleanup = json.loads(native_checked("S68/verified-cleanup.v1.json"))
    test = json.loads(native_checked("S68/cleanup.json"))
    dispatch = json.loads(native_checked("S68/dispatch.json"))
    assert native["candidateAssemblySha256"] == dispatch["candidate"] == CANDIDATE
    assert native["machine"] == dispatch["machine"] == "CHATGPT"
    assert dispatch["action"] == "single-owned-runner-grant-observation"
    return declared, native, cleanup, test


def _scope(current_grants):
    """ADR-0061 AD14: compare project grant declarations with the actual isolated Windows token."""
    declared, native, cleanup, test = current_grants
    expected_env = {
        "run-local-hard-checks": {"GODOT_BIN"},
        "project-health-scan": {"GODOT_BIN"},
        "run-prototype-workflow": {
            "GODOT_BIN", "PHASEA_CODEX_DEFAULT_MODEL", "PHASEA_CODEX_REASONING_EFFORT",
        },
    }
    scopes = {row["operation"]: row for row in declared["commandScopes"]}
    properties = set(declared["executionProperties"])
    allowed_project = (
        len(scopes) == len(declared["commandScopes"]) == len(expected_env)
        and scopes.keys() == expected_env.keys()
        and all(row["WorkingDirectory"] == declared["project"] and not row["protectedMetadataPassed"]
                and set(row["environmentNames"]) <= expected_env[name] for name, row in scopes.items())
        and not properties & {
            "MetadataDatabasePath", "AdminTokenHash", "TicketSigningSecret",
            "WebPreviewSigningSecret", "HostedContextSigningKeyRing",
        }
        and declared["scope"]["WorkspaceRoot"] == declared["project"]
        and declared["scope"]["LowPrivilegeRequired"] and declared["scope"]["JobObjectRequired"]
        and declared["scope"]["NtfsAclRequired"]
    )
    candidate = sha256((ROOT / "logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll").read_bytes()).hexdigest()
    valid = (
        allowed_project and native["candidateAssemblySha256"] == candidate
        and native["result"] == "passed" and s60_scoped_grants(native)
        and s60_clean_native_grants(cleanup, test)
    )
    if not valid:
        print("FAILURE_ID:S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES")
    assert valid


def check_launch_composition():
    def source(name):
        return (ROOT / "PhaseA.Platform" / name).read_text(encoding="utf-8-sig")

    program = source("Program.cs")
    assert "AddSingleton<IProjectRunnerProvisioner, WindowsProjectRunnerProvisioner>()" in program
    [runner_services] = re.findall(r"AddSingleton<IHostedProcessRunner>\(services => new HostedProcessRunner\((.*?)\)\);",
                                   program, re.DOTALL)
    assert "GetRequiredService<NodeProjectMetadata>()" in runner_services

    provision_call = source("Projects/ProjectCreationService.cs")
    assert re.search(r"DemandCurrent\(accountId, projectId, write: true\);\s*"
                     r"_runnerProvisioner\?\.Provision\(accountId, projectId, layout\);", provision_call)
    provision = source("Projects/WindowsProjectRunnerProvisioner.cs")
    assert (provision.index("if (layout != expected)") < provision.index("RequireNoReparsePoint(")
            < provision.index("CreateLocalUser(userName, password)") < provision.index("PrepareWorkspace(descriptor)")
            < provision.index("HasExpectedWorkspaceSecurity(descriptor)"))

    runner = source("Runs/HostedProcessRunner.cs").split("public async Task<HostedProcessResult> RunAsync(", 1)[1]
    assert (runner.index("TryGetWorkspaceDescriptor(command.WorkingDirectory")
            < runner.index("_authority.DemandCurrent(projectBinding.AccountId,projectBinding.ProjectId,write:true)")
            < runner.index("startInfo.Environment.Clear()") < runner.index("HasExpectedWorkspaceSecurity(")
            < runner.index("WindowsIsolatedProcess.Start("))
    store = source("Data/PhaseAMetadataStore.cs")
    assert "if(!_options.ProductionRoleEnabled)" in store and "if(requireProduction)DemandNodeCapability();" in store
    assert "projects WHERE id=$project AND account_id=$account AND node_id=$node;" in store

    isolation = source("Security/RunnerIsolationPolicy.cs")
    assert "candidate.StartsWith(root + Path.DirectorySeparatorChar" in isolation
    assert "!persisted.JobObjectRequired || !persisted.NtfsAclRequired" in isolation
    assert "string.IsNullOrWhiteSpace(persisted.SecurityDescriptor)" in isolation


@pytest.mark.cer_assertion(
    "S206_NATIVE_LAUNCH_USES_CURRENT_APPROVED_LOCAL_PROJECT_CONTEXT_BOUNDARY",
    "S206_NATIVE_LAUNCH_USES_CURRENT_APPROVED_LOCAL_PROJECT_CONTEXT_DECISION",
)
def test_native_launch_uses_current_approved_local_project_context():
    s36_policy = managed_fact("S206_S36_LOCAL_POLICY:")
    current_grants = grants()
    candidate, local = local_policy_observations()
    assert s36_policy["productAssemblySha256"] == candidate
    assert s36_policy["runnerStatus"] == 403
    assert s36_policy["runnerOutputEmpty"] and s36_policy["runnerRejectedAtAuthority"]
    creation = local[CREATION]
    assert creation["ownedProject"] and creation["expectedWorkspace"]
    assert creation["entryFailure"] == "production_role_disabled"
    assert creation["entrySeederCalls"] == creation["entryProvisionerCalls"] == creation["runCount"] == 0
    assert creation["databaseUnchanged"] and creation["workspaceUnchanged"]

    families = {"tdd", "scene", "chapter2"}
    modes = {"entry-only": "production_role_disabled", "stopped-after-wait": "production_admission_closed",
             "owned-after-wait": None}
    rows = local[COMMANDS]
    assert len(rows) == len(families) * len(modes)
    assert {(row["Family"], row["Mode"]) for row in rows} == {(family, mode) for family in families for mode in modes}
    for row in rows:
        allowed = row["Mode"] == "owned-after-wait"
        assert row["Refusal"] == modes[row["Mode"]]
        assert row["Status"] == ("succeeded" if allowed else None)
        assert row["SeedCalls"] == row["RunnerCalls"] == int(allowed)
        assert row["Waited"] is (row["Mode"] != "entry-only")

    physical = {row["label"]: row for row in local[PHYSICAL]}
    assert physical.keys() == {"matched", "home", "project", "actual"}
    for label, row in physical.items():
        allowed = label == "matched"
        assert (row["denial"] is None) is allowed
        assert row["admitted"] == row["reads"] == row["executions"] == int(allowed)
        assert row["serviceRequests"] == 0 and row["unchanged"]

    check_launch_composition()
    _scope(current_grants)
