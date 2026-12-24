# Leviathan Composer's Reference for Inkling (Full Edition)

This is the complete, unified reference for composing `.leviathan.json` projects for the **Leviathan** Rust tracker workstation (`48 kHz` audio, 6 monophonic lanes, 18 synthesis machines, Heavy/Pure Data export for **Game-Score**). It merges exact loader/DSP specifications from `~/dev/Leviathan`, field-tested session rules from real Leviathan compositions, production and world-scale engineering standards, **Game-Score** game-audio rules, and **hearing-comfort** safeguards.

---

## 1. How Leviathan Works & Composing Workflow

### 1.1 Engine Architecture
- **Sequencer:** Up to **16 patterns** (`0..=15`), each holding **6 monophonic lanes** (`0..=5`) × **64 rows** (`NoteCell`) plus **64 visual/bus `AutomationRow`s**. Each pattern has its own active `length` (`1..=64`), clock `rate` (`Quarter`..`EightX`), and `swing` (`0.50..0.75`). A song `chain` lists `0..=64` pattern indices.
- **Per-Step Sound Locks:** Any `NoteCell` can override its lane's base machine (`lock.machine: 0..=17`, or `-1` to inherit) and any subset of its 8 parameters (`P0..P7` via 8-bit `lock.mask`). Monophonic voice-stealing per lane gives you natural drum choke groups and lets 6 lanes run **10–18 distinct machines** via role-grouped hocketing.
- **Audio Signal Flow:**
  1. Each lane runs its active machine (optionally receiving another lane's audio when `machine == "vast"` and `instruments.routing.inputs[lane] == {"lane": src}`).
  2. Each lane mixes at `level * 0.45` (`level` in `0.0..=1.25`) with equal-power pan (`-1.0..=1.0`), per-lane `delay_send`, and per-lane `fx_send`.
  3. **Shared Delay Bus:** `delay_mode` (`"slapback"` or `"long_ping_pong"`) fed by per-lane `delay_send` plus global `master_send` (keep `master_send: 0.0` so low end stays mono).
  4. **Shared BEND / Echo / ESP Bus:** `bender_params` (stereo pitch/frequency-shifted cavern reverb tank) + optional `instruments.echo` (tempo-synced filtered stereo echo + optional Ensoniq ESP clock downsampler).
  5. **Master Bus:** `8 Hz` DC blocker + soft-knee master limiter (`KNEE = 0.8`; peaks `> 1.0` clip).
- **MIDI Scope:** Desktop Leviathan has **MIDI Input only** (zero MIDI Out). `.leviathan.json` drives only Leviathan's internal 18 machines and optional `BBL1` ByteBus LAN words—never external hardware SysEx/CCs.

### 1.2 Recommended Authoring Workflow
Never hand-edit raw 64-row JSON grids or modify Leviathan's Rust source code. Use a single deterministic Python generator loop:
1. **Generate:** Write a self-contained Python script (`compose_<name>.py`) using `empty_cell()` / `note()` helpers (Section 7.3) that emits `<name>.leviathan.json` (`<= 8 MiB`).
2. **Validate Schema:** Run `python3 validate_project.py <name>.leviathan.json` against `leviathan_project.schema.json` and cross-field loader rules (0 errors).
3. **Export / Render (PC):** `leviathan-app --export-heavy <name>.leviathan.json <out_dir> --chain --name <name> --hvcc /usr/local/bin/hvcc` (always pass `--chain` for multi-pattern songs!).
4. **Audit:** Check `comfort_check.py` (hearing safety), BS.1770 integrated loudness / true peak / crest factor, and `checks.json` (Section 8).

---

## 2. Non-Negotiable Rules: Game-Score & Hearing Comfort

These two rule sets **override** general electronic-music habits whenever they conflict.

### 2.1 Game-Score Rules (Exact Author Direction)
1. **No Hymn-Like, Church-Like, or Organ-Like Harmony:**
   - **Never** write sustained triadic chord progressions (I–IV–V, i–VI–III–VII, lush synth pads, choir beds, or church-organ washes).
   - **Ban `K26` Drawbar Organ** (`P1` in `0.50..0.75`). Restrict `CHRD` (`ID 6`) strictly to short, dry or dub-delayed bare-fifth punctuation (`P0 <= 0.30`, `P2 <= 0.34`)—never pads.
   - Build harmonic dread through **monophonic modal lines over a single tonic pedal/drone**, bare fifths/octaves, semitone/tritone friction (`b2`, `#4`/`b5`), and timbral morphing.
2. **Short Music Reverb (`RT60 <= 2.5 s`):**
   - Reverb on the music bus must **never** hold notes long enough to smear successive pitches into chords (`6.7 s` decay failed and was retired).
   - Cap rhythmic music-bus decay at **`<= 1.5 s`** and sparse drone decay at **`<= 2.5 s`**. In Leviathan: `bender_params.freeze: false`, **`decay <= 0.52`** (rhythmic) / **`<= 0.62`** (drone), **`feedback <= 0.55`**. Build scale with dark filtered tempo-synced echoes and slow oscillator/formant morphing instead of cathedral tails.
3. **Protect Gameplay Tells (`2.5–6.0 kHz`):**
   - Enemies announce themselves by sound before sight (e.g., an Armature's quiet first **"tick tick tick"** of ceramic claws). Keep the `2.5–6.0 kHz` band clear (`>= 12 dB` below broadband RMS in exploration/ambient; `>= 8 dB` in combat).
4. **Measure Loudness — Never Guess:**
   - Raw Heavy/Pd renders historically measured ~`-28 LUFS` when assumed `-20 LUFS`. Always measure integrated BS.1770-4 LUFS on the actual compiled audio:
     - **Standalone / Game-Score mix trim (`score-sound-direction.md`):** raw render in `-24` to `-14 LUFS`, engine trims to **`~ -16.5 LUFS`**, True Peak `<= -1.0 dBTP`.
     - **UZDoom `P63` Heavy host registration (`Game-Score Heavy Score Spec.md` §03):** render `30–45 s` of the compiled `hvcc` C library at default inputs (`section=0, intensity=0.55, menace=0.30, room=0, seed=101`) and set `host_gain = clamp(10^((-21.5 - raw_lufs)/20), 1.0, 4.5)` so post-gain audio lands at **`-21.5 LUFS`** before UZDoom's `0.68` stream gain and `86%` damage ducking.
5. **Aesthetic & Long AV Piece Rules:**
   - **Tone:** Physical, heavy, austere survival horror (*Silent Hill*-grade sound design + **25 world-scale generative scores**; no gore, no upbeat arcade energy).
   - **Long AV Pieces** (calibration references: *Monolake*, *Burial*, *Perc* — for calibration checking only, never imitation): **`20–30 s` smooth crossfades**, **slow curves**, **no hard cuts**, and **kicks thinning organically in and out** across sections.
6. **Photosensitivity (Hard Safety Rule):**
   - All visual motion must be musical—**nothing flashes faster than `~2 Hz`**, whole-frame luminance steps stay under `10%`, and **audio hits move grains/geometry, not brightness**.
   - Keep `custom_shader: null` and constrain `automation[row].{z, roll, feedback}` to smooth `<= 2 Hz` curves (`|dz| <= 0.15`, `|droll| <= 0.25`, `|dfeedback| <= 0.15` per row). Never alternate extreme values on consecutive rows.

### 2.2 Hearing-Comfort Rules (Spectral Safety & Ear-Fatigue Protection)
This spectral safety gate prevents ear-fatiguing high-frequency glare, harsh ride-cymbal shimmer, and piercing narrowband whines. Every render Inkling produces is gated by `comfort_check.py` (mono `22,050 Hz` STFT, `n = 2048`, `hop = 512`, Hann window) against the author's 1,185-track DJ archive (`profile-1202-rows.jsonl`):

| Comfort Metric | Archive Median (`n=1,185`) | WARN Threshold | FAIL Threshold | What Triggers It |
| :--- | :---: | :---: | :---: | :--- |
| **`band_high` (`2–6 kHz` share)** | `0.0304` (`3.04%`) | `> 0.0640` (p75) | `> 0.1884` (p95) | Bright saw/FM/acid leads, harsh snares, aliasing, loud `FS77` `/e/ /i/` |
| **`band_air` (`6–11.025 kHz` share)** | `0.0067` (`0.67%`) | `> 0.0181` (p75) | `> 0.0529` (p95) | Bright hi-hats, white noise (`AIR P2 >= 0.50`), `CZPD` noise, un-oversampled grit |
| **`shimmer_p90` (`4–10 kHz` 90th-pct frame share)** | — | `> 0.04` (`4%`) | `> 0.08` (`8%`) | Ride cymbals, busy 16th-note hats, sustained high-band fizz/hiss |
| **`hf_transient_db` (`4–10 kHz` `p99.5/med` crest)** | — | `> 30.0 dB` | — | Piercing sudden metal clangs, razor claps/rims, sharp resonant spikes |
| **`steady_hf_tone_s` (`>3 kHz` narrow peak `>15 dB`)** | — | `> 2.0 s` | — | Sustained high tones/whines above `3 kHz`, self-oscillating high-Q filters (grates on ear fatigue) |

**Mandatory Composing Translations for Hearing Comfort:**
1. **Hats sparing, quiet, and dark:** Never write continuous bright 16th-note hat or ride curtains. Use `PERC` Mode 3 at **`P5 BandTone 0.26..0.36`**, **`MIDI 43..54`**, modest velocity (`50..82`), sparing hits with generous rests. **Never** leave `PERC P5 >= 0.58` on `MIDI 60+`.
2. **Dark air & dry bandpass shakers:** For sustained cavern breath, lock `AIR` **`P2 Cutoff` to `0.16..0.28`** (`level <= 0.45`). For crisp **dry 16th bandpass shakers** that add `1–1.5%` `2–6 kHz` percussion body without `>6 kHz` bleed, use short **`P0 = 0.04..0.07`**, **`P2 = 0.36..0.42`**, and narrow **`P3 = 0.55..0.58`** (`Q ~ 3.8` bandpass centered `2.5–2.8 kHz`, `-22 dB` down at `6 kHz`). **NEVER** set `AIR P2 >= 0.50` (white-noise hiss -> comfort FAIL).
3. **Zero sustained `> 3 kHz` tones:** Keep `FS77` on dark vowels **`P3 <= 0.55`** (`/u/ /o/ /a/`) and `P6 FilterCut <= 0.48`. Keep `ACID` `P2 <= 0.56` and `P3 Reso <= 0.68`. Keep `CZPD` `P6 NoiseMix <= 0.40` (above `0.50` dumps `10 kHz` hiss). Keep `K26` `P7 PostReso >= 0.20` and `P2 FilterCut <= 0.60` (prevents `2.9 kHz` resonant spike). Keep `OT2` `P4 FilterF1 <= 0.42`.
4. **Always enable `oversample.enabled: true`** (eliminates `2–8 kHz` FM4/FS77/ACID aliasing) and **`otis.warm_tables: true`**.
5. **Balance dark ceilings with midrange floors (do NOT over-darken!):** Comfort rules are **upper ceilings**, not targets to bury at zero. Aim for the Loop Test 1 spectral targets below (`Section 2.3`), putting real musical weight in `60–250 Hz` and `250 Hz–2 kHz`.

### 2.3 Spectral & Activity Targets ("Aim Here" — Ceilings AND Floors)
Loop Test 1 (rendered through `leviathan-app --export-heavy` -> `hvcc` -> `-21.5 LUFS` -> `nr_heavy_render`) showed that stacking dark cutoffs with hot kick/sub levels over-darkened every example (`centroid 112 Hz`, `sub <60 Hz = 0.63`, `250 Hz–2 kHz = 0.07`). **Target the midpoint between the reference DJ archive and the existing *Game-Score* soundtrack:**

| Measure | Reference Archive | Target Score Profile | **Aim Here (Target)** | Practical Floor / Ceiling |
| :--- | :---: | :---: | :---: | :--- |
| **Spectral tilt (dB/oct)** | `-4.8` | `-10.1` | **`-7.5`** | Roughly `-6.0` to `-8.5 dB/oct` |
| **Spectral centroid (Hz)** | `432` | `203` | **`318`** | **Floor/band: `220–420 Hz`** |
| **Sub energy (`< 60 Hz`)** | `0.16` | `0.47` | **`0.32`** | **Ceiling: `<= 0.40`** (don't drown mix in pure sub!) |
| **Low body (`60–250 Hz`)** | `0.40` | `0.19` | **`0.30`** | Harmonics of bass, low toms, warm kick body |
| **Midrange (`250 Hz–2 kHz`)** | `0.21` | `0.27` | **`0.24`** | **Floor: `>= 0.15`** (where the reference archive lives!) |
| **Upper presence (`2–6 kHz`)** | `0.030` | `0.000` | **`0.015`** | **Floor/band: `0.005–0.020` (`0.5–2%`)**; WARN `> 0.064` |
| **Onsets per second** | `3.6` | `6.4` | **`5.0`** | **Drum-led: `4–6 onsets/s`** (drones intentionally lower) |

- **Where the mids come from (without violating comfort ceilings):** Keep low-pass ceilings where they are—never chase brightness with piercing leads or ride cymbals. Instead, build `250 Hz–2 kHz` body and `0.5–2%` `2–6 kHz` texture from **short dub-delayed chords (`CHRD`), harmonic basslines (`SUB P1 0.58..0.68, P2 0.36..0.46`, `ACID`, `PVX2`), mid percussion (`PERC` rims, toms, dry claps, woody ticks), voice-like dark formants (`FS77` `/o/ /a/`), and woody/folded plucks (`WEST`, `FM4`, `OTIS`, `BBUS`)**.
- **Critical Heavy-Export Gain Balance (`heavy.rs`):** In `--export-heavy`, `KickDrum` outputs at full `1.0` scale AND ducks all non-drum lanes (`Sub`, `Acid`, `West`, `Otis`, `FS77`, `K26`, `Chrd`) by `-9 dB` (`* 0.35`) for `153 ms`, while mid synths sit at `* 0.42..0.68` internal gain. Therefore, keep **`kick` & `sub` channel levels modest (`0.44..0.55`)** and push **midrange & `PERC` lanes hotter (`0.78..0.96`, total 6-lane sum `<= 4.5`)** so `< 60 Hz` stays `<= 0.40` and `250 Hz–2 kHz` stays `>= 0.15`!

---

## 3. Exact `.leviathan.json` Format, Enum Casings & Load Blockers

### 3.1 Mandatory Calibration & Modern Defaults Block
Legacy mode (`voice_calibration: false`) suffers a **`14 dB` loudness spread** across machines (`ACID -6.2 dB` vs. `OTIS -20.4 dB` / `-33.8 dB`), out-of-tune `PVX2`/`SMPL`, unpitched `BBUS`, and aliasing FM/Acid. **Always emit this exact foundation** at top level and under `instruments`:

```json
{
  "version": 2,
  "voice_calibration": true,
  "master_send": 0.0,
  "delay_mode": "long_ping_pong",
  "custom_shader": null,
  "instruments": {
    "note_gates": { "enabled": true, "one_shot": [true, false, false, false, false, false] },
    "bbus": { "cycle_lock": true, "grit": [false, false, false, false, false, false] },
    "otis": { "warm_tables": true },
    "oversample": { "enabled": true, "grit": [false, false, false, false, false, false] }
  }
}
```
- Set `note_gates.one_shot[lane] = true` on `kick` and long drone `sub` lanes so notes ring their full decay; leave `false` on melodic/acid/choke lanes for clean `4 ms` anti-click gate-off releases.

### 3.2 Top-Level Project Fields (`ProjectFile`)
| Field | Type & Range | Default / Write? | Notes |
| :--- | :--- | :--- | :--- |
| `version` | `int` (`1` or `2`) | **Write `2`** | Required. |
| `bpm` | `float` (`40.0..=240.0`) | **Write** | Required. Must remain constant for *Game-Score* Chladni wall-plate sync. |
| `voice_calibration` | `bool` | **Write `true`** | Defaults `false` if omitted! Enables calibrated gains, centered detunes, kick phase reset. |
| `master_send` | `float` (`0.0..=1.0`) | **Write `0.0`** | Raises *all* lanes into stereo delay; keep `0.0` so `kick`/`sub` stay dead mono! |
| `delay_mode` | `"slapback"` \| `"long_ping_pong"` | **Write** | `slapback` = `17/21 ms`; `long_ping_pong` = `125/166.7 ms` (dark dub standard). |
| `bender_params` | `{shift_norm, feedback, decay, freeze}` | **Write** | All floats `0.0..=1.0`, `freeze: false`. `shift_norm = 0.50` is `0 Hz` (`±400 Hz` linear); `0.488..0.495` gives `-2..-5 Hz` stone cistern drift. Cap `decay <= 0.52` (rhythmic) / `<= 0.62` (drone), `feedback <= 0.55`. |
| `mute_mask`, `solo_mask` | `int` (`0..=63`) | Leave `0` | 6-bit lane bitmasks. Never leave lanes accidentally muted! |
| `channels` | `[LaneChannel; 6]` | **Write** | `{level: 0.0..=1.25, pan: -1.0..=1.0, delay_send: 0.0..=1.0, fx_send: 0.0..=1.0}`. Keep `level` `0.40..0.88`, 6-lane sum `<= 4.5`. |
| `lane_patches` | `[StoredLanePatch; 6]` \| `null` | **Write** | `{machine: "<slug>", params: [f32; 8]}` (`0.0..=1.0`). Base machine & defaults per lane. |
| `patterns` | `[Pattern; 1..=16]` | **Write** | Required. 1 to 16 patterns. |
| `selected_pattern` | `int` (`0..patterns.len()-1`) | **Write `0`** | Required. Must be `< patterns.len()`. |
| `chain` | `[int; 0..=64]` | **Write** | Required. Song sequence; each index `< patterns.len()`. Empty `[]` loops `selected_pattern`. |
| `sample_banks` | `[SampleFile \| null; 4]` | **Write** | Required (`[null, null, null, null]` uses built-in ROM waves). Custom PCM: `2..=8192` signed `i16` samples (`name`, `pcm`, `c4_rate_hz > 0`, `original_frames >= 2`, `original_sr >= 1`). |
| `sample_regions` | `[SampleRegion; 4]` | Omit or default | `{trim_start: 0.0, trim_end: 1.0, loop_enabled: false}`. |
| `custom_shader` | `null` \| `{name, wgsl}` | **Write `null`** | Keep `null` (photosensitivity & portability). |
| `instruments` | `InstrumentFile` | **Write** | Holds `note_gates`, `bbus`, `otis`, `oversample`, plus optional `echo`, `routing`, `bytebus`, `kit`. |

### 3.3 Pattern, NoteCell, SoundLock & AutomationRow
- **`Pattern`:**
  - `length`: `1..=64` (active step count before wrap; e.g., `64` = 4 bars at `OneX`, `48` = 3 bars, `60` = odd polymeter).
  - `rate`: `"Quarter"` (1/4x = 16 bars/64 rows), `"Half"` (1/2x = 8 bars), `"OneX"` (16th notes = 4 bars), `"TwoX"` (32nds = 2 bars), `"FourX"`, `"EightX"`.
  - `swing`: `0.50..=0.75` (`0.50` straight, `0.54` subtle pocket, `0.56..0.60` Croydon/Burial half-time, `0.667` triplet).
  - `lanes`: **ALWAYS exactly 6 arrays of exactly 64 `NoteCell`s** — even when `length < 64`!
  - `automation`: **ALWAYS exactly 64 `AutomationRow`s** — even when `length < 64`!
- **`NoteCell`:**
  - `active` (`bool`), `air` (`bool` — triggers breath/air burst on `AIR` or `FS77` unvoiced breath), `midi` (`0..=127`), `velocity` (`0..=127`, use `1..=127` on active notes), `gate_fraction` (`0.0..=1.0`, use `0.05..=1.0`), `probability` (`0..=100`, % chance to trigger), `fill` (`"Always"` \| `"WhenFill"` \| `"WhenNoFill"`), `micro_offset` (`-24..=24` ticks; `48` ticks/row -> at `128 BPM`, `1 tick = 2.44 ms`), `retrig` (`1..=4` evenly spaced ratchets inside the row), `lock` (`SoundLock`).
- **`SoundLock`:**
  - `machine`: `-1` (inherit `lane_patches[lane].machine`) or `0..=17` (numeric `MachineKind` ID).
  - `mask`: `0..=255` bitmask (`bit k = 1 << k` enables `values[k]`, e.g., `P0` = 1, `P1` = 2, `P2` = 4, `P3` = 8, `P4` = 16, `P5` = 32, `P6` = 64, `P7` = 128).
  - `values`: `[f32; 8]` (`0.0..=1.0`).
  - **CRITICAL LEGACY `P2` AUTO-SWEEP RULE (`lib.rs:691-695`):** On legacy voices **`0..=6`** (`kick`, `fm4`, `sub`, `air`, `smpl`, `acid`, `chrd`), if bit 2 (`mask & 4`) is **0** (unlocked), the engine automatically adds `+ 0.52 * self.env` filter sweep on every note! Setting bit 2 (`mask |= 4`) locks `P2` to a **static** filter cutoff with zero envelope pop. **Always lock bit 2 on `SUB` (`0.20..0.28`) and `AIR` (`0.16..0.28`)!**
  - **OKIT Step-Lock Reset (`spec.rs:424`):** Locking `machine: 17` (`OKIT`) on a lane whose base patch is NOT `"okit"` automatically resets all unmasked `values` to `[0.5; 8]` so the base synth's parameters do not corrupt `OKIT`'s `0.5`-centered offsets.
- **`AutomationRow`:** `{z: 0.0..=1.0, roll: -1.0..=1.0, feedback: 0.0..=1.0, byte_word: 0..=255, byte_override: bool}`. When `byte_override: true`, `byte_word` drives `BBUS` (`ID 13`) directly on that row.

### 3.4 `instruments` Advanced Sub-Objects (`echo`, `routing`, `bytebus`, `kit`)
- **`instruments.echo` (`EchoParams`):**
  - `echo_mix`, `space_mix`, `time`, `tone`, `spread` (`0.0..=1.0`); `sync` (`"free"` \| `"transport"` \| `"midi_clock"`); `ratio` (`0..=7`: `0`=1/4, `1`=1/3, `2`=1/2, `3`=2/3, `4`=3/4 dotted-8th, `5`=1/1, `6`=3/2, `7`=2/1); `feedback` (**keep `<= 0.85` musically and `<= 0.95` for cross-commit compatibility** — `a93c76a` rejects `> 0.95`, current `main` allows `<= 1.10`); `shift_hz` (`-200.0..=200.0`, sweet spot `-2.2..-8.0` dark spiral); `shift_in_loop` (`bool`); `esp` (`"off"` \| `"rate224"` \| `"rate336"` \| `"rate448"` — Ensoniq ESP downsampling grit); `limit_64k` (`bool`).
- **`instruments.routing` (`RackRouting`):**
  - `inputs`: `[LaneInput; 6]`, where each entry is `"instrument"`, `"capture"`, or `{"lane": src}` (`src` in `0..=5`, strictly **acyclic**, no self-loops).
  - **Code-verified constraint (`lib.rs:799-804`):** `{"lane": src}` cross-lane audio-through is implemented **ONLY when the destination lane runs `VAST` (`ID 9`)**, NOT `K26` (`ID 16`).
- **`instruments.bytebus`:** `{mode: "xor" | "add" | "fold", reset_word: 0..=255, reset_on_pattern: bool, clock_div: 1..=8}`.
- **`instruments.kit` (`KitFile`, for `OKIT` `ID 17`):**
  - `samples`: base64-encoded mono signed 16-bit PCM (`<= 1,048,320` frames total), `sample_rate` (typically `29762`), `slots`: 8 slot definitions (`start`, `end`, `loop_mode`, `name`), `params`: 8 slot parameter objects (`tune`, `level`, `filter`, `pan`, etc.), `lanes`: **6 lane config objects**.
  - **CRITICAL `kit.lanes` LEGACY DEFAULT TRAP:** If omitted, serde defaults `velocity` to `"Chip"` (`0.375 dB/step`, `72 dB` range — ghost notes at `vel 60..75` vanish `-30..-42 dB`!), `raw_output` to `true` (aliasing stair-step), and `filter_taper` to `"Squared"` (muffled half-cutoff). **Always explicitly write** `"velocity": "Soft", "raw_output": false, "filter_taper": "Linear"` in all 6 `kit.lanes` entries!

### 3.5 Exact Enum Casing Cheat Sheet (Zero Typos)
| Field | Exact Valid Strings (Case-Sensitive!) |
| :--- | :--- |
| `Pattern.rate` | `"Quarter"`, `"Half"`, `"OneX"`, `"TwoX"`, `"FourX"`, `"EightX"` *(PascalCase)* |
| `NoteCell.fill` | `"Always"`, `"WhenFill"`, `"WhenNoFill"` *(PascalCase)* |
| `delay_mode` | `"slapback"`, `"long_ping_pong"` *(snake_case)* |
| `lane_patches[i].machine` | `"kick"`, `"fm4"`, `"sub"`, `"air"`, `"smpl"`, `"acid"`, `"chrd"`, `"czpd"`, `"pvx2"`, `"vast"`, `"perc"`, `"west"`, `"otis"`, `"bbus"`, `"otis2"` *(NOT `"ot2"`!)*, `"fs77"`, `"k26"`, `"okit"` *(lowercase)* |
| `instruments.echo.sync` | `"free"`, `"transport"`, `"midi_clock"` *(snake_case)* |
| `instruments.echo.esp` | `"off"`, `"rate224"`, `"rate336"`, `"rate448"` *(lowercase)* |
| `instruments.routing.inputs[i]` | `"instrument"`, `"capture"`, `{"lane": 0..5}` *(lowercase)* |
| `instruments.bytebus.mode` | `"xor"`, `"add"`, `"fold"` *(lowercase)* |
| `instruments.kit.lanes[i]` | `velocity`: `"Soft"` \| `"Chip"`; `filter_taper`: `"Linear"` \| `"Squared"` *(PascalCase)* |

### 3.6 Top 10 Hard Load Blockers
1. File size `> 8,388,608` bytes (`8 MiB`).
2. `patterns.len()` not in `1..=16`, or `selected_pattern >= patterns.len()`, or any `chain[i] >= patterns.len()`, or `chain.len() > 64`.
3. Any pattern's `lanes` not `6 × 64` or `automation` not length `64` (even when `length < 64`).
4. Wrong slug (e.g., `"ot2"` instead of `"otis2"`) or wrong enum casing (`"one_x"` instead of `"OneX"`).
5. `sample_banks[i].pcm.len()` outside `2..=8192` (`MAX_WAVE_LEN = 8192`, NOT `65536`!).
6. `instruments.routing.inputs` contains a cycle or self-loop (`inputs[2] = {"lane": 2}`).
7. `instruments.echo.feedback > 0.95` on older `main` builds (`a93c76a`) or `> 1.10` on current `main`.
8. Any float `NaN`/`Inf` or out of schema range (`bpm` outside `40..=240`, `swing` outside `0.50..=0.75`, `level > 1.25`, `param` outside `0.0..=1.0`, `micro_offset` outside `-24..=24`, `retrig` outside `1..=4`).
9. `sample_banks` array length `!= 4`, `channels` length `!= 6`, `lane_patches` length `!= 6`, or `params`/`values` length `!= 8`.
10. Unknown/extra JSON keys anywhere (Rust structs reject unknown fields or schema uses `additionalProperties: false`).

---

## 4. Complete 18-Machine Catalog (Field-Tested Ranges & Traps)

All telemetry reflects `voice-survey.txt` and Carbon's real sessions alongside current `main` DSP code. Remember: **machine choice, octave, cutoff, and pan ARE your EQ** (Leviathan has no per-lane parametric EQ).

### 4.1 Master Quick-Reference Table
| ID | Exact Slug | Character & Role | Tuning / Loudness Quirk | Dark / Comfort Sweet Spot | Traps to Avoid |
| :-: | :--- | :--- | :--- | :--- | :--- |
| `0` | `"kick"` | 808/909 analog kick | Native ignores `midi` (fixed **`48 Hz`** floor, ~35c flat of G1); `voice_calibration: true` resets phase to `0`. *(Upgraded Heavy nudges 42–62 Hz via `midi`.)* | `P0 0.22..0.44`, `P1 0.35..0.55`, `P4 0.45..0.55`, `pan 0.0`, `one_shot: true` | Don't expect pitched melodies natively; keep `P0 <= 0.30` in keys clashing with 48 Hz. |
| `1` | `"fm4"` | 4-op FM percussion, metallic chimes, gritty bass | Strong output; `oversample: true` kills `2–8 kHz` aliasing | `P2 0.25..0.48`, `P3` irrational ratios (`0.22, 0.45, 0.72`), `P5 0.15..0.38` | High `P5 ModIndex > 0.65` + high `MIDI > 68` spikes `2–6 kHz`. |
| `2` | `"sub"` | Mono saw+sub analog bass | Sounds **`-1200 c` (-1 oct)** below written MIDI! Unlocked `P2` auto-sweeps `+0.52*env`! | Write **`MIDI 36..52`** (`32.7..82.4 Hz`; `43..52` balances `<60` & `60–250 Hz`), **ALWAYS lock `P2 0.24..0.46`** (`0.36..0.46` for warm mid-bass harmonics), `P1 0.52..0.68`, `pan 0.0`, `level 0.46..0.55` | **Never** write `MIDI < 36` (stripped by `22 Hz` HPF). **Never** leave `P2` unlocked if you want controlled sub! |
| `3` | `"air"` | Filtered cavern breath / noise percussion | Unlocked `P2` sweeps open; `P2 >= 0.50` = `4.3 kHz` bright white noise | **ALWAYS lock `P2 0.16..0.28`**, `P3 0.25..0.42`, `level <= 0.45` | **NEVER** `P2 >= 0.50` — fails `comfort_check.py` `band_air` & `shimmer_p90`! |
| `4` | `"smpl"` | Variable-clock 12-bit ROM/PCM sampler | Uncalibrated default `P5 = 0.85` plays **`+210..+240 c` sharp**! | `voice_calibration: true`, **`P3 = 0.35`, `P5 = 1.0`** (exact A440), `P2 0.28..0.48`, `256/512`-sample banks | `sample_banks[].pcm` `> 8192` fails load; forgetting `P5 = 1.0` detunes whole-tone sharp. |
| `5` | `"acid"` | TB-303 squelch bass / lead | Loudest uncalibrated voice (`-6.2 dB`); `oversample: true` enables polyBLEP | `P2 0.22..0.56` (lock per step!), `P3 0.50..0.68`, `MIDI 36..58` | High `P2 > 0.70` + `P3 > 0.75` on `MIDI > 60` spikes `> 3 kHz` fatigue & ear fatigue. |
| `6` | `"chrd"` | Bare-fifth dyad stab *(upgraded Heavy: 3-voice cluster)* | Native is root+5th dyad; Game-Score bans sustained chords! | Short dry/dub stabs ONLY: **`P0 <= 0.28`**, **`P2 0.24..0.34`**, sparse hits | **NEVER** use as sustained pad (`P0 > 0.35`) in Game-Score! |
| `7` | `"czpd"` | Casio CZ phase-distortion glass/bell/ice | `P6 > 0.50` dumps **`10 kHz` hiss**; clicks in stock Heavy if high | `P2 0.30..0.56`, `P6 <= 0.35`, `P7 0.50..0.55` (subtle beating), `MIDI 45..62` | **NEVER** `P6 > 0.50` (comfort fail); avoid shrill `MIDI > 67` with high `P2`. |
| `8` | `"pvx2"` | Dual-osc Soviet Polivoks bass/snarl | Uncalibrated `P1 = 0.53` plays **`-1189 c`**; **`P5` near `0.50` (`0.48..0.58`) has `-17 dB` dead zone!** | **`P1 = 0.50`** (unison), **`P5 0.20..0.42`** (LP drive) OR **`0.72..0.92`** (BP drive), `P3 0.28..0.50` | **NEVER** park `P5` in `0.48..0.58` (sudden `-17 dB` dropout + `3.2 kHz` whistle). |
| `9` | `"vast"` | Kurzweil VAST FUN nonlinear waveshaper & **only `{"lane": src}` target** | **`P0` Alg 1 (`0.25..0.50`)** without audio input is **`-37.7 dB` / `6.5 kHz` thin fizz**! | **`P0 0.00..0.24`** (Alg 0) or **`0.51..0.99`** (Alg 2–3), `P3 0.26..0.42` | **NEVER** use Alg 1 (`0.25..0.50`) as standalone synth (reserve for routed lane audio). |
| `10` | `"perc"` | 4-mode drum/metal kit on one lane (`P1` selects mode) | Mode 3 (`>=0.75`) at `P5 >= 0.58`, `MIDI 60+` blasts `4.3–7.8 kHz`! | `P1`: `0.12` Snare/Tom, `0.37` Clap, `0.62` Pipe Rim, `0.87` Metal/Hat. **Dark hats: `P5 0.26..0.36`, `MIDI 43..54`** | **NEVER** `P5 >= 0.58` on `MIDI 60+` — guaranteed `comfort_check.py` shimmer/high-band fail! |
| `11` | `"west"` | Buchla West-Coast vactrol LPG + wavefolder plucks | Clean, organic, woody/metallic; great for world scales | `P0 0.35..0.60`, `P1 0.20..0.45` (fold), `P3 0.14..0.32`, `P7 0.45..0.65` | Excessive `P1 > 0.75` fold pushes upper-mid buzz into `2.5–6 kHz`. |
| `12` | `"otis"` | Ensoniq VFX/ESQ transwave drone/texture | Quietest uncalibrated (`-33.8 dB` RMS); calibrated adds ~`+7.4 dB` (`otis.warm_tables: true`) | `level 0.72..0.95`, `P1 0.18` or `0.68` (warm tables), `P2` slow sweep locks, `P4 0.30..0.48` | Leave `warm_tables: false` and harsh metallic upper harmonics spike. |
| `13` | `"bbus"` | 8-bit ByteBeat / ByteBus gritty synth | `bbus.cycle_lock: true` tunes cleanly to MIDI pitch! | `cycle_lock: true`, `P2 0.22..0.46`, drive via `automation.byte_word` (`byte_override: true`) | `cycle_lock: false` plays unpitched noise; high `P2` aliases sharply. |
| `14` | `"otis2"` | Dual transwave twin oscillator (**slug `"otis2"`**, NOT `"ot2"`) | Bright default centroid (`1,428 Hz`); exact `P6` zones: `<=0.01` mono, `0.01..0.55` unison, `0.55..0.80` 5th, `>=0.80` oct | **`P4 FilterF1 <= 0.42`**, `P5 FilterF2 0.45..0.65` (HP floor), `P6 0.12..0.28` (*ombak* beat) | Using slug `"ot2"` fails load! Leaving `P4 > 0.55` turns thin/bright. |
| `15` | `"fs77"` | Yamaha FS1R-style dual-formant vocal synth | **`P3 > 0.65` + `P6 > 0.65`** (`/e/ /i/`) produces **`3 kHz` screech** + steady `>3 kHz` ear fatigue tone! | Dark vowels **`P3 0.05..0.52`** (`/u/ /o/ /a/`), **`P6 FilterCut 0.30..0.48`**, `oversample: true` | **NEVER** hold `/e/` or `/i/` (`P3 > 0.65`) > 2 s — fails `comfort_steady_hf_tone_3k_plus`! |
| `16` | `"k26"` | Kurzweil K2600 multi-wave + post-FX synth | **`P1 0.50..0.75` is Drawbar Organ (BANNED in Game-Score!)**; `P2 > 0.80` or `P7 == 0.0` spikes **`2.9 kHz`**! | `P1 0.00..0.49` (PWM/Sync-Saw) or `0.76..1.0` (Noise/Metallic), `P2 0.28..0.55`, `P7 0.25..0.70` | **NEVER** use `P1 0.50..0.75` (organ); never set `P7 == 0.0` with high `P2`. Cannot consume `{"lane": src}` audio. |
| `17` | `"okit"` | 8-slot Ensoniq ES5505 variable-clock drum kit | **Silent natively without embedded `kit.samples` PCM!** Unity pitch on **`MIDI 60..67`** (`div_euclid(semi, 8)` octaves outside!). *(Upgraded Heavy maps `P0 0.05..0.92` to 8 procedural drums.)* | Always set `kit.lanes`: `"velocity": "Soft"`, `"raw_output": false`, `"filter_taper": "Linear"`; trigger **`MIDI 60..67`**; `P1` = `±24 st` (`0.01 = 48 c` microtuning!) | Omitting `kit.lanes` defaults loses ghost notes (`-35..-42 dB`) and aliases; writing `MIDI 36` plays `-3` octaves slow! |

### 4.2 Per-Machine Parameter Map (`P0..P7`, all `0.0..=1.0`)
- **`0` `kick`:** `P0` Decay (`0.18..0.45`), `P1` Punch/Drive (`0.30..0.60`), `P2` Tone/LPF (`0.35..0.60`), `P3` PitchSweep (`0.35..0.65`), `P4` Body/Click (`0.40..0.58`), `P5–P7` reserved (`0.50`).
- **`1` `fm4`:** `P0` Decay, `P1` Algo/Feedback, `P2` Cutoff (legacy auto-sweep if unlocked), `P3` Ratio (integer vs irrational metallic ratios), `P4` Op2/3 Level, `P5` ModIndex (`0.15..0.45`), `P6` OpDecay, `P7` Detune (`0.50` centered).
- **`2` `sub`:** `P0` Decay (`0.40..0.95`), `P1` Drive/Sat (`0.42..0.65` for 80–180 Hz harmonics), `P2` Cutoff (**lock `0.20..0.28`!**), `P3` SubMix/Reso (`0.35..0.55`), `P4–P7` (`0.50`).
- **`3` `air`:** `P0` Decay, `P1` Attack/Breath, `P2` Cutoff (**lock `0.16..0.28`!**), `P3` Reso/Band (`0.25..0.42`), `P4–P7` (`0.50`).
- **`4` `smpl`:** `P0` Decay, `P1` BankSelect (`0.0..0.24` B0, `0.25..0.49` B1, `0.50..0.74` B2, `0.75..1.0` B3), `P2` Cutoff (`0.28..0.50`), `P3` StartPos (`0.35` calibrated baseline), `P4` Grain/Loop (`0.0..0.35`), `P5` Pitch/Speed (**`1.0` = unity A440!**), `P6` ChipClk (`0.10..0.45` grit), `P7` Drive.
- **`5` `acid`:** `P0` Decay (`0.22..0.45`), `P1` Accent/EnvMod (`0.40..0.65`), `P2` Cutoff (**lock `0.22..0.56`**), `P3` Reso (`0.48..0.68`), `P4` Saw/Sqr (`0.0` saw..`1.0` sqr), `P5` Slide, `P6–P7` (`0.50`).
- **`6` `chrd`:** `P0` Decay (**`<= 0.28`**), `P1` Spread/Detune (`0.35..0.55`), `P2` Cutoff (**lock `0.24..0.34`**), `P3` Reso (`0.30..0.45`), `P4–P7` (`0.50`).
- **`7` `czpd`:** `P0` Decay, `P1` WaveSel (8 CZ wave pairs), `P2` DCW Depth (`0.28..0.56`), `P3` DCW Decay, `P4` RingMod (`0.0..0.45`), `P5` Sub/Body, `P6` NoiseMix (**`<= 0.35`**), `P7` Detune (`0.50` unison, `0.52..0.56` *ombak*).
- **`8` `pvx2`:** `P0` Decay, `P1` Osc2Tune (**`0.50` = unison**), `P2` OscMix, `P3` FilterCut (`0.24..0.48`), `P4` Reso (`0.35..0.62`), `P5` LP/BP+Drive (**`0.20..0.42` LP** or **`0.72..0.92` BP**; NEVER `0.48..0.58`!), `P6` EnvAmt, `P7` Drive.
- **`9` `vast`:** `P0` FUN Algo (`0.00..0.24` Alg 0, `0.25..0.50` Alg 1 **audio-input only**, `0.51..0.74` Alg 2, `0.75..1.0` Alg 3 Ring/Cross), `P1` ShapeA, `P2` ShapeB, `P3` FilterCut (`0.26..0.42`), `P4` Reso, `P5` Drive/Fold, `P6` Comb/Mod, `P7` Wet/Mix.
- **`10` `perc`:** `P0` Decay (`0.15..0.45`), `P1` Mode (`0.00..0.24` Snare/Tom, `0.25..0.49` 4-burst Clap, `0.50..0.74` Pipe Rim/Bell, `0.75..1.0` 6-osc Metal/Hat), `P2` BodyPitch, `P3` Noise/Snap (`0.30..0.58`), `P4` Tone/MetalRatio, `P5` BandTone (**`0.26..0.36` for hats/metal!**), `P6` Drive, `P7` Punch.
- **`11` `west`:** `P0` LPG Decay (`0.32..0.62`), `P1` Wavefold (`0.18..0.48`), `P2` ModRatio (`0.50` clean, irrational for bells), `P3` FM Depth (`0.12..0.32`), `P4` Symmetry, `P5` Ring/Sub (`0.0..0.25`), `P6` LPG Mode (`0.50` Both), `P7` VactrolDamp (`0.45..0.68`).
- **`12` `otis`:** `P0` Decay (`0.65..0.95`), `P1` TableSel (`0.18` / `0.68` warm tables), `P2` WavePos (sweep slowly via step locks!), `P3` PosEnv, `P4` FilterCut (`0.28..0.48`), `P5` Reso (`0.20..0.40`), `P6` Detune/Chor, `P7` Drive.
- **`13` `bbus`:** `P0` Decay, `P1` FormulaSel, `P2` FilterCut (`0.22..0.46`), `P3` BitMask/Shift, `P4` ClockDiv, `P5` Mix/Fold, `P6` Reso, `P7` Drive.
- **`14` `otis2`:** `P0` Decay, `P1` TableSel (`0.05` warm, `0.25` Table 1 inharmonic `[1,2,3,5,7,9,11,14,17,21]`), `P2` WavePos, `P3` ModeGrit (`0.38..0.50` Bidir), `P4` FilterF1 (**`<= 0.42`**), `P5` FilterF2 (HP floor `0.45..0.65`), `P6` TwinSpread (`<=0.01` mono, `0.01..0.55` unison, `0.55..0.80` 5th, `>=0.80` oct), `P7` Reso/Drive.
- **`15` `fs77`:** `P0` Decay, `P1` Voice/VoicedMix, `P2` FormantShift, `P3` FormantHz/Vowel (**`0.05..0.52`** `/u/ /o/ /a/`; avoid `> 0.65`!), `P4` Bandwidth/Q, `P5` SkirtUnv (`0.35..0.80` breathy), `P6` FilterCut (**`0.30..0.48`**), `P7` Drive.
- **`16` `k26`:** `P0` Decay, `P1` WaveBank (`0.00..0.24` PWM, `0.25..0.49` Sync-Saw, **`0.50..0.75` BANNED Drawbar Organ**, `0.76..1.0` Metallic/Noise), `P2` FilterCut (**`0.28..0.55`**), `P3` Reso (`0.25..0.45`), `P4` Drive, `P5` PostFX Type, `P6` PostFX Amt, `P7` PostReso (**`>= 0.20`**; `0.55..0.72` phaser).
- **`17` `okit`:** `P0` SlotSelect (`0.50` = MIDI-addressed `60..67`; in upgraded Heavy without PCM, `0.05..0.92` selects 8 procedural drums), `P1` TuneOffset (`0.50` = `0 st`, `±24 st` continuous -> `0.01 = 48 c`!), `P2` FilterCut (`0.50` neutral, `<0.5` darker), `P3` DecayOffset (`0.50` neutral), `P4` PanOffset (`0.50` center), `P5` ReverseFlip (`>=0.75` XOR-flips reverse), `P6` ClockOffset (`<0.25` `-1` step `29.76 kHz` gritty; `>=0.75` `+1` step `78.125 kHz`), `P7` LevelOffset.

---

## 5. Orchestration, Mixing, Space, Groove & World-Scale Craft

### 5.1 Role-Grouped 6-Lane Hocketing (Running 10–18 Machines Cleanly)
Sticking to 1 machine per lane limits a track to 6 timbres. Group acoustically compatible roles on the same lane and swap machines per step via `NoteCell.lock.machine` so monophonic voice-stealing acts as natural choke groups:

| Lane | Acoustic Role | Base `lane_patch` | Step-Locked Machines | Mix Anchor (`pan`, `delay`, `fx`) |
| :-: | :--- | :--- | :--- | :--- |
| **0** | Sub-Artillery & Kick Choke | `"kick"` (`0`) | `KICK` (`0`), `OKIT` (`17` thuds/toms) | `pan 0.0`, `delay 0.0`, `fx 0.0`, `one_shot: true` |
| **1** | Sub-Bass & Mid-Bass Call/Response | `"sub"` (`2`) | `SUB` (`2`), `PVX2` (`8`), `ACID` (`5`) | `pan 0.0`, `delay 0.0`, `fx 0.0` (choking prevents `<110 Hz` clash!) |
| **2** | Backbeat & Dark Metal Percussion | `"perc"` (`10`) | `PERC` (`10` Modes 0–3), `OKIT` (`17` pipes/hats) | `pan -0.22..-0.14`, `delay 0.10..0.18`, `fx 0.06..0.12` |
| **3** | Modular Plucks, Grains & ByteBus | `"west"` (`11`) | `WEST` (`11`), `BBUS` (`13`), `SMPL` (`4`) | `pan -0.35..-0.20`, `delay 0.20..0.35`, `fx 0.15..0.30` |
| **4** | Cold Punctuation & Metallic Chimes | `"fm4"` (`1`) | `FM4` (`1`), `CZPD` (`7`), `CHRD` (`6` short!) | `pan +0.28..+0.40`, `delay 0.25..0.44`, `fx 0.22..0.42` |
| **5** | Subterranean Drones & Shaft Air | `"fs77"` (`15`) | `FS77` (`15`), `K26` (`16`), `OT2` (`14`), `OTIS` (`12`), `VAST` (`9`), `AIR` (`3`) | `pan +0.20..+0.38` (or `0.0` for `AIR`), `delay 0.15..0.28`, `fx 0.30..0.48` |

### 5.2 Gain Staging, Low-End Mono & Kick/Sub Separation
- **Headroom & Heavy-Export Ratio:** Keep `channels[i].level` with **`kick`/`sub` at `0.44..0.55`** and **midrange/`perc` lanes at `0.78..0.96`** (`0.85..0.96` for `OTIS`/`CZPD`/`ACID`, which have lower internal gains in `heavy.rs` and get `-9 dB` kick-ducked!), keeping 6-lane sum **`<= 4.5`**. Keep `master_send: 0.0`, `delay_send <= 0.45`, `fx_send <= 0.45`. Target crest factor **`8–16 dB`** (rhythmic) or **`10–18 dB`** (drone/ambient), True Peak **`<= -1.0 dBTP`**.
- **Strict Mono Sub (`< 120 Hz`):** Lanes `0` (`kick`) and `1` (`sub`) MUST have `pan: 0.0`, `delay_send: 0.0`, `fx_send: 0.0`, and `master_send: 0.0` so low-end phase correlation stays `>= +0.85` (hard pass `>= +0.70`).
- **Kick/Sub Separation & Mid-Body Harmonics:** Never stack a full-velocity, `gate_fraction: 1.0` `SUB` on top of a long `KICK`. Keep `kick` `P0 Decay` tight (`0.18..0.28`) with punchier body (`P2 0.58..0.66, P4 0.60..0.66`) so `< 60 Hz` stays `<= 0.40`. On `SUB`, write `MIDI 43..52` (`49..82 Hz`, balancing `< 60 Hz` and `60–250 Hz`), lock **`P2 Cutoff` at `0.36..0.46`** (or `0.24..0.30` only if pure sub is needed), and drive **`P1 0.58..0.68`** so `80–250 Hz` harmonics give weight without drowning `< 60 Hz`.

### 5.3 Space: Dark Echo vs. Short Cistern Reverb
- **Prefer Tempo-Synced Dark Echo** over long reverb: `delay_mode: "long_ping_pong"` + `instruments.echo` (`sync: "transport"`, `ratio: 4` [3/4 dotted-8th] or `5` [1/1], `tone: 0.24..0.38`, `feedback: 0.40..0.62`, `shift_hz: -2.2..-8.0`, `shift_in_loop: true`, `esp: "rate224"` or `"rate336"`). Each repeat darkens and spirals downward into stone without smearing harmony.
- **Short Cistern BEND Tank:** `bender_params`: `shift_norm: 0.486..0.495` (`-2..-5.6 Hz` subtle pitch dread), `decay: 0.36..0.52` (rhythmic) or `0.52..0.62` (drone), `feedback: 0.34..0.52`, `freeze: false`.

### 5.4 Groove, Microtiming, Polymeter & Anti-Sameness
- **Pocket & Swing:** `0.50` machine techno/electro; `0.54` subtle minimal grease; `0.56..0.60` Croydon 2003 dubstep / Burial 2-step (anchor main snare/clap strictly on **row 8 of each 16-row bar = beat 3 half-time**); `0.667` triplet/Gnawa.
- **Microtiming (`micro_offset`):** `48 ticks = 1 row` (`2.44 ms/tick` at `128 BPM`). Nudge snares/claps `+3..+6` late for weight, offbeat hats/rims `+2..+5` behind the sub, or ghost kicks `-2..+4`.
- **Probability, Fills & Ratchets:** Put variations on `probability: 55..85` and `fill: "WhenFill"` (driven by `nr_intensity >= 0.72` in *Game-Score*!). Use `retrig: 2..4` sparingly on dark low percussion or muted bass pulses (never bright hats!).
- **Defeat Template Sameness:** Never reuse one drum grid across an entire chain while only swapping scale notes. Vary **drum topology** every 8–16 bars (sparse heartbeat -> half-time beat-3 snare -> broken `0, 3, 6, 10` stomp -> 3-over-4 lurch -> kick dropout void), use odd `Pattern.length` (`48`, `56`, `60`) or mixed `Pattern.rate` (`Quarter` intro -> `Half` build -> `OneX` drive -> `Quarter` outro), and leave deliberate **negative space**.

### 5.5 World Scales, Ragas & Sethares Microtonal Timbre-Scale Matching
William Sethares (*Tuning, Timbre, Spectrum, Scale*) showed that **inharmonic/metallic spectra** (`FM4` irrational ratios `1.414`/`2.732`, `WEST` wavefolding, `PERC` Mode 3 `[1, 1.342, 1.637, 2.043, 2.488, 2.937]`, `OT2` Table 1 `[1,2,3,5,7,9,11,14,17,21]`) align consonantly with non-12-TET tunings (`Pelog`, `Slendro`), while pure harmonic sawtooths clash harshly.
- **Native 12-TET vs. Heavy/Pd Microtones:** `NoteCell.midi` is integer 12-TET. Inside Leviathan, evoke microtonal unease via: (1) pure monophonic `SUB` fundamental on tonic (never detune sub!), (2) **`OKIT` `P1 TuneOffset`** (`0.01 = 48 cents` continuous quarter-tone/JI tuning on percussive pipes/bells), (3) `CZPD P7` (`0.52..0.56`) / `OT2 P6` (`0.12..0.28`) *ombak* beating, and (4) `bender_params.shift_norm` (`0.488..0.495`) / `echo.shift_hz` (`-2.2..-8 Hz`).

| Scale / Raga | Pitch-Class Set (from Tonic = 0) | Character & Game-Score Compositional Cue |
| :--- | :--- | :--- |
| **Iwato** (Japan) | `[0, 1, 5, 6, 10]` (`C Db F Gb Bb`) | Two semitone sighs (`Db->C`, `Gb->F`) + exposed tritone. Prime subterranean dread. |
| **Hirajoshi** (Japan) | `[0, 2, 3, 7, 8]` (`C D Eb G Ab`) | Austere lonely plucks (`WEST`/`OTIS`); lean on `Ab->G` over bare `C` pedal. |
| **Ryukyu** (Okinawa) | `[0, 4, 5, 7, 11]` (`C E F G B`) | Keep dark low-mid (`WEST`); lean on stark `B-C` / `E-F` semitone friction, no major chords. |
| **Gagaku Ritsu** (Japan) | `[0, 2, 5, 7, 10]` (`C D F G Bb`) | Stark ritual lines + *jo-ha-kyū* pacing; **NO** *shō* mouth-organ cluster chords! |
| **Pelog (12-TET sketch)** | `[0, 1, 3, 7, 8]` (`~0,120,270,670,785 c`) | Pair with irrational `FM4` / `WEST` metallophones; tight vs wide interval leaps. |
| **Slendro (12-TET sketch)** | `[0, 2, 5, 7, 10]` (`~240 c/step`) | Interlocking *kotekan* percussion on `FM4`/`PERC`; avoid harmonic saw chords. |
| **Maqam Hijaz-Kar** | `[0, 1, 4, 5, 7, 8, 11]` | Urgent ritual turns around `Db-E-F` over bare `C/G` anchor; never major pad. |
| **Maqam Saba (on D)** | `D, Eb(½b), F, Gb, A, Bb, C` (`[0,1,3,4,7,8,10]`) | Deeply mournful/disoriented (`d4` instability); keep strictly monophonic over tonic. |
| **Gnawa** (Morocco) | `[0, 3, 5, 7, 10]` + `6/8` over `4/4` | Hypnotic plucked *guembri* bass ostinato (`WEST`/`SUB`) + dark metallic triplets. |
| **D Phrygian-Locrian** | `[0, 1, 3, 5, 6, 11]` (`D Eb F G Ab C#`) | *Croydon Vault* dread hexachord: `b2`, tritone `b5`, `maj7` — zero major resolution. |
| **Puriya Dhanashree** | `[0, 1, 4, 6, 7, 8, 11]` (`S r G M# P d N`) | Komal `r/d` semitone pull against tivra `M#` tritone; cavernous dub resonance. |
| **Simhendramadhyamam** | `[0, 2, 3, 6, 7, 8, 11]` | Hungarian minor / Melakarta #57; sharp tritone + `M7` tension. |
| **Sindhi Bhairavi / DSCH** | `[+2, +3, 0, -1]` (`D Eb C B`) | Chromatic dread cell crawling tightly around tonic. |

### 5.6 Archive Genre Calibration Matrix
*(Calibration references reflect the reference archive—check against them, never imitate. Apply target score + Hearing-Comfort overrides to every genre.)*

| Genre | Tempo (BPM) | Kick & Bass Topology | Signature Leviathan Palette (Dark/Comfort-Safe) |
| :--- | :---: | :--- | :--- |
| **Techno / Dub Techno** | `126–146` | 4/4 kick thinning in/out; rolling/polymetric `SUB` ducked under kick | `KICK`, `SUB`, `PERC` dark offbeats (`P5<=0.34`), `CHRD` short dub-delayed 5th stab, `echo` `rate224` |
| **Dark Ambient / Drone** | `55–85` (`Quarter`) | None or distant low thuds every 2–8 bars; mono `SUB` pedal (`36–65 Hz`) | `OTIS`/`OT2` (`P4<=0.38`), `FS77` (`/u/ /o/`), `AIR` (`P2<=0.24`), `WEST` sparse pings, `bender` `decay<=0.62` |
| **Horror Soundtrack** | `50–145` | Irregular heartbeats, mechanical clanks, sudden silence before ambush | Dry negative space, `Iwato`/`Saba` lines on `WEST`/`FM4`, `VAST` metallic scrapes, `2.5–6 kHz` wide open |
| **Deep Dubstep (Croydon)** | `138–142` (`140`) | Sparse half-time (`0, 6, 10, 14`), **heavy snare/clap strictly on row 8 (beat 3)**, `swing 0.56–0.60` | Pure chest `SUB` (`MIDI 38`), `PERC`/`OKIT` swung ghosts (`vel 55..82`), dotted-8th dark ping-pong |
| **Grime** | `138–142` (`140`) | Stark angular 2-step, abrupt 8-bar drops, bare bass-and-clap spaces | Hollow square `ACID`/`PVX2` (`P5 0.25..0.38`) + `SUB`, icy dark `CZPD` (`P6<=0.30`), ultra-dry mids |
| **Electro** | `122–138` (`130`) | **Syncopated 808 kick (`0, 6, 10` or `0, 3, 6, 10`)**, dry snares on `4, 12` | Rubber `FM4`/`SUB` octave lock, dark `FS77` robotics, `slapback` delay, tight mono punch |
| **Industrial / Perc-style** | `100–145` | Crushing 4/4 or broken `0, 3, 6, 10` anvil stomp | Saturated `PVX2`/`VAST`/`BBUS`, `FM4` irrational rebar clangs, short dark tank (tame `2.5–5 kHz`!) |
| **IDM / Footwork / Juke** | `110–165` (`160`) | Polymetric `3-over-4` (`0, 3, 6, 9, 12`), odd `length`, `retrig 2–4`, full-bar drum mutes | `WEST`/`FM4`/`SMPL` (`ChipClk` grit)/`BBUS`, micro-edited velocity & probability |
| **Reggae / Dub / Fourth World** | `65–110` | One-drop (beat 3 kick+rim) or steppers; huge round mono `SUB` with deliberate rests | Subtractive lane dropouts, `WEST` vactrol modal motifs, `echo` (`tone 0.26`, `shift_hz -4`) |
| **UKG / Minimal / Breakbeat** | `122–138` | 2-step skip (`0, 6/10`, `swing 0.58–0.62`) or tight short 4/4 (`80–130 ms` kick) | Surgical dry negative space, micro-clicks (`PERC` Mode 2 dark rims), polymetric 3/5-step bass |

---

## 6. Heavy / Pure Data Export & *Game-Score* `P63` Host Contract

### 6.1 Exact CLI Invocation
```bash
leviathan-app --export-heavy <project.leviathan.json> <out_dir> \
  --chain --name <score_name> --hvcc /usr/local/bin/hvcc
```
- **Always pass `--chain`** for multi-pattern songs; omitting `--chain` exports ONLY `selected_pattern` (4 bars)!
- `--name <score_name>` sanitizes to `[a-z0-9_]` and auto-prefixes `nr_` (namespace `nr_<name>`).
- Generates: `nr_score.pd`, `nr_lane0..5_<slug>.pd`, `uzdoom_manifest.json`, `INTEGRATION.md`, and `heavy/c/Heavy_nr_<name>.{h,hpp,c,cpp}`.

### 6.2 *Game-Score* (`P63`) Engine Host Contract
- **Audio Geometry:** `48,000 Hz`, `64-sample` blocks, stereo `dac~ 1 2` (`0` audio inputs—no `adc~`), `HV_SIMD_NONE` (bit-identical offline vs in-game), `64 KB` msg pool, `16 KB` in-queue, **`0 KB` out-queue** (no `[print]`).
- **Constant BPM:** Engine computes Chladni wall-plate phase as `samples_played * BPM / (60 * 48000)`. Never modulate tempo with `nr_intensity`.
- **Five Mandatory `@hv_param` Receivers:**
  - `nr_section` (`0x98F7B925`, `0–299`): section/tier jump aligned to bar boundaries.
  - `nr_intensity` (`0x53D4722D`, `0.0–1.0`): `0.12` dead / `0.20` calm / `0.35` stalked / `0.55` nearby / `1.0` combat -> triggers `nr_fill` (`>= 0.72`) and velocity weight (NOT filter brightening!).
  - `nr_menace` (`0xF0309589`, `0.0–1.0`): AI director dread -> saturation, wavefolder asymmetry, FM/ring-mod index, cistern shift speed.
  - `nr_room` (`0xF1CF7D4C`, `0–5`): stone damping & vocal/air formants.
  - `nr_seed` (`0xBB04757C`, `0–9,999,999`): drives ALL randomness deterministically (zero `noise~` or `random`).
- **Two-Stage Loudness Warning:** `uzdoom_manifest.json`'s `recommended_gain` is estimated from Rust `SynthRack` RMS, NOT the compiled Pd/C render (which typically lands `4–7 dB` quieter under dark filtering). Always compile C with `-DHV_SIMD_NONE=1`, render `30–45 s` at `(0, 0.55, 0.30, 0, 101)`, measure BS.1770 LUFS, and set `host_gain = clamp(10^((-21.5 - raw_lufs)/20), 1.0, 4.5)` (never `< 1.0f` in `nr_heavy_dsp.cpp`!).

### 6.3 Stock `main` vs. Upgraded Dark `heavy.rs` & `hvcc 0.17.3` Rules
| Feature | Stock `main` (`a93c76a`) | Upgraded Dark `heavy.rs` (`2026-11-30`) |
| :--- | :--- | :--- |
| `nr_seed` range | Clamped `0..65535` | Full `0..9,999,999` with prime-`65521` fold |
| Master darkness | 1-pole `lop~`; `nr_intensity` raises cutoffs | 2-pole `lop~` + `lop~ 3800` ceiling; `nr_intensity` drives velocity/fills |
| `PERC` / `OKIT` | Generic `PERC`; silent `OKIT` without PCM | 4-mode `PERC`; `OKIT` `P0` maps 8 procedural industrial drums |
| Delay / BEND | Fixed `125/167 ms` + 2-delay cross-reverb | Tempo-synced damped BBD + `-2.2 Hz` 4-line Hadamard FDN tank |
| `recommended_gain` floor | `0.75..4.5` | `1.0..4.5` |

- **`hvcc 0.17.3` `.pd` Rules:** Never emit `noise~`, `random`, `vcf~`, `delread4~`, `vline~`, `adc~`, or multi-statement `[expr]`. Inside `[expr]`, write literal **`$f1`, `$f2`** — **never** `\$f1`!

---

## 7. Worked Examples & Reusable Generator Pattern

### 7.1 Validated Package Examples (`out/package/examples/`)
All 6 recipe examples (`01`–`06`) are schema-validated (`validate_project.py` `[OK]`, 0 warnings) and calibrated after Loop Test 1 toward the midrange/sub/onset targets (`kick`/`sub` `level 0.44..0.53`, mid/`perc` `level 0.78..0.96`, `lv_sum <= 4.35`, `master_send: 0.0`, `SUB P2` locked `0.36..0.44` with `P1 0.58..0.66`, rich mid percussion `PERC` rims/toms/claps, no organ waves, short `bender_params`):

1. **`01_dark_minimal_loop.leviathan.json` (`128 BPM`, `swing: 0.54`, 1 pattern):** Kangding Ray / Claude Young / bergsonist minimal techno: punchy tight 4/4 `KICK` (`0.62`, `P0 0.18`), moving rolling 16th `SUB` (`0.56`, 32 steps), full `PERC` dry crack/rim/tom kit (`0.98`, `P5 0.38..0.45`), narrow-Q `2.5–2.8 kHz` shuffled 16th `AIR` shaker (`0.68`), 5-step polymetric muted `WEST` pluck (`0.80`), and 4 sparse dub `CHRD` stabs (`0.70`).
2. **`02_drone_bed_slow_locks.leviathan.json` (`72 BPM`, `Half` = 26.7 s seamless cavern drone):** Loop Test 2 confirmed **comfort PASS + `82.4` taste percentile** (nearest Underground Resistance / X-103 *Atlantis* & Lustmord *Heresy*). Uses overlapping `0.83–1.67 s` swells matching `heavy.rs` decay, steady soft `AIR` breath every 2 rows, `OT2 P7 = 0.02` killing `samphold~` clicks, gentle `WEST P1 = 0.14 / P7 = 0.28`, `K26` PWM (no organ), `FS77` `/u/ /o/ /a/` formants, and `SUB MIDI 43–46`.
3. **`03_acid_line.leviathan.json` (`136 BPM`, `swing: 0.52`, 1 pattern):** R.N.T.S. / Subsist hypnotic dark industrial acid: authoritative 4/4 `KICK` (`0.60`), dynamic accented moving TB-303 `ACID` (`0.92`, locked `P2 0.28..0.58`), full 909-style `PERC` clap/snare crack (`P5 0.46`) + rims/toms (`0.92`), driving 16th narrow-Q `AIR` shaker (`0.62`), taut `PVX2` LP/BP snarl (`0.65`), and 4 sparse dub `CHRD` stabs (`0.64`).
4. **`04_broken_beat_kit.leviathan.json` (`134 BPM`, `swing: 0.60`, 1 pattern):** Mala / UK 2-step / Claude Young broken beat: skippy 2-step `KICK` (`0.60`), heavily swung 48-hit `PERC` ghost-snare/rim/tom kit (`0.98`, `P5 0.38..0.45`), short wooden `FM4` claves/bongos (`0.74`, `P0 0.11`), hocketed `AIR` shuffled 16th shaker + 4 `SMPL` dub chords (`0.68`), moving bouncy `SUB` bassline (`0.58`, 24 steps), and 4 sparse `CZPD` dub chimes (`0.76`).
5. **`05_evolving_chain.leviathan.json` (`136 BPM`, `swing: 0.57`, 4 `OneX` patterns, `chain: [0,1,2,1,3,2]`):** Headhunter / Tempa evolving techno-dubstep chain: P0 percussive tension intro -> P1 Tempa half-time (heavy beat-3 snare/clap crack on row 8, `P5 0.46`, moving D-Phrygian `SUB` riff, swung rims/toms/shakers) -> P2 stepper climax (4/4+syncopated kick, beat-3 + 4/12 drive, dub `CHRD` stabs, `FS77` formants) -> P3 dub breakdown (kicks thin out while shakers/rims/delayed `WEST` sustain 6+ onsets/s).
6. **`06_bytebus_ritual.leviathan.json` (`110 BPM`, 1 pattern):** Loop Test 2 confirmed **comfort PASS + `51.0` taste percentile** (nearest Chihei Hatakeyama & Christina Vantzou). `BBUS` (`cycle_lock: true`) driven by `automation.byte_word` + ritual `PERC` + `WEST` cross-routed into `VAST` Alg 3 (`instruments.routing.inputs[5] = {"lane": 4}`).
7. **`starter.leviathan.json` (`132 BPM`):** Verbatim mirror of Leviathan's built-in `--starter` (`chain: []`, so `--export-heavy --chain` refuses it; use as syntax reference only, not a Game-Score mix template).

### 7.2 Real-Session Case Studies (Carbon's Reference Projects)
- **`nr_croydon_vault.leviathan.json` (`138 BPM`, 12 patterns / 48 bars):** Demonstrates all 18 machines hocketed across 6 lanes in **D Phrygian-Locrian** (`SUB` at `MIDI 38` = `D1 = 36.71 Hz` with locked `P2 = 0.24`), 6 distinct 2-pattern drum topologies (avoiding sameness), 4 compact dark `256/512`-sample banks, `bender_params.shift_norm = 0.489` (`-4.4 Hz`), and `echo.shift_hz = -2.2` (`rate224`).
- **`nr_puriya_cistern_reconstructed.leviathan.json` (`124 BPM`, Raag Puriya Dhanashree):** Demonstrates embedded `instruments.kit` (8 custom `29,762 Hz` PCM drums addressed on `MIDI 60..67` with `"velocity": "Soft"`, `"raw_output": false`, `"filter_taper": "Linear"`) and cross-lane routing (`Lane 0 OKIT -> Lane 4 VAST`).

### 7.3 Minimal Python Generator Helper
```python
def empty_cell():
    return {
        "active": False, "air": False, "midi": 60, "velocity": 100,
        "gate_fraction": 0.5, "probability": 100, "fill": "Always",
        "lock": {"machine": -1, "mask": 0, "values": [0.0] * 8},
        "micro_offset": 0, "retrig": 1,
    }

def note(midi, vel=96, gate=0.5, prob=100, fill="Always",
         machine=-1, params=None, micro=0, retrig=1, air=False):
    mask, vals = 0, [0.0] * 8
    for slot, val in (params or {}).items():
        mask |= 1 << slot
        vals[slot] = round(max(0.0, min(1.0, float(val))), 4)
    return {
        "active": True, "air": bool(air), "midi": int(midi),
        "velocity": int(max(1, min(127, vel))),
        "gate_fraction": round(max(0.05, min(1.0, float(gate))), 3),
        "probability": int(max(1, min(100, prob))), "fill": fill,
        "lock": {"machine": int(machine), "mask": mask, "values": vals},
        "micro_offset": int(max(-24, min(24, micro))),
        "retrig": int(max(1, min(4, retrig))),
    }
```

---

## 8. Measure, Then Adjust: Iterative Render Feedback Loop

Every time the PC loop renders your track (`--export-heavy --chain` -> `hvcc` -> `-21.5 LUFS` -> `nr_heavy_render`) and returns **comfort**, **spectral profile**, and **taste percentile**, apply targeted parameter nudges instead of guessing blindly:

| Measured Symptom | Target Band | Exact Leviathan Parameters to Nudge |
| :--- | :--- | :--- |
| **`sub < 60 Hz` too high (`> 0.40`)** | `<= 0.40` (target `0.32`) | Lower `KICK` & `SUB` `channels[].level` (`0.44..0.54`); tighten `KICK P0 Decay` (`0.18..0.26`) & raise `KICK P2/P4` (`0.58..0.66`); move some `SUB` notes up into `MIDI 46..52` (`58..82 Hz`); raise `SUB P1 Drive` (`0.58..0.68`) & locked `P2` (`0.36..0.46`) so energy shifts into `60–250 Hz`. |
| **`sub < 60 Hz` missing (`< 0.15`)** | `~0.20..0.38` | Drop `SUB` MIDI into `41..45` (`43.6..55 Hz`), raise `SUB` `level` slightly (`0.48..0.56`), or add sparse `KICK` downbeats (`level 0.48`). |
| **`centroid` too low (`< 220 Hz`) or `250 Hz–2 kHz` too thin (`< 0.15`)** | Centroid `220–420 Hz`; `250–2k >= 0.15` (target `0.24`) | Boost mid lanes (`PERC`, `WEST`, `FS77`, `FM4`, `CHRD`, `ACID`, `PVX2`, `OTIS`, `BBUS`) to `level 0.80..0.96` (compensates for `heavy.rs` kick-ducking & `0.42–0.68` internal gains); raise `PERC P2` (`0.64..0.80` wood/tom/rim body) & `P5` (`0.16..0.28` -> `bp~ 1.5–2.1 kHz`); open `WEST P1` (`0.36..0.48` fold) & `P7` (`0.48..0.58`); put `FS77 P3` in `0.22..0.50` (`/o/ /a/`); add short dry/dub `CHRD` stabs (`P0 0.26, P2 0.40..0.46`). |
| **`2–6 kHz` too low (`0.001–0.003` vs target `0.010–0.015`)** | `0.005–0.020` (`0.5–2%`; archive median `3%`, comfort WARN `6.4%`) | Loop Test 2 proved `PERC P5 <= 0.24` (`bp~ <= 1.88 kHz`) leaves `2–6 kHz` near `0.2%`! Lift `2–6 kHz` safely via **percussion bodies & narrow-Q bandpass bursts well below `6 kHz`**, NOT bright hats/leads: (a) on `PERC` (`heavy.rs:1853` `bp~ (340 + P5*4800 + nr_int*700), Q=1.6`), set **`P5 = 0.42..0.46`** (`~2.7–2.9 kHz`) + short `P0 = 0.14..0.18` on snare/clap cracks and **`P5 = 0.34..0.40`** (`~2.4–2.6 kHz`) on woody rims/ticks; (b) use `AIR` (`heavy.rs:1356`) as a **short dry narrow-Q 16th bandpass shaker**: **`P0 = 0.04..0.07`**, **`P2 = 0.36..0.42`**, **`P3 = 0.55..0.58`** (`Q ~ 3.8` centered `2.5–2.8 kHz`, `-22 dB` down at `6 kHz` -> lifts `2–6 kHz` to `~1–1.5%` with zero `>6 kHz` air bleed!). |
| **Comfort WARN/FAIL on `band_high` (`>0.064`), `band_air` (`>0.018`), or `shimmer_p90` (`>0.04`)** | Strictly below p75 & `shimmer <= 0.04` | Pull `PERC` Mode 3 `P5 <= 0.30` and thin/quiet hats; keep `AIR` shakers narrow-Q (`P3 >= 0.55, P2 <= 0.42`) or lower breath `AIR P2 <= 0.26`; lower `ACID P2 <= 0.52` / `P3 <= 0.62`; lower `FS77 P3 <= 0.48` & `P6 <= 0.42`; lower `CZPD P6 <= 0.28`; confirm `oversample.enabled: true`. |
| **Comfort WARN on `hf_transient_db` (`> 30 dB` over median)** | `<= 30 dB` | **Two causes:** (a) sharp unfiltered percussion/fold clicks -> soften `WEST P1 <= 0.20, P7 <= 0.32`, `OT2 P7 <= 0.05` (kills `samphold~` grit clicks!), `K26 P5 <= 0.20`; OR (b) **silent voids in sparse drones** (in `heavy.rs`, max envelope decay is `<= 930 ms`, so gaps `> 2 s` drop the `4–10 kHz` median to zero!) -> switch `Quarter` -> `Half`, overlap swells every `0.8–1.7 s`, and add a steady quiet `AIR` bed every 2 rows (`vel 42..48, P0 0.98, P2 0.26`). *(Verified in Loop Test 2: dropped Example 02 from `45 dB WARN` to `PASS` and lifted taste `56 -> 82.4`!)* |
| **Comfort WARN on `steady_hf_tone_s` (`> 2.0 s` above `3 kHz`)** | `<= 2.0 s` | Lower `FS77 P3 <= 0.48` & `P6 <= 0.44`; reduce high-Q resonance (`ACID`/`PVX2` `P3/P4 <= 0.62`); avoid holding static high notes `MIDI > 64` for `> 2 s`. |
| **`onsets/s` too low (`< 4.5/s`, or `< 6.0/s` on techno/dubstep)** | `4–6/s` general; **`6–8/s` techno/dubstep** | Loop Test 2 proved `~6.8–7.7` triggered rows/s still only yielded `3.2–4.3` measured acoustic onsets/s when sustained mid-synths masked transients! To reach **`6–8` acoustic onsets/s**: (a) drive a full dry 16th-note percussion grid (`PERC` cracks on `4/12` or beat-3 `8`, ghost snares `7/9/15`, woody rims `2/6/10/14`, toms `3/11` + narrow-Q `AIR` shuffled 16th shakers across `~8.5–9.1` triggered rows/s with velocity dynamics `48..108`); (b) shorten percussive `FM4`/`WEST` `P0` (`0.10..0.24`) so hits register as sharp transients; (c) keep all chain patterns at `OneX` (no sparse `Quarter`/`Half` intro dragging down average onset density). |
| **Low MERT taste percentile (`< 25%`) on drum-led tracks despite passing comfort** | Close to real archive records (`sim >= 0.72`) | Loop Test 2 showed textural tracks (`02` `82.4`, `06` `51.0`) scored high while drum-led tracks (`01` `7`, `04` `10`, `05` `4`) sounded like cluttered tracker loops rather than real techno/dubstep records. Fix the **rhythm section first**: (a) authoritative tight kick (`level 0.58..0.62`, `P0 0.18..0.20`, `P2/P4 0.70`); (b) **moving** syncopated `SUB` riff (20–32 steps with pitch contour & velocity shading, NOT a held static tone); (c) full ghosted/swung 16th percussion (`swing 0.54` techno / `0.57–0.60` Tempa-Mala broken/half-time, `micro_offset +2..+4`); (d) **restrain melodic lanes** to sparse hypnotic polymetric plucks & 4–8 dry dub stabs so the groove breathes! |

> **Claude 12-02 (loop test, Inkling round 3): don't use a steady AIR bed as the fix for the row above.** It produced a steady tone above 3 kHz held 34 s (comfort WARN; grates on ear fatigue), breaking "no steady tone above 3 kHz held > 2 s". Use overlapping swells and a bed low-passed under ~3 kHz; soften WEST/OT2 (OT2 P7 <= 0.05). Never route hits to a sampler slot with no PCM.


---

## 9. Automated QA & Pre-Flight Checklist (`checks.json`)

Every rendered track is scored against **18 machine-checkable items** in `out/package/checks.json`:

| Check ID | Target / Pass Threshold | Warn / Fail | Origin |
| :--- | :--- | :--- | :--- |
| `integrated_lufs_raw_score` | Raw `-24..-14 LUFS` (trim `-16.5` standalone / `-21.5` P63 host) | Fail `<-26` or `>-12` | Game-Score |
| `true_peak_ceiling` | `<= -1.0 dBTP` | Warn `>-1.5`, Fail `>-1.0` | General |
| `crest_factor_band` | `8–16 dB` rhythmic / `10–18 dB` drone | Fail `<6` or `>22 dB` | General |
| `low_end_mono_correlation_120hz` | `>= +0.70` (ideal `>= +0.85`) | Fail `< +0.50` | General |
| `full_band_mono_compatibility` | Corr `>= +0.30`, mono fold loss `<= 3.0 dB` | Fail `<0.0` or `>4.5 dB` | General |
| `spectral_balance_pink_tilt` | Slope `-6.0..-2.0 dB/oct`; spike `<= 10 dB` | Fail spike `>14 dB` | General |
| `tell_band_headroom_2500_6000hz` | `>= 12 dB` below RMS (explore) / `>= 8 dB` (combat) | Fail `<9` / `<6 dB` | Game-Score |
| `loop_seam_discontinuity` | Step `<= 0.015`, 10 ms RMS step `<= 4.0 dB` | Fail `>0.03` or `>7 dB` | General |
| `max_reverb_tail_rt60` | `<= 1.5 s` rhythmic / `<= 2.5 s` drone | Fail `> 3.5 s` | Game-Score |
| `dc_offset_and_infrasonic_rumble` | DC `<= 0.003`; `<25 Hz` margin `>= 12 dB` | Fail `>0.01` or `<6 dB` | General |
| `digital_clipping_and_nan` | `0` NaN/Inf, `0` clip runs (`>=3` samples `>=0.9999`) | Fail `> 0` | General |
| `silence_and_dynamic_range_sanity` | Active frames `>= 10%`, `> -55 LUFS`, `LRA >= 2.0 LU` | Fail below | General |
| `shader_automation_flicker_rate` | `|dz|<=0.15`, `|droll|<=0.25`, `|dfbk|<=0.15`, `<=2 Hz`, `custom_shader: null` | Fail above | Game-Score |
| `comfort_band_high_2k_6k` | `2–6 kHz` energy share `<= 0.0640` (archive p75) | Warn `>0.0640`, Fail `>0.1884` | **Comfort** |
| `comfort_band_air_6k_plus` | `>6 kHz` energy share `<= 0.0181` (archive p75) | Warn `>0.0181`, Fail `>0.0529` | **Comfort** |
| `comfort_shimmer_4k_10k_p90` | `4–10 kHz` 90th-pct frame share `<= 0.04` | Warn `>0.04`, Fail `>0.08` | **Comfort** |
| `comfort_hf_transient_crest_4k_10k` | `4–10 kHz` crest `<= 30.0 dB` | Warn `>30.0 dB` | **Comfort** |
| `comfort_steady_hf_tone_3k_plus` | Narrow `>3 kHz` tone (`>15 dB` peak) `<= 2.0 s` | Warn `>2.0 s` | **Comfort** |

**8-Point Pre-Flight Before Returning Any Track:**
1. `version: 2`, `voice_calibration: true`, `oversample.enabled: true`, `otis.warm_tables: true`, `bbus.cycle_lock: true`, `custom_shader: null`, `master_send: 0.0`, file `<= 8 MiB`.
2. Every pattern has `6 × 64` `lanes` + `64` `automation` rows; `chain` has valid indices (`1..=64` for songs).
3. `SUB` notes in `MIDI 36..52` with **bit 2 (`P2`) explicitly locked (`0.24..0.46`; `0.36..0.46` for harmonic body)**; `kick`/`sub` `level 0.44..0.55`, `pan: 0.0, delay_send: 0.0, fx_send: 0.0`; mid/`perc` lanes `0.78..0.96` (`lv_sum <= 4.5`).
4. Hearing-comfort dark ceilings respected: `PERC P5 <= 0.36 @ MIDI 43..54` (sparing hats), `AIR P2 <= 0.28`, `FS77 P3 <= 0.52` & `P6 <= 0.48`, `ACID P2 <= 0.56`, `CZPD P6 <= 0.35`, `OT2 P4 <= 0.42`.
5. Machine traps avoided: `PVX2 P1 = 0.50` & `P5` NOT in `0.48..0.58`; `VAST` Alg 1 NOT standalone; `K26 P1` NOT in `0.50..0.75` (no organ!) & `P7 >= 0.20`; `SMPL P3=0.35, P5=1.0` & `pcm <= 8192`; `echo.feedback <= 0.85` (`<= 0.95` hard compat).
6. If `instruments.kit` used: `"velocity": "Soft"`, `"raw_output": false`, `"filter_taper": "Linear"`, triggered on `MIDI 60..67`.
7. Game-Score rules met: no hymn/organ progressions, `bender_params.decay <= 0.52` (rhythmic) / `<= 0.62` (drone), `feedback <= 0.55`, `freeze: false`, smooth `<= 2 Hz` automation.
8. Passes `validate_project.py` (0 errors) -> ready for `--export-heavy --chain` + `comfort_check.py` + BS.1770 LUFS trim.
