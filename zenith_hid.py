"""Zero-dependency Windows HID reader for the ZENITH PRO magnetic keyboard.

Reverse-engineered from ZENITH PRO Software Driver (ry5088_sg8948f_dm_8k_002):
- USB HID Feature interface: VID=0x3151, PID=0x502D, UsagePage=0xFFFF, Usage=0x0002
- 65-byte Feature reports (Report ID 0x00 + 64-byte payload)
- BIT7 checksum at payload byte 7 (report byte 8): (255 - sum(payload[0:7])) & 0xFF
- Non-invasive polling (preserves normal typing):
  - 0x8F: Firmware version (uint16LE at response[1:3])
  - 0xE5 0xFE 0x01 <page>: Calibrated press travel in 0.01 mm units (0..360 -> 0.00..3.60 mm)
  - 0xE5 0xFF 0x01 <page>: Raw Hall-effect ADC readings
"""

from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes
from typing import Any

VID = 0x3151
PID = 0x502D
USAGE_PAGE = 0xFFFF
USAGE = 0x0002
MAX_TRAVEL_MM = 3.6
TRAVEL_STEP_MM = 0.02

CMD_GET_REV = 0x8F
CMD_GET_MAGNETISM_BY_ARR = 0xE5
SUBCMD_TRAVEL = 0xFE
SUBCMD_HALL_RAW = 0xFF
PAGES = 3
SLOTS_PER_PAGE = 32
SLOT_COUNT = PAGES * SLOTS_PER_PAGE

MODEL_NAME = "ZENITH PRO"
INTERNAL_NAME = "ry5088_sg8948f_dm_8k_002"

_DISPLAY_LABELS = {
    "BackSpace": "Bksp",
    "Caps Lock": "Caps",
    "Page\nUp": "PgUp",
    "Page\nDown": "PgDn",
    "Delete": "Del",
    "r_Shift": "R-Shift",
    "(space)": "Space",
    "r_Alt": "R-Alt",
    "r_Ctrl": "R-Ctrl",
    "fn": "Fn",
}

_RAW_KEYS: list[dict[str, Any]] = [
    {"index": 0, "name": "Esc", "hid": 41, "knob": False, "x": 103, "y": 17, "w": 32, "h": 32},
    {"index": 6, "name": "F1", "hid": 58, "knob": False, "x": 156, "y": 17, "w": 32, "h": 32},
    {"index": 12, "name": "F2", "hid": 59, "knob": False, "x": 196, "y": 17, "w": 32, "h": 32},
    {"index": 18, "name": "F3", "hid": 60, "knob": False, "x": 237, "y": 17, "w": 32, "h": 32},
    {"index": 24, "name": "F4", "hid": 61, "knob": False, "x": 278, "y": 17, "w": 32, "h": 32},
    {"index": 30, "name": "F5", "hid": 62, "knob": False, "x": 329, "y": 17, "w": 32, "h": 32},
    {"index": 36, "name": "F6", "hid": 63, "knob": False, "x": 370, "y": 17, "w": 32, "h": 32},
    {"index": 42, "name": "F7", "hid": 64, "knob": False, "x": 411, "y": 17, "w": 32, "h": 32},
    {"index": 48, "name": "F8", "hid": 65, "knob": False, "x": 452, "y": 17, "w": 32, "h": 32},
    {"index": 54, "name": "F9", "hid": 66, "knob": False, "x": 503, "y": 17, "w": 32, "h": 32},
    {"index": 60, "name": "F10", "hid": 67, "knob": False, "x": 544, "y": 17, "w": 32, "h": 32},
    {"index": 66, "name": "F11", "hid": 68, "knob": False, "x": 585, "y": 17, "w": 32, "h": 32},
    {"index": 72, "name": "F12", "hid": 69, "knob": False, "x": 626, "y": 17, "w": 32, "h": 32},
    {"index": 78, "name": "Delete", "hid": 76, "knob": False, "x": 678, "y": 17, "w": 32, "h": 32},
    {"index": 91, "name": "U-", "hid": 50391552, "knob": True, "x": 727, "y": 10, "w": 13, "h": 47},
    {"index": 92, "name": "Mute", "hid": 50389504, "knob": True, "x": 747, "y": 10, "w": 13, "h": 47},
    {"index": 90, "name": "U+", "hid": 50391296, "knob": True, "x": 767, "y": 10, "w": 13, "h": 47},
    {"index": 1, "name": "`", "hid": 53, "knob": False, "x": 103, "y": 67, "w": 32, "h": 32},
    {"index": 7, "name": "1", "hid": 30, "knob": False, "x": 144, "y": 67, "w": 32, "h": 32},
    {"index": 13, "name": "2", "hid": 31, "knob": False, "x": 184, "y": 67, "w": 32, "h": 32},
    {"index": 19, "name": "3", "hid": 32, "knob": False, "x": 225, "y": 67, "w": 32, "h": 32},
    {"index": 25, "name": "4", "hid": 33, "knob": False, "x": 266, "y": 67, "w": 32, "h": 32},
    {"index": 31, "name": "5", "hid": 34, "knob": False, "x": 307, "y": 67, "w": 32, "h": 32},
    {"index": 37, "name": "6", "hid": 35, "knob": False, "x": 348, "y": 67, "w": 32, "h": 32},
    {"index": 43, "name": "7", "hid": 36, "knob": False, "x": 389, "y": 67, "w": 32, "h": 32},
    {"index": 49, "name": "8", "hid": 37, "knob": False, "x": 430, "y": 67, "w": 32, "h": 32},
    {"index": 55, "name": "9", "hid": 38, "knob": False, "x": 470, "y": 67, "w": 32, "h": 32},
    {"index": 61, "name": "0", "hid": 39, "knob": False, "x": 511, "y": 67, "w": 32, "h": 32},
    {"index": 67, "name": "-", "hid": 45, "knob": False, "x": 552, "y": 67, "w": 32, "h": 32},
    {"index": 73, "name": "=", "hid": 46, "knob": False, "x": 593, "y": 67, "w": 32, "h": 32},
    {"index": 79, "name": "BackSpace", "hid": 42, "knob": False, "x": 633, "y": 67, "w": 74, "h": 32},
    {"index": 85, "name": "Home", "hid": 74, "knob": False, "x": 736, "y": 67, "w": 32, "h": 32},
    {"index": 2, "name": "Tab", "hid": 43, "knob": False, "x": 103, "y": 108, "w": 53, "h": 32},
    {"index": 8, "name": "Q", "hid": 20, "knob": False, "x": 165, "y": 108, "w": 32, "h": 32},
    {"index": 14, "name": "W", "hid": 26, "knob": False, "x": 205, "y": 108, "w": 32, "h": 32},
    {"index": 20, "name": "E", "hid": 8, "knob": False, "x": 246, "y": 108, "w": 32, "h": 32},
    {"index": 26, "name": "R", "hid": 21, "knob": False, "x": 287, "y": 108, "w": 32, "h": 32},
    {"index": 32, "name": "T", "hid": 23, "knob": False, "x": 328, "y": 108, "w": 32, "h": 32},
    {"index": 38, "name": "Y", "hid": 28, "knob": False, "x": 368, "y": 108, "w": 32, "h": 32},
    {"index": 44, "name": "U", "hid": 24, "knob": False, "x": 409, "y": 108, "w": 32, "h": 32},
    {"index": 50, "name": "I", "hid": 12, "knob": False, "x": 450, "y": 108, "w": 32, "h": 32},
    {"index": 56, "name": "O", "hid": 18, "knob": False, "x": 491, "y": 108, "w": 32, "h": 32},
    {"index": 62, "name": "P", "hid": 19, "knob": False, "x": 532, "y": 108, "w": 32, "h": 32},
    {"index": 68, "name": "[", "hid": 47, "knob": False, "x": 572, "y": 108, "w": 32, "h": 32},
    {"index": 74, "name": "]", "hid": 48, "knob": False, "x": 613, "y": 108, "w": 32, "h": 32},
    {"index": 80, "name": "\\", "hid": 49, "knob": False, "x": 654, "y": 108, "w": 53, "h": 32},
    {"index": 86, "name": "Page\nUp", "hid": 75, "knob": False, "x": 736, "y": 108, "w": 32, "h": 32},
    {"index": 3, "name": "Caps Lock", "hid": 57, "knob": False, "x": 103, "y": 149, "w": 64, "h": 32},
    {"index": 9, "name": "A", "hid": 4, "knob": False, "x": 175, "y": 149, "w": 32, "h": 32},
    {"index": 15, "name": "S", "hid": 22, "knob": False, "x": 216, "y": 149, "w": 32, "h": 32},
    {"index": 21, "name": "D", "hid": 7, "knob": False, "x": 256, "y": 149, "w": 32, "h": 32},
    {"index": 27, "name": "F", "hid": 9, "knob": False, "x": 297, "y": 149, "w": 32, "h": 32},
    {"index": 33, "name": "G", "hid": 10, "knob": False, "x": 338, "y": 149, "w": 32, "h": 32},
    {"index": 39, "name": "H", "hid": 11, "knob": False, "x": 379, "y": 149, "w": 32, "h": 32},
    {"index": 45, "name": "J", "hid": 13, "knob": False, "x": 419, "y": 149, "w": 32, "h": 32},
    {"index": 51, "name": "K", "hid": 14, "knob": False, "x": 460, "y": 149, "w": 32, "h": 32},
    {"index": 57, "name": "L", "hid": 15, "knob": False, "x": 501, "y": 149, "w": 32, "h": 32},
    {"index": 63, "name": ";", "hid": 51, "knob": False, "x": 542, "y": 149, "w": 32, "h": 32},
    {"index": 69, "name": "'", "hid": 52, "knob": False, "x": 582, "y": 149, "w": 32, "h": 32},
    {"index": 81, "name": "Enter", "hid": 40, "knob": False, "x": 622, "y": 149, "w": 85, "h": 32},
    {"index": 87, "name": "Page\nDown", "hid": 78, "knob": False, "x": 736, "y": 149, "w": 32, "h": 32},
    {"index": 4, "name": "Shift", "hid": 225, "knob": False, "x": 103, "y": 189, "w": 84, "h": 32},
    {"index": 16, "name": "Z", "hid": 29, "knob": False, "x": 195, "y": 189, "w": 32, "h": 32},
    {"index": 22, "name": "X", "hid": 27, "knob": False, "x": 236, "y": 189, "w": 32, "h": 32},
    {"index": 28, "name": "C", "hid": 6, "knob": False, "x": 277, "y": 189, "w": 32, "h": 32},
    {"index": 34, "name": "V", "hid": 25, "knob": False, "x": 318, "y": 189, "w": 32, "h": 32},
    {"index": 40, "name": "B", "hid": 5, "knob": False, "x": 358, "y": 189, "w": 32, "h": 32},
    {"index": 46, "name": "N", "hid": 17, "knob": False, "x": 399, "y": 189, "w": 32, "h": 32},
    {"index": 52, "name": "M", "hid": 16, "knob": False, "x": 440, "y": 189, "w": 32, "h": 32},
    {"index": 58, "name": ",", "hid": 54, "knob": False, "x": 481, "y": 189, "w": 32, "h": 32},
    {"index": 64, "name": ".", "hid": 55, "knob": False, "x": 521, "y": 189, "w": 32, "h": 32},
    {"index": 70, "name": "/", "hid": 56, "knob": False, "x": 562, "y": 189, "w": 32, "h": 32},
    {"index": 76, "name": "r_Shift", "hid": 229, "knob": False, "x": 604, "y": 189, "w": 63, "h": 32},
    {"index": 82, "name": "↑", "hid": 82, "knob": False, "x": 685, "y": 199, "w": 32, "h": 32},
    {"index": 88, "name": "End", "hid": 77, "knob": False, "x": 735, "y": 189, "w": 32, "h": 32},
    {"index": 5, "name": "Ctrl", "hid": 224, "knob": False, "x": 103, "y": 230, "w": 43, "h": 32},
    {"index": 17, "name": "Win", "hid": 227, "knob": False, "x": 154, "y": 230, "w": 43, "h": 32},
    {"index": 23, "name": "Alt", "hid": 226, "knob": False, "x": 205, "y": 230, "w": 43, "h": 32},
    {"index": 41, "name": "(space)", "hid": 44, "knob": False, "x": 256, "y": 230, "w": 246, "h": 32},
    {"index": 59, "name": "r_Alt", "hid": 230, "knob": False, "x": 510, "y": 230, "w": 32, "h": 32},
    {"index": 65, "name": "fn", "hid": 167837696, "knob": False, "x": 550, "y": 230, "w": 32, "h": 32},
    {"index": 71, "name": "r_Ctrl", "hid": 228, "knob": False, "x": 590, "y": 230, "w": 32, "h": 32},
    {"index": 77, "name": "←", "hid": 80, "knob": False, "x": 645, "y": 239, "w": 32, "h": 32},
    {"index": 83, "name": "↓", "hid": 81, "knob": False, "x": 685, "y": 239, "w": 32, "h": 32},
    {"index": 89, "name": "→", "hid": 79, "knob": False, "x": 726, "y": 239, "w": 32, "h": 32},
]

ZENITH_PRO_KEYS: list[dict[str, Any]] = [
    {**k, "label": _DISPLAY_LABELS.get(k["name"], k["name"])} for k in _RAW_KEYS
]
MAGNETIC_KEYS: list[dict[str, Any]] = [k for k in ZENITH_PRO_KEYS if not k["knob"]]
KEY_BY_INDEX: dict[int, dict[str, Any]] = {k["index"]: k for k in ZENITH_PRO_KEYS}


# --- Win32 / HID ctypes bindings ---
_hid = ctypes.windll.hid
_setupapi = ctypes.windll.setupapi
_kernel32 = ctypes.windll.kernel32

_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_DIGCF_PRESENT = 0x00000002
_DIGCF_DEVICEINTERFACE = 0x00000010
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", _GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class _HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.ULONG),
        ("VendorID", wintypes.USHORT),
        ("ProductID", wintypes.USHORT),
        ("VersionNumber", wintypes.USHORT),
    ]


class _HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


_setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
_setupapi.SetupDiGetClassDevsW.argtypes = [
    ctypes.POINTER(_GUID),
    wintypes.LPCWSTR,
    wintypes.HWND,
    wintypes.DWORD,
]
_setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
_setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(_GUID),
    wintypes.DWORD,
    ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
]
_setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
_setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
_setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]

_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.GetLastError.restype = wintypes.DWORD
_kernel32.GetLastError.argtypes = []

_hid.HidD_GetHidGuid.restype = None
_hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_GUID)]
_hid.HidD_GetAttributes.restype = wintypes.BOOLEAN
_hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(_HIDD_ATTRIBUTES)]
_hid.HidD_GetPreparsedData.restype = wintypes.BOOLEAN
_hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
_hid.HidD_FreePreparsedData.restype = wintypes.BOOLEAN
_hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
_hid.HidP_GetCaps.restype = wintypes.LONG
_hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(_HIDP_CAPS)]
_hid.HidD_SetFeature.restype = wintypes.BOOLEAN
_hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
_hid.HidD_GetFeature.restype = wintypes.BOOLEAN
_hid.HidD_GetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]


def _is_invalid_handle(handle: Any) -> bool:
    return handle in (0, None, _INVALID_HANDLE_VALUE)


def find_zenith_pro_feature_device(
    vid: int = VID,
    pid: int = PID,
    usage_page: int = USAGE_PAGE,
    usage: int = USAGE,
) -> tuple[str, int] | None:
    """Locate the vendor-defined HID Feature interface for ZENITH PRO."""
    hid_guid = _GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(hid_guid))

    hdev = _setupapi.SetupDiGetClassDevsW(
        ctypes.byref(hid_guid), None, None, _DIGCF_PRESENT | _DIGCF_DEVICEINTERFACE
    )
    if _is_invalid_handle(hdev):
        return None

    detail_cb_size = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
    try:
        idx = 0
        while True:
            did = _SP_DEVICE_INTERFACE_DATA()
            did.cbSize = ctypes.sizeof(did)
            if not _setupapi.SetupDiEnumDeviceInterfaces(
                hdev, None, ctypes.byref(hid_guid), idx, ctypes.byref(did)
            ):
                break
            idx += 1

            req = wintypes.DWORD(0)
            _setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), None, 0, ctypes.byref(req), None
            )
            if req.value < 6:
                continue

            buf = ctypes.create_string_buffer(req.value)
            ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] = detail_cb_size
            if not _setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), buf, req.value, None, None
            ):
                continue

            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            h = _kernel32.CreateFileW(
                path,
                0,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                None,
                _OPEN_EXISTING,
                0,
                None,
            )
            if _is_invalid_handle(h):
                continue

            try:
                attr = _HIDD_ATTRIBUTES()
                attr.Size = ctypes.sizeof(attr)
                if not _hid.HidD_GetAttributes(h, ctypes.byref(attr)):
                    continue
                if attr.VendorID != vid or attr.ProductID != pid:
                    continue

                pp = ctypes.c_void_p()
                caps = _HIDP_CAPS()
                if not _hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                    continue
                try:
                    _hid.HidP_GetCaps(pp, ctypes.byref(caps))
                finally:
                    _hid.HidD_FreePreparsedData(pp)

                if caps.UsagePage == usage_page and caps.Usage == usage:
                    return path, int(caps.FeatureReportByteLength)
            finally:
                _kernel32.CloseHandle(h)
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(hdev)

    return None


class ZenithProKeyboard:
    """Direct HID Feature report reader for ZENITH PRO magnetic key travel & Hall ADC."""

    def __init__(
        self,
        vid: int = VID,
        pid: int = PID,
        usage_page: int = USAGE_PAGE,
        usage: int = USAGE,
    ) -> None:
        self.vid = vid
        self.pid = pid
        self.usage_page = usage_page
        self.usage = usage
        self._handle: Any = None
        self.device_path: str | None = None
        self.feature_report_length: int = 65

    @property
    def is_open(self) -> bool:
        return not _is_invalid_handle(self._handle)

    def open(self) -> None:
        if self.is_open:
            return
        found = find_zenith_pro_feature_device(
            self.vid, self.pid, self.usage_page, self.usage
        )
        if found is None:
            raise FileNotFoundError(
                f"ZENITH PRO HID device not found (VID=0x{self.vid:04X}, "
                f"PID=0x{self.pid:04X}, UsagePage=0x{self.usage_page:04X}, "
                f"Usage=0x{self.usage:04X}). Ensure the keyboard is connected via USB."
            )

        path, flen = found
        h = _kernel32.CreateFileW(
            path,
            _GENERIC_READ | _GENERIC_WRITE,
            _FILE_SHARE_READ | _FILE_SHARE_WRITE,
            None,
            _OPEN_EXISTING,
            0,
            None,
        )
        if _is_invalid_handle(h):
            err = _kernel32.GetLastError()
            raise OSError(err, f"CreateFileW failed for {path} (Win32 error {err})")

        self._handle = h
        self.device_path = path
        self.feature_report_length = flen

    def close(self) -> None:
        if self.is_open:
            _kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> "ZenithProKeyboard":
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _feature_exchange(
        self, payload: bytes | bytearray | list[int], checksum_bit7: bool = True
    ) -> bytes:
        if not self.is_open:
            raise RuntimeError("Device handle is not open.")
        if len(payload) > self.feature_report_length - 1:
            raise ValueError("Payload exceeds HID feature report capacity.")

        pkt = bytearray(self.feature_report_length)
        pkt[0] = 0x00  # Report ID
        for i, b in enumerate(payload):
            pkt[1 + i] = b & 0xFF
        if checksum_bit7:
            pkt[8] = (255 - (sum(pkt[1:8]) & 0xFF)) & 0xFF

        cbuf = (ctypes.c_ubyte * self.feature_report_length)(*pkt)
        if not _hid.HidD_SetFeature(self._handle, cbuf, self.feature_report_length):
            err = _kernel32.GetLastError()
            raise OSError(err, f"HidD_SetFeature failed (Win32 error {err})")

        rbuf = (ctypes.c_ubyte * self.feature_report_length)()
        rbuf[0] = 0x00
        if not _hid.HidD_GetFeature(self._handle, rbuf, self.feature_report_length):
            err = _kernel32.GetLastError()
            raise OSError(err, f"HidD_GetFeature failed (Win32 error {err})")

        return bytes(rbuf[1:])

    def get_firmware_version(self) -> int:
        """Read firmware revision uint16LE via FEA_CMD_GET_REV (0x8F)."""
        resp = self._feature_exchange([CMD_GET_REV], checksum_bit7=True)
        return struct.unpack_from("<H", resp, 1)[0]

    def read_pages(self, subcmd: int, pages: int = PAGES) -> tuple[int, ...]:
        """Read `pages` x 64-byte feature pages and decode as uint16LE array."""
        raw = bytearray()
        for page in range(pages):
            raw.extend(
                self._feature_exchange(
                    [CMD_GET_MAGNETISM_BY_ARR, subcmd, 0x01, page],
                    checksum_bit7=True,
                )
            )
        return struct.unpack(f"<{len(raw) // 2}H", raw)

    def read_travel_raw(self) -> tuple[int, ...]:
        """Read calibrated travel values (0.01 mm units, 0..360) for all 96 matrix slots."""
        return self.read_pages(SUBCMD_TRAVEL, PAGES)

    def read_hall_raw(self) -> tuple[int, ...]:
        """Read raw Hall sensor ADC values for all 96 matrix slots."""
        return self.read_pages(SUBCMD_HALL_RAW, PAGES)

    def read_keys(self, include_hall: bool = True) -> list[dict[str, Any]]:
        """Read structured analog telemetry for all 82 magnetic keys."""
        travel_raw = self.read_travel_raw()
        hall_raw = self.read_hall_raw() if include_hall else None
        items: list[dict[str, Any]] = []
        for k in MAGNETIC_KEYS:
            idx = k["index"]
            raw_t = travel_raw[idx] if idx < len(travel_raw) else 0
            travel_mm = round(min(raw_t, int(MAX_TRAVEL_MM * 100)) / 100.0, 2)
            entry: dict[str, Any] = {
                "index": idx,
                "name": k["name"],
                "label": k["label"],
                "hid": k["hid"],
                "travel_raw": raw_t,
                "travel_mm": travel_mm,
                "percent": round((travel_mm / MAX_TRAVEL_MM) * 100.0, 1),
            }
            if hall_raw is not None:
                entry["hall_adc"] = hall_raw[idx] if idx < len(hall_raw) else 0
            items.append(entry)
        return items
