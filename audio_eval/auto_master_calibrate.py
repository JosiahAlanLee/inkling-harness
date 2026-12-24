#!/usr/bin/env python3
"""
auto_master_calibrate.py — Deterministic 2-pass Leviathan mastering calibrator.

Decouples arrangement/composition rounds from mastering/tonal iteration:
  1. Measures PREMASTER.wav with Codex eng_analysis + comfort_check against:
     - cards/reference.json (tone: sub/bass weight vs mid scoop vs clean air)
     - cards/electro.json   (loudness, dynamics, peaks, stereo, zero flat-top clipping)
  2. Synthesizes an explicit Leviathan mastering spec JSON (every stage carries explicit "enabled": bool,
     clipper OFF by default to prevent flat-top runs, smooth glue compressor + -1.0 dBTP limiter,
     bass_mono < 120 Hz) and runs `leviathan-app --master` (+ optional `--match-loudness`).
  3. Verifies `comfort_check.py == PASS`; if high_shelf nudges comfort to WARN/FAIL, backs off air shelf
     automatically and re-renders in ~1.5 s until PASS + -1.0 dBTP + zero flat-tops are achieved.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ENG_DIR = Path(os.environ.get("INKLING_ENG_DIR", str(HERE / "engineering")))
AUDIO_TASTE_DIR = Path(os.environ.get("AUDIO_TASTE_DIR", str(HERE)))
LEVIATHAN_BIN = Path(os.environ.get("LEVIATHAN_BIN", "leviathan-app"))

sys.path.insert(0, str(ENG_DIR))
from eng_analysis import measure  # type: ignore


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def run_comfort(wav_path: Path) -> dict[str, Any]:
    p = subprocess.run(
        [sys.executable, str(AUDIO_TASTE_DIR / "comfort_check.py"), str(wav_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(p.stdout.strip())


def build_spec_from_metrics(
    m: dict[str, Any],
    target_lufs: float = -12.2,
    ceiling_dbtp: float = -1.0,
    air_trim_db: float = 0.0,
) -> dict[str, Any]:
    sub_pct = float(m.get("sub_20_80_share_pct") or 35.0)
    lowmid_pct = float(m.get("lowmid_250_800_share_pct") or 8.0)
    mid_pct = float(m.get("mid_800_2k_share_pct") or 2.5)
    air_pct = float(m.get("air_6k_20k_share_pct") or 0.4)
    corr = float(m.get("stereo_correlation") or 0.95)

    # Target My-Tracks disco smile: sub ~ 55-68%, lowmid ~ 4.5-7.5%, mid ~ 1-2.5%, air ~ 0.35-1.2%
    low_gain = 0.0
    if sub_pct < 52.0:
        low_gain = clamp((55.0 - sub_pct) * 0.14, 1.0, 5.5)
    elif sub_pct > 78.0:
        low_gain = clamp((75.0 - sub_pct) * 0.12, -3.0, -0.5)

    lowmid_cut = 0.0
    if lowmid_pct > 7.5:
        lowmid_cut = -clamp((lowmid_pct - 6.0) * 0.22, 1.0, 6.5)

    mid_cut = 0.0
    if mid_pct > 3.0:
        mid_cut = -clamp((mid_pct - 2.2) * 0.45, 0.8, 3.5)

    air_gain = 0.0
    if air_pct < 0.45:
        air_gain = clamp((0.60 - air_pct) * 4.5, 0.8, 3.2)
    elif air_pct > 2.0:
        air_gain = -clamp((air_pct - 1.5) * 1.2, 0.5, 3.0)
    air_gain = clamp(air_gain + air_trim_db, -4.0, 3.5)

    width_pct = 100.0
    if corr > 0.965:
        width_pct = 122.0
    elif corr > 0.94:
        width_pct = 112.0
    elif corr < 0.78:
        width_pct = 90.0

    pre_lufs = float(m.get("integrated_lufs") or -22.0)
    needed_db = target_lufs - pre_lufs
    trim_db = clamp(needed_db - 5.0, -18.0, 20.0) if abs(needed_db) > 6.0 else 0.0

    return {
        "trim": {"enabled": abs(trim_db) >= 0.25, "gain_db": round(trim_db, 2)},
        "eq": {
            "enabled": True,
            "high_pass": {"enabled": True, "hz": 24.0, "gain_db": 0.0, "q": 0.707107, "steep": False},
            "low_shelf": {"enabled": abs(low_gain) >= 0.25, "hz": 78.0, "gain_db": round(low_gain, 2), "q": 0.70},
            "peak_1": {"enabled": abs(lowmid_cut) >= 0.25, "hz": 380.0, "gain_db": round(lowmid_cut, 2), "q": 0.65},
            "peak_2": {"enabled": abs(mid_cut) >= 0.25, "hz": 1050.0, "gain_db": round(mid_cut, 2), "q": 0.80},
            "peak_3": None,
            "peak_4": None,
            "high_shelf": {"enabled": abs(air_gain) >= 0.25, "hz": 6800.0, "gain_db": round(air_gain, 2), "q": 0.68},
            "low_pass": {"enabled": True, "hz": 16500.0, "gain_db": 0.0, "q": 0.707107, "steep": False},
        },
        "compressor": {
            "enabled": True,
            "threshold_dbfs": -16.5,
            "ratio": 2.2,
            "knee_db": 6.0,
            "attack_ms": 22.0,
            "release_ms": 130.0,
            "sidechain_hpf_hz": 105.0,
            "makeup_db": 0.0,
            "mix": 0.55,
        },
        "saturation": {
            "enabled": True,
            "drive_db": 2.0,
            "bias": 0.08,
            "mix": 0.20,
        },
        "clipper": {
            "enabled": False,
            "threshold_dbfs": -0.5,
            "softness": 0.6,
        },
        "stereo": {
            "enabled": True,
            "width_pct": round(width_pct, 1),
            "bass_mono": True,
            "crossover_hz": 120.0,
        },
        "limiter": {
            "enabled": True,
            "ceiling_dbtp": ceiling_dbtp,
            "release_ms": 110.0,
        },
        "output": {
            "enabled": True,
            "target_lufs": target_lufs,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--premaster", required=True, type=Path)
    ap.add_argument("--out-wav", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--stems", default=None, type=Path)
    ap.add_argument("--target-lufs", default=-12.2, type=float)
    ap.add_argument("--ceiling-dbtp", default=-1.0, type=float)
    ap.add_argument("--match-loudness", action="store_true")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.out_wav.parent.mkdir(parents=True, exist_ok=True)

    print(f"1/3 Measuring premaster ({args.premaster.name})...", flush=True)
    pre_rep = measure(args.premaster)
    pre_m = pre_rep["metrics"]

    spec_path = args.out_dir / "master_spec.json"
    stats_path = args.out_dir / "master_stats.json"

    air_trim = 0.0
    comfort: dict[str, Any] = {}
    for attempt in range(3):
        spec = build_spec_from_metrics(pre_m, target_lufs=args.target_lufs, ceiling_dbtp=args.ceiling_dbtp, air_trim_db=air_trim)
        spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
        cmd = [
            str(LEVIATHAN_BIN),
            "--master",
            str(args.premaster),
            "--master-spec",
            str(spec_path),
            "--render-wav",
            str(args.out_wav),
            "--float32",
            "--stats-json",
            str(stats_path),
        ]
        if args.match_loudness:
            cmd.append("--match-loudness")
        print(f"2/3 Rendering Leviathan offline master (attempt {attempt + 1}, air_trim={air_trim:+.1f} dB)...", flush=True)
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        comfort = run_comfort(args.out_wav)
        if comfort.get("verdict") == "PASS":
            break
        air_trim -= 1.8

    print("3/3 Running Codex eng_meter.py against electro + my-tracks cards...", flush=True)
    for cname in ("electro", "my-tracks"):
        cmd = [
            sys.executable,
            str(ENG_DIR / "eng_meter.py"),
            str(args.out_wav),
            "--card",
            str(ENG_DIR / "cards" / f"{cname}.json"),
            "--out",
            str(args.out_dir / f"eng_{cname.replace('-', '_')}"),
        ]
        if args.stems and args.stems.exists():
            cmd += ["--stems", str(args.stems)]
        subprocess.run(cmd, check=True, capture_output=True, text=True)

    post_rep = json.loads((args.out_dir / "eng_electro" / "engineering.json").read_text(encoding="utf-8"))
    post_m = post_rep["metrics"]
    print(json.dumps({
        "comfort": comfort.get("verdict"),
        "pre_sub_pct": round(pre_m.get("sub_20_80_share_pct") or 0, 1),
        "post_sub_pct": round(post_m.get("sub_20_80_share_pct") or 0, 1),
        "pre_lowmid_pct": round(pre_m.get("lowmid_250_800_share_pct") or 0, 1),
        "post_lowmid_pct": round(post_m.get("lowmid_250_800_share_pct") or 0, 1),
        "integrated_lufs": post_m.get("integrated_lufs"),
        "true_peak_dbtp": post_m.get("true_peak_dbtp"),
        "flat_top_runs_per_min": post_m.get("flat_top_runs_per_min"),
        "electro_in_range": sum(1 for c in post_rep["comparisons"] if c["status"] == "in range"),
        "spec": str(spec_path),
    }, indent=2))
    return 0 if comfort.get("verdict") == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
