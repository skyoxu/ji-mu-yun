"""Check a reviewed Windows merge candidate before delivery (ADR-0041, ADR-0042).

Run from a trusted checkout with the qualified interpreter. This invokes the
candidate's public entry points. It does not publish, admit or accept a build.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import subprocess
import sys

ENTRIES = {"vdd": "scripts/vdd/compile_plan.py", "quick-dev": "scripts/quick_dev/run.py"}
READER = "scripts/skill_admission_release.py"
RELEASE = "scripts/skill-releases/windows-py3.12.json"


def process(root, args):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("GIT_") and k.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", PYTHONUTF8="1")
    return subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=180)


def git(root, *args):
    result = process(root, ["git", "--literal-pathspecs", *args])
    if result.returncode:
        raise ValueError("git " + args[0] + " failed: " + result.stderr.decode(errors="replace")[:300])
    return result.stdout.decode("utf-8").rstrip("\n")


def snapshot(root, base, head):
    if not all(re.fullmatch("[0-9a-f]{40}", value) for value in (base, head)):
        raise ValueError("expected full base and head commit IDs")
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("candidate must be the checkout root")
    if git(root, "rev-parse", "HEAD") != head:
        raise ValueError("checkout differs from reviewed head")
    if git(root, "merge-base", base, head) != base:
        raise ValueError("candidate must include the current target base")
    changed = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if changed:
        raise ValueError("dirty candidate: " + repr(changed.split("\0")[:10]))
    return git(root, "rev-parse", "HEAD^{tree}")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_files(source, names):
    # Explicit roots include ignored files. Never silently skip an untracked plan.
    for name in names:
        rel = PurePosixPath(name)
        if not rel.parts or rel.as_posix() != name or "\\" in name or ":" in name or (
                PureWindowsPath(name).anchor or ".." in rel.parts):
            raise ValueError("invalid relative input: " + name)
        path = source / rel
        for parent in [path, *path.parents]:
            if parent == source:
                break
            if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)() or parent.name.lower() == ".git":
                raise ValueError("indirect or Git administrative input: " + name)
        if path.is_file():
            yield name
        elif path.is_dir():
            children = sorted(path.iterdir())
            if not children:
                raise ValueError("empty input directory: " + name)
            yield from source_files(source, [p.relative_to(source).as_posix() for p in children])
        else:
            raise ValueError("missing source input: " + name)


def compare_inputs(root, head, source, names):
    tracked = {}
    for row in git(root, "ls-tree", "-rz", head).split("\0"):
        if row:
            header, name = row.split("\t", 1)
            tracked[name] = header.split()
    results = {}
    for name in sorted(set(source_files(source, names))):
        path = root / name
        expected = digest(source / name)
        if name not in tracked:
            state = "not-in-commit"
        elif tracked[name][0] not in {"100644", "100755"} or not path.is_file() or path.resolve() != path:
            state = "missing-or-indirect"
        elif digest(path) != expected or git(root, "hash-object", "--no-filters", "--", name) != tracked[name][2]:
            state = "different-bytes"
        else:
            state = "match"
        results[name] = {"sha256": expected, "state": state}
    return results


def admission(root, release, name):
    proc = process(root, [sys.executable, "-B", ENTRIES[name], "--admission-receipt"])
    if proc.returncode:
        raise ValueError((proc.stderr or proc.stdout).decode(errors="replace")[-500:].strip()
                         or "entry refused")
    receipt = json.loads(proc.stdout)
    skill = release["skills"][name]
    expected = dict(skill["source_receipt"], admission_subject="skill-content",
                    core_sha256=skill["core_sha256"], startup_reader_sha256=digest(root / READER),
                    runtime_qualification_sha256=release["source_qualification_sha256"])
    if (receipt != expected or receipt["skill"] != name or receipt["status"] != "admitted"
            or receipt["scope"] != "full" or receipt["waived"] != 0
            or not receipt["passed"] == receipt["required"] > 0):
        raise ValueError("public receipt differs from the full qualified release")
    return receipt


ERRORS = (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError)


def check(root, base, head, source, names):
    report = {"base": base, "head": head, "errors": [], "receipts": {}, "inputs": {},
              "mode": "handoff" if source else "toolchain-only"}
    errors = report["errors"]
    try:
        report["tree"] = snapshot(root, base, head)
        if source:
            if not names or source == root:
                raise ValueError("provide independent source and explicit handoff inputs")
            inputs = compare_inputs(root, head, source, names)
            report["inputs"] = inputs
            errors.extend(name + ": " + result["state"] for name, result in inputs.items()
                          if result["state"] != "match")
        release = json.loads((root / RELEASE).read_bytes())
        for name in ENTRIES:
            try:
                report["receipts"][name] = admission(root, release, name)
            except ERRORS as exc:
                errors.append(name + ": " + str(exc))
        if len(report["receipts"]) == len(ENTRIES):
            vdd, quick = (report["receipts"][key] for key in ENTRIES)
            if any(vdd[k] != quick[k] for k in ("run_id", "head", "certificate")):
                errors.append("entry points disagree on the qualified release")
        if snapshot(root, base, head) != report["tree"]:
            errors.append("candidate changed during check")
    except ERRORS as exc:
        errors.append(str(exc))
    report["status"] = "blocked" if errors else "consistent"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--toolchain-only", action="store_true")
    mode.add_argument("--source", type=Path)
    parser.add_argument("--input", action="append", default=[])
    args = parser.parse_args()
    if bool(args.input) != bool(args.source):
        parser.error("--source and one or more --input paths must be supplied together")
    report = check(args.candidate.resolve(), args.base, args.head,
                   args.source.resolve() if args.source else None, args.input)
    print(json.dumps(report, sort_keys=True))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
