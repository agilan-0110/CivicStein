"""Timing and peak process memory for ingestion reports (Spec 06, Requirement 4.7).

Standard library only (no psutil): `GetProcessMemoryInfo` through ctypes on
Windows, `resource.getrusage` elsewhere. Values are measurements of this
process, not of the machine; None means the platform did not report one.
"""

from __future__ import annotations

import sys
import time


def _windows_memory() -> tuple[float, float] | None:
    """(peak working set, current working set) in MB on Windows."""
    import ctypes
    from ctypes import wintypes

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):  # noqa: N801 - Win32 name
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    mb = 1024 * 1024
    return counters.PeakWorkingSetSize / mb, counters.WorkingSetSize / mb


def peak_rss_mb() -> float | None:
    """Peak resident memory of this process in MB, or None when unavailable."""
    try:
        if sys.platform == "win32":
            memory = _windows_memory()
            return round(memory[0], 1) if memory else None
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports kilobytes, macOS bytes.
        return round(peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024, 1)
    except Exception:  # noqa: BLE001 - metrics must never break ingestion
        return None


class Stopwatch:
    """Monotonic elapsed seconds."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    @property
    def seconds(self) -> float:
        return round(time.perf_counter() - self._start, 3)
