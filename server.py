"""Live HTTP + SSE analog telemetry server & Xbox 360 virtual gamepad emulator."""

from __future__ import annotations

import argparse
import json
import subprocess
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from gamepad_engine import GamepadEngine, GamepadProfileStore, XBOX_CONTROLS
from key_suppressor import KeySuppressor
from midi_engine import MIDI_PRESETS, MidiConfigStore, MidiEngine, WinMMMidiOut
from vigem_x360 import VirtualXbox360Controller, get_xinput_connected_slots
from zenith_hid import (
    INTERNAL_NAME,
    MAGNETIC_KEYS,
    MAX_TRAVEL_MM,
    MODEL_NAME,
    PID,
    USAGE,
    USAGE_PAGE,
    VID,
    ZENITH_PRO_KEYS,
    ZenithProKeyboard,
)

BASE_DIR = Path(__file__).resolve().parent
INDEX_PATH = BASE_DIR / "index.html"
INSTALL_SCRIPT = BASE_DIR / "install_vigembus.ps1"
INSTALL_LOOPMIDI_SCRIPT = BASE_DIR / "install_loopmidi.ps1"


class KeyboardMonitor:
    """Continuously polls ZENITH PRO travel/Hall values and feeds the virtual Xbox 360 pad."""

    def __init__(self, target_rate_hz: float = 120.0, read_hall: bool = True) -> None:
        self.target_rate_hz = max(10.0, min(500.0, float(target_rate_hz)))
        self._default_read_hall = bool(read_hall)
        self.read_hall = bool(read_hall)

        self._cond = threading.Condition()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._generation = 0
        self._connected = False
        self._error: str | None = "Başlatılıyor..."
        self._firmware: int | None = None
        self._poll_hz = 0.0

        self._hall_baseline: dict[int, int] = {}
        self._peak_mm: dict[int, float] = {k["index"]: 0.0 for k in MAGNETIC_KEYS}

        # Xbox 360 Emulator components
        self.profile_store = GamepadProfileStore()
        active_profile = self.profile_store.get_active_profile()
        self._active_profile_id: str = active_profile["id"]
        self._active_profile_name: str = active_profile["name"]
        self.gamepad_engine = GamepadEngine(active_profile)

        self.vigem = VirtualXbox360Controller()
        self.vigem.connect()

        self.emulator_enabled: bool = True
        self.low_latency: bool = not self._default_read_hall
        self.suppress_keys: bool = False

        # MIDI Controller components
        self.midi_store = MidiConfigStore()
        self.midi_out = WinMMMidiOut()
        self.midi_out.open(None)
        self.midi_engine = MidiEngine(self.midi_store.get_config(), self.midi_out)
        self.midi_enabled: bool = False

        self.key_suppressor = KeySuppressor(on_panic_hotkey=self._on_panic_hotkey)
        self._refresh_blocked_hids_locked()
        self.key_suppressor.set_enabled(False)

        self._latest_state: dict[str, Any] = self._build_disconnected_state()

    def _refresh_blocked_hids_locked(self) -> None:
        hids: set[int] = set()
        if self.emulator_enabled:
            hids |= self.gamepad_engine.get_mapped_hid_codes()
        if self.midi_enabled:
            hids |= self.midi_engine.get_mapped_hid_codes()
        self.key_suppressor.set_blocked_hids(hids)

    def _on_panic_hotkey(self) -> None:
        with self._cond:
            self.emulator_enabled = not self.emulator_enabled
            if not self.emulator_enabled:
                self.vigem.reset_neutral()
            self._refresh_blocked_hids_locked()
            self.key_suppressor.set_enabled(self.suppress_keys and (self.emulator_enabled or self.midi_enabled))
            self._generation += 1
            self._cond.notify_all()

    def _midi_snapshot(self, report: dict[str, Any] | None = None) -> dict[str, Any]:
        if report is None:
            report = self.midi_engine.get_idle_snapshot()
        return {
            "enabled": self.midi_enabled,
            "port_open": self.midi_out.is_open,
            "active_port_index": self.midi_out.active_port_index,
            "active_port_name": self.midi_out.active_port_name,
            **report,
        }

    def _gamepad_snapshot(self, report: dict[str, Any] | None = None) -> dict[str, Any]:
        if report is None:
            report = self.gamepad_engine.process({})
        return {
            "enabled": self.emulator_enabled,
            "low_latency": self.low_latency,
            "suppress_keys": self.suppress_keys,
            "vigem": self.vigem.get_status(),
            "active_profile_id": self._active_profile_id,
            "active_profile_name": self._active_profile_name,
            "report": report,
        }

    def _build_disconnected_state(self) -> dict[str, Any]:
        return {
            "connected": False,
            "error": self._error,
            "firmware": self._firmware,
            "firmware_hex": f"0x{self._firmware:04X}" if self._firmware is not None else None,
            "poll_hz": 0.0,
            "timestamp": time.time(),
            "max_travel_mm": MAX_TRAVEL_MM,
            "active_count": 0,
            "active_keys": [],
            "travel_mm_by_index": {},
            "hall_by_index": {},
            "hall_baseline_by_index": {},
            "hall_delta_by_index": {},
            "peak_mm_by_index": dict(self._peak_mm),
            "gamepad": self._gamepad_snapshot(),
            "midi": self._midi_snapshot(),
        }

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self.key_suppressor.start()
        self._thread = threading.Thread(target=self._run_loop, name="zenith-hid-poll", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self.key_suppressor.set_enabled(False)
        self.key_suppressor.stop()
        self.midi_engine.panic()
        self.midi_out.close()
        self.vigem.reset_neutral()
        self.vigem.disconnect()

    def reset(self) -> None:
        with self._cond:
            self._peak_mm = {k["index"]: 0.0 for k in MAGNETIC_KEYS}
            self._hall_baseline.clear()
            self._latest_state["peak_mm_by_index"] = dict(self._peak_mm)
            self._latest_state["hall_baseline_by_index"] = {}
            self._generation += 1
            self._cond.notify_all()

    def _sync_profile_to_engine(self, profile: dict[str, Any]) -> None:
        with self._cond:
            self._active_profile_id = profile["id"]
            self._active_profile_name = profile["name"]
            self.gamepad_engine.set_profile(profile)
            self._refresh_blocked_hids_locked()
            self._generation += 1
            self._cond.notify_all()

    def get_gamepad_config(self) -> dict[str, Any]:
        with self._cond:
            enabled = self.emulator_enabled
            low_latency = self.low_latency
            suppress_keys = self.suppress_keys
            vigem_status = self.vigem.get_status()
        return {
            "controls": XBOX_CONTROLS,
            "active_profile_id": self.profile_store.active_profile_id,
            "profiles": self.profile_store.list_profiles(),
            "enabled": enabled,
            "low_latency": low_latency,
            "suppress_keys": suppress_keys,
            "vigem": vigem_status,
            "xinput_slots": get_xinput_connected_slots(),
        }

    def update_active_profile(self, profile_data: dict[str, Any]) -> dict[str, Any]:
        updated = self.profile_store.update_profile(profile_data)
        self._sync_profile_to_engine(updated)
        return self.get_gamepad_config()

    def switch_profile(self, profile_id: str) -> dict[str, Any]:
        switched = self.profile_store.switch_profile(profile_id)
        self._sync_profile_to_engine(switched)
        return self.get_gamepad_config()

    def create_profile(self, name: str, clone_from_id: str | None = None) -> dict[str, Any]:
        created = self.profile_store.create_profile(name, clone_from_id=clone_from_id)
        self._sync_profile_to_engine(created)
        return self.get_gamepad_config()

    def delete_profile(self, profile_id: str) -> dict[str, Any]:
        self.profile_store.delete_profile(profile_id)
        active = self.profile_store.get_active_profile()
        self._sync_profile_to_engine(active)
        return self.get_gamepad_config()

    def import_profile(self, profile_data: dict[str, Any]) -> dict[str, Any]:
        imported = self.profile_store.import_profile(profile_data)
        self._sync_profile_to_engine(imported)
        return self.get_gamepad_config()

    def update_emulator_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        with self._cond:
            if "enabled" in settings:
                self.emulator_enabled = bool(settings["enabled"])
            if "low_latency" in settings:
                self.low_latency = bool(settings["low_latency"])
                self.read_hall = not self.low_latency
            if "suppress_keys" in settings:
                self.suppress_keys = bool(settings["suppress_keys"])

            if not self.emulator_enabled:
                self.vigem.reset_neutral()
            self._refresh_blocked_hids_locked()
            self.key_suppressor.set_enabled(self.suppress_keys and (self.emulator_enabled or self.midi_enabled))
            self._generation += 1
            self._cond.notify_all()
        return self.get_gamepad_config()

    def get_midi_config(self) -> dict[str, Any]:
        ports = self.midi_out.list_output_ports()
        has_loopback = any(p["is_loopback"] for p in ports)
        with self._cond:
            enabled = self.midi_enabled
        return {
            "enabled": enabled,
            "config": self.midi_store.get_config(),
            "presets": [
                {
                    "id": pid,
                    "name": p["name"],
                    "description": p["description"],
                }
                for pid, p in MIDI_PRESETS.items()
            ],
            "ports": ports,
            "active_port_index": self.midi_out.active_port_index,
            "active_port_name": self.midi_out.active_port_name,
            "port_open": self.midi_out.is_open,
            "has_loopback_port": has_loopback,
            "error": self.midi_out.last_error,
        }

    def update_midi_config(self, raw_cfg: dict[str, Any]) -> dict[str, Any]:
        updated = self.midi_store.update_config(raw_cfg)
        self.midi_engine.apply_config(updated)
        with self._cond:
            self._refresh_blocked_hids_locked()
            self._generation += 1
            self._cond.notify_all()
        return self.get_midi_config()

    def load_midi_preset(self, preset_id: str) -> dict[str, Any]:
        loaded = self.midi_store.load_preset(preset_id)
        self.midi_engine.apply_config(loaded)
        with self._cond:
            self._refresh_blocked_hids_locked()
            self._generation += 1
            self._cond.notify_all()
        return self.get_midi_config()

    def update_midi_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        with self._cond:
            if "enabled" in settings:
                self.midi_enabled = bool(settings["enabled"])
            if not self.midi_enabled:
                self.midi_engine.panic()
            self._refresh_blocked_hids_locked()
            self.key_suppressor.set_enabled(self.suppress_keys and (self.emulator_enabled or self.midi_enabled))
            self._generation += 1
            self._cond.notify_all()
        return self.get_midi_config()

    def select_midi_port(self, port_index: int | None = None, refresh_only: bool = False) -> dict[str, Any]:
        if not refresh_only:
            self.midi_engine.panic()
            self.midi_out.open(port_index)
        elif not self.midi_out.is_open:
            self.midi_out.open(None)
        with self._cond:
            self._generation += 1
            self._cond.notify_all()
        return self.get_midi_config()

    def panic_midi(self) -> dict[str, Any]:
        self.midi_engine.panic()
        with self._cond:
            self._generation += 1
            self._cond.notify_all()
        return self.get_midi_config()

    def reconnect_vigem(self) -> dict[str, Any]:
        with self._cond:
            self.vigem.disconnect()
            self.vigem.connect()
            self._generation += 1
            self._cond.notify_all()
        return self.get_gamepad_config()

    def get_layout_payload(self) -> dict[str, Any]:
        with self._cond:
            fw = self._firmware
        return {
            "model": MODEL_NAME,
            "internal_name": INTERNAL_NAME,
            "vid": f"0x{VID:04X}",
            "pid": f"0x{PID:04X}",
            "usage_page": f"0x{USAGE_PAGE:04X}",
            "usage": f"0x{USAGE:04X}",
            "max_travel_mm": MAX_TRAVEL_MM,
            "firmware": fw,
            "firmware_hex": f"0x{fw:04X}" if fw is not None else None,
            "keys": ZENITH_PRO_KEYS,
        }

    def get_state_snapshot(self) -> dict[str, Any]:
        with self._cond:
            return dict(self._latest_state)

    def wait_next_frame(self, last_gen: int, timeout: float = 2.0) -> tuple[int, dict[str, Any] | None]:
        with self._cond:
            if self._generation == last_gen and not self._stop_event.is_set():
                self._cond.wait(timeout=timeout)
            if self._stop_event.is_set():
                return last_gen, None
            if self._generation == last_gen:
                return last_gen, None
            return self._generation, dict(self._latest_state)

    def _run_loop(self) -> None:
        kb = ZenithProKeyboard()
        rate_window_start = time.perf_counter()
        rate_frames = 0

        while not self._stop_event.is_set():
            if not kb.is_open:
                try:
                    kb.open()
                    fw = kb.get_firmware_version()
                    with self._cond:
                        self._connected = True
                        self._error = None
                        self._firmware = fw
                        self._hall_baseline.clear()
                    rate_window_start = time.perf_counter()
                    rate_frames = 0
                except Exception as exc:
                    self.vigem.reset_neutral()
                    with self._cond:
                        self._connected = False
                        self._error = str(exc)
                        self._poll_hz = 0.0
                        self._latest_state = self._build_disconnected_state()
                        self._generation += 1
                        self._cond.notify_all()
                    self._stop_event.wait(1.0)
                    continue

            t_start = time.perf_counter()
            read_hall_now = self.read_hall
            effective_rate = 300.0 if self.low_latency else self.target_rate_hz
            period = 1.0 / effective_rate

            try:
                travel_raw = kb.read_travel_raw()
                hall_raw = kb.read_hall_raw() if read_hall_now else None
            except Exception as exc:
                kb.close()
                self.vigem.reset_neutral()
                with self._cond:
                    self._connected = False
                    self._error = f"HID okuma hatası: {exc}"
                    self._poll_hz = 0.0
                    self._latest_state = self._build_disconnected_state()
                    self._generation += 1
                    self._cond.notify_all()
                self._stop_event.wait(0.5)
                continue

            max_raw = int(MAX_TRAVEL_MM * 100)
            travel_mm_int: dict[int, float] = {}
            for k in MAGNETIC_KEYS:
                idx = k["index"]
                raw_t = travel_raw[idx] if idx < len(travel_raw) else 0
                travel_mm_int[idx] = round(min(raw_t, max_raw) / 100.0, 2)

            gamepad_report = self.gamepad_engine.process(travel_mm_int)
            if self.emulator_enabled and self.vigem.connected:
                self.vigem.update(
                    gamepad_report["buttons_mask"],
                    gamepad_report["lt_u8"],
                    gamepad_report["rt_u8"],
                    gamepad_report["lx_i16"],
                    gamepad_report["ly_i16"],
                    gamepad_report["rx_i16"],
                    gamepad_report["ry_i16"],
                )

            midi_report = (
                self.midi_engine.process(travel_mm_int, time.perf_counter())
                if self.midi_enabled
                else self.midi_engine.get_idle_snapshot()
            )

            rate_frames += 1
            now_perf = time.perf_counter()
            window_dt = now_perf - rate_window_start
            if window_dt >= 0.5:
                measured_hz = round(rate_frames / window_dt, 1)
                rate_window_start = now_perf
                rate_frames = 0
            else:
                measured_hz = None

            travel_mm_by_idx: dict[str, float] = {}
            hall_by_idx: dict[str, int] = {}
            hall_base_by_idx: dict[str, int] = {}
            hall_delta_by_idx: dict[str, int] = {}
            peak_by_idx: dict[str, float] = {}
            active_keys: list[dict[str, Any]] = []

            with self._cond:
                if measured_hz is not None:
                    self._poll_hz = measured_hz
                elif self._poll_hz == 0.0:
                    self._poll_hz = round(1.0 / max(now_perf - t_start, 1e-4), 1)

                need_baseline = hall_raw is not None and not self._hall_baseline

                for k in MAGNETIC_KEYS:
                    idx = k["index"]
                    sidx = str(idx)
                    mm = travel_mm_int[idx]
                    travel_mm_by_idx[sidx] = mm

                    prev_peak = self._peak_mm.get(idx, 0.0)
                    if mm > prev_peak:
                        self._peak_mm[idx] = mm
                        prev_peak = mm
                    peak_by_idx[sidx] = prev_peak

                    hall_val = 0
                    base_val = 0
                    delta_val = 0
                    if hall_raw is not None and idx < len(hall_raw):
                        hall_val = int(hall_raw[idx])
                        if need_baseline and hall_val > 0:
                            self._hall_baseline[idx] = hall_val
                        base_val = self._hall_baseline.get(idx, hall_val)
                        delta_val = hall_val - base_val
                        hall_by_idx[sidx] = hall_val
                        hall_base_by_idx[sidx] = base_val
                        hall_delta_by_idx[sidx] = delta_val

                    if mm > 0.0:
                        item: dict[str, Any] = {
                            "index": idx,
                            "name": k["name"],
                            "label": k["label"],
                            "travel_mm": mm,
                            "peak_mm": prev_peak,
                            "percent": round((mm / MAX_TRAVEL_MM) * 100.0, 1),
                        }
                        if hall_raw is not None:
                            item["hall_adc"] = hall_val
                            item["hall_delta"] = delta_val
                        active_keys.append(item)

                active_keys.sort(key=lambda x: (-x["travel_mm"], x["index"]))

                self._latest_state = {
                    "connected": True,
                    "error": None,
                    "firmware": self._firmware,
                    "firmware_hex": f"0x{self._firmware:04X}" if self._firmware is not None else None,
                    "poll_hz": self._poll_hz,
                    "timestamp": time.time(),
                    "max_travel_mm": MAX_TRAVEL_MM,
                    "active_count": len(active_keys),
                    "active_keys": active_keys,
                    "travel_mm_by_index": travel_mm_by_idx,
                    "hall_by_index": hall_by_idx,
                    "hall_baseline_by_index": hall_base_by_idx,
                    "hall_delta_by_index": hall_delta_by_idx,
                    "peak_mm_by_index": peak_by_idx,
                    "gamepad": self._gamepad_snapshot(gamepad_report),
                    "midi": self._midi_snapshot(midi_report),
                }
                self._generation += 1
                self._cond.notify_all()

            elapsed = time.perf_counter() - t_start
            sleep_for = period - elapsed
            if sleep_for > 0:
                self._stop_event.wait(sleep_for)

        kb.close()


class TelemetryHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], monitor: KeyboardMonitor) -> None:
        self.monitor = monitor
        super().__init__(server_address, TelemetryHandler)


class TelemetryHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_common_headers(self, content_type: str, content_length: int | None = None) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        if content_length is not None:
            self.send_header("Content-Length", str(content_length))

    def _send_json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self._send_common_headers("application/json; charset=utf-8", len(body))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 2 * 1024 * 1024))
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_common_headers("text/plain; charset=utf-8", 0)
        self.end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        monitor: KeyboardMonitor = self.server.monitor  # type: ignore[attr-defined]

        if path == "/" or path == "/index.html":
            if not INDEX_PATH.exists():
                self._send_json({"error": "index.html not found"}, HTTPStatus.NOT_FOUND)
                return
            body = INDEX_PATH.read_bytes()
            self.send_response(HTTPStatus.OK)
            self._send_common_headers("text/html; charset=utf-8", len(body))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/layout":
            self._send_json(monitor.get_layout_payload())
            return

        if path == "/api/state":
            self._send_json(monitor.get_state_snapshot())
            return

        if path == "/api/stream":
            self._handle_sse()
            return

        if path == "/api/gamepad/config":
            self._send_json(monitor.get_gamepad_config())
            return

        if path == "/api/midi/config":
            self._send_json(monitor.get_midi_config())
            return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_PUT(self) -> None:
        path = self.path.split("?", 1)[0]
        monitor: KeyboardMonitor = self.server.monitor  # type: ignore[attr-defined]
        try:
            body = self._read_json_body()
            if path == "/api/gamepad/profile":
                self._send_json(monitor.update_active_profile(body))
                return
            if path == "/api/midi/config":
                self._send_json(monitor.update_midi_config(body))
                return
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        except KeyError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        monitor: KeyboardMonitor = self.server.monitor  # type: ignore[attr-defined]

        try:
            if path == "/api/reset":
                monitor.reset()
                self._send_json({"ok": True})
                return

            body = self._read_json_body()

            if path == "/api/gamepad/profile/switch":
                pid = str(body.get("id") or "")
                self._send_json(monitor.switch_profile(pid))
                return

            if path == "/api/gamepad/profile/create":
                name = str(body.get("name") or "Yeni Profil")
                clone_from = body.get("clone_from_id")
                self._send_json(monitor.create_profile(name, clone_from_id=clone_from))
                return

            if path == "/api/gamepad/profile/delete":
                pid = str(body.get("id") or "")
                self._send_json(monitor.delete_profile(pid))
                return

            if path == "/api/gamepad/profile/import":
                prof = body.get("profile", body)
                self._send_json(monitor.import_profile(prof))
                return

            if path == "/api/gamepad/settings":
                self._send_json(monitor.update_emulator_settings(body))
                return

            if path == "/api/gamepad/reconnect-vigem":
                self._send_json(monitor.reconnect_vigem())
                return

            if path == "/api/gamepad/install-vigem":
                if not INSTALL_SCRIPT.exists():
                    self._send_json({"error": "install_vigembus.ps1 bulunamadı"}, HTTPStatus.NOT_FOUND)
                    return
                subprocess.Popen(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(INSTALL_SCRIPT)]
                )
                self._send_json({"ok": True, "started": True})
                return

            if path == "/api/midi/settings":
                self._send_json(monitor.update_midi_settings(body))
                return

            if path == "/api/midi/preset":
                pid = str(body.get("id") or "")
                self._send_json(monitor.load_midi_preset(pid))
                return

            if path == "/api/midi/port":
                refresh_only = bool(body.get("refresh", False))
                idx = body.get("index")
                self._send_json(
                    monitor.select_midi_port(None if idx is None else int(idx), refresh_only=refresh_only)
                )
                return

            if path == "/api/midi/panic":
                self._send_json(monitor.panic_midi())
                return

            if path == "/api/midi/install-loopmidi":
                if not INSTALL_LOOPMIDI_SCRIPT.exists():
                    self._send_json({"error": "install_loopmidi.ps1 bulunamadı"}, HTTPStatus.NOT_FOUND)
                    return
                subprocess.Popen(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(INSTALL_LOOPMIDI_SCRIPT)]
                )
                self._send_json({"ok": True, "started": True})
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        except KeyError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def _handle_sse(self) -> None:
        monitor: KeyboardMonitor = self.server.monitor  # type: ignore[attr-defined]
        self.send_response(HTTPStatus.OK)
        self._send_common_headers("text/event-stream; charset=utf-8")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        last_gen = -1
        last_sent = 0.0
        min_interval = 1.0 / 60.0

        try:
            initial = monitor.get_state_snapshot()
            payload = f"data: {json.dumps(initial, ensure_ascii=False, separators=(',', ':'))}\n\n"
            self.wfile.write(payload.encode("utf-8"))
            self.wfile.flush()
            last_sent = time.perf_counter()

            while True:
                new_gen, state = monitor.wait_next_frame(last_gen, timeout=2.0)
                if state is None:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue

                last_gen = new_gen
                now = time.perf_counter()
                if now - last_sent < min_interval:
                    continue
                last_sent = now

                payload = f"data: {json.dumps(state, ensure_ascii=False, separators=(',', ':'))}\n\n"
                self.wfile.write(payload.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def main() -> None:
    parser = argparse.ArgumentParser(description="ZENITH PRO Analog Monitor & Xbox 360 Emulator Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument("--rate", type=float, default=120.0, help="HID poll rate in Hz (default: 120)")
    parser.add_argument("--no-hall", action="store_true", help="Disable raw Hall ADC polling")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = parser.parse_args()

    monitor = KeyboardMonitor(target_rate_hz=args.rate, read_hall=not args.no_hall)
    monitor.start()

    httpd = TelemetryHTTPServer((args.host, args.port), monitor)
    url = f"http://{args.host}:{args.port}"
    print(f"ZENITH PRO Xbox 360 Emulator & Analog Monitor running at {url} (poll rate: {args.rate:.0f} Hz)")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        monitor.stop()
        httpd.server_close()


if __name__ == "__main__":
    main()
