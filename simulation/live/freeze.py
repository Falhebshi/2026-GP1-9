"""
Freezing a process and the processes it started, and letting them go on.

The live loop freezes its filler (simulation/live/backfill.py), with the
SUMO run the filler started, while it updates, so a live update has the
computer to itself; it lets the filler go on when the update is done. A
frozen process gets no processor time and does nothing until it is let
go, then continues exactly where it was.

- On Windows, every process of the tree is suspended with
  NtSuspendProcess and resumed with NtResumeProcess (ntdll), through
  ctypes: no package to install. The tree is found from the process
  snapshot (CreateToolhelp32Snapshot). A process counts as a child only
  if it started after its parent, because Windows keeps a dead parent's
  process ID in its children, and that ID can be reused.
- Elsewhere, the filler is started in a process group of its own
  (start_new_session), and the group is stopped with SIGSTOP and
  continued with SIGCONT.

freeze and thaw return False when they could not act (the process has
ended, access was refused); the loop then just goes on without freezing.
"""

import os
import signal
import sys


def freeze(pid: int) -> bool:
    """Freeze the process pid and every process it started."""

    try:
        if sys.platform == "win32":
            return _windows(pid, "NtSuspendProcess")
        os.killpg(pid, signal.SIGSTOP)
        return True
    except OSError:
        return False


def thaw(pid: int) -> bool:
    """Let the process pid and every process it started go on."""

    try:
        if sys.platform == "win32":
            return _windows(pid, "NtResumeProcess")
        os.killpg(pid, signal.SIGCONT)
        return True
    except OSError:
        return False


def new_group() -> dict:
    """Popen arguments that start a process the way freeze expects."""

    return {} if sys.platform == "win32" else {"start_new_session": True}


# ============================================================
# WINDOWS
# ============================================================

def _windows(pid: int, action: str) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    call = getattr(ntdll, action)
    call.restype = ctypes.c_long
    call.argtypes = (wintypes.HANDLE,)

    process_suspend_resume = 0x0800

    def act(target: int) -> bool:
        handle = kernel32.OpenProcess(process_suspend_resume, False, target)
        if not handle:
            return False
        try:
            return call(handle) >= 0  # NTSTATUS: negative means failure
        finally:
            kernel32.CloseHandle(handle)

    # The parent first when freezing, so it starts nothing new meanwhile; its
    # children are looked up after it is frozen.
    if action == "NtSuspendProcess":
        done = act(pid)
        if not done:
            return False
        for child in _windows_descendants(pid):
            act(child)
        return True
    for child in _windows_descendants(pid):
        act(child)
    return act(pid)


def _windows_descendants(pid: int) -> list[int]:
    """The processes pid started, and the ones they started, from a process snapshot."""

    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, wintypes.HANDLE(-1).value):
        return []
    children: dict[int, list[int]] = {}
    entry = ProcessEntry()
    entry.dwSize = ctypes.sizeof(ProcessEntry)
    try:
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            children.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)

    result, queue = [], [pid]
    while queue:
        parent = queue.pop()
        started = _windows_start_time(parent)
        for child in children.get(parent, []):
            if child == parent or child in result:
                continue
            child_started = _windows_start_time(child)
            # a "child" that started before its parent belongs to a reused process ID
            if started is None or child_started is None or child_started < started:
                continue
            result.append(child)
            queue.append(child)
    return result


def _windows_start_time(pid: int) -> int | None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)
