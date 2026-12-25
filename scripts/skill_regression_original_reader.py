"""Delegate an exact, already sealed parent to its original reader. No disk certificates."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import json
import os
import subprocess
import sys


ROOT = Path("C:/Windows/Temp/jmy-c446-catalog-once-01")
ORIGINAL = Path("C:/Windows/Temp/s2sched017-registered")
REVISION = "74686b0dcbceb2ae0a1729a39345d901bbbbd8eb"
HEAD = "d586d9932a39ec216df7a9e29d78103946992916e4e15c8efbb9c65eabfb7bb2"
LOCATION = f"logs/skill-regression-receipt-successors/{HEAD}/successor.json"
_SESSION = ContextVar("verified-original-issuers", default=None)


def _git(*args):
    return subprocess.check_output(["git","--no-optional-locks","-C",str(ORIGINAL),*args],text=True).strip()


def _original_identity():
    if (ORIGINAL.resolve()!=ORIGINAL or Path(_git("rev-parse","--show-toplevel")).resolve()!=ORIGINAL
            or _git("rev-parse","HEAD") != REVISION or _git("status","--porcelain=v1")):
        raise ValueError("regression-original-reader-identity")


class _ReadonlyGit(subprocess.Popen):
    def __init__(self, args, *pos, **kw):
        if isinstance(args,(list,tuple)) and args and Path(str(args[0])).name.lower() in {"git","git.exe"}:
            env=kw.get("env")
            kw["env"]={**(os.environ if env is None else env),"GIT_OPTIONAL_LOCKS":"0"}
        super().__init__(args,*pos,**kw)


def _observe():
    # This process reads code only from the independently pinned original checkout.
    # The frozen RUN may name an issuer, but cannot choose the validator.
    _original_identity()
    subprocess.Popen = _ReadonlyGit
    sys.path.insert(0,str(ORIGINAL/"scripts"))
    import skill_baseline as api
    import skill_regression_orchestrator as orch
    import skill_regression_s2_frozen_dispatch as fresh
    for module in (api,orch,fresh):
        if Path(module.__file__).resolve().parent != ORIGINAL/"scripts":
            raise ValueError("regression-original-reader-identity")
    raw=(ROOT/LOCATION).read_bytes()
    if api.digest(raw) != HEAD:
        raise ValueError("regression-original-reader-head")
    sealed=orch._successor_record(api,ROOT,LOCATION)
    rows={r["obligation"]:r for r in sealed["sources"]}
    original_check=fresh._check_static_projection
    proofs={}
    def observe(api,root,base,parent,group,oid,location,state,actual,gate,produced,cycle):
        original_check(api,root,base,parent,group,oid,location,state,actual,gate,produced,cycle)
        row=rows[oid]
        if (root!=ROOT or base!=sealed["parent"] or row["source"]["path"]!=location
                or state["attempts"]!=[row["attempt"]] or oid in proofs):
            raise ValueError("regression-original-reader-source")
        gate_file=api.path(root,Path(location).parents[1].as_posix()+".launch.json")
        gate_bytes=gate_file.read_bytes()
        if json.loads(gate_bytes)!=gate:
            raise ValueError("regression-original-reader-source")
        proofs[oid]={"source":row["source"],"attempt":row["attempt"],"gate":api.digest(api.wire(gate)),
                     "gate_bytes":api.digest(gate_bytes)}
    fresh._check_static_projection=observe
    view=orch.read_receipt_successor(api,ROOT,LOCATION)
    expected={oid for oid,r in rows.items() if fresh.matches_path(view["plan"]["obligations"][oid]["selector"],
                                                                  r["source"].get("path",""))}
    if (view["passed"]!=206 or view["required"]!=268 or view["parent"]!=sealed["parent"]
            or view["sources"]!=sealed["sources"] or set(proofs)!=expected or (ROOT/LOCATION).read_bytes()!=raw):
        raise ValueError("regression-original-reader-coverage")
    _original_identity()
    return {"head":HEAD,"parent":view["parent"],"sources":view["sources"],"proofs":proofs}


class _Session:
    def __init__(self):
        self.proofs=None

    def load(self,api,root):
        if root!=ROOT or api.digest((root/LOCATION).read_bytes())!=HEAD:
            api.fail("regression-original-reader-head")
        if self.proofs is None:
            _original_identity()
            result=subprocess.run([sys.executable,"-X","utf8","-B",str(Path(__file__).resolve()),"read"],
                                  cwd=ROOT,stdout=subprocess.PIPE,check=True)
            if len(result.stdout)>128*1024:
                api.fail("regression-original-reader-response")
            value=json.loads(result.stdout)
            sealed=json.loads((root/LOCATION).read_bytes())
            if (value["head"]!=HEAD or value["parent"]!=sealed["parent"] or value["sources"]!=sealed["sources"]
                    or not isinstance(value["proofs"],dict) or not value["proofs"]):
                api.fail("regression-original-reader-response")
            by_id={row["obligation"]:row for row in sealed["sources"]}
            for oid,proof in value["proofs"].items():
                if (oid not in by_id or proof["source"]!=by_id[oid]["source"]
                        or proof["attempt"]!=by_id[oid]["attempt"]):
                    api.fail("regression-original-reader-response")
            self.proofs=value["proofs"]
        return self.proofs


@contextmanager
def original_reader_session():
    current=_SESSION.get()
    if current is not None:
        yield current
        return
    session=_Session()
    token=_SESSION.set(session)
    try:
        yield session
    finally:
        _SESSION.reset(token)


def verify_issuer(api,root,oid,location,attempt,gate):
    session=_SESSION.get()
    if session is None or session.proofs is None or oid not in session.proofs:
        return False
    proof=session.proofs[oid]
    if (proof["source"]["path"]!=location or proof["attempt"]!=attempt
            or api.digest(api.wire(gate))!=proof["gate"]
            or api.digest(api.path(root,Path(location).parents[1].as_posix()+".launch.json").read_bytes())!=proof["gate_bytes"]
            or api.digest(api.path(root,location).read_bytes())!=proof["source"]["sha256"]):
        api.fail("regression-original-reader-source")
    return True


def needs_original_reader(api,root,record):
    if root!=ROOT or not (root/LOCATION).is_file():
        return False
    raw=(root/LOCATION).read_bytes()
    if api.digest(raw)!=HEAD:
        api.fail("regression-original-reader-head")
    anchored=json.loads(raw)
    if anchored["parent"]!=record["parent"]:
        return False
    members={r["obligation"]:r for r in record["sources"]}
    return all(members.get(r["obligation"])==r for r in anchored["sources"])


if __name__=="__main__":
    if sys.argv[1:]!=["read"]:
        raise SystemExit(2)
    print(json.dumps(_observe(),separators=(",",":")))
