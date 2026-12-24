# Inkling Harness

End-to-end local harness for **Inkling 2 Mini** across autonomous music composition, native audio perception ("Ears"), objective audio-engineering & spectral-comfort evaluation, bounded coding/research jobs, and local MLX/LoopCD runtime tooling.

## Architecture

```
inkling-harness/
├── practice/      Autonomous Leviathan practice room & multi-movement composer
├── ears/          Audio-to-LLM perception adapter (MERT-v1-330M -> 32 audio tokens)
├── audio_eval/    Acoustic comfort gate, engineering meters, MERT taste & mastering
├── jobs/          Bounded-round coding/research runner, priority queue & benchmarks
└── runtime/       Local oMLX search CLI + LoopCD Ollama MLX patch & evaluations
```

### 1. `practice/` — The Leviathan Practice Room & Composer
Inkling plays **Leviathan** (tracker synthesizer + Patch Studio + mix buses + mastering chain), hears every rendered take inside a **Zap** selective-forgetting session, and maintains a persistent lesson notebook.
- **`practice.py`** — Autonomous session driver supporting single-machine studies and multi-movement composition studies (`play`, `song_setup`, `song_section`, `song_play`, `song_patch`, `manual`, `learn`, `recall`, `note`), enforcing mix-hierarchy `--stems` checks, inline wet-diffusion on melodic leads, and zero-aliased percussion rules.
- **`etude.py`** — Compact etude JSON → full `.leviathan.json` compiler, validator, Patch Studio sequencer router, inline chorus/delay/reverb diffusion builder, stereo convolution IR loader, headless `leviathan-app` renderer, and built-in player manual.
- **`zap_ears.py`** — Non-invasive Zap worker shim overriding `Native.prefill` to inject `[32, H]` float32 audio embeddings directly into placeholder `" sound"` token slots (supporting both mid and sides stereo hearing) while preserving Zap's KV-cache checkpointing and selective forgetting.
- **`hear.py`** — MERT-v1-330M feature extraction (layers 6–18 averaged, 8 segments per 30 s window) + Ears adapter spooler (`take-NNNN.npy` / `sides-NNNN.npy`) + spectral/loudness profiling.
- **`atlas.py`, `make_takes.py`, `test_hearing.py`, `long_session.sh`, `patch-catalog.json`** — Systematic parameter discovery, hearing verification, supervised long-run driver, and Patch Studio catalog.

### 2. `ears/` — Audio Perception Adapter Training & Evaluation
Trains and evaluates the lightweight audio-to-embedding projector that aligns MERT-v1-330M features into Inkling's token embedding space on Apple Silicon (MLX).
- **`ears_core.py`, `adapter.py`, `ears_fit.py`, `ears_eval.py`** — Adapter model, training loop, and evaluation metrics.
- **`v3_data.py`, `v3_eval.py`, `v4_data.py`, `v4_eval.py`** — Dataset construction and evaluation pipelines (v4 trains directly on practice-room renders).
- **`listen.py`, `hearing_report.py`, `samples_report.py`, `smoke.py`, `run_*.sh`** — Listening CLI, diagnostic reports, and pipeline runners.
- **`gpu_turn.sh`** — Single-GPU turn lock preventing concurrent Apple Silicon Metal contention.

### 3. `audio_eval/` — Acoustic Comfort, Engineering Metering, Taste & Mastering
CPU/GPU evaluation tools for auditing renders before auditioning or release.
- **`comfort_check.py`** — Spectral comfort safety gate for the whole song and the full stereo image, checking high-band (`2–6 kHz`), air-band (`>6 kHz`), 4–10 kHz shimmer (`p90`), sharp high-band transient crest, sustained narrowband tones (`>3 kHz`), and unmodulated static sine drones (`60 Hz–3 kHz`); reports where the worst passage starts. Tests: `test_comfort_check.py`. Ships with calibrated default thresholds and optional custom `COMFORT_PROFILE_JSONL`.
- **`engineering/`** (`eng_meter.py`, `eng_analysis.py`, `eng_masking.py`, `build_cards.py`, `card_report.py`) — Objective EBU R128 loudness (`I`, `LRA`, `TP`), crest, stereo correlation / side-to-mid ratio, 6-band + 1/3-octave spectra, kick-bass masking overlap, and reference-card builder.
- **`taste/`** (`taste.py`, `profile.py`, `embed_archive.py`, `mix_feats.py`, `listen_feats.py`, `caption_feats.py`, `wild_feats.py`, `hit_sameness.py`, `mert_check.py`) — MERT-v1-330M archive embedding, whitened taste scoring, mix/listening feature builders, and drum hit-sameness detection.
- **`eval_inkling_round.py`, `auto_master_calibrate.py`, `check_starter_rig.py`** — Multi-track round auditor, deterministic 2-pass Leviathan mastering calibrator, and starter-rig sanity check.
- **`leviathan_spec/`** (`validate_project.py`, `leviathan_project.schema.json`, `INKLING-LEVIATHAN-COMPACT.md`, `INKLING-LEVIATHAN-FULL.md`) — Project schema, validator, and machine manuals.

### 4. `jobs/` — Autonomous Task Runner, Queue Daemon & Benchmarks
- **`run_job.py`** — Tool-using autonomous runner with bounded rounds, check gates, and structured `STATUS.json`.
- **`leviathan-job`** — Isolated git-worktree job wrapper enforcing test gates and diff-scope rules.
- **`inkling_queue.py`** — Priority job queue daemon servicing local jobs and draft-PR backlogs with an open-PR cap and `PAUSE` flag. A job that cannot run is marked failed with the reason, so it never holds up the rest.
- **`tests/` & `bench/`** — Unit tests (`test_runner.py`, `test_rust.py`, `test_v2.py`, `test_queue.py`) and multi-runner benchmark suite (`bench.py`, `grade/`, `runners/`, `templates/`).

### 5. `runtime/` — Local Inference CLI & LoopCD Patch
- **`cli/`** (`inkling`, `Modelfile`, `system-prompt.txt`) — Search-first local chat CLI targeting oMLX (`OMLX_URL`, DuckDuckGo search + page fetch) and Ollama Modelfile.
- **`loopcd/`** — LoopCD (contrastive looped-transformer decoding, arXiv 2610.02185) patch for Ollama's MLX engine (`build/patches/loopcd.patch`) plus SimpleQA, HumanEval, search, and memory-vs-context evaluation scripts (`eval/`).

---

## Configuration (Environment Variables)

All local paths and external tools are configurable via environment variables (no hardcoded machine paths or credentials):

| Variable | Default | Used By |
|---|---|---|
| `LEVIATHAN_BIN` | `leviathan-app` | `audio_eval/eval_inkling_round.py`, `auto_master_calibrate.py` |
| `FFMPEG_BIN` | `ffmpeg` on `$PATH` | `practice/hear.py` |
| `INKLING_RUNTIME` | `~/Library/Application Support/Zap` | `practice/practice.py`, `practice/zap_ears.py` |
| `EARS_SPOOL` | `~/inkling-search/practice/takes` | `practice/zap_ears.py` |
| `COMFORT_RELAX` | `0.5` | `audio_eval/comfort_check.py`, `eng_analysis.py` |
| `COMFORT_PROFILE_JSONL` | *(built-in calibrated defaults)* | `audio_eval/comfort_check.py` |
| `INKLING_ARCHIVE_ROOT` / `INKLING_ARCHIVE_DIR` | `~/audio-archive` | `audio_eval/engineering/*`, `audio_eval/taste/*` |
| `INKLING_GH_REPO` | `owner/leviathan` | `jobs/inkling_queue.py` |
| `OMLX_URL` | `http://127.0.0.1:11434` | `runtime/cli/inkling` |

## External Dependencies

This repository contains the harness implementation itself and intentionally excludes model weights, audio files, sample libraries, and upstream checkouts:
- **Leviathan** — Headless tracker synthesizer & mastering CLI (`leviathan-app`).
- **Zap** (`https://github.com/tkellogg/zap`) — Selective-forgetting local inference worker (loaded unmodified via `practice/zap_ears.py`).
- **MERT-v1-330M** (`m-a-p/MERT-v1-330M`) — Audio feature encoder for Ears and taste profiling.
- **oMLX / Ollama** — Local Apple Silicon inference server for `inkling-2-mini`.
- **FFmpeg / ffprobe**, **Python 3.10+**, **NumPy**, **SciPy**, **PyTorch / MLX** (as required per subsystem).

## License

MIT — see [LICENSE](LICENSE). Upstream patches in `runtime/loopcd/build/patches/` retain their respective upstream licenses (Ollama: MIT; Homebrew formula patch: BSD-2-Clause).
