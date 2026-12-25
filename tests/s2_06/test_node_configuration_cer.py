from pathlib import Path
import re

import pytest


@pytest.mark.cer_assertion(
    "S206_CROSS_PLAN_OWNER_MAP_RETAINS_COUNT_BUDGET_COPY_AND_NOTICE_SCOPE_BOUNDARY",
    "S206_CROSS_PLAN_OWNER_MAP_RETAINS_COUNT_BUDGET_COPY_AND_NOTICE_SCOPE_DECISION",
)
def test_cross_plan_owner_map_retains_count_budget_copy_and_notice_scope():
    """ADR-0061: trace the four scoped contracts to their current owners."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(
        encoding="utf-8"
    )
    deferred = requirements.split("## Deferred\n", 1)[1].split("\n## ", 1)[0]
    documented_owners = {
        "physical count and measured readiness": (
            "S2-03A owns real capacity measurements/readiness references",
            "Current invalid-measurement and unchanged-budget rules already bind here",
        ),
        "execution and cache budgets": ("S2-03B cache/queue/game budgets",),
        "copy integration and provenance": (
            "S2-01/04A/05 own real approved-source consumer/query/copy integration",
            "S2-02 actual provenance connection",
        ),
        "local notice versus full notice product and service protocol": (
            "S2-04C owns the full persisted notification",
            "S3-03 owns authenticated service increments",
            "S2-06 AC09 local fact/projection/read-state contract remains required now",
        ),
    }
    missing = {
        label: [clause for clause in clauses if clause not in deferred]
        for label, clauses in documented_owners.items()
        if any(clause not in deferred for clause in clauses)
    }

    options = (root / "PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs").read_text(
        encoding="utf-8"
    )
    composition = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    metadata = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8")
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(
        encoding="utf-8"
    )
    library = (root / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(
        encoding="utf-8"
    )

    current_owners = {
        "physical node without a measured readiness claim": re.search(
            r"return new LocalNodeCapacityReadback\(\s*NodeId!\s*,\s*online\s*,"
            r"\s*AcceptNewAccounts!\.Value\s*,\s*false\s*,\s*null\s*,\s*null\s*\)",
            options,
        ),
        "separate configured execution budgets": re.search(
            r"new ProjectCreationConcurrencyLimiter\(\s*options\.MaxConcurrentProjectCreations"
            r"\s*,\s*options\.MaxConcurrentProjectCreationsPerAccount\s*\)",
            composition,
        ) and re.search(r"CreateOwnedRunnerQueue\([^;]*options\.MaxConcurrentOtherRuns", composition),
        "existing approved-source and local copy owners": (
            "AddSingleton<NodeApprovedSourceReader>" in composition
            and "record NodeApprovedSourceRef" in inventory
            and "Task<NodeApprovedSourceCopy> CopyAsync(" in library
            and re.search(r"record NodeApprovedSourceCopy\([^;]*ActualContentHash[^;]*RunId", library)
        ),
        "current local notice facts and state owners": (
            re.search(
                r"if\s*\(options\.EntryRoleEnabled\)\s*builder\.Services"
                r"\.AddSingleton<CentralNoticePublisher>",
                composition,
            )
            and re.search(
                r"if\s*\(options\.ProductionRoleEnabled\)\s*builder\.Services"
                r"\.AddSingleton<NodeNoticeReader>",
                composition,
            )
            and "CreateNoticePublisher() => new(PublishNoticeAsync)" in metadata
            and "CreateNoticeReader() => new(ReadNoticesAsync,MarkNoticeReadAsync)" in metadata
        ),
    }
    mismatched = [label for label, owner in current_owners.items() if not owner]
    if missing or mismatched:
        print("FAILURE_ID:S206_CROSS_PLAN_OWNER_MAP_RETAINS_COUNT_BUDGET_COPY_AND_NOTICE_SCOPE")
    assert not missing, missing
    assert not mismatched, mismatched


@pytest.mark.cer_assertion(
    "S206_AUTHORING_SOURCES_DO_NOT_SELECT_LIVE_ENDPOINTS_OR_SECRETS_BOUNDARY",
    "S206_AUTHORING_SOURCES_DO_NOT_SELECT_LIVE_ENDPOINTS_OR_SECRETS_DECISION",
)
def test_authoring_sources_do_not_select_live_endpoints_or_secrets():
    """ADR-0061: inspect configuration provenance without reading any runtime values."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(
        encoding="utf-8"
    )
    loader = (root / "PhaseA.Platform/Configuration/PhaseAPlatformOptionsLoader.cs").read_text(
        encoding="utf-8"
    )
    options = (root / "PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs").read_text(
        encoding="utf-8"
    )
    composition = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    configured_provider = (
        re.search(
            r"public static PhaseAPlatformOptions FromEnvironment\(\)\s*\{\s*"
            r"return Load\(Environment\.GetEnvironmentVariable"
            r"(?:,\s*requireEndpointPurposes:\s*true)?\);",
            loader,
        ) is not None
        and "PhaseAPlatformOptionsLoader.FromEnvironment();" in composition
    )
    listener_uses_configuration = (
        re.search(r"var appBindUrl\s*=\s*ValidateAbsoluteUrl\(GetString\(get,", loader)
        and any(
            call in composition
            for call in ("app.Run(options.AppBindUrl)", "await app.RunAsync(options.AppBindUrl)")
        )
    )
    signing_uses_configuration = (
        re.search(r"var ticketSigningSecret\s*=\s*GetOptionalString\(get,", loader)
        and re.search(r"var webPreviewSigningSecret\s*=\s*GetOptionalString\(get,", loader)
        and "var hostedContextSigningKeyRing = ParseHostedContextSigningKeyRing(get);" in loader
        and "new(source.TicketSigningSecret)" in options
        and "new NodeTicketSigner(source.WebPreviewSigningSecret)" in options
    )
    document_is_non_selecting = (
        "No live bind address or runtime secret is selected by this document." in requirements
        and "windows-vdd-input-read-roles.md" not in loader
        and "windows-vdd-input-read-roles.md" not in composition
    )
    if not all((document_is_non_selecting, configured_provider, listener_uses_configuration,
                signing_uses_configuration)):
        print("FAILURE_ID:S206_AUTHORING_SOURCES_DO_NOT_SELECT_LIVE_ENDPOINTS_OR_SECRETS")
    assert document_is_non_selecting
    assert configured_provider and listener_uses_configuration and signing_uses_configuration


@pytest.mark.cer_assertion(
    "S206_NET_AND_PROTECTED_LOCAL_STORAGE_HAVE_CURRENT_SOURCE_AND_SCHEMA_EVIDENCE_BOUNDARY",
    "S206_NET_AND_PROTECTED_LOCAL_STORAGE_HAVE_CURRENT_SOURCE_AND_SCHEMA_EVIDENCE_DECISION",
)
def test_net_and_protected_local_storage_have_current_source_and_schema_evidence(tmp_path):
    """ADR-0061: query the exact existing in-memory schema witness on the built stack."""
    import json
    import subprocess
    import xml.etree.ElementTree as ET

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    project = ET.parse(root / "PhaseA.Platform/PhaseA.Platform.csproj").getroot()
    lock = json.loads((root / "PhaseA.Platform/packages.lock.json").read_text(encoding="utf-8"))
    sqlite_pins = {
        name: entry["resolved"]
        for name, entry in lock["dependencies"]["net8.0"].items()
        if "sqlite" in name.lower()
    }
    results = tmp_path / "stack-trx"
    results.mkdir()
    process = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "-p:RestoreLockedMode=true", "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.StackPinsAndWindowsConstraintsPreserved",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=360,
    )
    actual = read_observations(
        process, results,
        "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.StackPinsAndWindowsConstraintsPreserved",
        "S206_STACK:",
    )
    if actual.get("schema") != "s206.built-stack.v1" or not actual.get("depsSha256"):
        raise RuntimeError("The built stack witness is absent")
    checks = {
        "current application and built target are .NET 8": (
            project.attrib.get("Sdk") == "Microsoft.NET.Sdk.Web"
            and project.findtext(".//TargetFramework") == "net8.0"
            and actual["framework"].startswith(".NET 8.")
            and actual["platform"]["target"] == ".NETCoreApp,Version=v8.0"
            and actual["aspnet"]["version"].startswith("8.")
        ),
        "locked SQLite dependencies match what was built": (
            set(actual["sqliteLibraries"]) == {f"{name}/{pin}" for name, pin in sqlite_pins.items()}
            and actual["sqlite"]["productVersion"] == sqlite_pins["Microsoft.Data.Sqlite"]
        ),
        "the existing schema owner exercised the real isolated SQLite provider": (
            actual["schemaOwnerAssembly"] == actual["platform"]["identity"]
            and actual["builtAssemblyIdentity"] == actual["platform"]["identity"]
            and actual["schemaAccountsTables"] == 1
            and actual["databases"] == [{"name": "main", "file": ""}]
            and bool(actual["engineVersion"])
        ),
    }
    if not all(checks.values()):
        print("FAILURE_ID:S206_NET_AND_PROTECTED_LOCAL_STORAGE_HAVE_CURRENT_SOURCE_AND_SCHEMA_EVIDENCE")
    assert all(checks.values()), [name for name, ok in checks.items() if not ok]


@pytest.fixture
def s32_sources():
    root = Path(__file__).resolve().parents[2]
    return {
        label: (root / path).read_text(encoding="utf-8")
        for label, path in {
            "requirements": "docs/requirements/s2-06/windows-vdd-input-read-roles.md",
            "adr": "docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md",
            "schema": "PhaseA.Platform/Data/SqliteMetadataSchema.cs",
            "store": "PhaseA.Platform/Data/PhaseAMetadataStore.cs",
            "program": "PhaseA.Platform/Program.cs",
        }.items()
    }


@pytest.mark.cer_assertion(
    "S206_AUTHORING_RESOLVES_COMPATIBLE_STORAGE_PROJECTION_AND_READBACK_DECISIONS_BOUNDARY",
    "S206_AUTHORING_RESOLVES_COMPATIBLE_STORAGE_PROJECTION_AND_READBACK_DECISIONS_DECISION",
)
def test_authoring_resolves_compatible_storage_projection_and_readback_decisions(s32_sources):
    sources = s32_sources
    minimum = sources["requirements"].partition("## Minimum persistence choice")[2]
    minimum = minimum.partition("## Additive test binding and recovery")[0]
    choices = {
        "existing local database and additive schema owner": (
            "SqliteMetadataSchema.InitializeAsync" in minimum
            and "connection.BeginTransaction()" in sources["schema"]
            and "CREATE TABLE IF NOT EXISTS node_binding" in sources["schema"]
        ),
        "minimal local projection and central account update": (
            "account_id" in minimum and "authority revision" in minimum
            and "CREATE TABLE IF NOT EXISTS account_node_projections" in sources["schema"]
            and "authority_revision" in sources["schema"]
        ),
        "current scoped readback": (
            "trusted home reader exposes only current self or explicit admin scope" in minimum
            and 'app.MapGet("/api/session"' in sources["program"]
            and "ReadLocalNodeCapacity" in sources["program"]
        ),
    }
    if not all(choices.values()):
        print("FAILURE_ID:S206_AUTHORING_RESOLVES_COMPATIBLE_STORAGE_PROJECTION_AND_READBACK_DECISIONS")
    assert all(choices.values()), [label for label, ok in choices.items() if not ok]


@pytest.mark.cer_assertion(
    "S206_BOUNDED_BASELINE_INVENTORY_IS_CONTEXT_AND_CURRENT_CALLERS_OWN_VERIFICATION_BOUNDARY",
    "S206_BOUNDED_BASELINE_INVENTORY_IS_CONTEXT_AND_CURRENT_CALLERS_OWN_VERIFICATION_DECISION",
)
def test_bounded_baseline_inventory_is_context_and_current_callers_own_verification(s32_sources):
    sources = s32_sources
    inventory = sources["requirements"].partition("## Existing consumer families")[2]
    baseline_only = (
        "fixed HEAD" in sources["requirements"]
        and "No runtime behavior has been proved by reading this table." in inventory
    )
    current_owners = {
        "physical identity": ("NodeId", sources["program"]),
        "queue registration": ("CreateOwnedRunnerQueue", sources["program"]),
        "SQLite schema and persisted binding": ("CREATE TABLE IF NOT EXISTS node_binding", sources["schema"]),
        "production store boundary": ("DemandPersistedNodeBinding()", sources["store"]),
    }
    missing = [claim for claim, (symbol, file) in current_owners.items() if symbol not in file]
    if not baseline_only or missing:
        print("FAILURE_ID:S206_BOUNDED_BASELINE_INVENTORY_IS_CONTEXT_AND_CURRENT_CALLERS_OWN_VERIFICATION")
    assert baseline_only
    assert not missing, missing


@pytest.mark.cer_assertion(
    "S206_INCOMPATIBLE_AUTHORITY_AND_API_REQUIREMENTS_ARE_EXPLICIT_BOUNDARY",
    "S206_INCOMPATIBLE_AUTHORITY_AND_API_REQUIREMENTS_ARE_EXPLICIT_DECISION",
)
def test_incompatible_authority_and_api_requirements_are_explicit(s32_sources):
    sources = s32_sources
    policy = sources["requirements"].partition("## Architecture and delivery handoff")[2]
    policy = policy.partition("\n## ")[0]
    contradiction_rule = (
        "A real authority contradiction or incompatible API change must be surfaced"
        in policy and "it cannot weaken an FR/AC" in policy
    )
    current_scoped_authority = (
        "accepted for the approved implementation scope" in sources["adr"]
        and "restricted project/projection interfaces" in sources["adr"]
        and "AddSingleton<NodeProjectMetadata>" in sources["program"]
        and "CreateRestoreService(" in sources["store"]
        and "DemandNodeCapability()" in sources["store"]
    )
    if not (contradiction_rule and current_scoped_authority):
        print("FAILURE_ID:S206_INCOMPATIBLE_AUTHORITY_AND_API_REQUIREMENTS_ARE_EXPLICIT")
    assert contradiction_rule
    assert current_scoped_authority


@pytest.mark.cer_assertion(
    "S206_HANDOFF_TRACES_EACH_INHERITED_RULE_TO_EXACT_APPROVED_ADR_OWNER_BOUNDARY",
    "S206_HANDOFF_TRACES_EACH_INHERITED_RULE_TO_EXACT_APPROVED_ADR_OWNER_DECISION",
)
def test_handoff_traces_each_inherited_rule_to_exact_approved_adr_owner():
    """ADR-0061: compare the inherited source links with the current accepted decisions."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    index = (root / "docs/architecture/ADR_INDEX_PHASE.md").read_text(encoding="utf-8")
    accepted_index = index.partition("## Accepted\n")[2].partition("\n## ")[0]
    adr_paths = {
        "runner": "docs/adr/ADR-0035-phase-controlled-runner-workspace-execution.md",
        "cache": "docs/adr/ADR-0044-knowledge-projection-authority-e2-hosted-context-envelope.md",
        "scope": "docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md",
    }
    adrs = {key: (root / path).read_text(encoding="utf-8") for key, path in adr_paths.items()}
    docs = {
        "workspace": (root / "docs/architecture/phase-service/hosted-workspaces-and-artifacts.md").read_text(encoding="utf-8"),
        "recovery": (root / "docs/architecture/phase-service/prototype-routes-and-recovery.md").read_text(encoding="utf-8"),
    }
    runner = adrs["runner"]
    cache = adrs["cache"]
    scope = adrs["scope"]
    traced = {
        "all cited decisions resolve to their accepted originals": all(
            path in accepted_index and "- Status: Accepted" in adrs[key]
            for key, path in adr_paths.items()
        ),
        "execution and cleanup ownership": (
            "| Shared execution and recovery | ADR-0035 / ADR-0036 / ADR-0037 / ADR-0039 |" in requirements
            and "Heavy runner execution is serialized per project" in runner
            and "A detectable process cleanup failure blocks reuse" in runner
            and "Authorized cancellation/verified cleanup" in requirements
        ),
        "derived cache and current lifecycle ownership": (
            "| Derived cache/domain/lifecycle separation | ADR-0044 |" in requirements
            and "Knowledge Projection is always `derived_cache`" in cache
            and "are separate lifecycle instances" in cache
        ),
        "the scoped addendum retains prior workspace, restore and release authority": (
            "AD-1 through AD-13 remain in their original capability namespace" in scope
            and "generation-bound acceptance" in scope
            and "## Package version recovery" in docs["workspace"]
            and "## Recovery Authority Order" in docs["recovery"]
            and "no full React rebuild or Godot scope is added" in requirements
        ),
    }
    missing = [name for name, observed in traced.items() if not observed]
    if missing:
        print("FAILURE_ID:S206_HANDOFF_TRACES_EACH_INHERITED_RULE_TO_EXACT_APPROVED_ADR_OWNER")
    assert not missing, missing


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
            and "new CentralRestoreBackend(_connectionString,routeAuthorityResolver)" in store
            and "_routeAuthorityResolver.Resolve(accountId, projectId)" in restore
            and "RecordRouteRecoveryEvidence(" in restore
        ),
    }
    missing = [name for name, observed in owners.items() if not observed]
    if missing:
        print("FAILURE_ID:S206_NAMED_PLATFORM_FUNCTIONS_KEEP_ACTUAL_ORIGINAL_OWNERS")
    assert not missing, missing


@pytest.mark.cer_assertion(
    "S206_CANONICAL_RUNTIME_USES_LOCAL_RECOVERY_AND_SEPARATE_RELEASE_BOUNDARY",
    "S206_CANONICAL_RUNTIME_USES_LOCAL_RECOVERY_AND_SEPARATE_RELEASE_DECISION",
)
def test_canonical_runtime_uses_local_recovery_and_separate_release(tmp_path):
    """ADR-0039 and ADR-0061: compare the retained policy with the real, isolated parser."""
    import subprocess

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    runtime_adr = (root / "docs/adr/ADR-0039-phase-runtime-caddy-recovery.md").read_text(encoding="utf-8")
    runtime = (root / "docs/architecture/phase-service/runtime-caddy-and-recovery.md").read_text(encoding="utf-8")
    handoff = (root / "docs/workflows/phase-service-node-identity-and-roles.md").read_text(encoding="utf-8")
    composition = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    restore = (root / "PhaseA.Platform/Workspaces/RestoreService.cs").read_text(encoding="utf-8")

    results = tmp_path / "runtime-policy-trx"
    results.mkdir()
    process = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore", "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.O_3541A1914CAF",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=240,
    )
    observed = read_observations(
        process, results, "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.O_3541A1914CAF",
        "S206_SCOPE_BOUNDARY:",
    )
    if observed.get("case") != "O-3541A1914CAF" or observed.get("phaseServiceState") != "test":
        raise RuntimeError("The isolated configuration witness is absent")

    canonical = tuple(
        f"runtime/phase-a/{name}"
        for name in ("start-phasea.ps1", "ensure-phasea.ps1", "watch-phasea.ps1", "Caddyfile")
    )
    checks = {
        "accepted canonical runtime and local-first health order": (
            "- Status: Accepted" in runtime_adr
            and all(path in runtime_adr and path in runtime for path in canonical)
            and "Recovery checks local `/healthz` before public `/healthz`" in runtime_adr
            and "The app must be healthy locally before public proxy recovery" in runtime
        ),
        "current recovery composition retains the scoped restore owner": (
            "CreateRestoreService(new RouteRecoveryAuthorityResolver(connectionString))" in composition
            and "HasCurrentRouteAuthority(" in restore
        ),
        "existing HTTPS rule matches the actual parser observation": (
            observed.get("httpsAccepted") is True
            and observed.get("insecurePublicUrlRejected") is True
            and "HTTPS public smoke must pass" in runtime_adr
            and "Live secrets must come from host secret store or service environment" in runtime
        ),
        "test topology grants neither release nor a different deployment": (
            "This document grants no live mutation or release" in handoff
            and "test co-location cannot satisfy that condition" in requirements
            and "No provider/VM/container/cloud migration is selected" in requirements
        ),
    }
    failure = [name for name, result in checks.items() if not result]
    if failure:
        print("FAILURE_ID:S206_CANONICAL_RUNTIME_USES_LOCAL_RECOVERY_AND_SEPARATE_RELEASE")
    assert not failure, failure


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
            and "new CentralRestoreBackend(_connectionString,routeAuthorityResolver)" in store
            and "- Status: Accepted" in recovery
            and "Recovery checks local `/healthz` before public `/healthz`" in recovery
        ),
    }
    missing = [name for name, match in owners.items() if not match]
    if missing:
        print("FAILURE_ID:S206_NODE_FEATURE_PRESERVES_EXISTING_STACK_OWNERS")
    assert not missing, missing


@pytest.mark.cer_assertion(
    "S206_INHERITED_RELEASE_CONDITIONS_KEEP_EXACT_OWNING_PROOF_BOUNDARY",
    "S206_INHERITED_RELEASE_CONDITIONS_KEEP_EXACT_OWNING_PROOF_DECISION",
)
def test_inherited_release_conditions_keep_exact_owning_proof():
    """Audit the published release conditions against the current source and evidence rules."""
    root = Path(__file__).resolve().parents[2]

    def read(path):
        return " ".join((root / path).read_text(encoding="utf-8").split())

    requirements = read("docs/requirements/s2-06/windows-vdd-input-read-roles.md")
    workflow = read("docs/workflows/phase-service-node-identity-and-roles.md")
    evidence_rules = read("docs/adr/ADR-0038-phase-evidence-sidecars-readback.md")
    storage_rules = read("docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md")
    metadata = read("PhaseA.Platform/Data/PhaseAMetadataStore.cs")
    production_guard = metadata.partition("private long DemandCurrentNodeOperationCore(")[2]
    production_guard = production_guard.partition("private AccountSnapshot? ReadCurrentAccountForAuthorization(")[0]
    options = read("PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs")
    composition = read("PhaseA.Platform/Program.cs")
    restore = read("PhaseA.Platform/Workspaces/RestoreService.cs")
    snapshots = read("PhaseA.Platform/Workspaces/WorkspaceStorageService.cs")
    packages = read("PhaseA.Platform/Readback/ProjectPackageRestoreService.cs")
    readback = read("PhaseA.Platform/Readback/ArtifactReadbackService.cs")

    required_scope = {
        "execution reauthorization": (
            "Execution-boundary reauthorization (S2-05/S2-04A)" in requirements
            and "ReadCurrentAccountForAuthorization(context.CredentialId)" in production_guard
            and "reauthorizes the current credential at execution/publication" in storage_rules
        ),
        "ordinary output redaction": (
            "ordinary run redaction/SLS/Sentry limits (S2-03B)" in requirements
            and "Persisted/exported evidence, decision metadata, diagnostics, and LLM telemetry are redacted before write"
            in evidence_rules
            and "SecretRedactionPolicy.RedactForPersistence(item.MetadataJson)" in readback
        ),
        "result binding": (
            "DB-bound validation/evidence and route recovery remain" in requirements
            and "database evidence binds the execution hash, persisted hash, prompt artifact, and source-evidence artifact"
            in evidence_rules
            and "when its server-derived `workspace_generation_id` matches the active source generation" in storage_rules
        ),
        "active-origin isolation": (
            "active-content browser/session/network isolation (S2-05/S2-04B)" in requirements
            and "Distinct origin references alone do not prove browser isolation" in requirements
            and "cannot open active content" in workflow
        ),
        "normal deletion": (
            "Existing normal file deletion, usable covering-snapshot recovery" in requirements
            and "no recycle bin, per-overwrite backup or guaranteed recovery is added" in requirements
            and "Normal file deletion and recovery only from valid covering snapshots remain" in requirements
        ),
        "snapshot limits": (
            "Snapshots exclude execution registration, previous generations" in storage_rules
            and "snapshot is immutable" in snapshots
            and "GetCurrentQuota(context.AccountId)" in snapshots
            and "item.Manifest.SnapshotId == package.SnapshotId && item.Manifest.WorkspaceId == project.WorkspaceId"
            in packages
        ),
    }
    supplements = (
        'NodeScope != "single_node_test"' in options
        and "a.home_node_id=$node" in production_guard
        and "pr.authority_revision=a.authority_revision" in production_guard
        and "node_id=$node" in production_guard
        and "CreateRestoreService(new RouteRecoveryAuthorityResolver(connectionString))" in composition
        and "authorizeNode?.Invoke()" in restore
        and "ValidateManifest(manifest)" in restore
        and "S2-06 actual-node checks supplement them, never waive them or claim their runtime proof" in requirements
    )
    missing = [gate for gate, retained in required_scope.items() if not retained]
    if missing or not supplements:
        print("FAILURE_ID:S206_INHERITED_RELEASE_CONDITIONS_KEEP_EXACT_OWNING_PROOF")
    assert not missing, missing
    assert supplements


@pytest.mark.cer_assertion(
    "S206_ADOPTED_SPINE_MATCHES_NEW_SCOPE_AND_RETAINS_PARENT_NAMESPACE_BOUNDARY",
    "S206_ADOPTED_SPINE_MATCHES_NEW_SCOPE_AND_RETAINS_PARENT_NAMESPACE_DECISION",
)
def test_adopted_spine_matches_new_scope_and_retains_parent_namespace():
    """Verify ADR-0061 scoped adoption against the preserved design sources."""
    import hashlib
    import json

    root = Path(__file__).resolve().parents[2]
    workflow = root / "docs/workflows/phase-service-node-identity-and-roles.md"
    adr_path = "docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md"
    child_path = (
        "_bmad-output/planning-artifacts/architecture/architecture-s2-06-20261028/"
        "ARCHITECTURE-SPINE.md"
    )
    parent_path = (
        "_bmad-output/planning-artifacts/architecture/"
        "architecture-phase-b-c-identity-isolation-workspace-recovery-2026-08-23/"
        "ARCHITECTURE-SPINE.md"
    )
    requirements = root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md"
    scope = json.loads(requirements.with_name("windows-vdd-source-scope-handoff.json").read_bytes())
    workflow_json = workflow.read_text(encoding="utf-8").partition("```json\n")[2]
    handoff = json.loads(workflow_json.partition("\n```")[0])
    authority = handoff["source_authority"]
    adr_raw = (root / adr_path).read_bytes()
    child_raw = (root / child_path).read_bytes()
    parent_raw = (root / parent_path).read_bytes()
    child_sha = hashlib.sha256(child_raw).hexdigest()
    adoption = " ".join(adr_raw.decode("utf-8").partition(scope["adr"]["section"])[2].split())
    child = child_raw.decode("utf-8")
    local_titles = re.findall(r"^### AD-(\d+)\b([^\n]*)", child, re.MULTILINE)
    parent_titles = re.findall(r"^### AD-(\d+)\b", parent_raw.decode("utf-8"), re.MULTILINE)

    exact_adoption = (
        scope["adr"]["path"] == authority["adr"] == adr_path
        and scope["adr"]["sha256"] == hashlib.sha256(adr_raw).hexdigest()
        and authority["adopted_spine"] == child_path
        and authority["adopted_spine_sha256"] == child_sha
        and authority["decisions"] == [int(number) for number, _ in local_titles]
        and authority["decisions"] == list(range(14, 27))
        and f"It adopts AD-14 through AD-26 of `{child_path}` at SHA-256 `{child_sha}`" in adoption
        and "is accepted for the approved implementation scope" in adoption
    )
    inherited_rules_preserved = (
        # The archived parent at dcd3cc040, also the current baseline parent.
        hashlib.sha256(parent_raw).hexdigest()
        == "408e339a8247d1ff394dd8323180e89d5d17935f462f7077e0e9d86c4dd2fdba"
        and [int(number) for number in parent_titles] == list(range(1, 14))
        and all("[NEW DESIGN]" in title for _, title in local_titles)
        and parent_path in child
        and {"ADR-0061_parent_AD1_through_AD13",
             "current_snapshot_package_activation_generation_clarifications"} <= set(handoff["inherited"])
        and "remain in their original capability namespace" in adoption
        and "All current snapshot, package activation and generation-bound acceptance clarifications remain effective." in adoption
        and "This adoption grants no additional project access" in adoption
        and handoff["authorizes"] == []
        and "Existing 8-24 capabilities are reuse and relevant regression, not new implementation."
        in requirements.read_text(encoding="utf-8")
    )
    if not (exact_adoption and inherited_rules_preserved):
        print("FAILURE_ID:S206_ADOPTED_SPINE_MATCHES_NEW_SCOPE_AND_RETAINS_PARENT_NAMESPACE")
    assert exact_adoption, "The owner handoff and Accepted ADR must bind the same 13 source rules and bytes"
    assert inherited_rules_preserved, "The scoped adoption must preserve parent decisions, original labels, and delivery limits"


@pytest.mark.cer_assertion(
    "S206_ENDPOINT_ID_CONTINUITY",
    "S206_INSTANCE_ID_CONTINUITY",
    "S206_PORT_ID_CONTINUITY",
)
def test_endpoint_edits_preserve_stable_ids(tmp_path):
    """ADR-0061 AD15: compare each independent input and its persisted identities."""
    import subprocess
    from trx_support import read_observations

    result_dir = tmp_path / "s48-continuity-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
            "--no-restore", "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.AccessSettingsRetainEstablishedIdentity",
            "--logger", "trx;LogFileName=s48-continuity.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    rows = read_observations(
        result, result_dir,
        "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.AccessSettingsRetainEstablishedIdentity",
        "S206_ACCESS_CONTINUITY:",
    )
    changes = {
        "baseline": ("https://workbench-a.example.invalid", 18080, None),
        "endpoint": ("https://workbench-b.example.invalid", 18080, None),
        "port": ("https://workbench-a.example.invalid", 18081, None),
        "instance": ("https://workbench-a.example.invalid", 18080, "instance-b"),
    }
    if [row["variant"] for row in rows] != list(changes):
        raise RuntimeError("The four isolated configuration observations are incomplete")
    expected_ids = ("s48-physical-node", "s48-account", "s48-project")
    differences = []
    for row in rows:
        identity = (row["node"], row["account"], row["project"])
        settings = (row["endpoint"], row["port"], row["instance"])
        if identity != expected_ids or settings != changes[row["variant"]]:
            differences.append({"case": row["variant"], "identity": identity, "settings": settings})
    if differences:
        failure_id = "S206_PLACEMENT_IDENTITY_CHANGED"
        print(f"FAILURE_ID:{failure_id}")
    assert not differences, differences


@pytest.mark.cer_assertion(
    "S206_AD15_PROTECTED_PURPOSE_CONFIGURATION_BOUNDARY",
    "S206_AD15_PROTECTED_PURPOSE_CONFIGURATION_DECISION",
)
def test_protected_endpoint_configuration_is_loaded_and_validated(tmp_path):
    """ADR-0061 AD15: measure the protected configuration contract through its actual owner."""
    import subprocess
    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.ProtectedEndpointStartupConfigurationObservation"
    results = tmp_path / "protected-purpose-results"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "--no-restore", "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.ProtectedEndpointStartupConfigurationObservation",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    rows = read_observations(completed, results, method, "S206_S38_PROTECTED_CONFIG:")
    observed = {row["name"]: row for row in rows}
    accepted = {
        "distinct": ("https://workbench.example.invalid/projects", True),
        "changed-workbench": ("https://next.example.invalid/projects", True),
        "development-entry": ("https://workbench.example.invalid/projects", False),
        "production-state-entry": ("https://workbench.example.invalid/projects", False),
    }
    rejected = {
        "missing-purpose", "insecure-purpose", "content-with-path", "content-login-origin",
        "content-workbench-origin", "content-public-origin", "unsupported-topology",
        "missing-node", "missing-roles",
    }
    assert len(rows) == len(observed) and set(observed) == set(accepted) | rejected
    failures = [
        name for name, (workbench, production) in accepted.items()
        if observed[name]["rejected"] or
        (observed[name]["login"], observed[name]["workbench"], observed[name]["content"],
         observed[name]["NodeId"], observed[name]["EntryRoleEnabled"], observed[name]["ProductionRoleEnabled"])
        != ("https://login.example.invalid/sign-in", workbench, "https://content.example.invalid/",
            "s38-config-node", True, production)
    ]
    failures.extend(name for name in rejected if not observed[name]["rejected"])
    if failures:
        print("FAILURE_ID:S206_AD15_PROTECTED_PURPOSE_CONFIGURATION")
    assert not failures, {name: observed[name] for name in failures}


@pytest.mark.cer_assertion(
    "S206_BROWSER_MODULE_BOUNDARY_IS_PRESERVED_IF_BROWSER_CALLERS_CHANGE_BOUNDARY",
    "S206_BROWSER_MODULE_BOUNDARY_IS_PRESERVED_IF_BROWSER_CALLERS_CHANGE_DECISION",
)
def test_browser_module_boundary_is_preserved_if_browser_callers_change():
    """ADR-0061: test the no-browser-change branch against the actual candidate."""
    import subprocess

    root = Path(__file__).resolve().parents[2]
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    changed = git("diff", "--name-only", "-z", "HEAD", "--").split(b"\0")
    untracked = git("ls-files", "-z", "--others", "--exclude-standard").split(b"\0")
    browser_types = {".js", ".jsx", ".mjs", ".ts", ".tsx", ".html", ".cshtml", ".razor", ".vue", ".svelte"}
    browser_paths = sorted(p.decode("utf-8") for p in set(changed + untracked)
                           if p and Path(p.decode("utf-8")).suffix.lower() in browser_types)
    contract = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    conditional = "Local UI modularity applies if later consumers touch browser calls" in contract
    def endpoint(program):
        return program.partition('app.MapGet("/api/session"')[2].partition("\n});")[0]
    previous = endpoint(git("show", "HEAD:PhaseA.Platform/Program.cs").decode("utf-8-sig"))
    current = endpoint((root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig"))
    import re
    old_fields = [f for f in re.findall(r"^        (\w+) =", previous, re.M)]
    new_fields = [f for f in re.findall(r"^        (\w+) =", current, re.M)]
    valid = (not browser_paths and conditional and bool(previous) and bool(current)
             and {"authenticated", "accountId", "username", "role"} <= set(old_fields) <= set(new_fields))
    if not valid:
        print("FAILURE_ID:S206_BROWSER_MODULE_BOUNDARY_IS_PRESERVED_IF_BROWSER_CALLERS_CHANGE")
    assert valid, (browser_paths, old_fields, new_fields)


@pytest.mark.cer_assertion(
    "S206_BASELINE_LABELS_DISTINGUISH_ACTUAL_CODE_HISTORY_AND_UNINSPECTED_SOURCES_BOUNDARY",
    "S206_BASELINE_LABELS_DISTINGUISH_ACTUAL_CODE_HISTORY_AND_UNINSPECTED_SOURCES_DECISION",
)
def test_baseline_labels_distinguish_actual_code_history_and_uninspected_sources():
    """ADR-0061: read the inspected Git objects and preserve the separate source roles."""
    import hashlib
    import re
    import subprocess

    root = Path(__file__).resolve().parents[2]
    contract = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    baseline = contract.partition("## Baseline and source interpretation")[2].partition("\n## ")[0]
    cited = re.search(r"current fixed HEAD `([a-f0-9]{40})`", baseline)
    asserted_roles = ("historical code references are rationale only",
                      "Newrouge has not been inspected",
                      "External PRD review history is a handoff fact",
                      "Preserve their actual bytes and five provenance roles")
    owned = ("Program", "Data/AccountSnapshot", "Data/ProjectSnapshot", "Data/RunSnapshot", "Security/RequestContext")
    witnesses = {}
    if cited:
        revision = cited.group(1)
        for owner in owned:
            path = f"PhaseA.Platform/{owner}.cs"
            result = subprocess.run(["git", "show", f"{revision}:{path}"], cwd=root,
                                    check=False, capture_output=True, shell=False)
            if result.returncode == 0 and result.stdout:
                witnesses[path] = hashlib.sha256(result.stdout).hexdigest()
    valid = bool(cited) and len(witnesses) == len(owned) and all(role in baseline for role in asserted_roles)
    if not valid:
        print("FAILURE_ID:S206_BASELINE_LABELS_DISTINGUISH_ACTUAL_CODE_HISTORY_AND_UNINSPECTED_SOURCES")
    assert valid, witnesses
    print({"inspected_source_revision": revision, "source_hashes": witnesses})


@pytest.fixture(scope="module")
def s88_consumer_topology():
    import os
    import subprocess
    from tempfile import mkdtemp
    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s88-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.IndependentTopologyAndConsumerLimitsObservations"
    raw = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return root, read_observations(raw, results, method, "S206_S88_TOPOLOGY:")


def _s88_policy(root):
    text = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    policy = next(line for line in text.splitlines() if line.startswith("Independent .NET production schedulers are rejected"))
    categories = {
        "physical resources": "CPU/memory/process/disk commitments",
        "shared budgets": "queues and cache budgets",
        "durable arbitration": "locks/leases/fencing",
        "revocation": "revocation state",
        "authentication": "same-role authentication/Data Protection keys",
        "design adoption": "explicitly freeze any future topology",
    }
    return policy, {owner: clause in policy for owner, clause in categories.items()}


@pytest.mark.cer_assertion(
    "S206_EACH_INDEPENDENT_TOPOLOGY_EVIDENCE_CATEGORY_IS_REQUIRED_BOUNDARY",
    "S206_EACH_INDEPENDENT_TOPOLOGY_EVIDENCE_CATEGORY_IS_REQUIRED_DECISION",
)
def test_each_independent_topology_evidence_category_is_required(s88_consumer_topology):
    root, row = s88_consumer_topology
    policy, categories = _s88_policy(root)
    independent = [x for x in row["variants"] if x["topology"] != "single_service"]
    accepted = (
        len(categories) == 6 and all(categories.values())
        and "until actual shared physical" in policy and "before enabling it" in policy
        and len(independent) == 2 and all(not x["permitted"] for x in independent)
    )
    if not accepted:
        print("FAILURE_ID:S206_EACH_INDEPENDENT_TOPOLOGY_EVIDENCE_CATEGORY_IS_REQUIRED")
    assert accepted, (categories, independent)
    print({"required_proof_categories": categories, "independent_runtime_approval": "pending"})


@pytest.mark.cer_assertion(
    "S206_NO_INDEPENDENT_SERVICE_ADMISSION_WITHOUT_REQUIRED_SHARED_CONTRACT_FACTS_BOUNDARY",
    "S206_NO_INDEPENDENT_SERVICE_ADMISSION_WITHOUT_REQUIRED_SHARED_CONTRACT_FACTS_DECISION",
)
def test_no_independent_service_admission_without_required_shared_contract_facts(s88_consumer_topology):
    root, row = s88_consumer_topology
    code = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    guard, found, tail = code.partition("options.ValidateServiceIdentity();")
    before_ownership = found and "AcquireSchedulerOwnership" not in guard and "AcquireSchedulerOwnership" in tail
    choices = {x["topology"]: x for x in row["variants"]}
    _, categories = _s88_policy(root)
    valid = (before_ownership and choices["single_service"]["permitted"] and all(categories.values())
             and all(not choices[name]["permitted"] and "independent schedulers are unsupported" in choices[name]["error"]
                     for name in ("independent", "multi_dotnet")))
    if not valid:
        print("FAILURE_ID:S206_NO_INDEPENDENT_SERVICE_ADMISSION_WITHOUT_REQUIRED_SHARED_CONTRACT_FACTS")
    assert valid, choices


@pytest.mark.cer_assertion(
    "S206_STARTUP_CANNOT_ENABLE_INDEPENDENT_NET_WITHOUT_REQUIRED_PROOF_BOUNDARY",
    "S206_STARTUP_CANNOT_ENABLE_INDEPENDENT_NET_WITHOUT_REQUIRED_PROOF_DECISION",
)
def test_startup_cannot_enable_independent_net_without_required_proof(s88_consumer_topology):
    """ADR-0061: compare actual startup validation with its release prerequisites."""
    test_no_independent_service_admission_without_required_shared_contract_facts(s88_consumer_topology)
    test_each_independent_topology_evidence_category_is_required(s88_consumer_topology)


def _s88_baseline_and_live(root, path):
    import subprocess
    baseline = "25580d700da91d2702fd234a024a616d55419f90"
    previous = subprocess.check_output(["git", "show", f"{baseline}:{path}"], cwd=root).decode("utf-8-sig")
    return previous.replace("\r\n", "\n"), (root / path).read_text(encoding="utf-8-sig")


def _s88_limits(root, row):
    import re
    baseline, current = _s88_baseline_and_live(root, "PhaseA.Platform/Configuration/PhaseAPlatformOptionsLoader.cs")
    pattern = r'var (maxConcurrent\w+|godot3WebPreview\w+TimeoutSeconds) = GetPositiveInt\(get, "(PHASEA_[A-Z0-9_]+)", (\d+)\);'
    previous, live = re.findall(pattern, baseline), re.findall(pattern, current)
    defaults = {name[0].upper() + name[1:]: int(limit) for name, _, limit in live}
    finite_owner_defaults = all(row["defaults"][name] == value for name, value in defaults.items())
    return previous == live and len(live) == 14 and len({key for _, key, _ in live}) == 14 and finite_owner_defaults


@pytest.mark.cer_assertion(
    "S206_RETAIN_ORIGINAL_TIMEOUT_CAPACITY_RETRY_AND_STATUS_OWNERS_BOUNDARY",
    "S206_RETAIN_ORIGINAL_TIMEOUT_CAPACITY_RETRY_AND_STATUS_OWNERS_DECISION",
)
def test_retain_original_timeout_capacity_retry_and_status_owners(s88_consumer_topology):
    root, row = s88_consumer_topology
    status_before, status_now = _s88_baseline_and_live(root, "PhaseA.Platform/Workspaces/RestoreAttempt.cs")
    queue_before, queue_now = _s88_baseline_and_live(root, "PhaseA.Platform/Runs/HeavyRunnerQueueService.cs")
    interval = "DefaultEstimatedTaskDuration = TimeSpan.FromMinutes(8)"
    valid = (_s88_limits(root, row) and status_before == status_now
             and "RestoreAttemptStatus" in status_now and " Retry(" in status_now
             and interval in queue_before and interval in queue_now
             and row["defaults"]["DefaultMaxConcurrentOtherRuns"] == row["defaults"]["MaxConcurrentOtherRuns"])
    if not valid:
        print("FAILURE_ID:S206_RETAIN_ORIGINAL_TIMEOUT_CAPACITY_RETRY_AND_STATUS_OWNERS")
    assert valid, row["defaults"]


@pytest.mark.cer_assertion(
    "S206_AC07_REQUIRES_REAL_OWNER_EVIDENCE_AND_UNCHANGED_LIMITS_BOUNDARY",
    "S206_AC07_REQUIRES_REAL_OWNER_EVIDENCE_AND_UNCHANGED_LIMITS_DECISION",
)
def test_ac07_requires_real_owner_evidence_and_unchanged_limits(s88_consumer_topology):
    root, row = s88_consumer_topology
    policy, categories = _s88_policy(root)
    current = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8").lower()
    packages = (root / "PhaseA.Platform/packages.lock.json").read_text(encoding="utf-8").lower()
    capacity = row["capacity"]
    valid = (all(categories.values()) and "process cache, AddDistributedMemoryCache or KV's existence is insufficient" in policy
             and "Do not choose Redis/Upstash" in policy and all(backend not in current + packages for backend in ("redis", "upstash"))
             and _s88_limits(root, row) and capacity["MeasurementValid"] is False
             and capacity["CapacityRef"] is None and capacity["ReadinessRef"] is None)
    if not valid:
        print("FAILURE_ID:S206_AC07_REQUIRES_REAL_OWNER_EVIDENCE_AND_UNCHANGED_LIMITS")
    assert valid, capacity
    print({"physical_coordinator_evidence": "pending", "scope": "single-service configuration only"})


from functools import lru_cache as _s28_cache


@_s28_cache(maxsize=1)
def s28_scope_sources():
    """Load the accepted handoff and the actual candidate code for unit conformance."""
    import hashlib
    import json
    import subprocess

    root = Path(__file__).resolve().parents[2]
    read = lambda path: (root / path).read_text(encoding="utf-8-sig")
    spec = read("docs/requirements/s2-06/windows-vdd-input-read-roles.md")
    handoff_text = read("docs/workflows/phase-service-node-identity-and-roles.md")
    handoff = json.loads(handoff_text.split("```json", 1)[1].split("```", 1)[0])
    origin = handoff["source_authority"]
    adr = read(origin["adr"])
    spine = (root / origin["adopted_spine"]).read_bytes()
    scope = json.loads(read("docs/requirements/s2-06/windows-vdd-source-scope-handoff.json"))
    registry = json.loads(read("logs/s2-06-continue-q8-20261202-dependency-batch/current-native-proofs.v1.json"))
    bundle = root / "execution-plans/2026-12-01-s2-06-s38-split-dependencies/semantic-plan-bundle.v1.json"
    plan = json.loads(bundle.read_bytes())
    # Include the committed PR delta as well as local work. A clean checkout
    # must not hide committed paths or allow a local revert to hide one.
    base = "02ace0342ddc9e882bc3d647fa0067c3051a3591"
    subprocess.run(["git", "merge-base", "--is-ancestor", base, "HEAD"], cwd=root, check=True)
    changed = set()
    for args in (
        ["diff", "--name-only", "--no-renames", "-z", base, "HEAD"],
        ["diff", "--name-only", "--no-renames", "-z", "HEAD"],
        ["ls-files", "--others", "--exclude-standard", "-z"],
    ):
        data = subprocess.check_output(["git", *args, "--", "PhaseA.Platform"], cwd=root)
        changed.update(name for name in data.decode("utf-8").split(chr(0)) if name)
    current_scope = (root / "logs/pr32-fd7/s206-source-scope.json").read_bytes()
    assert hashlib.sha256(current_scope).hexdigest() == "ac8b3047d14b27142b12fb68b4c06b4ba9732d8c5899c63787d7f8a0e833b933"
    published = json.loads(current_scope)
    assert published["task_id"] == "S2-06" and published["authorizes"] == []
    assert published["adr"]["path"] == scope["adr"]["path"]
    assert published["requirements"]["sha256"] == hashlib.sha256(
        (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_bytes()
    ).hexdigest()
    declared = set(published["write_paths"] + published["support_paths"])
    by_id = {x["slice_id"]: x for x in plan["slices"]}
    return {
        "root": root, "spec": spec, "handoff": handoff, "handoff_text": handoff_text, "adr": adr, "scope": scope,
        "spine": spine, "spine_hash": hashlib.sha256(spine).hexdigest(),
        "program": read("PhaseA.Platform/Program.cs"),
        "options": read("PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs"),
        "schema": read("PhaseA.Platform/Data/SqliteMetadataSchema.cs"),
        "metadata": read("PhaseA.Platform/Data/PhaseAMetadataStore.cs"),
        "changed": changed, "declared": declared,
        "registry": registry, "plan": plan, "slices": by_id,
        "plan_sha": "sha256:" + hashlib.sha256(bundle.read_bytes()).hexdigest(),
    }


def s28_native_readback(facts, slice_id):
    """Read original immutable evidence at its recorded scope."""
    from hashlib import sha256
    import json

    proof = facts["registry"]["native_pass_pairs"][slice_id]["terminal"]
    raw = (facts["root"] / proof["path"]).read_bytes()
    assert "sha256:" + sha256(raw).hexdigest() == proof["sha256"]
    result = json.loads(raw)
    assert result["plan_hash"] == facts["plan_sha"] and result["slice_id"] == slice_id
    assert result["predicate_result"] is True and result["verification_outcome"] == "pass"
    assert {edge["assertion_id"] for edge in result["runtime_edges"]} == set(
        facts["slices"][slice_id]["proof"]["assertion_ids"]
    )
    return result


def _s28_adopted(f):
    authority = f["handoff"]["source_authority"]
    return (
        authority["adopted_spine_sha256"] == f["spine_hash"]
        and authority["decisions"] == list(range(14, 27))
        and f["spine_hash"] in f["adr"] and "accepted for the approved implementation scope" in f["adr"]
        and not f["handoff"]["unresolved_authority_contradictions"] and f["handoff"]["authorizes"] == []
    )


def _s28_local_store(f):
    p = f["program"]
    return (
        p.count("AddSingleton(new PhaseAMetadataStore(connectionString, options))") == 1
        and "(NodeProjectMetadata)services.GetRequiredService<PhaseAMetadataStore>()" in p
        and "DataSource = options.MetadataDatabasePath" in p
        and "already installed" not in f["handoff"]["implementation_claim"].lower()
        and f["handoff"]["persistence"]["database"] == "existing_protected_local_sqlite"
    )


def _s28_unreleased_production(f):
    program = f["program"]
    validation = program.index("options.ValidateServiceIdentity();")
    binding = program.index("SqliteMetadataSchema.InitializeSingleNodeTestAsync")
    return (
        validation < binding
        and 'if (NodeScope != "single_node_test")' in f["options"]
        and "formal production is not enabled" in f["options"]
        and "No new production migration program exists" in f["spec"]
        and set(f["handoff"]["persistence"]["tables"]) ==
            {"node_binding", "accounts", "projects", "account_node_projections"}
    )


def _s28_supported_topology(f):
    return ('if (NodeTopology != "single_service")' in f["options"]
            and "independent schedulers are unsupported" in f["options"]
            and "new public registry or node selector" in f["spec"])


@pytest.mark.cer_assertion("S206_UNSUPPORTED_PLACEMENT_STORAGE_AND_MIGRATION_STAY_DISABLED_BOUNDARY", "S206_UNSUPPORTED_PLACEMENT_STORAGE_AND_MIGRATION_STAY_DISABLED_DECISION")
def test_unsupported_placement_storage_and_migration_stay_disabled():
    f = s28_scope_sources()
    observed = (_s28_local_store(f) and _s28_supported_topology(f) and _s28_unreleased_production(f) and "no remote fallback" in f["spec"])
    if not observed:
        print("FAILURE_ID:S206_UNSUPPORTED_PLACEMENT_STORAGE_AND_MIGRATION_STAY_DISABLED")
    assert observed


@pytest.mark.cer_assertion("S206_SAME_HOST_DI_BOUNDARY_IS_LOCAL_AND_LOGICAL_BOUNDARY", "S206_SAME_HOST_DI_BOUNDARY_IS_LOCAL_AND_LOGICAL_DECISION")
def test_same_host_di_boundary_is_local_and_logical():
    f = s28_scope_sources()
    observed = (_s28_local_store(f) and "same-process boundary is not OS module isolation or a remote protocol" in f["handoff_text"] and "Windows proof remains explicit" in f["handoff"]["implementation_claim"])
    if not observed:
        print("FAILURE_ID:S206_SAME_HOST_DI_BOUNDARY_IS_LOCAL_AND_LOGICAL")
    assert observed


@pytest.mark.cer_assertion("S206_IMPLEMENTATION_SCOPE_PRESERVES_FROZEN_SEAMS_AND_EXCLUSIONS_BOUNDARY", "S206_IMPLEMENTATION_SCOPE_PRESERVES_FROZEN_SEAMS_AND_EXCLUSIONS_DECISION")
def test_implementation_scope_preserves_frozen_seams_and_exclusions():
    f = s28_scope_sources()
    observed = (bool(f["changed"]) and f["changed"] <= f["declared"] and _s28_adopted(f) and "All other packages' visual/UI/telemetry/market/governance features" in f["spec"])
    if not observed:
        print("FAILURE_ID:S206_IMPLEMENTATION_SCOPE_PRESERVES_FROZEN_SEAMS_AND_EXCLUSIONS")
    assert observed


@pytest.mark.cer_assertion("S206_PRODUCTION_SETUP_EXCLUDES_TEST_RESOURCE_PROVENANCE_BOUNDARY", "S206_PRODUCTION_SETUP_EXCLUDES_TEST_RESOURCE_PROVENANCE_DECISION")
def test_production_setup_excludes_test_resource_provenance():
    f = s28_scope_sources()
    observed = (_s28_unreleased_production(f) and "without moving test accounts/projects or reusing test secrets" in f["spec"] and "InitializeProduction" not in f["program"])
    if not observed:
        print("FAILURE_ID:S206_PRODUCTION_SETUP_EXCLUDES_TEST_RESOURCE_PROVENANCE")
    assert observed


@pytest.mark.cer_assertion("S206_HANDOFF_ORDERS_FROZEN_AUTHORITY_BEFORE_TOPOLOGY_AND_DISPATCH_BOUNDARY", "S206_HANDOFF_ORDERS_FROZEN_AUTHORITY_BEFORE_TOPOLOGY_AND_DISPATCH_DECISION")
def test_handoff_orders_frozen_authority_before_topology_and_dispatch():
    f = s28_scope_sources()
    observed = (_s28_adopted(f) and f["handoff"]["ordering"] == ["accepted_irreversible_authority", "restricted_interfaces_and_storage", "dispatch_implementation", "runtime_validation"] and f["program"].index("options.ValidateServiceIdentity();") < f["program"].index("AcquireSchedulerOwnership"))
    if not observed:
        print("FAILURE_ID:S206_HANDOFF_ORDERS_FROZEN_AUTHORITY_BEFORE_TOPOLOGY_AND_DISPATCH")
    assert observed


@pytest.mark.cer_assertion("S206_LOCAL_TEST_ROLE_SEPARATION_PRESERVES_SUPPORTED_TOPOLOGY_CLAIMS_BOUNDARY", "S206_LOCAL_TEST_ROLE_SEPARATION_PRESERVES_SUPPORTED_TOPOLOGY_CLAIMS_DECISION")
def test_local_test_role_separation_preserves_supported_topology_claims():
    f = s28_scope_sources()
    observed = (_s28_local_store(f) and _s28_supported_topology(f) and "public bool ProductionRoleEnabled" in f["options"] and "if (options.ProductionRoleEnabled)" in f["program"] and "not OS module isolation" in f["handoff_text"])
    if not observed:
        print("FAILURE_ID:S206_LOCAL_TEST_ROLE_SEPARATION_PRESERVES_SUPPORTED_TOPOLOGY_CLAIMS")
    assert observed


@pytest.mark.cer_assertion("S206_INDEPENDENT_PRODUCTION_INITIALIZATION_EXCLUDES_TEST_DATA_AND_SECRETS_BOUNDARY", "S206_INDEPENDENT_PRODUCTION_INITIALIZATION_EXCLUDES_TEST_DATA_AND_SECRETS_DECISION")
def test_independent_production_initialization_excludes_test_data_and_secrets():
    f = s28_scope_sources()
    observed = (_s28_unreleased_production(f) and "Future production starts separately" in f["spec"] and "No new production migration program exists" in f["spec"] and "existing_protected_local_sqlite" == f["handoff"]["persistence"]["database"])
    if not observed:
        print("FAILURE_ID:S206_INDEPENDENT_PRODUCTION_INITIALIZATION_EXCLUDES_TEST_DATA_AND_SECRETS")
    assert observed


@pytest.mark.cer_assertion("S206_SAME_HOST_COMPOSITION_KEEPS_ONE_AUTH_AND_LOCAL_STORE_BOUNDARY", "S206_SAME_HOST_COMPOSITION_KEEPS_ONE_AUTH_AND_LOCAL_STORE_DECISION")
def test_same_host_composition_keeps_one_auth_and_local_store():
    f = s28_scope_sources()
    observed = (_s28_local_store(f) and "existing_token_verification" in f["handoff"]["central_owner"]["operations"] and "credential_store" in f["handoff"]["node_owner"]["denied"] and "var identity = await ResolveIdentityAsync(context, adminAccountId);" in f["program"])
    if not observed:
        print("FAILURE_ID:S206_SAME_HOST_COMPOSITION_KEEPS_ONE_AUTH_AND_LOCAL_STORE")
    assert observed


@pytest.mark.cer_assertion("S206_TRUSTED_SAME_HOST_COMPOSITION_HAS_ONE_LOCAL_STORE_BOUNDARY", "S206_TRUSTED_SAME_HOST_COMPOSITION_HAS_ONE_LOCAL_STORE_DECISION")
def test_trusted_same_host_composition_has_one_local_store():
    f = s28_scope_sources()
    observed = (_s28_local_store(f) and "SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options)" in f["program"] and "CreateRestoreService(new RouteRecoveryAuthorityResolver(connectionString))" in f["program"] and "same-process boundary is not OS module isolation" in f["handoff_text"])
    if not observed:
        print("FAILURE_ID:S206_TRUSTED_SAME_HOST_COMPOSITION_HAS_ONE_LOCAL_STORE")
    assert observed


@pytest.mark.cer_assertion("S206_QUALIFYING_SECURITY_CHANGES_REQUIRE_EXACT_ACCEPTED_ADR_RECORD_BOUNDARY", "S206_QUALIFYING_SECURITY_CHANGES_REQUIRE_EXACT_ACCEPTED_ADR_RECORD_DECISION")
def test_qualifying_security_changes_require_exact_accepted_adr_record():
    f = s28_scope_sources()
    observed = (_s28_adopted(f) and f["scope"]["adr"]["path"] == f["handoff"]["source_authority"]["adr"] and "requires a new/amended Accepted ADR" in f["spec"] and f["changed"] <= f["declared"])
    if not observed:
        print("FAILURE_ID:S206_QUALIFYING_SECURITY_CHANGES_REQUIRE_EXACT_ACCEPTED_ADR_RECORD")
    assert observed


@pytest.mark.cer_assertion("S206_CURRENT_LOCAL_CONTRACTS_DO_NOT_WAIT_FOR_FUTURE_PRODUCTS_BOUNDARY", "S206_CURRENT_LOCAL_CONTRACTS_DO_NOT_WAIT_FOR_FUTURE_PRODUCTS_DECISION")
def test_current_local_contracts_do_not_wait_for_future_products():
    f = s28_scope_sources()
    observed = (s28_native_readback(f, "S35") and s28_native_readback(f, "S84") and f["handoff"]["readback"]["unmeasured"] == [False, None, None] and "MaxConcurrentOtherRuns" in f["program"] and "S2-03A alone supplies a real measurement" in f["options"])
    if not observed:
        print("FAILURE_ID:S206_CURRENT_LOCAL_CONTRACTS_DO_NOT_WAIT_FOR_FUTURE_PRODUCTS")
    assert observed


@pytest.mark.cer_assertion("S206_EXCLUDED_IDENTITY_KNOWLEDGE_AND_NOTIFICATION_PRODUCTS_REMAIN_UNIMPLEMENTED_HERE_BOUNDARY", "S206_EXCLUDED_IDENTITY_KNOWLEDGE_AND_NOTIFICATION_PRODUCTS_REMAIN_UNIMPLEMENTED_HERE_DECISION")
def test_excluded_identity_knowledge_and_notification_products_remain_unimplemented_here():
    f = s28_scope_sources()
    observed = (_s28_supported_topology(f) and "This is contract validation, not a full new Phase Locator integration" in f["spec"] and not any("DirectMail" in x or "PhaseLocator" in x or "NotificationUi" in x for x in f["changed"]) and "Later S2-04C owns full persisted publish/revise/withdraw, inbox/UI and periodic refresh" in f["spec"])
    if not observed:
        print("FAILURE_ID:S206_EXCLUDED_IDENTITY_KNOWLEDGE_AND_NOTIFICATION_PRODUCTS_REMAIN_UNIMPLEMENTED_HERE")
    assert observed


@pytest.mark.cer_assertion("S206_UNSUPPORTED_DYNAMIC_PLACEMENT_AND_REMOTE_STORAGE_FEATURES_REMAIN_OUT_OF_SCOPE_BOUNDARY", "S206_UNSUPPORTED_DYNAMIC_PLACEMENT_AND_REMOTE_STORAGE_FEATURES_REMAIN_OUT_OF_SCOPE_DECISION")
def test_unsupported_dynamic_placement_and_remote_storage_features_remain_out_of_scope():
    f = s28_scope_sources()
    observed = (_s28_supported_topology(f) and "physical budgets, locks/fencing and same-role authentication/Data Protection evidence" in f["spec"] and "capacity policy cannot invent future dynamic allocation" in f["spec"] and "new public registry or node selector" in f["spec"])
    if not observed:
        print("FAILURE_ID:S206_UNSUPPORTED_DYNAMIC_PLACEMENT_AND_REMOTE_STORAGE_FEATURES_REMAIN_OUT_OF_SCOPE")
    assert observed


@pytest.mark.cer_assertion("S206_PRODUCTION_PREFLIGHT_NEVER_IMPORTS_TEST_IDENTITY_PROJECT_OR_SECRET_CATEGORIES_BOUNDARY", "S206_PRODUCTION_PREFLIGHT_NEVER_IMPORTS_TEST_IDENTITY_PROJECT_OR_SECRET_CATEGORIES_DECISION")
def test_production_preflight_never_imports_test_identity_project_or_secret_categories():
    f = s28_scope_sources()
    observed = (_s28_unreleased_production(f) and "without moving test accounts/projects or reusing test secrets" in f["spec"] and "S206TestSupport" not in f["program"] and "S206AuthorityFixture" not in f["schema"])
    if not observed:
        print("FAILURE_ID:S206_PRODUCTION_PREFLIGHT_NEVER_IMPORTS_TEST_IDENTITY_PROJECT_OR_SECRET_CATEGORIES")
    assert observed


@pytest.mark.cer_assertion("S206_ACCEPTED_ADOPTION_PRECEDES_CHANGED_SECURITY_OR_STORAGE_BOUNDARIES_BOUNDARY", "S206_ACCEPTED_ADOPTION_PRECEDES_CHANGED_SECURITY_OR_STORAGE_BOUNDARIES_DECISION")
def test_accepted_adoption_precedes_changed_security_or_storage_boundaries():
    f = s28_scope_sources()
    observed = (_s28_adopted(f) and f["handoff"]["ordering"][0] == "accepted_irreversible_authority" and "original proposed spine labels remain provenance" in f["handoff_text"] and "records the accepted decisions before affected implementation" in f["handoff_text"] and f["changed"] <= f["declared"])
    if not observed:
        print("FAILURE_ID:S206_ACCEPTED_ADOPTION_PRECEDES_CHANGED_SECURITY_OR_STORAGE_BOUNDARIES")
    assert observed


@pytest.mark.cer_assertion("S206_CURRENT_CANDIDATE_AVOIDS_EXCLUDED_SHARED_PLATFORM_AND_UI_WORK_BOUNDARY", "S206_CURRENT_CANDIDATE_AVOIDS_EXCLUDED_SHARED_PLATFORM_AND_UI_WORK_DECISION")
def test_current_candidate_avoids_excluded_shared_platform_and_ui_work():
    f = s28_scope_sources()
    observed = (bool(f["changed"]) and f["changed"] <= f["declared"] and all(not path.lower().endswith((".js", ".jsx", ".ts", ".tsx", ".html", ".razor")) for path in f["changed"]) and "Local UI modularity applies if later consumers touch browser calls" in f["spec"] and f["scope"]["authorizes"] == [])
    if not observed:
        print("FAILURE_ID:S206_CURRENT_CANDIDATE_AVOIDS_EXCLUDED_SHARED_PLATFORM_AND_UI_WORK")
    assert observed


@pytest.fixture(scope="module")
def s54_physical_readback():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s54-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.PhysicalNodeReadbackIgnoresDiagnosticLabels"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observations = read_observations(completed, results, method, "S206_S54_PHYSICAL_READBACK:")
    rows = {row["variant"]: row for row in observations}
    assert len(observations) == 4 and rows.keys() == {"baseline", "runners", "roles", "instance"}
    return rows


@pytest.mark.cer_assertion("ONE_PHYSICAL_CAPACITY_BOUNDARY", "ONE_PHYSICAL_CAPACITY_RESULT")
def test_runner_labels_do_not_multiply_physical_capacity(s54_physical_readback):
    baseline = s54_physical_readback["baseline"]
    added_runners = s54_physical_readback["runners"]
    renamed = s54_physical_readback["instance"]
    expected = ["s54-physical-node"]
    stable = all(
        row["physicalRows"] == row["homes"] == [row["candidate"]] == expected
        and row["capacity"] == baseline["capacity"]
        for row in (baseline, added_runners, renamed)
    )
    independent_labels = (
        len(baseline["runners"]) == 1 and len(set(added_runners["runners"])) == 3
        and added_runners["runners"][:1] == baseline["runners"] == renamed["runners"]
        and baseline["instance"] == added_runners["instance"] == "instance-a"
        and renamed["instance"] == "instance-b"
        and baseline["adapters"] == added_runners["adapters"] == renamed["adapters"] == ["entry"]
    )
    if not (stable and independent_labels):
        print("FAILURE_ID:ONE_PHYSICAL_CAPACITY")
    assert stable and independent_labels, s54_physical_readback


@pytest.mark.cer_assertion(
    "S206_CAPACITY_COUNTS_ONE_PHYSICAL_NODE_CONTROL",
    "S206_CAPACITY_COUNTS_ONE_PHYSICAL_NODE_RESULT",
)
def test_capacity_counts_one_physical_node(s54_physical_readback):
    baseline = s54_physical_readback["baseline"]
    both_adapters = s54_physical_readback["roles"]
    limits = all(
        row["physicalRows"] == ["s54-physical-node"]
        and row["capacity"]["NodeId"] == row["physicalRows"][0]
        and row["capacity"]["AcceptNewAccounts"] is True
        and row["capacity"]["MeasurementValid"] is False
        and row["capacity"]["CapacityRef"] is None
        and row["capacity"]["ReadinessRef"] is None
        and row["capacity"] == baseline["capacity"]
        for row in s54_physical_readback.values()
    )
    role_labels_only = (
        baseline["adapters"] == ["entry"] and both_adapters["adapters"] == ["entry", "production"]
        and baseline["runners"] == both_adapters["runners"]
        and baseline["instance"] == both_adapters["instance"]
    )
    if not (limits and role_labels_only):
        print("FAILURE_ID:S206_CAPACITY_COUNTS_ONE_PHYSICAL_NODE")
    assert limits and role_labels_only, s54_physical_readback


@pytest.fixture(scope="module")
def s80_review():
    import json
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]

    def read(path):
        return (root / path).read_text(encoding="utf-8-sig")

    def digest(path):
        return sha256((root / path).read_bytes()).hexdigest()

    def document(path):
        return json.loads(read(path))

    plan = "execution-plans/2026-12-01-s2-06-s38-split-dependencies"
    requirements = "docs/requirements/s2-06/windows-vdd-input-read-roles.md"
    actual = document(f"{plan}/semantic-plan-bundle.v1.json")
    handoff = read("docs/workflows/phase-service-node-identity-and-roles.md")
    handoff_shape = json.loads(handoff.split("```json\n", 1)[1].split("\n```", 1)[0])
    adr = handoff_shape["source_authority"]["adr"]
    proofs = document("logs/s2-06-continue-q8-20261202-goal-s63/S63/current-native-proofs.v1.json")
    native = document("logs/s2-06-s77-original-native-acceptance-20261201/native-inputs.v1.json")
    return {
        "root": root,
        "read": read,
        "digest": digest,
        "document": document,
        "requirements": read(requirements),
        "adr": read(adr),
        "handoff": handoff_shape,
        "handoff_markdown": handoff,
        "scope": actual["source_scope"],
        "bundle": actual,
        "plan_sha256": "sha256:" + digest(f"{plan}/semantic-plan-bundle.v1.json"),
        "compiler": document(f"{plan}/compiler-state.v1.json"),
        "chain": document(f"{plan}/semantic-chain-audit.v1.json"),
        "task_scope": document("docs/requirements/s2-06/windows-vdd-task-record.json"),
        "source_handoff": document("docs/requirements/s2-06/windows-vdd-source-scope-handoff.json"),
        "spec": read("_bmad-output/specs/spec-s2-06/SPEC.md"),
        "startup": read("PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs"),
        "loader": read("PhaseA.Platform/Configuration/PhaseAPlatformOptionsLoader.cs"),
        "program": read("PhaseA.Platform/Program.cs"),
        "proofs": proofs,
        "native": native,
    }


def _s80_validate(condition, failure_id):
    if not condition:
        print("FAILURE_ID:" + failure_id)
    assert condition, failure_id


def _s80_exact_scope(review):
    expected = {
        "PhaseA.Platform/PhaseA.Platform.csproj",
        "PhaseA.Platform/packages.lock.json",
        "docs/adr/ADR-0061-phase-b-c-identity-isolation-workspace-recovery-spine.md",
        "docs/requirements/s2-06/windows-vdd-input-read-roles.md",
        "docs/requirements/s2-06/windows-vdd-source-scope-handoff.json",
        "docs/requirements/s2-06/windows-vdd-task-record.json",
    }
    inputs = {row["path"]: row["sha256"] for row in review["scope"]["inputs"]}
    return (
        set(inputs) == expected and len(review["scope"]["inputs"]) == len(expected)
        and all(review["digest"](path) == sha for path, sha in inputs.items())
        and not (expected & set(review["scope"]["write_paths"]))
        and {"PhaseA.Platform/PhaseA.Platform.csproj", "PhaseA.Platform/packages.lock.json"}
        <= set(review["scope"]["read_paths"])
    )


def _s80_crosswalk(review):
    content = review["requirements"]
    expected = {
        1: (1, 2), 2: (2,), 3: (1, 3), 4: (2,), 5: (1, 4), 6: (4,),
        7: (6,), 8: (5,), 9: (5, 6), 10: (3, 6), 11: (7,), 12: (8,), 13: (9,),
    }
    roles = re.findall(r"^## FR-(\d+): S2-06-FR(\d+) / CAP-(\d+)$", content, re.M)
    matrix = re.findall(r"^\| S2-06-FR(\d+) [^\n]*?\| CAP-(\d+) \| .+? \| ([^|]+) \|$", content, re.M)
    specs = {
        int(fr): tuple(int(i) for i in re.findall(r"AC(\d+)", row))
        for fr, cap, row in matrix if int(fr) == int(cap)
    }
    scenario_ids = re.findall(r"^\| S2-06-AC(\d+) \|", content, re.M)
    return (
        len(matrix) == 13 and len(roles) == 13 and specs == expected
        and all(int(number) == int(fr) == int(cap) for number, fr, cap in roles)
        and {int(number) for number, _, _ in roles} == set(expected)
        and len(scenario_ids) == 9 and {int(i) for i in scenario_ids} == set(range(1, 10))
        and {scenario for row in specs.values() for scenario in row} == set(range(1, 10))
    )


def _s80_adoption(review):
    authority = review["handoff"]["source_authority"]
    adr = review["adr"].split("## Addendum (2026-10-28 S2-06 node ownership and test role boundaries)", 1)[1]
    return (
        authority["decisions"] == list(range(14, 27))
        and review["digest"](authority["adopted_spine"]) == authority["adopted_spine_sha256"]
        and "is accepted for the approved implementation scope" in adr and "AD-14 through" in adr and "AD-26" in adr
        and {"ADR-0033", "ADR-0034", "ADR-0035", "ADR-0038"} <= set(re.findall(r"ADR-\d{4}", review["adr"]))
        and "generation" in review["adr"] and "1..AD-13" in review["requirements"]
        and review["handoff"]["authorizes"] == []
    )


def _s80_current_scope(review):
    return (
        review["current_index"]["planSha256"] == review["plan_sha256"]
        and review["compiler"]["semantic_plan_sha256"] == review["plan_sha256"]
        and review["compiler"]["state"] == "plan-ready"
        and review["chain"]["valid"] is True and review["chain"]["authorizes"] == []
        and review["bundle"]["source_scope"]["authorizes"] == []
    )


def _s80_raw_ref(review, name):
    reference = review["native"]["files"][name]
    return "sha256:" + review["digest"](reference["path"]) == reference["sha256"]


def _s80_native_history_pending(review):
    claim = review["native"]
    ledger = review["proofs"]
    changed = {
        owner for owner, expected in claim["source_owners"].items()
        if "sha256:" + review["digest"](owner) != expected
    }
    return (
        claim["slice_id"] == "S77" and bool(changed)
        and _s80_raw_ref(review, "laptop_intake") and _s80_raw_ref(review, "worker")
        and "S77" not in ledger["native_pass_pairs"] and ledger["q8_executed"] is False
    )


def _s80_opening(review):
    scope = review["requirements"]
    return (
        "Formal account-product opening still requires Identity/password recovery/minimal soft-delete" in scope
        and "Formal account password/Direct Mail recovery/minimal soft-delete" in scope
        and "no new issuer, login method or secret product here" in scope
        and "single_node_test" in scope
        and review["proofs"]["q8_executed"] is False
    )


@pytest.fixture(scope="module")
def s80_current_review(s80_review):
    review = dict(s80_review)
    plan = "execution-plans/2026-12-07-s2-06-s24-role-fixtures-r11"
    index = review["document"]("logs/q7r11/rebind-r3-inputs/current-proof-for-s80.v1.json")
    native_path = "logs/q7r11/rebind-r3-inputs/native-inputs.v1.json"
    previous = review["plan_sha256"]
    actual = review["document"](f"{plan}/semantic-plan-bundle.v1.json")
    review.update(
        plan_sha256="sha256:" + review["digest"](f"{plan}/semantic-plan-bundle.v1.json"),
        scope=actual["source_scope"],
        bundle=actual,
        compiler=review["document"](f"{plan}/compiler-state.v1.json"),
        chain=review["document"](f"{plan}/semantic-chain-audit.v1.json"),
        previous_plan_sha256=previous,
        current_index=index,
        current_native_path=native_path,
        current_native=review["document"](native_path),
    )
    return review


def _s80_live_pair(review, slice_id):
    row = review["current_index"]["receipts"][slice_id]
    ready = review["document"](row["q7Ref"])
    terminal = review["document"](row["terminalRef"])
    assert ready["status"] == "pass" and terminal["verification_outcome"] == "pass"
    assert terminal["predicate_result"] is True
    assert ready["slice_id"] == terminal["slice_id"] == slice_id
    assert ready["plan_sha256"] == terminal["plan_hash"] == review["plan_sha256"]
    assert row["current"] is True and slice_id in review["current_index"]["currentPairs"]
    assert all("sha256:" + review["digest"](path) == sha
               for path, sha in terminal["production_hashes"].items())
    return ready, terminal


def _s80_current_windows_scope(review):
    import subprocess

    ready, terminal = _s80_live_pair(review, "S77")
    current = review["current_native"]
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"],
                                   cwd=review["root"], text=True).strip()
    assert ready["source_commit"] == head
    assert current["slice_id"] == "S77" and current["plan"]["sha256"] == review["plan_sha256"]
    assert current["scopes"]["active_runner_application_crash_recovery"] == "unverified"
    assert review["current_index"]["formalQ8"] is False
    assert all("sha256:" + review["digest"](path) == sha
               for path, sha in current["source_owners"].items())
    for name in ("package_manifest", "binary", "laptop_intake", "worker", "runner", "runner_trx", "runner_cleanup"):
        ref = current["files"][name]
        assert "sha256:" + review["digest"](ref["path"]) == ref["sha256"]
    run = review["document"](current["files"]["runner"]["path"])
    host = review["document"](current["files"]["laptop_intake"]["path"])
    cleanup = review["document"](current["files"]["runner_cleanup"]["path"])
    assert run["machine"].upper() == host["source_machine"].upper() == "CHATGPT"
    assert run["assembly_sha256"] == current["assembly_sha256"]
    assert current["files"]["binary"]["sha256"] == "sha256:" + current["assembly_sha256"]
    assert cleanup["testExit"] == 0 and cleanup["capturedAccountAbsent"] and cleanup["capturedProfileAbsent"]
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", terminal["candidate_hash"])
    return terminal


@pytest.mark.cer_assertion(
    "S206_ACTIVE_ENTRY_OPENING_NAMES_INDEPENDENT_BROWSER_NETWORK_PROOF_BOUNDARY",
    "S206_ACTIVE_ENTRY_OPENING_NAMES_INDEPENDENT_BROWSER_NETWORK_PROOF_DECISION",
)
def test_active_entry_opening_names_independent_browser_network_proof(s80_current_review):
    review = s80_current_review
    loader = review["loader"]
    declared = set(re.findall(r'const string \w+Name = "(PHASEA_[A-Z_]+)"', loader))
    active_witness = review["proofs"]["open_external_witnesses"]["S38-R2-2"]
    observed = (
        declared == {"PHASEA_LOGIN_ENDPOINT", "PHASEA_WORKBENCH_ENDPOINT", "PHASEA_ACTIVE_CONTENT_ORIGIN"}
        and "Active content remains closed until S2-05/S2-04B browser session/network isolation is proven"
        in review["requirements"]
        and active_witness["selector_diagnostic"] == "incomplete-assertion-mapping"
        and "S38-R2-2" not in review["proofs"]["native_pass_pairs"]
    )
    _s80_validate(observed, "S206_ACTIVE_ENTRY_OPENING_NAMES_INDEPENDENT_BROWSER_NETWORK_PROOF")


@pytest.mark.cer_assertion(
    "S206_STACK_COMPATIBILITY_PINS_AND_WINDOWS_CONTRACT_ARE_EXACT_BOUNDARY",
    "S206_STACK_COMPATIBILITY_PINS_AND_WINDOWS_CONTRACT_ARE_EXACT_DECISION",
)
def test_stack_compatibility_pins_and_windows_contract_are_exact(s80_current_review):
    review = s80_current_review
    from xml.etree import ElementTree

    project = ElementTree.fromstring(review["read"]("PhaseA.Platform/PhaseA.Platform.csproj"))
    dependencies = review["document"]("PhaseA.Platform/packages.lock.json")["dependencies"]["net8.0"]
    pins = {item.attrib["Include"]: item.attrib["Version"] for item in project.findall(".//PackageReference")}
    observed = (
        project.attrib["Sdk"] == "Microsoft.NET.Sdk.Web"
        and project.findtext(".//TargetFramework") == "net8.0"
        and pins == {"Microsoft.Data.Sqlite": "8.0.8", "SQLitePCLRaw.bundle_e_sqlite3": "2.1.7"}
        and all(dependencies[name]["resolved"] == value for name, value in pins.items())
        and "Windows production-owner service" in review["requirements"]
        and "No network SQLite" in review["requirements"]
    )
    _s80_validate(observed, "S206_STACK_COMPATIBILITY_PINS_AND_WINDOWS_CONTRACT_ARE_EXACT")


@pytest.mark.cer_assertion(
    "S206_AUTHORING_PROVENANCE_NEVER_GRANTS_EXECUTION_BOUNDARY",
    "S206_AUTHORING_PROVENANCE_NEVER_GRANTS_EXECUTION_DECISION",
)
def test_authoring_provenance_never_grants_execution(s80_current_review):
    review = s80_current_review
    task = review["task_scope"]
    observed = (
        _s80_current_scope(review) and _s80_exact_scope(review)
        and task["stage_actions"]["Quick Dev TDD"] == ["inspect-selection-read-only"]
        and task["authorizes"] == [] and review["source_handoff"]["authorizes"] == []
        and review["handoff"]["implementation_claim"].startswith("Design handoff only;")
    )
    _s80_validate(observed, "S206_AUTHORING_PROVENANCE_NEVER_GRANTS_EXECUTION")


@pytest.mark.cer_assertion(
    "S206_EXECUTION_TIER_CLAIMS_REQUIRE_ACTUAL_MATCHING_ISOLATION_EVIDENCE_BOUNDARY",
    "S206_EXECUTION_TIER_CLAIMS_REQUIRE_ACTUAL_MATCHING_ISOLATION_EVIDENCE_DECISION",
)
def test_execution_tier_claims_require_actual_matching_isolation_evidence(s80_current_review):
    review = s80_current_review
    local_ref = review["proofs"]["native_pass_pairs"]["S63"]["terminal"]
    local = review["document"](local_ref["path"])
    observed = (
        _s80_native_history_pending(review)
        and "sha256:" + review["digest"](local_ref["path"]) == local_ref["sha256"]
        and local["plan_hash"] == review["previous_plan_sha256"] and local["predicate_result"] is True
        and local["candidate_hash"].startswith("sha256:")
        and review["native"]["native_candidate"] != local["candidate_hash"]
        and _s80_current_windows_scope(review)["candidate_hash"]
        != _s80_live_pair(review, "S63")[1]["candidate_hash"]
    )
    _s80_validate(observed, "S206_EXECUTION_TIER_CLAIMS_REQUIRE_ACTUAL_MATCHING_ISOLATION_EVIDENCE")


@pytest.mark.cer_assertion(
    "S206_ALL_THIRTEEN_REQUIREMENTS_AND_NINE_SCENARIOS_HAVE_EXACT_FROZEN_CROSSWALK_BOUNDARY",
    "S206_ALL_THIRTEEN_REQUIREMENTS_AND_NINE_SCENARIOS_HAVE_EXACT_FROZEN_CROSSWALK_DECISION",
)
def test_all_thirteen_requirements_and_nine_scenarios_have_exact_frozen_crosswalk(s80_current_review):
    review = s80_current_review
    observed = _s80_crosswalk(review)
    _s80_validate(observed, "S206_ALL_THIRTEEN_REQUIREMENTS_AND_NINE_SCENARIOS_HAVE_EXACT_FROZEN_CROSSWALK")


@pytest.mark.cer_assertion(
    "S206_SAME_HOST_ACCEPTANCE_DOES_NOT_CERTIFY_DISTRIBUTED_OPERATION_BOUNDARY",
    "S206_SAME_HOST_ACCEPTANCE_DOES_NOT_CERTIFY_DISTRIBUTED_OPERATION_DECISION",
)
def test_same_host_acceptance_does_not_certify_distributed_operation(s80_current_review):
    review = s80_current_review
    observed = (
        _s80_native_history_pending(review)
        and "S63" in review["proofs"]["native_pass_pairs"]
        and "same-process boundary is not OS module isolation or a remote protocol" in review["handoff_markdown"]
        and "No network SQLite, second object storage, cross-node Worker" in review["requirements"]
    )
    _s80_validate(observed, "S206_SAME_HOST_ACCEPTANCE_DOES_NOT_CERTIFY_DISTRIBUTED_OPERATION")


@pytest.mark.cer_assertion(
    "S206_TRACEABILITY_RETAINS_THIRTEEN_FRS_AND_NINE_ACCEPTANCES_BOUNDARY",
    "S206_TRACEABILITY_RETAINS_THIRTEEN_FRS_AND_NINE_ACCEPTANCES_DECISION",
)
def test_traceability_retains_thirteen_frs_and_nine_acceptances(s80_current_review):
    review = s80_current_review
    text = review["requirements"]
    rows = re.findall(r"^\| CAP-(\d+) / S2-06-FR(\d+) \| .+? \| (AD-[^|]+) \| (AC[^|]+) \|$", text, re.M)
    adopted = review["read"](review["handoff"]["source_authority"]["adopted_spine"])
    adopted_rows = re.findall(r"^\| CAP-(\d+) / S2-06-FR(\d+) \| .+? \| (AD-[^|]+) \| (AC[^|]+) \|$", adopted, re.M)
    definitions = set(re.findall(r"^### (AD-\d+) ", text, re.M))
    observed = (
        _s80_crosswalk(review) and _s80_adoption(review) and len(rows) == 13 and rows == adopted_rows
        and {int(cap) for cap, _, _, _ in rows} == set(range(1, 14))
        and all(int(cap) == int(fr) and set(re.findall(r"AD-\d+", ads)) <= definitions
                for cap, fr, ads, _ in rows)
        and re.search(r"^\| CAP-12 / S2-06-FR12 \| [^|]+\| AD-24 \| AC08 \|", text, re.M) is not None
        and re.search(r"^\| CAP-13 / S2-06-FR13 \| [^|]+\| AD-14, AD-25 \| AC09 \|", text, re.M) is not None
    )
    _s80_validate(observed, "S206_TRACEABILITY_RETAINS_THIRTEEN_FRS_AND_NINE_ACCEPTANCES")


@pytest.mark.cer_assertion(
    "S206_EXTERNAL_CONTEXT_DOES_NOT_ADD_IMPLEMENTATION_NON_GOALS_BOUNDARY",
    "S206_EXTERNAL_CONTEXT_DOES_NOT_ADD_IMPLEMENTATION_NON_GOALS_DECISION",
)
def test_external_context_does_not_add_implementation_non_goals(s80_current_review):
    review = s80_current_review
    scope = review["requirements"]
    program = review["program"]
    observed = (
        "no React migration or new notification UI" in scope
        and "External PRD review history is a handoff fact, not source authority for product requirements" in scope
        and "Newrouge has not been inspected" in scope
        and "BrowserUiRenderer" in program
        and "<TargetFramework>net8.0</TargetFramework>" in review["read"]("PhaseA.Platform/PhaseA.Platform.csproj")
    )
    _s80_validate(observed, "S206_EXTERNAL_CONTEXT_DOES_NOT_ADD_IMPLEMENTATION_NON_GOALS")


@pytest.mark.cer_assertion(
    "S206_FORMAL_ACCOUNT_READINESS_WAITS_FOR_OWNING_RECOVERY_MAIL_SOFTDELETE_PROOFS_BOUNDARY",
    "S206_FORMAL_ACCOUNT_READINESS_WAITS_FOR_OWNING_RECOVERY_MAIL_SOFTDELETE_PROOFS_DECISION",
)
def test_formal_account_readiness_waits_for_owning_recovery_mail_softdelete_proofs(s80_current_review):
    review = s80_current_review
    observed = _s80_opening(review) and "existing test tokens" in review["requirements"]
    _s80_validate(observed, "S206_FORMAL_ACCOUNT_READINESS_WAITS_FOR_OWNING_RECOVERY_MAIL_SOFTDELETE_PROOFS")


@pytest.mark.cer_assertion(
    "S206_DRAFT_EXISTING_AUTH_COMPONENT_REMAINS_THE_SOLE_OWNER_OUTCOME",
    "S206_DRAFT_EXISTING_AUTH_COMPONENT_REMAINS_THE_SOLE_OWNER_PRESERVED",
)
def test_existing_auth_component_remains_the_sole_owner(s80_current_review):
    review = s80_current_review
    program = review["program"]
    authority = review["handoff"]["central_owner"]
    observed = (
        program.count("static async Task<AccountIdentity?> ResolveIdentityAsync(") == 1
        and "PhaseAAuth.ReadBearerOrHeaderToken(context.Request)" in program
        and "store.ResolveAccountByTokenHashAsync(" in program
        and authority["path"] == "PhaseA.Platform/Data/PhaseAMetadataStore.cs"
        and "existing_token_verification" in authority["operations"]
        and "no new issuer" in review["requirements"]
    )
    _s80_validate(observed, "S206_DRAFT_EXISTING_AUTH_COMPONENT_REMAINS_THE_SOLE_OWNER")


@pytest.mark.cer_assertion(
    "S206_CAPACITY_INTERFACE_DOES_NOT_DEPEND_ON_ACTUAL_MEASUREMENT_OR_REGISTRATION_BOUNDARY",
    "S206_CAPACITY_INTERFACE_DOES_NOT_DEPEND_ON_ACTUAL_MEASUREMENT_OR_REGISTRATION_DECISION",
)
def test_capacity_interface_does_not_depend_on_actual_measurement_or_registration(s80_current_review):
    review = s80_current_review
    contract = review["handoff"]["readback"]
    startup = review["startup"]
    observed = (
        contract["unmeasured"] == [False, None, None]
        and contract["capacity"] == ["nodeId", "online", "acceptNewAccounts", "measurementValid", "capacityRef", "readinessRef"]
        and re.search(r"LocalNodeCapacityReadback\(NodeId!, online, AcceptNewAccounts!\.Value, false, null, null\)", startup)
        and "S2-03A alone supplies a real measurement" in startup
        and "no numeric capacity is emitted" in review["requirements"]
    )
    _s80_validate(observed, "S206_CAPACITY_INTERFACE_DOES_NOT_DEPEND_ON_ACTUAL_MEASUREMENT_OR_REGISTRATION")


@pytest.mark.cer_assertion(
    "S206_WINDOWS_ACCEPTANCE_REFERENCES_ACTUAL_CURRENT_EVIDENCE_BOUNDARY",
    "S206_WINDOWS_ACCEPTANCE_REFERENCES_ACTUAL_CURRENT_EVIDENCE_DECISION",
)
def test_windows_acceptance_references_actual_current_evidence(s80_current_review):
    review = s80_current_review
    text = review["requirements"]
    observed = (
        _s80_crosswalk(review) and _s80_native_history_pending(review)
        and "all nine scenario results must name the actual implementation HEAD and retained raw evidence" in text
        and "True Windows Runner/ACL evidence required for OS claims" in text
        and "document lint is not that proof" in text
        and bool(re.fullmatch(r"sha256:[a-f0-9]{64}", review["native"]["native_candidate"]))
        and _s80_current_windows_scope(review)["verification_outcome"] == "pass"
    )
    _s80_validate(observed, "S206_WINDOWS_ACCEPTANCE_REFERENCES_ACTUAL_CURRENT_EVIDENCE")


@pytest.mark.cer_assertion(
    "S206_ARCHITECTURE_CONSTRAINT_KEEPS_REMOTE_MODE_UNAVAILABLE_CONTROL",
    "S206_ARCHITECTURE_CONSTRAINT_KEEPS_REMOTE_MODE_UNAVAILABLE_RESULT",
)
def test_architecture_constraint_keeps_remote_mode_unavailable(s80_current_review):
    review = s80_current_review
    observed = (
        _s80_adoption(review) and 'NodeTopology != "single_service"' in review["startup"]
        and "A distinct future remote topology needs its own accepted/authenticated protocol design" in review["requirements"]
        and "No additional governance platform or giant replacement ADR is needed" in review["requirements"]
    )
    _s80_validate(observed, "S206_ARCHITECTURE_CONSTRAINT_KEEPS_REMOTE_MODE_UNAVAILABLE")


@pytest.mark.cer_assertion(
    "S206_EACH_PLANNED_OBSERVATION_STAYS_BOUND_TO_ACTUAL_OWNER_AND_AUTHORIZED_INPUTS_BOUNDARY",
    "S206_EACH_PLANNED_OBSERVATION_STAYS_BOUND_TO_ACTUAL_OWNER_AND_AUTHORIZED_INPUTS_DECISION",
)
def test_each_planned_observation_stays_bound_to_actual_owner_and_authorized_inputs(s80_current_review):
    review = s80_current_review
    bundle = review["bundle"]
    bound = {record["slice_id"]: record for record in bundle["agent_contexts"]}
    failures = {record["failure_intent_id"]: record for record in bundle["failure_intents"]}
    observed = (
        len(bound) == len(bundle["slices"]) == review["current_index"]["currentSliceCount"]
        and all(
            set(row["acceptance_ids"]) == set(bound[row["slice_id"]]["acceptance_ids"])
            and all(fail_id in failures for fail_id in row["failure_intent_ids"])
            and bool(bound[row["slice_id"]]["validation_commands"])
            and all((review["root"] / path).is_file() for path in row["production_owners"])
            for row in bundle["slices"]
        )
        and "Preserve current UI module boundaries whenever an existing browser call is changed" in review["requirements"]
        and "A contract for a document or configuration boundary must observe its real owner" in review["requirements"]
    )
    _s80_validate(observed, "S206_EACH_PLANNED_OBSERVATION_STAYS_BOUND_TO_ACTUAL_OWNER_AND_AUTHORIZED_INPUTS")


@pytest.mark.cer_assertion(
    "S206_HANDOFF_EVIDENCE_DISTINGUISHES_EACH_ACTUAL_WORK_STAGE_BOUNDARY",
    "S206_HANDOFF_EVIDENCE_DISTINGUISHES_EACH_ACTUAL_WORK_STAGE_DECISION",
)
def test_handoff_evidence_distinguishes_each_actual_work_stage(s80_current_review):
    review = s80_current_review
    statuses = review["proofs"]
    pair = statuses["native_pass_pairs"]["S63"]
    local = review["document"](pair["terminal"]["path"])
    observed = (
        _s80_current_scope(review) and _s80_adoption(review)
        and _s80_live_pair(review, "S63")[1]["verification_outcome"] == "pass"
        and review["handoff"]["ordering"] == [
            "accepted_irreversible_authority", "restricted_interfaces_and_storage",
            "dispatch_implementation", "runtime_validation",
        ]
        and "This is design authoring, not implementation or runtime acceptance" in review["spec"]
        and local["schema"] == "quick-dev.stage-result.v2" and local["predicate_result"] is True
        and not statuses["q8_executed"] and "S77" not in statuses["native_pass_pairs"]
    )
    _s80_validate(observed, "S206_HANDOFF_EVIDENCE_DISTINGUISHES_EACH_ACTUAL_WORK_STAGE")


@pytest.mark.cer_assertion(
    "S206_LOCAL_TEST_SCOPE_EXCLUDES_FORMAL_ACCOUNT_MAIL_AND_DEPLOYMENT_BOUNDARY",
    "S206_LOCAL_TEST_SCOPE_EXCLUDES_FORMAL_ACCOUNT_MAIL_AND_DEPLOYMENT_DECISION",
)
def test_local_test_scope_excludes_formal_account_mail_and_deployment(s80_current_review):
    review = s80_current_review
    text = review["requirements"]
    observed = (
        _s80_opening(review) and "Production initialization/cutover is a separate authorized release operation" in text
        and "no test account/project transfer or secret reuse" in text
        and "No product implementation, tests, Windows resources, deployment" in " ".join(review["task_scope"]["scope_limits"])
    )
    _s80_validate(observed, "S206_LOCAL_TEST_SCOPE_EXCLUDES_FORMAL_ACCOUNT_MAIL_AND_DEPLOYMENT")


@pytest.mark.cer_assertion(
    "S206_READ_WRITE_AND_TRUE_EXCLUSIONS_HAVE_DISJOINT_EXACT_OWNERSHIP_BOUNDARY",
    "S206_READ_WRITE_AND_TRUE_EXCLUSIONS_HAVE_DISJOINT_EXACT_OWNERSHIP_DECISION",
)
def test_read_write_and_true_exclusions_have_disjoint_exact_ownership(s80_current_review):
    review = s80_current_review
    from fnmatch import fnmatchcase

    rows = review["bundle"]["slices"]
    read_paths = set(review["scope"]["read_paths"])
    write_paths = set(review["scope"]["write_paths"])
    observed = (
        _s80_exact_scope(review) and not (read_paths & write_paths)
        and all(
            not any(fnmatchcase(path, pattern) for pattern in context["forbidden_paths"]
                    for path in (*row["execution_snapshot_paths"], *row["allowed_write_paths"]))
            for row, context in zip(rows, review["bundle"]["agent_contexts"], strict=True)
        )
    )
    _s80_validate(observed, "S206_READ_WRITE_AND_TRUE_EXCLUSIONS_HAVE_DISJOINT_EXACT_OWNERSHIP")


@pytest.mark.cer_assertion(
    "S206_DELIVERED_BMAD_PROVENANCE_BINDS_ACTUAL_EXPORTS_AND_FIVE_ROLES_BOUNDARY",
    "S206_DELIVERED_BMAD_PROVENANCE_BINDS_ACTUAL_EXPORTS_AND_FIVE_ROLES_DECISION",
)
def test_delivered_bmad_provenance_binds_actual_exports_and_five_roles(s80_current_review):
    review = s80_current_review
    import subprocess

    header = review["spec"].split("---", 2)[1].split("sources:", 1)[1]
    exports = re.findall(r"path: ([^\n]+)\n    role: provenance", header)
    observed = (
        len(exports) == len(set(exports)) == 5
        and all((review["root"] / path).read_bytes() == subprocess.run(
            ["git", "cat-file", "blob", "HEAD:" + path], cwd=review["root"], capture_output=True, check=True,
        ).stdout for path in exports)
        and "do not claim downloaded-original byte identity" in review["requirements"]
    )
    _s80_validate(observed, "S206_DELIVERED_BMAD_PROVENANCE_BINDS_ACTUAL_EXPORTS_AND_FIVE_ROLES")


@pytest.mark.cer_assertion(
    "S206_SIX_REQUIRED_BINDINGS_KEEP_READ_ROLES_AND_EXACT_BYTES_BOUNDARY",
    "S206_SIX_REQUIRED_BINDINGS_KEEP_READ_ROLES_AND_EXACT_BYTES_DECISION",
)
def test_six_required_bindings_keep_read_roles_and_exact_bytes(s80_current_review):
    review = s80_current_review
    observed = _s80_exact_scope(review)
    _s80_validate(observed, "S206_SIX_REQUIRED_BINDINGS_KEEP_READ_ROLES_AND_EXACT_BYTES")


@pytest.mark.cer_assertion(
    "S206_UNSUPPORTED_TOPOLOGY_REQUIRES_ALL_COORDINATION_AUTH_AND_ENVIRONMENT_EVIDENCE_BOUNDARY",
    "S206_UNSUPPORTED_TOPOLOGY_REQUIRES_ALL_COORDINATION_AUTH_AND_ENVIRONMENT_EVIDENCE_DECISION",
)
def test_unsupported_topology_requires_all_coordination_auth_and_environment_evidence(s80_current_review):
    review = s80_current_review
    rule = review["requirements"]
    observed = (
        'NodeTopology != "single_service"' in review["startup"]
        and "CPU/memory/process/disk/cache/queue budgets" in rule
        and "locks/fencing, revocation/authentication and applicable Data Protection key evidence" in rule
        and "S77" not in review["proofs"]["native_pass_pairs"]
    )
    _s80_validate(observed, "S206_UNSUPPORTED_TOPOLOGY_REQUIRES_ALL_COORDINATION_AUTH_AND_ENVIRONMENT_EVIDENCE")


@pytest.mark.cer_assertion(
    "S206_ADOPTION_RECORD_HAS_NO_RUNTIME_OR_PERMISSION_GRANT_BOUNDARY",
    "S206_ADOPTION_RECORD_HAS_NO_RUNTIME_OR_PERMISSION_GRANT_DECISION",
)
def test_adoption_record_has_no_runtime_or_permission_grant(s80_current_review):
    review = s80_current_review
    observed = (
        _s80_adoption(review)
        and review["handoff"]["authorizes"] == []
        and review["handoff"]["implementation_claim"].startswith("Design handoff only;")
        and "This document grants no live mutation or release" in review["handoff_markdown"]
        and "No product implementation, tests, Windows resources, deployment" in " ".join(review["task_scope"]["scope_limits"])
    )
    _s80_validate(observed, "S206_ADOPTION_RECORD_HAS_NO_RUNTIME_OR_PERMISSION_GRANT")


@pytest.mark.cer_assertion(
    "S206_FORMAL_IDENTITY_OPENING_RETAINS_ITS_OWN_PREREQUISITES_BOUNDARY",
    "S206_FORMAL_IDENTITY_OPENING_RETAINS_ITS_OWN_PREREQUISITES_DECISION",
)
def test_formal_identity_opening_retains_its_own_prerequisites(s80_current_review):
    review = s80_current_review
    observed = (
        _s80_opening(review)
        and "existing test tokens" in review["requirements"]
        and review["handoff"]["readback"]["session"] == "existing_authenticated_accountId_username_role_plus_ownership"
    )
    _s80_validate(observed, "S206_FORMAL_IDENTITY_OPENING_RETAINS_ITS_OWN_PREREQUISITES")


@pytest.mark.cer_assertion(
    "S206_DRAFT_SCOPED_OWNER_ADOPTION_CONTROLS_TOPOLOGY_OUTCOME",
    "S206_DRAFT_SCOPED_OWNER_ADOPTION_CONTROLS_TOPOLOGY_PRESERVED",
)
def test_scoped_owner_adoption_controls_topology(s80_current_review):
    review = s80_current_review
    observed = _s80_adoption(review) and 'NodeTopology != "single_service"' in review["startup"]
    _s80_validate(observed, "S206_DRAFT_SCOPED_OWNER_ADOPTION_CONTROLS_TOPOLOGY")


@pytest.mark.cer_assertion(
    "S206_DRAFT_SEPARATE_PRODUCTION_RELEASE_STAYS_GATED_OUTCOME",
    "S206_DRAFT_SEPARATE_PRODUCTION_RELEASE_STAYS_GATED_PRESERVED",
)
def test_separate_production_release_stays_gated(s80_current_review):
    review = s80_current_review
    rule = review["requirements"]
    observed = (
        _s80_opening(review)
        and "with distinct role deployment and credentials" in rule
        and "no test account/project transfer or secret reuse" in rule
        and "Do not enable a separately hosted production role until an Accepted design and actual authenticated minimal-projection protocol exist"
        in rule
    )
    _s80_validate(observed, "S206_DRAFT_SEPARATE_PRODUCTION_RELEASE_STAYS_GATED")


@pytest.fixture(scope="module")
def s100_release_review(s80_review):
    previous = s80_review["document"]("logs/s2-06-continue-q8-20261202-goal-s33/S33-guards/current-native-proofs.v1.json")
    local_stages = {}
    for name in ("S33", "S52", "S80"):
        proof = previous["native_pass_pairs"][name]["terminal"]
        path = proof["path"]
        assert "sha256:" + s80_review["digest"](path) == proof["sha256"]
        local_stages[name] = s80_review["document"](path)
    return s80_review, previous, local_stages


@pytest.mark.cer_assertion(
    "S206_RELEASE_REQUIRES_OWNING_EXECUTION_REDACTION_AND_ACTIVE_ENTRY_WITNESSES_BOUNDARY",
    "S206_RELEASE_REQUIRES_OWNING_EXECUTION_REDACTION_AND_ACTIVE_ENTRY_WITNESSES_DECISION",
)
def test_release_requires_owning_execution_redaction_and_active_entry_witnesses(s100_release_review):
    review, previous, local_stages = s100_release_review
    text = review["requirements"]
    expected = {
        "Execution-boundary reauthorization": "S2-05/S2-04A",
        "ordinary run redaction/SLS/Sentry limits": "S2-03B",
        "active-content browser/session/network isolation": "S2-05/S2-04B",
    }
    observed = {
        control: re.search(re.escape(control) + r" \(([^)]+)\)", text)
        for control in expected
    }
    owning_requirements = all(match and match.group(1) == expected[control] for control, match in observed.items())
    local_limit = (
        all(stage["predicate_result"] and stage["plan_hash"] == review["plan_sha256"]
            and stage["authorizes"] == [] for stage in local_stages.values())
        and "remain actual release conditions for those consumers" in text
        and previous["q8_executed"] is False
        and "S38-R2-2" in previous["open_external_witnesses"]
    )
    if not (owning_requirements and local_limit):
        print("FAILURE_ID:S206_RELEASE_REQUIRES_OWNING_EXECUTION_REDACTION_AND_ACTIVE_ENTRY_WITNESSES")
    assert owning_requirements and local_limit


@pytest.mark.cer_assertion(
    "S206_EXECUTION_CLAIMS_HAVE_REAL_MATCHING_NATIVE_OR_SECOND_HOST_SCOPE_BOUNDARY",
    "S206_EXECUTION_CLAIMS_HAVE_REAL_MATCHING_NATIVE_OR_SECOND_HOST_SCOPE_DECISION",
)
def test_execution_claims_have_real_matching_native_or_second_host_scope(s100_release_review):
    review, previous, local_stages = s100_release_review
    history = review["native"]
    package = review["document"](history["files"]["package_manifest"]["path"])
    intake = review["document"](history["files"]["laptop_intake"]["path"])
    historical_native = (
        _s80_native_history_pending(review) and _s80_raw_ref(review, "package_manifest")
        and package["candidate"] == history["native_candidate"]
        and package["assembly_sha256"] == history["assembly_sha256"]
        and bool(intake["hashed_originals"])
    )
    local_stays_local = (
        all(stage["candidate_hash"] != history["native_candidate"] for stage in local_stages.values())
        and "same-process boundary is not OS module isolation or a remote protocol" in review["handoff_markdown"]
        and "actual authenticated minimal-projection protocol" in review["requirements"]
        and "S77" not in previous["native_pass_pairs"]
        and previous["q8_executed"] is False
    )
    if not (historical_native and local_stays_local):
        print("FAILURE_ID:S206_EXECUTION_CLAIMS_HAVE_REAL_MATCHING_NATIVE_OR_SECOND_HOST_SCOPE")
    assert historical_native and local_stays_local



@pytest.mark.cer_assertion(
    "S206_AD15_ACTIVE_CONTENT_SESSION_BOUNDARY_BOUNDARY",
    "S206_AD15_ACTIVE_CONTENT_SESSION_BOUNDARY_DECISION",
)
def test_active_content_stays_outside_the_platform_session(tmp_path):
    """ADR-0061 AD15: compare a normal browser session with the separate content surface."""
    import json
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    observed = tmp_path / "s38-browser-observation"
    driver = root / "logs/s2-06-s38-content-session-local-20261203/observe-current-session.py"
    completed = subprocess.run(
        [sys.executable, "-B", str(driver), str(observed)], cwd=root,
        shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=165,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads((observed / "browser-session-observations.json").read_bytes())
    assert result["processExited"]
    assert len({result["workbenchOrigin"], result["contentOrigin"], result["loginOrigin"]}) == 3
    bootstrap, ordinary = result["workbenchControls"]
    assert bootstrap["status"] == ordinary["status"] == 200
    assert bootstrap["sessionCookieIssued"] and ordinary["inputCookiePresent"]
    assert ordinary["authenticated"] and ordinary["sameFixtureIdentity"]
    assert not ordinary["bootstrapHeaderPresent"]
    assert ordinary["nodeId"] == ordinary["homeNodeId"] == "s38-browser-test-node"
    assert ordinary["purposes"]["activeContentReceivesPlatformSession"] is False
    content = result["content"]
    assert not (content["cookiePresent"] or content["authorizationPresent"] or content["platformHeaderPresent"])
    assert result["cookieScope"][0]["domain"] == "workbench.example.invalid"


@pytest.mark.cer_assertion(
    "S206_APPROVED_REVIEW_MUST_BIND_WINDOWS_ANCHOR_POLICY_BOUNDARY",
    "S206_APPROVED_REVIEW_MUST_BIND_WINDOWS_ANCHOR_POLICY_DECISION",
)
def test_approved_review_must_bind_windows_anchor_policy():
    """Recheck native observations of the fixed scheduler preflight before production effects."""
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    # ADR-0061: bind the current Windows preflight and cleanup observations.
    evidence = root / "logs/pr32-7a1810e17/s56-raw"
    raw_intake = (evidence / "intake.v1.json").read_bytes()
    assert hashlib.sha256(raw_intake).hexdigest() == "bfcf8d4bdc2386d45c51124584ade1dd8963300df39897ea140bb143599797d7"
    collected = json.loads(raw_intake)
    manifest_bytes = (evidence / "package-manifest.json").read_bytes()
    result = json.loads((evidence / "result.json").read_bytes())
    controls = (
        ("approved", "approved.json", "production", True),
        ("disallowedWriter", "disallowed-writer.json", "production", False),
        ("reparseAnchor", "reparse-anchor.json", "production", False),
        ("entryWithoutAnchor", "entry-without-anchor.json", "entry", True),
    )

    def matches(name, file, role, expected):
        data = (evidence / file).read_bytes()
        raw = json.loads(data)
        summary = result[name]
        return (
            hashlib.sha256(data).hexdigest() == summary["sha256"] == collected["files"][file]
            and raw["candidate"] == result["candidate"] == collected["candidate"]
            and raw["machine"] == result["machine"] == collected["machine"] == "CHATGPT"
            and raw["windows"] is True and raw["role"] == role
            and raw["allowed"] is expected and summary["expected"] is expected and summary["actual"] is expected
            and raw["refusal"] == (
                None if expected else "The Windows scheduler anchor has not passed read-only readiness checks."
            )
            and all(raw[key] is False for key in (
                "applicationStarted", "schedulerAcquisitionCalled", "databaseCreated", "workspaceCreated",
            ))
        )

    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    positions = [program.index(call) for call in (
        "options.RequireSchedulerAnchorReadiness();", "options.AcquireSchedulerOwnership()",
        "await SqliteMetadataSchema.InitializeSingleNodeTestAsync", "await Program.CompleteProductionStartupAsync(",
    )]
    # ADR-0061: native readiness, exclusive ownership and dirty persistence precede admission.
    startup_barrier = program.split("internal static async Task<SchedulerOwnedWork> CompleteProductionStartupAsync(", 1)[1]
    startup_barrier = startup_barrier.split("internal static void RetainSchedulerOwnership", 1)[0]
    admission_order = [startup_barrier.index(call) for call in (
        "await rereadBinding();", "initializeFacades();", "await verifyCleanup();",
        "composeEnabledConsumers();", "return SchedulerOwnedWork.BindProductionHost();",
    )]
    verified = (
        result["cleanupVerified"] is True and result["systemParentUnchanged"] is True and collected["shared_anchor_absent"] is True
        and result["error"] is None and result["cleanupError"] is None
        and result["approved"]["policy"] != result["disallowedWriter"]["policy"]
        and result["reparseAnchor"]["privateTargetPolicyMatches"] is True
        and positions == sorted(positions)
        and admission_order == sorted(admission_order)
        and all(matches(*control) for control in controls)
        and collected["files"]["package-manifest.json"] == hashlib.sha256(manifest_bytes).hexdigest()
        and json.loads(manifest_bytes)["candidateSha256"] == collected["candidate"]
        and collected["files"]["result.json"] == hashlib.sha256((evidence / "result.json").read_bytes()).hexdigest()
        and all(
            hashlib.sha256((root / path).read_bytes()).hexdigest() == digest
            for path, digest in collected["source_owners"].items()
        )
    )
    if not verified:
        print("FAILURE_ID:S206_APPROVED_REVIEW_MUST_BIND_WINDOWS_ANCHOR_POLICY")
    assert verified, result


import hashlib
import json
from pathlib import Path
import pytest

@pytest.fixture(scope="module")
def s14_local():
    root = Path(__file__).resolve().parents[2]
    evidence = (root / "logs/s206-unified-recovery-01/s14-current-intake/local-evidence.v1.json").read_bytes()
    assert hashlib.sha256(evidence).hexdigest() == "76f82db1b1783718587ecb30946f4470a5587cbccc7c226ccc5d2021e2664237"
    index = json.loads(evidence)
    result = {}
    for name, proof in index["actual_local_witnesses"].items():
        raw = (root / proof["ref"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == proof["sha256"]
        original = (root / proof["original"]["ref"]).read_bytes()
        assert hashlib.sha256(original).hexdigest() == proof["original"]["sha256"]
        assert original.splitlines(keepends=True).count(raw) == 1
        line = next(x for x in raw.decode("utf-8-sig").splitlines() if x.startswith("S206_"))
        assert json.loads(line.split(":", 1)[1]) == proof["observation"]
        result[name.split("/")[0]] = proof["observation"]
    return result

def s14_states(row):
    return [row[key] for key in ("initial", "online", "stopping", "stopped", "noHost")]


@pytest.mark.cer_assertion('S206_CAPACITY_SEPARATES_ONLINE_POLICY_AND_MEASUREMENT_CONTROL', 'S206_CAPACITY_SEPARATES_ONLINE_POLICY_AND_MEASUREMENT_RESULT')
def test_capacity_separates_online_policy_and_measurement(s14_local):
    rows = s14_local["S14-capacity-controls"]["rows"]
    assert len(rows) == 8 and {r["accepts"] for r in rows} == {True, False}
    for row in rows:
        current = s14_states(row)
        assert [x["Online"] for x in current] == [False, True, False, False, False]
        assert all(x["AcceptNewAccounts"] is row["accepts"] for x in current)
        assert all(x["MeasurementValid"] is False and x["ReadinessRef"] is None for x in current)


@pytest.mark.cer_assertion('S206_UNMEASURED_CAPACITY_HAS_NO_REFERENCES_CONTROL', 'S206_UNMEASURED_CAPACITY_HAS_NO_REFERENCES_RESULT')
def test_unmeasured_capacity_has_no_references(s14_local):
    required = {"NodeId", "Online", "AcceptNewAccounts", "MeasurementValid", "CapacityRef", "ReadinessRef"}
    for row in s14_local["S14-capacity-controls"]["rows"]:
        for state in s14_states(row):
            assert set(state) == required and state["MeasurementValid"] is False
            assert state["ReadinessRef"] is None and state["CapacityRef"] is None


@pytest.mark.cer_assertion('S206_CAPACITY_ONLINE_AND_POLICY_DO_NOT_MEAN_READY_BOUNDARY', 'S206_CAPACITY_ONLINE_AND_POLICY_DO_NOT_MEAN_READY_DECISION')
def test_capacity_online_and_policy_do_not_mean_ready(s14_local):
    row = s14_local["S14-entry-readback"]["capacity"]
    assert row["Online"] is True and row["AcceptNewAccounts"] is True
    assert row["MeasurementValid"] is False and row["CapacityRef"] is None and row["ReadinessRef"] is None


@pytest.mark.cer_assertion('S206_SCHEDULER_DIAGNOSTIC_TEXT_HAS_NO_OWNERSHIP_EFFECT_CONTROL', 'S206_SCHEDULER_DIAGNOSTIC_TEXT_HAS_NO_OWNERSHIP_EFFECT_RESULT')
def test_scheduler_diagnostic_text_has_no_ownership_effect(s14_local):
    lock = s14_local["S14-owned-lock"]
    statuses = [(row["whileHeld"], row["afterRelease"]) for row in lock["checks"]]
    assert len({row["diagnostic"] for row in lock["checks"]}) == 3
    assert statuses == [("sharing-conflict", "acquired")] * 3
    assert lock["serviceStarts"] == lock["runnerStarts"] == 0


@pytest.mark.cer_assertion('S206_SCOPE_READBACK_KEEPS_ONLINE_ADMISSION_AND_MEASUREMENT_MEANINGS_DISTINCT_BOUNDARY', 'S206_SCOPE_READBACK_KEEPS_ONLINE_ADMISSION_AND_MEASUREMENT_MEANINGS_DISTINCT_DECISION')
def test_scope_readback_keeps_online_admission_and_measurement_meanings_distinct(s14_local):
    rows = s14_local["S14-capacity-controls"]["rows"]
    observed = {(s["Online"], s["AcceptNewAccounts"], s["MeasurementValid"])
                for row in rows for s in s14_states(row)}
    assert observed == {(online, policy, False) for online in (False, True) for policy in (False, True)}


def s14_read_current_scope():
    from hashlib import sha256
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    # ADR-0061: preserve the historical scope and bind the current native originals.
    scope_bytes = (root / "logs/pr32-7a1810e17/pr32-scope.v1.json").read_bytes()
    assert sha256(scope_bytes).hexdigest() == "32d2ec8b02810832a2d6bf7e285e3259abacbdcef5f33c718b400c52676dbe89"
    manifest = json.loads(scope_bytes)
    raw = {}
    for kind, item in manifest["files"].items():
        content = (root / item["ref"]).read_bytes()
        assert sha256(content).hexdigest() == item["sha256"], kind
        raw[kind] = content
    for name, digest in manifest["source"].items():
        assert sha256((root / name).read_bytes()).hexdigest() == digest, name
    entry_text = next(line for line in raw["entry"].decode("utf-8-sig").splitlines()
                      if line.startswith("S206_S14_ENTRY_READBACK:"))
    entry = json.loads(entry_text.split(":", 1)[1])
    summary = json.loads(raw["windows_summary"])
    events = [json.loads(line) for line in raw["windows_events"].decode("utf-8-sig").splitlines()]
    archive = json.loads(raw["s8"])
    assert entry["assemblySha256"] == archive["candidate"] == manifest["candidate"]
    assert archive["cleanupVerified"] is True and archive["legacyHttpVerified"] is True
    s8_transfer = json.loads(raw["s8_transfer"])
    assert s8_transfer["candidate"] == manifest["candidate"] and s8_transfer["s8PassedCases"] == 1
    result_ref, = (item for item in s8_transfer["files"] if item["name"] == "s8-result.json")
    assert result_ref["sha256"] == manifest["files"]["s8"]["sha256"]
    assert summary["machine"] == "CHATGPT" and summary["result"] == "passed"
    assert summary["allCapturedProcessesExited"] is True and not summary["cleanupErrors"]
    assert not summary["sharedSurvivors"] and not summary["runtimeTreePresent"] and not summary["appCopyPresent"]
    assert s14_event(events, "app-extracted")["details"]["sha256"] == manifest["candidate"]
    return root, entry, summary, events, archive, raw["startup_refusal"].decode("utf-8")


def s14_event(events, event, **selection):
    selected = [row for row in events if row["event"] == event
                and all(row["details"].get(k) == v for k, v in selection.items())]
    assert len(selected) == 1, (event, selection, len(selected))
    return selected[0]


@pytest.fixture(scope="module")
def s14_scope():
    return s14_read_current_scope()


def s14_production_workbench(archive, entry):
    result = archive["observations"]["cancel"]
    denial = next(row for row in entry["facades"] if row["name"] == "cancel")
    assert denial == {"name": "cancel", "status": 403, "code": "role_disabled", "privateResponse": True}
    assert archive["workspaceRegistrations"] == 1
    assert result["status"] == 200 and result["body"]["status"] == "cancel"
    assert result["body"]["runId"] and "no-store" in result["cacheControl"]


@pytest.mark.cer_assertion(
    "S206_MULTIPLE_RUNNERS_SHARE_OBSERVED_SINGLE_PRODUCTION_OWNER_BOUNDARY",
    "S206_MULTIPLE_RUNNERS_SHARE_OBSERVED_SINGLE_PRODUCTION_OWNER_DECISION",
)
def test_multiple_runners_share_observed_single_production_owner(s14_scope, s54_physical_readback):
    """ADR-0061 AD15/18: tie native owned Runners to one physical scheduling boundary."""
    from test_node_scheduling_owner import CANDIDATE, _read_native, _verify_native

    _, entry, _, events, _, _ = s14_scope
    assert entry["assemblySha256"] == CANDIDATE
    assert s14_native_competition(s14_scope).name == "scheduler.lock"
    launch = s14_event(events, "launch-plan", label="first")["details"]["isolatedEnvironment"]
    assert launch["PHASEA_NODE_TOPOLOGY"] == "single_service"
    assert launch["PHASEA_ENABLED_ROLES"] == "entry,production"

    _verify_native()
    active = _read_native("active-owned-runners.json")
    capacity = active["capacity"]
    assert active["servicePid"] not in {runner["Pid"] for runner in active["children"]}
    assert len({row["ProjectId"] for row in active["runs"]}) == 2
    assert {row["NodeId"] for row in active["before"]} == {capacity["NodeId"]}
    assert {row["AccountHome"] for row in active["before"]} == {capacity["NodeId"]}

    baseline = s54_physical_readback["baseline"]
    expanded = s54_physical_readback["runners"]
    assert len(baseline["runners"]) == 1 and len(set(expanded["runners"])) == 3
    assert expanded["runners"][:1] == baseline["runners"]
    assert expanded["physicalRows"] == baseline["physicalRows"] == [baseline["capacity"]["NodeId"]]
    assert expanded["capacity"] == baseline["capacity"]


def s14_native_competition(scope):
    from pathlib import PureWindowsPath

    root, _, summary, rows, _, refusal = scope
    first = s14_event(rows, "process-start", label="first")
    first_lock = s14_event(rows, "first-lock-observed")
    second = s14_event(rows, "process-start", label="second")
    second_exit = s14_event(rows, "process-exit", label="second")
    health_before = s14_event(rows, "health-response", label="first-before-second")
    health_after = s14_event(rows, "health-response", label="first-after-second")
    observed = [first, first_lock, health_before, second, second_exit, health_after]
    assert [event["utc"] for event in observed] == sorted(event["utc"] for event in observed)
    fixed = PureWindowsPath("C:/ProgramData/JiMuYun/PhaseA/node-owner/scheduler.lock")
    assert PureWindowsPath(first_lock["details"]["path"]) == fixed
    assert health_before["details"]["pid"] == first_lock["details"]["pid"] == health_after["details"]["pid"]
    for item in (health_before["details"], health_after["details"]):
        assert item["status"] == 200 and item["lockPresent"] is True
        assert {listener["OwningProcess"] for listener in item["listeners"]} == {item["pid"]}
    assert second["details"]["pid"] == second_exit["details"]["pid"] and second_exit["details"]["code"] != 0
    assert str(fixed) in refusal and "OpenSchedulerOwnershipHandle" in refusal and "AcquireSchedulerOwnership" in refusal
    competition = s14_event(rows, "competition-evaluation")["details"]
    assert competition["lockCompetitionInLogs"] and not competition["portOrConfigurationFailureInLogs"]
    db_check = s14_event(rows, "second-database-post-exit")["details"]
    assert not db_check["databaseExists"] and not db_check["parentExists"]
    assert summary["lockCompetitionVerified"] is True
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    startup = ("options.AcquireSchedulerOwnership()", "await SqliteMetadataSchema.InitializeSingleNodeTestAsync",
               "builder.Services.AddHostedService", "await Program.CompleteProductionStartupAsync(")
    positions = [program.index(item) for item in startup]
    assert sorted(positions) == positions
    # ADR-0061: opening scheduler work follows both recovery and enabled consumer composition.
    barrier = program.split("internal static async Task<SchedulerOwnedWork> CompleteProductionStartupAsync(", 1)[1]
    barrier = barrier.split("internal static void RetainSchedulerOwnership", 1)[0]
    assert barrier.index("await verifyCleanup();") < barrier.index("composeEnabledConsumers();")
    assert barrier.index("composeEnabledConsumers();") < barrier.index("return SchedulerOwnedWork.BindProductionHost();")
    return fixed


@pytest.mark.cer_assertion('S206_UNMEASURED_CAPACITY_AND_TIMEOUTS_STAY_WITH_ORIGINAL_OWNERS_BOUNDARY', 'S206_UNMEASURED_CAPACITY_AND_TIMEOUTS_STAY_WITH_ORIGINAL_OWNERS_DECISION')
def test_unmeasured_capacity_and_timeouts_stay_with_original_owners(s88_consumer_topology):
    root, row = s88_consumer_topology
    assert _s88_limits(root, row)
    assert row["capacity"]["MeasurementValid"] is False
    assert row["capacity"]["CapacityRef"] is None and row["capacity"]["ReadinessRef"] is None
    text = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    assert "S2-03A supplies real measurement; no numeric capacity or timeout is invented here." in text


@pytest.mark.cer_assertion('S206_EXCLUSIVE_NODE_OWNER_PRECEDES_SCHEMA_AND_CONSUMERS_CONTROL', 'S206_EXCLUSIVE_NODE_OWNER_PRECEDES_SCHEMA_AND_CONSUMERS_RESULT')
def test_exclusive_node_owner_precedes_schema_and_consumers(s14_scope):
    assert s14_native_competition(s14_scope).name == "scheduler.lock"


@pytest.mark.cer_assertion('S206_PHYSICAL_COUNT_IS_ONE_AND_MEASUREMENT_IS_OWNED_EXTERNALLY_BOUNDARY', 'S206_PHYSICAL_COUNT_IS_ONE_AND_MEASUREMENT_IS_OWNED_EXTERNALLY_DECISION')
def test_physical_count_is_one_and_measurement_is_owned_externally(s14_scope, s54_physical_readback):
    root, _, _, _, _, _ = s14_scope
    for row in s54_physical_readback.values():
        assert row["physicalRows"] == [row["capacity"]["NodeId"]]
        assert row["capacity"]["MeasurementValid"] is False
        assert row["capacity"]["CapacityRef"] is None and row["capacity"]["ReadinessRef"] is None
    assert "S2-03A later supplies actual measurement" in (
        root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md"
    ).read_text(encoding="utf-8")


@pytest.mark.cer_assertion('S206_CAPACITY_DTO_EXPOSES_SIX_FIELDS_ONCE_PER_PHYSICAL_NODE_BOUNDARY', 'S206_CAPACITY_DTO_EXPOSES_SIX_FIELDS_ONCE_PER_PHYSICAL_NODE_DECISION')
def test_capacity_dto_exposes_six_fields_once_per_physical_node(s14_local, s54_physical_readback):
    keys = {"NodeId", "Online", "AcceptNewAccounts", "MeasurementValid", "CapacityRef", "ReadinessRef"}
    matrix = [state for row in s14_local["S14-capacity-controls"]["rows"] for state in s14_states(row)]
    assert {row["Online"] for row in matrix} == {True, False} and {row["AcceptNewAccounts"] for row in matrix} == {True, False}
    assert all(set(row) == keys and row["MeasurementValid"] is False for row in matrix)
    assert all(row["physicalRows"] == [row["capacity"]["NodeId"]] for row in s54_physical_readback.values())


@pytest.mark.cer_assertion('S206_WINDOWS_TEST_TOPOLOGY_READBACK_IS_EXPLICIT_CONTROL', 'S206_WINDOWS_TEST_TOPOLOGY_READBACK_IS_EXPLICIT_RESULT')
def test_windows_test_topology_readback_is_explicit(s14_scope, s54_physical_readback):
    _, _, _, events, archive, _ = s14_scope
    assert s14_native_competition(s14_scope).name == "scheduler.lock"
    launch = s14_event(events, "launch-plan", label="first")["details"]["isolatedEnvironment"]
    assert launch["PHASEA_NODE_SCOPE"] == "single_node_test" and launch["PHASEA_NODE_TOPOLOGY"] == "single_service"
    assert launch["PHASEA_ENABLED_ROLES"] == "entry,production"
    assert archive["workspaceRegistrations"] == 1 and archive["observations"]["cancel"]["status"] == 200
    assert all(row["physicalRows"] == row["homes"] == [row["capacity"]["NodeId"]]
               for row in s54_physical_readback.values())


@pytest.mark.cer_assertion('S206_OPENING_REQUIRES_OWNER_STAGE_EVIDENCE_CONTROL', 'S206_OPENING_REQUIRES_OWNER_STAGE_EVIDENCE_RESULT')
def test_opening_requires_owner_stage_evidence(s14_scope):
    root, entry, summary, _, archive, _ = s14_scope
    requirement = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    assert "active-content browser/session/network isolation (S2-05/S2-04B) remain actual release conditions" in requirement
    assert "Identity/Direct Mail and minimal soft-delete remain before formal account-product opening" in requirement
    assert "Formal account password/recovery/minimal soft-delete, HTTPS before opening" in requirement
    assert "Formal production initialization is separate and cannot reuse test secrets" in requirement
    assert summary["scope"].startswith("Windows loopback") and entry["scope"] == "single_node_test"
    assert archive["startupPreflight"] and entry["advertisedPlacement"] is False


@pytest.mark.cer_assertion('S206_SINGLE_TEST_SCOPE_IS_EXPLICIT_IN_READBACK_CONTROL', 'S206_SINGLE_TEST_SCOPE_IS_EXPLICIT_IN_READBACK_RESULT')
def test_single_test_scope_is_explicit_in_readback(s14_scope):
    _, entry, _, _, _, _ = s14_scope
    assert entry["scope"] == "single_node_test" and entry["advertisedPlacement"] is False
    assert entry["sessionPass"] and entry["capacity"]["NodeId"] == "s206-entry-witness"


@pytest.mark.cer_assertion('S206_LOCAL_CAPACITY_SCOPE_REMAINS_TEST_AND_UNMEASURED_BOUNDARY', 'S206_LOCAL_CAPACITY_SCOPE_REMAINS_TEST_AND_UNMEASURED_DECISION')
def test_local_capacity_scope_remains_test_and_unmeasured(s14_scope, s14_local):
    _, entry, _, _, _, _ = s14_scope
    assert entry["scope"] == "single_node_test"
    states = [state for row in s14_local["S14-capacity-controls"]["rows"] for state in s14_states(row)]
    assert {(x["Online"], x["AcceptNewAccounts"]) for x in states} == {
        (True, True), (True, False), (False, True), (False, False),
    }
    assert all(x["MeasurementValid"] is False and x["CapacityRef"] is None and x["ReadinessRef"] is None
               for x in states)


@pytest.mark.cer_assertion('S206_UNKNOWN_CAPACITY_KEEPS_NO_MEASUREMENT_OR_PLACEMENT_BOUNDARY', 'S206_UNKNOWN_CAPACITY_KEEPS_NO_MEASUREMENT_OR_PLACEMENT_DECISION')
def test_unknown_capacity_keeps_no_measurement_or_placement(s14_scope, s14_local):
    _, entry, _, _, archive, _ = s14_scope
    assert entry["advertisedPlacement"] is False
    for row in s14_local["S14-capacity-controls"]["rows"]:
        for state in s14_states(row):
            assert state["MeasurementValid"] is False and state["CapacityRef"] is None and state["ReadinessRef"] is None
            assert not any(field in state for field in ("Capacity", "MeasuredCapacity", "Placement"))
    s14_production_workbench(archive, entry)


@pytest.mark.cer_assertion('S206_UNAVAILABLE_MEASUREMENT_HAS_INVALID_NULL_NO_NUMBER_READBACK_BOUNDARY', 'S206_UNAVAILABLE_MEASUREMENT_HAS_INVALID_NULL_NO_NUMBER_READBACK_DECISION')
def test_unavailable_measurement_has_invalid_null_no_number_readback(s14_local):
    expected = {"NodeId", "Online", "AcceptNewAccounts", "MeasurementValid", "CapacityRef", "ReadinessRef"}
    for row in s14_local["S14-capacity-controls"]["rows"]:
        missing = row["noHost"]
        assert set(missing) == expected
        assert missing["Online"] is False and missing["MeasurementValid"] is False
        assert missing["CapacityRef"] is None and missing["ReadinessRef"] is None


@pytest.mark.cer_assertion('SCHEDULER_TOPOLOGY_REJECTION_BOUNDARY', 'SCHEDULER_TOPOLOGY_REJECTION_RESULT')
def test_startup_denies_independent_scheduler_before_admission(s14_scope, s14_local):
    assert s14_native_competition(s14_scope).name == "scheduler.lock"
    assert s14_local["S14-capacity-controls"]["unsupported"] == ["independent", "multi_dotnet"]


@pytest.mark.cer_assertion('S206_RUNNER_INSTANCE_MULTIPLICITY_NEVER_MULTIPLIES_PHYSICAL_COUNT_BOUNDARY', 'S206_RUNNER_INSTANCE_MULTIPLICITY_NEVER_MULTIPLIES_PHYSICAL_COUNT_DECISION')
def test_runner_instance_multiplicity_never_multiplies_physical_count(s54_physical_readback):
    baseline = s54_physical_readback["baseline"]
    runners = s54_physical_readback["runners"]
    instance = s54_physical_readback["instance"]
    assert len(baseline["runners"]) == 1 and len(set(runners["runners"])) == 3
    assert baseline["instance"] != instance["instance"]
    for row in (baseline, runners, instance):
        assert row["physicalRows"] == [row["capacity"]["NodeId"]] == baseline["physicalRows"]
        assert row["capacity"] == baseline["capacity"]


@pytest.mark.cer_assertion('S206_PROTECTED_SCHEDULER_ANCHOR_IGNORES_INSTANCE_LABELS_BOUNDARY', 'S206_PROTECTED_SCHEDULER_ANCHOR_IGNORES_INSTANCE_LABELS_DECISION')
def test_protected_scheduler_anchor_ignores_instance_labels(s14_scope):
    _, _, _, rows, _, _ = s14_scope
    fixed = s14_native_competition(s14_scope)
    first, second = s14_event(rows, "instance-plans")["details"]
    assert first["node"] != second["node"] and first["db"] != second["db"]
    assert first["port"] != second["port"]
    for item in (first, second):
        from pathlib import PureWindowsPath
        assert not fixed.is_relative_to(PureWindowsPath(item["dbParent"]))
        assert not fixed.is_relative_to(PureWindowsPath(item["hosted"]))


@pytest.mark.cer_assertion("S206_RETAINED_LIMITS_AND_INDEPENDENT_TOPOLOGY_GATES_ARE_EXPLICIT_BOUNDARY",
                           "S206_RETAINED_LIMITS_AND_INDEPENDENT_TOPOLOGY_GATES_ARE_EXPLICIT_DECISION")
def test_retained_limits_and_independent_topology_gates_are_explicit(s88_consumer_topology):
    root, row = s88_consumer_topology
    assert _s88_limits(root, row)
    _, categories = _s88_policy(root)
    assert len(categories) == 6 and all(categories.values())
    actual = {case["topology"]: case for case in row["variants"]}
    assert actual["single_service"]["permitted"]
    assert all(not actual[k]["permitted"] and "independent schedulers are unsupported" in actual[k]["error"]
               for k in ("independent", "multi_dotnet"))


@pytest.mark.cer_assertion("S206_UNPROVEN_READINESS_HAS_NO_NEW_PLACEMENT_OR_BUDGET_AUTHORITY_BOUNDARY",
                           "S206_UNPROVEN_READINESS_HAS_NO_NEW_PLACEMENT_OR_BUDGET_AUTHORITY_DECISION")
def test_unproven_readiness_has_no_new_placement_or_budget_authority(s14_scope, s14_local, s88_consumer_topology):
    _, entry, _, _, _, _ = s14_scope
    root, row = s88_consumer_topology
    nodes = [state for item in s14_local["S14-capacity-controls"]["rows"] for state in s14_states(item)]
    assert nodes and all(not state["MeasurementValid"] and state["CapacityRef"] is None
                         and state["ReadinessRef"] is None for state in nodes)
    assert any(state["Online"] and state["AcceptNewAccounts"] for state in nodes)
    assert not entry["advertisedPlacement"] and entry["scope"] == "single_node_test"
    assert _s88_limits(root, row)
    for field in ("MaxConcurrentProjectCreations", "MaxConcurrentProjectCreationsPerAccount", "MaxConcurrentOtherRuns"):
        assert entry[field] == row["defaults"][field]


@pytest.mark.cer_assertion("S206_SINGLE_SERVICE_USES_ONE_SHARED_LOCAL_QUEUE_AND_BUDGET_OWNER_BOUNDARY",
                           "S206_SINGLE_SERVICE_USES_ONE_SHARED_LOCAL_QUEUE_AND_BUDGET_OWNER_DECISION")
def test_single_service_uses_one_shared_local_queue_and_budget_owner(s14_scope, s54_physical_readback):
    root, entry, _, events, _, _ = s14_scope
    base = s54_physical_readback["baseline"]
    alternatives = [s54_physical_readback[k] for k in ("runners", "roles", "instance")]
    assert len(base["runners"]) == 1 and len(set(alternatives[0]["runners"])) == 3
    assert alternatives[1]["adapters"] == ["entry", "production"]
    assert all(case["physicalRows"] == base["physicalRows"] == [base["capacity"]["NodeId"]]
               and case["capacity"] == base["capacity"] for case in alternatives)
    assert s14_native_competition(s14_scope).name == "scheduler.lock"
    environment = s14_event(events, "launch-plan", label="first")["details"]["isolatedEnvironment"]
    assert environment["PHASEA_NODE_TOPOLOGY"] == "single_service"
    assert not entry["ordinaryQueueRegistered"]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    queue_owner = program.split("var ownedRunnerQueues = ", 1)[1].split("if (options.ProductionRoleEnabled)", 1)[0]
    assert program.count("var ownedRunnerQueues = ") == 1 and "ownedRunnerQueues.Add(queue)" in queue_owner
    for budget in ("ProjectCreations", "OtherRuns", "PrototypeCreations", "AssetGenerations", "WebPreviews"):
        assert f"options.MaxConcurrent{budget}" in program



def _read_access_setting_observations(tmp_path, prefix="S206_ACCESS_CONTINUITY:"):
    """ADR-0061 AD15: compare each independent input and its persisted identities."""
    import subprocess
    from trx_support import read_observations

    result_dir = tmp_path / "s48-continuity-trx"
    result = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
            "--no-restore", "--filter",
            "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.AccessSettingsRetainEstablishedIdentity",
            "--logger", "trx;LogFileName=s48-continuity.trx", "--results-directory", str(result_dir),
        ],
        cwd=Path(__file__).resolve().parents[2], shell=False,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    return read_observations(
        result, result_dir,
        "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.AccessSettingsRetainEstablishedIdentity",
        prefix,
    )


def _read_s54_native_observations(prefix):
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s54-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeConfigurationTests.PhysicalNodeReadbackIgnoresDiagnosticLabels"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, prefix)


@pytest.fixture(scope="module")
def s5_physical_readback():
    observations = _read_s54_native_observations("S206_S54_PHYSICAL_READBACK:")
    rows = {row["variant"]: row for row in observations}
    assert len(observations) == 4 and rows.keys() == {"baseline", "runners", "roles", "instance"}
    return rows


@pytest.mark.cer_assertion(
    "S206_ENDPOINT_AND_PORT_CHANGES_KEEP_ALL_STABLE_IDS_SEPARATELY_BOUNDARY",
    "S206_ENDPOINT_AND_PORT_CHANGES_KEEP_ALL_STABLE_IDS_SEPARATELY_DECISION",
)
def test_endpoint_and_port_changes_keep_all_stable_ids_separately(tmp_path):
    """ADR-0061 AD15: address edits leave physical and logical identities stable."""
    rows = {row["variant"]: row for row in _read_access_setting_observations(tmp_path)}
    baseline, endpoint, port = (rows[name] for name in ("baseline", "endpoint", "port"))
    assert endpoint["endpoint"] != baseline["endpoint"] == port["endpoint"]
    assert port["port"] != baseline["port"] == endpoint["port"]
    assert baseline["instance"] == endpoint["instance"] == port["instance"] is None
    identity = ("node", "account", "project")
    expected = ("s48-physical-node", "s48-account", "s48-project")
    if any(tuple(row[key] for key in identity) != expected for row in (baseline, endpoint, port)):
        print("FAILURE_ID:S206_ENDPOINT_AND_PORT_CHANGES_KEEP_ALL_STABLE_IDS_SEPARATELY")
        pytest.fail("Changing one address setting changed a persisted identity")


@pytest.mark.cer_assertion(
    "S206_PHYSICAL_COUNTS_REMAIN_ONE_WITH_MULTIPLE_RUNNER_OR_DIAGNOSTIC_LABELS_BOUNDARY",
    "S206_PHYSICAL_COUNTS_REMAIN_ONE_WITH_MULTIPLE_RUNNER_OR_DIAGNOSTIC_LABELS_DECISION",
)
def test_physical_counts_remain_one_with_multiple_runner_or_diagnostic_labels(s5_physical_readback):
    """ADR-0061 AD15: diagnostic labels leave the local candidate and capacity stable."""
    baseline, runners, instance = (s5_physical_readback[k] for k in ("baseline", "runners", "instance"))
    assert len(baseline["runners"]) == 1 and len(set(runners["runners"])) == 3
    assert runners["runners"][:1] == baseline["runners"] == instance["runners"]
    assert baseline["instance"] == runners["instance"] != instance["instance"]
    node = "s54-physical-node"
    expected = [{"account": "s54-owner", "project": "s54-project",
                 "workspace": "s54-workspace", "projectNode": node}]
    stable = all(
        row["identities"] == expected and row["physicalRows"] == row["homes"] == [node]
        and row["candidate"] == node and row["capacity"] == baseline["capacity"]
        for row in (baseline, runners, instance)
    )
    if not stable:
        print("FAILURE_ID:S206_PHYSICAL_COUNTS_REMAIN_ONE_WITH_MULTIPLE_RUNNER_OR_DIAGNOSTIC_LABELS")
    assert stable, s5_physical_readback


@pytest.mark.cer_assertion(
    "S206_ENDPOINT_VALIDATION_IS_INDEPENDENT_OF_PROTECTED_OWNERSHIP_BOUNDARY",
    "S206_ENDPOINT_VALIDATION_IS_INDEPENDENT_OF_PROTECTED_OWNERSHIP_DECISION",
)
def test_endpoint_validation_is_independent_of_protected_ownership(tmp_path):
    """ADR-0061 AD15: verify endpoint purposes alongside unchanged fixture ownership."""
    rows = _read_access_setting_observations(tmp_path, "S206_ENDPOINT_OWNERSHIP:")
    baseline, *variants = rows
    assert baseline["label"] == "baseline" and not baseline["rejected"]
    changes = {
        "valid-login": ("login", False), "valid-workbench": ("workbench", False),
        "valid-content": ("content", False), "invalid-login": ("login", True),
        "invalid-workbench": ("workbench", True), "invalid-content": ("content", True),
    }
    assert [row["label"] for row in variants] == list(changes)
    fields = ("login", "workbench", "content")
    stable = all(
        (row["node"], row["home"], row["project"], row["projectNode"]) ==
        ("s48-physical-node", "s48-physical-node", "s48-project", "s48-physical-node")
        for row in rows
    )
    decisions = all(
        row["rejected"] == changes[row["label"]][1]
        and {field for field in fields if row[field] != baseline[field]} ==
        (set() if row["rejected"] else {changes[row["label"]][0]})
        for row in variants
    )
    if not (stable and decisions):
        print("FAILURE_ID:S206_ENDPOINT_VALIDATION_IS_INDEPENDENT_OF_PROTECTED_OWNERSHIP")
    assert stable and decisions, rows


@pytest.mark.cer_assertion(
    "S206_CLOSED_ACCEPTANCE_POLICY_PRESERVES_EXISTING_LOCAL_HOMES_BOUNDARY",
    "S206_CLOSED_ACCEPTANCE_POLICY_PRESERVES_EXISTING_LOCAL_HOMES_DECISION",
)
def test_closed_acceptance_policy_preserves_existing_local_homes():
    """ADR-0061 AD15: close admission without reassignment of existing fixtures."""
    observations = _read_s54_native_observations("S206_CLOSED_ADMISSION:")
    enabled, disabled = observations["admission"]
    expected = [["s54-owner", "s54-physical-node", "s54-project", "s54-physical-node"]]
    stable = (
        enabled["admit"] and not enabled["closed"] and enabled["selected"] == "s54-physical-node"
        and not disabled["admit"] and disabled["closed"] and disabled["selected"] is None
        and enabled["existing"] == disabled["existing"] == expected
        and all(item["EntryRoleEnabled"] and item["ProductionRoleEnabled"] for item in (enabled, disabled))
        and observations["fixtureUnchanged"]
    )
    if not stable:
        print("FAILURE_ID:S206_CLOSED_ACCEPTANCE_POLICY_PRESERVES_EXISTING_LOCAL_HOMES")
    assert stable, observations


@pytest.mark.cer_assertion(
    "S206_INSTANCE_DIAGNOSTICS_DO_NOT_CHANGE_HOME_OR_CAPACITY_BOUNDARY",
    "S206_INSTANCE_DIAGNOSTICS_DO_NOT_CHANGE_HOME_OR_CAPACITY_DECISION",
)
def test_instance_diagnostics_do_not_change_home_or_capacity(s5_physical_readback):
    """ADR-0061 AD15: compare normal persisted readback after an isolated label change."""
    before = s5_physical_readback["baseline"]
    after = s5_physical_readback["instance"]
    assert (before["instance"], after["instance"]) == ("instance-a", "instance-b")
    assert before["runners"] == after["runners"]
    assert before["adapters"] == after["adapters"]
    assert before["homes"] == after["homes"] == ["s54-physical-node"]
    assert before["capacity"] == after["capacity"]
    assert before["identities"] == after["identities"]

    archive = Path(__file__).resolve().parents[2] / "logs/s5-s44-candidate/native-setting-continuity"
    raw = (archive / "entry-restart.stdout.log").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        "52046d22318e13672308cf8e29523c4539ff565472d2f8d7aa998ec5069c8ba6"
    )
    prefix = "S5_ENTRY_RESTART_READBACK:"
    [restart] = [
        json.loads(line.removeprefix(prefix))
        for line in raw.decode("utf-8").splitlines()
        if line.startswith(prefix)
    ]
    assert restart["candidate"] == "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert restart["nativeWindowsRunnerOperations"] == 0
    initial, restarted = restart["observations"]
    assert initial["stopped"] and restarted["stopped"]
    assert (initial["instance"], restarted["instance"]) == ("ordinary-instance-a", "ordinary-instance-b")
    assert restart["sameProtectedOwnershipAfterRestart"]
    assert initial["ownership"] == restarted["ownership"]
    assert initial["ownership"]["homeNodeId"] == initial["ownership"]["nodeId"] == "s5-restart-owned-node"
    assert initial["ownership"]["capacity"]["nodeId"] == "s5-restart-owned-node"
    assert initial["ownership"]["capacity"]["measurementValid"] is False


def _read_frozen_s5_bytes(name, sha256):
    """Read the isolated copy of an independently observed d4e679c0 product fixture."""
    evidence = Path(__file__).resolve().parents[2] / "logs/s5-s44-candidate/native-setting-continuity"
    raw = (evidence / name).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == sha256
    return raw


def _read_frozen_s5_configuration(name, sha256):
    return json.loads(_read_frozen_s5_bytes(name, sha256))


@pytest.mark.cer_assertion(
    "S206_STABLE_PHYSICAL_NODE_NEVER_REPLACES_ACCOUNT_PROJECT_WORKSPACE_ID_BOUNDARY",
    "S206_STABLE_PHYSICAL_NODE_NEVER_REPLACES_ACCOUNT_PROJECT_WORKSPACE_ID_DECISION",
)
def test_stable_physical_node_never_replaces_account_project_workspace_id(s5_physical_readback):
    """ADR-0061 AD15: check stable owners on an ordinary readback and its persisted control."""
    result = _read_frozen_s5_configuration(
        "workspace-identity.json", "b6ef0f9234ccca2984d3147596661773d93d5155a48d3ec467dc05a13b0355b7",
    )
    assert result["candidate"] == "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert result["serviceStarts"] == result["runnerLaunches"] == 0
    expected = {
        "nodeId": "s5-local-node",
        "homeNodeId": "s5-local-node",
        "projectNodeId": "s5-local-node",
        "accountId": "s5-account",
        "projectId": "s5-project",
        "workspaceId": "s5-workspace",
    }
    rows = result["observations"]
    assert [row["name"] for row in rows] == ["baseline", "public-endpoint", "port", "instance-label"]
    for row in rows:
        assert {name: row[name] for name in expected} == expected
        assert row["persistedBinding"] == {"nodeId": "s5-local-node", "version": 1, "scope": "single_node_test"}
    before = s5_physical_readback["baseline"]
    after = s5_physical_readback["instance"]
    assert before["instance"] != after["instance"]
    assert before["identities"] == after["identities"] == [{
        "account": "s54-owner", "project": "s54-project", "workspace": "s54-workspace",
        "projectNode": "s54-physical-node",
    }]
    assert before["candidate"] == after["candidate"] == "s54-physical-node"


@pytest.mark.cer_assertion(
    "S206_DIAGNOSTIC_LABELS_PRESERVE_PROTECTED_AUTHORITY_BOUNDARY",
    "S206_DIAGNOSTIC_LABELS_PRESERVE_PROTECTED_AUTHORITY_DECISION",
)
def test_diagnostic_labels_preserve_protected_authority():
    """ADR-0061 AD15: compare independent process and instance readback on the retained fixture."""
    labels = _read_frozen_s5_configuration(
        "diagnostic-labels.json", "110383b075d2616674ad1b78864da0fce38b91e82a504f7c80eccae087c62574",
    )
    process = _read_frozen_s5_configuration(
        "diagnostic-process.json", "fba0c41ac0feb81877c19b00c27c58694b4bd1f2eab3c22832470451543103fc",
    )
    candidate = "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert labels["digest"] == process["digest"] == candidate
    assert labels["fixtureSha256"] == process["fixtureSha256"]
    assert (labels["control"], process["control"]) == ("labels", "process")
    original, relabeled = labels["observations"]
    [other_process] = process["observations"]
    assert original["processId"] == relabeled["processId"] != other_process["processId"]
    assert original["instance"] == other_process["instance"] != relabeled["instance"]
    assert original["authority"] == relabeled["authority"] == other_process["authority"] == {
        "node": "s5-local-node",
        "home": "s5-local-node",
        "roles": ["entry", "production"],
        "login": "https://login.example.invalid/sign-in",
        "workbench": "https://workbench.example.invalid/projects",
        "activeContent": "https://content.example.invalid/",
    }


@pytest.mark.cer_assertion(
    "S206_INVALID_START_CONFIGURATION_REFUSES_REGISTRATION_WITH_SAFE_DIAGNOSTIC_BOUNDARY",
    "S206_INVALID_START_CONFIGURATION_REFUSES_REGISTRATION_WITH_SAFE_DIAGNOSTIC_DECISION",
)
def test_invalid_start_configuration_refuses_registration_with_safe_diagnostic():
    """ADR-0061 AD20: check retained startup decisions before service registration."""
    root = Path(__file__).resolve().parents[2]
    candidate = "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    accepted = _read_frozen_s5_configuration(
        "s14-native-summary.json", "5d495e055a8b9cb1f1eedde1ecd014f79751cdb3d1fc667a9f7d4acffbbb2dec")
    parent = _read_frozen_s5_configuration(
        "startup-inputs.json", "0df61cc944ca127a5830ba234982ba81b7afb042ccf7f64e5a7b81ea15ed0aec")
    raw = _read_frozen_s5_configuration(
        "startup-binding-conflict.json", "d2b1b2bb7c08c81fd6019b9c6df79f666aa78f23dad5499f4d112d1a836f0c50")
    stderr = _read_frozen_s5_bytes(
        "startup-binding-stderr.log", "98a9e1e0f6c1d1a285bbe330c2de8d084365f86fa5aee9100b277f3ab2059d86").decode()
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")

    assert accepted["candidate"] == f"s206-current-{candidate[:16]}"
    assert accepted["result"] == "passed" and accepted["initialCleanShutdownVerified"]
    assert parent["candidateAssemblySha256"] == raw["candidateAssemblySha256"] == candidate
    fields = {
        "missing-node": "PHASEA_NODE_ID", "blank-node": "PHASEA_NODE_ID",
        "missing-role": "PHASEA_ENABLED_ROLES", "unknown-role": "PHASEA_ENABLED_ROLES",
        "missing-scope": "PHASEA_NODE_SCOPE", "missing-account-policy": "PHASEA_ACCEPT_NEW_ACCOUNTS",
        "unsupported-topology": "PHASEA_NODE_TOPOLOGY", "missing-login-endpoint": "PHASEA_LOGIN_ENDPOINT",
        "session-origin-collision": "PHASEA_ACTIVE_CONTENT_ORIGIN",
    }
    rows = parent["observations"]
    assert len(rows) == len(fields) and {row["case"]: row["field"] for row in rows} == fields
    early_rejections = all(row["exit"] != 0 and row["beforeMetadataInitialization"]
                           and f"PhaseAPlatformConfigException: {row['field']}" in row["diagnostic"] for row in rows)
    binding_rejected = (
        raw["exitCode"] != 0 and raw["processExited"] and raw["typedBindingConflict"]
        and not raw["unexpectedListener"] and raw["fixtureUnchanged"] and raw["cleanupVerified"]
        and stderr.startswith("Unhandled exception. System.InvalidOperationException: node_binding_conflict")
        and "SqliteMetadataSchema.InitializeCoreAsync" in stderr
    )
    registration_is_later = (
        program.index("options.ValidateServiceIdentity();")
        < program.index("await SqliteMetadataSchema.InitializeSingleNodeTestAsync(")
        < program.index("builder.Services.AddSingleton(options)")
        < program.index("builder.Services.AddSingleton<ProjectCreationService>()")
    )
    if not (early_rejections and binding_rejected and registration_is_later):
        print("FAILURE_ID:S206_INVALID_START_CONFIGURATION_REFUSES_REGISTRATION_WITH_SAFE_DIAGNOSTIC")
    assert early_rejections and binding_rejected and registration_is_later


@pytest.mark.cer_assertion(
    "S206_MULTIPLE_LOGICAL_WORKERS_AND_ROLES_COUNT_THE_NODE_ONCE_BOUNDARY",
    "S206_MULTIPLE_LOGICAL_WORKERS_AND_ROLES_COUNT_THE_NODE_ONCE_DECISION",
)
def test_multiple_logical_workers_and_roles_count_the_node_once():
    """ADR-0061 AD15/AD18: check physical capacity against separately varied labels."""
    local = _read_frozen_s5_configuration(
        "capacity-readback.json", "4288020f0f0705fd7fc6c5bc3fe79bd274625fa21f0d748535ca592a4105ab13",
    )
    native = _read_frozen_s5_configuration(
        "s14-native-summary.json", "5d495e055a8b9cb1f1eedde1ecd014f79751cdb3d1fc667a9f7d4acffbbb2dec",
    )
    events = _read_frozen_s5_bytes(
        "s14-native-events.jsonl", "a0c5e5439826fba2e52a1ea533f47187a101a494aa8f85f5093aa861108810a6",
    )
    owned_runners = _read_frozen_s5_configuration(
        "active-owned-runners.json", "605db4e99266f4429aa62f0d9d22caf0ae8884566b11ce9c3748acc3142e2aa7",
    )
    candidate = "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert local["candidate"] == candidate and native["candidate"] == f"s206-current-{candidate[:16]}"
    baseline, runners, roles, instance = local["capacityRows"]
    assert len(baseline["runners"]) == 1 and len(set(runners["runners"])) == 3
    assert not baseline["entryRole"] and roles["entryRole"] and roles["productionRole"]
    assert instance["instanceId"] != baseline["instanceId"]
    for row in (baseline, runners, roles, instance):
        assert row["physicalNodeIds"] == ["s5-local-node"]
        assert row["capacity"] == baseline["capacity"]
        assert row["maxConcurrentProjectCreations"] == 3
    assert native["lockCompetitionVerified"]
    records = [json.loads(line) for line in events.splitlines()]
    launch = next(row["details"] for row in records
                  if row["event"] == "launch-plan" and row["details"]["label"] == "first")
    assert launch["isolatedEnvironment"]["PHASEA_NODE_TOPOLOGY"] == "single_service"
    assert launch["isolatedEnvironment"]["PHASEA_ENABLED_ROLES"] == "entry,production"
    assert any(row["event"] == "first-lock-observed"
               and Path(row["details"]["path"]).name == "scheduler.lock" for row in records)
    assert owned_runners["assemblySha256"] == candidate
    assert owned_runners["servicePid"] > 0 and owned_runners["capacity"]["NodeId"]
    assert len({runner["Pid"] for runner in owned_runners["children"]}) >= 2
    assert len({run["ProjectId"] for run in owned_runners["runs"]}) >= 2
    assert owned_runners["capacity"]["MeasurementValid"] is False


@pytest.mark.cer_assertion(
    "S206_MISSING_REQUIRED_OWNER_CANNOT_APPEAR_READY_BOUNDARY",
    "S206_MISSING_REQUIRED_OWNER_CANNOT_APPEAR_READY_DECISION",
)
def test_missing_required_owner_cannot_appear_ready():
    """ADR-0061 AD23: distinguish valid ownership from missing local readiness facts."""
    raw = _read_frozen_s5_bytes(
        "absent-ownership.stdout.log", "0a4082740b5e2357661147311d114f4a5d98ef3f44080dc8f57be6d1d17d811c",
    )
    tag = "S5_ABSENT_OWNERSHIP:"
    [observed] = [
        json.loads(line.removeprefix(tag))
        for line in raw.decode("utf-8").splitlines()
        if line.startswith(tag)
    ]
    normal = _read_frozen_s5_configuration(
        "session-capacity.json", "eb2769ea65b08ec5b35fdad98606006b50135ba1aee7a910350dd665e95bd91d",
    )
    assert observed["candidate"] == normal["candidate"] == (
        "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    )
    assert normal["sessionStatus"] == 200
    assert normal["nodeAndHomeMatchSelf"] and normal["actualCapacityMatches"]
    assert not normal["measuredCapacity"]
    rows = observed["rows"]
    assert [(row["control"], row["hasBinding"]) for row in rows] == [("no-binding", False), ("no-home", True)]
    for row in rows:
        assert row["status"] == 409 and row["code"] == "node_binding_unavailable" and row["noStore"]
        assert not row["ownershipAdvertised"] and not row["readinessAdvertised"]
        assert row["responseFields"] == ["code", "details", "error", "message", "requestId"]


@pytest.mark.cer_assertion(
    "S206_CLOSED_ADMISSION_POLICY_PRESERVES_EXISTING_STATE_AND_ACTUAL_READINESS_BOUNDARY",
    "S206_CLOSED_ADMISSION_POLICY_PRESERVES_EXISTING_STATE_AND_ACTUAL_READINESS_DECISION",
)
def test_closed_admission_policy_preserves_existing_state_and_actual_readiness():
    """ADR-0061 AD16/AD22: compare independent ordinary admission and readiness readbacks."""
    observations = _read_frozen_s5_configuration(
        "admission-controls.json", "b4dac3a08950044da81abb186782931616aaf936e061ee986715576b748ae3ed",
    )
    assert observations["candidate"] == "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert observations["runtimeStarts"] == 0
    opened, closed = (observations[name] for name in ("open", "closed"))
    assert opened["newAccountAccepted"] and opened["rejection"] is None
    assert not closed["newAccountAccepted"] and closed["rejection"] == "account_admission_closed"
    for row in (opened, closed):
        assert row["enabledPriorOwnerPreserved"] and row["originalProjectPreserved"]
        assert row["projectAccepted"] and row["quotaRejected"]
        assert not row["measurementValid"] and not row["hasCapacityReference"]


@pytest.mark.cer_assertion(
    "S206_EXPLICIT_PERSISTED_NODE_IDENTITY_IS_STABLE_INDEPENDENT_OF_DIAGNOSTICS_BOUNDARY",
    "S206_EXPLICIT_PERSISTED_NODE_IDENTITY_IS_STABLE_INDEPENDENT_OF_DIAGNOSTICS_DECISION",
)
def test_explicit_persisted_node_identity_is_stable_independent_of_diagnostics(tmp_path):
    """ADR-0061 AD15: compare effective startup identity, persisted binding, and logical route."""
    import hashlib
    import shutil
    import subprocess

    root = Path(__file__).resolve().parents[2]
    case = root / "logs/s5-s44-candidate/s5-q7-formal-20261206/config-identity-audit"
    for name in ("ConfigurationIdentityAudit.csproj", "Program.cs"):
        shutil.copyfile(case / name, tmp_path / name)

    def run(*args, cwd):
        process = subprocess.run(
            ["dotnet", *map(str, args)], cwd=cwd, shell=False, check=True,
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        return process.stdout

    run("build", "PhaseA.Platform/PhaseA.Platform.csproj", "--no-restore", "-v:q", cwd=root)
    empty_feed = tmp_path / "empty-feed"
    empty_feed.mkdir()
    run("restore", "ConfigurationIdentityAudit.csproj", "--source", empty_feed, "-v:q", cwd=tmp_path)
    run("build", "ConfigurationIdentityAudit.csproj", "--no-restore", "-v:q", cwd=tmp_path)
    cases = {row["name"]: row for row in json.loads(run(
        "bin/Debug/net8.0/ConfigurationIdentityAudit.dll",
        root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll", cwd=tmp_path,
    ))}
    saved = (case / "retained-binding.json").read_bytes()
    assert hashlib.sha256(saved).hexdigest() == "1a29837bba3b9a02c09d429bf9837ef54867e7dcffd5f4380c71ea353c1e9216"
    binding = json.loads(saved)
    expected_candidate = "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert binding["candidateAssemblySha256"] == expected_candidate
    process_a = _read_frozen_s5_configuration(
        "diagnostic-labels.json", "110383b075d2616674ad1b78864da0fce38b91e82a504f7c80eccae087c62574",
    )
    process_b = _read_frozen_s5_configuration(
        "diagnostic-process.json", "fba0c41ac0feb81877c19b00c27c58694b4bd1f2eab3c22832470451543103fc",
    )
    assert process_a["digest"] == process_b["digest"] == expected_candidate
    assert process_a["fixtureSha256"] == process_b["fixtureSha256"]
    first, relabelled = process_a["observations"]
    [restarted] = process_b["observations"]
    assert first["processId"] != restarted["processId"]
    assert first["instance"] != relabelled["instance"]
    authority = first["authority"]
    fields = ("node", "login", "workbench", "content")
    allowed = ("baseline", "hostname-description", "port", "endpoint", "username", "runner-description", "instance")
    expected = ("s5-local-node", authority["login"], authority["workbench"], authority["activeContent"])
    stable = all(
        tuple(cases[name][key] for key in fields) == expected and cases[name]["rejectedField"] is None
        for name in allowed
    ) and all(row["authority"] == authority for row in (relabelled, restarted))
    required = (
        cases["missing-node"]["rejectedField"] == "PHASEA_NODE_ID"
        and cases["distinct-case-node"]["node"] != cases["baseline"]["node"]
        and authority["home"] == authority["node"] == expected[0]
        and binding["control"]["matchingReplayAccepted"]
        and binding["conflict"] == "node_binding_conflict"
        and binding["control"]["node"] == binding["retained"]["node"]
        and binding["control"]["version"] == binding["retained"]["version"] == 1
        and binding["databaseBeforeSha256"] == binding["databaseAfterSha256"]
    )
    if not (required and stable):
        print("FAILURE_ID:S206_EXPLICIT_PERSISTED_NODE_IDENTITY_IS_STABLE_INDEPENDENT_OF_DIAGNOSTICS")
    assert required and stable


def _s5_retained_startup_observation():
    import hashlib
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    archive = root / "logs/s5-s44-candidate/s5-q7-formal-20261206/startup-contract-readback"

    def read(name, digest):
        raw = (archive / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest, name
        return raw

    entry = json.loads(read(
        "entry-observations.json", "538c9604ea0c87d75c3a2991bf9069503552f4cf8443664509924eda39a93013",
    ))
    native = json.loads(read(
        "binding-native.json", "a8aa9388b181a25f54b40898a49cf26b1737b503298e1443eef25f62c4c9a9ec",
    ))["result"]
    tag = "S5_TYPED_STARTUP_CONFIG:"
    typed = read("typed-controls.log", "7b4118bc197d6a4e9628df781c5d14ce0f0899819cc5981155f36f6672521d68")
    [typed] = [json.loads(line.removeprefix(tag)) for line in typed.decode("utf-8").splitlines()
               if line.startswith(tag)]
    assert entry["candidate"] == native["candidateAssemblySha256"] == typed["candidate"]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    return entry, native, typed, program


def _s5_startup_ordinary_registrations_follow_binding(program):
    # The previously observed typed binding exception aborts this await.
    # No registration or queue construction for ordinary consumers precedes it.
    _, marker, tail = program.partition("var builder = WebApplication.CreateBuilder(args);")
    assert marker, "The normal service entry was not located"
    configuration = tail.index("options.ValidateServiceIdentity();")
    binding = tail.index("await SqliteMetadataSchema.InitializeSingleNodeTestAsync(")
    first_registration = tail.index("builder.Services.Add")
    eager_queue = tail.index("CreateOwnedRunnerQueue(", tail.index("builder.Services.AddSingleton<ProjectCreationService>"))
    return configuration < binding < first_registration < eager_queue


@pytest.mark.cer_assertion(
    "S206_PROTECTED_STARTUP_REQUIRES_VALID_EXACT_SCOPE_FIELDS_BOUNDARY",
    "S206_PROTECTED_STARTUP_REQUIRES_VALID_EXACT_SCOPE_FIELDS_DECISION",
)
def test_protected_startup_requires_valid_exact_scope_fields():
    """ADR-0061 AD15/18: verify typed protected inputs and the real startup order."""
    entry, binding, typed, program = _s5_retained_startup_observation()
    root = Path(__file__).resolve().parents[2]
    loader = (root / "PhaseA.Platform/Configuration/PhaseAPlatformOptionsLoader.cs").read_text(encoding="utf-8-sig")
    expected = {
        "PHASEA_NODE_ID", "PHASEA_ENABLED_ROLES", "PHASEA_NODE_SCOPE", "PHASEA_NODE_TOPOLOGY",
        "PHASEA_ACCEPT_NEW_ACCOUNTS", "PHASEA_LOGIN_ENDPOINT", "PHASEA_WORKBENCH_ENDPOINT",
        "PHASEA_ACTIVE_CONTENT_ORIGIN",
    }
    typed_contract = (
        typed["NodeId"] == "PhaseA-Local.07" and typed["roles"] == ["entry", "production"]
        and typed["NodeTopology"] == "single_service" and typed["NodeScope"] == "single_node_test"
        and typed["AcceptNewAccounts"] is False
        and typed["login"] == "https://entry.example.invalid/"
        and typed["workbench"] == "https://workbench.example.invalid/project"
        and typed["activeContent"] == "https://content.example.invalid/"
    )
    direct_config = (
        'PhaseAPlatformOptionsLoader.FromEnvironment()' in program
        and 'Load(Environment.GetEnvironmentVariable, requireEndpointPurposes: true)' in loader
        and 'NodeId = get("PHASEA_NODE_ID")' in loader
        and all(f'"{field}"' in loader for field in expected)
    )
    refused_early = all(
        row["actualEntryRefused"] and row["fixtureNotCreated"] and row["hostBuilding"] == row["hostBuilt"] == 0
        for row in entry["observations"]
    ) and all(row["typedRefusal"] for row in typed["observed"])
    correct = (
        typed_contract and direct_config and refused_early
        and binding["typedBindingConflict"] and binding["fixtureUnchanged"]
        and _s5_startup_ordinary_registrations_follow_binding(program)
    )
    if not correct:
        print("FAILURE_ID:S206_PROTECTED_STARTUP_REQUIRES_VALID_EXACT_SCOPE_FIELDS")
    assert correct


@pytest.mark.cer_assertion(
    "S206_STARTUP_REJECTS_ALL_NAMED_INVALID_CONFIGURATION_BEFORE_REGISTRATION_BOUNDARY",
    "S206_STARTUP_REJECTS_ALL_NAMED_INVALID_CONFIGURATION_BEFORE_REGISTRATION_DECISION",
)
def test_startup_rejects_all_named_invalid_configuration_before_registration():
    """ADR-0061 AD15/18: validate each negative startup against its typed refusal and ordering."""
    entry, native, _, program = _s5_retained_startup_observation()
    by_case = {row["Case"]: row for row in entry["observations"]}
    cases = {
        "missing-node": "PHASEA_NODE_ID", "blank-node": "PHASEA_NODE_ID",
        "missing-role": "PHASEA_ENABLED_ROLES", "unknown-role": "PHASEA_ENABLED_ROLES",
        "unsupported-topology": "PHASEA_NODE_TOPOLOGY", "colliding-content-origin": "PHASEA_ACTIVE_CONTENT_ORIGIN",
    }
    assert cases.keys() <= by_case.keys(), "A required actual-entry control was not observed"
    negatives = all(
        by_case[name]["Field"] == field and by_case[name]["actualEntryRefused"]
        and by_case[name]["fixtureNotCreated"] and by_case[name]["hostBuilding"] == by_case[name]["hostBuilt"] == 0
        for name, field in cases.items()
    )
    retained = (
        native["typedBindingConflict"] and native["processExited"] and native["fixtureUnchanged"]
        and not native["unexpectedListener"] and native["cleanupVerified"]
    )
    correct = negatives and retained and _s5_startup_ordinary_registrations_follow_binding(program)
    if not correct:
        print("FAILURE_ID:S206_STARTUP_REJECTS_ALL_NAMED_INVALID_CONFIGURATION_BEFORE_REGISTRATION")
    assert correct
