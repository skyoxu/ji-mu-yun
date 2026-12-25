"""Validate the two retained Windows continuity fixtures against the unified build."""
import json
from hashlib import sha256
from pathlib import Path
import pytest
from test_node_configuration_cer import s14_scope

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "logs/pr32-7a1810e17/paired-pr32"
RAW = BASE / "raw"


def verified_inputs(label):
    contents = (BASE / "test-inputs.json").read_bytes()
    assert sha256(contents).hexdigest() == "c29b2be7689d52caf5e057f505ebd89fb0bd7fb89a6c9194e1e31d9ba8e13522"
    hashes = json.loads(contents)
    for name, expected in hashes.items():
        path = (ROOT / name).resolve()
        assert path.is_relative_to(ROOT) and sha256(path.read_bytes()).hexdigest() == expected, name
    manifest = json.loads((RAW / label / "package-manifest.json").read_bytes())
    candidate = hashes["logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll"]
    assert manifest["slice"] == label and manifest["userHost"] == "CHATGPT"
    assert manifest["assemblySha256"] == manifest["files"]["app/PhaseA.Platform.dll"] == candidate
    assert json.loads((RAW / label / "fixture-input.json").read_bytes())["Candidate"] == candidate
    names = {Path(k).name: v for k, v in hashes.items() if (ROOT / k).parent == RAW / label}
    names.pop("package-manifest.json")
    if label == "S15":
        names.pop("fixture-input.json")
    return dict(files=names, candidateAssemblySha256=candidate), hashes


@pytest.fixture
def joint_migration_witness():
    """ADR-0061: read the bound Windows migration and clean reopen observations."""
    import hashlib
    import json

    root = Path(__file__).resolve().parents[2]
    intake = RAW / "S42-S91"
    binding, hashes = verified_inputs("S42-S91")
    package = json.loads((intake / "package-manifest.json").read_bytes())
    cleanup = json.loads((intake / "cleanup.json").read_bytes())
    manifest = dict(files=binding["files"], candidate=binding["candidateAssemblySha256"],
                    machine=package["userHost"], databaseRetained=cleanup["fixtureDatabaseRetained"],
                    registrationVerified=cleanup["registered"])
    inputs = dict(candidate_sha256=package["assemblySha256"],
                  fixture_source_sha256="20aaa09e58d113ceedbb72b68032c60401233c0e318edee25b0dce29321c3b2e",
                  source_owners={n: h for n, h in hashes.items() if not n.startswith("logs/")})
    package = {"candidateAssemblySha256": package["assemblySha256"]}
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
    assert digest((ROOT / "logs/s206-q8-gap-audit-01/paired/S42-S91/Program.cs").read_bytes()) == inputs["fixture_source_sha256"]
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

@pytest.mark.cer_assertion(
    "S206_SAME_HOST_NORMAL_EXISTING_PROJECT_AND_RUNNER_BEHAVIOR_REMAIN_USABLE_BOUNDARY",
    "S206_SAME_HOST_NORMAL_EXISTING_PROJECT_AND_RUNNER_BEHAVIOR_REMAIN_USABLE_DECISION",
)
def test_same_host_normal_existing_project_and_runner_behavior_remain_usable():
    from hashlib import sha256
    import json

    root = Path(__file__).resolve().parents[2]
    evidence = RAW / "S15"
    binding, _ = verified_inputs("S15")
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

@pytest.mark.cer_assertion("S206_ENTRY_ONLY_CANNOT_DISPATCH_RUNNER_WORK_CONTROL",
                           "S206_ENTRY_ONLY_CANNOT_DISPATCH_RUNNER_WORK_RESULT")
def test_entry_only_cannot_dispatch_runner_work(s14_scope):
    _, entry, _, _, _, _ = s14_scope
    actions = {row["name"]: row for row in entry["facades"]}
    assert all(actions[name]["status"] == 403 and actions[name]["code"] == "role_disabled"
               for name in ("package", "preview"))
    assert entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    assert entry["queuedProviders"] == 0 and not entry["ordinaryQueueRegistered"] and not entry["runnerRegistered"]
    directory = RAW / "S15"
    binding, _ = verified_inputs("S15")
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

