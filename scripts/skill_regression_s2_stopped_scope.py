"""Disposition of the unstarted CH456 scope acquired by the sealed S2 004 coordinator."""
from pathlib import Path
import json
import re
import subprocess
import sys

DESTINATION = Path("C:/Windows/Temp/jmy-c446-catalog-once-01").resolve()
OWNER = Path("C:/Windows/Temp/j7-21c8s4j_/r").resolve()
WRITER = Path("C:/Windows/Temp/jmy-s2-vdd-004-01").resolve()
WRITER_HEAD = "7799e775fc52ad6eb4f0cbd1cfaaf56ab7c398bc"
OID = "obligation-895f83d1f73f1bd2dd2df6cc751cb86bc7dbfa396eca5d568f29cc833b2e78e6"
SELECTOR = ".agents/skills/vdd-execution-plan/scripts/tests/test_ch456_v3_frozen_source_projection.py"
TARGET = "target-a4d736c3303c10a4c5bf6b48838cde454171a22139694f2f5a3116cc40215bdc"
RELEASE = "b8be4021bb02e6f4482f8491f09f3b466c45b1a90eafbf5c121c5925ffcb38f8"


COMPACT = Path("C:/Windows/Temp/jmy-s2-compact33-01").resolve()
COMPACT_WRITER = Path("C:/Windows/Temp/s2compact-settlement").resolve()
COMPACT_RELEASE = "ca5c89cdd9934bc801efb849f9829274e9233d20d323e299da4a58104a694618"
VALIDATOR = '.agents/skills/vdd-execution-plan/scripts/tests/test_validate_skill_contract.py'
VALIDATOR_OID = 'obligation-a187fc769a34f306aec87129375115f519bd6514bed6a1d783baa2d10acd1b2b'
VALIDATOR_TARGET = 'target-83674b52f45c60c3247050d54afa67164d3ca400d9a63dea53f72472632fac8e'
CONTINUATION = 'scripts/tests/test_skill_baseline_continuation.py'
CONTINUATION_ROOT = Path('C:/Windows/Temp/jmy-agap-d139-01').resolve()
CONTINUATION_CYCLE = 's2-14d947693-independent-152-package-01'
SETTLED = {
    CONTINUATION: ['obligation-c4b6d71446592a747a1b5cf636d5933f354e0d2c72892d35d17598c4c8011c5a', 'obligation-f81e5773c17061de427e747ccdd7310ad08577e23de3bb3a992e94c5a5ef7e36'],
    ".agents/skills/quick-dev-tdd-adapter/tools/tests/test_ch456_public_repeat_guard.py": [
        "obligation-fca0cd3cc85697dd225b6f1df721840166d8250077858ee5d61fcfaafc252a51"
    ],
    ".agents/skills/quick-dev-tdd-adapter/tools/tests/test_light_consumer_admission.py": [
        "obligation-07deb1c5f543642ae5faee7ae4f0a8a3ab400239e60bc6b8ecc564ff26a78aa3"
    ],
    "scripts/sc/tests/test_host_session.py": [
        "obligation-8a0034b8e7e770ef772883e56bc8724cf8a3649a056c53196b2579e77905bff1",
        "obligation-ae88de584429d2a0b7fe9a680f7cfe3b590cdca9a0ba8fc6540fc9aae201729e"
    ],
    "scripts/tests/test_i07_native_bridge_review_loop1.py": [
        "obligation-1f58f4ad6193ed8649765c1cad80765fcbb35c739041fe1047426ec6e929d78b",
        "obligation-67c6b90d4761fa9d7db0b7ec4fa8cfda198b96b39830f50e5e12b92c8e9785d3"
    ],
    "scripts/tests/test_i07_native_bridge_review_loop2.py": [
        "obligation-1032412778ae28a12bf5a40839798d1ab0030751f1a0d253d65d89fec89d1ad8",
        "obligation-b34a89cfacc380171a9d3255aff4d075f6b6735946bc0a9de323b2c0f509c3f5"
    ],
    "scripts/tests/test_i07_native_bridge_review_loop4.py": [
        "obligation-5fa1f9e094c730e665c68d4a2c01cdc174c9b83047cc41fb39a7c16b5bd9d9da",
        "obligation-c679ae6cb99510099323a8d502e54463c8b739f672f94bea189528b7f29edbe4"
    ],
    "scripts/tests/test_skill_baseline.py::test_actual_public_entries_reject_before_native_import_or_launch": [
        "obligation-12de59bceef15f9354d0deb2e0033308b9fb78a09723993725003ff3869f3e15",
        "obligation-5dd38988d2b64226666fbcb47895cd7111ec9e44880f9254dfed073797af4853"
    ],
    "scripts/tests/test_skill_baseline.py::test_arbitrary_environment_channel_cannot_bypass_entry": [
        "obligation-aa09c06a895d5ea5c8b280cac5ab9bf2f02a11cace3b98ee5824a0b370fe5a9a",
        "obligation-b15d4515d9d40b09a81ba067f46b2b4974fcee4de87b5e5f496de255c28545fa"
    ],
    "scripts/tests/test_skill_identity.py": [
        "obligation-6bc2e968cede28d484445e6e6173ec2a6265ccfac126b88bcdd02bbbff0d2de4",
        "obligation-a5a223b3850cc6e9f11b069027ec150992063fc2ff3cd7e5069696826e11dea7"
    ]
}
UNSTARTED = {
    ".agents/skills/vdd-execution-plan/scripts/tests/test_baseline_result_output.py": "obligation-b9135f389d219e416f57026a31716a0a0a8ee203c2a4fd95add203f441bd0c01",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_ch456_compiler_closure.py": "obligation-68cea7cabe6533138d89fa8fa780a4c966763b028518aba0ded96c0c5108ad3d",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_light_admission.py": "obligation-dc4232a69fcff1258807ef31cb2690415ba30d0f9199b924ccd5151954e4eef2",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_phase_source_scope.py": "obligation-53ea8181726c5e445eee2356ed47639407f5e5c82338e340ac4714ad57c10c98",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_planned_test_declaration_handoff.py": "obligation-c15eb18c187497a76eff68c37269f41925368a6d1dec7fd398027892b60cbeee",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_public_source_cache_resume.py": "obligation-575dbab29bf9f45b33d286206d5a4316dcbc94fc7e3ee9ae468845b9307940ba",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_public_v3_pause.py": "obligation-27378f19e9bbb14f122770c5a7e3a601e20d439e715fb9df96b197d1ac9bee66",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_static_primary_handoff.py": "obligation-2570a9cbe67bf634f3aea34b69b87b116159937758ecfb12b77dcd6924dec5d9",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_candidate_contract_repair.py": "obligation-bae5036ab9c10e990fea86b0feeafa1d070669631a42deca72f51abc9a592b66",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_test_path_input_repair.py": "obligation-43dfe8887cd2bfe485e7241297d8af8513d792a0f7809ec8c9d26d285e15f243",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_light_dependency_revision.py": "obligation-65fcca31c211853a2b546cdc7743f5a6d26ce0756c206a0d42fd351e6e95f50d",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_published_v1_source_bound_split.py": "obligation-6d4c9338cda9f0619add9d67248277f98d878930561f315ab1657670c16c4921",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_runtime_role_only_handoff.py": "obligation-5c74f650b7b5f021a7a906b0ba972b83e76c956a52d00e8719dbde0dee779385",
    ".agents/skills/vdd-execution-plan/scripts/tests/test_vdd_delivered_inputs.py": "obligation-f1ed6efbb69500973690cd80a21498f0c060d39178a8e71e7436142d34520cf6"
}


def verify_unused(api, root, obligation, scope, release):
    from skill_baseline_continuation import _bank_path, _read, _reference, _run_read, _scope_overlaps
    from skill_baseline_recovery import _stopped
    selector = obligation["selector"]
    target = obligation["target_id"]
    oid = obligation["obligation_id"]
    if root == COMPACT:
        expected = UNSTARTED.get(selector)
        release_digest = COMPACT_RELEASE
    elif root == OWNER and (selector,target) in {(SELECTOR,TARGET),(VALIDATOR,VALIDATOR_TARGET)}:
        expected = VALIDATOR_OID if selector == VALIDATOR else OID
        release_digest = RELEASE
    else:
        api.fail("regression-unused-004-scope-binding")
    if not expected or oid != expected or release["release"]["sha256"] != release_digest:
        api.fail("regression-unused-004-scope-binding")
    settled = _read(api, root, release["reference"])
    stop = _read(api, root, release["release"])
    if (stop["settlement"] != release["reference"] or settled["charged_seconds"] != 1800
            or settled["refund_seconds"] != 0 or stop["old_budget_remaining"] != 0
            or stop["result_state"] != "unknown" or stop["authorizes"]):
        api.fail("regression-unused-004-settlement")
    quarantine = _read(api, root, settled["seal"])["quarantine"]
    state = _run_read(api, root, reference=quarantine["original_run"])
    run_file = api.path(root, quarantine["original_run"]["path"])
    cycle = state["verification_cycle"]
    if (state["run_id"] != settled["run_id"] or cycle != settled["cycle"] or oid in state["claims"]
            or state["plan"]["obligations"][oid]["target_id"] != target
            or state["plan"]["obligations"][oid]["selector"] != selector):
        api.fail("regression-unused-004-history")
    linefile = api.path(root, f"logs/skill-regression-cycles/{cycle['id']}/lineages/{target}.json")
    history = api.read_json(linefile)
    key = history["primary_bank"]
    if (history["attempts"] or history["original_bank_links"] or history["banks"] != [key]
            or history["target_id"] != target or history["selectors"] != [selector]
            or _bank_path(api,root,key).exists() or (scope.parent/(key+".json")).exists()):
        api.fail("regression-unused-004-bank-or-attempt")
    lineage_key = f"lineage-{cycle['id']}-{target}"
    keys = {lineage_key, scope.stem}
    rows = [r for r in quarantine["leases_retained"] if r["acquisition"]["budget_key"] in keys]
    if len(rows) != 2 or {r["acquisition"]["budget_key"] for r in rows} != keys:
        api.fail("regression-unused-004-lease-binding")
    pid = state["process_owner"]["pid"]
    with _stopped(api,pid):
        for row in rows:
            acquisition = _read(api, root, row["reference"])
            if (acquisition != row["acquisition"] or acquisition["pid"] != pid
                    or acquisition["owner_root"] != str(root) or root/acquisition["output"] != run_file.parent
                    or scope.parent/(acquisition["budget_key"]+".json") != root/row["reference"]["path"]):
                api.fail("regression-unused-004-lease-binding")
        for ref in state["attempts"]:
            # Native attempts can be located in earlier generations.
            binding = _read(api,root,ref)["binding"]
            if key in binding["budget_keys"] or any(_scope_overlaps(s,selector) for s in binding["selectors"]):
                api.fail("regression-unused-004-prior-attempt")
        for directory in run_file.parent.iterdir():
            if not directory.is_dir() or directory.name == "channels":
                continue
            if not re.fullmatch("[0-9a-f]{48}",directory.name):
                api.fail("regression-unused-004-unknown-child")
            frozen = api.read_json(directory/"request.json")["frozen"]
            if (frozen["attempt_id"] != directory.name or frozen["run_id"] != state["run_id"]
                    or key in frozen["budget_keys"] or any(_scope_overlaps(s,selector) for s in frozen["selectors"])):
                api.fail("regression-unused-004-prior-attempt")
    return {"lineage":_reference(api,root,linefile),"cycle":cycle,"settlement":release["reference"],
            "scope":_reference(api,root,scope),"bank_key":key,"owner_pid":pid}


def settled_scope(api, root, obligation, scope):
    """Reopen the exact closed original and both leases without changing its bank."""
    from skill_baseline_continuation import (
        _bank_path, _lineage, _read, _related_v3_banks, _reference,
        _scope_lease_key, _verify_lineage_budgets)
    from skill_regression_orchestrator import registered_cycles
    from skill_baseline_recovery import settled_discovery_lineage
    from skill_baseline_evidence import verify_attempt
    selector = obligation["selector"]
    target = obligation["target_id"]
    expected_root = CONTINUATION_ROOT if selector == CONTINUATION else COMPACT
    expected_cycle = CONTINUATION_CYCLE if selector == CONTINUATION else "s2-a13052c3-compact33-01"
    if (root != expected_root or obligation["obligation_id"] not in SETTLED.get(selector, ())
            or scope.stem != _scope_lease_key(api, selector)):
        api.fail("regression-settled-scope-binding")
    cycles = [cycle for cycle in registered_cycles(api, root) if cycle["id"] == expected_cycle]
    if len(cycles) != 1:
        api.fail("regression-settled-scope-cycle")
    cycle, = cycles
    related = _related_v3_banks(api, root, selector, target, cycle=cycle, include_target=True, allow_owned=True)
    matches = [row for row in related if row["target_id"] == target]
    if len(matches) != 1 or matches[0].get("applicable_failure") or not matches[0].get("owner_held"):
        api.fail("regression-settled-scope-lineage")
    row, = matches
    line = scope.parent / ("lineage-" + cycle["id"] + "-" + target + ".json")
    physical = settled_discovery_lineage(api, root, selector, cycle, row, scope)
    lineage = settled_discovery_lineage(api, root, selector, cycle, row, line)
    if (physical["originals"] != lineage["originals"] or len(lineage["originals"]) != 1
            or physical["owner_run"] != lineage["owner_run"]):
        api.fail("regression-settled-scope-receipts")
    ref, = physical["originals"]
    original = verify_attempt(api, root, ref)
    request = _read(api, root, original["artifacts"]["request.json"])
    acquired = request["lease_acquisitions"]["leases"]
    history = _lineage(api, root, target, cycle)
    _verify_lineage_budgets(api, root, history, target, live=True, required_cycle=cycle)
    end = _read(api, root, original["artifacts"]["budget-end.json"])
    bank = _bank_path(api, root, row["bank_key"])
    if (request["frozen"]["selectors"] != [selector] or history["selectors"] != [selector]
            or history["banks"] != [row["bank_key"]] or history["original_bank_links"]
            or api.read_json(scope) not in acquired or api.read_json(line) not in acquired
            or api.read_json(bank) != end or end["failures"] or not 0 < end["spent"] <= 1800):
        api.fail("regression-settled-scope-bank-or-lease")
    return {**physical, "scope":_reference(api,root,scope), "cycle":cycle, "bank_key":row["bank_key"],
            "lineage":row["lineage"], "end":end, "attempt":ref}


def disposition(api, root, obligation, scope):
    from skill_regression_orchestrator import git_state
    if root == COMPACT and UNSTARTED.get(obligation["selector"]) == obligation["obligation_id"]:
        if git_state(api,COMPACT_WRITER,require_clean=True)["head"] != "064260599b0e202225a58f1f801774817e07dc61":
            api.fail("regression-compact33-settlement-writer-changed")
        packet = json.loads(subprocess.check_output([sys.executable,"-X","utf8","-B",
                    str(COMPACT_WRITER/"scripts/skill_regression_compact33_settlement.py"),"read"],
                    cwd=COMPACT_WRITER,timeout=90))
        return verify_unused(api,root,obligation,scope,{"reference":packet["settlement"],"release":packet["release"]})
    return verify_unused(api, root, obligation, scope, _original_release(api, root))


def _original_release(api, root):
    from skill_regression_orchestrator import git_state
    if root != OWNER or git_state(api, WRITER, require_clean=True)["head"] != WRITER_HEAD:
        api.fail("regression-unused-004-original-owner")
    # This writer's live read reopens the original seal, process and port evidence.
    program = ("import sys,json;from pathlib import Path;sys.path.insert(0,str(Path.cwd()/'scripts'));"
               "import skill_baseline as a,skill_regression_interrupted_budget as i;"
               "r=i.settlement(a,i.OWNER.resolve(),live=True);"
               "print(json.dumps({k:r[k] for k in ('release','reference')}))")
    process = subprocess.run([sys.executable,"-X","utf8","-B","-c",program],
                             cwd=WRITER,capture_output=True,timeout=90,check=True)
    return json.loads(process.stdout)



def released_publication_scope(api, root, obligation, scope):
    from skill_baseline_continuation import _read, _reference
    packet = _original_release(api, root)
    if packet['release']['sha256'] != RELEASE:
        api.fail('regression-publication-release-binding')
    release = _read(api, root, packet['release'])
    settled = _read(api, root, packet['reference'])
    identity = {key: obligation[key] for key in ('obligation_id', 'target_id', 'consumer', 'selector', 'actual_owner')}
    if (release['settlement'] != packet['reference'] or release['attempt_id'] != settled['attempt_id']
            or release['original_acquisitions'] != settled['lease_references']
            or settled['lease_references'].get(scope.stem) != _reference(api, root, scope)
            or identity != settled['identity'] or settled['outcome'] != 'interrupted'
            or settled['charged_seconds'] != 1800 or settled['refund_seconds'] != 0
            or release['old_budget_remaining'] != 0 or release['result_state'] != 'unknown'
            or settled['authorizes'] or release['authorizes']):
        api.fail('regression-publication-release-binding')
    return settled
