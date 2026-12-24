#!/usr/bin/env python3
"""Ears v4 training data: questions about solo and sparse Leviathan sounds, answered from what was measured.

    v4_data.py ROOM V3_FEATURES OUT_DIR

ROOM is the practice room (log.jsonl, takes/NNNN/feats.npy and feats_side.npy). Writes into OUT_DIR:
  X_practice.npy  MERT features of the mid of each distinct etude [N, 8, 1024]
  X_pside.npy     MERT features of the sides alone, for stereo takes
  qa_practice.jsonl   {"source", "row", "split", "kind", "question", "answer"}, kinds p_low p_top p_busy p_attack
                      p_side p_desc
  qa_v3keep.jsonl     a sample of v3's own question rows (MTT and mix), so v4 keeps what v3 knows
  practice_rows.jsonl what each row is: take, machines, profile, what v3's ears said in the room
  symlinks to v3's X_*.npy and captions.jsonl, so adapter.py sees one data folder.
Answers come from fixed bands with gaps between them: a take near a boundary gets no answer to that question.
Whole machines are held out (split "valid"): no take that uses one of them is trained on.
"""
import json, random, sys
from collections import Counter
from pathlib import Path

import numpy as np

HELD_OUT = {"bbus", "droid_feedback", "otis", "fmperc"}
DRUMS = {"kick", "perc", "fmperc", "anadrum"}
Q = {"p_low": ["How is the low end?", "How are the bass and sub?"],
     "p_top": ["How are the highs?", "Is this bright or dark?"],
     "p_busy": ["Is this busy or sparse?", "How busy is this?"],
     "p_attack": ["Are the hits sharp or soft?", "How hard are the attacks?"],
     "p_side": ["How much is in the sides?", "How wide is this?"],
     "p_desc": ["Describe this sound in one sentence.", "What does this sound like?"]}


def low(p):
    s, sl = p["sub"], p["sub"] + p["low"]
    if s >= 0.55:
        return "sub", "Sub-heavy: deep sub carries most of the energy."
    if sl < 0.10:
        return "none", "Almost none: the sound sits above the bass."
    if 0.20 <= sl < 0.45 and s < 0.35:
        return "light", "Light: there is some bass, but most of the sound is above it."
    if 0.55 <= sl and s < 0.45:
        return "full", "Full and solid: the bass carries weight without taking over."
    return None, None


def top(p):
    h = p["high"] + p["air"]
    if h < 0.01:
        return "dark", "Dark. There's very little in the highs."
    if 0.03 <= h < 0.09:
        return "balanced", "Balanced: some top end, nothing bright."
    if h >= 0.15:
        return "bright", "Bright: plenty of top end and air."
    return None, None


def busy(p):
    o = p["onsets_per_s"]
    if o < 0.6:
        return "sparse", "Sparse: a few hits with space between them."
    if 0.8 <= o < 1.3:
        return "steady", "Steady: a regular pulse, neither sparse nor busy."
    if o >= 1.6:
        return "busy", "Busy: the hits come quickly."
    return None, None


def attack(p):
    if p["crest_db"] >= 19 and p["hf_transient_db"] >= 80:
        return "sharp", "Sharp: the hits have hard, clicky attacks."
    if p["crest_db"] < 14.5 and p["hf_transient_db"] < 25:
        return "soft", "Soft: the attacks are rounded, more swell than hit."
    return None, None


def side(p):
    w = p["width_db"]
    if w <= -18:
        return "faint", "Very little: the sides are faint, the sound is almost mono."
    if -16 <= w < -13.5:
        return "some", "Some: a modest spread around the centre."
    if w >= -12.5:
        return "wide", "Wide: there is a lot in the sides."
    return None, None


def describe(p, machines):
    noun = ("drum pattern" if machines <= DRUMS else "groove of drums and synth" if machines & DRUMS else "synth part")
    b, lo, tp, at = busy(p)[0], low(p)[0], top(p)[0], attack(p)[0]
    head = {"sparse": "A sparse", "steady": "A steady", "busy": "A busy"}.get(b, "A")
    if head == "A" and noun[0] in "aeiou":
        head = "An"
    bits = [{"none": "almost no low end", "light": "a light low end", "full": "a full, solid low end",
             "sub": "a heavy sub"}.get(lo),
            {"dark": "dark highs", "balanced": "a balanced top", "bright": "bright, airy highs"}.get(tp),
            {"sharp": "sharp, clicky attacks", "soft": "soft, rounded attacks"}.get(at)]
    bits = [x for x in bits if x]
    if len(bits) < 2:
        return None, None
    tail = bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]
    return "desc", f"{head} {noun} with {tail}."


def main():
    room, v3, out = (Path(x).expanduser() for x in sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    for f in list(v3.glob("X_*.npy")) + [v3 / "captions.jsonl"]:
        link = out / f.name
        if not link.exists():
            link.symlink_to(f.resolve())
    seen, mids, sides, meta = set(), [], [], []
    for line in open(room / "log.jsonl"):
        r = json.loads(line)
        p = r.get("profile")
        if r.get("kind") != "play" or not isinstance(p, dict) or "onsets_per_s" not in p or p.get("rms_dbfs", -99) < -60:
            continue
        key = json.dumps(r["etude"], sort_keys=True)
        fm = room / "takes" / f"{r['take']:04d}" / "feats.npy"
        if key in seen or not fm.exists():
            continue
        seen.add(key)
        machines = {l.get("machine") for l in r["etude"].get("lanes", [])}
        fs = fm.with_name("feats_side.npy")
        srow = None
        if fs.exists() and not p.get("mono", True):
            sides.append(np.load(fs)); srow = len(sides) - 1
        mids.append(np.load(fm))
        meta.append({"row": len(mids) - 1, "side_row": srow, "take": r["take"], "machines": sorted(machines),
                     "split": "valid" if machines & HELD_OUT else "train", "profile": p,
                     "ears_mid": r.get("ears_mid"), "ears_side": r.get("ears_side")})
    np.save(out / "X_practice.npy", np.stack(mids).astype(np.float32))
    if sides:
        np.save(out / "X_pside.npy", np.stack(sides).astype(np.float32))
    rng = random.Random(4)
    rows = []
    for m in meta:
        p, ms = m["profile"], set(m["machines"])
        for kind, fn in (("p_low", low), ("p_top", top), ("p_busy", busy), ("p_attack", attack)):
            c, ans = fn(p)
            if c:
                rows.append({"source": "practice", "row": m["row"], "split": m["split"], "kind": kind, "cls": c,
                             "question": rng.choice(Q[kind]), "answer": ans})
        c, ans = describe(p, ms)
        if c:
            rows.append({"source": "practice", "row": m["row"], "split": m["split"], "kind": "p_desc", "cls": c,
                         "question": rng.choice(Q["p_desc"]), "answer": ans})
        if m["side_row"] is not None:
            c, ans = side(p)
            if c:
                rows.append({"source": "pside", "row": m["side_row"], "split": m["split"], "kind": "p_side", "cls": c,
                             "question": rng.choice(Q["p_side"]), "answer": ans})
    with open(out / "qa_practice.jsonl", "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    with open(out / "practice_rows.jsonl", "w") as f:
        f.writelines(json.dumps(m) + "\n" for m in meta)
    keep = []
    for name, n in (("qa_mtt.jsonl", 8000), ("qa_mix.jsonl", 8000)):
        src = [json.loads(l) for l in open(v3 / name)]
        tr = [r for r in src if r["split"] == "train"]
        keep += random.Random(5).sample(tr, min(n, len(tr))) + [r for r in src if r["split"] != "train"]
    with open(out / "qa_v3keep.jsonl", "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in keep)
    print(f"[v4-data] {len(meta)} distinct etudes ({sum(m['split'] == 'valid' for m in meta)} held out: "
          f"{', '.join(sorted(HELD_OUT))}), {len(sides)} with sides; {len(rows)} practice rows; {len(keep)} v3 rows kept")
    for kind in Q:
        for split in ("train", "valid"):
            c = Counter(r["cls"] for r in rows if r["kind"] == kind and r["split"] == split)
            print(f"  {kind:8s} {split:5s} {sum(c.values()):4d} {dict(c)}")


if __name__ == "__main__":
    main()
