"""Owned Windows process lifetime via nested Job Objects (Accepted ADR-0058).

The child starts suspended and joins its non-inheritable, kill-on-close job
before any candidate code can create descendants. No breakaway is permitted.
Only the owned PID's initial thread is resumed. A dead leader does not remove
its descendants from the job, unlike PID-based taskkill traversal.
"""
from __future__ import annotations

import ctypes
import time


# Explicit Win32 widths also make layout checks meaningful on other platforms.
DWORD, LONG, HANDLE = ctypes.c_uint32, ctypes.c_int32, ctypes.c_void_p
SIZE_T, ULONGLONG = ctypes.c_size_t, ctypes.c_uint64


class BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", DWORD),
                ("MinimumWorkingSetSize", SIZE_T), ("MaximumWorkingSetSize", SIZE_T),
                ("ActiveProcessLimit", DWORD), ("Affinity", SIZE_T),
                ("PriorityClass", DWORD), ("SchedulingClass", DWORD)]


class IoCounters(ctypes.Structure):
    _fields_ = [(name, ULONGLONG) for name in
                ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                 "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", SIZE_T), ("JobMemoryLimit", SIZE_T),
                ("PeakProcessMemoryUsed", SIZE_T), ("PeakJobMemoryUsed", SIZE_T)]


class Accounting(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int64) for name in
                ("TotalUserTime", "TotalKernelTime", "ThisPeriodTotalUserTime", "ThisPeriodTotalKernelTime")]
    _fields_ += [(name, DWORD) for name in
                 ("TotalPageFaultCount", "TotalProcesses", "ActiveProcesses", "TotalTerminatedProcesses")]


class CompletionPortBinding(ctypes.Structure):
    _fields_ = [("CompletionKey", HANDLE), ("CompletionPort", HANDLE)]


class ThreadEntry(ctypes.Structure):
    _fields_ = [("dwSize", DWORD), ("cntUsage", DWORD), ("th32ThreadID", DWORD),
                ("th32OwnerProcessID", DWORD), ("tpBasePri", LONG),
                ("tpDeltaPri", LONG), ("dwFlags", DWORD)]


def kernel_api():
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateJobObjectW": ([HANDLE, ctypes.c_wchar_p], HANDLE),
        "SetInformationJobObject": ([HANDLE, ctypes.c_int, HANDLE, DWORD], ctypes.c_int),
        "AssignProcessToJobObject": ([HANDLE, HANDLE], ctypes.c_int),
        "QueryInformationJobObject": ([HANDLE, ctypes.c_int, HANDLE, DWORD, HANDLE], ctypes.c_int),
        "TerminateJobObject": ([HANDLE, ctypes.c_uint], ctypes.c_int),
        "CreateToolhelp32Snapshot": ([DWORD, DWORD], HANDLE),
        "Thread32First": ([HANDLE, ctypes.POINTER(ThreadEntry)], ctypes.c_int),
        "Thread32Next": ([HANDLE, ctypes.POINTER(ThreadEntry)], ctypes.c_int),
        "OpenThread": ([DWORD, ctypes.c_int, DWORD], HANDLE),
        "ResumeThread": ([HANDLE], DWORD),
        "CreateIoCompletionPort": ([HANDLE, HANDLE, SIZE_T, DWORD], HANDLE),
        "GetQueuedCompletionStatus": ([HANDLE, ctypes.POINTER(DWORD), ctypes.POINTER(SIZE_T), ctypes.POINTER(HANDLE), DWORD], ctypes.c_int),
        "OpenProcess": ([DWORD, ctypes.c_int, DWORD], HANDLE),
        "IsProcessInJob": ([HANDLE, HANDLE, ctypes.POINTER(ctypes.c_int)], ctypes.c_int),
        "WaitForSingleObject": ([HANDLE, DWORD], DWORD),
        "CloseHandle": ([HANDLE], ctypes.c_int),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = arguments, result
    return api


class WindowsJob:
    def __init__(self, api=None):
        self.api = api if api is not None else kernel_api()
        self._port = None
        self._root_process = None
        self._members = {}
        self._retired = set()
        self._drained = False
        self._stop_deadline = None
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    def assign_and_resume(self, process):
        if self._root_process is not None or self._stop_deadline is not None:
            raise OSError("owned job already has its exact root process")
        # Popen retains the exact CreateProcess handle; reopening by a PID
        # would lose identity if another actor terminated this suspended child.
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        # The exact root is suspended. Attach before any descendant can run;
        # root notification presence is irrelevant because Popen pins it.
        self._root_process = process
        self._members[process.pid] = (int(process._handle), False)
        self._port = self.api.CreateIoCompletionPort(HANDLE(-1).value, None, 0, 1)
        if not self._port:
            raise ctypes.WinError(ctypes.get_last_error())
        binding = CompletionPortBinding(1, self._port)
        if not self.api.SetInformationJobObject(self.handle, 7, ctypes.byref(binding), ctypes.sizeof(binding)):
            raise ctypes.WinError(ctypes.get_last_error())
        snapshot = self.api.CreateToolhelp32Snapshot(0x4, 0)  # TH32CS_SNAPTHREAD only
        if snapshot == HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = ThreadEntry()
            entry.dwSize = ctypes.sizeof(entry)
            found = self.api.Thread32First(snapshot, ctypes.byref(entry))
            while found:
                if entry.th32OwnerProcessID == process.pid:
                    thread = self.api.OpenThread(0x2, False, entry.th32ThreadID)
                    if not thread:
                        raise ctypes.WinError(ctypes.get_last_error())
                    try:
                        if self.api.ResumeThread(thread) != 1:
                            raise OSError("owned child initial thread did not resume from its single suspension")
                    finally:
                        self.api.CloseHandle(thread)
                    return
                entry.dwSize = ctypes.sizeof(entry)
                found = self.api.Thread32Next(snapshot, ctypes.byref(entry))
            raise OSError("owned child initial thread was absent")
        finally:
            self.api.CloseHandle(snapshot)

    def observe(self, *, deadline=None):
        """Retain verified member identities; notifications alone prove nothing.

        Ordinary Job messages can be lost. terminate() therefore compares the
        covered identities with lifetime TotalProcesses before reporting stop.
        A bounded batch also prevents event floods from hiding caller deadlines.
        """
        if not self._port:
            return
        for _ in range(256):
            if deadline is not None and time.monotonic() >= deadline:
                raise OSError("owned job completion deadline expired")
            message, key, pid = DWORD(), SIZE_T(), HANDLE()
            if not self.api.GetQueuedCompletionStatus(self._port, ctypes.byref(message), ctypes.byref(key), ctypes.byref(pid), 0):
                error = ctypes.get_last_error()
                if error == 258:  # WAIT_TIMEOUT: no queued notification.
                    return
                raise ctypes.WinError(error)
            if key.value != 1:
                raise OSError("owned job received an unrelated completion key")
            if message.value != 6:  # JOB_OBJECT_MSG_NEW_PROCESS
                continue
            identifier = pid.value
            if not identifier:
                raise OSError("owned job received an invalid process identity")
            if identifier in self._members:
                # An open handle pins this identity, so it cannot be PID reuse.
                continue
            handle = self.api.OpenProcess(0x100000 | 0x1000, False, identifier)
            if not handle:
                error = ctypes.get_last_error()
                if error == 87:  # ERROR_INVALID_PARAMETER: no such process.
                    self._retired.add(identifier)
                    continue
                raise ctypes.WinError(error)
            member = ctypes.c_int()
            try:
                if not self.api.IsProcessInJob(handle, self.handle, ctypes.byref(member)):
                    raise ctypes.WinError(ctypes.get_last_error())
                if identifier in self._retired and not member.value:
                    # The old identity was destroyed. A foreign recycled PID
                    # cannot prove a new creation in this Job. Do not count it.
                    continue
                # A retained old identity cannot be reused. If this PID was
                # destroyed and now belongs to our Job, this is a proven new
                # creation; keep both the old retired count and its new handle.
                # A false membership result is not a termination witness.
                # It can represent a recycled PID or an exiting identity.
                # Retain only a read/synchronize handle and wait conservatively;
                # termination still targets solely our private Job, never PID.
                self._members[identifier] = (handle, True)
                handle = None
            finally:
                if handle is not None and not self.api.CloseHandle(handle):
                    raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self):
        if self._drained:
            return
        if self._stop_deadline is None:
            self._stop_deadline = time.monotonic() + 5
        deadline = self._stop_deadline
        self.observe(deadline=deadline)
        if not self.api.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())
        while True:
            self.observe(deadline=deadline)
            stopped = True
            for handle, _owned in self._members.values():
                result = self.api.WaitForSingleObject(handle, 0)
                if result == 0x102:
                    stopped = False
                elif result == 0xFFFFFFFF:
                    raise ctypes.WinError(ctypes.get_last_error())
                elif result != 0:
                    raise OSError("owned process termination wait returned an invalid status")
            # Query after the per-process waits: a newly created unobserved
            # descendant must increase the lifetime count before success.
            state = Accounting()
            if not self.api.QueryInformationJobObject(self.handle, 1, ctypes.byref(state), ctypes.sizeof(state), None):
                raise ctypes.WinError(ctypes.get_last_error())
            covered = len(self._members) + len(self._retired)
            if state.ActiveProcesses == 0 and state.TotalProcesses == covered and stopped:
                self._drained = True
                return
            if time.monotonic() >= deadline:
                raise OSError("owned job completion unconfirmed within cleanup budget: lifetime="
                              + str(state.TotalProcesses) + "; covered=" + str(covered)
                              + "; all_retained_signaled=" + str(stopped))
            time.sleep(0.01)

    def close(self):
        # Root's exact handle belongs to Popen, not this owner. Every acquired
        # member handle, private port and Job still closes on error paths.
        handles = [handle for handle, owned in self._members.values() if owned]
        self._members.clear()
        self._root_process = None
        if self._port:
            handles.append(self._port)
            self._port = None
        if self.handle:
            handles.append(self.handle)
            self.handle = None
        error = None
        for handle in handles:
            if not self.api.CloseHandle(handle):
                error = error if error is not None else ctypes.get_last_error()
        if error is not None:
            raise ctypes.WinError(error)
