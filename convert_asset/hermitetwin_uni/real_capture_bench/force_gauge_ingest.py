"""Universal USB/RS232 Digital Push-Pull Force Gauge Driver, CSV Logger & Video Contact Time-Alignment.

Compatible with low-cost (<$60) desktop digital force gauges commonly used in labs:
  - ZHIQU / Handpi / Sndway HP-50 / SF-50 / DS2-50N (USB-Serial 9600/115200 baud ASCII N/kgf/lbf)
  - Mark-10 M3 / M5 / M7 series (ASCII continuous stream)
  - Any offline exported CSV/TSV with `(time_s, force_n[, disp_mm])` columns.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import csv
import re
import time
from typing import Sequence

import numpy as np
from scipy.signal import savgol_filter


_FORCE_NUM_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*(N|KN|KGF|GF|LBF|OZ)?", re.IGNORECASE)


@dataclass(frozen=True)
class ForceGaugeSample:
    """Single timestamped reading from a digital push-pull force gauge."""

    time_s: float
    force_n: float
    disp_mm: float = 0.0
    raw_line: str = ""


@dataclass
class ForceSeries:
    """Denoised, zero-tared force-time(-displacement) curve ready for Real-to-Sim SysID."""

    time_s: np.ndarray  # (T,) seconds
    force_n: np.ndarray  # (T,) Newtons (smoothed)
    force_raw_n: np.ndarray  # (T,) Newtons (raw)
    disp_mm: np.ndarray  # (T,) mm (0 if unavailable)
    tare_offset_n: float
    contact_start_s: float
    peak_force_n: float
    sample_rate_hz: float


def parse_force_ascii_line(line: str) -> float | None:
    """Parse an ASCII serial line from HP-50 / SF-50 / Mark-10 / generic gauges into Newtons."""
    text = line.strip()
    if not text:
        return None
    m = _FORCE_NUM_RE.search(text)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "N").upper()
    if unit == "N":
        return val
    if unit == "KN":
        return val * 1000.0
    if unit == "KGF":
        return val * 9.80665
    if unit == "GF":
        return val * 0.00980665
    if unit == "LBF":
        return val * 4.4482216
    if unit == "OZ":
        return val * 0.27801385
    return val


def record_force_gauge_serial(
    port: str,
    out_csv: Path,
    *,
    duration_s: float = 15.0,
    baudrate: int = 9600,
    request_cmd: bytes | None = None,
    poll_hz: float = 50.0,
) -> list[ForceGaugeSample]:
    """Record live readings from a real USB/RS232 digital push-pull force gauge and save to CSV."""
    import serial  # pyserial

    samples: list[ForceGaugeSample] = []
    dt_poll = 1.0 / max(poll_hz, 1.0)
    with serial.Serial(port=port, baudrate=baudrate, timeout=0.08) as ser:
        ser.reset_input_buffer()
        t0 = time.perf_counter()
        while True:
            now = time.perf_counter() - t0
            if now >= duration_s:
                break
            if request_cmd:
                ser.write(request_cmd)
            raw = ser.readline().decode("ascii", errors="ignore").strip()
            val = parse_force_ascii_line(raw)
            if val is not None:
                samples.append(ForceGaugeSample(time_s=now, force_n=val, raw_line=raw))
            if request_cmd:
                time.sleep(max(0.0, dt_poll - 0.002))
    save_force_csv(samples, out_csv)
    return samples


def save_force_csv(samples: Sequence[ForceGaugeSample], out_csv: Path) -> Path:
    """Save force gauge samples to standard UTF-8 CSV (`time_s,force_n,disp_mm`)."""
    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time_s", "force_n", "disp_mm"])
        for s in samples:
            w.writerow([f"{s.time_s:.6f}", f"{s.force_n:.6f}", f"{s.disp_mm:.6f}"])
    return out_csv


def load_force_csv(
    csv_path: Path,
    *,
    tare_window_s: float = 0.25,
    savgol_window: int = 9,
    contact_threshold_n: float = 0.08,
) -> ForceSeries:
    """Load, zero-tare, Savitzky-Golay denoise, and detect first-contact onset from a force gauge CSV."""
    ts: list[float] = []
    fs: list[float] = []
    ds: list[float] = []
    with Path(csv_path).open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            t_key = next((k for k in row if k.lower().startswith("time")), None)
            f_key = next((k for k in row if "force" in k.lower() or k.lower() in ("f", "n")), None)
            d_key = next((k for k in row if "disp" in k.lower() or "pos" in k.lower()), None)
            if t_key is None or f_key is None:
                continue
            ts.append(float(row[t_key]))
            fs.append(float(row[f_key]))
            ds.append(float(row[d_key]) if (d_key and row[d_key] != "") else 0.0)

    t_arr = np.asarray(ts, dtype=np.float64)
    f_raw = np.asarray(fs, dtype=np.float64)
    d_arr = np.asarray(ds, dtype=np.float64)
    if len(t_arr) < 5:
        raise ValueError(f"Force CSV {csv_path} has too few samples ({len(t_arr)})")

    # Zero-tare from initial idle baseline window
    tare_mask = (t_arr - t_arr[0]) <= tare_window_s
    tare = float(np.median(f_raw[tare_mask])) if np.any(tare_mask) else float(f_raw[0])
    f_zeroed = f_raw - tare

    # Savitzky-Golay smoothing preserving sharp barb peak force!
    win = min(int(savgol_window), len(f_zeroed) if len(f_zeroed) % 2 == 1 else len(f_zeroed) - 1)
    win = max(3, win | 1)
    f_smooth = savgol_filter(f_zeroed, window_length=win, polyorder=min(2, win - 1)) if len(f_zeroed) >= 5 else f_zeroed.copy()

    # Rising-edge onset detection where |F| crosses threshold for >=2 consecutive samples
    above = np.abs(f_smooth) >= float(contact_threshold_n)
    onset_idx = 0
    for i in range(len(above) - 1):
        if above[i] and above[i + 1]:
            onset_idx = i
            break
    dt_med = float(np.median(np.diff(t_arr)))
    return ForceSeries(
        time_s=t_arr,
        force_n=f_smooth,
        force_raw_n=f_zeroed,
        disp_mm=d_arr,
        tare_offset_n=tare,
        contact_start_s=float(t_arr[onset_idx]),
        peak_force_n=float(np.max(np.abs(f_smooth))),
        sample_rate_hz=round(1.0 / max(dt_med, 1e-6), 2),
    )


def align_force_to_video_contact(
    force: ForceSeries,
    video_contact_time_s: float,
    query_video_times_s: np.ndarray,
) -> np.ndarray:
    """Align asynchronous force-gauge timestamps onto video frame timestamps via contact-onset matching."""
    shift_s = float(force.contact_start_s) - float(video_contact_time_s)
    t_query_gauge = np.asarray(query_video_times_s, dtype=np.float64) + shift_s
    return np.interp(t_query_gauge, force.time_s, force.force_n, left=0.0, right=float(force.force_n[-1]))

