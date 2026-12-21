"""ADR-0061 AD18: validate the current owned scheduler evidence against the retained acceptance assertions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest


ROOT = Path(__file__).resolve().parents[2]
TASK = ROOT / "logs/s206-unified-recovery-01"
CANDIDATE = "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
S16_QUEUE_FAMILIES = {"project-creation", "unkeyed", "prototype-creation", "asset-generation", "web-preview"}
S16_WAITING_OVERLOADS = {"execute", "execute-with-start", "execute-authorized", "enter"}


def read_verified(root, reference):
    path = (root / reference["path"]).resolve(strict=True)
    assert path.is_relative_to(root)
    data = path.read_bytes()
    assert sha256(data).hexdigest() == reference["sha256"], reference["path"]
    return data


@pytest.fixture
def s16_current_queue_observations():
    data = read_verified(TASK, {
        "path": "s16-s4-binding-intake/s16-observations.v1.json",
        "sha256": "3a387b810d4d29c6b56449190c5668a2bd7be5b8680b54e26f07045a01c0c2ed",
    })
    evidence = json.loads(data)
    assert evidence["candidate"] == CANDIDATE
    for witness in evidence["witnesses"].values():
        for key, reference in witness.items():
            if key != "applicable_current_receipt_needs_formal_readback":
                read_verified(ROOT, reference)
    return evidence["observations"]


def read_s39_current_observations():
    root = TASK / "s39-current-replay"
    evidence = json.loads(read_verified(root, {
        "path": "verified-current-observations.v1.json",
        "sha256": "3e73831c273d976dc0ea2afcf6ceacfc6ced1acfee80161063cc5c389ec3016e",
    }))
    assert evidence["candidate"] == evidence["product"]["sha256"] == CANDIDATE
    read_verified(root, evidence["product"])
    read_verified(root, evidence["test_assembly"])
    cases = {"post_exit": json.loads(read_verified(root, evidence["post_exit"]))}
    for case, witness in evidence["witnesses"].items():
        for key in ("source", "trace", "exit"):
            read_verified(root, witness[key])
        report = ElementTree.fromstring(read_verified(root, witness["trx"]))
        (result,) = report.findall(".//{*}UnitTestResult")
        (definition,) = report.findall(".//{*}UnitTest")
        method = definition.find("{*}TestMethod")
        assert method is not None
        assert witness["method"] == method.get("className", "").split(",")[0] + "." + method.get("name", "")
        assert result.get("testId") == definition.get("id") and result.get("outcome") == "Passed"
        prefix = witness["marker"]
        (cases[case],) = (
            json.loads(line.strip()[len(prefix):])
            for stdout in result.findall(".//{*}StdOut")
            for line in (stdout.text or "").splitlines()
            if line.strip().startswith(prefix)
        )
    return cases


@pytest.mark.cer_assertion(
    "S206_EVERY_QUEUE_ADMISSION_OVERLOAD_USES_CURRENT_POLICY_BOUNDARY",
    "S206_EVERY_QUEUE_ADMISSION_OVERLOAD_USES_CURRENT_POLICY_DECISION",
)
def test_every_queue_admission_overload_uses_current_policy(s16_current_queue_observations):
    observed = s16_current_queue_observations
    effects = observed["admission"]
    overloads = S16_WAITING_OVERLOADS | {"try-enter"}
    expected = {
        "ordinary-owner": None,
        "entry-role": "production_role_disabled",
        "absent-local-project": "project_ownership_mismatch",
    }
    assert len(effects) == 75 and {(r["family"], r["overload"], r["label"]) for r in effects} == {
        (family, overload, state)
        for family in S16_QUEUE_FAMILIES for overload in overloads for state in expected
    }
    for row in effects:
        assert row["denial"] == expected[row["label"]]
        assert row["Allowed"] == int(row["label"] == "ordinary-owner")
        assert row["Callbacks"] == int(row["label"] == "ordinary-owner" and row["overload"] == "execute-authorized")

    keyed = observed["keyed"]
    assert keyed["databaseUnchanged"]
    decisions = {"current": None, "entry-only": "production_role_disabled", "other-node": "node_binding_unavailable"}
    actual_names = (overloads - {"execute-with-start"}) | {"execute-start-context"}
    assert len(keyed["observed"]) == 75
    assert {(r["mode"], r["family"], r["overload"]) for r in keyed["observed"]} == {
        (mode, family, overload) for mode in decisions for family in S16_QUEUE_FAMILIES for overload in actual_names
    }
    for row in keyed["observed"]:
        allowed = row["mode"] == "current"
        assert row["denial"] == decisions[row["mode"]]
        expected_result = {"execute-start-context": 2, "execute-authorized": 3}.get(row["overload"], 1)
        assert row["result"] == (expected_result if allowed else None)
        assert row["alternateDuringCallback"] == row["alternateQueued"] == row["selectedDepth"] == 0
        assert row["callbacks"] == int(allowed and row["overload"].startswith("execute"))
        assert row["dispatchChecks"] == int(allowed and row["overload"] == "execute-authorized")


@pytest.mark.cer_assertion(
    "S206_EVERY_QUEUE_DISPATCH_OVERLOAD_USES_CURRENT_POLICY_BOUNDARY",
    "S206_EVERY_QUEUE_DISPATCH_OVERLOAD_USES_CURRENT_POLICY_DECISION",
)
def test_every_queue_dispatch_overload_uses_current_policy(s16_current_queue_observations):
    observed = s16_current_queue_observations
    expected = {
        "current": None,
        "role-stopping": "production_admission_closed",
        "fixture-project-removed": "project_ownership_mismatch",
    }
    dispatch = observed["dispatch"]
    assert len(dispatch) == 60 and {(r["family"], r["overload"], r["mode"]) for r in dispatch} == {
        (family, overload, state)
        for family in S16_QUEUE_FAMILIES for overload in S16_WAITING_OVERLOADS for state in expected
    }
    for row in dispatch:
        assert row["queuedBeforeRelease"] == 1 and not row["runningAtEnd"] and row["queuedAtEnd"] == 0
        assert row["denial"] == expected[row["mode"]]
        assert row["Allowed"] == int(row["mode"] == "current")
        assert row["Callbacks"] == int(row["mode"] == "current" and row["overload"] == "execute-authorized")

    selected = {r["mode"]: r for r in observed["dispatch-node"] if r["phase"] == "dispatch"}
    for alternative, denial in {
        "projection-home-changed": "current_node_authority_required",
        "local-binding-missing": "node_binding_unavailable",
    }.items():
        row = selected[alternative]
        assert row["observedWaiting"] == 1 and row["earlierOwner"]
        assert row["denial"] == denial
        assert row["authorizationCalls"] == row["workCalls"] == row["waitingAtEnd"] == row["remoteHttpStarts"] == 0

    # TryEnter has no asynchronous resume, but its acquisition must still deny
    # each independent closed role and other-node control in the same inventory.
    immediate = [r for r in observed["keyed"]["observed"] if r["overload"] == "try-enter"]
    assert len(immediate) == 15
    for row in immediate:
        assert row["result"] == (1 if row["mode"] == "current" else None)
        assert row["selectedDepth"] == 0


@pytest.mark.cer_assertion(
    "S206_CLOSED_ADMISSION_STOPS_ALL_ORDINARY_QUEUE_POLLING_BOUNDARY",
    "S206_CLOSED_ADMISSION_STOPS_ALL_ORDINARY_QUEUE_POLLING_DECISION",
)
def test_closed_admission_stops_all_ordinary_queue_polling(s16_current_queue_observations):
    observed = s16_current_queue_observations
    rows = observed["closure"]
    assert len(rows) == 5 and {r["family"] for r in rows} == S16_QUEUE_FAMILIES
    for row in rows:
        assert row["admittedBeforeClose"] == 1 and row["invokedAfterClose"] == 0
        assert row["queueDrained"] and row["rejectedNewRequest"] == "production_admission_closed"
    shutdown = observed["retained"]
    assert shutdown["positiveCount"] == 5 and not shutdown["waitingStarts"]
    assert set(shutdown["newAdmissionsDenied"]) == set(shutdown["cancellationObserved"]) == S16_QUEUE_FAMILIES
    assert shutdown["waitingAfterSeal"] == {family: 1 for family in S16_QUEUE_FAMILIES}
    assert len(shutdown["outcomes"]) == 5
    assert {r["family"]: (r["running"], r["waiting"]) for r in shutdown["outcomes"]} == {
        family: ("cancelled", "cancelled") for family in S16_QUEUE_FAMILIES
    }
    assert shutdown["publicationClosed"] and shutdown["retainedPublications"] == ["completed.txt"]


@pytest.mark.cer_assertion(
    "S206_ALL_NAMED_FAMILY_PATHS_APPLY_CURRENT_PRODUCTION_ROLE_BOUNDARY",
    "S206_ALL_NAMED_FAMILY_PATHS_APPLY_CURRENT_PRODUCTION_ROLE_DECISION",
)
def test_all_named_family_paths_apply_current_production_role(s16_current_queue_observations):
    observed = s16_current_queue_observations
    entry = observed["entry"]
    assert entry["entryRole"] and entry["health"] == 200 and not entry["productionRecoveryRegistered"]
    assert {"ProjectCreationRunnerQueue", "HeavyRunnerQueueService", "IHostedProcessRunner",
            "ProjectPackageRestoreService", "IProjectRunnerProvisioner"} <= set(entry["checkedProductionTypes"])
    assert set(entry["keyedQueues"]) == {"prototype-creation", "asset-generation", "web-preview"}
    assert not entry["registered"] and not entry["registeredKeyed"]
    live = observed["http"]
    assert live["session"] == live["allowedAdmin"] == 200 and live["ordinaryAdminDenied"] == 403
    browser = {"browser-root", "browser-ui", "browser-ui-v2", "browser-project"}
    ordinary = {"projects-list", "project-create", "project-read", "chat-send", "chat-history", "workflow-read",
                "workflow-intent", "skill-action", "snapshot", "snapshot-restore", "package-list", "package-create",
                "package-restore", "package-preview", "package-download-ticket", "asset-preview-ticket", "run-read",
                "run-cancel-ordinary"}
    assert live["observed"] == dict.fromkeys(browser, "forbidden") | dict.fromkeys(ordinary, "role_disabled")
    assert live["retainedRunUnchanged"] and live["projectsUnchanged"] and live["runsUnchanged"]
    direct = observed["direct"]
    expected_direct = {
        "workflow-run", "workflow-queue", "workflow-gdd", "workflow-repair", "workflow-validate",
        "workflow-validate-skeleton", "workflow-progress", "quick-fix", "ui-optimization", "iteration-goal",
        "feedback-iteration", "gdd-create", "gdd-read", "gdd-outline-read", "gdd-outline-export",
        "question-form", "skill-action", "chat", "route-artifacts",
    }
    fallback = {"quick-fix", "ui-optimization", "iteration-goal", "feedback-iteration", "prototype-command",
                "chapter2-bootstrap", "artifact-readback", "project-package", "web-preview"}
    assert direct["decisions"] == dict.fromkeys(expected_direct, "production_role_disabled")
    assert direct["rejectedConstructors"] == dict.fromkeys(fallback, "explicit_production_consumers_required")
    assert direct["ownedRouteReadControl"] and direct["fixtureDatabaseUnchanged"]
    assert direct["seederCalls"] == direct["runnerCalls"] == direct["modelCalls"] == direct["networkCalls"] == 0

    restart = observed["restart"]
    assert restart["unchangedAfter"] and [r["restart"] for r in restart["observations"]] == [1, 2]
    for row in restart["observations"]:
        assert row["unchangedDuring"] and row["ordinarySessionStatus"] == 200
        assert {item["Type"]: item["Status"] for item in row["classes"]} == {
            "chapter2-bootstrap": "running", "project-tdd": "queued", "project-web-preview": "running",
        }
        assert row["artifacts"] == row["locks"] == 0
    delayed = {r["mode"]: r for r in observed["detached"]}
    assert set(delayed) == {"current-production", "closed-before-dispatch", "closed-before-publication"}
    assert delayed["current-production"]["published"] == delayed["current-production"]["Calls"] == 1
    assert not delayed["closed-before-dispatch"]["started"]
    assert delayed["closed-before-dispatch"]["Calls"] == 0
    for mode in ("closed-before-dispatch", "closed-before-publication"):
        row = delayed[mode]
        assert row["denial"] == "production_admission_closed"
        assert row["published"] == row["after"] == row["staging"] == 0


@pytest.mark.cer_assertion(
    "S206_QUEUE_OVERLOADS_REVALIDATE_AT_ADMISSION_AND_DISPATCH_CONTROL",
    "S206_QUEUE_OVERLOADS_REVALIDATE_AT_ADMISSION_AND_DISPATCH_RESULT",
)
def test_queue_overloads_revalidate_at_admission_and_dispatch(s16_current_queue_observations):
    observed = s16_current_queue_observations
    test_every_queue_admission_overload_uses_current_policy(observed)
    test_every_queue_dispatch_overload_uses_current_policy(observed)
    assert {row["family"] for row in observed["dispatch"] if row["Allowed"] == 1} == S16_QUEUE_FAMILIES
    assert all(row["alternateDuringCallback"] == row["alternateQueued"] == 0 for row in observed["keyed"]["observed"])
    assert all(row["queuedBeforeRelease"] == 1 and row["queuedAtEnd"] == 0 for row in observed["dispatch"])

    cleanup = read_s39_current_observations()
    verified, unverified = cleanup["complete"], cleanup["unverified"]
    assert verified["drainVerified"] is True and unverified["drainVerified"] is False
    for result, complete in ((verified, True), (unverified, False)):
        phases = {row["phase"]: row for row in result["observations"]}
        waiting = phases["ordinary-task-completed"]
        assert waiting["childCleanupHeld"] and waiting["durableCommitment"] and waiting["dirty"]
        after = phases["publication-completed-and-marker-read"]
        assert after["queueDrained"] is complete
        assert after["childCleanupHeld"] is (not complete)
        assert after["durableCommitment"] is (not complete)
    assert cleanup["post_exit"]["fixture"] == cleanup["owner"]["fixtureResource"]
    assert cleanup["post_exit"]["testHostExited"] and cleanup["post_exit"]["reopenAfterExit"]


@pytest.mark.cer_assertion(
    "S206_EVERY_QUEUE_FAMILY_CHECKS_CURRENT_ROLE_CONTROL",
    "S206_EVERY_QUEUE_FAMILY_CHECKS_CURRENT_ROLE_RESULT",
)
def test_every_queue_family_checks_current_role(s16_current_queue_observations):
    observed = s16_current_queue_observations
    test_every_queue_admission_overload_uses_current_policy(observed)
    test_every_queue_dispatch_overload_uses_current_policy(observed)
    test_closed_admission_stops_all_ordinary_queue_polling(observed)
    test_all_named_family_paths_apply_current_production_role(observed)
    opened = {(row["family"], row["overload"]) for row in observed["admission"] if row["Allowed"] == 1}
    closed = {(row["family"], row["overload"]) for row in observed["admission"]
              if row["denial"] == "production_role_disabled" and row["Allowed"] == row["Callbacks"] == 0}
    assert opened == closed == {
        (family, overload) for family in S16_QUEUE_FAMILIES for overload in S16_WAITING_OVERLOADS | {"try-enter"}
    }
    assert set(observed["retained"]["newAdmissionsDenied"]) == S16_QUEUE_FAMILIES
    assert all(value == "role_disabled" for route, value in observed["http"]["observed"].items()
               if route in {"project-create", "workflow-intent", "package-preview"})
    detached = {row["mode"]: row for row in observed["detached"]}
    assert detached["current-production"]["result"] == "succeeded"
    assert detached["closed-before-dispatch"]["Calls"] == detached["closed-before-dispatch"]["published"] == 0


@pytest.mark.cer_assertion(
    "S206_VERIFIED_CLEANUP_PRECEDES_RECORDED_CLEAN_AND_RELEASE_BOUNDARY",
    "S206_VERIFIED_CLEANUP_PRECEDES_RECORDED_CLEAN_AND_RELEASE_DECISION",
)
def test_verified_cleanup_precedes_recorded_clean_and_release():
    current = read_s39_current_observations()
    for case, unverified in (("complete", False), ("unverified", True)):
        observation = current[case]
        assert observation["failChildCleanup"] is unverified and observation["childProcessStarted"] is False
        assert observation["drainVerified"] == (not unverified)
        phases = ("admission-closed", "ordinary-task-completed", "child-cleanup-returned",
                  "publication-completed-and-marker-read")
        assert tuple(row["phase"] for row in observation["observations"]) == phases
        for index, row in enumerate(observation["observations"]):
            drained = index >= 2 and not unverified
            clean = index == 3 and not unverified
            assert row["dirty"] == (not clean) and row["schedulerReady"] == clean
            assert row["queueDrained"] == drained
            assert row["childCleanupHeld"] == row["durableCommitment"] == (not drained)
    owner = current["owner"]
    assert owner["usedInstalledLock"] is False
    assert [(row["phase"], row["persisted"], row["retained"], row["open"])
            for row in owner["observations"]] == [
        ("work-pending", False, True, True),
        ("verified-drain", False, True, True),
        ("clean-marker-persisted", True, True, True),
    ]
    release = current["post_exit"]
    assert release["fixture"] == owner["fixtureResource"]
    assert release["testHostExited"] and release["reopenAfterExit"]
