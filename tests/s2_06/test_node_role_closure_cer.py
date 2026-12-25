"""ADR-0061: verify the six S77 contracts against the retained native witnesses."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[2]
INPUTS = ROOT / "logs/q7r11/rebind-r3-inputs/native-inputs.v1.json"
LOCK = PureWindowsPath(r"C:\ProgramData\JiMuYun\PhaseA\node-owner\scheduler.lock")


@lru_cache(maxsize=1)
def native_inputs():
    index = json.loads(INPUTS.read_bytes())
    assert index["schema"] == "s206.s77-native-witness-inputs.v1" and index["slice_id"] == "S77"

    def read(ref):
        path = (ROOT / ref["path"]).resolve()
        assert path.is_relative_to(ROOT)
        content = path.read_bytes()
        assert "sha256:" + sha256(content).hexdigest() == ref["sha256"], ref["path"]
        return content

    read(index["plan"])
    for path, digest in index["source_owners"].items():
        read({"path": path, "sha256": digest})
    raw = {kind: read(ref) for kind, ref in index["files"].items()}
    manifest = json.loads(raw["package_manifest"])
    assert index["native_candidate"] == manifest["candidate"]
    assert index["assembly_sha256"] == manifest["assembly_sha256"] == sha256(raw["binary"]).hexdigest()
    assert manifest["zip_sha256"] == sha256(raw["release_archive"]).hexdigest()

    with ZipFile(ROOT / index["files"]["laptop_archive"]["path"]) as archive:
        checksums = dict(
            (name, digest) for digest, name in
            (line.split(None, 1) for line in archive.read("SHA256SUMS.txt").decode("utf-8-sig").splitlines())
        )
        originals = {name: archive.read(name) for name in checksums}
        assert all(sha256(data).hexdigest() == checksums[name] for name, data in originals.items())
        launch = archive.read("run-once.ps1").decode("utf-8-sig")
    reviewed = json.loads(raw["laptop_intake"])
    assert reviewed["archive_sha256"] == sha256(raw["laptop_archive"]).hexdigest()
    assert reviewed["hashed_originals"] == checksums
    events = [json.loads(row) for row in originals["events.jsonl"].splitlines()]
    return index, raw, originals, events, launch


def event(events, name, **matches):
    rows = [row for row in events if row["event"] == name and
            all(row["details"].get(key) == value for key, value in matches.items())]
    assert len(rows) == 1, (name, matches, len(rows))
    return rows[0]


def check_windows_startup():
    index, raw, originals, events, launch = native_inputs()
    source = json.loads(originals["summary.json"])
    device = event(events, "device")["details"]
    assert device["machine"] == source["machine"]
    assert "Windows" in device["os"]["Caption"] and device["os"]["BuildNumber"]
    assert event(events, "app-extracted")["details"]["sha256"] == index["assembly_sha256"]
    assert source["candidate"] == index["scheduler_candidate"]
    assert "PHASEA_NODE_TOPOLOGY = 'single_service'" in launch
    first, second = event(events, "instance-plans")["details"]
    assert first["node"] != second["node"] and first["db"] != second["db"]
    assert first["port"] != second["port"]
    owner = event(events, "first-lock-observed")
    assert PureWindowsPath(owner["details"]["path"]) == LOCK
    first_start = event(events, "process-start", label="first")
    second_start = event(events, "process-start", label="second")
    second_exit = event(events, "process-exit", label="second")
    owner_exit = event(events, "process-exit", label="first")
    before = event(events, "health-response", label="first-before-second")
    after = event(events, "health-response", label="first-after-second")
    ordered = (first_start, owner, before, second_start, second_exit, after, owner_exit)
    assert [row["utc"] for row in ordered] == sorted(row["utc"] for row in ordered)
    assert owner["details"]["pid"] == first_start["details"]["pid"]
    for sample in (before["details"], after["details"]):
        assert sample["status"] == 200 and sample["lockPresent"]
        assert sample["pid"] == first_start["details"]["pid"]
        assert {listener["OwningProcess"] for listener in sample["listeners"]} == {sample["pid"]}
    assert second_start["details"]["pid"] == second_exit["details"]["pid"]
    assert second_exit["details"]["code"] != 0
    rejection = originals["second.stderr.log"].decode()
    assert str(LOCK) in rejection and "being used by another process" in rejection
    assert "OpenSchedulerOwnershipHandle" in rejection and "AcquireSchedulerOwnership" in rejection
    assert not originals["second.stdout.log"].strip()
    db = event(events, "second-database-post-exit")["details"]
    assert not db["databaseExists"] and not db["parentExists"]
    assert PureWindowsPath(db["path"]) == PureWindowsPath(second["db"])
    assert source["allCapturedProcessesExited"] and not source["cleanupErrors"] and not source["sharedSurvivors"]
    return events, originals


def check_windows_owned_work():
    index, raw, originals, events, launch = native_inputs()
    probe = json.loads(raw["worker"])
    assert probe["candidate"] == index["native_candidate"]
    assert probe["assembly_sha256"] == index["assembly_sha256"]
    assert probe["runtime"].startswith("Windows") and probe["machine"] and probe["all_owned_pids_absent"]
    assert probe["observations"] == json.loads(raw["worker_original"])
    for row in probe["observations"].values():
        assert row["OwnerPid"] > 0 and row["WorkerPid"] > 0 and row["OwnerPid"] != row["WorkerPid"]
        assert row["Member"] and row["WorkerWasLive"] and row["LockHeldWhileWorkerLive"]
        assert not row["TrackerConfirmedWhileChildLive"] and not row["JobLookedEmptyWhileChildLive"]
        assert row["WorkerStopped"] and row["LockReacquired"]
    assert probe["observations"]["graceful"]["ObservedOwnerExit"] == 0
    assert probe["observations"]["graceful"]["Completion"] == {
        "WorkerExit": 0, "TrackerConfirmed": True, "NativeJobEmpty": True,
    }
    assert probe["observations"]["interrupted"]["ObservedOwnerExit"] != 0
    return index, originals, events


def check_windows_runner():
    index, raw, _, _, _ = native_inputs()
    run = json.loads(raw["runner"])
    assert run["candidate"] == index["native_candidate"]
    assert run["assembly_sha256"] == index["assembly_sha256"]
    assert run["environment"].startswith("Windows") and run["machine"]
    results = ET.fromstring(raw["runner_trx"]).findall(".//{*}UnitTestResult")
    assert len(results) == 1
    case = results[0].attrib
    assert case["testName"] == run["test"] and case["outcome"] == "Passed"
    assert "ConfiguredBatchEntryExecutesAndForwardsArgumentsAndInput" in case["testName"]
    assert case["computerName"].casefold() == run["machine"].casefold()
    clean = json.loads(raw["runner_cleanup"])
    assert clean["testExit"] == 0 and clean["capturedAccountAbsent"]
    assert clean["exactCredentialWindowsResult"] == 1168 and clean["capturedProfileAbsent"]
    return run, raw


def check_windows_acl():
    runner, raw = check_windows_runner()
    assert "sha256:" + sha256(raw["runner_acl"]).hexdigest() == runner["raw_acl"]["sha256"]
    acl = json.loads(raw["runner_acl"])
    sid = acl["fixtureSid"]
    assert sid.startswith("S-1-5-21-") and acl["capturedAt"]
    assert acl["rootCanonical"] and acl["markerProtected"] and acl["accountProtected"]
    assert acl["observedRunnerAllowRules"] > 0 and sid in acl["repositorySddl"]
    assert sid not in acl["accountRootSddl"] and sid not in acl["markerSddl"]


@pytest.mark.cer_assertion(
    "S206_WINDOWS_CLAIMS_BIND_ALL_ACTUAL_NATIVE_PROOF_CATEGORIES_BOUNDARY",
    "S206_WINDOWS_CLAIMS_BIND_ALL_ACTUAL_NATIVE_PROOF_CATEGORIES_DECISION",
)
def test_windows_claims_bind_all_actual_native_proof_categories():
    check_windows_startup()
    check_windows_acl()
    index, originals, events = check_windows_owned_work()
    flags = {
        "pre-restart-database.json": 1, "before-abnormal-exit-database.json": 0,
        "after-abnormal-exit-database.json": 0, "after-recovery-shutdown-database.json": 1,
    }
    for name, expected in flags.items():
        db = json.loads(originals[name])
        assert db["databaseUriMode"] == "ro"
        assert db["runs"] == db["runner_locks"] == 0 and db["scheduler_clean_shutdown"] == expected
    assert event(events, "health-response", label="idle-recovery")["details"]["status"] == 200
    assert index["scopes"]["active_runner_application_crash_recovery"] == "unverified"


@pytest.mark.cer_assertion(
    "S206_WINDOWS_RUNNER_CLAIMS_BIND_ACTUAL_ENVIRONMENT_RESULT_BOUNDARY",
    "S206_WINDOWS_RUNNER_CLAIMS_BIND_ACTUAL_ENVIRONMENT_RESULT_DECISION",
)
def test_windows_runner_claims_bind_actual_environment_result():
    check_windows_runner()


@pytest.mark.cer_assertion(
    "S206_OWNER_LIFETIME_PERSISTS_UNTIL_ACTUAL_OWNED_COMPLETION_BOUNDARY",
    "S206_OWNER_LIFETIME_PERSISTS_UNTIL_ACTUAL_OWNED_COMPLETION_DECISION",
)
def test_owner_lifetime_persists_until_actual_owned_completion():
    _, _, events = check_windows_owned_work()
    initial = event(events, "first-lock-observed")
    last_exit = event(events, "all-captured-processes-exited")
    after = event(events, "lock-after-process-exit")
    assert last_exit["details"]["confirmed"]
    assert initial["utc"] < last_exit["utc"] <= after["utc"]
    assert initial["details"]["ticks"] == after["details"]["ticks"]
    assert PureWindowsPath(after["details"]["path"]) == LOCK
    assert event(events, "node-owner-acl-before-start")["details"]["protected"]


@pytest.mark.cer_assertion(
    "S206_ONE_PHYSICAL_SCHEDULER_REQUIRES_NATIVE_EXCLUSIVITY_WITNESS_BOUNDARY",
    "S206_ONE_PHYSICAL_SCHEDULER_REQUIRES_NATIVE_EXCLUSIVITY_WITNESS_DECISION",
)
def test_one_physical_scheduler_requires_native_exclusivity_witness():
    check_windows_startup()


@pytest.mark.cer_assertion(
    "S206_RUNNER_ACL_CLAIM_NAMES_ACTUAL_WINDOWS_CANDIDATE_AND_RAW_OBSERVATION_BOUNDARY",
    "S206_RUNNER_ACL_CLAIM_NAMES_ACTUAL_WINDOWS_CANDIDATE_AND_RAW_OBSERVATION_DECISION",
)
def test_runner_acl_claim_names_actual_windows_candidate_and_raw_observation():
    check_windows_acl()


@pytest.mark.cer_assertion(
    "S206_NATIVE_SECOND_SERVICE_ADMISSION_REFUSAL_IS_BEFORE_CONSUMER_CONSTRUCTION_BOUNDARY",
    "S206_NATIVE_SECOND_SERVICE_ADMISSION_REFUSAL_IS_BEFORE_CONSUMER_CONSTRUCTION_DECISION",
)
def test_native_second_service_admission_refusal_is_before_consumer_construction():
    check_windows_startup()
    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    acquire = program.index("Program.RetainSchedulerOwnership(options.AcquireSchedulerOwnership())")
    for effect in ("Directory.CreateDirectory(metadataDirectory)", "var ownedRunnerQueues",
                   "builder.Services.AddSingleton(options)", "builder.Build()"):
        assert acquire < program.index(effect)



@pytest.mark.cer_assertion(
    "S206_QUEUE_FAMILIES_KEEP_EXISTING_SAME_PROJECT_SERIALIZATION_BOUNDARY",
    "S206_QUEUE_FAMILIES_KEEP_EXISTING_SAME_PROJECT_SERIALIZATION_DECISION",
)
def test_queue_families_keep_existing_same_project_serialization():
    """ADR-0061 AD20: bind current composition to the real same-project queue behavior."""
    import os
    import re
    import subprocess
    from tempfile import TemporaryDirectory
    from trx_support import read_observations

    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.SameProjectQueueSerializationObservations"
    families = {
        "project-creation": r'AddSingleton\(new ProjectCreationRunnerQueue\(CreateOwnedRunnerQueue\(',
        "unkeyed": r'AddSingleton\(CreateOwnedRunnerQueue\(',
        "prototype-creation": r'AddKeyedSingleton\("prototype-creation", CreateOwnedRunnerQueue\(',
        "asset-generation": r'AddKeyedSingleton\("asset-generation", CreateOwnedRunnerQueue\(',
        "web-preview": r'AddKeyedSingleton\("web-preview", CreateOwnedRunnerQueue\(',
    }
    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    missing = [name for name, pattern in families.items() if not re.search(pattern, program)]
    with TemporaryDirectory(prefix="s25-queue-", dir=ROOT / "logs") as scratch:
        results = Path(scratch) / "results"
        results.mkdir()
        completed = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
             "--no-restore", "--filter",
             "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.SameProjectQueueSerializationObservations",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": scratch},
        )
        rows = read_observations(completed, results, method, "S206_S25_QUEUE_SERIALIZATION:")
    observed = {row["family"]: row for row in rows}
    assert set(observed) == set(families) and len(rows) == len(families), rows
    violations = [
        name for name, row in observed.items()
        if not row["immediateBlocked"] or row["startedBeforeRelease"] or row["maximum"] != 1
        or row["waiting"] != ["s25-second"] or row["starts"] != ["first", "second"]
        or row["outcomes"] != ["first", "second"] or not row["drained"] or not row["reacquired"]
    ]
    if missing or violations:
        print("FAILURE_ID:S206_QUEUE_FAMILIES_KEEP_EXISTING_SAME_PROJECT_SERIALIZATION")
    assert not missing, missing
    assert not violations, observed


@pytest.mark.cer_assertion(
    "S206_EVERY_NAMED_QUEUE_PRESERVES_ITS_ORDINARY_AUTHORIZED_CANCEL_SURFACE_BOUNDARY",
    "S206_EVERY_NAMED_QUEUE_PRESERVES_ITS_ORDINARY_AUTHORIZED_CANCEL_SURFACE_DECISION",
)
def test_every_named_queue_preserves_its_ordinary_authorized_cancel_surface():
    """ADR-0061 AD20: exercise real local cancellation without a service or Runner."""
    import os
    import re
    import subprocess
    from tempfile import TemporaryDirectory
    from trx_support import read_observations

    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.NamedQueueCancellationObservations"
    legacy_http_blocked = {
        "project-creation": True, "unkeyed": False, "prototype-creation": False,
        "asset-generation": True, "web-preview": True,
    }
    with TemporaryDirectory(prefix="s82-cancel-", dir=ROOT / "logs") as scratch:
        results = Path(scratch) / "results"
        results.mkdir()
        completed = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
             "--no-restore", "--filter",
             "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.NamedQueueCancellationObservations",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": scratch},
        )
        rows = read_observations(completed, results, method, "S206_S82_QUEUE_CANCELLATION:")
    expected = {(family, closed) for family in legacy_http_blocked for closed in (False, True)}
    assert {(row["family"], row["close"]) for row in rows} == expected and len(rows) == len(expected), rows
    violations = [
        row for row in rows
        if row["admissionClosed"] != row["close"] or row["waitingStarted"]
        or not row["waitingAcknowledged"] or not row["runningAcknowledged"]
        or not row["activeDuringCleanup"] or not row["drained"]
        or row["outcomes"] != ["cancelled", "cancelled"]
        or row["legacyHttpBlocked"] != legacy_http_blocked[row["family"]]
    ]
    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    cancel_route = program.partition('app.MapPost("/api/runs/{runId}/cancel",')[2].partition("\n});")[0]
    route = (
        "RunCancellationPolicy.IsCancellationBlocked(run.RunType)" in cancel_route
        and "return Results.Ok(new { runId, status = \"cancel\" });" in cancel_route
        and set(re.findall(r"(\w+)\.CancelRun\(runId\);", cancel_route))
        == {"heavyRunnerQueue", "prototypeCreationQueue", "assetRunnerQueue", "webPreviewQueue"}
        and "ownedRunnerQueues.Add(queue);" in program
        and "queue.CancelOwnedForHostShutdown();" in program
    )
    if violations or not route:
        print("FAILURE_ID:S206_EVERY_NAMED_QUEUE_PRESERVES_ITS_ORDINARY_AUTHORIZED_CANCEL_SURFACE")
    assert not violations, violations
    assert route


@pytest.fixture(scope="module")
def local_runner_fence_observation():
    import os
    import subprocess
    from tempfile import TemporaryDirectory
    from trx_support import read_observations

    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.LocalRunnerLockAndFenceObservations"
    with TemporaryDirectory(prefix="s55-lease-", dir=ROOT / "logs") as scratch:
        results = Path(scratch) / "results"
        results.mkdir()
        completed = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
             "--no-restore", "--filter",
             "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.LocalRunnerLockAndFenceObservations",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": scratch},
        )
        return read_observations(completed, results, method, "S206_S55_LOCAL_FENCE:")


@pytest.mark.cer_assertion(
    "S206_EXISTING_LEASE_AND_FENCE_REMAIN_SINGLE_NODE_BOUNDARY",
    "S206_EXISTING_LEASE_AND_FENCE_REMAIN_SINGLE_NODE_DECISION",
)
def test_existing_lease_and_fence_remain_single_node(local_runner_fence_observation):
    """ADR-0061 AD18/20: stopping preserves the authoritative local owner and fence."""
    row = local_runner_fence_observation
    valid = (
        bool(row["NodeId"]) and row["NodeScope"] == "single_node_test" and row["NodeTopology"] == "single_service"
        and row["stoppingDenied"] and row["stillHeld"]
        and row["secondLease"] is not None and row["persistedLease"] == row["secondLease"]
        and row["persistedLease"]["LeaseId"] == row["secondRun"]
    )
    if not valid:
        print("FAILURE_ID:S206_EXISTING_LEASE_AND_FENCE_REMAIN_SINGLE_NODE")
    assert valid, row


@pytest.mark.cer_assertion(
    "S206_EXISTING_LOCK_LEASE_AND_FENCING_OWNERSHIP_REMAINS_VISIBLE_BOUNDARY",
    "S206_EXISTING_LOCK_LEASE_AND_FENCING_OWNERSHIP_REMAINS_VISIBLE_DECISION",
)
def test_existing_lock_lease_and_fencing_ownership_remains_visible(local_runner_fence_observation):
    """ADR-0061 AD18/20: actual persisted arbitration and successor fence remain distinct."""
    row = local_runner_fence_observation
    prior, current = row["firstLease"], row["secondLease"]
    valid = (
        row["before"] is None and row["firstAcquired"] and row["blockedByExistingOwner"]
        and row["released"] and row["secondAcquired"]
        and prior is not None and current is not None
        and prior["LeaseId"] == row["firstRun"] and current["LeaseId"] == row["secondRun"]
        and 0 < prior["Fence"] < current["Fence"]
        and all(lease["AccountId"] == row["account"] and lease["ProjectId"] == row["projectId"]
                for lease in (prior, current))
    )
    if not valid:
        print("FAILURE_ID:S206_EXISTING_LOCK_LEASE_AND_FENCING_OWNERSHIP_REMAINS_VISIBLE")
    assert valid, row


@pytest.mark.cer_assertion(
    "S206_SHUTDOWN_CLOSES_DISPATCH_BEFORE_EXISTING_CLEANUP_CONTROLS_BOUNDARY",
    "S206_SHUTDOWN_CLOSES_DISPATCH_BEFORE_EXISTING_CLEANUP_CONTROLS_DECISION",
)
def test_shutdown_closes_dispatch_before_existing_cleanup_controls():
    """ADR-0061 AD20: cross-queue stop order and current local publication guard."""
    import os
    import re
    import subprocess
    from tempfile import TemporaryDirectory
    from trx_support import read_observations

    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.ShutdownAdmissionOrderObservations"
    families = {"project-creation", "unkeyed", "prototype-creation", "asset-generation", "web-preview"}
    with TemporaryDirectory(prefix="s37-order-", dir=ROOT / "logs") as scratch:
        results = Path(scratch) / "results"
        results.mkdir()
        completed = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
             "--no-restore", "--filter",
             "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.ShutdownAdmissionOrderObservations",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": scratch},
        )
        observed = read_observations(completed, results, method, "S206_S37_SHUTDOWN_ORDER:")
    outcomes = {row["family"]: row for row in observed["outcomes"]}
    assert set(outcomes) == families and len(observed["outcomes"]) == len(families), observed
    assert observed["positiveCount"] == len(families), observed
    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    stop = program.partition("app.Lifetime.ApplicationStopping.Register(() =>")[2].partition("\n});")[0]
    bound_stop = re.search(
        r"schedulerWork\?\.CloseAdmission\(\);\s*"
        r"foreach \(var queue in ownedRunnerQueues\)\s*\{\s*try \{ queue\.CancelOwnedForHostShutdown\(\);",
        stop,
    )
    actual_order = (
        observed["waitingAfterSeal"] == dict.fromkeys(families, 1)
        and set(observed["cancellationObserved"]) == families
        and set(observed["newAdmissionsDenied"]) == families
    )
    effects = (
        not observed["waitingStarts"] and observed["publicationClosed"]
        and observed["retainedPublications"] == ["completed.txt"]
        and observed["startupRoles"] == observed["currentRoles"] == ["entry", "production"]
        and all(row["running"] == row["waiting"] == "cancelled" for row in outcomes.values())
    )
    if not (bound_stop and actual_order and effects):
        print("FAILURE_ID:S206_SHUTDOWN_CLOSES_DISPATCH_BEFORE_EXISTING_CLEANUP_CONTROLS")
    assert bound_stop, "The real shutdown hook must seal all owned queues before any cancellation."
    assert actual_order and effects, observed


@pytest.mark.cer_assertion(
    "S206_CANCELLATION_PRESERVES_CHILD_CLEANUP_BOUNDS_AND_HONEST_FILE_STATE_BOUNDARY",
    "S206_CANCELLATION_PRESERVES_CHILD_CLEANUP_BOUNDS_AND_HONEST_FILE_STATE_DECISION",
)
def test_cancellation_preserves_child_cleanup_bounds_and_honest_file_state():
    """Observe the actual owned local cancellation, retired child and its prior edit."""
    import os
    import subprocess
    import sys
    from tempfile import mkdtemp
    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s18-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.OrdinaryHostedChildCancellationObservations"
    result = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
        env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch), "S206_S18_PYTHON": sys.executable},
    )
    row = read_observations(result, results, method, "S206_S18_CHILD_CLEANUP:")
    valid = (
        row["started"] and row["signalled"] and row["observedCancellation"] and row["childExited"]
        and row["cancellationState"] == "Cancelled" and row["status"] == "cancel" and row["exitCode"] == 499
        and row["beforeEdit"] == row["afterEdit"] == "ordinary edit finished"
        and not row["postCancelEffect"] and 0 <= row["cleanupMilliseconds"] < 10000
        and row["nativeRegistration"] is False
    )
    if not valid:
        print("FAILURE_ID:S206_CANCELLATION_PRESERVES_CHILD_CLEANUP_BOUNDS_AND_HONEST_FILE_STATE")
    assert valid, row


@pytest.fixture(scope="module")
def s96_ordinary_controls():
    import os
    import subprocess
    from tempfile import mkdtemp
    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s96-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.OwnedCancellationAndLegacyStateObservations"
    process = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(process, results, method, "S206_S96_CONTROL_STATE:")


@pytest.mark.cer_assertion(
    "S206_AUTHORIZED_STOP_SURVIVES_ROLE_SHUTDOWN_CONTROL",
    "S206_AUTHORIZED_STOP_SURVIVES_ROLE_SHUTDOWN_RESULT",
)
def test_authorized_stop_survives_role_shutdown(s96_ordinary_controls):
    row = s96_ordinary_controls
    valid = (
        set(row["denied"]) == {"running", "waiting"} and row["noEffectOnDenial"]
        and row["waitingSignalled"] and row["runningSignalled"]
        and row["waitingSignals"] == row["activeSignals"] == 1
        and row["waitingCancel"] == row["runningCancel"] == "Cancelled"
        and row["waitOutcome"] == row["activeOutcome"] == "cancelled" and row["waitingStarts"] == 0
        and row["closed"]["Current"]["RunId"] == row["activeId"]
        and len(row["closed"]["Items"]) == 1 and row["closed"]["Items"][0]["RunId"] == row["waitingId"]
        and row["newAdmissionDenied"] and row["newStarts"] == 0
    )
    if not valid:
        print("FAILURE_ID:S206_AUTHORIZED_STOP_SURVIVES_ROLE_SHUTDOWN")
    assert valid, row


@pytest.mark.cer_assertion(
    "S206_CLOSED_ADMISSION_PRESERVES_AUTHORIZED_CONTROL_AND_OWNED_CLEANUP_BOUNDARY",
    "S206_CLOSED_ADMISSION_PRESERVES_AUTHORIZED_CONTROL_AND_OWNED_CLEANUP_DECISION",
)
def test_closed_admission_preserves_authorized_control_and_owned_cleanup(s96_ordinary_controls):
    row = s96_ordinary_controls
    valid = (
        row["before"]["Running"] and row["before"]["QueuedCount"] == 1
        and row["closed"]["Running"] and row["closed"]["QueuedCount"] == 1
        and row["closed"]["Current"]["RunId"] == row["before"]["Current"]["RunId"]
        and [x["RunId"] for x in row["closed"]["Items"]] == [x["RunId"] for x in row["before"]["Items"]]
        and row["newAdmissionDenied"] and row["newStarts"] == 0
        and row["duringCleanup"]["Running"] and row["duringCleanup"]["QueuedCount"] == 0
        and row["duringCleanup"]["Current"]["RunId"] == row["activeId"]
        and row["cleanupCount"] == 1 and not row["after"]["Running"] and row["after"]["QueuedCount"] == 0
        and row["waitingStarts"] == 0 and row["noEffectOnDenial"]
    )
    if not valid:
        print("FAILURE_ID:S206_CLOSED_ADMISSION_PRESERVES_AUTHORIZED_CONTROL_AND_OWNED_CLEANUP")
    assert valid, row


@pytest.mark.cer_assertion(
    "S206_ROLE_FAILURES_USE_EXISTING_RUN_STATE_AND_CANCEL_SEMANTICS_BOUNDARY",
    "S206_ROLE_FAILURES_USE_EXISTING_RUN_STATE_AND_CANCEL_SEMANTICS_DECISION",
)
def test_role_failures_use_existing_run_state_and_cancel_semantics(s96_ordinary_controls):
    row = s96_ordinary_controls
    cancelled = (row["cancelledActive"], row["cancelledWaiting"])
    valid = (
        row["queuedStatus"] == "queued" and row["runningStatus"] == "running"
        and row["done"]["Status"] == "succeeded" and row["done"]["ExitCode"] == 0
        and {item["RunId"] for item in cancelled} == {row["activeId"], row["waitingId"]}
        and all(item["Status"] == "cancel" and item["ExitCode"] == 499 for item in cancelled)
        and row["legacyStatus"] == 499 and row["legacyValue"] == {"status": "cancel", "error": "run_cancelled"}
        and row["newAdmissionDenied"] and row["noEffectOnDenial"]
    )
    if not valid:
        print("FAILURE_ID:S206_ROLE_FAILURES_USE_EXISTING_RUN_STATE_AND_CANCEL_SEMANTICS")
    assert valid, row


@pytest.fixture(scope="module")
def s27_grants():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s27-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.OrdinaryRunnerGrantDescriptors"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    row = read_observations(completed, results, method, "S206_S27_ORDINARY_GRANTS:")
    return root, row


@pytest.mark.cer_assertion(
    "S206_TRUSTED_LOCAL_CHANNEL_ADDS_NO_NETWORK_INSTALL_OR_APPROVAL_RIGHTS_BOUNDARY",
    "S206_TRUSTED_LOCAL_CHANNEL_ADDS_NO_NETWORK_INSTALL_OR_APPROVAL_RIGHTS_DECISION",
)
def test_trusted_local_channel_adds_no_network_install_or_approval_rights(s27_grants):
    import subprocess

    root, observed = s27_grants

    def committed(path):
        return subprocess.run(
            ["git", "cat-file", "blob", "HEAD:" + path],
            cwd=root, check=True, capture_output=True,
        ).stdout

    def registrations(data):
        return data.split(b"builder.Services.AddSingleton(options);", 1)[1].split(b"var app = builder.Build();", 1)[0]

    program = "PhaseA.Platform/Program.cs"
    payload = "PhaseA.Platform/Data/HostedContextSignedPayloadV1.cs"
    scope_owners = (
        payload,
        "PhaseA.Platform/Llm/HostedContextGate.cs",
        "PhaseA.Platform/Runs/CodexHostedProcessCommandFactory.cs",
        "PhaseA.Platform/Runs/Chapter2BootstrapCommandBuilder.cs",
        "PhaseA.Platform/Runs/PrototypeWorkflowCommandBuilder.cs",
        "PhaseA.Platform/PhaseA.Platform.csproj",
        "PhaseA.Platform/packages.lock.json",
    )
    current = (root / payload).read_text(encoding="utf-8-sig")
    required_capabilities = (
        'var capabilities = new List<string> { "model_execute", "project_read" };',
        'capabilities.Add("project_write")',
        'new[] { "codex-exec" }',
        '["marketplace"] = "excluded"',
    )
    # ADR-0061: this exact host-registration alias keeps the same recovery singleton.
    baseline_registrations = registrations(committed(program))
    observed_registrations = registrations((root / program).read_bytes())
    old_recovery = b"    builder.Services.AddHostedService<ProjectInitializationRecoveryService>();"
    line_end = b"\r\n" if b"\r\n" in observed_registrations else b"\n"
    recovery_alias = line_end.join((
        b"    builder.Services.AddSingleton<ProjectInitializationRecoveryService>();",
        b"    builder.Services.AddHostedService<ProjectInitializationRecoveryService>(services =>",
        b"        services.GetRequiredService<ProjectInitializationRecoveryService>());",
    ))
    original_runner = b"    builder.Services.AddSingleton<IHostedProcessRunner, HostedProcessRunner>();"
    runner_with_cleanup_observer = line_end.join((
        b"    builder.Services.AddSingleton<IHostedProcessRunner>(services => new HostedProcessRunner(",
        b"        services.GetRequiredService<RunCancellationService>(), services.GetRequiredService<NodeProjectMetadata>(),",
        b"        runnerJobObserver));",
    ))
    for registration, previous in ((recovery_alias, old_recovery), (runner_with_cleanup_observer, original_runner)):
        if observed_registrations.count(registration) == baseline_registrations.count(previous) == 1:
            observed_registrations = observed_registrations.replace(registration, previous, 1)
    # ADR-0061: the S24 session endpoint uses a read-only projection, outside the trusted command channel.
    current_program = (root / program).read_bytes()
    approved_session_reader = line_end.join((
        b"builder.Services.AddSingleton<NodeAccountProjectionReader>(services =>",
        b"{",
        b"    var store = services.GetRequiredService<PhaseAMetadataStore>();",
        b"    return new NodeAccountProjectionReader((context, cancellationToken) =>",
        b"        store.GetCurrentNodeProjectionAsync(context, cancellationToken: cancellationToken));",
        b"});",
    )) + line_end
    session_projection_is_separate = (
        current_program.count(b"NodeAccountProjectionReader") == 5
        and b"[FromServices] NodeAccountProjectionReader projectionReader" in current_program
        and b"projectionReader.GetCurrentNodeProjectionAsync(CurrentRequestContext(context), cancellationToken)" in current_program
    )
    # A committed projection is already part of the comparison baseline.
    # Only normalize the precise read-only addition against a pre-projection baseline.
    baseline_readers = baseline_registrations.count(approved_session_reader)
    observed_readers = observed_registrations.count(approved_session_reader)
    if baseline_readers == 0 and observed_readers == 1 and session_projection_is_separate:
        observed_registrations = observed_registrations.replace(approved_session_reader, b"", 1)
    same_service_registration = (
        baseline_readers in (0, 1)
        and observed_readers == 1
        and session_projection_is_separate
        and observed_registrations == baseline_registrations
    )
    evidence = (
        same_service_registration
        and all((root / path).read_bytes() == committed(path) for path in scope_owners)
        and all(marker in current for marker in required_capabilities)
        and {row["operation"] for row in observed["commandScopes"]}
        == {"run-local-hard-checks", "project-health-scan", "run-prototype-workflow"}
        and all(not row["protectedMetadataPassed"] for row in observed["commandScopes"])
    )
    if not evidence:
        print("FAILURE_ID:S206_TRUSTED_LOCAL_CHANNEL_ADDS_NO_NETWORK_INSTALL_OR_APPROVAL_RIGHTS")
    assert evidence, observed


@pytest.mark.cer_assertion(
    "S206_RUNNER_SCOPE_DECLARES_NO_CENTRAL_RESOURCES_BOUNDARY",
    "S206_RUNNER_SCOPE_DECLARES_NO_CENTRAL_RESOURCES_DECISION",
)
def test_runner_scope_declares_no_central_resources(s27_grants):
    import os
    import re

    root, observed = s27_grants
    env_allowed = {
        "run-local-hard-checks": {"GODOT_BIN"},
        "project-health-scan": {"GODOT_BIN"},
        "run-prototype-workflow": {"GODOT_BIN", "PHASEA_CODEX_DEFAULT_MODEL", "PHASEA_CODEX_REASONING_EFFORT"},
    }
    safe_properties = {
        "GameTypeGuides", "GameTypeTemplates", "HostedWorkspaceRoot", "RepositoryRoot", "DeliveryProfile",
        "PythonCommand", "GodotBin", "LlmGatewayProvider", "LlmCostStopLossPerRunCny",
        "LlmCostStopLossDailyAccountCny", "MaxConcurrentPrototypeCreations", "MaxConcurrentAssetGenerations",
        "MaxConcurrentAssetGenerationsPerAccount", "MaxConcurrentWebPreviews", "MaxConcurrentWebPreviewsPerAccount",
        "Godot3WebPreviewExportTimeoutSeconds", "Godot3WebPreviewExportInactivityTimeoutSeconds",
        "AssetAllowedUrlPrefixes", "NodeId", "NodeScope", "NodeTopology", "AcceptNewAccounts",
        "EnabledRoles", "EntryRoleEnabled", "ProductionRoleEnabled",
    }
    runner = (root / "PhaseA.Platform/Runs/HostedProcessRunner.cs").read_text(encoding="utf-8-sig")
    environment = runner.split("startInfo.Environment.Clear();", 1)[1].split("using var processIsolation", 1)[0]
    runner_keys = set(re.findall(r'startInfo\.Environment\["([^"]+)"\]', environment))
    ordinary = (
        set(observed["executionProperties"]) == safe_properties
        and len(observed["commandScopes"]) == len(env_allowed)
        and all(
            row["WorkingDirectory"] == observed["project"]
            and set(row["environmentNames"]) <= env_allowed[row["operation"]]
            and not row["protectedMetadataPassed"]
            for row in observed["commandScopes"]
        )
        and observed["scope"]["WorkspaceRoot"] == observed["project"]
        and observed["scope"]["LowPrivilegeRequired"] is True
        and observed["scope"]["JobObjectRequired"] == observed["scope"]["NtfsAclRequired"] == (os.name == "nt")
        and runner_keys == {"SystemRoot", "Path"}
        and "foreach (var variable in command.Environment)" in environment
    )
    if not ordinary:
        print("FAILURE_ID:S206_RUNNER_SCOPE_DECLARES_NO_CENTRAL_RESOURCES")
    assert ordinary, observed


@pytest.fixture(scope="module")
def s33_normal_guards():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s33-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.OrdinaryWriteQueueAndBackgroundGrantObservations"
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return root, read_observations(run, results, method, "S206_S33_NORMAL_GUARDS:")


def _s33_observed_owners(row):
    return (
        row["fileOwner"] == row["backgroundAccount"] == row["account"]
        and row["fileProject"] == row["backgroundProject"] == row["projectId"]
        and row["fileRevision"] == row["backgroundRevision"] > 0
        and row["readBack"] == row["marker"]
        and row["callbacks"] == 1 and row["verifiedDrain"]
    )


@pytest.mark.cer_assertion(
    "S206_WRITES_AND_BACKGROUND_ACTIVITY_PRESERVE_CURRENT_USER_GRANTS_BOUNDARY",
    "S206_WRITES_AND_BACKGROUND_ACTIVITY_PRESERVE_CURRENT_USER_GRANTS_DECISION",
)
def test_writes_and_background_activity_preserve_current_user_grants(s33_normal_guards):
    import subprocess

    root, row = s33_normal_guards
    grant_owners = (
        "PhaseA.Platform/Data/HostedContextSignedPayloadV1.cs",
        "PhaseA.Platform/Llm/HostedContextGate.cs",
        "PhaseA.Platform/Runs/CodexHostedProcessCommandFactory.cs",
        "PhaseA.Platform/Runs/Chapter2BootstrapCommandBuilder.cs",
    )
    installed_scope = all(
        (root / path).read_bytes() == subprocess.run(
            ["git", "cat-file", "blob", "HEAD:" + path],
            cwd=root, check=True, capture_output=True,
        ).stdout for path in grant_owners
    )
    same_grants = row["before"] == row["afterWrite"] == row["afterBackground"]
    if not (installed_scope and same_grants and _s33_observed_owners(row)):
        print("FAILURE_ID:S206_WRITES_AND_BACKGROUND_ACTIVITY_PRESERVE_CURRENT_USER_GRANTS")
    assert installed_scope and same_grants and _s33_observed_owners(row), row


@pytest.mark.cer_assertion(
    "S206_ORDINARY_RUN_AND_STORAGE_PATHS_KEEP_FOUR_EXISTING_SAFEGUARDS_BOUNDARY",
    "S206_ORDINARY_RUN_AND_STORAGE_PATHS_KEEP_FOUR_EXISTING_SAFEGUARDS_DECISION",
)
def test_ordinary_run_and_storage_paths_keep_four_existing_safeguards(s33_normal_guards):
    root, row = s33_normal_guards
    storage = (root / "PhaseA.Platform/Workspaces/WorkspaceStorageService.cs").read_text(encoding="utf-8-sig")
    queue = (root / "PhaseA.Platform/Runs/HeavyRunnerQueueService.cs").read_text(encoding="utf-8-sig")
    runner = (root / "PhaseA.Platform/Runs/HostedProcessRunner.cs").read_text(encoding="utf-8-sig")
    library = (root / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(encoding="utf-8-sig")
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    active_authority = (
        "_authorizeCurrent(context,context.AccountId,projectId,true)" in storage
        and "_authority.DemandCurrent(account,project,context,write:true)" in queue
        and "_authority.DemandCurrent(projectBinding.AccountId,projectBinding.ProjectId,write:true)" in runner
        and "SchedulerOwnedWork.Run(" in program
    )
    restricted_runner = (
        row["before"]["LowPrivilegeRequired"] and row["before"]["JobObjectRequired"]
        and row["before"]["NtfsAclRequired"] and "RunnerIsolationPolicy.CreateProcessIsolation(" in runner
        and "startInfo.Environment.Clear();" in runner
    )
    bounded_queue = row["queue"] == {"admitted": True, "sameRun": True, "capped": True, "released": True}
    allowed_network_scope = (
        row["before"]["approvedAssetOrigins"] == row["afterBackground"]["approvedAssetOrigins"] == [row["allowedPrefix"].rstrip("/")]
        and "_options.AssetAllowedUrlPrefixes.Any(prefix => IsAllowedAssetUrlPrefix" in library
    )
    result = active_authority and _s33_observed_owners(row) and restricted_runner and bounded_queue and allowed_network_scope
    if not result:
        print("FAILURE_ID:S206_ORDINARY_RUN_AND_STORAGE_PATHS_KEEP_FOUR_EXISTING_SAFEGUARDS")
    assert result, row


def _s62_read_cleanup(method_name, marker="S206_S62_ORDINARY_CLEANUP:"):
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    scratch = Path(mkdtemp(prefix="s62-", dir=ROOT / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = f"PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.{method_name}"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, marker)


@pytest.mark.cer_assertion(
    "S206_EXISTING_FINALLY_RELEASE_REQUIRES_VERIFIED_CLEANUP_BOUNDARY",
    "S206_EXISTING_FINALLY_RELEASE_REQUIRES_VERIFIED_CLEANUP_DECISION",
)
def test_existing_finally_release_requires_verified_cleanup():
    row = _s62_read_cleanup("OrdinaryVerifiedCleanupReadback")
    passed = (
        row["failCleanup"] is False
        and all(row[key] for key in ("pendingQueue", "pendingProject", "pendingResource"))
        and not any(row[key] for key in ("retainedQueue", "retainedProject", "retainedResource"))
        and row["cleanShutdown"] and row["cleanupCalls"] == 1
        and row["status"] == "cancel" and row["cancellation"] == "Cancelled"
        and row["outcome"] == "no_process_started"
    )
    if not passed:
        print("FAILURE_ID:S206_EXISTING_FINALLY_RELEASE_REQUIRES_VERIFIED_CLEANUP")
    assert passed, row


@pytest.mark.cer_assertion(
    "S206_FAILED_CLEANUP_KEEPS_THREE_CATEGORIES_BLOCKED_BOUNDARY",
    "S206_FAILED_CLEANUP_KEEPS_THREE_CATEGORIES_BLOCKED_DECISION",
)
def test_failed_cleanup_keeps_three_categories_blocked():
    row = _s62_read_cleanup("OrdinaryFailedCleanupReadback")
    passed = (
        row["failCleanup"] is True
        and all(row[key] for key in ("pendingQueue", "pendingProject", "pendingResource"))
        and all(row[key] for key in ("retainedQueue", "retainedProject", "retainedResource"))
        and not row["cleanShutdown"] and row["cleanupCalls"] == 1
        and row["status"] == "cancel" and row["cancellation"] == "Cancelled"
        and row["refusal"] == 409 and row["outcome"] == "cleanup_failed"
    )
    if not passed:
        print("FAILURE_ID:S206_FAILED_CLEANUP_KEEPS_THREE_CATEGORIES_BLOCKED")
    assert passed, row


@pytest.mark.cer_assertion(
    "S206_ONLY_VERIFIED_CLEANUP_RELEASES_OBSERVED_CAPACITY_BOUNDARY",
    "S206_ONLY_VERIFIED_CLEANUP_RELEASES_OBSERVED_CAPACITY_DECISION",
)
def test_only_verified_cleanup_releases_observed_capacity():
    confirmed = _s62_read_cleanup("OrdinaryVerifiedCleanupReadback")
    failed = _s62_read_cleanup("OrdinaryFailedCleanupReadback")
    held = ("pendingQueue", "pendingProject", "pendingResource")
    retained = ("retainedQueue", "retainedProject", "retainedResource")
    passed = (
        confirmed["runId"] != failed["runId"]
        and all(row["runId"] and all(row[key] for key in held) for row in (confirmed, failed))
        and not any(confirmed[key] for key in retained)
        and confirmed["cleanShutdown"]
        and all(failed[key] for key in retained)
        and not failed["cleanShutdown"] and failed["refusal"] == 409
        and failed["outcome"] == "cleanup_failed"
    )
    if not passed:
        print("FAILURE_ID:S206_ONLY_VERIFIED_CLEANUP_RELEASES_OBSERVED_CAPACITY")
    assert passed, (confirmed, failed)


@pytest.mark.cer_assertion(
    "S206_VERIFIED_CLEANUP_PRESERVES_RELEASE_BOUNDS_CONTROL",
    "S206_VERIFIED_CLEANUP_PRESERVES_RELEASE_BOUNDS_RESULT",
)
def test_verified_cleanup_preserves_release_bounds():
    marker = "S206_S34_SHUTDOWN_CLEANUP:"
    verified = _s62_read_cleanup("VerifiedCleanupAfterShutdown", marker)
    failed = _s62_read_cleanup("FailedCleanupAfterShutdown", marker)
    passed = (
        all(row["pending"] and row["signalled"] and row["cleanupCalls"] == 1
            and row["newAdmissionDenied"] and row["cancel"] == "Cancelled"
            and row["status"] == "cancel"
            for row in (verified, failed))
        and verified["outcome"] == "no_process_started" and verified["completion"] == "owned-completion"
        and not verified["queueHeld"] and not verified["durableHold"] and verified["clean"]
        and failed["outcome"] == "cleanup_failed" and failed["completion"] == "ordinary-admission-closed"
        and failed["queueHeld"] and failed["durableHold"] and not failed["clean"]
    )
    if not passed:
        print("FAILURE_ID:S206_VERIFIED_CLEANUP_PRESERVES_RELEASE_BOUNDS")
    assert passed, (verified, failed)


@pytest.fixture(scope="module")
def s95_stopped_cleanup():
    marker = "S206_S34_SHUTDOWN_CLEANUP:"
    return (
        _s62_read_cleanup("VerifiedCleanupAfterShutdown", marker),
        _s62_read_cleanup("FailedCleanupAfterShutdown", marker),
    )


def _s95_control_is_owned(row):
    return (
        row["before"]["Current"]["RunId"] == row["activeId"]
        and row["before"]["Current"]["AccountId"] == row["owner"]
        and len(row["before"]["Items"]) == 1
        and row["before"]["Items"][0]["RunId"] == row["waitingId"]
        and row["before"]["Items"][0]["AccountId"] == row["owner"]
        and row["waitingSignalled"] and row["runningSignalled"]
        and row["waitingSignals"] == row["activeSignals"] == 1
        and row["waitingCancel"] == row["runningCancel"] == "Cancelled"
        and row["waitOutcome"] == row["activeOutcome"] == "cancelled"
    )


def _s95_assert(condition, failure_id, observed):
    if not condition:
        print("FAILURE_ID:" + failure_id)
    assert condition, observed


@pytest.mark.cer_assertion(
    "S206_SHUTDOWN_WAITING_AND_RUNNING_CASES_KEEP_EXISTING_OWNED_CLEANUP_BOUNDS_BOUNDARY",
    "S206_SHUTDOWN_WAITING_AND_RUNNING_CASES_KEEP_EXISTING_OWNED_CLEANUP_BOUNDS_DECISION",
)
def test_shutdown_waiting_and_running_cases_keep_existing_owned_cleanup_bounds(
    s96_ordinary_controls, s95_stopped_cleanup,
):
    control = s96_ordinary_controls
    verified, failed = s95_stopped_cleanup
    after_restart = (
        control["reopenedActive"] == control["cancelledActive"] == control["afterEntryActive"]
        and control["reopenedWaiting"] == control["cancelledWaiting"] == control["afterEntryWaiting"]
        and control["entrySessionStatus"] == 200 and control["entryRunStatus"] == 403
        and {control["reopenedActive"]["RunId"], control["reopenedWaiting"]["RunId"]}
            == {control["waitingId"], control["activeId"]}
        and all(control[key]["Status"] == "cancel" for key in ("reopenedActive", "reopenedWaiting"))
        and all(row["reopenedStatus"] == "cancel" and row["reopenedRunId"] == row["runId"]
                for row in (verified, failed))
        and all(row["startupBlockedWhilePending"] for row in (verified, failed))
        and not verified["startupBlocked"] and not verified["reopenedHold"]
        and failed["startupBlocked"] and failed["reopenedHold"]
    )
    _s95_assert(_s95_control_is_owned(control) and after_restart,
                "S206_SHUTDOWN_WAITING_AND_RUNNING_CASES_KEEP_EXISTING_OWNED_CLEANUP_BOUNDS",
                (control, verified, failed))


@pytest.mark.cer_assertion(
    "S206_EXISTING_CONTROL_REACHES_OWNED_WORK_DURING_SHUTDOWN_BOUNDARY",
    "S206_EXISTING_CONTROL_REACHES_OWNED_WORK_DURING_SHUTDOWN_DECISION",
)
def test_existing_control_reaches_owned_work_during_shutdown(s96_ordinary_controls, s95_stopped_cleanup):
    control = s96_ordinary_controls
    verified, failed = s95_stopped_cleanup
    stopped = (
        all(row["pending"] and row["signalled"] and row["cleanupCalls"] == 1 for row in (verified, failed))
        and not verified["queueHeld"] and not verified["durableHold"] and verified["clean"]
        and failed["queueHeld"] and failed["durableHold"] and not failed["clean"]
        and verified["outcome"] == "no_process_started" and failed["outcome"] == "cleanup_failed"
    )
    _s95_assert(_s95_control_is_owned(control) and stopped,
                "S206_EXISTING_CONTROL_REACHES_OWNED_WORK_DURING_SHUTDOWN", (control, verified, failed))


@pytest.mark.cer_assertion(
    "S206_ALREADY_AUTHORIZED_CLEANUP_REMAINS_AFTER_CLOSED_ROLE_BOUNDARY",
    "S206_ALREADY_AUTHORIZED_CLEANUP_REMAINS_AFTER_CLOSED_ROLE_DECISION",
)
def test_already_authorized_cleanup_remains_after_closed_role(s96_ordinary_controls, s95_stopped_cleanup):
    control = s96_ordinary_controls
    verified, failed = s95_stopped_cleanup
    retained_bounds = (
        control["newAdmissionDenied"] and control["newStarts"] == control["waitingStarts"] == 0
        and control["cleanupCount"] == 1 and control["duringCleanup"]["Current"]["RunId"] == control["activeId"]
        and not control["after"]["Running"] and control["after"]["QueuedCount"] == 0
        and all(row["newAdmissionDenied"] and row["cleanupCalls"] == 1 for row in (verified, failed))
        and verified["completion"] == "owned-completion"
        and failed["completion"] == "ordinary-admission-closed"
    )
    _s95_assert(_s95_control_is_owned(control) and retained_bounds,
                "S206_ALREADY_AUTHORIZED_CLEANUP_REMAINS_AFTER_CLOSED_ROLE", (control, verified, failed))


def _s81_assert(condition, failure_id, observed):
    if not condition:
        print("FAILURE_ID:" + failure_id)
    assert condition, observed


@pytest.mark.cer_assertion(
    "S206_STOPPED_ROLE_RETAINS_CLEANUP_DIAGNOSTICS_CONTROL",
    "S206_STOPPED_ROLE_RETAINS_CLEANUP_DIAGNOSTICS_RESULT",
)
def test_stopped_role_retains_cleanup_diagnostics(s96_ordinary_controls, s95_stopped_cleanup):
    row = s96_ordinary_controls
    verified, failed = s95_stopped_cleanup
    diagnostics = (
        row["closed"]["Current"]["RunId"] == row["activeId"]
        and row["closed"]["Items"][0]["RunId"] == row["waitingId"]
        and row["waitingSignalled"] and row["runningSignalled"]
        and row["duringCleanup"]["Current"]["RunId"] == row["activeId"]
        and row["cleanupCount"] == 1 and not row["after"]["Running"]
        and all(item["pending"] and item["signalled"] and item["cancel"] == "Cancelled"
                and item["status"] == item["reopenedStatus"] == "cancel" for item in (verified, failed))
        and verified["completion"] == "owned-completion" and verified["clean"]
        and not verified["queueHeld"] and not verified["durableHold"]
        and failed["queueHeld"] and failed["durableHold"] and failed["startupBlocked"]
    )
    _s81_assert(diagnostics, "S206_STOPPED_ROLE_RETAINS_CLEANUP_DIAGNOSTICS", (row, verified, failed))


@pytest.mark.cer_assertion(
    "S206_WAITING_CANCELLATION_TIES_EXISTING_TERMINAL_REASON_TO_OWNED_REQUEST_BOUNDARY",
    "S206_WAITING_CANCELLATION_TIES_EXISTING_TERMINAL_REASON_TO_OWNED_REQUEST_DECISION",
)
def test_waiting_cancellation_ties_existing_terminal_reason_to_owned_request():
    row = _s62_read_cleanup("OrdinaryWaitingCancellationCorrelation", "S206_S81_WAITING_CORRELATION:")
    selected, other = row["selectedItem"], row["unrelatedItem"]
    durable, unrelated = row["selectedRecord"], row["unrelatedRecord"]
    correlation = (
        selected["RunId"] != other["RunId"] and selected["AccountId"] == other["AccountId"]
        and selected["RunId"] == row["cancellationEvent"] == durable["RunId"]
        and row["acknowledged"] and row["notified"] and row["result"] == "Cancelled"
        and row["resultFromWorker"] == "cancelled" and row["selectedStarts"] == 0
        and durable["Status"] == "cancel" and durable["ExitCode"] == 499 and row["cancelledByUser"]
        and [item["RunId"] for item in row["after"]["Items"]] == [other["RunId"]]
        and other["RunId"] == unrelated["RunId"] and unrelated["Status"] == "queued"
        and not row["unrelatedSignalled"] and not row["unrelatedCompleted"] and row["unrelatedStarts"] == 0
    )
    _s81_assert(correlation, "S206_WAITING_CANCELLATION_TIES_EXISTING_TERMINAL_REASON_TO_OWNED_REQUEST", row)


@pytest.mark.cer_assertion(
    "S206_OWNED_CANCELLATION_AND_RECONCILIATION_KEEP_BOUNDS_CONTROL",
    "S206_OWNED_CANCELLATION_AND_RECONCILIATION_KEEP_BOUNDS_RESULT",
)
def test_owned_cancellation_and_reconciliation_keep_bounds(s96_ordinary_controls, s95_stopped_cleanup):
    row = s96_ordinary_controls
    verified, failed = s95_stopped_cleanup
    bounds = (
        _s95_control_is_owned(row)
        and set(row["denied"]) == {"running", "waiting"} and row["noEffectOnDenial"]
        and row["newAdmissionDenied"] and row["newStarts"] == 0
        and all(item["pending"] and item["newAdmissionDenied"]
                and item["reconciledStatusWhilePending"] == "running"
                and item["reconciledHoldWhilePending"] for item in (verified, failed))
        and not verified["reopenedHold"] and not verified["startupBlocked"]
        and failed["reopenedHold"] and failed["startupBlocked"]
    )
    _s81_assert(bounds, "S206_OWNED_CANCELLATION_AND_RECONCILIATION_KEEP_BOUNDS", (row, verified, failed))

@pytest.mark.cer_assertion(
    "S206_TICKET_VERIFICATION_AND_EXPORT_ROOT_REMAIN_STABLE_BOUNDARY",
    "S206_TICKET_VERIFICATION_AND_EXPORT_ROOT_REMAIN_STABLE_DECISION",
)
def test_ticket_verification_and_export_root_remain_stable():
    base = ROOT / "logs/s30-native-observer-v7-20261205/s79-current-r2"
    index = json.loads((base / "verified-witness-inputs.v1.json").read_bytes())
    for relative, digest in index["source_owners"].items():
        assert sha256((ROOT / relative).read_bytes()).hexdigest() == digest
    def read(path):
        ref = index["files"][path]
        p = (base / path).resolve()
        assert p.is_relative_to(base)
        raw = p.read_bytes()
        assert sha256(raw).hexdigest() == ref
        return raw

    ticket = json.loads(read("ordinary-ticket/native-readback.v1.json"))
    lifecycle = [json.loads(line) for line in read("ordinary-ticket/probe.stdout").splitlines()]
    export = json.loads(read("export-root/witness-readback.v1.json"))
    export_observation = json.loads(read("export-root/probe.stdout"))
    assert ticket["candidate_assembly_sha256"] == export["assembly_sha256"] == index["assembly_sha256"]
    assert ticket["observations"] == lifecycle[-1] and export["observation"] == export_observation
    assert ticket["root_removed"] and export["scratch_removed"]
    active, expiry = lifecycle[0], lifecycle[-1]
    assert active["phase"] == "active-and-revoked" and expiry["phase"] == "complete"

    had_normal_access = active["activeControls"] and expiry["freshAfterExpiryBytes"] > 0
    denied_without_bytes = active["revokedBytes"] == expiry["revokedBytes"] == expiry["expiredBytes"] == 0
    historical_export_retained = (
        export_observation["stableAssociation"] and export_observation["matched"]
        and export_observation["earlierHash"] == export_observation["currentHash"]
    )
    if not (had_normal_access and denied_without_bytes and historical_export_retained):
        print("FAILURE_ID:S206_TICKET_VERIFICATION_AND_EXPORT_ROOT_REMAIN_STABLE")
    assert had_normal_access and denied_without_bytes
    assert expiry["elapsedSeconds"] >= 600
    assert historical_export_retained



@pytest.mark.cer_assertion(
    "S206_RECOVERY_CHECKS_CURRENT_PRODUCTION_ROLE_CONTROL",
    "S206_RECOVERY_CHECKS_CURRENT_PRODUCTION_ROLE_RESULT",
)
def test_recovery_checks_current_production_role():
    """ADR-0061: compare current HTTP, direct and background recovery observations."""
    # ADR-0061: consume the raw current-candidate recovery and owned cleanup evidence.
    base = ROOT / "logs/q7r11/s59-proof"
    manifest = (base / "s59-witness-inputs.v1.json").read_bytes()
    assert sha256(manifest).hexdigest() == "f408e3fab7f67937b03e1753310fce371c43dcf86e1ff2583b6f2c120550bf25"
    binding = json.loads(manifest)

    def read(relative):
        path = (base / relative).resolve()
        assert path.is_relative_to(base)
        evidence = path.read_bytes()
        assert sha256(evidence).hexdigest() == binding["files"][relative]
        return evidence

    def raw_observation(relative, prefix):
        records = [
            json.loads(line[len(prefix):])
            for line in read(relative).splitlines()
            if line.startswith(prefix)
        ]
        assert len(records) == 1
        return records[0]

    assert all(
        sha256((ROOT / owner).read_bytes()).hexdigest() == digest
        for owner, digest in binding["source_owners"].items()
    )
    http = json.loads(read("entry-host/native-readback.v1.json"))
    recovery = json.loads(read("s59-recovery/native-readback.v1.json"))
    assert http["native_runner_launches"] == recovery["native_runner_launches"] == 0
    assert http["candidate"]["assembly_sha256"] == recovery["candidate"]["assembly_sha256"] == binding["assembly_sha256"]

    entry = raw_observation("entry-host/bound.stdout", b"S206_S14_ENTRY_READBACK:")
    assert http["observations"]["bound"]["facts"] == entry and http["observations"]["bound"]["scratch_removed"]
    http_declined = (
        entry["sessionStatus"] == 200 and entry["sessionPass"]
        and entry["restoreStatus"] == 403 and entry["restoreRoleDenied"]
        and entry["countBefore"] == entry["countAfter"] == 1 and entry["retainedUnchanged"]
    )
    rows = {}
    for surface in ("direct", "background"):
        for role in ("open", "closed"):
            name = f"{surface}-{role}"
            record = raw_observation(f"s59-recovery/{name}.stdout", b"S206_RECOVERY_WITNESS:")
            assert recovery["observations"][name]["facts"] == record
            assert recovery["observations"][name]["scratch_removed"]
            assert record["assemblySha256"] == binding["assembly_sha256"]
            assert (record["surface"], record["role"]) == (surface, role)
            assert record["processCalls"] == 0 and record["before"] == "queued"
            rows[surface, role] = record

    refused = all(
        row["denied"] and row["unchanged"] and row["after"] == "queued"
        and row["directSelectors"] == 0 and row["seedCalls"] == 0
        for (surface, role), row in rows.items()
        if role == "closed"
    )
    recovery_reached = all(
        not row["denied"] and not row["unchanged"] and row["realFailure"] and row["after"] == "failed"
        for (surface, role), row in rows.items()
        if role == "open"
    )
    recovery_reached = (
        recovery_reached and rows["direct", "open"]["directSelectors"] == 1
        and rows["background", "open"]["seedCalls"] == 1
    )
    if not (http_declined and refused and recovery_reached):
        print("FAILURE_ID:S206_RECOVERY_CHECKS_CURRENT_PRODUCTION_ROLE")
    assert http_declined and refused
    assert recovery_reached


def _assert_ownership_errors_keep_legacy_and_redacted_contract(tmp_path):
    """Verify the entry-role HTTP contract and legacy production-role mappings."""
    import os
    import subprocess

    root = Path(__file__).resolve().parents[2]
    evidence = tmp_path / "entry-role-http"
    method = "PhaseA.S8.IsolatedContract.OwnershipEnvelopeObservations.EntryRoleUsesCompatibleRedactedErrors"
    failure_id = "S206_OWNERSHIP_ERRORS_KEEP_LEGACY_AND_REDACTED_CONTRACT"
    result = subprocess.run(
        [
            "dotnet", "test", "tests/s2_06/dotnet/s8_ownership_http/S8OwnershipHttp.Tests.csproj",
            "--no-restore",
            "--filter",
            "FullyQualifiedName=PhaseA.S8.IsolatedContract.OwnershipEnvelopeObservations.EntryRoleUsesCompatibleRedactedErrors",
            "--logger", "trx;LogFileName=s8.trx", "--results-directory", str(tmp_path),
        ],
        cwd=root, env={**os.environ, "S8_HOST_PROOF_ROOT": str(evidence)}, shell=False,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    trx_path = tmp_path / "s8.trx"
    assert trx_path.is_file(), f".NET fixture did not produce a fresh TRX: {result.stdout}\n{result.stderr}"
    trx = ET.parse(trx_path).getroot()
    definitions = trx.findall(".//{*}UnitTest")
    cases = trx.findall(".//{*}UnitTestResult")
    assert len(definitions) == len(cases) == 1
    definition, case = definitions[0], cases[0]
    test_method = definition.find("{*}TestMethod")
    assert test_method is not None and definition.attrib["id"] == case.attrib["testId"]
    assert method == case.attrib["testName"] == (
        test_method.attrib["className"] + "." + test_method.attrib["name"]
    )
    assert evidence.is_dir(), "The HTTP fixture did not start."
    rows = json.loads((evidence / "observations.json").read_bytes())
    assert [(row["Control"], row["Status"], row["NoStore"]) for row in rows] == [
        ("anonymous", 401, True), ("entry_role", 403, True), ("node_binding", 409, True),
    ]
    test_assembly = Path(test_method.attrib["codeBase"])
    assembly_digest = sha256((test_assembly.parent / "PhaseA.Platform.dll").read_bytes()).hexdigest()
    if case.attrib["outcome"] == "Failed":
        message = case.findtext(".//{*}Message") or ""
        prefix = "FAILURE_" + "ID:" + failure_id
        assert result.returncode != 0 and any(prefix + " " + row["Control"] in message for row in rows[1:]), message
        print(prefix)
        raise AssertionError("The entry role did not return the required redacted ownership error envelope.")
    assert result.returncode == 0 and case.attrib["outcome"] == "Passed"

    # ADR-0061: rebind the retained production-role test to the verified current candidate.
    bound = {
        "logs/pr32-7a1810e17/s8-raw/result.json": "46605eeafe987717e3a0ead216e14018f12aebb944ed283ca620afc47eefab0b",
        "logs/pr32-7a1810e17/s8-raw/results/s8-native.trx": "4e8a17cb1a909c456a2ca981619d76655ecf5bf4a29c67c31567747c3686210b",
        "logs/pr32-7a1810e17/s8-raw/fixture/http-observations.json": "ecfca3dfa5651aae7cd93ecae971f4ee20f2f1b97fa579ede9ef63a0921f8262",
        "logs/pr32-7a1810e17/s8-raw/fixture/startup-preflight.json": "1f897592f0feff13eeafc467c890ccc088b32f5bc97767275239eb969b83c9aa",
        "logs/pr32-7a1810e17/s8-pr32-81e732cd1b8b/package-manifest.json": "8892d9eb19a51f204aeebca3f0d50a766f2dfcc9a7eb0ae7293899ef6581a143",
        "logs/pr32-7a1810e17/s8-pr32-81e732cd1b8b/Run-Approved-S8.ps1": "e0255d8def3b213f0da0963ecca54954c0f5d220f5a42d92411325628556ae59",
        "logs/pr32-7a1810e17/s8-pr32-81e732cd1b8b/app/PhaseA.Platform.dll": "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8",
        "logs/pr32-7a1810e17/s8-pr32-81e732cd1b8b/app/PhaseA.Platform.Tests.dll": "45972a5fc62c342512bfe2c8387aab4b30d3fb84189d6731dfe8195cc6e5e22f",
        "logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll": "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8",
    }
    for path, expected in bound.items():
        assert sha256((root / path).read_bytes()).hexdigest() == expected, path
    evidence_root = root / "logs/pr32-7a1810e17/s8-raw"
    native = json.loads((evidence_root / "result.json").read_bytes())
    assert native["machine"] == "CHATGPT" and native["native"] is True and native["testExit"] == 0
    assert native["error"] is native["cleanupError"] is None
    assert native["runnerRegistrations"] == native["runnerLaunches"] == 0
    assert native["workspaceRegistrations"] == 1
    assert native["startupPreflight"] == json.loads((evidence_root / "fixture/startup-preflight.json").read_bytes())
    assert native["startupPreflight"] == dict(registrationVisible=True, registrationAclVerified=True, windowsAccountCreated=False)
    assert native["observations"] == json.loads((evidence_root / "fixture/http-observations.json").read_bytes())
    native_case, = ET.parse(evidence_root / "results/s8-native.trx").findall(".//{*}UnitTestResult")
    assert native_case.get("testName") == "PhaseA.Platform.Tests.S8NativeRegisteredHttp.CurrentApplicationPreservesLegacyHttpResponses"
    assert native_case.get("computerName", "").upper() == "CHATGPT" and native_case.get("outcome") == "Passed"
    assert assembly_digest == bound["logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll"]
    assert native["candidate"] == assembly_digest, "Production-role observations use different binary bytes."
    assert native["legacyHttpVerified"] and native["processExited"] and native["cleanupVerified"]
    legacy = native["observations"]
    for name, status, code in (("busy", 423, "project_busy"), ("isolation", 409, "workspace_isolation_unavailable")):
        row = legacy[name]
        body = row["body"]
        assert row["status"] == status and body.get("code") == code
        assert isinstance(body.get("message"), str) and body["message"].strip()
        assert isinstance(body.get("requestId"), str) and body["requestId"].strip()
        assert "no-store" in (row["cacheControl"] or "").lower()
    cancel = legacy["cancel"]
    assert cancel["status"] == 200 and cancel["body"].get("status") == "cancel" and cancel["body"].get("runId")
    assert "no-store" in (cancel["cacheControl"] or "").lower()


@pytest.mark.cer_assertion(
    "S206_OWNERSHIP_ERRORS_KEEP_LEGACY_AND_REDACTED_CONTRACT_BOUNDARY",
    "S206_OWNERSHIP_ERRORS_KEEP_LEGACY_AND_REDACTED_CONTRACT_DECISION",
)
def test_ownership_errors_keep_legacy_and_redacted_contract(tmp_path):
    _assert_ownership_errors_keep_legacy_and_redacted_contract(tmp_path)


@pytest.mark.cer_assertion(
    "S206_NEW_ERRORS_PRESERVE_REDACTED_LOGICAL_DETAIL_AND_LEGACY_ENVELOPES_BOUNDARY",
    "S206_NEW_ERRORS_PRESERVE_REDACTED_LOGICAL_DETAIL_AND_LEGACY_ENVELOPES_DECISION",
)
def test_new_errors_preserve_redacted_logical_detail_and_legacy_envelopes(tmp_path):
    """ADR-0061 AD20/23: compare current ownership errors with the retained HTTP contract."""
    _assert_ownership_errors_keep_legacy_and_redacted_contract(tmp_path)



from test_node_configuration_cer import s14_local, s14_production_workbench, s14_scope


@pytest.mark.cer_assertion('S206_PERMITTED_ADMIN_READ_REMAINS_ON_ENTRY_CONTROL', 'S206_PERMITTED_ADMIN_READ_REMAINS_ON_ENTRY_RESULT')
def test_permitted_admin_read_remains_on_entry(s14_local):
    row = s14_local["S14-entry-readback"]
    assert row["adminReadback"]["allowedReadStatus"] == 200
    assert row["adminReadback"]["commonReadStatus"] == 403
    assert row["adminReadback"]["deniedCode"] == "admin_required"
    assert row["adminReadback"]["noStore"] is True
    assert row["ordinaryQueueRegistered"] is False and row["runnerRegistered"] is False
    assert row["countBefore"] == row["countAfter"] == 1 and row["retainedUnchanged"] is True


@pytest.mark.cer_assertion('S206_ENTRY_ONLY_COMPOSES_ONLY_ITS_ALLOWED_RESPONSIBILITIES_BOUNDARY', 'S206_ENTRY_ONLY_COMPOSES_ONLY_ITS_ALLOWED_RESPONSIBILITIES_DECISION')
def test_entry_only_composes_only_its_allowed_responsibilities(s14_scope):
    _, entry, _, _, archive, _ = s14_scope
    assert entry["sessionPass"] and entry["adminReadback"]["allowedReadStatus"] == 200
    assert len(entry["composition"]) == 9 and not any(entry["composition"].values())
    assert entry["hostedRecovery"] == entry["queuedProviders"] == 0
    assert not entry["schedulerAnchorOwned"] and not entry["runnerRegistered"]
    assert entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    s14_production_workbench(archive, entry)


@pytest.mark.cer_assertion('S206_ENTRY_ONLY_HAS_NO_ORDINARY_WORKBENCH_CONTROL', 'S206_ENTRY_ONLY_HAS_NO_ORDINARY_WORKBENCH_RESULT')
def test_entry_only_has_no_ordinary_workbench(s14_scope):
    _, entry, _, _, archive, _ = s14_scope
    assert entry["adminReadback"]["workbenchStatus"] == 403
    assert entry["adminReadback"]["workbenchCode"] == "role_disabled"
    assert not entry["runnerRegistered"] and not entry["ordinaryQueueRegistered"]
    assert entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    s14_production_workbench(archive, entry)


@pytest.fixture(scope="module")
def s51_facades():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    scratch = Path(mkdtemp(prefix="s51-", dir=ROOT / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S51FacadeConstructionObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
        env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    rows = read_observations(completed, results, method, "S206_S51_FACADES:")
    assert [r["role"] for r in rows] == ["entry", "entry,production"]
    return rows


@pytest.mark.cer_assertion("S206_ENTRY_DOES_NOT_START_PRODUCTION_HOSTED_CONSUMERS_BOUNDARY",
                           "S206_ENTRY_DOES_NOT_START_PRODUCTION_HOSTED_CONSUMERS_DECISION")
def test_entry_does_not_start_production_hosted_consumers(s14_scope):
    _, entry, _, events, archive, _ = s14_scope
    assert entry["hostedRecovery"] == entry["queuedProviders"] == 0
    assert not entry["schedulerAnchorOwned"] and not entry["ordinaryQueueRegistered"]
    assert entry["composition"] and not any(entry["composition"].values())
    from test_node_configuration_cer import s14_event, s14_production_workbench
    assert s14_event(events, "first-lock-observed")["details"]["path"]
    s14_production_workbench(archive, entry)


@pytest.mark.cer_assertion("S206_COMPATIBILITY_FACADE_DENIAL_CREATES_NO_HIDDEN_CONSUMER_BOUNDARY",
                           "S206_COMPATIBILITY_FACADE_DENIAL_CREATES_NO_HIDDEN_CONSUMER_DECISION")
def test_compatibility_facade_denial_creates_no_hidden_consumer(s14_scope, s51_facades):
    _, entry, _, _, archive, _ = s14_scope
    assert {row["name"] for row in entry["facades"]} == {"restore", "package", "preview", "cancel"}
    assert all(row["status"] == 403 and row["code"] == "role_disabled" and row["privateResponse"]
               for row in entry["facades"])
    assert entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    assert entry["queuedProviders"] == 0 and not entry["runnerRegistered"]
    denied, supported = s51_facades
    assert denied["suppliedPackage"] == denied["suppliedReadback"] == "production_role_disabled"
    assert supported["suppliedPackage"] == supported["suppliedReadback"] == "constructed"
    from test_node_configuration_cer import s14_production_workbench
    s14_production_workbench(archive, entry)


@pytest.mark.cer_assertion("S206_DENIED_FACADE_CALL_DOES_NOT_CONSTRUCT_DEFAULT_RUNNER_BOUNDARY",
                           "S206_DENIED_FACADE_CALL_DOES_NOT_CONSTRUCT_DEFAULT_RUNNER_DECISION")
def test_denied_facade_call_does_not_construct_default_runner(s51_facades):
    labels = ("noPackageConsumers", "noPackageRunner", "noPackageQueue", "noReadbackConsumers")
    assert all(row[key] == "explicit_production_consumers_required" for row in s51_facades for key in labels)
    for path, start in (
        ("ProjectPackageService.cs", "public ProjectPackageService("),
        ("ArtifactReadbackService.cs", "public ArtifactReadbackService("),
    ):
        text = (ROOT / "PhaseA.Platform/Readback" / path).read_text(encoding="utf-8-sig")
        constructor = text.split(start, 1)[1].split("\n    }", 1)[0]
        checks = constructor.split("_metadataStore = metadataStore;", 1)[0]
        assert "explicit_production_consumers_required" in checks and "production_role_disabled" in checks
        assert "new HeavyRunnerQueueService" not in constructor and "new HostedProcessRunner" not in constructor


@pytest.mark.cer_assertion("S206_ENTRY_ONLY_CANNOT_DISPATCH_RUNNER_WORK_CONTROL",
                           "S206_ENTRY_ONLY_CANNOT_DISPATCH_RUNNER_WORK_RESULT")
def test_entry_only_cannot_dispatch_runner_work(s14_scope):
    _, entry, _, _, _, _ = s14_scope
    actions = {row["name"]: row for row in entry["facades"]}
    assert all(actions[name]["status"] == 403 and actions[name]["code"] == "role_disabled"
               for name in ("package", "preview"))
    assert entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    assert entry["queuedProviders"] == 0 and not entry["ordinaryQueueRegistered"] and not entry["runnerRegistered"]
    directory = ROOT / "logs/q7r11/runner-recertification-a434/r2/chatgptpc-originals/S15/s15-runner-continuity-a43427abd337/fixture"
    binding = json.loads((ROOT / "logs/q7r11/rebind-r3-inputs/s15-intake.json").read_bytes())
    assert binding["candidateAssemblySha256"] == entry["assemblySha256"]
    observed = {}
    for name in ("runner-before.json", "runner-after.json", "result.json", "verified-cleanup.v1.json"):
        raw = (directory / name).read_bytes()
        assert sha256(raw).hexdigest() == binding["files"][name]
        observed[name] = json.loads(raw)
    outcome = observed["result.json"]
    assert outcome["candidate"] == entry["assemblySha256"] and outcome["scope"] == "same-host single_node_test"
    assert outcome["passed"] and outcome["native"] and outcome["registered"] and outcome["verifiedRunnerRuns"] == 2
    assert observed["runner-before.json"] == observed["runner-after.json"]
    assert observed["runner-before.json"]["ExitCode"] == 0
    cleanup = observed["verified-cleanup.v1.json"]
    assert cleanup["runnerExitCodes"] == [0, 0] and cleanup["capturedAccountAbsent"]


from tempfile import mkdtemp
import os
import subprocess
from trx_support import read_observations

def _s36_results():
    scratch = Path(mkdtemp(prefix="s36-local-recovery-", dir=ROOT / "logs"))
    results = scratch / "results"
    results.mkdir()
    return scratch, results



@pytest.fixture(scope="module")
def s36_policy():
    import os
    import subprocess
    from trx_support import read_observations

    scratch, results = _s36_results()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36LocalAuthorityAndLifetimeObservations"
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36LocalAuthorityAndLifetimeObservations",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(run, results, method, "S206_S36_LOCAL_POLICY:")


@pytest.fixture(scope="module")
def s36_entry():
    import os
    import subprocess
    from trx_support import read_observations

    scratch, results = _s36_results()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36EntryRestartObservations"
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36EntryRestartObservations",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(run, results, method, "S206_S36_ENTRY_RESTART:")


def _read_s83_startup_observation(method, marker):
    import os
    import subprocess
    from trx_support import read_observations

    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(run, results, method, marker)


@pytest.fixture(scope="module")
def s83_startup_registration():
    return _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S83ProductionRegistrationProofs",
        "S206_S83_STARTUP_PROOFS:",
    )


@pytest.fixture(scope="module")
def s83_native_role_restart(s14_scope):
    """ADR-0061 AD18/20: bind the observed role sequence to the sealed Windows run."""
    from runpy import run_path

    evidence = ROOT / "logs/q8r11-s83-startup-gates-20261208"
    archive = evidence / "chatgptpc-evidence-161147.zip"
    assert sha256(archive.read_bytes()).hexdigest() == (
        "3bb3abe19b31c2404c9f9144e0be88d5284ad51cf073b8cf91a8509997438a81"
    )
    validator = run_path(str(evidence / "verify-role-witness.py"))
    result = validator["validate"](validator["read_archive"](archive))
    _, entry, _, _, _, _ = s14_scope
    assert result["candidateSha256"] == entry["assemblySha256"]
    return result, entry


@pytest.mark.cer_assertion(
    "S206_IMMUTABLE_STARTUP_ROLE_CHANGES_ONLY_AFTER_CONTROLLED_RESTART_BOUNDARY",
    "S206_IMMUTABLE_STARTUP_ROLE_CHANGES_ONLY_AFTER_CONTROLLED_RESTART_DECISION",
)
def test_immutable_startup_role_changes_only_after_controlled_restart(s83_native_role_restart):
    """ADR-0061 AD18/20: separate the entry role from the service state and production admission."""
    result, entry = s83_native_role_restart
    assert result["scope"] == "single_node_test"
    assert result["sequences"]["entry-only"]["roles"] == ["entry"]
    assert result["sequences"]["entry-only"]["exclusive"] is False
    assert result["databaseMarkers"]["during-entry-only"] == 1
    assert result["databaseMarkers"]["during-restarted-production"] == 0
    assert entry["schedulerAnchorOwned"] is False
    assert entry["ordinaryQueueRegistered"] is False and entry["runnerRegistered"] is False
    assert entry["hostedRecovery"] == entry["queuedProviders"] == 0
    assert entry["composition"] and not any(entry["composition"].values())


@pytest.mark.cer_assertion(
    "S206_ROLE_TRANSITION_IS_CONTROLLED_STOP_RESTART_ONLY_BOUNDARY",
    "S206_ROLE_TRANSITION_IS_CONTROLLED_STOP_RESTART_ONLY_DECISION",
)
def test_role_transition_is_controlled_stop_restart_only(s83_native_role_restart):
    """ADR-0061 AD20: compare frozen startup configuration with the stopped-process sequence."""
    result, _ = s83_native_role_restart
    assert [row["roles"] for row in result["sequences"].values()] == [
        ["entry", "production"], ["entry"], ["entry", "production"],
    ]
    assert len({row["pid"] for row in result["sequences"].values()}) == 3
    configuration = ROOT / "PhaseA.Platform" / "Configuration"
    loader = (configuration / "PhaseAPlatformOptionsLoader.cs").read_text(encoding="utf-8-sig")
    assert 'EnabledRoles = ParseEnabledRoles(get("PHASEA_ENABLED_ROLES"))' in loader
    assert "return roles.ToFrozenSet(StringComparer.Ordinal);" in loader
    options = (configuration / "PhaseAPlatformOptions.cs").read_text(encoding="utf-8-sig")
    assert "public IReadOnlySet<string> EnabledRoles { get; init; }" in options
    program = (ROOT / "PhaseA.Platform" / "Program.cs").read_text(encoding="utf-8-sig")
    assert program.count("PhaseAPlatformOptionsLoader.FromEnvironment()") == 1
    assert "builder.Services.AddSingleton(options);" in program
    assert "enabledRoles = options.EnabledRoles.Order(StringComparer.Ordinal).ToArray()" in program


@pytest.mark.cer_assertion(
    "S206_PRODUCTION_REGISTRATION_REQUIRES_ALL_THREE_STARTUP_PROOFS_BOUNDARY",
    "S206_PRODUCTION_REGISTRATION_REQUIRES_ALL_THREE_STARTUP_PROOFS_DECISION",
)
def test_production_registration_requires_all_three_startup_proofs(s83_startup_registration, s14_scope):
    """ADR-0061 AD18/20: each missing proof stops before ordinary consumer construction."""
    _, entry, _, _, _, _ = s14_scope
    assert s83_startup_registration["assemblySha256"] == entry["assemblySha256"]
    steps = ["binding-and-owner", "facades", "cleanup", "consumer"]
    assert s83_startup_registration["cases"] == [
        {"condition": "owner_missing", "steps": steps[:1], "registered": 0,
         "admitted": False, "drained": False, "refusal": "scheduler_previous_cleanup_unverified"},
        {"condition": "binding_invalid", "steps": steps[:1], "registered": 0,
         "admitted": False, "drained": False, "refusal": "completed_node_binding_integrity_required"},
        {"condition": "cleanup_unknown", "steps": steps[:3], "registered": 0,
         "admitted": False, "drained": False, "refusal": "scheduler_previous_cleanup_unverified"},
        {"condition": "verified", "steps": steps, "registered": 1,
         "admitted": True, "drained": True, "refusal": None},
    ]


@pytest.mark.cer_assertion(
    "S206_UNKNOWN_CLEANUP_KEEPS_OWNERSHIP_BLOCKER_AND_ENTRY_STAYS_CLEAR_BOUNDARY",
    "S206_UNKNOWN_CLEANUP_KEEPS_OWNERSHIP_BLOCKER_AND_ENTRY_STAYS_CLEAR_DECISION",
)
def test_unknown_cleanup_keeps_ownership_blocker_and_entry_stays_clear(s83_startup_registration, s14_scope):
    """ADR-0061 AD18/20: unknown cleanup preserves the outstanding owner and keeps entry clear."""
    known_cases = {row["condition"]: row for row in s83_startup_registration["cases"]}
    for unavailable in ("owner_missing", "cleanup_unknown"):
        row = known_cases[unavailable]
        assert row["refusal"] == "scheduler_previous_cleanup_unverified"
        assert row["registered"] == 0 and row["admitted"] is False
    assert known_cases["verified"]["registered"] == 1 and known_cases["verified"]["admitted"] is True

    retained = _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence",
        "S206_S30_STARTUP_HANDOFF:",
    )
    assert retained["satisfied"] is True
    _, entry, _, _, _, _ = s14_scope
    assert s83_startup_registration["assemblySha256"] == entry["assemblySha256"]
    assert entry["schedulerAnchorOwned"] is False
    assert entry["ordinaryQueueRegistered"] is False and entry["runnerRegistered"] is False
    assert entry["hostedRecovery"] == entry["queuedProviders"] == 0


@pytest.mark.cer_assertion(
    "S206_LEASE_AND_FENCE_GATES_RETAIN_ORIGINAL_AUTHORITY_AND_CURRENT_NODE_BOUNDARY",
    "S206_LEASE_AND_FENCE_GATES_RETAIN_ORIGINAL_AUTHORITY_AND_CURRENT_NODE_DECISION",
)
def test_lease_and_fence_gates_retain_original_authority_and_current_node(s36_policy):
    row = s36_policy
    cases = {case["name"]: case for case in row["rows"]}
    first, second = row["firstLease"], row["secondLease"]
    ok = (
        row["firstAcquired"] and row["secondAcquired"] and row["existingLockPreserved"]
        and first is not None and second is not None and first["Fence"] < second["Fence"]
        and first["LeaseId"] == row["firstRun"] and second["LeaseId"] == row["secondRun"]
        and cases["verified"]["lease"] == second
        and all(case["retainedLock"] == row["secondRun"] for case in cases.values())
        and all(cases[case]["lease"] is None and cases[case]["leaseDenial"] for case in ("entry", "node", "home"))
    )
    if not ok:
        print("FAILURE_ID:S206_LEASE_AND_FENCE_GATES_RETAIN_ORIGINAL_AUTHORITY_AND_CURRENT_NODE")
    assert ok, row["rows"]


@pytest.mark.cer_assertion(
    "S206_ORDINARY_CONSUMERS_HAVE_NO_SCHEDULER_OWNER_CAPABILITY_BOUNDARY",
    "S206_ORDINARY_CONSUMERS_HAVE_NO_SCHEDULER_OWNER_CAPABILITY_DECISION",
)
def test_ordinary_consumers_have_no_scheduler_owner_capability(s36_policy):
    owners = s36_policy["ownerCapability"]
    ok = (
        not s36_policy["ownerIsPublic"]
        and {row["name"] for row in owners} == {
            "NodeProjectMetadata", "NodeExecutionOptions", "HeavyRunnerQueueService",
            "HostedProcessRunner", "ProjectPackageService",
        }
        and not any(row["exposed"] for row in owners)
        and s36_policy["drained"]
        and s36_policy["blockedOnUnknownCleanup"] and s36_policy["unknownCleanupCompositions"] == 0
        and s36_policy["verifiedCleanupCompositions"] == 1
    )
    if not ok:
        print("FAILURE_ID:S206_ORDINARY_CONSUMERS_HAVE_NO_SCHEDULER_OWNER_CAPABILITY")
    assert ok, owners


@pytest.mark.cer_assertion(
    "S206_CONTROLLED_EXECUTION_RETAINS_OWNER_AND_CHECKS_CURRENT_ROLE_NODE_HOME_BOUNDARY",
    "S206_CONTROLLED_EXECUTION_RETAINS_OWNER_AND_CHECKS_CURRENT_ROLE_NODE_HOME_DECISION",
)
def test_controlled_execution_retains_owner_and_checks_current_role_node_home(s36_policy):
    rows = {case["name"]: case for case in s36_policy["rows"]}
    allowed = rows["verified"]
    ok = (
        allowed["executionDenial"] is None and allowed["callbacks"] == 1
        and all(rows[case]["executionDenial"] and rows[case]["callbacks"] == 0
                for case in ("entry", "node", "home", "prior-dispatch-check"))
        and all(case["retainedLock"] == s36_policy["secondRun"] for case in rows.values())
    )
    if not ok:
        print("FAILURE_ID:S206_CONTROLLED_EXECUTION_RETAINS_OWNER_AND_CHECKS_CURRENT_ROLE_NODE_HOME")
    assert ok, rows


@pytest.mark.cer_assertion(
    "S206_ENTRY_RESTART_DOES_NOT_INFER_SUCCESS_FROM_ARTIFACTS_BOUNDARY",
    "S206_ENTRY_RESTART_DOES_NOT_INFER_SUCCESS_FROM_ARTIFACTS_DECISION",
)
def test_entry_restart_does_not_infer_success_from_artifacts(s36_entry):
    row = s36_entry
    abandoned = "run|" + row["abandoned"] + "|queued|"
    diagnostic = "artifact|" + row["abandoned"] + "|diagnostic/completion.txt"
    before = row["baseline"]
    cancelled = "run|" + row["cancellationTest"] + "|cancel|"
    ok = (
        len(row["observations"]) == 2 and abandoned in before and diagnostic in before
        and all(session["ordinaryControlDenied"] == 403 and session["snapshot"] == before
                for session in row["observations"])
        and row["afterRestart"] == before and row["cancellation"] == "Cancelled" and row["signalled"]
        and len(row["afterControl"]) == len(before)
        and any(item.startswith(cancelled) for item in row["afterControl"])
        and [item for item in before if not item.startswith("run|" + row["cancellationTest"] + "|")]
        == [item for item in row["afterControl"] if not item.startswith("run|" + row["cancellationTest"] + "|")]
    )
    if not ok:
        print("FAILURE_ID:S206_ENTRY_RESTART_DOES_NOT_INFER_SUCCESS_FROM_ARTIFACTS")
    assert ok, row

@pytest.mark.cer_assertion('S206_DIRTY_RECOVERY_REQUIRES_VERIFIED_OWNED_COMPLETION_BEFORE_WORK_BOUNDARY', 'S206_DIRTY_RECOVERY_REQUIRES_VERIFIED_OWNED_COMPLETION_BEFORE_WORK_DECISION')
def test_dirty_recovery_requires_verified_owned_completion_before_work():
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RequiresHeldSchedulerOwner', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_0 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RequiresHeldSchedulerOwner', 'S206_S30_STARTUP_HANDOFF:')
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_1 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence', 'S206_S30_STARTUP_HANDOFF:')
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RechecksAfterReconciliation', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_2 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RechecksAfterReconciliation', 'S206_S30_STARTUP_HANDOFF:')
    satisfied = all(row["satisfied"] for row in (observed_0, observed_1, observed_2))
    if not satisfied:
        print('FAILURE_ID:S206_DIRTY_RECOVERY_REQUIRES_VERIFIED_OWNED_COMPLETION_BEFORE_WORK')
    assert satisfied

@pytest.mark.cer_assertion('S206_DRAFT_CLEANUP_REQUIRES_MORE_THAN_SHUTDOWN_MARKER_OUTCOME', 'S206_DRAFT_CLEANUP_REQUIRES_MORE_THAN_SHUTDOWN_MARKER_PRESERVED')
def test_cleanup_requires_more_than_shutdown_marker(s36_policy):
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.CoversAllRunningAndLockedWork', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_0 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.CoversAllRunningAndLockedWork', 'S206_S30_STARTUP_CLEANUP:')
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.IgnoresUnconfirmedOrStaleAttachment', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_1 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.IgnoresUnconfirmedOrStaleAttachment', 'S206_S30_STARTUP_CLEANUP:')
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.RequiresEveryDirtyCommitment', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_2 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.RequiresEveryDirtyCommitment', 'S206_S30_STARTUP_CLEANUP:')
    scratch, results = _s36_results()
    run = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.PreservesReadonlyState', "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed_3 = read_observations(run, results, 'PhaseA.Platform.Tests.NodeIdentity.S30StartupOwnedCleanupSelectionTests.PreservesReadonlyState', 'S206_S30_STARTUP_CLEANUP:')
    satisfied = s36_policy["cleanMarkerOnlyEligibility"] == "current-lease" and all(row["satisfied"] for row in (observed_0, observed_1, observed_2, observed_3))
    if not satisfied:
        print('FAILURE_ID:S206_DRAFT_CLEANUP_REQUIRES_MORE_THAN_SHUTDOWN_MARKER')
    assert satisfied



@pytest.mark.cer_assertion(
    "S206_DETACHED_WORK_USES_ROLE_AT_DISPATCH_AND_PUBLISH_BOUNDARY",
    "S206_DETACHED_WORK_USES_ROLE_AT_DISPATCH_AND_PUBLISH_DECISION",
)
def test_detached_work_uses_role_at_dispatch_and_publish():
    """ADR-0061 AD19/20: queued work rechecks production at dispatch and before publishing."""
    scratch, results = _s36_results()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S53DetachedPreviewRoleAtDispatchAndPublication"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observations = read_observations(completed, results, method, "S206_S53_PREVIEW_ROLE:")
    rows = {row["mode"]: row for row in observations}
    if len(observations) != 3 or set(rows) != {
        "current-production", "closed-before-dispatch", "closed-before-publication",
    } or not all(row["admission"] == "queued" and row["before"] == 0 for row in observations):
        raise RuntimeError("The independently admitted preview controls were not all observed")
    current = rows["current-production"]
    dispatch = rows["closed-before-dispatch"]
    publication = rows["closed-before-publication"]
    valid_control = (
        current["productionOpenAtDispatch"] and current["productionOpenAfterExport"]
        and current["Calls"] == 1 and current["ReachedPublicationBoundary"]
        and current["result"] == current["storedResult"] == "succeeded"
        and current["after"] == 4 and current["published"] == 1 and current["staging"] == 0
    )
    if not valid_control:
        raise RuntimeError(f"The ordinary export control did not reach product publication: {current}")
    valid = (
        not dispatch["productionOpenAtDispatch"] and dispatch["Calls"] == 0
        and not dispatch["started"] and dispatch["denial"] == "production_admission_closed"
        and publication["productionOpenAtDispatch"] and publication["Calls"] == 1
        and publication["ReachedPublicationBoundary"] and not publication["productionOpenAfterExport"]
        and publication["denial"] == "production_admission_closed"
        and all(row["after"] == row["published"] == row["staging"] == 0 and
                row["storedResult"] != "succeeded" for row in (dispatch, publication))
    )
    if not valid:
        print("FAILURE_ID:S206_DETACHED_WORK_USES_ROLE_AT_DISPATCH_AND_PUBLISH")
    assert valid, observations

S60_S78_NATIVE_INTAKE = ROOT / "logs/q7r11/s60-s78-intake-a434"
S30_ACTIVE_NATIVE = ROOT / "logs/q7r11/s30-intake-a434"


@lru_cache(maxsize=1)
def s60_current_native_scope():
    """ADR-0061: bind the separate, owned native Runner observation and its cleanup."""
    reference = json.loads((S60_S78_NATIVE_INTAKE / "verified-native-inputs.v1.json").read_bytes())

    def original(ref):
        path = (ROOT / ref["path"]).resolve()
        if not path.is_relative_to(ROOT):
            raise RuntimeError("The native original is outside the verification workspace")
        data = path.read_bytes()
        if sha256(data).hexdigest() != ref["sha256"]:
            raise RuntimeError(f"Native original bytes differ: {ref['path']}")
        return data

    raw = {key: original(item) for key, item in reference["files"].items()}
    archive = original(reference["archive"])
    from io import BytesIO

    with ZipFile(BytesIO(archive)) as package:
        manifest = json.loads(raw["package-manifest.json"])
        if any(package.read(name) != raw[name] for name in (
            "package-manifest.json", "Run-Approved-Native.ps1", "Verify-OwnedCleanup.ps1",
        )):
            raise RuntimeError("The dispatch scripts do not match the bound native test package")
        app = sha256(package.read("app/PhaseA.Platform.dll")).hexdigest()
        probe = sha256(package.read("app/PhaseA.Platform.Tests.dll")).hexdigest()
    native = json.loads(raw["result.json"])
    dispatch = json.loads(raw["dispatch.json"])
    cleanup = json.loads(raw["verified-cleanup.v1.json"])
    test = json.loads(raw["cleanup.json"])
    if (native["candidateAssemblySha256"] != reference["candidate"] or app != reference["candidate"]
        or manifest["candidateAssemblySha256"] != app or dispatch["candidate"] != app
        or probe != reference["witness"] or dispatch["machine"] != native["machine"]
        or native["machine"] != reference["machine"] or native["windows"] != reference["windows"]
        or dispatch["action"] != "single-owned-runner-grant-observation"):
        raise RuntimeError("Native Runner original has a different target, candidate or custody")
    return native, cleanup, test


def s60_scoped_grants(native):
    child = native["observation"]
    access = child["Access"]
    central = {"centralDirectory", "centralConfiguration", "metadataDatabase"}
    rights = {"Read", "Write", "Append", "Delete", "ChangePermissions"}
    return (
        native["launchedRunners"] == 1 and native["runnerExit"] == 0 and native["matchingIdentity"]
        and child["Sid"].startswith("S-1-5-21-") and not child["Administrator"]
        and native["withinJob"] and child["InJob"]
        and native["inheritedNamesExcluded"] and child["PublicControl"]
        and not child["PrivateConfigVariable"] and not child["MetadataVariable"]
        and set(access) == central | {"projectRepository"}
        and all(set(row) == rights for row in access.values())
        and native["centralDenied"] and all(not any(access[name].values()) for name in central)
        and native["normalProjectControl"] and access["projectRepository"]["Read"]
        and access["projectRepository"]["Write"] and not access["projectRepository"]["ChangePermissions"]
    )


def s60_clean_native_grants(cleanup, test):
    return (
        test["testProcessExited"] and test["testExit"] == cleanup["testExit"] == 0
        and cleanup["capturedAccountAbsent"] and cleanup["exactCredentialWindowsResult"] == 1168
        and cleanup["capturedProfileAbsent"] and cleanup["capturedProfileFolderAbsent"]
        and cleanup["fixtureTempAbsent"]
    )


def s60_active_fence_witness(candidate):
    readback = json.loads((S30_ACTIVE_NATIVE / "readback.v1.json").read_bytes())
    raw = {}
    for name in ("active-owned-runners.json", "native-recovery.json", "native-controller.json", "native-cleanup-verified.json"):
        data = (S30_ACTIVE_NATIVE / name).read_bytes()
        if sha256(data).hexdigest() != readback["sourceFilesSha256"][name]:
            raise RuntimeError(f"Native fence observation bytes differ: {name}")
        raw[name] = json.loads(data)
    active, recovery = raw["active-owned-runners.json"], raw["native-recovery.json"]
    controller, cleanup = raw["native-controller.json"], raw["native-cleanup-verified.json"]
    before = {row["RunId"]: row for row in active["before"]}
    after = {row["RunId"]: row for row in recovery["After"]}
    preserved = ("AccountId", "ProjectId", "WorkspaceId", "NodeId", "AccountHome", "Fence")
    followup = recovery["followup"]
    previous = [row for row in before.values() if row["ProjectId"] == followup["ProjectId"]]
    return (
        active["assemblySha256"] == cleanup["candidateAssemblySha256"] == candidate
        and cleanup["machine"] == active["machine"] and controller["controlledServicePid"] == active["servicePid"]
        and controller["successorPid"] == recovery["ServicePid"] != active["servicePid"]
        and controller["cleanShutdown"] and controller["successorExit"] == 0
        and len(before) == len(after) == 2 and before.keys() == after.keys()
        and all(row["Status"] == "running" and row["LockOwner"] == run
                and all(row[field] == after[run][field] for field in preserved)
                and after[run]["Status"] == "failed" and not after[run]["LockOwner"]
                and after[run]["FailureCode"] == "interrupted_by_service_restart"
                for run, row in before.items())
        and len(previous) == 1 and followup["RunId"] not in before and followup["ExitCode"] == 0
        and followup["Fence"] > previous[0]["Fence"] and cleanup["result"] == "passed"
        and all(profile["accountAbsent"] and profile["credentialAbsent"] and profile["profileAbsent"]
                for profile in cleanup["profiles"])
    )


@pytest.mark.cer_assertion(
    "S206_WINDOWS_RUNNER_SAFEGUARDS_NEED_INDEPENDENT_OBSERVATIONS_BOUNDARY",
    "S206_WINDOWS_RUNNER_SAFEGUARDS_NEED_INDEPENDENT_OBSERVATIONS_DECISION",
)
def test_windows_runner_safeguards_need_independent_observations():
    check_windows_acl()
    earlier, _, _ = check_windows_owned_work()
    native, cleanup, test = s60_current_native_scope()
    candidate = native["candidateAssemblySha256"]
    valid = (
        earlier["assembly_sha256"] == candidate and native["result"] == "passed"
        and s60_scoped_grants(native) and s60_clean_native_grants(cleanup, test)
        and s60_active_fence_witness(candidate)
    )
    if not valid:
        print("FAILURE_ID:S206_WINDOWS_RUNNER_SAFEGUARDS_NEED_INDEPENDENT_OBSERVATIONS")
    assert valid


@pytest.mark.cer_assertion(
    "S206_NATIVE_RUNNER_ISOLATION_RETENTION_REQUIRES_CURRENT_MATCHING_EVIDENCE_BOUNDARY",
    "S206_NATIVE_RUNNER_ISOLATION_RETENTION_REQUIRES_CURRENT_MATCHING_EVIDENCE_DECISION",
)
def test_native_runner_isolation_retention_requires_current_matching_evidence():
    retained, _ = check_windows_runner()
    native, cleanup, test = s60_current_native_scope()
    candidate = sha256((ROOT / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest()
    valid = (
        retained["assembly_sha256"] == native["candidateAssemblySha256"] == candidate
        and retained["machine"] == native["machine"] and native["windows"].startswith("Microsoft Windows NT")
        and native["result"] == "passed" and s60_scoped_grants(native) and s60_clean_native_grants(cleanup, test)
    )
    if not valid:
        print("FAILURE_ID:S206_NATIVE_RUNNER_ISOLATION_RETENTION_REQUIRES_CURRENT_MATCHING_EVIDENCE")
    assert valid

@pytest.mark.cer_assertion(
    "S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES_BOUNDARY",
    "S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES_DECISION",
)
def test_runner_and_project_scope_excludes_central_resource_capabilities(s27_grants):
    """ADR-0061 AD14: compare project grant declarations with the actual isolated Windows token."""
    _, declared = s27_grants
    native, cleanup, test = s60_current_native_scope()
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
    candidate = sha256((ROOT / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest()
    valid = (
        allowed_project and native["candidateAssemblySha256"] == candidate
        and native["result"] == "passed" and s60_scoped_grants(native)
        and s60_clean_native_grants(cleanup, test)
    )
    if not valid:
        print("FAILURE_ID:S206_RUNNER_AND_PROJECT_SCOPE_EXCLUDES_CENTRAL_RESOURCE_CAPABILITIES")
    assert valid



@pytest.mark.cer_assertion(
    "S206_RECOVERY_OPENS_ADMISSION_ONLY_AFTER_VERIFIED_CLEANUP_CONTROL",
    "S206_RECOVERY_OPENS_ADMISSION_ONLY_AFTER_VERIFIED_CLEANUP_RESULT",
)
def test_recovery_opens_admission_only_after_verified_cleanup():
    """ADR-0061 AD18: compare retained local admission decisions with a native recovery witness."""
    import hashlib
    import json
    from pathlib import Path

    archive = Path(__file__).resolve().parents[2] / "logs/s5-s44-candidate/native-setting-continuity"

    def read_checked(name, hash_value):
        raw = (archive / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == hash_value
        return raw

    local = json.loads(read_checked(
        "recovery-admission.json", "63dc71a6a76798a6b55c1778ba9be97ef0aefcee904f868f3e452f07e3b16321",
    ))
    native = json.loads(read_checked(
        "recovery-native-readback.json", "45cd601ad74365f677bd83859aacb49bceb6aa530c65a2f809e09b60d4c80468",
    ))
    for name, digest in native["sourceFilesSha256"].items():
        read_checked(name, digest)
    assert local["candidate"] == native["candidateAssemblySha256"] == (
        "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    )
    missing, failed, clean = local["cases"]
    assert missing["control"] == "missing-verification" and missing["calls"] == ["binding"]
    assert missing["blocker"] == "fixture_binding_unverified"
    assert failed["control"] == "failed-cleanup" and failed["calls"] == ["binding", "facades", "cleanup"]
    assert failed["blocker"] == "fixture_cleanup_unverified"
    assert all(not row["opened"] and row["dispatchOffers"] == 0 for row in (missing, failed))
    assert clean["control"] == "verified-cleanup"
    assert clean["calls"] == ["binding", "facades", "cleanup", "consumers"]
    assert clean["blocker"] is None and clean["opened"] and clean["dispatchOffers"] == 1
    assert native["verifiedOriginalRunners"] == native["verifiedRecoveredRuns"] == 2
    assert native["cleanupVerified"] and native["protectedIdentityPreserved"]
    assert (native["originalOutcome"], native["successorOutcome"]) == ("abnormal-exit", "clean-shutdown")
    assert native["followupExitCode"] == 0 and native["followupFence"] > 1


@pytest.mark.cer_assertion(
    "S206_PERMITTED_HOME_ROUTING_REMAINS_IN_ENTRY_MODE_CONTROL",
    "S206_PERMITTED_HOME_ROUTING_REMAINS_IN_ENTRY_MODE_RESULT",
)
def test_permitted_home_routing_remains_in_entry_mode():
    """ADR-0061 AD20/23: ordinary entry routing returns the existing authorized home."""
    from test_node_authority_cer import _s5_read_retained_session, _s5_retained_entry_routing

    result = _s5_retained_entry_routing()
    restarted = _s5_read_retained_session(
        "entry-restart.stdout.log", "52046d22318e13672308cf8e29523c4539ff565472d2f8d7aa998ec5069c8ba6",
        "S5_ENTRY_RESTART_READBACK:",
    )
    assert result["candidate"] == restarted["candidate"]
    home_path_operates = (
        result["sessionStatus"] == 200 and result["noStore"] and result["acceptedBearer"]
        and result["unchangedLegacyIdentityFields"] and result["protectedRoutingMatches"]
        and result["nodeAndHomeMatchSelf"] and result["protectedHome"] == "s5-owned-entry"
        and result["roles"] == ["entry"] and result["productionConsumers"] == 0
        and result["workbenchStatus"] == 403 and result["workbenchCode"] == "role_disabled"
    )
    first, second = restarted["observations"]
    home_stays_assigned = (
        restarted["sameProtectedOwnershipAfterRestart"] and first["instance"] != second["instance"]
        and first["ownership"] == second["ownership"]
        and all(row["ownership"]["homeNodeId"] == row["ownership"]["nodeId"] == "s5-restart-owned-node"
                and row["ownership"]["enabledRoles"] == ["entry"] and row["acceptedBearerLegacySelf"]
                and row["productionConsumers"] == 0 and row["stopped"]
                for row in (first, second))
    )
    if not (home_path_operates and home_stays_assigned):
        print("FAILURE_ID:S206_PERMITTED_HOME_ROUTING_REMAINS_IN_ENTRY_MODE")
    assert home_path_operates and home_stays_assigned


@pytest.mark.cer_assertion(
    "S206_LOGICAL_ENTRY_ROUTE_RETURNS_ONLY_PROTECTED_ROUTING_FACTS_BOUNDARY",
    "S206_LOGICAL_ENTRY_ROUTE_RETURNS_ONLY_PROTECTED_ROUTING_FACTS_DECISION",
)
def test_logical_entry_route_returns_only_protected_routing_facts():
    """ADR-0061 AD23: the logical entry route has no file or production transport dependency."""
    from test_node_authority_cer import _s5_retained_entry_routing
    import re

    observed = _s5_retained_entry_routing()
    purposes = {"loginEndpoint", "workbenchEndpoint", "activeContentOrigin", "activeContentReceivesPlatformSession"}
    routing_contract = (
        observed["sessionStatus"] == 200 and observed["noStore"] and observed["protectedRoutingMatches"]
        and observed["protectedHome"] == "s5-owned-entry" and observed["nodeAndHomeMatchSelf"]
        and observed["roles"] == ["entry"] and observed["productionConsumers"] == 0
        and observed["workbenchStatus"] == 403 and observed["workbenchCode"] == "role_disabled"
        and set(observed["purposeFields"]) == purposes
        and observed["configuredLogin"] == "https://login.example.invalid/sign-in"
        and observed["configuredWorkbench"] == "https://workbench.example.invalid/projects"
        and observed["configuredActiveContent"] == "https://content.example.invalid/"
    )

    source = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    route = re.search(r'app\.MapGet\("/api/session",(?P<handler>.*?)\napp\.Map', source, re.S)
    assert route is not None, "The normal logical entry route was not located"
    handler = route.group("handler")
    allowed_reads = {
        "GetCurrentNodeProjectionAsync", "CurrentRequestContext", "CurrentIdentity", "ReadLocalNodeCapacity",
        "Json", "Ok", "Order", "ToArray",
    }
    calls = set(re.findall(r"\b(\w+)\s*\(", handler)) - {"async", "if"}
    no_unrelated_effects = (
        "GetCurrentNodeProjectionAsync" in calls and calls <= allowed_reads
        and "EndpointPurposes" in handler and "projection.HomeNodeId" in handler
        and "activeContentReceivesPlatformSession = false" in handler
    )
    if not (routing_contract and no_unrelated_effects):
        print("FAILURE_ID:S206_LOGICAL_ENTRY_ROUTE_RETURNS_ONLY_PROTECTED_ROUTING_FACTS")
    assert routing_contract and no_unrelated_effects, sorted(calls - allowed_reads)


@pytest.mark.cer_assertion(
    "S206_PERMITTED_LOGIN_REMAINS_IN_ENTRY_MODE_CONTROL",
    "S206_PERMITTED_LOGIN_REMAINS_IN_ENTRY_MODE_RESULT",
)
def test_permitted_login_remains_in_entry_mode():
    """ADR-0061 AD20/23: successful entry authentication retains the ordinary self identity."""
    from test_node_authority_cer import _s5_retained_entry_routing

    result = _s5_retained_entry_routing()
    root = Path(__file__).resolve().parents[2]
    source = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    _, start, rest = source.partition("var identity = await ResolveIdentityAsync(context, adminAccountId);")
    block, end, _ = rest.partition('context.Items["phasea.identity"] = identity;')
    assert start and end, "The normal entry authentication middleware was not located"
    verified = (
        result["anonymousStatus"] == result["ineligibleStatus"] == 401
        and result["sessionStatus"] == 200 and result["acceptedBearer"]
        and result["unchangedLegacyIdentityFields"] and result["roles"] == ["entry"]
        and result["productionConsumers"] == 0 and result["workbenchStatus"] == 403
        and "StatusCodes.Status401Unauthorized" in block and "IsEntryResponsibility" in block
    )
    if not verified:
        print("FAILURE_ID:S206_PERMITTED_LOGIN_REMAINS_IN_ENTRY_MODE")
    assert verified


def _s5_owned_entry_and_production_observations():
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    evidence = root / "logs/s5-s44-candidate/s5-q7-formal-20261206"
    session_raw = (evidence / "owned-entry-role.stdout").read_bytes()
    production_raw = (evidence / "owned-production-role.json").read_bytes()
    assert sha256(session_raw).hexdigest() == "0de78c76ae0a175940df0767475691f86eafe2b5d07e775b29dcc3e978053059"
    assert sha256(production_raw).hexdigest() == "23a5f0eb5032e56917ef1451a8421d3b4ddff060fc926c7dbe43d483fa6e4524"
    prefix = "S206_S14_ENTRY_READBACK:"
    [entry] = [json.loads(line.removeprefix(prefix)) for line in session_raw.decode("utf-8-sig").splitlines()
               if line.startswith(prefix)]
    control = json.loads(production_raw)
    assert entry["assemblySha256"] == control["candidate"]
    assert control["native"] and control["cleanupVerified"] and control["legacyHttpVerified"]
    return entry, control


@pytest.mark.cer_assertion(
    "S206_ENTRY_ONLY_DENIES_ORDINARY_PROJECT_OPERATION_CONTROL",
    "S206_ENTRY_ONLY_DENIES_ORDINARY_PROJECT_OPERATION_RESULT",
)
def test_entry_only_denies_ordinary_project_operation():
    """ADR-0061 AD20: ordinary cancellation is denied at entry and handled in production."""
    entry, control = _s5_owned_entry_and_production_observations()
    [denied] = [row for row in entry["facades"] if row["name"] == "cancel"]
    executed = control["observations"]["cancel"]
    source = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    gate_at = source.index("!options.ProductionRoleEnabled && !IsEntryResponsibility(context.Request.Path)")
    _, marker, after_gate = source[gate_at:].partition("StatusCodes.Status403Forbidden")
    assert marker
    gate_return = after_gate.index("return;")
    middleware_next = after_gate.index("await next(context)")
    cancel_route = after_gate.index('app.MapPost("/api/runs/{runId}/cancel",')
    valid = (
        denied["status"] == 403 and denied["code"] == "role_disabled" and denied["privateResponse"]
        and entry["countBefore"] == entry["countAfter"] == 1 and entry["retainedUnchanged"]
        and not entry["ordinaryQueueRegistered"] and not entry["runnerRegistered"]
        and gate_return < middleware_next < cancel_route
        and executed["status"] == 200 and executed["body"]["status"] == "cancel"
        and bool(executed["body"]["runId"]) and "no-store" in executed["cacheControl"]
    )
    if not valid:
        print("FAILURE_ID:S206_ENTRY_ONLY_DENIES_ORDINARY_PROJECT_OPERATION")
    assert valid


@pytest.mark.cer_assertion(
    "S206_ALLOWED_ENTRY_OPERATIONS_STAY_IN_THEIR_EXISTING_SCOPES_BOUNDARY",
    "S206_ALLOWED_ENTRY_OPERATIONS_STAY_IN_THEIR_EXISTING_SCOPES_DECISION",
)
def test_allowed_entry_operations_stay_in_their_existing_scopes():
    """ADR-0061 AD20/23: compare observed scoped central roles without issuing new credentials."""
    from test_node_authority_cer import _s5_retained_entry_routing
    from test_node_configuration_cer import _read_frozen_s5_configuration

    entry, _ = _s5_owned_entry_and_production_observations()
    routing = _s5_retained_entry_routing()
    admission = _read_frozen_s5_configuration(
        "admission-controls.json", "b4dac3a08950044da81abb186782931616aaf936e061ee986715576b748ae3ed",
    )
    assert admission["candidate"] == entry["assemblySha256"] == routing["candidate"]
    admin = entry["adminReadback"]
    central_entry = (
        admin["allowedReadStatus"] == 200 and admin["commonReadStatus"] == 403
        and admin["deniedCode"] == "admin_required" and admin["noStore"]
        and routing["sessionStatus"] == 200 and routing["acceptedBearer"]
        and routing["ineligibleStatus"] == 401 and routing["unchangedLegacyIdentityFields"]
        and routing["protectedRoutingMatches"] and routing["nodeAndHomeMatchSelf"]
        and admission["open"]["newAccountAccepted"] and admission["open"]["newHome"] == "s5-local-node"
        and not admission["closed"]["newAccountAccepted"]
        and admission["closed"]["rejection"] == "account_admission_closed"
    )
    absent_production = (
        not any(entry["composition"].values()) and entry["queuedProviders"] == entry["hostedRecovery"] == 0
        and not entry["runnerRegistered"] and not entry["schedulerAnchorOwned"]
        and routing["roles"] == ["entry"] and routing["productionConsumers"] == 0
        and admin["workbenchStatus"] == 403 and admin["workbenchCode"] == "role_disabled"
    )
    if not (central_entry and absent_production):
        print("FAILURE_ID:S206_ALLOWED_ENTRY_OPERATIONS_STAY_IN_THEIR_EXISTING_SCOPES")
    assert central_entry and absent_production


def _s5_retained_trx(name, digest, method, tag):
    from hashlib import sha256
    import xml.etree.ElementTree as ET

    work = Path(__file__).resolve().parents[2] / "logs/s5-s44-candidate/s5-q7-formal-20261206"
    raw = (work / name).read_bytes()
    assert sha256(raw).hexdigest() == digest
    [observed] = [
        match for match in ET.fromstring(raw).findall(".//{*}UnitTestResult")
        if match.attrib.get("testName") == method and match.attrib.get("outcome") == "Passed"
    ]
    [row] = [
        json.loads(line.removeprefix(tag))
        for stdout in observed.findall(".//{*}StdOut")
        for line in (stdout.text or "").splitlines() if line.startswith(tag)
    ]
    return row


@pytest.mark.cer_assertion(
    "S206_ENTRY_ONLY_WORKBENCH_IS_UNAVAILABLE_BUT_SESSION_AND_ROUTE_STAY_BOUNDARY",
    "S206_ENTRY_ONLY_WORKBENCH_IS_UNAVAILABLE_BUT_SESSION_AND_ROUTE_STAY_DECISION",
)
def test_entry_only_workbench_is_unavailable_but_session_and_route_stay():
    """ADR-0061 AD19/20: retained HTTP, typed facade, and ordinary dispatch controls."""
    from test_node_authority_cer import _s5_retained_entry_routing

    entry, production = _s5_owned_entry_and_production_observations()
    routing = _s5_retained_entry_routing()
    denied, enabled = _s5_retained_trx(
        "s5-s51-facade-control.trx", "5cf00da9391183d543e2d681f1ba2cc891de45dcd0593ba2437d6e438690cf7f",
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S51FacadeConstructionObservations",
        "S206_S51_FACADES:",
    )
    current = _s5_retained_trx(
        "s5-s36-current-authority.trx", "289b7285b6b1aa3fcfbb587b20773ffc232d1d698111cfcdccc1e5aa2da252f0",
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36LocalAuthorityAndLifetimeObservations",
        "S206_S36_LOCAL_POLICY:",
    )
    assert current["productAssemblySha256"] == entry["assemblySha256"] == routing["candidate"]
    rows = {row["name"]: row for row in current["rows"]}
    boundaries = {row["name"]: row for row in entry["facades"]}
    entry_denies = (
        set(boundaries) == {"restore", "preview", "package", "cancel"}
        and all(row["status"] == 403 and row["code"] == "role_disabled" and row["privateResponse"]
                for row in boundaries.values())
        and routing["protectedRoutingMatches"] and routing["sessionStatus"] == 200
        and routing["workbenchStatus"] == 403 and routing["workbenchCode"] == "role_disabled"
        and entry["queuedProviders"] == 0 and not any(entry["composition"].values())
        and entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    )
    typed_controls = (
        denied["role"] == "entry" and enabled["role"] == "entry,production"
        and all(denied[k] == "production_role_disabled" and enabled[k] == "constructed"
                for k in ("suppliedPackage", "suppliedReadback"))
        and all(row[key] == "explicit_production_consumers_required"
                for row in (denied, enabled) for key in
                ("noPackageConsumers", "noPackageRunner", "noPackageQueue", "noReadbackConsumers"))
    )
    owned_dispatch = (
        rows["verified"]["callbacks"] == 1 and rows["verified"]["executionDenial"] is None
        and all(rows[key]["callbacks"] == 0 and rows[key]["executionDenial"] is not None
                for key in ("entry", "node", "home"))
        and production["observations"]["cancel"]["status"] == 200
    )
    if not (entry_denies and typed_controls and owned_dispatch):
        print("FAILURE_ID:S206_ENTRY_ONLY_WORKBENCH_IS_UNAVAILABLE_BUT_SESSION_AND_ROUTE_STAY")
    assert entry_denies and typed_controls and owned_dispatch


def _s5_generation_observations():
    work = Path(__file__).resolve().parents[2] / "logs/s5-s44-candidate/s5-q7-formal-20261206"
    raw = (work / "s5-s41-generation-history.stdout").read_bytes()
    assert sha256(raw).hexdigest() == "1fb21fddb9690fbe781d4004a27ff1a57f50d4ea676f83dbb85db50c7e31343f"
    prefix = "S206_S41_RESTORE_LIFECYCLE:"
    [lifecycle] = [json.loads(line.removeprefix(prefix)) for line in raw.decode("utf-8").splitlines()
                   if line.startswith(prefix)]
    active = _s5_retained_trx(
        "s5-s67-generation.trx", "fa97f4ab5823a29b7938b50b7a8656b99389d3d14146e9a123ab23c0e93373f6",
        "PhaseA.Platform.Tests.NodeIdentity.NodePersistenceTests.S67OwnedSnapshotRestorePreservesAuthority",
        "S206_S67_OWNED_RESTORE:",
    )
    return lifecycle, active


@pytest.mark.cer_assertion(
    "S206_PUBLICATION_ACTIVATION_OBSERVE_CURRENT_ROLE_CONTROL",
    "S206_PUBLICATION_ACTIVATION_OBSERVE_CURRENT_ROLE_RESULT",
)
def test_publication_activation_observe_current_role():
    """ADR-0061 AD19/20/21: compare closed preview admission with ordinary activation."""
    entry, production = _s5_owned_entry_and_production_observations()
    lifecycle, active = _s5_generation_observations()
    previews = _s5_retained_trx(
        "s5-s53-publication.trx", "4b1ab0cd0ee0a6d9ef8c62e5443901d9cba90718cd89a3bcf8bbb7623c6db9e0",
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S53DetachedPreviewRoleAtDispatchAndPublication",
        "S206_S53_PREVIEW_ROLE:",
    )
    assert lifecycle["candidate"] == production["candidate"]
    rows = {row["mode"]: row for row in previews}
    allow = rows["current-production"]
    dispatch = rows["closed-before-dispatch"]
    publish = rows["closed-before-publication"]
    closed = (
        allow["Calls"] == allow["published"] == 1 and allow["storedResult"] == "succeeded"
        and dispatch["Calls"] == 0 and not dispatch["productionOpenAtDispatch"]
        and publish["Calls"] == 1 and publish["ReachedPublicationBoundary"] and not publish["productionOpenAfterExport"]
        and all(row["admission"] == "queued" and row["published"] == row["after"] == 0
                and row["denial"] == "production_admission_closed" for row in (dispatch, publish))
    )
    store = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8-sig")
    activation = store.split("public Task ActivateWorkspaceGenerationAsync(", 1)[1].split("public Task<DateTimeOffset?>", 1)[0]
    guard = store.split("internal long DemandCurrentNodeOperation(", 1)[1].split("internal long DemandCurrentNodeControlOperation(", 1)[0]
    activation_current = (
        activation.index("_store.DemandCurrentNodeOperation(") < activation.index("_store.ActivateWorkspaceGenerationAsync(")
        and "requireProduction:true" in guard and lifecycle["noFailedPublication"] and lifecycle["failedPointerUnchanged"]
        and lifecycle["verifiedActivation"] and active["Status"] == "succeeded" and active["newGeneration"]
    )
    mode = {row["name"]: row for row in entry["facades"]}
    denied = entry["retainedUnchanged"] and all(mode[name]["status"] == 403 and mode[name]["code"] == "role_disabled"
                                                for name in ("restore", "preview", "package"))
    if not (closed and activation_current and denied):
        print("FAILURE_ID:S206_PUBLICATION_ACTIVATION_OBSERVE_CURRENT_ROLE")
    assert closed and activation_current and denied


@pytest.mark.cer_assertion(
    "S206_PUBLIC_CONVENTIONS_AND_EVIDENCE_KEEP_BOUNDARIES_BOUNDARY",
    "S206_PUBLIC_CONVENTIONS_AND_EVIDENCE_KEEP_BOUNDARIES_DECISION",
)
def test_public_conventions_and_evidence_keep_boundaries():
    """ADR-0061: preserve HTTP errors, capacity and published generation history."""
    from test_node_configuration_cer import _read_frozen_s5_configuration

    entry, legacy = _s5_owned_entry_and_production_observations()
    lifecycle, active = _s5_generation_observations()
    capacity = _read_frozen_s5_configuration(
        "capacity-readback.json", "4288020f0f0705fd7fc6c5bc3fe79bd274625fa21f0d748535ca592a4105ab13",
    )
    assert capacity["candidate"] == lifecycle["candidate"] == legacy["candidate"]
    statuses = {"busy": (423, "project_busy"), "isolation": (409, "workspace_isolation_unavailable")}
    rows = legacy["observations"]
    errors = all(
        rows[key]["status"] == status and rows[key]["body"]["code"] == code
        and rows[key]["body"]["message"] == "Project version restore was not admitted."
        and bool(rows[key]["body"]["requestId"]) and "no-store" in rows[key]["cacheControl"]
        and set(rows[key]["body"]) == {"code", "message", "requestId"}
        for key, (status, code) in statuses.items()
    ) and all(row["status"] == 403 and row["code"] == "role_disabled" and row["privateResponse"] for row in entry["facades"])
    physical = capacity["capacityRows"]
    single_budget = bool(physical) and all(
        row["physicalNodeIds"] == ["s5-local-node"] and row["capacity"] == physical[0]["capacity"]
        and row["maxConcurrentProjectCreations"] == entry["MaxConcurrentProjectCreations"] for row in physical
    )
    history = (
        lifecycle["failedHistory"] == ["1|request|staging", "2|quarantine|quarantined"]
        and lifecycle["publishedHistory"] == ["1|request|staging", "2|publish|published"]
        and lifecycle["priorAttemptPreserved"] and lifecycle["failedPointerUnchanged"]
        and lifecycle["verifiedActivation"] and lifecycle["failedAttempt"] != lifecycle["successfulAttempt"]
        and active["snapshotMatchesRestored"] and active["historyUnchanged"]
        and active["newGeneration"] and active["currentWorkspaceUnchanged"]
    )
    if not (errors and single_budget and history):
        print("FAILURE_ID:S206_PUBLIC_CONVENTIONS_AND_EVIDENCE_KEEP_BOUNDARIES")
    assert errors and single_budget and history


@pytest.mark.cer_assertion(
    "S206_CREATION_HOST_LIMIT_WAITS_AND_ACCOUNT_LIMIT_REJECTS_BOUNDARY",
    "S206_CREATION_HOST_LIMIT_WAITS_AND_ACCOUNT_LIMIT_REJECTS_DECISION",
)
def test_host_and_account_limits_deny_at_existing_owner_boundaries():
    """ADR-0035 and ADR-0061: host wait and account refusal share the existing limiter."""
    import subprocess
    from tempfile import mkdtemp

    results = Path(mkdtemp(prefix="s24-capacity-", dir=ROOT / "logs"))
    test_class = "PhaseA.Platform.Tests.Projects.ProjectCreationHostQueueTests"
    methods = {
        "FourthAccountWaitsInsteadOfBeingRejectedByAPlatformLimit",
        "CancelledWaitReleasesItsAccountSlot_AndAccountLimitStillApplies",
    }
    filter_expression = "|".join(f"FullyQualifiedName={test_class}.{name}" for name in sorted(methods))
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", filter_expression, "--logger", "trx;LogFileName=capacity.trx",
         "--results-directory", str(results)],
        cwd=ROOT, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=150,
    )
    report = results / "capacity.trx"
    if not report.is_file():
        pytest.fail("Capacity harness did not return TRX: " + completed.stdout[-2000:] + completed.stderr[-1000:])
    trx = ET.parse(report)
    definitions = {
        item.attrib["id"]: (method.attrib["className"].split(",")[0], method.attrib["name"])
        for item in trx.findall(".//{*}UnitTest")
        if (method := item.find("{*}TestMethod")) is not None
    }
    observations = [
        (definitions.get(item.attrib.get("testId")), item.attrib.get("outcome"))
        for item in trx.findall(".//{*}UnitTestResult")
    ]
    assert len(observations) == len(methods)
    assert {key for key, _ in observations} == {(test_class, name) for name in methods}
    assert completed.returncode == 0 and all(outcome == "Passed" for _, outcome in observations), observations



@pytest.fixture(scope="module")
def s24_current_role_boundaries():
    """ADR-0061 AD19/20: observe the named consumers on fresh, owned local fixtures."""
    import os
    import subprocess
    from tempfile import mkdtemp
    from trx_support import read_observations

    cases = (
        (
            "composition",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyCompositionObservations",
            "S206_S24_ENTRY_COMPOSITION:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyCompositionObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "http",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyBrowserAndHttpObservations",
            "S206_S24_ENTRY_HTTP_ROLES:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyBrowserAndHttpObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "workflow",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyWorkflowAndContentObservations",
            "S206_S24_WORKFLOW_AND_CONTENT_ROLES:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyWorkflowAndContentObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "durable",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24OrdinaryDurableAndRunnerAdmissionObservations",
            "S206_S24_DURABLE_RUNNER_ROLES:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24OrdinaryDurableAndRunnerAdmissionObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "creation",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24DirectCreationAndMaintenanceUseCurrentRole",
            "S206_S24_WORKSPACE_ROLE:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24DirectCreationAndMaintenanceUseCurrentRole",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "direct_queue",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24DirectQueueAdmissionUsesCurrentRole",
            "S206_S24_QUEUE_ROLE:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24DirectQueueAdmissionUsesCurrentRole",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "restart",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36EntryRestartObservations",
            "S206_S36_ENTRY_RESTART:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36EntryRestartObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "facades",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S51FacadeConstructionObservations",
            "S206_S51_FACADES:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S51FacadeConstructionObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "preview",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S53DetachedPreviewRoleAtDispatchAndPublication",
            "S206_S53_PREVIEW_ROLE:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S53DetachedPreviewRoleAtDispatchAndPublication",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "queue_shutdown",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.ShutdownAdmissionOrderObservations",
            "S206_S37_SHUTDOWN_ORDER:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.ShutdownAdmissionOrderObservations",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "verified_cleanup",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.VerifiedCleanupAfterShutdown",
            "S206_S34_SHUTDOWN_CLEANUP:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.VerifiedCleanupAfterShutdown",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "failed_cleanup",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.FailedCleanupAfterShutdown",
            "S206_S34_SHUTDOWN_CLEANUP:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
                 "--no-restore", "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.FailedCleanupAfterShutdown",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
    )
    observations = {}
    for label, method, marker, invoke in cases:
        scratch = Path(mkdtemp(prefix="s24-" + label + "-", dir=ROOT / "logs"))
        results = scratch / "results"
        results.mkdir()
        options = {
            "cwd": ROOT,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 150,
            "env": {**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
        }
        observations[label] = read_observations(invoke(options, results), results, method, marker)
    return observations


def _s24_role_expect(condition, failure_id):
    if not condition:
        print("FAILURE_ID:" + failure_id)
    assert condition


def _s24_actual_family_results(rows):
    composition = rows["composition"]
    http = rows["http"]
    workflow = rows["workflow"]
    durable = rows["durable"]
    creation = rows["creation"]
    direct_queue = rows["direct_queue"]
    restart = rows["restart"]
    queue_shutdown = rows["queue_shutdown"]
    verified = rows["verified_cleanup"]
    failed = rows["failed_cleanup"]
    entry_http = http["observed"]
    workflow_roles = workflow["decisions"]
    facades = {row["role"]: row for row in rows["facades"]}
    preview = {row["mode"]: row for row in rows["preview"]}
    retained = restart["baseline"]
    queue_names = {"project-creation", "unkeyed", "prototype-creation", "asset-generation", "web-preview"}
    registered_types = set(composition["checkedProductionTypes"])
    return {
        "entry-identity-and-administration": (
            http["session"] == http["allowedAdmin"] == 200 and http["ordinaryAdminDenied"] == 403
        ),
        "browser-and-project-routes": (
            {name for name, code in entry_http.items() if code == "forbidden"}
            == {"browser-root", "browser-ui", "browser-ui-v2", "browser-project"}
            and all(entry_http[name] == "role_disabled" for name in
                    ("projects-list", "project-read", "chat-send", "workflow-intent", "skill-action"))
            and http["projectsUnchanged"] and http["runsUnchanged"]
        ),
        "project-creation": (
            entry_http["project-create"] == "role_disabled" and http["projectsUnchanged"]
            and creation["creationDenied"] and creation["entrySeederCalls"] == 0
            and "ProjectCreationService" in registered_types and not composition["registered"]
        ),
        "initialization-maintenance-and-recovery": (
            not composition["productionRecoveryRegistered"]
            and {"ProjectInitializationService", "ProjectWorkspaceMaintenanceService"} <= registered_types
            and not composition["registered"]
            and creation["entryMaintenanceDenied"] and creation["authorizedSeederCalls"] == 1
            and len(restart["observations"]) == 2 and restart["afterRestart"] == retained
            and all(row["session"] == 200 and row["snapshot"] == retained for row in restart["observations"])
        ),
        "queue-overloads-and-shutdown": (
            direct_queue["entryDenials"] == direct_queue["ordinaryControlAdmissions"] == 4
            and direct_queue["entryCallbacks"] == 0 and direct_queue["ordinaryControlCallbacks"] == 2
            and set(composition["keyedQueues"]) == {"prototype-creation", "asset-generation", "web-preview"}
            and not composition["registeredKeyed"]
            and queue_shutdown["positiveCount"] == len(queue_names)
            and queue_shutdown["waitingAfterSeal"] == dict.fromkeys(queue_names, 1)
            and set(queue_shutdown["cancellationObserved"]) == set(queue_shutdown["newAdmissionsDenied"]) == queue_names
            and not queue_shutdown["waitingStarts"]
            and {row["family"] for row in queue_shutdown["outcomes"]} == queue_names
            and all(row["running"] == row["waiting"] == "cancelled" for row in queue_shutdown["outcomes"])
        ),
        "workflow-chat-gdd-and-skills": (
            set(workflow_roles) == {
                "workflow-run", "workflow-queue", "workflow-gdd", "workflow-repair", "workflow-validate",
                "workflow-validate-skeleton", "workflow-progress", "quick-fix", "ui-optimization",
                "iteration-goal", "feedback-iteration", "gdd-create", "gdd-read", "gdd-outline-read",
                "gdd-outline-export", "question-form", "skill-action", "chat", "route-artifacts",
            }
            and set(workflow_roles.values()) == {"production_role_disabled"}
            and workflow["fixtureDatabaseUnchanged"]
            and all(workflow[name] == 0 for name in ("seederCalls", "runnerCalls", "modelCalls", "networkCalls"))
            and {"Chapter2BootstrapService", "PrototypeWorkflowService", "ChatService"} <= registered_types
            and not composition["registered"]
        ),
        "artifact-and-route-readback": (
            all(entry_http[name] == "role_disabled" for name in ("run-read", "chat-history", "workflow-read"))
            and workflow_roles["route-artifacts"] == "production_role_disabled" and workflow["ownedRouteReadControl"]
            and facades["entry"]["suppliedReadback"] == "production_role_disabled"
            and facades["entry,production"]["suppliedReadback"] == "constructed"
        ),
        "package-tickets-and-detached-preview": (
            all(entry_http[name] == "role_disabled" for name in
                ("package-create", "package-list", "package-preview", "package-download-ticket", "asset-preview-ticket"))
            and facades["entry"]["suppliedPackage"] == "production_role_disabled"
            and facades["entry,production"]["suppliedPackage"] == "constructed"
            and preview["current-production"]["result"] == "succeeded"
            and preview["current-production"]["published"] == 1
            and preview["closed-before-dispatch"]["Calls"] == 0
            and not preview["closed-before-dispatch"]["started"]
            and preview["closed-before-publication"]["ReachedPublicationBoundary"]
            and all(preview[name]["denial"] == "production_admission_closed"
                    and preview[name]["published"] == preview[name]["after"] == 0
                    for name in ("closed-before-dispatch", "closed-before-publication"))
        ),
        "durable-publication-and-restore": (
            all(entry_http[name] == "role_disabled" for name in ("snapshot", "snapshot-restore", "package-restore"))
            and durable["ownedSnapshotControl"] and durable["ownedLeaseRetained"]
            and durable["fixturePathsAndBytesUnchanged"] and durable["readbackCalls"] == 0
            and all(durable[name] == "production_admission_closed" for name in
                    ("snapshot", "restore", "versionRestore", "activation"))
            and queue_shutdown["publicationClosed"] and queue_shutdown["retainedPublications"] == ["completed.txt"]
        ),
        "runner-entry-and-owned-admission": (
            durable["dispatch"] == 403
            and {"IHostedProcessRunner", "IProjectRunnerProvisioner"} <= registered_types
            and not composition["registered"]
        ),
        "cancellation-and-verified-cleanup": (
            entry_http["run-cancel-ordinary"] == "role_disabled" and http["retainedRunUnchanged"]
            and restart["cancellation"] == "Cancelled" and restart["signalled"]
            and all(row["pending"] and row["newAdmissionDenied"] and row["status"] == "cancel"
                    and row["signalled"] and row["cleanupCalls"] == 1 for row in (verified, failed))
            and not verified["queueHeld"] and not verified["durableHold"] and verified["clean"]
            and failed["queueHeld"] and failed["durableHold"] and not failed["clean"]
        ),
    }


@pytest.mark.cer_assertion(
    "S206_AC04_REQUIRES_OBSERVED_ROLE_CLOSURE_FOR_ACTUAL_CONSUMER_INVENTORY_BOUNDARY",
    "S206_AC04_REQUIRES_OBSERVED_ROLE_CLOSURE_FOR_ACTUAL_CONSUMER_INVENTORY_DECISION",
)
def test_ac04_requires_observed_role_closure_for_actual_consumer_inventory(s24_current_role_boundaries):
    """ADR-0061 AD19/20: pair each declared consumer family with fresh runtime decisions."""
    required = (
        "Program.cs", "browser", "ProjectCreationService", "ProjectInitializationService",
        "ProjectCreationRunnerQueue", "PrototypeWorkflowService", "ArtifactReadbackService",
        "ProjectPackageService", "HandleDurableWorkspaceOperationAsync", "HostedProcessRunner",
        "RunCancellationService",
    )
    source = (ROOT / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    table = source.split("## Existing consumer families\n", 1)[1].split("## Role operation matrix", 1)[0]
    owners = [line.split("|")[1] for line in table.splitlines() if line.startswith("| `")]
    families = _s24_actual_family_results(s24_current_role_boundaries)
    missing = [name for name, passed in families.items() if not passed]
    _s24_role_expect(
        len(owners) == len(required) == len(families)
        and all(owner.lower() in row.lower() or (owner == "browser" and "HTTP route" in row)
                for owner, row in zip(required, owners))
        and not missing,
        "S206_AC04_REQUIRES_OBSERVED_ROLE_CLOSURE_FOR_ACTUAL_CONSUMER_INVENTORY",
    )


@pytest.mark.cer_assertion(
    "S206_ENTRY_ONLY_REJECTS_ALL_ACTUAL_PRODUCTION_CONSUMER_PATH_CLASSES_BOUNDARY",
    "S206_ENTRY_ONLY_REJECTS_ALL_ACTUAL_PRODUCTION_CONSUMER_PATH_CLASSES_DECISION",
)
def test_entry_only_rejects_all_actual_production_consumer_path_classes(s24_current_role_boundaries):
    """ADR-0061 AD20: keep entry/admin controls and exclude ordinary producers."""
    rows = s24_current_role_boundaries
    coverage = _s24_actual_family_results(rows)
    compatibility = rows["workflow"]["rejectedConstructors"]
    _s24_role_expect(
        rows["composition"]["entryRole"] and rows["composition"]["health"] == 200
        and not rows["composition"]["registered"] and not rows["composition"]["registeredKeyed"]
        and set(compatibility) == {
            "quick-fix", "ui-optimization", "iteration-goal", "feedback-iteration",
            "prototype-command", "chapter2-bootstrap", "artifact-readback", "project-package", "web-preview",
        }
        and set(compatibility.values()) == {"explicit_production_consumers_required"}
        and all(coverage.values()),
        "S206_ENTRY_ONLY_REJECTS_ALL_ACTUAL_PRODUCTION_CONSUMER_PATH_CLASSES",
    )



@pytest.fixture(scope="module")
def s76_maintenance():
    return _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S76GuardedMaintenanceObservations",
        "S206_S76_MAINTENANCE:",
    )


@pytest.mark.cer_assertion(
    "S206_ENTRY_ONLY_MAINTENANCE_HAS_NO_WORKSPACE_OR_SUCCESS_EFFECT_BOUNDARY",
    "S206_ENTRY_ONLY_MAINTENANCE_HAS_NO_WORKSPACE_OR_SUCCESS_EFFECT_DECISION",
)
def test_entry_only_maintenance_has_no_workspace_or_success_effect(s76_maintenance):
    """ADR-0061 AD19/20: central metadata maintenance has its own effect boundary."""
    entry, production = s76_maintenance["entry"], s76_maintenance["production"]
    _s24_role_expect(
        entry["startupHealth"] == 200 and entry["sameAdmin"]
        and entry["limitBefore"] != entry["limitAfter"] == entry["configuredLimit"]
        and entry["afterStartup"] == entry["before"]
        and entry["orphanAfter"] == entry["before"][0] == "running"
        and entry["bootstrapAfterDispatch"] == entry["before"][1] == "initial"
        and entry["previewAfter"] == entry["before"][2] == "queued"
        and entry["directSeedCount"] == entry["totalSeedCount"] == entry["recovered"] == entry["processCalls"] == 0
        and entry["retainedArtifacts"]
        and production["sameAdmin"] and production["limitAfter"] == production["configuredLimit"]
        and production["directSeedCount"] > 0 and production["orphanAfter"] == "absent"
        and production["previewAfter"] == "failed" and production["recovered"] == 1
        and production["retainedArtifacts"] and production["processCalls"] == 0,
        "S206_ENTRY_ONLY_MAINTENANCE_HAS_NO_WORKSPACE_OR_SUCCESS_EFFECT",
    )


@pytest.mark.cer_assertion(
    "S206_SEEDING_AND_RECOVERY_REGISTRATION_REQUIRE_PRODUCTION_BOUNDARY",
    "S206_SEEDING_AND_RECOVERY_REGISTRATION_REQUIRE_PRODUCTION_DECISION",
)
def test_seeding_and_recovery_registration_require_production(s76_maintenance):
    """ADR-0061 AD19/20: pair the real entry composition with actual guarded service calls."""
    entry, production = s76_maintenance["entry"], s76_maintenance["production"]
    registered = _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyCompositionObservations",
        "S206_S24_ENTRY_COMPOSITION:",
    )
    denials = {
        "seed": "production_role_disabled",
        "bootstrap-dispatch": "production_role_disabled",
        "interrupted-initialization": "production_role_disabled",
        "stale-initialization": "production_role_disabled",
        "interrupted-run": "production-role",
        "background-recovery": "production_role_disabled",
    }
    _s24_role_expect(
        registered["entryRole"] and registered["health"] == 200
        and {"IProjectWorkspaceSeeder", "ProjectWorkspaceMaintenanceService",
             "ProjectInitializationService", "Chapter2BootstrapService"} <= set(registered["checkedProductionTypes"])
        and not registered["registered"] and not registered["productionRecoveryRegistered"]
        and entry["decisions"] == denials
        and production["decisions"] == dict.fromkeys(denials, "admitted")
        and production["bootstrapOriginalCompletion"] == production["bootstrapAfterDispatch"] == "succeeded"
        and production["totalSeedCount"] > production["directSeedCount"] > 0
        and production["recovered"] == 1 and production["previewAfter"] == "failed",
        "S206_SEEDING_AND_RECOVERY_REGISTRATION_REQUIRE_PRODUCTION",
    )


_S44_BROWSER_EVIDENCE = ROOT / "logs/pr32-closure13/browser"
_S44_BROWSER_ASSEMBLY = ROOT / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"


def _s44_read_pinned(path, expected):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == expected, path
    return raw


def _s44_browser_evidence():
    record = json.loads(_s44_read_pinned(_S44_BROWSER_EVIDENCE / "formal-browser-input.v1.json", "5f0afbeb830e0768f31b803c7a358b9cb6d71571aa6ccbd1e8313cfeb2b0604a"))
    _s44_read_pinned(_S44_BROWSER_ASSEMBLY, record["candidate"])
    native = json.loads(_s44_read_pinned(ROOT / record["nativeServerResult"], record["nativeSha256"]))
    caller = json.loads(_s44_read_pinned(_S44_BROWSER_EVIDENCE / "caller.json", record["callerSha256"]))
    assert native["candidate"] == caller["candidate"] == record["candidate"]
    assert native["native"] and native["cleanupVerified"] and native["legacyHttpVerified"] and native["testExit"] == 0
    assert caller == record["caller"] and caller["originalServerSha256"] == record["nativeSha256"]
    return record, native, caller


def _s44_entry_evidence(candidate):
    result = json.loads(_s44_read_pinned(_S44_BROWSER_EVIDENCE / "formal-entry-input.v1.json", "cbfe6579faeefb200f5db2236c00ca214ee452a9bca7198d6e7e8a9c61c69c01"))
    assert result["candidate"] == candidate
    from xml.etree import ElementTree
    trx = ElementTree.fromstring(_s44_read_pinned(ROOT / result["entryTrx"], result["entryTrxSha256"]))
    [fact] = trx.findall(".//{*}UnitTestResult")
    assert fact.attrib["outcome"] == "Passed"
    assert fact.attrib["testName"].endswith("S24EntryOnlyBrowserAndHttpObservations")
    [stdout] = fact.findall(".//{*}StdOut")
    prefix = "S206_S24_ENTRY_HTTP_ROLES:"
    [entry] = [json.loads(line[len(prefix):]) for line in stdout.text.splitlines() if line.startswith(prefix)]
    return result, entry


@pytest.mark.cer_assertion(
    "S206_COMPATIBLE_CALLER_OBSERVES_ORIGINAL_ERROR_AND_NO_STORE_BOUNDARY",
    "S206_COMPATIBLE_CALLER_OBSERVES_ORIGINAL_ERROR_AND_NO_STORE_DECISION",
)
def test_compatible_caller_observes_original_error_and_no_store():
    _, native, caller = _s44_browser_evidence()
    assert caller["currentCaller"] == "RenderDownloads/restorePackage"
    assert [(row["name"], row["status"], row["problem"]) for row in caller["observations"]] == [
        ("busy", 423, "project_busy"), ("isolation", 409, "workspace_isolation_unavailable"),
    ]
    for row in caller["observations"]:
        response = native["observations"][row["name"]]
        assert response["status"] == row["status"] and response["body"]["code"] == row["problem"]
        assert set(response["body"]) == {"code", "message", "requestId"}
        assert "no-store" in response["cacheControl"].lower() and row["noStore"]
        assert row["mappedOriginalMessage"] and row["pendingCleared"] and row["recoveryPolls"] == 0


@pytest.mark.cer_assertion(
    "S206_EXISTING_BROWSER_AND_API_CONTRACTS_HAVE_MATCHING_TARGETED_REGRESSIONS_BOUNDARY",
    "S206_EXISTING_BROWSER_AND_API_CONTRACTS_HAVE_MATCHING_TARGETED_REGRESSIONS_DECISION",
)
def test_existing_browser_and_api_contracts_have_matching_targeted_regressions():
    record, native, caller = _s44_browser_evidence()
    from xml.etree import ElementTree
    trx = ElementTree.fromstring(_s44_read_pinned(_S44_BROWSER_EVIDENCE / "results/browser-contract.trx", record["browserTrxSha256"]))
    cases = {r.attrib["testName"].rsplit(".", 1)[-1]: r.attrib["outcome"] for r in trx.findall(".//{*}UnitTestResult")}
    assert cases == {
        "RenderShell_RefreshProjectsDoesNotClearPersistedTokenOnSessionFailure": "Passed",
        "RenderShell_RestoresStoredTokenThroughLoadingStateOnPageRefresh": "Passed",
        "Program_StaticFilesCannotShortCircuitApiAuthAndNoStoreMiddleware": "Passed",
    }
    _, entry = _s44_entry_evidence(record["candidate"])
    assert (entry["session"], entry["allowedAdmin"], entry["ordinaryAdminDenied"]) == (200, 200, 403)
    assert entry["observed"]["browser-ui"] == "forbidden"
    assert entry["observed"]["package-restore"] == "role_disabled" and entry["retainedRunUnchanged"]
    assert native["observations"]["cancel"]["status"] == 200
    assert {row["status"] for row in caller["observations"]} == {409, 423}
    assert all(row["noStore"] and row["mappedOriginalMessage"] for row in caller["observations"])


@pytest.mark.cer_assertion(
    "S206_ORDINARY_UNAVAILABLE_AND_ENTRY_DENIAL_USE_DISTINCT_ORIGINAL_STATUSES_BOUNDARY",
    "S206_ORDINARY_UNAVAILABLE_AND_ENTRY_DENIAL_USE_DISTINCT_ORIGINAL_STATUSES_DECISION",
)
def test_ordinary_unavailable_and_entry_denial_use_distinct_original_statuses():
    record, native, _ = _s44_browser_evidence()
    result, entry = _s44_entry_evidence(record["candidate"])
    assert result["entryPackageRestore"] == {"status": 403, "error": "role_disabled", "noStoreAssertedByTest": True}
    assert entry["observed"]["package-restore"] == "role_disabled"
    assert entry["retainedRunUnchanged"] and entry["projectsUnchanged"] and entry["runsUnchanged"]
    unavailable = native["observations"]["isolation"]
    assert result["nativeSha256"] == record["nativeSha256"]
    assert result["normalPackageRestoreUnavailable"] == unavailable
    assert unavailable["status"] == 409 and unavailable["body"]["code"] == "workspace_isolation_unavailable"
    assert set(unavailable["body"]) == {"code", "message", "requestId"}
    assert "no-store" in unavailable["cacheControl"].lower()


@pytest.mark.cer_assertion(
    "S206_ROLE_CONSUMER_COVERAGE_REQUIRES_EVERY_DISCOVERED_FAMILY_BOUNDARY",
    "S206_ROLE_CONSUMER_COVERAGE_REQUIRES_EVERY_DISCOVERED_FAMILY_DECISION",
)
def test_role_consumer_coverage_requires_every_discovered_family(
    s24_current_role_boundaries, local_runner_fence_observation,
):
    """ADR-0061 AD19/20: verify the bounded role inventory and inherited controls."""
    from test_node_persistence_cer import (
        test_restore_attempt_remains_append_only_until_verified_publication as check_generation,
    )

    failure = "S206_ROLE_CONSUMER_COVERAGE_REQUIRES_EVERY_DISCOVERED_FAMILY"
    rows = s24_current_role_boundaries
    scope = (
        ("Program.cs", "entry-identity-and-administration"),
        ("HTTP route", "browser-and-project-routes"),
        ("ProjectCreationService", "project-creation"),
        ("ProjectInitializationService", "initialization-maintenance-and-recovery"),
        ("ProjectCreationRunnerQueue", "queue-overloads-and-shutdown"),
        ("PrototypeWorkflowService", "workflow-chat-gdd-and-skills"),
        ("ArtifactReadbackService", "artifact-and-route-readback"),
        ("ProjectPackageService", "package-tickets-and-detached-preview"),
        ("HandleDurableWorkspaceOperationAsync", "durable-publication-and-restore"),
        ("HostedProcessRunner", "runner-entry-and-owned-admission"),
        ("RunCancellationService", "cancellation-and-verified-cleanup"),
    )
    requirements = (ROOT / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    table = requirements.split("## Existing consumer families\n", 1)[1].split("## Role operation matrix", 1)[0]
    owners = [line.split("|")[1] for line in table.splitlines() if line.startswith("| `")]
    observed = _s24_actual_family_results(rows)
    scope_matches = (
        len(owners) == len(scope)
        and all(owner in line for line, (owner, _) in zip(owners, scope))
        and observed.keys() == {family for _, family in scope}
    )
    _s24_role_expect(scope_matches and all(observed.values()), failure)

    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    representative_routes = (
        ("browser-root", "Get", "/", "forbidden"),
        ("browser-ui", "Get", "/ui", "forbidden"),
        ("browser-ui-v2", "Get", "/ui-v2", "forbidden"),
        ("browser-project", "Get", "/projects/{projectId}", "forbidden"),
        ("chat-send", "Post", "/api/projects/{projectId}/chat", "role_disabled"),
        ("workflow-intent", "Post", "/api/projects/{projectId}/workflow-route/intent", "role_disabled"),
        ("snapshot-restore", "Post", "/api/projects/{projectId}/restores", "role_disabled"),
        ("run-read", "Get", "/api/runs/{runId}", "role_disabled"),
        ("run-cancel-ordinary", "Post", "/api/runs/{runId}/cancel", "role_disabled"),
    )
    _s24_role_expect(
        all(
            f'app.Map{method}("{path}",' in program and rows["http"]["observed"].get(name) == denial
            for name, method, path, denial in representative_routes
        ),
        failure,
    )
    lease = local_runner_fence_observation
    before, current = lease["firstLease"], lease["secondLease"]
    _s24_role_expect(
        lease["firstAcquired"] and lease["blockedByExistingOwner"] and lease["released"]
        and lease["secondAcquired"] and lease["stoppingDenied"] and lease["stillHeld"]
        and before is not None and current is not None
        and 0 < before["Fence"] < current["Fence"]
        and lease["persistedLease"] == current,
        failure,
    )
    try:
        check_generation()
    except AssertionError:
        print("FAILURE_ID:" + failure)
        raise


@pytest.mark.cer_assertion(
    "S206_CHANGED_CONSUMER_INVENTORY_INCLUDES_APPLICABLE_NEGATIVE_AND_RECOVERY_CONTROLS_BOUNDARY",
    "S206_CHANGED_CONSUMER_INVENTORY_INCLUDES_APPLICABLE_NEGATIVE_AND_RECOVERY_CONTROLS_DECISION",
)
def test_changed_consumer_inventory_includes_applicable_negative_and_recovery_controls(
    s24_current_role_boundaries,
):
    """ADR-0061 AD19/20/21: bind distinct controls to the four changed owners."""
    from test_node_persistence_cer import s67_original

    rows = s24_current_role_boundaries
    entry = rows["http"]
    restart = rows["restart"]
    _, native_http = _s5_owned_entry_and_production_observations()
    production = native_http["observations"]

    policy = s67_original("fence")
    policy_cases = {row["name"]: row for row in policy["rows"]}
    recovered = s67_original("restart")
    direct_queue = rows["direct_queue"]
    shutdown = rows["queue_shutdown"]
    durable = rows["durable"]
    restore, restored = _s5_generation_observations()

    checks = {
        "Program.cs": (
            entry["session"] == entry["allowedAdmin"] == 200
            and entry["ordinaryAdminDenied"] == 403
            and entry["observed"]["snapshot-restore"] == "role_disabled"
            and entry["retainedRunUnchanged"]
            and production["cancel"]["status"] == 200
            and production["cancel"]["body"]["status"] == "cancel"
            and production["busy"]["status"] == 423
            and production["busy"]["body"]["code"] == "project_busy"
            and production["isolation"]["status"] == 409
            and production["isolation"]["body"]["code"] == "workspace_isolation_unavailable"
            and all("no-store" in value["cacheControl"].lower() for value in production.values())
        ),
        "PhaseAMetadataStore.cs": (
            policy["existingLockPreserved"]
            and policy["firstLease"]["Fence"] < policy["secondLease"]["Fence"]
            and policy_cases["verified"]["callbacks"] == 1
            and all(policy_cases[name]["leaseDenial"] and policy_cases[name]["callbacks"] == 0
                    for name in ("node", "home"))
            and len(restart["observations"]) == 2
            and all(item["session"] == 200 and item["deniedWithoutContext"] == 401
                    and item["snapshot"] == restart["baseline"] for item in restart["observations"])
            and restart["afterRestart"] == restart["baseline"]
            and recovered["currentOwner"] == "eligible" and recovered["recovered"] == 1
            and recovered["missingLease"] == "current-lease"
            and recovered["heldUnchanged"] and recovered["lockReleased"]
        ),
        "HeavyRunnerQueueService.cs": (
            direct_queue["ordinaryControlAdmissions"] == 4 and direct_queue["ordinaryControlCallbacks"] == 2
            and direct_queue["entryDenials"] == 4 and direct_queue["entryCallbacks"] == 0
            and shutdown["positiveCount"] == 5 and not shutdown["waitingStarts"]
            and len(shutdown["outcomes"]) == 5
            and all(item["running"] == item["waiting"] == "cancelled" for item in shutdown["outcomes"])
            and set(shutdown["cancellationObserved"]) == set(shutdown["newAdmissionsDenied"])
            == {item["family"] for item in shutdown["outcomes"]}
        ),
        "RestoreService.cs": (
            durable["restore"] == durable["versionRestore"] == "production_admission_closed"
            and durable["fixturePathsAndBytesUnchanged"] and durable["ownedLeaseRetained"]
            and durable["readbackCalls"] == 0
            and restored["Status"] == "succeeded" and restored["snapshotMatchesRestored"]
            and restored["routeRecovery"] == {
                "eligibleControl": True, "missingEvidenceDenied": True, "deniedEffects": 0,
            }
            and restored["historyUnchanged"] and restored["fixtureLockReleased"]
            and restored["processCalls"] == 0
            and restore["failedQuarantined"] and restore["noFailedPublication"]
            and restore["failedPointerUnchanged"] and restore["verifiedActivation"]
            and restore["priorAttemptPreserved"] and restore["candidate"] == native_http["candidate"]
        ),
    }
    missing = [owner for owner, observed in checks.items() if not observed]
    _s24_role_expect(not missing, "S206_CHANGED_CONSUMER_INVENTORY_INCLUDES_APPLICABLE_NEGATIVE_AND_RECOVERY_CONTROLS")


def _s11_queue_gate_problems(observation):
    modes = {"current", "entry-only", "other-node"}
    families = {"project-creation", "unkeyed", "prototype-creation", "asset-generation", "web-preview"}
    overloads = {
        "execute": (1, 1, 0),
        "execute-start-context": (2, 1, 0),
        "execute-authorized": (3, 1, 1),
        "enter": (1, 0, 0),
        "try-enter": (1, 0, 0),
    }
    rows = observation["observed"]
    identities = {(row["mode"], row["family"], row["overload"]) for row in rows}
    expected = {(mode, family, overload) for mode in modes for family in families for overload in overloads}
    if identities != expected or len(rows) != len(expected):
        raise RuntimeError(f"Missing or duplicate S11 queue observations: {expected - identities}")
    problems = []
    for row in rows:
        mode, family, overload = row["mode"], row["family"], row["overload"]
        if mode == "current":
            allowed = row["denial"] is None and (
                row["result"], row["callbacks"], row["dispatchChecks"]
            ) == overloads[overload]
        else:
            allowed = (
                row["denial"] == {"entry-only": "production_role_disabled", "other-node": "node_binding_unavailable"}[mode]
                and row["result"] is None
                and row["callbacks"] == row["dispatchChecks"] == 0
            )
        if not allowed or any(row[name] for name in (
            "alternateDuringCallback", "alternateQueued", "selectedDepth",
        )):
            problems.append((mode, family, overload, row))
    if not observation["databaseUnchanged"]:
        problems.append("queue controls changed the owned fixture database")
    return problems


@pytest.mark.cer_assertion(
    "S206_ACTUAL_CONSUMER_FAMILIES_APPLY_THE_SAME_CURRENT_GATE_CONTROL",
    "S206_ACTUAL_CONSUMER_FAMILIES_APPLY_THE_SAME_CURRENT_GATE_RESULT",
)
def test_actual_consumer_families_apply_the_same_current_gate(s24_current_role_boundaries):
    """ADR-0061 AD20/21: current consumers retain normal owned work and deny before protected effects."""
    import os
    import subprocess
    from tempfile import mkdtemp
    from trx_support import read_observations

    source = (ROOT / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8-sig")
    inventory = source.split("## Existing consumer families\n", 1)[1].split("## Role operation matrix", 1)[0]
    declared = [line.split("|")[1] for line in inventory.splitlines() if line.startswith("| `")]
    families = {
        "entry-identity-and-administration": "PhaseA.Platform/Program.cs",
        "browser-and-project-routes": "HTTP route",
        "project-creation": "ProjectCreationService.CreateProjectAsync",
        "initialization-maintenance-and-recovery": "ProjectInitializationService",
        "queue-overloads-and-shutdown": "HeavyRunnerQueueService.ExecuteAsync",
        "workflow-chat-gdd-and-skills": "PrototypeWorkflowService",
        "artifact-and-route-readback": "ArtifactReadbackService",
        "package-tickets-and-detached-preview": "ProjectPackageService",
        "durable-publication-and-restore": "HandleDurableWorkspaceOperationAsync",
        "runner-entry-and-owned-admission": "HostedProcessRunner.RunAsync",
        "cancellation-and-verified-cleanup": "RunCancellationService",
    }
    observed = _s24_actual_family_results(s24_current_role_boundaries)
    if len(declared) != len(families) or observed.keys() != families.keys() or not all(
        owner in row for owner, row in zip(families.values(), declared)
    ):
        raise RuntimeError("S11 consumer inventory changed or an actual consumer boundary is unobserved.")

    cases = (
        (
            "queue",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11QueueOwnerAdmissionMatrix",
            "S206_S11_QUEUE_OWNER_MATRIX:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
                 "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11QueueOwnerAdmissionMatrix",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "publication",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11DetachedRestorePublicationBoundary",
            "S206_S11_RESTORE_PUBLICATION_GATE:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
                 "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11DetachedRestorePublicationBoundary",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
        (
            "activation",
            "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate",
            "S206_S11_RESTORE_ACTIVATION_GATE:",
            lambda options, results: subprocess.run(
                ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
                 "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate",
                 "--logger", "trx", "--results-directory", str(results)],
                shell=False, **options,
            ),
        ),
    )
    native = {}
    for key, method, marker, invoke in cases:
        scratch = Path(mkdtemp(prefix=f"s11-{key}-", dir=ROOT / "logs"))
        results = scratch / "results"
        results.mkdir()
        options = {
            "cwd": ROOT, "capture_output": True, "text": True,
            "encoding": "utf-8", "errors": "replace", "timeout": 150,
            "env": {**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
        }
        native[key] = read_observations(invoke(options, results), results, method, marker)

    problems = [name for name, passed in observed.items() if not passed]
    problems.extend(_s11_queue_gate_problems(native["queue"]))
    publications = {row["mode"]: row for row in native["publication"]}
    if len(native["publication"]) != 2 or publications.keys() != {"current", "production-stopping"}:
        raise RuntimeError("S11 requires one ordinary publication and one ordinary shutdown observation.")
    if not all(row["reachedAfterStaging"] and row["checks"] == 2 for row in publications.values()):
        raise RuntimeError("S11 restore fixtures did not reach the publication decision after staging.")

    current, stopping = publications["current"], publications["production-stopping"]
    if not (
        current["decision"] == "Published" and current["published"] and not current["stopping"]
        and stopping["decision"] == "Quarantined" and stopping["failure"]
        and stopping["stopping"] and not stopping["published"]
        and all(row["originalUnchanged"] and row["activeProjectUnchanged"] and row["ownedLeaseRetained"]
                for row in publications.values())
    ):
        problems.append(("restore publication", publications))

    activation = native["activation"]
    denied = {row["mode"]: row for row in activation["denied"]}
    if len(activation["denied"]) != 2 or denied.keys() != {"production-stopping", "other-node"}:
        raise RuntimeError("S11 requires actual shutdown and mismatched-node activation observations.")
    if not (
        activation["committedStatus"] == "succeeded"
        and all(activation[name] for name in (
            "currentActivated", "ownedWorkspaceRetained", "activeReceiptObserved", "released", "contentUnchanged",
        ))
        and denied["production-stopping"]["refusal"] == "production_admission_closed"
        and all(row["refusal"] and all(row[name] for name in (
            "workspaceUnchanged", "runUnchanged", "activationUnchanged", "leaseRetained", "contentUnchanged",
        )) for row in denied.values())
    ):
        problems.append(("restore activation", activation))

    if problems:
        print("FAILURE_ID:S206_ACTUAL_CONSUMER_FAMILIES_APPLY_THE_SAME_CURRENT_GATE")
    assert not problems, problems


@pytest.mark.cer_assertion(
    "S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD_BOUNDARY",
    "S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD_DECISION",
)
def test_protected_publication_keeps_original_owner_and_current_guard():
    """ADR-0061 AD19/20: Run the existing S29 verification for this acceptance."""
    from test_node_authority import test_protected_publication_keeps_original_owner_and_current_guard as verify

    verify()


@pytest.mark.cer_assertion(
    "S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE_BOUNDARY",
    "S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE_DECISION",
)
def test_disabled_role_denies_stale_admitted_publish_and_activate():
    """ADR-0061 AD19/20: Run the existing S29 verification for this acceptance."""
    from test_node_authority import test_disabled_role_denies_stale_admitted_publish_and_activate as verify

    verify()


@pytest.mark.cer_assertion(
    "S206_DISPATCH_USES_CURRENT_FACTS_AFTER_ORDINARY_WAIT_BOUNDARY",
    "S206_DISPATCH_USES_CURRENT_FACTS_AFTER_ORDINARY_WAIT_DECISION",
)
def test_dispatch_uses_current_facts_after_ordinary_wait(tmp_path):
    """ADR-0061 AD19/20: the real queue rechecks current authorization before ordinary work."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S43DispatchUsesCurrentFactsAfterOrdinaryWait"
    results = tmp_path / "s43-trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S43DispatchUsesCurrentFactsAfterOrdinaryWait",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=".", shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    rows = read_observations(completed, results, case, "S206_S43_DISPATCH_CURRENT:")
    denials = {
        "matching": None,
        "role": "production_admission_closed",
        "home": "current_node_authority_required",
        "project": "project_ownership_mismatch",
        "node": "node_binding_unavailable",
    }
    assert len(rows) == len(denials) and {row["mode"] for row in rows} == set(denials)
    for row in rows:
        mode = row["mode"]
        allowed = mode == "matching"
        passed = (
            row["waitingCount"] == 1
            and row["denial"] == denials[mode]
            and row["result"] == (1 if allowed else None)
            and row["beforeCheck"] == row["beforeCall"] == int(allowed)
            and row["drained"] is True
            and row["homeUnchanged"] is True
            and row["ownerMatches"] is (mode != "project")
            and row["projectRemoved"] is (mode == "project")
        )
        if not passed:
            print("FAILURE_ID:S206_DISPATCH_USES_CURRENT_FACTS_AFTER_ORDINARY_WAIT")
        assert passed, row


@pytest.mark.cer_assertion(
    "S206_CREATION_AND_IMPORT_GATE_BEFORE_ORDINARY_ADMISSION_BOUNDARY",
    "S206_CREATION_AND_IMPORT_GATE_BEFORE_ORDINARY_ADMISSION_DECISION",
)
def test_creation_and_import_gate_before_ordinary_admission(tmp_path):
    """ADR-0061 AD19/20: compare ordinary allowed and denied creation/import admission."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S3OrdinaryCreationAndImportAdmission"
    results = tmp_path / "s3-admission-trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S3OrdinaryCreationAndImportAdmission",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=".", shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    row = read_observations(completed, results, case, "S206_S3_CREATION_ADMISSION:")
    assert row["imported"] == "succeeded" and row["codexCalls"] == 1
    assert row["ownedProject"] and row["matchedPhysicalOwner"] and row["retainedAfterHttp"]
    assert row["createRoleDenial"] == row["importRoleDenial"] == "role_disabled"
    expected = {"role": "production_role_disabled", "home": "current_node_authority_required",
                "node": "node_binding_unavailable"}
    assert len(row["decisions"]) == len(expected) and {item["mode"] for item in row["decisions"]} == set(expected)
    for item in row["decisions"]:
        passed = (item["deniedCreation"] == item["deniedImport"] == expected[item["mode"]]
                  and item["effectsUnchanged"] and item["capacityStillAvailable"])
        if not passed:
            print("FAILURE_ID:S206_CREATION_AND_IMPORT_GATE_BEFORE_ORDINARY_ADMISSION")
        assert passed, item


@pytest.mark.cer_assertion(
    "S206_PROJECT_CREATION_OBSERVES_CURRENT_ROLE_CONTROL",
    "S206_PROJECT_CREATION_OBSERVES_CURRENT_ROLE_RESULT",
)
def test_project_creation_observes_current_role(tmp_path):
    """ADR-0061 AD20: stop ordinary queued creation when production closes."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S3OrdinaryCreationAfterHostWait"
    results = tmp_path / "s3-role-trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S3OrdinaryCreationAfterHostWait",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=".", shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    rows = read_observations(completed, results, case, "S206_S3_CREATION_WAIT:")
    control, closed, _ = rows
    assert control["mode"] == "connected" and closed["mode"] == "role-closed"
    assert control["succeeded"] and control["ownerMatches"] and control["projectDelta"] == 1
    assert control["seedCalls"] == control["provisionCalls"] == 1
    passed = (closed["denial"] == "production_admission_closed"
              and closed["projectDelta"] == closed["runDelta"] == 0
              and closed["seedCalls"] == closed["provisionCalls"] == 0
              and closed["workspaceUnchanged"] and closed["slotReleased"] and not closed["succeeded"])
    if not passed:
        print("FAILURE_ID:S206_PROJECT_CREATION_OBSERVES_CURRENT_ROLE")
    assert passed, closed


@pytest.mark.cer_assertion(
    "S206_ORDINARY_CREATION_PRESERVES_DISCONNECT_CANCELLATION_BOUNDARY",
    "S206_ORDINARY_CREATION_PRESERVES_DISCONNECT_CANCELLATION_DECISION",
)
def test_ordinary_creation_preserves_disconnect_cancellation(tmp_path):
    """ADR-0061 AD20: validate the route token wiring and ordinary service cancellation."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S3OrdinaryCreationAfterHostWait"
    results = tmp_path / "s3-disconnect-trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter",
         "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S3OrdinaryCreationAfterHostWait",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=".", shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    rows = read_observations(completed, results, case, "S206_S3_CREATION_WAIT:")
    control, _, disconnected = rows
    assert control["mode"] == "connected" and disconnected["mode"] == "disconnected"
    assert control["succeeded"] and control["ownerMatches"] and control["slotReleased"]
    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    route = program.split('app.MapPost("/api/projects",', 1)[1].split("\napp.Map", 1)[0]
    assert "CancellationToken cancellationToken" in route
    assert "projects.CreateProjectAsync(CurrentAccountId(context), request, cancellationToken)" in route
    passed = (disconnected["cancelled"] and disconnected["slotReleased"] and disconnected["workspaceUnchanged"]
              and disconnected["projectDelta"] == disconnected["runDelta"] == 0
              and disconnected["seedCalls"] == disconnected["provisionCalls"] == 0
              and disconnected["denial"] is None and not disconnected["succeeded"])
    if not passed:
        print("FAILURE_ID:S206_ORDINARY_CREATION_PRESERVES_DISCONNECT_CANCELLATION")
    assert passed, disconnected



@pytest.mark.cer_assertion(
    "S206_NATIVE_LAUNCH_USES_CURRENT_APPROVED_LOCAL_PROJECT_CONTEXT_BOUNDARY",
    "S206_NATIVE_LAUNCH_USES_CURRENT_APPROVED_LOCAL_PROJECT_CONTEXT_DECISION",
)
def test_native_launch_uses_current_approved_local_project_context():
    """ADR-0061 AD14/19/20: verify the owned Windows Runner and current local policy evidence."""
    from test_s68_current_runner_policy_cer import (
        test_native_launch_uses_current_approved_local_project_context as verify_current,
    )

    verify_current()



@pytest.mark.cer_assertion(
    "S206_EACH_ROUTE_FAMILY_DEMANDS_ROLE_AND_PHYSICAL_OWNER_BOUNDARY",
    "S206_EACH_ROUTE_FAMILY_DEMANDS_ROLE_AND_PHYSICAL_OWNER_DECISION",
)
def test_each_route_family_demands_role_and_physical_owner(tmp_path):
    """ADR-0061: verify retained ordinary HTTP route and admission observations."""
    from test_s26_recovery import test_each_route_family_demands_role_and_physical_owner as verify_current

    verify_current(tmp_path)


@pytest.mark.cer_assertion(
    "S206_WORKFLOW_SERVICES_CHECK_ACTIVE_OWNER_BEFORE_WORK_BOUNDARY",
    "S206_WORKFLOW_SERVICES_CHECK_ACTIVE_OWNER_BEFORE_WORK_DECISION",
)
def test_workflow_services_check_active_owner_before_work(tmp_path):
    """ADR-0061: verify retained ordinary service-boundary observations."""
    from test_s26_recovery import test_workflow_services_check_active_owner_before_work as verify_current

    verify_current(tmp_path)



@pytest.mark.cer_assertion(
    "S206_WORKSPACE_RESTORE_RECHECKS_AFTER_EACH_PHASE_CONTROL",
    "S206_WORKSPACE_RESTORE_RECHECKS_AFTER_EACH_PHASE_RESULT",
)
def test_workspace_restore_rechecks_after_each_phase(tmp_path_factory):
    """ADR-0061: verify retained authority checks at the restore phase boundaries."""
    from test_s10_current_recovery_planned import test_workspace_restore_rechecks_after_each_phase as verify_current

    verify_current(tmp_path_factory)
