#!/usr/bin/env python3
"""Canonical LRA-preserving mastering & full Policy 113 / Hand-Percussion / Leviathan --validate audit CLI.

Features:
- Tier 0 (transparent gain + true-peak limiter, ZERO extra compressor) tried FIRST when raw Peak allows,
  falling back cleanly to Tier 1 (peak-tame-9) -> Tier 2 (peak-tame-12) -> Tier 3 (2-stage-15/10).
- Optional SessionProfile JSON validation (--profile profiles/booka_perlon.json) for BPM, swing, duration, dt_kicks.
- Full Brief 128 living hand-percussion verification, Policy 113 --stems check, Welch 6-7 kHz PSD,
  leviathan-app --validate --json, self-contained take-NNNN-meta/, and 0-symlink enforcement.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from scipy.io import wavfile
from scipy.signal import welch

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import etude
import hear
import session_profile as sp


def ebur128(audio_path: pathlib.Path) -> dict[str, float]:
    r = subprocess.run(
        [hear.FFMPEG, "-i", str(audio_path), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    summ = r.stderr.split("Summary:")[-1]
    out: dict[str, float] = {}
    for line in summ.splitlines():
        s = line.strip()
        if s.startswith("I:"):
            out["I"] = float(s.split()[1])
        elif s.startswith("LRA:"):
            out["LRA"] = float(s.split()[1])
        elif s.startswith("Peak:"):
            out["TP"] = float(s.split()[1])
    return out


def _run_master_chain(src_flac: pathlib.Path, out_wav: pathlib.Path,
                      tier: int = 0, target_lufs: float = -13.50,
                      target_tp: float = -1.90, warm_lp: bool = False):
    limit_lin = 10.0 ** ((target_tp - 0.04) / 20.0)
    lp_prefix = "lowpass=f=4500:poles=2," if warm_lp else ""
    base_ebu = ebur128(src_flac)
    gain_db = target_lufs - base_ebu["I"]
    best = None
    for _ in range(6):
        if tier == 0:
            af = (
                f"{lp_prefix}"
                f"volume={gain_db:+.3f}dB,"
                f"alimiter=level_in=1:level_out=1:limit={limit_lin:.5f}:level=0:attack=5:release=80:asc=1:asc_level=0.7"
            )
        elif tier == 1:
            af = (
                f"{lp_prefix}"
                f"acompressor=threshold=-9dB:ratio=3.0:attack=1:release=40:knee=6:makeup=1.0,"
                f"volume={gain_db:+.3f}dB,"
                f"alimiter=level_in=1:level_out=1:limit={limit_lin:.5f}:level=0:attack=5:release=80:asc=1:asc_level=0.7"
            )
        elif tier == 2:
            af = (
                f"{lp_prefix}"
                f"acompressor=threshold=-12dB:ratio=3.2:attack=1:release=45:knee=7:makeup=1.0,"
                f"volume={gain_db:+.3f}dB,"
                f"alimiter=level_in=1:level_out=1:limit={limit_lin:.5f}:level=0:attack=5:release=80:asc=1:asc_level=0.7"
            )
        else:
            af = (
                f"{lp_prefix}"
                f"acompressor=threshold=-15dB:ratio=3.0:attack=2:release=55:knee=8:makeup=1.0,"
                f"acompressor=threshold=-10dB:ratio=2.8:attack=1:release=40:knee=7:makeup=1.0,"
                f"volume={gain_db:+.3f}dB,"
                f"alimiter=level_in=1:level_out=1:limit={limit_lin:.5f}:level=0:attack=5:release=80:asc=1:asc_level=0.7"
            )
        subprocess.run(
            [hear.FFMPEG, "-y", "-i", str(src_flac), "-af", af, "-c:a", "pcm_s24le", "-ar", "48000", str(out_wav)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        ebu = ebur128(out_wav)
        prof = hear.profile(out_wav)
        err = target_lufs - ebu["I"]
        best = (ebu, prof)
        if abs(err) <= 0.04 and ebu["TP"] <= (target_tp + 0.04):
            break
        gain_db += err
    return best


def master_to_target(src_flac: pathlib.Path, out_wav: pathlib.Path, out_flac: pathlib.Path,
                     target_lufs: float = -13.50, target_tp: float = -1.90,
                     warm_lp: bool = False, allow_tier0: bool = True):
    raw_ebu = ebur128(src_flac)
    tier_names = {0: "transparent-t0", 1: "peak-tame-9", 2: "peak-tame-12", 3: "2-stage-15/10"}
    # Try Tier 0 (pure gain + true-peak limiter) first when raw peak leaves headroom (<= -2.5 dBTP)
    # or even generally as long as flat/m stays < 0.8 and TP stays clean!
    tiers = (0, 1, 2, 3) if allow_tier0 else (1, 2, 3)
    ebu, prof, chain_mode = None, None, None
    for t in tiers:
        if t == 0 and raw_ebu.get("TP", 0.0) > -2.20:
            continue
        ebu, prof = _run_master_chain(src_flac, out_wav, tier=t, target_lufs=target_lufs,
                                      target_tp=target_tp, warm_lp=warm_lp)
        chain_mode = tier_names[t] + ("+lp4.5k" if warm_lp else "")
        flat_ok = float(prof.get("flat_top_runs_per_min", 99.0)) < (0.6 if t == 0 else 1.0)
        if flat_ok and ebu["TP"] <= (target_tp + 0.04) and abs(ebu["I"] - target_lufs) <= 0.12:
            break
    subprocess.run(
        [hear.FFMPEG, "-y", "-i", str(out_wav), "-c:a", "flac", "-sample_fmt", "s32", "-ar", "48000", str(out_flac)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return ebur128(out_flac), raw_ebu, prof, chain_mode


def welch_metrics(wav_path: pathlib.Path):
    sr, data = wavfile.read(str(wav_path))
    if data.dtype.kind in ("i", "u"):
        x = data.astype(np.float64) / float(np.iinfo(data.dtype).max)
    else:
        x = data.astype(np.float64)
    if x.ndim == 2:
        mono = 0.5 * (x[:, 0] + x[:, 1])
        side = 0.5 * (x[:, 0] - x[:, 1])
        sm = float(np.sqrt(np.mean(side ** 2)) / max(np.sqrt(np.mean(mono ** 2)), 1e-12))
    else:
        mono = x
        sm = 0.0
    sec_len = len(mono) / float(sr)
    f, psd = welch(mono, fs=sr, nperseg=min(8192, len(mono)))
    tot = float(np.trapezoid(psd, f))
    m67 = (f >= 6000.0) & (f <= 7000.0)
    m_sub = (f >= 20.0) & (f <= 160.0)
    m_mid = (f >= 400.0) & (f <= 4000.0)
    w67 = float(np.trapezoid(psd[m67], f[m67])) / max(tot, 1e-20) * 100.0
    sub160 = float(np.trapezoid(psd[m_sub], f[m_sub])) / max(tot, 1e-20) * 100.0
    mid4k = float(np.trapezoid(psd[m_mid], f[m_mid])) / max(tot, 1e-20) * 100.0
    return sec_len, w67, sm, sub160, mid4k


def audit_project_structure(proj: dict, spec: dict, profile: dict | None = None) -> dict:
    ps = proj.get("patch_studio") or (proj.get("instruments") or {}).get("patch_studio") or {}
    nodes = ps.get("nodes") or []
    cables = ps.get("cables") or []
    bessel_nodes = [n for n in nodes if (n.get("module") or {}).get("type") == "bessel_membrane"]
    beater_nodes = [n for n in nodes if (n.get("module") or {}).get("type") == "beater_impulse"]
    seance_nodes = [n for n in nodes if (n.get("module") or {}).get("type") == "seance"]
    snare_wires = [((n.get("module") or {}).get("params") or {}).get("snare_wire", 0.0) for n in bessel_nodes]
    bessel_hzs = [(n.get("module") or {}).get("base_hz", 0.0) for n in bessel_nodes]
    seance_seeds = [(n.get("module") or {}).get("seed", 0) for n in seance_nodes]
    mod_types = sorted({(n.get("module") or {}).get("type", "") for n in nodes})

    bm_ids = {n["id"] for n in bessel_nodes}
    bi_ids = {n["id"] for n in beater_nodes}
    drum_out_ok = any(
        c["source"].get("kind") == "node_out" and c["source"].get("node_id") in bi_ids and c["source"].get("port") == 0
        and c["dest"].get("kind") == "node_in" and c["dest"].get("node_id") in bm_ids and c["dest"].get("port") == 0
        for c in cables
    )
    vel_bi_ok = any(
        c["source"].get("kind") == "lane_vel" and c["dest"].get("kind") == "node_in"
        and c["dest"].get("node_id") in bi_ids and c["dest"].get("port") == 2
        for c in cables
    )
    vel_sr_ok = any(
        c["source"].get("kind") == "lane_vel" and c["dest"].get("kind") == "node_in"
        and c["dest"].get("node_id") in bm_ids and c["dest"].get("port") == 3
        for c in cables
    )
    vel_ag_ok = any(
        c["source"].get("kind") == "lane_vel" and c["dest"].get("kind") == "node_in"
        and c["dest"].get("node_id") in bm_ids and c["dest"].get("port") == 4
        for c in cables
    )
    center_out_ok = any(
        c["source"].get("kind") == "node_out" and c["source"].get("node_id") in bm_ids and c["source"].get("port") == 1
        and c["dest"].get("kind") == "lane_audio_return"
        for c in cables
    )

    lanes_spec = spec.get("lanes") or []
    slugs = [l.get("machine") for l in lanes_spec if isinstance(l, dict)]
    ban_list = ((profile or {}).get("house_rules") or {}).get("ban_machines") or ["studio_hats", "perc", "horror_drums", "thing_drums"]
    has_banned = any(s in ban_list for s in slugs)
    has_fmperc = ("fmperc" in slugs)

    roles, kick_i, bass_i, _, _, mid_is = etude._infer_roles(lanes_spec)
    ldyn = proj.get("lane_dynamics") or (proj.get("instruments") or {}).get("lane_dynamics") or []
    perc_comp_on = []
    for i, r in enumerate(roles):
        if i != kick_i and r in ("snare", "toms", "hats") and i < len(ldyn):
            if ((ldyn[i] or {}).get("compressor") or {}).get("enabled"):
                perc_comp_on.append(i)

    sw_lo, sw_hi = (profile["swing_range"] if profile else (0.500, 0.620))
    pats = proj.get("patterns") or []
    swings = [p.get("swing") for p in pats]
    all_swing_ok = all(isinstance(sv, (int, float)) and sw_lo <= sv <= sw_hi for sv in swings)

    spec_n = etude._normalize_spec(spec)
    secs, chain = etude._song(spec_n["song"], int(spec_n.get("rows", 64)), spec_n.get("rate", "OneX"))
    k_gap_min = sp.kick_min_gap_steps(profile) if profile else 4
    mel_midis, l2_vels, l2_midis, l3_midis = [], [], [], []
    l3_locks, kb_overlaps, dt_kicks = 0, 0, 0
    for c in chain:
        sec = secs[c]
        r = int(sec["rows"])
        notes = sec.get("notes") or {}
        k_rows = set()
        if kick_i is not None and str(kick_i) in notes:
            evs = etude._expand_notes(notes[str(kick_i)], r, slug=slugs[kick_i], is_kick=True)
            k_rows = {int(n["row"] if isinstance(n, dict) else n[0]) for n in evs}
            if k_gap_min > 0:
                ks = sorted(k_rows)
                if len(ks) >= 2:
                    for a, b in zip(ks, ks[1:]):
                        if (b - a) < k_gap_min:
                            dt_kicks += 1
                    if (r - ks[-1] + ks[0]) < k_gap_min:
                        dt_kicks += 1
        if bass_i is not None and str(bass_i) in notes:
            bevs = etude._expand_notes(notes[str(bass_i)], r, slug=slugs[bass_i], is_kick=False)
            b_rows = {int(n["row"] if isinstance(n, dict) else n[0]) for n in bevs}
            kb_overlaps += len(k_rows & b_rows)
        if "2" in notes:
            for n in etude._expand_notes(notes["2"], r, slug=slugs[2], is_kick=False):
                v = n[2] if isinstance(n, list) and len(n) > 2 else (n.get("vel", n.get("velocity", 100)) if isinstance(n, dict) else 100)
                m = n[1] if isinstance(n, list) and len(n) > 1 else (n.get("midi", 60) if isinstance(n, dict) else 60)
                l2_vels.append(int(v))
                l2_midis.append(int(m))
        if "3" in notes:
            for n in etude._expand_notes(notes["3"], r, slug=slugs[3], is_kick=False):
                if isinstance(n, dict) and n.get("lock"):
                    l3_locks += 1
                m = n[1] if isinstance(n, list) and len(n) > 1 else (n.get("midi", 60) if isinstance(n, dict) else 60)
                l3_midis.append(int(m))
        for mi in mid_is:
            if str(mi) in notes:
                for n in etude._expand_notes(notes[str(mi)], r, slug=slugs[mi], is_kick=False):
                    m = int(n.get("midi", 60) if isinstance(n, dict) else (n[1] if len(n) > 1 else 60))
                    mel_midis.append(m)

    l2_ms = sorted(l2_midis)
    shrill_pct = 100.0 * sum(1 for m in mel_midis if m >= 73) / max(1, len(mel_midis))
    air_cut = None
    if len(lanes_spec) > 3 and lanes_spec[3].get("machine") == "air":
        lps = proj.get("lane_patches") or []
        if len(lps) > 3 and lps[3].get("params"):
            air_cut = round(float(lps[3]["params"][2]), 3)

    return {
        "nodes": len(nodes),
        "mod_types": mod_types,
        "bessel": len(bessel_nodes) > 0,
        "bessel_hz": bessel_hzs[0] if bessel_hzs else None,
        "snare_wire": max(snare_wires) if snare_wires else None,
        "drum_out_ok": drum_out_ok,
        "vel_3x_ok": (vel_bi_ok and vel_sr_ok and vel_ag_ok),
        "center_out_ok": center_out_ok,
        "l2_vel_range": f"{min(l2_vels)}-{max(l2_vels)}" if l2_vels else "none",
        "l2_vel_span": (max(l2_vels) - min(l2_vels)) if l2_vels else 0,
        "l2_med_midi": l2_ms[len(l2_ms) // 2] if l2_ms else None,
        "l3_machine": slugs[3] if len(slugs) > 3 else None,
        "l3_locks": l3_locks,
        "l3_midi_range": f"{min(l3_midis)}-{max(l3_midis)}" if l3_midis else "none",
        "air_cutoff": air_cut,
        "seance_seeds": seance_seeds,
        "has_banned": has_banned,
        "has_fmperc": has_fmperc,
        "perc_comp_on": perc_comp_on,
        "all_swing_ok": all_swing_ok,
        "swing": swings[0] if swings else None,
        "kb_overlaps": kb_overlaps,
        "dt_kicks": dt_kicks,
        "midi_range": f"{min(mel_midis)}-{max(mel_midis)}" if mel_midis else "none",
        "shrill_pct": round(shrill_pct, 2),
        "sections_count": len(secs),
    }


def _find_peak_pattern(room_dir: pathlib.Path, take_id: int) -> int:
    log_p = room_dir / "log.jsonl"
    if log_p.is_file():
        for line in reversed(log_p.read_text().splitlines()):
            if f'"take": {take_id}' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("take") == take_id and isinstance(d.get("stems_rms"), dict) and "peak_pattern" in d["stems_rms"]:
                return int(d["stems_rms"]["peak_pattern"])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Master and audit Inkling takes to -13.50 LUFS / -1.90 dBTP 24-bit/48 kHz FLAC")
    ap.add_argument("--takes", required=True, help="Comma-separated take numbers (e.g. 4282,4289,4287,4288,4293)")
    ap.add_argument("--out", required=True, help="Output batch directory")
    ap.add_argument("--profile", default="", help="Optional SessionProfile name or path (e.g. booka_perlon)")
    ap.add_argument("--room", default=str(HERE / "room"))
    ap.add_argument("--listen", default=str(HERE / "listen" / "long"))
    ap.add_argument("--lev", default=str(etude.LEV))
    ap.add_argument("--target-lufs", type=float, default=-13.50)
    ap.add_argument("--target-tp", type=float, default=-1.90)
    ap.add_argument("--no-tier0", action="store_true", help="Skip Tier 0 transparent chain and start at Tier 1 (peak-tame-9)")
    ap.add_argument("--json-out", default="", help="Optional path to write full JSON audit summary")
    args = ap.parse_args()

    profile = sp.load_profile(args.profile) if args.profile else None
    room_dir = pathlib.Path(args.room)
    listen_dir = pathlib.Path(args.listen)
    out_dir = pathlib.Path(args.out)
    lev_bin = pathlib.Path(args.lev)
    take_ids = [int(t.strip()) for t in args.takes.split(",") if t.strip()]

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    tmp_dir = pathlib.Path(tempfile.mkdtemp(prefix="master_audit_"))

    results = []
    any_err = False
    try:
        for take_id in take_ids:
            print(f"\n=== PROCESSING take-{take_id:04d} ===", flush=True)
            src_dir = room_dir / "takes" / f"{take_id:04d}"
            src_flac = listen_dir / f"take-{take_id:04d}.flac"
            etude_wrap = json.loads((src_dir / "etude.json").read_text())
            spec = etude_wrap["etude"]
            proj = json.loads((src_dir / "project.leviathan.json").read_text())
            probe = json.loads((src_dir / "probe.json").read_text())
            peak_pat = _find_peak_pattern(room_dir, take_id)

            t_tmp = tmp_dir / f"take-{take_id:04d}"
            t_tmp.mkdir(parents=True)
            out_wav = t_tmp / f"take-{take_id:04d}.wav"
            flac_out = out_dir / f"take-{take_id:04d}.flac"

            flac_ebu, raw_ebu, prof, chain_mode = master_to_target(
                src_flac, out_wav, flac_out,
                target_lufs=args.target_lufs, target_tp=args.target_tp,
                allow_tier0=not args.no_tier0,
            )
            sec_len, w67, sm, sub160, mid4k = welch_metrics(out_wav)
            if w67 >= 0.01:
                flac_ebu, raw_ebu, prof, chain_mode = master_to_target(
                    src_flac, out_wav, flac_out,
                    target_lufs=args.target_lufs, target_tp=args.target_tp,
                    warm_lp=True, allow_tier0=not args.no_tier0,
                )
                sec_len, w67, sm, sub160, mid4k = welch_metrics(out_wav)

            struct = audit_project_structure(proj, spec, profile=profile)
            meta_dir = out_dir / f"take-{take_id:04d}-meta"
            meta_dir.mkdir(parents=True)
            (meta_dir / "etude.json").write_text(json.dumps(etude_wrap, indent=1))
            (meta_dir / "project.leviathan.json").write_text(json.dumps(proj))
            (meta_dir / "probe.json").write_text(json.dumps(probe, indent=1))

            val = subprocess.run([str(lev_bin), "--validate", str(meta_dir / "project.leviathan.json"), "--json"],
                                 capture_output=True, text=True)
            val_ok = (val.returncode == 0)

            p_st = json.loads(json.dumps(proj))
            p_st["current_pattern"] = peak_pat
            pj_st = t_tmp / "stems_proj.leviathan.json"
            pj_st.write_text(json.dumps(p_st))
            st = etude.measure_stems(pj_st, t_tmp, peak_pattern=peak_pat)
            assert st.get("ok"), f"stems failed: {st}"

            s_k, s_a, s_b, s_c, s_d = st["direct"], st["group_a"], st["group_b"], st["group_c"], st["group_d"]
            s_dl, s_fx, s_ir, s_wet = st["delay_return"], st["fx_return"], st["convolution_return"], st["wet_combined"]

            res = {
                "take": take_id,
                "expect": etude_wrap.get("expect", ""),
                "expect_sanity": etude.check_expect_sanity(etude_wrap.get("expect", ""), spec),
                "chain_mode": chain_mode,
                "validate_ok": val_ok,
                "bpm": spec.get("bpm"),
                "swing": struct["swing"],
                "lanes": [l["machine"] for l in spec["lanes"]],
                "seconds": round(sec_len, 1),
                "raw_I": raw_ebu.get("I"),
                "raw_LRA": raw_ebu.get("LRA"),
                "raw_TP": raw_ebu.get("TP"),
                "I": flac_ebu["I"],
                "LRA": flac_ebu["LRA"],
                "TP": flac_ebu["TP"],
                "flat_pm": round(float(prof.get("flat_top_runs_per_min", 0.0)), 2),
                "crest": round(float(prof.get("crest_db", 0.0)), 2),
                "welch_6_7k_pct": round(w67, 5),
                "sub160_pct": round(sub160, 1),
                "mid4k_pct": round(mid4k, 1),
                "corr": round(float(prof.get("correlation", 0.0)), 3),
                "sm": round(sm, 3),
                "struct": struct,
                "peak_pat": peak_pat,
                "stems": {
                    "direct": round(s_k, 2), "group_a": round(s_a, 2), "group_b": round(s_b, 2),
                    "group_c": round(s_c, 2), "group_d": round(s_d, 2),
                    "delay_return": round(s_dl, 2), "fx_return": round(s_fx, 2),
                    "ir_return": round(s_ir, 2), "wet_combined": round(s_wet, 2),
                    "K_A": round(s_k - s_a, 2), "K_B": round(s_k - s_b, 2), "K_C": round(s_k - s_c, 2),
                    "B_C": round(s_b - s_c, 2), "Wet_C": round(s_wet - s_c, 2),
                },
            }

            min_s = float(profile["min_seconds"]) if profile else 210.0
            bpm_lo, bpm_hi = (profile["bpm_range"] if profile else (68.0, 155.0))
            dt_max = int(profile.get("dt_kicks_max", 0)) if profile else 0
            errs = []
            if not val_ok: errs.append("validate failed")
            if res["seconds"] < min_s: errs.append(f"short {res['seconds']}")
            if not (bpm_lo <= float(res["bpm"]) <= bpm_hi): errs.append(f"bpm {res['bpm']}")
            if abs(res["I"] - args.target_lufs) > 0.15: errs.append(f"LUFS {res['I']}")
            if res["TP"] > (args.target_tp + 0.10): errs.append(f"TP {res['TP']}")
            if res["flat_pm"] >= 1.5: errs.append(f"flat {res['flat_pm']}")
            if res["welch_6_7k_pct"] >= 0.01: errs.append(f"w67 {res['welch_6_7k_pct']}")
            if abs(res["stems"]["K_A"]) > 5.0: errs.append(f"K-A {res['stems']['K_A']}")
            if res["stems"]["K_B"] < 10.0: errs.append(f"K-B {res['stems']['K_B']}")
            if res["stems"]["K_C"] < 14.0: errs.append(f"K-C {res['stems']['K_C']}")
            if res["stems"]["B_C"] < 4.5: errs.append(f"B-C {res['stems']['B_C']}")
            if res["stems"]["Wet_C"] < 8.0: errs.append(f"Wet-C {res['stems']['Wet_C']}")
            if res["stems"]["fx_return"] < -45.0: errs.append(f"fx {res['stems']['fx_return']}")
            if not struct["bessel"]: errs.append("no bessel")
            if struct["bessel_hz"] is None or struct["bessel_hz"] > 135.0: errs.append(f"hz {struct['bessel_hz']}")
            if struct["snare_wire"] != 0.0: errs.append(f"snare_wire {struct['snare_wire']}")
            if not struct["drum_out_ok"]: errs.append("not drum_out port 0")
            if not struct["vel_3x_ok"]: errs.append("missing 3x lane_vel")
            if not struct["center_out_ok"]: errs.append("not center port 1")
            if struct["l2_vel_span"] < 55: errs.append(f"l2 vel span {struct['l2_vel_span']}")
            if struct["l2_med_midi"] is None or struct["l2_med_midi"] > 58: errs.append(f"l2 med {struct['l2_med_midi']}")
            if struct["l3_locks"] < 4: errs.append(f"l3 locks {struct['l3_locks']}")
            if struct["has_fmperc"]: errs.append("has fmperc")
            if struct["air_cutoff"] is not None and struct["air_cutoff"] >= 0.34: errs.append(f"air cut {struct['air_cutoff']}")
            if struct["perc_comp_on"]: errs.append(f"perc_comp_on {struct['perc_comp_on']}")
            if struct["has_banned"]: errs.append("banned machine")
            if struct["nodes"] > 16: errs.append(f"nodes {struct['nodes']}")
            if any(sd >= 1000 for sd in struct["seance_seeds"]): errs.append(f"seance seed {struct['seance_seeds']}")
            if struct["kb_overlaps"] > 0: errs.append(f"kb_overlaps {struct['kb_overlaps']}")
            if struct["dt_kicks"] > dt_max: errs.append(f"dt_kicks {struct['dt_kicks']}")
            if not struct["all_swing_ok"]: errs.append(f"swing {struct['swing']}")
            res["audit_errs"] = errs
            if errs:
                any_err = True
            results.append(res)
            print(
                f"  take-{take_id:04d} [{chain_mode}] val={val_ok}: {res['seconds']:.1f}s | "
                f"I={res['I']:.2f} LRA={res['LRA']:.1f} (raw {res['raw_LRA']:.1f}) TP={res['TP']:.2f} flat={res['flat_pm']:.2f}/m | "
                f"w67={res['welch_6_7k_pct']:.5f}% | hz={struct['bessel_hz']} span={struct['l2_vel_span']} locks={struct['l3_locks']} | "
                f"K-A={res['stems']['K_A']:+.2f} K-B={res['stems']['K_B']:+.2f} K-C={res['stems']['K_C']:+.2f} "
                f"B-C={res['stems']['B_C']:+.2f} Wet-C={res['stems']['Wet_C']:+.2f} fx={res['stems']['fx_return']:.1f} | errs={errs}",
                flush=True,
            )

        symlinks = []
        total_bytes = 0
        for root, dirs, files in os.walk(out_dir):
            for nm in dirs + files:
                fp = pathlib.Path(root) / nm
                if fp.is_symlink():
                    symlinks.append(str(fp))
                elif fp.is_file():
                    total_bytes += fp.stat().st_size

        summary = {"profile": profile["name"] if profile else None, "total_mb": round(total_bytes / (1024 * 1024), 1),
                   "symlinks": len(symlinks), "results": results}
        if args.json_out:
            pathlib.Path(args.json_out).write_text(json.dumps(summary, indent=2))
        print(f"\nALL DONE! total_mb={summary['total_mb']} MB, symlinks={summary['symlinks']}, errors={any_err}", flush=True)
        return 1 if (any_err or symlinks) else 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
