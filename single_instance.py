"""Prevent multiple copies of Random Reminder from running on Windows."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

_ERROR_ALREADY_EXISTS = 183
_MUTEX_NAME = r"Local\RandomReminder.Singleton"
_mutex_handle = None
_kernel32 = None


def acquire_single_instance() -> bool:
    """Return False when another copy already owns the named Windows mutex."""
    global _mutex_handle, _kernel32

    if os.name != "nt":
        return True

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    error_code = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error_code)

    if error_code == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False

    # Keep the handle alive for the full lifetime of the app. Windows releases
    # the mutex automatically if the process exits unexpectedly.
    _mutex_handle = handle
    _kernel32 = kernel32
    return True


def release_single_instance() -> None:
    """Release the mutex when the application shuts down normally."""
    global _mutex_handle, _kernel32
    if _mutex_handle is not None and _kernel32 is not None:
        _kernel32.CloseHandle(_mutex_handle)
    _mutex_handle = None
    _kernel32 = None
