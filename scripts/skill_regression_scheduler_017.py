"""ADR-0041: archive only the two original, never-started scheduler leases in generation 017."""
from contextlib import ExitStack
import hashlib
import json
import msvcrt
from pathlib import Path

from skill_baseline_recovery import _stopped
from skill_baseline_continuation import _exclusive
from skill_regression_modes import git_state

OWNER = Path("C:/Windows/Temp/jmy-agap-d139-01")
REVISION = "14d9476932eed2a5ac089f8045d5ec861701f5b6"
SELECTOR = "scripts/tests/test_skill_baseline_scheduler.py"
MEMBERS = ["obligation-ac7f7b5d328de9b3e0c0b401dc67c2ee62f5d8ee394d1f0fbe5fd2d4476d4d2c",
           "obligation-d57c3550795a9e24d45ea56cdf21a89f89badf4a514b8df413cd80a004fbf9af"]
RUN = "dcfe1c9d74addd2d5ff170826cae974a618c5936e086e924"
OUT = "logs/skill-regression-continuations/" + RUN + "/017/native"
CYCLE = "s2-14d947693-independent-152-package-01"
TARGET = "target-4e934a80e0292c9998e2440007bd474662819b3b17adbd5d785cf5af8f2d8a22"
BANK = "cycle-a8da3d85b31fa9c0527db017981a97c3263941e9bb59badbe660b007dc94fa3b"
BANKS = "logs/workflow-unit-budgets/skill-baseline/"
LEASES = BANKS + ".leases/"
ARCHIVE = "logs/skill-regression-recoveries/" + RUN + "/scheduler-unstarted/"
KEYS = {"lineage-"+CYCLE+"-"+TARGET: "98575252c448c4954374a372443eba8400e9b01165f2f1b65324671357164857",
        "scope-0b74f7f25fb27ab31992fe5b565ec2932b2b66aa807469af2d378c421f33ef70":
        "2e2565b7ccd28b27572e776864484596e6cd1346f72b49ec30e7da55f1a94b41"}
REQUESTS = {"afd0d98bb805114e403cac728857ab5857dc837377d15d95":
            "3a419fa68fc52e7ae67e8d1fde132d48a8492072afdff628f1c40719544ef04b",
            "ea11845f77bd1e48b0d33e7966cc705d4ffb5a02b851e13a":
            "608160265507eaae1c347d56dd148b50bded67d4c16c6b4fefacb77c4380e59b"}
RUN_SHA = "45fc93c40ba601b5a216c432e3c15639aa62e1278e49de97040448f8b4716aa0"
LINEAGE = "logs/skill-regression-cycles/"+CYCLE+"/lineages/"+TARGET+".json"


def pinned(api, root, relative, sha):
    path = api.path(root, relative)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            api.fail("regression-scheduler-original-changed:"+relative)
    return path


def release_record():
    return {"schema":"toolchain.regression-unstarted-supplement-recovery.v1",
            "status":"archived-unstarted-coordinator-leases", "selector":SELECTOR, "obligations":MEMBERS,
            "original_run":{"path":OUT+"/run.json","sha256":RUN_SHA}, "run_id":RUN,
            "owner_root":str(OWNER), "owner_pid":9964, "cycle":CYCLE, "leases":KEYS,
            "native_dispatches":0, "budget_charged":False, "original_run_updated":False,
            "tests_reusable":False, "authorizes":[]}


def inspect(api, root, selector):
    if selector != SELECTOR:
        api.fail("regression-scheduler-scope")
    pinned(api, root, OUT+"/run.json", RUN_SHA)
    pinned(api, root, LEASES+"run-"+RUN+".json", "3a5456fd5932da3dab2546ba7fdc65d08bd403176bc92c4fa0a27776cae3692f")
    pinned(api, root, LINEAGE, "43f8570d45bc81ca4dfc8ef3090025e43eeac4ee152120e7b8c5cd0fc18f0d35")
    if api.path(root, BANKS+BANK+".json", exists=False).exists():
        api.fail("regression-scheduler-budget-exists")
    directory = api.path(root, OUT)
    units = {p.name for p in directory.iterdir() if p.is_dir() and p.name != "channels"}
    if units != set(REQUESTS):
        api.fail("regression-scheduler-unexpected-unit")
    for unit, sha in REQUESTS.items():
        request = api.read_json(pinned(api, root, OUT+"/"+unit+"/request.json", sha))["frozen"]
        if SELECTOR in request["selectors"] or BANK in request["budget_keys"]:
            api.fail("regression-scheduler-already-started")
    return release_record()


def require_archive(api, root):
    if api.read_json(api.path(root, ARCHIVE+"recovery.json")) != release_record():
        api.fail("regression-scheduler-recovery-changed")
    for key, sha in KEYS.items():
        pinned(api, root, ARCHIVE+key.split("-",1)[0]+".json", sha)


def _archive(api, root, selector, *, apply):
    # Caller pins the OS identities. Fixtures use the same byte checks against
    # copies of the original records, never a substitute formal owner.
    record = inspect(api, root, selector)
    receipt = api.path(root, ARCHIVE+"recovery.json", exists=False)
    if receipt.exists() and api.read_json(receipt) != record:
        api.fail("regression-scheduler-recovery-changed")
    pairs = []
    for key, sha in KEYS.items():
        name = key+".json"
        old = api.path(root, LEASES+name, exists=False)
        archive_name=ARCHIVE+key.split("-",1)[0]+".json"
        saved = api.path(root, archive_name, exists=False)
        if saved.exists():
            if not receipt.exists():
                api.fail("regression-scheduler-recovery-missing")
            pinned(api, root, archive_name, sha)
            # A newer occupant of this key belongs to another execution.
            if old.exists():
                api.fail("regression-scheduler-new-occupant")
        else:
            pinned(api, root, LEASES+name, sha)
            pairs.append((old,saved,sha))
    if apply:
        if not receipt.exists():
            _exclusive(api, receipt, record)
        for old,saved,sha in pairs:
            pinned(api, root, old.relative_to(root).as_posix(), sha)
            # Same-volume Windows rename refuses an existing archive. Preserve
            # original bytes and acquisition identity, including on replay.
            old.rename(saved)
        return _archive(api, root, selector, apply=False)
    return {"record":record, "remaining":len(pairs), "receipt":str(receipt)}


def recover(api, selector, *, apply=False):
    if selector != SELECTOR or git_state(api, OWNER, require_clean=True)["head"] != REVISION:
        api.fail("regression-scheduler-owner-or-scope")
    with ExitStack() as resources:
        for pid in (9964,33860):
            resources.enter_context(_stopped(api,pid))
        if apply:
            # Crash-released OS mutex serializes all writers of this exact archive.
            folder=api.path(OWNER,ARCHIVE.rstrip("/"),exists=False)
            folder.mkdir(parents=True,exist_ok=True)
            lock=resources.enter_context((folder/"recovery.lock").open("a+b"))
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        return _archive(api, OWNER, selector, apply=apply)


if __name__ == "__main__":
    import argparse
    import skill_baseline as api
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=("inspect","release"))
    parser.add_argument("selector", choices=(SELECTOR,))
    options=parser.parse_args()
    print(json.dumps(recover(api,options.selector,apply=options.action=="release")))

