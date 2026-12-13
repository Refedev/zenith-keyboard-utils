"""Lightweight terminal monitor for ZENITH PRO live analog key signals."""

from __future__ import annotations

import argparse
import sys
import time

from zenith_hid import MAGNETIC_KEYS, MAX_TRAVEL_MM, ZenithProKeyboard


def format_bar(ratio: float, width: int = 16) -> str:
    clamped = max(0.0, min(1.0, ratio))
    filled = int(round(clamped * width))
    return "[" + ("█" * filled) + ("░" * (width - filled)) + "]"


def main() -> None:
    parser = argparse.ArgumentParser(description="ZENITH PRO Terminal Analog Monitor")
    parser.add_argument("--rate", type=float, default=60.0, help="Poll rate in Hz (default: 60)")
    parser.add_argument(
        "--all-hall",
        action="store_true",
        help="Show top keys by Hall ADC delta even before travel threshold",
    )
    args = parser.parse_args()

    period = 1.0 / max(5.0, min(333.0, args.rate))

    try:
        with ZenithProKeyboard() as kb:
            fw = kb.get_firmware_version()
            print(f"ZENITH PRO bağlandı | Firmware: 0x{fw:04X} ({fw}) | Çıkmak için Ctrl+C")

            initial_hall = kb.read_hall_raw()
            baseline = {
                k["index"]: initial_hall[k["index"]]
                for k in MAGNETIC_KEYS
                if k["index"] < len(initial_hall)
            }

            win_start = time.perf_counter()
            frames = 0
            hz = 0.0
            max_raw = int(MAX_TRAVEL_MM * 100)

            while True:
                t0 = time.perf_counter()
                travel_raw = kb.read_travel_raw()
                hall_raw = kb.read_hall_raw()

                frames += 1
                now = time.perf_counter()
                if now - win_start >= 0.5:
                    hz = frames / (now - win_start)
                    win_start = now
                    frames = 0

                active = []
                hall_movers = []
                for k in MAGNETIC_KEYS:
                    idx = k["index"]
                    mm = min(travel_raw[idx], max_raw) / 100.0 if idx < len(travel_raw) else 0.0
                    hval = hall_raw[idx] if idx < len(hall_raw) else 0
                    hdelta = hval - baseline.get(idx, hval)
                    if mm > 0.02:
                        active.append((mm, k["label"], hval, hdelta))
                    if args.all_hall:
                        hall_movers.append((abs(hdelta), mm, k["label"], hval, hdelta))

                active.sort(key=lambda x: -x[0])

                lines = [f"\x1b[2J\x1b[HZENITH PRO | FW 0x{fw:04X} | {hz:5.1f} Hz | Aktif Tuş: {len(active)}"]
                lines.append("-" * 68)
                if active:
                    for mm, label, hval, hdelta in active[:15]:
                        pct = (mm / MAX_TRAVEL_MM) * 100.0
                        bar = format_bar(mm / MAX_TRAVEL_MM)
                        lines.append(
                            f"{label:<8} {bar} {mm:4.2f} mm ({pct:5.1f}%) | Hall: {hval:4d} (Δ {hdelta:+d})"
                        )
                elif args.all_hall:
                    hall_movers.sort(key=lambda x: -x[0])
                    lines.append("Basılı tuş yok — en yüksek Hall Δ değerleri:")
                    for _, mm, label, hval, hdelta in hall_movers[:10]:
                        lines.append(
                            f"{label:<8} {mm:4.2f} mm | Hall: {hval:4d} (Δ {hdelta:+d})"
                        )
                else:
                    lines.append("Klavyede bir tuşa basın...")

                sys.stdout.write("\n".join(lines) + "\n")
                sys.stdout.flush()

                sleep_for = period - (time.perf_counter() - t0)
                if sleep_for > 0:
                    time.sleep(sleep_for)
    except KeyboardInterrupt:
        print("\nDurduruldu.")


if __name__ == "__main__":
    main()
