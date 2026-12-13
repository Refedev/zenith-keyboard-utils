"""Optional Win32 WH_KEYBOARD_LL mapped-key suppressor + F12 panic toggle."""

from __future__ import annotations

import ctypes
import threading
from ctypes import POINTER, WINFUNCTYPE, wintypes
from typing import Callable

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
VK_F12 = 0x7B

# Safety guard: never suppress emergency/system keys.
NEVER_SUPPRESS_VKS = {
    0x7B,  # F12 (panic toggle)
    0x1B,  # Esc
    0x5B,  # Left Win
    0x5C,  # Right Win
    0x2E,  # Delete
}

# Complete HID Keyboard Usage -> Windows Virtual-Key (VK) mapping for ZENITH PRO keys.
HID_TO_VK: dict[int, int] = {
    # Letters A..Z (HID 4..29 -> VK 0x41..0x5A)
    **{4 + i: 0x41 + i for i in range(26)},
    # Digits 1..9, 0 (HID 30..39)
    **{30 + i: 0x31 + i for i in range(9)},
    39: 0x30,
    40: 0x0D,  # Enter
    41: 0x1B,  # Esc
    42: 0x08,  # BackSpace
    43: 0x09,  # Tab
    44: 0x20,  # Space
    45: 0xBD,  # -
    46: 0xBB,  # =
    47: 0xDB,  # [
    48: 0xDD,  # ]
    49: 0xDC,  # \
    51: 0xBA,  # ;
    52: 0xDE,  # '
    53: 0xC0,  # `
    54: 0xBC,  # ,
    55: 0xBE,  # .
    56: 0xBF,  # /
    57: 0x14,  # Caps Lock
    # F1..F12 (HID 58..69 -> VK 0x70..0x7B)
    **{58 + i: 0x70 + i for i in range(12)},
    74: 0x24,  # Home
    75: 0x21,  # Page Up
    76: 0x2E,  # Delete
    77: 0x23,  # End
    78: 0x22,  # Page Down
    79: 0x27,  # Right
    80: 0x25,  # Left
    81: 0x28,  # Down
    82: 0x26,  # Up
    224: 0xA2,  # Left Ctrl
    225: 0xA0,  # Left Shift
    226: 0xA4,  # Left Alt
    227: 0x5B,  # Left Win
    228: 0xA3,  # Right Ctrl
    229: 0xA1,  # Right Shift
    230: 0xA5,  # Right Alt
}


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


_LRESULT = ctypes.c_ssize_t
_HOOKPROC = WINFUNCTYPE(_LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int,
    _HOOKPROC,
    wintypes.HINSTANCE,
    wintypes.DWORD,
]
_user32.SetWindowsHookExW.restype = wintypes.HHOOK
_user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
_user32.UnhookWindowsHookEx.restype = wintypes.BOOL
_user32.CallNextHookEx.argtypes = [
    wintypes.HHOOK,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
_user32.CallNextHookEx.restype = _LRESULT
_user32.GetMessageW.argtypes = [
    POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.GetMessageW.restype = wintypes.BOOL
_user32.TranslateMessage.argtypes = [POINTER(wintypes.MSG)]
_user32.TranslateMessage.restype = wintypes.BOOL
_user32.DispatchMessageW.argtypes = [POINTER(wintypes.MSG)]
_user32.DispatchMessageW.restype = _LRESULT
_user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
_user32.PostThreadMessageW.restype = wintypes.BOOL

_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE


class KeySuppressor:
    """Suppresses mapped physical keystrokes while active and watches F12 panic hotkey."""

    def __init__(self, on_panic_hotkey: Callable[[], None] | None = None) -> None:
        self._on_panic_hotkey = on_panic_hotkey
        self._lock = threading.Lock()
        self._enabled = False
        self._blocked_vks: set[int] = set()

        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._hook: wintypes.HHOOK | None = None
        self._hook_proc: _HOOKPROC | None = None

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)

    def set_blocked_hids(self, hid_codes: set[int]) -> None:
        vks: set[int] = set()
        for hid in hid_codes:
            vk = HID_TO_VK.get(int(hid))
            if vk is not None and vk not in NEVER_SUPPRESS_VKS:
                vks.add(vk)
        with self._lock:
            self._blocked_vks = vks

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="zenith-key-suppressor", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def stop(self) -> None:
        tid = self._thread_id
        if tid:
            _user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._thread_id = None

    def _run(self) -> None:
        self._thread_id = _kernel32.GetCurrentThreadId()

        def _proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0 and l_param:
                info = ctypes.cast(l_param, POINTER(_KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                is_injected = bool(info.flags & 0x10)  # LLKHF_INJECTED

                if not is_injected:
                    if vk == VK_F12 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if self._on_panic_hotkey is not None:
                            threading.Thread(
                                target=self._on_panic_hotkey, daemon=True
                            ).start()
                    elif w_param in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
                        with self._lock:
                            should_block = (
                                self._enabled
                                and vk not in NEVER_SUPPRESS_VKS
                                and vk in self._blocked_vks
                            )
                        if should_block:
                            return 1

            return _user32.CallNextHookEx(self._hook, n_code, w_param, l_param)

        self._hook_proc = _HOOKPROC(_proc)
        hmod = _kernel32.GetModuleHandleW(None)
        self._hook = _user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, hmod, 0)
        self._ready.set()

        if not self._hook:
            return

        msg = wintypes.MSG()
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook:
                _user32.UnhookWindowsHookEx(self._hook)
                self._hook = None
            self._hook_proc = None
