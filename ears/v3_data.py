#!/usr/bin/env python3
"""Ears v3 training data: question-answer pairs, so audio no longer forces caption mode.

    v3_data.py mtt  FEATURES_DIR LPMC_DIR OUT.jsonl     MTT tag questions (instruments, voice, genre, mood, tempo)
    v3_data.py mix  MIX_DIR OUT.jsonl                   engineer questions from the PC's labelled mix variants

Rows: {"source", "row", "split", "question", "answer"} (source picks X_<source>.npy, row indexes it).
"""
import glob, json, random, sys
from pathlib import Path

INSTR = {"guitar": "guitar", "acoustic guitar": "acoustic guitar", "electric guitar": "electric guitar",
         "classical guitar": "classical guitar", "piano": "piano", "drums": "drums", "violin": "violin",
         "strings": "strings", "synth": "synth", "flute": "flute", "sitar": "sitar", "harpsichord": "harpsichord",
         "cello": "cello", "bass": "bass", "organ": "organ", "harp": "harp", "percussion": "percussion",
         "choir": "a choir", "choral": "a choir"}
VOICE_YES = {"vocal", "vocals", "singing", "voice", "male vocal", "female vocal", "male voice", "female voice", "male",
             "female", "woman", "man", "singer", "male singer", "female singer"}
VOICE_NO = {"no vocal", "no vocals", "no voice", "no singing", "instrumental"}
GENRE = ["classical", "techno", "electronic", "rock", "pop", "jazz", "metal", "ambient", "new age", "dance", "indian",
         "opera", "country", "folk", "hard rock", "baroque", "world", "beat", "beats", "house", "trance"]
MOOD = {"soft": "soft", "quiet": "quiet", "loud": "loud", "calm": "calm", "eerie": "eerie", "dark": "dark",
        "weird": "strange", "heavy": "heavy", "spacey": "spacey", "happy": "bright and happy", "sad": "sad",
        "slow": None, "fast": None}

Q = {"instruments": ["What instruments do you hear?", "Which instruments are playing?"],
     "voice": ["Is there singing in this?", "Are there vocals?"],
     "genre": ["What genre is this?", "What style of music is this?"],
     "mood": ["What is the mood of this music?", "How does this music feel?"],
     "tempo": ["Is the tempo slow, medium or fast?", "How fast is this music?"]}


def join(xs):
    xs = list(dict.fromkeys(xs))
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def mtt_answers(tags):
    t = set(x.lower() for x in tags); out = {}
    ins = [INSTR[k] for k in INSTR if k in t]
    if ins:
        out["instruments"] = f"I hear {join(ins)}."
    if t & VOICE_NO:
        out["voice"] = "No, it's instrumental."
    elif t & VOICE_YES:
        who = "a female voice" if t & {"female", "female vocal", "female voice", "woman", "female singer"} else \
              "a male voice" if t & {"male", "male vocal", "male voice", "man", "male singer"} else "a voice"
        out["voice"] = f"Yes, there's {who} singing."
    g = [x for x in GENRE if x in t]
    if g:
        out["genre"] = f"It sounds like {join(g[:2])}."
    m = [MOOD[k] for k in MOOD if k in t and MOOD[k]]
    if m:
        out["mood"] = f"It feels {join(m[:3])}."
    if "fast" in t and "slow" not in t:
        out["tempo"] = "Fast."
    elif "slow" in t and "fast" not in t:
        out["tempo"] = "Slow."
    return out


def build_mtt(feat_dir, lpmc_dir, out):
    import pyarrow.parquet as pq
    tags = {}
    for f in glob.glob(str(Path(lpmc_dir) / "*.parquet")):
        for r in pq.read_table(f, columns=["track_id", "tag_top188"]).to_pylist():
            tags[str(r["track_id"])] = r["tag_top188"] or []
    rows, seen, rng = [], set(), random.Random(0)
    for l in open(Path(feat_dir) / "captions_mtt.jsonl"):
        c = json.loads(l)
        if c["clip"] in seen:
            continue
        seen.add(c["clip"])
        for kind, ans in mtt_answers(tags.get(c["clip"], [])).items():
            rows.append({"source": "mtt", "row": c["row"], "split": c["split"], "question": rng.choice(Q[kind]),
                         "answer": ans, "kind": kind})
    with open(out, "w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)
    from collections import Counter
    print(len(rows), Counter(r["kind"] for r in rows), Counter(r["split"] for r in rows))


if __name__ == "__main__":
    if sys.argv[1] == "mtt":
        build_mtt(*sys.argv[2:5])


# ---------------------------------------------------------------- engineer questions (mix variants + raw takes)
EQ = {"harsh": ["Is anything in this music harsh or unpleasant to listen to?", "Does anything sound harsh?"],
      "low": ["How is the low end?", "How are the bass and sub?"],
      "top": ["How are the highs?", "How bright is the mix?"],
      "dyn": ["How are the dynamics?", "Does the mix sound over-compressed?"],
      "dist": ["Is it distorted?", "Do you hear any clipping or distortion?"],
      "fix": ["What would you change to make this track better?", "How would you fix the mix?"],
      "mix": ["Describe the mix.", "How does the mix sound?"],
      "level": ["How is the level?", "Is the gain staging right?"]}
BANDS = ["sub", "low", "lowmid", "mid", "high", "air"]


def mix_issues(r, o):
    """Problems a listener could hear in this window, from its treatments checked against the measured change from the
    original (o), plus absolute measurements. Width is left out: MERT hears mono."""
    d = {b: r[f"band_{b}_db"] - o[f"band_{b}_db"] for b in BANDS}
    dcrest = r["crest_db"] - o["crest_db"]
    iss = {}
    for t in r["treatments"]:
        k = t["kind"]
        if k == "resonant_peak" and max(d["high"], d["mid"]) > 2.5:
            iss["resonance"] = t["freq_hz"]
        elif k == "high_shelf" and t["gain_db"] > 0 and d["high"] > 2.5:
            iss["bright"] = t["gain_db"]
        elif k in ("high_shelf", "lowpass") and d["high"] < -3 and (k == "lowpass" or t["gain_db"] < 0):
            iss["dull"] = True
        elif k == "low_shelf" and t["gain_db"] > 0 and max(d["sub"], d["low"]) > 1.0:
            iss["boomy"] = t["gain_db"]
        elif k == "low_shelf" and t["gain_db"] < 0 and min(d["sub"], d["low"]) < -1.0:
            iss["thin"] = True
        elif k == "mid_eq" and t["gain_db"] > 2 and (d["lowmid"] if t["freq_hz"] < 800 else d["mid"]) > 1.5:
            iss["muddy" if t["freq_hz"] < 800 else "boxy"] = t["freq_hz"]
        elif k == "mid_eq" and t["gain_db"] < -3 and min(d["lowmid"], d["mid"]) < -2:
            iss["scooped"] = t["freq_hz"]
        elif k == "crush" and dcrest < -3:
            iss["crushed"] = True
        elif k == "soft_clip" and t["drive_db"] >= 4:
            iss["distorted"] = True
    absolute(r, iss)
    return iss


def absolute(r, iss):
    if r["band_sub_db"] > -2.0 and "thin" not in iss:
        iss.setdefault("sub_heavy", True)
    if r["band_mid_db"] < -24:
        iss.setdefault("hollow_mids", True)
    if (r.get("steady_hf_s") or 0) > 2.0:
        iss["steady_hf"] = r["steady_hf_s"]
    if r.get("crest_db") is not None and r["crest_db"] < 5 and "crushed" not in iss:
        iss["crushed"] = True
    if (r.get("clip_frac") or 0) > 1e-4:
        iss["clipping"] = r["clip_frac"]
    if r.get("peak_dbfs") is not None and r["peak_dbfs"] > -0.3 and "clipping" not in iss:
        iss["hot"] = True
    if (r.get("lufs") is not None and r["lufs"] < -30) or (r.get("peak_dbfs") is not None and r["peak_dbfs"] < -12):
        iss["quiet"] = r.get("peak_dbfs")
    return iss


def khz(f):
    return f"{f / 1000:.1f} kHz" if f >= 1000 else f"{int(round(f, -1))} Hz"


def answers(iss, r):
    a = {}
    harsh = []
    if "resonance" in iss: harsh.append(f"a sharp, ringing resonance around {khz(iss['resonance'])} makes the hits harsh")
    if "bright" in iss: harsh.append("the top end is too bright and fizzy")
    if "steady_hf" in iss: harsh.append("a steady high tone keeps ringing and gets tiring")
    if "distorted" in iss or "clipping" in iss: harsh.append("there is gritty distortion" if "distorted" in iss else "it clips on the loud parts")
    a["harsh"] = ("Yes: " + join(harsh) + ".") if harsh else "No, nothing harsh. It's comfortable to listen to."
    if "boomy" in iss: a["low"] = "Too much: the low end is boomy and swamps the rest."
    elif "thin" in iss: a["low"] = "Thin. The bass and sub are missing weight."
    elif "sub_heavy" in iss: a["low"] = "The sub dominates the mix; it carries most of the energy."
    else: a["low"] = "Solid and in balance with the rest."
    if "resonance" in iss: a["top"] = f"Harsh: there's a narrow peak around {khz(iss['resonance'])}."
    elif "bright" in iss: a["top"] = "Too bright, a bit fizzy."
    elif "dull" in iss: a["top"] = "Dull and muffled: the highs are rolled off."
    elif r["band_high_db"] < -40: a["top"] = "Dark. There's very little above 3 kHz."
    else: a["top"] = "Balanced, clear without being harsh."
    a["dyn"] = "Over-compressed: the dynamics are crushed and the hits have lost their punch." if "crushed" in iss else \
               "Natural: the hits still have punch."
    a["dist"] = "Yes, it's clipping." if "clipping" in iss else "Yes, there's soft, gritty saturation on it." if "distorted" in iss else "No, it's clean."
    fix = []
    if "resonance" in iss: fix.append(f"notch about 8 dB at {khz(iss['resonance'])}")
    if "bright" in iss: fix.append("pull the highs down a few dB above 4 kHz")
    if "steady_hf" in iss: fix.append("break up or remove the steady high tone")
    if "dull" in iss: fix.append("open up the top end above 4 kHz")
    if "boomy" in iss: fix.append("cut the low end below 100 Hz")
    if "thin" in iss: fix.append("bring back the bass and sub")
    if "sub_heavy" in iss and "boomy" not in iss: fix.append("turn the sub down and bring the mids up")
    if "muddy" in iss: fix.append(f"cut the low mids around {khz(iss['muddy'])}")
    if "boxy" in iss: fix.append(f"cut the boxy mids around {khz(iss['boxy'])}")
    if ("scooped" in iss or "hollow_mids" in iss) and not ("sub_heavy" in iss and "boomy" not in iss): fix.append("bring the mids back up")
    if "crushed" in iss: fix.append("back off the compression")
    if "distorted" in iss: fix.append("lower the drive")
    if "clipping" in iss or "hot" in iss: fix.append("lower the gain so the peaks stop hitting 0 dBFS")
    if "quiet" in iss and not iss.get("raw"): fix.append("bring the level up at the mix stage")
    a["fix"] = ("I'd " + join(fix) + ".") if fix else "The mix is in good shape; I'd leave it."
    if "quiet" in iss:
        pk = iss["quiet"]
        a["level"] = ("Recorded with plenty of headroom" + (f", peaks around {pk:.0f} dBFS" if pk is not None else "") +
                      ". That's fine for a raw take; it will need gain at the mix stage.") if iss.get("raw") else \
                     ("Quiet" + (f": the peaks only reach about {pk:.0f} dBFS" if pk is not None else "") + ". Bring the level up at the mix stage.")
    elif "clipping" in iss or "hot" in iss:
        a["level"] = "Too hot: the peaks hit 0 dBFS."
    else:
        a["level"] = "Healthy, with sensible headroom."
    desc = [v for k, v in (("top", a["top"]), ("low", a["low"])) ]
    a["mix"] = " ".join(desc) + (" " + a["dyn"] if "crushed" in iss else "") + (" " + a["dist"] if ("distorted" in iss or "clipping" in iss) else "")
    return a


HOLD_OUT = {("salt_furnace", "r1")}       # whole tracks kept out of training, for validation


def build_mix(mix_dir, out, wild_dir=None):
    rng, rows = random.Random(0), []
    recs = [json.loads(l) for l in open(Path(mix_dir) / "mix.jsonl")]
    orig = {(r["source"], r["version"], r["window"]): r for r in recs if r["variant"] == 0}
    srcs = sorted({(r["source"], r["version"]) for r in recs if r["group"] != "inkling"})
    hold = set(HOLD_OUT) | {srcs[i] for i in range(0, len(srcs), 9)}
    for r in recs:
        o = orig[(r["source"], r["version"], r["window"])]
        a = answers(mix_issues(r, o), r)
        split = "valid" if (r["source"], r["version"]) in hold else "train"
        for kind in rng.sample(list(a), 4):
            rows.append({"source": "mix", "row": r["row"], "split": split, "question": rng.choice(EQ[kind]), "answer": a[kind], "kind": "eng_" + kind})
    if wild_dir and (Path(wild_dir) / "wild.jsonl").exists():
        for r in (json.loads(l) for l in open(Path(wild_dir) / "wild.jsonl")):
            a = answers(absolute(r, {"raw": True}), r)
            split = "valid" if zlib_hash(r["source"]) % 10 == 0 else "train"
            for kind in rng.sample(list(a), 4):
                rows.append({"source": "wild", "row": r["row"], "split": split, "question": rng.choice(EQ[kind]), "answer": a[kind], "kind": "wild_" + kind})
    with open(out, "w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)
    from collections import Counter
    print(len(rows), Counter(r["split"] for r in rows), "held out:", sorted(hold))
    print(Counter(r["answer"] for r in rows if r["kind"] == "eng_fix").most_common(8))


def zlib_hash(s):
    import zlib
    return zlib.crc32(s.encode())


if __name__ == "__main__" and sys.argv[1] == "mix":
    build_mix(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
