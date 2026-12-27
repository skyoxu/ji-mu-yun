"""ADR-0041: preview declared slice inputs without scheduling or granting reuse."""
from collections import defaultdict, deque
import argparse
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from task_ledger import digest, exact

sys.path.insert(0, str(ROOT / ".agents/skills/vdd-execution-plan/scripts"))
from execution_contract import bind_slice_dependencies, derive_slice_dependencies

FIELDS = ("production_owners", "allowed_write_paths", "execution_snapshot_paths", "planned_new_files")


def unique_fields(pairs):
    # A VDD bundle is not a ledger record. Keep duplicate-key rejection.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON key in plan")
    return fields


def file_name(value):
    if (not isinstance(value, str) or value in ("", ".") or any(ch in value for ch in "\\:\0*?")
            or PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts
            or PurePosixPath(value).as_posix() != value):
        raise ValueError("expected a canonical repository-relative file path")
    return value


def analyze(plan, paths):
    """Intersect explicit file declarations first. Only VDD edges propagate review."""
    if (not isinstance(plan, dict) or plan.get("schema_version") != "vdd.semantic-plan-bundle.v1"
            or not isinstance(plan.get("plan_id"), str) or not plan["plan_id"]
            or not isinstance(plan.get("slices"), list) or not plan["slices"]
            or not isinstance(plan.get("obligations"), list) or not plan["obligations"]):
        raise ValueError("expected a populated VDD semantic plan bundle")
    slices = plan["slices"]
    for row in slices:
        if (not isinstance(row.get("slice_id"), str) or not row["slice_id"]
                or not isinstance(row.get("obligation_ids"), list) or not row["obligation_ids"]
                or not row.get("execution_snapshot_paths")):
            raise ValueError("missing slice identity, obligations or execution snapshot")
    graph = derive_slice_dependencies(plan["obligations"], slices)
    bind_slice_dependencies([dict(row) for row in slices], graph)
    requested = {file_name(path) for path in paths}
    matches = defaultdict(dict)
    direct = set()
    consumers = defaultdict(set)
    for sid, upstream in graph.items():
        for source in upstream:
            consumers[source].add(sid)
    for row in slices:
        for field in FIELDS:
            if not isinstance(row.get(field), list):
                raise ValueError("missing or invalid slice field: " + field)
            for path in requested.intersection({file_name(p) for p in row[field]}):
                matches[path].setdefault(field, []).append(row["slice_id"])
                direct.add(row["slice_id"])

    seen, pending = set(direct), deque(direct)
    while pending:
        children = consumers[pending.popleft()] - seen
        seen.update(children)
        pending.extend(children)
    return {"scope": "declared-paths-only", "plan_id": plan["plan_id"], "authorizes": [],
            "matches": dict(matches), "unmatched_paths": sorted(requested - matches.keys()),
            "direct_slices": sorted(direct), "downstream_review_only": sorted(seen - direct)}


def git(root, *args):
    return subprocess.run(["git", "--no-optional-locks", *args], cwd=root, check=True,
                          capture_output=True, timeout=30).stdout.decode("utf-8")


def changed_paths(root, before, after):
    # With rename detection off a move reports both the removed and added name.
    output = git(root, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                 "--no-textconv", before, after, "--")
    return output.removesuffix("\0").split("\0") if output else []


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--plan", required=True, help="Repository-relative semantic-plan-bundle.v1.json")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--path", action="append", help="Exact planned file, repeat for a batch")
    source.add_argument("--diff", nargs=2, metavar=("BEFORE", "AFTER"), help="Two Git commits")
    args = parser.parse_args()
    try:
        plan_path = file_name(args.plan.replace("\\", "/"))
        raw = exact(ROOT, plan_path).read_bytes()
        if args.diff:
            commits = [git(ROOT, "rev-parse", "--verify", "--end-of-options", rev + "^{commit}").strip()
                       for rev in args.diff]
            paths = changed_paths(ROOT, *commits)
        else:
            commits = []
            paths = [p.replace("\\", "/") for p in args.path]
        result = analyze(json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields), paths)
        result.update(plan_sha256=digest(raw), commits=commits)
    except (ValueError, KeyError, AttributeError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc), "authorizes": []}))
        return 1
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
