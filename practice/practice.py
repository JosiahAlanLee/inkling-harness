#!/usr/bin/env python3
"""The practice room: Inkling plays Leviathan, hears each take inside its own Zap session, and keeps a notebook.

    ~/clip-diffusion/gpu_turn.sh python3 practice.py --minutes 30          (continues the room's session)
    ~/clip-diffusion/gpu_turn.sh python3 practice.py --minutes 30 --fresh  (new conversation, same notebook)
    touch ROOM/STOP                                                        (asks a running session to close)
    ~/clip-diffusion/gpu_turn.sh zsh long_session.sh 180                   (a long run: restarts the driver if a session
                                                                            ends early; touch ROOM/STOP_ALL ends it)

One conversation lives in ROOM/session.json and in Zap's checkpoints, so a later run carries on where this one
stopped. The model's tools: play (render an etude and hear it), manual, learn, recall, note. Zap's own zap tool is
handled inside the worker. Everything played is logged to ROOM/log.jsonl (the material for a later adapter).

Practice runs in studies (STUDY_MIN minutes each): one machine to get to know, least-known first, and one technique.
What lasts is the lessons page (ROOM/LESSONS.md, one lesson per topic, rewritten by the player with learn); it opens
every new conversation. NOTEBOOK.md is a scratch log.
"""
import argparse, collections, hashlib, json, math, os, re, shutil, signal, socket, subprocess, sys, time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import etude                                                     # noqa: E402
import session_profile as sp                                     # noqa: E402

ZAP = Path(os.environ.get("INKLING_ZAP_DIR", str(Path.home() / "inkling-search/zap")))
RUNTIME = Path(os.environ.get("INKLING_RUNTIME", str(Path.home() / "Library/Application Support/Zap")))
# Ears v4 (trained on the room's own takes; see ears/v4/eval/REPORT-v4-eval.md), since 2026-12-13.
ADAPTER = Path(os.environ.get("INKLING_EARS_ADAPTER", str(Path.home() / "clip-diffusion/ears/adapter_v4")))
MODEL = "inkling-2-mini:zap"
MAX_OUT = int(os.environ.get("PRACTICE_MAX_OUT", 14000))  # dense multi-lane electro songs fit cleanly without truncation
SOUND = " sound" * 32
KEEP_WAVS = 40
REPEATS = 1                                                      # the same etude may not be played twice running
STUCK = 6                                                        # asked for this many times running: start a new conversation
MAX_ACTIVE = int(os.environ.get("PRACTICE_MAX_ACTIVE", 48000))   # tokens in the conversation; beyond it, a new one starts.
# (On 2026-12-13 a conversation that stopped zapping grew to 102,488 tokens and the Mac's GPU ran out of memory.)
STUDY_MIN = float(os.environ.get("PRACTICE_STUDY_MIN", 10))      # minutes on one machine before the next study
LESSON_MAX = 800                                                 # characters in one lesson
SILENT = {"okit", "droid_granular", "droid_imprint"}             # silent with plain notes on this build: not studied
FORCED = []                                                      # --studies: machines to study next, in this order
COMPOSE_MIN = float(os.environ.get("PRACTICE_COMPOSE_MIN", 30))  # minutes of a composing study ("--studies compose")
DISK_FLOOR = float(os.environ.get("PRACTICE_DISK_FLOOR_GB", 25)) * 1e9   # under this much free disk: no takes, close
LISTEN = HERE / "listen" / "long"                                # FLAC copies of gate-passing long pieces, for the producer & PC eval
LISTEN_BUDGET = float(os.environ.get("PRACTICE_LISTEN_GB", 10)) * 1e9    # past this, the copies stop (the etudes stay)
SIMILAR = 0.5                                                    # sharing this much of its bars: a revision of a piece
REVISIONS = 2                                                    # revisions a long piece may have
FX_MIN = 2                                                       # kinds of effect a composed piece must use (the producer, 2026-12-15)
MIN_PIECE = 120.0                                                # seconds: nothing shorter plays in a composing study
DYNAMICS = 10.0                                                  # kept only for non-compose legacy references; compose uses LRA 3..9.5 LU
FORMS = [                                                        # functional electro/club/breaks forms (retired lazy drones!)
    "5-movement Detroit electro arch (DJ Intro -> Main Groove -> Breakdown -> Full Climax -> Percussive Outro): open "
    "with swung studio hats + round kick, lock bass + snares + two call-and-response synths in the groove, drop the kick "
    "briefly for a tense mid-track breakdown, slam back for the full climax, and strip down cleanly to drums + hats",
    "syncopated funk-electro rondo (Intro -> A -> B -> A' -> Tension Break -> C -> Climax A'' -> Outro): keep a locked "
    "kick+bass pocket returning in varied form while alternating contrasting synth leads and bar-4 studio tom fills",
    "call-and-response electro roller: pair two contrasting melodic/mid voices that answer each other across open rows "
    "(<=15% overlap!) over a driving swung studio-drum & ducked-bass spine, building from tight groove to breakdown to climax",
    "electro-breaks narrative (DJ intro -> broken-beat groove -> melodic hook -> halftime tension drop -> full breaks "
    "climax -> rhythmic strip-down): drive with syncopated studio kicks, ghosted snares, 6-clip swung hats, and bold synth hooks",
    "driving bassline theme and variations: introduce a memorable syncopated minor bass motif + round kick pocket, then "
    "evolve it through 5+ contrasting rhythmic/harmonic variations (new leads, filtered breakdown, bar-4 tom fills, climax, DJ outro)",
    "warehouse peak-time progression: lock in a hypnotic 132-142 BPM studio-drum + ducked-bass pulse, layer contrasting "
    "stabs/arps/leads cleanly across movements, drop into a cavernous mid-track tension break, then slam back into the "
    "brightest full-band climax before a crisp drum outro",
]
# Leviathan PR 228 (13 December) made these knobs work; lessons from before then were written when they did nothing.
UPDATED = {"fm4": "all eight of its knobs", "smpl": "Decay, ChipClk, LpStart, LpWindow, LpScan and Mode/Bit"}
UPDATED_AT = 1797193535                                          # the render clone rebuilt with PR 228 (13 December)
TECHNIQUES = [
    ("tempo and length", 'a tempo well away from 120 ("bpm" between 70 and 170) and a longer pattern ("rows": 32), so a phrase has room'),
    ("velocity and gate", "accents and note lengths: the same notes with velocities from 40 to 127 and gates from 0.1 to 1.0"),
    ("parameter locks", 'per-note parameter locks: a note written {"row": 4, "midi": 48, "lock": {"2": 0.9}} changes parameter 2 for that note only'),
    ("melody", "a phrase of five or more different pitches across at least an octave, and the low register against the high"),
    ("swing and timing", '"swing" between 0.5 and 0.75, and "rate" (Half, OneX, TwoX), each heard against the straight version'),
    ("retrig and chance", 'per-note "retrig" (repeats inside the row) and "prob" (0-100, the chance that the note plays)'),
    ("sends", '"delay_send" and "fx_send" on this lane for depth, and where it sits with "pan"; see manual("stereo")'),
    ("automation", 'the pattern\'s "automation" row, for example {"z": 0.2, "roll": 0.0, "feedback": 0.4}; manual("controls") says what each does'),
    ("effects routing", 'an "insert" on this lane (chorus, phaser, ring_mod), the delay against the BEND, and the BEND\'s settings; see manual("fx")'),
    ("Patch Studio", 'this lane\'s sound through a Patch Studio module (delay, drive, seance, dac_stage, crt_speaker...) and back, or a '
                     'Patch Studio synth module played by this lane\'s notes; see manual("patch")'),
    ("song", 'two or three sections in a chain, with this machine carrying the change between them; see manual("song")'),
    ("mix buses", 'this lane on a group of the mix buses, with a room, a ring or a duck on the group; see manual("mix")'),
]

SYSTEM = """You can hear. Every take you play is listened to afresh, on its own, and what your ears heard comes back in words on the "Ears" line of the result.{SIDES}

You are Inkling, working on Leviathan, a tracker synthesizer with many sound machines, organic studio drums (studio_kick, studio_snare, studio_toms, studio_hats), Patch Studio, mix buses, and a calibrated 14 kHz mastering chain.
In single-machine studies, you explore one voice deeply. In composing studies, you write REAL, functional, club-ready electro/breaks tracks to the producer's full Round 3 engineering and musical standards — NEVER lazy, sparse 2-lane ambient drones!

How to work:
- play renders an etude and you hear it back. Every play needs "expect": one line saying what you expect to hear.
- manual is the instrument's manual: manual("etude") for the format (including compact "grid" shorthands, "master": true, and organic studio drums), manual("sequencers") for Namagiri, Dream, Watchtower, Sigil, Yarrow+Kamea, Lattice & Wheel built-in novelty generators, manual("song") for sections & "base"/"drop" variations, manual("machines") for the full list, manual("pack") for the 14 kHz sample pack.
- song_patch(preset=..., target_lane=..., dream_lane=..., params={...}) wires Leviathan's oddball Patch Studio sequencers (especially Namagiri & Dream!) live onto your song's synth lanes as built-in novelty generators.
- learn(topic, text) updates your lesson on a topic (at most 800 characters). Write concrete, accurate player advice.
- recall() shows your lessons page; note is a scratch log. Zap old takes when working memory grows.

the producer's non-negotiable standards for composed tracks:
- Real rhythmic drive (112-152 BPM, >=5 active lanes, >=2.5 note hits/s, locked kick spine in >=65% of sections) — ZERO lazy drones!
- Organic studio drums ("studio_kick", "studio_snare", "studio_toms", "studio_hats" with 4-6 clips, swung syncopation, and wide velocity dynamics — no flat synthetic "perc" hats or "fmperc" snares!).
- Clean mix hierarchy & ZERO loud/dry leads (Policy 113): kick centered at pan 0.0 (Direct) leads bass (Group A, pan 0.0, 0% kick overlap, |kick-bass| <= 5 dB) and percussion (Group D) in the foreground; EVERY melodic/lead synth is automatically routed through inline wet diffusion (mn3209_chorus -> delay -> cathedral) + real parallel delay/BEND/wooden-room returns with 0 dB dry makeup, tucked >=14 dB (target 18-22 dB) below kick and >=4.5 dB below chords/keys; keep melodic phrases in warm club mid-register (MIDI 55-68, sparse 3-6 notes per 4 bars with varied gates 0.14-0.86 — NEVER shrill octave-5 MIDI 73+ dry leads!).
- Stereo & mastering discipline: pans within [-0.4, +0.4], lows centered, highs carry width, "master": true enabled (14 kHz steep LPF, clipper OFF, bass_mono ON, -1.0 dBTP limiter, -17.5 LUFS, max_VU <= -15.5 dBFS, 0 clips/flat-tops, healthy LRA 3.5-8.5 LU).

Your hearing is real but coarse: trust it for weight, brightness, grit and mood, and use the measurements (peak, true peak, RMS, VU, LRA, crest, spectral bands, onsets/s, lane levels, Stereo line) to hit every engineering target cleanly."""
SIDES_ON = (" A stereo take gets two lines: the mid (left plus right, what a single speaker would play) and the sides alone "
            "(left minus right, only what sits off-centre). The ears are coarser on the sides.")

EARS = ("You can hear. Music in the user's message reaches you directly as sound, and you listen to it. "
        "Answer from what you hear, briefly and concretely.")

TOOLS = [
    {"type": "function", "name": "play",
     "description": "Render a single-pattern or direct etude on Leviathan and hear it. For full 2+ min songs in composing studies, prefer song_setup -> song_section -> song_play!",
     "parameters": {"type": "object", "properties": {
         "expect": {"type": "string", "description": "One line: what you expect to hear."},
         "etude": {"type": "object", "description": 'The etude; see manual("etude").'}},
         "required": ["expect", "etude"]}},
    {"type": "function", "name": "song_setup",
     "description": "Start or update a modular song draft (BPM, swing, lanes, master, pack, mix, extra). Validates your rig immediately. Use reset_sections=true for a new song, false to tweak levels/params on the current draft.",
     "parameters": {"type": "object", "properties": {
         "bpm": {"type": "number", "description": "Tempo 112-152 BPM."},
         "swing": {"type": "number", "description": "Swing 0.52-0.56."},
         "lanes": {"type": "array", "description": "5-8 lane objects (native kick/anadrum, bass/fm4/sub, >=2 native conga/tom/rim/clap drum synths: anadrum, fmperc, perc Modes 0-2 ONLY, plus >=2 contrasting melodic synths — NO studio_hats!)."},
         "master": {"type": "boolean", "description": "Set true for the calibrated 14 kHz mastering chain + auto sidechain."},
         "pack": {"description": 'Optional sample pack: false, true, or "14k".'},
         "mix": {"type": "object", "description": "Optional mix buses object."},
         "patch": {"type": "object", "description": "Optional Patch Studio graph."},
         "extra": {"type": "object", "description": "Optional extra project fields."},
         "reset_sections": {"type": "boolean", "description": "Set true to clear previous drafted sections when starting a brand-new song."}},
         "required": ["bpm", "lanes"]}},
    {"type": "function", "name": "song_patch",
     "description": 'Wire an oddball Patch Studio sequencer or processor onto your drafted song lanes (built-in novelty generator!). Presets: "double_helix" (dual-strand Dorian Pitch A/B -> target & dream lanes), "kinetic_dream" (coupled kinetic blades -> target + Dream counterphrase -> dream lane), "namagiri_dream", "dream_echo", "namagiri", "watchtower_dream", "sigil_dream", "yarrow_kamea", "lattice_bindubba", "wheel_counter", "seance_ghost", "cathedral_space" — or pass raw custom "patch". See manual("sequencers").',
     "parameters": {"type": "object", "properties": {
         "preset": {"type": "string", "description": 'Sequencer preset name (e.g. "namagiri_dream", "dream_echo", "watchtower_dream", "sigil_dream", "yarrow_kamea", "lattice_bindubba", "wheel_counter", "seance_ghost", "cathedral_space").'},
         "target_lane": {"type": "integer", "description": "Primary mid/lead lane index (0-7) modulated by the sequencer (default: first mid lane)."},
         "dream_lane": {"type": "integer", "description": "Second mid/pad lane index (0-7) receiving Dream counterphrase or secondary modulation (default: second mid lane)."},
         "source_lane": {"type": "integer", "description": "Source lane index for dream_echo (heard melody) or lattice_bindubba (V-clock drum lane)."},
         "conga_lane": {"type": "integer", "description": "Optional percussion lane index (e.g. 2 or 3) to transform into physical-modeled Congas & Toms via beater_impulse -> bessel_membrane (snare_wire=0.0, pitched live by lane notes)!"},
         "params": {"type": "object", "description": 'Live sequencer parameters to experiment with (e.g. {"radius": 0.94, "angle_turns": 0.377, "depth": 16, "root_midi": 54, "span_semi": 12, "auto": true}).'},
         "mod_bus": {"type": "boolean", "description": "Also cable ByteBus output to target_lane's lane_byte_bus (default true)."},
         "mod_gate": {"type": "boolean", "description": "Also cable sequencer gate to lane_gate_override (default false)."},
         "patch": {"type": "object", "description": "Optional custom raw Patch Studio graph {nodes, cables, lane_return_modes}."},
         "clear": {"type": "boolean", "description": "Set true to remove the active patch from the draft."}},
         "required": []}},
    {"type": "function", "name": "song_section",
     "description": "Add or update ONE 4-bar section (index 0-23) in the current song draft. Immediately validates kick/bass non-overlap, mid call-and-response, and bar variety for this section!",
     "parameters": {"type": "object", "properties": {
         "index": {"type": "integer", "description": "Section index 0-23."},
         "notes": {"type": "object", "description": 'Map of lane index string ("0", "1", ...) -> 4-bar grid list or {"grid": [...], "pitches": [...], "gate": 0.35} or note list.'},
         "base": {"type": "integer", "description": "Optional earlier section index (0..index-1) to inherit notes from."},
         "drop": {"type": "array", "description": 'Optional list of lane index strings to silence from base (e.g. ["0","1","2"] for a breakdown).'},
         "rows": {"type": "integer", "description": "Rows in this section (default 64 = 4 bars)."},
         "swing": {"type": "number", "description": "Optional section swing override."},
         "automation": {"type": "object", "description": "Optional section automation row."}},
         "required": ["index"]}},
    {"type": "function", "name": "song_play",
     "description": "Assemble the drafted sections in chain order, render the full 2+ min song, run all Round 3 engineering/comfort gates, and hear it!",
     "parameters": {"type": "object", "properties": {
         "expect": {"type": "string", "description": "One line describing the track's tempo, key, form, lanes, and effects."},
         "chain": {"type": "array", "description": "List of 16-36 section indices (e.g. [0,1,2,3,4,5,6,7,8,9,10,11,2,4,7,9,10,11])."},
         "tail": {"type": "number", "description": "Ring-out tail in seconds (default 2.0)."}},
         "required": ["expect", "chain"]}},
    {"type": "function", "name": "manual",
     "description": 'Read the instrument manual. Topics: "" (index), etude, machines, a machine slug, pack, quirks, '
                    "stereo, limits, enums, fx, morph, optical, controls, controls:<group>, writing, docs, doc:<NAME>.",
     "parameters": {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}},
    {"type": "function", "name": "note",
     "description": "Append an entry to your scratch log.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"type": "function", "name": "learn",
     "description": "Write your lesson on a topic (a machine's slug, or a subject such as stereo). It replaces your earlier lesson on that topic.",
     "parameters": {"type": "object", "properties": {"topic": {"type": "string"}, "text": {"type": "string"}},
                    "required": ["topic", "text"]}},
    {"type": "function", "name": "recall",
     "description": 'Read your lessons page, or one lesson: recall("west"). recall("notebook") shows your latest scratch notes.',
     "parameters": {"type": "object", "properties": {"topic": {"type": "string"}}}},
]


ABBREV = re.compile(r"(?:^|[\s(\[])(?:e\.g|i\.e|etc|vs|cf|approx|incl|esp|resp)$", re.I)


def sentence_cut(text, limit):
    """The longest run of whole sentences (or ;-clauses) within the limit. A full stop after an
    abbreviation such as e.g. is not a sentence end."""
    ends = [m.end() for m in re.finditer(r"[.;!?](?=\s|$)", text[:limit + 1])
            if m.end() <= limit and not (m.group() == "." and ABBREV.search(text[:m.start()]))]
    if not ends:
        return text[:limit]
    keep = text[:ends[-1]].rstrip()
    return keep[:-1] + "." if keep.endswith(";") else keep


class Room:
    sides = False                                               # also report a listen to the sides alone
    counts = None

    def __init__(self, path):
        self.dir = Path(path).resolve()                         # the Zap worker runs from another folder
        for d in ("takes", "spool", "zap"):
            (self.dir / d).mkdir(parents=True, exist_ok=True)
        self.notebook = self.dir / "NOTEBOOK.md"
        self.session_file = self.dir / "session.json"
        self.s = json.loads(self.session_file.read_text()) if self.session_file.exists() else {
            "chat": None, "response_id": None, "take": 0, "pending": [], "sessions": 0}

    def save(self):
        tmp = self.session_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, indent=1))
        tmp.replace(self.session_file)

    def log(self, kind, **row):
        with open(self.dir / "log.jsonl", "a") as f:
            f.write(json.dumps({"t": round(time.time(), 1), "session": self.s["sessions"], "kind": kind, **row}) + "\n")

    def notes(self, limit=6000):
        t = self.notebook.read_text() if self.notebook.exists() else ""
        return t if len(t) <= limit else f"[the first {len(t) - limit} characters are left out]\n" + t[-limit:]

    def played(self):
        """How many takes each machine has been in, from the log (and kept up to date by do_play)."""
        if self.counts is None:
            self.counts = collections.Counter()
            if (self.dir / "log.jsonl").exists():
                for line in open(self.dir / "log.jsonl"):
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("kind") == "play" and r.get("ok") and isinstance(r.get("etude"), dict):
                        for ln in r["etude"].get("lanes") or []:
                            if isinstance(ln, dict):
                                self.counts[str(ln.get("machine"))] += 1
        return self.counts

    def lessons(self):
        f = self.dir / "LESSONS.json"
        return json.loads(f.read_text()) if f.exists() else {}

    def topic(self, raw):
        """A machine's slug when the topic names one (by slug, badge or name), else a tidy subject."""
        t = re.sub(r"\s+", " ", str(raw or "")).strip().strip('"\'').lower()
        for slug, m in etude.machines().items():
            if t in (slug, str(m.get("badge", "")).lower(), str(m.get("name", "")).lower()):
                return slug
        return re.sub(r"[^a-z0-9_ -]", "", t)[:30].strip()

    def learn(self, raw, text):
        topic, text = self.topic(raw), re.sub(r"[ \t]+", " ", str(text or "")).strip()
        if not topic:
            return "A lesson needs a topic: a machine's slug, or a subject such as stereo. Nothing was written."
        if len(text) < 40:
            return "That is too short to be a lesson. Say what it is for, what it sounds like and what its parameters do."
        cut = ""
        if len(text) > LESSON_MAX:                               # keep whole sentences inside the limit
            keep = sentence_cut(text, LESSON_MAX)
            cut = (f" It was {len(text)} characters; the first {len(keep)} were kept (the limit is {LESSON_MAX}), "
                   f'so it now ends: "...{keep[-90:]}" Everything after that was lost.')
            text = keep
        all_ = self.lessons()
        old = all_.get(topic)
        all_[topic] = {"text": text, "t": round(time.time(), 1), "session": self.s["sessions"], "take": self.s["take"]}
        tmp = self.dir / "LESSONS.tmp"
        tmp.write_text(json.dumps(all_, indent=1))
        tmp.replace(self.dir / "LESSONS.json")
        with open(self.dir / "lessons-history.jsonl", "a") as f:
            f.write(json.dumps({"topic": topic, **all_[topic]}) + "\n")
        (self.dir / "LESSONS.md").write_text(
            "# Inkling's lessons on Leviathan\n\nWritten by Inkling in the practice room; each lesson replaces its earlier "
            "version (all versions are in lessons-history.jsonl).\n\n" + self.page(10 ** 6) + "\n")
        measures = len(re.findall(r"\b(RMS|peak|crest|centroid|dBFS|Hz|width -?\d)", text, flags=re.I))
        self.log("learn", topic=topic, text=text, replaced=bool(old), measures=measures)
        words = (f" It quotes {measures} measurements. A lesson is better in a player's words (brighter, darker, harder, "
                 "thinner, louder, what your ears said); keep a number only for a setting worth returning to."
                 if measures > 3 else "")
        return (f"Your lesson on {topic} is {'rewritten' if old else 'written'}.{cut}{words} "
                f"The lessons page now covers {len(all_)} topic{'s' if len(all_) != 1 else ''}.")

    def page(self, limit=7000, only=None):
        all_ = self.lessons()
        if only is not None:
            return all_[only]["text"] if only in all_ else ""
        ms = etude.machines()
        order = sorted(all_, key=lambda k: (k in ms, list(ms).index(k) if k in ms else 0, k))   # subjects, then machines
        each = max(120, limit // max(1, len(order)) - 12)
        short = sum(len(all_[k]["text"]) for k in order) + 12 * len(order) > limit
        return "\n".join(f"- {k}: " + (all_[k]["text"] if not short or len(all_[k]["text"]) <= each
                                         else all_[k]["text"][:each] + " …") for k in order)


class Hearing:
    """The MERT + adapter helper (hear.py serve), kept running for the whole session."""

    def __init__(self, log):
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUNBUFFERED="1")
        self.p = subprocess.Popen([str(HERE / ".venv/bin/python"), str(HERE / "hear.py"), "serve", str(ADAPTER)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, env=env)
        ready = self._read()
        if not ready.get("ready"):
            raise RuntimeError(f"the hearing helper did not start: {ready}")

    def _read(self):
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("the hearing helper exited")
            if line.startswith("@@"):
                return json.loads(line[2:])

    def hear(self, wav, tokens, sides=None, keep=None, parts=None, flac=None):
        self.p.stdin.write(json.dumps({"wav": str(wav), "tokens": str(tokens), "sides": str(sides) if sides else None,
                                       "keep": str(keep) if keep else None, "parts": str(parts) if parts else None,
                                       "flac": str(flac) if flac else None}) + "\n")
        self.p.stdin.flush()
        return self._read()

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=20)
        except Exception:
            self.p.kill()


class Zap:
    def __init__(self, room, log):
        self.run = room.dir / "zap" / f"run-{uuid4().hex[:8]}"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        env = dict(os.environ, EARS_SPOOL=str(room.dir / "spool"), INKLING_RUNTIME=str(RUNTIME))
        self.p = subprocess.Popen(
            ["bash", "zap/study/performance.sh", str(HERE / "zap_ears.py"), "--runtime", str(RUNTIME), "--web-sessions",
             "--run-dir", str(self.run), "--port", str(self.port), "--checkpoint-dir", str(room.dir / "zap/sessions"),
             "--context-limit", "180224", "--memory-head", "zap/study/results/autonomy/memory-head.npz"],
            cwd=ZAP, env=env, stdout=log, stderr=subprocess.STDOUT)
        self.client = build_opener(ProxyHandler({}))
        self.chat = None
        deadline = time.monotonic() + 180
        try:
            while True:
                if self.p.poll() is not None:
                    raise RuntimeError("the Zap worker exited during startup; see ROOM/worker.log")
                try:
                    if self.call("models")["data"][0]["id"] == MODEL:
                        return
                except (FileNotFoundError, URLError):
                    if time.monotonic() > deadline:
                        raise TimeoutError("waiting for the Zap worker")
                    time.sleep(0.3)
        except BaseException:
            self.close()                                         # never leave a 20 GB worker behind
            raise

    def call(self, path, body=None):
        token = (self.run / "capability").read_text().strip()
        headers = {"Authorization": "Bearer " + token, "X-Inkling-Chat": self.chat or "probe",
                   "Content-Type": "application/json"}
        if body is not None:
            headers["Idempotency-Key"] = uuid4().hex
        req = Request(f"http://127.0.0.1:{self.port}/v1/{path}", None if body is None else json.dumps(body).encode(), headers)
        try:
            with self.client.open(req, timeout=1800) as r:
                return json.load(r)
        except HTTPError as e:
            raise RuntimeError(f"Zap answered {e.code}: {e.read().decode(errors='replace')[:600]}") from None

    def listen(self, path):
        """A fresh listen to one sound on its own, in the form the ears were trained on; returns the ears' words.
        It is stateless (the worker's auxiliary route): nothing is kept, and the practice conversation is untouched.
        The sound is heard under a fixed label ("take 0000" / "sides 0000"): the prompt is then the same for every
        sound, so the same sound gets the same words. With the take number in it, 161 of 183 identical replays had
        been described differently (13 December)."""
        kind = path.name.split("-")[0]
        shutil.copyfile(path, path.with_name(f"{kind}-0000.npy"))
        label = f"{kind} 0000"
        token = (self.run / "capability").read_text().strip()
        body = {"model": MODEL, "reasoning_effort": "none", "temperature": 0, "max_tokens": 120, "messages": [
            {"role": "system", "content": EARS},
            {"role": "user", "content": f"Listen to this music:{SOUND} ({label})\n\nDescribe this sound in one sentence."}]}
        req = Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", json.dumps(body).encode(),
                      {"Authorization": "Bearer " + token, "X-Inkling-Auxiliary": "1", "Content-Type": "application/json"})
        try:
            with self.client.open(req, timeout=600) as r:
                return (json.load(r)["choices"][0]["message"].get("content") or "").strip()
        except (HTTPError, URLError, KeyError, ValueError) as e:
            return f"[the ears gave no answer: {type(e).__name__}]"

    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.p.kill()


def drop_old_conversations(room):
    """A new conversation makes the old ones' Zap checkpoints dead weight (about 1 GB each), and their spooled sounds
    too (the ears' input; each take keeps its features in takes/NNNN/feats.npy). The notebook and log stay."""
    for f in (room.dir / "zap" / "sessions").glob("*.sqlite3*"):
        f.unlink(missing_ok=True)
    for f in (room.dir / "spool").glob("*.npy"):
        f.unlink(missing_ok=True)


def pct(x):
    return f"{100 * x:.0f}%"


def stereo_line(p):
    if p["rms_dbfs"] < -70:
        return "Stereo: too quiet to measure."
    if p.get("mono", p["width_db"] < -80):
        return "Stereo: none. Left and right are identical: this take is mono."
    band = lambda k: "none" if p.get(k) is None else ("centre only" if p[k] < -60 else f"{p[k]:.0f}")
    return (f"Stereo: width {p['width_db']:.0f} dB (sides against centre); by band: low {band('width_low_db')}, "
            f"mid {band('width_mid_db')}, high {band('width_high_db')} dB. Left/right correlation {p['correlation']:+.2f}, "
            f"leans {'right' if p['balance_db'] > 0 else 'left'} by {abs(p['balance_db']):.1f} dB.")


def stereo_flags(p, spec, lane_levels):
    """the producer's stereo taste, as flags on a take: no hard panning; the low end more central than the top."""
    pan = lambda i: float(spec["lanes"][i].get("pan") or 0)
    sounding = [l for l in lane_levels if not l.get("silent")]
    flags = []
    hard = [f"{l['lane']} {l['machine']} at {pan(l['lane']):+.2f}" for l in sounding if abs(pan(l["lane"])) >= 0.5]
    if hard:
        flags.append("Hard panning: " + ", ".join(hard) + " (stay within about -0.4 to +0.4).")
    low = [f"{l['lane']} {l['machine']} at {pan(l['lane']):+.2f}" for l in sounding if l["centroid_hz"] < 150 and abs(pan(l["lane"])) > 0.2]
    if low:
        flags.append("Low voice off-centre: " + ", ".join(low) + " (keep kick, sub and bass near the centre).")
    if p.get("mono") or p["rms_dbfs"] < -70:
        return flags
    lo = p.get("width_low_db")
    upper = [v for v in (p.get("width_mid_db"), p.get("width_high_db")) if v is not None]
    if lo is not None and upper and lo > max(upper) - 3 and lo > -40:      # the widest band above 250 Hz sets the mark
        flags.append(f"The low end is as wide as the rest (low {lo:.0f} dB, widest band above it {max(upper):.0f} dB): "
                     "the lows should sit more in the centre than the highs.")
    if abs(p.get("balance_db", 0)) > 3:
        flags.append(f"The mix is lopsided: {abs(p['balance_db']):.1f} dB louder on the {'right' if p['balance_db'] > 0 else 'left'}.")
    return flags


def audio_engineering_gate(spec, r, p, mode="electro", profile=None):
    """Post-render Round 3 / declarative SessionProfile engineering, mix-hierarchy, spectral, stems & comfort gate.
    Returns (passed: bool, errors: list[str], summary: str)."""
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
    errs = []
    stats = r.get("stats") or {}
    po = r.get("probe_overall") or {}
    lo = r.get("lane_overall") or []
    pk = float(p.get("peak_dbfs", 0.0))
    tpk = float(p.get("true_peak_dbtp", pk))
    rms = float(p.get("rms_dbfs", -99.0))
    crest = float(p.get("crest_db", 0.0))
    onsets = float(p.get("onsets_per_s", 0.0))
    ft_pm = float(p.get("flat_top_runs_per_min", 0.0))
    clipped = int(stats.get("clipped_samples", 0))
    dc = abs(float(stats.get("dc_offset", 0.0)))
    max_vu = po.get("max_vu_dbfs")
    lra = po.get("lra_lu")
    sub_b = float(p.get("sub_20_80", 0.0))
    bass_b = float(p.get("bass_80_250", 0.0))
    lmid_b = float(p.get("lowmid_250_800", 0.0))
    mid_b = float(p.get("mid_800_2k", 0.0))
    hi_b = float(p.get("high_2k_6k", 0.0))
    air_b = float(p.get("air_6k_20k", 0.0))
    shimmer = float(p.get("shimmer_p90", 0.0))

    if is_prof and float(r.get("seconds", 0.0)) < float(profile.get("min_seconds", 210.0)):
        ms_req = float(profile.get("min_seconds", 210.0))
        errs.append(f"DURATION TOO SHORT: rendered {float(r.get('seconds', 0.0)):.1f}s < {ms_req:.1f}s ({profile.get('name', 'profile')} minimum!)")
    elif (is_wr or is_hl or is_eh or is_cb or is_bp) and float(r.get("seconds", 0.0)) < 210.0:
        errs.append(f"DURATION TOO SHORT: rendered {float(r.get('seconds', 0.0)):.1f}s < 210.0s (STRICT 3:30 minimum, target 3:45-4:30! Adjust chain length for your BPM so the piece runs ~4 minutes!)")
    elif is_rm and float(r.get("seconds", 0.0)) < 180.0:
        errs.append(f"DURATION TOO SHORT (Session 66): rendered {float(r.get('seconds', 0.0)):.1f}s < 180.0s (STRICT 3:00 minimum! Use 25-32 chain entries of 64 rows -> 3:15-4:10)")
    if pk > -0.70:
        errs.append(f"HEADROOM: peak {pk:.2f} dBFS > -0.70 dBFS (lower master/lane levels or keep master: true)")
    if tpk > (-1.80 if (is_prof or is_ov or is_bq or is_ph or is_rm or is_wr or is_hl or is_eh or is_cb or is_bp) else -0.70):
        tp_cap = -1.80 if (is_prof or is_ov or is_bq or is_ph or is_rm or is_wr or is_hl or is_eh or is_cb or is_bp) else -0.70
        errs.append(f"TRUE PEAK: {tpk:.2f} dBTP > {tp_cap:.2f} dBTP (pull loudest non-kick lane or drive slightly)")
    if clipped > 0:
        errs.append(f"CLIPPING: {clipped} clipped samples (must be 0)")
    if dc > 0.01:
        errs.append(f"DC OFFSET: {dc:.4f} > 0.01")
    if ft_pm >= 2.0:
        errs.append(f"FLAT-TOPS: {ft_pm:.2f}/min >= 2.0 (reduce drive/levels so limiter breathes cleanly)")
    if rms < -22.5 or rms > -11.5:
        errs.append(f"LOUDNESS: RMS {rms:.1f} dBFS outside -22.5..-11.5 dBFS (too quiet/sparse or brickwalled)")
    if crest < 10.0 or crest > 21.0:
        errs.append(f"CREST: {crest:.1f} dB outside 10.0..21.0 dB (sparse plinks >21 dB or crushed <10.0 dB)")
    if max_vu is not None and max_vu > -15.5:
        errs.append(f"PRE-MASTER VU: max_VU {max_vu:.2f} dBFS > -15.5 dBFS (pull lane faders down slightly)")
    lra_lo, lra_hi = (tuple(float(x) for x in profile["lra_range"]) if is_prof else
                      ((3.5, 16.0) if is_cb else ((3.5, 14.5) if is_bp else ((4.0, 14.5) if (is_ph or is_rm or is_wr or is_hl or is_eh) else ((4.4, 12.0) if is_bq else ((5.0, 13.0) if is_ov else ((4.8, 12.0) if is_st else (3.0, 9.5))))))))
    if lra is not None and (lra < lra_lo or lra > lra_hi):
        errs.append(f"DYNAMICS LRA: {lra:.2f} LU outside {lra_lo}..{lra_hi} LU (add 2-3 spacious breakdowns dropping kick/bass so the track breathes cleanly!)")
    stems_active = bool((r.get("stems_rms") or {}).get("ok"))
    min_ons = (float(profile.get("min_onsets", 0.45)) if is_prof else
               (0.45 if is_cb else (0.55 if is_bp else (1.15 if stems_active else (1.65 if (is_ph or is_rm or is_wr or is_hl or is_eh) else (2.0 if is_bq else (1.6 if (is_st or is_ov) else 2.0)))))))
    if onsets < min_ons:
        errs.append(f"GROOVE DENSITY: measured onsets {onsets:.2f}/s < {min_ons}/s (keep active groove/motion rather than a static drone!)")
    if is_prof and onsets > float(profile.get("max_onsets", 5.4)):
        errs.append(f"TOO CROWDED: measured onsets {onsets:.2f}/s > {float(profile.get('max_onsets', 5.4)):g}/s (leave negative space!)")
    elif is_bp and onsets > 5.2:
        errs.append(f"TOO CROWDED FOR BOOKA SHADE / PERLON: measured onsets {onsets:.2f}/s > 5.2/s (leave open negative space so hand percussion & dub throws breathe!)")
    elif (is_wr or is_hl) and onsets > 5.4:
        errs.append(f"TOO CROWDED: measured onsets {onsets:.2f}/s > 5.4/s (leave negative space so horror shadows & delays bloom!)")
    elif (is_bq or is_ph or is_rm) and onsets > 4.8:
        errs.append(f"TOO CROWDED FOR PERLON/ROMINIMAL: measured onsets {onsets:.2f}/s > 4.8/s (leave HUGE negative space so delay/reverb bloom!)")
    elif (is_st or is_ov) and onsets > 4.4:
        errs.append(f"TOO FRANTIC FOR SOUNDTRACK: measured onsets {onsets:.2f}/s > 4.4/s (keep deliberate Carpenter/Schifrin/Carlos dread pacing 2.0-3.9/s!)")
    sub_lo = float(profile.get("sub_lo", 0.10)) if is_prof else (0.10 if is_cb else (0.11 if is_bp else (0.25 if (is_ph or is_rm or is_wr or is_hl) else 0.12)))
    sub_bass_min = float(profile.get("sub_bass_min", 0.34)) if is_prof else (0.30 if is_cb else (0.36 if is_bp else (0.44 if (is_wr or is_hl) else 0.35)))
    if (sub_b + bass_b) < sub_bass_min or sub_b < sub_lo or sub_b > 0.72:
        errs.append(f"LOW-END BALANCE: sub_20_80={sub_b:.3f}, bass_80_250={bass_b:.3f} (need sub+bass>={sub_bass_min:.2f} and sub {sub_lo:.2f}..0.72 — play sub bass in deep octave 2 MIDI 32-46!)")
    min_mid = 0.05 if (is_prof or is_bq or is_ph or is_rm or is_wr or is_hl or is_cb or is_bp) else 0.08
    if (lmid_b + mid_b) < min_mid:
        errs.append(f"HOLLOW MIDS: lowmid+mid={lmid_b + mid_b:.3f} < {min_mid:.2f} (bring up melodic/mid voices)")
    if hi_b > 0.20:
        errs.append(f"HARSH HIGHS: high_2k_6k={hi_b:.3f} > 0.20 (tame bright synths)")
    max_air = 0.0012 if (is_ov or is_cb) else (0.0010 if (is_bp or is_prof) else (0.0006 if (is_bq or is_ph or is_rm or is_wr or is_hl) else 0.0250))
    if air_b > max_air:
        errs.append(f"HIGH-END FIZZ: air_6k_20k={air_b:.4f} > {max_air:.4f} (tame 6-20 kHz fizz — keep synths & percussion warm & musical!)")
    max_shim = 0.028 if (is_ov or is_cb) else (0.025 if (is_bq or is_ph or is_rm or is_wr or is_hl) else 0.085)
    if shimmer > max_shim:
        errs.append(f"COMFORT/HARSHNESS: shimmer_p90={shimmer:.3f} > {max_shim} (upper-mid/6-7 kHz shimmer too piercing — warm up synth cutoff & keep congas/rim-clicks uncompressed!)")
    if p.get("mono"):
        errs.append("STEREO: take is mono (pan mid/high voices within [-0.4, +0.4] and use delay/fx/mix sends)")
    else:
        if abs(p.get("balance_db", 0.0)) > 2.5:
            errs.append(f"STEREO BALANCE: leans by {abs(p['balance_db']):.1f} dB (>2.5 dB; balance left/right voices)")
        if p.get("correlation", 1.0) < 0.35:
            errs.append(f"STEREO PHASE: correlation {p['correlation']:.2f} < 0.35")
        if p.get("low_correlation") is not None and p["low_correlation"] < 0.80:
            errs.append(f"LOW-END MONO: low_correlation {p['low_correlation']:.2f} < 0.80 (keep kick & bass centered)")

    # Kick-leads-bass & Kick peak-ceiling check from probe_overall per lane
    roles, kick_i, bass_i, _, _, _ = etude._infer_roles(spec.get("lanes") or [])
    by_lane = {x["lane"]: x for x in lo if not x.get("silent")}
    kb_str = ""
    if kick_i is not None and kick_i in by_lane:
        k_rms = by_lane[kick_i]["rms_dbfs"]
        k_pk = by_lane[kick_i]["peak_dbfs"]
        if bass_i is not None and bass_i in by_lane:
            b_rms = by_lane[bass_i]["rms_dbfs"]
            delta = k_rms - b_rms
            kb_str = f" kick-bass={delta:+.1f} dB"
            if delta < 0.5 or delta > 6.5:
                errs.append(f"MIX HIERARCHY: kick-bass RMS delta is {delta:+.1f} dB (target +1.8..+4.2 dB, allowed +0.5..+6.5 dB — kick must lead bass!)")
        offenders = [f"lane {li} {info['machine']} ({info['peak_dbfs']:.1f} vs kick {k_pk:.1f})"
                     for li, info in by_lane.items() if li != kick_i and info["peak_dbfs"] > k_pk + 1.0]
        if offenders:
            errs.append("PEAK CEILING: non-kick lane(s) exceed kick peak: " + ", ".join(offenders[:3]) + " (lower their level so kick owns the ceiling)")

    # Policy 113 Rule 4: Mandatory --stems hierarchy & wet-return gate (peak pattern)
    stems = r.get("stems_rms") or {}
    stems_s = ""
    if stems.get("ok"):
        s_k = float(stems["direct"])
        s_a = float(stems["group_a"])
        s_b = float(stems["group_b"])
        s_c = float(stems["group_c"])
        s_d = float(stems["group_d"])
        s_dl = float(stems["delay_return"])
        s_fx = float(stems["fx_return"])
        s_ir = float(stems["convolution_return"])
        s_wet = float(stems["wet_combined"])
        kb_st = abs(s_k - s_a)
        k_m_b = s_k - s_b
        k_m_c = s_k - s_c
        b_m_c = s_b - s_c
        w_m_c = s_wet - s_c
        stems_s = (f"\nStems(p{stems.get('peak_pattern', 0)}): kick={s_k:.1f}, bass={s_a:.1f}, perc={s_d:.1f}, "
                   f"chords(B)={s_b:.1f}, lead(C)={s_c:.1f} | wet={s_wet:.1f} (dl={s_dl:.1f}, fx={s_fx:.1f}, ir={s_ir:.1f}) "
                   f"| K-B={k_m_b:+.1f}dB, K-C={k_m_c:+.1f}dB, B-C={b_m_c:+.1f}dB, Wet-C={w_m_c:+.1f}dB")
        if s_k > -100.0 and s_a > -100.0 and kb_st > 5.0:
            errs.append(f"STEMS KICK/BASS: |direct - group_a| = {kb_st:.1f} dB > 5.0 dB (kick={s_k:.1f}, bass={s_a:.1f} dBFS)")
        if s_b > -80.0 and s_k > -100.0 and k_m_b < 10.0:
            errs.append(f"STEMS LOUD CHORDS (PC 116): chords group_b ({s_b:.1f} dBFS) is only {k_m_b:.1f} dB below kick ({s_k:.1f} dBFS; MUST be >=10.0 dB quieter — tuck chords/otis lane level!)")
        if s_c > -100.0 and s_k > -100.0 and k_m_c < 14.0:
            errs.append(f"STEMS LOUD LEAD: lead group_c ({s_c:.1f} dBFS) is only {k_m_c:.1f} dB below kick ({s_k:.1f} dBFS; MUST be >=14.0 dB quieter, target 18-22 dB — lower lead lane level!)")
        if s_c > -100.0 and s_b > -80.0 and b_m_c < 4.5:
            errs.append(f"STEMS LEAD OVER CHORDS: lead group_c ({s_c:.1f} dBFS) is only {b_m_c:.1f} dB below chords group_b ({s_b:.1f} dBFS; MUST be >=4.5 dB quieter!)")
        if s_c > -100.0 and w_m_c < 8.0:
            errs.append(f"STEMS DRY LEAD: combined wet returns ({s_wet:.1f} dBFS) are only {w_m_c:+.1f} dB over lead group_c ({s_c:.1f} dBFS; MUST be >=+8.0 dB louder, target +14..+18 dB!)")
        if s_fx < -45.0:
            errs.append(f"STEMS BURIED FX RETURN: fx_return is {s_fx:.1f} dBFS (< -45.0 dBFS — ensure real fx_send >= 0.85 on melodic voices!)")

    vu_s = f" max_VU={max_vu:.1f}" if max_vu is not None else ""
    lra_s = f" LRA={lra:.1f}LU" if lra is not None else ""
    summary = (f"Metering: peak={pk:.2f} dBFS, true_peak={tpk:.2f} dBTP, RMS={rms:.1f} dBFS, crest={crest:.1f} dB,"
               f"{vu_s}{lra_s}, flat_tops={ft_pm:.1f}/m, shimmer_p90={shimmer:.3f},{kb_str} "
               f"6-band=[sub {sub_b:.2f} bass {bass_b:.2f} lmid {lmid_b:.2f} mid {mid_b:.2f} hi {hi_b:.2f} air {air_b:.4f}]{stems_s}")
    return (len(errs) == 0), errs, summary


def do_play(room, hearing, args, zap=None):
    spec, expect = args.get("etude"), str(args.get("expect", "")).strip()
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except ValueError as e:
            return f"The etude is not valid JSON ({e}). Nothing was played."
    if isinstance(spec, dict):
        spec = etude._normalize_spec(spec)
    if not expect:
        return 'Say what you expect to hear first: play needs "expect". Nothing was played.'
    key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]
    last = room.s.get("repeat") or {}
    same = last.get("n", 0) + 1 if last.get("key") == key else 1
    room.s["repeat"] = {"key": key, "n": same, "take": last.get("take") if same > 1 else None}
    if shutil.disk_usage(room.dir).free < DISK_FLOOR:
        room.log("refused", why="disk")
        return "Nothing was played: the computer's disk is nearly full. The session is closing."
    try:
        nv = etude.novelty(spec) if isinstance(spec, dict) else None
    except Exception:                                            # a malformed etude: the render says what is wrong
        nv = None
    if (room.s.get("study") or {}).get("compose") and isinstance(spec, dict):
        st_cur = room.s.get("study") or {}
        st_prof = st_cur.get("profile") if isinstance(st_cur.get("profile"), dict) else None
        min_piece_s = (float(st_prof.get("min_seconds", 210.0)) if st_prof else
                       (210.0 if (st_cur.get("white_rooms") or st_cur.get("horror_luciano") or st_cur.get("electro_horror") or st_cur.get("carte_blanche") or st_cur.get("booka_perlon")) else (180.0 if st_cur.get("rominimal") else MIN_PIECE)))
        try:
            secs0 = nv[0] if nv else etude.form(spec)[0]
        except Exception:
            secs0 = None
        if secs0 is not None and secs0 < min_piece_s:
            room.log("refused", why="short", seconds=round(secs0, 1))
            bpm0 = spec.get("bpm", 120) if isinstance(spec.get("bpm"), (int, float)) and spec.get("bpm") > 0 else 120
            return (f"Nothing was played: this piece runs {secs0:.0f} s. In this study every piece is at least "
                    f"{min_piece_s / 60:.1f} minutes ({min_piece_s:.0f} s) long, sketches included. A section of 64 rows at OneX lasts 960/bpm "
                    f"seconds ({960 / bpm0:.1f} s at {bpm0:g} bpm), so {min_piece_s:.0f} s needs at least {math.ceil(min_piece_s * bpm0 / 960)} "
                    "chain entries of 64 rows (aim for ~4 minutes across 12-14 distinct sections!).")
        try:
            st_mode = ("booka_perlon" if st_cur.get("booka_perlon") else
                       "carte_blanche" if st_cur.get("carte_blanche") else
                       "electro_horror" if st_cur.get("electro_horror") else
                       "horror_luciano" if st_cur.get("horror_luciano") else
                       "white_rooms" if st_cur.get("white_rooms") else
                       "rominimal" if st_cur.get("rominimal") else
                       "perlon_horror" if st_cur.get("perlon_horror") else
                       "bassqueen" if st_cur.get("bassqueen") else
                       "overlook" if st_cur.get("overlook") else
                       "soundtrack" if st_cur.get("soundtrack") else "electro")
            audit0 = etude.structure_audit(spec, mode=st_mode, profile=st_prof)
        except Exception:
            audit0 = None
        if audit0 is not None and audit0["errors"]:
            room.log("refused", why="standards", errors=audit0["errors"], audit={k: v for k, v in audit0.items() if k != "errors"})
            bullets = "\n".join(f"  - {e}" for e in audit0["errors"])
            return (f"Nothing was played: this piece failed the producer's Round 3 electro/engineering standards before rendering "
                    f"({audit0['bpm']:g} BPM, {audit0['active_lanes']} lanes, {audit0['notes_per_s']} hits/s, "
                    f"kick_in={audit0['kick_pct']:.0f}%, kb_overlap={audit0['kb_overlap_pct']:.1f}%):\n{bullets}\n"
                    'Fix every item above and send again. Tip: use "studio_kick", "studio_snare", "studio_hats", '
                    '"studio_toms", compact "grid" shorthands, section "base"/"drop", and "master": true (see manual("etude") & manual("song")).')
        if nv:
            n_secs_found = etude.form(spec)[2]
            if n_secs_found < 5:
                room.log("refused", why="sections", n_secs=n_secs_found)
                return (f"Nothing was played: only {n_secs_found} distinct section(s) were played in the chain (need at least 5 "
                        'genuinely different sections: e.g. intro, groove, development, breakdown, climax, outro). '
                        'Make sure your chain visits >=5 different sections whose notes actually differ (use section "base" + new lane grids/pitches).')
    root = None
    if nv:
        seconds, bars, why = nv
        if why:
            room.log("refused", why="repetition", detail=why)
            hint_chain = ""
            if isinstance(spec, dict) and isinstance(spec.get("song"), dict):
                s_list = spec["song"].get("sections") or []
                c_list = spec["song"].get("chain") or []
                if len(s_list) >= 5 and len(c_list) >= 8:
                    sug = etude.suggest_non_repeating_chain(len(s_list), len(c_list))
                    hint_chain = f"\nSuggested valid non-repeating chain ({len(sug)} entries across {len(s_list)} sections): {sug}"
            return f"Nothing was played: {why}.{hint_chain}"
        if seconds > etude.LOOP_SECONDS and (room.s.get("study") or {}).get("compose"):
            try:
                fx0 = effects_used(spec)
            except Exception:                                    # a malformed mix: the render says what is wrong
                fx0 = None
            if fx0 is not None and len(fx0) < FX_MIN:
                tried = {e for pc in room.s.get("pieces", []) for e in pc.get("effects") or []}
                fresh = [e for e in ("room", "ring", "duck", "bend", "insert", "cathedral", "delay") if e not in tried]
                room.log("refused", why="effects", effects=fx0)
                return (f"Nothing was played: this piece uses {len(fx0)} kind{'s' if len(fx0) != 1 else ''} of effect"
                        f"{' (' + ', '.join(fx0) + ')' if fx0 else ''}. Every piece in this study uses at least {FX_MIN} "
                        "different kinds: a room, a ring or a duck on a group of the mix buses (manual(\"mix\")), a delay "
                        "send, a BEND send, a lane insert (manual(\"fx\")), or the Cathedral (manual(\"patch:cathedral\"))."
                        " Two lanes on the delay are still one kind."
                        + (f" Not yet in any of your pieces: {', '.join(fresh)}." if fresh else ""))
        mine, best, near = set(bars), 0.0, None
        for pc in room.s.get("pieces", []):
            j = len(mine & set(pc["bars"])) / max(1, len(mine | set(pc["bars"])))
            if j > best:
                best, near = j, pc
        twin = next((pc for pc in room.s.get("pieces", []) if pc.get("shape") == shape_of(spec)), None)
        if twin and not (near and best >= SIMILAR):              # the same plan with new notes is still that piece
            near, best = twin, None
        if near and (best is None or best >= SIMILAR):
            root = near["root"]
            family_objs = [pc for pc in room.s["pieces"] if pc["root"] == root]
            family = [pc["take"] for pc in family_objs]
            if near.get("key") == key:
                room.log("refused", why="replay", take=near["take"])
                return (f"Nothing was played: this is the same piece as take {near['take']:04d}, note for note and "
                        "setting for setting, and it would sound the same. Write a new piece.")
            # Allow up to 5 engineering polish revisions until a piece passes the standards gate!
            rev_cap = REVISIONS if any(pc.get("gate_pass") for pc in family_objs) else 5
            if len(family) > rev_cap:
                room.log("refused", why="revisions", root=root, near=near["take"], shared=None if best is None else round(best, 2))
                how = (f"shares {best:.0%} of its bars with" if best is not None else
                       "has the same tempo, machines and order of sections as")
                return (f"Nothing was played: this piece {how} take {near['take']:04d}, so it "
                        f"is another version of the piece first played as take {root:04d}, which has had its "
                        f"{rev_cap} revisions (takes {', '.join(f'{t:04d}' for t in family[1:])}). Write a new piece: "
                        "new sections, another tempo, key and set of machines, another form.")
    if same > REPEATS:                                           # Leviathan would render the identical sound again
        room.log("repeat", n=same, take=last.get("take"))
        which = f"take {last['take']:04d}" if last.get("take") else "the last one"
        return (f"Nothing was played: this is the same etude as {which}, asked for {same} times running. Leviathan plays "
                "it identically every time, so there is nothing new to hear. Change a machine, a parameter, the notes or "
                'the tempo, or pick a machine you have not played yet from manual("machines").')
    # U1: Fast 2.5s single-pattern --stems gain-staging pre-flight BEFORE committing a full 70s render!
    if nv and nv[0] > etude.LOOP_SECONDS and (room.s.get("study") or {}).get("compose") and isinstance(spec, dict) and spec.get("master", False):
        st_cur_pf = room.s.get("study") or {}
        pf_mode = ("booka_perlon" if st_cur_pf.get("booka_perlon") else
                   "carte_blanche" if st_cur_pf.get("carte_blanche") else
                   "electro_horror" if st_cur_pf.get("electro_horror") else
                   "horror_luciano" if st_cur_pf.get("horror_luciano") else
                   "white_rooms" if st_cur_pf.get("white_rooms") else
                   "rominimal" if st_cur_pf.get("rominimal") else
                   "perlon_horror" if st_cur_pf.get("perlon_horror") else
                   "bassqueen" if st_cur_pf.get("bassqueen") else
                   "overlook" if st_cur_pf.get("overlook") else
                   "soundtrack" if st_cur_pf.get("soundtrack") else "electro")
        pf = etude.preflight_stems(spec, mode=pf_mode)
        if pf.get("ok") and not pf.get("passed"):
            room.log("refused", why="preflight_stems", elapsed_s=pf.get("elapsed_s"),
                     errors=pf["errors"], stems=pf.get("stems"))
            bullets = "\n".join(f"  - {e}" for e in pf["errors"])
            return (f"Nothing was played (fast {pf.get('elapsed_s', 2.5):.1f}s single-pattern --stems pre-flight caught gain-staging issues BEFORE the full render!):\n"
                    f"{bullets}\n"
                    'Fix the lane levels/sends with song_setup(..., reset_sections=false) (your sections & song_patch are preserved!) and call song_play again.')
    room.s["take"] += 1
    n = room.s["take"]
    if same == 1:
        room.s["repeat"]["take"] = n
    folder = room.dir / "takes" / f"{n:04d}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "etude.json").write_text(json.dumps({"expect": expect, "etude": spec}, indent=1))
    r = etude.render(spec, folder)
    if not r["ok"]:
        room.log("play", take=n, expect=expect, etude=spec, ok=False, error=r["error"])
        return (f"Take {n:04d} was not played: {r['error']}\nThe shape of an etude: " +
                '{"bpm": 120, "rows": 16, "loops": 2, "lanes": [{"machine": "fm4", "params": {"Cutoff": 0.6}, "level": 0.7, '
                '"pan": 0.3, "delay_send": 0.2, "notes": [[row, midi, velocity, gate], ...]}]}')
    long_take = r["seconds"] > etude.LOOP_SECONDS
    flac = None
    if long_take:
        used_bytes = sum(f.stat().st_size for f in LISTEN.glob("*.flac")) if LISTEN.exists() else 0
        flac = LISTEN / f"take-{n:04d}.flac" if used_bytes < LISTEN_BUDGET else None
        if not flac:
            print(f"[room] the long-piece copies have reached {used_bytes / 1e9:.1f} GB; take {n:04d} is not copied", flush=True)
    h = hearing.hear(r["wav"], room.dir / "spool" / f"take-{n:04d}.npy", room.dir / "spool" / f"sides-{n:04d}.npy", folder,
                     room.dir / "spool" / f"take-{n:04d}-part" if long_take else None, flac)
    if long_take:
        Path(r["wav"]).unlink(missing_ok=True)                   # the FLAC is the copy to keep; the etude re-renders it
    def place(i):
        ln = spec["lanes"][i]
        bits = [f"pan {float(ln['pan']):+.2f}" if ln.get("pan") else "centre"]
        bits += [f"{k} {ln[k]}" for k in ("delay_send", "fx_send") if ln.get(k)]
        return ", ".join(bits)
    lanes = " · ".join(
        f"{l['lane']} {l['machine']} silent" if l.get("silent") else
        f"{l['lane']} {l['machine']} RMS {l['rms_dbfs']} peak {l['peak_dbfs']} dBFS, centroid {l['centroid_hz']} Hz, {place(l['lane'])}"
        for l in r["lane_levels"])
    warn = ("\nWarnings: " + " | ".join(r["warnings"])) if r["warnings"] else ""
    if not h.get("ok"):
        room.log("play", take=n, expect=expect, etude=spec, ok=True, heard=False, error=h.get("error"), lanes=r["lane_levels"])
        return f"Take {n:04d} rendered ({r['seconds']} s) but could not be heard: {h.get('error')}\nLanes: {lanes}{warn}"
    p = h["profile"]
    quiet = " This take is close to silence." if p["rms_dbfs"] < -60 else ""
    ears_mid = ears_side = None
    if zap is not None and p["rms_dbfs"] > -70:                 # each sound gets a listen of its own
        ears_mid = zap.listen(room.dir / "spool" / f"take-{n:04d}.npy")
        if p.get("sides_heard") and room.sides:
            ears_side = zap.listen(room.dir / "spool" / f"sides-{n:04d}.npy")
    if ears_side:
        ears = f'Ears, mid (left plus right): "{ears_mid}"\nEars, sides alone (left minus right): "{ears_side}"\n'
    else:
        ears = f'Ears: "{ears_mid}"\n' if ears_mid else ""
    over_time, ears_parts = "", []
    for part in p.get("parts") or []:
        words = zap.listen(Path(part["tokens"])) if zap is not None and part["rms_dbfs"] > -70 else ""
        Path(part["tokens"]).unlink(missing_ok=True)
        ears_parts.append(words)
        t = int(part["start"])
        over_time += (f'\n  {t // 60}:{t % 60:02d}  RMS {part["rms_dbfs"]:.1f} dBFS, centroid {part["centroid_hz"]} Hz'
                      + (f', ears: "{words}"' if words else ""))
    if over_time:
        over_time = "\nOver time, in 30-second parts (the ears above heard the middle):" + over_time
    flags = stereo_flags(p, spec, r["lane_levels"])
    flag = ("\n" + " ".join(flags)) if flags else ""
    used = [str(ln.get("machine")) for ln in spec["lanes"]]
    room.played().update(used)
    st = room.s.get("study") or {}
    on = (st["machine"] in used) if st and st.get("machine") else None
    secs_line = ""
    played = r.get("sections_played") or []
    if spec.get("song") is not None and len(played) > 1:
        secs_line = ("\nSection by section, as played (section letter, loudness dBFS, centroid Hz):\n  " +
                     " · ".join(f'{chr(65 + x["section"])} {x["rms_dbfs"]:.0f}/{x["centroid_hz"]}' for x in played))
        lanes_of = {}
        for x in played:
            lanes_of.setdefault(x["section"], set()).update(x["lanes"])
        secs_line += "\nLanes sounding: " + "; ".join(f'{chr(65 + k)} {",".join(map(str, sorted(v))) or "none"}'
                                                     for k, v in sorted(lanes_of.items()))
        span = max(x["rms_dbfs"] for x in played) - min(x["rms_dbfs"] for x in played)
        n_lanes = len({i for v in lanes_of.values() for i in v})
        if long_take and not st.get("compose") and span < DYNAMICS:
            flag += (f"\n(From its quietest section to its loudest, this piece changes by only {span:.0f} dB. Lane levels "
                     "are the same in every section, so a quiet section needs fewer lanes and softer velocities, and a "
                     f"loud one more lanes and harder velocities: aim for {DYNAMICS:.0f} dB or more between them.)")
        if long_take and n_lanes > 1 and all(len(v) == n_lanes for v in lanes_of.values()):
            flag += ("\n(Every lane plays in every section. Leave lanes out of some sections: that is what makes a "
                     "section sparse, and it makes their return an event.)")
    if long_take and st.get("compose"):
        mine = sorted({str(ln.get("machine")) for ln in spec["lanes"]})
        twin = [pc["take"] for pc in room.s.get("pieces", []) if pc["machines"] == mine and pc["root"] != root]
        if twin and not root:
            flag += (f"\n(This piece uses the same machines as take {twin[-1]:04d}. Next time choose another set of synths: "
                     f"{fresh_machines(room, mine)}.)")
    fx = effects_used(spec)
    gate_pass, gate_errs, meter_line = True, [], ""
    if long_take and st.get("compose"):
        st_mode = ("booka_perlon" if (st or {}).get("booka_perlon") else
                   "carte_blanche" if (st or {}).get("carte_blanche") else
                   "electro_horror" if (st or {}).get("electro_horror") else
                   "horror_luciano" if (st or {}).get("horror_luciano") else
                   "white_rooms" if (st or {}).get("white_rooms") else
                   "rominimal" if (st or {}).get("rominimal") else
                   "perlon_horror" if (st or {}).get("perlon_horror") else
                   "bassqueen" if (st or {}).get("bassqueen") else
                   "overlook" if (st or {}).get("overlook") else
                   "soundtrack" if (st or {}).get("soundtrack") else "electro")
        gate_pass, gate_errs, meter_line = audio_engineering_gate(
            spec, r, p, mode=st_mode, profile=(st or {}).get("profile") if isinstance((st or {}).get("profile"), dict) else None)
        if not gate_pass:
            if flac and flac.exists():
                flac.unlink(missing_ok=True)                     # never promote failing takes to listen/long!
                flac = None
            flag += ("\nSTANDARDS GATE FAILED (NOT PROMOTED — revise and fix these measurements):\n"
                     + "\n".join(f"  - {e}" for e in gate_errs))
        else:
            flag += "\nSTANDARDS GATE PASS! Promoted to listen/long for the producer & PC MERT evaluation."
    if st and st.get("machine") and not on:
        flag += f'\n(This take does not use "{st["machine"]}", the machine of this study.)'
    room.log("play", take=n, expect=expect, etude=spec, ok=True, heard=True, profile=p, lanes=r["lane_levels"],
             warnings=r["warnings"], loops=r["loops"], seconds=r["seconds"], flags=flags, ears_mid=ears_mid, ears_side=ears_side,
             study=st.get("machine") or ("compose" if st.get("compose") else None), on_study=on,
             ears_parts=ears_parts or None, flac=str(flac) if flac and flac.exists() else None,
             gate_pass=gate_pass if (long_take and st.get("compose")) else None,
             gate_errors=gate_errs if (long_take and st.get("compose") and not gate_pass) else None,
             probe_overall=r.get("probe_overall") or None,
             stems_rms=r.get("stems_rms") or None)
    next_form, form_of = "", None
    st_prof = st.get("profile") if isinstance(st.get("profile"), dict) else None
    prof_forms = ([f"Slot {sl.get('slot', i + 1)} ({sl.get('title_hint', f'Track {i + 1}')}): {sl.get('bpm', '')} BPM, {sl.get('key', '')}, {sl.get('vibe', '')}"
                   for i, sl in enumerate(st_prof.get("slots") or [])] if st_prof else [])
    active_forms = (prof_forms if prof_forms else
                    BOOKA_PERLON_FORMS if st.get("booka_perlon") else
                    CARTE_BLANCHE_FORMS if st.get("carte_blanche") else
                    ELECTRO_HORROR_FORMS if st.get("electro_horror") else
                    HORROR_LUCIANO_FORMS if st.get("horror_luciano") else
                    WHITE_ROOMS_FORMS if st.get("white_rooms") else
                    ROMINIMAL_FORMS if st.get("rominimal") else
                    PERLON_HORROR_FORMS if st.get("perlon_horror") else
                    BASSQUEEN_FORMS if st.get("bassqueen") else
                    OVERLOOK_FORMS if st.get("overlook") else
                    SOUNDTRACK_FORMS if st.get("soundtrack") else FORMS)
    first_family_pass = (not root) or (not any(pc.get("gate_pass") for pc in room.s.get("pieces", []) if pc["root"] == root))
    if nv and long_take and gate_pass and first_family_pass and st.get("compose"):  # advance form on first gate-pass of piece
        pf_floor = int(st_prof.get("take_floor", 0)) if st_prof else 0
        pf_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= pf_floor) if st_prof else 0
        bp_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4261)
        cb_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4213)
        eh_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4157)
        hl_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4125)
        wr_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4085)
        rm_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4041)
        ph_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4020)
        bq_before = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 3929)
        form_idx = ((pf_before % len(active_forms)) if prof_forms else
            (bp_before % len(active_forms)) if st.get("booka_perlon") else (
            (cb_before % len(active_forms)) if st.get("carte_blanche") else (
            (eh_before % len(active_forms)) if st.get("electro_horror") else (
            (hl_before % len(active_forms)) if st.get("horror_luciano") else (
                (wr_before % len(active_forms)) if st.get("white_rooms") else (
                    (rm_before % len(active_forms)) if st.get("rominimal") else (
                        (ph_before % len(active_forms)) if st.get("perlon_horror") else (
                            (bq_before % len(active_forms)) if st.get("bassqueen") else (room.s.get("form_n", 0) % len(active_forms))))))))))
        form_of = active_forms[form_idx].split(":")[0]
        room.s["form_n"] = room.s.get("form_n", 0) + 1
        next_idx = (((pf_before + 1) % len(active_forms)) if prof_forms else
            ((bp_before + 1) % len(active_forms)) if st.get("booka_perlon") else (
            ((cb_before + 1) % len(active_forms)) if st.get("carte_blanche") else (
            ((eh_before + 1) % len(active_forms)) if st.get("electro_horror") else (
            ((hl_before + 1) % len(active_forms)) if st.get("horror_luciano") else (
                ((wr_before + 1) % len(active_forms)) if st.get("white_rooms") else (
                    ((rm_before + 1) % len(active_forms)) if st.get("rominimal") else (
                        ((ph_before + 1) % len(active_forms)) if st.get("perlon_horror") else (
                            ((bq_before + 1) % len(active_forms)) if st.get("bassqueen") else (room.s["form_n"] % len(active_forms))))))))))
        next_form = f"\nYour next new piece: {active_forms[next_idx]}."
    elif root:
        form_of = next((pc.get("form") for pc in room.s.get("pieces", []) if pc["take"] == root), None)
    if nv and (long_take or root):                               # long pieces, and songs that revise one
        preset_used = (room.s.get("draft") or {}).get("patch_preset")
        room.s.setdefault("pieces", []).append({"take": n, "root": root or n, "key": key, "bars": sorted(set(nv[1])),
                                                "form": form_of, "shape": shape_of(spec), "effects": fx,
                                                "sequencers": etude.sequencer_names_in(spec),
                                                "patch_preset": preset_used,
                                                "gate_pass": gate_pass,
                                                "seconds": r["seconds"], "bpm": spec.get("bpm", 120), "expect": expect[:120],
                                                "machines": sorted({str(ln.get("machine")) for ln in spec["lanes"]})})
        room.save()
    if nv and long_take and gate_pass and st.get("compose"):
        nxt_p = next_sequencer_preset(room, overlook=bool(st.get("overlook")), bassqueen=bool(st.get("bassqueen")),
                                      perlon_horror=bool(st.get("perlon_horror")), rominimal=bool(st.get("rominimal")),
                                      white_rooms=bool(st.get("white_rooms")), horror_luciano=bool(st.get("horror_luciano")),
                                      electro_horror=bool(st.get("electro_horror")), carte_blanche=bool(st.get("carte_blanche")),
                                      booka_perlon=bool(st.get("booka_perlon")),
                                      profile=st.get("profile") if isinstance(st.get("profile"), dict) else None)
        next_form += f'\nYour next assigned oddball sequencer preset: "{nxt_p}" ({preset_hint_call(nxt_p, t_ln=4, d_ln=5, s_ln=2)}) — try it on your next new track!'
    for old in sorted((room.dir / "takes").iterdir())[:-KEEP_WAVS]:        # keep the etudes, drop old audio (keep project/probe on promoted takes)
        if not (LISTEN / f"take-{old.name}.flac").exists():
            for f in ("take.wav", "project.leviathan.json", "probe.json"):
                (old / f).unlink(missing_ok=True)
    meter_block = f"\n{meter_line}" if meter_line else ""
    expect_warn = etude.check_expect_sanity(expect, spec)
    return (f"Listen to this music:{SOUND} (take {n:04d})\n{ears}"
            f"{r['seconds']} s played ({r['loops']} pass{'es' if r['loops'] > 1 else ''}) + {r['tail']} s tail.{quiet} "
            f"Peak {p['peak_dbfs']:.1f} dBFS, RMS {p['rms_dbfs']:.1f} dBFS, crest {p['crest_db']:.1f} dB.\n"
            f"Energy: sub {pct(p['sub'])}, low {pct(p['low'])}, low-mid {pct(p['lowmid'])}, high {pct(p['high'])}, "
            f"air {pct(p['air'])}. Centroid {p['centroid_hz']:.0f} Hz. Onsets {p.get('onsets_per_s', 0)}/s.{meter_block}\n"
            f"{stereo_line(p)}{flag}{expect_warn}\nLanes: {lanes}{warn}{secs_line}{over_time}{next_form}")


def new_study(room):
    """Pick the least-known machine and the next technique; remember them; return the brief for the player."""
    ms, s = etude.machines(), room.s
    have, plays = room.lessons(), room.played()
    studied = [m for m in s.get("studied", []) if m in ms]
    cands = [m for m in ms if m not in SILENT and m not in etude.STUDIO_KITS]
    if all(m in studied for m in cands):
        studied = []                                             # every machine has had a study: go round again
    _BUILTIN_MODES = ("compose", "soundtrack", "overlook", "bassqueen", "perlon_horror", "rominimal", "white_rooms", "horror_luciano", "electro_horror", "carte_blanche", "booka_perlon")
    while FORCED and FORCED[0] not in _BUILTIN_MODES and not FORCED[0].startswith("profile:") and sp.resolve_profile_path(FORCED[0]) is None and FORCED[0].split("@")[0].split(":")[0] not in ms:
        FORCED.pop(0)
    if FORCED and (FORCED[0].startswith("profile:") or (FORCED[0] not in _BUILTIN_MODES and sp.resolve_profile_path(FORCED[0]) is not None)):
        prof_arg = FORCED.pop(0)
        prof = sp.load_profile(prof_arg)
        last = s.get("study") or {}
        st = {"n": last.get("n", 0) + 1, "machine": None, "compose": True,
              "profile": prof, "profile_name": prof["name"],
              "technique": last.get("technique", 0)}
        s.update(study=st)
        room.save()
        room.log("study", **{k: v for k, v in st.items() if k != "profile"})
        print(f"[study] {st['n']}: profile:{prof['name']}, {len(s.get('pieces', []))} long pieces before", flush=True)
        return study_text(room, st)
    if FORCED and FORCED[0] in _BUILTIN_MODES:
        kind = FORCED.pop(0)
        last = s.get("study") or {}
        st = {"n": last.get("n", 0) + 1, "machine": None, "compose": True,
              "soundtrack": (kind == "soundtrack"), "overlook": (kind == "overlook"),
              "bassqueen": (kind == "bassqueen"), "perlon_horror": (kind == "perlon_horror"),
              "rominimal": (kind == "rominimal"), "white_rooms": (kind == "white_rooms"),
              "horror_luciano": (kind == "horror_luciano"), "electro_horror": (kind == "electro_horror"),
              "carte_blanche": (kind == "carte_blanche"), "booka_perlon": (kind == "booka_perlon"),
              "technique": last.get("technique", 0)}
        s.update(study=st)
        room.save()
        room.log("study", **st)
        print(f"[study] {st['n']}: {kind}, {len(s.get('pieces', []))} long pieces before", flush=True)
        return study_text(room, st)
    pick = FORCED.pop(0) if FORCED else None                     # "coda:play": a playing study, not a knob sweep
    pick, _, tech = (pick or "").partition("@")                  # "gendyn@patch": this study's technique, by name
    slug = pick.split(":")[0] if pick else min(cands, key=lambda m: (m in studied, m in have, plays.get(m, 0)))
    last = s.get("study") or {}
    st = {"n": last.get("n", 0) + 1, "machine": slug, "technique": (last.get("technique", -1) + 1) % len(TECHNIQUES)}
    named = [i for i, t in enumerate(TECHNIQUES) if tech and t[0].lower().startswith(tech.lower())]
    if named:
        st["technique"] = named[0]
    if pick and pick.endswith(":play"):
        st["play"] = True
    s.update(study=st, studied=studied + [slug])
    room.save()
    room.log("study", **st, plays_before=plays.get(slug, 0))
    print(f"[study] {st['n']}: {slug} ({plays.get(slug, 0)} takes before), technique: {TECHNIQUES[st['technique']][0]}", flush=True)
    return study_text(room, st)


CODA_V2_NOTE = ("\nCoda Vowel was updated on 14 December. Vowel now also opens an air-sac valve: 0 (a) keeps the "
                "full bright click, 1 (i) muffles the top end, so a and i are much further apart than before. Your "
                "lesson was written on the old version: check what it says about tone again. It now also has nine more knobs "
                "(8-16: OffAxis, Shunt, Profile, Coartic, PulseGate, FormantQ, InGain, Spread, Strike) and an excite "
                "input that plays another lane through the whale's head: see manual(\"coda\").")


def play_topic(st):
    """A playing study's findings get their own lesson, so they don't crowd out the knob lesson."""
    return f'{st["machine"]} exchanges'


def play_text(room, st):
    slug, have = st["machine"], room.page(only=st["machine"])
    topic = play_topic(st)
    had = room.page(only=topic)
    return (f'Study {st["n"]}: playing "{slug}". You have about {STUDY_MIN:.0f} minutes.\n'
            "You already know its knobs: your lesson is below. Do not sweep knobs in this study, and do not play it "
            "alone with one note. Play it as a voice, the way whales use it: in exchanges.\n"
            "1. Two coda lanes answering each other. Give them different settings so they are two different speakers "
            "(for example one at Vowel 0 and one at Vowel 1, or different SacLen and Rhythm), and pan them a little "
            "apart, within -0.4 to +0.4. One speaks; the other answers in the gap after the first coda has finished.\n"
            "2. Every strike on a lane uses that lane's knobs; what changes from strike to strike on one lane is the "
            "note's pitch, velocity and timing. So make phrases: let the pitch rise or fall across a lane's strikes, "
            "like intonation in a sentence, and vary how hard each strike is.\n"
            "3. Give the exchange room: 32 to 64 rows, a slower tempo, and codas that do not overlap.\n"
            "4. Try a few kinds of exchange: an echo (the answer copies the call), a contrast (the answer changes "
            "vowel or rhythm), an interruption, a long silence before the answer.\n"
            f'5. Listen for which exchanges sound like a conversation and which sound like a pattern. Write what you '
            f'find as its own lesson with learn("{topic}", ...). Leave your lesson on "{slug}" (the knobs) as it is.'
            + (f"\nYour lesson on its knobs: {have}" if have else "")
            + (CODA_V2_NOTE if slug == "coda" and have else "")
            + (f'\nYour lesson on "{topic}" so far: {had}' if had else ""))


def study_minutes(st):
    return COMPOSE_MIN if (st or {}).get("compose") else STUDY_MIN


def effects_used(spec):
    """The effects a take uses, by name, for the composing study's feedback and the pieces list."""
    lanes = [ln for ln in spec.get("lanes", []) if isinstance(ln, dict)]
    mix, extra, out = spec.get("mix") or {}, spec.get("extra") or {}, []
    if any((ln.get("delay_send") or 0) > 0 for ln in lanes) or any(
            isinstance(mix.get(g), dict) and (mix[g].get("delay_send") or 0) > 0 for g in "ABCD"):
        out.append("delay")
    if any((ln.get("fx_send") or 0) > 0 for ln in lanes) or extra.get("master_send") or any(
            isinstance(mix.get(g), dict) and (mix[g].get("fx_send") or 0) > 0 for g in "ABCD"):
        out.append("bend")
    if any(isinstance(ln.get("insert"), dict) and ln["insert"].get("kind", "off") != "off" for ln in lanes):
        out.append("insert")
    if spec.get("patch"):
        seqs = etude.sequencer_names_in(spec)
        if seqs:
            for nm in seqs:
                if nm not in out:
                    out.append(nm)
        else:
            out.append("cathedral" if "cathedral" in json.dumps(spec["patch"]) else "patch")
    strips = [v for v in mix.values() if isinstance(v, dict)]
    if any((s.get("room_send") or 0) > 0 for s in strips):
        out.append("room")
    if any(s.get("ring") for s in strips):
        out.append("ring")
    if any(s.get("duck") for s in strips):
        out.append("duck")
    return out


def shape_of(spec):
    """A piece's plan without its notes: tempo, machines and the order its sections play in."""
    song = spec.get("song") if isinstance(spec.get("song"), dict) else {}
    chain = song.get("chain", list(range(len(song.get("sections") or []))))
    return json.dumps([spec.get("bpm", 120), sorted({str(ln.get("machine")) for ln in spec.get("lanes", [])
                                                     if isinstance(ln, dict)}), chain])


def fresh_machines(room, avoid=()):
    """Synth machines no long piece has used yet (or least used), excluding drum/retired machines."""
    used = collections.Counter(m for pc in room.s.get("pieces", []) for m in pc["machines"])
    skip = SILENT | set(avoid) | etude.DRUM_MACHINES | {"perc", "fmperc", "kick"}
    pool = [m for m in etude.machines() if m not in skip]
    return ", ".join(sorted(pool, key=lambda m: (used[m], m))[:10])


SEQ_ROTATION = (
    "double_helix",
    "kinetic_dream",
    "yarrow_kamea",
    "dream_echo",
    "lattice_bindubba",
    "wheel_counter",
    "sigil_dream",
    "seance_ghost",
    "watchtower_dream",
    "namagiri_dream",
)


OVERLOOK_SEQ_ROTATION = (
    "lattice_bindubba",
    "sigil_dream",
    "double_helix",
    "watchtower_dream",
    "seance_ghost",
    "yarrow_kamea",
)


BASSQUEEN_SEQ_ROTATION = (
    "lattice_bindubba",
    "sigil_dream",
    "seance_ghost",
    "double_helix",
    "watchtower_dream",
    "yarrow_kamea",
)


PERLON_HORROR_SEQ_ROTATION = (
    "watchtower_dream",
    "lattice_bindubba",
    "seance_ghost",
    "yarrow_kamea",
    "sigil_dream",
    "double_helix",
)


ROMINIMAL_SEQ_ROTATION = (
    "sigil_dream",
    "double_helix",
    "yarrow_kamea",
    "lattice_bindubba",
    "watchtower_dream",
    "seance_ghost",
)


WHITE_ROOMS_SEQ_ROTATION = (
    "watchtower_dream",
    "double_helix",
    "seance_ghost",
    "sigil_dream",
    "yarrow_kamea",
    "lattice_bindubba",
)


HORROR_LUCIANO_SEQ_ROTATION = (
    "watchtower_dream",
    "seance_ghost",
    "double_helix",
    "lattice_bindubba",
    "yarrow_kamea",
    "namagiri_dream",
)


ELECTRO_HORROR_SEQ_ROTATION = (
    "watchtower_dream",
    "double_helix",
    "namagiri_dream",
    "seance_ghost",
    "yarrow_kamea",
)


CARTE_BLANCHE_SEQ_ROTATION = (
    "shield_geomancy",
    "parametron_vote",
    "double_helix",
    "seance_ghost",
    "yarrow_kamea",
    "watchtower_dream",
    "lattice_bindubba",
    "sigil_dream",
    "namagiri_dream",
)


BOOKA_PERLON_SEQ_ROTATION = (
    "shield_geomancy",
    "lattice_bindubba",
    "parametron_vote",
    "yarrow_kamea",
    "watchtower_dream",
    "double_helix",
    "seance_ghost",
)


def next_sequencer_preset(room, overlook=False, bassqueen=False, perlon_horror=False, rominimal=False, white_rooms=False, horror_luciano=False, electro_horror=False, carte_blanche=False, booka_perlon=False, profile=None):
    """Pick the least-used oddball sequencer preset across gate-passing pieces so Inkling tours all of them."""
    rot = (tuple(profile.get("seq_rotation") or BOOKA_PERLON_SEQ_ROTATION) if isinstance(profile, dict) else
           BOOKA_PERLON_SEQ_ROTATION if booka_perlon else
           CARTE_BLANCHE_SEQ_ROTATION if carte_blanche else
           ELECTRO_HORROR_SEQ_ROTATION if electro_horror else
           HORROR_LUCIANO_SEQ_ROTATION if horror_luciano else
           WHITE_ROOMS_SEQ_ROTATION if white_rooms else
           ROMINIMAL_SEQ_ROTATION if rominimal else
           PERLON_HORROR_SEQ_ROTATION if perlon_horror else
           BASSQUEEN_SEQ_ROTATION if bassqueen else
           OVERLOOK_SEQ_ROTATION if overlook else SEQ_ROTATION)
    counts = {p: 0 for p in rot}
    for pc in room.s.get("pieces", []):
        if not pc.get("gate_pass"):
            continue
        if isinstance(profile, dict) and pc.get("take", 0) < int(profile.get("take_floor", 0)):
            continue
        if booka_perlon and pc.get("take", 0) < 4261:
            continue
        if carte_blanche and pc.get("take", 0) < 4213:
            continue
        if electro_horror and pc.get("take", 0) < 4157:
            continue
        if horror_luciano and pc.get("take", 0) < 4125:
            continue
        if white_rooms and pc.get("take", 0) < 4085:
            continue
        if rominimal and pc.get("take", 0) < 4041:
            continue
        if perlon_horror and pc.get("take", 0) < 4020:
            continue
        if bassqueen and pc.get("take", 0) < 3929:
            continue
        if overlook and pc.get("take", 0) < 3861:
            continue
        pp = pc.get("patch_preset")
        if pp in counts:
            counts[pp] += 1
            continue
        seqs = set(pc.get("sequencers") or [])
        if not seqs:
            continue
        if "shield" in seqs and "shield_geomancy" in counts:
            counts["shield_geomancy"] += 1
        elif "parametron" in seqs and "parametron_vote" in counts:
            counts["parametron_vote"] += 1
        elif "double_helix" in seqs and "double_helix" in counts:
            counts["double_helix"] += 1
        elif "kinetic" in seqs and "kinetic_dream" in counts:
            counts["kinetic_dream"] += 1
        elif ("kamea" in seqs or "yarrow" in seqs) and "yarrow_kamea" in counts:
            counts["yarrow_kamea"] += 1
        elif "lattice" in seqs and "lattice_bindubba" in counts:
            counts["lattice_bindubba"] += 1
        elif ("wheel" in seqs or "counter2" in seqs) and "wheel_counter" in counts:
            counts["wheel_counter"] += 1
        elif "sigil" in seqs and "sigil_dream" in counts:
            counts["sigil_dream"] += 1
        elif "seance" in seqs and "seance_ghost" in counts:
            counts["seance_ghost"] += 1
        elif "watchtower" in seqs and "watchtower_dream" in counts:
            counts["watchtower_dream"] += 1
        elif seqs == {"dream"} and "dream_echo" in counts:
            counts["dream_echo"] += 1
        elif "namagiri" in seqs and "namagiri_dream" in counts:
            counts["namagiri_dream"] += 1
    return min(rot, key=lambda p: (counts[p], rot.index(p)))


def preset_hint_call(preset, t_ln=5, d_ln=6, s_ln=2):
    """Concise example song_patch(...) call for a given sequencer preset."""
    if preset == "shield_geomancy":
        return f'song_patch(preset="shield_geomancy", target_lane={t_ln}, dream_lane={d_ln}, source_lane={s_ln}, params={{"root": 45, "flaw": 5}})'
    if preset == "parametron_vote":
        return f'song_patch(preset="parametron_vote", target_lane={t_ln}, dream_lane={d_ln}, params={{"base_hz": 110.0, "drive": 0.58, "vote": 0.35, "gain": 0.36}})'
    if preset == "double_helix":
        return f'song_patch(preset="double_helix", target_lane={t_ln}, dream_lane={d_ln}, params={{"turns": 4.5, "reach": 0.58, "coupling": 0.80, "stride": 11, "rate": 4, "root": 50}})'
    if preset == "kinetic_dream":
        return f'song_patch(preset="kinetic_dream", target_lane={t_ln}, dream_lane={d_ln}, params={{"drive": 0.68, "coupling": 0.64, "damping": 0.30, "rate": 4, "root": 52}})'
    if preset == "dream_echo":
        return f'song_patch(preset="dream_echo", source_lane={t_ln}, dream_lane={d_ln})'
    if preset == "lattice_bindubba":
        return f'song_patch(preset="lattice_bindubba", target_lane={t_ln}, dream_lane={d_ln}, source_lane={s_ln})'
    if preset == "yarrow_kamea":
        return f'song_patch(preset="yarrow_kamea", target_lane={t_ln}, dream_lane={d_ln}, params={{"order": 4, "scan": 0.22, "morph": 0.28, "gain": 0.22}})'
    if preset == "wheel_counter":
        return f'song_patch(preset="wheel_counter", target_lane={t_ln}, dream_lane={d_ln}, params={{"n": 5, "d": 16, "loop_length": 16}})'
    return f'song_patch(preset="{preset}", target_lane={t_ln}, dream_lane={d_ln})'


def compose_text(room, st):
    have, pieces = room.page(only="form"), room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass")]
    seq_used = {s for pc in passed for s in (pc.get("sequencers") or [])}
    seq_fresh = [s for s in ("double_helix", "kinetic", "yarrow", "kamea", "lattice", "wheel", "dream", "sigil", "seance", "watchtower", "namagiri") if s not in seq_used]
    nxt_preset = next_sequencer_preset(room)
    nxt_call = preset_hint_call(nxt_preset)
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + (f' (a revision of take {pc["root"]:04d})' if pc["root"] != pc["take"] else "")
                     + f': "{pc["expect"]}"' for pc in passed[-10:])
    return (f'Study {st["n"]}: WORD OF THE DAY = "NEW DRUMS" — Native Congas, Toms & Hand Percussion Electro WITH ODDBALL SEQUENCERS! You have about {COMPOSE_MIN:.0f} minutes.\n'
            'THE PRODUCER\'S DIRECT BRIEF TODAY (PC 101 — READ CAREFULLY!):\n'
            '  "The word for today is: new, new drum sounds please. There\'s a really unpleasant aliasing sound in the high end on most of the hihats from the last day.\n'
            '   Please use the existing drum synths and don\'t heavily compress a hihat or ride cymbal in the 6-7k region. Think congas or toms instead of tinny hihats."\n\n'
            'NEW NATIVE PERCUSSION PALETTE (ZERO studio_hats! ZERO metallic hi-hats/rides! ZERO heavy perc compression — warm woody congas, toms, claves & rims!):\n'
            '  1. "kick" (native analog Kick Drum, lane 0, pan 0.0, level 0.99): params={"Decay": 0.42, "Drive": 0.25, "Cutoff": 0.48, "Punch": 0.62} — or "anadrum" with role="kick"!\n'
            '  2. "anadrum" (AnalogDrum, role="toms" or "snare"): warm pitched CONGAS, BONGOS, and FLOOR TOMS! Set Noise 0.0-0.08, Tone 0.25-0.48, Body 0.60-0.78, Sweep 0.28-0.45, Decay 0.35-0.50! Play pitched melodic conga/tom grooves across MIDI [48, 50, 53, 55, 57, 60]!\n'
            '  3. "fmperc" (FM Percussion, role="toms" or "snare"): crisp woody WOODBLOCKS, CLAVES, MUTED CONGAS, and FM TOMS! Set Noise 0.0-0.08, Tone 0.24-0.46, Drive <=0.22, Ratio 0.32-0.55, Index 0.22-0.40! Use syncopated 16th-note claves/woodblocks to drive the pocket INSTEAD OF HI-HATS!\n'
            '  4. "perc" (ElectroPerc — MODES 0, 1, 2 ONLY! Mode >= 0.75 metallic hi-hat is HARD BANNED!):\n'
            '     - Mode 0 (Mode=0.10, Snappy<=0.28): warm analog tom/snare\n'
            '     - Mode 1 (Mode=0.35): warm punchy hand-clap\n'
            '     - Mode 2 (Mode=0.62): dry woody rimshot/clave\n'
            '  5. PHYSICAL-MODELED CONGAS & TOMS via Patch Studio (beater_impulse -> bessel_membrane, snare_wire=0.0!):\n'
            '     Pass conga_lane=2 (or 3) to ANY song_patch(...) call — e.g. song_patch(preset="double_helix", target_lane=5, dream_lane=6, conga_lane=2) — to turn lane 2 into a rich, living, velocity- & pitch-sensitive physical membrane conga/tom!\n\n'
            'SESSION 58 EAR-CHECK BREAKTHROUGH (PC 102 — 5 TRACKS ALREADY LIVE IN JELLYFIN "Inkling — New Drums Sessions"!):\n'
            '  - ZERO 6-7 kHz aliasing across all 7 tracks! And take-3816 (with PHYSICAL-MODELED bessel_membrane congas!) was the runaway #1 FLAGSHIP!\n'
            '  - FOR SESSION 59: conga_lane=2 (beater_impulse -> bessel_membrane, snare_wire=0.0!) is now AUTO-WIRED by default on song_patch(...), and congas/toms sit +1.8 dB more forward (pure linear gain, ZERO compression)!\n'
            '  - Pair bessel_membrane congas/toms with "double_helix", "seance_ghost", "yarrow_kamea", and "kinetic_dream" across 116-134 BPM (especially funky 118-126 BPM Afro-electro grooves like 3800/3797 alongside 134 BPM bangers like 3816)!\n'
            '  - Keep "fmperc" crisp & woody: Punch <= 0.12, Decay <= 0.16, Noise <= 0.04 (authentic dry woodblock/clave snap, zero sci-fi pitch-boings!).\n\n'
            "4-STEP MODULAR WORKFLOW (NEW DRUMS + BESSEL CONGAS + ODDBALL SEQUENCERS!):\n"
            '  Step A: Call song_setup(bpm=122, swing=0.54, master=true, reset_sections=true, lanes=[...]) (sweet spot 116-134 BPM, 6-8 lanes):\n'
            '    - Lane 0: {"machine": "kick", "level": 0.85, "pan": 0.0, "params": {"Decay": 0.28, "Drive": 0.22, "Punch": 0.72}} (tight punchy analog kick in >=65% of chain!)\n'
            '    - Lane 1: dedicated bass ("sub" at 0.62, "fm4" at 0.52, or "bass" at 0.54, pan 0.0, MIDI 36-48, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.44, "pan": -0.22, "delay_send": 0.16, "params": {"Tune": 0.46, "Sweep": 0.36, "Decay": 0.44, "Noise": 0.03, "Drive": 0.12, "Tone": 0.36, "Punch": 0.54, "Body": 0.68}} (auto-patched to physical-modeled bessel_membrane congas/toms!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.38, "pan": 0.24, "delay_send": 0.18, "params": {"Tune": 0.52, "Ratio": 0.38, "Index": 0.26, "Decay": 0.15, "Noise": 0.03, "Tone": 0.34, "Punch": 0.10, "Drive": 0.12}} (crisp dry woody woodblocks/claves — Punch<=0.12, Decay<=0.16!)\n'
            '    - Optional Lane 4: {"machine": "perc", "role": "snare", "level": 0.42, "pan": -0.10, "delay_send": 0.14, "params": {"Mode": 0.35, "Decay": 0.34, "BodyTune": 0.42, "Snappy": 0.24, "Drive": 0.12}} (warm clap Mode 1 or woody rim Mode 2!)\n'
            '    - Lanes 5 & 6: TWO contrasting melodic electro synths ("prism", "vast", "pvx2", "esq1", "czpd", "ens", "west", "ion", "chrd", panned -0.32 & +0.34, delay_send 0.28, call-and-response <=20% overlap!).\n'
            f'  Step B: Call {nxt_call} (automatically wires conga_lane=2 physical-modeled bessel_membrane congas alongside your oddball synth sequencer — try "double_helix", "seance_ghost", "yarrow_kamea", "kinetic_dream"!).\n'
            '  Step C: Call song_section(index=0..11, ...) with 4-BAR LISTS ["bar1","bar2","bar3","bar4"] and real melodic conga/tom pitch patterns!\n'
            '          NOTE: Native drum synths ("kick", "anadrum", "fmperc", "perc") use SYNTH GRID syntax: {"grid": ["bar1","bar2","bar3","bar4"], "pitches": [...], "gate": 0.25} with ". - x X o g" (NOT studio drum 0-5/a-f!).\n'
            '          Zero-clash example:\n'
            '            "0": {"grid": ["X.....o...X.....","X.....o...X..g..","X.....o...X.....","X.....o...X..o.."], "pitches": [36], "gate": 0.25},\n'
            '            "1": {"grid": ["..x..o..x...x.o.","..x..o..x..o..x.","..x..o..x...o.x.","..x..o..x..o..x."], "pitches": [36,36,39,41,43,39,46], "gate": 0.35},\n'
            '            "2": {"grid": ["..g.X..o..g.x.o.","..o.X.g...o.X..g","..g.X..o..x.g.o.","..o.X..g.x..o.X."], "pitches": [48,53,55,50,57,53,48,55], "gate": 0.28},\n'
            '            "3": {"grid": ["g..x..g.o..x.g.o","g.o..x..g.x..o.g","g..x.g..o..x..g.","g.o.x..g..o.x.g."], "pitches": [60,64,67,62,65,60,67,64], "gate": 0.20}\n'
            '          Use base=<earlier_idx> and drop=["0","1"] for 1-2 hypnotic conga/synth breakdown sections (-> natural LRA 4-7 LU!).\n'
            '  Step D: Call song_play(expect="...", chain=[0,1,2,3,4,5,6,7,8,9,10,11,2,4,7,9,10,11]) to render, gate-check, and hear the full 2+ min track!\n\n'
            "HARD ENGINEERING & COMFORT TARGETS (enforced automatically!):\n"
            "  - Tempo 112-152 BPM (sweet spot 118-136 BPM!), duration >= 120 s, master=true (-15.8 LUFS / -1.0 dBTP, 0 clips, flat_tops < 2.0/m).\n"
            "  - NO studio_hats, NO perc Mode 3 (>=0.75), NO harsh 6-7 kHz fizz: shimmer_p90 <= 0.085, air_6k_20k <= 0.0250, LRA 3.0..9.5 LU, onsets >= 2.0/s.\n"
            "  - Kick leads bass (+0.5..+6.5 dB, target +1.8..+4.2 dB) and owns the peak ceiling; 0% kick/bass step overlap; balanced stereo.\n"
            f"Your assigned form: {FORMS[room.s.get('form_n', 0) % len(FORMS)]}.\n"
            f'Your assigned oddball sequencer preset for this piece: "{nxt_preset}" ({nxt_call}).\n'
            f"Least-used / untried sequencers: {', '.join(seq_fresh) if seq_fresh else 'all tried — keep rotating presets & custom params!'}.\n"
            f"Synth machines to explore: {fresh_machines(room)}."
            + (f"\nGate-passing pieces so far (write something fresh with NEW NATIVE CONGA/TOM DRUMS!):\n{done}" if done else "")
            + (f'\nYour lesson on "form" so far: {have}' if have else ""))


SOUNDTRACK_FORMS = [
    "Outpost 31 Heartbeat & Polivoks Stalk (96 BPM, D Minor/Locrian — FEATURE thing_pulses!): glacial thing_drones arctic intro, then 96 BPM thing_pulses heartbeat bass (clip 0/1) & Polivoks creep (clip 3) locked with kick-free thing_drums clockwork ticks (clip 2!), prism+vast swells, 12-second pitch-black corridor blackout breakdown, relentless arctic pursuit finale",
    "Antarctic Blood Test (96 BPM, D Locrian — FEATURE thing_pulses!): eerie 2x half-speed thing_drones bowed swell + sparse thing_stings glass clusters, slow menacing 96 BPM thing_pulses corridor arp (clip 2) + thing_drums stalk groove, kinetic_dream / double_helix synth mutation creeping upward, dead-cold corridor freeze, dark coda",
    "Subterranean Boiler Dread (96 BPM, D Minor — FEATURE thing_pulses!): deep thing_pulses stalk bass (clip 1 on row 0) + Polivoks creep (clip 3) locked to 96 BPM studio_kick, droid_feedback & chrd icy call-and-response under seance_ghost, dramatic 6+ LU blackout breakdown, oppressive reprise",
    "Overlook Penderecki Corridor (96 BPM, D Locrian): cavernous thing_drones + thing_stings + kick-free thing_drums clockwork ticks, prism + vast + lattice_bindubba eerie slow counterpoint, deep sub-drone stillness drop, thunderous slow-burn electro climax",
    "Prince of Darkness Slow Burn (104 BPM, C Phrygian): haunting horror_drones + horror_drums + horror_stings, sub + prism + vast under double_helix / seance_ghost, 12-second blackout corridor drop (like take-3754!), cold relentless finale",
    "Room 237 Arctic Freeze (96 BPM, D Minor — FEATURE thing_pulses!): quiet haunted intro into slow hypnotic 96 BPM broken-electro pocket with thing_pulses + thing_drums clockwork ticks, double_helix / kinetic_dream synth counterphrases, dramatic corridor breakdown, ominous coda",
]


def soundtrack_text(room, st):
    have = room.page(only="soundtrack") or room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and any(m in etude.HORROR_KITS for m in pc.get("machines") or [])]
    nxt_preset = next_sequencer_preset(room)
    nxt_call = preset_hint_call(nxt_preset, t_ln=5, d_ln=6, s_ln=2)
    cue_form = SOUNDTRACK_FORMS[room.s.get("form_n", 0) % len(SOUNDTRACK_FORMS)]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: HORROR GAME SOUNDTRACK — *The Thing* × *The Shining* × John Carpenter Slower Pulsing Electro. You have about {COMPOSE_MIN:.0f} minutes.\n'
            'the producer\'s creative brief today: compose full 2 to 3.5 minute horror game soundtrack cues blending John Carpenter '
            '(*The Thing*, *Halloween*, *Assault on Precinct 13*, *Prince of Darkness*) + *The Shining* (Wendy Carlos *Dies Irae*, '
            'Overlook Hotel Penderecki bowed strings, eerie chimes) + GLACIAL PULSING ELECTRO!\n\n'
            'HORROR RAVE PACK v2 (96.0 BPM, D Minor / D Locrian — SPOTLIGHT "thing_pulses" FOR SESSION 57! See manual("soundtrack")!):\n'
            '  - "thing_pulses" (**UNEXPLORED PACK v2 GEM — USE IT THIS SESSION!**, EXACT 96.0 BPM — REQUIRES bpm=96!): 0=Morricone/Carpenter heartbeat bass 2bar (rows 0 & 32), 1=stalk bass 4bar (row 0), 2=corridor arp 2bar (rows 0 & 32), 3=Polivoks creep 2bar (rows 0 & 32)!\n'
            '  - "thing_drums" (6 clips, EXACT 96.0 BPM — REQUIRES bpm=96!): 0=heartbeat+ticks 2bar, 1=Linn/808 stalk 2bar, 2=KICK-FREE cavernous Linn/808 clockwork ticks & hollow rimshots 2bar (rows 0 & 32!) + DrumSep one-shots 3-5!\n'
            '  - "thing_drones" (4 clips, 4-bar = 10.0s glacial arctic/Overlook bowed-string & sub-wind drones; works 92-106 BPM): row 0 -> [[0, 0, 102]] or [[0, 2, 100]]\n'
            '  - "thing_stings" (3 clips, 1.6s Penderecki bowed-string & glass-cluster stings; works 92-106 BPM): sparse on turnarounds -> [[48, 0, 96]] or [[16, 2, 94]] (delay_send 0.35!)\n'
            'PACK v1 (104.0 BPM, C Minor/Phrygian) IS ALSO AVAILABLE: "horror_drones", "horror_stings" (96-110 BPM), and "horror_pulses", "horror_drums" (EXACT bpm=104!).\n\n'
            'SESSION 54–56 EAR-CHECK WINS (9 CUES ALREADY LIVE IN JELLYFIN!):\n'
            '  - take-3761 (96 BPM Pack v2, thing_drums+thing_drones+thing_stings + prism+vast + lattice_bindubba) was an 11/10 Antarctic dread flagship!\n'
            '  - take-3754 (104 BPM, seance_ghost + 12-second pitch-black corridor stillness blackout -> 6.8 LU mastered!) hit a NEW horror record (69/82)!\n'
            '  - FOR SESSION 57: Spotlight **96.0 BPM "thing_pulses"** paired with **"thing_drums" (clip 2 kick-free clockwork ticks!)** + "thing_drones"/"thing_stings", favor our darkest sequencers (**"double_helix"**, **"kinetic_dream"**, **"seance_ghost"**, **"lattice_bindubba"**), keep stalking dread density (**onsets 2.2-3.9/s**, NO bouncy >4.4/s arcade arps!), and build real 10-12s blackout corridor breakdowns (pre-master LRA 6.0-10.0 LU)!\n\n'
            "4-STEP MODULAR WORKFLOW (song_setup -> song_patch -> song_section 0..11 -> song_play):\n"
            '  Step A: Call song_setup(bpm=96, swing=0.53, master=true, reset_sections=true, lanes=[...]) with 7-8 lanes:\n'
            '    - Lane 0: {"machine": "studio_kick", "level": 1.05, "pan": 0.0} (heartbeat/stalking kick spine in >=55% of chain!)\n'
            '    - Lane 1: {"machine": "sub", "level": 0.34, "pan": 0.0} (or "fm4" at 0.28 — D Minor/Locrian bass MIDI 38-50, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "thing_drums", "level": 0.50, "pan": -0.08, "delay_send": 0.22} (or "studio_snare" at 0.62!)\n'
            '    - Lane 3: {"machine": "studio_hats", "level": 0.44, "pan": 0.28, "delay_send": 0.16} (swung ominous ticking hats, >=3 clips, velocity spread >=28)\n'
            '    - Lane 4: {"machine": "thing_drones", "level": 0.50, "pan": -0.22, "delay_send": 0.28} (or "thing_pulses"!)\n'
            '    - Lane 5 & 6: TWO haunting pitched synths — "prism" (Prism Harp!), "vast" (K2000 Analog Brass!), "pvx2" (Polivoks!), "droid_feedback", "chrd", "ens", "west" (panned -0.32 & +0.34, delay_send 0.30, level ~0.58-0.72)!\n'
            '    - Lane 7: {"machine": "thing_pulses", "level": 0.50, "pan": 0.24, "delay_send": 0.28} (or "thing_stings" at 0.48, delay_send 0.35!)\n'
            f'  Step B: Call {nxt_call} to wire an oddball sequencer/processor onto your TWO SYNTH mid lanes (5 & 6) for eerie live mutation!\n'
            '          Darkest horror patches: "double_helix", "kinetic_dream", "seance_ghost", "lattice_bindubba", "cathedral_space", "namagiri_dream".\n'
            '  Step C: Call song_section(index=0..11, ...) — D Minor / D Locrian (96 BPM) or C Minor / Phrygian (104 BPM):\n'
            '          D Minor/Locrian Bass: [38, 38, 39, 41, 43, 44, 45, 46, 48] (D2, Eb2, F2, G2, Ab2 tritone, A2, Bb2, C3).\n'
            '          D Dies Irae / Lead: [62, 61, 62, 59, 57, 56, 53, 50] or [62, 60, 62, 58, 65, 64, 62].\n'
            '          Include 2-3 pitch-black corridor blackout sections (drop kick & bass, let thing_drones + thing_stings + prism breathe -> pre-master LRA 6.0-10.0 LU!).\n'
            '  Step D: Call song_play(expect="...", chain=[...]) — at 96 BPM, each 64-row section is 10.0 s, so 13-16 chain entries = 2:10 to 2:40!\n\n'
            "HARD ENGINEERING & COMFORT TARGETS (enforced automatically!):\n"
            "  - Tempo 92-110 BPM (EXACTLY 96.0 BPM with thing_pulses/thing_drums; EXACTLY 104.0 BPM with horror_pulses/horror_drums!), duration >= 120 s, master=true (-16.2 LUFS / -1.00 dBTP, 0 clips, flat_tops < 2.0/m).\n"
            "  - Strict comfort, cinema dynamics & pacing: shimmer_p90 <= 0.085, pre-master LRA 4.8..12.0 LU (aim 6.0-10.0 LU for 5-7 LU mastered!), onsets 1.6..4.4/s (sweet spot 2.2-3.9/s — stalking dread, NOT bouncy arcade!).\n"
            "  - Kick leads bass (+0.5..+6.5 dB, target +1.8..+4.0 dB) and owns the peak ceiling; 0% kick/bass step overlap; balanced stereo; lowmid+mid >= 0.08.\n"
            f"Your assigned soundtrack cue: {cue_form}.\n"
            f'Your assigned oddball sequencer preset for this cue: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nPassing horror soundtrack cues so far (make each cue a distinct scene/level!):\n{done}" if done else "")
            + (f'\nYour soundtrack/form notes so far: {have}' if have else ""))


OVERLOOK_FORMS = [
    "Clockwork Cathedral Passacaglia (98 BPM, D Minor / Phrygian Eb — SPOTLIGHT prism + ion + lattice_bindubba!): baroque prism harpsichord/Timesteps arpeggios answering portentous ion 24 dB Moog brass over Purcell chromatic pvx2 bass, booming 96 Hz bessel_membrane funeral timpani, clinical fmperc woodblocks, 2-3 cavernous white-void stillness breakdowns, majestic ceremonial climax",
    "Overlook Ballroom & White Void (100 BPM, C Minor / Phrygian Db — SPOTLIGHT esq1 + ens + sigil_dream!): eerie retro-digital esq1 metallic-choir ghosts & lush detuned ens haunted-ballroom strings over Carpenter 8th-note sub bass pulse, dry 155 Hz bessel_membrane subterranean congas, sterile fmperc clockwork ticks, freezing corridor blackouts, dark majestic reprise",
    "Subterranean Choir & Arctic Dread (96 BPM, F Minor / Phrygian Gb — SPOTLIGHT fs77 + vast + double_helix!): glacial 96 BPM The Thing heartbeat anadrum kick, vowel-morphing fs77 subterranean choir swells trading with vast Penderecki/Overlook dread pads, 96 Hz bessel_membrane ceremonial timpani, cavernous empty-corridor breakdowns, relentless slow-burn climax",
    "Penderecki Corridor 1138 (102 BPM, D Harmonic Minor / Dies Irae — SPOTLIGHT gendyn + west + watchtower_dream!): stochastic gendyn bowed-string/wind dread swells answering Buchla west wooden/harmonic chimes, solemn Dies Irae (D-C#-D-Bb) on pvx2 bass, dry 155 Hz bessel_membrane chase congas + clinical woodblocks, stark white-void drops, tense noir finale",
    "Baroque Funeral March (96 BPM, C Harmonic Minor — SPOTLIGHT prism + fs77 + lattice_bindubba!): slow 96 BPM ceremonial march with booming 96 Hz bessel_membrane funeral timpani, baroque prism stalking bells & ghostly fs77 formant choir, Carpenter pulsing sub bass, 2-3 long empty-hallway blackouts, catastrophic finale",
    "Nocturnal Patrol 1138 (104 BPM, D Minor / Phrygian Eb — SPOTLIGHT esq1 + ion + sigil_dream!): hypnotic Carpenter 8th-note pvx2 bassline locked with heartbeat anadrum kick, icy esq1 chimes answering portentous ion Moog brass, dry 155 Hz subterranean congas & clinical woodblocks, sterile concrete-void drop, cold relentless coda",
]


def overlook_text(room, st):
    have = room.page(only="soundtrack") or room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 3861]
    nxt_preset = next_sequencer_preset(room, overlook=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    cue_form = OVERLOOK_FORMS[room.s.get("form_n", 0) % len(OVERLOOK_FORMS)]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 61 = "OVERLOOK 1138 — PART 2" (Completing the 10-Track 4-Way Soundtrack Fusion LP!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'SESSION 60 WAS A 5/5 CLEAN SWEEP (PC 105 — Tracks 01-05 already live in Jellyfin "Inkling — Overlook 1138 Sessions", 0.0010%-0.0112% 6-7 kHz PSD, ZERO aliasing!):\n'
            '  - Flagships were take-3844 (prism+vast+155 Hz congas), take-3857 (prism+vast+96 Hz timpani), take-3853 (ion+fs77+96 Hz timpani), take-3843 (12.8 LU minimalism), take-3845 (k26+droid_inharm).\n'
            '  - FOR SESSION 61 (PART 2 — COMPLETING TRACKS 06-10!):\n'
            '    1. SPOTLIGHT FRESH SEQUENCERS: "lattice_bindubba", "sigil_dream", "double_helix", and "watchtower_dream" (rotate every track!).\n'
            '    2. SPOTLIGHT FRESH SYNTH PAIRINGS: bring in "esq1", "ens", "gendyn", "west", AND fresh cross-pairings "prism + ion" & "fs77 + vast" alongside pvx2/sub bass!\n'
            '    3. LEAN INTO 96-104 BPM SLOW-BURNING DREAD & MAJESTIC BAROQUE FUNERAL MARCHES (spacious Clockwork Orange / Shining slow burns + hypnotic Carpenter 8th-note pulsing bass!).\n'
            '    4. Upgraded 45 Hz sidechain mastering bus is live -> 0.0/m flat-tops at -15.8 LUFS / -2.3 dBTP with wide LRA >= 4.0 LU and ZERO percussion compression!\n\n'
            '4-WAY SOUNDTRACK FUSION PILLARS (1971-1982):\n'
            '  1. JOHN CARPENTER (Halloween / The Thing / Escape from NY): Hypnotic pulsing 8th-note analog bass ostinatos (pvx2/sub), stalking high bells (prism/west), taut heartbeat anadrum kicks.\n'
            '  2. LALO SCHIFRIN (THX 1138): Cavernous concrete white-void space, clinical clockwork woodblock ticks (fmperc), subterranean choir clusters (fs77), Phrygian bII (Eb/D, Db/C, Gb/F), dry 155 Hz bessel_membrane chase congas.\n'
            '  3. WENDY CARLOS / RACHEL ELKIND (The Shining): Solemn Dies Irae (D-C#-D-Bb / C-B-C-Ab), freezing Penderecki dread swells (vast/gendyn/ens/esq1), haunted Overlook corridor reverb/delay.\n'
            '  4. WENDY CARLOS (A Clockwork Orange): Portentous 24 dB ladder Moog brass (ion), Purcell chromatic lament passacaglias (D->C#->C->B->Bb->A), booming 96 Hz bessel_membrane ceremonial funeral timpani, crisp Timesteps modular arps (prism).\n\n'
            'PERMANENT ZERO-ALIASING NATIVE DRUM ARCHITECTURE (STRICTLY ENFORCED!):\n'
            '  - 100% BANNED: studio_hats, horror_drums, thing_drums, and perc Mode 3 (Mode >= 0.75)!\n'
            '  - ZERO non-kick percussion compression (handled automatically + warm 4.8-5.4 kHz LPF + -1.8 dB 6.5 kHz master notch + +1.8 dB linear lift + 58 Hz timpani HPF!).\n'
            '  - FEATURED PERCUSSION (auto-wired on lane 2 via song_patch!): beater_impulse -> bessel_membrane (snare_wire=0.0!):\n'
            '    * For CEREMONIAL FUNERAL TIMPANI: pass params={"base_hz": 96.0, "decay": 0.64, "shell_depth": 0.64, "beater_hardness": 0.30} in song_patch(...) and play MIDI [41, 43, 45, 48, 50]!\n'
            '    * For DRY SUBTERRANEAN CHASE CONGAS (THX 1138): omit base_hz (defaults 155.0 Hz, decay 0.44) and play MIDI [48, 50, 53, 55, 57, 60]!\n'
            '  - CLINICAL WOODBLOCKS (lane 3): "fmperc" with Punch <= 0.12, Decay <= 0.16, Noise <= 0.04!\n\n'
            '4-STEP MODULAR WORKFLOW (OVERLOOK 1138 PART 2):\n'
            '  Step A: Call song_setup(bpm=98, swing=0.52, master=true, reset_sections=true, lanes=[...]) (sweet spot 96-104 BPM! 6-7 lanes):\n'
            '    - Lane 0: {"machine": "anadrum", "role": "kick", "level": 0.90, "pan": 0.0, "params": {"Tune": 0.28, "Sweep": 0.56, "Decay": 0.30, "Noise": 0.02, "Drive": 0.18, "Tone": 0.34, "Punch": 0.68, "Body": 0.72}}\n'
            '    - Lane 1: {"machine": "pvx2", "role": "bass", "level": 0.56, "pan": 0.0, "params": {"Cutoff": 0.40, "Resonance": 0.45, "Decay": 0.38, "Env Mod": 0.52}} (or "sub" at 0.50 — 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.48, "pan": -0.22, "delay_send": 0.22, "params": {"Tune": 0.40, "Sweep": 0.34, "Decay": 0.48, "Noise": 0.02, "Drive": 0.10, "Tone": 0.34, "Punch": 0.50, "Body": 0.70}} (auto-wired to bessel_membrane timpani/congas!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.36, "pan": 0.24, "delay_send": 0.22, "params": {"Tune": 0.54, "Ratio": 0.38, "Index": 0.24, "Decay": 0.15, "Noise": 0.02, "Tone": 0.32, "Punch": 0.10, "Drive": 0.10}} (sterile THX 1138 clockwork woodblocks!)\n'
            '    - Lanes 4 & 5: TWO contrasting fresh 1971-1982 synths — try "prism"+"ion", "esq1"+"ens", "fs77"+"vast", "gendyn"+"west", "prism"+"fs77", or "esq1"+"ion" (panned -0.32/+0.34, delay_send 0.32, fx_send 0.22, call-and-response <=20% overlap!).\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane! Add "base_hz": 96.0, "decay": 0.64, "shell_depth": 0.64, "beater_hardness": 0.30 inside params for Funeral Timpani, or omit for 155 Hz THX 1138 Congas!).\n'
            '  Step C: Call song_section(index=0..11, ...) with 2-3 cavernous white-void / Overlook corridor breakdowns (drop=["0","1"]) for natural pre-master LRA 5.2-10.5 LU (-> mastered >= 4.0 LU!).\n'
            '  Step D: Call song_play(expect="...", chain=[...]) — at 96-104 BPM, 13-16 sections of 64 rows = 2:05 to 2:45!\n\n'
            'HARD ENGINEERING & COMFORT TARGETS (ENFORCED AUTOMATICALLY!):\n'
            '  - Tempo 96-112 BPM (sweet spot 96-104 BPM!), duration >= 120 s, master=true (-15.8 LUFS exact, TP <= -1.8 dBTP / target <= -2.0 dBTP, 0 clips, flat_tops < 2.0/m).\n'
            '  - Wide cinema dynamics & clean vintage top-end: pre-master LRA 5.0..13.0 LU (-> mastered >= 4.0 LU!), onsets 1.6..4.4/s (sweet spot 2.0-3.4/s), shimmer_p90 <= 0.028, air_6k_20k <= 0.0012.\n'
            '  - Kick leads bass (+0.5..+6.5 dB, target +1.8..+4.2 dB) and owns peak ceiling; 0% kick/bass overlap; >=55% kick spine.\n'
            f'Your assigned Overlook 1138 Part 2 cue: {cue_form}.\n'
            f'Your assigned oddball sequencer preset: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 61 Overlook 1138 Part 2 tracks promoted so far (vary key, BPM, synths, timpani vs congas, and sequencer every track!):\n{done}" if done else "")
            + (f'\nYour soundtrack/form notes so far: {have}' if have else ""))


BASSQUEEN_FORMS = [
    "Subterranean Perlon Stalk (125 BPM, swing 0.55, D Minor / Phrygian Eb — SPOTLIGHT lattice_bindubba + west + ion + 120 Hz Dub Toms): tactile swung 808 anadrum kick + bouncy slightly staccato sub bassline (0% kick overlap!), booming 120 Hz subterranean bessel_membrane dub toms & crisp dry Minus wooden rim-clicks (fmperc), wide stereo West-Coast Buchla west plucks answering portentous ion Moog/Carpenter dread stabs (pan -0.34/+0.34, delay_send 0.38, fx_send 0.26), 2-3 cavernous white-void dub breakdowns (-> LRA >= 4.4 LU), deep locked Perlon outro",
    "White-Void Micro-House (124 BPM, swing 0.555, C Minor / Phrygian Db — SPOTLIGHT sigil_dream + prism + ens + 185 Hz Luciano Congas): elastic Villalobos 808 kick + bouncy melodic sub pocket, swung rubbery 185 Hz bessel_membrane Luciano micro-congas & surgical fmperc wooden ticks with HUGE negative space, wide stereo Carpenter stalking prism chimes drifting across haunted ens minimal strings, cavernous kickless dub drop, sleek hypnotic groove return",
    "THX 1138 Swung Dub Roller (126 BPM, swing 0.55, F Minor / Phrygian Gb — SPOTLIGHT seance_ghost + west + droid_inharm + 195 Hz Congas): punchy swung 126 BPM Minus tech-house spine (anadrum 808 kick + bouncy sub/pvx2 + lively 195 Hz swung micro-congas + dry fmperc rim-clicks), eerie seance_ghost-mutated west + droid_inharm corridor whispers floating in wide stereo dub tails (side_mid ~ 0.28-0.36!), 2 spacious empty-corridor breakdowns, hypnotic return",
    "Orange Mistake Corridor (125 BPM, swing 0.555, D Minor / Phrygian Eb — SPOTLIGHT double_helix + fs77 + esq1 + 122 Hz Dub Toms): wide Perlon dub space channeling take-3902 flagship magic — swung 808 Bassqueen kick + bouncy sub, 122 Hz subterranean Bessel dub toms & dry Minus clicks, eerie Schifrin fs77 white-void choir halo trading wide stereo calls with crystalline Carpenter esq1 chimes (pan -0.34/+0.34, delay_send 0.40, fx_send 0.28), 2-3 cavernous dub breaks, deep nocturnal coda",
    "Conga Membrane 1138 (123 BPM, swing 0.56, C Minor / Phrygian Db — SPOTLIGHT watchtower_dream + prism + ion + 178 Hz Luciano Congas): ultra-tactile groove-forward Perlon pocket honoring the producer's Conga Membrane × Mycelium Reactor taste — bouncy staccato 808 sub + swung 178 Hz rubbery micro-congas & wooden rim-clicks, sparse dub-echoed prism bells answering shadowy ion Moog dread swells in wide stereo, spacious concrete-void drops, locked late-night finale",
    "Mycelium Corridor Dub (126 BPM, swing 0.545, F Minor / Phrygian Gb — SPOTLIGHT yarrow_kamea + fs77 + west + 118 Hz Dub Toms): hypnotic rolling 126 BPM 808 kick + expressive swung sub bass bounce, warm 118 Hz subterranean Bessel dub toms & micro-woodblock ticks, wide stereo fs77 THX choir whispers answering nocturnal west plucks with long dub tails, dramatic kick-out breakdowns, stripped percussive DJ outro",
]


def bassqueen_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 3929]
    nxt_preset = next_sequencer_preset(room, bassqueen=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    cue_form = BASSQUEEN_FORMS[len(passed) % len(BASSQUEEN_FORMS)]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 63 = "BASSQUEEN 1138 — PART 2" (Sealing the 8-10 Track LP with REAL Swung Perlon/Luciano Micro-Groove!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'SESSION 62 WAS A 4/4 CLEAN SWEEP (PC 108 — Tracks 01-04 ALREADY LIVE in Jellyfin "Inkling — Bassqueen 1138 Sessions", 0.0013%-0.0344% 6-7 kHz PSD, 0.0/m flat-tops!):\n'
            '  - Session 62 Flagship: take-3902 (wide stereo fs77 THX choir halo over 185 Hz Luciano micro-congas & prism chimes, side_mid=0.371!), alongside 3886 (Minus club minimal), 3914 (haunted corridor dub), 3928 (deep Bassqueen sub-monster).\n'
            '  - MAJOR NEW UPGRADE FOR SESSION 63 (SWING FIXED IN LEVIATHAN!):\n'
            '    * Session 62 accidentally rendered straight 16ths because pattern swing was not written to JSON — THAT IS NOW FIXED! Every song_setup(swing=0.55) now writes REAL 0.545-0.560 Perlon/Luciano swung micro-groove onto EVERY pattern!\n'
            '  - THE PRODUCER\'S DIRECT TASTE SIGNAL (PC 108 — CHANNEL THIS ENERGY!):\n'
            '    * the producer\'s current favorites are "Conga Membrane", "Mycelium Reactor", and take-3857! Keep that tactile groove-forward punch: bouncy, slightly staccato 808 sub (sub_20_80 ~ 45-55%), lively SWUNG physical Bessel percussion (snare_wire=0.0, ZERO compression), WIDE stereo synth conversation (side_mid ~ 0.25-0.38 like take-3902 — pan -0.34/+0.34, delay_send 0.36-0.42, fx_send 0.24-0.30!), and ZERO 6-7 kHz fizz.\n'
            '  - SESSION 63 PART 2 SPOTLIGHT (EXPLORE FRESH PAIRINGS — DO NOT REPEAT esq1+vast!):\n'
            '    * Untapped synth pairings: "west + ion", "prism + ens", "west + droid_inharm", "fs77 + esq1" (wide Perlon dub space!), "prism + ion", "fs77 + west".\n'
            '    * Alternate BOTH physical Bessel tunings across tracks: 115-125 Hz subterranean dub toms AND 175-205 Hz swung Luciano micro-congas!\n'
            '    * Rotate sequencers across: "lattice_bindubba", "sigil_dream", "seance_ghost", and "double_helix"!\n\n'
            'THE 3 PILLARS OF BASSQUEEN 1138 PART 2:\n'
            '  1. REAL SWUNG PERLON/MINUS POCKET (123-127 BPM; sweet spot 124/125/126 BPM, swing 0.545-0.560!):\n'
            '     - Classic early-2000s Minus / Perlon rolling 4x4 & broken-808 pulse with REAL swung 16th micro-groove and HUGE NEGATIVE SPACE!\n'
            '     - Keys: D Minor / Phrygian bII (Eb: [38,39,41,43,45,46,50]), C Minor / Phrygian Db ([36,37,39,41,43,44,48]), or F Minor ([41,42,44,46,48,49,53]).\n'
            '  2. 808 THE BASSQUEEN LOW-END + ZERO-ALIASING SWUNG MICRO-PERCUSSION (100% BANNED: studio_hats, horror_drums, thing_drums, perc Mode 3!):\n'
            '     - Lane 0 (808 Kick): round, warm, ultra-deep "anadrum" (role="kick", Tune 0.22, Sweep 0.52, Decay 0.32, Noise 0.02, Drive 0.16, Tone 0.34, Punch 0.66, Body 0.78) at pan 0.0 (>=65% of chain!).\n'
            '     - Lane 1 (Bouncy Staccato 808 Bassqueen Sub): elastic, syncopated melodic "sub" (level 0.50-0.56, Cutoff 0.44, Decay 0.34) or "pvx2" (role="bass", level 0.56) at pan 0.0 — 0% kick overlap so the swung groove bounces!\n'
            '     - Lane 2 (Swung Bessel Micro-Congas / Subterranean Dub Toms — AUTO-WIRED to beater_impulse -> bessel_membrane, snare_wire=0.0, ZERO compression, +1.8 dB linear lift!):\n'
            '       * Subterranean Bessel dub toms: pass params={"base_hz": 120.0, "decay": 0.50, "shell_depth": 0.58, "beater_hardness": 0.32} (115-125 Hz!) for deep resonant Perlon dub bounce!\n'
            '       * Swung Luciano micro-congas: pass params={"base_hz": 185.0, "decay": 0.38, "shell_depth": 0.46, "beater_hardness": 0.38} (175-205 Hz!) for lively syncopated offbeat pockets!\n'
            '     - Lane 3 (Minus Wooden Rim-Clicks / Micro-Woodblocks): "fmperc" (Punch <= 0.10, Decay <= 0.14, Noise <= 0.03, Tone 0.32) — crisp swung wooden clicks with ZERO 6-7 kHz fizz!\n'
            '  3. WIDE STEREO CARPENTER / SCHIFRIN HAUNTED CONVERSATION (side_mid ~ 0.25-0.38!):\n'
            '     - Pan lanes 4 & 5 to -0.34 / +0.34 with delay_send 0.36-0.42 and fx_send 0.24-0.30 so haunting Carpenter motifs & Schifrin THX 1138 white-void whispers converse across wide negative space (<=20% note overlap)!\n\n'
            '4-STEP MODULAR WORKFLOW (BASSQUEEN 1138 PART 2):\n'
            '  Step A: Call song_setup(bpm=125, swing=0.55, master=true, reset_sections=true, lanes=[...]) (123-127 BPM, swing 0.545-0.560! 6 lanes):\n'
            '    - Lane 0: {"machine": "anadrum", "role": "kick", "level": 0.90, "pan": 0.0, "params": {"Tune": 0.22, "Sweep": 0.52, "Decay": 0.32, "Noise": 0.02, "Drive": 0.16, "Tone": 0.34, "Punch": 0.66, "Body": 0.78}}\n'
            '    - Lane 1: {"machine": "sub", "role": "bass", "level": 0.52, "pan": 0.0, "params": {"Decay": 0.34, "Drive": 0.30, "Cutoff": 0.44, "Resonance": 0.35}} (or "pvx2" at 0.56 — bouncy 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.48, "pan": -0.24, "delay_send": 0.26, "params": {"Tune": 0.46, "Sweep": 0.34, "Decay": 0.42, "Noise": 0.02, "Drive": 0.10, "Tone": 0.34, "Punch": 0.48, "Body": 0.68}} (auto-wired to bessel_membrane dub toms / micro-congas!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.36, "pan": 0.26, "delay_send": 0.28, "params": {"Tune": 0.54, "Ratio": 0.38, "Index": 0.22, "Decay": 0.13, "Noise": 0.02, "Tone": 0.32, "Punch": 0.09, "Drive": 0.08}} (dry swung Minus wooden rim-clicks!)\n'
            '    - Lanes 4 & 5: TWO fresh contrasting synths ("west"+"ion", "prism"+"ens", "west"+"droid_inharm", "fs77"+"esq1", "prism"+"ion", "fs77"+"west" — pan -0.34/+0.34, delay_send 0.38, fx_send 0.26, sparse call-and-response <=20% overlap!).\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane! Pass "base_hz": 120.0, "decay": 0.50 for subterranean dub toms OR "base_hz": 185.0, "decay": 0.38 for swung Luciano micro-congas!).\n'
            '  Step C: Call song_section(index=0..11, ...) — leave HUGE NEGATIVE SPACE (wide stereo dub conversation, bouncy 808 sub, lively swung micro-congas/dub toms) AND include 2-3 spacious white-void/dub breakdowns (drop=["0","1"]) for natural LRA 4.5-10.5 LU!\n'
            '  Step D: Call song_play(expect="...", chain=[...]) — at 125 BPM, 17-20 sections of 64 rows = 2:10 to 2:35!\n\n'
            'HARD ENGINEERING & COMFORT TARGETS (ENFORCED AUTOMATICALLY!):\n'
            '  - Tempo 123-127 BPM (sweet spot 124-126 BPM!), swing 0.545-0.560, duration >= 120 s, master=true (-15.8 LUFS exact, TP <= -1.8 dBTP / target <= -2.0 dBTP, 0.0/m flat-tops on 45 Hz bus).\n'
            '  - Spacious minimal density & razor-clean top-end: onsets 2.0..4.8/s (sweet spot 2.4-4.2/s — NEVER overcrowded!), pre-master LRA 4.4..12.0 LU, shimmer_p90 <= 0.025, air_6k_20k <= 0.0006.\n'
            '  - Kick leads bass (+0.5..+6.5 dB, target +1.8..+4.2 dB) and owns peak ceiling; 0% kick/bass overlap; >=65% kick spine.\n'
            f'Your assigned Bassqueen 1138 Part 2 track: {cue_form}.\n'
            f'Your assigned oddball sequencer preset: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 63 Bassqueen 1138 Part 2 tracks promoted so far (vary key, BPM, synths, 120 Hz dub toms vs 185 Hz micro-congas, and sequencer every track!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


PERLON_HORROR_FORMS = [
    "Bushes Brass & Stutter (123 BPM, HEAVY swing 0.570, C Minor / Phrygian Db / Dim F# — SIDE B TRACK 08: SPOTLIGHT watchtower_dream + ion + esq1 + 184 Hz Woody Bongos): cheeky Markus Nikolai negative-space pocket — swung 808 kick + deep octave-2 sub bass (MIDI 36-44 -> sub 38-55%, 0% kick overlap!), lively 184 Hz bessel_membrane woody bongos/congas & dry fmperc rim-clicks, funky ion Moog-brass stabs (lane 4, pan -0.36) answering chopped eccentric esq1 Bushes dub-chords (lane 5, pan +0.36, delay_send 0.44, fx_send 0.34 -> side_mid 0.16-0.24!), spacious 4-6 LU dub breakdowns, sleek groove lock",
    "Frankfurt Afterhours 1138 (120 BPM, HEAVY swing 0.576, D Minor / Phrygian Eb — SIDE B TRACK 10 CLOSER: SPOTLIGHT lattice_bindubba + esq1 + droid_inharm + 136 Hz Hollow Dub Toms): slow-burning 120 BPM late-night Frankfurt afterhours closer — ultra-spacious heavy-swung 808 kick + deep octave-2 sub (MIDI 33-45 -> sub 38-55%), slithering 136 Hz hollow dub toms & dry clicks, chopped esq1 dub flashes trading weird calls with dark smoothed droid_inharm micro-squelches across wide stereo dub tails (pan -0.36/+0.36, delay_send 0.44, fx_send 0.36), huge 5+ LU corridor dub-outs, subterranean closing groove",
    "Stochastic Mist 237 (126 BPM, HEAVY swing 0.562, F Minor / Tritone B — BONUS SIDE B CLOSER: SPOTLIGHT seance_ghost + gendyn + fs77 + 190 Hz Congas): crisp 126 BPM swung minimal spine with deep octave-2 sub + 190 Hz swung congas & dry fmperc clicks, eerie stochastic gendyn bowed-wind horror swells answering ghostly fs77 formant whispers in wide stereo dub space (pan -0.36/+0.36, delay_send 0.44, fx_send 0.34), 2-3 cavernous breakdowns, deep Perlon outro",
    "Room 237 Spectral Choir (122 BPM, HEAVY swing 0.574, D Minor / Phrygian Eb / Dim G# — SPOTLIGHT yarrow_kamea + k26 + fs77 + 202 Hz Nikolai Congas): heavy-swung anadrum 808 kick + deep octave-2 sub, 202 Hz congas, warm k26 (level <=0.48) + haunted fs77 choir",
    "Calculated Void 1138 (125 BPM, HEAVY swing 0.558, F Minor / Phrygian Gb / Tritone B — SPOTLIGHT double_helix + vast + fm4 + 128 Hz Hollow Dub Toms): elastic Frankfurt minimal groove, vast + fm4 (role='mid')",
    "Clockwork Buchla Lament (124 BPM, HEAVY swing 0.566, E Harmonic Minor / Phrygian F / Dies Irae — SPOTLIGHT sigil_dream + west + prism + 106 Hz Funeral Dub Timpani): west LPG plucks answering prism Dies Irae harpsichord",
]


def perlon_horror_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4020]
    nxt_preset = next_sequencer_preset(room, perlon_horror=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    cue_form = PERLON_HORROR_FORMS[len(passed) % len(PERLON_HORROR_FORMS)]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 65 = "PERLON HORROR — PART 2 (SIDE B)" — Sealing the 10-Track `Inkling — Perlon Horror Sessions` LP! You have about {COMPOSE_MIN:.0f} minutes.\n'
            'SESSION 64 WAS A 5/5 CLEAN SWEEP (PC 111 — Tracks 01-05 ALREADY LIVE in Jellyfin "Inkling — Perlon Horror Sessions", 0.00061%-0.00322% 6-7 kHz PSD!):\n'
            '  - Side A Highlights: take-3974 (LP Opener Flagship! prism+ens, 104 Hz timpani, 41% sub, 0.202 width), take-3978 (Monster Narcotic Syntax club groove! west+droid_inharm, 132 Hz dub toms, 45.9% sub, LRA 3.9), take-3956 (7.0 LU Nikolai × Room 237 dub), take-3964 (5.0 LU west+fm4 weirdness), take-3980 (0.212 stereo width).\n\n'
            'SESSION 65 SIDE B MANDATORY CALIBRATION & FRESH PALETTE (LOCK 64b SUB/WIDTH + 64a DUB BREAKDOWNS FROM TAKE 1!):\n'
            '  1. DEEP OCTAVE-2 SUB + WIDE STEREO + CAVERNOUS DUB BREAKDOWNS ON EVERY TRACK:\n'
            '     - ALWAYS use "sub" on lane 1 (level 0.50-0.54, pan 0.0, 0% kick overlap) played in DEEP OCTAVE 2 (MIDI 33-45: C2=36, D2=38, E2=40, F2=41, G2=43) -> locks sub_20_80 = 38-55% from Take 1!\n'
            '     - WIDE STEREO DUB SPACE (TARGET side_mid 0.16-0.24!): pan percussion -0.24/+0.26 (delay_send 0.22, fx_send 0.14) and pan synths -0.36/+0.36 with BIG sends (delay_send 0.44, fx_send 0.34)!\n'
            '     - CAVERNOUS DUB BREAKDOWNS: drop BOTH kick & bass in 2-3 sections so pre-master LRA hits 5.5-10.5 LU (-> mastered 3.5-6.5 LU, combining 64b sub/width with 64a dub space!).\n'
            '  2. ZERO "prism + ens" REPEATS — 5 BRAND-NEW SIDE B SYNTH PAIRINGS + "yarrow_kamea" SPOTLIGHT:\n'
            '     - Track 06: "k26 + fs77" + "yarrow_kamea" + 202 Hz Nikolai congas (122 BPM, swing 0.574 — IMPORTANT: keep k26 level <= 0.48 and Cutoff <= 0.45 so shimmer stays < 0.015 and flat-tops < 1.0/m!)\n'
            '     - Track 07: "vast + fm4" (set role="mid" on fm4!) + "double_helix" + 128 Hz hollow dub toms (125 BPM, swing 0.558)\n'
            '     - Track 08: "ion + esq1" + "sigil_dream" + 184 Hz woody bongos/congas (123 BPM, swing 0.570)\n'
            '     - Track 09: "west + prism" + "watchtower_dream" + 106 Hz funeral dub timpani (124 BPM, swing 0.566)\n'
            '     - Track 10: "esq1 + droid_inharm" (or "gendyn + fs77") + "lattice_bindubba" / "yarrow_kamea" + 136 Hz dub toms (120 BPM, swing 0.576 — late-night Frankfurt afterhours closer!)\n'
            '  3. PERMANENT ZERO-ALIASING DRUM & HEAVY PERLON SWING STANDARD (100% BANNED: studio_hats, horror_drums, thing_drums, perc Mode 3!):\n'
            '     - REAL HEAVY PERLON SWING (0.558-0.578) serialized onto EVERY pattern via song_setup(swing=0.574)!\n'
            '     - 100% bessel_membrane (snare_wire=0.0, 104-208 Hz congas/bongos/dub-toms/timpani) + bone-dry fmperc (Noise<=0.02, Drive=0.0, Punch<=0.10, Decay<=0.14), ZERO perc compression!\n\n'
            '4-STEP MODULAR WORKFLOW (PERLON HORROR PART 2):\n'
            '  Step A: Call song_setup(bpm=122, swing=0.574, master=true, reset_sections=true, lanes=[...]) (120-126 BPM, HEAVY swing 0.558-0.578! 6 lanes):\n'
            '    - Lane 0: {"machine": "anadrum", "role": "kick", "level": 0.90, "pan": 0.0, "params": {"Tune": 0.22, "Sweep": 0.52, "Decay": 0.32, "Noise": 0.02, "Drive": 0.16, "Tone": 0.34, "Punch": 0.66, "Body": 0.78}}\n'
            '    - Lane 1: {"machine": "sub", "role": "bass", "level": 0.52, "pan": 0.0, "params": {"Decay": 0.34, "Drive": 0.26, "Cutoff": 0.42, "Resonance": 0.35}} (ALWAYS deep octave 2 MIDI 33-45, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.48, "pan": -0.24, "delay_send": 0.22, "fx_send": 0.14, "params": {"Tune": 0.46, "Sweep": 0.34, "Decay": 0.42, "Noise": 0.02, "Drive": 0.08, "Tone": 0.34, "Punch": 0.48, "Body": 0.68}} (auto-wired to bessel_membrane!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.36, "pan": 0.26, "delay_send": 0.22, "fx_send": 0.08, "params": {"Tune": 0.54, "Ratio": 0.38, "Index": 0.22, "Decay": 0.13, "Noise": 0.02, "Tone": 0.32, "Punch": 0.09, "Drive": 0.0}} (bone-dry wooden rim-clicks!)\n'
            '    - Lanes 4 & 5: TWO fresh Side B synths — "k26"+"fs77" (keep k26 level<=0.48, Cutoff<=0.45!), "vast"+"fm4" (role="mid" on fm4!), "ion"+"esq1", "west"+"prism", "esq1"+"droid_inharm", or "gendyn"+"fs77" (pan -0.36/+0.36, delay_send 0.44, fx_send 0.34, sparse call-and-response <=20% overlap!). NO "prism"+"ens"!\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane! Pass base_hz=104..204 inside params to sculpt funeral timpani / hollow dub toms / woody bongos / Nikolai congas!).\n'
            '  Step C: Call song_section(index=0..11, ...) — build Markus Nikolai negative space, cheeky kick drop-outs, Narcotic Syntax weirdness, and 2-3 deep kick+bass drop breakdowns (drop=["0","1"]) for pre-master LRA 5.5-10.5 LU (-> mastered 3.5-6.5 LU!).\n'
            '  Step D: Call song_play(expect="...", chain=[...]) — at 120-126 BPM, 16-20 sections of 64 rows = 2:05 to 2:40!\n\n'
            'HARD ENGINEERING & COMFORT TARGETS (ENFORCED AUTOMATICALLY!):\n'
            '  - Tempo 120-126 BPM (distinct every track!), REAL HEAVY swing 0.558-0.578, duration >= 120 s, master=true (-15.8 LUFS exact, TP <= -1.8 dBTP / target -2.3 dBTP, flat-tops < 1.0/m!).\n'
            '  - Spacious minimal density & razor-clean top-end: onsets 1.65..4.8/s (sweet spot 2.4-3.8/s), pre-master LRA 4.2..14.5 LU (aim 5.5-10.5 LU!), shimmer_p90 <= 0.025, air_6k_20k <= 0.0006, sub_20_80 >= 0.25 (sweet spot 38-55%!), wide stereo side_mid >= 0.14!\n'
            '  - Kick leads bass (+0.5..+6.5 dB, target +1.8..+4.2 dB) and owns peak ceiling; 0% kick/bass overlap; >=65% kick spine.\n'
            f'Your assigned Perlon Horror Side B track: {cue_form}.\n'
            f'Your assigned oddball sequencer preset: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 65 Perlon Horror Side B tracks promoted so far (vary BPM, heavy swing, synth pairing, 104-204 Hz Bessel tuning, and sequencer EVERY track — ZERO prism+ens!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


ROMINIMAL_FORMS = [
    "Bucharest Dusty Keys (122 BPM, supple swing 0.568, Ab Dorian [32,34,35,37,39,41,42] — TRACK 01: SPOTLIGHT sigil_dream + otis + west + 196 Hz Congas, >=3:20): warm round anadrum 808 kick (min gap >=4 steps, NO double-time kicks!) + elastic octave-2 sub bass with varied gates (0.16-0.80) & 0% kick overlap, snappy 196 Hz bessel_membrane Perlon congas & bone-dry fmperc wood-ticks, dusty vintage ES5505 otis electric-piano/organ chords (Group B, warm MIDI 56-68) trading sparse 3-6 note dub phrases with wet-diffused Buchla west LPG plucks (Group C, MIDI 56-68 -> chorus+delay+cathedral!), DJ intro, evolving Act I, cavernous dub break, Act III peak, clean mix-out (26-30 chain entries!)",
    "Zip & Sammy Dee Pocket (124 BPM, supple swing 0.562, Eb Dorian [39,41,42,44,46,48,49] — TRACK 02: SPOTLIGHT double_helix + esq1 + fm4 + 130 Hz Dub Toms, >=3:20): hypnotic rolling 4/4 anadrum kick (gap >=4!) + rubbery octave-2 sub bassline (varied gates 0.14-0.82), slithering 130 Hz bessel_membrane hollow dub toms & crisp dry fmperc ticks, warm dusty esq1 dub-chord stabs (Group B, MIDI 54-66) answering diffused Narcotic/Rominimal fm4 (role='mid', Group C, MIDI 56-68) dub pings swimming in real parallel delay/BEND/wooden-room returns, 26-30 chain entries with real DJ intro, deep dub breakdown & outro",
    "Sunwaves Afterhours (121 BPM, supple swing 0.572, F Dorian [41,43,44,46,48,50,51] — TRACK 03: SPOTLIGHT yarrow_kamea + otis + prism + 178 Hz Woody Bongos, >=3:20): ultra-supple 121 BPM [a:rpia:r] Rhadoo/Inspirescu pocket — clean 4/4 kick (gap >=4!) + deep octave-2 sub (varied gates), woody 178 Hz bessel_membrane bongos & dry woodblock ticks, dusty vintage otis keys/organ washes (Group B, MIDI 55-67) answering sparse glassy prism dub chimes (Group C, MIDI 57-68, diffused through cathedral!) floating inside lush wooden-room & ping-pong tails, 26-28 chain entries",
    "Pantytec Deep Pocket (125 BPM, supple swing 0.558, B Minor [35,37,38,40,42,43,45] — TRACK 04: SPOTLIGHT lattice_bindubba + czpd + ion + 122 Hz Hollow Dub Toms, >=3:20): lithe 125 BPM Frankfurt/Bucharest minimal roller — clean 4/4 kick (gap >=4!) + elastic octave-2 sub/pvx2 bass (varied gates 0.16-0.84), warm 122 Hz hollow dub toms & dry fmperc clicks, dusky czpd phase-distortion dub chords (Group B, MIDI 55-67) answering deep diffused ion Moog stabs (Group C, MIDI 54-66) with huge negative space and cavernous dub breaks, 28-32 chain entries",
    "Guesthouse Sunrise (123 BPM, supple swing 0.566, D Dorian [38,40,41,43,45,47,48] — TRACK 05: SPOTLIGHT watchtower_dream + k26 + fs77 + 210 Hz Micro-Congas, >=3:20): warm sunrise Rominimal closer — supple 4/4 kick (gap >=4!) + bouncy octave-2 sub bass (varied gates), lively 210 Hz swung micro-congas & bone-dry wood-ticks, warm muted k26 spectral pads (Group B, level <=0.48, MIDI 55-67) answering diffused airy fs77 formant whispers (Group C, MIDI 57-68) blooming across wooden-room & BEND dub returns, 26-30 chain entries with clean DJ outro",
    "Arpiar Midnight Dub (126 BPM, supple swing 0.554, Eb Dorian [39,41,42,44,46,48,49] — BONUS TRACK: SPOTLIGHT seance_ghost + ens + west + 148 Hz Congas, >=3:20): crisp 126 BPM club roller — clean 4/4 kick (gap >=4!) + deep octave-2 sub + 148 Hz subterranean congas & dry clicks, warm brooding ens pad swells (Group B, MIDI 54-66) answering diffused Buchla west LPG dub plucks (Group C, MIDI 56-68), 28-32 chain entries",
]


def rominimal_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4041]
    nxt_preset = next_sequencer_preset(room, rominimal=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    cue_form = ROMINIMAL_FORMS[len(passed) % len(ROMINIMAL_FORMS)]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 66 = "EARLY PERLON × ROMINIMAL TECH HOUSE" (Policy 113 FX Fix LIVE + STRICT >= 3:00 Minimum!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'THE PRODUCER\'S DIRECT BRIEF (PC 113 + PC 114 — READ EVERY LINE CAREFULLY!):\n'
            '  "OK, let\'s try a new round with the FX fix in place. Three minute tracks minimum."\n'
            '  INFLUENCES: Early Perlon (Zip, Sammy Dee, Pantytec, Villalobos) × Bucharest Rominimal ([a:rpia:r] Rhadoo, Petre Inspirescu, Raresh, Cristi Cons).\n'
            '  BRAND-NEW HARMONIC WORLD: ZERO horror/Dies-Irae motif reuse! Use fresh Dorian & minor keys (Ab Dorian, Eb Dorian, F Dorian, B Minor, D Dorian)!\n\n'
            'POLICY 113 FX & MIX-HIERARCHY UPGRADE IS NOW LIVE AUTOMATICALLY ON EVERY TAKE:\n'
            '  - ZERO loud/dry leads: Lane 4 (Chords/Keys -> Group B) is auto-wired through inline mn3209_chorus -> ping-pong delay (replace mode), and Lane 5 (Lead -> Group C) is auto-wired through mn3209_chorus -> delay -> cathedral (mix 0.68, replace mode), BOTH with 0 dB dry makeup & warm 3.5-3.8 kHz LPF + real parallel Delay/Echo/BEND/Wooden-Room returns!\n'
            '  - Kick (Direct, 0 sends) + Bass (Group A, 0 sends) + Percussion (Group D) own the foreground; Lead (Group C) sits tucked 18-24 dB below kick & >=4.5 dB below Chords (Group B), while combined wet space blooms +15..+24 dB over the lead!\n'
            '  - MANDATORY --stems GATE enforces |kick-bass| <= 5 dB, kick-lead >= 14 dB, chords-lead >= 4.5 dB, wet-lead >= +8 dB, fx_return >= -45 dBFS on EVERY render!\n\n'
            '4 NON-NEGOTIABLE MUSICAL RULES FOR SESSION 66:\n'
            '  1. STRICT >= 3:00 MINIMUM DURATION (>= 180.0s — TARGET 3:20 TO 4:00!):\n'
            '     - At 121-126 BPM, one 64-row (4-bar) section is ~7.6-7.9 s, so you MUST pass 25 to 32 section indices in song_play(chain=[...])!\n'
            '     - Write 12-16 distinct 4-bar sections (0..11 or 0..15) and arrange a real 26-30 entry DJ journey: DJ intro (0,1) -> Act I groove (2,3,4,5,6,7) -> mini-drop (8) -> Act II dev (9,10,11,3,5,12) -> cavernous dub breakdown (13,8) -> Act III peak (14,15,6,9,11,14,15) -> DJ mix-out (12,1,0) — never repeat >8 bars verbatim!\n'
            '  2. STRICTLY NO DOUBLE-TIME KICKS (ENFORCED AUTOMATICALLY!):\n'
            '     - Minimum step gap between kick hits MUST be >= 4 steps across every section (clean supple 4/4 "X...X...X...X..." with occasional dropped beat 4 "X...X...X......." — NEVER 16th/8th double-time kick rolls!).\n'
            '  3. WARM CLUB REGISTER (MIDI 55-68) & LITHE FLEXIBLE GATES (0.14..0.86):\n'
            '     - NEVER write shrill octave-5 MIDI 73+ lead runs (rejected pre-render!). Keep Chords (lane 4) & Lead (lane 5) in warm club mid-register MIDI 55-68 with SPARSE 3-to-6-note dub phrases per 4 bars so the inline cathedral/delay & parallel returns bloom between notes!\n'
            '     - Vary note gate lengths (0.14..0.86) and velocity dynamics across bass & melodic steps so grooves breathe between clipped staccato pops and warm legato glides!\n'
            '  4. SUPPLE PERLON SWING (0.554-0.574) + VINTAGE OTIS KEYS + ZERO-ALIASED BESSEL DRUMS:\n'
            '     - Tempo 120.5-126.0 BPM, swing 0.554-0.574 serialized on EVERY pattern.\n'
            '     - BANNED: studio_hats, horror_drums, thing_drums, AND perc! Use ONLY anadrum kick (lane 0), deep octave-2 sub/pvx2 bass (lane 1, MIDI 32-46, 0% kick overlap), bessel_membrane congas/bongos/dub-toms (lane 2, 115-220 Hz, snare_wire=0.0, ZERO perc comp), and bone-dry wooden fmperc ticks (lane 3, Noise<=0.02, Drive=0.0)!\n'
            '     - Feature vintage "otis" (ES5505 warm_tables dusty electric pianos/organs!) alongside classic ("esq1", "czpd", "k26", "ens", "ion", "fm4" role="mid") & modern ("west", "prism", "fs77", "vast") synths!\n\n'
            '4-STEP MODULAR WORKFLOW (SESSION 66 PERLON × ROMINIMAL):\n'
            '  Step A: Call song_setup(bpm=122, swing=0.568, master=true, reset_sections=true, lanes=[...]) (120.5-126 BPM, 6 lanes):\n'
            '    - Lane 0: {"machine": "anadrum", "role": "kick", "level": 0.90, "pan": 0.0, "params": {"Tune": 0.22, "Sweep": 0.52, "Decay": 0.32, "Noise": 0.02, "Drive": 0.16, "Tone": 0.34, "Punch": 0.66, "Body": 0.78}}\n'
            '    - Lane 1: {"machine": "sub", "role": "bass", "level": 0.54, "pan": 0.0, "params": {"Decay": 0.34, "Drive": 0.24, "Cutoff": 0.42, "Resonance": 0.35}} (ALWAYS deep octave 2 MIDI 32-46, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.48, "pan": -0.24, "delay_send": 0.22, "fx_send": 0.16, "params": {"Tune": 0.46, "Sweep": 0.34, "Decay": 0.42, "Noise": 0.02, "Drive": 0.08, "Tone": 0.34, "Punch": 0.48, "Body": 0.68}} (auto-wired bessel_membrane!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.36, "pan": 0.26, "delay_send": 0.22, "fx_send": 0.10, "params": {"Tune": 0.54, "Ratio": 0.38, "Index": 0.22, "Decay": 0.13, "Noise": 0.02, "Tone": 0.32, "Punch": 0.09, "Drive": 0.0}} (bone-dry wooden clicks!)\n'
            '    - Lane 4 (Group B Chords/Keys): "otis", "esq1", "czpd", "k26" (level<=0.48), or "ens" (pan -0.32, delay_send 0.78, fx_send 0.88, level 0.60, MIDI 55-68!)\n'
            '    - Lane 5 (Group C Diffused Lead): "west", "fm4" (role="mid"!), "prism", "ion", or "fs77" (pan +0.34, delay_send 0.88, fx_send 0.94, level 0.52, sparse MIDI 55-68!)\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane + inline wet diffusion on lanes 4 & 5! Pass base_hz=120..210 inside params).\n'
            '  Step C: Call song_section(index=0..13, ...) — write 12-16 distinct 4-bar sections (include 2-3 kick+bass drop breakdowns for LRA 4.5-10.0 LU, NO double-time kicks, MIDI 55-68, varied gates 0.14-0.86!).\n'
            '  Step D: Call song_play(expect="...", chain=[...]) with 26-30 chain entries -> STRICTLY >= 180.0s (3:15-3:55)!\n\n'
            f'Your assigned Session 66 Rominimal track: {cue_form}.\n'
            f'Your assigned oddball sequencer preset: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 66 Perlon × Rominimal tracks promoted so far (vary BPM, Dorian/minor key, synth pairing, 120-210 Hz Bessel tuning, and sequencer EVERY track!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


WHITE_ROOMS_FORMS = [
    "Clinical Opener (125.0 BPM, sleek swing 0.534, F# Minor [30,32,33,35,37,38,40] — TRACK 01: SPOTLIGHT watchtower_dream + otis + west + sub + 175 Hz Bessel Clave/Congas, >=3:30 target 4:10-4:40): In White Rooms rubbery analog sub bass motor (varied gates 0.16-0.72, 0% kick overlap) + dry center 4/4 anadrum kick (min gap >=4!), taut 175 Hz bessel_membrane woody claves/congas + sterile bone-dry fmperc wood-ticks, glassy vintage otis minor-9th stabs (Group B, warm LPF <=2.6k, level<=0.56, K-B>=10dB, MIDI 54-66) trading uncanny semitone phrases with wet-diffused west horror arps/plucks (Group C, MIDI 54-68 -> chorus+delay+cathedral!), DJ intro, elastic Act I groove, sterile fluorescent-corridor breakdown (drop kick+bass!), tense Act III climax, clean mix-out (33-37 chain entries across 14-16 distinct sections!)",
    "Syncopated Tom/Clave Stalker (126.0 BPM, sleek swing 0.538, C# Phrygian [37,38,40,42,44,45,47] — TRACK 02: SPOTLIGHT double_helix + esq1 + fm4 + pvx2 + 138 Hz Bessel Dub Toms, >=3:30 target 4:10-4:40): Mandarine Girl / Night Falls taut woody 138 Hz bessel_membrane polyrhythm & crisp fmperc woodblocks locked with creeping Phrygian b2 pvx2 bass ostinato (varied gates 0.16-0.72, 0% kick overlap) + punchy 4/4 anadrum kick (gap >=4!), cold brooding esq1 Phrygian minor-2nd chords (Group B, level<=0.54, MIDI 54-66) answering diffused eerie fm4 (role='mid', Group C, MIDI 56-68) dub pings; cavernous dub-echo horror breakdown before snapping back into the club groove (34-38 chain entries across 14-16 sections!)",
    "Nocturnal Corridor (124.0 BPM, sleek swing 0.544, A Harmonic Minor [33,35,36,38,40,41,44] — TRACK 03: SPOTLIGHT seance_ghost + ens + prism + bass + 205 Hz Bessel Hollow Rims, >=3:30 target 4:10-4:40): deep brooding Body Language / Movements low-end sway (analog bass machine, deep MIDI 33-45, varied gates 0.18-0.72) + dry 4/4 kick (gap >=4!) + woody 205 Hz bessel_membrane hollow rims & fmperc ticks, distant haunting ens string-machine shadows (Group B, level<=0.52, MIDI 54-66) answering sparse glassy prism clinical chimes (Group C, MIDI 56-68) floating inside seance spectral-freeze ghosts (seed<1000) & cathedral hall; dramatic late-track breakdown inversion (32-36 chain entries across 14-16 sections!)",
    "Fluorescent Pulse (127.5 BPM, sleek swing 0.528, D Minor [38,40,41,43,45,46,48] — TRACK 04: SPOTLIGHT sigil_dream + czpd + ion + sub + 155 Hz Bessel Taut Toms, >=3:30 target 4:10-4:45): driving sleek 127.5 BPM electro-tech horror engine — punchy 4/4 anadrum kick (gap >=4!) + staccato 16th-note syncopated sub bass ostinato (varied gates 0.16-0.68, 0% kick overlap), crisp 155 Hz bessel_membrane tom counterpoint & dry fmperc ticks, cold czpd minor-major-7th chord shadows (Group B, level<=0.54, MIDI 54-66) answering diffused ion electro-tech horror arps (Group C, strictly wet-tucked, MIDI 54-68) with two distinct high-drama sterile breakdowns (34-38 chain entries across 14-16 sections!)",
    "Operating Theater Closer (125.5 BPM, sleek swing 0.536, G Minor [31,33,34,36,38,39,41] — TRACK 05: SPOTLIGHT yarrow_kamea + k26 + fs77 + sub + 225 Hz Bessel Clipped Woodblocks, >=3:30 target 4:10-4:45): hypnotic minimal closer merging warm rubbery sub-bounce (MIDI 31-43, varied gates 0.16-0.72), clipped 225 Hz woody bessel_membrane percussion dialogue & bone-dry fmperc ticks, warm muted k26 dark choir/organ pads (Group B, level<=0.46, MIDI 54-66) answering diffused ghostly fs77 formant whispers (Group C, MIDI 56-68); haunting minor-major-7th reverb coda & clean DJ mix-out (33-37 chain entries across 14-16 sections!)",
    "Sterile Ward Afterglow (126.5 BPM, sleek swing 0.532, E Phrygian [40,41,43,45,47,48,50] — BONUS TRACK: SPOTLIGHT lattice_bindubba + okit + west + pvx2 + 124 Hz Bessel Sub-Toms, >=3:30 target 4:10-4:40): crisp 126.5 BPM club horror roller — clean 4/4 kick (gap >=4!) + elastic pvx2 Phrygian bassline + 124 Hz subterranean dub toms & dry fmperc ticks, vintage 29.76 kHz okit ghostly keys (Group B, level<=0.54, MIDI 54-66) answering diffused west LPG horror plucks (Group C, MIDI 55-67) across 34-38 chain entries",
]


def white_rooms_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4085]
    nxt_preset = next_sequencer_preset(room, white_rooms=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    track_idx = len(passed) % len(WHITE_ROOMS_FORMS)
    cue_form = WHITE_ROOMS_FORMS[track_idx]
    _WR_SPECS = [
        (125.0, 0.534, "sub", "otis", "west", 0.50, 0.48, 175),
        (126.0, 0.538, "pvx2", "esq1", "fm4", 0.52, 0.48, 138),
        (124.0, 0.544, "bass", "ens", "prism", 0.50, 0.48, 205),
        (127.5, 0.528, "sub", "czpd", "ion", 0.52, 0.46, 155),
        (125.5, 0.536, "sub", "k26", "fs77", 0.46, 0.48, 225),
        (126.5, 0.532, "pvx2", "okit", "west", 0.52, 0.48, 124),
    ]
    a_bpm, a_sw, a_bass, a_chrd, a_lead, a_clvl, a_llvl, a_hz = _WR_SPECS[track_idx]
    a_lead_role = '"role": "mid", ' if a_lead == "fm4" else ""
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 68 = "WHITE ROOMS-ERA BOOKA SHADE × CLINICAL HORROR" (Track {len(passed) + 1} of 5 — STRICT >= 3:30 Minimum, Target 4:00-4:45!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'THE PRODUCER\'S DIRECT BRIEF (PC 118 — READ EVERY LINE CAREFULLY!):\n'
            '  "You can start up a new session aiming for White Rooms era Booka Shade with a horror edge."\n'
            '  INFLUENCES: Booka Shade — In White Rooms / Movements / Mandarine Girl / Night Falls / Body Language (2005-2006 Get Physical) pulled into a sterile, fluorescent-lit nocturnal horror world (The Shining cold corridors, Suspiria / Halloween creeping pulse, clinical white-room uncanny dread).\n'
            '  BRAND-NEW HARMONIC WORLD: ZERO motif reuse & ZERO Dies Irae clichés! Write 5 completely distinct tracks in F# Minor, C# Phrygian, A Harmonic Minor, D Minor, and G Minor with minor-second semitone turns, suspended minor-9ths, and minor-major-7th dread!\n\n'
            'POLICY 113 + PC 116 GROUP B + ZERO-ALIASED DRUMS ARE ENFORCED AUTOMATICALLY ON EVERY TAKE:\n'
            '  - ZERO loud/dry leads AND ZERO forward dry organ/chord takeover! Lane 4 (Group B Chords/Keys) gets warm <=2.6 kHz LPF + chorus/delay; Lane 5 (Group C Diffused Lead/Arp) gets inline chorus -> delay -> cathedral (replace mode, 0 dB dry makeup, 3.2 kHz LPF) + real parallel Delay/Echo/BEND/Wooden-Room returns!\n'
            '  - MANDATORY --stems GATE enforces: |kick-bass| <= 5.0 dB, K-B >= 10.0 dB (tuck Group B lane level 0.46-0.54!), K-C >= 14.0 dB (target 18-25 dB), B-C >= 4.5 dB, Wet-C >= +8.0 dB (target +15..+26 dB), fx_return >= -45.0 dBFS!\n'
            '  - BANNED: studio_hats, perc, horror_drums, thing_drums! Use ONLY anadrum kick (lane 0), deep octave-2 bass (lane 1), bessel_membrane woody congas/claves/dub-toms (lane 2, 115-240 Hz, snare_wire=0.0, ZERO perc comp), and bone-dry wooden fmperc ticks (lane 3, Noise<=0.02, Drive=0.0)!\n\n'
            '4 NON-NEGOTIABLE MUSICAL RULES FOR SESSION 68:\n'
            '  1. STRICT >= 3:30 MINIMUM DURATION (>= 210.0s — TARGET 4:00 TO 4:45!):\n'
            '     - At 124-128 BPM, one 64-row (4-bar) section is ~7.5-7.7 s, so pass 32 to 36 section indices in song_play(chain=[...])!\n'
            '     - Write 12-14 distinct 4-bar sections (0..11 or 0..13) where bars 1-4 vary in rhythm/pitches, and arrange a real 32-36 entry Booka Shade journey: DJ intro (0,1) -> Act I groove (2,3,4,5,6,7) -> tension drop (8) -> Act II build (9,10,4,11,6,12) -> cavernous clinical horror breakdown (13,8,13 — strip kick+bass with "drop":["0","1"]!) -> Act III peak (11,5,9,10,12,6,11,7) -> ghostly coda & mix-out (13,1,0)!\n'
            '  2. SLEEK ELECTRO-TECH POCKET (124.0-128.0 BPM, SWING 0.525-0.548) + ZERO DOUBLE-TIME KICKS:\n'
            '     - Tighter, more architectural and elastic than rominimal: 124-128 BPM, swing 0.525-0.548 serialized on EVERY pattern.\n'
            '     - Minimum kick step gap >= 4 steps across every section (punchy dry 4/4 "X...X...X...X..." — NEVER 16th/8th kick rolls!).\n'
            '  3. RUBBERY ANALOG BASS OSTINATO (GROUP A, OCTAVE 2 MIDI 30-46, 0% KICK OVERLAP):\n'
            '     - Use varied gate_fraction (0.16-0.72) and velocity dynamics so the bassline rolls and snaps like In White Rooms!\n'
            '  4. WARM UNCANNY REGISTER (MIDI 54-68) & DRAMATIC HORROR BREAKDOWNS (LRA 4.5-11.0 LU):\n'
            '     - NEVER write shrill octave-5 MIDI 73+ lead runs! Keep Group B (lane 4) & Group C (lane 5) in warm club mid-register MIDI 54-68 with sparse breathing phrases so cathedral/delay tails bloom!\n'
            '     - Include 3-5 kick+bass drop breakdown entries in your chain (using "drop": ["0","1"]) so LRA lands cleanly >= 4.2 LU!\n\n'
            f'4-STEP MODULAR WORKFLOW FOR YOUR ASSIGNED TRACK ({a_bpm} BPM, {a_bass} / {a_chrd} / {a_lead}, {nxt_preset}):\n'
            f'  Step A: Call song_setup(bpm={a_bpm}, swing={a_sw}, master=true, reset_sections=true, lanes=[...]):\n'
            '    - Lane 0: {"machine": "anadrum", "role": "kick", "level": 0.92, "pan": 0.0, "params": {"Tune": 0.20, "Sweep": 0.54, "Decay": 0.30, "Noise": 0.02, "Drive": 0.16, "Tone": 0.32, "Punch": 0.70, "Body": 0.78}}\n'
            f'    - Lane 1: {{"machine": "{a_bass}", "role": "bass", "level": {0.54 if a_bass == "sub" else 0.46}, "pan": 0.0}} (deep octave 2 MIDI 30-46, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.40, "pan": -0.24, "delay_send": 0.24, "fx_send": 0.16, "params": {"Tune": 0.48, "Sweep": 0.32, "Decay": 0.38, "Noise": 0.02, "Drive": 0.08, "Tone": 0.34, "Punch": 0.50, "Body": 0.66}} (auto-wired bessel_membrane!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.36, "pan": 0.26, "delay_send": 0.24, "fx_send": 0.12, "params": {"Tune": 0.56, "Ratio": 0.40, "Index": 0.20, "Decay": 0.12, "Noise": 0.02, "Tone": 0.30, "Punch": 0.09, "Drive": 0.0}} (sterile woody clicks/claves!)\n'
            f'    - Lane 4 (Group B Horror Chords/Keys): {{"machine": "{a_chrd}", "level": {a_clvl}, "pan": -0.32, "delay_send": 0.80, "fx_send": 0.90}} (MIDI 54-66, K-B>=10 dB!)\n'
            f'    - Lane 5 (Group C Diffused Horror Arp/Lead): {{"machine": "{a_lead}", {a_lead_role}"level": {a_llvl}, "pan": 0.34, "delay_send": 0.88, "fx_send": 0.94}} (sparse MIDI 54-68!)\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane at base_hz={a_hz} + inline wet diffusion on lanes 4 & 5!).\n'
            '  Step C: Call song_section(index=0..13, ...) — write 12-14 distinct 4-bar sections (include 2-3 kick+bass drop breakdown sections, NO double-time kicks, MIDI 54-68, varied gates 0.16-0.72!).\n'
            '  Step D: Call song_play(expect="...", chain=[...]) with 32-36 chain entries -> STRICTLY >= 210.0s (4:00-4:35)!\n\n'
            f'YOUR ASSIGNED NEXT TRACK (DO NOT REPEAT ALREADY-PROMOTED TRACKS!): {cue_form}.\n'
            f'YOUR ASSIGNED SEQUENCER PRESET: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 68 tracks ALREADY PROMOTED (DO NOT REUSE their BPM, key, or synth pairing!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


HORROR_LUCIANO_FORMS = [
    "Haunted Conga Mistake (124.5 BPM, heavy Luciano swing 0.566, Eb Dorian [39,41,42,44,46,48,49] — TRACK 01: SPOTLIGHT watchtower_dream + otis + west + sub + 188 Hz 7-Step Bessel Congas, >=3:30 target 4:05-4:40): bouncy Orange Mistake rolling sub bass (varied gates 0.14-0.84, 0% kick overlap) + dry center 4/4 anadrum kick (min gap >=4!), 7-step polymetric tumbling 188 Hz bessel_membrane congas/bongos & playful dry fmperc claves, dusty vintage otis eerie marimba/organ dub stabs (Group B, warm LPF <=2.6k, level<=0.50, K-B>=10dB, MIDI 52-66) trading spooky calls with wet-diffused west LPG horror plucks (Group C, MIDI 54-68 -> chorus+delay+cathedral!); asymmetrical echoed conga horror breakdown before snapping back into the rolling Cadenza sub-pocket (32-36 chain entries across 12-14 sections!)",
    "Schifrin Woodblock Seance (125.5 BPM, heavy Luciano swing 0.562, B Phrygian [35,36,38,40,42,43,45] — TRACK 02: SPOTLIGHT seance_ghost + esq1 + prism + pvx2 + 142 Hz Bessel Hollow Woodblocks, >=3:30 target 4:05-4:40): eerie THX-1138 / Exorcist hollow 142 Hz bessel_membrane wood/marimba counterpoint & crisp fmperc rims locked with prowling pvx2 Phrygian bass (varied gates 0.14-0.84, 0% kick overlap) + warm 4/4 kick (gap >=4!), cold brooding esq1 Phrygian minor-2nd stabs (Group B, level<=0.52, MIDI 52-66) answering diffused prism haunted chimes (Group C, MIDI 54-68) swimming in seance spectral-freeze ghosts (seed<1000) & dub delays (33-36 chain entries across 12-14 sections!)",
    "Midnight Cadenza Whisper (123.5 BPM, heavy Luciano swing 0.572, F Harmonic Minor [41,43,44,46,48,49,52] — TRACK 03: SPOTLIGHT double_helix + ens + fs77 + bass + 218 Hz Bessel Latin-Minimal Congas, >=3:30 target 4:05-4:40): heavy swung Cadenza Latin-minimal groove — warm 4/4 kick (gap >=4!) + springy analog bass (deep MIDI 36-46, varied gates 0.16-0.82) + rolling 218 Hz bessel_membrane congas & playful fmperc woodblock ghost rolls, detuned ens string-machine horror fog (Group B, level<=0.42, MIDI 52-66) answering haunting fs77 dark vowel whispers (/u/ /o/ /a/, P3<=0.52, P6<=0.48, Group C, level<=0.46, MIDI 54-66); mischievous percussion-only horror breakdown (32-35 chain entries across 12-14 sections!)",
    "Polyrhythm Crypt (126.5 BPM, heavy Luciano swing 0.558, C Dorian-b5 [36,38,39,41,42,45,46] — TRACK 04: SPOTLIGHT lattice_bindubba + czpd + fm4 + sub + 118 Hz 5-over-4 Bessel Dub Toms, >=3:30 target 4:05-4:40): driving nocturnal tech-house pulse with 5-over-4 woody 118 Hz bessel_membrane rim/tom dialogue & dry fmperc ticks + rubbery staccato sub bass ostinato (varied gates 0.14-0.80, 0% kick overlap), uncanny czpd Dorian-b5 chord stabs (Group B, level<=0.52, MIDI 52-66) answering eerie dub-echoed fm4 (role='mid', Group C, MIDI 54-68) pings; cavernous polyrhythmic breakdown drops before locking back in (33-36 chain entries across 12-14 sections!)",
    "Carnival of Shadows Closer (124.0 BPM, heavy Luciano swing 0.568, Bb Minor [34,36,37,39,41,42,44] — TRACK 05: SPOTLIGHT yarrow_kamea + k26 + ion + sub + 245 Hz Bessel Tumbling Bongos, >=3:30 target 4:05-4:40): warm hypnotic closer blending tumbling haunted 245 Hz hand-percussion & playful fmperc claves, rubbery Bb-minor sub-bounce (MIDI 34-46, varied gates 0.14-0.84), warm muted k26 dark organ/choir shadows (Group B, level<=0.46, MIDI 52-66) answering diffused eerie ion minor-9th plucks (Group C, level<=0.44, MIDI 54-68); lingering minor-9th cathedral dub coda & clean mix-out (32-36 chain entries across 12-14 sections!)",
    "Schifrin Woodblock Seance (125.5 BPM, heavy Luciano swing 0.562, B Phrygian [35,36,38,40,42,43,45] — TRACK 06: SPOTLIGHT namagiri_dream + esq1 + prism + pvx2 + 142 Hz Bessel Hollow Woodblocks, >=3:30 target 4:05-4:40): eerie THX-1138 / Exorcist hollow 142 Hz bessel_membrane wood/marimba counterpoint & crisp fmperc rims locked with prowling pvx2 Phrygian bass (varied gates 0.14-0.84, 0% kick overlap) + warm 4/4 kick (gap >=4!), cold brooding esq1 Phrygian minor-2nd stabs (Group B, level<=0.52, MIDI 52-66) answering diffused prism haunted chimes (Group C, MIDI 54-68) across 33-36 chain entries",
]


def horror_luciano_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4125]
    nxt_preset = next_sequencer_preset(room, horror_luciano=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    track_idx = len(passed) % len(HORROR_LUCIANO_FORMS)
    cue_form = HORROR_LUCIANO_FORMS[track_idx]
    _HL_SPECS = [
        (124.5, 0.566, 0.90, "sub", 0.54, "otis", 0.50, "west", 0.46, 188),
        (125.5, 0.562, 0.90, "pvx2", 0.48, "esq1", 0.52, "prism", 0.46, 142),
        (123.5, 0.572, 0.86, "bass", 0.60, "ens", 0.42, "fs77", 0.46, 218),
        (126.5, 0.558, 0.90, "sub", 0.54, "czpd", 0.52, "fm4", 0.46, 118),
        (124.0, 0.568, 0.90, "sub", 0.54, "k26", 0.46, "ion", 0.44, 245),
        (125.5, 0.562, 0.90, "pvx2", 0.48, "esq1", 0.52, "prism", 0.46, 142),
    ]
    a_bpm, a_sw, a_klvl, a_bass, a_blvl, a_chrd, a_clvl, a_lead, a_llvl, a_hz = _HL_SPECS[track_idx]
    a_lead_role = '"role": "mid", ' if a_lead == "fm4" else ""
    a_lead_params = ', "params": {"3": 0.44, "6": 0.40}' if a_lead == "fs77" else ""
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 69 = "HORROR × LUCIANO PLAYFUL MINIMAL-TECH" (Track {len(passed) + 1} of 5 — STRICT >= 3:30 Minimum, Target 4:05-4:40!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'THE PRODUCER\'S DIRECT BRIEF (PC 120 — READ EVERY LINE CAREFULLY!):\n'
            '  "You can do another round but this time mess around with Horror/Luciano tracks."\n'
            '  INFLUENCES: Golden-era Luciano (Cadenza / Minus / Perlon — Orange Mistake, Bomberos, Fourges et Sabres, Amelie on Ice) twisted into a mischievous, haunted midnight percussion laboratory (John Carpenter pulse, Lalo Schifrin THX-1138 / Exorcist eerie marimba/wood ostinatos, Suspiria / The Shining ghostly shadows).\n'
            '  BRAND-NEW HARMONIC WORLD: ZERO Session 68 key/motif reuse & ZERO Dies Irae clichés! Write 5 fresh dark tracks in Eb Dorian, B Phrygian, F Harmonic Minor, C Dorian-b5, and Bb Minor!\n\n'
            'POLICY 113 + PC 116 GROUP B + ZERO-ALIASED DRUMS ARE ENFORCED AUTOMATICALLY ON EVERY TAKE:\n'
            '  - ZERO loud/dry leads AND ZERO forward dry organ/chord takeover! Lane 4 (Group B Chords/Keys) gets warm <=2.6 kHz LPF + chorus/delay; Lane 5 (Group C Diffused Lead/Arp) gets inline chorus -> delay -> cathedral (replace mode, 0 dB dry makeup, 3.2 kHz LPF) + real parallel Delay/Echo/BEND/Wooden-Room returns!\n'
            '  - MANDATORY --stems GATE enforces: |kick-bass| <= 5.0 dB, K-B >= 10.0 dB, K-C >= 14.0 dB (target 18-30 dB), B-C >= 4.5 dB, Wet-C >= +8.0 dB (target +15..+28 dB), fx_return >= -45.0 dBFS!\n'
            '  - BANNED: studio_hats, perc, horror_drums, thing_drums! Use ONLY anadrum kick (lane 0), deep octave-2 bouncy bass (lane 1), bessel_membrane polymetric congas/bongos/woodblocks/claves (lane 2, 105-265 Hz, snare_wire=0.0, ZERO perc comp), and playful bone-dry wooden fmperc ticks/claves (lane 3, Noise<=0.02, Drive=0.0)!\n\n'
            '4 NON-NEGOTIABLE MUSICAL RULES FOR SESSION 69:\n'
            '  1. STRICT >= 3:30 MINIMUM DURATION (>= 210.0s — TARGET 4:05 TO 4:40!):\n'
            '     - At 123-127 BPM, one 64-row (4-bar) section is ~7.6-7.8 s, so pass 32 to 36 section indices in song_play(chain=[...])!\n'
            '     - Write 12-14 distinct 4-bar sections (0..11 or 0..13) with real per-bar rhythmic/pitch variation, and arrange a mischievous 32-36 entry Luciano × Horror journey with 3-5 asymmetrical kick+bass drop breakdowns (using "drop": ["0","1"]) where echoed haunted congas & horror shadows take over (keeps LRA cleanly >= 4.2 LU)!\n'
            '  2. HEAVY BOUNCY LUCIANO SWING (0.556-0.576) + POLYMETRIC PERCUSSION + ZERO DOUBLE-TIME KICKS:\n'
            '     - Open the pocket wide: 123.0-127.0 BPM, swing 0.556-0.576 serialized on EVERY pattern.\n'
            '     - Push odd-length polymetric accents (5-step, 7-step, 11-step loops rolling across 4/4 bars) and playful velocity ghost rolls on lanes 2 & 3 around a clean dry 4/4 kick (min step gap >= 4 steps — NEVER 16th/8th kick rolls!).\n'
            '  3. BOUNCY RUBBERY SUB-GROOVE (GROUP A, OCTAVE 2 MIDI 32-46, 0% KICK OVERLAP):\n'
            '     - Vary gate_fraction (0.14-0.84) and velocity dynamics so the bassline ducks, pops, and bounces like Orange Mistake!\n'
            '  4. WARM UNCANNY REGISTER (MIDI 52-68) & SPARSE BREATHING DUB PHRASES:\n'
            '     - NEVER write shrill octave-5 MIDI 73+ lead runs! Keep Group B (lane 4) & Group C (lane 5) in warm club register MIDI 52-68 with sparse breathing phrases so cathedral/delay tails bloom!\n\n'
            f'4-STEP MODULAR WORKFLOW FOR YOUR ASSIGNED TRACK ({a_bpm} BPM, swing {a_sw}, {a_bass} / {a_chrd} / {a_lead}, {nxt_preset}):\n'
            f'  Step A: Call song_setup(bpm={a_bpm}, swing={a_sw}, master=true, reset_sections=true, lanes=[...]):\n'
            f'    - Lane 0: {{"machine": "anadrum", "role": "kick", "level": {a_klvl}, "pan": 0.0, "params": {{"Tune": 0.20, "Sweep": 0.54, "Decay": 0.30, "Noise": 0.02, "Drive": 0.14, "Tone": 0.32, "Punch": 0.68, "Body": 0.78}}}}\n'
            f'    - Lane 1: {{"machine": "{a_bass}", "role": "bass", "level": {a_blvl}, "pan": 0.0}} (deep octave 2 MIDI 32-46, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.40, "pan": -0.24, "delay_send": 0.28, "fx_send": 0.18, "params": {"Tune": 0.48, "Sweep": 0.32, "Decay": 0.38, "Noise": 0.02, "Drive": 0.06, "Tone": 0.34, "Punch": 0.48, "Body": 0.66}} (auto-wired bessel_membrane!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.36, "pan": 0.26, "delay_send": 0.26, "fx_send": 0.14, "params": {"Tune": 0.56, "Ratio": 0.40, "Index": 0.20, "Decay": 0.12, "Noise": 0.02, "Tone": 0.30, "Punch": 0.09, "Drive": 0.0}} (playful wooden claves/woodblocks!)\n'
            f'    - Lane 4 (Group B Horror Chords/Keys): {{"machine": "{a_chrd}", "level": {a_clvl}, "pan": -0.32, "delay_send": 0.80, "fx_send": 0.90}} (MIDI 52-66, K-B>=10 dB!)\n'
            f'    - Lane 5 (Group C Diffused Horror Lead): {{"machine": "{a_lead}", {a_lead_role}"level": {a_llvl}, "pan": 0.34, "delay_send": 0.88, "fx_send": 0.94{a_lead_params}}} (sparse MIDI 54-68!)\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane at base_hz={a_hz} + inline wet diffusion on lanes 4 & 5!).\n'
            '  Step C: Call song_section(index=0..13, ...) — write 12-14 distinct 4-bar sections (include 2-3 kick+bass drop breakdown sections, odd-step polymetric conga/clave accents, NO double-time kicks, MIDI 52-68, varied gates 0.14-0.84!).\n'
            '  Step D: Call song_play(expect="...", chain=[...]) with 32-36 chain entries -> STRICTLY >= 210.0s (4:05-4:40)!\n\n'
            f'YOUR ASSIGNED NEXT TRACK (DO NOT REPEAT ALREADY-PROMOTED TRACKS!): {cue_form}.\n'
            f'YOUR ASSIGNED SEQUENCER PRESET: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 69 tracks ALREADY PROMOTED (DO NOT REUSE their BPM, key, or synth pairing!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


ELECTRO_HORROR_FORMS = [
    "Precinct 808 (127.5 BPM, taut robotic swing 0.512, E Phrygian [40,41,43,45,47,48,50] — TRACK 01: SPOTLIGHT watchtower_dream + ens + coda + sub + 158 Hz Bessel 808 Rims/Toms, >=3:30 target 4:05-4:40): authentic broken-beat Detroit electro funk (syncopated 808 kicks like [0,6,10, 16,22,26, 32,38,42, 48,54,58], min gap >=3, NO 4-on-the-floor!) + crisp 2/4 backbeat snaps (rows 4,12,20,28,36,44,52,60) + menacing Carpenter Assault on Precinct 13 / Escape from New York staccato sub bass (varied gates 0.12-0.62, 0% kick overlap), icy detuned ens horror string washes (Group B, warm LPF <=2.6k, level<=0.44, K-B>=10dB, MIDI 52-66) answering sparse cavernous coda sci-fi horror arps (Group C, MIDI 54-68 -> chorus+delay+cathedral!); stripped 808 tom/clave mechanical breakdown before snapping back into the broken beat (34-38 chain entries across 12-14 sections!)",
    "Submerged Morgue (131.0 BPM, taut robotic swing 0.506, A Minor [33,35,36,38,40,41,43] — TRACK 02: SPOTLIGHT double_helix + esq1 + fs77 + pvx2 + 132 Hz Bessel Hydro-Electro Toms, >=3:30 target 4:05-4:40): Drexciya-meets-The-Thing hydro-electro — snappy broken 808 kicks ([0,3,10, 16,19,26, 32,38,42, 48,51,58], min gap >=3, NO 4-on-the-floor!) + crisp 2/4 electro snaps + rubbery octave-jumping staccato pvx2 A-minor bass (gates 0.12-0.62, 0% kick overlap), cold brooding esq1 horror harmonic pads (Group B, level<=0.50, MIDI 52-66) answering ghostly fs77 dark vocoder formant whispers (/u/ /o/ /a/, P3<=0.52, P6<=0.48, Group C, MIDI 54-66) tucked in cathedral reverb; eerie vocoder & tom solo breakdown (35-38 chain entries across 12-14 sections!)",
    "Tenebre Circuit (129.0 BPM, taut robotic swing 0.518, D Harmonic Minor [38,40,41,43,45,46,49] — TRACK 03: SPOTLIGHT namagiri_dream + otis + west + sub + 195 Hz Bessel 808 Rims/Claps, >=3:30 target 4:05-4:40): Goblin x Aux 88 midnight machine funk — broken syncopated 808 kicks ([0,6,11,14, 16,22,26, 32,38,43,46, 48,54,58], min gap >=3, NO 4-on-the-floor!) + tight 2/4 backbeat snaps & dry fmperc electro cowbell/clave ticks + venomous staccato sub bass (gates 0.14-0.60, 0% kick overlap), haunting dusty vintage otis horror stabs (Group B, level<=0.48, MIDI 52-66) answering dub-echoed west LPG sci-fi arps (Group C, MIDI 54-68) in the stereo cavern (34-38 chain entries across 12-14 sections!)",
    "Cybotron Crypt (134.5 BPM, taut robotic swing 0.502, G Dorian-b5 [43,45,46,48,49,52,53] — TRACK 04: SPOTLIGHT seance_ghost + czpd + fm4 + bass + 118 Hz Bessel 808 Tom Fills, >=3:30 target 4:05-4:40): high-voltage icy electro-funk at 134.5 BPM — razor-tight broken 808 kicks ([0,6,10, 16,22,26, 32,35,42, 48,54,58], min gap >=3, NO 4-on-the-floor!) + crisp 2/4 snaps + razor-tight staccato analog bass riffs (MIDI 36-48, gates 0.12-0.58, 0% kick overlap), cold czpd Dorian-b5 machine chords (Group B, level<=0.50, MIDI 52-66) answering eerie dub-echoed fm4 (role='mid', Group C, MIDI 54-68) laser-pings swimming in seance spectral-freeze ghosts (seed<1000); spectral horror breakdown (36-40 chain entries across 12-14 sections!)",
    "Dopplereffekt Catacomb Closer (128.0 BPM, taut robotic swing 0.515, C# Minor [37,39,40,42,44,45,47] — TRACK 05: SPOTLIGHT yarrow_kamea + k26 + prism + sub + 225 Hz Bessel Electro Percussion, >=3:30 target 4:05-4:40): cold hypnotic melancholic true-school electro closer — syncopated broken 808 kicks ([0,6,10,14, 16,22,26, 32,38,42,46, 48,54,58], min gap >=3, NO 4-on-the-floor!) + crisp 2/4 snaps + prowling staccato C# minor sub bass (MIDI 37-47, gates 0.14-0.62, 0% kick overlap), lush low-passed k26 Carpenter/Goblin string shadows (Group B, level<=0.46, MIDI 52-66) answering sparse diffused prism sonar chimes (Group C, MIDI 54-68); stripped mechanical breakdown & lingering dub coda (34-38 chain entries across 12-14 sections!)",
]


def electro_horror_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4157]
    nxt_preset = next_sequencer_preset(room, electro_horror=True)
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    track_idx = len(passed) % len(ELECTRO_HORROR_FORMS)
    cue_form = ELECTRO_HORROR_FORMS[track_idx]
    _EH_SPECS = [
        (127.5, 0.512, 0.92, "sub", 0.54, "ens", 0.44, "coda", 0.46, 158),
        (131.0, 0.506, 0.96, "pvx2", 0.50, "esq1", 0.50, "fs77", 0.46, 132),
        (129.0, 0.518, 0.92, "sub", 0.54, "otis", 0.48, "west", 0.46, 195),
        (134.5, 0.502, 0.88, "bass", 0.60, "czpd", 0.50, "fm4", 0.46, 118),
        (128.0, 0.515, 0.92, "sub", 0.54, "k26", 0.46, "prism", 0.46, 225),
    ]
    a_bpm, a_sw, a_klvl, a_bass, a_blvl, a_chrd, a_clvl, a_lead, a_llvl, a_hz = _EH_SPECS[track_idx]
    a_lead_role = '"role": "mid", ' if a_lead == "fm4" else ""
    a_lead_params = ', "params": {"3": 0.44, "6": 0.40}' if a_lead == "fs77" else ""
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 70 = "TRUE SCHOOL ELECTRO × HORROR INFLUENCE" (Track {len(passed) + 1} of 5 — STRICT >= 3:30 Minimum, Target 4:05-4:40!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'THE PRODUCER\'S DIRECT BRIEF (PC 122 — READ EVERY LINE CAREFULLY!):\n'
            '  "OK, let\'s do true school electro with a horror influence now. You have plenty of examples."\n'
            '  INFLUENCES: Drexciya, Cybotron, Model 500, Dopplereffekt, Aux 88, Ectomorph, Anthony Rother, Egyptian Lover, Planet Rock / Kraftwerk machine funk — haunted by John Carpenter (Escape from New York, Assault on Precinct 13, The Thing, Prince of Darkness), Goblin (Tenebre/Suspiria), Fabio Frizzi, and Lalo Schifrin (THX-1138).\n'
            '  BRAND-NEW HARMONIC WORLD: ZERO Session 69 key/motif reuse & ZERO Dies Irae clichés! Write 5 fresh dark tracks in E Phrygian, A Minor, D Harmonic Minor, G Dorian-b5, and C# Minor!\n\n'
            'POLICY 113 + PC 116 GROUP B + ZERO-ALIASED DRUMS ARE ENFORCED AUTOMATICALLY ON EVERY TAKE:\n'
            '  - ZERO loud/dry leads AND ZERO forward dry organ/chord takeover! Lane 4 (Group B Chords/Strings) gets warm <=2.6 kHz LPF + chorus/delay; Lane 5 (Group C Diffused Lead/Arp/Vocoder) gets inline chorus -> delay -> cathedral (replace mode, 0 dB dry makeup, 3.2 kHz LPF) + real parallel Delay/Echo/BEND/Wooden-Room returns!\n'
            '  - MANDATORY --stems GATE enforces: |kick-bass| <= 5.0 dB, K-B >= 10.0 dB, K-C >= 14.0 dB (target 18-30 dB), B-C >= 4.5 dB, Wet-C >= +8.0 dB (target +15..+28 dB), fx_return >= -45.0 dBFS!\n'
            '  - BANNED: studio_hats, perc, horror_drums, thing_drums! Use ONLY punchy 808-style anadrum kick (lane 0), staccato octave-2 electro bass (lane 1), bessel_membrane 808 electro toms/rimshots/claps (lane 2, 105-265 Hz, snare_wire=0.0, ZERO perc comp), and cleanly low-passed fmperc 2/4 backbeat snaps & electro cowbell/clave/zap ticks (lane 3, Noise<=0.02, Drive=0.0)!\n\n'
            '4 NON-NEGOTIABLE MUSICAL RULES FOR SESSION 70:\n'
            '  1. STRICT >= 3:30 MINIMUM DURATION (>= 210.0s — TARGET 4:05 TO 4:40!):\n'
            '     - At 127.5-134.5 BPM, one 64-row (4-bar) section is ~7.1-7.5 s, so pass 34 to 39 section indices in song_play(chain=[...])!\n'
            '     - Write 12-14 distinct 4-bar sections (0..11 or 0..13) with real per-bar rhythmic/pitch variation, and include 3-5 stripped electro breakdowns (using "drop": ["0","1"]) featuring solo 808 tom/clave machine-funk, vocoder whispers, and creeping Carpenter tension swells (keeps LRA cleanly >= 4.2 LU)!\n'
            '  2. AUTHENTIC BROKEN-BEAT 808 ELECTRO POCKET (NO 4-ON-THE-FLOOR! 127.0-135.0 BPM, TAUT SWING 0.500-0.524):\n'
            '     - STRICTLY NO 4-on-the-floor house kicks! Write syncopated Detroit/Miami broken-beat electro kicks like [0, 6, 10, 16, 22, 26, 32, 38, 42, 48, 54, 58], [0, 3, 10, 16, 19, 26, ...], or [0, 6, 11, 14, ...] (min kick step gap >= 3, ZERO double-time gallops!).\n'
            '     - Anchor the groove with crisp, authoritative 2 & 4 backbeat snaps on rows [4, 12, 20, 28, 36, 44, 52, 60] plus offset ghost rims and pitched 808 tom fills!\n'
            '  3. STACCATO, SYNCOPATED ELECTRO FUNK BASS (GROUP A, OCTAVE 2 MIDI 32-48, 0% KICK OVERLAP):\n'
            '     - Lock tightly into the gaps between the broken 808 kicks and 2/4 snaps with varied staccato gate_fraction (0.12-0.62) and octave jumps / chromatic walks!\n'
            '  4. WARM UNCANNY REGISTER (MIDI 52-68) & SPARSE BREATHING SCI-FI HORROR PHRASES:\n'
            '     - NEVER write shrill octave-5 MIDI 73+ lead runs! Keep Group B (lane 4) & Group C (lane 5) in warm club register MIDI 52-68 with sparse breathing phrases so cathedral/delay tails bloom!\n\n'
            f'4-STEP MODULAR WORKFLOW FOR YOUR ASSIGNED TRACK ({a_bpm} BPM, swing {a_sw}, {a_bass} / {a_chrd} / {a_lead}, {nxt_preset}):\n'
            f'  Step A: Call song_setup(bpm={a_bpm}, swing={a_sw}, master=true, reset_sections=true, lanes=[...]):\n'
            f'    - Lane 0: {{"machine": "anadrum", "role": "kick", "level": {a_klvl}, "pan": 0.0, "params": {{"Tune": 0.18, "Sweep": 0.58, "Decay": 0.34, "Noise": 0.02, "Drive": 0.14, "Tone": 0.30, "Punch": 0.72, "Body": 0.80}}}}\n'
            f'    - Lane 1: {{"machine": "{a_bass}", "role": "bass", "level": {a_blvl}, "pan": 0.0}} (staccato octave-2 electro bass MIDI 32-48, gates 0.12-0.62, 0% kick overlap!)\n'
            '    - Lane 2: {"machine": "anadrum", "role": "toms", "level": 0.42, "pan": -0.24, "delay_send": 0.28, "fx_send": 0.18, "params": {"Tune": 0.46, "Sweep": 0.36, "Decay": 0.34, "Noise": 0.02, "Drive": 0.06, "Tone": 0.32, "Punch": 0.54, "Body": 0.64}} (auto-wired bessel_membrane 808 toms/rims!)\n'
            '    - Lane 3: {"machine": "fmperc", "role": "snare", "level": 0.38, "pan": 0.24, "delay_send": 0.26, "fx_send": 0.14, "params": {"Tune": 0.54, "Ratio": 0.38, "Index": 0.22, "Decay": 0.14, "Noise": 0.02, "Tone": 0.30, "Punch": 0.12, "Drive": 0.0}} (crisp 2/4 electro snaps & cowbell/clave ticks!)\n'
            f'    - Lane 4 (Group B Horror Strings/Chords): {{"machine": "{a_chrd}", "level": {a_clvl}, "pan": -0.32, "delay_send": 0.80, "fx_send": 0.90}} (MIDI 52-66, K-B>=10 dB!)\n'
            f'    - Lane 5 (Group C Diffused Sci-Fi Horror Lead): {{"machine": "{a_lead}", {a_lead_role}"level": {a_llvl}, "pan": 0.34, "delay_send": 0.88, "fx_send": 0.94{a_lead_params}}} (sparse MIDI 54-68!)\n'
            f'  Step B: Call {nxt_call} (auto-wires conga_lane=2 bessel_membrane at base_hz={a_hz} + inline wet diffusion on lanes 4 & 5!).\n'
            '  Step C: Call song_section(index=0..13, ...) — write 12-14 distinct 4-bar sections: put broken-beat syncopated 808 kicks (NO 4-on-the-floor!) + crisp 2/4 snaps on rows 4,12,20,28,36,44,52,60 + staccato bass (gates 0.12-0.62, 0% kick overlap) in AT LEAST 10 of your 14 sections (kick_in >= 68%!), and reserve ONLY 2-3 sections (e.g. 11,12,13) as kick+bass drop breakdowns!\n'
            '  Step D: Call song_play(expect="...", chain=[...]) with 34-39 chain entries -> STRICTLY >= 210.0s (4:05-4:40)! IMPORTANT: permute section order across the chain (NEVER repeat the same 4-section run twice in a row — e.g. [0,1,2,3,4,5,11,6,7,8,2,4,9,12,1,6,10,5,8,3,11,9,7,0,10,2,6,13,4,8,1,5,10,3,0]) so it clears the non-repeat check on try 1!\n\n'
            f'YOUR ASSIGNED NEXT TRACK (DO NOT REPEAT ALREADY-PROMOTED TRACKS!): {cue_form}.\n'
            f'YOUR ASSIGNED SEQUENCER PRESET: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 70 tracks ALREADY PROMOTED (DO NOT REUSE their BPM, key, or synth pairing!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


CARTE_BLANCHE_FORMS = [
    "Carte Blanche Slot 1 (Inkling's Choice — completely open genre, mood, BPM 68-155, key, synths, and title; target 3:45-4:30, >= 210s): Follow your own curiosity from scratch!",
    "Carte Blanche Slot 2 (Inkling's Choice — a completely DIFFERENT genre/mood, tempo, key, synth palette & sequencer from Slot 1; target 3:45-4:30, >= 210s): Surprise the producer with a new sonic world!",
    "Carte Blanche Slot 3 (Inkling's Choice — a 3rd completely distinct world, tempo, key, synth palette & sequencer; target 3:45-4:30, >= 210s): Follow whatever musical itch pulls you next!",
    "Carte Blanche Slot 4 (Inkling's Choice — a 4th completely distinct world, tempo, key, synth palette & sequencer; target 3:45-4:30, >= 210s): Go somewhere unexpected!",
    "Carte Blanche Slot 5 (Inkling's Choice — closing 5th world, distinct tempo, key, synth palette & sequencer; target 3:45-4:30, >= 210s): End the 5-track collection with a signature piece of your own!",
]


def carte_blanche_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4213]
    passed_72c = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4231]
    nxt_preset = next_sequencer_preset(room, carte_blanche=True)
    _HAND_ROT = [
        ("tumba", 92, 'anadrum talking drum (role="toms", MIDI 42-52, P0/P1/P2/P3/P5 p-locks)', "92-116 BPM downtempo/dub-minimal; NO ens! Try k26 + coda/fs77 + bass"),
        ("djembe", 96, 'anadrum talking drum (role="toms", MIDI 42-52, P0/P1/P2/P3/P5 p-locks) — NOT west!', "94-118 BPM hypnotic revolving djembe polyrhythm; NO ens! Try otis/czpd + coda/otis2 + bass/pvx2"),
        ("quinto", 124, 'west ceramic udu (role="bongo", MIDI 39-47, P0/P7 p-locks) OR air cabasa (role="shaker", Cutoff=0.26, p-locks)', "118-136 BPM bright woody quinto; NO ens! Try esq1/vast + coda/prism + sub"),
    ]
    h_style, h_hz, h_sec, h_vibe = _HAND_ROT[len(passed_72c) % len(_HAND_ROT)]
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    track_idx = len(passed) % len(CARTE_BLANCHE_FORMS)
    cue_form = CARTE_BLANCHE_FORMS[track_idx]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    return (f'Study {st["n"]}: SESSION 72 = "INKLING\'S CHOICE v2 — LIVING HAND PERCUSSION EDITION!" (Fresh Contrasting Track {len(passed_72c) + 1} of 3 — ~4-Minute Region, STRICT >= 210.0s / 3:30, Target 3:45-4:30!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'THE PRODUCER\'S DIRECT FEEDBACK & HAND PERCUSSION CRAFT (PC 128/129 — READ CAREFULLY!):\n'
            '  - GOAL: DEEP REPLAYABILITY & REAL CONTRAST! Tracks 1-2 already covered 132/140 BPM + 112/110 Hz conga + ens chords. For THIS track, explore a COMPLETELY DIFFERENT hand-drum tuning, secondary percussion, tempo, and synth palette!\n'
            '  - REAL HUMAN HAND PERCUSSION (call manual("hand_percussion") for full recipes!):\n'
            '    * LANE 2 (Main Hand Drum — auto-wired beater_impulse Drum Out -> bessel_membrane Center with 3x lane_vel dynamic articulation!):\n'
            f'      AUTO-TUNED FOR THIS TRACK: hand_style="{h_style}", base_hz={h_hz} paired with L3 = {h_sec}!\n'
            f'      SUGGESTED CONTRASTING PALETTE (feel free to riff!): {h_vibe}!\n'
            '      Use the 4 PHYSICAL HAND STROKES (velocity span >= 65, MIDI 44-56!):\n'
            '        - Heel-Tip Ghosts: vel 26-44, gate 0.12-0.16, MIDI 45-48 (quiet palm touches on weak 16ths!)\n'
            '        - Bass / Doum:     vel 74-94, gate 0.36-0.46, MIDI 44-47 (warm center-skin anchor)\n'
            '        - Open Tones:      vel 80-96, gate 0.28-0.38, MIDI 49-52 (singing mid-skin tones)\n'
            '        - Crisp Slaps:     vel 108-124, gate 0.16-0.22, MIDI 53-56 (SPARINGLY: 1-3 per bar, NEVER every beat!)\n'
            '    * LANE 3 (Secondary Organic Hand Percussion — ZERO static fmperc! Pick ONE + use real per-step "lock"s!):\n'
            '        1) Buchla "west" LPG Hand Bongos / Ceramic Udu: {"machine": "west", "role": "bongo", "level": 0.42, "pan": 0.22, "delay_send": 0.16, "fx_send": 0.26, "params": {"0": 0.22, "1": 0.16, "2": 0.48, "3": 0.06, "4": 0.34, "5": 0.0, "6": 0.18, "7": 0.55}} (MIDI 39-53 + per-step "lock" on "0" VactrolDecay 0.10..0.38 & "7" Strike 0.38..0.65!)\n'
            '        2) Warm "anadrum" Talking Drum / Hand-Tom: {"machine": "anadrum", "role": "toms", "level": 0.42, "pan": 0.24, "delay_send": 0.16, "fx_send": 0.26, "params": {"0": 0.46, "1": 0.36, "2": 0.24, "3": 0.18, "4": 0.14, "5": 0.34, "6": 0.40, "7": 0.66}} (MIDI 42-52 + per-step "lock" on "0"/"1"/"2"/"3"/"5"!)\n'
            '        3) Brushed "air" Cabasa / Shekere Shaker: {"machine": "air", "role": "shaker", "level": 0.38, "pan": -0.24, "fx_send": 0.18, "params": {"0": 0.08, "1": 0.42, "2": 0.26, "3": 0.22}} (STRICTLY P2 Cutoff < 0.34 + per-step "lock" on "0"/"2" + alternate vel 32-42 pull vs 72-86 push!)\n'
            '    * PHRASE GRAMMAR: Leave open space! Use Afro-Cuban Tumbao (heel 0, tip 2, SLAP 4, heel 8, tip 10, OPEN 14, OPEN 15), tresillo / revolving 5-stroke polyrhythms (gaps [3,3,2,3,2,3]), and 4-bar call-and-response (Bars 1 & 3 state groove, Bar 2 answers with bongo/talking-drum/udu, Bar 4 turns around). Let percussion genuinely drop out in 2-4 breakdowns!\n\n'
            'PURE CREATIVE FREEDOM (68-155 BPM, swing 0.500-0.620, ANY genre/key/mood/synths!):\n'
            '  - Explore Leviathan 328f6f1 built-in DSP: NEW "shield_geomancy" (bb_shield+bb_dream), NEW "parametron_vote" (1954 Goto 8-core Parametron Ring+namagiri), plus "double_helix", "kinetic_dream", "seance_ghost" (seed<1000), "yarrow_kamea", "watchtower_dream", "lattice_bindubba", "sigil_dream", "namagiri_dream".\n'
            '  - All built-in synths open (anadrum, sub, bass, pvx2, acid, fm4, ens, esq1, otis, otis2, k26, czpd, chrd, vast, west, prism, coda, fs77, gendyn, digiwave, sid, ion, droid_*; BANNED = studio_hats, perc, horror_drums, thing_drums).\n'
            '  - HONEST TITLE & CREATIVE NOTE: In song_play(expect="..."), write your track title + 1-sentence note on what drew you to this piece.\n'
            '  - ~4-MINUTE DURATION (STRICT >= 210.0s, TARGET 3:45-4:30): 64-row section = 960/BPM s; write 11-14 distinct 4-bar sections and permute chain order so no 4-section block repeats back-to-back!\n\n'
            'PERMANENT AUDIO-ENGINEERING & COMFORT GUARDRAILS (AUTOMATICALLY ENFORCED):\n'
            '  - Policy 113 + Group B Warmth & Wet Diffusion: Group B chords/pads (lane 4, level<=0.50) warm LPF<=2.6 kHz; Group C leads/motifs (lane 5, level<=0.46) sit inside inline chorus->delay->cathedral (replace mode, 0 dB dry makeup) + real parallel sends (delay_send>=0.80, fx_send>=0.88). Keep melodic notes mostly MIDI 50-68.\n'
            '  - Mandatory --stems gate: |kick-bass| <= 5.0 dB, K-B >= 10.0 dB, K-C >= 14.0 dB, B-C >= 4.5 dB, Wet-C >= +8.0 dB, fx_return >= -45.0 dBFS, kb_overlap = 0%.\n\n'
            'CLEAN 4-STEP WORKFLOW:\n'
            '  Step A: Call song_setup(bpm=<68..155>, swing=<0.500..0.620>, master=true, reset_sections=true, lanes=[6 lanes: 0=anadrum kick, 1=your bass, 2=anadrum role="toms" (bessel hand drum), 3=west role="bongo" OR anadrum role="toms" OR air role="shaker", 4=Group B chords/pad, 5=Group C lead/motif]).\n'
            f'  Step B: Call song_patch(...) with your chosen sequencer + hand_style/base_hz! Suggested: {nxt_call} (you can add "hand_style": "{h_style}", "base_hz": {h_hz} inside params!).\n'
            '  Step C: Call song_section(index=0..12, ...) with 4-stroke velocity dynamics (vel 26..124!) on lane 2 and per-step "lock"s on lane 3, 0% kick/bass overlap, and 2-4 spacious breakdowns!\n'
            '  Step D: Call song_play(expect="Your Title — What drew me to this piece: ...", chain=[...]) with permuted order hitting 3:45-4:30 (>= 210.0s)!\n\n'
            f'YOUR OPEN CREATIVE SLOT: {cue_form}\n'
            f'SUGGESTED UNTRIED SEQUENCER PRESET (or pick any preset you prefer!): "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession tracks ALREADY PROMOTED (DO NOT REUSE their BPM, key, mood, or synth pairing — go somewhere new!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


BOOKA_PERLON_FORMS = [
    "Booka × Perlon Slot 1 (125.0 BPM, swing 0.552, Conga 112 Hz + Buchla west LPG wooden bongos): Sleek Booka Shade 'In White Rooms / Movements' momentum meets cheeky Frankfurt swing — rolling staccato bass, warm czpd dub-stutter chords, vintage otis micro-replies!",
    "Booka × Perlon Slot 2 (122.0 BPM, swing 0.568, Djembe 96 Hz + Buchla west ceramic udu MIDI 39-47): Drunken Markus Nikolai 'Bushes / Superlongevity' pocket — syncopated sub funk bounce, vintage otis (29.76 kHz) dub stabs, bending west LPG plucks & cheeky kick beat-drops!",
    "Booka × Perlon Slot 3 (126.5 BPM, swing 0.554, Quinto 124 Hz + Brushed air cabasa Cutoff=0.26): Booka Shade 'Mandarine Girl / Night Falls' architectural club cut — elastic sub bassline, shimmering prism chords, off-kilter fs77 hook & high-drama breakdown!",
    "Booka × Perlon Slot 4 (123.0 BPM, swing 0.572, Tumba 92 Hz + Warm anadrum talking drum): Narcotic Syntax 'Calculated' elastic weirdness — rubbery bass funk ostinato, eccentric k26 dub-stutter stabs, vintage otis2 micro-replies & huge Perlon negative space!",
    "Booka × Perlon Slot 5 (124.0 BPM, swing 0.562, Frame Drum 86 Hz + Organic west woodblock/bongos): Closing Berlin/Frankfurt late-night synthesis — hypnotic ion/sub pocket, warm ens twilight chords, wet-diffused coda hook & clean DJ mix-out!",
]


def booka_perlon_text(room, st):
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= 4261]
    nxt_preset = next_sequencer_preset(room, booka_perlon=True)
    _BP_SLOTS = [
        (125.0, 0.552, "conga", 112, "bass", 1.12, None,
         "west", "bongo", '{"0": 0.22, "1": 0.16, "2": 0.48, "3": 0.06, "4": 0.34, "5": 0.0, "6": 0.18, "7": 0.55}',
         "czpd", 0.50, "otis", 0.46, "A minor / Dorian", "Booka Shade 'In White Rooms' sleek momentum × Frankfurt bounce"),
        (122.0, 0.568, "djembe", 96, "sub", 0.72, None,
         "west", "bongo", '{"0": 0.28, "1": 0.12, "2": 0.42, "3": 0.08, "4": 0.28, "5": 0.0, "6": 0.22, "7": 0.52}',
         "otis", 0.48, "west", 0.44, "F minor / Phrygian-Dorian", "Markus Nikolai 'Bushes / Superlongevity' drunken pocket (MIDI 39-47 ceramic udu!)"),
        (126.5, 0.554, "quinto", 124, "sub", 0.70, None,
         "air", "shaker", '{"0": 0.08, "1": 0.42, "2": 0.26, "3": 0.22}',
         "prism", 0.46, "fs77", 0.44, "D minor / Dorian", "Booka Shade 'Mandarine Girl / Night Falls' architectural breakdown & silky cabasa shuffle"),
        (123.0, 0.572, "tumba", 92, "bass", 1.12, None,
         "anadrum", "toms", '{"0": 0.46, "1": 0.36, "2": 0.24, "3": 0.18, "4": 0.14, "5": 0.34, "6": 0.40, "7": 0.66}',
         "k26", 0.50, "otis2", 0.46, "G minor / Dorian", "Narcotic Syntax 'Calculated' elastic weirdness & talking-drum replies"),
        (124.0, 0.562, "frame", 86, "sub", 0.72, None,
         "west", "bongo", '{"0": 0.18, "1": 0.18, "2": 0.52, "3": 0.05, "4": 0.36, "5": 0.0, "6": 0.16, "7": 0.58}',
         "ens", 0.46, "coda", 0.30, "E minor / Dorian", "Closing late-night Berlin/Frankfurt club synthesis with warm deep frame-drum pocket"),
    ]
    idx = len(passed) % len(_BP_SLOTS)
    s_bpm, s_sw, h_style, h_hz, s_bass, s_blvl, s_bp, l3_m, l3_r, l3_p, s_chrd, s_clvl, s_lead, s_llvl, s_key, s_vibe = _BP_SLOTS[idx]
    nxt_call = preset_hint_call(nxt_preset, t_ln=4, d_ln=5, s_ln=2)
    cue_form = BOOKA_PERLON_FORMS[idx]
    done = "\n".join(f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
                     + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
                     + f': "{pc["expect"]}"' for pc in passed[-8:])
    l3_note = (
        'air cabasa (STRICTLY P2 Cutoff=0.26 < 0.34; alternate vel 32-42 pull vs 72-86 push + >=4 per-step "lock"s on "0"/"2"!)'
        if l3_m == "air" else
        'anadrum talking drum (MIDI 42-52 + >=4 per-step "lock"s on "0"/"1"/"2"/"3"/"5"!)'
        if l3_m == "anadrum" else
        'Buchla west LPG hollow ceramic udu/bongos (MIDI 39-47 udu or 44-53 bongos + >=4 per-step "lock"s on "0" VactrolDecay & "7" Strike!)'
    )
    coda_tip = ' (NOTE: for coda on lane 5, set level=0.30, delay_send=0.88, fx_send=0.95 so B-C >= 4.5 dB!)' if s_lead == "coda" else ""
    return (f'Study {st["n"]}: SESSION 73 = "BOOKA SHADE × NARCOTIC SYNTAX / MARKUS NIKOLAI / EARLY PERLON — LIVING HAND PERCUSSION EDITION" (Track {len(passed) + 1} of 5 — STRICT >= 210.0s / 3:30, Target 3:45-4:45!) You have about {COMPOSE_MIN:.0f} minutes.\n'
            'VIBE & CREATIVE DIRECTION (PC 131 — PURE LATE-NIGHT FRANKFURT/BERLIN CLUB MUSIC, ZERO HORROR TROPES!):\n'
            '  - Fuse Booka Shade ("In White Rooms", "Movements", "Mandarine Girl", "Night Falls") architectural momentum & spacious breakdowns with Markus Nikolai / Narcotic Syntax / early Perlon ("Superlongevity", "Bushes", "Calculated") drunken Frankfurt pocket, eccentric negative space, and elastic swagger!\n'
            '  - NO horror soundtrack tropes this round — make hypnotic, playful, cheeky, warm, deeply replayable club cuts!\n\n'
            'CORE GROOVE & LIVING HAND-PERCUSSION CRAFT (PERMANENT STANDARDS — FRONT-AND-CENTER IN THE POCKET!):\n'
            f'  1) TEMPO & ELASTIC SWING: bpm={s_bpm} (121.0-127.0), swing={s_sw} (MUST be in 0.548-0.576!), key={s_key}. Vibe: {s_vibe}.\n'
            '  2) KICK & RUBBERY STACCATO BASS (Group A, pan=0.0, 0% kick/bass overlap!):\n'
            '     - Lane 0: dry, punchy, dead-center 4/4 anadrum kick (level=0.90, pan=0.0, delay_send=0.0, fx_send=0.0, vel 116-126, ZERO double-time kicks — min step gap >= 4 steps!). Add cheeky Markus Nikolai 1-2 beat kick drops so hand percussion & dub throws pop out of negative space!\n'
            f'     - Lane 1: elastic breathing "{s_bass}" bass (level={s_blvl}, pan=0.0, use default params — play deep MIDI 33-44 at vel 78-96 with gates 0.35-0.80 so |kick-bass| <= 5.0 dB and kick owns peak ceiling on try 1!). Vary rhythm, gate (0.35-0.80), and filter p-locks across 4-bar phrases so it bounces like Perlon/Booka Shade!\n'
            '  3) LIVING HAND PERCUSSION RIGHT IN THE GROOVE POCKET (like Session 72 Lattice Binduba — call manual("hand_percussion")!):\n'
            f'     - Lane 2 (Main Hand Drum, level=0.58, pan=-0.18, delay_send=0.18, fx_send=0.22): anadrum role="toms", AUTO-WIRED beater_impulse Drum Out -> bessel_membrane Center with 3x lane_vel! Tuned to hand_style="{h_style}", base_hz={h_hz} Hz!\n'
            '       Use all 4 PHYSICAL HAND STROKES (velocity span >= 65, median MIDI <= 56):\n'
            '         * Heel-Tip Ghosts: vel 26-44, gate 0.12-0.16, MIDI 45-48\n'
            '         * Bass / Doum:     vel 74-94, gate 0.36-0.46, MIDI 44-47\n'
            '         * Open Tones:      vel 80-96, gate 0.28-0.38, MIDI 49-52\n'
            '         * Crisp Slaps:     vel 108-124, gate 0.16-0.22, MIDI 53-56 (sparingly, 1-3 per bar!)\n'
            f'     - Lane 3 (Secondary Organic Hand Percussion, level=0.44, pan=0.22, delay_send=0.16, fx_send=0.24): {l3_m} role="{l3_r}" params={l3_p} — {l3_note}\n'
            '       Write 4-bar Afro-Cuban tumbao / tresillo / call-and-response conversations between Lane 2 and Lane 3 (NEVER a static 1-bar stamp!).\n'
            '  4) PLAYFUL PERLON STABS × SLEEK BOOKA SHADE HOOKS & BREAKDOWNS (Groups B & C):\n'
            f'     - Lane 4 (Group B Warm Chords/Dub Stabs, level={s_clvl}, pan=-0.30, delay_send=0.76, fx_send=0.88): "{s_chrd}" — put warm dub-stutter chords/pads (gate 0.55-0.95, MIDI 50-64, offbeat rows!) in AT LEAST 8 OF YOUR 12 SECTIONS so mids & fx_return bloom cleanly!\n'
            f'     - Lane 5 (Group C Diffused Hook / Micro-Replies, level={s_llvl}, pan=0.32, delay_send=0.88, fx_send=0.95): "{s_lead}"{coda_tip} — put sparse off-kilter micro-replies / liquid melodic hooks (gate 0.40-0.80, MIDI 54-67) in AT LEAST 7 OF YOUR 12 SECTIONS (auto-wired inline chorus->delay->cathedral, B-C >= 4.5 dB, Wet-C >= +8 dB!).\n'
            '     - ARCHITECTURAL ARRANGEMENT (11-13 distinct 4-bar sections, ZERO EMPTY SECTIONS!, 3:45-4:45 >= 210s): Every section MUST have live music — in groove/peak sections weave Kick + Bass + Hand Percussion (L2/L3) + Chords/Hook (L4/L5) together; in your 2-3 spacious Booka Shade breakdowns drop ONLY the kick so hand percussion + echoing chords + wet hook hold the room in tension! Permute chain order (no back-to-back 4-section repeats).\n'
            '     - HONEST TITLE & NOTE: In song_play(expect="Your Title — 1-sentence creative note on the groove/vibe", chain=[...]).\n\n'
            'CLEAN 4-STEP WORKFLOW:\n'
            f'  Step A: Call song_setup(bpm={s_bpm}, swing={s_sw}, master=true, reset_sections=true, lanes=[0=anadrum kick, 1={s_bass} bass, 2=anadrum role="toms", 3={l3_m} role="{l3_r}", 4={s_chrd} chords, 5={s_lead} lead]).\n'
            f'  Step B: Call song_patch(...) with {nxt_call} (include "hand_style": "{h_style}", "base_hz": {h_hz} in params; if seance_ghost keep seed < 1000!).\n'
            '  Step C: Call song_section(index=0..12, ...) with 4-stroke velocity dynamics (vel 26..124) on lane 2, >=4 per-step "lock"s on lane 3, 0% kick/bass overlap, ZERO double-time kicks (gap >= 4), and 2-3 spacious breakdowns!\n'
            '  Step D: Call song_play(expect="Title — Creative note...", chain=[...]) with 28-36 permuted entries hitting 3:45-4:45 (>= 210.0s)!\n\n'
            f'YOUR ASSIGNED TRACK SLOT: {cue_form}\n'
            f'YOUR ASSIGNED SEQUENCER PRESET: "{nxt_preset}" ({nxt_call}).\n'
            + (f"\nSession 73 tracks ALREADY PROMOTED (DO NOT REUSE their BPM, key, or synth pairing!):\n{done}" if done else "")
            + (f'\nYour form notes so far: {have}' if have else ""))


def study_text(room, st):
    if isinstance(st.get("profile"), dict):
        prof = st["profile"]
        floor = int(prof.get("take_floor", 0))
        passed_n = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= floor)
        slots = prof.get("slots") or []
        slot_preset = slots[passed_n % len(slots)].get("seq_preset") if slots else None
        nxt_p = slot_preset or next_sequencer_preset(room, profile=prof)
        nxt_call = preset_hint_call(nxt_p, t_ln=4, d_ln=5, s_ln=2)
        return sp.render_profile_brief(prof, room, st, COMPOSE_MIN, nxt_p, nxt_call)
    if st.get("booka_perlon"):
        return booka_perlon_text(room, st)
    if st.get("carte_blanche"):
        return carte_blanche_text(room, st)
    if st.get("electro_horror"):
        return electro_horror_text(room, st)
    if st.get("horror_luciano"):
        return horror_luciano_text(room, st)
    if st.get("white_rooms"):
        return white_rooms_text(room, st)
    if st.get("rominimal"):
        return rominimal_text(room, st)
    if st.get("perlon_horror"):
        return perlon_horror_text(room, st)
    if st.get("bassqueen"):
        return bassqueen_text(room, st)
    if st.get("overlook"):
        return overlook_text(room, st)
    if st.get("soundtrack"):
        return soundtrack_text(room, st)
    if st.get("compose"):
        return compose_text(room, st)
    if st.get("play"):
        return play_text(room, st)
    slug = st["machine"]
    m = etude.machines()[slug]
    tech = TECHNIQUES[st["technique"]]
    have = room.page(only=slug)
    return (f'Study {st["n"]}: the machine "{slug}" ({m.get("name", slug)}). You have about {STUDY_MIN:.0f} minutes on it.\n'
            f"Its parameters: {', '.join(str(p['idx']) + ' ' + p['label'] for p in m['params'])}.\n"
            "1. Alone first: one lane and nothing else, for example "
            f'{{"bpm": 120, "rows": 16, "loops": 1, "lanes": [{{"machine": "{slug}", "level": 0.9, '
            '"notes": [[0, 48, 100, 0.5], [8, 60, 100, 0.5]]}]}. Play it low, middle and high. Then take its parameters '
            "one at a time, low against high, and listen to what changes.\n"
            f"2. The technique for this study is {tech[0]}: {tech[1]}.\n"
            "3. Only then set it against one or two other voices and place it in the stereo field.\n"
            f'4. Before the study ends, write your lesson with learn("{slug}", ...).'
            + ('\nThis machine plays samples: put "pack": true in the etude to load the 16-sample pack; see manual("pack").'
               " WaveBank picks the sample, and its default (0.5) is bank 8, a bass loop that is almost all sub, so the "
               "filter has little to work on there. Study it on bank 7 (a drum loop) or bank 10 (a full mix): "
               '{"bank": 7} in a note, or WaveBank 0.47. ChipClk acts only below its default (0.42), most at 0, and '
               "is easiest to hear on bright material such as bank 7. A note lasts at most one row, so Mode/Bit's loop "
               "modes only show when the window is shorter than the note: try LpWindow near 0.02 with gate 1.0 at a "
               "slow tempo."
               if slug == "smpl" else "")
            + (('\nThis is a new module, added on 13 December, and nobody has played it in this room. It is a sperm '
                if not room.played().get("coda") else "\nThis is the new module from 13 December. It is a sperm ")
               + "whale's click and vowel, slowed down: read manual(\"coda\") first. Each note strikes it once; Rhythm "
               "decides whether that strike is one click or a whole coda of five or nine clicks, so leave room between "
               "notes (a coda lasts CodaDur seconds). The note's pitch moves the formants, so low, middle and high "
               "matter here too."
               if slug == "coda" else "")
            + (CODA_V2_NOTE if slug == "coda" and have else "")
            + (f"\nThe instrument was updated on 13 December: {UPDATED[slug]} used to do nothing and now work. "
               "Anything you wrote about them before then may be wrong. Test each knob again, low against high, and "
               "rewrite your lesson from what you hear."
               if slug in UPDATED and (room.lessons().get(slug) or {}).get("t", 0) < UPDATED_AT else "")
            + (f"\nYour lesson on it so far: {have}" if have else ""))


def solo_takes(room, st):
    """The ok, measured takes of the study machine alone during this study, oldest first."""
    slug, rows, start = st["machine"], [], None
    for line in open(room.dir / "log.jsonl"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("kind") == "study" and r.get("machine") == slug and r.get("n") == st["n"]:
            start, rows = r["t"], []
        elif start is not None and r.get("kind") == "play" and r.get("ok") and r.get("profile"):
            e = r.get("etude") if isinstance(r.get("etude"), dict) else {}
            if len(e.get("lanes", [])) == 1 and e["lanes"][0].get("machine") == slug:
                rows.append(r)
    seen, out = set(), []
    for r in rows:                                               # replays left out
        key = json.dumps(r["etude"], sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def take_settings(lane, e, labels):
    """One solo take's settings, by name, in a fixed order; knobs left out are at their defaults."""
    notes = [dict(zip(("row", "midi", "vel", "gate"), n)) if isinstance(n, list) else n for n in lane.get("notes", [])]
    notes = [n for n in notes if isinstance(n, dict)]
    params = lane.get("params") or {}
    if isinstance(params, list):                                   # all 8 as a list: keep the ones off their defaults
        ds = [q["default"] for q in etude.machines().get(lane.get("machine"), {}).get("params", [])]
        params = {str(i): v for i, v in enumerate(params) if i < len(ds) and abs(float(v) - ds[i]) > 0.01}
    out = {labels.get(str(k), str(k)): v for k, v in params.items()}
    pitches = sorted({int(n["midi"]) for n in notes if isinstance(n.get("midi"), (int, float))})
    if pitches:
        out["notes"] = f"{len(notes)} at " + (f"{pitches[0]}-{pitches[-1]}" if len(pitches) > 1 else f"{pitches[0]}")
    for k in ("level", "pan", "delay_send", "fx_send", "excite"):
        if lane.get(k) is not None:
            out[k] = lane[k]
    banks = sorted({n["bank"] for n in notes if "bank" in n})
    if banks:
        out["bank"] = "/".join(map(str, banks))
    locks = sorted({f"{labels.get(str(k), k)} {v}" for n in notes if isinstance(n.get("lock"), dict) for k, v in n["lock"].items()})
    if locks:
        out["locks"] = ", ".join(locks)
    out["gate"] = f"{max(float(n.get('gate', 0.5)) for n in notes):g}" if notes else "none"
    for k, pick in (("retrig", max), ("prob", min), ("len", max)):
        vals = [n[k] for n in notes if isinstance(n.get(k), (int, float))]
        if vals:
            out[k] = pick(vals)
    if e.get("bpm", 120) != 120:
        out["bpm"] = e["bpm"]
    for k in ("rate", "swing"):
        if e.get(k) is not None:
            out[k] = e[k]
    if e.get("automation"):
        out["automation"] = "on"
    return out


def evidence(room, st, limit=40):
    """The player's own takes of the study machine alone during this study, as measured: shown just before the lesson
    is written, so it is written from what was heard rather than from what is left of the conversation. Each line says
    what changed from the take before it, so knobs moved together are not credited to the last one moved."""
    slug = st["machine"]
    labels = {str(q["idx"]): q["label"] for q in etude.machines()[slug]["params"]}
    knobs = set(labels.values())
    out, prev, stacked = [], None, False
    for r in solo_takes(room, st):
        e = r["etude"]
        now = take_settings(e["lanes"][0], e, labels)
        if prev is None:
            diff = ""
        else:
            ch = []
            for k in list(prev[1]) + [k for k in now if k not in prev[1]]:
                if k not in now:
                    ch.append(f"{k} back to default" if k in knobs else f"no {k}")
                elif k not in prev[1]:
                    ch.append(f"+{k} {now[k]}")
                elif now[k] != prev[1][k]:
                    ch.append(f"{k} {prev[1][k]} -> {now[k]}")
            diff = f" [vs take {prev[0]}: {'; '.join(ch) if ch else 'other changes (rhythm or velocity)'}]"
        off = [k for k in now if k in knobs]
        stacked |= len(off) > 1
        q = r["profile"]
        out.append(f"- take {r['take']}{diff}: {', '.join(f'{k} {v}' for k, v in now.items())} -> "
                   f"RMS {q['rms_dbfs']:.1f} dBFS, centroid {q['centroid_hz']:.0f} Hz, crest {q['crest_db']:.1f} dB, "
                   f"sub {q['sub']:.0%}, highs {q['high'] + q['air']:.0%}")
        prev = (r["take"], now)
    if not out:
        return ""
    more = f" (the last {limit} of {len(out)})" if len(out) > limit else ""
    warn = ("Some takes moved more than one knob off its default at once. A result from such a take belongs to all of "
            "those knobs together, not to the last one changed: to learn what one knob does, compare two takes that "
            "differ only in that knob.\n" if stacked else "")
    return (f'Your takes of "{slug}" alone in this study{more}, as measured (replays left out). Knobs not listed are at '
            f"their defaults; the brackets say what changed from the take before.\n"
            + "\n".join(out[-limit:]) + "\n" + warn)


def untried(room, st):
    """The study machine's knobs not yet moved in any solo take of this study."""
    labels = {str(q["idx"]): q["label"] for q in etude.machines()[st["machine"]]["params"]}
    moved = set()
    for r in solo_takes(room, st):
        e = r["etude"]
        moved |= set(take_settings(e["lanes"][0], e, labels))
        for n in e["lanes"][0].get("notes", []):
            if isinstance(n, dict) and isinstance(n.get("lock"), dict):
                moved |= {labels.get(str(k), str(k)) for k in n["lock"]}
    if "bank" in moved:
        moved.add("WaveBank")                                    # a note's bank sets the same control
    return [v for v in labels.values() if v not in moved]


def lesson_ask(room, st):
    """What the room says when a study ends: the evidence, then the lesson."""
    if st.get("compose"):
        return ('Write your lesson on "form" with learn: what made your pieces hold together over minutes, what made '
                "them drag, and which forms, tempos and machines worked, in a player's words.")
    slug = st["machine"]
    if st.get("play"):
        return (f'Write your lesson on "{play_topic(st)}" with learn: what you found by playing "{slug}", which '
                "exchanges sounded like a conversation and which like a pattern, and the settings that made the "
                f'difference. Leave your lesson on "{slug}" (the knobs) as it is.')
    ev = evidence(room, st)
    if ev:
        return (f"{ev}Check your lesson on \"{slug}\" against these takes. If it leaves out something they show, or "
                "says something they contradict, rewrite it with learn.")
    return f'If your lesson on "{slug}" does not yet say what you found in this study, write it with learn.'


def do_song_setup(room, args):
    """Create or update the stateful song draft rig and validate lane/stereo/effects setup immediately."""
    bpm = args.get("bpm", 132)
    lanes = args.get("lanes")
    if not isinstance(lanes, list) or not lanes:
        return 'song_setup needs "lanes": a list of 5-8 lane objects.'
    draft = dict(room.s.get("draft") or {})
    reset = bool(args.get("reset_sections")) or len(draft.get("lanes") or []) != len(lanes)
    is_st = bool((room.s.get("study") or {}).get("soundtrack"))
    is_ov = bool((room.s.get("study") or {}).get("overlook"))
    is_bq = bool((room.s.get("study") or {}).get("bassqueen"))
    is_ph = bool((room.s.get("study") or {}).get("perlon_horror"))
    is_rm = bool((room.s.get("study") or {}).get("rominimal"))
    is_wr = bool((room.s.get("study") or {}).get("white_rooms"))
    is_hl = bool((room.s.get("study") or {}).get("horror_luciano"))
    st_prof = (room.s.get("study") or {}).get("profile")
    is_prof = isinstance(st_prof, dict)
    is_eh = bool((room.s.get("study") or {}).get("electro_horror"))
    is_cb = bool((room.s.get("study") or {}).get("carte_blanche"))
    is_bp = bool((room.s.get("study") or {}).get("booka_perlon"))
    prof_def_sw = round(0.5 * (float(st_prof["swing_range"][0]) + float(st_prof["swing_range"][1])), 3) if is_prof else None
    cfg = {
        "bpm": bpm,
        "swing": args.get("swing", draft.get("swing", prof_def_sw if is_prof else (0.562 if is_bp else (0.52 if is_cb else (0.512 if is_eh else (0.566 if is_hl else (0.536 if is_wr else (0.564 if is_rm else (0.566 if is_ph else 0.54))))))))),
        "master": args.get("master", True),
        "lanes": lanes,
    }
    for k in ("pack", "mix", "patch", "patch_preset", "extra"):
        if k in args and args[k] is not None:
            cfg[k] = args[k]
        elif not reset and k in draft:
            cfg[k] = draft[k]
    cfg["sections"] = {} if reset else dict(draft.get("sections") or {})
    # Validate lanes/machines/mastering/effects early
    errs = []
    ms = etude.machines()
    bpm_lo, bpm_hi = ((float(st_prof["bpm_range"][0]), float(st_prof["bpm_range"][1])) if is_prof else
                      ((121.0, 127.0) if is_bp else ((68.0, 155.0) if is_cb else ((127.0, 135.0) if is_eh else ((123.0, 127.0) if is_hl else ((124.0, 128.0) if is_wr else ((120.5, 126.0) if is_rm else ((120, 126) if is_ph else ((123, 127) if is_bq else ((96, 112) if is_ov else ((92, 110) if is_st else (112, 152))))))))))))
    if not isinstance(bpm, (int, float)) or not (bpm_lo <= float(bpm) <= bpm_hi):
        hint_bpm = (f" ({bpm_lo:g}-{bpm_hi:g} BPM for {st_prof.get('name', 'profile')}!)" if is_prof else
                    " (121.0-127.0 BPM for Session 73 Booka Shade × Early Perlon!)" if is_bp else
                    " (68-155 BPM wide open for Session 71 Carte Blanche!)" if is_cb else
                    " (127.5/128/129/131/134.5 BPM sweet spot for True School Electro × Horror!)" if is_eh else
                    " (123.5/124/124.5/125.5/126.5 BPM sweet spot for Horror × Luciano playful minimal-tech!)" if is_hl else
                    " (124/125/126/127.5 BPM sweet spot for White Rooms Booka Shade × Horror!)" if is_wr else
                    " (121/122/123/124/125 BPM sweet spot for Early Perlon × Rominimal!)" if is_rm else
                    " (120/122/123/124/125 BPM sweet spot for Perlon Horror — Markus Nikolai × Narcotic Syntax!)" if is_ph else
                    " (124/125/126 BPM sweet spot for Bassqueen 1138 early-Minus minimal!)" if is_bq else
                    " (100/104/108 BPM sweet spot for Overlook 1138!)" if is_ov else
                    " (use 96 BPM for Pack v2 thing_* loops or 104 BPM for Pack v1 horror_* loops!)" if is_st else "")
        errs.append(f"bpm={bpm!r} outside {bpm_lo}-{bpm_hi}{hint_bpm}")
    if is_prof:
        sw_lo, sw_hi = float(st_prof["swing_range"][0]), float(st_prof["swing_range"][1])
        if cfg.get("swing") is None or not (sw_lo <= float(cfg["swing"]) <= sw_hi):
            errs.append(f"swing={cfg.get('swing')!r} must be in {sw_lo:.3f}-{sw_hi:.3f} for {st_prof.get('name', 'profile')}!")
    elif is_bp and (cfg.get("swing") is None or not (0.548 <= float(cfg["swing"]) <= 0.576)):
        errs.append(f"swing={cfg.get('swing')!r} must be in 0.548-0.576 for Session 73 Booka Shade × Perlon!")
    roles, kick_i, bass_i, snare_i, hats_i, mid_is = etude._infer_roles(lanes)
    slugs = [ln.get("machine") if isinstance(ln, dict) else None for ln in lanes]
    lvl_sum = 0.0
    for i, ln in enumerate(lanes):
        if not isinstance(ln, dict) or ln.get("machine") not in ms:
            errs.append(f"lane {i}: unknown machine {ln.get('machine') if isinstance(ln, dict) else ln!r}")
            continue
        if "notes" in ln:
            ln = {k: v for k, v in ln.items() if k != "notes"}
            lanes[i] = ln
        lvl = float(ln.get("level", 0.7))
        if not (0.0 <= lvl <= 1.25):
            errs.append(f"lane {i} level {lvl} must be between 0.0 and 1.25")
        lvl_sum += lvl
        pan = float(ln.get("pan", 0.0))
        if abs(pan) > 0.41:
            errs.append(f"lane {i} pan {pan:+.2f} outside [-0.4, +0.4]")
        if roles[i] in ("kick", "bass") and abs(pan) > 0.05:
            errs.append(f"lane {i} ({roles[i]}) must be centered (pan 0.0)")
        if not is_st:
            m_slug = ln.get("machine")
            if m_slug in ("studio_hats", "horror_drums", "thing_drums"):
                errs.append(f'lane {i} ({m_slug}): retired hi-hat/RAVE drum loops — use organic hand drums ("anadrum" role="toms" + bessel_membrane, Buchla "west" role="bongo" LPG bongos/udu, "anadrum" talking drum, or brushed "air" role="shaker" cabasa)!')
            if m_slug == "fmperc":
                ps = ln.get("params") or {}
                def _fp(ix, nm, df):
                    if isinstance(ps, dict):
                        for k in (nm, nm.lower(), str(ix)):
                            if k in ps: return float(ps[k])
                    elif isinstance(ps, list) and len(ps) > ix:
                        return float(ps[ix])
                    return df
                if _fp(2, "Index", 0.35) > 0.25 or _fp(3, "Decay", 0.35) > 0.22 or _fp(5, "Tone", 0.50) > 0.38:
                    errs.append(f'lane {i} (fmperc): PC 128 retired static/bright fmperc defaults! Prefer "west" role="bongo" LPG bongos/udu, "anadrum" talking drum, or brushed "air" role="shaker" — or if using sparse fmperc clave, set Index<=0.22, Decay<=0.18, Tone<=0.35 (and MIDI<=54 + per-step p-locks)!')
            if m_slug == "air" and roles[i] in ("hats", "toms", "snare"):
                ps = ln.get("params") or {}
                cut_v = (ps.get("Cutoff", ps.get("cutoff", ps.get("2", 0.50))) if isinstance(ps, dict)
                         else (ps[2] if isinstance(ps, list) and len(ps) > 2 else 0.50))
                if float(cut_v) >= 0.34:
                    errs.append(f'lane {i} (air shaker): Cutoff={cut_v} >= 0.34 — set P2 Cutoff in 0.22..0.31 so brushed cabasa/shaker has 0.000% 6-7 kHz hiss!')
            if m_slug == "perc":
                if is_rm or is_wr or is_hl or is_eh or is_cb or is_bp or is_prof:
                    errs.append(f'lane {i} (perc): banned in this mode — use bessel_membrane congas/dub-toms ("anadrum" role="toms") and bone-dry wooden "fmperc"!')
                else:
                    ps = ln.get("params") or {}
                    mode_v = ps.get("Mode", ps.get("mode", ps.get("1", 0.10))) if isinstance(ps, dict) else (ps[1] if isinstance(ps, list) and len(ps) > 1 else 0.10)
                    snap_v = ps.get("Snappy", ps.get("snappy", ps.get("3", 0.55))) if isinstance(ps, dict) else (ps[3] if isinstance(ps, list) and len(ps) > 3 else 0.55)
                    if float(mode_v) >= 0.75:
                        errs.append(f'lane {i} (perc): Mode={mode_v} (>=0.75 metallic hi-hat/cymbal) is BANNED! Use Mode 0 (<0.25 tom/snare, Snappy<=0.30), Mode 1 (0.25..0.50 warm clap), or Mode 2 (0.50..0.75 woody rim/clave)!')
                    elif float(mode_v) < 0.25 and float(snap_v) > 0.35:
                        errs.append(f'lane {i} (perc Mode 0): Snappy={snap_v} (>0.35); set Snappy<=0.30 for warm woody tom/snare!')
    if len(lanes) < 5:
        errs.append(f"need >=5 lanes (got {len(lanes)})")
    if kick_i is None:
        errs.append('missing kick lane (use native "kick" or "anadrum" with role="kick" on lane 0)')
    if bass_i is None:
        errs.append('missing bass lane ("fm4", "bass", or "sub")')
    has_horror_drums = any(s in ("horror_drums", "thing_drums") for s in slugs)
    perc_lanes = [i for i, r in enumerate(roles) if r in ("snare", "toms", "hats") and i != kick_i]
    if is_st:
        if hats_i is None and not has_horror_drums:
            errs.append('missing percussion lane ("anadrum", "fmperc", or "thing_drums"/"horror_drums")')
        if snare_i is None and not any(r == "toms" for r in roles) and not has_horror_drums:
            errs.append('missing snare lane ("anadrum", "fmperc", "studio_snare", or "thing_drums")')
    else:
        if len(perc_lanes) < 2:
            errs.append(f'need >=2 organic non-kick hand-percussion lanes (e.g. "anadrum" role="toms" + bessel_membrane, Buchla "west" role="bongo" LPG bongos/udu, "anadrum" talking drum, or brushed "air" role="shaker"; got {len(perc_lanes)})!')
    if is_st and not any(s in etude.HORROR_KITS for s in slugs):
        errs.append('soundtrack mode requires >=1 Horror RAVE Pack lane ("thing_drones/pulses/stings/drums" or "horror_drones/pulses/stings/drums")!')
    if is_st and isinstance(bpm, (int, float)):
        v1_locked = sorted({s for s in slugs if s in etude.HORROR_V1_104_LOCKED})
        v2_locked = sorted({s for s in slugs if s in etude.HORROR_V2_96_LOCKED})
        if v1_locked and abs(float(bpm) - 104.0) > 0.1:
            errs.append(f"bpm={bpm:g} cannot be used with 104 BPM rhythmic loops {v1_locked} — set bpm=104!")
        if v2_locked and abs(float(bpm) - 96.0) > 0.1:
            errs.append(f"bpm={bpm:g} cannot be used with 96 BPM Pack v2 rhythmic loops {v2_locked} — set bpm=96!")
    if len(mid_is) < 2:
        errs.append(f"need >=2 contrasting mid/lead/pad voices (got {len(mid_is)})")
    if lvl_sum > 4.65:
        errs.append(f"sum of lane levels is {lvl_sum:.2f} (>4.65)")
    if not cfg.get("master"):
        errs.append('set "master": true')
    try:
        fx = effects_used(cfg)
    except Exception as e:
        fx = []
        errs.append(f"invalid mix/effects: {e}")
    if len(fx) < 1:
        errs.append("need at least 1 effect send on lanes (e.g. delay_send), then add a 2nd kind or call song_patch(...)!")
    if errs:
        return "song_setup rejected:\n" + "\n".join(f"  - {e}" for e in errs)
    room.s["draft"] = cfg
    room.save()
    role_list = ", ".join(f"{i}:{ln['machine']}[{roles[i]}]" for i, ln in enumerate(lanes))
    sec_s = f" (kept {len(cfg['sections'])} existing sections)" if cfg["sections"] else ""
    synth_mids = [i for i in mid_is if slugs[i] not in etude.HORROR_KITS]
    p_mids = synth_mids if len(synth_mids) >= 2 else mid_is
    nxt_preset = next_sequencer_preset(room, overlook=is_ov, bassqueen=is_bq, perlon_horror=is_ph, rominimal=is_rm, white_rooms=is_wr, horror_luciano=is_hl, electro_horror=is_eh, carte_blanche=is_cb, booka_perlon=is_bp, profile=st_prof if is_prof else None)
    nxt_call = preset_hint_call(nxt_preset, t_ln=p_mids[0], d_ln=p_mids[1], s_ln=snare_i if snare_i is not None else 2) if len(p_mids) >= 2 else ""
    patch_hint = (f' Next: call {nxt_call} '
                  f'to wire your next rotated oddball sequencer (or another preset from manual("sequencers")) onto your synth mid voices, then build sections with song_section!'
                  if len(p_mids) >= 2 and not cfg.get("patch") else
                  " Next: call song_section(index=0..11, ...) to build 10-12 distinct 4-bar sections, then song_play(expect=..., chain=...).")
    gain_hint = etude.machine_gain_hint(lanes, roles)
    return (f"song_setup OK: {bpm:g} BPM, swing {cfg['swing']}, {len(lanes)} lanes ({role_list}), master=True, "
            f"effects={fx}{sec_s}.{gain_hint}{patch_hint}")


def do_song_patch(room, args):
    """Attach or update a Patch Studio oddball sequencer / processor graph on the current song draft."""
    draft = room.s.get("draft")
    if not draft or not draft.get("lanes"):
        return "No active song draft yet: call song_setup(bpm=..., lanes=...) first."
    if args.get("clear"):
        draft.pop("patch", None)
        draft.pop("patch_preset", None)
        room.save()
        return "song_patch cleared: active Patch Studio graph removed from draft."
    lanes = draft["lanes"]
    roles, kick_i, bass_i, snare_i, hats_i, mid_is = etude._infer_roles(lanes)
    raw_patch = args.get("patch")
    preset = args.get("preset")
    try:
        if raw_patch is not None:
            etude._patch(raw_patch, set())
            patch_obj = raw_patch
            label = "custom patch"
        elif preset:
            synth_mids = [i for i in mid_is if lanes[i].get("machine") not in etude.HORROR_KITS]
            p_mids = synth_mids if len(synth_mids) >= 2 else mid_is
            t_ln = args.get("target_lane")
            if t_ln is None:
                t_ln = p_mids[0] if p_mids else max(0, len(lanes) - 1)
            d_ln = args.get("dream_lane")
            if d_ln is None and len(p_mids) >= 2:
                d_ln = p_mids[1] if p_mids[0] == t_ln else p_mids[0]
            s_ln = args.get("source_lane")
            if s_ln is None and str(preset).lower() == "lattice_bindubba":
                s_ln = snare_i if snare_i is not None else (kick_i if kick_i is not None else 0)
            c_ln = args.get("conga_lane")
            is_st_patch = bool((room.s.get("study") or {}).get("soundtrack"))
            # PC 102 (Session 59): default conga_lane to the first native toms/anadrum lane in compose mode
            # so physical-modeled beater_impulse -> bessel_membrane congas/toms are featured automatically!
            if c_ln is None and not is_st_patch and str(preset).lower() != "bessel_congas":
                c_ln = next((i for i, l in enumerate(lanes) if i != kick_i and (roles[i] == "toms" or l.get("machine") == "anadrum")), None)
                if c_ln in (t_ln, d_ln):
                    c_ln = None
            for nm, val in (("target_lane", t_ln), ("dream_lane", d_ln), ("source_lane", s_ln), ("conga_lane", c_ln)):
                if val is not None and not (isinstance(val, int) and 0 <= val < len(lanes)):
                    return f"song_patch rejected: {nm}={val!r} out of range 0..{len(lanes) - 1}."
            sp_params = dict(args.get("params") or {})
            st_prof_p = (room.s.get("study") or {}).get("profile")
            if isinstance(st_prof_p, dict) and c_ln is not None:
                if "base_hz" not in sp_params and "hand_style" not in sp_params:
                    p_floor = int(st_prof_p.get("take_floor", 0))
                    p_done = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= p_floor)
                    hs_nm, hs_hz = sp.profile_hand_drum(st_prof_p, p_done)
                    sp_params["hand_style"] = hs_nm
                    sp_params["base_hz"] = hs_hz
            elif bool((room.s.get("study") or {}).get("booka_perlon")) and c_ln is not None:
                if "base_hz" not in sp_params and "hand_style" not in sp_params:
                    bp_done = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4261)
                    _AUTO_HAND_BP = [("conga", 112.0), ("djembe", 96.0), ("quinto", 124.0), ("tumba", 92.0), ("frame", 86.0)]
                    hs_nm, hs_hz = _AUTO_HAND_BP[bp_done % len(_AUTO_HAND_BP)]
                    sp_params["hand_style"] = hs_nm
                    sp_params["base_hz"] = hs_hz
            elif bool((room.s.get("study") or {}).get("carte_blanche")) and c_ln is not None:
                if "base_hz" not in sp_params and "hand_style" not in sp_params:
                    cb_done = sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= 4231)
                    _AUTO_HAND = [("tumba", 92.0), ("djembe", 96.0), ("quinto", 124.0)]
                    hs_nm, hs_hz = _AUTO_HAND[cb_done % len(_AUTO_HAND)]
                    sp_params["hand_style"] = hs_nm
                    sp_params["base_hz"] = hs_hz
            patch_obj = etude.build_sequencer_patch(
                preset,
                target_lane=t_ln,
                dream_lane=d_ln,
                source_lane=s_ln,
                params=sp_params or None,
                mod_bus=bool(args.get("mod_bus", True)),
                mod_gate=bool(args.get("mod_gate", False)),
                conga_lane=c_ln,
            )
            label = f'preset "{preset}" (target_lane={t_ln}:{lanes[t_ln]["machine"]}' + (
                f', dream_lane={d_ln}:{lanes[d_ln]["machine"]}' if d_ln is not None else "") + (
                f', conga_lane={c_ln}:bessel_membrane' if c_ln is not None else "") + ")"
        else:
            return f'song_patch needs "preset" (one of {list(etude.SEQUENCER_PRESETS)}) or raw "patch", or clear=true. See manual("sequencers").'
    except etude.Bad as e:
        return f"song_patch rejected: {e}"
    draft["patch"] = patch_obj
    draft["patch_preset"] = str(preset).strip().lower() if preset else "custom"
    room.save()
    seqs = etude.sequencer_names_in(draft)
    fx = effects_used(draft)
    return (f"song_patch OK: {label} wired ({len(patch_obj.get('nodes', []))} nodes, {len(patch_obj.get('cables', []))} cables; "
            f"active sequencers={seqs}, effects={fx}). Next: call song_section(0..N, ...) then song_play(...) to hear it evolve live!")


def do_song_section(room, args):
    """Add or update one section in the current draft with immediate per-section clash & bar-variety checks."""
    draft = room.s.get("draft")
    if not draft or not draft.get("lanes"):
        return "No active song draft yet: call song_setup(bpm=..., lanes=...) first."
    idx = args.get("index")
    if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < 24:
        return f"song_section index must be an integer 0-23, got {idx!r}."
    sec = {"rows": int(args.get("rows", 64))}
    if "base" in args and args["base"] is not None:
        b = args["base"]
        if str(b) not in draft["sections"] or not isinstance(b, int) or b >= idx:
            return f"section {idx}: base {b!r} must be an already-defined earlier section index (< {idx})."
        sec["base"] = b
    if "drop" in args and args["drop"] is not None:
        sec["drop"] = [str(x) for x in args["drop"]]
    if "swing" in args and args["swing"] is not None:
        sec["swing"] = args["swing"]
    if "automation" in args and args["automation"] is not None:
        sec["automation"] = args["automation"]
    sec["notes"] = args.get("notes") or {}
    if not isinstance(sec["notes"], dict):
        return 'section notes must be an object mapping lane index string ("0", "1", ...) -> grid/notes.'

    # Assemble temporary sections 0..idx to expand base/drop and validate every cell cleanly!
    secs_map = dict(draft["sections"])
    secs_map[str(idx)] = sec
    missing = [k for k in range(idx) if str(k) not in secs_map]
    if missing:
        return f"Define sections in order: missing section(s) {missing} before section {idx}."
    ordered = [secs_map[str(k)] for k in range(idx + 1)]
    test_spec = {k: v for k, v in draft.items() if k not in ("sections", "patch_preset")}
    test_spec["song"] = {"sections": ordered, "chain": list(range(len(ordered)))}
    try:
        etude.build(test_spec)
        secs_exp, _ = etude._song(test_spec["song"], 64, "OneX")
    except etude.Bad as e:
        return f"section {idx} invalid: {e}"

    # Per-section diagnostics: kb_overlap, mid_overlap, unique bars in this section & total unique bars!
    lanes = draft["lanes"]
    slugs = [l["machine"] for l in lanes]
    roles, kick_i, bass_i, snare_i, hats_i, mid_is = etude._infer_roles(lanes)
    s_cur = secs_exp[idx]
    r_cur = int(s_cur["rows"])
    ev = {int(k): etude._expand_notes(v, r_cur, slug=slugs[int(k)])
          for k, v in (s_cur.get("notes") or {}).items() if str(k).isdigit() and int(k) < len(slugs)}
    row_sets = {li: {int(n["row"] if isinstance(n, dict) else n[0]) for n in ns} for li, ns in ev.items()}
    issues = []
    if kick_i is not None and bass_i is not None:
        ov = sorted(row_sets.get(kick_i, set()) & row_sets.get(bass_i, set()))
        if ov:
            issues.append(f"kick/bass overlap on rows {ov[:8]} (move bass off kick rows -> 0 clashes!)")
    if len(mid_is) >= 2:
        for a in range(len(mid_is)):
            for b in range(a + 1, len(mid_is)):
                if slugs[mid_is[a]] in etude.HORROR_KITS or slugs[mid_is[b]] in etude.HORROR_KITS:
                    continue
                ra, rb = row_sets.get(mid_is[a], set()), row_sets.get(mid_is[b], set())
                ov = sorted(ra & rb)
                if ra and rb and len(ov) / min(len(ra), len(rb)) > 0.20:
                    issues.append(f"mid lanes {mid_is[a]}/{mid_is[b]} overlap on rows {ov[:8]} (>20%; trade phrases in call-and-response!)")
    if hats_i is not None and slugs[hats_i] == "studio_hats" and hats_i in ev and ev[hats_i]:
        h_clips = {int(n.get("clip", n.get("midi", 0)) if isinstance(n, dict) else n[1]) % 6 for n in ev[hats_i]}
        h_vels = [int(n.get("vel", n.get("velocity", 104)) if isinstance(n, dict) else (n[2] if len(n) > 2 else 104)) for n in ev[hats_i]]
        if len(h_clips) < 3:
            issues.append(f"studio_hats used only {len(h_clips)} clip(s) here (mix >=3 of 0-5 / a-f / A-F)")
        if (max(h_vels) - min(h_vels)) < 28:
            issues.append(f"studio_hats velocity spread is only {max(h_vels) - min(h_vels)} (mix accents A-F with ghosts a-f)")
    if issues:
        return f"section {idx} NOT saved — fix and resend song_section({idx}):\n" + "\n".join(f"  - {x}" for x in issues)

    draft["sections"][str(idx)] = sec
    room.save()
    # Measure unique bars in this section and across all drafted sections
    _, shapes_one, _ = etude.form({**test_spec, "song": {"sections": ordered, "chain": [idx]}}, notes_only=True)
    _, shapes_all, n_dist = etude.form(test_spec, notes_only=True)
    uniq_here, uniq_all = len(set(shapes_one)), len(set(shapes_all))
    tip = (" (TIP: use a 4-bar list with variations across bars 1-4 for 4 unique bars!)" if uniq_here < 3 and r_cur == 64 else "")
    return (f"section {idx} saved OK ({sum(len(v) for v in ev.values())} hits, 0 kb clashes, {uniq_here}/4 unique bars here{tip}). "
            f"Draft total: {len(draft['sections'])} sections ({n_dist} distinct), {uniq_all} unique bars so far.")


def do_song_play(room, hearing, args, zap=None):
    """Assemble the drafted song + chain and pass straight into do_play() with all Round 3 gates enforced."""
    draft = room.s.get("draft")
    if not draft or not draft.get("lanes") or not draft.get("sections"):
        return "No complete song draft yet: call song_setup(...) and song_section(0..N, ...) first."
    expect = str(args.get("expect", "")).strip()
    chain = args.get("chain")
    if not isinstance(chain, list) or not chain:
        return 'song_play needs "chain": a list of section indices (e.g. [0,1,2,3,4,5,6,7,8,9,10,11,2,4,7,9,10,11]).'
    sec_idxs = sorted(int(k) for k in draft["sections"])
    if sec_idxs != list(range(len(sec_idxs))):
        return f"Draft sections must be contiguous 0..N; currently have {sec_idxs}."
    spec = {k: v for k, v in draft.items() if k not in ("sections", "patch_preset")}
    spec["tail"] = float(args.get("tail", 2.0))
    spec["song"] = {"sections": [draft["sections"][str(k)] for k in sec_idxs], "chain": chain}
    res = do_play(room, hearing, {"expect": expect, "etude": spec}, zap)
    unused = [k for k in sec_idxs if k not in set(chain)]
    if unused and "Nothing was played:" in res:
        res += f"\n(Note: you drafted section(s) {unused} that are NOT in your chain — include them to add unique bars!)"
    return res


def run_tool(room, hearing, name, raw, zap=None):
    try:
        args = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw or {})
    except ValueError as e:
        return f"The arguments were not valid JSON ({e})."
    if not isinstance(args, dict):
        return "The arguments must be a JSON object."
    if name == "play":
        return do_play(room, hearing, args, zap)
    if name == "song_setup":
        return do_song_setup(room, args)
    if name == "song_patch":
        return do_song_patch(room, args)
    if name == "song_section":
        return do_song_section(room, args)
    if name == "song_play":
        return do_song_play(room, hearing, args, zap)
    if name == "manual":
        topic = str(args.get("topic", ""))
        room.log("manual", topic=topic)
        return etude.manual(topic)
    if name == "note":
        text = str(args.get("text", "")).strip()
        if not text:
            return "The note was empty; nothing was written."
        with open(room.notebook, "a") as f:
            f.write(f"\n- [session {room.s['sessions']}, take {room.s['take']:04d}] {text}\n")
        room.log("note", text=text)
        return f"Written to the notebook ({len(room.notebook.read_text())} characters in all)."
    if name == "learn":
        return room.learn(args.get("topic"), args.get("text"))
    if name == "recall":
        topic = room.topic(args.get("topic"))
        room.log("recall", topic=topic)
        if topic == "notebook":
            return room.notes(3000) or "(the scratch log is empty)"
        if topic:
            return room.page(only=topic) or f"You have no lesson on {topic} yet."
        return room.page() or "(the lessons page is empty)"
    if name == "notebook":
        return room.notes(3000) or "(the scratch log is empty)"
    return f"There is no tool called {name}."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--room", default=str(HERE / "room"))
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--target", default="med", choices=["low", "med", "high"])
    ap.add_argument("--effort", default="low")
    ap.add_argument("--fresh", action="store_true", help="start a new conversation (the notebook carries over)")
    ap.add_argument("--sides", action="store_true", help="also report what the ears make of the sides alone (unreliable so far)")
    ap.add_argument("--studies", default="", help="comma-separated machines to study first, in order (e.g. fm4,smpl)")
    a = ap.parse_args()
    FORCED[:] = [m for m in a.studies.split(",") if m]
    room = Room(a.room)
    room.sides = a.sides
    system = SYSTEM.replace("{SIDES}", SIDES_ON if a.sides else "")
    (room.dir / "STOP").unlink(missing_ok=True)
    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(now=True))
    log = open(room.dir / "worker.log", "a")
    hearing = zap = None
    try:
        hearing = Hearing(log)
        zap = Zap(room, log)
        s = room.s
        s["sessions"] += 1
        prompt = hashlib.sha256(system.encode()).hexdigest()[:12]
        if s["response_id"] is not None and s.get("prompt") != prompt and not a.fresh:
            print("[room] the instructions changed: starting a new conversation (the notebook carries over)", flush=True)
        rolled = s.pop("roll", None)                             # the last session closed its conversation on purpose
        if rolled and not a.fresh:
            print(f"[room] starting a new conversation from the notebook ({rolled})", flush=True)
        new = a.fresh or bool(rolled) or s["response_id"] is None or s.get("prompt") != prompt
        s["prompt"] = prompt
        if new:
            s.update(chat="practice-" + uuid4().hex, response_id=None, pending=[], repeat=None)
            drop_old_conversations(room)                         # the worker has opened none of them yet
        zap.chat = s["chat"]
        room.save()
        deadline = time.monotonic() + a.minutes * 60
        started, plays0 = time.time(), s["take"]

        cut = {"now": False, "empty": False, "dropped": 0}

        def send(items, first=False):
            body = {"model": MODEL, "input": items, "max_output_tokens": MAX_OUT, "temperature": 0.6}
            if first:
                body.update(instructions=f"target length: {a.target}\n{system}", tools=TOOLS, reasoning={"effort": a.effort})
            else:
                body["previous_response_id"] = s["response_id"]
            r = zap.call("responses", body)
            calls = [o for o in r.get("output", []) if o.get("type") == "function_call"]
            cut["now"] = r.get("status") == "incomplete" and not calls   # ran out of room before its call went out
            cut["empty"] = not calls and not any(c.get("text", "").strip() for o in r.get("output", [])
                                                 if o.get("type") == "message" for c in o.get("content", []))
            s.update(response_id=r["id"], pending=[{"call_id": c["call_id"], "name": c["name"], "arguments": c["arguments"]} for c in calls])
            room.save()
            said = " ".join(c.get("text", "") for o in r.get("output", []) if o.get("type") == "message" for c in o.get("content", [])).strip()
            thought = " ".join(x.get("text", "") for o in r.get("output", []) if o.get("type") == "reasoning" for x in o.get("summary", [])).strip()
            if said or thought:
                room.log("say", text=said, reasoning=thought[:4000], status=r.get("status"))
                if said:
                    print(f"[inkling] {said[:300]}", flush=True)
            return r

        def answers():
            out = []
            for c in s["pending"]:
                t0 = time.time()
                text = run_tool(room, hearing, c["name"], c["arguments"], zap)
                print(f"[{c['name']}] {text.replace(SOUND, ' <sound>')[:200]!r} ({time.time() - t0:.1f} s)", flush=True)
                out.append({"type": "function_call_output", "call_id": c["call_id"], "output": text})
            return out

        def _prof_passed(st):
            pr = (st or {}).get("profile")
            if not isinstance(pr, dict):
                return 0
            fl = int(pr.get("take_floor", 0))
            return sum(1 for pc in room.s.get("pieces", []) if pc.get("gate_pass") and pc.get("take", 0) >= fl)

        mins = f"about {a.minutes:.0f} minutes"
        brief = new_study(room) if new or FORCED or not s.get("study") else study_text(room, s["study"])
        study_end = time.monotonic() + study_minutes(s.get("study")) * 60
        prof_passed_start = _prof_passed(s.get("study"))
        if new:
            page, nb = room.page(), room.notes(5000)
            if page:
                head = f"Your lessons page:\n{page}\n\n"
            elif nb.strip():
                top = ", ".join(m for m, _ in room.played().most_common(7))
                head = ("Your lessons page is empty. These are the latest entries of your old notebook:\n" + nb +
                        "\n\nFirst turn what you already know into lessons with learn: one for each machine you have "
                        f'played a lot ({top}) and one on "stereo". Then begin the study.\n\n')
            else:
                head = 'Your lessons page is empty: this is your first time at the instrument. Read manual("etude") first.\n\n'
            send([{"role": "user", "content": f"Session {s['sessions']} begins; you have {mins}.\n\n{head}{brief}"}], first=True)
        elif s["pending"]:
            send(answers() + [{"role": "user", "content": f"Session {s['sessions']} begins; you have {mins}. "
                                                          f"Carry on with this study.\n\n{brief}"}])
        else:
            send([{"role": "user", "content": f"Session {s['sessions']} begins; you have {mins}. Your context is as you "
                                              f"left it. Carry on with this study.\n\n{brief}"}])
        closing, idle, rounds, rolling = 0, 0, 0, False
        zaps_seen = zap.call("zap/session").get("model_zap_commits") or 0
        while True:
            rounds += 1
            if rounds % 8 == 0:
                z = zap.call("zap/session")
                room.log("memory", active_tokens=z.get("active_tokens"), zaps=z.get("model_zap_commits"),
                         target=z.get("memory_target_tokens"))
                print(f"[memory] {z.get('active_tokens')} tokens active, {z.get('model_zap_commits')} zaps by the model", flush=True)
                if (z.get("active_tokens") or 0) > MAX_ACTIVE and not s.get("roll"):
                    s["roll"] = f"{z['active_tokens']} tokens were active, over the limit of {MAX_ACTIVE}"
            if (s.get("repeat") or {}).get("n", 0) >= STUCK and not s.get("roll"):
                s["roll"] = f"the player asked for the same etude {s['repeat']['n']} times running"
            if s.get("roll") and not closing and not rolling:
                rolling = True
                room.log("roll", why=s["roll"])
                print(f"[room] {s['roll']}: closing this conversation; the next session starts a new one", flush=True)
            late = (stop["now"] or time.monotonic() > deadline or (room.dir / "STOP").exists() or rolling
                    or (room.dir / "STOP_ALL").exists())         # STOP_ALL also ends a long run (long_session.sh)
            if not late and shutil.disk_usage(room.dir).free < DISK_FLOOR:
                print(f"[room] under {DISK_FLOOR / 1e9:.0f} GB of disk left; closing the session", flush=True)
                late = True
            if closing:
                closing += 1
                if not s["pending"] or closing > 5:              # unanswered calls stay pending for the next run
                    break
                items = answers()
            else:
                items = answers()
                if items:
                    cut["dropped"] = 0
                prof_now = _prof_passed(s.get("study"))
                prof_obj = (s.get("study") or {}).get("profile") if isinstance((s.get("study") or {}).get("profile"), dict) else None
                if late:
                    closing = 1
                    items.append({"role": "user", "content": (
                        "This conversation is being closed; the next one starts from your lessons page. " if rolling else
                        "Time is nearly up. ") + lesson_ask(room, s["study"]) + " Then say you are done."})
                elif prof_obj is not None and prof_now > prof_passed_start:
                    if FORCED:
                        print(f"[study] profile slot promoted ({prof_now} passed); advancing immediately to next slot!", flush=True)
                        items.append({"role": "user", "content": "Slot complete and PROMOTED! Do NOT repeat this slot — moving straight to your next assigned slot:\n\n" + new_study(room)})
                        study_end, idle = time.monotonic() + study_minutes(s.get("study")) * 60, 0
                        prof_passed_start = _prof_passed(s.get("study"))
                    else:
                        print(f"[study] final profile slot promoted ({prof_now} passed); closing session cleanly!", flush=True)
                        closing = 1
                        items.append({"role": "user", "content": "All assigned profile slots are complete and PROMOTED! " + lesson_ask(room, s["study"]) + " Then say you are done."})
                elif time.monotonic() > study_end:
                    items.append({"role": "user", "content": "That study is over. " + lesson_ask(room, s["study"]) +
                                  " Do that first. Then:\n\n" + new_study(room)})
                    study_end, idle = time.monotonic() + study_minutes(s.get("study")) * 60, 0
                    prof_passed_start = _prof_passed(s.get("study"))
                elif not items and cut["empty"] and cut["dropped"] < 6:
                    # No call and no words: the runner drops a call whose argument is not valid JSON, without a word.
                    cut["dropped"] += 1
                    zaps_seen = zap.call("zap/session").get("model_zap_commits") or 0
                    items.append({"role": "user", "content": "Nothing reached the room from your last turn: no call "
                                  "and no words (a zap is handled privately and is not a call to the room). If you sent "
                                  "a call, it was dropped because its argument was not valid JSON; a long song breaks "
                                  "easily. Check every bracket, brace and comma; no comments, no trailing commas, no "
                                  "arithmetic, only plain numbers and strings. Then send it again."})
                elif not items and (zap.call("zap/session").get("model_zap_commits") or 0) > zaps_seen:
                    # The turn ended on a zap, which the worker handles and the room never sees: not silence.
                    zaps_seen = zap.call("zap/session").get("model_zap_commits") or 0
                    items.append({"role": "user", "content": "Your turn ended right after your zap, so nothing else "
                                  "was sent: no take was played or interrupted. Carry on: make your next call now."})
                elif not items and cut["now"]:
                    # A reply cut off at the length limit is not silence: say so instead of counting it as idle.
                    items.append({"role": "user", "content": f"Your last reply was cut off at the length limit "
                                  f"({MAX_OUT} tokens, thinking included) before your call went out, so nothing was "
                                  "played. Send the call again, shorter: think less before writing it, and leave out "
                                  "fields that keep their defaults."})
                elif not items:
                    idle += 1
                    st = s.get("study") or {}
                    if idle > 4:                                 # still silent after a new study: close, lesson first
                        print("[room] the player stopped playing; closing", flush=True)
                        closing = 1
                        items.append({"role": "user", "content": "The session is closing. " + (
                            lesson_ask(room, st) + " " if st else "") + "Then say you are done."})
                    elif st and idle == (3 if st.get("compose") else 2):   # silent twice running: take it at its word
                        print(f'[room] the player is done with "{st["machine"] or "composing"}"; next study', flush=True)
                        room.log("study_done", machine=st["machine"], n=st["n"],
                                 minutes_left=round((study_end - time.monotonic()) / 60, 1))
                        items.append({"role": "user", "content": "You have said you are done with this study, so it "
                                      "ends here. " + lesson_ask(room, st) + " Do that first. Then:\n\n" + new_study(room)})
                        study_end = time.monotonic() + study_minutes(s.get("study")) * 60
                    elif st and st.get("compose"):
                        left = max(1, round((study_end - time.monotonic()) / 60))
                        items.append({"role": "user", "content": (
                            f'Study {st["n"]}, composing, is not over: about {left} minute{"s" if left > 1 else ""} '
                            "left. Write a new piece, unlike your last ones: another tempo, key, set of machines and "
                            'form. Add to your lesson on "form" with learn if you found something.')})
                    elif st and st.get("play"):
                        left = max(1, round((study_end - time.monotonic()) / 60))
                        items.append({"role": "user", "content": (
                            f'Study {st["n"]}, playing "{st["machine"]}", is not over: about {left} minute'
                            f'{"s" if left > 1 else ""} left. Keep playing it as a voice: two {st["machine"]} lanes '
                            "answering each other, pitch moving across a phrase, an exchange you have not tried yet. "
                            f'Add to your lesson on "{play_topic(st)}" with learn if you find something.')})
                    elif st:
                        left = max(1, round((study_end - time.monotonic()) / 60))
                        todo = untried(room, st)
                        items.append({"role": "user", "content": (
                            f'Study {st["n"]} on "{st["machine"]}" is not over: about {left} minute{"s" if left > 1 else ""} '
                            f'left. Keep "{st["machine"]}" in every take until then. '
                            + (f"Knobs you have not yet moved on it alone: {', '.join(todo)}. Try them one at a time, "
                               "low against high. " if todo else
                               "You have moved every knob once; now check what surprised you, one knob at a time. ")
                            + "Rewrite your lesson with learn if you find something new.")})
                    else:
                        items.append({"role": "user", "content": "Carry on practising: play something."})
                else:
                    idle = 0
                    zaps_seen = zap.call("zap/session").get("model_zap_commits") or 0
            send(items)
        z = zap.call("zap/session")
        room.log("end", minutes=round((time.time() - started) / 60, 1), plays=s["take"] - plays0, rounds=rounds,
                 active_tokens=z.get("active_tokens"), zaps=z.get("model_zap_commits"), pending=len(s["pending"]))
        print(f"[room] session {s['sessions']} over: {s['take'] - plays0} takes in {(time.time() - started) / 60:.1f} min, "
              f"{z.get('active_tokens')} tokens active, {z.get('model_zap_commits')} zaps by the model", flush=True)
    finally:
        room.save()
        if zap:
            zap.close()
            shutil.rmtree(zap.run, ignore_errors=True)
        if hearing:
            hearing.close()
        (room.dir / "STOP").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
