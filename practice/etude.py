#!/usr/bin/env python3
"""A short way to play Leviathan: an etude (small JSON) -> a full project -> a WAV.

    etude.py render ETUDE.json OUT_DIR      builds OUT_DIR/project.leviathan.json, validates it, renders OUT_DIR/take.wav
    etude.py manual [TOPIC]                 the player's manual (the etude format, machines, catalog sections, docs)

The etude format is described in MANUAL_ETUDE below; that text is what the player reads.
"""
import base64, hashlib, json, math, os, re, shutil, struct, subprocess, sys
from functools import lru_cache
from pathlib import Path

HOME = Path.home()
CLONE = Path(os.environ.get("LEVIATHAN_CLONE", str(HOME / "inkling-search/leviathan-render")))
LEV = Path(os.environ.get("LEVIATHAN_BIN", str(CLONE / "target/release/leviathan-app")))
PACK_PROJECT = Path(os.environ.get("INKLING_PACK_PROJECT", str(HOME / "agent-jobs/inkling-compose-duet-20261203/out/duet.leviathan.json")))
PACK_14K_PROJECT = Path(os.environ.get("INKLING_PACK_14K_PROJECT", str(HOME / "agent-jobs/inkling-r3-t12-14k-musika-archive-riff-20261208/out/r3_t12_14k_musika_archive_riff.leviathan.json")))
PACK_INFO = Path(os.environ.get("INKLING_PACK_INFO", str(HOME / "agent-jobs/inkling-samples-20261203/samples.jsonl")))
STUDIO_PARTS = Path(os.environ.get("INKLING_STUDIO_PARTS", str(HOME / "agent-jobs/owner-round3-parts-20261207")))
HORROR_PACK = Path(os.environ.get("INKLING_HORROR_PACK", str(HOME / "agent-jobs/soundtrack-carpenter-shining-rave-pack-20261217")))
HORROR_PACK_V2 = Path(os.environ.get("INKLING_HORROR_PACK_V2", str(HOME / "agent-jobs/soundtrack-thing-overlook-rave-v2-96bpm-20261217")))
STUDIO_KITS = {
    "studio_kick": {
        "name": "Organic Studio Kicks (Round Analog)",
        "badge": "SKCK",
        "clips": [
            str(STUDIO_PARTS / "kicks/mar29_1428-kick-01.wav"),
            str(STUDIO_PARTS / "kicks/mar29_1428-kick-02.wav"),
            str(STUDIO_PARTS / "kicks/mar29_1428-kick-04.wav"),
            str(STUDIO_PARTS / "kicks/mar29_1547-kick-02.wav"),
        ],
        "about": "4 verified round analog studio kicks (clips 0-3). Always pan 0.0, #1 mix leader & peak ceiling owner. Use MIDI/clip 0-3 or grid chars 0-3 / A-D (accent) / a-d (ghost) / X,x,o,g.",
    },
    "studio_snare": {
        "name": "Organic Studio Snares",
        "badge": "SSNR",
        "clips": [
            str(STUDIO_PARTS / "hits/mar29_1428-snare-01.wav"),
            str(STUDIO_PARTS / "hits/mar29_1428-snare-03.wav"),
            str(STUDIO_PARTS / "hits/apr29_1143-snare-02.wav"),
            str(STUDIO_PARTS / "hits/mar29_1547-snare-02.wav"),
        ],
        "about": "4 verified organic studio snares (clips 0-3). Replaces retired synthetic fmperc snares. Use MIDI/clip 0-3 or grid chars 0-3 / A-D / a-d.",
    },
    "studio_toms": {
        "name": "Organic Studio Toms",
        "badge": "STOM",
        "clips": [
            str(STUDIO_PARTS / "hits/mar29_1428-toms-01.wav"),
            str(STUDIO_PARTS / "hits/mar29_1428-toms-02.wav"),
            str(STUDIO_PARTS / "hits/mar29_1428-toms-03.wav"),
            str(STUDIO_PARTS / "hits/mar29_1428-toms-04.wav"),
        ],
        "about": "4 verified organic studio toms (clips 0-3, high to floor) for fills and turnarounds.",
    },
    "studio_hats": {
        "name": "Organic Studio Hi-Hats & Shakers",
        "badge": "SHAT",
        "clips": [
            str(STUDIO_PARTS / "hits/apr29_1143-hats-02.wav"),
            str(STUDIO_PARTS / "hits/apr29_1143-hats-03.wav"),
            str(STUDIO_PARTS / "hits/aug05_1753-hats-04.wav"),
            str(STUDIO_PARTS / "hits/mar29_1547-hats-01.wav"),
            str(STUDIO_PARTS / "hits/mar29_1547-hats-03.wav"),
            str(STUDIO_PARTS / "hits/mar29_1547-hats-05.wav"),
        ],
        "about": "6 verified organic studio hi-hats/shakers (clips 0-5, warmly shaped 1400-8200 Hz). Replaces retired synthetic perc hats. Use 4-6 clips with swung syncopation and dynamic velocity spread (e.g. grid \"A.b.C.a.d.E.b.f.\").",
    },
    "horror_drones": {
        "name": "Shining RAVE Corridor Drones (4-bar, 104 BPM)",
        "badge": "HDRN",
        "native_bpm": 104,
        "clips": [
            str(HORROR_PACK / "drones_shining/shining-rave-drift-corridor-01-4bar.wav"),
            str(HORROR_PACK / "drones_shining/shining-rave-drift-corridor-02-4bar.wav"),
            str(HORROR_PACK / "drones_shining/shining-rave-slow-other-01-4bar.wav"),
            str(HORROR_PACK / "drones_shining/shining-rave-slow-other-02-4bar.wav"),
        ],
        "about": "4 cavernous Overlook Hotel 4-bar RAVE drones (clips 0-1: neural drift corridor brass/organ; clips 2-3: 2x half-speed haunted bowed strings/boiler swells). Trigger ONCE on row 0 of a 64-row section (e.g. [[0, 0, 104]] or [[0, 2, 104]]).",
    },
    "horror_pulses": {
        "name": "Carpenter RAVE Bass & Synth Pulses (104 BPM)",
        "badge": "HPLS",
        "native_bpm": 104,
        "clips": [
            str(HORROR_PACK / "pulses_carpenter/carpenter-rave-bass-p1-8th-2bar-104bpm.wav"),
            str(HORROR_PACK / "pulses_carpenter/carpenter-rave-bass-p2-16th-2bar-104bpm.wav"),
            str(HORROR_PACK / "pulses_carpenter/carpenter-rave-bass-p3-stalk-4bar-104bpm.wav"),
            str(HORROR_PACK / "pulses_carpenter/carpenter-rave-synth-p2-arp-2bar-104bpm.wav"),
            str(HORROR_PACK / "pulses_carpenter/carpenter-rave-synth-p3-dread-2bar-104bpm.wav"),
        ],
        "about": "5 bar-locked 104 BPM Carpenter RAVE pulses (0: 8th bass 2-bar, 1: 16th bass 2-bar, 2: stalk bass 4-bar, 3: VHS synth arp 2-bar, 4: dread ostinato 2-bar). Trigger 2-bar clips on rows 0 & 32 ([[0, 3, 106], [32, 4, 106]]) or 4-bar clip 2 on row 0!",
    },
    "horror_stings": {
        "name": "Shining RAVE Chimes & Horror Stings",
        "badge": "HSTG",
        "native_bpm": 104,
        "clips": [
            str(HORROR_PACK / "stings_chimes/shining-rave-sting-01.wav"),
            str(HORROR_PACK / "stings_chimes/shining-rave-sting-02.wav"),
            str(HORROR_PACK / "stings_chimes/shining-rave-sting-03.wav"),
            str(HORROR_PACK / "stings_chimes/overlook-rave-whisper-stab-01.wav"),
        ],
        "about": "4 eerie 1.4-1.8s Shining chimes & spectral VHS horror stings (clips 0-2: Overlook tritone chimes; clip 3: whisper swell). Place sparsely on turnarounds, bar 4, or breakdown entries (e.g. [[48, 0, 100]] or [[16, 3, 96], [56, 1, 100]]).",
    },
    "horror_drums": {
        "name": "Horror RAVE Slow Electro Drum Loops & One-Shots (104 BPM)",
        "badge": "HDRM",
        "native_bpm": 104,
        "clips": [
            str(HORROR_PACK / "drums_pulse/horror-rave-drums-heartbeat-2bar-104bpm.wav"),
            str(HORROR_PACK / "drums_pulse/horror-rave-drums-pulse-2bar-104bpm.wav"),
            str(HORROR_PACK / "drums_pulse/horror-rave-drums-stalk4x4-2bar-104bpm.wav"),
            str(HORROR_PACK / "drums_pulse/horror-drumsep-kick-01.wav"),
            str(HORROR_PACK / "drums_pulse/horror-drumsep-snare-01.wav"),
            str(HORROR_PACK / "drums_pulse/horror-drumsep-hats-01.wav"),
        ],
        "about": "3 mutated 2-bar 104 BPM horror-electro drum loops (0: heartbeat, 1: slow pulse, 2: stalk 4x4 — trigger on rows 0 & 32!) + 3 DrumSep isolated horror one-shots (3: kick, 4: snare, 5: hats).",
    },
    "thing_drones": {
        "name": "The Thing x Overlook Arctic Bowed Drones (4-bar, 96 BPM, D Minor/Locrian)",
        "badge": "TDRN",
        "native_bpm": 96,
        "clips": [
            str(HORROR_PACK_V2 / "drones_thing_96/thing-overlook-bowed-drift-01-4bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "drones_thing_96/thing-overlook-bowed-drift-02-4bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "drones_thing_96/overlook-bowed-slow2x-01-4bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "drones_thing_96/thing-arctic-sub-drone-01-4bar-96bpm.wav"),
        ],
        "about": "4 glacial 4-bar (10.0s @ 96 BPM) arctic/Overlook bowed-string & Outpost-31 sub-wind RAVE drones (0-1: bowed drift, 2: 2x half-speed Penderecki bowed swell, 3: subterranean arctic wind/sub drift). Trigger ONCE on row 0 ([[0, 0, 102]] or [[0, 2, 100]]).",
    },
    "thing_pulses": {
        "name": "The Thing RAVE Heartbeat Bass & Glacial Synth Pulses (96 BPM, D Minor)",
        "badge": "TPLS",
        "native_bpm": 96,
        "clips": [
            str(HORROR_PACK_V2 / "pulses_thing_96/thing-rave-bass-heartbeat-2bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "pulses_thing_96/thing-rave-bass-stalk-4bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "pulses_thing_96/thing-rave-synth-corridor-arp-2bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "pulses_thing_96/thing-rave-synth-polivoks-creep-2bar-96bpm.wav"),
        ],
        "about": "4 exact 96.0 BPM (REQUIRES bpm=96!) The Thing RAVE pulses: 0=heartbeat bass 2bar (rows 0 & 32), 1=stalk bass 4bar (row 0), 2=glacial corridor arp 2bar (rows 0 & 32), 3=Polivoks creep 2bar (rows 0 & 32).",
    },
    "thing_stings": {
        "name": "Overlook Penderecki Bowed-String Horror Stings (96 BPM Pack v2)",
        "badge": "TSTG",
        "native_bpm": 96,
        "clips": [
            str(HORROR_PACK_V2 / "bowed_stings_96/overlook-bowed-sting-01.wav"),
            str(HORROR_PACK_V2 / "bowed_stings_96/overlook-bowed-sting-02.wav"),
            str(HORROR_PACK_V2 / "bowed_stings_96/overlook-bowed-sting-03.wav"),
        ],
        "about": "3 eerie 1.6s neural RAVE Penderecki bowed-string & glass-cluster horror stings (clips 0-2). Place sparsely on turnarounds & breakdown entries ([[48, 0, 96]] or [[16, 2, 94]]).",
    },
    "thing_drums": {
        "name": "The Thing Linn/808 Slow Horror Grooves & Clockwork Ticks (96 BPM)",
        "badge": "TDRM",
        "native_bpm": 96,
        "clips": [
            str(HORROR_PACK_V2 / "drums_linn808_96/thing-linn808-drums-heartbeat-ticks-2bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "drums_linn808_96/thing-linn808-drums-linn808-stalk-2bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "drums_linn808_96/thing-linn808-ticks-only-2bar-96bpm.wav"),
            str(HORROR_PACK_V2 / "drums_linn808_96/thing-drumsep-kick-01.wav"),
            str(HORROR_PACK_V2 / "drums_linn808_96/thing-drumsep-snare-01.wav"),
            str(HORROR_PACK_V2 / "drums_linn808_96/thing-drumsep-hats-01.wav"),
        ],
        "about": "3 exact 96.0 BPM (REQUIRES bpm=96!) analog Linn/808 horror drum loops (0: heartbeat+ticks, 1: Linn/808 stalk, 2: KICK-FREE cavernous clockwork ticks & hollow rimshots — trigger on rows 0 & 32!) + 3 DrumSep one-shots (3: kick, 4: snare, 5: hats).",
    },
}
HORROR_V1_104_LOCKED = {"horror_pulses", "horror_drums"}  # rhythmic 104 BPM loops — require bpm=104!
HORROR_V2_96_LOCKED = {"thing_pulses", "thing_drums"}     # rhythmic 96 BPM loops — require bpm=96!
HORROR_LOCKED_KITS = HORROR_V1_104_LOCKED | HORROR_V2_96_LOCKED
HORROR_KITS = {"horror_drones", "horror_pulses", "horror_stings", "horror_drums",
               "thing_drones", "thing_pulses", "thing_stings", "thing_drums"}
BASS_MACHINES = {"fm4", "bass", "sub"}
KICK_MACHINES = {"studio_kick", "kick"}
SNARE_MACHINES = {"studio_snare", "anadrum", "fmperc"}
HAT_MACHINES = {"studio_hats", "perc"}
DRUM_MACHINES = KICK_MACHINES | SNARE_MACHINES | HAT_MACHINES | {"studio_toms", "horror_drums", "thing_drums"}
ROWS, LANES, MAX_SECONDS = 64, 8, float(os.environ.get("ETUDE_MAX_SECONDS", 600))
LOOP_SECONDS = 60.0                                  # "loops" never takes a take past this: long pieces are written out
RATES = {"Quarter": 0.25, "Half": 0.5, "OneX": 1.0, "TwoX": 2.0, "FourX": 4.0, "EightX": 8.0}
AUTO = {"z": 0.2, "roll": 0.0, "feedback": 0.4, "byte_word": 60, "byte_override": False}

MANUAL_ETUDE = """THE ETUDE FORMAT (the argument of play)

{"bpm": 120,            40-240
 "rows": 16,            1-64 rows are played; one row is a 16th note at rate "OneX"
 "loops": 2,            how many times the rows repeat (1-8), up to 60 s in all; longer pieces are songs
 "tail": 1.5,           seconds of ring-out after the last row (0-8)
 "rate": "OneX",        Quarter, Half, OneX, TwoX, FourX, EightX
 "swing": 0.5,          0.5-0.75
 "lanes": [             up to 8 lanes, played together
   {"machine": "fm4",                     a machine slug: see manual("machines") (includes studio_kick, studio_snare, studio_toms, studio_hats!)
    "role": "bass",                       optional role hint: kick, bass, snare, hats, toms, lead, pad, riff
    "params": {"1": 0.6, "Cutoff": 0.4},  the lane's 8 sound parameters (coda: 17), by index 0-7 or by label; the rest stay at
                                          the machine's defaults. A list of 8 numbers also works. All are 0-1.
    "level": 0.7, "pan": 0.0,             level 0-1.25 (keep the sum over lanes under 4.5), pan -0.4 (left) .. +0.4 (right)
    "delay_send": 0.0, "fx_send": 0.0,    0-1. Pan and the sends are what make a take stereo: see manual("stereo")
    "insert": {"kind": "chorus"},         a stereo effect on the lane: chorus, phaser, ring_mod; see manual("fx")
    "notes": [[0, 48], [4, 51, 110, 0.8],              [row, midi, velocity (1-127, default 100), gate (0-1, default 0.5)]
              {"row": 8, "midi": 55, "vel": 90, "gate": 0.5,
               "lock": {"2": 0.9},       per-note parameter locks: this note only, parameter index -> value
               "retrig": 1, "micro": 0, "prob": 100, "machine": "sub"}]}],   "machine" plays this one note on another machine
 "automation": {"z": 0.2, "roll": 0.0, "feedback": 0.4},   the pattern's performance row (one object for all rows, or a list per row)
 "pack": false,         true loads the 16-sample duet pack; "14k" loads the 32 kHz / 14 kHz-cap Musika+Archive+RAVE pack: see manual("pack")
 "master": false,       true applies the calibrated 14 kHz mastering chain (clipper off, bass_mono on, 14 kHz LPF, -1 dBTP limiter, -17.5 LUFS) + role-aware lane EQ/sidechain/dynamics!
 "sampler_window": "off",   off, trim, slices4, slices8, slices16
 "song": {...},         sections played in a chain, in place of the lanes' notes: see manual("song")
 "patch": {...},        Patch Studio: modules and cables that play with the take: see manual("patch")
 "mix": {...},          mix buses: four groups, a convolution room, tuned resonators, rhythmic ducking: see manual("mix")
 "extra": {}}           any other top-level project fields, merged as they are (master_send, delay_mode, bender_params,
                        lane_dynamics, mastering, instruments.echo ...): see manual("writing") and manual("quirks")

COMPACT GRID SHORTHAND (saves tokens in full songs — works in any lane's or section's notes!):
- A 16-step bar string (or list of 1-4 bar strings for 64 rows; spaces ignored):
  * "." or "-" = rest; "g"=vel 52, "o"=vel 76, "x"=vel 104, "X"=vel 122
  * On studio_kick/studio_snare/studio_toms/studio_hats: "0"-"5" = clip 0-5 (vel 104), "a"-"f" = ghost clip 0-5 (vel 54), "A"-"F" = accent clip 0-5 (vel 124)!
    Example 4-bar swung multi-hat groove: ["A.b.C.a.d.E.b.f.", "A.b.c.F.d.b.E.a.", "A.c.B.a.E.d.C.f.", "A.b.C.e.D.f.B.a."]
- Or an object: {"grid": ["..x...x..x..x...", ...], "pitches": [34, 34, 37, 39, 41], "vel": 106, "gate": 0.35}
  (cycles through "pitches" on every hit, or uses single "midi" — great for tight basslines and leads!).

On a "smpl" lane with "pack": true or "14k", a note may say {"row": 0, "bank": 7} to play sample bank 7 at its own pitch (midi 60),
and {"row": 0, "bank": 7, "slice": 2} to play slice 2 when sampler_window is slices4/8/16.

What comes back: what your ears heard, then measurements of the take: length, peak and RMS level, how the
energy divides between sub (<60 Hz), low (60-250), low-mid (250-2k), high (2k-8k) and air (>8k), the centroid, the
crest factor, onsets per second, a Stereo line (width, left/right correlation, which side it leans to), the level
and placement of each lane, and any warnings from the instrument."""


MANUAL_STEREO = """STEREO ON LEVIATHAN (measured on this instrument)

Every machine makes a mono voice, and every voice starts in the centre. With all lanes at pan 0 and no sends, left and
right are identical and the take is mono. (The one exception found: esq1 has a trace of its own stereo, about -37 dB.)

What creates stereo:
- "pan" on a lane, -1 (left) to +1 (right), places that voice. One lane at pan 0.5 leans right by 8 dB. Two lanes at
  -0.4 and +0.4 give a width of about -9 dB.
- "delay_send" on a lane, 0-1, feeds the stereo delay: at 0.4 the width is about -17 dB.
  "extra": {"delay_mode": "slapback"} or {"delay_mode": "long_ping_pong"} chooses the delay.
- "fx_send" on a lane, 0-1, feeds the effects return: at 0.4 the width is about -26 dB.
- "extra": {"master_send": 0.3} sends the whole mix to the effects: about -20 dB.

What does not create stereo: the Spread, TwinSpread and Detune parameters (ens, chrd, otis2, fm4), the lane inserts
(chorus, phaser, ring_mod), and lane_dynamics width on a centred lane. They change the tone; the take stays mono.

The taste to play to (the producer's):
- The low end has a bit more mono presence than the top. Lows stay near the centre; the highs carry the width.
  In the Stereo line, the low band should read narrower (a more negative number) than the high band.
- No hard panning. Keep pans within about -0.4 to +0.4.

Reading the Stereo line of a take:
- width: the level of the sides against the centre. Mono is "none". The finished tracks so far measured -19 to -16 dB.
- by band: the same measure for low (under 250 Hz), mid (250 Hz - 2 kHz) and high (over 2 kHz). "centre only" means that
  band has nothing in the sides.
- left/right correlation: +1 means both sides move together, near 0 means they are unrelated, below 0 they cancel in mono.
- leans: which side is louder, and by how much. A balanced mix leans by less than 1 dB.

A layout that works: kick, sub and bass at pan 0 with no sends; mid voices at about -0.2 to +0.2; high voices at about
-0.35 to +0.35; delay_send or fx_send on the mid and high voices for depth. Put different voices on the two sides:
the same voice at mirrored pans cancels out of the sides.

Your ears take in left and right together (the mid), so they do not tell you where a voice sits: the Stereo line and
the lane placements do."""


@lru_cache(None)
def catalog(section):
    out = subprocess.run([str(LEV), "--catalog", "--compact", "--section", section], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


PATCH_CATALOG = Path(__file__).resolve().parent / "patch-catalog.json"   # for builds without --catalog --section patch


@lru_cache(None)
def patch_catalog():
    """Every Patch Studio module (its saved JSON as the palette adds it, and its ports), the cable endpoints, the lane
    return modes and the graph limits."""
    try:
        return catalog("patch")["patch"]
    except (subprocess.CalledProcessError, KeyError, ValueError):
        return json.loads(PATCH_CATALOG.read_text())["patch"]


def patch_types():
    out = {}
    for m in patch_catalog()["modules"]:
        out.setdefault(m["type"], m)
    return out


# Coda Vowel is a Patch Studio module, not a lane machine. A "coda" lane plays it: the lane's notes drive the module
# (pitch, strike, velocity) and its sound replaces the lane's own voice. Each knob is 0-1 over the module's range.
CODA_KNOBS = [  # label, field, low, high, module default
    ("Stretch", "time_stretch", 1.0, 16.0, 8.0),
    ("SacLen", "sac_length_cm", 2.0, 5.0, 2.19),
    ("Diphthong", "diphthong_cm", -1.5, 1.5, 0.66),
    ("Vowel", "vowel_morph", 0.0, 1.0, 0.0),
    ("IPI", "ipi_ms", 1.5, 6.0, 3.104),
    ("Echo", "echo_decay", 0.0, 0.88, 0.45),
    ("CodaDur", "coda_duration_s", 0.08, 4.0, 1.15),
    ("Rhythm", "rhythm", 0.0, 1.0, 0.375),
    ("OffAxis", "off_axis", 0.0, 1.0, 0.22),
    ("Shunt", "valve_shunt", 0.0, 1.0, 1.0),
    ("Profile", "profile", 0.0, 1.0, 1 / 12),
    ("Coartic", "coarticulation", 0.0, 1.0, 0.35),
    ("PulseGate", "first_pulse_gate", 0.0, 1.0, 0.0),
    ("FormantQ", "formant_q", 3.0, 16.0, 6.5),
    ("InGain", "input_gain", 0.0, 2.0, 1.0),
    ("Spread", "stereo_spread", 0.0, 1.0, 0.35),
    ("Strike", "strike_level", 0.0, 1.0, 0.85),
]
CODA_RHYTHMS = ["single_click", "coda113", "regular5_r", "increasing9i"]
CODA_PROFILES = ["ec1_corpus", "atwood", "fork", "pinchy", "tbb", "jocasta"]
CODA_CHOICES = {"rhythm": CODA_RHYTHMS, "profile": CODA_PROFILES}
CODA_CARRIER = "sub"
CODA_MAKEUP_DB = 15.0   # the module comes back through the lane about 13 dB under its own output; v2 is 3 dB quieter
CODA_ABOUT = (
    "Coda Vowel: a sperm whale's click and vowel, slowed down. Each note strikes the phonic lips; the click rings "
    "through the spermaceti organ (a comb of echoes IPI apart) and the distal air sac (a vowel filter). Pitch moves the "
    "formants: midi 60 plays them as set, an octave up doubles them and halves the echo spacing. Knobs, 0-1 over: "
    "Stretch 1-16x slowdown (8x puts the whale's 4-8 kHz formants at 500-1000 Hz); SacLen 2-5 cm (longer is lower); "
    "Diphthong -1.5..+1.5 cm of sac change across a phrase (positive falls); Vowel 0 a (air-sac valve shut: one formant and the full bright click) .. 1 i (valve open: two formants, the top "
    "end muffled); "
    "IPI 1.5-6 ms between echoes; Echo 0-0.88 echo feedback; CodaDur 0.08-4 s for a whole phrase; Rhythm picks what one "
    "note fires: under 0.25 one click, 0.25-0.5 a 1+1+3 coda (five clicks), 0.5-0.75 five even clicks, 0.75 and up nine "
    "slowing clicks; OffAxis 0-1 where you listen from: 0 in front of the head, on the beam (brightest), 0.61 above the back "
    "(110 degrees, where tags sit), 1 behind (the top end shaded away); Shunt 0-1 how much the open valve does: 1 the full "
    "muffle and echo change of i, 0 none (Vowel then moves only the formants, and the click stays bright); "
    "Profile picks whose i, from the recorded whales (a is set by SacLen alone, so Profile does nothing at Vowel 0): "
    "under 0.17 EC1 Corpus (the average of many), then Atwood, Fork (its i is an even pair of peaks), Pinchy, TBB, and "
    "0.83 and up Jocasta (the highest voice, its upper i peak the strongest); Coartic 0-1 how slowly the sac follows its "
    "own glide (Diphthong) and returns between notes: 0 at once, 1 smooth (about 0.2 s); "
    "PulseGate 0-1 takes the echoes away (1 leaves only the first pulse); FormantQ 3-16 how sharp the formants ring "
    "(higher is narrower and more pitched); InGain 0-2 how loud the excite lane enters the sac; Spread 0-1 how wide the "
    "echoes spread in stereo; Strike 0-1 how hard the lips strike. Coda has 17 knobs, 0-16. A coda lane can also take "
    "\"excite\": the index of another, non-coda lane in the take; that lane's sound is fed into the whale's head too, at "
    "InGain, and still plays on its own lane; set that lane's level to 0 to hear it only through the whale. Per-note locks do not reach it. At most two coda lanes in a take.")


def _coda_machine():
    return {"slug": "coda", "name": "Coda Vowel", "badge": "CODA", "id": None,
            "params": [{"idx": i, "label": k[0], "default": round((k[4] - k[2]) / (k[3] - k[2]), 4)}
                       for i, k in enumerate(CODA_KNOBS)],
            "about": CODA_ABOUT}


def _coda_params(vals):
    out = {}
    for (label, field, lo, hi, _), v in zip(CODA_KNOBS, vals):
        ch = CODA_CHOICES.get(field)
        out[field] = ch[min(len(ch) - 1, int(v * len(ch)))] if ch else round(lo + v * (hi - lo), 4)
    return out


def _coda_patch(lanes):
    """lane index -> (knob values, excite lane or None); returns instruments.patch_studio: per coda lane, Coda Vowel ->
    VCA -> the lane, with the excite lane's audio into the module's Excite L/R."""
    nodes, cables, modes = [], [], ["auto"] * LANES
    for k, (lane, (vals, excite)) in enumerate(sorted(lanes.items())):
        cv, vca = 2 * k + 1, 2 * k + 2
        nodes.append({"id": cv, "pos": [280.0, 150.0 + 200.0 * k], "bypassed": False, "run_mode": "composition",
                      "module": {"type": "coda_vowel", "params": _coda_params(vals)}})
        nodes.append({"id": vca, "pos": [520.0, 150.0 + 200.0 * k], "bypassed": False, "run_mode": "composition",
                      "module": {"type": "vca", "gain_db": CODA_MAKEUP_DB, "exponential": False}})
        for kind, port in (("lane_pitch", 0), ("lane_gate", 1), ("lane_vel", 3)):
            cables.append({"source": {"kind": kind, "lane": lane}, "dest": {"kind": "node_in", "node_id": cv, "port": port}})
        if excite is not None:
            cables.append({"source": {"kind": "lane_audio", "lane": excite}, "dest": {"kind": "node_in", "node_id": cv, "port": 2}})
        cables.append({"source": {"kind": "node_out", "node_id": cv, "port": 0}, "dest": {"kind": "node_in", "node_id": vca, "port": 0}})
        cables.append({"source": {"kind": "node_out", "node_id": vca, "port": 0}, "dest": {"kind": "lane_audio_return", "lane": lane}})
        modes[lane] = "replace"
    return {"version": 1, "enabled": True, "aux_gain": 0.8, "lane_return_modes": modes, "layout": "off",
            "next_node_id": len(nodes) + 1, "nodes": nodes, "cables": cables}


def _studio_machine(slug):
    info = STUDIO_KITS[slug]
    return {"slug": slug, "name": info["name"], "badge": info["badge"], "id": None,
            "params": [{"idx": i, "label": f"Aux{i}", "default": 0.5} for i in range(8)],
            "about": info["about"]}


def machines():
    base = {m["slug"]: m for m in catalog("machines")["machines"]}
    base["coda"] = _coda_machine()
    for slug in STUDIO_KITS:
        base[slug] = _studio_machine(slug)
    return base


class Bad(ValueError):
    pass


def _num(v, lo, hi, name):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Bad(f"{name} must be a number, got {v!r}")
    if not lo <= f <= hi:
        raise Bad(f"{name} must be between {lo} and {hi}, got {f}")
    return f


def _params(m, given):
    vals = [p["default"] for p in m["params"]]
    n = len(vals)
    if given is None:
        return vals
    if isinstance(given, list):                       # 8 numbers also work for coda (ten knobs): the rest stay at defaults
        if not 8 <= len(given) <= n:
            raise Bad(f"params as a list needs {n} numbers, got {len(given)}")
        return [_num(v, 0, 1, "a parameter") for v in given] + vals[len(given):]
    squash = lambda x: re.sub(r"[^a-z0-9]", "", str(x).lower())
    labels = {squash(p["label"]): p["idx"] for p in m["params"]}
    for k, v in given.items():
        pk = re.fullmatch(r"p(\d+)", squash(k))
        idx = int(k) if str(k).isdigit() else int(pk.group(1)) if pk else labels.get(squash(k))
        if idx is None and len(squash(k)) >= 3:                  # a short form such as "Reso", when only one label fits
            fits = [i for lab, i in labels.items() if lab.startswith(squash(k))]
            idx = fits[0] if len(fits) == 1 else None
        if idx is None or not 0 <= idx < n:
            raise Bad(f"{m['slug']} has no parameter {k!r}; its parameters are " +
                      ", ".join(f"{p['idx']} {p['label']}" for p in m["params"]))
        vals[idx] = _num(v, 0, 1, f"parameter {k}")
    return vals


def _vel_to_clip_gain(vel):
    """Map MIDI velocity 1..127 -> studio clip gain ~0.36..1.52 (dynamic spread >= 0.30!)."""
    return round(0.35 + (max(1, min(127, float(vel))) / 127.0) * 1.17, 3)


def _expand_notes(raw, rows, slug=None, is_kick=False):
    """Expand compact grid shorthand (str, list[str], or {'grid': ...}) into standard note dicts/lists."""
    if raw is None:
        return []
    is_studio = slug in STUDIO_KITS
    n_clips = len(STUDIO_KITS[slug]["clips"]) if is_studio else 0

    def _from_grid(grid, midi=None, pitches=None, vel=104, gate=0.45, bank=None, lock=None):
        if isinstance(grid, str):
            s = re.sub(r"[\s|]+", "", grid)
            if not s:
                return []
            if len(s) < rows:
                s = (s * ((rows // len(s)) + 1))[:rows]
            else:
                s = s[:rows]
        elif isinstance(grid, list) and all(isinstance(g, str) for g in grid):
            parts = [re.sub(r"[\s|]+", "", g) for g in grid if g.strip()]
            s = "".join(parts)
            if not s:
                return []
            if len(s) < rows:
                s = (s * ((rows // len(s)) + 1))[:rows]
            else:
                s = s[:rows]
        else:
            raise Bad("grid must be a step string (e.g. 'x...x...x...x...') or list of bar strings")
        out = []
        p_idx = 0
        default_midi = 0 if is_studio else (36 if (slug == "kick" or is_kick) else 48)
        for r, ch in enumerate(s):
            if ch in (".", "-", "_"):
                continue
            v = vel
            m = default_midi if midi is None else midi
            if pitches:
                m = pitches[p_idx % len(pitches)]
            if ch in ("g", "o", "x", "X"):
                v = {"g": 50, "o": 76, "x": 104, "X": 124}[ch]
            elif is_studio and ch in "0123456789":
                m = int(ch) % n_clips
                v = vel
            elif is_studio and ch in "abcdef":
                m = (ord(ch) - ord("a")) % n_clips
                v = 52
            elif is_studio and ch in "ABCDEF":
                m = (ord(ch) - ord("A")) % n_clips
                v = 124
            elif ch in "0123456789" and not is_studio:
                v = min(127, max(20, int(ch) * 13 + 10))
            else:
                raise Bad(f"unknown grid character {ch!r}; use . - x X o g on synth lanes (0-5 / a-f / A-F are for studio drum lanes only)")
            note = {"row": r, "midi": int(m), "vel": int(v), "gate": gate}
            if bank is not None:
                note["bank"] = bank
            if lock:
                note["lock"] = dict(lock)
            out.append(note)
            p_idx += 1
        return out

    if isinstance(raw, str):
        return _from_grid(raw)
    if isinstance(raw, dict):
        if "grid" not in raw:
            raise Bad(f"notes object must contain 'grid', got keys {sorted(raw)}")
        pitches = raw.get("pitches")
        if pitches is not None and (not isinstance(pitches, list) or not pitches):
            raise Bad("notes 'pitches' must be a non-empty list of MIDI notes")
        return _from_grid(
            raw["grid"],
            midi=raw.get("midi"),
            pitches=pitches,
            vel=raw.get("vel", 104),
            gate=raw.get("gate", 0.45),
            bank=raw.get("bank"),
            lock=raw.get("lock"),
        )
    if isinstance(raw, list):
        if raw and all(isinstance(x, str) for x in raw):
            return _from_grid(raw)
        return raw
    raise Bad(f"notes must be a list, a grid string, or a {{'grid': ...}} object, got {type(raw).__name__}")


def _cell(n, ms, window, studio_slug=None):
    if isinstance(n, list):
        if not 2 <= len(n) <= 4:
            raise Bad(f"a note list is [row, midi, velocity, gate], got {n}")
        n = dict(zip(("row", "midi", "vel", "gate"), n))
    if not isinstance(n, dict) or "row" not in n:
        raise Bad(f"a note needs a row, got {n!r}")
    row = int(_num(n["row"], 0, ROWS - 1, "row"))
    if studio_slug in STUDIO_KITS:
        n_clips = len(STUDIO_KITS[studio_slug]["clips"])
        clip_raw = n.get("clip", n.get("midi", 0))
        clip_idx = int(_num(clip_raw, 0, 127, "clip")) % n_clips
        vel = n.get("vel", n.get("velocity", 104))
        if isinstance(vel, float) and 0 < vel <= 1:
            vel = max(1, round(vel * 127))
        vel_i = int(_num(vel, 1, 127, "velocity"))
        gain = _num(n["gain"], 0.15, 2.0, "gain") if "gain" in n else _vel_to_clip_gain(vel_i)
        vals = [0.0, round(float(gain), 3), 1.0, 6.0, 0.5, 0.5, 0.5, 0.5]
        return row, {
            "active": True, "air": bool(n.get("air", False)), "midi": clip_idx,
            "velocity": vel_i,
            "gate_fraction": min(_num(n.get("gate", 0.8), 0.05, 1.0, "gate"), 1.0),
            "probability": int(_num(n.get("prob", 100), 0, 100, "prob")),
            "fill": n.get("fill", "Always"),
            "lock": {"machine": -1, "mask": 0b1111, "values": vals},
            "micro_offset": int(_num(n.get("micro", 0), -127, 127, "micro")),
            "retrig": int(_num(n.get("retrig", 1), 1, 8, "retrig")),
        }
    lock, machine = dict(n.get("lock") or {}), -1
    if "machine" in n:
        if n["machine"] not in ms or n["machine"] == "coda" or n["machine"] in STUDIO_KITS:
            raise Bad(f"unknown machine {n['machine']!r}" + ("; virtual machines play only on their own lane" if n["machine"] == "coda" or n["machine"] in STUDIO_KITS else ""))
        machine = ms[n["machine"]]["id"]
    if "bank" in n:
        lock["3"] = (int(_num(n["bank"], 0, 15, "bank")) + 0.5) / 16
        if "slice" in n:
            count = {"slices4": 4, "slices8": 8, "slices16": 16}.get(window)
            if not count:
                raise Bad("a slice needs sampler_window slices4, slices8 or slices16")
            lock["4"] = (int(_num(n["slice"], 0, count - 1, "slice")) + 0.5) / count
    vel = n.get("vel", n.get("velocity", 100))
    if isinstance(vel, float) and 0 < vel <= 1:                  # a 0-1 velocity
        vel = max(1, round(vel * 127))
    mask, vals = 0, [0.0] * 8
    for k, v in lock.items():
        i = int(_num(k, 0, 7, "a lock index"))
        mask |= 1 << i
        vals[i] = round(_num(v, 0, 1, "a lock value"), 4)
    return row, {
        "active": True, "air": bool(n.get("air", False)), "midi": int(_num(n.get("midi", 60), 0, 127, "midi")),
        "velocity": int(_num(vel, 1, 127, "velocity")),
        "gate_fraction": min(_num(n.get("gate", 0.5), 0.01, 64, "gate"), 1.0), "probability": int(_num(n.get("prob", 100), 0, 100, "prob")),
        "fill": n.get("fill", "Always"), "lock": {"machine": machine, "mask": mask, "values": vals},
        "micro_offset": int(_num(n.get("micro", 0), -127, 127, "micro")), "retrig": int(_num(n.get("retrig", 1), 1, 8, "retrig")),
    }


def _empty():
    return {"active": False, "air": False, "midi": 60, "velocity": 100, "gate_fraction": 0.5, "probability": 100,
            "fill": "Always", "lock": {"machine": -1, "mask": 0, "values": [0.0] * 8}, "micro_offset": 0, "retrig": 1}


def _air():
    c = _empty()
    c["active"] = True
    c["air"] = True
    return c


def _pattern(sec, k, ms, window, coda, n_lanes, in_song, names=None, kick_lane=None, bass_lane=None, auto_duck_air=False, default_swing=None):
    """One section (rows, rate, swing, automation, notes by lane) -> a project pattern."""
    where = f"section {k}: " if in_song else ""
    rows = sec["rows"]
    lanes = [[_empty() for _ in range(ROWS)] for _ in range(LANES)]
    for key, raw_notes in sec["notes"].items():
        i = int(key) if str(key).isdigit() else -1
        if not 0 <= i < n_lanes or i not in sec.get("_valid", range(n_lanes)):
            raise Bad(f"{where}notes for lane {key!r}, but the lanes are 0-{n_lanes - 1}")
        slug = names[i] if names and i < len(names) else None
        notes = _expand_notes(raw_notes, rows, slug=slug, is_kick=(i == kick_lane))
        for n in notes:
            if i in coda and isinstance(n, dict) and ({"lock", "bank", "machine"} & set(n)):
                raise Bad(f"lane {i}: a coda lane takes no per-note lock, bank or machine; set its knobs in the lane's params")
            row, cell = _cell(n, ms, window, studio_slug=slug if slug in STUDIO_KITS else None)
            if row >= rows:
                raise Bad(f"{where}lane {i}: a note on row {row}, but only rows 0-{rows - 1} are played")
            lanes[i][row] = cell
    if auto_duck_air and kick_lane is not None and bass_lane is not None and kick_lane != bass_lane:
        for r in range(rows):
            if lanes[kick_lane][r]["active"] and not lanes[kick_lane][r]["air"] and not lanes[bass_lane][r]["active"]:
                lanes[bass_lane][r] = _air()
    auto = sec.get("automation") or {}
    if isinstance(auto, dict):
        auto = [auto] * ROWS
    if not isinstance(auto, list) or not all(isinstance(a, dict) and set(a) <= set(AUTO) for a in auto):
        raise Bad(f"{where}automation is an object (or a list of objects) with any of {list(AUTO)}")
    auto = [{**AUTO, **(auto[r] if r < len(auto) else auto[-1] if auto else {})} for r in range(ROWS)]
    out = {"length": rows, "rate": sec["rate"], "lanes": lanes, "automation": auto}
    sw = sec.get("swing", default_swing)
    if sw is not None:
        out["swing"] = _num(sw, 0.5, 0.75, f"{where}swing")
    return out


def _song(song, rows, rate):
    """{"sections": [...], "chain": [...]} -> (sections with defaults + base/drop expanded, chain)."""
    if not isinstance(song, dict) or set(song) - {"sections", "chain"} or not isinstance(song.get("sections"), list):
        raise Bad('"song" is {"sections": [section, ...], "chain": [section index, ...]}')
    secs = song["sections"]
    if not 1 <= len(secs) <= 24:
        raise Bad("a song has 1-24 sections")
    out = []
    for k, sec in enumerate(secs):
        if not isinstance(sec, dict) or set(sec) - {"rows", "bars", "rate", "swing", "automation", "notes", "base", "drop"}:
            raise Bad(f"section {k} is an object with any of rows (or bars), rate, swing, automation, notes, base, drop")
        merged = {}
        if "base" in sec:
            b = sec["base"]
            if not isinstance(b, int) or isinstance(b, bool) or not 0 <= b < k:
                raise Bad(f"section {k}: base must be an earlier section index (0-{k - 1}), got {b!r}")
            prev = out[b]
            merged = {
                "rows": prev["rows"], "rate": prev["rate"],
                **({"swing": prev["swing"]} if "swing" in prev else {}),
                **({"automation": prev["automation"]} if "automation" in prev else {}),
                "notes": dict(prev["notes"]),
            }
            for dl in (sec.get("drop") or []):
                merged["notes"].pop(str(dl), None)
        elif "drop" in sec:
            raise Bad(f"section {k}: 'drop' requires 'base'")
        if "rows" in sec:
            r = sec["rows"]
        elif "bars" in sec:
            r = min(ROWS, int(_num(sec["bars"], 0.0625, 4, "bars") * 16))
        else:
            r = merged.get("rows", rows)
        rt = sec.get("rate", merged.get("rate", rate))
        if rt not in RATES:
            raise Bad(f"section {k}: rate must be one of {list(RATES)}")
        notes_in = sec.get("notes") or {}
        if not isinstance(notes_in, dict):
            raise Bad(f'section {k}: notes are {{"lane index": notes, ...}}')
        notes = dict(merged.get("notes") or {})
        for lk, lv in notes_in.items():
            notes[str(lk)] = lv
        item = {**merged, **{kk: vv for kk, vv in sec.items() if kk not in ("base", "drop", "notes")},
                "rows": int(_num(r, 1, ROWS, f"section {k} rows")), "rate": rt, "notes": notes}
        out.append(item)
    chain = song.get("chain", list(range(len(secs))))
    if not isinstance(chain, list) or not 1 <= len(chain) <= 64 or not all(
            isinstance(c, int) and not isinstance(c, bool) and 0 <= c < len(secs) for c in chain):
        raise Bad(f"chain is a list of 1-64 section indexes, 0-{len(secs) - 1}")
    return out, chain


INSERT_KINDS = ("off", "chorus", "phaser", "ring_mod")


def _insert(ins, i):
    if not isinstance(ins, dict) or ins.get("kind") not in INSERT_KINDS or set(ins) - {"kind", "mix", "rate", "depth", "tone"}:
        raise Bad(f'lane {i}: insert is {{"kind": one of {list(INSERT_KINDS)}, "mix", "rate", "depth", "tone" (0-1)}}')
    out = {"kind": ins["kind"], "mix": 0.5, "rate": 0.3, "depth": 0.5, "tone": 0.5}
    for k in ("mix", "rate", "depth", "tone"):
        if k in ins:
            out[k] = _num(ins[k], 0, 1, f"insert {k}")
    return out


SEQUENCER_TYPES = {
    "bb_namagiri", "bb_dream", "bb_watchtower", "bb_sigil", "bb_yarrow", "bb_kamea",
    "bb_lattice", "bb_wheel", "bb_counter2", "bb_roulette", "bb_register",
    "bb_lookup", "bb_lookup2", "bb_switch", "bb_pipeline", "bb_shield",
    "double_helix", "kinetic",
}
SEQUENCER_PRESETS = (
    "double_helix", "kinetic_dream", "shield_geomancy", "parametron_vote",
    "namagiri_dream", "dream_echo", "namagiri", "watchtower_dream", "sigil_dream",
    "yarrow_kamea", "lattice_bindubba", "wheel_counter", "seance_ghost", "cathedral_space",
    "bessel_congas",
)


def sequencer_names_in(spec):
    """Return short names of Patch Studio generative sequencers / exotic processors present in spec['patch']."""
    p = (spec or {}).get("patch") if isinstance(spec, dict) else None
    if not isinstance(p, dict):
        return []
    out = []
    for n in p.get("nodes") or []:
        t = (n.get("module") or {}).get("type", "") if isinstance(n, dict) else ""
        if t in SEQUENCER_TYPES or t in ("seance", "cathedral", "bessel_membrane", "parametron"):
            short = t[3:] if t.startswith("bb_") else t
            if short not in out:
                out.append(short)
    return out


def has_sequencer_patch(spec):
    """True when spec['patch'] cables at least one ByteBusLab oddball sequencer into the track."""
    p = (spec or {}).get("patch") if isinstance(spec, dict) else None
    if not isinstance(p, dict) or not (p.get("cables") or []):
        return False
    return any(((n.get("module") or {}).get("type", "") in SEQUENCER_TYPES)
               for n in (p.get("nodes") or []) if isinstance(n, dict))


def build_sequencer_patch(preset, target_lane=5, dream_lane=None, source_lane=None,
                          params=None, mod_bus=True, mod_gate=False, conga_lane=None):
    """Build a verified Patch Studio graph wiring Leviathan's oddball sequencers (Namagiri, Dream, Watchtower,
    Sigil, Yarrow+Kamea, Lattice, Wheel+Counter2, Seance, Cathedral) cleanly onto song lanes."""
    preset = str(preset or "").strip().lower()
    if preset not in SEQUENCER_PRESETS:
        raise Bad(f"unknown sequencer preset {preset!r}; pick one of {list(SEQUENCER_PRESETS)}")
    p = dict(params) if isinstance(params, dict) else {}
    t_ln = int(target_lane)
    d_ln = int(dream_lane) if dream_lane is not None else None
    s_ln = int(source_lane) if source_lane is not None else t_ln

    def _pick(keys, defaults):
        out = dict(defaults)
        for k in keys:
            if k in p and p[k] is not None:
                out[k] = p[k]
        return out

    nama_def = _pick(
        ("radius", "angle_turns", "depth", "root_midi", "span_semi", "thresh", "settle_v", "rate_hz", "source"),
        {"radius": 0.94, "angle_turns": 0.377, "depth": 16, "root_midi": 54, "span_semi": 12,
         "thresh": 0.0, "settle_v": 0.1, "rate_hz": 6.0, "source": 0},
    )
    dream_def = _pick(("auto",), {"auto": True})
    nodes, cables, return_modes = [], [], {}

    def cab(src, dst):
        cables.append({"source": src, "dest": dst})

    if preset == "double_helix":
        dh_def = _pick(
            ("turns", "rotation", "reach", "coupling", "stride", "rate", "root", "gain"),
            {"turns": 4.5, "rotation": 0.0, "reach": 0.57, "coupling": 0.80, "stride": 11, "rate": 4, "root": 50, "gain": 0.40},
        )
        nodes = [{"id": 1, "module": {"type": "double_helix", **dh_def}}]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 1, "port": 4}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 1, "port": 7}, {"kind": "lane_byte_bus", "lane": t_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 1, "port": 2}, {"kind": "lane_gate_override", "lane": t_ln})
            if d_ln is not None:
                cab({"kind": "node_out", "node_id": 1, "port": 5}, {"kind": "lane_gate_override", "lane": d_ln})
        if p.get("audio_mix"):
            cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_audio_return", "lane": t_ln})
            return_modes[str(t_ln)] = str(p.get("return_mode", "sum"))

    elif preset == "kinetic_dream":
        kn_def = _pick(
            ("drive", "coupling", "damping", "threshold", "rate", "root", "gain"),
            {"drive": 0.67, "coupling": 0.64, "damping": 0.32, "threshold": 0.16, "rate": 4, "root": 52, "gain": 0.40},
        )
        nodes = [
            {"id": 1, "module": {"type": "kinetic", **kn_def}},
            {"id": 2, "module": {"type": "bb_dream", **dream_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 1, "port": 4}, {"kind": "lane_byte_bus", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 1, "port": 2}, {"kind": "lane_gate_override", "lane": t_ln})
            if d_ln is not None:
                cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_gate_override", "lane": d_ln})
        if p.get("audio_mix"):
            cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_audio_return", "lane": t_ln})
            return_modes[str(t_ln)] = str(p.get("return_mode", "sum"))

    elif preset == "namagiri_dream":
        nodes = [
            {"id": 1, "module": {"type": "bb_namagiri", **nama_def}},
            {"id": 2, "module": {"type": "bb_dream", **dream_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 1, "port": 9}, {"kind": "lane_byte_bus", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "lane_gate_override", "lane": t_ln})
            if d_ln is not None:
                cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_gate_override", "lane": d_ln})

    elif preset == "dream_echo":
        if d_ln is None or d_ln == s_ln:
            raise Bad("dream_echo needs two different lanes: source_lane (heard) and dream_lane (answers)")
        nodes = [{"id": 1, "module": {"type": "bb_dream", **dream_def}}]
        cab({"kind": "lane_pitch", "lane": s_ln}, {"kind": "node_in", "node_id": 1, "port": 0})
        clk = {"kind": "transport_clock"} if p.get("clock") == "transport" else {"kind": "lane_gate", "lane": s_ln}
        cab(clk, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "lane_gate_override", "lane": d_ln})

    elif preset == "namagiri":
        nodes = [{"id": 1, "module": {"type": "bb_namagiri", **nama_def}}]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 1, "port": 9}, {"kind": "lane_byte_bus", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 1, "port": 6}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "lane_gate_override", "lane": t_ln})

    elif preset == "watchtower_dream":
        wt_def = _pick(("table", "offset"), {"table": 0, "offset": 0})
        nodes = [
            {"id": 1, "module": {"type": "bb_namagiri", **nama_def}},
            {"id": 2, "module": {"type": "bb_watchtower", **wt_def}},
            {"id": 3, "module": {"type": "bb_dream", **dream_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 9}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 2})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 2, "port": 3})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "node_in", "node_id": 3, "port": 0})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 3, "port": 1})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_byte_bus", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 3, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate and d_ln is not None:
            cab({"kind": "node_out", "node_id": 3, "port": 1}, {"kind": "lane_gate_override", "lane": d_ln})

    elif preset == "sigil_dream":
        sg_def = _pick(("path", "reverse"), {"path": 0, "reverse": False})
        nodes = [
            {"id": 1, "module": {"type": "bb_namagiri", **nama_def}},
            {"id": 2, "module": {"type": "bb_sigil", **sg_def}},
            {"id": 3, "module": {"type": "bb_dream", **dream_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 9}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 2})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 2, "port": 3})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "node_in", "node_id": 3, "port": 0})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 3, "port": 1})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 2, "port": 5}, {"kind": "lane_byte_bus", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 3, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate and d_ln is not None:
            cab({"kind": "node_out", "node_id": 3, "port": 1}, {"kind": "lane_gate_override", "lane": d_ln})

    elif preset == "yarrow_kamea":
        yr_def = _pick(("seed", "mode", "coins"), {"seed": 42, "mode": 0, "coins": False})
        km_def = _pick(("order", "scan", "morph", "gain", "columns", "offset"),
                       {"order": 4, "scan": 0.20, "morph": 0.25, "gain": 0.22, "columns": False, "offset": 0.0})
        audio_ln = t_ln
        nodes = [
            {"id": 1, "module": {"type": "bb_namagiri", **nama_def}},
            {"id": 2, "module": {"type": "bb_dream", **dream_def}},
            {"id": 3, "module": {"type": "bb_yarrow", **yr_def}},
            {"id": 4, "module": {"type": "bb_kamea", **km_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "node_out", "node_id": 1, "port": 8}, {"kind": "node_in", "node_id": 3, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 3, "port": 1})
        cab({"kind": "node_out", "node_id": 3, "port": 0}, {"kind": "node_in", "node_id": 4, "port": 0})
        cab({"kind": "node_out", "node_id": 3, "port": 1}, {"kind": "node_in", "node_id": 4, "port": 1})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "node_in", "node_id": 4, "port": 2})
        cab({"kind": "node_out", "node_id": 1, "port": 6}, {"kind": "node_in", "node_id": 4, "port": 3})
        cab({"kind": "node_out", "node_id": 4, "port": 0}, {"kind": "lane_audio_return", "lane": audio_ln})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        return_modes[str(audio_ln)] = str(p.get("return_mode", "sum"))

    elif preset == "lattice_bindubba":
        lt_def = _pick(("dir_h_down", "dir_v_down", "slew_a_s", "slew_b_s", "seed", "steps", "source"),
                       {"dir_h_down": False, "dir_v_down": False, "slew_a_s": 0.015, "slew_b_s": 0.08, "seed": 7, "source": 0})
        v_ln = int(source_lane) if source_lane is not None else 2
        nodes = [{"id": 1, "module": {"type": "bb_lattice", **lt_def}}]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "lane_gate", "lane": v_ln}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 5})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 1, "port": 3}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 1, "port": 4}, {"kind": "lane_byte_bus", "lane": t_ln})

    elif preset == "wheel_counter":
        c2_def = _pick(("n", "d", "seed", "source"), {"n": 5, "d": 16, "seed": 3, "source": 0})
        wh_def = _pick(("loop_length", "offset", "seed", "stride", "source"),
                       {"loop_length": 16, "offset": 0, "seed": 165, "stride": 1, "source": 0})
        nodes = [
            {"id": 1, "module": {"type": "bb_counter2", **c2_def}},
            {"id": 2, "module": {"type": "bb_wheel", **wh_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 2})
        cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 2, "port": 2})
        cab({"kind": "node_out", "node_id": 2, "port": 3}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_byte_bus", "lane": t_ln})
            if d_ln is not None:
                cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_byte_bus", "lane": d_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 2, "port": 4}, {"kind": "lane_gate_override", "lane": t_ln})

    elif preset == "seance_ghost":
        sn_def = _pick(("mix", "release_ms", "seed", "fft_size"), {"mix": 0.55, "release_ms": 60.0, "seed": 42, "fft_size": 2048})
        nodes = [
            {"id": 1, "module": {"type": "bb_namagiri", **nama_def}},
            {"id": 2, "module": {"type": "seance", **sn_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "lane_audio", "lane": t_ln}, {"kind": "node_in", "node_id": 2, "port": 0})
        if d_ln is not None and d_ln != t_ln:
            cab({"kind": "lane_audio", "lane": d_ln}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 9}, {"kind": "node_in", "node_id": 2, "port": 3})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_audio_return", "lane": t_ln})
        return_modes[str(t_ln)] = "replace"

    elif preset == "cathedral_space":
        c_params = _pick(("mix", "program", "feedback", "freeze"), {"mix": 0.35, "program": 0.0, "feedback": 0.15, "freeze": False})
        nodes = [{"id": 1, "module": {"type": "cathedral", "params": c_params}}]
        cab({"kind": "lane_audio", "lane": t_ln}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_audio_return", "lane": t_ln})
        return_modes[str(t_ln)] = "replace"

    elif preset == "shield_geomancy":
        sh_def = _pick(("root", "flaw"), {"root": 45, "flaw": 5})
        pt_ln = int(source_lane) if source_lane is not None else t_ln
        nodes = [
            {"id": 1, "module": {"type": "bb_shield", **sh_def}},
            {"id": 2, "module": {"type": "bb_dream", **dream_def}},
        ]
        cab({"kind": "lane_gate", "lane": pt_ln}, {"kind": "node_in", "node_id": 1, "port": 2})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 3})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 6})
        cab({"kind": "node_out", "node_id": 1, "port": 1}, {"kind": "lane_pitch_mod", "lane": t_ln})
        if mod_bus:
            cab({"kind": "node_out", "node_id": 1, "port": 3}, {"kind": "lane_byte_bus", "lane": t_ln})
        cab({"kind": "node_out", "node_id": 1, "port": 2}, {"kind": "node_in", "node_id": 2, "port": 0})
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 2, "port": 1})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_pitch_mod", "lane": d_ln})
        if mod_gate:
            cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_gate_override", "lane": t_ln})
            if d_ln is not None:
                cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_gate_override", "lane": d_ln})

    elif preset == "parametron_vote":
        pm_def = _pick(
            ("base_hz", "drive", "ring", "spread", "pairs", "vote", "memory", "rest_ms", "bite", "tilt", "width", "gain"),
            {"base_hz": 110.0, "drive": 0.58, "ring": 55.0, "spread": 1.0, "pairs": True,
             "vote": 0.35, "memory": 0.0, "rest_ms": 24.0, "bite": 0.22, "tilt": 0.32, "width": 0.35, "gain": 0.36},
        )
        nodes = [
            {"id": 1, "module": {"type": "bb_namagiri", **nama_def}},
            {"id": 2, "module": {"type": "parametron", "params": pm_def}},
        ]
        cab({"kind": "transport_clock"}, {"kind": "node_in", "node_id": 1, "port": 0})
        cab({"kind": "transport_reset"}, {"kind": "node_in", "node_id": 1, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "lane_pitch_mod", "lane": t_ln})
        cab({"kind": "node_out", "node_id": 1, "port": 0}, {"kind": "node_in", "node_id": 2, "port": 2})
        cab({"kind": "lane_gate", "lane": t_ln}, {"kind": "node_in", "node_id": 2, "port": 1})
        cab({"kind": "node_out", "node_id": 1, "port": 9}, {"kind": "node_in", "node_id": 2, "port": 5})
        cab({"kind": "node_out", "node_id": 2, "port": 0}, {"kind": "lane_audio_return", "lane": t_ln})
        if d_ln is not None:
            cab({"kind": "node_out", "node_id": 2, "port": 2}, {"kind": "lane_pitch_mod", "lane": d_ln})
            if mod_bus:
                cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_byte_bus", "lane": d_ln})
        elif mod_bus:
            cab({"kind": "node_out", "node_id": 2, "port": 1}, {"kind": "lane_byte_bus", "lane": t_ln})
        return_modes[str(t_ln)] = str(p.get("return_mode", "sum"))

    elif preset == "bessel_congas":
        if conga_lane is None:
            conga_lane = t_ln

    # Optional physical-modeled Hand Percussion (beater_impulse Drum Out -> bessel_membrane Center with dynamic lane_vel!)
    # PC 128 Upgrade B: warm hand thump (port 0 Drum Out), 3x lane_vel dynamic articulation (Vel/Idx, Strike R, Air/Glide),
    # grounded Center output (port 1), snare_wire=0.0, and real hand-drum tunings (78-128 Hz)!
    if conga_lane is not None:
        c_ln = int(conga_lane)
        next_id = max((n["id"] for n in nodes), default=0) + 1
        bi_id, bm_id = next_id, next_id + 1
        hand_style = str(p.get("hand_style", "conga")).strip().lower()
        _HAND_STYLES = {
            "tumba":  (92.0,  0.18, 0.42, 0.38, 0.08, 0.12, 0.06, 0.18, 0.52, 0.52, 0.26, 0.54, 0.20, 0.52, 0.44, -0.46, 0.10, 0.06, 0.34, 0.56),
            "djembe": (96.0,  0.20, 0.40, 0.36, 0.09, 0.12, 0.07, 0.19, 0.50, 0.56, 0.25, 0.52, 0.18, 0.56, 0.48, -0.42, 0.12, 0.07, 0.32, 0.52),
            "conga":  (112.0, 0.24, 0.34, 0.32, 0.10, 0.14, 0.08, 0.22, 0.44, 0.66, 0.22, 0.46, 0.16, 0.64, 0.54,  0.48, 0.14, 0.08, 0.28, 0.38),
            "quinto": (124.0, 0.26, 0.30, 0.30, 0.12, 0.14, 0.08, 0.24, 0.42, 0.68, 0.24, 0.42, 0.16, 0.66, 0.56,  0.48, 0.15, 0.09, 0.26, 0.34),
            "frame":  (86.0,  0.16, 0.46, 0.42, 0.07, 0.11, 0.05, 0.16, 0.55, 0.48, 0.24, 0.58, 0.22, 0.48, 0.42, -0.48, 0.11, 0.07, 0.36, 0.58),
        }
        hs = _HAND_STYLES.get(hand_style, _HAND_STYLES["conga"])
        base_hz = float(p.get("base_hz", hs[0]))
        if base_hz > 135.0:
            raise Bad(f"bessel_membrane base_hz={base_hz} Hz is too high (> 135 Hz)! Use real hand-drum tunings 78-128 Hz (tumba/djembe 82-98 Hz, conga/quinto 105-128 Hz).")
        if base_hz < 70.0:
            raise Bad(f"bessel_membrane base_hz={base_hz} Hz is too low (< 70 Hz); use 78-128 Hz.")
        bi_params = _pick(
            ("alg_index", "algebra", "body_character", "body_decay", "byte_mask", "click_mix", "click_window", "feedback", "mod_ratio", "pitch_sweep"),
            {"alg_index": hs[1], "algebra": "split_window_warp", "body_character": hs[2], "body_decay": hs[3],
             "byte_mask": 165, "click_mix": hs[4], "click_window": hs[5], "feedback": hs[6], "mod_ratio": hs[7], "pitch_sweep": hs[8]},
        )
        bm_params = _pick(
            ("air_cavity", "beater_hardness", "decay", "rim_asymmetry", "shell_depth", "shell_mix",
             "shell_reflect", "snare_wire", "strike_azimuth", "strike_radius", "sympathetic_gain", "tension_glide"),
            {"air_cavity": hs[9], "beater_hardness": hs[10], "decay": hs[11], "rim_asymmetry": hs[12],
             "shell_depth": hs[13], "shell_mix": hs[14], "shell_reflect": hs[15], "snare_wire": 0.0,
             "strike_azimuth": hs[16], "strike_radius": hs[17], "sympathetic_gain": hs[18], "tension_glide": hs[19]},
        )
        bm_params["snare_wire"] = 0.0  # ALWAYS 0.0 for warm woody hand drums without metallic wire fizz!
        nodes.append({"id": bi_id, "module": {"type": "beater_impulse", "base_hz": base_hz, "params": bi_params}})
        nodes.append({"id": bm_id, "module": {"type": "bessel_membrane", "base_hz": base_hz, "params": bm_params}})
        cab({"kind": "lane_gate", "lane": c_ln}, {"kind": "node_in", "node_id": bi_id, "port": 0})
        cab({"kind": "lane_pitch", "lane": c_ln}, {"kind": "node_in", "node_id": bi_id, "port": 1})
        cab({"kind": "lane_vel", "lane": c_ln}, {"kind": "node_in", "node_id": bi_id, "port": 2})
        cab({"kind": "node_out", "node_id": bi_id, "port": 0}, {"kind": "node_in", "node_id": bm_id, "port": 0})
        cab({"kind": "lane_gate", "lane": c_ln}, {"kind": "node_in", "node_id": bm_id, "port": 1})
        cab({"kind": "lane_pitch", "lane": c_ln}, {"kind": "node_in", "node_id": bm_id, "port": 2})
        cab({"kind": "lane_vel", "lane": c_ln}, {"kind": "node_in", "node_id": bm_id, "port": 3})
        cab({"kind": "lane_vel", "lane": c_ln}, {"kind": "node_in", "node_id": bm_id, "port": 4})
        cab({"kind": "node_out", "node_id": bm_id, "port": 1}, {"kind": "lane_audio_return", "lane": c_ln})
        return_modes[str(c_ln)] = "replace"

    out = {"nodes": nodes, "cables": cables}
    if return_modes:
        out["lane_return_modes"] = return_modes
    _patch(out, set())  # immediate catalog & port-kind verification!
    return out


def _patch(patch, coda):
    """The player's own Patch Studio graph, with the coda lanes' nodes added after it."""
    pc = patch_catalog()
    types = patch_types()
    patch = {} if patch is None else patch
    if not isinstance(patch, dict) or set(patch) - {"nodes", "cables", "lane_return_modes", "aux_gain"}:
        raise Bad('"patch" is {"nodes": [...], "cables": [...], "lane_return_modes": {...}, "aux_gain": 0.8}: see manual("patch")')
    nodes, ids = [], set()
    for k, n in enumerate(patch.get("nodes") or []):
        if not isinstance(n, dict) or set(n) - {"id", "module", "bypassed", "run_mode"} or not isinstance(n.get("module"), dict):
            raise Bad(f'patch node {k} is {{"id": 1, "module": {{"type": ..., ...}}}} (optional "bypassed", "run_mode")')
        nid = n.get("id")
        if not isinstance(nid, int) or isinstance(nid, bool) or not 1 <= nid <= 999 or nid in ids:
            raise Bad(f"patch node {k}: id is a whole number 1-999, different for each node")
        if n["module"].get("type") not in types:
            raise Bad(f"patch node {nid}: no module type {n['module'].get('type')!r}; see manual(\"patch\")")
        if n.get("run_mode", "composition") not in ("composition", "free"):
            raise Bad(f"patch node {nid}: run_mode is composition or free")
        ids.add(nid)
        module = json.loads(json.dumps(types[n["module"]["type"]]["module"]))   # settings left out keep the palette's
        _merge(module, n["module"])
        nodes.append({"id": nid, "pos": [100.0 + 230.0 * (k % 4), 100.0 + 190.0 * (k // 4)],
                      "bypassed": bool(n.get("bypassed", False)), "run_mode": n.get("run_mode", "composition"),
                      "module": module})
    cables = patch.get("cables") or []
    if not isinstance(cables, list) or not all(isinstance(c, dict) and set(c) == {"source", "dest"} for c in cables):
        raise Bad('patch cables are [{"source": {"kind": ...}, "dest": {"kind": ...}}, ...]: see manual("patch")')
    fixed_src = {x["source"]["kind"]: x["kind"] for x in pc["sources"] if x["source"]["kind"] != "node_out"}
    fixed_dst = {x["dest"]["kind"]: x["kind"] for x in pc["dests"] if x["dest"]["kind"] != "node_in"}
    by_id = {n["id"]: types[n["module"]["type"]] for n in nodes}

    def end_kind(e, side, k):
        what = "source" if side == "outputs" else "dest"
        if not isinstance(e, dict) or "kind" not in e:
            raise Bad(f"cable {k}: its {what} is an object with a \"kind\"")
        kind, fixed = e["kind"], fixed_src if side == "outputs" else fixed_dst
        if kind in ("node_out", "node_in"):
            m = by_id.get(e.get("node_id"))
            ports = m[side] if m else []
            port = e.get("port")
            if m is None or not isinstance(port, int) or not 0 <= port < len(ports):
                raise Bad(f"cable {k}: {what} {json.dumps(e)}: " + (f"node {e.get('node_id')} has {side[:-1]} ports 0-{len(ports) - 1}" if m else f"there is no node {e.get('node_id')!r}"))
            return ports[port]["kind"], f"node {e['node_id']} port {port} {ports[port]['name']}"
        if kind not in fixed:
            raise Bad(f"cable {k}: no {what} kind {kind!r}; the kinds are {sorted(fixed) + [('node_out' if side == 'outputs' else 'node_in')]}")
        if "lane" in kind or kind.startswith("lane_"):
            if not isinstance(e.get("lane"), int) or not 0 <= e["lane"] < LANES:
                raise Bad(f"cable {k}: {what} {kind} needs \"lane\": 0-7")
        return fixed[kind], kind + (f" {e['lane']}" if "lane" in e else "")

    for k, c in enumerate(cables):
        (ka, na), (kb, nb) = end_kind(c["source"], "outputs", k), end_kind(c["dest"], "inputs", k)
        if ka != kb:
            raise Bad(f"cable {k}: {na} ({ka}) into {nb} ({kb}): a cable joins ports of the same kind")
    modes = ["auto"] * LANES
    given = patch.get("lane_return_modes") or {}
    if isinstance(given, list):
        given = dict(enumerate(given))
    if not isinstance(given, dict):
        raise Bad('lane_return_modes is {"lane index": "auto" | "sum" | "replace"}')
    for k, v in given.items():
        i = int(k) if str(k).isdigit() else -1
        if not 0 <= i < LANES or v not in pc["lane_return_modes"]:
            raise Bad(f'lane_return_modes: lane {k!r} -> {v!r}; lanes are 0-7 and modes {pc["lane_return_modes"]}')
        if i in coda and v != "replace":
            raise Bad(f"lane {i} is a coda lane: its return is always replace")
        modes[i] = v
    graph = {"version": 1, "enabled": True, "aux_gain": _num(patch.get("aux_gain", 0.8), 0, 2, "aux_gain"),
             "lane_return_modes": modes, "layout": "off", "nodes": nodes, "cables": list(cables)}
    if coda:
        base = max(ids, default=0)
        cg = _coda_patch(coda)
        remap = {n["id"]: n["id"] + base for n in cg["nodes"]}
        for n in cg["nodes"]:
            graph["nodes"].append({**n, "id": remap[n["id"]], "pos": [n["pos"][0], n["pos"][1] + 800.0]})
        for c in cg["cables"]:
            c = json.loads(json.dumps(c))
            for end in ("source", "dest"):
                if "node_id" in c[end]:
                    c[end]["node_id"] = remap[c[end]["node_id"]]
            graph["cables"].append(c)
        for i, m in enumerate(cg["lane_return_modes"]):
            if m == "replace":
                graph["lane_return_modes"][i] = "replace"
    if len(graph["nodes"]) > pc["max_nodes"]:
        raise Bad(f"a patch holds at most {pc['max_nodes']} nodes, and each coda lane uses 2; this one has {len(graph['nodes'])}")
    if len(graph["cables"]) > pc["max_cables"]:
        raise Bad(f"a patch holds at most {pc['max_cables']} cables, and each coda lane uses 5-6; this one has {len(graph['cables'])}")
    graph["next_node_id"] = max((n["id"] for n in graph["nodes"]), default=0) + 1
    return graph


def _merge(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            _merge(a[k], v)
        else:
            a[k] = v

# ---- Mix buses (Leviathan docs/MIX_BUSES.md): four groups, two shared returns and a convolution room ----
GROUP_NAMES, RETURN_NAMES = ("A", "B", "C", "D"), ("delay", "echo")
SPACES = {"small": (540, 9), "cavern": (950, 22), "tube": (1400, 28), "void": (2950, 54)}   # the editor's rooms
_T60 = 3000 * math.log(10) / math.pi
RINGS = {
    "steel": {"hz": [349., 522., 697., 986., 1045., 1399., 2091., 2787.],
              "decay_ms": [_T60 * (110 + 24 * i) / h for i, h in
                           enumerate([349., 522., 697., 986., 1045., 1399., 2091., 2787.])],
              "level": [1.1, 1.1, 1.25, 1.4, 1.3, 1.3, 1.5, 1.6], "drive": 5., "ceiling": 0.09, "amount": 1.},
    "brass": {"hz": [174.6, 349.2, 523.8, 698.4, 873., 1047.6, 1222.2, 1396.8],
              "decay_ms": [360., 310., 240., 200., 180., 160., 130., 110.],
              "level": [1., 0.86, 0.62, 0.5, 0.4, 0.32, 0.25, 0.18], "drive": 3., "ceiling": 0.13, "amount": 0.65},
    "glass": {"hz": [261.63, 393., 741., 1127., 1732., 2681., 4060., 6260.],
              "decay_ms": [2800., 3400., 2600., 2050., 1880., 1420., 970., 860.],
              "level": [0.6, 0.85, 1., 1.2, 1., 0.8, 0.7, 0.5], "drive": 9., "ceiling": 0.18, "amount": 0.8}}
DUCK = {"hold": 0.105, "recovery": 0.53, "lead": 0.09, "bend": 0.47 / 0.92}            # the Exchange shape
_IR_CACHE = {}


def _lowbias32(x):
    x ^= x >> 16; x = (x * 0x7feb352d) & 0xFFFFFFFF
    x ^= x >> 15; x = (x * 0x846ca68b) & 0xFFFFFFFF
    return x ^ (x >> 16)


def _space(name):
    """The editor's generated room (convolution.rs room()), as the project's embedded PCM16 impulse."""
    if name not in _IR_CACHE:
        ms, pre = SPACES[name]
        seed, total, out = ms ^ 191, ms * 48, bytearray(ms * 48 * 4)
        for n in range(total - pre * 48):
            gain = math.exp(-6.3 * n / total)
            for ch in range(2):
                seed = _lowbias32((seed + 0x9E3779B9) & 0xFFFFFFFF)
                s = seed & 0xFFFF
                s = s - 0x10000 if s >= 0x8000 else s
                v = gain * s
                v = int(math.floor(v + 0.5)) if v >= 0 else -int(math.floor(-v + 0.5))
                struct.pack_into("<h", out, ((n + pre * 48) * 2 + ch) * 2, max(-32768, min(32767, v)))
        _IR_CACHE[name] = {"rate": 48000, "frame_count": total, "pcm_s16le": base64.b64encode(bytes(out)).decode()}
    return _IR_CACHE[name]


def _strip(cfg, where, group):
    """One bus strip from the player's settings: level, balance, insert_mix, duck, ring."""
    if not isinstance(cfg, dict):
        raise Bad(f'mix {where} is an object, e.g. {{"level": 1, "duck": {{"depth": 0.6}}}}')
    allowed = {"level", "balance", "insert_mix", "duck", "ring"} | ({"delay_send", "fx_send", "room_send"} if group else set())
    if group is False and where == "room":
        allowed |= {"space"}
    bad = set(cfg) - allowed
    if bad:
        raise Bad(f"mix {where}: unknown fields {sorted(bad)}; it takes {sorted(allowed)}")
    st = {"level": _num(cfg.get("level", 1.0), 0, 2, f"mix {where} level"),
          "balance": _num(cfg.get("balance", 0.0), -1, 1, f"mix {where} balance")}
    if "insert_mix" in cfg:
        st["insert_mix"] = _num(cfg["insert_mix"], 0, 1, f"mix {where} insert_mix")
    if cfg.get("duck") is not None:
        d = cfg["duck"]
        if not isinstance(d, dict) or set(d) - {"depth", "cycle", "offset"}:
            raise Bad(f'mix {where} duck is {{"depth": 0-1, "cycle": beats (0.25-8), "offset": 0-1}}')
        ticks = round(_num(d.get("cycle", 1), 0.25, 8, f"mix {where} duck cycle") * 12)
        st["shape"] = {"depth": _num(d.get("depth", 0.6), 0, 1, f"mix {where} duck depth"), "ticks": ticks,
                       "offset": _num(d.get("offset", 0), 0, 1, f"mix {where} duck offset"), **DUCK}
    if cfg.get("ring") is not None:
        r = cfg["ring"]
        if not isinstance(r, dict) or set(r) - {"preset", "amount", "transpose"} or r.get("preset", "steel") not in RINGS:
            raise Bad(f'mix {where} ring is {{"preset": one of {list(RINGS)}, "amount": 0-2, "transpose": semitones}}')
        bank = json.loads(json.dumps(RINGS[r.get("preset", "steel")]))
        k = 2 ** (_num(r.get("transpose", 0), -24, 24, f"mix {where} ring transpose") / 12)
        bank["hz"] = [min(20000., max(20., h * k)) for h in bank["hz"]]
        if "amount" in r:
            bank["amount"] = _num(r["amount"], 0, 2, f"mix {where} ring amount")
        st["resonators"] = bank
    return st


def _wooden_room_ir():
    """Policy 113: dark stereo wooden-room/plate convolution impulse (250 Hz - 3.8 kHz, ~880 ms @ 48 kHz)."""
    if "wooden_room" not in _IR_CACHE:
        sr = 48000
        total = int(0.88 * sr)
        pre = int(0.014 * sr)
        seed = 0x574F4F44
        # 1st-order HPF @ 250 Hz + 2nd-order cascaded LPF @ 3500 Hz per channel
        hp_a = math.exp(-2.0 * math.pi * 250.0 / sr)
        lp_a = 1.0 - math.exp(-2.0 * math.pi * 3500.0 / sr)
        raw = [[0.0] * total, [0.0] * total]
        # Deterministic early wooden room taps (decorrelated L/R, 15..52 ms)
        early_l = [(0.016, 0.55), (0.023, -0.44), (0.031, 0.36), (0.041, -0.28), (0.049, 0.22)]
        early_r = [(0.018, -0.52), (0.026, 0.42), (0.035, -0.34), (0.044, 0.26), (0.053, -0.20)]
        for ch, taps in ((0, early_l), (1, early_r)):
            for t_s, amp in taps:
                idx = int(t_s * sr)
                if 0 <= idx < total:
                    raw[ch][idx] += amp
        for n in range(pre, total):
            t = (n - pre) / float(total - pre)
            env = math.exp(-6.5 * t) * (1.0 - math.exp(-45.0 * t))
            seed = _lowbias32((seed + 0x9E3779B9) & 0xFFFFFFFF)
            u_m = ((seed & 0xFFFF) / 32768.0) - 1.0
            seed = _lowbias32((seed + 0x9E3779B9) & 0xFFFFFFFF)
            u_s = ((seed & 0xFFFF) / 32768.0) - 1.0
            # Natural wooden-room stereo correlation (~68% mid / 32% decorrelated side) -> mono-safe club depth!
            raw[0][n] += env * (0.68 * u_m + 0.32 * u_s) * 0.42
            raw[1][n] += env * (0.68 * u_m - 0.32 * u_s) * 0.42
        peak = 1e-6
        filt = [[0.0] * total, [0.0] * total]
        for ch in range(2):
            hp_y = hp_x = lp1 = lp2 = 0.0
            for n in range(total):
                x = raw[ch][n]
                hp_y = hp_a * (hp_y + x - hp_x)
                hp_x = x
                lp1 += lp_a * (hp_y - lp1)
                lp2 += lp_a * (lp1 - lp2)
                filt[ch][n] = lp2
                if abs(lp2) > peak:
                    peak = abs(lp2)
        out = bytearray(total * 4)
        scale = 28000.0 / peak
        for n in range(total):
            for ch in range(2):
                v = int(round(filt[ch][n] * scale))
                struct.pack_into("<h", out, (n * 2 + ch) * 2, max(-32768, min(32767, v)))
        _IR_CACHE["wooden_room"] = {"rate": sr, "frame_count": total, "pcm_s16le": base64.b64encode(bytes(out)).decode()}
    return _IR_CACHE["wooden_room"]


def _split_melodic_groups(roles, names):
    """Split melodic/mid lanes (non-HORROR_KITS) into Group B (chords/keys) and Group C (diffused leads)."""
    mids = [i for i, r in enumerate(roles) if r in ("mid", "lead", "pad", "riff") and i < len(names) and names[i] not in HORROR_KITS]
    if not mids:
        return [], []
    if len(mids) == 1:
        return [], mids
    explicit_leads = [i for i in mids if roles[i] in ("lead", "riff")]
    explicit_pads = [i for i in mids if roles[i] == "pad"]
    if explicit_leads and len(explicit_leads) < len(mids):
        group_c = explicit_leads
        group_b = [i for i in mids if i not in group_c]
    elif explicit_pads and len(explicit_pads) < len(mids):
        group_b = explicit_pads
        group_c = [i for i in mids if i not in group_b]
    else:
        group_b = [mids[0]]
        group_c = mids[1:]
    return group_b, group_c


def _attach_inline_wet_diffusion(project, roles, names, coda):
    """Policy 113 Rule 1: route every melodic/lead synth lane in 'replace' mode through an inline
    wet-diffusion chain (mn3209_chorus -> delay -> cathedral) before it hits its mixer channel."""
    group_b, group_c = _split_melodic_groups(roles, names)
    targets = [i for i in (group_b + group_c) if i not in coda]
    if not targets:
        return
    ps = project["instruments"].get("patch_studio")
    if ps is None:
        ps = {"version": 1, "enabled": True, "aux_gain": 0.8, "lane_return_modes": ["auto"] * LANES,
              "layout": "off", "next_node_id": 1, "nodes": [], "cables": []}
        project["instruments"]["patch_studio"] = ps
    nodes = ps.setdefault("nodes", [])
    cables = ps.setdefault("cables", [])
    modes = ps.setdefault("lane_return_modes", ["auto"] * LANES)
    # Skip any lane that already has an inline audio return cable in replace mode
    already_replaced = {
        c["dest"]["lane"] for c in cables
        if isinstance(c.get("dest"), dict) and c["dest"].get("kind") == "lane_audio_return"
        and modes[c["dest"]["lane"]] == "replace"
    }
    todo = [i for i in targets if i not in already_replaced]
    if not todo:
        return
    # Process Group C leads first so leads ALWAYS get the full 3-node chorus->delay->cathedral chain!
    ordered = [i for i in group_c if i in todo] + [i for i in group_b if i in todo]
    nid = max((n["id"] for n in nodes), default=0) + 1
    rem_nodes = 16 - len(nodes)
    rem_cables = 48 - len(cables)
    cathedral_left = 0 if any(n.get("module", {}).get("type") == "cathedral" for n in nodes) else 1

    for idx_pos, lane in enumerate(ordered):
        is_lead = lane in group_c
        left_after = len(ordered) - idx_pos - 1
        use_cath = (cathedral_left > 0) and (rem_nodes - 3 >= left_after * 2) and (rem_cables - 4 >= left_after * 3)
        can_two = (rem_nodes >= 2) and (rem_cables >= 3)
        if not can_two:
            break
        y_pos = 720.0 + 180.0 * idx_pos
        ch_id = nid; nid += 1
        chorus_node = {
            "id": ch_id, "pos": [180.0, y_pos], "bypassed": False, "run_mode": "composition",
            "module": {"type": "mn3209_chorus", "params": {
                "bbd_cutoff_hz": 3000.0 if is_lead else 3300.0,
                "depth": 0.54 if is_lead else 0.48,
                "drive": 0.14,
                "mix": 0.56 if is_lead else 0.52,
                "mode": "cz_quadrature",
                "noise_level": 0.0,
                "rate_hz": 0.48 if is_lead else 0.36,
                "stereo_width": 1.0,
            }}
        }
        dl_id = nid; nid += 1
        delay_node = {
            "id": dl_id, "pos": [400.0, y_pos], "bypassed": False, "run_mode": "composition",
            "module": {"type": "delay", "params": {
                "beats": 0.75 if is_lead else 0.5,
                "feedback": 0.44 if is_lead else 0.40,
                "low_cut_hz": 250.0,
                "mix": 0.52 if is_lead else 0.48,
                "ms": 250.0,
                "ping_pong": True,
                "time_mode": "beats",
                "tone": 0.34 if is_lead else 0.36,
            }}
        }
        if use_cath:
            cat_id = nid; nid += 1
            cat_node = {
                "id": cat_id, "pos": [620.0, y_pos], "bypassed": False, "run_mode": "composition",
                "module": {"type": "cathedral", "params": {
                    "feedback": 0.0, "freeze": False,
                    "macros": [0.50, 0.86, 0.0],
                    "mix": 0.68,
                    "program": 1.0,
                    "settings": {
                        "beats": 0.5, "chord": [0.0, 7.0, 12.0, 15.0],
                        "damping": 0.66,
                        "intervals": [12.0, 7.0], "modulation": 0.25,
                        "predelay_ms": 18.0, "rate_hz": 0.23, "root_hz": 110.0,
                        "strings": 0.0, "sync": False, "voicing": 0.0,
                    },
                }}
            }
            nodes.extend([chorus_node, delay_node, cat_node])
            cables.extend([
                {"source": {"kind": "lane_audio", "lane": lane}, "dest": {"kind": "node_in", "node_id": ch_id, "port": 0}},
                {"source": {"kind": "node_out", "node_id": ch_id, "port": 0}, "dest": {"kind": "node_in", "node_id": dl_id, "port": 0}},
                {"source": {"kind": "node_out", "node_id": dl_id, "port": 0}, "dest": {"kind": "node_in", "node_id": cat_id, "port": 0}},
                {"source": {"kind": "node_out", "node_id": cat_id, "port": 0}, "dest": {"kind": "lane_audio_return", "lane": lane}},
            ])
            rem_nodes -= 3; rem_cables -= 4; cathedral_left -= 1
        else:
            nodes.extend([chorus_node, delay_node])
            cables.extend([
                {"source": {"kind": "lane_audio", "lane": lane}, "dest": {"kind": "node_in", "node_id": ch_id, "port": 0}},
                {"source": {"kind": "node_out", "node_id": ch_id, "port": 0}, "dest": {"kind": "node_in", "node_id": dl_id, "port": 0}},
                {"source": {"kind": "node_out", "node_id": dl_id, "port": 0}, "dest": {"kind": "lane_audio_return", "lane": lane}},
            ])
            rem_nodes -= 2; rem_cables -= 3
        modes[lane] = "replace"
    ps["next_node_id"] = max((n["id"] for n in nodes), default=0) + 1
    ps["enabled"] = True


def _default_mix_buses(roles, names, kick_i, bass_i):
    """Policy 113 Rule 3: real parallel return staging + clean bus hierarchy.
    Direct (0) = Kick; Group A (1) = Bass (dry); Group B (2) = Chords/Keys; Group C (3) = Diffused Lead; Group D (4) = Perc."""
    group_b, group_c = _split_melodic_groups(roles, names)
    routes = [0] * LANES
    for i in range(len(names)):
        if i == kick_i:
            routes[i] = 0
        elif i == bass_i:
            routes[i] = 1
        elif i in group_b:
            routes[i] = 2
        elif i in group_c:
            routes[i] = 3
        elif names[i] in HORROR_KITS and roles[i] in ("pad", "riff"):
            routes[i] = 2
        else:
            routes[i] = 4
    # Group strip EQ for Group C (diffused leads) & Group B (chords/keys — PC 116 warm <= 2.6 kHz LPF!)
    eq_c = _eq_band(220.0, 3200.0, steep_lpf=True, steep_hpf=True, mid_dip=(2450.0, -3.5, 0.90))
    eq_b = _eq_band(180.0, 2600.0, steep_lpf=True, steep_hpf=True, mid_dip=(2200.0, -3.0, 0.85))
    eq_ret = _eq_band(240.0, 4200.0, steep_lpf=True, steep_hpf=True)
    # Warm broadband return lift on Echo/BEND strip so parallel fx_return sits cleanly at -38..-43 dBFS even on quiet synths (esq1/fm4/ens/k26)
    eq_fx = _eq_band(240.0, 4200.0, steep_lpf=True, steep_hpf=True,
                     low_boost=(360.0, 8.0, 0.65), mid_dip=(1000.0, 8.5, 0.65), pres_boost=(2200.0, 6.0, 0.75))
    eq_a = _eq_band(36.0, 480.0, steep_lpf=True, steep_hpf=True, low_boost=(95.0, 2.0, 0.75))
    # Strips: [Group A Bass, Group B Chords, Group C Lead, Group D Perc, Delay Return, Echo/BEND Return]
    strips = [
        {"level": 1.35, "balance": 0.0, "eq": eq_a},                        # Group A: Bass (clean post-tap balance for sparse minimal sub)
        {"level": 1.25, "balance": 0.0, "eq": eq_b},                        # Group B: Chords/Keys (PC 116: warmly tucked K-B >= 10 dB)
        {"level": 1.15, "balance": 0.0, "eq": eq_c},                        # Group C: Diffused Lead (18-26 dB below kick, >=4.5 dB below Group B)
        {"level": 1.00, "balance": 0.0},                                    # Group D: Percussion (foreground with kick/bass)
        {"level": 1.94, "balance": 0.0, "eq": eq_ret},                      # Delay Return
        {"level": 2.00, "balance": 0.0, "eq": eq_fx},                       # Echo / BEND Return
    ]
    # Post-fader sends: [delay_send, fx_send] per Group A..D
    sends = [
        [0.00, 0.00],  # Group A Bass: zero mud!
        [0.88, 1.00],  # Group B Chords/Keys: lush parallel dub/space
        [0.94, 1.00],  # Group C Diffused Lead: rich dub/space bloom
        [0.36, 0.82],  # Group D Perc: organic wooden-room & dub space
    ]
    ir_sends = [0.00, 0.50, 0.65, 0.18]
    ir_return = {"level": 1.18, "balance": 0.0, "eq": eq_ret}
    buses = {
        "enabled": True,
        "routes": routes,
        "sends": sends,
        "strips": strips,
        "ir_sends": ir_sends,
        "ir_return": ir_return,
    }
    return buses, _wooden_room_ir()


def _mix(mix, n_lanes):
    """etude "mix" -> (project mix_buses, impulse or None)."""
    if not isinstance(mix, dict):
        raise Bad('"mix" is an object: see manual("mix")')
    bad = set(mix) - {"routes", "room", *GROUP_NAMES, *RETURN_NAMES}
    if bad:
        raise Bad(f'mix: unknown fields {sorted(bad)}; it takes routes, A, B, C, D, delay, echo, room')
    routes = [0] * 8
    for k, g in (mix.get("routes") or {}).items():
        if not (str(k).isdigit() and int(k) < n_lanes) or g not in GROUP_NAMES:
            raise Bad(f'mix routes are {{"lane index": "A"|"B"|"C"|"D"}}, got {k!r}: {g!r}')
        routes[int(k)] = GROUP_NAMES.index(g) + 1
    sends, ir_sends, strips = [[0.0, 0.0] for _ in GROUP_NAMES], [0.0] * 4, []
    for i, g in enumerate(GROUP_NAMES):
        cfg = mix.get(g) or {}
        strips.append(_strip(cfg, g, True))
        sends[i] = [_num(cfg.get("delay_send", 0), 0, 1, f"mix {g} delay_send"),
                    _num(cfg.get("fx_send", 0), 0, 1, f"mix {g} fx_send")]
        ir_sends[i] = _num(cfg.get("room_send", 0), 0, 1, f"mix {g} room_send")
    for r in RETURN_NAMES:
        strips.append(_strip(mix.get(r) or {}, r, False))
    room = mix.get("room") or {}
    ir_return = _strip(room, "room", False)
    space = room.get("space", "tube" if any(ir_sends) else None)
    if space is not None and space not in SPACES:
        raise Bad(f"mix room space is one of {list(SPACES)}")
    if any(ir_sends) and space is None:
        raise Bad("a room_send needs a room")
    if not any(routes):
        raise Bad('mix: route at least one lane to a group, e.g. "routes": {"0": "A"}; a direct lane skips the buses')
    buses = {"enabled": True, "routes": routes, "sends": sends, "strips": strips, "ir_sends": ir_sends,
             "ir_return": ir_return}
    return buses, (_space(space) if space else None)


def _eq_off():
    return {"enabled": False, "bands": [
        {"enabled": False, "hz": 80.0, "gain_db": 0.0, "q": 0.707, "steep": False},
        {"enabled": False, "hz": 200.0, "gain_db": 0.0, "q": 1.0, "steep": False},
        {"enabled": False, "hz": 600.0, "gain_db": 0.0, "q": 1.0, "steep": False},
        {"enabled": False, "hz": 2000.0, "gain_db": 0.0, "q": 1.0, "steep": False},
        {"enabled": False, "hz": 6000.0, "gain_db": 0.0, "q": 1.0, "steep": False},
        {"enabled": False, "hz": 14000.0, "gain_db": 0.0, "q": 0.707, "steep": False},
    ]}


def _eq_band(hpf_hz=None, lpf_hz=None, steep_lpf=False, steep_hpf=False, low_boost=None, mid_dip=None, pres_boost=None, hi_boost=None):
    e = _eq_off()
    e["enabled"] = True
    if hpf_hz is not None:
        e["bands"][0] = {"enabled": True, "hz": hpf_hz, "gain_db": 0.0, "q": 0.707, "steep": steep_hpf}
    if low_boost is not None:
        hz, gdb, q = low_boost
        e["bands"][1] = {"enabled": True, "hz": hz, "gain_db": gdb, "q": q, "steep": False}
    if mid_dip is not None:
        hz, gdb, q = mid_dip
        e["bands"][2] = {"enabled": True, "hz": hz, "gain_db": gdb, "q": q, "steep": False}
    if pres_boost is not None:
        hz, gdb, q = pres_boost
        e["bands"][3] = {"enabled": True, "hz": hz, "gain_db": gdb, "q": q, "steep": False}
    if hi_boost is not None:
        hz, gdb, q = hi_boost
        e["bands"][4] = {"enabled": True, "hz": hz, "gain_db": gdb, "q": q, "steep": False}
    if lpf_hz is not None:
        e["bands"][5] = {"enabled": True, "hz": lpf_hz, "gain_db": 0.0, "q": 0.707, "steep": steep_lpf}
    return e


def _default_mastering(is_soundtrack=False):
    """Calibrated Round 3 + PC 084/093 14 kHz mastering chain: clipper OFF, bass_mono ON (120 Hz), 136% mid/high width,
    14 kHz steep LPF with +1.5 dB @ 9.5 kHz air sheen, smooth crest-rounding bus glue, -0.7 dBTP limiter.
    In Horror Soundtrack mode (wide cinematic 5.2..10.5 LU LRA with corridor breakdowns), raises pre-limiter trim/bus
    headroom (+9.0 dB trim, -23 dBFS / 4.5:1 / +1.5 dB makeup, -16.2 LUFS target) so wide-LRA horror cues never hit
    Leviathan's +12 dB normalizer cap or flat-top the limiter!"""
    if is_soundtrack:
        return {
            "trim": {"enabled": True, "gain_db": 9.0},
            "eq": {
                "enabled": True,
                "high_pass":  {"enabled": True,  "hz": 35.0,    "gain_db": 0.0,  "q": 0.707, "steep": True},
                "low_shelf":  {"enabled": True,  "hz": 68.0,    "gain_db": 0.8,  "q": 0.70,  "steep": False},
                "peak_1":     {"enabled": True,  "hz": 360.0,   "gain_db": -1.6, "q": 0.70,  "steep": False},
                "peak_2":     {"enabled": True,  "hz": 1400.0,  "gain_db": 0.0,  "q": 0.75,  "steep": False},
                "peak_3":     {"enabled": True,  "hz": 3600.0,  "gain_db": -0.8, "q": 0.85,  "steep": False},
                "peak_4":     {"enabled": True,  "hz": 6500.0,  "gain_db": -1.8, "q": 1.10,  "steep": False},
                "high_shelf": {"enabled": True,  "hz": 9500.0,  "gain_db": 0.0,  "q": 0.70,  "steep": False},
                "low_pass":   {"enabled": True,  "hz": 14000.0, "gain_db": 0.0,  "q": 0.707, "steep": True},
            },
            "compressor": {"enabled": True, "threshold_dbfs": -23.0, "ratio": 4.5, "knee_db": 6.0, "attack_ms": 1.5, "release_ms": 60.0, "sidechain_hpf_hz": 100.0, "makeup_db": 1.5, "mix": 0.72},
            "saturation": {"enabled": True, "drive_db": 2.6, "bias": 0.02, "mix": 0.28},
            "clipper":    {"enabled": False, "threshold_dbfs": -0.3, "softness": 0.65},
            "stereo":     {"enabled": True, "width_pct": 136.0, "bass_mono": True, "crossover_hz": 120.0},
            "limiter":    {"enabled": True, "ceiling_dbtp": -0.7, "release_ms": 140.0},
            "output":     {"enabled": True, "target_lufs": -16.2},
        }
    return {
        "trim": {"enabled": True, "gain_db": 8.0},
        "eq": {
            "enabled": True,
            "high_pass":  {"enabled": True,  "hz": 35.0,    "gain_db": 0.0,  "q": 0.707, "steep": True},
            "low_shelf":  {"enabled": True,  "hz": 68.0,    "gain_db": 0.8,  "q": 0.70,  "steep": False},
            "peak_1":     {"enabled": True,  "hz": 360.0,   "gain_db": -1.6, "q": 0.70,  "steep": False},
            "peak_2":     {"enabled": True,  "hz": 1400.0,  "gain_db": 0.0,  "q": 0.75,  "steep": False},
            "peak_3":     {"enabled": True,  "hz": 3600.0,  "gain_db": -0.8, "q": 0.85,  "steep": False},
            "peak_4":     {"enabled": True,  "hz": 6500.0,  "gain_db": -1.8, "q": 1.10,  "steep": False},
            "high_shelf": {"enabled": True,  "hz": 9500.0,  "gain_db": 0.0,  "q": 0.70,  "steep": False},
            "low_pass":   {"enabled": True,  "hz": 14000.0, "gain_db": 0.0,  "q": 0.707, "steep": True},
        },
        "compressor": {"enabled": True, "threshold_dbfs": -24.0, "ratio": 4.5, "knee_db": 8.0, "attack_ms": 0.8, "release_ms": 65.0, "sidechain_hpf_hz": 45.0, "makeup_db": 1.5, "mix": 0.88},
        "saturation": {"enabled": True, "drive_db": 2.4, "bias": 0.02, "mix": 0.25},
        "clipper":    {"enabled": False, "threshold_dbfs": -0.3, "softness": 0.65},
        "stereo":     {"enabled": True, "width_pct": 136.0, "bass_mono": True, "crossover_hz": 120.0},
        "limiter":    {"enabled": True, "ceiling_dbtp": -2.0, "release_ms": 140.0},
        "output":     {"enabled": True, "target_lufs": -15.8},
    }


def _infer_roles(lanes_spec):
    """Identify kick, bass, snare, hats, toms, and mid/lead lane indices from explicit 'role' or machine slug."""
    roles = []
    for i, ln in enumerate(lanes_spec):
        if not isinstance(ln, dict):
            roles.append("other")
            continue
        r = str(ln.get("role") or "").strip().lower()
        m = ln.get("machine", "")
        if r in ("kick", "bass", "snare", "hats", "toms", "mid", "lead", "pad", "riff"):
            roles.append(r)
        elif r in ("perc", "conga", "bongo", "djembe", "tumba", "udu", "hand", "talking_drum"):
            roles.append("hats" if m == "air" else "toms")
        elif r in ("shaker", "cabasa", "shekere", "maraca"):
            roles.append("hats")
        elif m in KICK_MACHINES:
            roles.append("kick")
        elif m in ("horror_drums", "thing_drums"):
            roles.append("snare")
        elif m in ("horror_drones", "horror_pulses", "horror_stings", "thing_drones", "thing_pulses", "thing_stings"):
            roles.append("pad" if m in ("horror_drones", "thing_drones") else "riff")
        elif m in ("studio_snare", "anadrum", "fmperc"):
            roles.append("snare")
        elif m == "studio_toms":
            roles.append("toms")
        elif m in HAT_MACHINES:
            roles.append("hats")
        elif m in BASS_MACHINES and "bass" not in roles:
            roles.append("bass")
        else:
            roles.append("mid")
    kick_i = next((i for i, r in enumerate(roles) if r == "kick"), None)
    bass_i = next((i for i, r in enumerate(roles) if r == "bass"), None)
    snare_i = next((i for i, r in enumerate(roles) if r == "snare"), None)
    hats_i = next((i for i, r in enumerate(roles) if r == "hats"), None)
    mid_is = [i for i, r in enumerate(roles) if r in ("mid", "lead", "pad", "riff")]
    return roles, kick_i, bass_i, snare_i, hats_i, mid_is


def _role_dsp(role, kick_i, lead_i, idx, is_studio=False, slug=None):
    """Calibrated Round 3 (077) + Horror Soundtrack (095) lane_dynamics, mixer_eq, and mixer_drive per musical role."""
    if slug in HORROR_KITS:
        # Horror RAVE pack WAVs are full-scale normalized (-2.2 dBFS peak, -12..-23 dBFS RMS):
        # ZERO makeup boost + gentle attenuation + kick sidechain + comfort LPFs so kick owns the peak ceiling!
        if slug in ("horror_drones", "thing_drones"):
            ld = {"high_pass": {"enabled": True, "frequency_hz": 120, "slope_db_per_octave": 24},
                  "compressor": {"enabled": True, "threshold_dbfs": -34.0, "ratio": 8.0, "knee_db": 4, "attack_ms": 2.0, "release_ms": 110, "sidechain_hpf_hz": 80, "makeup_db": 0.0, "mix": 0.96},
                  "width": {"enabled": True, "width_pct": 145, "bass_mono": True, "crossover_hz": 180}}
            if kick_i is not None and kick_i != idx:
                ld["sidechain_from_lane"] = kick_i
            eq = _eq_band(120.0, 8200.0, steep_lpf=True, steep_hpf=True, low_boost=(180.0, -7.0, 0.70), mid_dip=(450.0, -4.5, 0.70), pres_boost=(1600.0, -3.5, 0.80))
            drv = {"drive_db": 1.2, "mode": "tape", "mix": 0.16, "tone": 0.45, "auto_gain": True}
            return ld, eq, drv
        if slug in ("horror_pulses", "thing_pulses"):
            ld = {"high_pass": {"enabled": True, "frequency_hz": 110, "slope_db_per_octave": 24},
                  "compressor": {"enabled": True, "threshold_dbfs": -32.0, "ratio": 8.0, "knee_db": 3, "attack_ms": 1.0, "release_ms": 75, "sidechain_hpf_hz": 90, "makeup_db": 0.0, "mix": 0.96},
                  "width": {"enabled": True, "width_pct": 132, "bass_mono": True, "crossover_hz": 160}}
            if kick_i is not None and kick_i != idx:
                ld["sidechain_from_lane"] = kick_i
            eq = _eq_band(110.0, 9200.0, steep_lpf=True, steep_hpf=True, low_boost=(150.0, -4.5, 0.75), mid_dip=(420.0, -3.0, 0.75), pres_boost=(1600.0, -2.0, 0.85))
            drv = {"drive_db": 1.8, "mode": "tape", "mix": 0.20, "tone": 0.50, "auto_gain": True}
            return ld, eq, drv
        if slug in ("horror_stings", "thing_stings"):
            ld = {"high_pass": {"enabled": True, "frequency_hz": 220, "slope_db_per_octave": 24},
                  "compressor": {"enabled": True, "threshold_dbfs": -34.0, "ratio": 10.0, "knee_db": 3, "attack_ms": 0.3, "release_ms": 90, "sidechain_hpf_hz": 180, "makeup_db": 5.5, "mix": 0.98},
                  "width": {"enabled": True, "width_pct": 148, "bass_mono": True, "crossover_hz": 240}}
            eq = _eq_band(220.0, 7400.0, steep_lpf=True, steep_hpf=True, mid_dip=(400.0, -3.5, 0.75), pres_boost=(1800.0, -3.5, 0.85))
            drv = {"drive_db": 1.0, "mode": "tape", "mix": 0.14, "tone": 0.44, "auto_gain": True}
            return ld, eq, drv
        # horror_drums (mutated 104 BPM horror loops & DrumSep hits — sits cleanly beside studio_kick without clashing sub!)
        ld = {"high_pass": {"enabled": True, "frequency_hz": 110, "slope_db_per_octave": 24},
              "compressor": {"enabled": True, "threshold_dbfs": -32.0, "ratio": 8.0, "knee_db": 3, "attack_ms": 0.4, "release_ms": 65, "sidechain_hpf_hz": 120, "makeup_db": 0.0, "mix": 0.96},
              "width": {"enabled": True, "width_pct": 118, "bass_mono": True, "crossover_hz": 160}}
        if kick_i is not None and kick_i != idx:
            ld["sidechain_from_lane"] = kick_i
        eq = _eq_band(110.0, 9200.0, steep_lpf=True, steep_hpf=True, low_boost=(150.0, -4.5, 0.80), mid_dip=(400.0, -3.0, 0.75), pres_boost=(1800.0, -2.0, 0.85))
        drv = {"drive_db": 2.0, "mode": "tape", "mix": 0.22, "tone": 0.48, "auto_gain": True}
        return ld, eq, drv
    if role == "kick":
        if is_studio:
            ld = {"high_pass": {"enabled": True, "frequency_hz": 34, "slope_db_per_octave": 24},
                  "compressor": {"enabled": True, "threshold_dbfs": -33.0, "ratio": 14.0, "knee_db": 3, "attack_ms": 0.15, "release_ms": 46, "sidechain_hpf_hz": 0, "makeup_db": 24.0, "mix": 0.98},
                  "width": {"enabled": True, "width_pct": 100, "bass_mono": True, "crossover_hz": 120}}
            eq = _eq_band(34.0, 2600.0, steep_lpf=True, steep_hpf=True, low_boost=(56.0, 5.5, 0.80), mid_dip=(280.0, -3.0, 0.9), hi_boost=(2000.0, -1.0, 1.0))
            drv = {"drive_db": 7.5, "mode": "tape", "mix": 0.65, "tone": 0.42, "auto_gain": True}
        else:
            # Native analog kick synth (kick / anadrum): full crisp transient peak (-13..-14 dBFS) so kick owns the ceiling!
            ld = {"high_pass": {"enabled": True, "frequency_hz": 34, "slope_db_per_octave": 24},
                  "compressor": {"enabled": False, "threshold_dbfs": -24.0, "ratio": 2.5, "knee_db": 4, "attack_ms": 10.0, "release_ms": 50, "sidechain_hpf_hz": 0, "makeup_db": 0.0, "mix": 0.0},
                  "width": {"enabled": True, "width_pct": 100, "bass_mono": True, "crossover_hz": 120}}
            eq = _eq_band(34.0, 2400.0, steep_lpf=True, steep_hpf=True, low_boost=(58.0, -4.5, 0.70), mid_dip=(240.0, -7.0, 0.75))
            drv = {"drive_db": 1.2, "mode": "tape", "mix": 0.16, "tone": 0.42, "auto_gain": True}
        return ld, eq, drv
    if role == "bass":
        # Calibrated per bass engine so kick leads bass by +2..+4 dB at level 0.55-0.65:
        if slug == "fm4":
            b_thr, b_rat, b_makeup = -26.0, 7.5, 14.5
            eq = _eq_band(40.0, 480.0, steep_lpf=True, steep_hpf=True, low_boost=(62.0, 2.2, 0.90), mid_dip=(160.0, 2.5, 0.85))
        elif slug == "sub":
            b_thr, b_rat, b_makeup = -24.0, 4.0, 6.0
            eq = _eq_band(40.0, 480.0, steep_lpf=True, steep_hpf=True, low_boost=(62.0, 1.5, 0.90), mid_dip=(160.0, 1.5, 0.85))
        elif slug == "pvx2":
            b_thr, b_rat, b_makeup = -36.0, 9.0, 0.0
            eq = _eq_band(40.0, 520.0, steep_lpf=True, steep_hpf=True, low_boost=(62.0, -2.5, 0.85), mid_dip=(180.0, -1.5, 0.85))
        else:  # native 'bass' or other loud bass engines (-6 dB trim so kick leads on Take #1!)
            b_thr, b_rat, b_makeup = -36.0, 9.0, 0.0
            eq = _eq_band(40.0, 480.0, steep_lpf=True, steep_hpf=True, low_boost=(62.0, -3.5, 0.85), mid_dip=(160.0, -2.5, 0.85))
        ld = {"high_pass": {"enabled": True, "frequency_hz": 40, "slope_db_per_octave": 24},
              "compressor": {"enabled": True, "threshold_dbfs": b_thr, "ratio": b_rat, "knee_db": 4, "attack_ms": 0.5, "release_ms": 50, "sidechain_hpf_hz": 0, "makeup_db": b_makeup, "mix": 0.85},
              "width": {"enabled": True, "width_pct": 100, "bass_mono": True, "crossover_hz": 120}}
        if kick_i is not None and kick_i != idx:
            ld["sidechain_from_lane"] = kick_i
        drv = {"drive_db": 2.4, "mode": "tape", "mix": 0.22, "tone": 0.56, "auto_gain": True}
        return ld, eq, drv
    if role == "snare":
        if is_studio:
            ld = {"high_pass": {"enabled": True, "frequency_hz": 180, "slope_db_per_octave": 24},
                  "compressor": {"enabled": True, "threshold_dbfs": -34.0, "ratio": 18.0, "knee_db": 3, "attack_ms": 0.15, "release_ms": 42, "sidechain_hpf_hz": 160, "makeup_db": 22.0, "mix": 1.0},
                  "width": {"enabled": True, "width_pct": 108, "bass_mono": True, "crossover_hz": 180}}
            eq = _eq_band(180.0, 5200.0, steep_lpf=True, steep_hpf=True, mid_dip=(420.0, -2.5, 0.75), pres_boost=(1700.0, 0.8, 0.90))
            drv = {"drive_db": 4.0, "mode": "tape", "mix": 0.36, "tone": 0.54, "auto_gain": True}
        else:
            # PC 101+102 (NEW DRUMS): ZERO brickwall compression on native drum synths (anadrum/fmperc/perc/bessel)!
            # Linear EQ trim (+1.8 dB forward vs S58 per PC 102!) keeps woody percussion crisp under kick ceiling with zero 6-7 kHz aliasing!
            ld = {"high_pass": {"enabled": True, "frequency_hz": 110, "slope_db_per_octave": 24},
                  "compressor": {"enabled": False, "threshold_dbfs": -18.0, "ratio": 1.8, "knee_db": 6, "attack_ms": 18.0, "release_ms": 80, "sidechain_hpf_hz": 120, "makeup_db": 0.0, "mix": 0.0},
                  "width": {"enabled": True, "width_pct": 116, "bass_mono": True, "crossover_hz": 180}}
            eq = _eq_band(110.0, 5200.0, steep_lpf=True, steep_hpf=True, low_boost=(260.0, -3.2, 0.65), mid_dip=(750.0, -3.7, 0.65), pres_boost=(1800.0, -3.7, 0.70))
            drv = {"drive_db": 0.6, "mode": "tape", "mix": 0.08, "tone": 0.40, "auto_gain": True}
        return ld, eq, drv
    if role == "toms":
        if is_studio:
            ld = {"high_pass": {"enabled": True, "frequency_hz": 140, "slope_db_per_octave": 24},
                  "compressor": {"enabled": True, "threshold_dbfs": -36.0, "ratio": 16.0, "knee_db": 3, "attack_ms": 0.4, "release_ms": 60, "sidechain_hpf_hz": 140, "makeup_db": 21.5, "mix": 1.0},
                  "width": {"enabled": True, "width_pct": 114, "bass_mono": True, "crossover_hz": 160}}
            eq = _eq_band(140.0, 3600.0, steep_lpf=True, steep_hpf=True, mid_dip=(380.0, -2.0, 0.75), pres_boost=(1400.0, 1.2, 0.90))
            drv = {"drive_db": 2.4, "mode": "tape", "mix": 0.24, "tone": 0.52, "auto_gain": True}
        else:
            # PC 101+102+104 (NEW DRUMS + FUNERAL TIMPANI): Zero heavy compression on native/bessel congas & timpani;
            # 58 Hz HPF lets 80-115 Hz funeral timpani bloom cleanly; warm woody LPF @ 4.8 kHz, +1.8 dB forward!
            ld = {"high_pass": {"enabled": True, "frequency_hz": 58, "slope_db_per_octave": 24},
                  "compressor": {"enabled": False, "threshold_dbfs": -18.0, "ratio": 1.8, "knee_db": 6, "attack_ms": 20.0, "release_ms": 85, "sidechain_hpf_hz": 110, "makeup_db": 0.0, "mix": 0.0},
                  "width": {"enabled": True, "width_pct": 120, "bass_mono": True, "crossover_hz": 160}}
            eq = _eq_band(58.0, 4800.0, steep_lpf=True, steep_hpf=True, low_boost=(140.0, -1.0, 0.65), mid_dip=(700.0, -3.2, 0.65), pres_boost=(1600.0, -3.5, 0.70))
            drv = {"drive_db": 0.6, "mode": "tape", "mix": 0.08, "tone": 0.40, "auto_gain": True}
        return ld, eq, drv
    if role == "hats":
        # PC 101 (NEW DRUMS): NEVER heavily compress high percussion/hats/rims; ZERO 6-7 kHz boost; LPF <= 5.4 kHz!
        ld = {"high_pass": {"enabled": True, "frequency_hz": 220, "slope_db_per_octave": 24},
              "compressor": {"enabled": False, "threshold_dbfs": -16.0, "ratio": 1.5, "knee_db": 6, "attack_ms": 20.0, "release_ms": 80, "sidechain_hpf_hz": 200, "makeup_db": 0.0, "mix": 0.0},
              "width": {"enabled": True, "width_pct": 124, "bass_mono": True, "crossover_hz": 220}}
        eq = _eq_band(220.0, 5400.0, steep_lpf=True, steep_hpf=True, pres_boost=(1800.0, 0.0, 0.85))
        drv = {"drive_db": 0.0, "mode": "tape", "mix": 0.0, "tone": 0.40, "auto_gain": True}
        return ld, eq, drv
    # Mid / Lead / Pad / Riff — PC 084+086 calibrated (2-tier: bright FM/otis vs quieter czpd/esq1/gendyn):
    # Policy 113 Rule 1: ZERO dry compressor makeup (makeup_db = 0.0, compressor off) on melodic/lead lanes,
    # -3 dB @ 2.45 kHz ear-sensitivity scoop, and warm 3.5-3.8 kHz LPF (inline wet diffusion added in build()!).
    ld = {"high_pass": {"enabled": True, "frequency_hz": 220, "slope_db_per_octave": 24},
          "compressor": {"enabled": False, "threshold_dbfs": -24.0, "ratio": 2.0, "knee_db": 6, "attack_ms": 10.0, "release_ms": 80, "sidechain_hpf_hz": 200, "makeup_db": 0.0, "mix": 0.0},
          "width": {"enabled": True, "width_pct": 142, "bass_mono": True, "crossover_hz": 220}}
    if lead_i is not None and lead_i != idx and role in ("pad", "riff"):
        ld["sidechain_from_lane"] = lead_i
    lpf_mid = 3600.0 if role in ("lead", "riff") else 3800.0
    eq = _eq_band(220.0, lpf_mid, steep_lpf=True, steep_hpf=True, mid_dip=(380.0, -1.5, 0.75), pres_boost=(2450.0, -3.0, 0.90))
    drv = {"drive_db": 1.2, "mode": "tape", "mix": 0.14, "tone": 0.38, "auto_gain": True}
    return ld, eq, drv


@lru_cache(None)
def _pack_data(which):
    p = PACK_14K_PROJECT if which == "14k" else PACK_PROJECT
    return json.loads(p.read_text())["instruments"]["extended_sampler"]


def _normalize_spec(spec):
    """Tolerate harmless schema nesting slips (e.g. lanes/bpm/master placed inside 'song', or top-level 'sections')."""
    if not isinstance(spec, dict):
        return spec
    spec = dict(spec)
    top_keys = ("bpm", "rows", "bars", "loops", "tail", "rate", "swing", "lanes", "automation",
                "pack", "master", "sampler_window", "extra", "patch", "mix")
    song = spec.get("song")
    if isinstance(song, dict):
        song = dict(song)
        for k in top_keys:
            if k in song:
                spec.setdefault(k, song.pop(k))
        song.pop("duration", None)
        song.pop("effects", None)
        spec["song"] = song
    elif "sections" in spec and "song" not in spec:
        s_obj = {"sections": spec.pop("sections")}
        if "chain" in spec:
            s_obj["chain"] = spec.pop("chain")
        spec["song"] = s_obj
    return spec


def build(spec):
    """etude -> (project dict, render settings). Raises Bad with a message the player can act on."""
    spec = _normalize_spec(spec)
    if not isinstance(spec, dict) or not isinstance(spec.get("lanes"), list) or not spec["lanes"]:
        raise Bad('an etude needs "lanes": a list with at least one lane')
    spec = dict(spec)
    if "bars" in spec and "rows" not in spec:                    # a bar is 16 rows
        spec["rows"] = min(ROWS, int(_num(spec.pop("bars"), 0.0625, 4, "bars") * 16))
    spec.pop("bars", None)
    notice = []
    song = spec.get("song")
    if song is not None and any(isinstance(l, dict) and "notes" in l for l in spec["lanes"]):
        raise Bad('with "song", the notes go in the song\'s sections ("notes": {"lane index": [...]}), not in the lanes')
    if song is None and not any(isinstance(l, dict) and l.get("notes") for l in spec["lanes"]):
        spec["lanes"] = [dict(l, notes=[[0, 48]]) if isinstance(l, dict) else l for l in spec["lanes"]]
        notice.append("No notes were given, so each lane played one note (midi 48) on row 0.")
    known = {"bpm", "rows", "loops", "tail", "rate", "swing", "lanes", "automation", "pack", "master", "sampler_window",
             "extra", "song", "patch", "mix"}
    if set(spec) - known:
        raise Bad(f"unknown etude fields {sorted(set(spec) - known)}; put other project fields under \"extra\"")
    ms = machines()
    bpm = _num(spec.get("bpm", 120), 40, 240, "bpm")
    rows = int(_num(spec.get("rows", 16), 1, ROWS, "rows"))
    loops = int(_num(spec.get("loops", 2), 1, 8, "loops"))
    tail = _num(spec.get("tail", 1.5), 0, 8, "tail")
    rate = spec.get("rate", "OneX")
    if rate not in RATES:
        raise Bad(f"rate must be one of {list(RATES)}")
    window = spec.get("sampler_window", "off")
    if len(spec["lanes"]) > LANES:
        raise Bad("at most 8 lanes")
    use_master = bool(spec.get("master"))
    roles, kick_i, bass_i, snare_i, hats_i, mid_is = _infer_roles(spec["lanes"])
    lead_i = next((i for i, r in enumerate(roles) if r == "lead"), mid_is[0] if mid_is else None)
    channels, patches, names, coda, notes_of, inserts, studio_lanes = [], [], [], {}, {}, {}, {}
    for i in range(LANES):
        ln = spec["lanes"][i] if i < len(spec["lanes"]) else None
        if ln is None:
            channels.append({"level": 0.0, "pan": 0.0, "delay_send": 0.0, "fx_send": 0.0})
            patches.append({"machine": "kick", "params": [p["default"] for p in ms["kick"]["params"]]})
            continue
        if not isinstance(ln, dict) or ln.get("machine") not in ms:
            raise Bad(f"lane {i}: unknown machine {ln.get('machine') if isinstance(ln, dict) else ln!r}; the machines are " + ", ".join(ms))
        extra = set(ln) - {"machine", "role", "params", "level", "pan", "delay_send", "fx_send", "notes", "excite", "insert"}
        if extra:
            raise Bad(f"lane {i}: unknown fields {sorted(extra)}; a lane takes machine, role, params, level, pan, delay_send, "
                      'fx_send, notes, excite and insert. Rooms, rings and ducks go on a group in "mix" (manual("mix"))')
        m = ms[ln["machine"]]
        names.append(m["slug"])
        vals = _params(m, ln.get("params"))
        if "excite" in ln and m["slug"] != "coda":
            raise Bad(f"lane {i}: only a coda lane takes excite")
        if m["slug"] == "coda":
            coda[i] = (vals, ln.get("excite"))
            patches.append({"machine": CODA_CARRIER, "params": [p["default"] for p in ms[CODA_CARRIER]["params"]]})
        elif m["slug"] in STUDIO_KITS:
            studio_lanes[i] = m["slug"]
            patches.append({"machine": "smpl", "params": [0.95, 0.42, 0.86, 0.03125, 0.0, 1.0, 0.0, 0.55]})
        else:
            patches.append({"machine": m["slug"], "params": vals})
        default_lvl = {"studio_kick": 0.99, "studio_snare": 0.68, "studio_toms": 0.42, "studio_hats": 0.44}.get(m["slug"], 0.7)
        channels.append({"level": _num(ln.get("level", default_lvl), 0, 1.25, "level"), "pan": _num(ln.get("pan", 0), -1, 1, "pan"),
                         "delay_send": _num(ln.get("delay_send", 0), 0, 1, "delay_send"),
                         "fx_send": _num(ln.get("fx_send", 0), 0, 1, "fx_send")})
        notes_of[i] = ln.get("notes") or []
        if ln.get("insert") is not None:
            inserts[i] = _insert(ln["insert"], i)
    if song is None:
        sections = [{"rows": rows, "rate": rate, "notes": notes_of, "automation": spec.get("automation"),
                     **({"swing": spec["swing"]} if "swing" in spec else {})}]
        chain = [0]
    else:
        sections, chain = _song(song, rows, rate)
    patterns = [_pattern(sec, k, ms, window, coda, len(spec["lanes"]), song is not None,
                         names=names, kick_lane=kick_i, bass_lane=bass_i, auto_duck_air=use_master,
                         default_swing=spec.get("swing"))
                for k, sec in enumerate(sections)]
    if not any(c["active"] and not c.get("air") for p in patterns for l in p["lanes"] for c in l):
        raise Bad("the etude has no notes")
    seconds = sum(patterns[c]["length"] * 0.25 / RATES[patterns[c]["rate"]] * 60 / bpm for c in chain)
    while loops > 1 and seconds * loops + tail > LOOP_SECONDS:
        loops -= 1
    if seconds + tail > MAX_SECONDS:
        raise Bad(f"one pass is {seconds:.0f} s; keep a take under {MAX_SECONDS:.0f} s")
    project = {"version": 5, "bpm": bpm, "channels": channels, "lane_patches": patches, "patterns": patterns,
               "selected_pattern": 0, "chain": chain, "sample_banks": [None] * 4, "instruments": {"sampler_window": window}}
    if studio_lanes:
        project["instruments"]["clip_lanes"] = {
            "lanes": [
                {"lane": idx, "clips": [{"path": f"studio_audio/{Path(path).name}",
                                         "bpm": STUDIO_KITS[slug].get("native_bpm", max(1, round(bpm)))}
                                        for path in STUDIO_KITS[slug]["clips"]]}
                for idx, slug in sorted(studio_lanes.items())
            ]
        }
    if use_master or studio_lanes:
        lds, eqs, drvs = [], [], []
        for i in range(LANES):
            if i < len(names) and (use_master or i in studio_lanes):
                ld, eq, drv = _role_dsp(roles[i], kick_i, lead_i, i, is_studio=(i in studio_lanes), slug=names[i])
                lds.append(ld); eqs.append(eq); drvs.append(drv)
            else:
                lds.append({})
                eqs.append(_eq_off())
                drvs.append({})
        project["lane_dynamics"] = lds
        project["instruments"]["mixer_eq"] = {"master": _eq_off(), "lanes": eqs}
        project["instruments"]["mixer_drive"] = {"lanes": drvs}
    if use_master:
        project["voice_calibration"] = True
        project["mastering"] = _default_mastering(is_soundtrack=any(n in HORROR_KITS for n in names))
        project["instruments"]["oversample"] = {"enabled": True, "grit": [False] * 8}
        project["instruments"]["otis"] = {"warm_tables": True}
        project["delay_mode"] = "long_ping_pong"
        # Policy 113 Rule 3: real parallel return energy (never double-attenuate wet-only returns!)
        project["bender_params"] = {"shift_norm": 0.50, "feedback": 0.62, "decay": 0.64, "freeze": False}
        project["instruments"]["echo"] = {
            "echo_mix": 0.72, "space_mix": 0.82, "space_level": 1.00,
            "time": 0.375, "sync": "transport", "ratio": 2,
            "feedback": 0.52, "tone": 0.46, "spread": 0.94,
            "shift_hz": 0.0, "shift_in_loop": True, "esp": "off", "limit_64k": True,
        }
        # Zero mud on Kick (Direct) and Bass (Group A); real sends on melodic lanes
        group_b, group_c = _split_melodic_groups(roles, names)
        if kick_i is not None:
            channels[kick_i]["delay_send"] = 0.0
            channels[kick_i]["fx_send"] = 0.0
            inserts.pop(kick_i, None)
        if bass_i is not None:
            channels[bass_i]["delay_send"] = 0.0
            channels[bass_i]["fx_send"] = 0.0
        for mi in group_b:
            channels[mi]["delay_send"] = max(channels[mi]["delay_send"], 0.74)
            channels[mi]["fx_send"] = max(channels[mi]["fx_send"], 0.86)
        for mi in group_c:
            channels[mi]["delay_send"] = max(channels[mi]["delay_send"], 0.86)
            channels[mi]["fx_send"] = max(channels[mi]["fx_send"], 0.94)
    if inserts:
        off = {"kind": "off", "mix": 0.5, "rate": 0.3, "depth": 0.5, "tone": 0.5}
        project["instruments"]["lane_inserts"] = [inserts.get(i, off) for i in range(LANES)]
    if len(coda) > 2:
        raise Bad("at most two coda lanes in a take")
    for i, (_, ex) in coda.items():
        if ex is not None and (not isinstance(ex, int) or isinstance(ex, bool) or not 0 <= ex < len(spec["lanes"])
                               or ex == i or ex in coda or spec["lanes"][ex] is None):
            raise Bad(f"lane {i}: excite is the index of another lane in the take that is not a coda lane, got {ex!r}")
    if coda or spec.get("patch") is not None:
        project["instruments"]["patch_studio"] = _patch(spec.get("patch"), coda)
    if use_master:
        _attach_inline_wet_diffusion(project, roles, names, coda)
    if spec.get("mix") is not None:
        project["mix_buses"], ir = _mix(spec["mix"], len(spec["lanes"]))
        if ir:
            project["instruments"]["impulse"] = ir
    elif use_master:
        project["mix_buses"], ir = _default_mix_buses(roles, names, kick_i, bass_i)
        project["instruments"]["impulse"] = ir
    if spec.get("pack"):
        which = "14k" if str(spec["pack"]).lower() in ("14k", "musika", "r3") else "duet"
        project["instruments"]["extended_sampler"] = json.loads(json.dumps(_pack_data(which)))
    if spec.get("extra"):
        if not isinstance(spec["extra"], dict) or set(spec["extra"]) & {"patterns", "chain", "selected_pattern", "version"}:
            raise Bad('"extra" is an object of project fields other than patterns, chain, selected_pattern and version')
        _merge(project, spec["extra"])
    # Pick peak pattern index (most active full-groove section where kick + bass + melodic voices all play)
    def _pat_score(idx):
        pl = patterns[idx]["lanes"]
        cnt = [sum(1 for c in pl[li] if c["active"] and not c.get("air")) for li in range(len(names))]
        active = {li for li, n in enumerate(cnt) if n > 0}
        has_kb = (kick_i in active) + (bass_i in active)
        k_n = cnt[kick_i] if kick_i is not None else 0
        b_n = cnt[bass_i] if bass_i is not None else 0
        m_n = sum(cnt[li] for li in mid_is if li < len(cnt))
        return (has_kb, len(active), min(k_n, b_n), m_n, sum(cnt))
    uniq_chain = list(dict.fromkeys(chain))
    peak_pat = max(uniq_chain, key=_pat_score) if uniq_chain else 0
    project["selected_pattern"] = int(peak_pat)
    return project, {"loops": loops, "tail": tail, "seconds": round(seconds * loops, 2), "lanes": names, "notice": notice,
                     "chain": song is not None, "peak_pattern": peak_pat, "use_master": use_master}


def probe_overall(probe, names):
    """Overall pre-master master & per-lane probe stats (integrated_lufs, lra_lu, max_vu_dbfs, lane rms/peak)."""
    try:
        data = json.loads(Path(probe).read_text())
        taps = data.get("taps") or {}
    except (OSError, ValueError, KeyError):
        return {}, []
    m = (taps.get("master") or {}).get("overall") or {}
    top = lambda v: max(v) if isinstance(v, list) else v
    master_out = {}
    if m:
        master_out = {
            "integrated_lufs": round(float(m.get("integrated_lufs", -99.0)), 2),
            "lra_lu": round(float(m.get("lra_lu", 0.0)), 2),
            "max_vu_dbfs": round(float(top(m.get("max_vu_dbfs", -99.0))), 2),
            "correlation": round(float(m.get("correlation", 0.0)), 3),
            "band_shares": m.get("band_shares") or {},
        }
    lanes_out = []
    for i, slug in enumerate(names):
        lo = (taps.get(f"lane{i + 1}") or {}).get("overall")
        if lo and top(lo.get("rms_dbfs", -180)) > -120:
            lanes_out.append({
                "lane": i, "machine": slug,
                "rms_dbfs": round(float(top(lo["rms_dbfs"])), 2),
                "peak_dbfs": round(float(top(lo["peak_dbfs"])), 2),
            })
        else:
            lanes_out.append({"lane": i, "machine": slug, "silent": True})
    return master_out, lanes_out


def _wav_rms_peak_dbfs(wav_path):
    """Return (rms_dbfs, peak_dbfs) for a wav file (16/24/32f PCM)."""
    p = Path(wav_path)
    if not p.exists() or p.stat().st_size < 64:
        return -120.0, -120.0
    raw = p.read_bytes()
    off, fmt_code, bits, data = 12, 1, 16, b""
    while off + 8 <= len(raw):
        cid = raw[off:off + 4]
        csz = int.from_bytes(raw[off + 4:off + 8], "little")
        body = raw[off + 8:off + 8 + csz]
        if cid == b"fmt " and len(body) >= 16:
            fmt_code = int.from_bytes(body[0:2], "little")
            bits = int.from_bytes(body[14:16], "little")
        elif cid == b"data":
            data = body
            break
        off += 8 + csz + (csz & 1)
    if not data:
        return -120.0, -120.0
    import numpy as np
    if fmt_code == 3 and bits == 32:
        arr = np.frombuffer(data, dtype="<f4")
    elif fmt_code == 1 and bits == 16:
        arr = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    elif fmt_code == 1 and bits == 24:
        b = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3)
        x = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        x = np.where(x >= 0x800000, x - 0x1000000, x)
        arr = x.astype(np.float32) / 8388608.0
    else:
        return -120.0, -120.0
    if arr.size == 0:
        return -120.0, -120.0
    arr64 = arr.astype(np.float64)
    ms = float(np.mean(arr64 ** 2))
    pk = float(np.max(np.abs(arr64)))
    return round(10.0 * math.log10(max(ms, 1e-12)), 2), round(20.0 * math.log10(max(pk, 1e-12)), 2)


def _wav_rms_dbfs(wav_path):
    return _wav_rms_peak_dbfs(wav_path)[0]


def measure_stems(pj, out, peak_pattern=0, tail=2.0):
    """Policy 113 Rule 4: render peak pattern with --stems and measure every bus & wet return RMS/peak dBFS."""
    sdir = Path(out) / "_stems"
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(
            [str(LEV), "--render-wav", str(pj), str(sdir),
             "--loops", "2", "--tail", str(tail),
             "--float32", "--stems"],
            capture_output=True, text=True, timeout=90,
        )
        if r.returncode != 0:
            return {"ok": False, "error": (r.stderr or r.stdout).strip()[:300]}
        stems = {}
        for nm in ("direct", "group_a", "group_b", "group_c", "group_d",
                   "delay_return", "fx_return", "convolution_return", "aux_return"):
            rms_v, pk_v = _wav_rms_peak_dbfs(sdir / f"{nm}.wav")
            stems[nm] = rms_v
            if nm in ("direct", "group_a", "group_d"):
                stems[f"{nm}_peak"] = pk_v
        # Power-sum combined wet returns (convolution_return + delay_return + fx_return + aux_return)
        wet_lin = sum(10.0 ** (stems[k] / 10.0) for k in ("convolution_return", "delay_return", "fx_return", "aux_return") if stems[k] > -119.0)
        stems["wet_combined"] = round(10.0 * math.log10(max(wet_lin, 1e-12)), 2)
        stems["kick_minus_bass"] = round(stems["direct"] - stems["group_a"], 2)
        stems["kick_minus_lead"] = round(stems["direct"] - stems["group_c"], 2)
        stems["chords_minus_lead"] = round(stems["group_b"] - stems["group_c"], 2)
        stems["wet_minus_lead"] = round(stems["wet_combined"] - stems["group_c"], 2)
        stems["peak_pattern"] = int(peak_pattern)
        stems["ok"] = True
        return stems
    finally:
        shutil.rmtree(sdir, ignore_errors=True)


MACHINE_GAINS_PATH = Path(__file__).resolve().parent / "machine-gains.json"
_MACHINE_GAINS_CACHE = None


def load_machine_gains():
    """Load calibrated per-machine default RMS/peak LUT (machine-gains.json)."""
    global _MACHINE_GAINS_CACHE
    if _MACHINE_GAINS_CACHE is None:
        if MACHINE_GAINS_PATH.is_file():
            try:
                _MACHINE_GAINS_CACHE = json.loads(MACHINE_GAINS_PATH.read_text()).get("machines") or {}
            except Exception:
                _MACHINE_GAINS_CACHE = {}
        else:
            _MACHINE_GAINS_CACHE = {}
    return _MACHINE_GAINS_CACHE


def machine_gain_hint(lanes, roles):
    """Return a concise gain-staging hint if any chosen synth sits >6 dB off reference default loudness."""
    lut = load_machine_gains()
    if not lut:
        return ""
    tips = []
    for i, ln in enumerate(lanes):
        if not isinstance(ln, dict):
            continue
        slug = str(ln.get("machine") or "")
        role = roles[i] if i < len(roles) else "mid"
        lvl = float(ln.get("level", 0.7))
        key = f"{slug}:{role if role in ('kick', 'bass') else 'mid'}"
        info = lut.get(key)
        if not info:
            continue
        if role == "bass":
            rec = info.get("recommended_level")
            d_k = info.get("delta_vs_kick_db", 0.0)
            if rec is not None and abs(d_k) >= 6.0 and abs(lvl - rec) >= 0.20:
                tips.append(f"L{i} {slug} (default {d_k:+.1f} dB vs kick; suggested level ~{rec:.2f})")
        elif role == "mid":
            d_m = info.get("delta_vs_czpd_db", 0.0)
            if abs(d_m) >= 8.0:
                rec_b = info.get("recommended_group_b_level", 0.50)
                tips.append(f"L{i} {slug} ({d_m:+.1f} dB vs czpd ref; watch Group B/C balance ~{rec_b:.2f})")
    return (" [Gain LUT: " + "; ".join(tips[:3]) + "]" if tips else "")


def preflight_stems(spec, mode="electro"):
    """U1 Fast 2.5s single-pattern --stems gain-staging pre-flight BEFORE committing a full 70s render.
    Returns {ok, passed, errors, stems, elapsed_s, error?}."""
    import tempfile, time as _time
    t0 = _time.monotonic()
    try:
        project, how = build(spec)
    except Bad as e:
        return {"ok": False, "passed": False, "errors": [str(e)], "error": str(e), "elapsed_s": round(_time.monotonic() - t0, 2)}
    if not (how.get("use_master") and (project.get("mix_buses") or {}).get("enabled")):
        return {"ok": True, "passed": True, "errors": [], "stems": None, "elapsed_s": round(_time.monotonic() - t0, 2)}
    tmp = Path(tempfile.mkdtemp(prefix="preflight_stems_"))
    try:
        peak_pat = int(how.get("peak_pattern", 0))
        project["current_pattern"] = peak_pat
        pj = tmp / "preflight.leviathan.json"
        if (project.get("instruments") or {}).get("clip_lanes"):
            sa = tmp / "studio_audio"
            sa.mkdir(parents=True, exist_ok=True)
            for info in STUDIO_KITS.values():
                for src in info["clips"]:
                    sp = Path(src)
                    dp = sa / sp.name
                    if not dp.exists():
                        try:
                            os.link(sp, dp)
                        except OSError:
                            shutil.copy2(sp, dp)
        pj.write_text(json.dumps(project))
        v = subprocess.run([str(LEV), "--validate", str(pj)], capture_output=True, text=True, timeout=30)
        if v.returncode != 0:
            lines = [l.strip() for l in (v.stdout + v.stderr).splitlines() if l.strip()]
            return {"ok": False, "passed": False, "errors": ["validate: " + " | ".join(lines)[:400]],
                    "error": " | ".join(lines)[:400], "elapsed_s": round(_time.monotonic() - t0, 2)}
        st = measure_stems(pj, tmp, peak_pattern=peak_pat, tail=1.5)
        if not st.get("ok"):
            return {"ok": False, "passed": False, "errors": [st.get("error", "stems failed")],
                    "error": st.get("error", "stems failed"), "elapsed_s": round(_time.monotonic() - t0, 2)}
        lanes = spec.get("lanes") or []
        roles, kick_i, bass_i, _, _, mid_is = _infer_roles(lanes)
        b_ln = mid_is[0] if len(mid_is) >= 1 else 4
        c_ln = mid_is[1] if len(mid_is) >= 2 else 5
        b_nm = lanes[b_ln].get("machine", "chords") if b_ln < len(lanes) else "chords"
        c_nm = lanes[c_ln].get("machine", "lead") if c_ln < len(lanes) else "lead"
        a_nm = lanes[bass_i].get("machine", "bass") if (bass_i is not None and bass_i < len(lanes)) else "bass"

        errs = []
        s_k, s_a, s_b, s_c = st["direct"], st["group_a"], st["group_b"], st["group_c"]
        s_fx, s_wet = st["fx_return"], st["wet_combined"]
        ka, kb, kc, bc, wc = s_k - s_a, s_k - s_b, s_k - s_c, s_b - s_c, s_wet - s_c
        if s_k > -80.0 and s_a > -115.0:
            if ka > 5.0:
                trim = round(ka - 2.2, 1)
                errs.append(f"PREFLIGHT KICK/BASS: K-A = +{ka:.1f} dB (>+5.0 dB; kick={s_k:.1f}, bass={s_a:.1f} dBFS) — raise lane {bass_i} ({a_nm}) by ~+{trim} dB (or use deeper MIDI 34-44 / longer gates 0.40-0.80)!")
            elif ka < -5.0:
                trim = round(abs(ka) + 2.0, 1)
                errs.append(f"PREFLIGHT KICK/BASS: K-A = {ka:+.1f} dB (<-5.0 dB; kick={s_k:.1f}, bass={s_a:.1f} dBFS) — lower lane {bass_i} ({a_nm}) by ~-{trim} dB so kick leads!")
        if s_k > -80.0 and s_b > -115.0 and kb < 10.0:
            errs.append(f"PREFLIGHT GROUP B TOO HOT: K-B = {kb:.1f} dB (<10.0 dB; kick={s_k:.1f}, chords={s_b:.1f}) — lower lane {b_ln} ({b_nm}) by ~-{11.0 - kb:.1f} dB!")
        if s_k > -80.0 and s_c > -115.0 and kc < 14.0:
            errs.append(f"PREFLIGHT GROUP C TOO HOT: K-C = {kc:.1f} dB (<14.0 dB; kick={s_k:.1f}, lead={s_c:.1f}) — lower lane {c_ln} ({c_nm}) by ~-{15.0 - kc:.1f} dB!")
        if s_b > -115.0 and s_c > -115.0 and bc < 4.5:
            errs.append(f"PREFLIGHT LEAD OVER CHORDS: B-C = {bc:+.1f} dB (<4.5 dB; chords={s_b:.1f}, lead={s_c:.1f}) — raise lane {b_ln} ({b_nm}) or lower lane {c_ln} ({c_nm}) by ~{5.5 - bc:.1f} dB!")
        if s_c > -115.0 and wc < 8.0:
            errs.append(f"PREFLIGHT DRY LEAD: Wet-C = {wc:+.1f} dB (<+8.0 dB) — raise lane {c_ln} ({c_nm}) fx_send >= 0.88 & delay_send >= 0.82!")
        if s_fx < -45.0:
            need_db = round(-43.2 - s_fx, 1)
            dur_tip = (f' NOTE: Leviathan synth notes sustain via synth Decay/Release parameters (not note "len") — '
                       f'in song_setup, raise L{b_ln} ({b_nm}) & L{c_ln} ({c_nm}) Decay/Release to 0.72-0.80 '
                       '(e.g. czpd: {"Amp Release": 0.75, "DCW Decay": 0.65}; otis/k26/fs77/ens/otis2/prism: {"Decay": 0.75}; west: {"VactrolDecay": 0.74}) '
                       f'so chords & leads bloom warmly into the delay/reverb (typically +3.5 to +6 dB on fx_return)!')
            errs.append(f"PREFLIGHT BURIED FX RETURN: fx_return = {s_fx:.1f} dBFS (<-45.0 dBFS; B={s_b:.1f}, C={s_c:.1f}) — raise lane {b_ln} ({b_nm}) / lane {c_ln} ({c_nm}) by ~+{need_db} dB (fx_send >= 0.85) or enrich peak pattern {peak_pat}!{dur_tip}")
        k_pk, a_pk = st.get("direct_peak", -120.0), st.get("group_a_peak", -120.0)
        if k_pk > -40.0 and a_pk > k_pk + 2.0:
            errs.append(f"PREFLIGHT BASS PEAK CEILING: bass peak ({a_pk:.1f} dBFS) exceeds kick peak ({k_pk:.1f} dBFS) by {a_pk - k_pk:.1f} dB — lower lane {bass_i} ({a_nm}) by ~-{a_pk - k_pk + 1.5:.1f} dB or raise kick vel!")
        return {"ok": True, "passed": len(errs) == 0, "errors": errs, "stems": st, "elapsed_s": round(_time.monotonic() - t0, 2)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def suggest_non_repeating_chain(n_secs, target_len=30):
    """Deterministic DJ-arc chain generator guaranteed to avoid repeated >12-bar (>3-section) blocks."""
    n = max(3, int(n_secs))
    L = max(6, min(64, int(target_len)))
    if n >= L:
        return list(range(L))
    chain = [0]
    used_pairs = set()
    used_triples = set()
    counts = {i: (1 if i == 0 else 0) for i in range(n)}
    # Cycle through varied stride permutations to guarantee zero 3-section repeats
    strides = [s for s in range(1, n) if math.gcd(s, n) == 1] or [1]
    for step in range(1, L):
        prev = chain[-1]
        prev2 = chain[-2] if len(chain) >= 2 else None
        # Prefer least-used sections that avoid repeating any triple (prev2, prev, cand) or pair (prev, cand)
        cands = [i for i in range(n) if i != prev]
        if step == L - 1 and 0 in cands:
            # Prefer clean mix-out on section 0 or last section if valid
            cands.sort(key=lambda i: (
                (prev2, prev, i) in used_triples,
                (prev, i) in used_pairs,
                0 if i in (0, n - 1) else 1,
                counts[i],
            ))
        else:
            stride = strides[(step // max(1, n)) % len(strides)]
            pref = (prev + stride) % n
            cands.sort(key=lambda i: (
                (prev2, prev, i) in used_triples,
                (prev, i) in used_pairs,
                counts[i],
                0 if i == pref else 1,
                i,
            ))
        pick = cands[0]
        if prev2 is not None:
            used_triples.add((prev2, prev, pick))
        used_pairs.add((prev, pick))
        counts[pick] += 1
        chain.append(pick)
    return chain


def check_expect_sanity(expect, spec):
    """Lightweight check catching stale copy-paste expect notes (wrong BPM or unreferenced synth/hand drum)."""
    import re
    if not isinstance(expect, str) or not expect.strip() or not isinstance(spec, dict):
        return ""
    warns = []
    bpm_actual = float(spec.get("bpm", 120.0))
    m_bpm = re.findall(r"\b(\d{2,3}(?:\.\d+)?)\s*bpm\b", expect, re.I)
    if m_bpm:
        claimed = float(m_bpm[0])
        if abs(claimed - bpm_actual) >= 0.5:
            warns.append(f'expect says "{claimed:g} BPM" but actual song bpm={bpm_actual:g}')
    # Check if expect names a bessel hand-drum Hz that contradicts the actual patch
    ps = spec.get("patch") if isinstance(spec.get("patch"), dict) else {}
    bms = [n.get("module") for n in (ps.get("nodes") or []) if isinstance(n, dict) and (n.get("module") or {}).get("type") == "bessel_membrane"]
    if bms:
        actual_hz = float(bms[0].get("base_hz", 0.0))
        m_hz = re.findall(r"\b(\d{2,3})\s*hz\b", expect, re.I)
        if m_hz:
            claimed_hz = float(m_hz[0])
            if 65.0 <= claimed_hz <= 150.0 and abs(claimed_hz - actual_hz) >= 4.0:
                warns.append(f'expect says "{claimed_hz:g} Hz" but bessel_membrane base_hz={actual_hz:g} Hz')
    return (" [Note: stale expect text? " + "; ".join(warns) + " — update expect to match this track!]" if warns else "")


def render(spec, out):
    """Returns {ok, error|wav, seconds, tail, lanes, warnings, lane_levels, stats, probe_overall, lane_overall, stems_rms}."""
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    try:
        project, how = build(spec)
    except Bad as e:
        return {"ok": False, "error": str(e)}
    pj = out / "project.leviathan.json"
    if (project.get("instruments") or {}).get("clip_lanes"):
        sa = out / "studio_audio"
        sa.mkdir(parents=True, exist_ok=True)
        for info in STUDIO_KITS.values():
            for src in info["clips"]:
                sp = Path(src)
                dp = sa / sp.name
                if not dp.exists():
                    try:
                        os.link(sp, dp)
                    except OSError:
                        shutil.copy2(sp, dp)
    pj.write_text(json.dumps(project))
    v = subprocess.run([str(LEV), "--validate", str(pj)], capture_output=True, text=True)
    lines = [l.strip() for l in (v.stdout + v.stderr).splitlines() if l.strip()]
    if v.returncode != 0:
        return {"ok": False, "error": "the instrument refused the project: " + " | ".join(lines)[:900]}
    hidden = [f"lanes[{i}]" for i, n in enumerate(how["lanes"]) if n == "coda"]   # the coda's carrier lane: not the player's
    feeds = [f"lanes[{l['excite']}]" for l in spec["lanes"] if isinstance(l, dict) and isinstance(l.get("excite"), int)]
    quiet = lambda l: "muted or at zero level" in l and any(f in l for f in feeds)   # an excite lane at 0 is meant
    warnings = how.pop("notice") + [l for l in lines if not l.startswith("OK") and not any(h in l for h in hidden)
                                    and not quiet(l)]
    peak_pat = how.pop("peak_pattern", 0)
    use_master = how.pop("use_master", False)
    is_chain = how.pop("chain")
    wav, probe, stats_p = out / "take.wav", out / "probe.json", out / "stats.json"
    r = subprocess.run([str(LEV), "--render-wav", str(pj), str(wav), *(["--chain"] if is_chain else []),
                        "--loops", str(how["loops"]), "--tail", str(how["tail"]),
                        "--float32", "--stats-json", str(stats_p), "--probe", str(probe), "--probe-window", "pattern"],
                       capture_output=True, text=True, timeout=180 + 2 * how["seconds"])
    if r.returncode != 0 or not wav.exists():
        return {"ok": False, "error": "the render failed: " + (r.stderr or r.stdout).strip()[:900]}
    stats = json.loads(stats_p.read_text()) if stats_p.exists() else {}
    p_master, p_lanes = probe_overall(probe, how["lanes"])
    stems_rms = measure_stems(pj, out, peak_pattern=peak_pat, tail=2.0) if (use_master and project.get("mix_buses", {}).get("enabled")) else None
    return {"ok": True, "wav": str(wav), "probe": str(probe), "stats": stats,
            "probe_overall": p_master, "lane_overall": p_lanes, "stems_rms": stems_rms,
            "warnings": warnings[:6], "lane_levels": lane_levels(probe, how["lanes"]),
            "sections_played": sections_played(probe, len(how["lanes"])), **how}


def sections_played(probe, n_lanes):
    """Per chain entry as played (first pass only): its section, start, master loudness and centroid, and which lanes
    sounded in it, from the instrument's own probe report."""
    try:
        series = json.loads(Path(probe).read_text())["time_series"]
    except (OSError, ValueError, KeyError):
        return []
    db = lambda v: 10 * __import__("math").log10(sum(10 ** (x / 10) for x in v) / len(v)) if isinstance(v, list) else v
    out, seen = [], set()
    for w in series:
        if w.get("tail") or w.get("chain_index") in seen or "master" not in w.get("taps", {}):
            continue
        seen.add(w.get("chain_index"))
        m = w["taps"]["master"]
        out.append({"section": w.get("pattern"), "start": round(w.get("start_seconds", 0), 1),
                    "rms_dbfs": round(db(m["rms_dbfs"]), 1), "centroid_hz": round(m.get("centroid_hz", 0)),
                    "lanes": [i for i in range(n_lanes) if db((w["taps"].get(f"lane{i + 1}") or {}).get("rms_dbfs", -180)) > -60]})
    return out


def lane_levels(probe, names):
    """Per sounding lane, from the instrument's own probe report: RMS, peak and centroid in its loudest pass."""
    try:
        series = json.loads(Path(probe).read_text())["time_series"]
    except (OSError, ValueError, KeyError):
        return []
    top = lambda v: max(v) if isinstance(v, list) else v
    out = []
    for i, slug in enumerate(names):
        best = None
        for w in series:
            t = w.get("taps", {}).get(f"lane{i + 1}")
            if t and not w.get("tail") and (best is None or top(t["rms_dbfs"]) > top(best["rms_dbfs"])):
                best = t
        if best and top(best["rms_dbfs"]) > -120:
            out.append({"lane": i, "machine": slug, "rms_dbfs": round(top(best["rms_dbfs"]), 1),
                        "peak_dbfs": round(top(best["peak_dbfs"]), 1), "centroid_hz": round(best["centroid_hz"])})
        else:
            out.append({"lane": i, "machine": slug, "silent": True})
    return out


KIND = {"audio": "a", "cv": "c", "gate": "g", "byte_bus": "b"}
# What the renderer refuses (checked at Leviathan 350f880, every module played once through the room).
PATCH_LIMITS = {"bb_fan": "not available in renders yet", "es5505_chip": "not available in renders yet",
                "otis_capture": "not available in renders yet",
                "k2000_vast": "takes no audio input yet: cable only its pitch and gate",
                "pvx_voice": "takes no audio input yet: leave Ext Audio uncabled"}


def _tidy(v):
    """Floats to 5 significant digits, for reading."""
    if isinstance(v, float):
        return float(f"{v:.5g}")
    if isinstance(v, list):
        return [_tidy(x) for x in v]
    if isinstance(v, dict):
        return {k: _tidy(x) for k, x in v.items()}
    return v


def _ports(ps):
    return ", ".join(f"{p['name']}({KIND.get(p['kind'], p['kind'])})" for p in ps) or "none"


MANUAL_PATCH = """PATCH STUDIO: a modular graph that plays with the take (the etude's "patch" field)

"patch": {"nodes": [{"id": 1, "module": {"type": "delay", "params": {"beats": 0.75}}},
                    {"id": 2, "module": {"type": "gendyn"}}],
          "cables": [{"source": {"kind": "lane_audio", "lane": 0}, "dest": {"kind": "node_in", "node_id": 1, "port": 0}},
                     {"source": {"kind": "node_out", "node_id": 1, "port": 0}, "dest": {"kind": "master_aux_return"}},
                     {"source": {"kind": "lane_pitch", "lane": 1}, "dest": {"kind": "node_in", "node_id": 2, "port": 0}},
                     {"source": {"kind": "lane_gate", "lane": 1}, "dest": {"kind": "node_in", "node_id": 2, "port": 1}},
                     {"source": {"kind": "node_out", "node_id": 2, "port": 0}, "dest": {"kind": "lane_audio_return", "lane": 1}}],
          "lane_return_modes": {"1": "replace"},
          "aux_gain": 0.8}

- A node is {"id": a whole number 1-999, "module": {"type": ..., settings}}, optional "bypassed": true and "run_mode"
  ("composition", the default, follows the transport; "free" runs on its own). manual("patch:<type>") prints a
  module's ports, numbered from 0, and all its settings with their defaults. Give only the settings you change: the
  rest keep those defaults.
- A cable runs from a source to a destination of the same kind: audio (a), cv (c), gate (g) or byte_bus (b).
  Sources: lane_audio (a lane's sound, before its insert and fader), lane_pitch, lane_vel (c) and lane_gate (g) (that
  lane's notes, so a lane's notes can play a module), automation_z, automation_roll, automation_feedback (c, the
  performance row), transport_clock, transport_reset, transport_run, transport_fill (g), tracker_byte_bus,
  shader_return (b), kit_audio (a), and node_out {"node_id", "port"}.
  Destinations: node_in {"node_id", "port"}; lane_audio_return {"lane"} (audio back into that lane: its insert,
  fader, pan and sends then apply); master_aux_return (audio straight into the master, at aux_gain 0-2);
  lane_pitch_mod (c), lane_gate_override (g) and lane_byte_bus (b) on a lane.
- lane_return_modes, per lane: auto (the default: a lane whose own audio feeds the graph is replaced by its return,
  otherwise the return is added to it), sum (always added) or replace (the return replaces the lane's own voice). A
  lane whose voice comes only from the graph still needs a machine and its notes; pick any, and set replace.
- At most 16 nodes and 48 cables. Each coda lane adds 2 nodes and 5-6 cables of its own.
- The instrument checks the graph and reports anything it refuses: read the error, fix it, and play again.
- More: doc:MODULAR_PATCH_STUDIO, and the module's own document where manual("patch:<type>") names one.

MODULES (type: label; inputs; outputs; a=audio c=cv g=gate b=byte_bus)
"""

MANUAL_SONG = """SONGS: sections played in a chain (the etude's "song" field)

{"bpm": 120, "loops": 1, "tail": 2,
 "lanes": [{"machine": "kick", "level": 0.8}, {"machine": "sub"}, {"machine": "chrd", "pan": 0.2}],
 "song": {"sections": [{"rows": 16, "notes": {"0": [[0, 36], [8, 36]], "1": [[0, 40]]}},
                       {"bars": 2, "rate": "OneX", "swing": 0.55, "automation": {"z": 0.6},
                        "notes": {"0": [[0, 36], [4, 36], [8, 36], [12, 36]], "1": [[0, 43]], "2": [[0, 60], [16, 64]]}}],
          "chain": [0, 0, 1, 0]}}

- The lanes say what plays (machine, role, params, level, pan, sends, insert); with "song" they hold no notes.
- A section holds the notes, by lane index, written as note lists OR compact grid shorthands (see manual("etude")).
  It may set its own rows (1-64) or bars, rate, swing and automation; otherwise the etude's apply. Up to 24 sections.
- COMPACT VARIATIONS ("base" & "drop"): a section may set "base": <earlier_section_index> and optional "drop": ["4", ...]
  to inherit another section's lanes and only override the lanes that change in "notes"! This lets you write dense 6-8 lane
  electro songs cleanly without running out of output tokens, while still writing genuinely distinct bars.
- "chain" is the order the sections play in: 1-64 entries; without it each section plays once, in order.
- "loops" repeats the whole chain, but only up to 60 s in all. A song can run up to 10 minutes: past a minute
  it plays its chain once, so its length comes from the chain you write.
- A piece over a minute needs at least 5 different sections (in compose mode), and at least half of its bars (16 rows each)
  must differ from one another in their notes (pitch or rhythm; the same notes louder, softer or shorter are the
  same bar). Nor may a passage of more than 4 bars and an eighth of the piece come back with the same notes:
  replaying the piece is not writing it, so a long return must change (other notes, another rhythm, a lane added
  or dropped). The room also keeps every long piece
  you have played: one that shares most of its bars with an earlier one is a revision of it, and a piece gets
  at most two revisions.
- The lanes' machines, knobs and mix are the same in every section. A note's "lock" changes knobs for that note, and
  a note's "machine" plays it on another machine, so sections can still differ in sound."""

MANUAL_MIX = """THE MIX BUSES (the etude's "mix" field): groups, shared returns, a room, resonators and ducking

{"mix": {"routes": {"0": "A", "1": "A", "2": "C", "3": "D"},     lane index -> group A-D; other lanes stay direct
         "A": {"level": 1, "balance": 0, "delay_send": 0, "fx_send": 0, "room_send": 0,
               "duck": {"depth": 0.6, "cycle": 1, "offset": 0},
               "ring": {"preset": "steel", "amount": 1, "transpose": 0},
               "insert_mix": 1},
         "B": {...}, "C": {...}, "D": {...},
         "delay": {"level": 1, "duck": {...}, "ring": {...}},       the shared delay return
         "echo": {"level": 1, "duck": {...}, "ring": {...}},        the shared Echo / BEND return
         "room": {"space": "tube", "level": 1, "duck": {...}, "ring": {...}}}}   the convolution room

- A group sums its lanes after their own fader and pan. A grouped lane uses the group's sends, not its own
  delay_send and fx_send. Level 0-2 (1 is unity), balance -1 to +1.
- room_send 0-1 sends a group to the convolution room. space: small (0.54 s), cavern (0.95 s), tube (1.4 s) or
  void (2.95 s, a long dark tail). Measured on a 4-lane piece: room_send 0.25 into the tube at room level 1 came
  back about 20 dB under the music, a faint halo. For a room you clearly hear, try 0.5-1 and room level 1.5-2. Give
  the take a "tail" of 2-4 s so the room can ring out.
- ring: eight tuned resonators that ring after each hit. steel (349-2787 Hz, a metal clang), brass (harmonics of
  174.6 Hz, short), glass (high and long, several seconds). transpose in semitones; amount 0-2. On percussion or
  short notes it turns clicks into pitched tones; on the room it puts the ringing only in the space.
- duck: rhythmic gain, synced to the beat, no sidechain needed. depth 0-1 (0.9 nearly silences the dip), cycle in
  beats (0.25 a sixteenth, 1 a quarter note, 4 a bar), offset 0-1 (0.5 puts the dip on the offbeat). A pad or bass
  group ducked on every quarter note pumps against the kick; a ducked room breathes.
- insert_mix 0-1 blends a strip's processed sound with its input (parallel processing).
Without "mix", every lane plays direct, as before.
Measured here: one perc hit sent fully to a void room (level 2) rang for about 2.5 s; glass at amount 2 rang about 1.5 s."""


MANUAL_FX = """EFFECTS AND ROUTING

On a lane:
- "delay_send" 0-1 feeds the stereo delay. "extra": {"delay_mode": "slapback"} or {"delay_mode": "long_ping_pong"}.
- "fx_send" 0-1 feeds the BEND (the effects return). Shape it with "extra": {"bender_params": {"shift_norm": 0-1,
  "feedback": 0-1, "decay": 0-1 (keep it at 0.62 or under), "freeze": false}}, and trim its return with
  "extra": {"instruments": {"echo": {"space_level": 0-4}}} (default 1).
- "insert": {"kind": "chorus" | "phaser" | "ring_mod" | "off", "mix": 0.5, "rate": 0.3, "depth": 0.5, "tone": 0.5}
  is a stereo effect on the lane itself, before its fader, pan and sends. All four settings are 0-1.

On the whole mix:
- "mix" (manual("mix")): route lanes into four groups with their own sends, a convolution room (small, cavern,
  tube, void), tuned resonators and beat-synced ducking.
- "extra": {"master_send": 0-1} sends the whole mix to the effects.
- Lane dynamics (compressor, drive, width and more per lane) and mastering: doc:LANE_DYNAMICS and doc:MASTERING; put
  their fields under "extra".

Through Patch Studio (manual("patch")): any lane's audio (source lane_audio) can run through modules (delay,
mn3209_chorus, drive, seance, dac_stage, crt_speaker, genesis_board, pickup_looper and the rest) and come back into a
lane (lane_audio_return, then that lane's insert, fader and sends apply) or go straight into the master
(master_aux_return, at aux_gain). A patch can also take a lane's notes (lane_pitch, lane_gate) to play its own
synthesis modules.

Stereo: see manual("stereo")."""


MANUAL_SEQUENCERS = """ODDBALL SEQUENCERS (built-in novelty generators via song_patch!)

Leviathan's Patch Studio includes ByteBusLab oddball sequencers that mutate pitch, ByteBus timbre, and counterphrases
LIVE across a 2+ minute track. Use song_patch(preset=..., target_lane=..., dream_lane=..., params={...}) right after
song_setup() — or pass a custom raw Patch Studio graph with song_patch(patch={...}).

FEATURED PRESETS (all validated & clocked to transport_clock):
0. "double_helix" & "kinetic_dream" (NEW in fa71ccb!):
   - "double_helix": Coupled 512-plate Double Helix sequencer emitting TWO interwoven Dorian strands a fifth apart:
     Pitch A -> target_lane, Pitch B -> dream_lane, Cursor -> lane_byte_bus! Params: turns (1-12), rotation (0-1),
     reach (0-1), coupling (0-1), stride (1-32), rate (1-16), root (46-60, 50=balanced around 0V), audio_mix (true/false).
   - "kinetic_dream": Kinetic Sculpture coupled blades (drive, coupling, damping, threshold, rate 1-16, root 46-60)
     driving target_lane Pitch + Blade ByteBus, while bb_dream memorizes its blade phrases and answers on dream_lane!
1. "namagiri_dream" (CLASSIC!):
   - bb_namagiri (Rogers-Ramanujan continued-fraction convergent sequencer) modulates target_lane's pitch (V/Oct) and
     ByteBus timbre; bb_dream (clocked counterphrase memory, auto=true) listens to Namagiri for 16 steps then answers on
     dream_lane with remembered/mutated counterphrases!
   - Key params: radius (0.6..0.97, higher=wilder orbits), angle_turns (0.0..1.0, e.g. 0.377, 0.433, 0.287),
     depth (4..24), root_midi (50..60, 60=0V neutral offset!), span_semi (5..19), thresh (0.0..0.4), auto (true).
2. "dream_echo":
   - bb_dream listens directly to YOUR composed notes on source_lane (lane_pitch + lane_gate) and answers on dream_lane
     16 steps later! Great for turning a single hand-written lead into a living two-voice conversation.
   - Params: auto (true), clock ("lane" or "transport").
3. "namagiri":
   - Standalone Rogers-Ramanujan sequencer driving target_lane pitch + ByteBus (and optional Delta CV to dream_lane).
4. "watchtower_dream":
   - Namagiri -> bb_watchtower (Enochian Watchtower tables 0-3, offset 0-255) -> target_lane + bb_dream -> dream_lane.
5. "sigil_dream":
   - Namagiri -> bb_sigil (Sigil Reader paths 0-7, reverse true/false) -> target_lane + bb_dream -> dream_lane.
6. "yarrow_kamea":
   - Namagiri + Dream + bb_yarrow (I-Ching oracle cast on Namagiri EOC) -> bb_kamea (magic-square harmonic synth voice,
     order 3-6, scan 0-1, morph 0-1, gain 0.15-0.35) summed cleanly into dream_lane!
7. "lattice_bindubba":
   - bb_lattice (4x4 XY Bindubba) clocked horizontally by transport_clock and vertically by source_lane (e.g. snare=2),
     feeding stepped CV to target_lane and slewed CV to dream_lane.
8. "wheel_counter":
   - bb_counter2 (N/D polymeter, e.g. n=5, d=16 or n=7, d=16) Carry -> bb_wheel (24-stage pseudo-loop) driving pitch &
     ByteBus modulation across two lanes.
9. "seance_ghost" / "cathedral_space":
   - Namagiri-masked Séance STFT spectral freeze/scramble or Cathedral FX cartridge on target_lane.

TIPS:
- lane_pitch_mod ADDS V/Oct to your written notes (root_midi=54, span_semi=12 adds -6..+6 semitones — musical and in-range!).
- Keep kick (lane 0) and bass (lane 1) rock-solid; patch oddball sequencers onto your mid/lead/pad/perc voices (lanes 4-7)!
- Counts as a distinct effect/modulation kind AND relaxes static bar-variety slightly (35% instead of 50%) so clean
  motifs fed into Namagiri & Dream can breathe and mutate organically!
"""

MANUAL_SOUNDTRACK = """HORROR SOUNDTRACK PACKS v1 (104.0 BPM, C Minor/Phrygian) & v2 (96.0 BPM, D Minor/Locrian — The Thing x Overlook!)

EIGHT RAVE + Stem-Split Horror machines are built straight into Leviathan's clip_lanes (all 48 kHz / 24-bit, comfort-LPF'd,
gain-staged so studio_kick still owns the peak ceiling!):

=== PACK v2 (BRAND NEW — 96.0 BPM, D Minor / D Locrian: The Thing x Overlook Bowed Strings x Linn/808 Ticks!) ===
1. "thing_drones" (4-bar = 10.0s glacial arctic/Overlook bowed-string & sub-wind drones — trigger ONCE on row 0; works 92-106 BPM):
   - clips 0-1: thing-overlook-bowed-drift-01/02; clip 2: overlook-bowed-slow2x (Penderecki half-speed swell); clip 3: arctic sub-wind drift
   - Example: {"4": [[0, 0, 102]]} or {"4": [[0, 2, 100]]} (level 0.45-0.58, pan -0.22..+0.22).
2. "thing_pulses" (EXACT 96.0 BPM — REQUIRES bpm=96! Morricone/Carpenter heartbeat bass & Polivoks horror synth pulses):
   - clip 0: heartbeat bass 2bar (rows 0 & 32); clip 1: stalk bass 4bar (row 0); clip 2: corridor arp 2bar (rows 0 & 32); clip 3: Polivoks creep 2bar (rows 0 & 32)
   - Example: {"7": [[0, 2, 106], [32, 3, 106]]} (level 0.48-0.62, pan -0.32 or +0.32).
3. "thing_stings" (1.6s Penderecki bowed-string & glass-cluster stings — use SPARSELY! Works 92-106 BPM):
   - clips 0-2: overlook-bowed-sting-01/02/03 -> [[48, 0, 96]] or [[16, 2, 94]] (delay_send 0.35).
4. "thing_drums" (EXACT 96.0 BPM — REQUIRES bpm=96! Analog Linn/808 slow horror grooves & KICK-FREE clockwork ticks!):
   - clip 0: heartbeat+ticks 2bar, clip 1: Linn/808 stalk 2bar, clip 2: KICK-FREE cavernous clockwork ticks & hollow rimshots 2bar (rows 0 & 32!)
   - clips 3-5: DrumSep isolated 96 BPM kick, snare, hats one-shots.

=== PACK v1 (104.0 BPM, C Minor / C Phrygian / Dies Irae: Carpenter x The Shining) ===
5. "horror_drones" (4-bar Overlook corridor drones — row 0; works 96-110 BPM): clips 0-1 corridor drift, 2-3 slow bowed strings.
6. "horror_pulses" (EXACT 104.0 BPM — REQUIRES bpm=104!): 0=8th bass 2bar, 1=16th bass 2bar, 2=stalk bass 4bar, 3=VHS arp 2bar, 4=dread ostinato 2bar.
7. "horror_stings" (1.4-1.8s Shining tritone chimes & whisper swell — works 96-110 BPM): clips 0-3, place sparsely.
8. "horror_drums" (EXACT 104.0 BPM — REQUIRES bpm=104!): 0=heartbeat, 1=pulse, 2=stalk4x4 (rows 0 & 32) + DrumSep one-shots 3-5.

HARMONIC PALETTES:
- Pack v2 D Minor / D Locrian (96 BPM): Bass MIDI 38-50: D2=38, Eb2=39, F2=41, G2=43, Ab2=44 (tritone!), A2=45, Bb2=46, C3=48, D3=50
- Pack v1 C Minor / Phrygian (104 BPM): Bass MIDI 36-48: C2=36, Db2=37, Eb2=39, F2=41, F#2=42 (tritone!), G2=43, Ab2=44, Bb2=46, C3=48
- Dies Irae motif: [62, 61, 62, 59] (D) or [60, 59, 60, 57] (C)
- Winning synth combos: "prism" + "vast" (pure 1982 Carpenter x Wendy Carlos!), "droid_feedback" + "chrd", "pvx2" (Polivoks), "ens", "west"
- Featured Patch Studio pairings: "double_helix", "kinetic_dream", "seance_ghost", "cathedral_space", "namagiri_dream"!
"""

MANUAL_HAND_PERCUSSION = """HAND PERCUSSION CRAFT GUIDE (PC 128 — REAL HUMAN HAND DRUMS, ZERO HIGH-PITCHED FM PINGING!)

NEVER put monotonous high-pitched fmperc (MIDI 60-72) on lane 3! Instead, build warm, breathing, human-hand percussion:

1. MAIN HAND DRUM (Lane 2 — auto-wired beater_impulse Drum Out -> bessel_membrane Center with 3x lane_vel CV!):
   - Velocity dynamically moves your hand across the drum head:
     * Heel-Tip Ghosts: vel 26-44, gate 0.12-0.16, MIDI 45-48 (muted center palm/heel touches on weak 16ths — the glue!)
     * Bass / Doum:     vel 74-94, gate 0.36-0.46, MIDI 44-47 (deep resonant center anchor)
     * Open Tones:      vel 80-96, gate 0.28-0.38, MIDI 49-52 (singing woody mid-skin melodic tones)
     * Crisp Slaps:     vel 108-124, gate 0.16-0.22, MIDI 53-56 (SPARINGLY: 1-3 accents per bar, NEVER every beat!)
   - Always achieve velocity span >= 65 (min_vel ~30, max_vel ~114) and keep MIDI in 44-56!
   - Vary base_hz (78-128 Hz) or hand_style per track in song_patch(..., params={"hand_style": "tumba"|"djembe"|"conga"|"quinto", "base_hz": 82..126})!

2. SECONDARY ORGANIC HAND PERCUSSION (Lane 3 — ZERO default fmperc! Pick one + use real per-step "lock"s!):
   - Buchla "west" LPG Hand Bongos / Woodblocks / Ceramic Udu (role="bongo", MIDI 39-53):
     params: {"0": 0.22, "1": 0.16, "2": 0.48, "3": 0.06, "4": 0.34, "5": 0.0, "6": 0.18, "7": 0.55} (keep P3 TzfmDepth<=0.08, P5 RingMix=0.0!)
     Per-step p-locks on P0 (VactrolDecay: 0.10-0.13 muted tap vs 0.24-0.38 open tone) & P7 (Strike: 0.38-0.65)!
     Example note: {"row": 6, "midi": 48, "vel": 62, "gate": 0.22, "lock": {"0": 0.12, "7": 0.42}}
   - Warm "anadrum" Talking Drum / Hand-Tom (role="toms", MIDI 42-52):
     params: {"0": 0.46, "1": 0.36, "2": 0.24, "3": 0.18, "4": 0.14, "5": 0.34, "6": 0.40, "7": 0.66}
     Per-step p-locks on P0 (Tune), P1 (Sweep), P2 (Decay), P3 (Noise), P5 (Tone) so hits bend & speak!
   - Brushed "air" Cabasa / Shekere Shaker (role="shaker", MIDI 48):
     params: {"0": 0.08, "1": 0.42, "2": 0.26, "3": 0.22} (STRICTLY P2 Cutoff < 0.34 -> 0.000% 6-7 kHz hiss!)
     Per-step p-locks on P0 (Decay: 0.05-0.11) & P2 (Cutoff: 0.22-0.31) + alternate vel 32-42 (pull) vs 72-86 (push)!
   - (If fmperc is EVER used intentionally for a sparse tuned clave: MIDI <= 54, Index <= 0.22, Decay <= 0.18, Tone <= 0.35, AND per-step p-locks!)

3. AUTHENTIC PHRASE SHAPES (SPACE + SYNCOPATION + 4-BAR CONVERSATION):
   - Afro-Cuban Tumbao: heel(0) . tip(2) . SLAP(4) . heel(8) . tip(10) . OPEN(14) . OPEN(15) (huge open space + beat-1 anticipation!)
   - Tresillo / Revolving Polyrhythm: step gaps [3, 3, 2, 3, 2, 3] cycling 5 strokes (bass -> ghost -> open -> ghost -> slap) across 64 rows!
   - 4-Bar Conversation: Bars 1 & 3 state the sparse groove; Bar 2 answers with low tumba or west bongo/udu reply; Bar 4 adds a hand-drum turnaround!
"""


def manual(topic=""):
    topic = (topic or "").strip()
    ms = machines()
    if topic in ("", "index", "help"):
        return ("THE MANUAL. Topics: etude (the format you play in) · machines (all the sound machines) · <machine slug> "
                "(one machine's parameters) · hand_percussion (PC 128 real human hand-drum craft: Tumbao, Djembe, West LPG bongos, Air cabasa!) · "
                "soundtrack (Carpenter x Shining Horror RAVE Pack!) · "
                "sequencers (Double Helix, Kinetic, Shield, Parametron, Namagiri, Dream, Watchtower, Sigil, Yarrow+Kamea, Lattice, Wheel!) · "
                "stereo (placing voices left and right) · pack (the 16 samples) · quirks · limits · enums · fx · morph · optical · "
                "controls (control groups) · controls:<group> · patch (Patch Studio: modules and cables) · "
                "patch:<type> (one module) · song (sections and a chain) · mix (groups, a room, resonators, ducking) · writing (the project guide) · "
                "docs (other documents) · doc:<NAME> (a long one in parts: doc:<NAME>@6000)")
    if topic in ("hand_percussion", "hand", "percussion", "drums", "tumbao", "conga", "djembe"):
        return MANUAL_HAND_PERCUSSION
    if topic in ("soundtrack", "horror", "carpenter", "shining"):
        return MANUAL_SOUNDTRACK
    if topic in ("sequencers", "seq", "namagiri", "dream", "oddball"):
        return MANUAL_SEQUENCERS
    if topic == "etude":
        return MANUAL_ETUDE
    if topic == "stereo":
        return MANUAL_STEREO
    if topic == "song":
        return MANUAL_SONG
    if topic == "mix":
        return MANUAL_MIX
    if topic == "fx":
        return MANUAL_FX + "\n\nLANE INSERTS (catalog)\n" + json.dumps(catalog("fx").get("fx"), indent=1)
    if topic == "patch":
        lines, seen = [], set()
        for m in patch_catalog()["modules"]:
            if m["type"] in seen:
                continue
            seen.add(m["type"])
            n = sum(1 for x in patch_catalog()["modules"] if x["type"] == m["type"])
            label = m["label"].split(" · ")[0] + (f" ({n} sources: patch:{m['type']})" if n > 1 else "")
            lines.append(f"{m['type']}: {label}; in {_ports(m['inputs'])}; out {_ports(m['outputs'])}"
                         + (f" [{PATCH_LIMITS[m['type']]}]" if m["type"] in PATCH_LIMITS else ""))
        return MANUAL_PATCH + "\n".join(lines)
    if topic.startswith("patch:"):
        t = topic[6:].strip()
        ms_ = [m for m in patch_catalog()["modules"] if m["type"] == t]
        if not ms_:
            return f"no module type {t!r}; see manual(\"patch\")"
        m = ms_[0]
        num = lambda ps: "; ".join(f"{i} {p['name']} ({p['kind']})" for i, p in enumerate(ps)) or "none"
        docs_ = CLONE / "docs"
        key = t.split("_")[0].lower()
        named = sorted(p.stem for p in docs_.glob("*.md") if key in p.stem.lower().split("_"))
        text = (f"{t}: {m['label']} ({m['group']})" + (f" [{PATCH_LIMITS[t]}]" if t in PATCH_LIMITS else "")
                + f"\ninputs: {num(m['inputs'])}\noutputs: {num(m['outputs'])}\n"
                f"settings, as the palette adds it (give only what you change):\n{json.dumps(_tidy(m['module']))}")
        if len(ms_) > 1:
            text += "\nother versions in the palette:\n" + "\n".join(f"- {x['label']}: {json.dumps(_tidy(x['module']))}" for x in ms_[1:])
        return text[:7000] + ("\nsee " + ", ".join(f"doc:{d}" for d in named) if named else "") + "; doc:MODULAR_PATCH_STUDIO"
    if topic == "machines":
        return "MACHINES (slug: name; parameters 0-7, coda 0-16)\n" + "\n".join(
            f"{m['slug']}: {m['name']}; " + ", ".join(p["label"] for p in m["params"]) for m in ms.values())
    if topic in ms:
        m = ms[topic]
        text = f"{m['slug']} ({m['name']}, badge {m['badge']}, id {m['id']})\n" + "\n".join(
            f"  {p['idx']} {p['label']}: default {p['default']:.2f}" for p in m["params"])
        about = m.get("about") if isinstance(m.get("about"), str) else None     # in full: the coda's runs past 1500
        extra = {k: v for k, v in m.items() if k not in ("slug", "name", "badge", "id", "params") + (("about",) if about else ())}
        return text + (f"\n{about}" if about else "") + ("\n" + json.dumps(extra)[:1500] if extra else "")
    if topic == "pack":
        rows = [json.loads(l) for l in PACK_INFO.read_text().splitlines() if l.strip()]
        p14 = _pack_data("14k")["banks"]
        return (
            'SAMPLE PACKS (play on a "smpl" lane with {"row": r, "bank": n}):\n'
            '1) "pack": "14k" (RECOMMENDED for composing — 32 kHz / 14 kHz-cap Musika Breaks + Archive Riff + RAVE):\n'
            + "\n".join(f"  bank {i}: {b['name']} ({b['frame_count'] / b['original_sr']:.2f} s @ {b['original_sr']} Hz)"
                        for i, b in enumerate(p14))
            + '\n2) "pack": true (legacy 16-sample duet pack):\n'
            + "\n".join(
                f"  bank {i}: {r['file']} ({r['kind']}, {r['frames'] / r['sample_rate']:.2f} s"
                + (f", {r['fundamental_hz']:.0f} Hz, midi {r['nearest_midi_note']}" if r.get("fundamental_hz") else "") + ")"
                for i, r in enumerate(rows))
        )
    if topic in ("quirks", "limits", "enums", "fx", "morph", "optical"):
        d = catalog(topic)
        v = d.get(topic, d)
        return topic.upper() + "\n" + ("\n".join("- " + q for q in v) if isinstance(v, list) and all(isinstance(q, str) for q in v)
                                      else json.dumps(v, indent=1))[:6000]
    if topic.startswith("controls"):
        cs = catalog("controls")["controls"]
        if ":" not in topic:
            groups = {}
            for c in cs:
                groups[c["group"]] = groups.get(c["group"], 0) + 1
            return "CONTROL GROUPS (ask controls:<group>)\n" + ", ".join(f"{g} ({n})" for g, n in groups.items())
        g = topic.split(":", 1)[1].strip()
        rows = [c for c in cs if c["group"] == g]
        if not rows:
            return f"no control group {g!r}"
        return f"CONTROLS in {g}\n" + "\n".join(
            f"  {c['id_hex']} {c['key']}: {c['name']}, {c['min']}..{c['max']} {c.get('unit', '')}, default {c['default']}" for c in rows)[:6000]
    docs = CLONE / "docs"
    if topic == "writing":
        return (docs / "WRITING_PROJECTS.md").read_text()[:7200]
    if topic == "docs":
        return "DOCUMENTS (ask doc:<NAME>)\n" + ", ".join(sorted(p.stem for p in docs.glob("*.md")))
    if topic.startswith("doc:"):
        name, _, at = topic[4:].strip().partition("@")
        name = name.strip().removesuffix(".md")
        p = docs / f"{name}.md"
        if "/" in name or ".." in name or not p.is_file():
            return f"no document {name!r}; see manual(\"docs\")"
        t = p.read_text()
        start = int(at) if at.strip().isdigit() else 0
        part = t[start:start + 6000]
        more = (f"\n[characters {start}-{start + len(part)} of {len(t)}; the next part: doc:{name}@{start + 6000}]"
                if start + 6000 < len(t) else (f"\n[the end; characters {start}-{len(t)}]" if start else ""))
        return part + more
    return f"no manual topic {topic!r}. " + manual("")


if __name__ == "__main__":
    if sys.argv[1] == "manual":
        print(manual(sys.argv[2] if len(sys.argv) > 2 else ""))
    else:
        print(json.dumps(render(json.loads(Path(sys.argv[2]).read_text()), sys.argv[3]), indent=1))


def form(spec, notes_only=False):
    """The bars of a take as played, for the room's checks on repetition: (seconds of one pass, bar keys in playing
    order, distinct sections). A bar is 16 rows of one section. Its key is every lane's notes in it, so a bar played
    again with only a new swing or automation is the same bar; bars with no notes are left out. With notes_only a
    note is only its row and pitch (and sample), so a bar played again louder, softer or shorter is the same bar.
    Raises Bad as build would."""
    spec = _normalize_spec(spec)
    lanes = spec.get("lanes") or []
    slugs = [l.get("machine") if isinstance(l, dict) else None for l in lanes]
    _, kick_i_nov, _, _, _, _ = _infer_roles(lanes)
    rows, rate, bpm = spec.get("rows", 16), spec.get("rate", "OneX"), float(spec.get("bpm", 120))
    if spec.get("song") is None:
        secs = [{"rows": rows, "rate": rate, "notes": {str(i): (l.get("notes") or []) for i, l in enumerate(lanes)
                                                        if isinstance(l, dict)},
                 "automation": spec.get("automation"), "swing": spec.get("swing")}]
        chain = [0]
    else:
        secs, chain = _song(spec["song"], rows, rate)
    def row_of(n):
        return n.get("row") if isinstance(n, dict) else (n[0] if isinstance(n, list) and n else None)
    def moved(n, d):
        if isinstance(n, dict):
            n = {k: v for k, v in n.items() if k in ("row", "midi", "clip", "machine", "bank", "slice")} if notes_only else n
            return {**n, "row": n["row"] - d}
        return [n[0] - d, *n[1:2 if notes_only else None]]
    bars_of, sec_keys = [], []
    for sec in secs:
        r = int(sec["rows"])
        notes = {}
        for k, v in (sec.get("notes") or {}).items():
            ki = int(k) if str(k).isdigit() else -1
            slug = slugs[ki] if 0 <= ki < len(slugs) else None
            notes[str(k)] = _expand_notes(v, r, slug=slug, is_kick=(ki == kick_i_nov))
        setting = [sec.get("rate", rate), sec.get("swing"), sec.get("automation")]
        sec_keys.append(json.dumps([setting, notes], sort_keys=True))
        bars = []
        for b in range(0, r, 16):
            inbar = {k: sorted((json.dumps(moved(n, b), sort_keys=True) for n in v
                                if isinstance(row_of(n), (int, float)) and b <= row_of(n) < min(b + 16, r)))
                     for k, v in sorted(notes.items()) if isinstance(v, list)}
            inbar = {k: v for k, v in inbar.items() if v}
            bars.append(hashlib.sha1(json.dumps([min(16, r - b), inbar]).encode()).hexdigest()[:12]
                        if inbar else None)
        bars_of.append(bars)
    seconds = sum(int(secs[c]["rows"]) * 0.25 / RATES.get(secs[c].get("rate", rate), 1.0) * 60 / bpm for c in chain)
    played = [k for c in chain for k in bars_of[c] if k]
    return seconds, played, len({sec_keys[c] for c in chain})


def structure_audit(spec, mode="electro", profile=None):
    """Pre-render anti-drone & Round 3 / Horror Soundtrack / declarative SessionProfile structural audit.
    Returns a dict of concrete metrics plus 'errors' (list of actionable fix strings)."""
    spec = _normalize_spec(spec)
    lanes = spec.get("lanes") or []
    slugs = [l.get("machine") if isinstance(l, dict) else None for l in lanes]
    is_prof = isinstance(profile, dict)
    is_st = (mode == "soundtrack") and not is_prof
    is_ov = (mode == "overlook") and not is_prof
    is_bq = (mode == "bassqueen") and not is_prof
    is_ph = (mode == "perlon_horror") and not is_prof
    is_rm = (mode == "rominimal") and not is_prof
    is_wr = (mode == "white_rooms") and not is_prof
    is_hl = (mode == "horror_luciano") and not is_prof
    is_eh = (mode == "electro_horror") and not is_prof
    is_cb = (mode == "carte_blanche") and not is_prof
    is_bp = (mode == "booka_perlon") and not is_prof
    has_horror = any(s in HORROR_KITS for s in slugs)
    roles, kick_i, bass_i, snare_i, hats_i, mid_is = _infer_roles(lanes)
    rows_def, rate_def, bpm = int(spec.get("rows", 16)), spec.get("rate", "OneX"), float(spec.get("bpm", 120))
    if spec.get("song") is None:
        secs = [{"rows": rows_def, "rate": rate_def,
                 "notes": {str(i): (l.get("notes") or []) for i, l in enumerate(lanes) if isinstance(l, dict)}}]
        chain = [0]
    else:
        secs, chain = _song(spec["song"], rows_def, rate_def)

    expanded_secs = []
    for sec in secs:
        r = int(sec["rows"])
        ev = {}
        for k, raw in (sec.get("notes") or {}).items():
            if not str(k).isdigit():
                continue
            ki = int(k)
            if 0 <= ki < len(slugs):
                ev[ki] = _expand_notes(raw, r, slug=slugs[ki], is_kick=(ki == kick_i))
        expanded_secs.append((r, sec.get("rate", rate_def), ev))

    seconds = sum(expanded_secs[c][0] * 0.25 / RATES.get(expanded_secs[c][1], 1.0) * 60 / bpm for c in chain)
    lane_hits = [0] * len(lanes)
    kick_secs = 0
    bass_total, kb_overlap = 0, 0
    kb_clash_examples = []
    mid_pair_total, mid_pair_overlap = 0, 0
    hat_clips = set()
    hat_vels = []
    hat_flat_secs = 0
    hat_active_secs = 0
    melodic_total, melodic_shrill = 0, 0
    double_time_kicks = []
    eh_kick_total, eh_kick_syncopated = 0, 0

    def _note_info(n, slug):
        has_lock = False
        if isinstance(n, list):
            row = int(n[0])
            midi = int(n[1]) if len(n) > 1 else 60
            vel = n[2] if len(n) > 2 else 100
        else:
            row = int(n["row"])
            midi = int(n.get("clip", n.get("midi", 0 if slug in STUDIO_KITS else 60)))
            vel = n.get("vel", n.get("velocity", 100))
            has_lock = bool(n.get("lock"))
        if isinstance(vel, float) and 0 < vel <= 1:
            vel = round(vel * 127)
        return row, midi, int(vel), has_lock

    lane_midis = [[] for _ in range(len(lanes))]
    lane_vels = [[] for _ in range(len(lanes))]
    lane_locks = [0] * len(lanes)

    for c in chain:
        r, _, ev = expanded_secs[c]
        sec_rows = {}
        for li, notes in ev.items():
            infos = [_note_info(n, slugs[li]) for n in notes]
            lane_hits[li] += len(infos)
            sec_rows[li] = {x[0] for x in infos}
            for _, m, v, hl in infos:
                lane_midis[li].append(m)
                lane_vels[li].append(v)
                if hl:
                    lane_locks[li] += 1
            if li in mid_is and slugs[li] not in HORROR_KITS:
                melodic_total += len(infos)
                melodic_shrill += sum(1 for _, m, _, _ in infos if m >= 73)
            if li == hats_i and infos:
                hat_active_secs += 1
                n_clips = len(STUDIO_KITS[slugs[li]]["clips"]) if slugs[li] in STUDIO_KITS else 128
                for _, m, v, _ in infos:
                    hat_clips.add(m % n_clips if slugs[li] in STUDIO_KITS else m)
                    hat_vels.append(v)
                rows_sorted = tuple(sorted(x[0] for x in infos))
                vels_here = [x[2] for x in infos]
                straight_8th = tuple(range(0, r, 4))
                straight_16th = tuple(range(0, r, 2))
                if rows_sorted in (straight_8th, straight_16th) and (max(vels_here) - min(vels_here) < 25):
                    hat_flat_secs += 1
        if kick_i is not None:
            min_k = max(2, r // 16)
            k_rows = sorted(sec_rows.get(kick_i, ()))
            if len(k_rows) >= min_k:
                kick_secs += 1
            if (is_rm or is_wr or is_hl or is_eh or is_bp or is_prof) and len(k_rows) >= 2:
                if is_prof:
                    raw_kg = profile.get("kick_min_gap", 1.0)
                    k_min_gap = 0 if (not raw_kg or float(raw_kg) <= 0) else (int(round(float(raw_kg) * 4.0)) if float(raw_kg) <= 2.0 else int(round(float(raw_kg))))
                else:
                    k_min_gap = 3 if is_eh else 4
                if k_min_gap > 0:
                    for a, b in zip(k_rows, k_rows[1:]):
                        if (b - a) < k_min_gap and len(double_time_kicks) < 4:
                            double_time_kicks.append(f"sec {c} rows {a}->{b}")
                    if (r - k_rows[-1] + k_rows[0]) < k_min_gap and len(double_time_kicks) < 4:
                        double_time_kicks.append(f"sec {c} wrap {k_rows[-1]}->{k_rows[0]}")
            if is_eh and k_rows:
                eh_kick_total += len(k_rows)
                eh_kick_syncopated += sum(1 for kr in k_rows if (kr % 4) != 0)
        if kick_i is not None and bass_i is not None:
            k_r = sec_rows.get(kick_i, set())
            b_r = sec_rows.get(bass_i, set())
            bass_total += len(b_r)
            ov = sorted(k_r & b_r)
            kb_overlap += len(ov)
            if ov and len(kb_clash_examples) < 4:
                kb_clash_examples.append(f"sec {c} rows {ov[:6]}")
        if len(mid_is) >= 2:
            for a_idx in range(len(mid_is)):
                for b_idx in range(a_idx + 1, len(mid_is)):
                    if slugs[mid_is[a_idx]] in HORROR_KITS or slugs[mid_is[b_idx]] in HORROR_KITS:
                        continue
                    ra = sec_rows.get(mid_is[a_idx], set())
                    rb = sec_rows.get(mid_is[b_idx], set())
                    if ra and rb:
                        mid_pair_total += min(len(ra), len(rb))
                        mid_pair_overlap += len(ra & rb)

    total_hits = sum(lane_hits)
    active_lanes = sum(1 for h in lane_hits if h > 0)
    notes_per_s = round(total_hits / max(seconds, 1e-3), 2)
    kick_pct = round(100.0 * kick_secs / max(1, len(chain)), 1)
    kb_ov_pct = round(100.0 * kb_overlap / max(1, bass_total), 1)
    mid_ov_pct = round(100.0 * mid_pair_overlap / max(1, mid_pair_total), 1)
    hat_vel_spread = (max(hat_vels) - min(hat_vels)) if hat_vels else 0

    pan_bad = []
    low_pan_bad = []
    lvl_sum = 0.0
    for i, ln in enumerate(lanes):
        if not isinstance(ln, dict):
            continue
        lvl_sum += float(ln.get("level", 0.7))
        pan = float(ln.get("pan", 0.0))
        if abs(pan) > 0.41:
            pan_bad.append((i, pan))
        if roles[i] in ("kick", "bass") and abs(pan) > 0.05:
            low_pan_bad.append((i, roles[i], pan))

    errors = []
    if is_prof:
        bpm_lo, bpm_hi = float(profile["bpm_range"][0]), float(profile["bpm_range"][1])
        sw_lo, sw_hi = float(profile["swing_range"][0]), float(profile["swing_range"][1])
        if not (bpm_lo <= bpm <= bpm_hi):
            errors.append(f"bpm={bpm:g} is outside {profile.get('name', 'profile')} tempo range ({bpm_lo:g}-{bpm_hi:g} BPM)")
        sw0 = spec.get("swing")
        if sw0 is None or not (sw_lo <= float(sw0) <= sw_hi):
            errors.append(f"swing={sw0} must be serialized in {sw_lo:.3f}-{sw_hi:.3f} for {profile.get('name', 'profile')}!")
    elif is_st:
        if not (92.0 <= bpm <= 110.0):
            errors.append(f"bpm={bpm:g} is outside the horror soundtrack tempo range (92-110 BPM; use 96.0 BPM for Pack v2 thing_* loops or 104.0 BPM for Pack v1 horror_* loops!)")
        if not has_horror:
            errors.append('soundtrack mode requires at least 1 Horror RAVE Pack lane ("thing_drones", "thing_pulses", "thing_stings", "thing_drums", or "horror_drones/pulses/stings/drums") — see manual("soundtrack")!')
        v1_locked = sorted({s for s in slugs if s in HORROR_V1_104_LOCKED})
        v2_locked = sorted({s for s in slugs if s in HORROR_V2_96_LOCKED})
        if v1_locked and abs(bpm - 104.0) > 0.1:
            errors.append(f"bpm={bpm:g} does not match the native 104.0 BPM grid of {v1_locked} — set bpm=104 so Pack v1 rhythmic loops lock tightly with studio_kick!")
        if v2_locked and abs(bpm - 96.0) > 0.1:
            errors.append(f"bpm={bpm:g} does not match the native 96.0 BPM grid of {v2_locked} — set bpm=96 so Pack v2 The Thing rhythmic loops lock tightly with studio_kick!")
    elif is_ov:
        if not (96.0 <= bpm <= 112.0):
            errors.append(f"bpm={bpm:g} is outside the Overlook 1138 tempo range (96-112 BPM; 100/104/108 BPM sweet spot — slow pulsing dread & funeral-march weight!)")
    elif is_bq:
        if not (123.0 <= bpm <= 127.0):
            errors.append(f"bpm={bpm:g} is outside the Bassqueen 1138 early-Minus minimal tech-house tempo range (123-127 BPM; 124/125/126 BPM sweet spot!)")
    elif is_ph:
        if not (120.0 <= bpm <= 126.0):
            errors.append(f"bpm={bpm:g} is outside the Perlon Horror (Markus Nikolai x Narcotic Syntax) tempo range (120-126 BPM; 120/122/123/124/125 BPM sweet spot!)")
    elif is_rm:
        if not (120.5 <= bpm <= 126.0):
            errors.append(f"bpm={bpm:g} is outside the Early Perlon x Rominimal tempo range (120.5-126.0 BPM; 121/122/123/124/125 BPM sweet spot!)")
    elif is_wr:
        if not (124.0 <= bpm <= 128.0):
            errors.append(f"bpm={bpm:g} is outside the White Rooms Booka Shade x Horror tempo range (124.0-128.0 BPM; 124/125/126/127.5 BPM sweet spot!)")
    elif is_hl:
        if not (123.0 <= bpm <= 127.0):
            errors.append(f"bpm={bpm:g} is outside the Horror x Luciano playful minimal-tech tempo range (123.0-127.0 BPM; 123.5/124/124.5/125.5/126.5 BPM sweet spot!)")
    elif is_eh:
        if not (127.0 <= bpm <= 135.0):
            errors.append(f"bpm={bpm:g} is outside the True School Electro x Horror tempo range (127.0-135.0 BPM; 127.5/128/129/131/134.5 BPM sweet spot!)")
        sw0 = spec.get("swing")
        if sw0 is not None and not (0.500 <= float(sw0) <= 0.524):
            errors.append(f"swing={sw0} is outside the taut robotic True School Electro range (0.500-0.524)!")
    elif is_cb:
        if not (68.0 <= bpm <= 155.0):
            errors.append(f"bpm={bpm:g} is outside the Session 71 Carte Blanche tempo range (68.0-155.0 BPM)")
        sw0 = spec.get("swing")
        if sw0 is not None and not (0.500 <= float(sw0) <= 0.620):
            errors.append(f"swing={sw0} is outside 0.500-0.620")
    elif is_bp:
        if not (121.0 <= bpm <= 127.0):
            errors.append(f"bpm={bpm:g} is outside the Session 73 Booka Shade x Perlon tempo range (121.0-127.0 BPM)")
        sw0 = spec.get("swing")
        if sw0 is None or not (0.548 <= float(sw0) <= 0.576):
            errors.append(f"swing={sw0} must be serialized in 0.548-0.576 (Booka Shade tight pocket 0.548-0.558 / Perlon drunken pocket 0.560-0.576)!")
    elif not (112.0 <= bpm <= 152.0):
        errors.append(f"bpm={bpm:g} is outside the functional electro/club tempo range (112-152 BPM); no sluggish ambient drones")
    if active_lanes < 5:
        errors.append(f"only {active_lanes} active lanes; a full piece needs at least 5 active lanes (kick, bass, snare/perc, hats, and >=2 melodic/mid voices)")
    if kick_i is None:
        errors.append('missing a kick lane: put {"machine": "anadrum", "role": "kick", "level": 0.88, "pan": 0.0} or "kick" on lane 0')
    elif kick_pct < (float(profile.get("kick_pct_min", 58.0)) if is_prof else (50.0 if is_cb else (58.0 if is_bp else (55.0 if (is_st or is_ov) else 65.0)))):
        need_kp = int(profile.get("kick_pct_min", 58.0)) if is_prof else (50 if is_cb else (58 if is_bp else (55 if (is_st or is_ov) else 65)))
        errors.append(f"kick spine is present in only {kick_pct:.0f}% of chain sections (need >={need_kp}% with >=4 kicks per 4-bar section; keep breakdowns atmospheric but purposeful)")
    if bass_i is None:
        errors.append('missing a bass lane: include a dedicated bass voice (e.g. "fm4", "bass", or "sub", or set "role": "bass") at pan 0.0')
    has_horror_drums = any(s in ("horror_drums", "thing_drums") for s in slugs)
    perc_lanes = [i for i, r in enumerate(roles) if r in ("snare", "toms", "hats") and i != kick_i]
    if is_prof:
        bpm_lo, bpm_hi = float(profile["bpm_range"][0]), float(profile["bpm_range"][1])
        sw_lo, sw_hi = float(profile["swing_range"][0]), float(profile["swing_range"][1])
        if not (bpm_lo <= bpm <= bpm_hi):
            errors.append(f"bpm={bpm:g} is outside {profile.get('name', 'profile')} tempo range ({bpm_lo:g}-{bpm_hi:g} BPM)")
        sw0 = spec.get("swing")
        if sw0 is None or not (sw_lo <= float(sw0) <= sw_hi):
            errors.append(f"swing={sw0} must be serialized in {sw_lo:.3f}-{sw_hi:.3f} for {profile.get('name', 'profile')}!")
    elif is_st:
        if hats_i is None and not has_horror_drums:
            errors.append('missing a percussion/hat lane: use "anadrum", "fmperc", or "horror_drums"/"thing_drums"')
        if snare_i is None and not any(r == "toms" for r in roles) and not has_horror_drums:
            errors.append('missing a snare/backbeat lane: include "anadrum", "fmperc", or "studio_snare"')
    else:
        # PC 101 (Word of the Day: NEW DRUMS — native congas/toms/claves/rims, ZERO aliased hi-hats!)
        for i, ln in enumerate(lanes):
            if not isinstance(ln, dict):
                continue
            m = ln.get("machine")
            if m in ("studio_hats", "horror_drums", "thing_drums"):
                errors.append(f'lane {i} ({m}): retired hi-hat/RAVE drum loops — use native drum synths instead ("anadrum" congas/toms, "fmperc" woodblocks/claves, "perc" Modes 0-2, or bessel_membrane via song_patch conga_lane)!')
            if m == "perc":
                ps = ln.get("params") or {}
                mode_v = ps.get("Mode", ps.get("mode", ps.get("1", 0.10))) if isinstance(ps, dict) else (ps[1] if isinstance(ps, list) and len(ps) > 1 else 0.10)
                snap_v = ps.get("Snappy", ps.get("snappy", ps.get("3", 0.55))) if isinstance(ps, dict) else (ps[3] if isinstance(ps, list) and len(ps) > 3 else 0.55)
                if float(mode_v) >= 0.75:
                    errors.append(f'lane {i} (perc): Mode={mode_v} (>=0.75 metallic hi-hat/cymbal) is BANNED! Use Mode 0 (<0.25 tom/snare, Snappy<=0.30), Mode 1 (0.25..0.50 warm clap), or Mode 2 (0.50..0.75 woody rim/clave).')
                elif float(mode_v) < 0.25 and float(snap_v) > 0.35:
                    errors.append(f'lane {i} (perc Mode 0): Snappy={snap_v} (>0.35); set Snappy<=0.30 for warm woody tom/snare with zero metallic buzz!')
        if len(perc_lanes) < 2:
            errors.append(f'only {len(perc_lanes)} non-kick percussion lane(s); include >=2 native drum/conga/tom voices ("anadrum", "fmperc", "perc" Modes 0-2, or bessel_membrane congas) instead of hi-hats!')
    if len(mid_is) < 2:
        errors.append(f"only {len(mid_is)} melodic/midrange voice(s); include at least 2 contrasting mid/lead/pad voices")
    if double_time_kicks:
        if is_eh:
            errors.append(f"NO DOUBLE-TIME KICK GALLOPS: kick step gap < 3 steps at {'; '.join(double_time_kicks)} — use true-school broken-beat 808 electro kicks (min gap >=3, e.g. [0, 6, 10] or [0, 3, 10] per bar!)")
        else:
            errors.append(f"NO DOUBLE-TIME KICKS: kick step gap < 4 steps at {'; '.join(double_time_kicks)} — keep a clean 4/4 pocket with minimum >=4 steps between kicks (no 16th/8th kick rolls!)")
    if is_eh and eh_kick_total >= 8 and (100.0 * eh_kick_syncopated / eh_kick_total) < 20.0:
        errors.append(f"BROKEN-BEAT ELECTRO KICK REQUIRED (NO 4-ON-THE-FLOOR!): only {100.0 * eh_kick_syncopated / eh_kick_total:.0f}% of kicks are syncopated off-grid — build true-school Detroit/Miami 808 electro patterns like [0, 6, 10, 16, 22, 26, 32, 38, 42, 48, 54, 58] or [0, 3, 10, 16, 19, 26, ...] with crisp 2/4 backbeat snaps on rows [4, 12, 20, 28, 36, 44, 52, 60]!")
    if is_rm or is_wr or is_hl or is_eh or is_cb or is_bp or is_prof:
        for i, ln in enumerate(lanes):
            if isinstance(ln, dict) and ln.get("machine") == "perc":
                errors.append(f'lane {i} (perc): banned — use dynamic bessel_membrane hand drums ("anadrum" role="toms"), Buchla "west" LPG bongos/udu, "anadrum" talking drum, or brushed "air" cabasa shaker!')

    # PC 128 (Hand Percussion Craft Upgrades A-D): retire monotonous high-pitched fmperc pinging,
    # require dynamic lane_vel bessel_membrane wiring (base_hz <= 135, Drum Out port 0, Strike R CV),
    # and require real velocity dynamics (>= 55 span) & per-step p-locks on organic hand percussion!
    if not is_st:
        ps_spec = spec.get("patch") if isinstance(spec.get("patch"), dict) else {}
        ps_nodes = ps_spec.get("nodes") or []
        ps_cables = ps_spec.get("cables") or []
        bm_ids = {}
        bi_ids = set()
        for nd in ps_nodes:
            if not isinstance(nd, dict):
                continue
            mod = nd.get("module") or {}
            mtype = mod.get("type")
            nid = nd.get("id")
            if mtype == "bessel_membrane":
                bm_ids[nid] = mod
                bhz = float(mod.get("base_hz", 112.0))
                sw_v = float((mod.get("params") or {}).get("snare_wire", 0.0))
                if bhz > 135.0:
                    errors.append(f'bessel_membrane node {nid}: base_hz={bhz:g} Hz (> 135 Hz) — tune to real hand-drum range 78-128 Hz (tumba/djembe 82-98, conga/quinto 105-128)!')
                if sw_v != 0.0:
                    errors.append(f'bessel_membrane node {nid}: snare_wire={sw_v} must be 0.0!')
            elif mtype == "beater_impulse":
                bi_ids.add(nid)
        bessel_lanes = set()
        bm_has_vel_strike = {nid: False for nid in bm_ids}
        bm_bad_click_spike = set()
        for cb in ps_cables:
            if not isinstance(cb, dict):
                continue
            src, dst = cb.get("source") or {}, cb.get("dest") or {}
            if src.get("kind") == "node_out" and src.get("node_id") in bm_ids and dst.get("kind") == "lane_audio_return":
                bessel_lanes.add(dst.get("lane"))
            if src.get("kind") == "lane_vel" and dst.get("kind") == "node_in" and dst.get("node_id") in bm_ids and dst.get("port") == 3:
                bm_has_vel_strike[dst.get("node_id")] = True
            if src.get("kind") == "node_out" and src.get("node_id") in bi_ids and src.get("port") == 1 and dst.get("kind") == "node_in" and dst.get("node_id") in bm_ids and dst.get("port") == 0:
                bm_bad_click_spike.add(dst.get("node_id"))
        for nid in sorted(bm_bad_click_spike):
            errors.append(f'bessel_membrane node {nid}: excited by beater_impulse port 1 (Click Spike) — use port 0 (Drum Out) via song_patch(...) for warm fleshy hand drum strikes!')
        for nid, has_vs in bm_has_vel_strike.items():
            if not has_vs:
                errors.append(f'bessel_membrane node {nid}: missing lane_vel -> Strike R (port 3) cable — use song_patch(...) so soft velocities play palm/heel and hard hits play edge slap!')

        def _param_val(ln, idx_k, name_k, default_v):
            ps = ln.get("params") or {}
            if isinstance(ps, dict):
                for k in (name_k, name_k.lower(), str(idx_k)):
                    if k in ps:
                        return float(ps[k])
            elif isinstance(ps, list) and len(ps) > idx_k:
                return float(ps[idx_k])
            return default_v

        for i, ln in enumerate(lanes):
            if not isinstance(ln, dict):
                continue
            m = ln.get("machine")
            if m == "fmperc" and lane_midis[i]:
                ms_sorted = sorted(lane_midis[i])
                med_m = ms_sorted[len(ms_sorted) // 2]
                idx_v = _param_val(ln, 2, "Index", 0.35)
                dec_v = _param_val(ln, 3, "Decay", 0.35)
                ton_v = _param_val(ln, 5, "Tone", 0.50)
                if med_m > 54:
                    errors.append(f'lane {i} (fmperc): median MIDI {med_m} > 54 (PC 128: NO high-pitched monotonous FM pinging! Replace L3 with Buchla "west" LPG bongos/udu, "anadrum" talking drum, or brushed "air" cabasa — or keep sparse fmperc <= MIDI 54 with p-locks!)')
                if lane_locks[i] == 0:
                    errors.append(f'lane {i} (fmperc): 0 per-step parameter locks (PC 128: static fmperc loops are retired! Use "west" role="bongo", "anadrum" role="toms", or "air" role="shaker" with per-step "lock"s!)')
                if idx_v > 0.25 or dec_v > 0.22 or ton_v > 0.38:
                    errors.append(f'lane {i} (fmperc): harsh static FM params (Index={idx_v:.2f}<=0.25, Decay={dec_v:.2f}<=0.22, Tone={ton_v:.2f}<=0.38 required; better yet switch to "west" LPG bongos or "anadrum" talking drum!)')
            if m == "air" and roles[i] in ("hats", "toms", "snare"):
                cut_v = _param_val(ln, 2, "Cutoff", 0.50)
                if cut_v >= 0.34:
                    errors.append(f'lane {i} (air shaker): Cutoff={cut_v:.2f} >= 0.34 (keep P2 Cutoff 0.22-0.31 so brushed cabasa/shaker stays warm with 0.000% 6-7 kHz hiss!)')
            if i in bessel_lanes and lane_vels[i]:
                v_span = max(lane_vels[i]) - min(lane_vels[i])
                ms_sorted = sorted(lane_midis[i])
                med_m = ms_sorted[len(ms_sorted) // 2]
                if v_span < 55:
                    errors.append(f'lane {i} (bessel_membrane hand drum): velocity span is only {v_span} ({min(lane_vels[i])}..{max(lane_vels[i])}, need >=55! Write real human hand dynamics: heel-tip ghosts vel 26-44, bass/open tones vel 74-96, occasional slaps vel 108-124 — see manual("hand_percussion")!)')
                if med_m > 58:
                    errors.append(f'lane {i} (bessel_membrane hand drum): median MIDI {med_m} > 58 (play hand drums in warm low-mid register MIDI 44-56!)')
            if i != kick_i and i not in bessel_lanes and roles[i] in ("toms", "snare", "hats") and m in ("west", "anadrum", "air") and lane_hits[i] >= 8:
                if lane_locks[i] < 4:
                    errors.append(f'lane {i} ({m} hand percussion): only {lane_locks[i]} per-step parameter lock(s) (need >=4! Add "lock"s on P0/P7 for west bongos, P0/P1/P2/P3/P5 for anadrum talking drum, or P0/P2 for air cabasa so every phrase breathes — see manual("hand_percussion")!)')
    if is_bp or is_prof:
        empty_secs = 0
        mid_active_secs = 0
        perc_active_secs = 0
        for c in chain:
            _, _, ev_c = expanded_secs[c]
            if not any(ev_c.get(li) for li in range(len(lanes))):
                empty_secs += 1
            if any(ev_c.get(li) for li in mid_is):
                mid_active_secs += 1
            if any(ev_c.get(li) for li in perc_lanes):
                perc_active_secs += 1
        mid_pct = 100.0 * mid_active_secs / max(1, len(chain))
        perc_pct = 100.0 * perc_active_secs / max(1, len(chain))
        if empty_secs > 0:
            errors.append(f"EMPTY SECTIONS: {empty_secs} chain section(s) have 0 notes on all lanes! Every section must have active groove or breakdown music (even in breakdowns, keep hand percussion + chords/hook alive!).")
        if mid_pct < 55.0:
            errors.append(f"SPARSE MELODIC/CHORD COVERAGE: Group B/C chords & hooks (lanes {mid_is}) only play in {mid_pct:.0f}% of the track (need >=55% so mids & fx_return bloom cleanly!). Put chords/stabs and/or hooks in at least 7-8 of your 12 sections — including your peak sections and breakdowns!")
        if perc_pct < 65.0:
            errors.append(f"SPARSE HAND PERCUSSION COVERAGE: hand percussion (lanes {perc_lanes}) only plays in {perc_pct:.0f}% of the track (need >=65%! Keep living conga/djembe/bongo/udu/cabasa conversations weaving through groove sections AND breakdowns!).")
    min_nps = (1.1 if bpm < 95.0 else 1.4) if is_prof else (1.2 if is_cb else (1.6 if is_bp else (1.8 if (is_rm or is_wr or is_hl or is_eh) else (2.0 if (is_bq or is_ph) else (1.8 if is_ov else ((1.4 if bpm < 100.0 else 1.6) if (is_st and has_horror) else 2.5))))))
    if notes_per_s < min_nps:
        errors.append(f"note density is only {notes_per_s:.2f} hits/s across {total_hits} total hits (need >={min_nps:.1f} hits/s — keep a real pulsing electro groove with congas/toms/bass, not a static drone!)")
    if kb_ov_pct > 2.0:
        where_kb = f" ({'; '.join(kb_clash_examples)})" if kb_clash_examples else ""
        errors.append(f"kick/bass step overlap is {kb_ov_pct:.1f}%{where_kb} (>2.0%; target 0.0% — place bass notes off the kick rows so the low end punches cleanly)")
    if mid_pair_total > 0 and mid_ov_pct > 25.0:
        errors.append(f"midrange voice overlap is {mid_ov_pct:.1f}% (>25%; aim <=15% — alternate your lead/riff/pad phrases in call-and-response instead of stacking them on the same rows)")
    if melodic_total >= 8 and (100.0 * melodic_shrill / melodic_total) > 25.0:
        sh_pct = round(100.0 * melodic_shrill / melodic_total, 1)
        errors.append(f"SHRILL LEAD REGISTER: {sh_pct}% of melodic notes are >= MIDI 73 (octave 5+); keep leads in warm club mid-register (MIDI 55-68) with sparse 3-6 note dub phrases per 4 bars so reverb & delay bloom cleanly!")
    if hats_i is not None and slugs[hats_i] == "studio_hats":
        if len(hat_clips) < 3:
            errors.append(f"studio_hats used only {len(hat_clips)} clip(s) (use >=3 of the 6 clips 0-5 for organic groove)")
        if hat_vel_spread < 28:
            errors.append(f"studio_hats velocity spread is only {hat_vel_spread} (need >=28; mix accents A-F, mid 0-5, and ghosts a-f)")
    if hat_flat_secs > 0 and hats_i is not None and slugs[hats_i] == "studio_hats":
        errors.append(f"{hat_flat_secs} section(s) have a flat constant-velocity 1/8 or 1/16 hat grid; add syncopation and velocity dynamics")
    if pan_bad:
        errors.append(f"hard pan out of [-0.4, +0.4]: {pan_bad}")
    if low_pan_bad:
        errors.append(f"kick/bass must stay centered (pan 0.0): {low_pan_bad}")
    if lvl_sum > 4.55:
        errors.append(f"sum of lane levels is {lvl_sum:.2f} (>4.5); pull non-kick faders down so kick leads cleanly")
    mast_cfg = (spec.get("extra") or {}).get("mastering")
    if not spec.get("master") and not mast_cfg:
        errors.append('missing mastering chain: set "master": true to enable the calibrated 14 kHz mastering chain (clipper off, bass_mono on, 14 kHz LPF, -1 dBTP limiter, -17.5 LUFS)')
    elif isinstance(mast_cfg, dict):
        if (mast_cfg.get("clipper") or {}).get("enabled"):
            errors.append("mastering.clipper must be disabled (enabled: false)")
        lim = mast_cfg.get("limiter") or {}
        if not lim.get("enabled") or float(lim.get("ceiling_dbtp", 0)) > -0.65:
            errors.append("mastering.limiter must be enabled with ceiling_dbtp <= -0.7")
        st = mast_cfg.get("stereo") or {}
        if not st.get("enabled") or not st.get("bass_mono"):
            errors.append("mastering.stereo must have enabled: true and bass_mono: true")

    return {
        "seconds": round(seconds, 1), "bpm": bpm, "active_lanes": active_lanes,
        "kick_lane": kick_i, "bass_lane": bass_i, "snare_lane": snare_i, "hat_lane": hats_i, "mid_lanes": mid_is,
        "total_hits": total_hits, "notes_per_s": notes_per_s, "kick_pct": kick_pct,
        "kb_overlap_pct": kb_ov_pct, "mid_overlap_pct": mid_ov_pct,
        "hat_clips": sorted(hat_clips), "hat_vel_spread": hat_vel_spread,
        "errors": errors,
    }


VARIETY = 0.5      # share of a long piece's bars that must differ in their notes (velocity and gate do not count)
REPEAT_BARS = 4    # a passage longer than this and over REPEAT_SHARE of the piece may not come back note for note
REPEAT_SHARE = 1 / 8                                  # (the producer, 2026-12-15: variation "significantly higher")


def repeated_run(played):
    """The longest stretch of bars played twice in the same order without overlapping: (length, first start, second
    start)."""
    best, prev = (0, 0, 0), [0] * (len(played) + 1)
    for i in range(1, len(played) + 1):
        cur = [0] * (len(played) + 1)
        for j in range(i + 1, len(played) + 1):
            if played[i - 1] == played[j - 1] and prev[j - 1] < j - i:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best[0]:
                    best = (cur[j], i - cur[j], j - cur[j])
        prev = cur
    return best


def novelty(spec):
    """None for a take of a minute or less that is not a song; else (seconds, its bar keys, problem or None). Only a
    piece over a minute can have a problem, but every song is returned, so the room can tell when a song is an earlier
    long piece sped up or cut short."""
    seconds, played, n_secs = form(spec)
    if seconds <= LOOP_SECONDS:
        return (seconds, played, None) if spec.get("song") is not None else None
    shapes = form(spec, notes_only=True)[1]                      # the rules below: notes only, not how loud or long
    seq_active = has_sequencer_patch(spec)
    var_floor = (0.24 if seconds >= 200.0 else 0.35) if seq_active else VARIETY
    rep_bars = (12 if seconds >= 200.0 else 8) if seq_active else REPEAT_BARS
    distinct, need = len(set(shapes)), math.ceil(len(shapes) * var_floor)
    if n_secs < 3:
        why = (f"this piece runs {seconds:.0f} s on {n_secs} different section{'s' if n_secs > 1 else ''}. A piece over a "
               "minute needs at least 3 different sections: write a contrasting section and an ending")
    elif distinct < need:
        need_secs = math.ceil(need / 4)
        why = (f"only {distinct} of this piece's {len(shapes)} bars differ from one another in their notes; the rest "
               f"repeat them. At least {int(var_floor * 100)}% must differ ({need} here), in pitch or rhythm: the same notes played louder, "
               f"softer or shorter are the same bar. You have {n_secs} distinct section(s) (max {n_secs * 4} unique bars); "
               f"to reach {need} unique bars, write at least {need_secs} distinct 4-bar sections using \"base\" + "
               "4-bar grid lists [\"bar1\",\"bar2\",\"bar3\",\"bar4\"] with different rhythms/fills/pitches across bars 1-4")
    else:
        run, i, j = repeated_run(shapes)
        why = None if run <= rep_bars or run <= len(shapes) * REPEAT_SHARE else (
            f"bars {i + 1}-{i + run} come back note for note as bars {j + 1}-{j + run}: {run} bars played again, which "
            f"is replaying the piece, not writing it. A passage over {rep_bars} bars and an eighth of the piece may "
            "not return with the same notes, even louder or softer: let a section come back briefly, or changed (other "
            "notes, another rhythm, a lane added or dropped), and write new music for the rest")
    return seconds, played, why
