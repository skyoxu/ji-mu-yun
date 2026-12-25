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
from s30_b16_evidence_sources import PLAN, verified_pair
PRODUCT = ROOT / "logs/s206-b16/build/net8.0/PhaseA.Platform.dll"
FAILURE = "S206_ALL_NINE_SCENARIOS_NEED_CURRENT_EVIDENCE_AT_THEIR_CLAIMED_LAYER"

# Additional native observations for AC05 and AC07 are checked below.
# Each other row traces to a specific frozen acceptance, including its decision and boundary.
SCENARIOS = {
    "AC01": {
        "S15": ("A-390B46ACEDB9",),
        "S31-R1": ("A-744C49725F82", "A-9517411EC4BE"),
        "S38-R1": ("A-B03EC1F32A2E",),
        "S48": ("A-A08AC85E4BA8",),
    },
    "AC02": {
        "S29-R2-1": ("A-2780233B2BBF",),
        "S44-R1-R1-R1-R1": ("A-14245026CB8B", "A-ECE888345561"),
        "S48": ("A-A08AC85E4BA8",),
    },
    "AC03": {
        "S31-R1": ("A-0980E45F3D06", "A-55E4117CA51B", "A-61AF63B3201E", "A-9517411EC4BE"),
        "S42": ("A-8E01FFCDB16B", "A-B8D83919118E", "A-E65B6C4E5CE8"),
        "S91": ("A-20A9C484B419",),
    },
    "AC04": {
        "S11": ("A-04E31C9FF6F2",),
        "S14-R1": ("A-6AE81B856481", "A-F9A0BA9502D0", "A-FCD773ABA8A3"),
        "S90": ("A-ECF969A6A1C4",),
        "S95-R2-1": ("A-B154BC903BC2",),
    },
    "AC05": {
        "S31-R1": ("A-551A7E07625A", "A-70068FD7937A"),
        "S44-R1-R1-R1-R1": ("A-066295C5C342", "A-F10B39114E36"),
        "S46": ("A-D962B3FA8D3B",),
        "S60": ("A-2E410D39C369", "A-C9048FFE160D"),
    },
    "AC06": {
        "S14-R1": ("A-663AAABCEE06", "A-73E5891FAC93", "A-7E1A6D04F86D", "A-836FF1228B60"),
        "S31-R1": ("A-7BB624801DF2",),
    },
    "AC07": {
        "S30-R1-1": ("A-1EC2B46CE63D",),
        "S14-R1": ("A-2BCEC280B808", "A-CBF8D7C3BDE5"),
        "S54-R1-1": ("A-CC18AD9DC1DD",),
        "S88": ("A-3C109BA13B82", "A-6FB012D0EEC9", "A-F6BD130B88F0", "A-FEFAFBEDA9BD"),
    },
    "AC08": {
        "S17": ("A-386FF804599F", "A-4BB5D0C24B91", "A-6BF44FC832E0"),
        "S93-R1": (
            "A-3B17EC4681AF", "A-4989E9748ECD", "A-60DAD26ED676",
            "A-9BDF618BD682", "A-C1733CC99AE2", "A-F47CA708A9CC",
        ),
    },
    "AC09": {
        "S44-R1-R1-R1-R1": ("A-331C6003F427", "A-4485122F572C", "A-86D155060DA7"),
        "S45-R1-R1": ("A-23BC166F1A02", "A-23BF03A94DA9", "A-29190D6DA636", "A-498543EC31C4"),
        "S57-R1-R1-R1-R1": ("A-466493489D65", "A-507C719EF0E0", "A-51C1981DF49D", "A-932BDF92E152"),
    },
}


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
    fixture = ROOT / "logs/s206-b16/ac01-current"
    run = read(fixture / "result.json")
    assert run["before"] == run["after"] and "sha256:" + run["after"]["product"] == candidate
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
    runner_candidate, machine = current_scope()
    assert "sha256:" + runner_candidate == candidate
    verify_runner(runner_candidate, machine)


def native_isolation(candidate):
    scope, cleanup, test = s60_current_native_scope()
    assert scope["candidateAssemblySha256"] == candidate.removeprefix("sha256:")
    assert scope["result"] == "passed" and scope["windows"].startswith("Microsoft Windows NT")
    assert s60_scoped_grants(scope) and s60_clean_native_grants(cleanup, test)


FIXTURE = ROOT / "logs/s206-b16/s30-current"
ASSEMBLY = ROOT / "logs/s206-b16/build/net8.0/PhaseA.Platform.dll"
ACTIVE_CANDIDATE = "0d2874cd322653a450f6ef209988c4685e60f54a349cff9ab0a554052cc1da30"
DIGESTS = {
    "active-owned-runners.json": "309686df119573cd150664ef8186fb12f8891a01ac92bdfe826362322258e60e",
    "native-cleanup-verified.json": "9f2779a7f119c2eac17d9aad28a5c304c2f058a41af9472893435e31e64afc33",
    "native-controller.json": "1adffb3a5961391ea52cd4baefd7b2745af6b7a61df7b937bc3e654c01cb05de",
    "native-recovery.json": "9b21e596c7e20196c5f0ecdb259b38c54712d5b8c2a21060652d72f697a7db2d",
    "package-manifest.json": "03498893fbac5349e8dddd43614d8c967f09e554991fafb66b9c026e19661dbd"
}
NEGATIVE = "PhaseA.Platform.Tests.NodeIdentity.S30VerifiedStartupRecoveryHandoffTests.RefusesUnknownAndStaleEvidence"


def _read_native(name):
    contents = (FIXTURE / name).read_bytes()
    assert hashlib.sha256(contents).hexdigest() == DIGESTS[name], name
    return json.loads(contents)


def _verify_native():
    manifest = _read_native("package-manifest.json")
    assert manifest["candidateAssemblySha256"] == ACTIVE_CANDIDATE == manifest["files"]["app/PhaseA.Platform.dll"]
    assert manifest["machine"] == "CHATGPT" and manifest["sliceId"] == "S30"
    assert manifest["planSha256"] == "sha256:1292678bf272875e2a40a3f33a4ee835e8e03b2706e2ccd6e9d04ff5cfb2702d"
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
    native = ROOT / "logs/s206-b16/returned2/S14-r2"
    intake = checked_json(ROOT, "logs/s206-b16/returned2/scope.v1.json",
                          "sha256:d5f9b2d294c2ef29193affc7d42a8eb1ae4d004c35f9937274dcc12b216515db")
    assert intake["candidate"] == candidate.removeprefix("sha256:")
    summary_ref = intake["files"]["windows_summary"]
    assert ROOT / summary_ref["ref"] == native / "summary.json"
    manifest = native / "SHA256SUMS.txt"
    assert digest(manifest) == "sha256:f33ecfd162ec6de3a09bf4ad77388c924909a29f70583f1eeca5fc59a10f7a73"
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
    plan_cases = {item["acceptance_id"]: item for item in read(PLAN)["acceptances"]}
    candidate = digest(PRODUCT)
    assert candidate == "sha256:0d2874cd322653a450f6ef209988c4685e60f54a349cff9ab0a554052cc1da30"
    assert tuple(SCENARIOS) == tuple(f"AC{i:02d}" for i in range(1,10))
    pairs = {sid: verified_pair(sid,"S30-R1-2") for group in SCENARIOS.values() for sid in group}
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
