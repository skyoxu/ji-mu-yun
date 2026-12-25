"""ADR-0061: verify per-family S61 dequeue evidence against frozen original artifacts."""

from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree


ROOT = Path.cwd()
SUPPLEMENTAL = (
    {
        "path": "logs/t/s61safe01/verified-s61-dequeue-observations.v1.json",
        "sha256": "f1f513327b9a6c23dd715a789d2feba024d88eb044674ca1dc60d081d1a89e27",
    },
    {
        "path": "logs/t/s61safe01/PlanningProbe/verified-iteration-planning-owner-dequeue.v1.json",
        "sha256": "8d9b9b2383e9576cd34e1af0f59c24390d1a5d306a651a1320321b85fd2d3b20",
    },
)
CANDIDATE = "48afe29fbc2c23821f5ab7b7751480af792eac2943347f4b0219233fcec161fc"
MARKER = "S61_OWNED_DEQUEUE_OBSERVATION:"


def verified_bytes(pin):
    path = (ROOT / pin["path"]).resolve(strict=True)
    assert path.is_relative_to(ROOT)
    data = path.read_bytes()
    assert sha256(data).hexdigest() == pin["sha256"], path
    return data


def read_original_observations(evidence, sources):
    assert evidence["formal_q7"] is False
    assert evidence["candidate"]["sha256"] == CANDIDATE
    verified_bytes(evidence["candidate"])
    verified_bytes(evidence["test_assembly"])
    for source in sources:
        if source["path"] == "PhaseA.Platform.Tests/NodeIdentity/S206TestSupport.cs":
            # The retained probe project compiled the original linked source, not the later PR32 host setup.
            original = Path("C:/s206next") / source["path"]
            archived = verified_bytes(dict(source, path="logs/pr32-closure15/bindings/original/PhaseA.Platform.Tests/NodeIdentity/S206TestSupport.cs"))
            assert original.read_bytes() == archived
            project, = (pin for pin in sources if pin["path"].endswith(".csproj"))
            assert original.as_posix() in verified_bytes(project).decode("utf-8-sig")
            verified_bytes(dict(source, sha256="1675ec14c0beacc63038df22fb886892f917beb70641e175eebc89823e45f252"))
            verified_bytes(dict(path="PhaseA.Platform.Tests/NodeIdentity/RoleObservationHttpTransportTests.cs", sha256="7c6b072fa7d469075249d6372386704ae8c375892c491bedda6cd9f86975ad03"))
        else:
            verified_bytes(source)
    trace = ElementTree.fromstring(verified_bytes(evidence["trace"]))
    definitions = {node.get("id"): node for node in trace.findall(".//{*}UnitTest")}
    assembly = ROOT / evidence["test_assembly"]["path"]
    observations = {}
    for result in trace.findall(".//{*}UnitTestResult"):
        assert result.get("outcome") == "Passed"
        assert result.get("computerName") == "IZ3H5BJSZD44YHZ"
        definition = definitions[result.get("testId")]
        original = Path("C:/s206next") / assembly.relative_to(ROOT)
        assert Path(definition.get("storage")) == original
        assert original.read_bytes() == assembly.read_bytes()
        stdout = result.findtext("{*}Output/{*}StdOut")
        (payload,) = [line.removeprefix(MARKER) for line in stdout.splitlines() if line.startswith(MARKER)]
        record = json.loads(payload)
        record["test"] = result.get("testName")
        assert record["test"] not in observations
        assert record["candidateSha256"] == CANDIDATE
        assert record["queued"] is True and record["modelStarts"] == 0
        observations[record["test"]] = record
    return observations


import pytest

RECONCILIATION = {
    "path": "logs/t/s61repair01/s61-queue-candidate-reconciliation.v1.json",
    "sha256": "a62cb8e3d20bc2f276466e93c1fa9aa1a93e0f3e4a9d0da7020db1284b64e8d7",
}
PLANNING = {
    "path": "logs/t/s61repair01/verified-s61-planning-lifecycle.v1.json",
    "sha256": "f6f10488d4d49c51f0671b301b84354000b32f0c31cb1674ea44661c6c4f5263",
}
ALLOWED = "current-owner"
ROLE = "production_admission_closed"
OWNER = "project_ownership_mismatch"
NODE = "node_binding_unavailable"
FAMILIES = {
    "chapter2", "feedback-iteration", "gdd", "iteration-planning",
    "iteration-goal", "prototype-creation", "question-form", "quick-fix",
    "repair-plan", "scene", "skill-asset", "skill-default", "tdd", "ui-optimization",
}


OLD_GOAL = "PhaseA.Platform.Tests.Runs.S61CurrentGoalDequeueTests.CurrentGoalWaitRechecksProductionRole"
OLD_QUESTION = "PhaseA.Platform.Tests.NodeIdentity.S61QuestionFormProjectReadbackTests"
REPLACED_FAILURES = {
    "goals": {
        f'{OLD_GOAL}(mode: "{mode}")' for mode in ("replaced-owner", "closed", "current-owner")
    },
    "physical": {
        f'{OLD_GOAL}(mode: "physical-node-changed")',
        OLD_QUESTION + ".PendingReplacementDoesNotDispatchWithoutItsPhysicalNode",
    },
    "question-owner": {
        OLD_QUESTION + ".PendingReplacementDoesNotDispatchForAnEarlierProjectOwner",
    },
}


def raw_cases(pin, replaced_failures=()):
    trace = ElementTree.fromstring(verified_bytes(pin))
    cases = trace.findall(".//{*}UnitTestResult")
    assert cases
    failures = [case for case in cases if case.get("outcome") != "Passed"]
    assert all(case.get("outcome") == "Failed" for case in failures)
    assert sorted(case.get("testName") for case in failures) == sorted(replaced_failures)
    return [case for case in cases if case.get("outcome") == "Passed"]


def archived_pairs(traces):
    grouped = {}
    for batch, pin in traces.items():
        for case in raw_cases(pin, REPLACED_FAILURES.get(batch, ())):
            for line in (case.findtext("{*}Output/{*}StdOut") or "").splitlines():
                marker, found, payload = line.strip().partition(":")
                if found and marker.startswith("S206_S61_"):
                    rows = json.loads(payload)
                    grouped.setdefault(marker, []).extend(rows if isinstance(rows, list) else [rows])
    pairs = set()
    for marker in ("S206_S61_LOCAL_OWNER_QUEUE_CONTROL", "S206_S61_PROTOTYPE_CONTROL"):
        for row in grouped[marker]:
            assert row["queuedBeforeRelease"] == row["runnerAdapterCalls"] == 1
            assert row["started"] and row["realProcessesStarted"] == 0
            pairs.add((row["service"], ALLOWED))

    for marker in (
        "S206_S61_PHYSICAL_BINDING_RECHECK", "S206_S61_PROTOTYPE_DEQUEUE",
        "S206_S61_UI_DEQUEUE", "S206_S61_REPAIR_ROLE_CLOSED",
        "S206_S61_REPAIR_NODE_CHANGED", "S206_S61_DOCUMENT_SKILL_DEQUEUE",
        "S206_S61_FEEDBACK_DEQUEUE",
    ):
        for row in grouped[marker]:
            assert row["queuedBeforeRelease"] == 1 and row["runnerCalls"] == 0
            assert not row["started"]
            assert row.get("publishedArtifacts", row.get("newArtifacts")) == 0
            assert row["denial"] in {ROLE, NODE}
            pairs.add((row["service"], row["denial"]))

    for marker in ("S206_S61_REPLACED_PROJECT", "S206_S61_REPAIR_REPLACED_PROJECT"):
        for row in grouped[marker]:
            assert row["queuedBeforeRelease"] == 1
            assert row["priorRunCancelled"] and row["replacementOwnerAccepted"]
            assert row["runnerCalls"] == row["artifacts"] == row["retainedRuns"] == 0
            assert row["denial"] == OWNER
            pairs.add((row["service"], OWNER))

    modes = {"closed-role": ROLE, "replaced-owner": OWNER, "physical-node-changed": NODE}
    for row in grouped["S206_S61_CONSUMER_PROJECT_CHANGE"]:
        assert row["QueuedBeforeChange"] == 1 and row["RealProcesses"] == 0
        if row["Mode"] == ALLOWED:
            assert row["Refusal"] is None and row["SeedCalls"] == row["RunnerAdapterCalls"] == 1
            decision = ALLOWED
        else:
            decision = modes[row["Mode"]]
            assert row["Refusal"] == decision and row["SeedCalls"] == row["RunnerAdapterCalls"] == 0
        pairs.add((row["Family"], decision))
    return {pair for pair in pairs if pair[0] not in {"iteration-planning", "iteration-goal", "question-form"}}


def repaired_pairs(reconciliation):
    names = {
        ("iteration-goal", ALLOWED): 'CurrentGoalWaitRechecksProductionRole(mode: "current-owner")',
        ("iteration-goal", ROLE): 'CurrentGoalWaitRechecksProductionRole(mode: "closed")',
        ("question-form", ALLOWED): "CreateAsync_ShouldStartReplacement_WhenSameCacheKeyIsCancelled",
        ("question-form", ROLE): "ClosingProductionAdmissionDoesNotStartAWaitingQuestionForm",
    }
    pairs = set()
    for (family, decision), test in names.items():
        pin = reconciliation["isolated_family_decisions"][family][decision]
        (case,) = [row for row in raw_cases(pin) if row.get("testName").endswith("." + test)]
        assert case.get("computerName") == "IZ3H5BJSZD44YHZ"
        pairs.add((family, decision))

    planning = json.loads(verified_bytes(PLANNING))
    assert planning["candidateAssemblySha256"] == reconciliation["repaired_candidate"]
    originals = raw_cases(planning["trace"])
    for record in planning["observation"]:
        (case,) = [row for row in originals if row.get("testName") == record["test"]]
        assert case.get("computerName") == "IZ3H5BJSZD44YHZ"
        marker = "S206_S61_ITERATION_PLANNING_WAIT:"
        stdout = case.findtext("{*}Output/{*}StdOut")
        (payload,) = [line.strip().removeprefix(marker) for line in stdout.splitlines() if line.strip().startswith(marker)]
        assert json.loads(payload) == record["observation"]
        event = record["observation"]
        assert event["service"] == "iteration-planning"
        assert event["waited"] and event["createdRuns"] == event["realProcessesStarted"] == 0
        decision = event["refusal"] or ALLOWED
        assert event["planPersisted"] == (decision == ALLOWED)
        pairs.add(("iteration-planning", decision))
    return pairs


@pytest.mark.cer_assertion(
    "S206_QUEUED_WORK_STARTS_ONLY_AFTER_CURRENT_LOCAL_PROJECT_CHECK_BOUNDARY",
    "S206_QUEUED_WORK_STARTS_ONLY_AFTER_CURRENT_LOCAL_PROJECT_CHECK_DECISION",
)
def test_queued_work_starts_only_after_current_local_project_check():
    state = json.loads(verified_bytes(RECONCILIATION))
    assert not state["formal_Q7"] and not state["native_windows_tests_rerun"]
    historical = archived_pairs(state["archived_trace_inputs"])
    original_repair = repaired_pairs(state)
    initial, planning = (json.loads(verified_bytes(pin)) for pin in SUPPLEMENTAL)
    assert initial["already_passed_windows_tests_rerun"] is False
    assert planning["previous_windows_tests_rerun"] is False
    guard = initial["normal_build_guard"]
    assert guard["fixture_api_present"] is False
    normal = verified_bytes(guard["assembly"])
    isolated = verified_bytes(initial["candidate"])
    for symbol in (b"ArmS61MissingFact\x00", b"RemoveS61FixtureFact\x00"):
        assert symbol in isolated and symbol not in normal
    initial_rows = read_original_observations(initial, initial["test_sources"])
    planning_rows = read_original_observations(planning, planning["sources"])
    control = initial_rows.pop(initial["counter_control"]["test"])
    assert control == initial["counter_control"] and control["runnerStarts"] == 1

    assert not initial_rows.keys() & planning_rows.keys()
    additional = tuple((initial_rows | planning_rows).values())
    assert all(row["runnerStarts"] == 0 and row["fixtureDenials"] == 1 for row in additional)
    supplemental = {(row["family"], row["decision"]) for row in additional}
    assert (len(historical), len(original_repair), len(supplemental)) == (44, 6, 6)
    assert not historical & original_repair
    assert not supplemental & (historical | original_repair)
    assert historical | original_repair | supplemental == {
        (family, decision) for family in FAMILIES for decision in (ALLOWED, ROLE, OWNER, NODE)
    }

