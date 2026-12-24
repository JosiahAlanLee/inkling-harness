# Leviathan Composer's Guide for Inkling (Compact Priority Edition)

Priority-ordered rules, exact `.leviathan.json` syntax, field-tested machine ranges, and QA targets for small context windows. Full details live in `INKLING-LEVIATHAN-FULL.md`, `leviathan_project.schema.json`, `checks.json`, and `examples/`.

---

## Priority 1: Non-Negotiable Rules (Game-Score + Hearing Comfort)

These rules **override** all general electronic-music habits.

### 1.1 Hearing-Comfort Rules (Spectral Safety — `comfort_check.py`)
This spectral safety gate prevents ear-fatiguing high-frequency glare, harsh ride-cymbal shimmer, and piercing narrowband whines. Every render is checked at `22,050 Hz` STFT (`n=2048, hop=512`) against the author's 1,185-track archive:
- **`2–6 kHz` energy share (`band_high`):** target `<= 0.05` (median `0.0304`; **WARN `> 0.0640`**, **FAIL `> 0.1884`**).
- **`> 6 kHz` energy share (`band_air`):** target `<= 0.015` (median `0.0067`; **WARN `> 0.0181`**, **FAIL `> 0.0529`**).
- **`4–10 kHz` 90th-pct frame share (`shimmer_p90`):** **WARN `> 0.04`**, **FAIL `> 0.08`**.
- **`4–10 kHz` transient crest (`hf_transient_db`):** **WARN `> 30.0 dB`**.
- **Steady narrow tone `> 3 kHz` (`steady_hf_tone_s`, `> 15 dB` peak):** **WARN `> 2.0 s`**.

**How to Compose Comfort-Safe Tracks:**
1. **Hats sparing, quiet, dark:** No ride cymbals or busy bright 16th-note hats. On `PERC` Mode 3 (`P1 >= 0.75`), use **`P5 BandTone 0.26..0.36`**, **`MIDI 43..54`**, velocity `50..82`. **NEVER** `P5 >= 0.58` on `MIDI 60+`.
2. **Dark `AIR` & narrow-Q shakers:** For cavern breath beds, lock `AIR` **`P2` to `0.16..0.28`** (`level <= 0.45`). For crisp **dry 16th bandpass shakers** adding `1–1.5%` `2–6 kHz` body without `>6 kHz` bleed, use **`P0 = 0.04..0.07`**, **`P2 = 0.36..0.42`**, and narrow **`P3 = 0.55..0.58`** (`Q ~ 3.8`, `2.5–2.8 kHz`). **NEVER** `P2 >= 0.50` white-noise hiss!
3. **No sustained `> 3 kHz` tones:** Keep `FS77` on dark vowels **`P3 0.05..0.52`** (`/u/ /o/ /a/`) and `P6 <= 0.48` (never `/e/ /i/` > 2 s); `ACID` `P2 <= 0.56`, `P3 <= 0.68`; `CZPD` `P6 <= 0.35`; `K26` `P2 <= 0.55`, `P7 >= 0.20`; `OT2` `P4 <= 0.42`.
4. **Always enable `oversample.enabled: true`** and **`otis.warm_tables: true`**.

### 1.1b Spectral & Activity Targets ("Aim Here" — Ceilings AND Floors)
Comfort rules are **upper ceilings**—do **NOT** over-darken into pure sub! Aim for the midpoint of the reference archive and the target dark electronic soundtrack profile:

| Measure | Archive | Game-Score | **Aim Here** | Floor / Ceiling |
| :--- | :---: | :---: | :---: | :--- |
| **Tilt (dB/oct)** | `-4.8` | `-10.1` | **`-7.5`** | `-6.0` to `-8.5 dB/oct` |
| **Centroid (Hz)** | `432` | `203` | **`318`** | **Band: `220–420 Hz`** |
| **Sub (`< 60 Hz`)** | `0.16` | `0.47` | **`0.32`** | **Ceiling: `<= 0.40`** |
| **Low (`60–250 Hz`)** | `0.40` | `0.19` | **`0.30`** | Harmonic bass & kick body |
| **Mid (`250 Hz–2 kHz`)** | `0.21` | `0.27` | **`0.24`** | **Floor: `>= 0.15`** (archive core!) |
| **High (`2–6 kHz`)** | `0.030` | `0.000` | **`0.015`** | **`0.005–0.020` (`0.5–2%`)**; WARN `>0.064` |
| **Onsets / sec** | `3.6` | `6.4` | **`5.0`** | **Drum-led: `4–6/s`** (drones lower) |

- **Where the mids live:** Keep low-pass ceilings intact, and build `250 Hz–2 kHz` + `0.5–2%` `2–6 kHz` from **short dub chords (`CHRD`), harmonic basslines (`SUB P1 0.58..0.68, P2 0.36..0.46`, `ACID`, `PVX2`), mid percussion (`PERC` rims, toms, claps, wood), voice-like formants (`FS77` `/o/ /a/`), and woody/folded plucks (`WEST`, `FM4`, `OTIS`, `BBUS`)**.
- **Heavy-Export Ratio (`heavy.rs`):** `KickDrum` outputs at full `1.0` scale and ducks all non-drum lanes `-9 dB`, while mid synths sit at `0.42–0.68` gain. Keep **`kick`/`sub` channel levels at `0.44..0.55`** and push **mid/`perc` lanes to `0.78..0.96`** (`6-lane sum <= 4.5`)!

### 1.2 Game-Score Rules (Exact Author Direction)
1. **No hymn-like, church-like, or organ-like harmony:** Zero sustained triadic chord progressions, church organs, or choir pads. **Ban `K26` Drawbar Organ (`P1 0.50..0.75`)**. Restrict `CHRD` to short dry/dub-delayed bare-fifth stabs (`P0 <= 0.28`, `P2 <= 0.34`). Use monophonic modal lines over a single low tonic pedal, bare fifths, and `b2`/tritone tension.
2. **Short music reverb (`RT60 <= 2.5 s`; `<= 1.5 s` rhythmic):** `6.7 s` decay failed and was retired. Set `bender_params.freeze: false`, **`decay <= 0.52`** (rhythmic) / **`<= 0.62`** (drone), **`feedback <= 0.55`**. Build depth with dark tempo-synced echoes and slow oscillator morphing instead.
3. **Protect gameplay tells (`2.5–6.0 kHz`):** Keep `2.5–6.0 kHz` at least **`12 dB`** below broadband RMS in exploration/ambient (`>= 8 dB` combat) so an Armature's quiet first ceramic tick cuts through instantly.
4. **Measure loudness — never guess:** Raw render `-24..-14 LUFS`, True Peak `<= -1.0 dBTP`, crest `8–16 dB` (`10–18 dB` drone). Engine trims standalone scores to `~ -16.5 LUFS`; for UZDoom `P63` `nr_heavy_dsp.cpp`, measure `30–45 s` of the compiled `hvcc` C render at `(section=0, intensity=0.55, menace=0.30, room=0, seed=101)` and set `host_gain = clamp(10^((-21.5 - raw_lufs)/20), 1.0, 4.5)`.
5. **Long AV pieces & tone:** *Silent Hill*-grade physical dread + world scales; for long AV pieces (*Monolake / Burial / Perc* calibration references), use **`20–30 s` smooth crossfades**, **slow curves**, **no hard cuts**, and **kicks thinning organically in and out**.
6. **Photosensitivity:** All motion musical, **nothing flashes faster than `~2 Hz`**, hits move grains not brightness. Set `custom_shader: null`, keep `automation[row]` smooth (`|dz| <= 0.15`, `|droll| <= 0.25`, `|dfeedback| <= 0.15`).

---

## Priority 2: Exact `.leviathan.json` Skeleton, Enums & Load Blockers

### 2.1 Mandatory Calibration & Modern Block (Always Include)
```json
{
  "version": 2,
  "bpm": 128.0,
  "voice_calibration": true,
  "master_send": 0.0,
  "delay_mode": "long_ping_pong",
  "bender_params": { "shift_norm": 0.49, "feedback": 0.44, "decay": 0.48, "freeze": false },
  "mute_mask": 0, "solo_mask": 0,
  "selected_pattern": 0,
  "chain": [0],
  "sample_banks": [null, null, null, null],
  "custom_shader": null,
  "instruments": {
    "note_gates": { "enabled": true, "one_shot": [true, false, false, false, false, false] },
    "bbus": { "cycle_lock": true, "grit": [false, false, false, false, false, false] },
    "otis": { "warm_tables": true },
    "oversample": { "enabled": true, "grit": [false, false, false, false, false, false] }
  }
}
```
- `channels` (`[6]`): `{level: 0.0..=1.25 (use 0.44..0.55 kick/sub, 0.78..0.96 mid/perc; sum <= 4.5), pan: -1..1, delay_send: 0..1, fx_send: 0..1}`.
- `lane_patches` (`[6]`): `{machine: "<slug>", params: [8 floats 0..1]}`.
- `patterns` (`[1..=16]`): `{length: 1..=64, rate, swing: 0.50..=0.75, lanes: [6][64] NoteCell, automation: [64] AutomationRow}` — **ALWAYS pad `lanes` to `6 × 64` and `automation` to `64` even when `length < 64`!**
- `NoteCell`: `{active, air, midi: 0..127, velocity: 0..127, gate_fraction: 0..1, probability: 0..100, fill, micro_offset: -24..24, retrig: 1..4, lock: {machine: -1..17, mask: 0..255, values: [8 floats 0..1]}}`.
- **CRITICAL LEGACY `P2` LOCK RULE (`lib.rs:691`):** On machines `0..=6` (`kick, fm4, sub, air, smpl, acid, chrd`), leaving bit 2 (`mask & 4`) **unset** adds `+0.52 * env` auto-filter sweep on every note! **Explicitly set bit 2 (`mask |= 4`) on every `SUB` (`0.20..0.28`) and `AIR` (`0.16..0.28`) note!**

### 2.2 Exact Case-Sensitive Enums & Hard Load Blockers
- `rate`: `"Quarter"`, `"Half"`, `"OneX"`, `"TwoX"`, `"FourX"`, `"EightX"` *(PascalCase)*
- `fill`: `"Always"`, `"WhenFill"`, `"WhenNoFill"` *(PascalCase)*
- `delay_mode`: `"slapback"`, `"long_ping_pong"` *(snake_case)*
- `machine` slugs: `"kick"`, `"fm4"`, `"sub"`, `"air"`, `"smpl"`, `"acid"`, `"chrd"`, `"czpd"`, `"pvx2"`, `"vast"`, `"perc"`, `"west"`, `"otis"`, `"bbus"`, **`"otis2"`** *(NOT `"ot2"`!)*, `"fs77"`, `"k26"`, `"okit"`
- `echo`: `sync`: `"free"|"transport"|"midi_clock"`, `esp`: `"off"|"rate224"|"rate336"|"rate448"`, `ratio: 0..=7` (`4`=3/4, `5`=1/1), **`feedback <= 0.85`** (`<= 0.95` compat across `a93c76a` & `main`).
- `routing.inputs[6]`: `"instrument"`, `"capture"`, or `{"lane": 0..5}` (**acyclic only; works ONLY on `VAST` `ID 9`**, NOT `K26`!).
- `bytebus`: `mode`: `"xor"|"add"|"fold"`, `clock_div: 1..=8`.
- `kit.lanes[6]` (when using `OKIT`): **ALWAYS write `"velocity": "Soft", "raw_output": false, "filter_taper": "Linear"`** (omitted defaults silently lose ghost notes `-35 dB` and alias!).
- **Hard Load Blockers:** file `<= 8 MiB`; `sample_banks[].pcm` length `2..=8192` (NOT `65536`!); `chain.len() <= 64`; every pattern index `< patterns.len()`; no unknown JSON keys; no `NaN`/`Inf`; `bpm` in `40..=240` (constant!).

---

## Priority 3: 18-Machine Quick Reference (Ranges & Traps)

| ID | Slug | Role | Dark / Safe Sweet Spot | Fatal Trap to Avoid |
| :-: | :--- | :--- | :--- | :--- |
| `0` | `"kick"` | 808/909 kick (fixed `48 Hz` native) | `P0 0.22..0.44`, `P1 0.35..0.55`, `pan 0.0`, `one_shot: true` | Native ignores `midi`; keep `P0 <= 0.30` in keys clashing with 48 Hz. |
| `1` | `"fm4"` | 4-op FM chimes/perc/bass | `P2 0.25..0.48`, `P3` irrational ratios, `P5 0.15..0.38` | `P5 > 0.65` + `MIDI > 68` spikes `2–6 kHz`. |
| `2` | `"sub"` | Mono saw+sub (`-1200 c`!) | **Write `MIDI 36..52`** (`43..52` balances `<60` & `60–250`), **LOCK `P2 0.24..0.46`** (`0.36..0.46` harmonics), `P1 0.52..0.68`, `level 0.46..0.55` | `MIDI < 36` gets stripped by `22 Hz` HPF; unlocked `P2` buzzes! |
| `3` | `"air"` | Cavern breath / noise | **LOCK `P2 0.16..0.28`**, `P3 0.25..0.42`, `level <= 0.45` | `P2 >= 0.50` = `4.3 kHz` white noise -> **comfort FAIL**! |
| `4` | `"smpl"` | 12-bit variable-clock sampler | **`P3 = 0.35`, `P5 = 1.0`** (A440 unity), `P2 0.28..0.48` | Default `P5 = 0.85` plays `+210..240 c` sharp; `pcm > 8192` fails load. |
| `5` | `"acid"` | TB-303 squelch bass | Lock `P2 0.22..0.56`, `P3 0.48..0.68`, `MIDI 36..58` | `P2 > 0.70` + `P3 > 0.75` on `MIDI > 60` spikes `>3 kHz` fatigue. |
| `6` | `"chrd"` | Bare-fifth stab | **`P0 <= 0.28`, `P2 0.24..0.34`**, dry/dub-delayed stabs ONLY | **Never** sustain as pad in Game-Score! |
| `7` | `"czpd"` | Casio CZ glass/bell | `P2 0.28..0.56`, **`P6 <= 0.35`**, `P7 0.50..0.55`, `MIDI 45..62` | `P6 > 0.50` dumps `10 kHz` hiss -> **comfort FAIL**! |
| `8` | `"pvx2"` | Dual-osc Polivoks snarl | **`P1 = 0.50`** (unison), **`P5 0.20..0.42` (LP) OR `0.72..0.92` (BP)** | **`P5 0.48..0.58` = `-17 dB` dead zone** + `3.2 kHz` whistle! |
| `9` | `"vast"` | VAST FUN waveshaper (**only `{"lane": src}` target**) | `P0 0.0..0.24` (Alg 0) or `0.51..1.0` (Alg 2–3), `P3 0.26..0.42` | **`P0 0.25..0.50` (Alg 1) standalone = `-37.7 dB` / `6.5 kHz` fizz!** |
| `10` | `"perc"` | 4-mode kit (`P1`: `0.12` Snare, `0.37` Clap, `0.62` Rim, `0.87` Metal/Hat) | Dark hats: **`P5 0.26..0.36`, `MIDI 43..54`**, sparing hits | **`P5 >= 0.58` @ `MIDI 60+` = `4.3–7.8 kHz` -> comfort FAIL!** |
| `11` | `"west"` | Buchla vactrol LPG + fold | `P0 0.35..0.60`, `P1 0.18..0.45`, `P3 0.14..0.32`, `P7 0.45..0.65` | `P1 > 0.75` pushes harsh fold harmonics into `2.5–6 kHz`. |
| `12` | `"otis"` | Ensoniq transwave bed | `level 0.72..0.95`, `warm_tables: true`, `P1 0.18`/`0.68`, slow `P2` locks | Quietest uncalibrated (`-33.8 dB`); calibrated adds ~`+7.4 dB`. |
| `13` | `"bbus"` | 8-bit ByteBeat/ByteBus | `bbus.cycle_lock: true`, `P2 0.22..0.46`, drive `automation.byte_word` | `cycle_lock: false` plays unpitched noise. |
| `14` | `"otis2"` | Twin transwave (**slug `"otis2"`!**) | **`P4 <= 0.42`**, `P5 0.45..0.65`, `P6` (`<=0.01` mono, `0.01..0.55` unison, `0.55..0.80` 5th, `>=0.80` oct) | `"ot2"` fails load! `P4 > 0.55` brightens (`1,428 Hz` centroid). |
| `15` | `"fs77"` | Dual-formant vocal synth | Dark vowels **`P3 0.05..0.52`** (`/u/ /o/ /a/`), **`P6 0.30..0.48`** | `P3 > 0.65` + `P6 > 0.65` = `3 kHz` screech + ear fatigue WARN! |
| `16` | `"k26"` | Kurzweil multi-wave + post-FX | `P1 0.0..0.49` (PWM/Sync) or `0.76..1.0`, `P2 0.28..0.55`, **`P7 >= 0.20`** | **`P1 0.50..0.75` = Drawbar Organ (BANNED)!** `P7 == 0` spikes `2.9 kHz`! |
| `17` | `"okit"` | 8-slot ES5505 drum kit | Embed `kit.samples` PCM, `kit.lanes`: `Soft/false/Linear`, trigger **`MIDI 60..67`** (`P1` `0.01 = 48 c`!) | **Silent natively without PCM!** `MIDI 36` plays `-3` oct slow! *(Upgraded Heavy maps `P0` to 8 proc drums.)* |

---

## Priority 4: Mix, Low End, Space, Hocketing, Groove & Scales

- **6-Lane Role-Grouped Hocketing (10–18 Machines):**
  - `L0` (`pan 0.0, dly 0.0, fx 0.0, one_shot: true`): `KICK` + `OKIT` thuds.
  - `L1` (`pan 0.0, dly 0.0, fx 0.0`): `SUB` + `PVX2`/`ACID` (monophonic choke prevents `<110 Hz` mud!).
  - `L2` (`pan -0.20, dly 0.14, fx 0.08`): `PERC` (Modes 0–3) + `OKIT` dark pipes/hats.
  - `L3` (`pan -0.32, dly 0.24, fx 0.22`): `WEST` + `BBUS` + `SMPL`.
  - `L4` (`pan +0.34, dly 0.34, fx 0.32`): `FM4` + `CZPD` + short `CHRD`.
  - `L5` (`pan +0.30, dly 0.20, fx 0.38`): `FS77` + `K26` + `OT2` + `OTIS` + `VAST` + `AIR`.
- **Mono Low-End & Tracker Sidechain:** Always `master_send: 0.0`, `kick`/`sub` `pan: 0.0, delay_send: 0.0, fx_send: 0.0` (keeps `<120 Hz` correlation `>= +0.85`). Rest `SUB` on kick steps or drop velocity (`35..55`) / shorten prior `gate_fraction`; add `SUB P1 Drive 0.45..0.62` for small-speaker `80–180 Hz` harmonics.
- **Dark Cistern Space:** `delay_mode: "long_ping_pong"` + `instruments.echo` (`sync: "transport"`, `ratio: 4` dotted-8th or `5` quarter, `tone: 0.24..0.38`, `feedback: 0.40..0.62`, `shift_hz: -2.2..-8.0`, `shift_in_loop: true`, `esp: "rate224"`). On `bender_params`: `shift_norm: 0.488..0.495`, `decay <= 0.52` (rhythmic) / `<= 0.62` (drone), `feedback <= 0.55`, `freeze: false`.
- **Groove & Anti-Sameness:** `swing`: `0.50` straight, `0.54` minimal, `0.56–0.60` Croydon/Burial half-time (snare strictly on **row 8 = beat 3**), `0.667` triplet. `micro_offset`: `+3..+6` drags snares/rims late (`48 ticks/row`). Vary drum topology across movements (sparse heartbeat -> half-time -> `0, 3, 6, 10` broken stomp -> 3-over-4 -> dropout void), mix `Pattern.rate` (`Quarter`/`Half`/`OneX`), use `probability: 55..85` and `fill: "WhenFill"`.
- **Top Dark World Scales & Microtonal Tricks (from Tonic = 0):**
  - *Iwato:* `[0,1,5,6,10]` | *Hirajoshi:* `[0,2,3,7,8]` | *D Phrygian-Locrian:* `[0,1,3,5,6,11]` | *Puriya Dhanashree:* `[0,1,4,6,7,8,11]` | *Maqam Hijaz-Kar:* `[0,1,4,5,7,8,11]` | *Maqam Saba (on D):* `D Eb½b F Gb A Bb C` | *Pelog sketch:* `[0,1,3,7,8]` | *Slendro sketch:* `[0,2,5,7,10]` | *Gnawa:* `[0,3,5,7,10]` (`6/8` over `4/4`).
  - Pair stretched scales with inharmonic spectra (`FM4` irrational ratios, `WEST` fold, `PERC` Mode 3, `OT2` Table 1); never detune `SUB`. Evoke microtones via `OKIT P1` (`0.01 = 48 c`), `CZPD P7` (`0.52..0.56`), `OT2 P6` (`0.12..0.28`), and `echo`/`bender` Hz shift.

---

## Priority 5: Measure-Then-Adjust Loop, Heavy Export & QA Targets

1. **Always generate via Python** (`compose_<name>.py`), never hand-edit 64-row JSON or modify Rust. Validate with `python3 validate_project.py <file>`.
2. **Heavy Export (`--chain` mandatory for songs!):**
   `leviathan-app --export-heavy <file> <out_dir> --chain --name <score_name> --hvcc /usr/local/bin/hvcc`
   Keep `bpm` strictly constant (`samples_played * BPM / 2,880,000` drives Chladni wall plates). In `.pd` `[expr]` for `hvcc 0.17.3`, write `$f1` (never `\$f1`), and never use `noise~`/`random`/`vcf~`/`vline~`/`adc~`.
3. **Measure, Then Adjust (After Every Render):**
   - **`sub < 60 Hz > 0.40`:** Lower `KICK`/`SUB` `level` (`0.44..0.54`), shorten `KICK P0` (`0.18..0.26`), raise `KICK P2/P4` (`0.58..0.66`), shift `SUB` into `MIDI 45..52` with `P1 0.58..0.68` & locked `P2 0.36..0.46`.
   - **`centroid < 220 Hz` or `250–2k < 0.15`:** Boost mid/`PERC` lanes (`0.80..0.96`), raise `PERC P2` (`0.64..0.80` body) & `P5` (`0.16..0.28`), open `WEST P1/P7` (`0.38..0.48`/`0.48..0.58`), `FS77 P3` (`0.22..0.50`), add short dub `CHRD` stabs (`P0 0.26, P2 0.40..0.46`).
   - **`2–6 kHz < 0.005` (target `0.010–0.015`, archive median `0.030`, WARN `0.064`):** Lift `2–6 kHz` from **percussion bodies & narrow-Q bandpass bursts well below `6 kHz`** (NOT bright hats!): set `PERC` snare/clap cracks to **`P5 = 0.42..0.46`** (`bp~ 2.7–2.9 kHz`, `P0 = 0.14..0.18`) and rims to **`P5 = 0.34..0.40`** (`2.4–2.6 kHz`); add a dry shuffled 16th **`AIR` bandpass shaker** (`P0 = 0.04..0.07`, **`P2 = 0.36..0.42`**, **`P3 = 0.55..0.58`** -> tight `Q ~ 3.8` at `2.5–2.8 kHz`, `-22 dB` down at `6 kHz`).
   - **`band_high/band_air/shimmer` WARN:** Pull `PERC` hat `P5 <= 0.30` & thin hats, tighten `AIR` shaker `P3 >= 0.55 / P2 <= 0.42` (or breath `P2 <= 0.26`), lower `ACID P2 <= 0.52` / `FS77 P3 <= 0.48` / `CZPD P6 <= 0.28`.
   - **Claude 12-02, loop test of Inkling round 3: DO NOT use the steady AIR bed below.** It traded the click WARN for a steady tone above 3 kHz held 34 s (comfort WARN; grates on ear fatigue), which breaks the rule "no steady tone above 3 kHz held > 2 s". For drone gaps, use overlapping swells plus a band-limited bed low-passed under ~3 kHz, and softer WEST/OT2 settings (OT2 P7 <= 0.05). Never route hits to a sampler slot that has no PCM (it plays nothing).
   - **`hf_transient_db > 30 dB` WARN (esp. drones!):** In `heavy.rs`, max envelope decay is `<= 930 ms`, so gaps `> 2 s` drop median `4–10 kHz` to zero and make attacks spike `+45 dB`! Fix by overlapping swells every `0.8–1.7 s` (`Half` instead of sparse `Quarter`), keeping a steady quiet `AIR` bed every 2 rows (`vel 42..48, P0 0.98, P2 0.26`), setting `OT2 P7 <= 0.05` (no `samphold~` click), and softening `WEST P1 <= 0.16, P7 <= 0.28`. *(Verified Loop 2: fixed `02` WARN -> PASS & taste `56 -> 82.4`!)*
   - **`onsets/s < 4.5` (or `< 6.0` on techno/dubstep) & low taste on drum-led tracks:** Drive a full dry 16th percussion grid (`PERC` cracks + ghost snares + rims + toms + narrow-Q `AIR` shuffled 16th shakers = `~8.5–9.1` triggered rows/s -> `~6–8` acoustic onsets/s!), anchor with tight punchy `KICK` (`0.58..0.62`, `P0 0.18..0.20`, `P2/P4 0.70`) + **moving** 20–32 step `SUB` riff (NOT a static held tone!), use real style swing (`0.54` techno / `0.57–0.60` Tempa-Mala half-time/broken, `micro +2..+4`), keep chains `OneX`, and restrain synth clutter to sparse polymetric plucks & dub stabs.
4. **18 Machine-Checkable Targets (`out/package/checks.json`):**
   - **Loudness / Peak / Dynamics:** Raw `-24..-14 LUFS` (trim `-16.5` standalone / `-21.5` P63 host `gain 1.0..4.5`), True Peak `<= -1.0 dBTP`, Crest `8–16 dB` (`10–18 dB` drone), `LRA >= 2.0 LU`, `0` NaN/clip runs, DC `<= 0.003`, `<25 Hz` margin `>= 12 dB`.
   - **Stereo / Loop / Space:** `<120 Hz` corr `>= +0.70` (ideal `>= +0.85`), full-band corr `>= +0.30` (mono loss `<= 3 dB`), loop seam `<= 0.015` / `<= 4 dB` 10 ms RMS step, `RT60 <= 1.5 s` rhythmic / `<= 2.5 s` drone.
   - **Spectral / Tell-Band / Visual:** Tilt `-6..-2 dB/oct` (spikes `<= 10 dB`), `2.5–6 kHz` clearance `>= 12 dB` explore / `>= 8 dB` combat, visual automation `<= 2 Hz` (`|dz|<=0.15, |droll|<=0.25, |dfbk|<=0.15`, `custom_shader: null`).
   - **Hearing Comfort (`comfort_check.py`):** `band_high` (`2–6 kHz`) `<= 0.0640` WARN / `<= 0.1884` FAIL; `band_air` (`6+ kHz`) `<= 0.0181` WARN / `<= 0.0529` FAIL; `shimmer_p90` (`4–10 kHz`) `<= 0.04` WARN / `<= 0.08` FAIL; `hf_transient_db` `<= 30 dB`; `steady_hf_tone_s` (`>3 kHz`) `<= 2.0 s`.
