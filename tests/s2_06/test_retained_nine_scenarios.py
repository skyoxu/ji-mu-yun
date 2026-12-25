"""Check nine S2-06 scenarios against their actual evidence layers."""

import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from test_node_configuration_cer import s14_event, s14_native_competition
from test_unified_runner_controls import s60_current_native_scope, s60_clean_native_grants, s60_scoped_grants
from test_unified_runner_controls import current_scope, verify_runner

ROOT = Path(__file__).resolve().parents[2]
import subprocess

EVIDENCE = ROOT / "logs/pr32-closure16"
PLAN = ROOT / "execution-plans/2026-12-24-s2-06-pr32-witnesses16/semantic-plan-bundle.v1.json"
APPROVED = ROOT / "execution-plans/2026-12-22-s2-06-pr32-recovery/semantic-plan-bundle.v1.json"
PRODUCT = ROOT / "logs/pr32-7a1810e17/frozen-7a1810e17/PhaseA.Platform.dll"
COMMIT = "88a515cf50a0e41ca7ced8bcd85e7fffd8492a46"



def verify_retained_selectors(run, ready, terminal):
    """Check Q7 and terminal against their own descriptors and the same assertion set."""
    import sys
    tools = ROOT / ".agents/skills/quick-dev-tdd-adapter/tools"
    sys.path.insert(0, str(tools))
    try:
        import runtime_evidence
        assert Path(runtime_evidence.__file__).resolve() == (tools / "runtime_evidence.py").resolve()
        assert ready["stage_selectors"] == {"regression": ready["selector_identity"]}
        controls = []
        for stage in ("regression", "terminal"):
            record = read(path_under(run, f"canonical-evidence/{stage}/stage-result.v2.json"))
            spec = checked_json(run, f"descriptors/{stage}.json", record["descriptor_sha256"])
            assert spec["stage"] == record["stage"] == stage
            assert spec["run_id"] == record["run_id"] == ready["run_id"]
            assert spec["slice_id"] == record["slice_id"] == ready["slice_id"]
            assert spec["candidate_hash"] == record["candidate_hash"] == ready["candidate_hash"]
            assert record["plan_hash"] == ready["plan_sha256"]
            assert record["verification_outcome"] == "pass" and record["predicate_result"] is True
            expected = ready["selector_identity"] if stage == "regression" else terminal["selector_identity"]
            assert runtime_evidence.selector_identity_from_descriptor(spec) == record["selector_identity"] == expected
            controls.append((spec["case_contract"], spec["behavior_route"], sorted(
                (edge["acceptance_id"], edge["assertion_id"]) for edge in spec["acceptance_assertions"]
            )))
        assert controls[0] == controls[1] and controls[0][2]
    finally:
        sys.path.pop(0)


def source_pairs():
    """Read the official inputs and terminal artifacts, never the former plan's totals."""
    current = digest(PLAN)
    state = read(PLAN.with_name("compiler-state.v1.json"))
    assert state["state"] == "plan-ready" and state["semantic_plan_sha256"] == current
    assert digest(APPROVED) == "sha256:9292adab7a808306cd22072a63bc26bf5b03dd61eb4eadebc258912779d82d93"
    plan = read(PLAN)
    assert plan["obligations"] == read(APPROVED)["obligations"]
    assert subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True).strip() == COMMIT
    request = read(EVIDENCE / "sync9/execution16.json")
    assert request["profile"] == "standard" and request["source_commit"] == COMMIT
    assert request["plan_sha256"] == current and request["base_commit"] == "08885dcc520767fd025e5a814bd5c048654b2a80"
    out = path_under(ROOT, request["out"])
    assert out == EVIDENCE.resolve() / "sync9/q8/implementation-complete.json" and not out.is_file()
    index = {s["slice_id"]: s for s in request["slices"]}
    slices = {s["slice_id"]: s for s in plan["slices"]}
    owners = {oid: row["slice_id"] for row in plan["slices"] for oid in row["obligation_ids"]}
    obligations = {row["obligation_id"]: row["depends_on"] for row in plan["obligations"]}
    assert owners.keys() == obligations.keys() and len(owners) == sum(len(row["obligation_ids"]) for row in plan["slices"])
    assert all(obligations[row["obligation_id"]] == row["depends_on"] for row in plan["behavior_routing"]["intents"])
    dependencies = {key: {owners[dep] for oid in spec["obligation_ids"] for dep in obligations[oid]} - {key}
                    for key, spec in slices.items()}
    assert set(index) == set(slices) and len(index) == len(request["slices"]) == len(plan["slices"])
    required = {sid for group in SCENARIOS.values() for sid in group}
    assert len(required) == 21 and sum(len(a) for group in SCENARIOS.values() for a in group.values()) == 63
    pairs = {}
    visiting = set()

    def verify(sid):
        if sid in pairs:
            return
        assert sid != "S30" and sid not in visiting
        visiting.add(sid)
        for dep in sorted(dependencies[sid]):
            verify(dep)
        visiting.remove(sid)
        item = index[sid]
        path = path_under(ROOT, item["ready_path"])
        run = path_under(ROOT, item["run_dir"])
        end = path_under(run, "canonical-evidence/terminal/stage-result.v2.json")
        assert path == EVIDENCE.resolve() / "sync/r" / sid / "ready.json"
        if sid == "S84":
            assert run == EVIDENCE.resolve() / "sync5/r" / sid / "run"
        elif sid == "S38":
            assert run == EVIDENCE.resolve() / "sync8/r" / sid / "run"
        elif sid == "S77":
            assert run == EVIDENCE.resolve() / "sync7/r" / sid / "run"
        elif sid == "S7":
            assert run == EVIDENCE.resolve() / "sync6/r" / sid / "run"
        elif sid == "S45":
            assert run == EVIDENCE.resolve() / "sync2/r" / sid / "run"
        else:
            assert run in {EVIDENCE.resolve() / prefix / sid / "run" for prefix in ("r", "sync/r")}
        ready_hash, end_hash = digest(path), digest(end)
        ready = checked_json(ROOT, item["ready_path"], ready_hash)
        terminal = checked_json(run, "canonical-evidence/terminal/stage-result.v2.json", end_hash)
        assert ready["schema"] == "quick-dev.slice-ready-result.v2" and ready["predicate"] == "slice-ready"
        assert terminal["schema"] == "quick-dev.stage-result.v2" and terminal["stage"] == "terminal"
        assert ready["source_commit"] == COMMIT and ready["base_commit"] == request["base_commit"]
        assert ready["slice_id"] == terminal["slice_id"] == sid and terminal["plan_id"] == plan["plan_id"]
        assert ready["plan_sha256"] == terminal["plan_hash"] == current
        verify_retained_selectors(run, ready, terminal)
        assert ready["run_id"] == terminal["run_id"] and ready["candidate_hash"] == terminal["candidate_hash"]
        assert ready["status"] == terminal["verification_outcome"] == "pass" and terminal["predicate_result"] is True
        for name, expected in terminal["production_hashes"].items():
            assert digest(path_under(ROOT, name)) == expected, name
        pairs[sid] = dict(plan=PLAN.relative_to(ROOT).as_posix(), plan_sha256=current,
                          q7=item["ready_path"], q7_sha256=ready_hash,
                          terminal=end.relative_to(ROOT).as_posix(), terminal_sha256=end_hash)

    for sid in sorted(required):
        verify(sid)
    return pairs


FAILURE = "S206_ALL_NINE_SCENARIOS_NEED_CURRENT_EVIDENCE_AT_THEIR_CLAIMED_LAYER"

# Additional native observations for AC05 and AC07 are checked below.
# Each other row traces to a specific frozen acceptance, including its decision and boundary.
SCENARIOS = {'AC01': {'S14': ('A-390B46ACEDB9',),
          'S31': ('A-611BFB81F547', 'A-2ADE525A4F6F'),
          'S38': ('A-B03EC1F32A2E',),
          'S47': ('A-A08AC85E4BA8',)},
 'AC02': {'S29': ('A-2780233B2BBF',),
          'S44-R1': ('A-14245026CB8B', 'A-A341C8A5022A'),
          'S47': ('A-A08AC85E4BA8',)},
 'AC03': {'S31': ('A-0980E45F3D06', 'A-55E4117CA51B', 'A-61AF63B3201E', 'A-2ADE525A4F6F'),
          'S42': ('A-8E01FFCDB16B', 'A-B8D83919118E', 'A-E65B6C4E5CE8'),
          'S91': ('A-20A9C484B419',)},
 'AC04': {'S10': ('A-04E31C9FF6F2',),
          'S13': ('A-6AE81B856481', 'A-F9A0BA9502D0', 'A-FCD773ABA8A3'),
          'S90': ('A-ECF969A6A1C4',),
          'S96': ('A-B154BC903BC2',)},
 'AC05': {'S31': ('A-551A7E07625A', 'A-70068FD7937A'),
          'S44-R1': ('A-066295C5C342', 'A-F10B39114E36'),
          'S46': ('A-D962B3FA8D3B',),
          'S61': ('A-2E410D39C369', 'A-C9048FFE160D')},
 'AC06': {'S13': ('A-663AAABCEE06', 'A-73E5891FAC93', 'A-7E1A6D04F86D', 'A-836FF1228B60'),
          'S31': ('A-7BB624801DF2',)},
 'AC07': {'S28': ('A-1EC2B46CE63D',),
          'S13': ('A-DBB5AB3064EE', 'A-CBF8D7C3BDE5'),
          'S54': ('A-CC18AD9DC1DD',),
          'S88': ('A-3C109BA13B82', 'A-6FB012D0EEC9', 'A-F6BD130B88F0', 'A-FEFAFBEDA9BD')},
 'AC08': {'S16': ('A-386FF804599F', 'A-4BB5D0C24B91', 'A-AF879BFAFE15'),
          'S93': ('A-3B17EC4681AF',
                  'A-FA3061014B39',
                  'A-60DAD26ED676',
                  'A-9BDF618BD682',
                  'A-1EE615F6C6B9',
                  'A-F47CA708A9CC')},
 'AC09': {'S44-R1': ('A-331C6003F427', 'A-810B2F5A897A', 'A-86D155060DA7'),
          'S45': ('A-23BC166F1A02', 'A-23BF03A94DA9', 'A-29190D6DA636', 'A-498543EC31C4'),
          'S57': ('A-466493489D65', 'A-507C719EF0E0', 'A-F8657F73248C', 'A-932BDF92E152')}}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def path_under(directory, relative):
    path = (directory / relative).resolve()
    assert path.is_relative_to(directory.resolve()), relative
    return path


def checked_json(directory, relative, expected):
    path = path_under(directory, relative)
    assert digest(path) == expected, relative
    return read(path)


def check_assertions(slice_id, accepted, row, required_cases):
    source = checked_json(ROOT, row["plan"], row["plan_sha256"])
    state = read(path_under(ROOT, row["plan"]).parent / "compiler-state.v1.json")
    assert state["state"] == "plan-ready" and state["semantic_plan_sha256"] == row["plan_sha256"]
    [slice_] = [item for item in source["slices"] if item["slice_id"] == slice_id]
    actual_cases = {item["acceptance_id"]: item for item in source["acceptances"]}
    assert set(accepted) <= set(slice_["acceptance_ids"])
    for acceptance_id in accepted:
        assert actual_cases[acceptance_id]["oracle"] == required_cases[acceptance_id]["oracle"]
        assert actual_cases[acceptance_id]["assertion_ids"] == required_cases[acceptance_id]["assertion_ids"]

    q7 = checked_json(ROOT, row["q7"], row["q7_sha256"])
    terminal = checked_json(ROOT, row["terminal"], row["terminal_sha256"])
    assert q7["slice_id"] == terminal["slice_id"] == slice_id
    assert q7["plan_sha256"] == terminal["plan_hash"] == row["plan_sha256"]
    assert q7["status"] == terminal["verification_outcome"] == "pass" and terminal["predicate_result"] is True
    assert q7["candidate_hash"] == terminal["candidate_hash"] and q7["run_id"] == terminal["run_id"]
    run = path_under(ROOT, row["terminal"]).parents[2]
    for acceptance_id in accepted:
        edges = q7["assertion_coverage"]["regression"][acceptance_id]
        assertion_ids = set()
        for ref in edges:
            edge = checked_json(run, ref["path"], ref["sha256"])
            assert edge["acceptance_id"] == acceptance_id and edge["slice_id"] == slice_id
            assert edge["plan_hash"] == row["plan_sha256"] and edge["candidate_hash"] == q7["candidate_hash"]
            assert edge["predicate_result"] is True and edge["observed"] is True
            assert edge["verification_outcome"] == edge["expected_stage_outcome"] == edge["actual_stage_outcome"] == "pass"
            receipt = checked_json(run, edge["receipt_ref"], edge["receipt_sha256"])
            checked_json(run, edge["observation_ref"], edge["observation_sha256"])
            assert receipt["exit_code"] == 0 and not receipt["timed_out"]
            report = receipt["case_report"]
            assert report["complete"] and report["exit_code"] == 0 and not report["errors"]
            assert edge["case_ids"] and receipt["case_report_sha256"] == edge["case_report_sha256"]
            for case_id in edge["case_ids"]:
                assert edge["assertion_id"] in report["collected"][case_id]
            assert digest(path_under(ROOT, edge["target_ref"])) == edge["target_sha256"]
            assertion_ids.add(edge["assertion_id"])
        assert assertion_ids == set(required_cases[acceptance_id]["assertion_ids"])


def local_project_continuity(candidate):
    fixture = ROOT / "logs/pr32-7a1810e17/ac01-current"
    run = checked_json(fixture, "result.json", "sha256:aceebd33e8a3aeb813f1bf728ada5af0ee4ebc1f498317820809b9dd38a8191f")
    assert run["before"] == run["after"] and "sha256:" + run["after"]["product"] == candidate
    assert digest(ROOT / "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.Tests.dll") == "sha256:" + run["after"]["test"]
    assert run["evidenceLayer"] == "ordinary owned local SQLite/workspace restart fixture"
    assert run["exitCode"] == 0 and run["machine"] and run["formalQ7"] is False
    trx = path_under(fixture / "trx", run["trxName"])
    assert digest(trx) == "sha256:" + run["trxSha256"]
    suite = ET.parse(trx).getroot()
    [case] = suite.findall(".//{*}UnitTestResult")
    [method] = suite.findall(".//{*}TestMethod")
    assert method.attrib["className"].split(",")[0] + "." + method.attrib["name"] == run["method"]
    assert case.attrib["outcome"] == "Passed" and case.attrib["computerName"].casefold() == run["machine"].casefold()
    prefix = "S206_FOUNDATION:"
    [row] = [json.loads(line.strip()[len(prefix):]) for line in case.findtext(".//{*}StdOut", "").splitlines()
             if line.strip().startswith(prefix)]
    assert row["schema"] == "s206.local-foundation.v1"
    assert row["storeAssembly"] == row["storageAssembly"] == "PhaseA.Platform"
    assert not row["fixedAnchorOpened"] and not row["windowsAccountOrCredentialCreated"]
    for source, hashed in row["sourceHashes"].items():
        assert digest(path_under(ROOT, source)) == "sha256:" + hashed, source
    before, after = row["before"], row["after"]
    assert before["processId"] != after["processId"]
    assert {key: value for key, value in before.items() if key != "processId"} == {
        key: value for key, value in after.items() if key != "processId"
    }
    assert before["accountId"] == before["expectedAccountId"] == before["projectAccountId"]
    assert before["projectId"] and before["workspaceId"] and before["snapshotId"]
    assert before["contentSha256"] == row["expectedContentSha256"]
    verify_project_runner(candidate)


def verify_project_runner(candidate):
    runner_candidate, machine = current_scope()
    assert "sha256:" + runner_candidate == candidate
    verify_runner(runner_candidate, machine)


def native_isolation(candidate):
    scope, cleanup, test = s60_current_native_scope()
    assert scope["candidateAssemblySha256"] == candidate.removeprefix("sha256:")
    assert scope["result"] == "passed" and scope["windows"].startswith("Microsoft Windows NT")
    assert s60_scoped_grants(scope) and s60_clean_native_grants(cleanup, test)


FIXTURE = ROOT / "logs/pr32-7a1810e17/s30-r2-raw"
ASSEMBLY = ROOT / "PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.dll"
ACTIVE_CANDIDATE = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
DIGESTS = {
    "active-owned-runners.json": "9c729333cb91f9136ede67b56840833420055d8fb2a667a64fbd58bf415697a3",
    "native-cleanup-verified.json": "7319d8545bba1cf72c7974f6cfa1af17b6b0bf253dfc47e05e45e159f6d7e5cd",
    "native-controller.json": "7725fdbeb31122db70f18af2b9ee20ad06783a36035f0746684df085e9ecfa49",
    "native-recovery.json": "20de4a9d88137ac7e5839469d4793698dbec35f216625cabc6765ffc10e9f222",
    "package-manifest.json": "25e24a4e5890c33824d00cef5c0b6664ad6603ccfca8a33ce5a51d1d86fcc776"
}
def _read_native(name):
    contents = (FIXTURE / name).read_bytes()
    assert hashlib.sha256(contents).hexdigest() == DIGESTS[name], name
    return json.loads(contents)


def _verify_native():
    manifest = _read_native("package-manifest.json")
    assert manifest["candidateAssemblySha256"] == ACTIVE_CANDIDATE == manifest["files"]["app/PhaseA.Platform.dll"]
    assert manifest["machine"] == "CHATGPT" and manifest["sliceId"] == "S30"
    assert manifest["planSha256"] == "sha256:9292adab7a808306cd22072a63bc26bf5b03dd61eb4eadebc258912779d82d93"
    active = _read_native("active-owned-runners.json")
    controller = _read_native("native-controller.json")
    recovery = _read_native("native-recovery.json")
    cleanup = _read_native("native-cleanup-verified.json")

    assert active["machine"] == cleanup["machine"] == "CHATGPT"
    assert active["assemblySha256"] == cleanup["candidateAssemblySha256"] == ACTIVE_CANDIDATE
    assert cleanup["controllerSha256"] == DIGESTS["native-controller.json"]
    assert cleanup["recoverySha256"] == DIGESTS["native-recovery.json"]
    assert active["servicePid"] == controller["controlledServicePid"]
    assert active["serviceStartedUtcTicks"] == controller["originalStartTimeUtcTicks"]
    assert controller["serviceExit"] != 0
    assert recovery["ServicePid"] == controller["successorPid"] != active["servicePid"]
    assert controller["successorExit"] == 0 and controller["cleanShutdown"]
    assert len(active["children"]) == 2
    assert {child["Pid"] for child in active["children"]} == set(controller["ownedChildPids"])
    runner_sids = {child["Sid"] for child in active["children"]}
    assert len(runner_sids) == 2

    capacity = active["capacity"]
    assert capacity["NodeId"] == recovery["NodeId"]
    assert capacity["MeasurementValid"] is False
    assert capacity["CapacityRef"] is None and capacity["ReadinessRef"] is None
    before = {row["RunId"]: row for row in active["before"]}
    after = {row["RunId"]: row for row in recovery["After"]}
    assert len(before) == 2 and before.keys() == after.keys() == {row["RunId"] for row in active["runs"]}
    for run, original in before.items():
        recovered = after[run]
        assert original["Status"] == "running" and original["LockOwner"] == run
        assert recovered["Status"] == "failed" and recovered["LockOwner"] is None
        assert recovered["FailureCode"] == "interrupted_by_service_restart"
        assert recovered["NodeId"] == recovered["AccountHome"] == capacity["NodeId"]
        for field in ("AccountId", "ProjectId", "WorkspaceId", "NodeId", "AccountHome", "Fence"):
            assert recovered[field] == original[field], field

    followup = recovery["followup"]
    assert followup["RunId"] not in before and followup["Sid"] in runner_sids
    assert followup["ExitCode"] == 0
    original = next(row for row in before.values() if row["ProjectId"] == followup["ProjectId"])
    assert followup["Fence"] > original["Fence"]

    assert cleanup["result"] == "passed" and cleanup["sharedAnchorAbsent"]
    assert {profile["Sid"] for profile in cleanup["profiles"]} == runner_sids
    for profile in cleanup["profiles"]:
        assert all(profile[field] for field in ("accountAbsent", "credentialAbsent", "registrationAbsent", "profileAbsent"))
    assert {stage["label"] for stage in cleanup["stages"]} == {"seed", "register", "controller", "registration-cleanup"}
    assert all(stage["exit"] == 0 for stage in cleanup["stages"])


def native_ownership(candidate):
    native = ROOT / "logs/pr32-7a1810e17/s14-raw"
    intake = checked_json(ROOT, "logs/pr32-7a1810e17/pr32-scope.v1.json",
                          "sha256:32d2ec8b02810832a2d6bf7e285e3259abacbdcef5f33c718b400c52676dbe89")
    assert intake["candidate"] == candidate.removeprefix("sha256:")
    summary_ref = intake["files"]["windows_summary"]
    assert ROOT / summary_ref["ref"] == native / "summary.json"
    manifest = native / "SHA256SUMS.txt"
    assert digest(manifest) == "sha256:869f83a8b02d48510fe1d8b5486566f0fd35f00557bff055cd5337d08c67f2e1"
    expected = {name: "sha256:" + hashed for hashed, name in
                (line.split("  ", 1) for line in manifest.read_text(encoding="utf-8-sig").splitlines())}
    assert len(expected) == 26
    for name, hashed in expected.items():
        assert digest(path_under(native, name)) == hashed, name
    summary = checked_json(native, "summary.json", "sha256:" + summary_ref["sha256"])
    rows = [json.loads(line) for line in (native / "events.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    assert summary["machine"] == s14_event(rows, "device")["details"]["machine"] == "CHATGPT"
    assert summary["result"] == "passed" and summary["allCapturedProcessesExited"]
    assert not summary["cleanupErrors"] and not summary["sharedSurvivors"]
    assert not summary["runtimeTreePresent"] and not summary["appCopyPresent"]
    assert s14_event(rows, "app-extracted")["details"]["sha256"] == intake["candidate"]
    refusal = (native / "second.stderr.log").read_text(encoding="utf-8")
    assert s14_native_competition((ROOT, None, summary, rows, None, refusal)).name == "scheduler.lock"
    assert ACTIVE_CANDIDATE == intake["candidate"]
    _verify_native()


@pytest.mark.cer_assertion(
    "S206_ALL_NINE_SCENARIOS_NEED_CURRENT_EVIDENCE_AT_THEIR_CLAIMED_LAYER_BOUNDARY",
    "S206_ALL_NINE_SCENARIOS_NEED_CURRENT_EVIDENCE_AT_THEIR_CLAIMED_LAYER_DECISION",
)
def test_all_nine_scenarios_need_current_evidence_at_their_claimed_layer():
    plan_cases = {item["acceptance_id"]: item for item in read(APPROVED)["acceptances"]}
    candidate = digest(PRODUCT)
    assert candidate == "sha256:81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    assert tuple(SCENARIOS) == tuple(f"AC{i:02d}" for i in range(1,10))
    pairs = source_pairs()
    assert all(row["plan_sha256"] == digest(PLAN) for row in pairs.values())
    failures = []
    try:
        local_project_continuity(candidate)
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError) as exc:
        failures.append(f"AC01 current local project continuity and separate Runner control: {exc!r}")
    for scenario, obligations in SCENARIOS.items():
        for slice_id, accepted in obligations.items():
            try:
                check_assertions(slice_id, accepted, pairs[slice_id], plan_cases)
            except (AssertionError, KeyError, OSError, ValueError) as exc:
                failures.append(f"{scenario} {slice_id}: {exc!r}")
    for scenario, verify in (("AC05", native_isolation), ("AC07", native_ownership)):
        try:
            verify(candidate)
        except (AssertionError, KeyError, OSError, RuntimeError, ValueError) as exc:
            failures.append(f"{scenario} independent Windows evidence: {exc!r}")
    if failures:
        print(f"FAILURE_ID:{FAILURE}")
        pytest.fail("\n".join(failures))
