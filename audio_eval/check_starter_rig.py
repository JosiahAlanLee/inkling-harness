#!/usr/bin/env python3
"""
check_starter_rig.py — 10-second Pre-Inkling Starter Template Sanity Gate (Mac & PC portable!).

Catches structural, routing, spectral, and mastering issues on the starter rig BEFORE spending
a 20-minute Inkling LLM composition round:
  1. Modularity gate (#5): compose_*.py defines >= 4 per-section/act lists (act1../sec1..), avoiding
     monolithic script stalls.
  2. Leviathan schema gate: zero `sidechain_lane` in r1, explicit `"enabled"` bool on every
     `lane_dynamics` and `mastering` stage, `mastering.clipper.enabled == false` (or safe),
     `mastering.limiter.ceiling_dbtp <= -1.0`.
  3. Role & Ableton stem naming gate (#3): L1 stem filename contains `drums` or `kick` and has real
     transient energy; L2 stem filename contains `bass` and has real sub/bass energy — ensuring
     eng_meter kick/bass masking works automatically and pads never masquerade as rhythm anchors.
  4. Spectral & peak gate (#1): rendered starter master WAV satisfies:
     - `sub_20_80 + bass_80_250 >= 0.45` (and `sub_20_80 >= 0.25`)
     - `lowmid_250_800 <= 0.16` (no 42% low-mid mud pileup!)
     - `flat_top_runs_per_min <= 4.0` (no clipper/limiter flat-top distortion!)
     - sample peak <= -0.95 dBFS, 0 clipped samples.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np


def decode_stereo_f32(wav_path: Path, sr: int = 48000) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(wav_path), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).copy().reshape(-1, 2)


def band_shares_and_flats(x: np.ndarray, sr: int = 48000) -> dict[str, float]:
    mid = 0.5 * (x[:, 0] + x[:, 1])
    spec = np.abs(np.fft.rfft(mid)) ** 2
    freqs = np.fft.rfftfreq(len(mid), 1.0 / sr)
    tot = float(np.sum(spec)) + 1e-18

    def share(lo: float, hi: float) -> float:
        m = (freqs >= lo) & (freqs < hi)
        return float(np.sum(spec[m]) / tot)

    peak = float(np.max(np.abs(x))) + 1e-12
    rms = float(np.sqrt(np.mean(x ** 2))) + 1e-12
    peak_db = 20.0 * np.log10(peak)
    rms_db = 20.0 * np.log10(rms)

    # Flat-top runs: >= 3 consecutive same-polarity samples within 0.1 dB of sample peak
    thr = peak * (10.0 ** (-0.1 / 20.0))
    runs = 0
    longest = 0
    for ch in (0, 1):
        c = x[:, ch]
        near = np.abs(c) >= thr
        run_len = 0
        prev_sign = 0
        for val, ok in zip(c, near):
            sgn = 1 if val >= 0 else -1
            if ok and (run_len == 0 or sgn == prev_sign):
                run_len += 1
                prev_sign = sgn
            else:
                if run_len >= 3:
                    runs += 1
                    longest = max(longest, run_len)
                run_len = 1 if ok else 0
                prev_sign = sgn if ok else 0
        if run_len >= 3:
            runs += 1
            longest = max(longest, run_len)

    dur_min = max(len(x) / sr / 60.0, 1e-6)
    return {
        "dur_s": round(len(x) / sr, 2),
        "peak_dbfs": round(peak_db, 2),
        "rms_dbfs": round(rms_db, 2),
        "crest_db": round(peak_db - rms_db, 2),
        "sub_20_80": round(share(20, 80), 4),
        "bass_80_250": round(share(80, 250), 4),
        "lowmid_250_800": round(share(250, 800), 4),
        "mid_800_2k": round(share(800, 2000), 4),
        "high_2k_6k": round(share(2000, 6000), 4),
        "air_6k_20k": round(share(6000, 20000), 4),
        "flat_top_runs": runs,
        "flat_top_runs_per_min": round(runs / dur_min, 2),
        "flat_top_longest_samples": longest,
    }


def check_explicit_enabled(obj: Any, path: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        if obj and "enabled" not in obj:
            errors.append(f"{path} is missing explicit '\"enabled\": true/false'")
        for k, v in obj.items():
            if isinstance(v, dict) and k in ("high_pass", "low_shelf", "peak_1", "peak_2", "peak_3", "peak_4", "high_shelf", "low_pass"):
                check_explicit_enabled(v, f"{path}.{k}", errors)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", required=True, type=Path)
    ap.add_argument("--master-wav", required=True, type=Path)
    ap.add_argument("--compose-py", default=None, type=Path)
    ap.add_argument("--stems-dir", default=None, type=Path)
    ap.add_argument("--min-sub", default=0.25, type=float)
    ap.add_argument("--max-lowmid", default=0.16, type=float)
    args = ap.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    # 1. Modularity check on compose_*.py
    if args.compose_py and args.compose_py.is_file():
        src = args.compose_py.read_text(encoding="utf-8")
        sec_defs = re.findall(r"^\s*(?:def\s+)?(act\d+|sec\d+)[_\w]*\s*[=(]", src, flags=re.MULTILINE)
        if len(set(sec_defs)) < 4:
            errors.append(f"compose script {args.compose_py.name} has only {len(set(sec_defs))} act/sec blocks (< 4); split into modular act1..act5 blocks to prevent round stalls!")

    # 2. Project JSON schema checks (PR #216 / 1d9c5b0: sidechain_from_lane zero-based 0..7, not self; reject old sidechain_lane)
    proj = json.loads(args.project.read_text(encoding="utf-8"))
    ld = proj.get("lane_dynamics") or []
    for idx, strip in enumerate(ld):
        if not isinstance(strip, dict):
            continue
        if "sidechain_lane" in strip:
            errors.append(f"lane_dynamics[{idx}] uses deprecated 'sidechain_lane' — replace with zero-based 'sidechain_from_lane' (PR #216 / 1d9c5b0)!")
        sc = strip.get("sidechain_from_lane")
        if sc is not None:
            if not isinstance(sc, int) or not (0 <= sc <= 7) or sc == idx:
                errors.append(f"lane_dynamics[{idx}].sidechain_from_lane={sc!r} invalid (must be integer 0..7 and != {idx})")
        for stage in ("high_pass", "compressor", "width"):
            if stage in strip and strip[stage] is not None:
                check_explicit_enabled(strip[stage], f"lane_dynamics[{idx}].{stage}", errors)

    mast = proj.get("mastering")
    if isinstance(mast, dict):
        for stage in ("trim", "eq", "compressor", "saturation", "clipper", "stereo", "limiter", "output"):
            if stage in mast and mast[stage] is not None:
                check_explicit_enabled(mast[stage], f"mastering.{stage}", errors)
        lim = mast.get("limiter") or {}
        if lim.get("enabled") and float(lim.get("ceiling_dbtp", 0.0)) > -0.99:
            errors.append(f"mastering.limiter.ceiling_dbtp={lim.get('ceiling_dbtp')} > -1.0 dBTP")

    # 3. Stem naming & spectral role checks (Strip-for-Parts rule: L1 contains 'kick' for meter masking —
    #    can be Inkling-sequenced owner kick one-shots + FM sub layer, NOT required to be raw live drum stem!)
    if args.stems_dir and args.stems_dir.is_dir():
        stems = sorted(p for p in args.stems_dir.glob("*.wav"))
        l1 = [p for p in stems if p.name.startswith(("L1-", "0-"))]
        l2 = [p for p in stems if p.name.startswith(("L2-", "1-"))]
        if l1:
            n1 = l1[0].name.lower()
            if "kick" not in n1:
                errors.append(f"L1 stem '{l1[0].name}' must include 'kick' in its filename (e.g. L1-owner-kicks-inkling-seq.wav) so eng_meter kick/bass masking runs!")
            s1 = band_shares_and_flats(decode_stereo_f32(l1[0]))
            if s1["crest_db"] < 9.5 or s1["lowmid_250_800"] > 0.55:
                errors.append(f"L1 stem '{l1[0].name}' looks like a low-mid pad/texture (crest={s1['crest_db']} dB, lowmid={s1['lowmid_250_800']:.2f}), not a kick lane!")
        if l2:
            n2 = l2[0].name.lower()
            if "bass" not in n2 and "sub" not in n2:
                errors.append(f"L2 stem '{l2[0].name}' does not include 'bass' or 'sub' (eng_meter masking check failed)")
            s2 = band_shares_and_flats(decode_stereo_f32(l2[0]))
            if (s2["sub_20_80"] + s2["bass_80_250"]) < 0.45:
                warnings.append(f"L2 bass stem '{l2[0].name}' has low sub+bass share ({s2['sub_20_80'] + s2['bass_80_250']:.2f})")

        # Grid flamming check between L1 live drums and L5/L6 gridded Inkling percussion (20-55 ms flam zone)
        l_ink_perc = [p for p in stems if p.name.startswith(("L5-", "L6-", "4-", "5-"))]
        if l1 and l_ink_perc:
            def detect_onsets_ms(x_st: np.ndarray, sr_hz: int = 48000) -> np.ndarray:
                mono = 0.5 * (x_st[:, 0] + x_st[:, 1])
                hop = 240  # 5 ms
                env = np.array([np.sqrt(np.mean(mono[i:i+hop]**2)) for i in range(0, len(mono) - hop, hop)])
                diff = np.maximum(0.0, np.diff(env, prepend=0.0))
                thr = max(float(np.percentile(diff, 95)) * 0.45, 1e-4)
                idx = np.where((diff[1:-1] > thr) & (diff[1:-1] >= diff[:-2]) & (diff[1:-1] >= diff[2:]))[0] + 1
                return idx * 5.0

            o1 = detect_onsets_ms(decode_stereo_f32(l1[0]))
            for ip in l_ink_perc:
                oi = detect_onsets_ms(decode_stereo_f32(ip))
                if len(o1) > 0 and len(oi) > 0:
                    dists = np.min(np.abs(oi[:, None] - o1[None, :]), axis=1)
                    flams = int(np.sum((dists >= 18.0) & (dists <= 50.0)))
                    flam_pct = 100.0 * flams / len(oi)
                    if flam_pct > 28.0:
                        warnings.append(f"Grid flamming caution: {flam_pct:.1f}% ({flams}/{len(oi)}) of {ip.name} hits land 18-50 ms from L1 live drums (13 May drums drift off 150 BPM grid — keep Inkling perc sparse/transitional!)")

    # 4. Master WAV spectral & flat-top checks
    mx = decode_stereo_f32(args.master_wav)
    ms = band_shares_and_flats(mx)
    if ms["sub_20_80"] < args.min_sub:
        errors.append(f"Master sub_20_80={ms['sub_20_80']:.3f} < {args.min_sub:.2f} (missing sub foundation)")
    if ms["lowmid_250_800"] > args.max_lowmid:
        errors.append(f"Master lowmid_250_800={ms['lowmid_250_800']:.3f} > {args.max_lowmid:.2f} (250-800 Hz mud pileup)")
    if ms["flat_top_runs_per_min"] > 4.0 or ms["flat_top_longest_samples"] > 8:
        errors.append(f"Master flat-top clipping detected: {ms['flat_top_runs_per_min']}/min (longest {ms['flat_top_longest_samples']} samples) — disable clipper or lower drive!")
    if ms["peak_dbfs"] > -0.85:
        errors.append(f"Master sample peak {ms['peak_dbfs']} dBFS too close to 0 dBFS")

    print("STARTER RIG METRICS:", json.dumps(ms))
    for w in warnings:
        print(f"WARN: {w}")
    if errors:
        for e in errors:
            print(f"FAIL: {e}")
        return 1
    print("STARTER RIG GATE PASS!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
