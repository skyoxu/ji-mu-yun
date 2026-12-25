from pathlib import Path
import re

import pytest


@pytest.mark.cer_assertion(
    "S206_CURRENT_ROUTE_RECOVERY_KEEPS_ORIGINAL_EXECUTION_OWNERS_BOUNDARY",
    "S206_CURRENT_ROUTE_RECOVERY_KEEPS_ORIGINAL_EXECUTION_OWNERS_DECISION",
)
def test_current_route_recovery_keeps_original_execution_owners():
    """ADR-0061: inspect current recovery and shared LLM composition without executing them."""
    root = Path(__file__).resolve().parents[2]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    metadata = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8")
    restore = (root / "PhaseA.Platform/Workspaces/RestoreService.cs").read_text(encoding="utf-8")
    resolver = (root / "PhaseA.Platform/Workspaces/RouteRecoveryAuthorityResolver.cs").read_text(
        encoding="utf-8"
    )
    engine = (root / "PhaseA.Platform/Llm/LlmRouteEngine.cs").read_text(encoding="utf-8")

    resolving = restore.partition("private bool HasCurrentRouteAuthority(")[2]
    resolved_path = resolving.partition("return resolved.CanContinue;")[0]
    recovery_binding = (
        re.search(
            r"AddSingleton<RestoreService>\([^;]*"
            r"\.CreateRestoreService\(new RouteRecoveryAuthorityResolver\(connectionString\)\)",
            program,
        )
        and re.search(
            r"new CentralRestoreBackend\(\s*_connectionString\s*,\s*routeAuthorityResolver\s*,"
            r"\s*HasCurrentLocalRestoreAuthority\s*\)",
            metadata,
        )
        and "_routeAuthorityResolver = routeAuthorityResolver;" in restore
        and "_hasCurrentLocalRestoreAuthority = hasCurrentLocalRestoreAuthority;" in restore
        and "RouteRecoveryAuthoritySnapshot Resolve(" in resolver
        and "_routeAuthorityResolver.Resolve(accountId, projectId)" in resolved_path
        and "RecordRouteRecoveryEvidence(" in resolved_path
        and "resolved.SourceEvidence" in resolved_path
        and "return resolved.CanContinue;" in resolving
    )
    shared_execution_binding = (
        re.search(
            r"AddSingleton<ILlmRouteEngine>\([^;]*new LlmRouteEngine\("
            r"\s*serviceProvider.GetRequiredService<ICodexChatClient>\(",
            program,
        )
        and "AddSingleton<ILlmRouteEngine, LlmRouteEngine>()" in program
        and len(re.findall(r"AddSingleton<ILlmRouteEngine(?:,|>)", program)) == 2
        and "class LlmRouteEngine : ILlmRouteEngine" in engine
        and "_codexChatClient.CompleteAsync(" in engine
    )
    if not recovery_binding or not shared_execution_binding:
        print("FAILURE_ID:S206_CURRENT_ROUTE_RECOVERY_KEEPS_ORIGINAL_EXECUTION_OWNERS")
    assert recovery_binding, "The composed restore path must use and retain the existing resolver result"
    assert shared_execution_binding, "The composed LLM route must use the shared engine and Codex client"


@pytest.mark.cer_assertion(
    "S206_EXACT_AFFECTED_OWNER_TESTS_USE_MINIMAL_TEMPORARY_STORAGE_BOUNDARY",
    "S206_EXACT_AFFECTED_OWNER_TESTS_USE_MINIMAL_TEMPORARY_STORAGE_DECISION",
)
def test_exact_affected_owner_tests_use_minimal_temporary_storage():
    """ADR-0061: verify the selected current cases have owned disposable fixtures."""
    root = Path(__file__).resolve().parents[2]
    tests = root / "PhaseA.Platform.Tests/NodeIdentity"
    config = (tests / "NodeConfigurationTests.cs").read_text(encoding="utf-8")
    persist = (tests / "NodePersistenceTests.cs").read_text(encoding="utf-8")
    snapshot = (tests / "NodeDeletionAndSnapshotRegressionTests.cs").read_text(encoding="utf-8")
    support = (tests / "S206TestSupport.cs").read_text(encoding="utf-8")
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    store = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8")
    workspace = (root / "PhaseA.Platform/Workspaces/WorkspaceStorageService.cs").read_text(encoding="utf-8")

    config_case = config.partition("Task StackPinsAndWindowsConstraintsPreserved()")[2].partition("private static object")[0]
    real_store = persist.partition("Task O_B093CBB29DA6()")[2].partition("[Fact]")[0]
    capture = snapshot.partition("Task WorkspaceCaptureIsExactAndDoesNotWidenRepositorySnapshotAuthority()")[2].partition("[Fact]")[0]
    fixture = snapshot.partition("public static async Task<Fixture> CreateAsync()")[2].partition("private async Task<ProjectSnapshot>")[0]
    scoped_cases = {
        "startup schema path through the in-memory stack case": (
            "SqliteMetadataSchema.InitializeAsync(connectionString)" in config_case
            and "SqliteOpenMode.Memory" in config_case
            and "SqliteMetadataSchema.InitializeAsync(connectionString)" in program
        ),
        "ordinary persistence through the existing metadata owner": (
            "Path.GetTempPath()" in real_store
            and 'Path.Combine(root, "metadata.sqlite3")' in real_store
            and "new PhaseAMetadataStore(" in real_store
            and "class PhaseAMetadataStore" in store
        ),
        "existing workspace capture through the owned scratch fixture": (
            "CreateWorkspaceStorageService()" in capture and "storage.CreateSnapshot(" in capture
            and "CreateOwnedFixtureRoot(" in fixture and 'Path.Combine(root, "workspaces")' in fixture
            and 'Path.Combine(root, "metadata.sqlite3")' in fixture
            and "CreateOwnedFixtureRoot(" in support and "CreateSnapshot(" in workspace
        ),
    }
    missing = [name for name, match in scoped_cases.items() if not match]
    if missing:
        print("FAILURE_ID:S206_EXACT_AFFECTED_OWNER_TESTS_USE_MINIMAL_TEMPORARY_STORAGE")
    assert not missing, missing


@pytest.mark.cer_assertion(
    "S206_SUCCESSFUL_PACKAGES_KEEP_IMMUTABLE_AUTOMATIC_SNAPSHOT_BOUNDARY",
    "S206_SUCCESSFUL_PACKAGES_KEEP_IMMUTABLE_AUTOMATIC_SNAPSHOT_DECISION",
)
def test_successful_packages_keep_immutable_automatic_snapshot():
    """ADR-0061: verify actual automatic protected bytes, ZIP bytes, and failed publication cleanup."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s87-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.AutomaticPackageSnapshotObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "--no-restore", "--filter", f"FullyQualifiedName={method}",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    row = read_observations(completed, results, method, "S206_S87_PACKAGE_SNAPSHOT:")
    valid = (
        row["Status"] == "succeeded" and row["SnapshotId"]
        and row["SnapshotId"] == row["recordedId"] == row["priorId"] == row["priorAfterId"]
        and row["originalHash"] == row["beforeHash"] == row["afterHash"] == row["archiveHash"]
        and row["failedStatus"] == row["failedRun"] == "failed" and row["failedCode"] == "package_failed"
        and row["failedSnapshot"] is None and row["rolledBackCapture"] and row["stagingRemoved"]
        and row["publishedSnapshots"] == [row["SnapshotId"]]
        and not row["lockHeld"] and row["processCalls"] == 0
    )
    if not valid:
        print("FAILURE_ID:S206_SUCCESSFUL_PACKAGES_KEEP_IMMUTABLE_AUTOMATIC_SNAPSHOT")
    assert valid, row


@pytest.mark.cer_assertion(
    "S206_VERIFIED_EVIDENCE_NAMES_EXACT_CANDIDATE_CONSUMER_AND_RAW_OUTCOME_BOUNDARY",
    "S206_VERIFIED_EVIDENCE_NAMES_EXACT_CANDIDATE_CONSUMER_AND_RAW_OUTCOME_DECISION",
)
def test_verified_evidence_names_exact_candidate_consumer_and_raw_outcome():
    """ADR-0061: re-read exact native proof links and retained original failures."""
    import hashlib
    import json
    import subprocess

    root = Path(__file__).resolve().parents[2]
    inventory = json.loads((root / "logs/s2-06-continue-q8-20261201/current-native-proofs.v1.json").read_bytes())
    proof = inventory["native_pass_pairs"]["S21"]
    def digest(data):
        return "sha256:" + hashlib.sha256(data).hexdigest()

    def read(reference):
        path = (root / reference["path"]).resolve()
        assert path.is_relative_to(root)
        content = path.read_bytes()
        assert digest(content) == reference["sha256"], path
        return path, json.loads(content)

    ready_path, ready = read(proof["q7"])
    terminal_path, terminal = read(proof["terminal"])
    run = ready_path.parent / "run"
    descriptor_path = run / "descriptors/terminal.json"
    descriptor = json.loads(descriptor_path.read_bytes())
    raw_dir = terminal_path.parent
    process_path = raw_dir / "process-receipt.v2.json"
    process = json.loads(process_path.read_bytes())
    live_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root).decode().strip()
    consumer = "test_approved_source_cer.py::test_approval_and_copy_receipt_is_scoped_to_local_contract"
    production = terminal["production_hashes"]
    diff = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--", *sorted(production)], cwd=root)
    source_matches = (live_head == ready["source_commit"]
                      and all(digest((root / path).read_bytes()) == fingerprint
                              for path, fingerprint in production.items()))
    raw_pass = (ready["candidate_hash"] == terminal["candidate_hash"] == process["candidate_hash"]
                and digest(descriptor_path.read_bytes()) == process["descriptor_sha256"]
                and digest(process_path.read_bytes()) == terminal["receipt_sha256"]
                and digest((raw_dir / "stdout.bin").read_bytes()) == process["stdout_sha256"]
                and any(arg.endswith(consumer) for arg in descriptor["argv"])
                and process["exit_code"] == 0 and process["test_executions"] >= 1
                and terminal["predicate_result"] and terminal["verification_outcome"] == "pass")
    _, failure = read(inventory["s34"])
    red_path = root / failure["red"]
    red = json.loads(red_path.read_bytes())
    prior_failure_retained = (red["failure_family"] == "expected-red"
                              and red["failure_fingerprint"] == failure["failure_fingerprint"]
                              and red["verification_outcome"] == "fail")
    still_open = set(inventory["open_external_witnesses"]) >= {"S38-R1", "S38-R2-2", "S56"}
    if not (source_matches and raw_pass and prior_failure_retained and still_open):
        print("FAILURE_ID:S206_VERIFIED_EVIDENCE_NAMES_EXACT_CANDIDATE_CONSUMER_AND_RAW_OUTCOME")
    assert source_matches and raw_pass and prior_failure_retained and still_open
    print({"head": live_head, "scoped_diff": digest(diff), "source_owners": sorted(production),
           "actual_consumer": consumer, "raw_process_receipt": process_path.relative_to(root).as_posix(),
           "retained_failure": failure["red"], "open_witnesses": sorted(inventory["open_external_witnesses"])})


@pytest.mark.cer_assertion(
    "S206_APPROVED_ACCEPTANCE_MATRIX_LINKS_CURRENT_CLAIMS_TO_CORRECT_EVIDENCE_LAYERS_BOUNDARY",
    "S206_APPROVED_ACCEPTANCE_MATRIX_LINKS_CURRENT_CLAIMS_TO_CORRECT_EVIDENCE_LAYERS_DECISION",
)
def test_approved_acceptance_matrix_links_current_claims_to_correct_evidence_layers():
    import hashlib
    import json
    import re

    from test_node_configuration_cer import s28_native_readback, s28_scope_sources

    f = s28_scope_sources()
    table = re.findall(r"^\| S2-06-AC(0[1-9]) \|", f["spec"], flags=re.M)
    observations = {
        "01": ("S46", "local projection and redacted readback"),
        "02": ("S38-R2-1", "endpoint configuration"),
        "03": (None, "isolated registered migration and restart remain pending"),
        "04": ("S37", "owned queue shutdown ordering"),
        "05": (None, "actual Windows isolation remains pending"),
        "06": ("S48", "stable identity configuration"),
        "07": ("S55", "local persisted lock and fence; native current witness pending"),
        "08": ("S17", "normal project/snapshot scope and approved-version reads"),
        "09": ("S84", "local notification readback"),
    }
    for slice_id, _ in observations.values():
        if slice_id:
            s28_native_readback(f, slice_id)
    registration = f["registry"]["s91"]
    raw = (f["root"] / registration["path"]).read_bytes()
    retained_registration_gap = (
        registration["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
        and json.loads(raw)["slice_id"] == "S91"
        and "success" not in f["registry"]["q8_status"]
    )
    current_layering = (
        table == sorted(observations)
        and "Actual Windows Runner, ACL, process coordination and recovery proofs remain separately scoped" in f["spec"]
        and "S77" not in f["registry"]["native_pass_pairs"]
        and retained_registration_gap
        and f["registry"]["plan"]["sha256"] == f["plan_sha"]
    )
    if not current_layering:
        print("FAILURE_ID:S206_APPROVED_ACCEPTANCE_MATRIX_LINKS_CURRENT_CLAIMS_TO_CORRECT_EVIDENCE_LAYERS")
    assert current_layering, (table, observations)
    print({"scenario_layers": observations, "full_scenarios_certified_here": []})


@pytest.mark.cer_assertion(
    "S206_RECOVERY_CHECKS_ACTUAL_PRIMARY_RECORDS_AFTER_RESTART_BOUNDARY",
    "S206_RECOVERY_CHECKS_ACTUAL_PRIMARY_RECORDS_AFTER_RESTART_DECISION",
)
def test_recovery_checks_actual_primary_records_after_restart(tmp_path):
    import subprocess

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s2-results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeSchedulingOwnerTests.RecoveryPrimaryRecordObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "--no-restore", "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeSchedulingOwnerTests.RecoveryPrimaryRecordObservations",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
    )
    row = read_observations(completed, results, method, "S206_S2_RECOVERY:")
    boundary = row["eligible"] == "eligible" and row["failures"] == {
        "production-role": "production-role",
        "current-home": "current-home",
        "current-generation": "current-generation",
        "current-lease": "current-lease",
        "current-fence": "current-fence",
    }
    decision = (
        row["before"] == "queued" and row["after"] == "failed"
        and row["recovered"] == 1 and row["heldCount"] == 0 and row["retainedLock"]
        and all(row[key] for key in ("noCompletion", "artifactUnchanged", "generationUnchanged",
                                    "leaseRetained", "lockReleased"))
    )
    if not (boundary and decision):
        print("FAILURE_ID:S206_RECOVERY_CHECKS_ACTUAL_PRIMARY_RECORDS_AFTER_RESTART")
    assert boundary and decision, row


@pytest.mark.cer_assertion(
    "S206_RECOVERY_REQUIRES_CURRENT_ROLE_AND_LOCAL_OWNER_IN_ADDITION_TO_EXISTING_GATES_BOUNDARY",
    "S206_RECOVERY_REQUIRES_CURRENT_ROLE_AND_LOCAL_OWNER_IN_ADDITION_TO_EXISTING_GATES_DECISION",
)
def test_recovery_requires_current_role_and_local_owner_in_addition_to_existing_gates(tmp_path):
    import subprocess

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s12-results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.RestartRecoveryChecksCurrentLocalOwnerAndPriorGates"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "--no-restore", "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.RestartRecoveryChecksCurrentLocalOwnerAndPriorGates",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
    )
    row = read_observations(completed, results, method, "S206_S12_RECOVERY_AUTHORITY:")
    boundary = (
        row["role"] == "production-role" and row["node"] == row["home"] == "current-home"
        and row["untouched"] and row["homeUntouched"]
    )
    existing = (
        row["currentOwner"] == "eligible" and row["missingLease"] == "current-lease"
        and row["heldCount"] == 0 and row["heldUnchanged"] and row["recovered"] == 1
        and row["status"] == "failed" and row["lockReleased"]
    )
    if not (boundary and existing):
        print("FAILURE_ID:S206_RECOVERY_REQUIRES_CURRENT_ROLE_AND_LOCAL_OWNER_IN_ADDITION_TO_EXISTING_GATES")
    assert boundary and existing, row


@pytest.fixture
def joint_migration_witness():
    """ADR-0061: read the bound Windows migration and clean reopen observations."""
    import hashlib
    import json

    root = Path(__file__).resolve().parents[2]
    intake = root / "logs/q7r11/runner-recertification-a434/r2/chatgptpc-originals/S42-S91/s42-s91-joint-windows-a43427abd337/fixture"
    manifest = json.loads((root / "logs/q7r11/rebind-r3-inputs/joint-witness-inputs.json").read_bytes())
    package = json.loads((root / "logs/q7r11/rebind-r3-inputs/joint-package.json").read_bytes())
    inputs = json.loads((root / "logs/q7r11/rebind-r3-inputs/joint-candidate-inputs.json").read_bytes())

    def digest(data):
        return hashlib.sha256(data).hexdigest()

    observations = {}
    for name in ("seed", "rollback", "upgrade", "reopen", "fixture-input", "result", "cleanup"):
        filename = name + ".json"
        data = (intake / filename).read_bytes()
        assert digest(data) == manifest["files"][filename], filename
        observations[name] = json.loads(data)
    result = observations["result"]
    assert (
        result["candidate"] == observations["fixture-input"]["Candidate"]
        == manifest["candidate"] == inputs["candidate_sha256"] == package["candidateAssemblySha256"]
    )
    assert digest((root / "logs/s30-native-observer-v7-20261205/historical-peak-native-preflight/S42-S91/loader-check/fixture-source.cs").read_bytes()) == inputs["fixture_source_sha256"]
    for name, expected in inputs["source_owners"].items():
        assert digest((root / name).read_bytes()) == expected, name
    assert manifest["machine"] == "CHATGPT" and manifest["databaseRetained"]
    assert manifest["registrationVerified"] and result["native"] and result["registered"]
    assert result["passed"] and result["cleanupVerified"]
    assert all(result[key] == 0 for key in ("serviceLaunches", "runnerLaunches", "runnerLogins"))
    assert all(observations["cleanup"][key] is True for key in (
        "verified", "accountAbsent", "credentialAbsent", "profileAbsent",
        "workspaceRegistrationRemoved", "fixtureDatabaseRetained",
    ))
    return observations


@pytest.mark.cer_assertion(
    "S206_PRESERVED_ACCOUNT_PROJECT_WORKSPACE_AND_RUN_IDENTITY_REGRESSIONS_BOUNDARY",
    "S206_PRESERVED_ACCOUNT_PROJECT_WORKSPACE_AND_RUN_IDENTITY_REGRESSIONS_DECISION",
)
def test_preserved_account_project_workspace_and_run_identity_regressions(joint_migration_witness):
    witness = joint_migration_witness
    original = witness["seed"]["Identity"]
    keys = ("Account", "Project", "ProjectOwner", "Workspace", "RunHash")
    rows = [witness["rollback"]["observation"], witness["upgrade"], witness["reopen"]]
    preserved = (
        all(original[key] for key in keys)
        and original["Account"] == original["ProjectOwner"]
        and original["Project"] == witness["fixture-input"]["Project"]
        and all(all(row["Identity"][key] == original[key] for key in keys) for row in rows)
    )
    if not preserved:
        print("FAILURE_ID:S206_PRESERVED_ACCOUNT_PROJECT_WORKSPACE_AND_RUN_IDENTITY_REGRESSIONS")
    assert preserved


@pytest.mark.cer_assertion(
    "S206_PERSISTENT_FIXTURE_REOPEN_CHECKS_IDS_AFTER_INSTALL_AND_ROLLBACK_BOUNDARY",
    "S206_PERSISTENT_FIXTURE_REOPEN_CHECKS_IDS_AFTER_INSTALL_AND_ROLLBACK_DECISION",
)
def test_persistent_fixture_reopen_checks_ids_after_install_and_rollback(joint_migration_witness):
    witness = joint_migration_witness
    seed, rollback, upgrade, reopened = (witness[key] for key in ("seed", "rollback", "upgrade", "reopen"))
    identity = seed["Identity"]
    preserved = (
        rollback["injected"] is True and rollback["observation"] == seed
        and seed["BoundNode"] is None and seed["NullOwners"] is True and seed["Projections"] == 0
        and upgrade["BoundNode"] == reopened["BoundNode"] == "s42-s91-owned-node"
        and all(row["NullOwners"] is False and row["Projections"] == 1 for row in (upgrade, reopened))
        and seed["Pid"] == upgrade["Pid"] != reopened["Pid"]
        and all(identity[key] and upgrade["Identity"][key] == reopened["Identity"][key] == identity[key]
                for key in ("DatabaseIdentity", "Workspace", "ContentIdentity"))
    )
    if not preserved:
        print("FAILURE_ID:S206_PERSISTENT_FIXTURE_REOPEN_CHECKS_IDS_AFTER_INSTALL_AND_ROLLBACK")
    assert preserved


@pytest.mark.cer_assertion(
    "S206_PREEXISTING_PROJECTS_STILL_OPEN_AFTER_RESTART_CONTROL",
    "S206_PREEXISTING_PROJECTS_STILL_OPEN_AFTER_RESTART_RESULT",
)
def test_preexisting_projects_still_open_after_restart(joint_migration_witness):
    import hashlib

    witness = joint_migration_witness
    seed, upgrade, reopened = (witness[key] for key in ("seed", "upgrade", "reopen"))
    original = seed["Identity"]
    keys = ("Project", "ProjectOwner", "RepoPath", "WorkspacePath", "ContentIdentity", "ContentHash")
    usable = (
        all(original[key] for key in keys)
        and original["ContentHash"].lower() == hashlib.sha256(b"registered legacy fixture content").hexdigest()
        and upgrade["Pid"] != reopened["Pid"]
        and all(upgrade["Identity"][key] == reopened["Identity"][key] == original[key] for key in keys)
    )
    if not usable:
        print("FAILURE_ID:S206_PREEXISTING_PROJECTS_STILL_OPEN_AFTER_RESTART")
    assert usable


@pytest.mark.cer_assertion(
    "S206_EXISTING_PROJECTS_RUNS_HISTORY_AND_SNAPSHOT_REMAIN_USABLE_AFTER_REOPEN_BOUNDARY",
    "S206_EXISTING_PROJECTS_RUNS_HISTORY_AND_SNAPSHOT_REMAIN_USABLE_AFTER_REOPEN_DECISION",
)
def test_existing_projects_runs_history_and_snapshot_remain_usable_after_reopen(joint_migration_witness):
    witness = joint_migration_witness
    seed, upgrade, reopened = (witness[key] for key in ("seed", "upgrade", "reopen"))
    original = seed["Identity"]
    record_keys = ("Project", "Account", "ProjectOwner", "Workspace", "RunHash", "HistoryHash")
    snapshot_keys = ("Snapshot", "SnapshotHash", "ContentIdentity", "ContentHash")
    readable = (
        original["Project"] == witness["fixture-input"]["Project"]
        and original["ProjectOwner"] == original["Account"]
        and original["Snapshot"] == "legacy-snapshot"
        and all(original[key] for key in record_keys + snapshot_keys)
        and upgrade["Pid"] != reopened["Pid"]
        and upgrade["BoundNode"] == reopened["BoundNode"] == "s42-s91-owned-node"
        and all(upgrade["Identity"][key] == reopened["Identity"][key] == original[key]
                for key in record_keys + snapshot_keys)
    )
    if not readable:
        print("FAILURE_ID:S206_EXISTING_PROJECTS_RUNS_HISTORY_AND_SNAPSHOT_REMAIN_USABLE_AFTER_REOPEN")
    assert readable


@pytest.fixture(scope="module")
def s45_current():
    from hashlib import sha256
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    # ADR-0061: consume the frozen current-candidate installation witness.
    evidence = (root / "logs/pr32-7a1810e17/installation-observations/s45-current-evidence.v3.json").read_bytes()
    assert sha256(evidence).hexdigest() == "1917b6e5b7a1efeeb898d7eb13c27dbdebe31bee58a4699ce8956458e5f8017f"
    index = json.loads(evidence)
    for name, digest in index["official_source"].items():
        assert sha256((root / name).read_bytes()).hexdigest() == digest, name
    rows = {}
    for key, ref in index["files"].items():
        data = (root / ref["path"]).read_bytes()
        assert sha256(data).hexdigest() == ref["sha256"], key
        if key == "schema":
            rows[key] = json.loads(data)
        else:
            text = next(line for line in data.decode("utf-8-sig").splitlines() if line.startswith("S206_"))
            rows[key] = json.loads(text.split(":", 1)[1])
            assert rows[key].get("candidate", rows[key].get("assemblySha256")) == index["candidate"], key
    return rows


def s45_assert_retained_project(row):
    assert row["stableProject"] and row["stableWorkspace"] and row["stableRun"]
    assert row["sameOwnerAndHome"] and row["packageRetained"] and row["packageSnapshotRetained"]
    assert row["snapshotIdRetained"] and row["snapshotHash"] == row["contentHash"]
    assert row["registeredPrivateWorkspace"] and row["registeredAclRetained"]
    assert row["productionHostStarts"] == row["windowsAccountOperations"] == row["runnerLaunches"] == 0


def s45_assert_single_store(schema):
    assert schema["databases"] == ["main"] and schema["integrity"] == "ok"
    assert schema["owner"] == [[1, "s45-retained-test-node", 1, "single_node_test", 0]]
    columns = schema["columns"]
    assert columns["node_binding"]["singleton_key"]["pk"] == 1
    assert set(columns["node_binding"]) == {
        "singleton_key", "node_id", "binding_version", "initialization_scope", "scheduler_clean_shutdown",
    }
    assert columns["account_node_projections"]["account_id"]["pk"] == 1
    assert set(columns["account_node_projections"]) == {"account_id", "home_node_id", "is_enabled", "authority_revision"}
    assert {"home_node_id", "authority_revision"} <= set(columns["accounts"])
    assert {"id", "account_id", "node_id"} <= set(columns["projects"])
    assert {"id", "project_id"} <= set(columns["workspaces"])


@pytest.mark.cer_assertion('UPGRADE_CONFLICT_RETAINS_DATA_BOUNDARY', 'UPGRADE_CONFLICT_RETAINS_DATA_RESULT')
def test_conflicting_upgrade_preserves_owner_rows(s45_current):
    row = s45_current["projects"]
    conflicts = {item["variant"]: item for item in row["conflicts"]}
    assert conflicts["wrong-configured-node"]["rejected"] == "node_binding_conflict"
    assert conflicts["stored-version-conflict"]["rejected"] == "sqlite_binding_version_check"
    assert all(item["persistedUnchanged"] for item in conflicts.values())
    assert row["orphanDecision"] == "node_binding_conflict_or_orphan" and row["orphanRowsUnchanged"]
    s45_assert_retained_project(row)


@pytest.mark.cer_assertion('S206_SCHEMA_INSTALL_USES_EXISTING_PROTECTED_SQLITE_OWNER_BOUNDARY', 'S206_SCHEMA_INSTALL_USES_EXISTING_PROTECTED_SQLITE_OWNER_DECISION')
def test_schema_install_uses_existing_protected_sqlite_owner(s45_current):
    evidence = s45_current["schema"]
    assert evidence["legacy"]["databases"] == ["main"] and not evidence["legacy"]["owner"]
    s45_assert_single_store(evidence["upgraded"])
    assert evidence["retained_project"]["databases"] == ["main"]
    assert s45_current["projects"]["fieldReinstalledOnce"]
    s45_assert_retained_project(s45_current["projects"])


@pytest.mark.cer_assertion('S206_ADDITIVE_SCHEMA_KEEPS_SINGLE_BINDING_AND_MONOTONIC_REVISION_BOUNDARY', 'S206_ADDITIVE_SCHEMA_KEEPS_SINGLE_BINDING_AND_MONOTONIC_REVISION_DECISION')
def test_additive_schema_keeps_single_binding_and_monotonic_revision(s45_current):
    row = s45_current["account"]
    s45_assert_single_store(s45_current["schema"]["upgraded"])
    assert row["projectionMatch"] and row["identityPreserved"]
    mutation = row["mutations"]
    assert mutation["before"]["Revision"] > 0
    assert mutation["rotated"]["Revision"] == mutation["rotated"]["Projection"] > mutation["before"]["Revision"]
    unbound = s45_current["null_home"]
    assert unbound["sessionPass"] and unbound["sessionStatus"] == 409
    assert unbound["typedCode"] == "node_binding_unavailable" and unbound["noStore"]


@pytest.mark.cer_assertion('S206_ACCOUNT_HOME_AND_PROJECTION_ARE_READ_AS_ONE_COMMITTED_UNIT_BOUNDARY', 'S206_ACCOUNT_HOME_AND_PROJECTION_ARE_READ_AS_ONE_COMMITTED_UNIT_DECISION')
def test_account_home_and_projection_are_read_as_one_committed_unit(s45_current):
    row = s45_current["account"]
    mut = row["mutations"]
    assert row["projectionMatch"] and row["idempotent"]
    assert mut["interrupted"] is True and mut["afterInterrupt"] == mut["disabled"]
    for stage in ("before", "disabled", "afterInterrupt", "enabled", "rotated"):
        assert mut[stage]["Revision"] == mut[stage]["Projection"]
    assert mut["disabled"]["Disabled"] and not mut["disabled"]["Enabled"]
    assert not mut["enabled"]["Disabled"] and mut["enabled"]["Enabled"]


@pytest.mark.cer_assertion('S206_SAME_TEST_HOME_AFTER_UPGRADE_AND_REOPEN_CONTROL', 'S206_SAME_TEST_HOME_AFTER_UPGRADE_AND_REOPEN_RESULT')
def test_same_test_home_after_upgrade_and_reopen(s45_current):
    setup = s45_current["account"]
    assert setup["retainedCount"] == 2 and setup["identityPreserved"]
    assert setup["projectionMatch"] and setup["idempotent"]
    assert setup["testNode"] == s45_current["schema"]["upgraded"]["owner"][0][1]
    assert s45_current["projects"]["sameOwnerAndHome"]


@pytest.mark.cer_assertion('S206_ADDITIVE_INSTALL_PRESERVES_EVERY_RETAINED_IDENTITY_AND_RECEIPT_BOUNDARY', 'S206_ADDITIVE_INSTALL_PRESERVES_EVERY_RETAINED_IDENTITY_AND_RECEIPT_DECISION')
def test_additive_install_preserves_every_retained_identity_and_receipt(s45_current):
    install = s45_current["projects"]
    assert install["missingAdditiveField"] == "projects.game_type_match_json" and install["fieldReinstalledOnce"]
    s45_assert_retained_project(install)
    assert len(install["packageHash"]) == len(install["snapshotHash"]) == 64


@pytest.mark.cer_assertion('S206_REOPEN_EXISTING_PROJECT', 'S206_RESTART_RETAIN_BINDINGS', 'S206_UPGRADE_RETAIN_IDENTITIES')
def test_existing_identity_upgrade_survives_restart(s45_current):
    row = s45_current["projects"]
    assert row["fieldReinstalledOnce"]
    s45_assert_retained_project(row)
    assert {item["kind"] for item in row["objects"]} == {"project", "run", "package", "snapshot"}


@pytest.mark.cer_assertion('S206_IDEMPOTENT_INSTALL_PRESERVES_HISTORICAL_IDENTITY_CONTROL', 'S206_IDEMPOTENT_INSTALL_PRESERVES_HISTORICAL_IDENTITY_RESULT')
def test_idempotent_install_preserves_historical_identity(s45_current):
    row = s45_current["projects"]
    assert row["fieldReinstalledOnce"] and s45_current["account"]["idempotent"]
    s45_assert_retained_project(row)


@pytest.mark.cer_assertion('S206_ADDITIVE_NODE_SCHEMA_USES_ONE_LOCAL_AUTHORITY_STORE_BOUNDARY', 'S206_ADDITIVE_NODE_SCHEMA_USES_ONE_LOCAL_AUTHORITY_STORE_DECISION')
def test_additive_node_schema_uses_one_local_authority_store(s45_current):
    evidence = s45_current["schema"]
    s45_assert_single_store(evidence["upgraded"])
    owned = evidence["retained_project"]
    assert owned["databases"] == ["main"] and owned["counts"]["projects"] == owned["counts"]["workspaces"] == 1
    assert {"table": "accounts", "from": "account_id", "to": "id"} in owned["foreign_keys"]["projects"]
    assert {"table": "projects", "from": "project_id", "to": "id"} in owned["foreign_keys"]["workspaces"]
    mut = s45_current["account"]["mutations"]
    assert mut["rotated"]["Revision"] > mut["before"]["Revision"] > 0
    assert mut["rotated"]["Revision"] == mut["rotated"]["Projection"]
    assert s45_current["projects"]["sameOwnerAndHome"]


@pytest.mark.cer_assertion('S206_NO_TEST_DATA_TRANSFER', 'S206_NO_TEST_IDENTITY_TRANSFER', 'S206_NO_TEST_MARKER_TRANSFER')
def test_test_upgrade_never_exports_to_production(s45_current):
    evidence = s45_current["schema"]
    assert all(n == 0 for n in evidence["separate"]["counts"].values()) and not evidence["separate"]["owner"]
    assert evidence["legacy"]["counts"]["accounts"] > 0 and evidence["retained_project"]["counts"]["projects"] == 1
    row = s45_current["projects"]
    s45_assert_retained_project(row)
    assert all(control["persistedUnchanged"] for control in row["conflicts"])
    assert s45_current["account"]["separateEmptyFixture"] and s45_current["account"]["conflictRowsUnchanged"]


@pytest.mark.cer_assertion('S206_EXPLICIT_MIGRATION_MAPPING_LEAVES_ORPHAN_STATE_UNADOPTED_BOUNDARY', 'S206_EXPLICIT_MIGRATION_MAPPING_LEAVES_ORPHAN_STATE_UNADOPTED_DECISION')
def test_explicit_migration_mapping_leaves_orphan_state_unadopted(s45_current):
    row = s45_current["projects"]
    s45_assert_retained_project(row)
    assert row["orphanDecision"] == "node_binding_conflict_or_orphan"
    assert row["orphanRowsUnchanged"] and row["tombstonedProjectRemainedInvisible"]
    assert len({(item["owner"], item["home"]) for item in row["objects"]}) == 1


@pytest.mark.cer_assertion('S206_DRAFT_RESTORE_ATTEMPT_REMAINS_APPEND_ONLY_UNTIL_VERIFIED_PUBLICATION_OUTCOME', 'S206_DRAFT_RESTORE_ATTEMPT_REMAINS_APPEND_ONLY_UNTIL_VERIFIED_PUBLICATION_PRESERVED')

def test_restore_attempt_remains_append_only_until_verified_publication():
    from hashlib import sha256
    import json

    root = Path(__file__).resolve().parents[2]
    index = root / "logs/pr32-7a1810e17/s41-current/current-evidence.json"
    assert sha256(index.read_bytes()).hexdigest() == "471d331dd4633beb64d561962f7e4e461aceac002f62d922f5370caa29c9ef95"
    evidence = json.loads(index.read_bytes())
    data = (root / evidence["path"]).read_bytes()
    assert sha256(data).hexdigest() == evidence["sha256"]
    for name, expected in evidence["sourceOwners"].items():
        assert sha256((root / name).read_bytes()).hexdigest() == expected, name
    text = data.decode("utf-8-sig").strip()
    assert text.startswith("S206_S41_RESTORE_LIFECYCLE:")
    row = json.loads(text.split(":", 1)[1])
    assert row["candidate"] == evidence["candidate"]
    assert row["failed"] == "failed" and row["succeeded"] == "succeeded"
    assert row["failedPointerUnchanged"] and row["priorAttemptPreserved"] and row["failedQuarantined"]
    assert row["noFailedPublication"] and row["verifiedActivation"] and row["fixtureDrainVerified"]
    assert row["failedAttempt"] != row["successfulAttempt"]
    assert row["failedHistory"] == ["1|request|staging", "2|quarantine|quarantined"]
    assert row["publishedHistory"] == ["1|request|staging", "2|publish|published"]
    assert row["verifiedCheckpoints"] == ["staging-written", "post-verification", "history-appended"]
    assert row["hostStarts"] == row["runnerStarts"] == 0


@pytest.fixture(scope="module")
def s69_preflight_evidence():
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    # ADR-0061: consume the frozen read-only preflight for the current candidate.
    evidence = (root / "logs/pr32-7a1810e17/installation-observations/s69-current-intake.v2.json").read_bytes()
    assert hashlib.sha256(evidence).hexdigest() == "84720f714ef66b47dd4035524d297c73c83232e5ce7438c0348962c29d359e1f"
    intake = json.loads(evidence)
    source = {}
    for key, ref in intake["references"].items():
        content = (root / ref["path"]).read_bytes()
        assert hashlib.sha256(content).hexdigest() == ref["sha256"], key
        source[key] = content.decode("utf-8-sig")

    for key, header in (("preflight", "S206_S69_READONLY_SCOPE"), ("migration", "S206_S45_OWNED_PROJECT_REENTRY")):
        prefix, content = source[key].split(":", 1)
        assert prefix == header
        source[key] = json.loads(content)
    return intake, source


@pytest.mark.cer_assertion(
    "S206_INSTALL_MIGRATES_ONLY_THE_EXPLICITLY_BOUND_DISPOSABLE_SCOPE_BOUNDARY",
    "S206_INSTALL_MIGRATES_ONLY_THE_EXPLICITLY_BOUND_DISPOSABLE_SCOPE_DECISION",
)
def test_install_migrates_only_the_explicitly_bound_disposable_scope(s69_preflight_evidence):
    from pathlib import PureWindowsPath

    intake, source = s69_preflight_evidence
    scope = intake["scope"]
    preflight = source["preflight"]
    migration = source["migration"]
    assert scope["candidate"] == preflight["candidate"] == migration["candidate"]
    assert preflight["topology"] == "single_service" and preflight["NodeScope"] == scope["kind"] == "single_node_test"
    assert preflight["explicitNode"] == scope["node"]
    assert preflight["db"] == scope["database"] and preflight["workspaceParent"] == scope["workspace_root"]
    assert preflight["missingNodeDecision"] == "PHASEA_NODE_ID must be explicitly configured."

    registered, = preflight["inventory"]
    workspace = PureWindowsPath(registered["workspace"])
    database = PureWindowsPath(scope["database"])
    workspace_root = PureWindowsPath(scope["workspace_root"])
    assert database.is_absolute() and workspace_root.is_absolute()
    assert workspace_root.is_relative_to(database.parent) and workspace.is_relative_to(workspace_root)
    assert PureWindowsPath(registered["repository"]).is_relative_to(workspace)
    assert not database.is_relative_to(workspace_root)
    assert len(registered["descriptorSha256"]) == 64

    retained = next(item for item in migration["objects"] if item["kind"] == "project")
    assert (retained["id"], retained["owner"], retained["home"]) == (
        registered["project"], registered["account"], registered["node"],
    )
    assert registered["node"] == scope["node"]
    assert migration["sameOwnerAndHome"] and migration["stableWorkspace"] and migration["fieldReinstalledOnce"]
    assert any(item["variant"] == "wrong-configured-node" and item["rejected"] == "node_binding_conflict"
               and item["persistedUnchanged"] for item in migration["conflicts"])


def s69_operator_preflight(adoption, approval, scope, observation):
    """Evaluate the operator checklist for the disposable observation."""
    if not adoption:
        return "scoped_adoption_required"
    if (approval is None or approval["operation"] != "read_only_install_eligibility_evaluation"
            or approval["actual_install"] is not False or approval["host_changes"] is not False):
        return "independent_temporary_scope_required"
    if (scope["kind"] != "single_node_test" or not scope["node"]
            or observation["candidate"] != scope["candidate"] or observation["NodeScope"] != scope["kind"]
            or observation["explicitNode"] != scope["node"] or observation["db"] != scope["database"]
            or observation["workspaceParent"] != scope["workspace_root"] or len(observation["inventory"]) != 1
            or observation["inventory"][0]["node"] != scope["node"]):
        return "verified_registration_scope_required"
    admission = observation["admissionControl"]
    if (observation["active"] != "0" or observation["locks"] != "0" or admission["accepted"] != 1
            or admission["postClose"] != 0 or not admission["drain"]
            or admission["closedDecision"] != "The scheduler has closed work admission."):
        return "ordinary_admission_must_be_closed"
    if (observation["beforeSha256"] != observation["afterSha256"]
            or observation["storeWrites"] != 0 or observation["installerRan"] or observation["hostStarted"]):
        return "not_a_read_only_preflight"
    return "eligible_for_disposable_preflight"


@pytest.mark.cer_assertion(
    "S206_INSTALLATION_REQUIRES_ADOPTION_AND_CLOSED_ADMISSION_BOUNDARY",
    "S206_INSTALLATION_REQUIRES_ADOPTION_AND_CLOSED_ADMISSION_DECISION",
)
def test_installation_requires_adoption_and_closed_admission(s69_preflight_evidence):
    intake, source = s69_preflight_evidence
    preflight = source["preflight"]
    approval = intake["independent_preflight_input"]
    scope = intake["scope"]

    assert intake["evaluation_only"] is True and intake["authorizes"] == []
    assert "current-conversation user response" in approval["source"] and approval["user_text"]
    spine = intake["references"]["adopted_spine"]
    assert spine["path"] in source["adr"] and spine["sha256"] in source["adr"]
    assert "addendum is accepted for the approved implementation scope" in source["adr"]
    assert "AD-14 through" in source["adr"] and "AD-26" in source["adr"]
    assert "This document grants no live mutation or release" in source["operator_contract"]
    assert "Stop ordinary admission; validate explicit single_node_test" in source["requirements"]
    assert "No live mutation is authorized by this artifact." in source["requirements"]

    startup = source["startup"]
    order = [startup.index(call) for call in (
        "options.ValidateServiceIdentity();", "options.RequireSchedulerAnchorReadiness();",
        "options.AcquireSchedulerOwnership()", "PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString)",
        "SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options)", "builder.Services.AddHostedService",
    )]
    assert order == sorted(order)
    assert s69_operator_preflight(True, approval, scope, preflight) == "eligible_for_disposable_preflight"
    assert s69_operator_preflight(False, approval, scope, preflight) == "scoped_adoption_required"
    assert s69_operator_preflight(True, None, scope, preflight) == "independent_temporary_scope_required"
    assert s69_operator_preflight(True, approval, scope, preflight | {"inventory": []}) == "verified_registration_scope_required"
    assert s69_operator_preflight(True, approval, scope | {"node": ""}, preflight) == "verified_registration_scope_required"
    open_admission = preflight | {"admissionControl": preflight["admissionControl"] | {"postClose": 1}}
    assert s69_operator_preflight(True, approval, scope, open_admission) == "ordinary_admission_must_be_closed"
    assert s69_operator_preflight(True, approval, scope, preflight | {"storeWrites": 1}) == "not_a_read_only_preflight"


@pytest.fixture
def s31_local_binding_evidence():
    """ADR-0061 AD16: bind exact Windows migration and restart observation bytes."""
    import json

    root = Path(__file__).resolve().parents[2]
    legacy = s31_scoped_native_observation("legacy")
    retained_prefix = "S206_S45_OWNED_PROJECT_REENTRY:"
    observation = s31_native_reference(root, "retainedProjectReadback").strip()
    assert observation.startswith(retained_prefix)
    project = json.loads(observation[len(retained_prefix):])
    assert legacy["candidate"] == project["candidate"]
    return legacy, project


@pytest.mark.cer_assertion('S206_REPEATED_APPROVED_INSTALL_FINISHES_ONLY_MISSING_ADDITIVE_ITEMS_BOUNDARY', 'S206_REPEATED_APPROVED_INSTALL_FINISHES_ONLY_MISSING_ADDITIVE_ITEMS_DECISION')
def test_repeated_approved_install_finishes_only_missing_additive_items(s31_local_binding_evidence):
    legacy, project = s31_local_binding_evidence
    assert legacy["rollbackObserved"] and legacy["replayPreserved"]
    assert project["missingAdditiveField"] == "projects.game_type_match_json"
    assert project["fieldReinstalledOnce"] and project["stableProject"] and project["stableRun"]
    assert project["stableWorkspace"] and project["sameOwnerAndHome"]


@pytest.mark.cer_assertion('S206_ALL_LEGACY_RELATIONS_ARE_VALIDATED_BEFORE_BINDING_COMMIT_BOUNDARY', 'S206_ALL_LEGACY_RELATIONS_ARE_VALIDATED_BEFORE_BINDING_COMMIT_DECISION')
def test_all_legacy_relations_are_validated_before_binding_commit(s31_local_binding_evidence):
    legacy, project = s31_local_binding_evidence
    assert legacy["nodeAgreement"] and legacy["incompleteRegistration"]
    assert legacy["rollbackObserved"] and project["orphanRowsUnchanged"]
    assert project["registeredPrivateWorkspace"] and project["registeredAclRetained"]


@pytest.mark.cer_assertion('S206_PROJECT_BINDING_PRESERVES_REAL_LEGACY_ACCOUNT_AND_WORKSPACE_BOUNDARY', 'S206_PROJECT_BINDING_PRESERVES_REAL_LEGACY_ACCOUNT_AND_WORKSPACE_DECISION')
def test_project_binding_preserves_real_legacy_account_and_workspace(s31_local_binding_evidence):
    legacy, project = s31_local_binding_evidence
    assert legacy["nodeAgreement"] and legacy["replayPreserved"]
    assert legacy["incompleteRegistration"] and legacy["rollbackObserved"]
    assert project["registeredPrivateWorkspace"] and project["registeredAclRetained"]
    assert project["stableWorkspace"] and project["sameOwnerAndHome"]
    retained = {row["kind"]: (row["owner"], row["home"]) for row in project["objects"]}
    assert retained["project"] == retained["run"]


@pytest.mark.cer_assertion('S206_CONFLICT_OR_ORPHAN_REJECTS_WITHOUT_CHANGING_PRIOR_REGISTRATION_STATE_BOUNDARY', 'S206_CONFLICT_OR_ORPHAN_REJECTS_WITHOUT_CHANGING_PRIOR_REGISTRATION_STATE_DECISION')
def test_conflict_or_orphan_rejects_without_changing_prior_registration_state(s31_local_binding_evidence):
    legacy, project = s31_local_binding_evidence
    assert legacy["incompleteRegistration"] and legacy["originalPreserved"]
    assert {case["variant"] for case in project["conflicts"]} == {"wrong-configured-node", "stored-version-conflict"}
    assert all(case["persistedUnchanged"] and case["rejected"] for case in project["conflicts"])
    assert project["orphanDecision"] == "node_binding_conflict_or_orphan" and project["orphanRowsUnchanged"]


@pytest.mark.cer_assertion('S206_NULL_TEST_HOME_IS_FILLED_ONCE_AND_STABLE_ON_REPEAT_BOUNDARY', 'S206_NULL_TEST_HOME_IS_FILLED_ONCE_AND_STABLE_ON_REPEAT_DECISION')
def test_null_test_home_is_filled_once_and_stable_on_repeat(s31_local_binding_evidence):
    legacy, project = s31_local_binding_evidence
    assert legacy["schemaOnly"] and legacy["nodeAgreement"]
    assert legacy["replayPreserved"] and legacy["entryPreservesCompletedBinding"]
    assert project["stableProject"] and project["sameOwnerAndHome"]


@pytest.mark.cer_assertion('S206_EXPLICIT_LEGACY_BINDING_USES_EXISTING_LOCAL_ATOMIC_TRANSACTION_BOUNDARY', 'S206_EXPLICIT_LEGACY_BINDING_USES_EXISTING_LOCAL_ATOMIC_TRANSACTION_DECISION')
def test_explicit_legacy_binding_uses_existing_local_atomic_transaction(s31_local_binding_evidence):
    legacy, project = s31_local_binding_evidence
    assert legacy["nodeAgreement"] and legacy["rollbackObserved"]
    assert legacy["originalPreserved"] and legacy["incompleteRegistration"]
    assert project["registeredPrivateWorkspace"] and project["sameOwnerAndHome"]


def s31_scoped_native_observation(name):
    """ADR-0061 AD16/25: read the candidate-bound isolated observation."""
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "logs/s206-unified-recovery-01/s31-current-observations/bound-evidence.v1.json").read_bytes())
    assert manifest["slice"] == "S31" and manifest["formal_q7"] is False
    ref = manifest["observations"][name]
    raw = (root / ref["path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ref["sha256"]
    recorded = [line for line in raw.decode("utf-8-sig").splitlines() if line.startswith(ref["prefix"])]
    assert len(recorded) == 1
    observation = json.loads(recorded[0][len(ref["prefix"]):])
    assert observation.get("candidate",observation.get("assemblySha256")) == manifest["candidate"]
    return observation


@pytest.mark.cer_assertion('S206_DRAFT_NEW_BINDING_USES_SERVER_OWNER_AND_ONE_COMMIT_OUTCOME', 'S206_DRAFT_NEW_BINDING_USES_SERVER_OWNER_AND_ONE_COMMIT_PRESERVED')
def test_new_binding_uses_server_owner_and_one_commit():
    observed = s31_scoped_native_observation('newBinding')
    assert observed["faultObserved"] and observed["accountTransactionRolledBack"]
    assert observed["sameAccountProjectAndProjectionHome"] and observed["reassignmentDenied"]


@pytest.mark.cer_assertion('S206_NEW_PROJECT_STAMPS_ONLY_SERVER_SIDE_OWNER_BOUNDARY', 'S206_NEW_PROJECT_STAMPS_ONLY_SERVER_SIDE_OWNER_DECISION')
def test_new_project_stamps_only_server_side_owner():
    observed = s31_scoped_native_observation('newBinding')
    assert observed["sameAccountProjectAndProjectionHome"] and observed["missingHomeRefused"]
    assert observed["trustedCommandHasNoNodeOverride"]


@pytest.mark.cer_assertion('S206_COMPATIBLE_INSTALL_REFINEMENT_PRESERVES_AUTHORITY_DATA_AND_CALLERS_BOUNDARY', 'S206_COMPATIBLE_INSTALL_REFINEMENT_PRESERVES_AUTHORITY_DATA_AND_CALLERS_DECISION')
def test_compatible_install_refinement_preserves_authority_data_and_callers(s31_local_binding_evidence):
    legacy, retained = s31_local_binding_evidence
    entry = s31_scoped_native_observation("retainedEntryHost")
    assert legacy["nodeAgreement"] and legacy["replayPreserved"] and legacy["rollbackObserved"]
    assert retained["stableProject"] and retained["stableWorkspace"] and retained["stableRun"]
    assert retained["sameOwnerAndHome"] and retained["packageRetained"] and retained["snapshotIdRetained"]
    assert entry["retainedUnchanged"] and entry["sessionPass"] and entry["noStore"]
    assert {"accountId", "authenticated", "ownership", "role", "username"} <= set(entry["sessionFields"])
    assert (entry["adminReadback"]["allowedReadStatus"], entry["adminReadback"]["commonReadStatus"]) == (200, 403)


@pytest.mark.cer_assertion('S206_ENTRY_ONLY_SCHEMA_UPGRADE_HAS_NO_PRODUCTION_EFFECTS_BOUNDARY', 'S206_ENTRY_ONLY_SCHEMA_UPGRADE_HAS_NO_PRODUCTION_EFFECTS_DECISION')
def test_entry_only_schema_upgrade_has_no_production_effects(s31_local_binding_evidence):
    legacy, _ = s31_local_binding_evidence
    entry = s31_scoped_native_observation("retainedEntryHost")
    assert legacy["schemaOnly"] and legacy["entryPreservesCompletedBinding"]
    assert entry["sessionPass"] and entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    assert not entry["schedulerAnchorOwned"] and not entry["ordinaryQueueRegistered"] and not entry["runnerRegistered"]
    assert entry["hostedRecovery"] == entry["queuedProviders"] == 0


@pytest.mark.cer_assertion('S206_ONLY_PROTECTED_EXPLICIT_TEST_NODE_CAN_FILL_LEGACY_NULL_HOME_BOUNDARY', 'S206_ONLY_PROTECTED_EXPLICIT_TEST_NODE_CAN_FILL_LEGACY_NULL_HOME_DECISION')
def test_only_protected_explicit_test_node_can_fill_legacy_null_home(s31_local_binding_evidence):
    import hashlib
    import json

    legacy, retained = s31_local_binding_evidence
    root = Path(__file__).resolve().parents[2]
    scope = json.loads(s31_native_reference(root, "eligibilityScope"))
    # ADR-0061: use the retained read-only node fact; current migration behavior is checked separately.
    ref = scope["references"]["preflight"]
    preflight = (root / ref["path"]).read_bytes()
    assert hashlib.sha256(preflight).hexdigest() == ref["sha256"]
    prefix, payload = preflight.decode("utf-8-sig").split(":", 1)
    assert prefix == "S206_S69_READONLY_SCOPE"

    guarded = s31_scoped_native_observation("scopeGuard")
    assert guarded["explicitTestConfigurationAccepted"] and all(x["unaffected"] for x in guarded["rows"])
    assert legacy["nodeAgreement"] and legacy["replayPreserved"]
    assert json.loads(payload)["explicitNode"] == scope["scope"]["node"]
    assert all(x["home"] == scope["scope"]["node"] for x in retained["objects"])


@pytest.mark.cer_assertion('S206_BINDING_CONFLICT_ROLLS_BACK_WITHOUT_DESTRUCTIVE_REPAIR_OR_TRANSFER_BOUNDARY', 'S206_BINDING_CONFLICT_ROLLS_BACK_WITHOUT_DESTRUCTIVE_REPAIR_OR_TRANSFER_DECISION')
def test_binding_conflict_rolls_back_without_destructive_repair_or_transfer(s31_local_binding_evidence):
    legacy, retained = s31_local_binding_evidence
    conflict = s31_scoped_native_observation("legacyProjectConflict")
    scope = s31_scoped_native_observation("scopeGuard")
    assert legacy["nodeAgreement"] and legacy["originalPreserved"] and legacy["rollbackObserved"]
    assert conflict["preserved"] and conflict["rejection"] == "node_binding_conflict_or_orphan"
    assert retained["sameOwnerAndHome"] and retained["registeredAclRetained"] and retained["orphanRowsUnchanged"]
    assert all(x["unaffected"] for x in scope["rows"]) and scope["retainedInputUnchanged"]
    assert any(x["scope"] == "formal_production" and not x["hadDatabase"] for x in scope["rows"])

def s31_native_reference(root, name):
    """ADR-0061 AD16/18: retain the verified Windows records as exact inputs."""
    import hashlib
    import json

    mapping = json.loads((root / "logs/s206-unified-recovery-01/s31-current-observations/bound-evidence.v1.json").read_bytes())
    ref = mapping["otherBoundInputs"][name]
    data = (root / ref["path"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == ref["sha256"]
    return data.decode("utf-8-sig")


@pytest.fixture(scope="module")
def s31_current_startup_probe():
    """ADR-0061 AD18: real startup composition with independent disposable outcomes."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s31-startup-", dir=root / "logs/s206-unified-recovery-01/s31-current-observations"))
    method = "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S31ProductionStartupCheckpoints"
    prefix = "S206_S31_STARTUP_CHECKPOINT:"
    rows = {}
    for mode in ("normal", "readback", "facades", "cleanup", "consumers"):
        fixture = scratch / mode
        results = fixture / "results"
        results.mkdir(parents=True)
        call = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
             "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S31ProductionStartupCheckpoints",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(fixture), "S206_S31_CHECKPOINT": mode},
        )
        row = read_observations(call, results, method, prefix)
        assert row["mode"] == mode
        rows[mode] = row
    assert len({row["candidate"] for row in rows.values()}) == 1
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    return rows, program


@pytest.mark.cer_assertion('S206_STABLE_IDS_SCHEMA_DTO_AND_TIME_CONVENTIONS_BOUNDARY', 'S206_STABLE_IDS_SCHEMA_DTO_AND_TIME_CONVENTIONS_DECISION')
def test_stable_ids_schema_dto_and_time_conventions(s31_local_binding_evidence):
    import json
    import sqlite3

    root = Path(__file__).resolve().parents[2]
    legacy, previous = s31_local_binding_evidence
    app = json.loads(s31_native_reference(root, "cancelReadback"))
    dto = s31_scoped_native_observation("projection")
    notice = s31_scoped_native_observation("notice")
    assert legacy["replayPreserved"] and previous["stableProject"] and previous["stableRun"]
    assert previous["stableWorkspace"] and previous["snapshotIdRetained"] and previous["sameOwnerAndHome"]
    assert len({x["kind"] for x in previous["objects"]}) == 4
    assert [item["posted"] and item["retained"] for item in notice["rows"]] == [True, True, True]
    assert dto["dtoNames"] == ["accountId", "authorityRevision", "homeNodeId", "isEnabled"]
    assert dto["projectionMismatches"] == 0
    db = root / "logs/s206-unified-recovery-01/s31-current-observations/projection/fixture/fixture.sqlite3"
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as store:
        types = {name: {row[1]: row[2] for row in store.execute(f"PRAGMA table_info({name})")}
                 for name in ("accounts", "projects", "account_node_projections")}
        assert types["accounts"]["home_node_id"] == types["projects"]["node_id"] == "TEXT"
        assert types["account_node_projections"] == {
            "account_id": "TEXT", "home_node_id": "TEXT", "is_enabled": "INTEGER", "authority_revision": "INTEGER",
        }
        assert store.execute("SELECT MIN(authority_revision) FROM account_node_projections").fetchone()[0] > 0
    canceled = app["observations"]["cancel"]
    assert app["processExited"] and app["cleanupVerified"] and canceled["status"] == 200
    assert set(canceled["body"]) == {"runId", "status"} and canceled["body"]["status"] == "cancel"
    assert len(canceled["body"]["runId"]) == 32


@pytest.mark.cer_assertion('S206_ONE_CONFLICT_ROLLS_BACK_ENTIRE_ADDITIVE_BINDING_BOUNDARY', 'S206_ONE_CONFLICT_ROLLS_BACK_ENTIRE_ADDITIVE_BINDING_DECISION')
def test_one_conflict_rolls_back_entire_additive_binding(s31_local_binding_evidence):
    legacy, retained = s31_local_binding_evidence
    conflict = s31_scoped_native_observation("legacyProjectConflict")
    start = s31_scoped_native_observation("startupTracker")
    assert legacy["nodeAgreement"] and legacy["rollbackObserved"] and legacy["incompleteRegistration"]
    assert {x["variant"] for x in retained["conflicts"]} == {"wrong-configured-node", "stored-version-conflict"}
    assert all(x["persistedUnchanged"] and x["rejected"] for x in retained["conflicts"])
    assert retained["orphanRowsUnchanged"] and conflict["preserved"] and conflict["normalStartupPreconditionsChecked"]
    assert conflict["rejection"] == retained["orphanDecision"] == "node_binding_conflict_or_orphan"
    assert conflict["hostStarts"] == 0 and start["schemaInitialization"] < start["listener"]


@pytest.mark.cer_assertion('S206_OWNERSHIP_CONFLICT_RETAINS_EXISTING_STORE_AND_BOUNDED_EVIDENCE_BOUNDARY', 'S206_OWNERSHIP_CONFLICT_RETAINS_EXISTING_STORE_AND_BOUNDED_EVIDENCE_DECISION')
def test_ownership_conflict_retains_existing_store_and_bounded_evidence(s31_local_binding_evidence):
    legacy, retained = s31_local_binding_evidence
    conflict = s31_scoped_native_observation("legacyProjectConflict")
    assert legacy["incompleteRegistration"] and legacy["originalPreserved"]
    assert retained["sameOwnerAndHome"] and retained["registeredAclRetained"] and retained["orphanRowsUnchanged"]
    refusals = {x["variant"]: x["rejected"] for x in retained["conflicts"] if x["persistedUnchanged"]}
    assert refusals == {"wrong-configured-node": "node_binding_conflict", "stored-version-conflict": "sqlite_binding_version_check"}
    assert conflict["preserved"] and conflict["rejection"] == "node_binding_conflict_or_orphan"


@pytest.mark.cer_assertion('S206_DIRTY_STARTUP_RECORD_MUST_COMMIT_BEFORE_WORK_IS_ADMISSIBLE_BOUNDARY', 'S206_DIRTY_STARTUP_RECORD_MUST_COMMIT_BEFORE_WORK_IS_ADMISSIBLE_DECISION')
def test_dirty_startup_record_must_commit_before_work_is_admissible(s31_current_startup_probe):
    marker = s31_scoped_native_observation("dirtyMarker")
    rows, program = s31_current_startup_probe
    install = program.index("await SqliteMetadataSchema.InitializeSingleNodeTestAsync(")
    baseline = rows["normal"]
    assert marker["rolledBack"] and marker["bitAfterFailure"] == 1 and marker["bitAfterCommit"] == 0
    assert marker["jobsDispatched"] == marker["hostStarts"] == 0
    if baseline["orderedBarrierAvailable"]:
        stage = program.index("await Program.CompleteProductionStartupAsync(")
        admitted_after_commit = install < stage and baseline["returnedOwner"] and not baseline["prematureAdmission"]
    else:
        stage = program.index("SchedulerOwnedWork.BindProductionHost()")
        admitted_after_commit = install < stage or baseline["initialTrackerClosed"]
    if not admitted_after_commit:
        print("FAILURE_ID:S206_DIRTY_STARTUP_RECORD_MUST_COMMIT_BEFORE_WORK_IS_ADMISSIBLE")
    assert admitted_after_commit, "Dirty marker must commit before the startup tracker admits work."


@pytest.mark.cer_assertion('S206_POST_UPGRADE_ADMISSION_OPENS_AFTER_FINAL_BARRIER_CONTROL', 'S206_POST_UPGRADE_ADMISSION_OPENS_AFTER_FINAL_BARRIER_RESULT')
def test_post_upgrade_admission_opens_after_final_barrier(s31_current_startup_probe):
    rows, program = s31_current_startup_probe
    normal = rows["normal"]
    phases = ["readback", "facades", "cleanup", "consumers"]
    if not normal["orderedBarrierAvailable"]:
        tracker = program.index("SchedulerOwnedWork.BindProductionHost()")
        cleanup = program.index("await initializationService.ReconcileInterruptedInitializationsAsync()")
        ready = tracker > cleanup or normal["initialTrackerClosed"]
    else:
        ready = (
            "await Program.CompleteProductionStartupAsync(" in program
            and "await initializationService.ReconcileInterruptedInitializationsAsync()" in program
            and normal["events"] == phases and normal["returnedOwner"] and normal["dirtyPreserved"]
            and all(
                rows[phase]["events"] == phases[:position + 1]
                and rows[phase]["blocker"] == f"disposable-checkpoint:{phase}"
                and rows[phase]["dirtyPreserved"] and rows[phase]["blockedAfterFailure"]
                and not rows[phase]["returnedOwner"]
                for position, phase in enumerate(phases)
            )
            and all(not row["prematureAdmission"] for row in rows.values())
        )
    if not ready:
        print("FAILURE_ID:S206_POST_UPGRADE_ADMISSION_OPENS_AFTER_FINAL_BARRIER")
    assert ready, "Recovery and role composition must finish while admission is closed."


@pytest.mark.cer_assertion('S206_STARTUP_ADDITIVE_TRANSACTION_FOLLOWS_VERIFIED_EXCLUSIVE_OWNER_BOUNDARY', 'S206_STARTUP_ADDITIVE_TRANSACTION_FOLLOWS_VERIFIED_EXCLUSIVE_OWNER_DECISION')
def test_startup_additive_transaction_follows_verified_exclusive_owner(s31_local_binding_evidence):
    import json

    legacy, prior = s31_local_binding_evidence
    root = Path(__file__).resolve().parents[2]
    scheduler = json.loads(s31_native_reference(root, "ownerSummary"))
    events = [json.loads(line)["event"] for line in s31_native_reference(root, "ownerEvents").splitlines() if line]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    assert scheduler["lockCompetitionVerified"] and scheduler["initialCleanShutdownVerified"]
    assert scheduler["postRecoveryDatabase"]["scheduler_clean_shutdown"] == 1
    assert events.index("first-lock-observed") < events.index("first-database-observed")
    assert program.index("RetainSchedulerOwnership(options.AcquireSchedulerOwnership())") < program.index(
        "await SqliteMetadataSchema.InitializeSingleNodeTestAsync(")
    assert legacy["nodeAgreement"] and legacy["rollbackObserved"] and legacy["originalPreserved"]
    assert legacy["incompleteRegistration"] and prior["registeredAclRetained"]

@pytest.mark.cer_assertion(
    "S206_SINGLETON_NODE_BINDING_DIAGNOSTIC_IS_ADMIN_ONLY_BOUNDARY",
    "S206_SINGLETON_NODE_BINDING_DIAGNOSTIC_IS_ADMIN_ONLY_DECISION",
)
def test_singleton_node_binding_diagnostic_is_admin_only():
    """ADR-0061 AD16: read the persisted singleton through normal administrator controls."""
    import os
    import subprocess
    from tempfile import mkdtemp
    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    method = "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S31AdminBindingDiagnostic"
    observations = []
    for label in ("instance-a", "instance-b"):
        scratch = Path(mkdtemp(prefix="s31-administration-", dir=root / "logs/s206-unified-recovery-01/s31-current-observations"))
        results = scratch / "results"
        results.mkdir(parents=True)
        call = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
             "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S31AdminBindingDiagnostic",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch), "S206_S31_INSTANCE": label},
        )
        observations.append(read_observations(call, results, method, "S206_S31_ADMIN_DIAGNOSTIC:"))
    assert len({item["candidateHash"] for item in observations}) == 1
    digest = observations[0]["candidateHash"]
    assert {item["instanceLabel"] for item in observations} == {"instance-a", "instance-b"}
    assert all(item["candidateHash"] == digest and item["entryOnly"] and item["bindingPreserved"]
               for item in observations)
    assert all((item["administrativeControl"], item["normalControl"]) == (200, 403) for item in observations)
    assert observations[0]["binding"] == observations[1]["binding"] == {
        "Count": 1, "Node": "s31-bound-diagnostic-node", "Version": 1, "Scope": "single_node_test",
    }
    assert {item["physicalNodeId"] for item in observations} == {observations[0]["binding"]["Node"]}
    diagnostic_available = all(
        item["adminDiagnostic"] == 200 and item["adminTupleMatches"] and item["adminDiagnosticNoStore"]
        and item["normalDiagnostic"] == 403 and not item["normalHasBindingFields"]
        for item in observations
    )
    if not diagnostic_available:
        print("FAILURE_ID:S206_SINGLETON_NODE_BINDING_DIAGNOSTIC_IS_ADMIN_ONLY")
    assert diagnostic_available, "Only a normal administrator may read the persisted binding tuple."


@pytest.mark.cer_assertion(
    "S206_SAME_HOST_NORMAL_EXISTING_PROJECT_AND_RUNNER_BEHAVIOR_REMAIN_USABLE_BOUNDARY",
    "S206_SAME_HOST_NORMAL_EXISTING_PROJECT_AND_RUNNER_BEHAVIOR_REMAIN_USABLE_DECISION",
)
def test_same_host_normal_existing_project_and_runner_behavior_remain_usable():
    from hashlib import sha256
    import json

    root = Path(__file__).resolve().parents[2]
    evidence = root / "logs/q7r11/runner-recertification-a434/r2/chatgptpc-originals/S15/s15-runner-continuity-a43427abd337/fixture"
    binding = json.loads((root / "logs/q7r11/rebind-r3-inputs/s15-intake.json").read_bytes())
    expected = {
        "seed.json", "initialization.json", "before.json", "maintained.json", "reopen.json",
        "runner-before.json", "runner-after.json", "result.json", "verified-cleanup.v1.json",
        "owned-registration.json", "cleanup.json",
    }
    assert set(binding["files"]) == expected
    records = {}
    for name in sorted(expected):
        data = (evidence / name).read_bytes()
        assert sha256(data).hexdigest() == binding["files"][name], name
        records[name] = json.loads(data)
    candidate = binding["candidateAssemblySha256"]
    seed = records["seed.json"]
    before = records["before.json"]
    maintained = records["maintained.json"]
    reopened = records["reopen.json"]
    first_run = records["runner-before.json"]
    last_run = records["runner-after.json"]
    result = records["result.json"]
    cleanup = records["verified-cleanup.v1.json"]

    assert result["native"] and result["registered"] and result["passed"]
    assert result["scope"] == "same-host single_node_test" and cleanup["machine"] == "CHATGPT"
    assert result["candidate"] == cleanup["assemblySha256"] == candidate
    assert result["dispatchAttempts"] == result["verifiedRunnerRuns"] == 2 and result["serviceLaunches"] == 0
    assert cleanup["runnerExitCodes"] == [0, 0] and all(cleanup[key] is True for key in (
        "capturedAccountAbsent", "capturedCredentialAbsent", "workspaceRegistrationRemoved",
        "capturedProfileAbsent", "capturedProfileFolderAbsent",
    ))
    assert seed["BoundNode"] is None and seed["NullOwners"]
    assert records["initialization.json"] == before == maintained
    assert before["Identity"] == seed["Identity"] == reopened["Identity"]
    assert before["BoundNode"] == reopened["BoundNode"] == "s15-owned-node"
    assert before["Projections"] == reopened["Projections"] == 1
    assert before["NullOwners"] is False and reopened["NullOwners"] is False
    assert before["Pid"] != reopened["Pid"]
    assert first_run == last_run and first_run["ExitCode"] == 0
    assert first_run["ExpectedMarker"] and first_run["ExpectedSid"]
    original = records["owned-registration.json"]
    assert first_run["Sid"] == original["sid"] and first_run["Project"] == original["project"]
    assert cleanup["originalRegistrationSha256"] == binding["files"]["owned-registration.json"]
    retired = records["cleanup.json"]
    assert retired["runnerWorkSettled"] and retired["registrationCleanupVerified"] and retired["fixtureDatabaseRetained"]
    assert all(first_run[field] == before["Identity"][field] for field in ("Account", "Project", "Workspace"))

@pytest.fixture(scope="module")
def s67_owned_restore():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s67-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S67OwnedSnapshotRestorePreservesAuthority"
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(run, results, method, "S206_S67_OWNED_RESTORE:")


def s67_original(name):
    from hashlib import sha256
    import json
    import xml.etree.ElementTree as ET

    root = Path(__file__).resolve().parents[2]
    near = root / "logs/s2-06-remaining-20261205-05/S67/related-originals.v1.json"
    ref = json.loads(near.read_bytes())[name]
    path = (root / ref["path"]).resolve()
    if not path.is_relative_to(root / "logs"):
        raise RuntimeError("S67 original is not in the retained evidence root")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != ref["sha256"]:
        raise RuntimeError(f"S67 original bytes differ for {name}")
    if path.suffix == ".trx":
        tree = ET.fromstring(raw)
        result = tree.find(".//{*}UnitTestResult")
        if result is None or result.attrib["outcome"] != "Passed" or result.attrib["testName"] != ref["method"]:
            raise RuntimeError(f"S67 original identity differs for {name}")
        text = "".join(node.text or "" for node in result.findall(".//{*}StdOut"))
    else:
        text = raw.decode("utf-8-sig")
    rows = [line[len(ref["prefix"]):] for line in text.splitlines() if line.startswith(ref["prefix"])]
    if len(rows) != 1:
        raise RuntimeError(f"S67 original observation missing for {name}")
    return json.loads(rows[0])


@pytest.mark.cer_assertion(
    "S206_NODE_CHECKS_LEAVE_ALL_EXISTING_RECOVERY_OWNERSHIP_CHECKS_ACTIVE_BOUNDARY",
    "S206_NODE_CHECKS_LEAVE_ALL_EXISTING_RECOVERY_OWNERSHIP_CHECKS_ACTIVE_DECISION",
)
def test_node_checks_leave_all_existing_recovery_ownership_checks_active(s67_owned_restore):
    restart = s67_original("restart")
    lease = s67_original("fence")
    route = s67_owned_restore.get("routeRecovery")
    if not route:
        raise RuntimeError("S67 requires a separate current route-recovery decision before effect")
    ok = (
        restart["missingLease"] == "current-lease" and restart["currentOwner"] == "eligible"
        and restart["heldCount"] == 0 and restart["heldUnchanged"]
        and lease["existingLockPreserved"] and lease["firstLease"]["Fence"] < lease["secondLease"]["Fence"]
        and s67_owned_restore["authorityUnchanged"] and s67_owned_restore["currentWorkspaceUnchanged"]
        and route["eligibleControl"] is True and route["missingEvidenceDenied"] is True
        and route["deniedEffects"] == 0
    )
    if not ok:
        print("FAILURE_ID:S206_NODE_CHECKS_LEAVE_ALL_EXISTING_RECOVERY_OWNERSHIP_CHECKS_ACTIVE")
    assert ok


@pytest.mark.cer_assertion(
    "S206_COVERING_SNAPSHOT_RESTORE_CHANGES_ONLY_PROJECT_CONTENT_BOUNDARY",
    "S206_COVERING_SNAPSHOT_RESTORE_CHANGES_ONLY_PROJECT_CONTENT_DECISION",
)
def test_covering_snapshot_restore_changes_only_project_content(s67_owned_restore):
    """ADR-0061 AD21: compare the actual active restored generation with its protected predecessor."""
    row = s67_owned_restore
    rejected = s67_original("restore")
    cleanup = s67_original("cleanup")
    ok = (
        row["Status"] == "succeeded" and row["newGeneration"] and row["ordinarySnapshotProduced"]
        and row["snapshotMatchesRestored"] and row["beforeDifferent"]
        and row["restoredFiles"] == ["owned-content.txt"] and row["markerSame"]
        and row["currentWorkspaceUnchanged"] and row["authorityUnchanged"]
        and row["historyUnchanged"] and row["newDescriptorSame"] and row["fixtureLockReleased"]
        and row["processCalls"] == 0
        and rejected["failedPointerUnchanged"] and rejected["failedQuarantined"] and rejected["noFailedPublication"]
        and cleanup["status"] != "succeeded" and cleanup["retainedResource"]
        and cleanup["retainedProject"] and cleanup["retainedQueue"]
    )
    if not ok:
        print("FAILURE_ID:S206_COVERING_SNAPSHOT_RESTORE_CHANGES_ONLY_PROJECT_CONTENT")
    assert ok, row


@pytest.mark.cer_assertion(
    "S206_OWNERSHIP_INTEGRATION_PRESERVES_STORAGE_AND_EXECUTION_SAFEGUARDS_BOUNDARY",
    "S206_OWNERSHIP_INTEGRATION_PRESERVES_STORAGE_AND_EXECUTION_SAFEGUARDS_DECISION",
)
def test_ownership_integration_preserves_storage_and_execution_safeguards(s67_owned_restore):
    restore = s67_original("restore")
    fence = s67_original("fence")
    row = s67_owned_restore
    quota = row.get("blockedQuota")
    if not quota:
        raise RuntimeError("S67 requires an independent current quota-refusal observation without generation publication")
    ok = (
        restore["verifiedActivation"] and restore["priorAttemptPreserved"]
        and restore["verifiedCheckpoints"] == ["staging-written", "post-verification", "history-appended"]
        and restore["failedQuarantined"] and restore["noFailedPublication"]
        and fence["existingLockPreserved"] and fence["secondLease"]["Fence"] > fence["firstLease"]["Fence"]
        and row["ordinarySnapshotProduced"] and row["quotaPolicyRetained"] and row["verifiedWorkspaceAcl"]
        and quota["refused"] and quota["generationUnchanged"]
    )
    if not ok:
        print("FAILURE_ID:S206_OWNERSHIP_INTEGRATION_PRESERVES_STORAGE_AND_EXECUTION_SAFEGUARDS")
    assert ok



@pytest.mark.cer_assertion(
    "S206_ENDPOINT_AND_DIAGNOSTIC_CHANGES_KEEP_ALL_EXISTING_IDENTITY_BINDINGS_BOUNDARY",
    "S206_ENDPOINT_AND_DIAGNOSTIC_CHANGES_KEEP_ALL_EXISTING_IDENTITY_BINDINGS_DECISION",
)
def test_endpoint_and_diagnostic_changes_keep_all_existing_identity_bindings():
    """ADR-0061 AD15: verify an owned registration and independent setting edits."""
    import hashlib
    import json
    import zipfile

    repo = Path(__file__).resolve().parents[2]
    evidence_dir = repo / "logs/s5-s44-candidate/native-setting-continuity"
    manifest = (evidence_dir / "owner-inputs.json").read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == "35a68144f0e7a926f36f14d26e9e738342018b79b197bec20c2deb1fb4bacda6"
    owner_inputs = json.loads(manifest)
    for name, digest in owner_inputs.items():
        assert hashlib.sha256((repo / name).read_bytes()).hexdigest() == digest, name
    raw = (evidence_dir / "CHATGPT-result.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        "861c3852c9ce9fceac93647760d8650c05db6c890bd890004e0da3335548aa0f"
    )
    result = json.loads(raw)
    package = evidence_dir / "s5-native-continuity-d4e679c0e2e2.zip"
    assert hashlib.sha256(package.read_bytes()).hexdigest() == (
        "832ba644fd008b9cd3ca683f7c99aec13984d6b7b20d4cbe2bcc189cd3e8dddc"
    )
    with zipfile.ZipFile(package) as archive:
        product = archive.read("app/PhaseA.Platform.dll")
        harness = archive.read("app/PhaseA.Platform.Tests.dll")
    assert hashlib.sha256(harness).hexdigest() == (
        "08cd0a6dc000a70d6dd23496e6c28bfe7f498623d407192c96bed25ef679bfc0"
    )
    assert hashlib.sha256(product).hexdigest() == result["candidate"]
    assert result["result"] == "passed"
    assert result["native"] is True and result["machine"] == "CHATGPT"
    assert result["fixtureDatabaseUnchanged"] is True and result["cleanupVerified"] is True
    assert result["nativeRegistrations"] == 1
    assert result["runnerLaunches"] == result["serviceLaunches"] == 0
    assert result["formalQ7"] is False

    original = {
        "login": "https://login.example.invalid/start",
        "workbench": "https://workbench.example.invalid/projects",
        "content": "https://content.example.invalid/",
        "AppBindUrl": "http://127.0.0.1:18080",
        "InstanceId": "original",
    }
    edits = (
        ("baseline", None, {}),
        ("login-endpoint", "PHASEA_LOGIN_ENDPOINT", {"login": "https://next-login.example.invalid/start"}),
        ("workbench-endpoint", "PHASEA_WORKBENCH_ENDPOINT", {"workbench": "https://next-workbench.example.invalid/projects"}),
        ("content-origin", "PHASEA_ACTIVE_CONTENT_ORIGIN", {"content": "https://next-content.example.invalid/"}),
        ("port", "APP_BIND_URL", {"AppBindUrl": "http://127.0.0.1:18081"}),
        ("instance", "PHASEA_INSTANCE_ID", {"InstanceId": "next"}),
    )
    for row, (label, field, changed) in zip(result["observations"], edits, strict=True):
        assert (row["label"], row["field"]) == (label, field)
        assert {name: row[name] for name in original} == original | changed
        assert row["bindingVersion"] == 1
        assert row["stable"] is True and row["registrationVerified"] is True


@pytest.mark.cer_assertion(
    "S206_NEW_HOME_BINDING_COMES_ONLY_FROM_SINGLE_CONFIGURED_TEST_NODE_BOUNDARY",
    "S206_NEW_HOME_BINDING_COMES_ONLY_FROM_SINGLE_CONFIGURED_TEST_NODE_DECISION",
)
def test_new_home_binding_comes_only_from_single_configured_test_node():
    """ADR-0061 AD16/22: preserve the configured home across the central admission path."""
    from test_node_configuration_cer import _read_frozen_s5_configuration

    import re

    root = Path(__file__).resolve().parents[2]
    observation = _read_frozen_s5_configuration(
        "admission-controls.json", "b4dac3a08950044da81abb186782931616aaf936e061ee986715576b748ae3ed",
    )
    assert observation["candidate"] == "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert observation["runtimeStarts"] == 0

    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    store = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8-sig")
    request = (root / "PhaseA.Platform/Data/AdminCreateUserRequest.cs").read_text(encoding="utf-8-sig")
    _, route, rest = program.partition('app.MapPost("/api/admin/users",')
    handler, boundary, _ = rest.partition("\napp.Map")
    assert route and boundary, "The normal central account entry is required"
    caller_fields = set(re.findall(r"\brequest\.(\w+)", handler))
    request_fields = set(re.findall(r"\b(\w+)\s*(?:=\s*null\s*)?(?=[,)])", request))
    allowed_fields = {"Username", "ProjectLimit", "ValidDays", "SpendLimitCny"}

    _, resolver, body = store.partition("private async Task<string?> ResolveNewAccountHomeAsync")
    assert resolver, "No home resolver found in the central owner"
    home_resolver, next_method, _ = body.partition("\n    public ")
    assert next_method
    protected_binding = (
        "ResolveNewAccountHomeAsync(connection, transaction, cancellationToken)" in store
        and "FROM node_binding WHERE singleton_key = 1" in home_resolver
        and "StringComparer.Ordinal.Equals(bound, _options.NodeId)" in home_resolver
        and "if (!_options.EntryRoleEnabled)" in home_resolver
        and "if (_options.AcceptNewAccounts != true)" in home_resolver
        and "return bound;" in home_resolver
    )
    opened, closed = (observation[key] for key in ("open", "closed"))
    admits_only_the_bound_home = (
        opened["newAccountAccepted"] and opened["newHome"] == "s5-local-node"
        and opened["rejection"] is None and not closed["newAccountAccepted"]
        and closed["newHome"] is None and closed["rejection"] == "account_admission_closed"
        and all(row["enabledPriorOwnerPreserved"] for row in (opened, closed))
    )
    okay = (
        "store.CreateUserAccountAsync(" in handler
        and request_fields == caller_fields == allowed_fields
        and protected_binding and admits_only_the_bound_home
    )
    if not okay:
        print("FAILURE_ID:S206_NEW_HOME_BINDING_COMES_ONLY_FROM_SINGLE_CONFIGURED_TEST_NODE")
    assert okay


def test_workspace_logical_id_is_independent_of_placement():
    """ADR-0061 AD-5: read the logical workspace key across local placement and lease changes."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    owned = Path(mkdtemp(prefix="s92-placement-", dir=root / "logs"))
    results = owned / "results"
    results.mkdir()
    method = (
        "PhaseA.Platform.Tests.PhaseB.S92LocalWorkspaceEvidenceTests."
        "LogicalWorkspaceIdentitySurvivesOwnedPlacementAndRunnerChanges"
    )
    completed = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter", "FullyQualifiedName=" + method, "--logger", "trx",
            "--results-directory", str(results),
        ],
        cwd=root,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(owned)},
    )
    rows = read_observations(completed, results, method, "S206_S92_LOGICAL_WORKSPACE:")
    observed = {row["variant"]: row for row in rows}
    assert len(rows) == 3 and observed.keys() == {"baseline", "path", "node"}
    baseline, moved, other = (observed[key] for key in ("baseline", "path", "node"))
    assert moved["physicalPath"] != baseline["physicalPath"] == other["physicalPath"]
    assert moved["node"] == baseline["node"] != other["node"]
    assert {row["project"] for row in rows} == {"s92-placement-project"}
    assert {row["workspace"] for row in rows} == {"s92-logical-workspace"}
    assert {row["runnerLeaseCount"] for row in rows} == {2}


@pytest.mark.cer_assertion(
    "S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION_BOUNDARY",
    "S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION_DECISION",
)
def test_current_complete_owner_is_rechecked_before_activation(tmp_path):
    """ADR-0061 AD19/20: Run the existing S29 verification for this acceptance."""
    from test_node_authority import test_current_complete_owner_is_rechecked_before_activation as verify

    verify(tmp_path)


from test_s71_current_recovery_planned import activation, closed_production


@pytest.mark.cer_assertion('S206_PROTECTED_ACTIVATE_COMMITS_GENERATION_AND_RUN_TOGETHER_BOUNDARY', 'S206_PROTECTED_ACTIVATE_COMMITS_GENERATION_AND_RUN_TOGETHER_DECISION')
def test_protected_activate_commits_generation_and_run_together(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_activation_rechecks_current_authority_inside_the_write_transaction as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_EXISTING_DELETION_RECOVERY_USES_VALID_COVERING_SNAPSHOT_AND_BOUND_EVIDENCE_BOUNDARY', 'S206_EXISTING_DELETION_RECOVERY_USES_VALID_COVERING_SNAPSHOT_AND_BOUND_EVIDENCE_DECISION')
def test_existing_deletion_recovery_uses_valid_covering_snapshot_and_bound_evidence(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_deleted_owned_file_requires_a_valid_covering_snapshot as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_OWNED_PROJECT_RELATION_PRESERVES_HISTORICAL_ARTIFACT_FORMAT_BOUNDARY', 'S206_OWNED_PROJECT_RELATION_PRESERVES_HISTORICAL_ARTIFACT_FORMAT_DECISION')
def test_owned_project_relation_preserves_historical_artifact_format(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_owned_historical_content_keeps_identity_and_format as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_LOCKED_RECHECK_USES_CURRENT_GENERATION_AND_OWNER_BOUNDARY', 'S206_LOCKED_RECHECK_USES_CURRENT_GENERATION_AND_OWNER_DECISION')
def test_locked_recheck_uses_current_generation_and_owner(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_current_generation_and_owner_are_rechecked_under_the_lock as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_ACTIVATION_RECHECKS_ROLE_AND_OWNER_AFTER_STAGING_BOUNDARY', 'S206_ACTIVATION_RECHECKS_ROLE_AND_OWNER_AFTER_STAGING_DECISION')
def test_activation_rechecks_role_and_owner_after_staging(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_activation_rechecks_current_authority_inside_the_write_transaction as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_CURRENT_OWNER_IS_RESOLVED_FROM_PROJECT_WITHOUT_REKEYING_ARTIFACTS_BOUNDARY', 'S206_CURRENT_OWNER_IS_RESOLVED_FROM_PROJECT_WITHOUT_REKEYING_ARTIFACTS_DECISION')
def test_current_owner_is_resolved_from_project_without_rekeying_artifacts(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_owned_historical_content_keeps_identity_and_format as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_RESTORE_PRESERVES_PROTECTED_IDENTITY_AND_DB_HISTORY_BOUNDARY', 'S206_RESTORE_PRESERVES_PROTECTED_IDENTITY_AND_DB_HISTORY_DECISION')
def test_restore_preserves_protected_identity_and_db_history(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_owned_snapshot_restore_preserves_its_authority_and_history as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_SNAPSHOT_RESTORE_RETAINS_ITS_ORIGINAL_OWNING_AUTHORITY_BOUNDARY', 'S206_SNAPSHOT_RESTORE_RETAINS_ITS_ORIGINAL_OWNING_AUTHORITY_DECISION')
def test_snapshot_restore_retains_its_original_owning_authority(tmp_path):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_owned_snapshot_restore_preserves_its_authority_and_history as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion('S206_RECOVERY_RECONCILES_ACTUAL_DURABLE_INTENT_AND_OUTCOME_BOUNDARY', 'S206_RECOVERY_RECONCILES_ACTUAL_DURABLE_INTENT_AND_OUTCOME_DECISION')
def test_recovery_reconciles_actual_durable_intent_and_outcome():
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s58_retained_recovery_planned import test_restore_reopen_reconciles_actual_durable_intent_and_outcome as verify_current

    verify_current()


@pytest.mark.cer_assertion('S206_RECOVERY_ADMISSION_CHECKS_CURRENT_ROLE_HOME_AND_ACTUAL_NODE_BOUNDARY', 'S206_RECOVERY_ADMISSION_CHECKS_CURRENT_ROLE_HOME_AND_ACTUAL_NODE_DECISION')
def test_recovery_admission_checks_current_role_home_and_actual_node(tmp_path_factory, closed_production):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_recovery_admission_checks_current_role_home_and_actual_node as verify_current

    verify_current(tmp_path_factory, closed_production)


@pytest.mark.cer_assertion('S206_RECOVERY_PRESERVES_LIVE_PUBLICATION_AND_LOCAL_OWNER_BOUNDARY', 'S206_RECOVERY_PRESERVES_LIVE_PUBLICATION_AND_LOCAL_OWNER_DECISION')
def test_recovery_preserves_live_publication_and_local_owner(tmp_path_factory):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_recovery_preserves_live_publication_and_local_owner as verify_current

    verify_current(tmp_path_factory)


@pytest.mark.cer_assertion('S206_RUN_PACKAGE_SNAPSHOT_RETAIN_EXISTING_PROJECT_WORKSPACE_MANIFEST_BINDING_BOUNDARY', 'S206_RUN_PACKAGE_SNAPSHOT_RETAIN_EXISTING_PROJECT_WORKSPACE_MANIFEST_BINDING_DECISION')
def test_run_package_snapshot_retain_existing_project_workspace_manifest_binding(tmp_path_factory):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_run_package_snapshot_retain_existing_project_workspace_manifest_binding as verify_current

    verify_current(tmp_path_factory)


@pytest.mark.cer_assertion('S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_STAGING_BOUNDARY', 'S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_STAGING_DECISION')
def test_current_physical_guard_precedes_each_recovery_staging(closed_production):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_current_physical_guard_precedes_each_recovery_staging as verify_current

    verify_current(closed_production)


@pytest.mark.cer_assertion('S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_ACTIVATION_BOUNDARY', 'S206_CURRENT_PHYSICAL_GUARD_PRECEDES_EACH_RECOVERY_ACTIVATION_DECISION')
def test_current_physical_guard_precedes_each_recovery_activation(activation, closed_production):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_current_physical_guard_precedes_each_recovery_activation as verify_current

    verify_current(activation, closed_production)


@pytest.mark.cer_assertion('S206_ACTIVATION_TRANSACTION_PRESERVES_SOLE_CURRENT_PUBLISHER_BOUNDARY', 'S206_ACTIVATION_TRANSACTION_PRESERVES_SOLE_CURRENT_PUBLISHER_DECISION')
def test_activation_transaction_preserves_sole_current_publisher(tmp_path_factory, activation):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_activation_transaction_preserves_sole_current_publisher as verify_current

    verify_current(tmp_path_factory, activation)


@pytest.mark.cer_assertion('S206_RESTORE_KEEPS_EACH_ATOMIC_ACTIVATION_SAFEGUARD_BOUNDARY', 'S206_RESTORE_KEEPS_EACH_ATOMIC_ACTIVATION_SAFEGUARD_DECISION')
def test_restore_keeps_each_atomic_activation_safeguard(tmp_path_factory, activation):
    """ADR-0061: verify the retained original observations for this acceptance."""
    from test_s71_current_recovery_planned import test_restore_keeps_each_atomic_activation_safeguard as verify_current

    verify_current(tmp_path_factory, activation)



@pytest.mark.cer_assertion(
    "S206_RESTORE_REOPENS_CURRENT_RECOVERY_SOURCES_BOUNDARY",
    "S206_RESTORE_REOPENS_CURRENT_RECOVERY_SOURCES_DECISION",
)
def test_restore_reopens_current_recovery_sources(tmp_path_factory):
    """ADR-0061: verify the retained current recovery source observations."""
    from test_s10_current_recovery_planned import test_restore_reopens_current_recovery_sources as verify_current

    verify_current(tmp_path_factory)
