"""Windows transport/identity fault tests (Accepted ADR-0058)."""
from __future__ import annotations

import tempfile
import unittest
import copy
import ctypes
from pathlib import Path, PureWindowsPath
from unittest import mock

import test_skill_replay_review_regressions as support

replay = support.replay


class WindowsJobContractTests(unittest.TestCase):
    def test_win32_kernel_handle_signatures_preserve_pointer_width(self):
        from scripts.sc import skill_replay_windows_job as jobs
        api = mock.MagicMock()
        with mock.patch.object(ctypes, "WinDLL", return_value=api, create=True):
            self.assertIs(api, jobs.kernel_api())
        self.assertIs(ctypes.c_void_p, api.CreateJobObjectW.restype)
        self.assertIs(ctypes.c_void_p, api.CreateToolhelp32Snapshot.restype)
        self.assertIs(ctypes.c_void_p, api.OpenThread.restype)
        self.assertEqual([ctypes.c_void_p, ctypes.c_void_p], api.AssignProcessToJobObject.argtypes)
        self.assertEqual(28, ctypes.sizeof(jobs.ThreadEntry))
        self.assertEqual(48, ctypes.sizeof(jobs.Accounting))
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(144, ctypes.sizeof(jobs.ExtendedLimits))

    def test_failed_job_assignment_never_resumes_uncontained_code(self):
        from scripts.sc import skill_replay_windows_job as jobs
        api = mock.MagicMock()
        handle = 0x100000001
        api.CreateJobObjectW.return_value = handle
        api.SetInformationJobObject.return_value = 1
        api.AssignProcessToJobObject.return_value = 0
        with mock.patch.object(ctypes, "get_last_error", return_value=5, create=True), \
             mock.patch.object(ctypes, "WinError", side_effect=lambda code: OSError(code, "job denied"), create=True):
            job = jobs.WindowsJob(api)
            try:
                with self.assertRaisesRegex(OSError, "job denied"):
                    job.assign_and_resume(mock.Mock(pid=123, _handle=handle + 1))
            finally:
                job.close()
        api.OpenThread.assert_not_called()
        api.ResumeThread.assert_not_called()
        api.AssignProcessToJobObject.assert_called_once_with(handle, handle + 1)
        api.CloseHandle.assert_called_once_with(handle)


class WindowsBindingTests(unittest.TestCase):
    def setUp(self):
        self.fixture = support.NativeRuntimeTests(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def freeze(self):
        self.fixture.git("add", ".")
        self.fixture.git("commit", "-qm", "Freeze Windows binding fault input")
        commit = self.fixture.git("rev-parse", "HEAD").strip()
        self.fixture.pin_fixture_authority(commit)
        return commit

    def mixed_case_resources(self):
        for name in ("Z-policy.json", "a-policy.json", "SKILL.md"):
            self.fixture.write("validator/" + name, "{}\n")
        return self.freeze()

    def windows_order(self):
        return mock.patch.object(type(self.fixture.root), "__lt__", lambda left, right:
                                 PureWindowsPath(str(left)) < PureWindowsPath(str(right)))

    def test_windows_path_order_cannot_create_false_trust_membership_drift(self):
        self.mixed_case_resources()
        with self.windows_order():
            receipt = replay.validate_package("candidate", "capability.json")
        self.assertEqual("pass", receipt["status"])

    def test_package_and_dependency_identities_are_platform_order_independent(self):
        self.mixed_case_resources()
        root = self.fixture.root
        expected_manifest = replay.manifest(root / "candidate")
        expected_closure = replay.runtime.dependency_closure(root, ("candidate", "validator"))
        with self.windows_order():
            self.assertEqual(expected_manifest, replay.manifest(root / "candidate"))
            self.assertEqual(expected_closure, replay.runtime.dependency_closure(root, ("candidate", "validator")))

    def test_non_ascii_git_owner_names_are_not_misread_as_quoted_paths(self):
        self.fixture.write("validator/\u5b57\u6bb5-policy.json", "{}\n")
        self.freeze()
        self.assertEqual("pass", replay.validate_package("candidate", "capability.json")["status"])

    def test_case_only_owner_rename_still_requires_trust_approval(self):
        self.fixture.write("validator/CasePolicy.json", "{}\n")
        self.freeze()
        original = self.fixture.root / "validator/CasePolicy.json"
        intermediate = original.with_name("rename-in-progress.json")
        original.rename(intermediate)
        intermediate.rename(original.with_name("casepolicy.json"))
        with self.assertRaisesRegex(ValueError, "membership drift.*Trust Approval"):
            replay.validate_package("candidate", "capability.json")

    def test_materialization_reads_raw_git_bytes_without_eol_conversion(self):
        self.fixture.write(".gitattributes", "candidate/SKILL.md text eol=crlf\n")
        commit = self.freeze()
        expected = replay.runtime.git_bytes(self.fixture.root, commit, "candidate/SKILL.md")
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "prior"
            replay.runtime.materialize_git(self.fixture.root, commit, destination, ("candidate",))
            self.assertEqual(expected, (destination / "candidate/SKILL.md").read_bytes())

    def test_fresh_replay_reproduces_identity_when_clone_uses_windows_eol_default(self):
        # Exercise real EOL configuration even when reconstruction avoids clone.
        self.fixture.git("config", "core.autocrlf", "true")
        result, code = replay.replay_package("candidate", "capability.json", "fresh")
        self.assertEqual(0, code)
        current = result["current_wrapper_replay"]
        self.assertEqual(current["pinned_semantic_verdict"], current["fresh_semantic_verdict"])
        import shutil
        shutil.rmtree(Path(current["checkout_path"]).parent)

    def test_fresh_replay_uses_an_independent_tree_without_cloning_repository(self):
        original_git = replay.runtime.git
        calls = []
        git_directory = Path(original_git(self.fixture.root, "rev-parse", "--absolute-git-dir").decode().strip())
        index_before = (git_directory / "index").read_bytes()
        head_before = original_git(self.fixture.root, "rev-parse", "HEAD")
        original_capture = replay.runtime.capture_process
        fresh_timeouts = []

        def capture(command, root, timeout, **options):
            if "fresh-child" in command:
                fresh_timeouts.append(timeout)
            return original_capture(command, root, timeout, **options)

        def record_git(root, *arguments):
            calls.append(arguments)
            if arguments and arguments[0] == "clone":
                raise AssertionError("fresh replay must not clone the repository")
            return original_git(root, *arguments)

        with mock.patch.object(replay.runtime, "git", side_effect=record_git), \
             mock.patch.object(replay.runtime, "capture_process", side_effect=capture):
            result, code = replay.replay_package("candidate", "capability.json", "fresh")
        self.assertEqual(0, code)
        current = result["current_wrapper_replay"]
        checkout = Path(current["checkout_path"])
        self.assertTrue(current["fresh_checkout"])
        self.assertTrue((checkout / ".git").is_file())
        self.assertEqual(index_before, (git_directory / "index").read_bytes())
        self.assertEqual(head_before, original_git(self.fixture.root, "rev-parse", "HEAD"))
        self.assertEqual(current["pinned_coverage"], current["fresh_coverage"])
        self.assertEqual(current["pinned_semantic_verdict"], current["fresh_semantic_verdict"])
        self.assertFalse(any(arguments and arguments[0] == "clone" for arguments in calls))
        self.assertEqual([replay.runtime.REPLAY_TIMEOUT_SECONDS], fresh_timeouts,
                         "fresh-child execution keeps its own replay deadline")
        timing = current["fresh_orchestration_timing"]
        self.assertGreaterEqual(timing["budget_seconds"], replay.runtime.FRESH_REPLAY_ORCHESTRATION_SECONDS)
        self.assertEqual("pass", timing["status"])
        self.assertTrue({"reconstruct", "fresh-child", "semantic-compare"}.issubset(
            {row["stage"] for row in timing["stages"]}))
        overall = current["replay_orchestration_timing"]
        self.assertGreaterEqual(overall["budget_seconds"], replay.runtime.FRESH_REPLAY_ORCHESTRATION_SECONDS)
        self.assertTrue({"validate-package", "snapshot-and-binding", "fresh-replay"}.issubset(
            {row["stage"] for row in overall["stages"]}))
        import shutil
        shutil.rmtree(checkout.parent)

    def test_duplicate_raw_matrix_inputs_name_both_cases_before_execution(self):
        self.fixture.write("candidate/feature.py", "def result():\n    return 2\n")
        matrix = replay.runtime.prepare_matrix(self.fixture.root, "candidate", "capability.json",
                                               self.fixture.commit, "logs/duplicates/matrix.json")
        duplicate = copy.deepcopy(matrix)
        first, second = duplicate["cases"][:2]
        raw = (self.fixture.root / first["fixture"]["path"]).read_bytes()
        path = self.fixture.root / "logs/duplicates/copied-input.json"
        path.write_bytes(raw)
        second["fixture"] = {"path": path.relative_to(self.fixture.root).as_posix(),
                             "sha256": replay.runtime.sha(raw)}
        result, code = replay.runtime.replay_matrix(self.fixture.root, duplicate)
        self.assertNotEqual(0, code)
        reason = " ".join(result["invalid_reasons"])
        self.assertIn("duplicate", reason)
        self.assertIn(first["case_id"], reason)
        self.assertIn(second["case_id"], reason)
        self.assertTrue(all(not row["executed"] for row in result["case_results"]))




class LongReplayFilesystemTests(unittest.TestCase):
    def test_materialization_handles_long_destination_and_retains_git_identity_guards(self):
        fixture = support.NativeRuntimeTests(methodName="runTest")
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        raw = replay.runtime.git_bytes(fixture.root, fixture.commit, "candidate/SKILL.md")
        head = fixture.git("rev-parse", "HEAD")
        with replay.runtime._replay_temporary_directory(prefix="long-replay-") as directory:
            destination = directory
            while len(str(destination)) < 310:
                destination /= "bounded-component"
            if replay.runtime.os.name == "nt":
                destination = Path(str(destination)[4:])
            frozen = replay.runtime.materialize_git(fixture.root, fixture.commit, destination, ("candidate",))
            self.assertEqual(raw, (frozen / "candidate/SKILL.md").read_bytes())
            self.assertEqual(replay.runtime.sha(raw), next(row["sha256"] for row in
                replay.runtime.bindings(frozen, ("candidate",)) if row["path"] == "candidate/SKILL.md"))
            self.assertEqual(replay.runtime._replay_filesystem_path(destination), frozen)
            with self.assertRaises(FileExistsError):
                replay.runtime.materialize_git(fixture.root, fixture.commit, destination, ("candidate",))
            rejected = directory / "rejected"
            with self.assertRaisesRegex(ValueError, "normalized repository-relative identity"):
                replay.runtime.materialize_git(fixture.root, fixture.commit, rejected, ("../candidate",))
            self.assertFalse(rejected.exists())
            self.assertEqual(head, fixture.git("rev-parse", "HEAD"))
            self.assertEqual(raw, (frozen / "candidate/SKILL.md").read_bytes())

    def test_fresh_replay_consumes_exact_inputs_in_long_owned_checkout(self):
        fixture = support.NativeRuntimeTests(methodName="runTest")
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        actual_mkdtemp = tempfile.mkdtemp
        created = []

        def long_checkout(*args, **kwargs):
            directory = actual_mkdtemp(*args, **kwargs)
            if kwargs.get("prefix") != "jimuyun-fresh-checkout-":
                return directory
            base = replay.runtime._replay_filesystem_path(Path(directory))
            created.append(base)
            deep = base
            while len(str(deep)) < 210:
                deep /= "bounded-component"
            deep.mkdir(parents=True)
            return str(deep)[4:] if replay.runtime.os.name == "nt" else str(deep)

        try:
            with mock.patch.object(tempfile, "mkdtemp", side_effect=long_checkout):
                result, code = replay.replay_package("candidate", "capability.json", "fresh")
            self.assertEqual(0, code)
            current = result["current_wrapper_replay"]
            checkout = Path(current["checkout_path"])
            historical = checkout / "execution-plans/2026-08-01-refactor-acceptance-toolchain-compact-vdd/95-implementation-evolution-and-completion-report.md"
            self.assertGreater(len(str(historical)), 300)
            self.assertLess(len(str(checkout)), 259)
            self.assertTrue(historical.is_file())
            self.assertTrue((checkout / ".git").is_file())
            self.assertEqual(current["pinned_semantic_verdict"], current["fresh_semantic_verdict"])
            self.assertEqual(current["pinned_coverage"], current["fresh_coverage"])
            self.assertEqual(current["reconstructed_identity"], current["replay_identity"])
        finally:
            for base in created:
                replay.runtime.shutil.rmtree(base)

    def test_fresh_replay_refuses_unsupported_windows_process_directory_before_launch(self):
        fixture = support.NativeRuntimeTests(methodName="runTest")
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        actual_mkdtemp = tempfile.mkdtemp
        actual_execute = replay.runtime.execute_replay
        created, attempted = [], []

        def long_checkout(*args, **kwargs):
            directory = actual_mkdtemp(*args, **kwargs)
            if kwargs.get("prefix") != "jimuyun-fresh-checkout-":
                return directory
            base = replay.runtime._replay_filesystem_path(Path(directory))
            created.append(base)
            deep = base
            while len(str(deep)) < 310:
                deep /= "bounded-component"
            deep.mkdir(parents=True)
            return str(deep)[4:] if replay.runtime.os.name == "nt" else str(deep)

        def observe_execute(command, *args, **kwargs):
            if "fresh-child" in command:
                attempted.append(command)
            return actual_execute(command, *args, **kwargs)

        try:
            with mock.patch.object(tempfile, "mkdtemp", side_effect=long_checkout), \
                    mock.patch.object(replay.runtime, "execute_replay", side_effect=observe_execute):
                if replay.runtime.os.name == "nt":
                    with self.assertRaisesRegex(ValueError, "Windows process-directory limit"):
                        replay.replay_package("candidate", "capability.json", "fresh")
                    self.assertEqual([], attempted)
                else:
                    result, code = replay.replay_package("candidate", "capability.json", "fresh")
                    self.assertEqual(0, code)
                    self.assertTrue(result["current_wrapper_replay"]["fresh_process"])
                    self.assertEqual(1, len(attempted))
        finally:
            for base in created:
                replay.runtime.shutil.rmtree(base)

    def test_replay_temporary_directory_cleans_long_tree_after_failure(self):
        directory = None
        with self.assertRaisesRegex(RuntimeError, "owned test failure"):
            with replay.runtime._replay_temporary_directory(prefix="long-cleanup-") as directory:
                leaf = directory
                while len(str(leaf)) < 310:
                    leaf /= "bounded-component"
                leaf.mkdir(parents=True)
                target = leaf / "retained-identity.bin"
                target.write_bytes(b"exact owned fixture bytes")
                self.assertEqual(b"exact owned fixture bytes", target.read_bytes())
                raise RuntimeError("owned test failure")
        self.assertIsNotNone(directory)
        self.assertFalse(directory.exists())



class ConfirmedWindowsJobCompletionTests(unittest.TestCase):
    """ADR-0058: a zero count is not a process-handle completion witness."""

    class Api:
        def __init__(self):
            self.last_error = 0
            self.messages = [(6, 1, 200)]
            self.total = 2
            self.active = 0
            self.member = True
            self.open_error = 0
            self.waits = [0x102, 0]
            self.calls = []

        def CreateJobObjectW(self, *_): return 900
        def SetInformationJobObject(self, handle, kind, *_):
            self.calls.append(('set', kind)); return 1
        def AssignProcessToJobObject(self, *_): return 1
        def CreateIoCompletionPort(self, *_): return 901
        def CreateToolhelp32Snapshot(self, *_): return 902
        def Thread32First(self, handle, entry):
            entry._obj.th32OwnerProcessID = 100
            entry._obj.th32ThreadID = 300
            return 1
        def OpenThread(self, *_): return 903
        def ResumeThread(self, *_):
            self.calls.append(('resume',)); return 1
        def CloseHandle(self, handle):
            self.calls.append(('close', handle)); return 1
        def GetQueuedCompletionStatus(self, port, message, key, pid, timeout):
            if not self.messages:
                self.last_error = 258; return 0
            message._obj.value, key._obj.value, pid._obj.value = self.messages.pop(0)
            return 1
        def OpenProcess(self, access, inherit, pid):
            self.calls.append(('open', access, inherit, pid))
            if self.open_error:
                self.last_error = self.open_error; return None
            return 1200
        def IsProcessInJob(self, process, job, member):
            self.calls.append(('member', process, job))
            member._obj.value = self.member
            return 1
        def WaitForSingleObject(self, handle, timeout):
            value = self.waits.pop(0) if handle == 1200 and self.waits else 0
            self.calls.append(('wait', handle, value))
            return value
        def TerminateJobObject(self, handle, code):
            self.calls.append(('terminate-job', handle, code)); return 1
        def QueryInformationJobObject(self, handle, kind, state, *_):
            self.calls.append(('account',))
            state._obj.TotalProcesses = self.total
            state._obj.ActiveProcesses = self.active
            return 1

    def owner(self, api):
        from scripts.sc import skill_replay_windows_job as jobs
        owner = jobs.WindowsJob(api)
        self.addCleanup(owner.close)
        owner.assign_and_resume(mock.Mock(pid=100, _handle=1000))
        return jobs, owner

    def errors(self, jobs, api):
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(mock.patch.object(jobs.ctypes, 'get_last_error', side_effect=lambda: api.last_error, create=True))
        stack.enter_context(mock.patch.object(jobs.ctypes, 'WinError', side_effect=lambda code: OSError(code, 'kernel-error:' + str(code)), create=True))
        return stack

    def test_zero_accounting_waits_for_exact_retained_process_and_closes_owned_handles(self):
        api = self.Api(); jobs, owner = self.owner(api)
        with self.errors(jobs, api): owner.terminate()
        waits = [value for kind, *value in api.calls if kind == 'wait']
        self.assertIn([1200, 0x102], waits)
        self.assertIn([1200, 0], waits)
        self.assertTrue(owner._drained)
        owner.close()
        self.assertEqual(1, api.calls.count(('close', 1200)))
        self.assertEqual(1, api.calls.count(('close', 901)))
        self.assertEqual(1, api.calls.count(('close', 900)))
        self.assertNotIn(('close', 1000), api.calls)
        self.assertEqual([('terminate-job', 900, 1)], [x for x in api.calls if x[0] == 'terminate-job'])

    def test_missing_creation_notification_cannot_be_hidden_by_zero_active_count(self):
        api = self.Api(); api.messages = []; jobs, owner = self.owner(api)
        with self.errors(jobs, api), mock.patch.object(jobs.time, 'monotonic', side_effect=[0, 0, 0, 6]):
            with self.assertRaisesRegex(OSError, 'unconfirmed'):
                owner.terminate()
        self.assertFalse(owner._drained)

    def test_recycled_unrelated_pid_is_only_synchronized_never_terminated(self):
        api = self.Api(); api.member = False; jobs, owner = self.owner(api)
        with self.errors(jobs, api): owner.terminate()
        self.assertEqual(set(), owner._retired)
        self.assertIn(('wait', 1200, 0x102), api.calls)
        self.assertIn(('wait', 1200, 0), api.calls)
        self.assertIn(('open', 0x101000, False, 200), api.calls)
        self.assertEqual([('terminate-job', 900, 1)], [x for x in api.calls if x[0] == 'terminate-job'])
        self.assertTrue(owner._drained)
        owner.close()
        self.assertEqual(1, api.calls.count(('close', 1200)))

    def test_process_access_denial_is_not_reclassified_as_an_exited_identity(self):
        api = self.Api(); api.open_error = 5; jobs, owner = self.owner(api)
        with self.errors(jobs, api):
            with self.assertRaisesRegex(OSError, 'kernel-error:5'): owner.terminate()
        self.assertEqual(set(), owner._retired)
        self.assertFalse(owner._drained)

    def test_destroyed_notified_process_is_accounted_without_opening_an_unrelated_scope(self):
        api = self.Api(); api.open_error = 87; jobs, owner = self.owner(api)
        with self.errors(jobs, api): owner.terminate()
        self.assertEqual({200}, owner._retired)
        self.assertTrue(owner._drained)
        self.assertFalse(any(x[0] == 'wait' and x[1] == 1200 for x in api.calls))

    def test_duplicate_root_and_retained_identity_messages_do_not_fake_extra_coverage(self):
        api = self.Api(); api.messages = [(6, 1, 100), (6, 1, 100), (6, 1, 200), (6, 1, 200)]
        jobs, owner = self.owner(api)
        with self.errors(jobs, api): owner.terminate()
        self.assertEqual(1, sum(x[0] == 'open' for x in api.calls))
        self.assertEqual({100, 200}, set(owner._members))
        self.assertTrue(owner._drained)

    def test_repeated_retired_pid_cannot_compensate_for_a_missing_notification(self):
        api = self.Api(); api.open_error = 87; api.total = 3
        api.messages += [(6, 1, 200)]
        jobs, owner = self.owner(api)
        with self.errors(jobs, api), mock.patch.object(jobs.time, 'monotonic', side_effect=[0, 0, 0, 0, 0, 6]):
            with self.assertRaisesRegex(OSError, 'unconfirmed'): owner.terminate()
        self.assertEqual({200}, owner._retired)
        self.assertFalse(owner._drained)

    def test_nested_duplicate_for_destroyed_identity_keeps_one_covered_creation(self):
        api = self.Api(); api.open_error = 87; api.messages += [(6, 1, 200)]
        jobs, owner = self.owner(api)
        with self.errors(jobs, api): owner.terminate()
        self.assertEqual({200}, owner._retired)
        self.assertEqual({100}, set(owner._members))
        self.assertEqual(2, sum(x[0] == 'open' for x in api.calls))
        self.assertTrue(owner._drained)

    def test_proven_owned_pid_reuse_preserves_old_and_new_creation_counts(self):
        api = self.Api(); api.total = 3; jobs, owner = self.owner(api)
        owner._retired.add(200)
        with self.errors(jobs, api): owner.terminate()
        self.assertEqual({200}, owner._retired)
        self.assertEqual({100, 200}, set(owner._members))
        self.assertTrue(owner._drained)
        self.assertIn(('wait', 1200, 0x102), api.calls)
        self.assertIn(('wait', 1200, 0), api.calls)
        self.assertEqual([('terminate-job', 900, 1)], [x for x in api.calls if x[0] == 'terminate-job'])

    def test_foreign_recycled_pid_cannot_fill_missing_owned_creation(self):
        api = self.Api(); api.total = 3; api.member = False
        jobs, owner = self.owner(api); owner._retired.add(200)
        with self.errors(jobs, api), mock.patch.object(jobs.time, 'monotonic', side_effect=[0, 0, 0, 0, 6]):
            with self.assertRaisesRegex(OSError, 'unconfirmed'): owner.terminate()
        self.assertEqual({200}, owner._retired)
        self.assertEqual({100}, set(owner._members))
        self.assertEqual(1, api.calls.count(('close', 1200)))
        self.assertFalse(owner._drained)

    def test_failed_or_unknown_process_wait_never_confirms_completion(self):
        for status in (0xFFFFFFFF, 0x80):
            with self.subTest(status=status):
                api = self.Api(); api.waits = [status]; api.last_error = 6
                jobs, owner = self.owner(api)
                with self.errors(jobs, api):
                    with self.assertRaises(OSError): owner.terminate()
                self.assertFalse(owner._drained)

    def test_completion_port_is_attached_before_the_root_can_resume(self):
        api = self.Api(); _jobs, owner = self.owner(api)
        self.assertLess(api.calls.index(('set', 7)), api.calls.index(('resume',)))
        self.assertEqual(1000, owner._members[100][0])
        self.assertFalse(owner._members[100][1])

    def test_reentry_cannot_renew_a_failed_cleanup_deadline(self):
        api = self.Api(); api.messages = []; jobs, owner = self.owner(api)
        with self.errors(jobs, api), mock.patch.object(jobs.time, 'monotonic', side_effect=[0, 0, 0, 6, 6]):
            with self.assertRaisesRegex(OSError, 'unconfirmed'): owner.terminate()
            with self.assertRaisesRegex(OSError, 'deadline expired'): owner.terminate()
        self.assertEqual(5, owner._stop_deadline)
        self.assertEqual(1, len([x for x in api.calls if x[0] == 'terminate-job']))

    def test_an_owner_that_has_stopped_cannot_resume_a_new_root(self):
        api = self.Api(); api.messages = []; api.total = 1
        jobs, owner = self.owner(api)
        with self.errors(jobs, api): owner.terminate()
        with self.assertRaisesRegex(OSError, 'already has its exact root'):
            owner.assign_and_resume(mock.Mock(pid=201, _handle=1201))
        self.assertEqual(1, api.calls.count(('resume',)))


if __name__ == "__main__":
    unittest.main()
