"""ADR-0061: retain original storage owners and verify the local authority callback."""
import re
from pathlib import Path
import pytest


def _uses_existing_hosted_runner(program):
    registrations = re.sub(r"\s+", "", program)
    service = "AddSingleton<IHostedProcessRunner"
    direct = service + ",HostedProcessRunner>()"
    with_cleanup_observer = (
        service + ">(services=>newHostedProcessRunner("
        "services.GetRequiredService<RunCancellationService>(),"
        "services.GetRequiredService<NodeProjectMetadata>(),runnerJobObserver))"
    )
    return registrations.count(service) == 1 and (
        direct in registrations or with_cleanup_observer in registrations
    )


@pytest.mark.cer_assertion(
    "S206_NAMED_PLATFORM_FUNCTIONS_KEEP_ACTUAL_ORIGINAL_OWNERS_BOUNDARY",
    "S206_NAMED_PLATFORM_FUNCTIONS_KEEP_ACTUAL_ORIGINAL_OWNERS_DECISION",
)
def test_named_platform_functions_keep_actual_original_owners():
    """ADR-0035 and ADR-0061: trace the current local storage and recovery wiring."""
    root = Path(__file__).resolve().parents[2]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    store = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8")
    workspace = (root / "PhaseA.Platform/Workspaces/WorkspaceStorageService.cs").read_text(encoding="utf-8")
    restore = (root / "PhaseA.Platform/Workspaces/RestoreService.cs").read_text(encoding="utf-8")
    owners = {
        "controlled runner and cancellation": (
            _uses_existing_hosted_runner(program)
            and "AddSingleton<RunCancellationService>()" in program
        ),
        "workspace storage through the original local metadata boundary": (
            "GetRequiredService<PhaseAMetadataStore>().CreateWorkspaceStorageService()" in program
            and "new CentralWorkspaceStorageBackend(_connectionString)" in store
            and "new SqliteConnection(_connectionString)" in workspace
        ),
        "restore through the existing route recovery owner": (
            "CreateRestoreService(new RouteRecoveryAuthorityResolver(connectionString))" in program
            and "new CentralRestoreBackend(_connectionString, routeAuthorityResolver, HasCurrentLocalRestoreAuthority)" in store
            and "_routeAuthorityResolver.Resolve(accountId, projectId)" in restore
            and "RecordRouteRecoveryEvidence(" in restore
        ),
    }
    missing = [name for name, observed in owners.items() if not observed]
    if missing:
        print("FAILURE_ID:S206_NAMED_PLATFORM_FUNCTIONS_KEEP_ACTUAL_ORIGINAL_OWNERS")
    assert not missing, missing


@pytest.mark.cer_assertion(
    "S206_NODE_FEATURE_PRESERVES_EXISTING_STACK_OWNERS_CONTROL",
    "S206_NODE_FEATURE_PRESERVES_EXISTING_STACK_OWNERS_RESULT",
)
def test_node_feature_preserves_existing_stack_owners():
    """ADR-0035/0037/0039/0061: trace the actual retained owners without runtime secrets."""
    import xml.etree.ElementTree as ET

    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    store = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8")
    workspace = (root / "PhaseA.Platform/Workspaces/WorkspaceStorageService.cs").read_text(encoding="utf-8")
    runner = (root / "PhaseA.Platform/Runs/HostedProcessRunner.cs").read_text(encoding="utf-8")
    project = ET.parse(root / "PhaseA.Platform/PhaseA.Platform.csproj").getroot()
    controlled = (root / "docs/adr/ADR-0035-phase-controlled-runner-workspace-execution.md").read_text(encoding="utf-8")
    shared = (root / "docs/adr/ADR-0037-phase-shared-llm-codex-entrypoints.md").read_text(encoding="utf-8")
    recovery = (root / "docs/adr/ADR-0039-phase-runtime-caddy-recovery.md").read_text(encoding="utf-8")

    startup = program.partition("var builder = WebApplication.CreateBuilder(args);")[2]
    identity = program.partition("var token = PhaseAAuth.ReadBearerOrHeaderToken(context.Request);")[2].partition("await next")[0]
    owners = {
        "metadata and local workspace storage": (
            project.findtext(".//TargetFramework") == "net8.0"
            and any(p.attrib.get("Include") == "Microsoft.Data.Sqlite" for p in project.findall(".//PackageReference"))
            and "DataSource = options.MetadataDatabasePath" in startup
            and "new CentralWorkspaceStorageBackend(_connectionString)" in store
            and "new SqliteConnection(_connectionString)" in workspace
        ),
        "existing central authentication": (
            "PhaseAAuth.HashTokenForStorage(token)" in identity
            and "GetCurrentNodeProjectionAsync(CurrentRequestContext(context)" in program
            and "Current central authentication continues" in requirements
        ),
        "shared controlled execution": (
            _uses_existing_hosted_runner(startup)
            and "AddSingleton<ILlmRouteEngine, LlmRouteEngine>()" in startup
            and "LlmRouteEngine" in shared and "- Status: Accepted" in shared
        ),
        "retained timeout and cleanup owners": (
            "MonitorTimeoutsAsync(" in runner
            and "await _cleanupProcess(process)" in runner
            and "A detectable process cleanup failure blocks reuse" in controlled
        ),
        "existing route and canonical runtime recovery": (
            "CreateRestoreService(new RouteRecoveryAuthorityResolver(connectionString))" in startup
            and "new CentralRestoreBackend(_connectionString, routeAuthorityResolver, HasCurrentLocalRestoreAuthority)" in store
            and "- Status: Accepted" in recovery
            and "Recovery checks local `/healthz` before public `/healthz`" in recovery
        ),
    }
    missing = [name for name, match in owners.items() if not match]
    if missing:
        print("FAILURE_ID:S206_NODE_FEATURE_PRESERVES_EXISTING_STACK_OWNERS")
    assert not missing, missing
