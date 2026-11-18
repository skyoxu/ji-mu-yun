"""Fail-closed TC-D1 execution bindings (Accepted ADR-0058 and ADR-0060).

Repository Git objects are the existing-validator source of record. A candidate
descriptor cannot approve changed validator dependencies. Alternative validator
approval and Consumer exceptions remain C3 decisions outside this adapter.
"""
from __future__ import annotations

import ast
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import secrets
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import time
from functools import lru_cache
from pathlib import Path

TRUST_BASELINE = "e289d7d3f8572595ca28c498adc798d1fa2a2bf7"
# Accepted ADR-0058, 2026-10-14: maintainer-approved threefold time margin.
TIMEOUT_SECONDS = 180
REPLAY_TIMEOUT_SECONDS = 360
FRESH_REPLAY_ORCHESTRATION_SECONDS = 900
MATRIX_TIMEOUT_SECONDS = 360
PROCESS_TRANSPORT_SECONDS = 1080
OUTPUT_LIMIT = 8 * 1024 * 1024
PACKAGE_ROOTS = (".agents/skills/run-refactor-implementation-acceptance", ".agents/skills/vdd-execution-plan")
SOURCE_ROOTS = (*PACKAGE_ROOTS, ".agents/skills/quick-dev-tdd-adapter", "scripts/sc", "scripts/python", "scripts/toolchain", "scripts/vdd", "scripts/quick_dev", "knowledge", "docs/adr")
CONSUMERS = (
    ("vdd-execution-plan", ".agents/skills/vdd-execution-plan/scripts/validate_skill_contract.py"),
    ("run-refactor-implementation-acceptance", ".agents/skills/run-refactor-implementation-acceptance/scripts/acceptance_cli.py"),
    ("workflow-model-routing", "scripts/sc/tests/test_workflow_model_routing.py"),
)
KNOWLEDGE_CALLER = "scripts/python/validate_knowledge_workflow_integration.py"
KNOWLEDGE_CHECKS = {
    "knowledge-workflow-vdd-package": "vdd-contract",
    "knowledge-workflow-acceptance-package": "refactor-acceptance-package",
}

# Accepted ADR-0058: nested stages inherit one entry-owned deadline.
_REPLAY_DEADLINE = ContextVar("tc_d1_replay_deadline", default=None)


def remaining_timeout(limit: float, stage: str) -> float:
    deadline = _REPLAY_DEADLINE.get()
    if deadline is None:
        return limit
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("replay orchestration timed out at " + stage)
    return min(limit, remaining)


@contextmanager
def replay_budget(seconds: float = FRESH_REPLAY_ORCHESTRATION_SECONDS):
    if isinstance(seconds, bool) or not math.isfinite(seconds) or not 0 < seconds <= FRESH_REPLAY_ORCHESTRATION_SECONDS:
        raise ValueError("replay orchestration time budget is outside the bounded adapter")
    inherited = _REPLAY_DEADLINE.get()
    token = None
    if inherited is None:
        token = _REPLAY_DEADLINE.set(time.monotonic() + seconds)
    try:
        remaining_timeout(seconds, "entry")
        yield
        remaining_timeout(seconds, "completion")
    finally:
        if token is not None:
            _REPLAY_DEADLINE.reset(token)


def sha(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def canonical(value) -> str:
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def relative(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or any(character in name for character in ("\\", "\n", "\r", "\0")):
        raise ValueError("path must be a normalized repository-relative identity")
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != name:
        raise ValueError("path must be a normalized repository-relative identity")
    result = root / path
    result.resolve().relative_to(root.resolve())
    return result


def files(root: Path, names) -> list[Path]:
    result = set()
    resolved_root = root.resolve()
    for name in names:
        path = relative(root, name)
        candidates = path.rglob("*") if path.is_dir() else (path,)
        for item in candidates:
            remaining_timeout(TIMEOUT_SECONDS, "file-enumeration")
            if item.is_symlink():
                raise ValueError("symlink is not a supported replay input: " + name)
            if item.is_file() and "__pycache__" not in item.parts and item.suffix != ".pyc":
                item.resolve().relative_to(resolved_root)
                result.add(item)
    # Git identities are case-sensitive POSIX paths. Path ordering on Windows
    # case-folds names and must not determine membership or content identity.
    return sorted(result, key=lambda path: path.relative_to(root).as_posix().encode("utf-8"))


def bindings(root: Path, names) -> list[dict]:
    return [{"path": p.relative_to(root).as_posix(), "sha256": sha(p.read_bytes())} for p in files(root, names)]


def child_environment() -> dict:
    # Do not inherit candidate Python injection or arbitrary model credentials.
    permitted = ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LC_ALL", "TC_D1_NATIVE_TRACE_DIR")
    if os.name == "nt":
        # CPython's Windows user site is rooted in this standard OS directory.
        permitted += ("APPDATA",)
    value = {name: os.environ[name] for name in permitted if name in os.environ}
    value.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    return value


def _terminate_owned(process: subprocess.Popen) -> None:
    """Reap only this launched tree, including descendants with new sessions."""
    if os.name == "nt":
        job = getattr(process, "_tc_d1_job", None)
        if job is not None:
            job.terminate()
            process.wait(timeout=5)
            return
        stopped = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                 capture_output=True, timeout=10, check=False)
        if stopped.returncode and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
            raise ValueError("owned process tree cleanup failed")
    else:
        relations = {}
        proc = Path("/proc")
        if proc.is_dir():
            namespace = os.readlink(proc / "self/ns/pid")
            entries = []
            for directory in proc.iterdir():
                if not directory.name.isdigit():
                    continue
                try:
                    if os.readlink(directory / "ns/pid") != namespace:
                        continue
                    fields = (directory / "stat").read_text().rpartition(")")[2].split()
                    status = dict(line.split(":", 1) for line in (directory / "status").read_text().splitlines())
                    pid = int(status.get("NSpid", str(directory.name)).split()[-1])
                    group = int(status.get("NSpgid", fields[2]).split()[-1])
                    entries.append((int(directory.name), pid, int(fields[1]), group, fields[19], directory))
                except (OSError, ValueError, IndexError):
                    continue
            # A container can expose host /proc while Popen/signal use local
            # IDs. Never equate IDs from unrelated PID namespaces.
            local = {host: pid for host, pid, *_ in entries}
            relations = {pid: (local.get(parent), group, started, directory)
                         for _, pid, parent, group, started, directory in entries}
        else:
            # Non-Linux POSIX fallback contains IDs only, never argv or env.
            result = subprocess.run(["/bin/ps", "-eo", "pid=,ppid=,pgid="],
                                    capture_output=True, timeout=5, check=True)
            for line in result.stdout.splitlines():
                pid, parent, group = map(int, line.split())
                relations[pid] = (parent, group, None, None)
        owned = {process.pid: 0}
        while True:
            added = {pid: owned[parent] + 1 for pid, (parent, _, _, _) in relations.items()
                     if pid not in owned and parent in owned}
            if not added:
                break
            owned.update(added)
        groups = []
        for pid in sorted(owned, key=owned.get, reverse=True):
            if pid not in relations:
                continue
            _, group, started, directory = relations[pid]
            try:
                if proc.is_dir():
                    current = (directory / "stat").read_text().rpartition(")")[2].split()
                    if current[19] != started:
                        continue
                if group in owned and group not in groups and group != os.getpgrp():
                    groups.append(group)
            except (OSError, IndexError):
                continue
        if process.pid not in groups:
            groups.append(process.pid)
        for group in groups:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass
    process.wait(timeout=5)


def start_owned(command, **options):
    """Contain the native tree before it can execute, including nested jobs."""
    if os.name != "nt":
        return subprocess.Popen(command, start_new_session=True, **options)
    if __package__:
        from .skill_replay_windows_job import WindowsJob
    else:
        # Native replay runs with Python isolation (-I -S), so the script
        # directory is not importable by module name. Load the sibling
        # implementation from its repository-bound path instead.
        module_path = Path(__file__).with_name("skill_replay_windows_job.py")
        specification = importlib.util.spec_from_file_location("tc_d1_windows_job", module_path)
        if specification is None or specification.loader is None:
            raise ImportError("cannot load Windows Job implementation")
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        WindowsJob = module.WindowsJob
    job = WindowsJob()
    process = None
    try:
        process = subprocess.Popen(command, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | 0x4, **options)
        process._tc_d1_job = job
        job.assign_and_resume(process)
        return process
    except BaseException:
        try:
            if process is not None:
                process.kill()
                process.wait(timeout=5)
        finally:
            job.close()
        raise


def close_owned(process):
    job = getattr(process, "_tc_d1_job", None)
    if job is not None:
        try:
            job.terminate()
        finally:
            job.close()
    elif os.name != "nt":
        # A normal exit must also release inherited file descriptors held by
        # descendants in this transport's own session/process group.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def process_trace(process, command, root, timeout, phase, **fields):
    """Append diagnostic lifecycle events; they never grant result authority."""
    destination = os.environ.get("TC_D1_NATIVE_TRACE_DIR")
    if not destination:
        return
    directory = Path(destination)
    if not directory.is_absolute() or not directory.is_dir():
        raise ValueError("native trace destination must be an existing absolute directory")
    path = getattr(process, "_tc_d1_trace_path", None)
    if path is None:
        path = directory / (str(os.getpid()) + "-" + secrets.token_hex(12) + ".jsonl")
        process._tc_d1_trace_path = path
        mode = "x"
    else:
        mode = "a"
    command_text = json.dumps(command)
    record = {"schema": "jimuyun.native-process-diagnostic.v1", "parent_pid": os.getpid(),
              "pid": process.pid, "phase": phase, "monotonic_seconds": time.monotonic(),
              "command": command_text[:8192], "command_truncated": len(command_text) > 8192,
              "cwd": str(root), "timeout_seconds": timeout, "authorizes": [], **fields}
    with path.open(mode, encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, sort_keys=True) + "\n")


def capture_process(command: list[str], root: Path, timeout: float, *,
                    output_limit: int = OUTPUT_LIMIT, input_data: bytes | None = None) -> subprocess.CompletedProcess:
    """File-backed owned transport; outer integrations allow bounded cleanup time.

    Production native execution calls execute(), which keeps the leaf ceiling.
    A timeout never becomes a successful CompletedProcess or replay receipt.
    """
    if isinstance(timeout, bool) or not math.isfinite(timeout) or not 0 < timeout <= PROCESS_TRANSPORT_SECONDS:
        raise ValueError("process transport time budget is outside the bounded adapter")
    if not isinstance(output_limit, int) or isinstance(output_limit, bool) or not 0 < output_limit <= OUTPUT_LIMIT:
        raise ValueError("execution output budget is outside the bounded adapter")
    timeout = remaining_timeout(timeout, "process-start")
    with _replay_temporary_directory(prefix="tc-d1-output-") as directory:
        out, err = Path(directory) / "stdout", Path(directory) / "stderr"
        source = Path(directory) / "stdin"
        if input_data is not None and (not isinstance(input_data, bytes) or len(input_data) > OUTPUT_LIMIT):
            raise ValueError("process input exceeds its bounded transport")
        source.write_bytes(input_data or b"")
        started = time.monotonic()
        with out.open("wb") as stdout, err.open("wb") as stderr, source.open("rb") as stdin:
            timeout = remaining_timeout(timeout, "process-launch")
            process = start_owned(command, cwd=root, stdin=stdin, stdout=stdout, stderr=stderr,
                                  env=child_environment())
            try:
                process_trace(process, command, root, timeout, "started")
                while process.poll() is None:
                    job = getattr(process, "_tc_d1_job", None)
                    if job is not None:
                        job.observe()
                    if out.stat().st_size + err.stat().st_size > output_limit:
                        raise ValueError("aggregate output budget exhausted")
                    remaining = remaining_timeout(timeout - (time.monotonic() - started), "process-wait")
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command, timeout)
                    try:
                        # Pin Windows creation notices before short-lived
                        # children exit and their PIDs can be reused. Missing
                        # identities still fail the lifetime coverage check.
                        process.wait(timeout=min(0.005 if job is not None else 0.05, remaining))
                    except subprocess.TimeoutExpired:
                        pass
            except BaseException as exc:
                _terminate_owned(process)
                if isinstance(exc, subprocess.TimeoutExpired):
                    # Diagnostic bytes remain a failed timeout, never a result.
                    # Respect the existing aggregate output ceiling.
                    with out.open("rb") as captured:
                        exc.output = captured.read(output_limit)
                    with err.open("rb") as captured:
                        exc.stderr = captured.read(max(0, output_limit - len(exc.output)))
                process_trace(process, command, root, timeout, "unsuccessful", diagnostic=str(exc)[:8192], exception=type(exc).__name__)
                raise
            finally:
                # Even a successfully exited leader can leave a descendant
                # holding the inherited files. Drain its job before cleanup.
                close_owned(process)
            process_trace(process, command, root, timeout, "exited", exit_code=process.returncode,
                          elapsed_seconds=time.monotonic() - started)
        if out.stat().st_size + err.stat().st_size > output_limit:
            raise ValueError("aggregate output budget exhausted")
        result = subprocess.CompletedProcess(command, process.returncode, out.read_bytes().decode("utf-8"), err.read_bytes().decode("utf-8"))
        result.pid = process.pid
        remaining_timeout(timeout, "process-result")
        return result


def execute(command: list[str], root: Path, timeout: float = TIMEOUT_SECONDS, output_limit: int = OUTPUT_LIMIT) -> subprocess.CompletedProcess:
    if isinstance(timeout, bool) or not math.isfinite(timeout) or not 0 < timeout <= TIMEOUT_SECONDS:
        raise ValueError("execution time budget is outside the bounded adapter")
    try:
        result = capture_process(command, root, timeout, output_limit=output_limit)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("validator or Consumer timed out: " + json.dumps(command) + "; budget=" + str(timeout)) from exc
    if result.returncode == 124:
        raise ValueError("validator or Consumer timed out")
    return result


def execute_replay(command: list[str], root: Path, timeout: float = REPLAY_TIMEOUT_SECONDS,
                   output_limit: int = OUTPUT_LIMIT) -> subprocess.CompletedProcess:
    """Bound full replay orchestration independently from native leaf calls."""
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or not 0 < timeout <= REPLAY_TIMEOUT_SECONDS):
        raise ValueError("replay orchestration time budget is outside the bounded adapter")
    try:
        result = capture_process(command, root, timeout, output_limit=output_limit)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("replay orchestration timed out; budget=" + str(timeout)) from exc
    if result.returncode == 124:
        raise ValueError("replay orchestration timed out")
    return result


def git(root: Path, *arguments: str) -> bytes:
    result = subprocess.run(["git", *arguments], cwd=root, capture_output=True,
                            timeout=remaining_timeout(30, "git"), check=False)
    remaining_timeout(30, "git-result")
    if result.returncode:
        raise ValueError("immutable Git input is unavailable: " + " ".join(arguments[:2]))
    if len(result.stdout) > 64 * 1024 * 1024:
        raise ValueError("Git input exceeds the bounded adapter")
    return result.stdout


def trust_commit(root: Path) -> str:
    requested = TRUST_BASELINE
    override = os.environ.get("TC_D1_TRUST_COMMIT")
    if override is not None and override != requested:
        raise ValueError("an environment override cannot grant independent Trust Approval (C3)")
    if not re.fullmatch(r"[0-9a-f]{40}", requested):
        raise ValueError("trust source must be an externally supplied full commit identity")
    actual = git(root, "rev-parse", "--verify", requested + "^{commit}").decode().strip()
    if actual != requested:
        raise ValueError("trust commit identity mismatch")
    return actual


def git_bytes(root: Path, commit: str, path: str) -> bytes:
    relative(root, path)
    return git(root, "show", commit + ":" + path)


def git_blob_identities(root: Path, commit: str, paths: list[str]) -> dict[str, str]:
    return {name: sha(raw) for name, raw in git_blob_contents(root, commit, paths).items()}


def git_blob_contents(root: Path, commit: str, paths: list[str]) -> dict[str, bytes]:
    for name in paths:
        relative(root, name)
    request = "".join(commit + ":" + name + "\n" for name in paths).encode("utf-8")
    result = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=request, capture_output=True,
                            timeout=remaining_timeout(30, "git-object-batch"), check=False)
    remaining_timeout(30, "git-object-result")
    if result.returncode or len(result.stdout) > 64 * 1024 * 1024:
        raise ValueError("immutable Git dependency batch is unavailable or exceeds its budget")
    data, offset, identities = result.stdout, 0, {}
    for name in paths:
        end = data.find(b"\n", offset)
        header = data[offset:end].split()
        if end < 0 or len(header) != 3 or header[1] != b"blob":
            raise ValueError("immutable Git dependency is missing: " + name)
        size = int(header[2])
        raw = data[end + 1:end + 1 + size]
        if len(raw) != size or data[end + 1 + size:end + 2 + size] != b"\n":
            raise ValueError("immutable Git dependency batch is truncated")
        identities[name] = raw
        offset = end + 2 + size
    if offset != len(data):
        raise ValueError("immutable Git dependency batch contains unbound data")
    return identities


def historical_dependency_paths(root: Path, commit: str, seeds) -> list[str]:
    """Resolve the judge closure from immutable imports, never Candidate imports."""
    names = set(git(root, "ls-tree", "-r", "-z", "--name-only", commit).decode("utf-8").split("\0")[:-1])
    selected = {name for name in names if any(name == seed or name.startswith(seed + "/") for seed in seeds)}
    search = ["", "scripts/python", "scripts/sc", "scripts/toolchain",
              *(owner + "/scripts" for owner in PACKAGE_ROOTS)]
    pending = {name for name in selected if name.endswith(".py")}
    while pending:
        contents = git_blob_contents(root, commit, sorted(pending))
        pending = set()
        for path, raw in contents.items():
            for name in _import_names(raw, path):
                module = name.replace(".", "/")
                for base in dict.fromkeys((str(Path(path).parent).replace("\\", "/"), *search)):
                    candidate = (base + "/" if base else "") + module
                    found = {candidate + ".py"} & names
                    if candidate + "/__init__.py" in names:
                        found.update(item for item in names if item.startswith(candidate + "/"))
                    fresh = found - selected
                    selected.update(fresh)
                    pending.update(item for item in fresh if item.endswith(".py"))
    return sorted(selected)


@lru_cache(maxsize=1024)
def _source_analysis(raw: bytes) -> tuple[frozenset[str], tuple[int, ...]]:
    """Derive syntax from exact bytes; locations and trust are never cached.

    Identical immutable source in Candidate, Prior Route and fresh checkout
    has identical syntax. Re-reading each file still decides which bytes and
    paths participate in every current closure and Consumer Manifest.
    """
    tree = ast.parse(raw.decode("utf-8-sig"))
    # A module's own validator is not an undeclared caller of the replay
    # validators merely because its public API uses the same generic name.
    # Imported aliases and actual attribute/native calls below remain visible,
    # including calls inside such a locally declared wrapper.
    local_validators = {node.name for node in tree.body
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and not node.decorator_list}
    # Rebinding, decorators and dynamic namespace access cannot establish
    # exclusive local ownership. Keep the old conservative detection there.
    rebound = {node.id for node in ast.walk(tree)
               if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))}
    rebound.update(alias.asname or alias.name for node in ast.walk(tree)
                   if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names)
    dynamic_namespace = any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                            and node.func.id in {"exec", "eval", "globals", "locals", "vars"}
                            for node in ast.walk(tree))
    local_validators = set() if dynamic_namespace else local_validators - rebound
    names, aliases, named_calls, direct_calls, native_calls = set(), {"validate_package", "validate_skill"} - local_validators, [], [], []
    native_selector = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names.add(module)
            names.update(".".join(filter(None, (module, alias.name))) for alias in node.names)
            aliases.update(alias.asname or alias.name for alias in node.names if alias.name in {"validate_package", "validate_skill"})
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                named_calls.append((node.func.id, node.lineno))
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr in {"validate_package", "validate_skill"}:
                    direct_calls.append(node.lineno)
                if node.func.attr in {"run", "Popen", "run_path"}:
                    native_calls.append(node.lineno)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            native_selector |= node.value == "validate-package" or node.value.endswith("/validate_skill_contract.py")
    lines = direct_calls + [line for name, line in named_calls if name in aliases]
    if native_selector:
        lines.extend(native_calls)
    return frozenset(names), tuple(sorted(lines))


def _source_at(raw: bytes, filename: str):
    try:
        return _source_analysis(raw)
    except SyntaxError as exc:
        exc.filename = filename
        raise


@lru_cache(maxsize=1024)
def _import_names(raw: bytes, filename: str) -> frozenset[str]:
    return _source_at(raw, filename)[0]


def dependency_closure(root: Path, seeds) -> list[dict]:
    """Conservative owning resources plus local import closure to a fixed point.

    Whole owner directories cover data/policy/configuration even when no Probe
    reaches them. Static local imports expand beyond the owner, including
    imports in functions. Ambiguous local names are all bound, never guessed.
    Dynamic additions seen by a supported adapter must be declared as seeds.
    """
    selected = set(files(root, seeds))
    search = [root, root / "scripts/python", root / "scripts/sc", root / "scripts/toolchain", *(root / owner / "scripts" for owner in PACKAGE_ROOTS)]
    # Resolve each identical filesystem query once in this traversal. The
    # index is rebuilt for the next closure, so new/deleted modules are visible.
    # Use string keys for absent-module probes.  Repeated pathlib construction
    # and parent resolution dominated the Windows closure traversal.  Every
    # index remains local to this invocation and matched paths still receive
    # the normal containment and byte checks.
    directory_index, package_index, import_index = {}, {}, {}
    resolved_root = root.resolve()
    root_key = os.path.normcase(str(root))

    def directory_members(directory):
        key = os.path.normcase(directory)
        if key not in directory_index:
            parent, leaf = os.path.split(key)
            if key != root_key and parent.startswith(root_key):
                _, directories = directory_members(parent)
                if leaf not in directories:
                    directory_index[key] = (set(), set())
                    return directory_index[key]
            try:
                with os.scandir(directory) as entries:
                    regular, directories = set(), set()
                    for entry in entries:
                        if entry.is_file():
                            regular.add(os.path.normcase(entry.name))
                        elif entry.is_dir():
                            directories.add(os.path.normcase(entry.name))
                    directory_index[key] = (regular, directories)
            except (FileNotFoundError, NotADirectoryError):
                directory_index[key] = (set(), set())
        return directory_index[key]

    def is_file(path):
        parent, leaf = os.path.split(path)
        return os.path.normcase(leaf) in directory_members(parent)[0]

    def imported(base, name):
        key = (str(base), name)
        if key not in import_index:
            candidate = os.path.join(str(base), *name.split("."))
            matches = set()
            module = candidate + ".py"
            if is_file(module):
                matches.add(Path(module))
            if is_file(os.path.join(candidate, "__init__.py")):
                package_key = candidate
                if package_key not in package_index:
                    package_index[package_key] = files(root, [Path(candidate).relative_to(root).as_posix()])
                matches.update(package_index[package_key])
            import_index[key] = matches
        return import_index[key]

    pending = list(selected)
    # Accepted ADR-0058: one traversal binds the exact bytes it analyzes.
    # These digests are local to this call, never a cached closure or verdict.
    analyzed_identities = {}
    while pending:
        path = pending.pop()
        if path.suffix != ".py":
            continue
        raw = path.read_bytes()
        analyzed_identities[path] = sha(raw)
        names = _import_names(raw, str(path))
        found = set()
        for name in names:
            for base in dict.fromkeys((path.parent, *search)):
                found.update(imported(base, name))
        for item in found:
            item.resolve().relative_to(resolved_root)
            if item not in selected:
                selected.add(item)
                pending.append(item)
    result = []
    for path in sorted(selected, key=lambda item: item.relative_to(root).as_posix().encode("utf-8")):
        kind = "executable" if path.suffix in {".py", ".ps1", ".sh"} else ("policy" if "policies" in path.parts else ("configuration" if path.suffix in {".json", ".yaml", ".toml"} else "data"))
        identity = analyzed_identities[path] if path in analyzed_identities else sha(path.read_bytes())
        result.append({"kind": kind, "path": path.relative_to(root).as_posix(), "sha256": identity})
    return result


def verify_trust(root: Path, validator: Path, value: dict, capability_path: str | None = None) -> dict:
    source = relative(root, value.get("validator_source"))
    if source.resolve() == validator.resolve():
        raise ValueError("validator cannot be its own independent source")
    rules = value.get("required_rules")
    if not isinstance(rules, list) or any(not isinstance(rule, str) or not rule for rule in rules):
        raise ValueError("required rule declaration is invalid")
    checks = {rule: rule in validator.read_text(encoding="utf-8") for rule in rules}
    missing = [rule for rule, present in checks.items() if not present]
    if missing:
        raise ValueError("independent validator verification missing required rule: " + ",".join(missing))
    commit = trust_commit(root)
    allowed = value["allowed_root"]
    # The entire immutable owner is included, not only the entrypoint.
    seeds = [allowed, value["validator_source"]]
    if capability_path:
        seeds.append(capability_path)
    closure = dependency_closure(root, seeds)
    paths = [row["path"] for row in closure]
    frozen_owner = git(root, "ls-tree", "-r", "-z", "--name-only", commit, "--", allowed).decode("utf-8").split("\0")[:-1]
    current_owner = [row["path"] for row in bindings(root, [allowed])]
    if set(frozen_owner) != set(current_owner):
        raise ValueError("validator dependency membership drift requires independent Trust Approval (C3)")
    frozen_identities = git_blob_identities(root, commit, paths)
    for row in closure:
        if frozen_identities[row["path"]] != row["sha256"]:
            raise ValueError("validator dependency drift requires independent Trust Approval (C3): " + row["path"])
    declared_content = sha(validator.read_bytes())
    if declared_content != value.get("validator_sha256") or sha(source.read_bytes()) != value.get("validator_source_sha256"):
        raise ValueError("validator or source identity drift")
    if source.suffix == ".json":
        declaration = json.loads(source.read_text(encoding="utf-8"))
        if declaration.get("validator_path") != validator.relative_to(root).as_posix() or declaration.get("validator_sha256") != declared_content or declaration.get("authorizes") != []:
            raise ValueError("independent validator source does not bind the validator")
    elif source.read_bytes() != validator.read_bytes():
        raise ValueError("independent validator source does not bind the validator")
    # Rule strings are diagnostic only; immutable bytes and closure decide trust.
    return {"schema": "jimuyun.independent-validator-verification.v2", "status": "pass", "independent": True, "source_path": value["validator_source"], "source_sha256": sha(source.read_bytes()), "declared_source_sha256": value["validator_source_sha256"], "content_sha256": declared_content, "source_matches_declaration": True, "content_matches_source": True, "required_rule_checks": checks, "trust_commit": commit, "semantic_dependencies": closure, "dependency_closure_sha256": canonical(closure), "authorizes": []}


@contextmanager
def trusted_validator(root: Path, capability_path: str):
    """Execute the existing validator independently of its candidate package.

    Accepted ADR-0058: only the fixed repository capability can select this
    historical route. Its scope, arguments and oracle remain immutable; new
    candidate hashes are not approval of candidate validator code.
    """
    current = json.loads(relative(root, capability_path).read_text(encoding="utf-8"))
    if capability_path != "scripts/sc/config/skill-package-validator-capability.v1.json":
        validator = relative(root, current["allowed_root"] + "/" + current["validator_entrypoint"])
        proof = verify_trust(root, validator, current, capability_path)
        yield validator, current, proof
        if verify_trust(root, validator, current, capability_path) != proof:
            raise ValueError("validator trust closure changed during execution")
        return
    commit = trust_commit(root)
    frozen = json.loads(git_bytes(root, commit, capability_path))
    identity_fields = {"validator_sha256", "validator_source_sha256"}
    if (not isinstance(current, dict) or not isinstance(frozen, dict)
            or {k: v for k, v in current.items() if k not in identity_fields}
            != {k: v for k, v in frozen.items() if k not in identity_fields}
            or frozen.get("allowed_root") != PACKAGE_ROOTS[0]
            or frozen.get("authorizes") != []):
        raise ValueError("historical capability scope changed; independent Trust Approval (C3) is required")
    with _replay_temporary_directory(prefix="tc-d1-trusted-validator-") as directory:
        historical = Path(directory) / "source"
        # Materialize only the closure that the frozen validator actually
        # declares.  SOURCE_ROOTS is the repository-wide consumer closure and
        # re-materializing it for every Matrix subject made independent trust
        # verification dominate the aggregate budget.  verify_trust below
        # still checks the complete declared closure against immutable Git
        # blobs before yielding the validator.
        seeds = (frozen["allowed_root"], capability_path, frozen["validator_source"])
        closure_paths = historical_dependency_paths(root, commit, seeds)
        materialize_git(root, commit, historical, closure_paths)
        git_directory = git(root, "rev-parse", "--absolute-git-dir").decode().strip()
        (historical / ".git").write_text("gitdir: " + git_directory + "\n", encoding="utf-8", newline="\n")
        validator = relative(historical, frozen["allowed_root"] + "/" + frozen["validator_entrypoint"])
        proof = verify_trust(historical, validator, frozen, capability_path)
        proof.update(execution_source="immutable-historical-tree", candidate_separated=True,
                     capability_sha256=sha(git_bytes(root, commit, capability_path)))
        yield validator, frozen, proof
        after = verify_trust(historical, validator, frozen, capability_path)
        after.update(execution_source="immutable-historical-tree", candidate_separated=True,
                     capability_sha256=sha(git_bytes(root, commit, capability_path)))
        if after != proof:
            raise ValueError("validator trust closure changed during execution")



def isolated_observer_python() -> str:
    """ADR-0058: an -I -S observer must bind the actual launched interpreter PID."""
    if sys.platform != "win32":
        return sys.executable
    # Windows venv redirectors start another process. The observer already
    # excludes all site packages; use this runtime's exact base executable.
    base = getattr(sys, "_base_executable", None)
    if not base or not Path(base).is_absolute():
        raise ValueError("isolated observer runtime identity unavailable")
    image = Path(base).resolve()
    if image.parent != Path(sys.base_prefix).resolve() or not image.is_file():
        raise ValueError("isolated observer runtime identity unavailable")
    return str(image)


def observed_validator(root: Path, validator: Path, value: dict, target: Path, timeout_ms=None):
    with _replay_temporary_directory(prefix="tc-d1-observer-") as directory:
        output, nonce = Path(directory) / "reads.json", secrets.token_hex(24)
        observer = Path(__file__).with_name("skill_replay_observer.py")
        command = [isolated_observer_python(), "-X", "utf8", "-I", "-S", "-B", str(observer), str(validator), str(target), str(output), nonce, *[str(target) if item == "{target}" else item for item in value["probe_args"]]]
        result = execute(command, root, min(TIMEOUT_SECONDS, timeout_ms / 1000) if timeout_ms is not None else TIMEOUT_SECONDS)
        if not output.is_file():
            raise ValueError("validator did not complete its independent read observation")
        witness = json.loads(output.read_text(encoding="utf-8"))
        if witness.get("nonce") != nonce or witness.get("pid") != result.pid or witness.get("target") != str(target.resolve()):
            raise ValueError("validator read observation identity mismatch")
        result.read_witness = witness
        return result


def findings(result) -> list[str]:
    try:
        payload = json.loads(result.stdout)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, dict):
        return []
    values = payload.get("findings", [])
    return [row if isinstance(row, str) else str(row.get("rule_id", "")) for row in values if isinstance(row, (str, dict))]


def negative_oracle(value: dict) -> dict:
    declared = value.get("negative_probe")
    if declared is None and value.get("allowed_root") == PACKAGE_ROOTS[0]:
        declared = {"path": "fixtures/negative-cases.v1.json", "replacement": {}, "diagnostic": "fixture-catalog-invalid"}
    if not isinstance(declared, dict) or not isinstance(declared.get("diagnostic"), str) or not declared["diagnostic"]:
        raise ValueError("detached negative Probe requires a declared defect and diagnostic")
    return declared


def require_reads(result, target: Path) -> list[dict]:
    reads = getattr(result, "read_witness", {}).get("reads", [])
    if not reads or not any(row.get("bytes_read", 0) > 0 for row in reads):
        raise ValueError("validator produced no execution-time target reads")
    for row in reads:
        path = relative(target, row["path"])
        if not path.is_file():
            raise ValueError("validator read observation does not name a real target file")
    return reads


def assert_identity(root: Path, expected: list[dict]) -> None:
    for row in expected:
        path = relative(root, row["path"])
        if not path.is_file() or sha(path.read_bytes()) != row["sha256"]:
            raise ValueError("dirty baseline: " + row["path"])


def require_disjoint_read_set(read_set: list[str], changed_paths: list[str]) -> None:
    collision = sorted(set(read_set) & set(changed_paths))
    if collision:
        raise ValueError("knowledge read-set collision: " + ",".join(collision))


def require_closed_policy_index(policy: dict, index: list[str]) -> None:
    required = policy.get("required_decisions")
    if policy.get("state") != "closed" or not isinstance(required, list) or not required or not all(isinstance(p, str) and p for p in required):
        raise ValueError("closed policy contract is invalid")
    if set(required) - set(index):
        raise ValueError("closed policy/index gap")


def environment_binding() -> dict:
    values = child_environment()
    stdlib = Path(sysconfig.get_path("stdlib"))
    library_files = []
    for directory, subdirs, names in os.walk(stdlib):
        remaining_timeout(TIMEOUT_SECONDS, "environment-binding")
        subdirs[:] = [name for name in subdirs if name not in {"site-packages", "__pycache__"}]
        library_files.extend(Path(directory) / name for name in names if Path(name).suffix in {".py", ".so", ".pyd", ".dll", ".zip"})
    library_files.sort(key=lambda path: path.relative_to(stdlib).as_posix().encode("utf-8"))
    library_identity = canonical([{"path": path.relative_to(stdlib).as_posix(), "sha256": sha(path.read_bytes())} for path in library_files])
    return {"kind": "environment", "python": {"implementation": platform.python_implementation(), "version": list(sys.version_info[:3]), "executable_sha256": sha(Path(sys.executable).read_bytes()), "stdlib_sha256": library_identity, "isolated": True, "site_disabled": True, "utf8": True}, "platform": sys.platform, "os_version": platform.version(), "machine": platform.machine(), "child_environment_sha256": canonical(values), "time_budget_seconds": TIMEOUT_SECONDS, "output_budget_bytes": OUTPUT_LIMIT}


def consumer_manifest(root: Path) -> dict:
    entries = []
    for name, path in CONSUMERS:
        entry = relative(root, path)
        if not entry.is_file():
            raise ValueError("required Consumer entrypoint is absent: " + path)
        target = PACKAGE_ROOTS[0] if name == "run-refactor-implementation-acceptance" else (PACKAGE_ROOTS[1] if name == "vdd-execution-plan" else "scripts/sc")
        entries.append({"consumer": name, "path": path, "target": target, "sha256": sha(entry.read_bytes())})
    caller = relative(root, KNOWLEDGE_CALLER)
    if caller.is_file():
        for name, check in KNOWLEDGE_CHECKS.items():
            target = PACKAGE_ROOTS[1] if check == "vdd-contract" else PACKAGE_ROOTS[0]
            entries.append({"consumer": name, "path": KNOWLEDGE_CALLER, "interface": "_declared_checks", "declared_check": check, "target": target, "sha256": sha(caller.read_bytes())})
    known = {path for _, path in CONSUMERS} | {"scripts/sc/skill_package_replay.py", "scripts/sc/skill_replay_runtime.py", KNOWLEDGE_CALLER}
    discovered, missing = [], []
    for path in files(root, SOURCE_ROOTS):
        if path.suffix != ".py" or "tests" in path.parts:
            continue
        raw = path.read_bytes()
        _, lines = _source_at(raw, str(path))
        if lines:
            name = path.relative_to(root).as_posix()
            discovered.append({"path": name, "lines": list(lines), "sha256": sha(raw)})
            if name not in known:
                missing.append(name)
    if missing:
        raise ValueError("Consumer Manifest has undeclared real call surfaces: " + ",".join(sorted(missing)))
    closure = dependency_closure(root, SOURCE_ROOTS)
    identity = {"entries": entries, "call_surface": discovered, "dependencies": closure}
    return {**identity, "version": canonical(identity), "bidirectional_reconciled": True, "missing_callers": [], "orphan_manifest_entries": [], "frozen_before_review": True, "mutable_after_freeze": False}


def snapshot(root: Path, target: str, capability_path: str, validator: Path, schema: str, include_git=True) -> dict:
    declaration = json.loads(relative(root, capability_path).read_text(encoding="utf-8"))
    source = declaration.get("validator_source")
    source_names = (source,) if isinstance(source, str) else ()
    closure = dependency_closure(root, (*SOURCE_ROOTS, target, capability_path, validator.parent.relative_to(root).as_posix(), *source_names))
    matrix = "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed/stable-candidate-replay-matrix.v1.json"
    historical = "execution-plans/2026-08-01-refactor-acceptance-toolchain-compact-vdd"
    data = bindings(root, (matrix, historical))
    environment = environment_binding()
    inputs = {"dependencies": closure, "data": data, "environment": environment}
    if include_git:
        try:
            inputs["git_baseline"] = git(root, "rev-parse", "HEAD").decode().strip()
            inputs["trust_baseline"] = trust_commit(root)
        except ValueError:
            # Structural unit tests may inspect an unversioned tree. This is
            # never eligible to publish a complete replay snapshot.
            inputs["git_baseline"] = None
            inputs["trust_baseline"] = None
    package = bindings(root, (target,))
    plan_path = relative(root, matrix)
    fixture = {"positive_bindings": package, "negative_oracle": negative_oracle(declaration)}
    # Bind the judge that actually executes. For the primary package this is
    # the immutable historical closure; the candidate validator remains a
    # dependency for drift detection but is never presented as the judge.
    trusted_proof = None
    if capability_path == "scripts/sc/config/skill-package-validator-capability.v1.json" and inputs.get("trust_baseline"):
        with trusted_validator(root, capability_path) as (_trusted, _frozen, trusted_proof):
            pass
        inputs["trusted_validator"] = trusted_proof
    roots = [
        {"root_kind": "candidate_tree", "identity_kind": "directory-manifest", "path": target, "sha256": canonical(package)},
        {"root_kind": "plan", "identity_kind": "file-or-absence", "path": matrix, "sha256": sha(plan_path.read_bytes()) if plan_path.is_file() else canonical({"absent": matrix})},
        {"root_kind": "contract", "identity_kind": "file", "path": capability_path, "sha256": sha(relative(root, capability_path).read_bytes())},
        {"root_kind": "descriptor", "identity_kind": "inline-manifest", "name": "runtime-inputs", "sha256": canonical(inputs)},
        {"root_kind": "fixture", "identity_kind": "inline-manifest", "name": "detached-probe-inputs", "value": fixture, "sha256": canonical(fixture)},
        {"root_kind": "source", "identity_kind": "file", "path": "scripts/sc/skill_package_replay.py", "sha256": sha(relative(root, "scripts/sc/skill_package_replay.py").read_bytes()), "dependency_closure_sha256": canonical(closure)},
        ({"root_kind": "validator_judge", "identity_kind": "inline-manifest", "name": "historical-validator-closure", "value": trusted_proof, "sha256": canonical(trusted_proof)}
         if trusted_proof is not None else
         {"root_kind": "validator_judge", "identity_kind": "file", "path": validator.relative_to(root).as_posix(), "sha256": sha(validator.read_bytes())}),
        {"root_kind": "plan_state_transition", "identity_kind": "inline-manifest", "name": "consumer-call-interfaces", "sha256": canonical(bindings(root, tuple(path for _, path in CONSUMERS)))},
    ]
    return {"schema": schema, "sha256": canonical({"roots": roots, "inputs": inputs}), "roots": roots, "inputs": inputs, "complete": bool(inputs.get("git_baseline") and inputs.get("trust_baseline"))}


def _replay_filesystem_path(path: Path) -> Path:
    """Use Win32 extended spelling for physical I/O, without changing identities."""
    if os.name != "nt":
        return path
    absolute = str(path.resolve())
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


@contextmanager
def _replay_temporary_directory(*, prefix):
    # Own exactly this freshly created directory. Keep its extended spelling
    # through both materialization/consumption and cleanup on Windows.
    directory = _replay_filesystem_path(Path(tempfile.mkdtemp(prefix=prefix)))
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


def materialize_git(root: Path, commit: str, destination: Path, paths) -> Path:
    """Reconstruct immutable bytes, independently of checkout/archive filters.

    Accepted ADR-0058: Prior Route and fresh replay identities bind Git objects,
    not autocrlf, export-subst, or a caller's working-tree conversion settings.
    Read bounded object batches so larger source trees do not need one buffer.
    """
    for name in paths:
        relative(root, name)
    tree = git(root, "ls-tree", "-r", "-l", "-z", commit, "--", *paths)
    entries = []
    for record in tree.split(b"\0"):
        if not record:
            continue
        metadata, separator, raw_name = record.partition(b"\t")
        fields = metadata.split()
        if not separator or len(fields) != 4 or fields[0] not in (b"100644", b"100755") or fields[1] != b"blob":
            raise ValueError("immutable replay input must be a regular Git blob")
        name, size = raw_name.decode("utf-8"), int(fields[3])
        relative(destination, name)
        if size < 0 or size > 64 * 1024 * 1024 - 1024:
            raise ValueError("immutable Git blob exceeds the bounded adapter")
        entries.append((name, fields[2], size, fields[0]))
    destination = _replay_filesystem_path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    while entries:
        batch, total = [], 0
        while entries and len(batch) < 256:
            if batch and total + entries[0][2] > 32 * 1024 * 1024:
                break
            entry = entries.pop(0)
            batch.append(entry)
            total += entry[2]
        request = b"".join(entry[1] + b"\n" for entry in batch)
        result = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=request, capture_output=True,
                                timeout=remaining_timeout(30, "materialize-git-objects"), check=False)
        remaining_timeout(30, "materialize-git-result")
        if result.returncode or len(result.stdout) > 64 * 1024 * 1024:
            raise ValueError("immutable Git object batch is unavailable or exceeds its budget")
        data, offset = result.stdout, 0
        for name, oid, size, mode in batch:
            end = data.find(b"\n", offset)
            if end < 0 or data[offset:end].split() != [oid, b"blob", str(size).encode("ascii")]:
                raise ValueError("immutable Git object batch identity mismatch")
            content_end = end + 1 + size
            raw = data[end + 1:content_end]
            if len(raw) != size or data[content_end:content_end + 1] != b"\n":
                raise ValueError("immutable Git object batch is truncated")
            path = relative(destination, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            if mode == b"100755" and os.name != "nt":
                path.chmod(path.stat().st_mode | 0o111)
            offset = content_end + 1
        if offset != len(data):
            raise ValueError("immutable Git object batch contains unbound data")
    return destination


def command(consumer: str, target: str) -> list[str]:
    python = [sys.executable, "-X", "utf8", "-I", "-S", "-B"]
    if consumer == "vdd-execution-plan":
        return [*python, CONSUMERS[0][1], "--skill-root", target]
    if consumer == "run-refactor-implementation-acceptance":
        return [*python, CONSUMERS[1][1], "validate-package", "--skill-root", target]
    if consumer == "workflow-model-routing":
        return [*python, CONSUMERS[2][1], "-q"]
    raise ValueError("unknown Consumer")


def outcome(result) -> dict:
    return {"exit_code": result.returncode, "verdict": "pass" if result.returncode == 0 else "execution-failed", "diagnostic_category": "exit-zero" if result.returncode == 0 else "consumer-rejected", "stdout_sha256": sha(result.stdout.encode()), "stderr_sha256": sha(result.stderr.encode())}


def route_transitions(root: Path, requested_target: str, frozen: dict, capability_path: str) -> dict:
    commit = trust_commit(root)
    declaration = json.loads(relative(root, capability_path).read_text(encoding="utf-8"))
    acceptance_oracle = negative_oracle(declaration)
    with _replay_temporary_directory(prefix="tc-d1-prior-route-") as directory:
        prior = Path(directory) / "prior"
        archive_paths = [name for name in (*SOURCE_ROOTS, requested_target) if relative(root, name).exists()]
        materialize_git(root, commit, prior, archive_paths)
        prior_manifest = consumer_manifest(prior)
        if [e["consumer"] for e in prior_manifest["entries"]] != [e["consumer"] for e in frozen["entries"]]:
            raise ValueError("Prior Route Consumer set differs; an exception requires C3 approval")
        route_ids = {"Prior Route": canonical({"commit": commit, "manifest": prior_manifest}), "Candidate Route": canonical(frozen)}
        baselines, calls, transitions = {}, [], []
        factory_blobs = {}

        def invoke(location, entry, stage, fixture):
            remaining_timeout(TIMEOUT_SECONDS, "Consumer-" + stage)
            consumer = entry["consumer"]
            acceptance_consumer = consumer in {"run-refactor-implementation-acceptance", "knowledge-workflow-acceptance-package"}
            selected = requested_target if acceptance_consumer else entry["target"]
            target_root = relative(location, selected)
            invocation_target = str(target_root)
            expected = None
            if fixture == "invalid-package":
                oracle = acceptance_oracle if acceptance_consumer else {"path": "scripts/skill-contract.json", "replacement": [], "diagnostic": "VDD-SKILL-CONTRACT"}
                package = Path(directory) / "fixtures" / stage / consumer
                shutil.copytree(target_root, package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                defect = relative(package, oracle["path"])
                if not defect.is_file():
                    raise ValueError("required Consumer rollback fixture is absent: " + oracle["path"])
                defect.write_text(json.dumps(oracle["replacement"]), encoding="utf-8", newline="\n")
                target_root, invocation_target, expected = package, str(package), oracle["diagnostic"]
            caller_binding = None
            if consumer in KNOWLEDGE_CHECKS:
                caller_path = entry["path"]
                source = relative(location, caller_path)
                # ADR-0041: only the fixed commit is memoized inside this replay.
                if caller_path not in factory_blobs:
                    factory_blobs.update(git_blob_identities(root, commit, [caller_path]))
                if factory_blobs[caller_path] != sha(source.read_bytes()):
                    raise ValueError("existing Consumer factory changed; review its change authority before replay")
                specification = importlib.util.spec_from_file_location("tc_d1_knowledge_caller", source)
                module = importlib.util.module_from_spec(specification)
                specification.loader.exec_module(module)
                checks = dict(module._declared_checks())
                emitted = checks[entry["declared_check"]]
                leaf = "vdd-execution-plan" if consumer == "knowledge-workflow-vdd-package" else "run-refactor-implementation-acceptance"
                canonical_command = command(leaf, invocation_target)
                prefix = len([sys.executable, "-X", "utf8", "-I", "-S", "-B"])
                expected_original = [sys.executable, "-B", canonical_command[prefix]]
                expected_original += ["--skill-root", PACKAGE_ROOTS[1]] if leaf == "vdd-execution-plan" else ["validate-package"]
                if emitted != expected_original:
                    raise ValueError("Consumer factory emitted an undeclared package-validation command")
                invocation = canonical_command
                caller_binding = {"source": entry["path"], "source_sha256": sha(source.read_bytes()), "interface": entry["interface"], "declared_check": entry["declared_check"], "emitted_command": emitted, "invocation_target": invocation_target}
            else:
                invocation = command(consumer, invocation_target)
            # The native observer measures this Consumer's own target reads.
            # Workflow routing observes its terminal policy/schema interface.
            prefix = len([sys.executable, "-X", "utf8", "-I", "-S", "-B"])
            entry_path, arguments = invocation[prefix], invocation[prefix + 1:]
            probe_args = ["{target}" if argument == invocation_target else argument for argument in arguments]
            result = observed_validator(location, relative(location, entry_path), {"probe_args": probe_args}, target_root)
            if expected is None:
                matched = result.returncode == 0
                diagnostic = "exit-zero" if matched else "consumer-rejected"
                verdict = "pass" if matched else "execution-failed"
            else:
                matched = result.returncode in {1, 2} and expected in findings(result) and not result.stderr.strip()
                diagnostic, verdict = expected, "expected-rejection"
            if not matched:
                raise ValueError("required Consumer failed during " + stage + ": " + consumer + "/" + fixture + ": " + result.stdout + result.stderr)
            try:
                reads = require_reads(result, target_root)
            except ValueError as exc:
                raise ValueError("required Consumer failed during " + stage + ": " + consumer + ": " + str(exc)) from exc
            return {"consumer": consumer, "path": entry["path"], "target": selected, "actual_target": str(target_root), "fixture": fixture, "command": invocation, "caller_binding": caller_binding, "executed": True, "pid": result.pid, "stage": stage, "matched_expected": True, **outcome(result), "verdict": verdict, "diagnostic_category": diagnostic, "reads": reads, "stdout": result.stdout, "stderr": result.stderr}

        for entry in prior_manifest["entries"]:
            fixtures = ("valid-package", "invalid-package") if entry["consumer"] != "workflow-model-routing" else ("terminal-policy-observation",)
            for fixture in fixtures:
                observed = invoke(prior, entry, "prior-baseline", fixture)
                key = entry["consumer"] + ":" + fixture
                baselines[key] = {"route_identity": route_ids["Prior Route"], **observed}
        for stage, route in (("enable", "Candidate Route"), ("disable", "Prior Route"), ("rollback", "Prior Route"), ("re-enable", "Candidate Route")):
            location = prior if route == "Prior Route" else root
            for entry in frozen["entries"]:
                fixtures = ("valid-package", "invalid-package") if entry["consumer"] != "workflow-model-routing" else ("terminal-policy-observation",)
                for fixture in fixtures:
                    observed = invoke(location, entry, stage, fixture)
                    baseline = baselines[entry["consumer"] + ":" + fixture]
                    if route == "Prior Route" and any(observed[field] != baseline[field] for field in ("exit_code", "verdict", "diagnostic_category")):
                        raise ValueError("Prior Route did not reproduce its captured behavior")
                    calls.append({**observed, "route": route, "route_identity": route_ids[route]})
                    baseline_match = route == "Prior Route" and all(observed[field] == baseline[field] for field in ("exit_code", "verdict", "diagnostic_category"))
                    transitions.append({**observed, "transition": stage, "status": "completed", "route": route, "route_identity": route_ids[route], "baseline": baseline, "baseline_match": baseline_match, "post_rollback_prior_behavior_baseline": {"observed": baseline_match, "identity": route_ids["Prior Route"]}})
        if consumer_manifest(root) != frozen or consumer_manifest(prior) != prior_manifest:
            raise ValueError("frozen Consumer Manifest changed during execution")
        return {"calls": calls, "transitions": transitions, "prior_baselines": baselines, "route_identities": route_ids}


SCENARIOS = ("positive", "negative", "historical_compatibility", "dirty_baseline", "knowledge_read_set", "closed_policy")


def subject_bindings(root: Path, target: str) -> list[dict]:
    # The replay entry and its runtime adapters are part of the evaluated
    # package's semantic execution boundary, not differentiating label files.
    return bindings(root, (target, "scripts/sc/skill_package_replay.py", "scripts/sc/skill_replay_runtime.py", "scripts/sc/skill_replay_observer.py", "scripts/sc/skill_replay_windows_job.py"))


def evaluate_scenario(root: Path, target: str, validator: Path, value: dict, fixture: dict) -> dict:
    scenario = fixture.get("scenario")
    if scenario not in SCENARIOS or fixture.get("authorizes") != []:
        raise ValueError("unknown or authorizing Matrix scenario")
    target_root = relative(root, target)
    source_identity = canonical(bindings(root, (target,)))
    oracle = negative_oracle(value)
    calls, state_observations = [], []

    def native(package: Path, expected_defect: str | None = None):
        result = observed_validator(root, validator, value, package)
        reads = require_reads(result, package)
        if expected_defect is None:
            if result.returncode:
                raise ValueError("Matrix package rejected: " + result.stdout + result.stderr)
        elif result.returncode == 0 or expected_defect not in findings(result) or result.stderr.strip():
            raise ValueError("Matrix rejection did not observe its intended defect")
        calls.append({"pid": result.pid, "command": result.args, "target": str(package), **outcome(result), "stdout": result.stdout, "stderr": result.stderr, "reads": reads})

    def rejected_then_repaired(check, repair):
        before = canonical(bindings(root, (target,)))
        try:
            check()
        except ValueError as exc:
            diagnostic = str(exc)
        else:
            raise ValueError("Matrix faulty state was not rejected")
        repair()
        check()
        after = canonical(bindings(root, (target,)))
        state_observations.append({"fault_identity": before, "repaired_identity": after, "rejection": diagnostic, "repaired_verdict": "pass"})

    if scenario == "negative":
        defect = relative(target_root, oracle["path"])
        if not defect.is_file():
            raise ValueError("Matrix defect fixture is absent")
        defect.write_text(json.dumps(oracle["replacement"]), encoding="utf-8", newline="\n")
        native(target_root, oracle["diagnostic"])
    else:
        native(target_root)
        if scenario == "historical_compatibility":
            records = fixture.get("historical_bindings")
            if not isinstance(records, list) or len(records) != 2 or fixture.get("portability") != "machine-bound":
                raise ValueError("historical compatibility requires original validator and command bindings")
            for record in records:
                path = relative(root, record["path"])
                raw = path.read_bytes()
                if sha(raw) != record["sha256"]:
                    raise ValueError("historical input drift")
                state_observations.append({"path": record["path"], "bytes_read": len(raw), "sha256": sha(raw), "portability": "machine-bound", "current_authority": False})
        elif scenario in {"dirty_baseline", "knowledge_read_set"}:
            path = relative(target_root, fixture.get("mutation_path", "SKILL.md"))
            original = path.read_bytes()
            frozen = [{"path": path.relative_to(root).as_posix(), "sha256": sha(original)}]
            path.write_bytes(original + b"\nTC-D1 independently introduced contamination\n")
            if scenario == "dirty_baseline":
                rejected_then_repaired(lambda: assert_identity(root, frozen), lambda: path.write_bytes(original))
            else:
                read_set = [frozen[0]["path"]]

                def collision_check():
                    changed = [row["path"] for row in frozen if sha(relative(root, row["path"]).read_bytes()) != row["sha256"]]
                    require_disjoint_read_set(read_set, changed)

                rejected_then_repaired(collision_check, lambda: path.write_bytes(original))
            native(target_root)
        elif scenario == "closed_policy":
            # Real closed policy and index files, read independently at both
            # states; a .matrix-input marker is never consumed as behavior.
            directory = target_root / ".tc-d1-policy-fixture"
            directory.mkdir()
            policy_path, index_path = directory / "policy.json", directory / "index.json"
            decision = "ADR-0058-toolchain-skill-replay-portability-and-evaluation-seeds"
            policy_path.write_text(json.dumps({"state": "closed", "required_decisions": [decision]}), encoding="utf-8")
            index_path.write_text("[]", encoding="utf-8")

            def policy_check():
                require_closed_policy_index(json.loads(policy_path.read_text(encoding="utf-8")), json.loads(index_path.read_text(encoding="utf-8")))

            rejected_then_repaired(policy_check, lambda: index_path.write_text(json.dumps([decision]), encoding="utf-8"))
            shutil.rmtree(directory)
            native(target_root)
    return {"scenario": scenario, "source_package_identity": source_identity, "final_fixture_identity": canonical(bindings(root, (target,))), "status": "pass", "calls": calls, "state_observations": state_observations, "executed": True, "authorizes": []}


def invalid_matrix(matrix: dict, reason: str, terminal_state="contract-rejected", elapsed_ms=0.0) -> tuple[dict, int]:
    cases = matrix.get("cases", [])
    required = matrix.get("required_matrix_cases", [])
    present = {case.get("case_id") for case in cases if isinstance(case, dict)}
    missing = sorted(set(required) - present) if isinstance(required, list) else []
    return {"status": "invalid", "exit_code": 1, "aggregate_valid": False, "aggregate_status": "invalid", "invalid_reasons": [reason], "missing_cases": missing, "case_results": [{"case_id": case.get("case_id"), "category": case.get("category"), "status": "fail", "executed": False, "terminal_state": terminal_state, "elapsed_ms": elapsed_ms, "rejection_reason": reason} for case in cases if isinstance(case, dict)], "authorizes": []}, 1


def replay_matrix(root: Path, matrix: dict) -> tuple[dict, int]:
    # Keep the immutable validator tree alive for all independent subjects.
    # ADR-0058: a Candidate package change cannot replace the executing judge.
    try:
        with ExitStack() as trust_stack:
            return _replay_matrix(root, matrix, trust_stack)
    except (ValueError, OSError) as exc:
        return invalid_matrix(matrix, str(exc))


def _replay_matrix(root: Path, matrix: dict, trust_stack: ExitStack) -> tuple[dict, int]:
    started = time.monotonic()
    # Every matrix uses this gate. The previous opt-in subject_contract cannot
    # leave a successful legacy route around the provenance requirement.
    if matrix.get("schema_version") != "jimuyun.stable-candidate-replay-matrix.v3" or matrix.get("authorizes") != []:
        return invalid_matrix(matrix, "native v3 Matrix input fixtures and immutable Stable provenance are required")
    cases, stable, candidate = matrix.get("cases"), matrix.get("stable"), matrix.get("candidate")
    if not isinstance(cases, list) or len(cases) != 6 or {case.get("category") for case in cases if isinstance(case, dict)} != set(SCENARIOS):
        return invalid_matrix(matrix, "exactly the six distinct semantic scenarios are required")
    ids = [case.get("case_id") for case in cases]
    if len(set(ids)) != 6 or any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value) for value in ids):
        return invalid_matrix(matrix, "Matrix case identities must be unique")
    if not isinstance(stable, dict) or not re.fullmatch(r"[0-9a-f]{40}", str(stable.get("commit", ""))) or not isinstance(candidate, dict):
        return invalid_matrix(matrix, "source-supported Stable commit and Candidate bindings are required")
    time_limit, output_limit, output_used = MATRIX_TIMEOUT_SECONDS, OUTPUT_LIMIT, 0
    for case in cases:
        milliseconds = case.get("aggregate_time_bound_ms", MATRIX_TIMEOUT_SECONDS * 1000)
        byte_limit = case.get("aggregate_output_bound_bytes", OUTPUT_LIMIT)
        if (isinstance(milliseconds, bool) or not isinstance(milliseconds, (int, float)) or not math.isfinite(milliseconds)
                or isinstance(byte_limit, bool) or not isinstance(byte_limit, int)):
            return invalid_matrix(matrix, "Matrix budget declaration is invalid")
        if milliseconds <= 0 or byte_limit <= 0:
            return invalid_matrix(matrix, "aggregate Matrix budget exhausted before execution", "budget-exhausted", (time.monotonic() - started) * 1000)
        time_limit = min(time_limit, milliseconds / 1000)
        output_limit = min(output_limit, byte_limit)

    def remaining():
        duration = time_limit - (time.monotonic() - started)
        if duration <= 0 or output_used >= output_limit:
            raise ValueError("aggregate Matrix budget exhausted")
        return duration, output_limit - output_used

    def bounded_execute(command, location):
        nonlocal output_used
        duration, capacity = remaining()
        result = execute(command, location, min(TIMEOUT_SECONDS, duration), capacity)
        output_used += len(result.stdout.encode("utf-8")) + len(result.stderr.encode("utf-8"))
        remaining()
        return result

    results = []

    def budget_observation():
        return {"aggregate_time_limit_seconds": time_limit,
                "elapsed_seconds": time.monotonic() - started,
                "includes_preparation": "fixture validation, trust checks, Stable materialization, and native executions",
                "excludes_input_generation": "prepare_matrix runs before this replay entrypoint",
                "native_process_ceiling_seconds": TIMEOUT_SECONDS,
                "output_limit_bytes": output_limit}

    try:
        # Freeze and check every actual input before either subject executes.
        # A different path or case label cannot make copied bytes independent.
        fixtures, input_cases = {}, {}
        for case in cases:
            binding = case.get("fixture")
            if not isinstance(binding, dict) or not isinstance(binding.get("path"), str) or not isinstance(binding.get("sha256"), str):
                raise ValueError("case input fixture binding is missing or malformed: " + case["case_id"])
            raw = relative(root, binding["path"]).read_bytes()
            identity = sha(raw)
            if identity != binding["sha256"]:
                raise ValueError("case input fixture is stale: " + case["case_id"])
            fixtures[case["case_id"]] = json.loads(raw)
            input_cases.setdefault(identity, []).append(case["case_id"])
        duplicates = [names for names in input_cases.values() if len(names) > 1]
        if duplicates:
            raise ValueError("duplicate actual Matrix input bytes: " + "; ".join(",".join(names) for names in duplicates))
        for case in cases:
            fixture = fixtures[case["case_id"]]
            if not isinstance(fixture, dict) or fixture.get("scenario") != case["category"]:
                raise ValueError("fixture scenario does not match its frozen case: " + case["case_id"])
        target, cap_path = candidate["target"], matrix["capability"]
        if stable.get("target") != target:
            raise ValueError("Stable and Candidate logical targets must match")
        validator, value, validator_proof = trust_stack.enter_context(trusted_validator(root, cap_path))
        current = subject_bindings(root, target)
        if candidate.get("bindings") != current:
            raise ValueError("Candidate identity is stale")
        with _replay_temporary_directory(prefix="tc-d1-matrix-") as directory:
            frozen = Path(directory) / "stable"
            existing = [name for name in (*SOURCE_ROOTS, target, cap_path, value["allowed_root"], value["validator_source"], "execution-plans/2026-08-01-refactor-acceptance-toolchain-compact-vdd") if relative(root, name).exists()]
            materialize_git(root, stable["commit"], frozen, existing)
            git_directory = git(root, "rev-parse", "--absolute-git-dir").decode().strip()
            (frozen / ".git").write_text("gitdir: " + git_directory + "\n", encoding="utf-8")
            prior = subject_bindings(frozen, target)
            if stable.get("bindings") != prior:
                raise ValueError("Stable identity does not match immutable provenance")
            prior_map = {row["path"]: row["sha256"] for row in prior}
            changes = []
            for row in current:
                name = row["path"]
                if not name.endswith(".py") or "/tests/" in name or row["sha256"] == prior_map.get(name):
                    continue
                before = relative(frozen, name)
                old_ast = ast.dump(ast.parse(before.read_text(encoding="utf-8-sig"))) if before.is_file() else None
                new_ast = ast.dump(ast.parse(relative(root, name).read_text(encoding="utf-8-sig")))
                if new_ast != old_ast:
                    changes.append(name)
            if not changes:
                raise ValueError("Candidate contains no relevant executable change")
            for case in cases:
                remaining()
                source = relative(root, case["fixture"]["path"])
                raw = source.read_bytes()
                if sha(raw) != case["fixture"]["sha256"]:
                    raise ValueError("case input fixture became stale before execution: " + case["case_id"])
                fixture = fixtures[case["case_id"]]
                subjects = []
                for subject, origin in (("Stable", frozen), ("Candidate", root)):
                    # Exercise the subject's own replay entry as well as the
                    # independent scenario oracle. A source hash beside calls
                    # made exclusively through Candidate code is insufficient.
                    entry = relative(origin, "scripts/sc/skill_package_replay.py")
                    wrapper_command = [sys.executable, "-X", "utf8", "-I", "-S", "-B", str(entry), "validate-package", "--target", target, "--capability", cap_path]
                    wrapper_call = bounded_execute(wrapper_command, origin)
                    if wrapper_call.returncode:
                        raise ValueError("subject's own package replay rejected its positive fixture: " + wrapper_call.stdout + wrapper_call.stderr)
                    destination = Path(directory) / case["case_id"] / subject
                    destination.mkdir(parents=True)
                    shutil.copytree(relative(origin, target), relative(destination, target))
                    # Historical native bytes are inputs, never inferred from
                    # a command string, success count, or copied expected output.
                    for record in fixture.get("historical_bindings", []):
                        output = relative(destination, record["path"])
                        output.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(relative(origin, record["path"]), output)
                    spec = {"root": str(destination), "target": target, "validator": str(validator), "capability": value, "fixture": fixture}
                    request = destination / "scenario-request.json"
                    request.write_text(json.dumps(spec), encoding="utf-8", newline="\n")
                    native = bounded_execute([sys.executable, "-X", "utf8", "-I", "-S", "-B", str(Path(__file__).resolve()), "scenario", str(request)], root)
                    if native.returncode:
                        raise ValueError("native Matrix scenario failed: " + native.stdout + native.stderr)
                    observation = json.loads(native.stdout)
                    if observation.get("scenario") != case["category"] or observation.get("status") != "pass" or not observation.get("calls"):
                        raise ValueError("Matrix scenario emitted incomplete execution evidence")
                    before = prior if subject == "Stable" else current
                    after = subject_bindings(origin, target)
                    if after != before:
                        raise ValueError(subject + " source changed during native Matrix execution")
                    subjects.append({"subject": subject, "executed": True, "target": str(relative(destination, target)), "fixture_identity": observation["source_package_identity"], "provenance": stable["commit"] if subject == "Stable" else "current-bound-candidate", "subject_identity": canonical(before), "pre_identity": canonical(before), "post_identity": canonical(after), "pid": native.pid, "invocation": {"executed": True, "exit_code": native.returncode}, "wrapper_invocation": {"command": wrapper_command, "pid": wrapper_call.pid, "entry_sha256": sha(entry.read_bytes()), **outcome(wrapper_call), "stdout": wrapper_call.stdout, "stderr": wrapper_call.stderr}, "observation": observation, "stdout_sha256": sha(native.stdout.encode()), "stderr_sha256": sha(native.stderr.encode())})
                if subjects[0]["pid"] == subjects[1]["pid"]:
                    raise ValueError("Matrix subject process evidence was reused")
                results.append({"case_id": case["case_id"], "category": case["category"], "status": "pass", "executed": True, "terminal_state": "pass", "elapsed_ms": (time.monotonic() - started) * 1000, "stable_subject": subjects[0], "candidate_subject": subjects[1], "subject_executions": subjects, "fixture": case["fixture"], "expected_result": "declared-scenario-postconditions", "observed_result": "declared-scenario-postconditions", "authorizes": []})
                if len(json.dumps(results).encode("utf-8")) > output_limit:
                    raise ValueError("aggregate Matrix output budget exhausted")
        if subject_bindings(root, target) != current:
            raise ValueError("Candidate changed during Matrix execution")
        trust_stack.close()
        remaining()
    except (KeyError, ValueError, OSError, TypeError) as exc:
        terminal_state = "timeout" if "timed out" in str(exc) else ("budget-exhausted" if "budget exhausted" in str(exc) else "contract-rejected")
        invalid, code = invalid_matrix(matrix, str(exc), terminal_state, (time.monotonic() - started) * 1000)
        invalid["completed_case_results"] = results
        invalid["budget_observation"] = budget_observation()
        return invalid, code
    return {"status": "pass", "exit_code": 0, "aggregate_valid": True, "aggregate_status": "valid", "case_results": results, "missing_cases": [], "invalid_reasons": [], "stable_provenance": stable, "candidate": candidate, "independent_validator_verification": validator_proof, "relevant_changed_executables": changes, "budget_observation": budget_observation(), "authorizes": []}, 0


def prepare_matrix(root: Path, target: str, cap_path: str, stable_commit: str, output: str) -> dict:
    resolved = git(root, "rev-parse", "--verify", stable_commit + "^{commit}").decode().strip()
    destination = relative(root, output)
    if destination.exists():
        raise ValueError("Matrix preparation is append-only")
    historical = "execution-plans/2026-08-01-refactor-acceptance-toolchain-compact-vdd"
    with _replay_temporary_directory(prefix="tc-d1-stable-freeze-") as directory:
        frozen = Path(directory) / "stable"
        value = json.loads(relative(root, cap_path).read_text(encoding="utf-8"))
        existing = [name for name in (*SOURCE_ROOTS, target, cap_path, value["allowed_root"], value["validator_source"], historical) if relative(root, name).exists()]
        materialize_git(root, resolved, frozen, existing)
        stable_bindings = subject_bindings(frozen, target)
    destination.parent.mkdir(parents=True, exist_ok=True)
    cases = []
    for scenario in SCENARIOS:
        fixture = {"scenario": scenario, "authorizes": []}
        if scenario == "historical_compatibility":
            fixture.update(portability="machine-bound", historical_bindings=bindings(root, (historical + "/tools/validate_implementation.py", historical + "/95-implementation-evolution-and-completion-report.md")))
        if scenario in {"dirty_baseline", "knowledge_read_set"}:
            fixture["mutation_path"] = "SKILL.md"
        fixture_path = destination.parent / (destination.stem + "-fixtures") / (scenario + ".json")
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        with fixture_path.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(fixture, stream, sort_keys=True, indent=2)
            stream.write("\n")
        cases.append({"case_id": "case-" + scenario, "category": scenario, "fixture": {"path": fixture_path.relative_to(root).as_posix(), "sha256": sha(fixture_path.read_bytes())}})
    matrix = {"schema_version": "jimuyun.stable-candidate-replay-matrix.v3", "stable": {"commit": resolved, "target": target, "bindings": stable_bindings}, "candidate": {"target": target, "bindings": subject_bindings(root, target)}, "capability": cap_path, "required_matrix_cases": [case["case_id"] for case in cases], "cases": cases, "authorizes": []}
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(matrix, stream, sort_keys=True, indent=2)
        stream.write("\n")
    return matrix


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "scenario":
        raise SystemExit("internal Matrix scenario request required")
    request = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    try:
        result = evaluate_scenario(Path(request["root"]), request["target"], Path(request["validator"]), request["capability"], request["fixture"])
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "execution-failed", "diagnostic": str(exc), "authorizes": []}, sort_keys=True))
        raise SystemExit(1)
    print(json.dumps(result, sort_keys=True))
