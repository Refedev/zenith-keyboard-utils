"""x360ce-style analog curve engine, SOCD processor, and profile store for ZENITH PRO."""

from __future__ import annotations

import copy
import json
import math
import threading
import uuid
from pathlib import Path
from typing import Any

from vigem_x360 import XUSB_BUTTON
from zenith_hid import KEY_BY_INDEX, MAX_TRAVEL_MM

PROFILES_PATH = Path(__file__).resolve().parent / "profiles.json"

XBOX_CONTROLS: list[dict[str, Any]] = [
    {"id": "LS_UP", "label": "Sol Stick Yukarı (LS Y+)", "short": "LS ↑", "category": "left_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "LS_DOWN", "label": "Sol Stick Aşağı (LS Y-)", "short": "LS ↓", "category": "left_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "LS_LEFT", "label": "Sol Stick Sol (LS X-)", "short": "LS ←", "category": "left_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "LS_RIGHT", "label": "Sol Stick Sağ (LS X+)", "short": "LS →", "category": "left_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "LS_CLICK", "label": "Sol Stick Basma (L3)", "short": "L3", "category": "left_stick", "kind": "digital", "button_bit": int(XUSB_BUTTON.LEFT_THUMB)},

    {"id": "RS_UP", "label": "Sağ Stick Yukarı (RS Y+)", "short": "RS ↑", "category": "right_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "RS_DOWN", "label": "Sağ Stick Aşağı (RS Y-)", "short": "RS ↓", "category": "right_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "RS_LEFT", "label": "Sağ Stick Sol (RS X-)", "short": "RS ←", "category": "right_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "RS_RIGHT", "label": "Sağ Stick Sağ (RS X+)", "short": "RS →", "category": "right_stick", "kind": "analog_axis", "button_bit": None},
    {"id": "RS_CLICK", "label": "Sağ Stick Basma (R3)", "short": "R3", "category": "right_stick", "kind": "digital", "button_bit": int(XUSB_BUTTON.RIGHT_THUMB)},

    {"id": "LT", "label": "Sol Tetik (LT · Analog)", "short": "LT", "category": "triggers", "kind": "analog_trigger", "button_bit": None},
    {"id": "RT", "label": "Sağ Tetik (RT · Analog)", "short": "RT", "category": "triggers", "kind": "analog_trigger", "button_bit": None},

    {"id": "A", "label": "A Butonu", "short": "A", "category": "face_shoulders", "kind": "digital", "button_bit": int(XUSB_BUTTON.A)},
    {"id": "B", "label": "B Butonu", "short": "B", "category": "face_shoulders", "kind": "digital", "button_bit": int(XUSB_BUTTON.B)},
    {"id": "X", "label": "X Butonu", "short": "X", "category": "face_shoulders", "kind": "digital", "button_bit": int(XUSB_BUTTON.X)},
    {"id": "Y", "label": "Y Butonu", "short": "Y", "category": "face_shoulders", "kind": "digital", "button_bit": int(XUSB_BUTTON.Y)},
    {"id": "LB", "label": "Sol Omuz (LB)", "short": "LB", "category": "face_shoulders", "kind": "digital", "button_bit": int(XUSB_BUTTON.LEFT_SHOULDER)},
    {"id": "RB", "label": "Sağ Omuz (RB)", "short": "RB", "category": "face_shoulders", "kind": "digital", "button_bit": int(XUSB_BUTTON.RIGHT_SHOULDER)},

    {"id": "DPAD_UP", "label": "D-Pad Yukarı", "short": "D ↑", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.DPAD_UP)},
    {"id": "DPAD_DOWN", "label": "D-Pad Aşağı", "short": "D ↓", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.DPAD_DOWN)},
    {"id": "DPAD_LEFT", "label": "D-Pad Sol", "short": "D ←", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.DPAD_LEFT)},
    {"id": "DPAD_RIGHT", "label": "D-Pad Sağ", "short": "D →", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.DPAD_RIGHT)},
    {"id": "BACK", "label": "Back / View", "short": "Back", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.BACK)},
    {"id": "START", "label": "Start / Menu", "short": "Start", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.START)},
    {"id": "GUIDE", "label": "Xbox Guide", "short": "Xbox", "category": "dpad_system", "kind": "digital", "button_bit": int(XUSB_BUTTON.GUIDE)},
]

CONTROL_BY_ID: dict[str, dict[str, Any]] = {c["id"]: c for c in XBOX_CONTROLS}
DIGITAL_CONTROLS: list[dict[str, Any]] = [c for c in XBOX_CONTROLS if c["kind"] == "digital"]


def default_stick_config(
    *,
    curve_preset: str = "linear",
    smoothing: float = 0.0,
) -> dict[str, Any]:
    return {
        "deadzone_mm": 0.15,
        "saturation_mm": 3.40,
        "anti_deadzone": 0.0,
        "output_max": 1.0,
        "gamma": 1.0,
        "curve_preset": curve_preset,
        "curve_points": [[0.0, 0.0], [0.33, 0.33], [0.66, 0.66], [1.0, 1.0]],
        "smoothing": smoothing,
        "circular_clamp": True,
        "socd": "difference",
        "invert_x": False,
        "invert_y": False,
    }


def default_trigger_config(*, curve_preset: str = "linear", smoothing: float = 0.0) -> dict[str, Any]:
    return {
        "deadzone_mm": 0.15,
        "saturation_mm": 3.40,
        "anti_deadzone": 0.0,
        "output_max": 1.0,
        "gamma": 1.0,
        "curve_preset": curve_preset,
        "curve_points": [[0.0, 0.0], [0.33, 0.33], [0.66, 0.66], [1.0, 1.0]],
        "smoothing": smoothing,
    }


def default_digital_config() -> dict[str, Any]:
    return {
        "actuation_mm": 1.20,
        "hysteresis_mm": 0.15,
        "per_control_actuation": {},
    }


def _empty_bindings() -> dict[str, int | None]:
    return {c["id"]: None for c in XBOX_CONTROLS}


def _make_profile(
    pid: str,
    name: str,
    description: str,
    bindings: dict[str, int | None],
    *,
    left_stick: dict[str, Any] | None = None,
    right_stick: dict[str, Any] | None = None,
    left_trigger: dict[str, Any] | None = None,
    right_trigger: dict[str, Any] | None = None,
    digital: dict[str, Any] | None = None,
) -> dict[str, Any]:
    full_bindings = _empty_bindings()
    full_bindings.update(bindings)
    return {
        "id": pid,
        "name": name,
        "description": description,
        "bindings": full_bindings,
        "left_stick": left_stick or default_stick_config(),
        "right_stick": right_stick or default_stick_config(),
        "left_trigger": left_trigger or default_trigger_config(),
        "right_trigger": right_trigger or default_trigger_config(),
        "digital": digital or default_digital_config(),
    }


DEFAULT_PROFILES: list[dict[str, Any]] = [
    _make_profile(
        "racing",
        "Yarış / Simülasyon (Forza · Assetto Corsa)",
        "A/D hassas direksiyon (yumuşak eğri), W kademeli gaz (RT), S kademeli fren (LT)",
        {
            "LS_LEFT": 9,     # A
            "LS_RIGHT": 21,   # D
            "RT": 14,         # W
            "LT": 15,         # S
            "A": 41,          # Space
            "B": 4,           # Shift
            "X": 28,          # C
            "Y": 26,          # R
            "LB": 8,          # Q
            "RB": 20,         # E
            "RS_UP": 50,      # I
            "RS_LEFT": 45,    # J
            "RS_DOWN": 51,    # K
            "RS_RIGHT": 57,   # L
            "DPAD_UP": 82,    # Up
            "DPAD_DOWN": 83,  # Down
            "DPAD_LEFT": 77,  # Left
            "DPAD_RIGHT": 89, # Right
            "START": 81,      # Enter
            "BACK": 2,        # Tab
        },
        left_stick=default_stick_config(curve_preset="smooth", smoothing=0.12),
    ),
    _make_profile(
        "fps_movement",
        "360° Hareket (GTA · Elden Ring · TPS)",
        "W/A/S/D analog yürüme-koşma (LS), I/J/K/L kamera (RS), Z/X tetikler",
        {
            "LS_UP": 14,      # W
            "LS_LEFT": 9,     # A
            "LS_DOWN": 15,    # S
            "LS_RIGHT": 21,   # D
            "RS_UP": 50,      # I
            "RS_LEFT": 45,    # J
            "RS_DOWN": 51,    # K
            "RS_RIGHT": 57,   # L
            "A": 41,          # Space
            "B": 28,          # C
            "X": 26,          # R
            "Y": 20,          # E
            "LB": 8,          # Q
            "RB": 27,         # F
            "LT": 16,         # Z
            "RT": 22,         # X
            "LS_CLICK": 4,    # Shift
            "DPAD_UP": 82,    # Up
            "DPAD_DOWN": 83,  # Down
            "DPAD_LEFT": 77,  # Left
            "DPAD_RIGHT": 89, # Right
            "START": 81,      # Enter
            "BACK": 2,        # Tab
        },
    ),
    _make_profile(
        "rocket_league",
        "Rocket League / Uçuş",
        "W/A/S/D analog yön, Ok Yukarı/Aşağı gaz-fren (RT/LT), J/K/L/I aksiyon",
        {
            "LS_UP": 14,      # W
            "LS_LEFT": 9,     # A
            "LS_DOWN": 15,    # S
            "LS_RIGHT": 21,   # D
            "RT": 82,         # Up
            "LT": 83,         # Down
            "X": 45,          # J
            "A": 51,          # K
            "B": 57,          # L
            "Y": 50,          # I
            "LB": 8,          # Q
            "RB": 41,         # Space
            "START": 81,      # Enter
            "BACK": 2,        # Tab
        },
    ),
    _make_profile(
        "blank",
        "Boş Profil (Sıfırdan Ata)",
        "Tüm tuş atamaları temizlenmiş boş şablon",
        {},
    ),
]


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _normalize_curve_points(points: Any) -> list[list[float]]:
    if not isinstance(points, list) or len(points) < 2:
        return [[0.0, 0.0], [0.33, 0.33], [0.66, 0.66], [1.0, 1.0]]
    cleaned: list[list[float]] = []
    for item in points:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            x = _clamp(float(item[0]), 0.0, 1.0)
            y = _clamp(float(item[1]), 0.0, 1.0)
            cleaned.append([x, y])
    if len(cleaned) < 2:
        return [[0.0, 0.0], [0.33, 0.33], [0.66, 0.66], [1.0, 1.0]]
    cleaned.sort(key=lambda p: p[0])
    cleaned[0] = [0.0, 0.0]
    cleaned[-1] = [1.0, 1.0]
    return cleaned


def _normalize_axis_cfg(raw: Any, defaults: dict[str, Any], *, is_stick: bool) -> dict[str, Any]:
    cfg = copy.deepcopy(defaults)
    if isinstance(raw, dict):
        dz = _clamp(float(raw.get("deadzone_mm", cfg["deadzone_mm"])), 0.0, MAX_TRAVEL_MM - 0.1)
        sat = _clamp(float(raw.get("saturation_mm", cfg["saturation_mm"])), dz + 0.05, MAX_TRAVEL_MM)
        cfg["deadzone_mm"] = round(dz, 2)
        cfg["saturation_mm"] = round(sat, 2)
        cfg["anti_deadzone"] = round(_clamp(float(raw.get("anti_deadzone", cfg["anti_deadzone"])), 0.0, 0.95), 3)
        cfg["output_max"] = round(_clamp(float(raw.get("output_max", cfg["output_max"])), 0.05, 1.0), 3)
        cfg["gamma"] = round(_clamp(float(raw.get("gamma", cfg["gamma"])), 0.2, 4.0), 2)
        preset = str(raw.get("curve_preset", cfg["curve_preset"]))
        if preset not in ("linear", "smooth", "aggressive", "scurve", "custom"):
            preset = "linear"
        cfg["curve_preset"] = preset
        cfg["curve_points"] = _normalize_curve_points(raw.get("curve_points", cfg["curve_points"]))
        cfg["smoothing"] = round(_clamp(float(raw.get("smoothing", cfg["smoothing"])), 0.0, 0.95), 2)
        if is_stick:
            cfg["circular_clamp"] = bool(raw.get("circular_clamp", cfg["circular_clamp"]))
            socd = str(raw.get("socd", cfg["socd"]))
            if socd not in ("difference", "last", "max", "neutral"):
                socd = "difference"
            cfg["socd"] = socd
            cfg["invert_x"] = bool(raw.get("invert_x", cfg["invert_x"]))
            cfg["invert_y"] = bool(raw.get("invert_y", cfg["invert_y"]))
    return cfg


def normalize_profile(raw: Any) -> dict[str, Any]:
    """Validate and fill missing fields in a gamepad profile dictionary."""
    if not isinstance(raw, dict):
        raw = {}
    pid = str(raw.get("id") or f"profile_{uuid.uuid4().hex[:8]}").strip()
    name = str(raw.get("name") or "Özel Profil").strip()[:80]
    desc = str(raw.get("description") or "").strip()[:160]

    bindings = _empty_bindings()
    raw_bindings = raw.get("bindings")
    if isinstance(raw_bindings, dict):
        for ctrl_id in bindings:
            val = raw_bindings.get(ctrl_id)
            if val is None or val == "":
                bindings[ctrl_id] = None
            else:
                try:
                    idx = int(val)
                    if idx in KEY_BY_INDEX and not KEY_BY_INDEX[idx]["knob"]:
                        bindings[ctrl_id] = idx
                except (TypeError, ValueError):
                    pass

    dig_def = default_digital_config()
    raw_dig = raw.get("digital")
    if isinstance(raw_dig, dict):
        dig_def["actuation_mm"] = round(_clamp(float(raw_dig.get("actuation_mm", dig_def["actuation_mm"])), 0.1, MAX_TRAVEL_MM), 2)
        dig_def["hysteresis_mm"] = round(_clamp(float(raw_dig.get("hysteresis_mm", dig_def["hysteresis_mm"])), 0.0, 1.0), 2)
        per_ctrl = raw_dig.get("per_control_actuation")
        if isinstance(per_ctrl, dict):
            cleaned_per: dict[str, float] = {}
            for cid, cval in per_ctrl.items():
                if cid in CONTROL_BY_ID and CONTROL_BY_ID[cid]["kind"] == "digital" and cval is not None:
                    try:
                        cleaned_per[cid] = round(_clamp(float(cval), 0.1, MAX_TRAVEL_MM), 2)
                    except (TypeError, ValueError):
                        pass
            dig_def["per_control_actuation"] = cleaned_per

    return {
        "id": pid,
        "name": name,
        "description": desc,
        "bindings": bindings,
        "left_stick": _normalize_axis_cfg(raw.get("left_stick"), default_stick_config(), is_stick=True),
        "right_stick": _normalize_axis_cfg(raw.get("right_stick"), default_stick_config(), is_stick=True),
        "left_trigger": _normalize_axis_cfg(raw.get("left_trigger"), default_trigger_config(), is_stick=False),
        "right_trigger": _normalize_axis_cfg(raw.get("right_trigger"), default_trigger_config(), is_stick=False),
        "digital": dig_def,
    }


def evaluate_axis(travel_mm: float, cfg: dict[str, Any]) -> float:
    """Map physical key travel (0..3.60 mm) through deadzone, curve, gamma, and output scale."""
    dz = float(cfg.get("deadzone_mm", 0.15))
    sat = float(cfg.get("saturation_mm", 3.40))
    if travel_mm <= dz:
        return 0.0
    span = max(0.05, sat - dz)
    u = _clamp((travel_mm - dz) / span, 0.0, 1.0)

    preset = cfg.get("curve_preset", "linear")
    gamma = _clamp(float(cfg.get("gamma", 1.0)), 0.2, 4.0)

    if preset == "smooth":
        y = (u ** 1.7) ** gamma
    elif preset == "aggressive":
        y = (u ** 0.6) ** gamma
    elif preset == "scurve":
        s = u * u * (3.0 - 2.0 * u)
        y = s ** gamma
    elif preset == "custom":
        pts = _normalize_curve_points(cfg.get("curve_points"))
        y = u
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            if u <= x1 or i == len(pts) - 2:
                if x1 - x0 <= 1e-6:
                    y = y1
                else:
                    t = _clamp((u - x0) / (x1 - x0), 0.0, 1.0)
                    y = y0 + t * (y1 - y0)
                break
        y = _clamp(y, 0.0, 1.0) ** gamma
    else:
        y = u ** gamma

    if y <= 0.0:
        return 0.0

    anti_dz = _clamp(float(cfg.get("anti_deadzone", 0.0)), 0.0, 0.95)
    out_max = _clamp(float(cfg.get("output_max", 1.0)), 0.05, 1.0)
    if out_max < anti_dz:
        out_max = anti_dz
    return _clamp(anti_dz + y * (out_max - anti_dz), 0.0, 1.0)


def _float_to_i16(val: float) -> int:
    val = _clamp(val, -1.0, 1.0)
    if val >= 0.0:
        return int(round(val * 32767.0))
    return int(round(val * 32768.0))


class GamepadProfileStore:
    """Thread-safe JSON persistence for x360ce-style gamepad profiles."""

    def __init__(self, path: Path = PROFILES_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.active_profile_id: str = DEFAULT_PROFILES[0]["id"]
        self.profiles: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self.profiles = [normalize_profile(p) for p in DEFAULT_PROFILES]
                self.active_profile_id = self.profiles[0]["id"]
                self._save_locked()
                return

            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                raw_profiles = data.get("profiles", [])
                self.profiles = [normalize_profile(p) for p in raw_profiles if isinstance(p, dict)]
                if not self.profiles:
                    self.profiles = [normalize_profile(p) for p in DEFAULT_PROFILES]
                wanted_id = str(data.get("active_profile_id") or "")
                if any(p["id"] == wanted_id for p in self.profiles):
                    self.active_profile_id = wanted_id
                else:
                    self.active_profile_id = self.profiles[0]["id"]
            except Exception:
                self.profiles = [normalize_profile(p) for p in DEFAULT_PROFILES]
                self.active_profile_id = self.profiles[0]["id"]
                self._save_locked()

    def _save_locked(self) -> None:
        payload = {
            "active_profile_id": self.active_profile_id,
            "profiles": self.profiles,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get_active_profile(self) -> dict[str, Any]:
        with self._lock:
            for p in self.profiles:
                if p["id"] == self.active_profile_id:
                    return copy.deepcopy(p)
            return copy.deepcopy(self.profiles[0])

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self.profiles)

    def switch_profile(self, profile_id: str) -> dict[str, Any]:
        with self._lock:
            for p in self.profiles:
                if p["id"] == profile_id:
                    self.active_profile_id = profile_id
                    self._save_locked()
                    return copy.deepcopy(p)
        raise KeyError(f"Profil bulunamadı: {profile_id}")

    def update_profile(self, profile_data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            target_id = str(profile_data.get("id") or self.active_profile_id)
            normalized = normalize_profile({**profile_data, "id": target_id})
            for i, p in enumerate(self.profiles):
                if p["id"] == target_id:
                    self.profiles[i] = normalized
                    self.active_profile_id = target_id
                    self._save_locked()
                    return copy.deepcopy(normalized)
            raise KeyError(f"Profil bulunamadı: {target_id}")

    def create_profile(self, name: str, clone_from_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            base: dict[str, Any] = {}
            if clone_from_id:
                for p in self.profiles:
                    if p["id"] == clone_from_id:
                        base = copy.deepcopy(p)
                        break
            pid = f"custom_{uuid.uuid4().hex[:8]}"
            base["id"] = pid
            base["name"] = (name or "Yeni Profil").strip()[:80]
            if not clone_from_id:
                base["description"] = "Kullanıcı tanımlı özel profil"
            created = normalize_profile(base)
            self.profiles.append(created)
            self.active_profile_id = pid
            self._save_locked()
            return copy.deepcopy(created)

    def delete_profile(self, profile_id: str) -> str:
        with self._lock:
            if len(self.profiles) <= 1:
                raise ValueError("Son kalan profil silinemez.")
            filtered = [p for p in self.profiles if p["id"] != profile_id]
            if len(filtered) == len(self.profiles):
                raise KeyError(f"Profil bulunamadı: {profile_id}")
            self.profiles = filtered
            if self.active_profile_id == profile_id:
                self.active_profile_id = self.profiles[0]["id"]
            self._save_locked()
            return self.active_profile_id

    def import_profile(self, profile_data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            new_id = f"imp_{uuid.uuid4().hex[:8]}"
            imported = normalize_profile({**profile_data, "id": new_id})
            self.profiles.append(imported)
            self.active_profile_id = new_id
            self._save_locked()
            return copy.deepcopy(imported)


class GamepadEngine:
    """Evaluates live key-travel frames into Xbox 360 stick, trigger, and button state."""

    def __init__(self, profile: dict[str, Any]) -> None:
        self._lock = threading.Lock()
        self._profile = normalize_profile(profile)
        self._digital_state: dict[str, bool] = {}
        self._smooth_state: dict[str, float] = {
            "lx": 0.0,
            "ly": 0.0,
            "rx": 0.0,
            "ry": 0.0,
            "lt": 0.0,
            "rt": 0.0,
        }
        self._prev_axis_active: dict[str, tuple[bool, bool]] = {}
        self._last_dir: dict[str, int] = {}

    def set_profile(self, profile: dict[str, Any]) -> None:
        with self._lock:
            self._profile = normalize_profile(profile)
            self._digital_state.clear()
            self._prev_axis_active.clear()
            self._last_dir.clear()

    def get_mapped_hid_codes(self) -> set[int]:
        with self._lock:
            hids: set[int] = set()
            for idx in self._profile["bindings"].values():
                if idx is not None and idx in KEY_BY_INDEX:
                    hids.add(int(KEY_BY_INDEX[idx]["hid"]))
            return hids

    def _combine_axis(
        self,
        axis_key: str,
        neg_val: float,
        pos_val: float,
        socd_mode: str,
    ) -> float:
        neg_on = neg_val > 0.0
        pos_on = pos_val > 0.0
        prev_neg, prev_pos = self._prev_axis_active.get(axis_key, (False, False))

        if pos_on and not prev_pos:
            self._last_dir[axis_key] = 1
        elif neg_on and not prev_neg:
            self._last_dir[axis_key] = -1
        elif pos_on and not neg_on:
            self._last_dir[axis_key] = 1
        elif neg_on and not pos_on:
            self._last_dir[axis_key] = -1
        elif not neg_on and not pos_on:
            self._last_dir[axis_key] = 0

        self._prev_axis_active[axis_key] = (neg_on, pos_on)

        if not neg_on and not pos_on:
            return 0.0
        if socd_mode == "neutral":
            if neg_on and pos_on:
                return 0.0
            return pos_val - neg_val
        if socd_mode == "max":
            return pos_val if pos_val >= neg_val else -neg_val
        if socd_mode == "last":
            if neg_on and pos_on:
                last = self._last_dir.get(axis_key, 0)
                if last > 0:
                    return pos_val
                if last < 0:
                    return -neg_val
                return 0.0
            return pos_val - neg_val
        # default: "difference"
        return pos_val - neg_val

    def _process_stick(
        self,
        prefix: str,
        travel_mm_by_idx: dict[int, float],
        bindings: dict[str, int | None],
        cfg: dict[str, Any],
        control_inputs: dict[str, dict[str, Any]],
    ) -> tuple[float, float]:
        directions = {
            "UP": f"{prefix}_UP",
            "DOWN": f"{prefix}_DOWN",
            "LEFT": f"{prefix}_LEFT",
            "RIGHT": f"{prefix}_RIGHT",
        }
        vals: dict[str, float] = {}
        for dkey, cid in directions.items():
            kidx = bindings.get(cid)
            mm = float(travel_mm_by_idx.get(kidx, 0.0)) if kidx is not None else 0.0
            out = evaluate_axis(mm, cfg) if kidx is not None else 0.0
            vals[dkey] = out
            control_inputs[cid] = {
                "key_index": kidx,
                "mm": round(mm, 2),
                "output": round(out, 3),
            }

        socd = str(cfg.get("socd", "difference"))
        tx = self._combine_axis(f"{prefix}_X", vals["LEFT"], vals["RIGHT"], socd)
        ty = self._combine_axis(f"{prefix}_Y", vals["DOWN"], vals["UP"], socd)

        if cfg.get("invert_x"):
            tx = -tx
        if cfg.get("invert_y"):
            ty = -ty

        if cfg.get("circular_clamp", True):
            r = math.hypot(tx, ty)
            if r > 1.0:
                tx /= r
                ty /= r

        alpha = _clamp(float(cfg.get("smoothing", 0.0)), 0.0, 0.95)
        kx = f"{prefix[0].lower()}x"
        ky = f"{prefix[0].lower()}y"
        if alpha > 0.0:
            sx = self._smooth_state[kx] * alpha + tx * (1.0 - alpha)
            sy = self._smooth_state[ky] * alpha + ty * (1.0 - alpha)
            if abs(sx) < 1e-4 and tx == 0.0:
                sx = 0.0
            if abs(sy) < 1e-4 and ty == 0.0:
                sy = 0.0
        else:
            sx, sy = tx, ty

        self._smooth_state[kx] = sx
        self._smooth_state[ky] = sy
        return sx, sy

    def _process_trigger(
        self,
        cid: str,
        smooth_key: str,
        travel_mm_by_idx: dict[int, float],
        bindings: dict[str, int | None],
        cfg: dict[str, Any],
        control_inputs: dict[str, dict[str, Any]],
    ) -> float:
        kidx = bindings.get(cid)
        mm = float(travel_mm_by_idx.get(kidx, 0.0)) if kidx is not None else 0.0
        target = evaluate_axis(mm, cfg) if kidx is not None else 0.0

        alpha = _clamp(float(cfg.get("smoothing", 0.0)), 0.0, 0.95)
        if alpha > 0.0:
            val = self._smooth_state[smooth_key] * alpha + target * (1.0 - alpha)
            if val < 1e-4 and target == 0.0:
                val = 0.0
        else:
            val = target
        self._smooth_state[smooth_key] = val

        control_inputs[cid] = {
            "key_index": kidx,
            "mm": round(mm, 2),
            "output": round(val, 3),
        }
        return val

    def process(self, travel_mm_by_idx: dict[int, float]) -> dict[str, Any]:
        """Convert current magnetic travel readings into an Xbox 360 XUSB report."""
        with self._lock:
            p = self._profile
            bindings = p["bindings"]
            control_inputs: dict[str, dict[str, Any]] = {}

            lx, ly = self._process_stick("LS", travel_mm_by_idx, bindings, p["left_stick"], control_inputs)
            rx, ry = self._process_stick("RS", travel_mm_by_idx, bindings, p["right_stick"], control_inputs)
            lt = self._process_trigger("LT", "lt", travel_mm_by_idx, bindings, p["left_trigger"], control_inputs)
            rt = self._process_trigger("RT", "rt", travel_mm_by_idx, bindings, p["right_trigger"], control_inputs)

            dig_cfg = p["digital"]
            global_act = float(dig_cfg.get("actuation_mm", 1.20))
            hyst = float(dig_cfg.get("hysteresis_mm", 0.15))
            per_ctrl = dig_cfg.get("per_control_actuation", {})

            buttons_mask = 0
            buttons_active: list[str] = []

            for ctrl in DIGITAL_CONTROLS:
                cid = ctrl["id"]
                kidx = bindings.get(cid)
                mm = float(travel_mm_by_idx.get(kidx, 0.0)) if kidx is not None else 0.0
                act_mm = float(per_ctrl.get(cid, global_act))
                rel_mm = max(0.05, act_mm - hyst)
                was_down = self._digital_state.get(cid, False)

                if kidx is None:
                    is_down = False
                elif was_down:
                    is_down = mm > rel_mm
                else:
                    is_down = mm >= act_mm

                self._digital_state[cid] = is_down
                if is_down:
                    bit = ctrl["button_bit"]
                    if bit:
                        buttons_mask |= int(bit)
                    buttons_active.append(cid)

                control_inputs[cid] = {
                    "key_index": kidx,
                    "mm": round(mm, 2),
                    "output": 1.0 if is_down else 0.0,
                }

            return {
                "buttons_mask": buttons_mask,
                "buttons_active": buttons_active,
                "lt_u8": int(round(_clamp(lt, 0.0, 1.0) * 255.0)),
                "rt_u8": int(round(_clamp(rt, 0.0, 1.0) * 255.0)),
                "lt_norm": round(lt, 4),
                "rt_norm": round(rt, 4),
                "lx_i16": _float_to_i16(lx),
                "ly_i16": _float_to_i16(ly),
                "rx_i16": _float_to_i16(rx),
                "ry_i16": _float_to_i16(ry),
                "lx_norm": round(lx, 4),
                "ly_norm": round(ly, 4),
                "rx_norm": round(rx, 4),
                "ry_norm": round(ry, 4),
                "control_inputs": control_inputs,
            }
