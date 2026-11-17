"""ADR-0041: a narrow literal CLI fixture binding, never completion evidence.

The command invokes an actual declared Python owner with literal options and
paths beneath pytest's fresh tmp_path. Its local import closure must be frozen. This recognizer
cannot execute a command or waive the outer CER/product assertion checks.
Unsupported dynamic forms deliberately retain the ordinary guard rejection.
"""
import ast
import hashlib
from pathlib import Path
import re
import sys


def _path(node):
    if isinstance(node, ast.Name):
        return node.id == 'tmp_path'
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return (_path(node.left) and isinstance(node.right, ast.Constant)
                and isinstance(node.right.value, str)
                and node.right.value not in {'', '.', '..'}
                and not Path(node.right.value).anchor
                and '..' not in node.right.value.replace('\\', '/').split('/'))
    return False


def _closure(root, owner, frozen):
    pending, found = [owner], {}
    search_folders = list(dict.fromkeys([Path(owner).parent.as_posix(), '.']))
    def local(module):
        base = module.replace('.', '/')
        for folder in search_folders:
            candidates = [(Path(folder) / p).as_posix() for p in
                          (base + '.py', base + '/__init__.py')]
            existing = [p for p in candidates if (root / p).is_file()]
            if existing:
                return existing, folder
        return [], '.'
    while pending:
        ref = pending.pop()
        if ref in found:
            continue
        if ref not in frozen:
            raise ValueError('owned tool dependency is not frozen')
        path = root / ref
        for part in (path, *path.parents):
            if part == root:
                break
            if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
                raise ValueError('symbolic owned tool input')
        path.resolve().relative_to(root)
        source = path.read_bytes()
        found[ref] = hashlib.sha256(source).hexdigest()
        tree = ast.parse(source)
        sys_names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import)
                     for a in n.names if a.name == 'sys'}
        path_names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                      and n.module == 'sys' for a in n.names if a.name == 'path'}
        def search_path(node):
            return (isinstance(node, ast.Attribute) and node.attr == 'path'
                    and isinstance(node.value, ast.Name) and node.value.id in sys_names
                    or isinstance(node, ast.Name) and node.id in path_names)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and (isinstance(node.func, ast.Name) and node.func.id in
                    {'__import__', 'eval', 'exec'} or isinstance(node.func, ast.Attribute)
                    and node.func.attr in {'import_module', 'spec_from_file_location',
                                          'exec_module', 'load_module', 'run_path', 'run_module'}):
                raise ValueError('dynamic owned tool dependency')
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and search_path(node.func.value):
                raise ValueError('dynamic owned tool search path')
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(search_path(t) or isinstance(t, ast.Name) and t.id == '__path__' for t in targets):
                    raise ValueError('dynamic owned tool search path')
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    raise ValueError('relative owned tool import unsupported')
                modules = [node.module or '']
                # ``from package import child`` may import child.py even when
                # the package initializer itself never names that dependency.
                parents_found, parent_folder = local(node.module or '')
                if parents_found:
                    for alias in node.names:
                        child = (node.module or '') + '.' + alias.name
                        base = child.replace('.', '/')
                        if alias.name != '*' and any((root / parent_folder / p).is_file() for p in
                                (base + '.py', base + '/__init__.py')):
                            modules.append(child)
            else:
                continue
            for module in modules:
                existing, folder = local(module)
                # A local module resolves before the stdlib fallback for the
                # supported repository-root CLI form. Never leave it unbound.
                if not existing and module.split('.')[0] in sys.stdlib_module_names:
                    continue
                if len(existing) != 1:
                    raise ValueError('unresolved owned tool dependency')
                pending.extend(existing)
                # Executed package initializers are dependencies too.
                parts = module.split('.')
                for i in range(1, len(parts)):
                    init = (Path(folder) / ('/'.join(parts[:i]) + '/__init__.py')).as_posix()
                    if (root / init).is_file():
                        pending.append(init)
    return found


def _skip_only_conftest(source):
    """Recognize a frozen skip-only hook, never fixture/plugin/outcome overrides.

    This deliberately bounded language can only read environment/name/path
    metadata and attach pytest.skip marks. Native case readers still reject
    skipped outcomes. No conftest is imported while checking this contract.
    """
    if len(source) > 131072:
        return False
    try:
        tree = ast.parse(source)
        constants = {}; imports = set(); hooks = []
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                continue
            if isinstance(node, ast.ImportFrom):
                if node.module != '__future__' or node.level or any(a.name != 'annotations' or a.asname for a in node.names):
                    return False
                continue
            if isinstance(node, ast.Import):
                if any(a.name not in {'os', 're', 'pytest'} or a.asname for a in node.names):
                    return False
                imports.update(a.name for a in node.names); continue
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if (name in {'os', 're', 'pytest', 'pytest_plugins', 'pytestmark', 'collect_ignore',
                             'collect_ignore_glob', 'getattr', 'tmp_path', 'tmp_path_factory'}
                        or name.startswith(('__', 'pytest_')) or name in constants):
                    return False
                value = node.value
                if (isinstance(value, ast.Call) and ast.unparse(value.func) == 're.compile'
                        and 're' in imports and 1 <= len(value.args) <= 2 and not value.keywords
                        and isinstance(value.args[0], ast.Constant) and isinstance(value.args[0].value, str)
                        and (len(value.args) == 1 or ast.unparse(value.args[1]) in
                             {'re.IGNORECASE', 're.ASCII', 're.MULTILINE'})):
                    constants[name] = 'pattern'; continue
                ast.literal_eval(value)
                constants[name] = 'literal'; continue
            if isinstance(node, ast.FunctionDef) and node.name == 'pytest_collection_modifyitems':
                hooks.append(node); continue
            return False
        if len(hooks) > 1:
            return False
        for hook in hooks:
            if (hook.decorator_list or [a.arg for a in hook.args.args] != ['config', 'items']
                    or hook.args.defaults or hook.args.posonlyargs or hook.args.kwonlyargs
                    or hook.args.vararg or hook.args.kwarg
                    or (hook.returns is not None and ast.unparse(hook.returns) != 'None')
                    or any(a.annotation is not None and ast.unparse(a.annotation) not in
                           {'pytest.Config', 'list[pytest.Item]', 'list'} for a in hook.args.args)):
                return False

            def expression(node, bindings):
                if isinstance(node, ast.Constant):
                    return 'literal'
                if isinstance(node, ast.Name):
                    return bindings.get(node.id)
                if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
                    return 'literal' if all(expression(n, bindings) == 'literal' for n in node.elts) else None
                if isinstance(node, ast.Attribute):
                    kind = expression(node.value, bindings)
                    if kind == 'item' and node.attr == 'path': return 'path'
                    if kind == 'item' and node.attr == 'nodeid': return 'literal'
                    if kind == 'path' and node.attr == 'name': return 'literal'
                    return None
                if isinstance(node, ast.Compare):
                    return 'literal' if expression(node.left, bindings) and all(expression(n, bindings) for n in node.comparators) else None
                if isinstance(node, ast.BoolOp):
                    return 'literal' if all(expression(n, bindings) for n in node.values) else None
                if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                    return 'literal' if expression(node.operand, bindings) else None
                if isinstance(node, ast.IfExp):
                    left, right = expression(node.body, bindings), expression(node.orelse, bindings)
                    return left if left == right and expression(node.test, bindings) else None
                if isinstance(node, ast.Call):
                    name = ast.unparse(node.func)
                    if (name == 'os.environ.get' and 'os' in imports and not node.keywords
                            and 1 <= len(node.args) <= 2
                            and all(isinstance(n, ast.Constant) for n in node.args)
                            and isinstance(node.args[0].value, str)):
                        return 'literal'
                    if (name == 'pytest.mark.skip' and 'pytest' in imports and not node.args
                            and len(node.keywords) == 1 and node.keywords[0].arg == 'reason'
                            and isinstance(node.keywords[0].value, ast.Constant)
                            and isinstance(node.keywords[0].value.value, str)):
                        return 'skip'
                    if (name == 'getattr' and not node.keywords and len(node.args) in {2, 3}
                            and expression(node.args[0], bindings) == 'item'
                            and isinstance(node.args[1], ast.Constant) and node.args[1].value == 'path'
                            and (len(node.args) == 2 or isinstance(node.args[2], ast.Constant) and node.args[2].value is None)):
                        return 'path'
                    if (isinstance(node.func, ast.Attribute) and node.func.attr == 'search'
                            and isinstance(node.func.value, ast.Name) and bindings.get(node.func.value.id) == 'pattern'
                            and not node.keywords and len(node.args) == 1
                            and expression(node.args[0], bindings) == 'literal'):
                        return 'literal'
                return None

            def statements(nodes, bindings, loop_names=frozenset()):
                for node in nodes:
                    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        continue
                    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                        name = node.targets[0].id
                        if name in constants or name in imports or name in {'config', 'items'} or name in loop_names:
                            return False
                        kind = expression(node.value, bindings)
                        if kind not in {'literal', 'path', 'skip'}: return False
                        bindings[name] = kind; continue
                    if isinstance(node, ast.Return) and node.value is None:
                        continue
                    if isinstance(node, ast.If):
                        if not expression(node.test, bindings): return False
                        if not statements(node.body, dict(bindings), loop_names) or not statements(node.orelse, dict(bindings), loop_names): return False
                        continue
                    if (isinstance(node, ast.For) and isinstance(node.target, ast.Name)
                            and isinstance(node.iter, ast.Name) and node.iter.id == 'items' and not node.orelse
                            and node.target.id not in constants and node.target.id not in imports
                            and node.target.id not in bindings):
                        nested = dict(bindings); nested[node.target.id] = 'item'
                        if not statements(node.body, nested, loop_names | {node.target.id}): return False
                        continue
                    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                        call = node.value
                        if (isinstance(call.func, ast.Attribute) and call.func.attr == 'add_marker'
                                and isinstance(call.func.value, ast.Name) and call.func.value.id in loop_names
                                and len(call.args) == 1 and not call.keywords
                                and expression(call.args[0], bindings) == 'skip'):
                            continue
                    return False
                return True
            if not statements(hook.body, {**constants, 'config': 'config', 'items': 'items'}):
                return False
        return True
    except (SyntaxError, ValueError, TypeError, RecursionError):
        return False


def _frozen_conftests(root, test_path, frozen):
    found = {}
    for directory in (test_path.parent, *test_path.parent.parents):
        path = directory / 'conftest.py'
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ValueError('owned fixture conftest is symbolic')
        if path.exists():
            ref = path.relative_to(root).as_posix()
            if ref not in frozen or not path.is_file() or path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                raise ValueError('owned fixture conftest is not a frozen regular input')
            raw = path.read_bytes()
            if not _skip_only_conftest(raw):
                raise ValueError('owned fixture conftest may alter fixture/plugin/case execution')
            # Keep imported standard/pytest names from resolving to local code.
            for folder in (test_path.parent, *test_path.parent.parents):
                if not folder.is_relative_to(root): break
                if any((folder / name).exists() for module in ('os', 're', 'pytest')
                       for name in (module + '.py', module + '/__init__.py')):
                    raise ValueError('owned fixture conftest import is shadowed')
            found[ref] = hashlib.sha256(raw).hexdigest()
        if directory == root: break
    return found


def binding(root, selected, ref, tree, tokens):
    """Recognize only a direct, literal CLI call using a fresh fixture root."""
    test_path = root / ref
    for part in (test_path, *test_path.parents):
        if part == root:
            break
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            return None
    # Only a frozen skip-only collection hook can coexist with the built-in
    # fresh fixture. Fixture/plugin/outcome overrides remain unsupported.
    owners = set(selected.get('production_owners', []))
    frozen = set(selected.get('execution_snapshot_paths', [])) | owners
    try:
        conftest_inputs = _frozen_conftests(root, test_path, frozen)
    except (OSError, ValueError):
        return None
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    allowed_imports = {'subprocess', 'sys', 'json', 'pathlib', 'pytest'}
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')]
    if not functions or any(not isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef))
                            for n in tree.body):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name not in allowed_imports or a.asname for a in node.names):
                return None
        if isinstance(node, ast.ImportFrom):
            if node.module not in {'pathlib'} or any(a.name != 'Path' or a.asname for a in node.names):
                return None
    admitted = []
    for function in functions:
        markers = set()
        for decorator in function.decorator_list:
            if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == 'cer_assertion' and isinstance(decorator.func.value, ast.Attribute)
                    and decorator.func.value.attr == 'mark' and isinstance(decorator.func.value.value, ast.Name)
                    and decorator.func.value.value.id == 'pytest' and not decorator.keywords
                    and decorator.args and all(isinstance(a, ast.Constant) and isinstance(a.value, str)
                                               for a in decorator.args)):
                return None
            markers.add(decorator)
        if (len(function.args.args) != 1 or function.args.args[0].arg != 'tmp_path'
                or function.args.defaults
                or function.args.kwonlyargs or function.args.vararg or function.args.kwarg):
            return None
        if any(isinstance(n, (ast.With, ast.AsyncWith, ast.For, ast.While, ast.Try,
                             ast.Lambda, ast.ClassDef, ast.Global, ast.Nonlocal))
               for n in ast.walk(function)):
            return None
        if any(isinstance(n, ast.Name) and n.id == 'tmp_path' and isinstance(n.ctx, (ast.Store, ast.Del))
               for n in ast.walk(function)):
            return None
        commands, results, executions = [], set(), []
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            if node in markers:
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id in {'str', 'len'}:
                continue
            if isinstance(func, ast.Name) and func.id == 'RuntimeError' and isinstance(parents.get(node), ast.Raise):
                continue
            if (isinstance(func, ast.Name) and func.id == 'print' and not node.keywords
                    and len(node.args) == 1 and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str) and node.args[0].value.startswith('FAILURE_ID:')):
                continue
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == 'json' and func.attr in {'loads', 'dumps'}:
                continue
            if isinstance(func, ast.Attribute) and _path(func.value) and func.attr in {'mkdir', 'write_text', 'write_bytes', 'read_text', 'read_bytes'}:
                continue
            if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                    and func.value.id == 'subprocess' and func.attr == 'run'):
                return None
            if len(node.args) != 1 or not isinstance(node.args[0], ast.List):
                return None
            argv = node.args[0].elts
            if (len(argv) < 3 or not isinstance(argv[0], ast.Attribute)
                    or not isinstance(argv[0].value, ast.Name) or argv[0].value.id != 'sys'
                    or argv[0].attr != 'executable' or not isinstance(argv[1], ast.Constant)
                    or argv[1].value not in owners or not str(argv[1].value).endswith('.py')):
                return None
            fixture_operands = 0
            for operand in argv[2:]:
                if (isinstance(operand, ast.Constant) and isinstance(operand.value, str)
                        and re.fullmatch(r'--[a-z][a-z0-9-]*', operand.value)):
                    continue
                if (isinstance(operand, ast.Call) and isinstance(operand.func, ast.Name)
                        and operand.func.id == 'str' and len(operand.args) == 1
                        and not operand.keywords and _path(operand.args[0])):
                    fixture_operands += 1
                    continue
                return None
            if not fixture_operands:
                return None
            values = {k.arg: k.value.value for k in node.keywords if isinstance(k.value, ast.Constant)}
            if (len(values) != len(node.keywords) or values.get('shell') is not False
                    or values.get('cwd') != '.' or values.get('check') is not False
                    or values.get('capture_output') is not True or values.get('text') is not True
                    or set(values) - {'shell', 'cwd', 'check', 'capture_output', 'text', 'timeout'}):
                return None
            assignment = parents.get(node)
            if not (isinstance(assignment, ast.Assign) and len(assignment.targets) == 1
                    and isinstance(assignment.targets[0], ast.Name)):
                return None
            results.add(assignment.targets[0].id)
            executions.append(assignment)
            commands.append(argv[1].value)
        if len(commands) != 1 or not any(
                isinstance(n, ast.Assert) and any(isinstance(c, ast.Attribute)
                    and isinstance(c.value, ast.Name) and c.value.id in results
                    and c.attr in {'returncode', 'stdout', 'stderr'} for c in ast.walk(n.test))
                for n in function.body):
            return None
        # A child import/parser/setup crash cannot masquerade as product RED.
        # The supported CLI contract reserves 0/1 for the observed behavior;
        # stderr or another exit code must raise a harness error first.
        result_name = next(iter(results))
        condition = ast.parse(f'{result_name}.returncode not in {{0, 1}} or {result_name}.stderr', mode='eval').body
        guards = [n for n in function.body if isinstance(n, ast.If)
                  and ast.dump(n.test) == ast.dump(condition) and not n.orelse
                  and len(n.body) == 1 and isinstance(n.body[0], ast.Raise)
                  and isinstance(n.body[0].exc, ast.Call)
                  and isinstance(n.body[0].exc.func, ast.Name)
                  and n.body[0].exc.func.id == 'RuntimeError']
        if (len(guards) != 1 or executions[0] not in function.body
                or function.body.index(guards[0]) != function.body.index(executions[0]) + 1):
            return None
        if sum(isinstance(n, ast.Name) and n.id == result_name and isinstance(n.ctx, ast.Store)
               for n in ast.walk(function)) != 1:
            return None
        if any(isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del))
               and isinstance(n.value, ast.Name) and n.value.id in
               {result_name, 'sys', 'subprocess', 'json', 'pytest'} for n in ast.walk(function)):
            return None
        # Forbidden filenames/statuses may occur only in contained fixture
        # paths or data written directly into that fixture. A literal on a
        # repository read, a comparison, or a completion label stays denied.
        for node in ast.walk(function):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if not any(t in node.value.lower().replace('\\', '/') for t in tokens):
                continue
            current, safe = node, False
            while current in parents and parents[current] is not function:
                current = parents[current]
                if _path(current):
                    safe = True
                    break
                if (isinstance(current, ast.Call) and isinstance(current.func, ast.Attribute)
                        and current.func.attr in {'write_text', 'write_bytes'} and _path(current.func.value)):
                    safe = True
                    break
                if isinstance(current, ast.Assert) and any(
                        isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                        and n.value.id in results and n.attr in {'stdout', 'stderr', 'returncode'}
                        for n in ast.walk(current.test)):
                    safe = True
                    break
            if not safe:
                return None
        try:
            closure = _closure(root, commands[0], frozen)
            closure.update(conftest_inputs)
        except (OSError, ValueError, SyntaxError):
            return None
        admitted.append({'production_owner': commands[0], 'module': commands[0],
                         'test_ref': ref, 'binding': 'literal-owned-tool-fixture',
                         'input_sha256': closure})
    return admitted
