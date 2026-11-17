"""Static anti-fabrication guard for a planned/actual RED selector.

The execution envelope is pytest. Require a direct Python production call or
verified pytest-to-.NET static binding (ADR-0041). Static binding is admission
only; actual CER cases and product assertions still decide RED. Unsupported
bindings fail closed.
"""
from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Any, Mapping, Sequence

from runtime_evidence import safe_relative

_FORBIDDEN_EVIDENCE_TOKENS = (
    "semantic-plan-bundle.v1.json",
    "compiler-state.v1.json",
    "implementation-complete",
    "slice-ready.json",
    "canonical-evidence/",
    "logs/tdd-adapter/",
)


def _slice(bundle: Mapping[str, Any], slice_id: str) -> Mapping[str, Any]:
    values = bundle.get("slices")
    if not isinstance(values, list):
        raise ValueError("semantic plan slices missing")
    matches = [item for item in values if isinstance(item, Mapping) and item.get("slice_id") == slice_id]
    if len(matches) != 1:
        raise ValueError("slice identity missing or ambiguous")
    return matches[0]


def _module_for_owner(path: str) -> str | None:
    relative = safe_relative(path)
    if not relative.endswith(".py"):
        return None
    module = relative[:-3].replace("/", ".")
    if module.endswith(".__init__"):
        module = module[: -len(".__init__")]
    return module or None


def _root_name(node: ast.AST) -> str | None:
    current = node
    while isinstance(current, ast.Attribute):
        current = current.value
    return current.id if isinstance(current, ast.Name) else None


def _constant_failure(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Constant) and node.test.value is False:
            return True
    return False


def _self_judging_source(source: str) -> str | None:
    lowered = source.lower().replace("\\", "/")
    for token in _FORBIDDEN_EVIDENCE_TOKENS:
        if token in lowered:
            return token
    return None


def _owner_called(tree: ast.AST, module: str) -> bool:
    direct_aliases: set[str] = set()
    module_roots: set[str] = set()
    module_leaf_aliases: set[str] = set()
    parent, _, leaf = module.rpartition(".")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == module or alias.name.startswith(module + "."):
                    module_roots.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            imported_from = node.module or ""
            if imported_from == module:
                for alias in node.names:
                    if alias.name != "*":
                        direct_aliases.add(alias.asname or alias.name)
            elif parent and imported_from == parent:
                for alias in node.names:
                    if alias.name == leaf:
                        module_leaf_aliases.add(alias.asname or alias.name)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in direct_aliases:
            return True
        root = _root_name(node.func)
        if root and (root in module_roots or root in module_leaf_aliases):
            return True
    return False


_QUALITY_MODULE = "scripts.sc.validate_skill_quality"
_QUALITY_POLICY = "scripts/sc/config/skill-authoring-standard.v1.json"
_QUALITY_FROZEN_INPUTS = {
    "scripts/sc/validate_skill_quality.py",
    "scripts/sc/skill_quality_examples.py",
    _QUALITY_POLICY,
    "scripts/sc/schemas/skill-quality-contract.v1.schema.json",
}
_QUALITY_ORACLE_INPUTS = _QUALITY_FROZEN_INPUTS | {
    "scripts/sc/schemas/skill-quality-result.v1.schema.json",
}


def _quality_file(root: Path, ref: str) -> Path:
    path = root / safe_relative(ref)
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            raise ValueError("symbolic quality binding")
    path.resolve().relative_to(root)
    if not path.is_file():
        raise ValueError("quality binding file unavailable")
    return path


def _fixed_quality_oracle(root: Path, selected: Mapping[str, Any]) -> bool:
    """Admit only the adopted, frozen, unmodified read-only Package A entry.

    This compares bytes, not a Git revision label. Candidate publication SHA
    changes alone have no effect. No arbitrary validator/policy is accepted.
    """
    frozen = set(selected.get("execution_snapshot_paths", []))
    writable = set(selected.get("allowed_write_paths", [])) | set(selected.get("production_owners", []))
    if not _QUALITY_FROZEN_INPUTS <= frozen or _QUALITY_ORACLE_INPUTS & writable:
        return False
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
        if top.returncode or Path(top.stdout.decode().strip()).resolve() != root:
            return False
        for ref in sorted(_QUALITY_ORACLE_INPUTS):
            original = subprocess.run(["git", "show", "HEAD:" + ref], cwd=root,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
            if original.returncode or _quality_file(root, ref).read_bytes() != original.stdout:
                return False
    except (OSError, UnicodeError, ValueError):
        return False
    return True


def _canonical_quality_calls(tree: ast.AST) -> list[ast.Call]:
    """Resolve explicit names in lexical scopes, not flow or Python execution."""
    scopes = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
              ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def scope_of(node):
        if isinstance(node, ast.arg):
            while node is not None and not isinstance(node, functions):
                node = parents.get(node)
            return node
        child, ancestors = None, set()
        while node is not None:
            if isinstance(node, scopes):
                # Defaults/decorators and the first comprehension iterable
                # are evaluated in the enclosing scope, not the new body.
                body = getattr(node, "body", [])
                body = body if isinstance(body, list) else [body]
                outside_body = isinstance(node, functions + (ast.ClassDef,)) and child is not None and child not in body
                first_iterable = isinstance(node, scopes[5:]) and node.generators[0].iter in ancestors
                if not outside_body and not first_iterable:
                    return node
            ancestors.add(node)
            child, node = node, parents.get(node)
        return None

    def outer(scope):
        parent = scope_of(parents.get(scope))
        # Methods, comprehensions and nested classes do not capture an
        # enclosing class namespace when resolving outer bare names.
        if isinstance(scope, functions + (ast.ClassDef,) + scopes[5:]):
            while isinstance(parent, ast.ClassDef):
                parent = scope_of(parents.get(parent))
        return parent

    raw = {}
    stars = set()
    globals_ = {}
    nonlocals = {}
    def bind(scope, name, kind):
        if scope is not None and name:
            raw.setdefault((scope, name), set()).add(kind)
    for node in ast.walk(tree):
        scope = scope_of(node)
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            (globals_ if isinstance(node, ast.Global) else nonlocals).setdefault(scope, set()).update(node.names)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    stars.add(scope)
                else:
                    canonical = node.level == 0 and node.module == _QUALITY_MODULE and alias.name == "validate_package"
                    bind(scope, alias.asname or alias.name, "canonical" if canonical else "other")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bind(scope, alias.asname or alias.name.split(".")[0], "other")
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if isinstance(parents.get(node), ast.NamedExpr):
                # Assignment expressions in comprehensions bind outside the
                # comprehension's implicit function scope (PEP572).
                while isinstance(scope, scopes[5:]):
                    scope = outer(scope)
            bind(scope, node.id, "other")
        elif isinstance(node, ast.arg):
            bind(scope, node.arg, "other")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bind(scope_of(parents.get(node)), node.name, "other")
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            bind(scope, node.name, "other")
        elif isinstance(node, ast.MatchMapping):
            bind(scope, node.rest, "other")

    def declared_scope(scope, name):
        if name in globals_.get(scope, ()):
            return tree
        if name in nonlocals.get(scope, ()):
            parent = outer(scope)
            while parent is not None:
                if isinstance(parent, functions) and (parent, name) in raw:
                    return parent
                parent = outer(parent)
            return None
        return scope

    bindings = {}
    for (scope, name), kinds in raw.items():
        target = declared_scope(scope, name)
        if target is not None:
            bindings.setdefault((target, name), set()).update(kinds)
    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        name, scope = node.func.id, scope_of(node)
        while scope is not None:
            target = declared_scope(scope, name)
            if target is None or target in stars:
                break
            kinds = bindings.get((target, name))
            if kinds is not None:
                if kinds == {"canonical"}:
                    calls.append(node)
                break
            scope = outer(target)
    return calls


def _quality_bindings(root: Path, selected: Mapping[str, Any], parsed) -> list[dict[str, str]]:
    """Recognize literal strict inspections of exact declared quality sidecars.

    Static admission remains non-authorizing. The real validator and CER
    AssertionError/case proof still decide behavior and expected RED.
    """
    candidates = []
    snapshots = set(selected.get("execution_snapshot_paths", []))
    writes = set(selected.get("allowed_write_paths", []))
    for raw in selected.get("production_owners", []):
        if not isinstance(raw, str):
            continue
        ref = safe_relative(raw)
        parts = PurePosixPath(ref).parts
        if (len(parts) != 4 or parts[:2] != (".agents", "skills")
                or parts[-1] != "skill-quality.v1.json"
                or re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", parts[2]) is None
                or ref not in writes or ref in snapshots):
            continue
        try:
            _quality_file(root, ref)
            _quality_file(root, str(PurePosixPath(ref).parent / "SKILL.md"))
        except (OSError, ValueError):
            continue
        candidates.append((ref, str(PurePosixPath(ref).parent)))
    if not candidates or not _fixed_quality_oracle(root, selected):
        return []
    bindings = []
    for test_ref, _source, tree in parsed:
        for node in _canonical_quality_calls(tree):
            if node.args:
                continue
            if any(item.arg is None or not isinstance(item.value, ast.Constant) or not isinstance(item.value.value, str)
                   for item in node.keywords):
                continue
            values = {item.arg: item.value.value for item in node.keywords}
            if (len(values) != len(node.keywords) or set(values) != {"repository_root", "package_root", "policy_path", "mode"}
                    or values["repository_root"] != "." or values["policy_path"] != _QUALITY_POLICY or values["mode"] != "strict"):
                continue
            for owner, package in candidates:
                binding = {"production_owner": owner, "module": _QUALITY_MODULE, "test_ref": test_ref}
                if values["package_root"] == package and binding not in bindings:
                    bindings.append(binding)
    return bindings


def validate_red_production_entry(
    *,
    workspace: Path,
    bundle: Mapping[str, Any],
    slice_id: str,
    descriptor: Mapping[str, Any],
) -> dict[str, Any]:
    if descriptor.get("stage") != "red":
        raise ValueError("production-entry guard only accepts RED descriptor")
    if descriptor.get("slice_id") != slice_id or descriptor.get("plan_id") != bundle.get("plan_id"):
        raise ValueError("RED descriptor plan/slice identity mismatch")

    selected = _slice(bundle, slice_id)
    owners = [str(item) for item in selected.get("production_owners", []) if isinstance(item, str) and item]
    python_owners = [(owner, module) for owner in owners if (module := _module_for_owner(owner))]

    candidate_refs: list[str] = []
    for raw in [*descriptor.get("target_refs", []), *selected.get("execution_snapshot_paths", [])]:
        if not isinstance(raw, str):
            continue
        ref = safe_relative(raw)
        if ref.endswith(".py") and ref not in owners and ref not in candidate_refs:
            candidate_refs.append(ref)
    if not candidate_refs:
        raise ValueError("RED production-entry guard found no bound Python test source")

    root = workspace.resolve()
    parsed: list[tuple[str, str, ast.AST]] = []
    owned_fixture_bindings = []
    for ref in candidate_refs:
        path = (root / ref).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError("RED test path escapes repository") from exc
        if not path.is_file() or path.is_symlink():
            continue
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=ref)
        except SyntaxError as exc:
            raise ValueError(f"RED test source is not valid Python: {ref}") from exc
        if _constant_failure(tree):
            raise ValueError(f"RED test contains unconditional assert False: {ref}")
        self_judging = _self_judging_source(source)
        if self_judging:
            from owned_tool_fixture_binding import binding
            controlled = binding(root, selected, ref, tree, _FORBIDDEN_EVIDENCE_TOKENS)
            if not controlled:
                raise ValueError(f"RED test reads plan/evidence completion bytes: {ref}:{self_judging}")
            owned_fixture_bindings.extend(controlled)
        parsed.append((ref, source, tree))

    if not parsed:
        raise ValueError("RED test source is missing; run author-red first")

    bindings: list[dict[str, str]] = list(owned_fixture_bindings)
    for owner, module in python_owners:
        for ref, _source, tree in parsed:
            if _owner_called(tree, module):
                bindings.append({"production_owner": owner, "module": module, "test_ref": ref})
    if not bindings and any(owner.endswith(".cs") for owner in owners):
        from dotnet_production_entry import dotnet_bindings
        bindings.extend(dotnet_bindings(workspace=root, selected=selected, parsed=parsed))
    if not bindings:
        bindings.extend(_quality_bindings(root, selected, parsed))
    if not bindings:
        if not python_owners:
            raise ValueError("RED production-entry guard has no supported Python production owner or verified .NET test binding")
        raise ValueError("RED test does not import and call any declared production owner")

    return {
        "schema": "quick-dev.red-production-entry-guard.v1",
        "status": "pass",
        "slice_id": slice_id,
        "bindings": bindings,
        "test_refs": [item[0] for item in parsed],
        "fixed_failure_detected": False,
        "self_judging_detected": False,
        "model_called": False,
        "tests_executed": False,
        "writes_performed": False,
        "authorizes": [],
    }
