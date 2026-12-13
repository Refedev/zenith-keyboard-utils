"""Expressive MIDI engine (velocity, polyphonic aftertouch, CC, pitch bend) & WinMM MIDI Out."""

from __future__ import annotations

import copy
import ctypes
import json
import re
import threading
import time
from collections import deque
from ctypes import POINTER, c_uint, wintypes
from pathlib import Path
from typing import Any

from zenith_hid import KEY_BY_INDEX, MAX_TRAVEL_MM

MIDI_CONFIG_PATH = Path(__file__).resolve().parent / "midi_config.json"

_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_LOOPBACK_RE = re.compile(r"loopmidi|virtual|zenith|midi\s*yoke|iac", re.I)


def midi_note_name(note: int) -> str:
    note = max(0, min(127, int(note)))
    octave = (note // 12) - 1
    return f"{_NOTE_NAMES[note % 12]}{octave}"


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


# --- WinMM ctypes bindings (64-bit safe) ---
_winmm = ctypes.windll.winmm
_HMIDIOUT = ctypes.c_void_p
_DWORD_PTR = ctypes.c_size_t
_CALLBACK_NULL = 0


class _MIDIOUTCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT),
        ("szPname", wintypes.WCHAR * 32),
        ("wTechnology", wintypes.WORD),
        ("wVoices", wintypes.WORD),
        ("wNotes", wintypes.WORD),
        ("wChannelMask", wintypes.WORD),
        ("dwSupport", wintypes.DWORD),
    ]


_winmm.midiOutGetNumDevs.argtypes = []
_winmm.midiOutGetNumDevs.restype = wintypes.UINT
_winmm.midiOutGetDevCapsW.argtypes = [_DWORD_PTR, POINTER(_MIDIOUTCAPSW), wintypes.UINT]
_winmm.midiOutGetDevCapsW.restype = wintypes.UINT
_winmm.midiOutOpen.argtypes = [
    POINTER(_HMIDIOUT),
    c_uint,
    _DWORD_PTR,
    _DWORD_PTR,
    c_uint,
]
_winmm.midiOutOpen.restype = wintypes.UINT
_winmm.midiOutClose.argtypes = [_HMIDIOUT]
_winmm.midiOutClose.restype = wintypes.UINT
_winmm.midiOutShortMsg.argtypes = [_HMIDIOUT, wintypes.DWORD]
_winmm.midiOutShortMsg.restype = wintypes.UINT
_winmm.midiOutReset.argtypes = [_HMIDIOUT]
_winmm.midiOutReset.restype = wintypes.UINT


class WinMMMidiOut:
    """Thread-safe Windows WinMM MIDI Output port wrapper."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._handle: _HMIDIOUT | None = None
        self.active_port_index: int | None = None
        self.active_port_name: str | None = None
        self.last_error: str | None = None

    @staticmethod
    def list_output_ports() -> list[dict[str, Any]]:
        count = int(_winmm.midiOutGetNumDevs())
        ports: list[dict[str, Any]] = []
        for idx in range(count):
            caps = _MIDIOUTCAPSW()
            if _winmm.midiOutGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                name = str(caps.szPname)
                ports.append(
                    {
                        "index": idx,
                        "name": name,
                        "is_loopback": bool(_LOOPBACK_RE.search(name)),
                    }
                )
        return ports

    @property
    def is_open(self) -> bool:
        with self._lock:
            return bool(self._handle)

    def open(self, port_index: int | None = None) -> bool:
        ports = self.list_output_ports()
        if not ports:
            with self._lock:
                self.last_error = "Windows MIDI çıkış portu bulunamadı."
            return False

        target = None
        if port_index is None:
            for p in ports:
                if p["is_loopback"]:
                    target = p
                    break
            if target is None:
                target = ports[0]
        else:
            for p in ports:
                if p["index"] == int(port_index):
                    target = p
                    break
            if target is None:
                with self._lock:
                    self.last_error = f"MIDI portu #{port_index} bulunamadı."
                return False

        self.close()
        with self._lock:
            handle = _HMIDIOUT()
            res = _winmm.midiOutOpen(
                ctypes.byref(handle),
                c_uint(target["index"]),
                0,
                0,
                _CALLBACK_NULL,
            )
            if res != 0 or not handle.value:
                self.last_error = f"midiOutOpen hatası (kod {res})"
                self._handle = None
                self.active_port_index = None
                self.active_port_name = None
                return False
            self._handle = handle
            self.active_port_index = target["index"]
            self.active_port_name = target["name"]
            self.last_error = None
            return True

    def close(self) -> None:
        with self._lock:
            if self._handle:
                try:
                    _winmm.midiOutReset(self._handle)
                    _winmm.midiOutClose(self._handle)
                except Exception:
                    pass
                self._handle = None
            self.active_port_index = None
            self.active_port_name = None

    def send_short(self, status: int, data1: int = 0, data2: int = 0) -> bool:
        msg = (int(status) & 0xFF) | ((int(data1) & 0x7F) << 8) | ((int(data2) & 0x7F) << 16)
        with self._lock:
            if not self._handle:
                return False
            res = _winmm.midiOutShortMsg(self._handle, msg)
            return res == 0

    def note_on(self, channel_1_16: int, note: int, velocity: int) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        return self.send_short(0x90 | ch, note, velocity)

    def note_off(self, channel_1_16: int, note: int, velocity: int = 0) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        return self.send_short(0x80 | ch, note, velocity)

    def poly_aftertouch(self, channel_1_16: int, note: int, pressure: int) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        return self.send_short(0xA0 | ch, note, pressure)

    def control_change(self, channel_1_16: int, cc: int, value: int) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        return self.send_short(0xB0 | ch, cc, value)

    def program_change(self, channel_1_16: int, program: int) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        return self.send_short(0xC0 | ch, program, 0)

    def channel_pressure(self, channel_1_16: int, pressure: int) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        return self.send_short(0xD0 | ch, pressure, 0)

    def pitch_bend(self, channel_1_16: int, value_14bit: int) -> bool:
        ch = max(0, min(15, int(channel_1_16) - 1))
        val = max(0, min(16383, int(value_14bit)))
        lsb = val & 0x7F
        msb = (val >> 7) & 0x7F
        return self.send_short(0xE0 | ch, lsb, msb)

    def panic(self) -> None:
        with self._lock:
            if not self._handle:
                return
            for ch in range(16):
                _winmm.midiOutShortMsg(self._handle, (0xB0 | ch) | (64 << 8) | (0 << 16))
                _winmm.midiOutShortMsg(self._handle, (0xB0 | ch) | (123 << 8) | (0 << 16))
                _winmm.midiOutShortMsg(self._handle, (0xB0 | ch) | (120 << 8) | (0 << 16))
                _winmm.midiOutShortMsg(self._handle, (0xE0 | ch) | (0 << 8) | (64 << 16))
            _winmm.midiOutReset(self._handle)


# --- Built-in MIDI Presets (ZENITH PRO matrix indices) ---
_PIANO_NOTES: dict[str, int] = {
    # Lower row: Z..M + , . / (C3=48 .. E4=64)
    "16": 48, "15": 49, "22": 50, "21": 51, "28": 52, "34": 53, "33": 54, "40": 55,
    "39": 56, "46": 57, "45": 58, "52": 59, "58": 60, "57": 61, "64": 62, "63": 63, "70": 64,
    # Upper row: Q..] (C4=60 .. G5=79)
    "8": 60, "13": 61, "14": 62, "19": 63, "20": 64, "26": 65, "31": 66, "32": 67,
    "37": 68, "38": 69, "43": 70, "44": 71, "50": 72, "55": 73, "56": 74, "61": 75,
    "62": 76, "68": 77, "73": 78, "74": 79,
}

_GM_DRUM_NOTES: dict[str, int] = {
    "16": 36,  # Z -> Acoustic Bass Drum
    "22": 38,  # X -> Acoustic Snare
    "28": 42,  # C -> Closed Hi-Hat
    "34": 46,  # V -> Open Hi-Hat
    "9": 39,   # A -> Hand Clap
    "15": 37,  # S -> Side Stick / Rimshot
    "21": 41,  # D -> Low Floor Tom
    "27": 45,  # F -> Low Tom
    "8": 48,   # Q -> Hi-Mid Tom
    "14": 49,  # W -> Crash Cymbal 1
    "20": 51,  # E -> Ride Cymbal 1
    "26": 56,  # R -> Cowbell
    "7": 54,   # 1 -> Tambourine
    "13": 53,  # 2 -> Ride Bell
    "19": 55,  # 3 -> Splash Cymbal
    "25": 57,  # 4 -> Crash Cymbal 2
}

MIDI_PRESETS: dict[str, dict[str, Any]] = {
    "piano_2oct": {
        "preset_id": "piano_2oct",
        "name": "Piyano (2 Oktav · DAW QWERTY)",
        "description": "Q..]/Z..M piyano dizilimi, hız tabanlı Velocity, Polyphonic Aftertouch, Space Sustain & Pitch Bend",
        "channel": 1,
        "program": 0,
        "octave": 0,
        "transpose": 0,
        "arm_mm": 0.25,
        "actuation_mm": 1.60,
        "release_mm": 1.25,
        "velocity_curve": "linear",
        "velocity_sensitivity": 1.0,
        "min_velocity": 15,
        "max_velocity": 127,
        "fixed_velocity": 100,
        "aftertouch_mode": "poly",
        "aftertouch_start_mm": 1.80,
        "aftertouch_end_mm": 3.50,
        "cc_deadzone_mm": 0.15,
        "cc_saturation_mm": 3.40,
        "note_bindings": _PIANO_NOTES,
        "cc_bindings": [
            {"key_index": 41, "cc": 64, "name": "Sustain Pedal", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 2, "cc": 1, "name": "Mod Wheel", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 7, "cc": 74, "name": "Filter Cutoff", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 6, "cc": 11, "name": "Expression", "min_val": 0, "max_val": 127, "mode": "continuous"},
        ],
        "pitch_bend_down_key": 1,   # `
        "pitch_bend_up_key": 3,     # Caps Lock
    },
    "gm_drums": {
        "preset_id": "gm_drums",
        "name": "GM Davul Padleri · Kanal 10",
        "description": "16 tuşlu MPC/davul dizilimi (Kanal 10), hızlı vuruş tepkisi",
        "channel": 10,
        "program": 0,
        "octave": 0,
        "transpose": 0,
        "arm_mm": 0.20,
        "actuation_mm": 1.00,
        "release_mm": 0.70,
        "velocity_curve": "linear",
        "velocity_sensitivity": 1.15,
        "min_velocity": 25,
        "max_velocity": 127,
        "fixed_velocity": 110,
        "aftertouch_mode": "off",
        "aftertouch_start_mm": 1.80,
        "aftertouch_end_mm": 3.50,
        "cc_deadzone_mm": 0.15,
        "cc_saturation_mm": 3.40,
        "note_bindings": _GM_DRUM_NOTES,
        "cc_bindings": [
            {"key_index": 41, "cc": 7, "name": "Master Volume", "min_val": 0, "max_val": 127, "mode": "continuous"},
        ],
        "pitch_bend_down_key": None,
        "pitch_bend_up_key": None,
    },
    "cc_mixer": {
        "preset_id": "cc_mixer",
        "name": "Analog CC Mikser (8 Fader)",
        "description": "1..8 tuşları DAW efekt/filtre otomasyonu için sürekli analog MIDI CC fader olarak çalışır",
        "channel": 1,
        "program": 80,
        "octave": 0,
        "transpose": 0,
        "arm_mm": 0.25,
        "actuation_mm": 1.60,
        "release_mm": 1.25,
        "velocity_curve": "linear",
        "velocity_sensitivity": 1.0,
        "min_velocity": 15,
        "max_velocity": 127,
        "fixed_velocity": 100,
        "aftertouch_mode": "off",
        "aftertouch_start_mm": 1.80,
        "aftertouch_end_mm": 3.50,
        "cc_deadzone_mm": 0.15,
        "cc_saturation_mm": 3.40,
        "note_bindings": {},
        "cc_bindings": [
            {"key_index": 7, "cc": 1, "name": "Mod Wheel", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 13, "cc": 7, "name": "Channel Vol", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 19, "cc": 11, "name": "Expression", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 25, "cc": 71, "name": "Resonance", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 31, "cc": 74, "name": "Filter Cutoff", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 37, "cc": 91, "name": "Reverb Send", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 43, "cc": 93, "name": "Chorus Send", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 49, "cc": 10, "name": "Stereo Pan", "min_val": 0, "max_val": 127, "mode": "continuous"},
            {"key_index": 41, "cc": 64, "name": "Sustain Pedal", "min_val": 0, "max_val": 127, "mode": "continuous"},
        ],
        "pitch_bend_down_key": None,
        "pitch_bend_up_key": None,
    },
}


def normalize_midi_config(raw: Any) -> dict[str, Any]:
    base = copy.deepcopy(MIDI_PRESETS["piano_2oct"])
    if not isinstance(raw, dict):
        return base

    preset_id = str(raw.get("preset_id") or base["preset_id"])
    if preset_id in MIDI_PRESETS and len(raw) <= 2:
        return copy.deepcopy(MIDI_PRESETS[preset_id])

    cfg = copy.deepcopy(base)
    cfg["preset_id"] = preset_id
    cfg["name"] = str(raw.get("name") or cfg["name"])[:80]
    cfg["description"] = str(raw.get("description") or cfg["description"])[:160]
    cfg["channel"] = int(_clamp(int(raw.get("channel", cfg["channel"])), 1, 16))
    cfg["program"] = int(_clamp(int(raw.get("program", cfg["program"])), 0, 127))
    cfg["octave"] = int(_clamp(int(raw.get("octave", cfg["octave"])), -2, 3))
    cfg["transpose"] = int(_clamp(int(raw.get("transpose", cfg["transpose"])), -12, 12))

    arm_mm = round(_clamp(float(raw.get("arm_mm", cfg["arm_mm"])), 0.05, 1.5), 2)
    act_mm = round(_clamp(float(raw.get("actuation_mm", cfg["actuation_mm"])), arm_mm + 0.1, MAX_TRAVEL_MM), 2)
    rel_mm = round(_clamp(float(raw.get("release_mm", cfg["release_mm"])), arm_mm, act_mm - 0.05), 2)
    cfg["arm_mm"] = arm_mm
    cfg["actuation_mm"] = act_mm
    cfg["release_mm"] = rel_mm

    vcurve = str(raw.get("velocity_curve", cfg["velocity_curve"]))
    if vcurve not in ("linear", "soft", "hard", "fixed"):
        vcurve = "linear"
    cfg["velocity_curve"] = vcurve
    cfg["velocity_sensitivity"] = round(_clamp(float(raw.get("velocity_sensitivity", cfg["velocity_sensitivity"])), 0.3, 3.0), 2)
    min_v = int(_clamp(int(raw.get("min_velocity", cfg["min_velocity"])), 1, 126))
    max_v = int(_clamp(int(raw.get("max_velocity", cfg["max_velocity"])), min_v + 1, 127))
    cfg["min_velocity"] = min_v
    cfg["max_velocity"] = max_v
    cfg["fixed_velocity"] = int(_clamp(int(raw.get("fixed_velocity", cfg["fixed_velocity"])), 1, 127))

    at_mode = str(raw.get("aftertouch_mode", cfg["aftertouch_mode"]))
    if at_mode not in ("poly", "channel", "both", "off"):
        at_mode = "poly"
    cfg["aftertouch_mode"] = at_mode
    at_start = round(_clamp(float(raw.get("aftertouch_start_mm", cfg["aftertouch_start_mm"])), 0.2, MAX_TRAVEL_MM - 0.1), 2)
    at_end = round(_clamp(float(raw.get("aftertouch_end_mm", cfg["aftertouch_end_mm"])), at_start + 0.1, MAX_TRAVEL_MM), 2)
    cfg["aftertouch_start_mm"] = at_start
    cfg["aftertouch_end_mm"] = at_end

    cc_dz = round(_clamp(float(raw.get("cc_deadzone_mm", cfg["cc_deadzone_mm"])), 0.0, MAX_TRAVEL_MM - 0.2), 2)
    cc_sat = round(_clamp(float(raw.get("cc_saturation_mm", cfg["cc_saturation_mm"])), cc_dz + 0.1, MAX_TRAVEL_MM), 2)
    cfg["cc_deadzone_mm"] = cc_dz
    cfg["cc_saturation_mm"] = cc_sat

    raw_notes = raw.get("note_bindings", cfg["note_bindings"])
    cleaned_notes: dict[str, int] = {}
    if isinstance(raw_notes, dict):
        for k_str, note_val in raw_notes.items():
            try:
                kidx = int(k_str)
                nval = int(note_val)
                if kidx in KEY_BY_INDEX and not KEY_BY_INDEX[kidx]["knob"] and 0 <= nval <= 127:
                    cleaned_notes[str(kidx)] = nval
            except (TypeError, ValueError):
                pass
    cfg["note_bindings"] = cleaned_notes

    raw_ccs = raw.get("cc_bindings", cfg["cc_bindings"])
    cleaned_ccs: list[dict[str, Any]] = []
    if isinstance(raw_ccs, list):
        for item in raw_ccs:
            if not isinstance(item, dict):
                continue
            try:
                kidx = int(item["key_index"])
                cc_num = int(_clamp(int(item.get("cc", 1)), 0, 127))
                if kidx not in KEY_BY_INDEX or KEY_BY_INDEX[kidx]["knob"]:
                    continue
                min_cc = int(_clamp(int(item.get("min_val", 0)), 0, 127))
                max_cc = int(_clamp(int(item.get("max_val", 127)), 0, 127))
                mode = str(item.get("mode", "continuous"))
                if mode not in ("continuous", "toggle"):
                    mode = "continuous"
                cleaned_ccs.append(
                    {
                        "key_index": kidx,
                        "cc": cc_num,
                        "name": str(item.get("name") or f"CC {cc_num}")[:40],
                        "min_val": min_cc,
                        "max_val": max_cc,
                        "mode": mode,
                    }
                )
            except (TypeError, ValueError, KeyError):
                continue
    cfg["cc_bindings"] = cleaned_ccs

    for pb_key in ("pitch_bend_down_key", "pitch_bend_up_key"):
        val = raw.get(pb_key, cfg[pb_key])
        if val is None or val == "":
            cfg[pb_key] = None
        else:
            try:
                kidx = int(val)
                cfg[pb_key] = kidx if (kidx in KEY_BY_INDEX and not KEY_BY_INDEX[kidx]["knob"]) else None
            except (TypeError, ValueError):
                cfg[pb_key] = None

    return cfg


class MidiConfigStore:
    """Thread-safe JSON persistence for MIDI configuration."""

    def __init__(self, path: Path = MIDI_CONFIG_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.config: dict[str, Any] = copy.deepcopy(MIDI_PRESETS["piano_2oct"])
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self.config = normalize_midi_config(MIDI_PRESETS["piano_2oct"])
                self._save_locked()
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self.config = normalize_midi_config(raw)
            except Exception:
                self.config = normalize_midi_config(MIDI_PRESETS["piano_2oct"])
                self._save_locked()

    def _save_locked(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get_config(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.config)

    def update_config(self, raw: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.config = normalize_midi_config(raw)
            self._save_locked()
            return copy.deepcopy(self.config)

    def load_preset(self, preset_id: str) -> dict[str, Any]:
        if preset_id not in MIDI_PRESETS:
            raise KeyError(f"MIDI önayarı bulunamadı: {preset_id}")
        with self._lock:
            self.config = normalize_midi_config(MIDI_PRESETS[preset_id])
            self._save_locked()
            return copy.deepcopy(self.config)


class MidiEngine:
    """Stateful expressive MIDI processor for magnetic Hall-effect keyboard signals."""

    def __init__(self, config: dict[str, Any], midi_out: WinMMMidiOut) -> None:
        self._lock = threading.Lock()
        self._out = midi_out
        self._cfg = normalize_midi_config(config)

        # Per-key note state: key_index -> {state: IDLE|ARMED|ACTIVE, arm_t, note, vel, pressure}
        self._note_states: dict[int, dict[str, Any]] = {}
        self._cc_values: dict[int, int] = {}
        self._cc_toggle_down: dict[int, bool] = {}
        self._cc_toggle_state: dict[int, bool] = {}
        self._last_ch_pressure: int = 0
        self._last_pitch_bend: int = 8192
        self._events: deque[dict[str, Any]] = deque(maxlen=40)
        self._seq: int = 0

    def get_mapped_hid_codes(self) -> set[int]:
        with self._lock:
            hids: set[int] = set()
            for k_str in self._cfg["note_bindings"]:
                idx = int(k_str)
                if idx in KEY_BY_INDEX:
                    hids.add(int(KEY_BY_INDEX[idx]["hid"]))
            for item in self._cfg["cc_bindings"]:
                idx = int(item["key_index"])
                if idx in KEY_BY_INDEX:
                    hids.add(int(KEY_BY_INDEX[idx]["hid"]))
            for pb_key in ("pitch_bend_down_key", "pitch_bend_up_key"):
                idx = self._cfg.get(pb_key)
                if idx is not None and idx in KEY_BY_INDEX:
                    hids.add(int(KEY_BY_INDEX[idx]["hid"]))
            return hids

    def apply_config(self, config: dict[str, Any]) -> None:
        self.panic()
        with self._lock:
            self._cfg = normalize_midi_config(config)
            self._out.program_change(self._cfg["channel"], self._cfg["program"])

    def panic(self) -> None:
        with self._lock:
            ch = self._cfg["channel"]
            for st in self._note_states.values():
                if st.get("state") == "ACTIVE" and st.get("note") is not None:
                    self._out.note_off(ch, st["note"], 0)
                    self._push_event_locked("NOTE OFF", ch, st["note"], 0)
            self._note_states.clear()
            self._cc_values.clear()
            self._cc_toggle_down.clear()
            self._cc_toggle_state.clear()
            self._last_ch_pressure = 0
            self._last_pitch_bend = 8192
            self._out.panic()

    def _push_event_locked(self, kind: str, channel: int, data1: int, data2: int, label: str = "") -> None:
        self._seq += 1
        self._events.append(
            {
                "seq": self._seq,
                "ts": round(time.time(), 3),
                "kind": kind,
                "channel": channel,
                "data1": int(data1),
                "data2": int(data2),
                "label": label,
            }
        )

    def _compute_velocity(self, mm: float, now_s: float, arm_t: float, cfg: dict[str, Any]) -> int:
        vcurve = cfg["velocity_curve"]
        if vcurve == "fixed":
            return int(cfg["fixed_velocity"])

        dt = max(0.002, now_s - arm_t)
        speed_mm_s = max(0.0, (mm - float(cfg["arm_mm"])) / dt) * float(cfg["velocity_sensitivity"])
        # Map 8 mm/s (gentle press) .. 220 mm/s (hard strike) -> 0..1
        u = _clamp((speed_mm_s - 8.0) / (220.0 - 8.0), 0.0, 1.0)
        if vcurve == "soft":
            shaped = u ** 0.65
        elif vcurve == "hard":
            shaped = u ** 1.6
        else:
            shaped = u

        min_v = int(cfg["min_velocity"])
        max_v = int(cfg["max_velocity"])
        return int(round(min_v + shaped * (max_v - min_v)))

    def process(self, travel_mm_by_idx: dict[int, float], now_s: float) -> dict[str, Any]:
        """Process one travel frame, emit WinMM MIDI messages, and return UI snapshot."""
        with self._lock:
            cfg = self._cfg
            ch = int(cfg["channel"])
            arm_mm = float(cfg["arm_mm"])
            act_mm = float(cfg["actuation_mm"])
            rel_mm = float(cfg["release_mm"])
            at_mode = cfg["aftertouch_mode"]
            at_start = float(cfg["aftertouch_start_mm"])
            at_end = float(cfg["aftertouch_end_mm"])
            note_shift = int(cfg["octave"]) * 12 + int(cfg["transpose"])

            active_notes: dict[str, dict[str, Any]] = {}
            max_active_pressure = 0

            for k_str, base_note in cfg["note_bindings"].items():
                idx = int(k_str)
                mm = float(travel_mm_by_idx.get(idx, 0.0))
                st = self._note_states.setdefault(
                    idx, {"state": "IDLE", "arm_t": now_s, "note": None, "vel": 0, "pressure": 0}
                )

                cur_state = st["state"]
                if cur_state == "IDLE":
                    if mm >= act_mm:
                        note = int(_clamp(int(base_note) + note_shift, 0, 127))
                        vel = self._compute_velocity(mm, now_s, now_s - 0.015, cfg)
                        st.update({"state": "ACTIVE", "note": note, "vel": vel, "pressure": 0})
                        self._out.note_on(ch, note, vel)
                        self._push_event_locked("NOTE ON", ch, note, vel, midi_note_name(note))
                    elif mm >= arm_mm:
                        st["state"] = "ARMED"
                        st["arm_t"] = now_s
                elif cur_state == "ARMED":
                    if mm >= act_mm:
                        note = int(_clamp(int(base_note) + note_shift, 0, 127))
                        vel = self._compute_velocity(mm, now_s, st["arm_t"], cfg)
                        st.update({"state": "ACTIVE", "note": note, "vel": vel, "pressure": 0})
                        self._out.note_on(ch, note, vel)
                        self._push_event_locked("NOTE ON", ch, note, vel, midi_note_name(note))
                    elif mm < arm_mm:
                        st["state"] = "IDLE"
                elif cur_state == "ACTIVE":
                    if mm <= rel_mm:
                        note = st["note"]
                        if note is not None:
                            self._out.note_off(ch, note, 0)
                            self._push_event_locked("NOTE OFF", ch, note, 0, midi_note_name(note))
                        st["state"] = "ARMED" if mm >= arm_mm else "IDLE"
                        st["note"] = None
                        st["vel"] = 0
                        st["pressure"] = 0
                    else:
                        note = st["note"]
                        if at_mode != "off" and note is not None:
                            p_norm = _clamp((mm - at_start) / max(0.05, at_end - at_start), 0.0, 1.0)
                            pressure = int(round(p_norm * 127.0))
                            if pressure > max_active_pressure:
                                max_active_pressure = pressure
                            if pressure != st["pressure"]:
                                st["pressure"] = pressure
                                if at_mode in ("poly", "both"):
                                    self._out.poly_aftertouch(ch, note, pressure)
                                    self._push_event_locked("POLY AT", ch, note, pressure, midi_note_name(note))

                if st["state"] == "ACTIVE" and st["note"] is not None:
                    n_int = int(st["note"])
                    active_notes[str(n_int)] = {
                        "note": n_int,
                        "name": midi_note_name(n_int),
                        "velocity": st["vel"],
                        "pressure": st["pressure"],
                        "key_index": idx,
                    }

            if at_mode in ("channel", "both"):
                if max_active_pressure != self._last_ch_pressure:
                    self._last_ch_pressure = max_active_pressure
                    self._out.channel_pressure(ch, max_active_pressure)
                    self._push_event_locked("CH AT", ch, max_active_pressure, 0)

            # Continuous / Toggle Analog CC bindings
            cc_dz = float(cfg["cc_deadzone_mm"])
            cc_sat = float(cfg["cc_saturation_mm"])
            cc_span = max(0.05, cc_sat - cc_dz)
            cc_outputs: list[dict[str, Any]] = []

            for item in cfg["cc_bindings"]:
                idx = int(item["key_index"])
                cc_num = int(item["cc"])
                min_v = int(item["min_val"])
                max_v = int(item["max_val"])
                mm = float(travel_mm_by_idx.get(idx, 0.0))

                if item["mode"] == "toggle":
                    was_down = self._cc_toggle_down.get(idx, False)
                    is_down = mm >= act_mm if not was_down else mm > rel_mm
                    if is_down and not was_down:
                        self._cc_toggle_state[cc_num] = not self._cc_toggle_state.get(cc_num, False)
                    self._cc_toggle_down[idx] = is_down
                    val = max_v if self._cc_toggle_state.get(cc_num, False) else min_v
                else:
                    u = _clamp((mm - cc_dz) / cc_span, 0.0, 1.0)
                    val = int(round(min_v + u * (max_v - min_v)))

                if self._cc_values.get(cc_num) != val:
                    self._cc_values[cc_num] = val
                    self._out.control_change(ch, cc_num, val)
                    self._push_event_locked("CC", ch, cc_num, val, item["name"])

                kmeta = KEY_BY_INDEX.get(idx)
                cc_outputs.append(
                    {
                        "key_index": idx,
                        "key_label": kmeta["label"] if kmeta else f"#{idx}",
                        "cc": cc_num,
                        "name": item["name"],
                        "value": val,
                        "mode": item["mode"],
                    }
                )

            # Analog Pitch Bend (Down / Up keys)
            pb_down_idx = cfg.get("pitch_bend_down_key")
            pb_up_idx = cfg.get("pitch_bend_up_key")
            down_u = _clamp((float(travel_mm_by_idx.get(pb_down_idx, 0.0)) - cc_dz) / cc_span, 0.0, 1.0) if pb_down_idx is not None else 0.0
            up_u = _clamp((float(travel_mm_by_idx.get(pb_up_idx, 0.0)) - cc_dz) / cc_span, 0.0, 1.0) if pb_up_idx is not None else 0.0
            pb_norm = _clamp(up_u - down_u, -1.0, 1.0)
            pb_14 = int(round(8192 + pb_norm * (8191 if pb_norm >= 0 else 8192)))
            pb_14 = max(0, min(16383, pb_14))
            if pb_14 != self._last_pitch_bend:
                self._last_pitch_bend = pb_14
                self._out.pitch_bend(ch, pb_14)
                self._push_event_locked("PITCH BEND", ch, pb_14 - 8192, pb_14)

            return {
                "active_notes": active_notes,
                "cc_outputs": cc_outputs,
                "pitch_bend": pb_14,
                "channel_pressure": self._last_ch_pressure,
                "recent_events": list(self._events),
            }

    def get_idle_snapshot(self) -> dict[str, Any]:
        with self._lock:
            cc_outputs: list[dict[str, Any]] = []
            for item in self._cfg["cc_bindings"]:
                idx = int(item["key_index"])
                kmeta = KEY_BY_INDEX.get(idx)
                cc_outputs.append(
                    {
                        "key_index": idx,
                        "key_label": kmeta["label"] if kmeta else f"#{idx}",
                        "cc": int(item["cc"]),
                        "name": item["name"],
                        "value": int(self._cc_values.get(int(item["cc"]), item["min_val"])),
                        "mode": item["mode"],
                    }
                )
            return {
                "active_notes": {},
                "cc_outputs": cc_outputs,
                "pitch_bend": 8192,
                "channel_pressure": 0,
                "recent_events": list(self._events),
            }
