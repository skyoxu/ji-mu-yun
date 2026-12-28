"""Ji Mu Yun BMAD 7 initiative to VDD input, ADR-0041 / ADR-0062.

This is an input projection only. It cannot run a model, create tickets, approve
an architecture, publish a legacy selection, or authorize implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import subprocess
import sys
import tempfile

import yaml

if __package__:
    from . import bmad7_runtime as runtime
else:
    import bmad7_runtime as runtime

ROOT = Path.cwd().resolve() if __name__ == "__main__" else Path(__file__).resolve().parents[2]
LOCK = Path(__file__).with_name("bmad7.lock.json")
VDD = ROOT / ".agents/skills/vdd-execution-plan/scripts"
TASK = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)+")
CAPABILITY = re.compile(r"(?:CAP-\d+|BR-\d+|R\d+|E\d{2,})")
FIELDS = ("task", "initiative", "prd", "architecture", "sources", "normative", "adopted")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError(f"Duplicate field {key}")
        obj[key] = value
    return obj


class Header(yaml.SafeLoader):
    """Reject repeated keys instead of accepting silent role changes."""


def mapping(loader, node):
    return unique(loader.construct_pairs(node, deep=True))


Header.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


def local(root, name):
    if not isinstance(name, str) or not name or any(x in name for x in ("\\", ":", "\n", "\r")):
        raise ValueError("Expected a repository-relative POSIX path")
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or path.as_posix() != name:
        raise ValueError(f"Noncanonical path {name}")
    here = root
    for part in path.parts:
        if part == ".." or part != part.rstrip(" .") or PureWindowsPath(part).is_reserved():
            raise ValueError(f"Unsafe path {name}")
        here = here / part
        try:
            mode = here.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode.st_mode) or getattr(mode, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Indirect path {name}")
    here.resolve().relative_to(root)
    return here


def load_md(data):
    lines = data.decode("utf-8-sig").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("Missing initiative frontmatter")
    end = lines.index("---", 1)
    header = yaml.load("\n".join(lines[1:end]), Loader=Header)
    if not isinstance(header, dict) or header.get("type") != "initiative":
        raise ValueError("This route consumes a BMAD initiative, not a story or epic")
    if header.get("refined") is False or header.get("status") in ("dropped", "draft"):
        raise ValueError("Unrefined, dropped or draft initiative")
    return header, lines[:end + 1], lines[end + 1:]


def sections(lines):
    """Keep the entire spec and split only rows within its capability table."""
    start = [i for i, line in enumerate(lines)
             if re.fullmatch(r"##\s+Capabilities(?: Matrix)?\s*", line, re.I)]
    if len(start) != 1:
        raise ValueError("Expected one Capabilities or Capabilities Matrix section")
    start = start[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    caps = {}
    columns = ""
    remaining = []
    for i, line in enumerate(lines):
        if start < i < end and line.strip().startswith("|"):
            cells = [v.strip() for v in line.strip().strip("|").split("|")]
            key = cells[0].strip("*" + chr(96))
            if key.lower() in ("id", "capability id"):
                columns = line
                continue
            if re.fullmatch(":?-+:?", key):
                columns += "\n" + line
                continue
            if not CAPABILITY.fullmatch(key) or len(cells) < 2 or not cells[1]:
                raise ValueError(f"Unsupported or empty capability row {key}")
            if key in caps:
                raise ValueError(f"Duplicate capability {key}")
            # Bare E01/R01 cells switch VDD to behavior-table mode. Quote
            # only those capability rows so the full original row stays visible.
            row = (columns + "\n" + line).strip()
            if re.match(r"^\|\s*[A-Z]\d{2}\s*\|", line.strip()):
                row = "\n".join("> " + part for part in row.splitlines())
            caps[key] = row
        else:
            remaining.append(line)
    if not caps:
        raise ValueError("No grounded capabilities in the initiative")
    return caps, "\n".join(remaining)


def native_index(root, path):
    # Use the installed VDD parser, including its behavior-table rules.
    saved_path = sys.path[:]
    sys.path.insert(0, str(VDD))
    try:
        import semantic_compiler
        index = semantic_compiler.build_source_index(root, path)
        result = semantic_compiler.source_preflight(root, index)
    finally:
        sys.path[:] = saved_path
    if not result["valid"]:
        raise ValueError(f"VDD source preflight failed {result['findings']}")
    return index


def projection(root, request):
    raw = local(root, request).read_bytes()
    spec = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(spec, dict) or spec.keys() != set(FIELDS):
        raise ValueError(f"Request fields must be {FIELDS}")
    task = spec["task"]
    if not isinstance(task, str) or not TASK.fullmatch(task):
        raise ValueError("Expected a task identifier such as S2-03A")
    for k in ("sources", "normative", "adopted"):
        if not isinstance(spec[k], list):
            raise ValueError(f"{k} must be a list of explicit paths")
    roles = [("initiative", spec["initiative"]), ("prd", spec["prd"]),
             ("architecture", spec["architecture"])]
    roles += [(k, v) for k in ("sources", "normative", "adopted") for v in spec[k]]
    docs, graph = {}, []
    for role, name in roles:
        file = local(root, name)
        if not name.startswith(("_bmad-output/", "docs/")) or file.suffix.lower() not in {
                ".md", ".txt", ".json", ".yaml", ".yml", ".toml"}:
            raise ValueError(f"Unsupported input {name}")
        if name.casefold() in docs or file.name.casefold() == ".memlog.md":
            raise ValueError(f"Duplicate role or memory input {name}")
        data = file.read_bytes()
        if not data.decode("utf-8-sig").strip():
            raise ValueError(f"Empty input {name}")
        docs[name.casefold()] = data
        graph.append({"path": name, "role": role, "sha256": sha(data)})
    initiative = spec["initiative"]
    stem = PurePosixPath(initiative)
    if (not stem.parent.name.startswith("initiative-") or stem.name != stem.parent.name + ".md"
            or not initiative.startswith("_bmad-output/")):
        raise ValueError("Select the native initiative-<slug>/initiative-<slug>.md")
    head, frontmatter, body = load_md(docs[initiative.casefold()])
    for field, approved in [("sources", [spec["prd"], *spec["sources"]]),
                            ("companions", [*spec["normative"], *spec["adopted"]])]:
        refs = head.get(field, [])
        # Architecture can be adopted after PO work without rewriting Sofia's input.
        if (not isinstance(refs, list) or not all(isinstance(x, str) for x in refs)
                or len(refs) != len(set(refs)) or not set(approved) <= set(refs)
                or set(refs) - set(approved) - {spec["architecture"]}):
            raise ValueError(f"Initiative {field} do not match the selected roles")
    if (spec["architecture"] in head.get("sources", [])
            and spec["architecture"] in head.get("companions", [])):
        raise ValueError("Architecture declared in two roles")
    caps, rest = sections(body)
    rest = "\n".join([*frontmatter, rest])
    anchors = {}
    blocks = [f"# {task} BMAD 7 initiative handoff\n\nInput projection only. "
              "No planning, execution or acceptance authority."]
    for key, row in caps.items():
        anchor = key.replace("CAP-", "FR-") if key.startswith("CAP-") else f"SM-{key}"
        anchors[anchor] = key
        blocks.append(f"## {anchor}: {task} / {key}\n\nSource: {initiative}\n\n{row}")
    anchors["SM-INITIATIVE"] = initiative
    blocks.append(f"## SM-INITIATIVE: {task} / initiative context\n\n{rest}")
    for item in graph:
        role, name = item["role"], item["path"]
        if role in ("prd", "sources", "initiative"):
            continue
        anchor = "SM-ARCHITECTURE" if role == "architecture" else (
            f"SM-{role.upper()}-{spec[role].index(name) + 1}")
        anchors[anchor] = name
        blocks.append(f"## {anchor}: {role}\n\nSource: {name}\n\n" +
                      docs[name.casefold()].decode("utf-8-sig"))
    # Bind provenance in the requirements bytes as well as the diagnostic record.
    bindings = {"schema": "jimuyun.bmad7.handoff.v1", "task": task, "sources": graph,
                "request": request, "request_sha256": sha(raw), "anchors": anchors,
                "release_sha256": sha(LOCK.read_bytes()), "adapter_sha256": sha(Path(__file__).read_bytes()),
                "authorizes": []}
    identity = sha(json.dumps(bindings, sort_keys=True).encode())
    blocks[0] += f"\n\nBound source graph SHA-256 {identity}."
    return ("\n\n".join(blocks).rstrip() + "\n").encode(), bindings


def verify_initiative(root, initiative):
    # Use the installed read-only PO status command. Never run write, split or
    # sync, and never discard a ticket hierarchy present in the real input.
    path = local(root, initiative)
    if (not path.is_file() or not initiative.startswith("_bmad-output/")
            or not path.parent.name.startswith("initiative-") or path.name != path.parent.name + ".md"):
        raise ValueError("Expected a local BMAD initiative document")
    cmd = [sys.executable, "-B", str(local(ROOT, "_bmad/method/scripts/tickets.py")),
           "--project-root", str(ROOT), "status", str(path.parent)]
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=60, check=False)
    if run.returncode:
        raise ValueError(f"PO status failed ({run.returncode}). Inspect the selected initiative.")
    status = json.loads(run.stdout.decode("utf-8-sig"))
    if (status.get("container_type") != "initiative" or status.get("has_spec") is not True
            or status.get("folder") != path.parent.name):
        raise ValueError("PO did not recognize a refined initiative")
    if status.get("tickets") != [] or status.get("counts", {}).get("total") != 0:
        raise ValueError("A populated ticket tree requires explicit scope reconciliation")
    return {"has_spec": True, "ticket_count": 0,
            "open_questions_count": status.get("open_questions_count"),
            "unadopted_runs": status.get("unadopted_runs", [])}


def handoff(root, request, output, *, check):
    folder = local(root, output)
    if not output.startswith(("docs/requirements/", "logs/")):
        raise ValueError("Select a fresh folder below docs/requirements or logs")
    path = local(root, output + "/vdd-input.md")
    receipt = local(root, output + "/bindings.json")
    content, info = projection(root, request)
    po = verify_initiative(root, info["sources"][0]["path"])
    if check:
        if path.read_bytes() != content:
            raise ValueError("Input bytes or source identities changed")
        index = native_index(root, path)
    else:
        if folder.exists():
            raise FileExistsError("Choose a fresh handoff directory")
        # VDD includes the repository-relative path in its source index. Stage
        # the same relative name so a failed preflight leaves no usable input.
        with tempfile.TemporaryDirectory(prefix="jmy-bmad7-") as tmp:
            stage = Path(tmp).resolve()
            preview = local(stage, output + "/vdd-input.md")
            preview.parent.mkdir(parents=True)
            preview.write_bytes(content)
            index = native_index(stage, preview)
    names = [entry["requirement_id"] for entry in index["entries"]]
    if names != list(info["anchors"]):
        raise ValueError("Ambiguous or shadowed VDD anchors")
    if any(entry["execution_context_text"] != entry["source_text"] for entry in index["entries"]):
        raise ValueError("Unexpected selector-repair context in planning input")
    info.update(requirements_sha256=sha(content), source_index_sha256=index["sha256"])
    if projection(root, request)[0] != content or (check and path.read_bytes() != content):
        raise ValueError("Sources changed during projection")
    data = (json.dumps(info, indent=2, ensure_ascii=False) + "\n").encode()
    if check:
        if receipt.read_bytes() != data:
            raise ValueError("Input binding record changed")
    else:
        folder.mkdir(parents=True, exist_ok=False)
        with receipt.open("xb") as handle:
            handle.write(data)
        with path.open("xb") as handle:
            handle.write(content)
        if native_index(root, path) != index:
            raise ValueError("Published input differs from preflight")
    return {"status": "source-preflight-passed", "task": info["task"],
            "requirements": path.relative_to(root).as_posix(),
            "anchors": names, "sha256": sha(content), "po": po, "authorizes": []}


ROUTES = {
    "prd": ("bmad-agent-pm", "prd"),
    "spec": ("bmad-agent-po", "SPEC"),
    "architecture": ("bmad-agent-architect", "arch-spine"),
}
LENSES = ("rubric-architecture", "fresh-reader", "technology-currency", "cross-unit-compatibility")


def route(root, stage, task, operation, inputs, query):
    """Use the real project adapter, including its stale and integrity decisions."""
    if not TASK.fullmatch(task):
        raise ValueError("Expected an explicit task identifier")
    for name in inputs:
        if not local(root, name).is_file():
            raise ValueError(f"Missing planning input {name}")
    payload = {"task_id": task, "stage": stage, "operation": operation, "inputs": inputs, "query": query}
    cmd = [sys.executable, "-B", "-X", "utf8", "-m", "scripts.toolchain.knowledge_query.adapter",
           "prepare-consumption", "--repository-root", str(root)]
    response = subprocess.run(cmd, cwd=root, input=json.dumps(payload).encode(),
                              capture_output=True, timeout=100)
    if not response.stdout:
        raise ValueError("No planning context returned by the repository")
    prepared = json.loads(response.stdout.decode("utf-8-sig"))
    result = prepared.get("query_result", {})
    if (response.returncode or prepared.get("status") != "prepared" or prepared.get("authorizes") != []
            or result.get("outcome") in {"blocked", "cancelled", "budget_exhausted"}):
        reason = result.get("reason_code") or prepared.get("reason") or "blocked"
        raise ValueError(f"Planning query refused: {reason}")
    if (result.get("consumer") != "bmad-planning" or result.get("stage") != stage
            or not prepared.get("queried")):
        raise ValueError("Missing verified planning consumer or query. Check direct sources.")
    name, intent = ROUTES[stage]
    return {"status": "planning-context", "task": task, "skill": str(runtime.GLOBAL / name),
            "intent": intent, "context": prepared, "authorizes": []}


def review_plan(root, request):
    """Bind native lenses to a frozen revision without self-certifying any review."""
    _, graph = projection(root, request)
    source = next(w for w in graph["sources"] if w["role"] == "architecture")
    policy = local(root, ".agents/skills/jimuyun-architecture/references/reviewer-lifecycle.md")
    rubric = runtime.GLOBAL / "bmod-method/doc-templates/rubric-architecture.md"
    cmd = [sys.executable, "-B", "-X", "utf8", str(root / "_bmad/scripts/resolve_customization.py"),
           "--project-root", str(root), "--skill", str(runtime.GLOBAL / "bmad-facilitate"),
           "--key", "workflow"]
    response = subprocess.run(cmd, cwd=root, capture_output=True, timeout=40)
    if response.returncode:
        raise ValueError("Cannot resolve effective architecture reviewers")
    workflow = json.loads(response.stdout)["workflow"]
    configured = workflow["finalize_reviewers"]
    if not isinstance(configured, list):
        raise ValueError("Malformed reviewer list")
    extra = {f"configured-{n}": item for n, item in enumerate(configured, 1)}
    return {"task": graph["task"], "architecture": source, "binding": sha(json.dumps(graph, sort_keys=True).encode()),
            "rubric_sha256": sha(rubric.read_bytes()), "policy_sha256": sha(policy.read_bytes()),
            "lenses": [*LENSES, *extra], "configured": extra, "authorizes": []}


def review_check(root, plan, path):
    """Only check the supplied evidence index. Authenticity belongs to the caller."""
    if not path.startswith("logs/"):
        raise ValueError("Review index must be an explicit logs path")
    data = json.loads(local(root, path).read_bytes(), object_pairs_hook=unique)
    if data.get("plan") != plan:
        raise ValueError("Review plan or frozen inputs changed. Repeat the complete review.")
    records = data["reviews"]
    if not isinstance(records, dict) or set(records) != set(plan["lenses"]):
        raise ValueError("Missing or unexpected review lens")
    ids, paths, hashes = set(), set(), set()
    for lens, row in records.items():
        name, agent, expected = row["path"], row["agent"], row["sha256"]
        if (not isinstance(agent, str) or not agent.strip() or agent in ids
                or row["status"] != "completed" or row["revision"] != plan["architecture"]["sha256"]
                or not name.startswith("logs/") or name.casefold() in paths or expected in hashes):
            raise ValueError(f"Missing independent completion for {lens}")
        raw = local(root, name).read_bytes()
        if not raw.strip() or sha(raw) != expected:
            raise ValueError(f"Missing or changed evidence for {lens}")
        ids.add(agent)
        paths.add(name.casefold())
        hashes.add(expected)
    return {"status": "review-index-consistent", "task": plan["task"], "authorizes": []}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    modes = args.add_subparsers(dest="action", required=True)
    modes.add_parser("doctor")
    modes.add_parser("init")
    cli = modes.add_parser("route")
    cli.add_argument("--stage", choices=ROUTES, required=True)
    cli.add_argument("--task", required=True)
    cli.add_argument("--operation", choices=["create", "update", "resume", "repair"], default="create")
    cli.add_argument("--input", action="append", required=True)
    cli.add_argument("--query", required=True)
    for action in ("prepare", "check", "review-plan", "review-check"):
        parser = modes.add_parser(action)
        parser.add_argument("--request", required=True)
        if action in ("prepare", "check"):
            parser.add_argument("--out", required=True)
        if action == "review-check":
            parser.add_argument("--reviews", required=True)
    options = args.parse_args()
    try:
        status = runtime.ensure(ROOT, init=options.action == "init")
        if options.action == "route":
            status = route(ROOT, options.stage, options.task, options.operation, options.input, options.query)
        elif options.action in ("prepare", "check"):
            status = handoff(ROOT, options.request, options.out, check=options.action == "check")
        elif options.action in ("review-plan", "review-check"):
            status = review_plan(ROOT, options.request)
            if options.action == "review-check":
                status = review_check(ROOT, status, options.reviews)
        print(json.dumps(status))
    except (ValueError, OSError, KeyError, TypeError, yaml.YAMLError, ImportError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "authorizes": []}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
