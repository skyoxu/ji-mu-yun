"""BMAD 7.3.0 device install and worktree runtime. ADR-0041 / ADR-0062.

The Git hook runs this trusted user copy with isolated Python. Never execute
code from a newly checked out worktree or install over historical modules.
"""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
LOCK = HERE / "bmad7.lock.json"
GLOBAL = Path.home() / ".agents" / "skills"
CONFIG = """[core]
project_name = "jimuyun"
output_folder = "{project-root}/_bmad-output"

[modules.core-tools]
design_system = ""

[modules.method]
repo_topology = "monorepo"
"""
LEGACY = {"bmad-spec", "bmad-architecture", "bmad-prd", "bmad-quick-dev"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plain(root, relative):
    path = root
    for name in Path(relative).parts:
        if name in (".", "..") or Path(name).anchor:
            raise ValueError(f"Unsafe path {relative}")
        path /= name
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Indirect path {path}")
    return path


def files(folder):
    if not folder.exists():
        return
    if not folder.is_dir():
        raise ValueError(f"Expected folder {folder}")
    for entry in folder.iterdir():
        plain(folder, entry.name)
        if entry.name == "__pycache__" or entry.suffix == ".pyc":
            continue
        if entry.is_dir():
            yield from files(entry)
        else:
            yield entry


def distribution():
    pin = json.loads(LOCK.read_bytes())
    if (pin["version"] != "7.3.0" or pin["commit"] != "8ab4695d53138a554fb473030fd11cfb47c6dafc"
            or set(pin["modules"]) != {"core-tools", "method", "toolsmith"}):
        raise ValueError("Unexpected BMAD release lock")
    plain(Path.home(), ".agents/skills")
    names = set()
    for code, group in pin["modules"].items():
        marker = "bmod-" + code
        manifest = plain(GLOBAL, marker + "/bmod.toml")
        meta = tomllib.loads(manifest.read_text("utf-8"))["bmod"]
        folders = sorted([marker, *meta["skills"]])
        if (meta["version"] != pin["version"] or meta["code"] != code
                or folders != group["folders"]):
            raise ValueError(f"Wrong module {code}")
        names.update(folders)
        inventory = {file.relative_to(GLOBAL).as_posix(): digest(file)
                     for name in folders for file in files(plain(GLOBAL, name))}
        if (len(inventory) != group["file_count"]
                or hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
                != group["digest"]):
            raise ValueError(f"BMAD files changed in {code}")
    return pin, names


def check_workspace(root, names, pin):
    for rel in (".agents/skills", ".codex/skills"):
        folder = plain(root, rel)
        if folder.is_dir():
            for child in folder.iterdir():
                if child.name.casefold() in names | LEGACY:
                    raise ValueError(f"Project BMAD shadows the global install at {child}")
    local = plain(root, "scripts/toolchain/bmad7.lock.json")
    if local.exists() and digest(local) != digest(LOCK):
        raise ValueError("Workspace BMAD lock differs from the device lock")
    runtime = plain(root, "_bmad")
    for name in ("_config", "bmm", "core"):
        if (runtime / name).exists():
            raise ValueError("Preserve the historical runtime in its original checkout")
    for name in ("scripts", "method/scripts"):
        for file in files(plain(runtime, name)):
            rel = file.relative_to(root).as_posix()
            if pin["runtime"].get(rel) != digest(file):
                raise ValueError(f"Unrecognized runtime file {rel}")
    config = plain(runtime, "config.toml")
    if config.exists():
        cfg = tomllib.loads(config.read_text("utf-8-sig"))
        core = cfg.get("core", {})
        if (core.get("project_name") != "jimuyun"
                or core.get("output_folder") != "{project-root}/_bmad-output"
                or cfg.get("modules", {}).get("method", {}).get("repo_topology") != "monorepo"):
            raise ValueError("Existing BMAD project configuration needs reconciliation")
    plain(root, "_bmad-output")



def overrides():
    # Native BMAD override files are device-local. Scope the additional
    # architecture review to the actual spine instead of every facilitated doc.
    query = (
        "Ji Mu Yun: for an actual {stage} task with known inputs, before factual decisions run the "
        "repository's scripts.toolchain.knowledge_query.adapter prepare-consumption --repository-root . "
        "via python -B -m from the real worktree. Supply UTF-8 JSON on stdin with stage={stage}, "
        "operation (create/update/resume/repair), task_id, inputs and query. Use bmad-planning only. "
        "Stop on blocked or integrity failure. Inspect verified sources directly, record adoption or "
        "rejection, reason, source hashes, consumer and read identity in the native record. "
        "Do not treat missing, stale or zero-match context as a successful lookup. No publication."
    )
    review = (
        "Ji Mu Yun architecture spine only: use Thorough depth. Before dispatch apply "
        ".agents/skills/jimuyun-architecture/references/reviewer-lifecycle.md. Freeze the revision and "
        "run the complete rubric, fresh reader, all configured reviewers, a technology currency and "
        "real-world verification reviewer, and an adversarial cross-unit compatibility reviewer. "
        "Keep separate real terminal evidence for each lens. Re-run the full set on material changes. "
        "No merged standard pass, approval or automatic implementation."
    )
    values = {}
    for skill, stage in [("bmad-agent-pm", "prd"), ("bmad-agent-po", "spec"),
                         ("bmad-agent-architect", "architecture")]:
        steps = [query.format(stage=stage)]
        if stage == "architecture":
            steps.append(review)
        text = "[agent]\nactivation_steps_prepend = " + json.dumps(steps) + "\n"
        if stage == "spec":
            text += ('\n[workflow]\nspec_before = "For a Ji Mu Yun VDD initiative, preserve the '
                     'PRD, explicit source roles, capability IDs and acceptance conditions. Stop '
                     'after SPEC. No TICKETS, commits, tracker writes or publication without '
                     'explicit authorization."\n')
        values[f"_bmad/custom/{skill}.user.toml"] = text.encode()
    values["_bmad/custom/bmad-facilitate.user.toml"] = (
        "[workflow]\nactivation_steps_prepend = " + json.dumps([review]) + "\n"
    ).encode()
    return values


def initialize(root, pin):
    """Stage official setup outside the worktree. Only create absent files."""
    if not all(plain(root, p).is_file() for p in (
        "AGENTS.md", "scripts/toolchain/knowledge_query/adapter.py",
        ".agents/skills/vdd-execution-plan/SKILL.md"
    )):
        raise ValueError("Expected a complete Ji Mu Yun checkout")
    targets = [*pin["runtime"], "_bmad/config.toml", "_bmad/custom/.gitignore",
               "_bmad/render/.gitignore"]
    custom = overrides()
    for name, data in custom.items():
        existing = plain(root, name)
        if existing.exists() and existing.read_bytes() != data:
            raise ValueError(f"Existing customization needs reconciliation: {name}")
    missing = [rel for rel in [*targets, *custom] if not plain(root, rel).is_file()]
    if not missing:
        return []
    with tempfile.TemporaryDirectory(prefix="jmy-bmad-") as scratch:
        stage = Path(scratch).resolve()
        (stage / "_bmad").mkdir()
        (stage / "_bmad/config.toml").write_bytes(CONFIG.encode())
        skill = GLOBAL / "bmad"
        cmd = [sys.executable, "-I", "-B", str(skill / "scripts/setup.py"),
               "--project-root", str(stage), "--skill", str(skill), "--root", str(GLOBAL)]
        result = subprocess.run(cmd, cwd=stage, capture_output=True, timeout=60)
        if result.returncode:
            raise ValueError("Global BMAD setup failed: " + result.stderr.decode("utf8", "replace")[:350])
        setup = json.loads(result.stdout)
        if any(setup.get(k) for k in ("problems", "pending_questions", "unmet_requirements",
                                      "missing_module_records", "duplicate_skills")):
            raise ValueError("Incomplete BMAD setup")
        if not all((stage / f).is_file() for f in targets) or any(
                digest(stage / f) != sha for f, sha in pin["runtime"].items()):
            raise ValueError("Generated runtime differs from lock")
        for rel in missing:
            target = plain(root, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            data = custom[rel] if rel in custom else (stage / rel).read_bytes()
            try:
                with target.open("xb") as stream:
                    stream.write(data)
            except FileExistsError:
                if target.read_bytes() != data:
                    raise
    return missing


def ensure(root, *, init=False):
    root = Path(root).resolve(strict=True)
    pin, names = distribution()
    check_workspace(root, names, pin)
    added = initialize(root, pin) if init else []
    if added:
        check_workspace(root, names, pin)
    if not (root / "_bmad/config.toml").is_file() or any(
            not plain(root, path).is_file() or digest(root / path) != sha
            for path, sha in pin["runtime"].items()):
        raise ValueError("Missing project runtime. Run init in this worktree.")
    for rel, expected in overrides().items():
        target = plain(root, rel)
        if not target.is_file() or target.read_bytes() != expected:
            raise ValueError(f"Missing or different Ji Mu Yun override {rel}")
    return {"status": "current", "version": pin["version"], "commit": pin["commit"],
            "scope": "global", "skills_root": str(GLOBAL), "project": str(root),
            "modules": list(pin["modules"]), "runtime_files": len(pin["runtime"]),
            "created": added, "authorizes": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "doctor", "checkout"])
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.project_root.resolve()
    try:
        if args.action == "checkout":
            # Do not populate old branches, sparse projections or historical installations.
            if not (root / "scripts/toolchain/knowledge_query/adapter.py").is_file():
                return 0
            if not (root / ".agents/skills/vdd-execution-plan/SKILL.md").is_file():
                return 0
        status = ensure(root, init=args.action != "doctor")
        if args.action != "checkout" or status["created"]:
            print(json.dumps(status))
    except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "authorizes": []}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
