"""Direct ctypes wrapper for ViGEmClient.dll (Virtual Xbox 360 Controller) + XInput probe."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, WINFUNCTYPE, c_short, c_ubyte, c_uint, c_ulong, c_ushort, c_void_p, wintypes
from enum import IntEnum, IntFlag
from pathlib import Path
from typing import Any

DLL_PATH = Path(__file__).resolve().parent / "bin" / "ViGEmClient.dll"


class XUSB_BUTTON(IntFlag):
    DPAD_UP = 0x0001
    DPAD_DOWN = 0x0002
    DPAD_LEFT = 0x0004
    DPAD_RIGHT = 0x0008
    START = 0x0010
    BACK = 0x0020
    LEFT_THUMB = 0x0040
    RIGHT_THUMB = 0x0080
    LEFT_SHOULDER = 0x0100
    RIGHT_SHOULDER = 0x0200
    GUIDE = 0x0400
    A = 0x1000
    B = 0x2000
    X = 0x4000
    Y = 0x8000


class VIGEM_ERROR(IntEnum):
    NONE = 0x20000000
    BUS_NOT_FOUND = 0xE0000001
    NO_FREE_SLOT = 0xE0000002
    INVALID_TARGET = 0xE0000003
    REMOVAL_FAILED = 0xE0000004
    ALREADY_CONNECTED = 0xE0000005
    TARGET_UNINITIALIZED = 0xE0000006
    TARGET_NOT_PLUGGED_IN = 0xE0000007
    BUS_VERSION_MISMATCH = 0xE0000008
    BUS_ACCESS_FAILED = 0xE0000009
    CALLBACK_ALREADY_REGISTERED = 0xE0000010
    CALLBACK_NOT_FOUND = 0xE0000011
    BUS_ALREADY_CONNECTED = 0xE0000012
    BUS_INVALID_HANDLE = 0xE0000013
    XUSB_USERINDEX_OUT_OF_RANGE = 0xE0000014
    INVALID_PARAMETER = 0xE0000015
    NOT_SUPPORTED = 0xE0000016


class XUSB_REPORT(ctypes.Structure):
    _fields_ = [
        ("wButtons", c_ushort),
        ("bLeftTrigger", c_ubyte),
        ("bRightTrigger", c_ubyte),
        ("sThumbLX", c_short),
        ("sThumbLY", c_short),
        ("sThumbRX", c_short),
        ("sThumbRY", c_short),
    ]


_CMPFUNC = WINFUNCTYPE(None, c_void_p, c_void_p, c_ubyte, c_ubyte, c_ubyte, c_void_p)


def _err_name(code: int) -> str:
    try:
        return VIGEM_ERROR(code).name
    except ValueError:
        return f"0x{code:08X}"


class VirtualXbox360Controller:
    """Manages a virtual wired Xbox 360 controller via ViGEmClient.dll."""

    def __init__(self, dll_path: Path = DLL_PATH) -> None:
        self.dll_path = Path(dll_path)
        self._dll: ctypes.CDLL | None = None
        self._busp: c_void_p | None = None
        self._targetp: c_void_p | None = None
        self._cb_ref: Any = None

        self.dll_loaded: bool = False
        self.bus_available: bool = False
        self.connected: bool = False
        self.status: str = "uninitialized"
        self.user_index: int | None = None
        self.led_number: int = 0
        self.large_motor: int = 0
        self.small_motor: int = 0
        self.last_error: str | None = None

        self.latest_report = {
            "buttons": 0,
            "lt": 0,
            "rt": 0,
            "lx": 0,
            "ly": 0,
            "rx": 0,
            "ry": 0,
        }

        self._load_dll()

    def _load_dll(self) -> None:
        if not self.dll_path.exists():
            self.last_error = f"ViGEmClient.dll bulunamadı: {self.dll_path}"
            self.status = "dll_missing"
            return
        try:
            dll = ctypes.CDLL(str(self.dll_path))
            dll.vigem_alloc.argtypes = ()
            dll.vigem_alloc.restype = c_void_p
            dll.vigem_free.argtypes = (c_void_p,)
            dll.vigem_free.restype = None
            dll.vigem_connect.argtypes = (c_void_p,)
            dll.vigem_connect.restype = c_uint
            dll.vigem_disconnect.argtypes = (c_void_p,)
            dll.vigem_disconnect.restype = None

            dll.vigem_target_x360_alloc.argtypes = ()
            dll.vigem_target_x360_alloc.restype = c_void_p
            dll.vigem_target_free.argtypes = (c_void_p,)
            dll.vigem_target_free.restype = None
            dll.vigem_target_add.argtypes = (c_void_p, c_void_p)
            dll.vigem_target_add.restype = c_uint
            dll.vigem_target_remove.argtypes = (c_void_p, c_void_p)
            dll.vigem_target_remove.restype = c_uint
            dll.vigem_target_is_attached.argtypes = (c_void_p,)
            dll.vigem_target_is_attached.restype = wintypes.BOOL
            dll.vigem_target_x360_update.argtypes = (c_void_p, c_void_p, XUSB_REPORT)
            dll.vigem_target_x360_update.restype = c_uint
            dll.vigem_target_x360_get_user_index.argtypes = (c_void_p, c_void_p, POINTER(c_ulong))
            dll.vigem_target_x360_get_user_index.restype = c_uint
            dll.vigem_target_x360_register_notification.argtypes = (
                c_void_p,
                c_void_p,
                _CMPFUNC,
                c_void_p,
            )
            dll.vigem_target_x360_register_notification.restype = c_uint
            dll.vigem_target_x360_unregister_notification.argtypes = (c_void_p,)
            dll.vigem_target_x360_unregister_notification.restype = None

            self._dll = dll
            self.dll_loaded = True
            self.status = "ready"
        except Exception as exc:
            self.dll_loaded = False
            self.last_error = f"ViGEmClient.dll yüklenemedi: {exc}"
            self.status = "dll_error"

    def connect(self) -> bool:
        """Attempt to connect to ViGEmBus and plug in a virtual Xbox 360 controller."""
        if self.connected:
            return True
        if not self.dll_loaded or self._dll is None:
            return False

        self.disconnect()
        dll = self._dll
        busp = dll.vigem_alloc()
        if not busp:
            self.status = "alloc_failed"
            self.last_error = "vigem_alloc başarısız oldu."
            return False

        err = dll.vigem_connect(busp)
        if err != VIGEM_ERROR.NONE:
            dll.vigem_free(busp)
            self.bus_available = False
            self.connected = False
            if err == VIGEM_ERROR.BUS_NOT_FOUND:
                self.status = "bus_missing"
                self.last_error = (
                    "ViGEmBus çekirdek sürücüsü kurulu değil. Önizleme modu aktif; "
                    "oyunların kontrolcüyü görmesi için 'ViGEmBus Sürücüsünü Kur' butonunu kullanın."
                )
            else:
                self.status = "bus_error"
                self.last_error = f"ViGEmBus bağlantı hatası: {_err_name(err)}"
            return False

        self.bus_available = True
        targetp = dll.vigem_target_x360_alloc()
        if not targetp:
            dll.vigem_disconnect(busp)
            dll.vigem_free(busp)
            self.status = "target_alloc_failed"
            self.last_error = "vigem_target_x360_alloc başarısız oldu."
            return False

        err = dll.vigem_target_add(busp, targetp)
        if err != VIGEM_ERROR.NONE or not dll.vigem_target_is_attached(targetp):
            dll.vigem_target_free(targetp)
            dll.vigem_disconnect(busp)
            dll.vigem_free(busp)
            self.status = "attach_failed"
            self.last_error = f"Sanal Xbox 360 kontrolcü eklenemedi: {_err_name(err)}"
            return False

        self._busp = busp
        self._targetp = targetp
        self.connected = True
        self.status = "connected"
        self.last_error = None

        uid = c_ulong(0)
        if dll.vigem_target_x360_get_user_index(busp, targetp, ctypes.byref(uid)) == VIGEM_ERROR.NONE:
            self.user_index = int(uid.value)
        else:
            self.user_index = 0

        def _on_notify(
            _client: c_void_p,
            _target: c_void_p,
            large_motor: int,
            small_motor: int,
            led_number: int,
            _user_data: c_void_p,
        ) -> None:
            self.large_motor = int(large_motor)
            self.small_motor = int(small_motor)
            self.led_number = int(led_number)

        self._cb_ref = _CMPFUNC(_on_notify)
        dll.vigem_target_x360_register_notification(busp, targetp, self._cb_ref, None)
        return True

    def update(
        self,
        buttons_mask: int,
        lt: int,
        rt: int,
        lx: int,
        ly: int,
        rx: int,
        ry: int,
    ) -> bool:
        self.latest_report = {
            "buttons": int(buttons_mask) & 0xFFFF,
            "lt": max(0, min(255, int(lt))),
            "rt": max(0, min(255, int(rt))),
            "lx": max(-32768, min(32767, int(lx))),
            "ly": max(-32768, min(32767, int(ly))),
            "rx": max(-32768, min(32767, int(rx))),
            "ry": max(-32768, min(32767, int(ry))),
        }
        if not self.connected or self._dll is None or not self._busp or not self._targetp:
            return False

        report = XUSB_REPORT(
            wButtons=self.latest_report["buttons"],
            bLeftTrigger=self.latest_report["lt"],
            bRightTrigger=self.latest_report["rt"],
            sThumbLX=self.latest_report["lx"],
            sThumbLY=self.latest_report["ly"],
            sThumbRX=self.latest_report["rx"],
            sThumbRY=self.latest_report["ry"],
        )
        err = self._dll.vigem_target_x360_update(self._busp, self._targetp, report)
        if err != VIGEM_ERROR.NONE:
            self.last_error = f"Rapor gönderim hatası: {_err_name(err)}"
            return False
        return True

    def reset_neutral(self) -> bool:
        return self.update(0, 0, 0, 0, 0, 0, 0)

    def disconnect(self) -> None:
        dll = self._dll
        if dll is not None:
            if self._targetp:
                if self._cb_ref is not None:
                    try:
                        dll.vigem_target_x360_unregister_notification(self._targetp)
                    except Exception:
                        pass
                    self._cb_ref = None
                if self._busp:
                    try:
                        dll.vigem_target_remove(self._busp, self._targetp)
                    except Exception:
                        pass
                try:
                    dll.vigem_target_free(self._targetp)
                except Exception:
                    pass
                self._targetp = None
            if self._busp:
                try:
                    dll.vigem_disconnect(self._busp)
                    dll.vigem_free(self._busp)
                except Exception:
                    pass
                self._busp = None

        self.connected = False
        self.user_index = None
        self.large_motor = 0
        self.small_motor = 0
        if self.dll_loaded and self.status == "connected":
            self.status = "disconnected"

    def get_status(self) -> dict[str, Any]:
        return {
            "dll_loaded": self.dll_loaded,
            "bus_available": self.bus_available,
            "connected": self.connected,
            "status": self.status,
            "user_index": self.user_index,
            "led_number": self.led_number,
            "large_motor": self.large_motor,
            "small_motor": self.small_motor,
            "error": self.last_error,
        }


class _XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", c_ushort),
        ("bLeftTrigger", c_ubyte),
        ("bRightTrigger", c_ubyte),
        ("sThumbLX", c_short),
        ("sThumbLY", c_short),
        ("sThumbRX", c_short),
        ("sThumbRY", c_short),
    ]


class _XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", _XINPUT_GAMEPAD)]


def get_xinput_connected_slots() -> list[int]:
    """Return active XInput player slots (0..3) visible to Windows games."""
    try:
        xi = ctypes.windll.xinput1_4
    except Exception:
        return []
    xi.XInputGetState.argtypes = (wintypes.DWORD, POINTER(_XINPUT_STATE))
    xi.XInputGetState.restype = wintypes.DWORD

    slots: list[int] = []
    state = _XINPUT_STATE()
    for idx in range(4):
        if xi.XInputGetState(idx, ctypes.byref(state)) == 0:
            slots.append(idx)
    return slots
