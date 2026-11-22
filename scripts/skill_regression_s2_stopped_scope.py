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


def verify_unused(api, root, obligation, scope, release):
    from skill_baseline_continuation import _bank_path, _read, _reference, _run_read, _scope_overlaps
    from skill_baseline_recovery import _stopped
    if (obligation["obligation_id"] != OID or obligation["selector"] != SELECTOR
            or obligation["target_id"] != TARGET or release["release"]["sha256"] != RELEASE):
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
    if (state["run_id"] != settled["run_id"] or cycle != settled["cycle"] or OID in state["claims"]
            or state["plan"]["obligations"][OID]["target_id"] != TARGET):
        api.fail("regression-unused-004-history")
    linefile = api.path(root, f"logs/skill-regression-cycles/{cycle['id']}/lineages/{TARGET}.json")
    history = api.read_json(linefile)
    key = history["primary_bank"]
    if (history["attempts"] or history["original_bank_links"] or history["banks"] != [key]
            or history["target_id"] != TARGET or history["selectors"] != [SELECTOR]
            or _bank_path(api,root,key).exists() or (scope.parent/(key+".json")).exists()):
        api.fail("regression-unused-004-bank-or-attempt")
    lineage_key = f"lineage-{cycle['id']}-{TARGET}"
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
            if key in binding["budget_keys"] or any(_scope_overlaps(s,SELECTOR) for s in binding["selectors"]):
                api.fail("regression-unused-004-prior-attempt")
        for directory in run_file.parent.iterdir():
            if not directory.is_dir() or directory.name == "channels":
                continue
            if not re.fullmatch("[0-9a-f]{48}",directory.name):
                api.fail("regression-unused-004-unknown-child")
            frozen = api.read_json(directory/"request.json")["frozen"]
            if (frozen["attempt_id"] != directory.name or frozen["run_id"] != state["run_id"]
                    or key in frozen["budget_keys"] or any(_scope_overlaps(s,SELECTOR) for s in frozen["selectors"])):
                api.fail("regression-unused-004-prior-attempt")
    return {"lineage":_reference(api,root,linefile),"cycle":cycle,"settlement":release["reference"],
            "scope":_reference(api,root,scope),"bank_key":key,"owner_pid":pid}


def disposition(api, root, obligation, scope):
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
    return verify_unused(api,root,obligation,scope,json.loads(process.stdout))
