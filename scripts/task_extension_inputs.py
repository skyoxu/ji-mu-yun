"""ADR-0041: static local Python import closure for readonly task manifests.

This never imports task code or grants execution/reuse authority. Dynamic file
inputs remain explicit manifest inputs; this is not a runtime read auditor.
"""
import ast
from pathlib import Path


def validate_import_closure(root, rows, exact_path):
    root = Path(root).resolve()
    declared = {row['path'] for row in rows}
    sources = [row['path'] for row in rows if row['path'].endswith('.py')]
    search = {root, root / 'scripts', *(root.joinpath(p).parent for p in sources)}
    pending, seen = list(sources), set()
    while pending:
        relative = pending.pop()
        if relative in seen:
            continue
        seen.add(relative)
        source = exact_path(root, relative, required=True)
        tree = ast.parse(source.read_text(encoding='utf-8-sig'), filename=relative)
        dependencies = set()
        for parent in source.parents:
            if parent == root:
                break
            if (parent / '__init__.py').is_file():
                dependencies.add((parent / '__init__.py').relative_to(root).as_posix())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules, bases = [alias.name for alias in node.names], search
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ''
                modules = [module, *[(module + '.' if module else '') + alias.name
                                    for alias in node.names if alias.name != '*']]
                bases = search
                if node.level:
                    base = source.parent
                    for _ in range(node.level - 1):
                        base = base.parent
                    if not base.is_relative_to(root):
                        raise ValueError('task-extension: relative import escapes repository')
                    bases = {base}
            else:
                continue
            for module in modules:
                if not module:
                    continue
                for base in bases:
                    stem = base.joinpath(*module.split('.'))
                    for candidate in (stem.with_suffix('.py'), stem / '__init__.py'):
                        if candidate.is_file():
                            if not candidate.is_relative_to(root):
                                raise ValueError('task-extension: import escapes repository')
                            name = candidate.relative_to(root).as_posix()
                            exact_path(root, name, required=True)
                            dependencies.add(name)
        missing = dependencies - declared
        if missing:
            raise ValueError('task-extension: local import input not frozen:' + ','.join(sorted(missing)))
        pending.extend(dependencies - seen)
