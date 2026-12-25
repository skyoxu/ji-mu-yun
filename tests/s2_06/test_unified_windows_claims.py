"""Current S77 controls, backed by original S14, S36 and process lifetime observations."""
from pathlib import Path, PureWindowsPath
from hashlib import sha256
from zipfile import ZipFile
import json
import xml.etree.ElementTree as ET
import pytest
from test_unified_runner_controls import verify_lifetime, verify_runner
from test_node_role_closure_cer import LOCK, event

ROOT = Path(__file__).resolve().parents[2]
INPUTS = ROOT / "logs/pr32-7a1810e17/s77-current/test-inputs.v1.json"

def native_inputs():
    assert sha256(INPUTS.read_bytes()).hexdigest() == "97e0a477ee6fd7e6b953f0fd74ce81bd5923e6cedde4c8269389f46bcc94b521"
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
    verify_lifetime(index["assembly_sha256"])
    verify_runner(index["assembly_sha256"], reviewed["source_machine"])
    assert json.loads(raw["runner_original"])["approvedCase"] == json.loads(raw["runner"])["test"]
    assert json.loads(raw["worker_result"])["observations"] == json.loads(raw["worker"])["observations"]
    assert json.loads(originals["summary.json"])["expectedZipSha256"] == manifest["zip_sha256"]
    return index, raw, originals, events, launch

def check_windows_runner():
    index, raw, _, events, _ = native_inputs()
    run = json.loads(raw["runner"])
    assert run["candidate"] == index["native_candidate"]
    assert run["assembly_sha256"] == index["assembly_sha256"]
    assert run["environment"] == event(events, "device")["details"]["os"]["Caption"] and run["environment"].removeprefix("Microsoft ").startswith("Windows") and run["machine"]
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

