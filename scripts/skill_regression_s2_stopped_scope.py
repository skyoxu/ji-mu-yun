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
UNSTARTED = {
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
    elif root == OWNER and selector == SELECTOR and target == TARGET:
        expected = OID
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


def disposition(api, root, obligation, scope):
    from skill_regression_orchestrator import git_state
    if root == COMPACT and UNSTARTED.get(obligation["selector"]) == obligation["obligation_id"]:
        if git_state(api,COMPACT_WRITER,require_clean=True)["head"] != "064260599b0e202225a58f1f801774817e07dc61":
            api.fail("regression-compact33-settlement-writer-changed")
        packet = json.loads(subprocess.check_output([sys.executable,"-X","utf8","-B",
                    str(COMPACT_WRITER/"scripts/skill_regression_compact33_settlement.py"),"read"],
                    cwd=COMPACT_WRITER,timeout=90))
        return verify_unused(api,root,obligation,scope,{"reference":packet["settlement"],"release":packet["release"]})
    if root != OWNER or git_state(api, WRITER, require_clean=True)["head"] != WRITER_HEAD:
        api.fail("regression-unused-004-original-owner")
    # This writer's live read reopens the original seal, process and port evidence.
    program = ("import sys,json;from pathlib import Path;sys.path.insert(0,str(Path.cwd()/'scripts'));"
               "import skill_baseline as a,skill_regression_interrupted_budget as i;"
               "r=i.settlement(a,i.OWNER.resolve(),live=True);"
               "print(json.dumps({k:r[k] for k in ('release','reference')}))")
    process = subprocess.run([sys.executable,"-X","utf8","-B","-c",program],
                             cwd=WRITER,capture_output=True,timeout=90,check=True)
    return verify_unused(api,root,obligation,scope,json.loads(process.stdout))
