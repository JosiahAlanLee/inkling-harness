#!/usr/bin/env python3
"""A hearing report for one render: what Inkling heard (ears) + what the render farm measured (spectrum, comfort,
taste) + which INKLING-LEVIATHAN-COMPACT rule each measurement triggers. Inkling reads it before a revision.

    hearing_report.py OUT.md LABEL=LISTEN_DIR [LABEL=LISTEN_DIR ...]

Each LISTEN_DIR holds heard.jsonl (listen.py), comfort.jsonl, taste.jsonl and, when the PC sends it, profile.json
(band shares of total energy: sub <60, low 60-250, lowmid 250-800 (or the PC's band names), mid, high, air;
centroid_hz, crest_db, onsets_per_s). Several renders of one track give a table across revisions.
"""
import json, sys
from pathlib import Path

# (measure, test, what it means, the COMPACT doc's fix: profile section, "Claude 12-02" notes)
RULES = [
    ("sub", lambda v: v > 0.40, "the sub carries too much of the energy",
     "COMPACT, profile fixes: `sub < 60 Hz > 0.40` -> lower KICK/SUB level (0.44..0.54), shorten KICK P0 (0.18..0.26), "
     "shift SUB notes into MIDI 45..52 with P1 0.58..0.68 and locked P2 0.36..0.46 (SUB below MIDI 36 is only sub)."),
    ("lowmid", lambda v: v < 0.15, "the mids (250 Hz-2 kHz) are thin",
     "COMPACT: `centroid < 220 Hz or 250-2k < 0.15` -> boost mid/PERC lanes (0.80..0.96), raise PERC P2 (0.64..0.80 body) "
     "and P5 (0.16..0.28), FS77 P3 0.22..0.50, short dub CHRD stabs (P0 0.26, P2 0.40..0.46). A bass figure at MIDI 36-43 "
     "(65-100 Hz) is LOW band, not mids: move a line up an octave or into 48-72 to reach the mids."),
    ("centroid_hz", lambda v: v < 220, "the mix is dark overall (centroid under 220 Hz)", "same as the mids fix above."),
    ("hf_transient_db", lambda v: v > 30, "high transients spike over a near-silent high band",
     "COMPACT: `hf_transient_db > 30` -> it is mostly SPARSENESS: gaps > 2 s drop the 4-10 kHz median to zero, so every "
     "attack spikes. Fill gaps with overlapping swells every 0.8-1.7 s (Half, not sparse Quarter), soften WEST "
     "(P1 <= 0.16, P7 <= 0.28), OT2 P7 <= 0.05. Do NOT add a steady AIR bed above 3 kHz (12-02 note)."),
    ("steady_hf_tone_s", lambda v: v > 2.0, "a steady high tone is held over 2 s", "COMPACT comfort rule 3."),
]


def load(p, name):
    f = Path(p) / name
    if not f.exists():
        return None
    txt = f.read_text().strip()
    return json.loads(txt) if name.endswith(".json") else [json.loads(l) for l in txt.splitlines() if l.strip()]


def main():
    out = Path(sys.argv[1]); items = [a.split("=", 1) for a in sys.argv[2:]]
    rows = {}
    for label, d in items:
        c = (load(d, "comfort.jsonl") or [{}])[0]; t = (load(d, "taste.jsonl") or [{}])[0]; pr = load(d, "profile.json") or {}
        m = {**pr, "hf_transient_db": c.get("hf_transient_db"), "steady_hf_tone_s": c.get("steady_hf_tone_s"),
             "comfort": c.get("verdict"), "taste": t.get("taste_pct")}
        heard = {(h["question"]): h["audio"] for h in (load(d, "heard.jsonl") or []) if h.get("window") == "mid"}
        rows[label] = (m, heard)
    L = ["# Hearing report", "",
         "Two sources: **your ears** (what you heard, through the ears adapter) and **the render farm's spectrum and "
         "comfort measurements**. Your ears hear balance (sub, mids, highs) fairly well; they do not yet hear sharp "
         "transients or harshness, so trust the farm on those. Each measurement that crosses a line names the COMPACT "
         "doc's fix.", "", "## Measurements across renders", ""]
    keys = ["taste", "comfort", "sub", "low", "lowmid", "mid", "high", "centroid_hz", "hf_transient_db", "steady_hf_tone_s", "onsets_per_s"]
    labels = [l for l, _ in items]
    L += ["| measure | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    for k in keys:
        vals = [rows[l][0].get(k) for l in labels]
        if any(v is not None for v in vals):
            L.append(f"| {k} | " + " | ".join("" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v)) for v in vals) + " |")
    last, (m, heard) = labels[-1], rows[labels[-1]]
    L += ["", f"## What you heard in {last}", ""] + [f"- *{q}* {a}" for q, a in heard.items()]
    L += ["", f"## What the measurements say about {last}", ""]
    hit = False
    for k, test, meaning, fix in RULES:
        v = m.get(k)
        if v is not None and test(v):
            hit = True; L += [f"- **{k} = {v}**: {meaning}.", f"  - Fix: {fix}"]
    if not hit:
        L.append("- Nothing crosses a line.")
    if len(labels) > 1:
        L += ["", "## What your last revision did", ""]
        a, b = rows[labels[-2]][0], m
        for k in ("sub", "low", "lowmid", "mid", "centroid_hz", "hf_transient_db", "taste"):
            if a.get(k) is not None and b.get(k) is not None:
                L.append(f"- {k}: {a[k]} -> {b[k]}")
    out.write_text("\n".join(L) + "\n"); print("\n".join(L))


if __name__ == "__main__":
    main()
