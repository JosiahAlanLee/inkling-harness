#!/usr/bin/env python3
"""
eval_inkling_round.py — Complete PC audio-engineering + MERT evaluation for an Inkling round.

Outputs to OUT_DIR:
  - X_renders.npy      ([W, 8, 1024] float16 MERT-v1-330M embeddings, exact listen_feats.py recipe)
  - renders.jsonl      (matching metadata rows for Mac listen.py)
  - taste.json         (taste.py vs reference audio archive)
  - comfort.json       (comfort_check.py spectral comfort gate on master)
  - mix_metrics.json   (EBU R128 LUFS, LRA, TP, RMS, crest, stereo corr/side-mid, 6-band FFT, 30s arc)
  - stem_analysis.json (per-lane RMS/peak/crest/side-mid/6-band FFT + comfort_check verdict)
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np

os.environ.setdefault("HF_HUB_OFFLINE", "1")
HERE = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", os.environ.get("INKLING_HF_HOME", str(HERE / "models/hf")))

AUDIO_TASTE_DIR = Path(os.environ.get("AUDIO_TASTE_DIR", str(HERE / "taste")))
COMFORT_SCRIPT = Path(os.environ.get("COMFORT_CHECK_BIN", str(HERE / "comfort_check.py")))
PROFILES_DIR = Path(os.environ.get("INKLING_PROFILES_DIR", str(HERE / "profiles")))
DEFAULT_MODEL_DIR = Path(os.environ.get("INKLING_TASTE_MODEL_DIR", str(HERE / "taste-models")))
ENG_DIR = Path(os.environ.get("INKLING_ENG_DIR", str(HERE / "engineering")))
LEVIATHAN_BIN = Path(os.environ.get("LEVIATHAN_BIN", "leviathan-app"))
FFMPEG_TIMEOUT_S = float(os.environ.get("INKLING_FFMPEG_TIMEOUT", "120"))
SUBPROC_TIMEOUT_S = float(os.environ.get("INKLING_EVAL_TIMEOUT", "300"))


def resolve_mert_device(requested: str | None = None) -> tuple[str, Any]:
    """Select CUDA, Apple Silicon MPS, or CPU safely without hardcoding CUDA."""
    import torch

    choice = (requested or os.environ.get("INKLING_MERT_DEVICE") or "auto").strip().lower()
    if choice == "auto":
        if torch.cuda.is_available():
            return "cuda", torch.float16
        mps = getattr(torch.backends, "mps", None)
        if mps is not None and mps.is_available():
            return "mps", torch.float32
        return "cpu", torch.float32
    if choice == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("INKLING_MERT_DEVICE=cuda requested, but CUDA is unavailable")
        return "cuda", torch.float16
    if choice == "mps":
        mps = getattr(torch.backends, "mps", None)
        if mps is None or not mps.is_available():
            raise RuntimeError("INKLING_MERT_DEVICE=mps requested, but MPS is unavailable")
        return "mps", torch.float32
    return "cpu", torch.float32


def decode_stereo_f32(wav_path: Path, sr_out: int | None = None) -> tuple[np.ndarray, int]:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(wav_path), "-ac", "2"]
    if sr_out is not None:
        cmd += ["-ar", str(sr_out)]
    cmd += ["-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT_S).stdout
    if sr_out is None:
        p = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate", "-of", "default=nw=1:nk=1", str(wav_path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=FFMPEG_TIMEOUT_S,
        )
        sr = int(p.stdout.strip())
    else:
        sr = sr_out
    x = np.frombuffer(raw, dtype=np.float32).copy().reshape(-1, 2)
    return x, sr


def decode_mono_24k(wav_path: Path) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(wav_path), "-ac", "1", "-ar", "24000", "-f", "f32le", "-"],
        capture_output=True,
        check=True,
        timeout=FFMPEG_TIMEOUT_S,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def ebur128_stats(wav_path: Path) -> dict[str, Any]:
    try:
        p = subprocess.run(
            ["ffmpeg", "-nostdin", "-i", str(wav_path), "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=FFMPEG_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return {"error": f"ffmpeg ebur128 timed out after {FFMPEG_TIMEOUT_S:.0f}s"}
    if p.returncode != 0:
        return {"error": f"ffmpeg ebur128 failed (rc={p.returncode}): {p.stderr.strip()[-300:]}"}
    txt = p.stderr
    def grab(pat: str) -> float | None:
        m = re.findall(pat, txt)
        return float(m[-1]) if m else None
    return {
        "integrated_lufs": grab(r"I:\s*([-+]?\d+(?:\.\d+)?)\s*LUFS"),
        "lra_lu": grab(r"LRA:\s*([-+]?\d+(?:\.\d+)?)\s*LU"),
        "true_peak_dbfs": grab(r"Peak:\s*([-+]?\d+(?:\.\d+)?)\s*dBFS"),
    }


def spectral_mix_stats(x: np.ndarray, sr: int) -> dict[str, Any]:
    peak = float(np.max(np.abs(x))) + 1e-12
    rms = float(np.sqrt(np.mean(x ** 2))) + 1e-12
    peak_db = 20.0 * np.log10(peak)
    rms_db = 20.0 * np.log10(rms)
    mid = 0.5 * (x[:, 0] + x[:, 1])
    side = 0.5 * (x[:, 0] - x[:, 1])
    sm = float(np.sqrt(np.mean(side ** 2)) / (np.sqrt(np.mean(mid ** 2)) + 1e-12))
    l_std = float(np.std(x[:, 0])) + 1e-12
    r_std = float(np.std(x[:, 1])) + 1e-12
    corr = float(np.mean((x[:, 0] - np.mean(x[:, 0])) * (x[:, 1] - np.mean(x[:, 1]))) / (l_std * r_std))
    spec = np.abs(np.fft.rfft(mid)) ** 2
    freqs = np.fft.rfftfreq(len(mid), 1.0 / sr)
    tot = float(np.sum(spec)) + 1e-12
    def band(lo: float, hi: float) -> float:
        m = (freqs >= lo) & (freqs < hi)
        return round(float(np.sum(spec[m]) / tot), 4)
    return {
        "peak_dbfs": round(peak_db, 2),
        "rms_dbfs": round(rms_db, 2),
        "crest_db": round(peak_db - rms_db, 2),
        "stereo_corr": round(corr, 3),
        "side_mid_ratio": round(sm, 3),
        "bands": {
            "sub_20_80": band(20, 80),
            "bass_80_250": band(80, 250),
            "lowmid_250_800": band(250, 800),
            "mid_800_2k": band(800, 2000),
            "high_2k_6k": band(2000, 6000),
            "air_6k_20k": band(6000, 20000),
        },
    }


def run_comfort(wav_path: Path) -> dict[str, Any]:
    try:
        p = subprocess.run(
            [sys.executable, str(COMFORT_SCRIPT), str(wav_path)],
            capture_output=True,
            text=True,
            timeout=SUBPROC_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return {"verdict": "ERROR", "error": f"comfort_check timed out after {SUBPROC_TIMEOUT_S:.0f}s"}
    txt = p.stdout.strip()
    if p.returncode != 0:
        return {"verdict": "ERROR", "returncode": p.returncode, "raw": txt[:300], "stderr": p.stderr.strip()[:300]}
    try:
        return json.loads(txt)
    except Exception:
        return {"verdict": "ERROR", "raw": txt, "stderr": p.stderr.strip()[:300]}


def run_taste(wav_path: Path, profile: str | None = None, model_dir: Path | None = None) -> dict[str, Any]:
    if profile:
        mdir = model_dir if (model_dir and model_dir.exists()) else PROFILES_DIR
        env = os.environ.copy()
        env["TASTE_SOURCE_DIR"] = str(AUDIO_TASTE_DIR)
        env["TASTE_MODEL_DIR"] = str(mdir)
        env["HF_HOME"] = str(AUDIO_TASTE_DIR / "models" / "hf")
        env["HF_HUB_OFFLINE"] = "1"
        env["HF_MODULES_CACHE"] = str((mdir / ".hf-modules") if (mdir / ".hf-modules").exists() else (PROFILES_DIR / ".hf-modules"))
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        cmd = [sys.executable, "-P", str(PROFILES_DIR / "taste.py"), "score", "--profile", profile, str(wav_path)]
        cwd = str(PROFILES_DIR)
    else:
        env = os.environ.copy()
        cmd = [sys.executable, str(AUDIO_TASTE_DIR / "taste.py"), "score", str(wav_path)]
        cwd = str(AUDIO_TASTE_DIR)

    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=SUBPROC_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return {"error": f"taste timed out after {SUBPROC_TIMEOUT_S:.0f}s"}
    txt = p.stdout.strip()
    if p.returncode != 0:
        return {"error": f"taste failed (rc={p.returncode})", "raw": txt[-400:], "stderr": p.stderr.strip()[-400:]}
    res: dict[str, Any] | None = None
    for line in reversed(txt.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                res = json.loads(line)
                break
            except Exception:
                pass
    if res is None:
        try:
            res = json.loads(txt)
        except Exception:
            return {"raw": txt[-800:], "stderr": p.stderr.strip()[-400:]}
    if profile and "profile_pct" in res and "inkling_pct" in res:
        res["combined_target"] = round(0.75 * float(res["profile_pct"]) + 0.25 * (100.0 - float(res["inkling_pct"])), 2)
    return res


def run_mert_listen_feats(wav_path: Path, track: str, version: str, out_dir: Path, device: str | None = None) -> tuple[int, tuple[int, ...]]:
    sr, k, seg_s = 24000, 8, 30.0
    a = decode_mono_24k(wav_path)
    dur = len(a) / sr
    n = int(seg_s * sr)
    wins: list[tuple[Any, np.ndarray]] = []
    mid = max(0, (len(a) - n) // 2)
    wins.append(("mid", a[mid : mid + n]))
    for s in range(0, len(a), n):
        seg = a[s : s + n]
        if len(seg) >= 10 * sr:
            wins.append((round(s / sr, 1), seg))

    import torch
    from transformers import AutoModel, Wav2Vec2FeatureExtractor

    dev, dtype = resolve_mert_device(device)
    m = AutoModel.from_pretrained("m-a-p/MERT-v1-330M", trust_remote_code=True).to(device=dev, dtype=dtype).eval()
    fe = Wav2Vec2FeatureExtractor.from_pretrained("m-a-p/MERT-v1-330M", trust_remote_code=True)
    xs = []
    rows = []
    for w, seg in wins:
        with torch.no_grad():
            x = fe(seg, sampling_rate=sr, return_tensors="pt")["input_values"].to(device=dev, dtype=dtype)
            hs = m(x, output_hidden_states=True).hidden_states
            h = torch.stack([hs[i][0].float() for i in range(6, 19)]).mean(0)
            segs = torch.stack([c.mean(0) for c in torch.tensor_split(h, k, dim=0)])
        rows.append({
            "row": len(xs),
            "track": track,
            "version": version,
            "window": w,
            "seconds": round(len(seg) / sr, 2),
            "duration": round(dur, 2),
            "wav": wav_path.name,
        })
        xs.append(segs.cpu().numpy().astype(np.float16))
    arr = np.stack(xs)
    np.save(out_dir / "X_renders.npy", arr)
    with (out_dir / "renders.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return len(wins), tuple(arr.shape)


CUSTOM_CARDS_DIR = Path(os.environ.get("INKLING_CARDS_DIR", str(HERE / "cards")))


def run_eng_meter(wav_path: Path, card_name: str, out_dir: Path, stems_dir: Path | None = None) -> dict[str, Any]:
    card_path = Path(card_name) if Path(card_name).is_file() else (ENG_DIR / "cards" / f"{card_name}.json")
    if not card_path.exists():
        card_path = CUSTOM_CARDS_DIR / f"{card_name}.json"
    if not card_path.exists():
        return {"error": f"card not found: {card_name}"}
    slug = card_path.stem.replace("-", "_")
    eng_out = out_dir / f"eng_{slug}"
    cmd = [sys.executable, str(ENG_DIR / "eng_meter.py"), str(wav_path), "--card", str(card_path), "--out", str(eng_out)]
    if stems_dir and stems_dir.exists():
        cmd += ["--stems", str(stems_dir)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=SUBPROC_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return {"error": f"eng_meter timed out after {SUBPROC_TIMEOUT_S:.0f}s"}
    if p.returncode != 0:
        return {"error": p.stderr.strip()[-400:] or p.stdout.strip()[-400:]}
    jpath = eng_out / "engineering.json"
    if jpath.exists():
        data = json.loads(jpath.read_text(encoding="utf-8"))
        m = data.get("metrics", {})
        outside = [c for c in data.get("comparisons", []) if c.get("status") != "in range"]
        return {
            "card": card_name,
            "integrated_lufs": m.get("integrated_lufs"),
            "lra_lu": m.get("lra_lu"),
            "true_peak_dbtp": m.get("true_peak_dbtp"),
            "plr_db": m.get("plr_db"),
            "stereo_correlation": m.get("stereo_correlation"),
            "outside_count": len(outside),
            "in_range_count": sum(1 for c in data.get("comparisons", []) if c.get("status") == "in range"),
            "md": str(eng_out / "engineering.md"),
        }
    return {"error": "engineering.json missing"}


def analyze_stems_dir(stem_dir: Path, out_dir: Path) -> list[dict[str, Any]]:
    stems_out = []
    for sw in sorted(stem_dir.glob("*.wav")):
        sx, ssr = decode_stereo_f32(sw)
        row = spectral_mix_stats(sx, ssr)
        row["file"] = sw.name
        row["comfort"] = run_comfort(sw)
        stems_out.append(row)
    (out_dir / "stem_analysis.json").write_text(json.dumps(stems_out, indent=2), encoding="utf-8")
    return stems_out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", required=True)
    ap.add_argument("--project", default=None, help="Optional Leviathan project JSON (for re-rendering stems if --stems-dir not given)")
    ap.add_argument("--track", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--profile", default=None, help="Optional single genre MERT profile (e.g. electro)")
    ap.add_argument("--profiles", default=None, help="Optional comma-separated genre MERT profiles (e.g. electro,detroit)")
    ap.add_argument("--eng-cards", default=None, help="Optional comma-separated Codex eng_meter cards (e.g. electro,my-tracks)")
    ap.add_argument("--stems-dir", default=None, help="Optional directory of pre-rendered per-lane WAV stems (e.g. for clip-lane projects)")
    ap.add_argument("--skip-stems", action="store_true", help="Skip re-rendering stems from --project")
    ap.add_argument("--model-dir", default=str(DEFAULT_MODEL_DIR), help="TASTE_MODEL_DIR for profile + avoid models (defaults to ambient-only avoid catalog)")
    args = ap.parse_args()

    wav_path = Path(args.wav)
    proj_path = Path(args.project) if args.project else None
    out_dir = Path(args.out_dir)
    model_dir = Path(args.model_dir) if args.model_dir else None
    out_dir.mkdir(parents=True, exist_ok=True)

    profiles_list: list[str] = []
    if args.profiles:
        profiles_list = [p.strip() for p in args.profiles.split(",") if p.strip()]
    elif args.profile:
        profiles_list = [args.profile.strip()]

    primary_profile = profiles_list[0] if profiles_list else None
    print(f"1/6 Running MERT taste.py (profiles={profiles_list or ['legacy']}, model_dir={model_dir})...", flush=True)
    taste = run_taste(wav_path, profile=primary_profile, model_dir=model_dir)
    (out_dir / "taste.json").write_text(json.dumps(taste, indent=2), encoding="utf-8")
    extra_tastes: dict[str, dict[str, Any]] = {}
    for extra_p in profiles_list[1:]:
        et = run_taste(wav_path, profile=extra_p, model_dir=model_dir)
        (out_dir / f"taste_{extra_p}.json").write_text(json.dumps(et, indent=2), encoding="utf-8")
        extra_tastes[extra_p] = et

    print("2/6 Extracting MERT-v1-330M listen_feats (X_renders.npy)...", flush=True)
    n_wins, shape = run_mert_listen_feats(wav_path, args.track, args.version, out_dir)
    print(f"    X_renders.npy shape={shape} ({n_wins} windows)", flush=True)

    print("3/6 Running master comfort_check.py...", flush=True)
    comfort = run_comfort(wav_path)
    (out_dir / "comfort.json").write_text(json.dumps(comfort, indent=2), encoding="utf-8")

    print("4/6 Running EBU R128 + stereo + 30s arc mix metrics...", flush=True)
    x, sr = decode_stereo_f32(wav_path)
    mix = spectral_mix_stats(x, sr)
    mix["ebur128"] = ebur128_stats(wav_path)
    win_n = 30 * sr
    arc = []
    for s in range(0, len(x), win_n):
        seg = x[s : s + win_n]
        if len(seg) >= 10 * sr:
            st = spectral_mix_stats(seg, sr)
            st["start_s"] = round(s / sr, 1)
            arc.append(st)
    mix["arc_30s"] = arc
    (out_dir / "mix_metrics.json").write_text(json.dumps(mix, indent=2), encoding="utf-8")

    stems_out: list[dict[str, Any]] = []
    stems_for_eng: Path | None = None
    if args.stems_dir:
        print(f"5/6 Analyzing provided stems directory ({args.stems_dir})...", flush=True)
        stems_for_eng = Path(args.stems_dir)
        stems_out = analyze_stems_dir(stems_for_eng, out_dir)
    elif proj_path and not args.skip_stems:
        print("5/6 Rendering temporary stems + BS.1770-4 probes + per-stem comfort & 6-band FFT...", flush=True)
        stem_dir = Path(tempfile.mkdtemp(prefix="inkling-stems-"))
        try:
            proc = subprocess.run(
                [
                    str(LEVIATHAN_BIN),
                    "--render-wav",
                    str(proj_path),
                    str(stem_dir),
                    "--chain",
                    "--float32",
                    "--stems",
                    "--probe",
                    str(out_dir / "probes.json"),
                ],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                stems_out = analyze_stems_dir(stem_dir, out_dir)
            else:
                print(f"    WARNING: stem render skipped (rc={proc.returncode}): {proc.stderr.strip()[-240:]}", flush=True)
        finally:
            shutil.rmtree(stem_dir, ignore_errors=True)
    else:
        print("5/6 Skipping stem re-render (--skip-stems or no --project).", flush=True)

    eng_summaries: dict[str, Any] = {}
    if args.eng_cards:
        cards = [c.strip() for c in args.eng_cards.split(",") if c.strip()]
        print(f"6/6 Running Codex eng_meter.py ({cards})...", flush=True)
        for card_name in cards:
            eng_summaries[card_name] = run_eng_meter(wav_path, card_name, out_dir, stems_dir=stems_for_eng)
        (out_dir / "eng_summary.json").write_text(json.dumps(eng_summaries, indent=2), encoding="utf-8")
    else:
        print("6/6 Skipping eng_meter.py (no --eng-cards specified).", flush=True)

    print("DONE! Summary:", flush=True)
    print("  taste:", json.dumps({k: taste.get(k) for k in ("profile", "profile_pct", "profile_knn_sim", "inkling_pct", "inkling_max_sim", "combined_target", "taste_pct", "relative_pct", "knn_sim", "max_sim") if k in taste}))
    for ep, et in extra_tastes.items():
        print(f"  taste_{ep}:", json.dumps({k: et.get(k) for k in ("profile", "profile_pct", "profile_knn_sim", "inkling_pct", "inkling_max_sim", "combined_target") if k in et}))
    print("  comfort:", json.dumps(comfort))
    print("  mix:", json.dumps({"ebur128": mix["ebur128"], "peak": mix["peak_dbfs"], "rms": mix["rms_dbfs"], "crest": mix["crest_db"], "side_mid": mix["side_mid_ratio"], "corr": mix["stereo_corr"], "bands": mix["bands"]}))
    if eng_summaries:
        print("  eng_meter:", json.dumps(eng_summaries))
    for st in stems_out:
        cc = st.get("comfort", {})
        print(f"  stem {st['file']:<18} pk={st['peak_dbfs']:>6.2f} rms={st['rms_dbfs']:>6.2f} cr={st['crest_db']:>5.1f} sm={st['side_mid_ratio']:.3f} bass={st['bands']['bass_80_250']:.3f} lm={st['bands']['lowmid_250_800']:.3f} mid={st['bands']['mid_800_2k']:.3f} hi={st['bands']['high_2k_6k']:.3f} | cc={cc.get('verdict')} hf_tr={cc.get('hf_transient_db')} st_hf={cc.get('steady_hf_tone_s')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
