"""ADR-0041: unit budgets, not whole-workflow deadlines; no model calls."""
import importlib.util
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))
import workflow_unit_budget as wb


def test_shared_ledger_serializes_supervisors_without_losing_spend(tmp_path):
    # ADR-0041: hold the first process until the second is competing.
    first = tmp_path / "started"
    release = tmp_path / "release"
    ledger = tmp_path / "budget"
    def launch(body):
        cmd = (f"import sys;sys.path.insert(0,{str(SCRIPTS)!r});import workflow_unit_budget as b;"
               f"raise SystemExit(b.supervise([sys.executable,'-c',{body!r}],"
               f"cwd={str(tmp_path)!r},directory={str(ledger)!r},total=20,idle=20))")
        return subprocess.Popen([sys.executable, "-B", "-c", cmd], cwd=tmp_path)
    one = launch("import pathlib,time;pathlib.Path('started').touch()\n"
                 "for _ in range(250):\n if pathlib.Path('release').exists(): break\n time.sleep(.02)")
    try:
        for _ in range(200):
            if first.exists():
                break
            time.sleep(.02)
        assert first.exists()
        two = launch("import pathlib;pathlib.Path('second').touch()")
        try:
            time.sleep(.6)
            assert not (tmp_path / "second").exists()
        finally:
            release.touch()
            assert two.wait(timeout=15) == 0
    finally:
        release.touch(exist_ok=True)
        assert one.wait(timeout=15) == 0
    assert (tmp_path / "second").exists()
    spent = json.loads((ledger / "budget-ledger.json").read_text())["spent"]
    assert len(spent) == 2 and min(spent.values()) > 0


def test_published_resume_requires_existing_budget_before_launch(tmp_path, monkeypatch):
    # ADR-0041: a retained sibling must never renew a missing budget.
    import pytest
    monkeypatch.delenv(wb.EVENT_ENV, raising=False)
    origin = (tmp_path / "interrupted").resolve()
    origin.mkdir()
    marker = tmp_path / "started"
    argv = ["-c", "from pathlib import Path; Path('started').touch()",
            "--out-dir", str(tmp_path / "resume"), "--resume-published-v4-from", str(origin)]
    ledger = tmp_path / "logs/workflow-unit-budgets/vdd" / wb.identity(str(origin)) / "budget-ledger.json"

    def resume():
        return wb.public_entry("vdd", tmp_path, argv, budget_scope=origin, require_ledger=True)

    with pytest.raises(ValueError, match="published V4 budget ledger"):
        resume()
    assert not marker.exists() and not ledger.exists()
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text('{"spent": {}}', encoding="utf-8")
    with pytest.raises(ValueError, match="published V4 budget ledger"):
        resume()
    assert not marker.exists()
    ledger.write_text(json.dumps({"spent": {"prior": 1.5}}), encoding="utf-8")
    assert resume() == 0 and marker.exists()
    spent = json.loads(ledger.read_text(encoding="utf-8"))["spent"]
    assert spent["prior"] == 1.5 and len(spent) == 2


def test_wait_for_ledger_honors_cancel_and_is_per_directory(tmp_path):
    cancelled = threading.Event()
    cancelled.set()
    with wb._ledger_lease(tmp_path, None) as held:
        assert held
        assert wb.supervise(["must-not-start"], cwd=tmp_path, directory=tmp_path, cancel=cancelled) == 130
        assert wb.supervise([sys.executable, "-c", "pass"], cwd=tmp_path, directory=tmp_path/"other") == 0


class ClockTests(unittest.TestCase):
    def start(self, b, at, call, key=None, parent="entry", container=False):
        b.apply(dict(event="start", at=at, call=call, key=key or call,
                     label=call, parent=parent, container=container))

    def end(self, b, at, call):
        b.apply(dict(event="end", at=at, call=call))

    def test_independent_units_exceed_round_budget_without_timeout(self):
        b = wb.Budget()
        self.start(b, 0, "entry", container=True)
        self.start(b, 0, "V3", container=True)
        for i in range(4):
            t = i * 550
            self.start(b, t, str(i))
            self.end(b, t + 550, str(i))
        self.assertIsNone(b.violation)
        self.assertEqual(sum(b.spent.values()), 2200)

    def test_unit_total_survives_real_output(self):
        b = wb.Budget()
        self.start(b, 0, "x")
        for t in (500, 1000, 1500):
            b.apply(dict(event="progress", at=t, call="x", digest=str(t)))
        self.assertEqual(b.tick(1800)["reason"], "unit-total")

    def test_idle_and_duplicate_output_do_not_extend_budget(self):
        b = wb.Budget()
        self.start(b, 0, "x")
        b.apply(dict(event="progress", at=1, call="x", digest="same"))
        b.apply(dict(event="progress", at=500, call="x", digest="same"))
        self.assertEqual(b.tick(601)["reason"], "unit-idle")

    def test_retry_spends_same_allowance_and_cannot_renew(self):
        b = wb.Budget(total=10, idle=20)
        self.start(b, 0, "attempt1", "same")
        self.end(b, 6, "attempt1")
        self.start(b, 6, "attempt2", "same")
        self.assertEqual(b.tick(10)["reason"], "unit-total")
        resumed = wb.Budget(total=10, idle=20, spent=b.spent, now=20)
        self.start(resumed, 20, "attempt3", "same")
        self.assertEqual(resumed.violation["reason"], "unit-total")

    def test_parallel_v3_batches_are_independent(self):
        b = wb.Budget(total=10, idle=20)
        self.start(b, 0, "V3", container=True)
        self.start(b, 0, "a")
        self.start(b, 0, "b")
        self.end(b, 6, "a")
        self.end(b, 6, "b")
        self.assertIsNone(b.violation)
        self.assertEqual(b.spent["a"], 6)
        self.assertEqual(b.spent["b"], 6)
        self.assertEqual(b.spent.get("V3", 0), 0)

    def test_advisory_attempt_identity_does_not_renew_budget(self):
        a = {'input': {'obligations': ['O-1'], 'planning_source_observations': {'episode': 'create'}}}
        b = {'input': {'obligations': ['O-1'], 'planning_source_observations': {'episode': 'repair'}}}
        self.assertEqual(wb.worker_input('prompt\n\nINPUT:\n' + json.dumps(a), None),
                         wb.worker_input('prompt\n\nINPUT:\n' + json.dumps(b), None))
        b['input']['obligations'] = ['O-2']
        self.assertNotEqual(wb.worker_input('prompt\n\nINPUT:\n' + json.dumps(a), None),
                            wb.worker_input('prompt\n\nINPUT:\n' + json.dumps(b), None))
        a['validator_findings'] = ['first diagnostic']
        previous = wb.worker_input('prompt\n\nINPUT:\n' + json.dumps(a), None)
        a['validator_findings'] = ['next diagnostic']
        self.assertEqual(previous, wb.worker_input('prompt\n\nINPUT:\n' + json.dumps(a), None))


class ProcessTests(unittest.TestCase):
    def test_supervision_preserves_captured_standard_streams_and_exit_code(self):
        root = Path(tempfile.mkdtemp(prefix="owned-stdio-"))
        nonce = "owned-stdio-" + os.urandom(12).hex()
        known_input = nonce + "-input\n"
        worker = ("import json,os,sys,threading\n"
                  # The fixture cannot leak a blocked reader on any platform.
                  "timer=threading.Timer(4,lambda:os._exit(91));timer.daemon=True;timer.start()\n"
                  "received=sys.stdin.read()\n"
                  f"sys.stdout.write(json.dumps({{'nonce':{nonce!r},'received':received,'channel':'stdout'}},sort_keys=True)+'\\n');sys.stdout.flush()\n"
                  f"sys.stderr.write({(nonce+'-stderr'+chr(10))!r});sys.stderr.flush()\n"
                  "timer.cancel()\nraise SystemExit(7)\n")
        worker_path = root / "worker.py"
        worker_path.write_text(worker, encoding="utf-8", newline="\n")
        supervisor = (f"import sys;sys.path.insert(0,{str(SCRIPTS)!r});"
                      "from workflow_unit_budget import supervise;"
                      f"raise SystemExit(supervise([sys.executable,'-B',{str(worker_path)!r}],"
                      f"cwd={str(root)!r},directory={str(root/'budget')!r},total=5,idle=5))")
        supervisor_path = root / "supervisor.py"
        supervisor_path.write_text(supervisor, encoding="utf-8", newline="\n")
        guard, process = None, None
        try:
            if os.name == "nt":
                from scripts.sc.skill_replay_windows_job import WindowsJob
                guard = WindowsJob()
                options = {"creationflags": subprocess.CREATE_NO_WINDOW | 0x4}
            else:
                options = {"start_new_session": True}
            process = subprocess.Popen([sys.executable, "-B", str(supervisor_path)], cwd=root,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       **options)
            if guard is not None:
                guard.assign_and_resume(process)
            stdout, stderr = process.communicate(input=known_input.encode("utf-8"), timeout=8)
            (root / "captured-stdout.bin").write_bytes(stdout)
            (root / "captured-stderr.bin").write_bytes(stderr)
            (root / "capture-result.json").write_text(json.dumps({"authorizes": [], "nonce": nonce,
                "known_input": known_input, "exit_code": process.returncode}, sort_keys=True) + "\n", encoding="utf-8")
            self.assertEqual(7, process.returncode, stderr.decode("utf-8", errors="replace"))
            self.assertEqual({"nonce": nonce, "received": known_input, "channel": "stdout"},
                             json.loads(stdout.decode("utf-8")))
            self.assertEqual(nonce + "-stderr\n", stderr.decode("utf-8").replace("\r\n", "\n"))
            reports = [path for path in (root / "budget").glob("*.json") if path.name != "budget-ledger.json"]
            self.assertEqual(1, len(reports))
            report = json.loads(reports[0].read_text(encoding="utf-8"))
            self.assertEqual(7, report["exit_code"])
            self.assertIsNone(report["reason"])
            self.assertEqual([], report["authorizes"])
        finally:
            try:
                if guard is not None:
                    # All transport assertions precede this failure guard.
                    guard.terminate()
                elif process is not None and process.poll() is None:
                    wb.terminate_tree(process)
            finally:
                try:
                    if process is not None:
                        if process.poll() is None:
                            process.kill()
                        stdout, stderr = process.communicate(timeout=3)
                        if not (root / "captured-stdout.bin").exists():
                            (root / "captured-stdout.bin").write_bytes(stdout)
                            (root / "captured-stderr.bin").write_bytes(stderr)
                finally:
                    if guard is not None:
                        guard.close()

    def test_silent_process_timeout_retains_diagnostic_and_cleans_child(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            code = wb.supervise([sys.executable, "-c", "import time;time.sleep(10)"],
                                cwd=root, directory=root/"budget", total=2, idle=.1)
            self.assertEqual(code, 124)
            report = next(p for p in (root/"budget").glob("*.json") if p.name != "budget-ledger.json")
            self.assertEqual(json.loads(report.read_text())["reason"]["reason"], "unit-idle")

    def test_cancel_terminates_owned_descendant(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            pidfile = root / "pid"
            source = ("import subprocess,sys,time;from pathlib import Path;"
                      "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'],start_new_session=True);"
                      f"Path({str(pidfile)!r}).write_text(str(p.pid));time.sleep(20)")
            cancel = threading.Event()
            timer = threading.Timer(.3, cancel.set)
            timer.start()
            try:
                code = wb.supervise([sys.executable, "-c", source], cwd=root,
                                    directory=root/"budget", total=2, idle=1, cancel=cancel)
            finally:
                timer.cancel()
            self.assertEqual(code, 130)
            if os.name != "nt" and pidfile.exists():
                status = Path('/proc') / pidfile.read_text() / 'stat'
                self.assertTrue(not status.exists() or status.read_text().split()[2] == 'Z')

    def test_recommendation_has_no_supervision_writes(self):
        with patch.object(wb, 'supervise', side_effect=AssertionError('must not launch')):
            self.assertIsNone(wb.public_entry('vdd', SCRIPTS.parent,
                              ['scripts/vdd/compile_plan.py', '--recommendation-only']))

    def test_windows_cleanup_targets_owned_tree_before_parent_reap(self):
        with patch.object(wb.os, 'name', 'nt'), patch.object(wb.subprocess, 'run') as run:
            wb.terminate_tree(12345)
        self.assertEqual(run.call_args.args[0], ['taskkill', '/PID', '12345', '/T', '/F'])
        self.assertLessEqual(run.call_args.kwargs['timeout'], 10)

    def test_sigterm_stops_supervisor_and_owned_process(self):
        if os.name == "nt":
            # Windows SIGTERM terminates directly. Exercise the existing
            # headless cancellation API instead of claiming signal support.
            self._headless_cancel_stops_supervisor_and_owned_processes()
            return
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            pidfile = root / 'pid'
            worker = f"from pathlib import Path;import os,time;Path({str(pidfile)!r}).write_text(str(os.getpid()));time.sleep(20)"
            code = (f"import sys;sys.path.insert(0,{str(SCRIPTS)!r});from workflow_unit_budget import supervise;"
                    f"raise SystemExit(supervise([sys.executable,'-c',{worker!r}],cwd={str(root)!r},directory={str(root/'budget')!r}))")
            process = subprocess.Popen([sys.executable, '-c', code])
            try:
                deadline = time.monotonic() + 3
                while not pidfile.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(pidfile.exists())
                process.send_signal(signal.SIGTERM)
                self.assertEqual(process.wait(timeout=3), 130)
                status = Path('/proc') / pidfile.read_text() / 'stat'
                self.assertTrue(not status.exists() or status.read_text().split()[2] == 'Z')
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()

    def _headless_cancel_stops_supervisor_and_owned_processes(self):
        import ctypes
        from scripts.sc.skill_replay_windows_job import WindowsJob

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        api.OpenProcess.restype = ctypes.c_void_p
        api.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        api.WaitForSingleObject.restype = ctypes.c_uint32
        api.IsProcessInJob.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        api.IsProcessInJob.restype = ctypes.c_int
        api.CloseHandle.argtypes = [ctypes.c_void_p]
        api.CloseHandle.restype = ctypes.c_int

        # Retain this fixture's actual startup/cleanup evidence on failure.
        root = Path(tempfile.mkdtemp(prefix="owned-cancel-"))
        with (root / "supervisor-stdout.txt").open("wb") as out, \
             (root / "supervisor-stderr.txt").open("wb") as err:
            ready, descendant_ready = root / "owned.json", root / "descendant-ready"
            descendant = ("import os,time;from pathlib import Path;"
                          f"path=Path({str(descendant_ready)!r});"
                          "temporary=path.with_suffix('.tmp');temporary.write_text(str(os.getpid()));"
                          "temporary.replace(path);time.sleep(30)")
            # ADR-0041: this stdlib-only leaf must expose the actual launch PID.
            leaf_python = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
            self.assertEqual(Path(sys.base_prefix).resolve(), leaf_python.parent)
            self.assertTrue(leaf_python.is_file())
            worker = ("import json,os,subprocess,sys,time;from pathlib import Path;"
                      f"Path({str(root/'worker-started')!r}).write_text(str(os.getpid()));"
                      f"child=subprocess.Popen([{str(leaf_python)!r},'-I','-S','-c',{descendant!r}],"
                      "creationflags=subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW);"
                      f"path=Path({str(ready)!r});temporary=path.with_suffix('.tmp');"
                      "temporary.write_text(json.dumps({'worker':os.getpid(),'descendant':child.pid}));"
                      "temporary.replace(path);time.sleep(30)")
            code = ("import os,sys,threading;from pathlib import Path;"
                    f"Path({str(root/'supervisor-started')!r}).write_text(str(os.getpid()));"
                    f"sys.path.insert(0,{str(SCRIPTS)!r});from workflow_unit_budget import supervise;"
                    f"Path({str(root/'supervisor-imported')!r}).write_text(str(os.getpid()));"
                    "cancel=threading.Event()\n"
                    "def request_cancel():\n"
                    # Match the parent's post-readiness cancel handshake.
                    "    import time\n"
                    f"    while not (Path({str(ready)!r}).exists() and Path({str(descendant_ready)!r}).exists()):\n"
                    "        time.sleep(.01)\n"
                    "    if sys.stdin.buffer.readline() == b'cancel\\n':\n"
                    "        cancel.set()\n"
                    "threading.Thread(target=request_cancel,daemon=True).start()\n"
                    f"raise SystemExit(supervise([sys.executable,'-c',{worker!r}],"
                    f"cwd={str(root)!r},directory={str(root/'budget')!r},"
                    "total=15,idle=15,cancel=cancel))")
            (root / "fixture-input.json").write_text(json.dumps({"authorizes": [], "sources": {
                "supervisor": code, "worker": worker, "descendant": descendant}}, sort_keys=True) + "\n", encoding="utf-8")
            process, handles = None, []
            guard = WindowsJob()
            try:
                # The dedicated job is a failure guard only. Product cleanup
                # must finish before this test terminates or closes the job.
                started = time.monotonic()
                process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE,
                                           stdout=out, stderr=err,
                                           creationflags=subprocess.CREATE_NO_WINDOW | 0x4)
                guard.assign_and_resume(process)
                deadline = time.monotonic() + 5
                while not (ready.exists() and descendant_ready.exists()) and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(.01)
                worker_ready_at_stop, descendant_ready_at_stop = ready.exists(), descendant_ready.exists()
                observation = {"schema": "workflow.cancel-fixture-startup.v1", "authorizes": [],
                               "supervisor_pid": process.pid, "supervisor_exit_code": process.poll(),
                               "elapsed_seconds": time.monotonic() - started,
                               "startup_limit_seconds": 5,
                               "worker_ready_at_stop": worker_ready_at_stop,
                               "descendant_ready_at_stop": descendant_ready_at_stop,
                               "milestones": {name: {"exists": (root / name).exists(),
                                                     "mtime_ns": (root / name).stat().st_mtime_ns if (root / name).exists() else None}
                                              for name in ("supervisor-started", "supervisor-imported", "worker-started", "owned.json", "descendant-ready")}}
                (root / "startup-observation.json").write_text(json.dumps(observation, sort_keys=True) + "\n", encoding="utf-8")
                self.assertTrue(descendant_ready_at_stop, f"the actual owned descendant must start; retained diagnostics: {root}")
                self.assertTrue(worker_ready_at_stop, "the actual owned worker must identify its tree")
                owned = json.loads(ready.read_text())
                self.assertEqual(owned["descendant"], int(descendant_ready.read_text()))
                self.assertEqual(2, len(set(owned.values())))
                for pid in owned.values():
                    # Read-only handles retain these exact live identities;
                    # neither exit checks nor failure cleanup reopen a PID.
                    handle = api.OpenProcess(0x100000 | 0x1000, False, pid)
                    if not handle:
                        raise ctypes.WinError(ctypes.get_last_error())
                    handles.append(handle)
                    belongs = ctypes.c_int()
                    if not api.IsProcessInJob(handle, guard.handle, ctypes.byref(belongs)):
                        raise ctypes.WinError(ctypes.get_last_error())
                    self.assertTrue(belongs.value, "the process must belong to this test's dedicated job")
                    self.assertEqual(0x102, api.WaitForSingleObject(handle, 0),
                                     "the owned process must be alive before cancellation")
                process.stdin.write(b"cancel\n")
                process.stdin.flush()
                self.assertEqual(130, process.wait(timeout=10))
                reports = [p for p in (root / "budget").glob("*.json") if p.name != "budget-ledger.json"]
                self.assertEqual(1, len(reports))
                report = json.loads(reports[0].read_text())
                self.assertEqual(130, report["exit_code"])
                self.assertEqual({"reason": "cancelled"}, report["reason"])
                self.assertEqual([], report["authorizes"])
                self.assertTrue((root / "budget" / "budget-ledger.json").is_file())
                for handle in handles:
                    self.assertEqual(0, api.WaitForSingleObject(handle, 3000),
                                     "product cancellation must stop the owned worker and descendant")
            finally:
                try:
                    # This can never supply the preceding success evidence.
                    guard.terminate()
                finally:
                    try:
                        if process is not None:
                            if process.poll() is None:
                                # A failed assignment leaves only the exact
                                # suspended Popen process outside this job.
                                process.kill()
                            process.wait(timeout=5)
                            process.stdin.close()
                    finally:
                        try:
                            close_error = None
                            for handle in handles:
                                if not api.CloseHandle(handle):
                                    close_error = close_error or ctypes.get_last_error()
                            if close_error is not None:
                                raise ctypes.WinError(close_error)
                        finally:
                            guard.close()

    def _run_ready_subunits(self, units=3, duration=.08, launch_delay=0):
        # ADR-0041: actual child, actual events and unchanged production clock.
        # Warm imports before testing unit independence. A separate case below
        # verifies that entry/handoff time is still charged by the supervisor.
        root = Path(tempfile.mkdtemp(prefix="owned-ready-units-"))
        leaf = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
        if os.name == "nt":
            self.assertEqual(Path(sys.base_prefix).resolve(), leaf.parent)
        self.assertTrue(leaf.is_file())
        ready = root / 'ready'
        env = dict(os.environ, JIMUYUN_TEST_READY_PATH=str(ready))
        for key in (wb.EVENT_ENV, wb.TOTAL_ENV, wb.IDLE_ENV):
            env.pop(key, None)
        source = ("import os,json,sys,time;from pathlib import Path;"
                  f"sys.path.insert(0,{str(SCRIPTS)!r});from workflow_unit_budget import unit;"
                  "p=Path(os.environ['JIMUYUN_TEST_READY_PATH']);q=p.with_suffix('.tmp');"
                  "q.write_text('ready');q.replace(p);"
                  "os.environ.update(json.loads(sys.stdin.buffer.readline()))\n"
                  f"for i in range({units}):\n with unit(i,str(i)):time.sleep({duration!r})\n")
        argv = [str(leaf), '-I', '-S', '-B', '-c', source]
        calls = []
        with (root/'stdout.log').open('wb') as out, (root/'stderr.log').open('wb') as err:
            worker = subprocess.Popen(argv, cwd=root, env=env, stdin=subprocess.PIPE,
                stdout=out, stderr=err, start_new_session=os.name != 'nt',
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and worker.poll() is None and time.monotonic() < deadline:
                    time.sleep(.005)
                self.assertTrue(ready.exists(), f"fixture did not become ready; retained: {root}")
                def release(command, **kwargs):
                    self.assertEqual(argv, command)
                    self.assertEqual(root, kwargs['cwd'])
                    self.assertFalse(kwargs['shell'])
                    calls.append(True)
                    time.sleep(launch_delay)
                    payload = {key: kwargs['env'][key] for key in
                        (wb.EVENT_ENV, wb.TOTAL_ENV, wb.IDLE_ENV)}
                    worker.stdin.write((json.dumps(payload) + '\n').encode())
                    worker.stdin.flush()
                    return worker
                class PopenView:
                    def __getattr__(self, name):
                        return getattr(subprocess, name)
                    Popen = staticmethod(release)
                # Only hand off this real, ready Popen. Other operations,
                # including actual timeout cleanup, use the original module.
                with patch.object(wb, 'subprocess', PopenView()):
                    code = wb.supervise(argv, cwd=root, directory=root/'budget',
                                        total=.15, idle=.12, env=env)
                self.assertEqual([True], calls)
            finally:
                if worker.poll() is None:
                    worker.kill()  # This exact owned Popen handle only.
                worker.wait(timeout=5)
                worker.stdin.close()
        reports = [p for p in (root/'budget').glob('*.json') if p.name != 'budget-ledger.json']
        self.assertEqual(1, len(reports))
        report = json.loads(reports[0].read_text())
        files = list((root/'budget').glob('*.events.jsonl'))
        self.assertEqual(1, len(files))
        events = [json.loads(line) for line in files[0].read_text().splitlines()]
        return root, code, report, events

    def test_real_subunit_events_prevent_round_deadline(self):
        root, code, report, events = self._run_ready_subunits()
        self.assertEqual(code, 0, f"retained native diagnostics: {root}")
        self.assertIsNone(report['reason'])
        self.assertGreater(report['elapsed_seconds'], .15)
        self.assertEqual(['start', 'end'] * 3, [row['event'] for row in events])
        self.assertEqual(3, len({row['key'] for row in events if row['event'] == 'start'}))
        self.assertEqual(3, len({row['call'] for row in events if row['event'] == 'end'}))

    def test_ready_fixture_still_charges_entry_handoff_delay(self):
        root, code, report, _ = self._run_ready_subunits(launch_delay=.2)
        self.assertEqual(124, code, f"retained native diagnostics: {root}")
        self.assertEqual('entry overhead', report['reason']['label'])
        self.assertEqual(.15, report['unit_seconds'])
        self.assertEqual(.12, report['idle_seconds'])

    def test_ready_fixture_still_terminates_overlong_real_unit(self):
        root, code, report, _ = self._run_ready_subunits(units=1, duration=.3)
        self.assertEqual(124, code, f"retained native diagnostics: {root}")
        self.assertEqual('0', report['reason']['label'])
        self.assertIn(report['reason']['reason'], {'unit-idle', 'unit-total'})


if __name__ == '__main__':
    unittest.main()
