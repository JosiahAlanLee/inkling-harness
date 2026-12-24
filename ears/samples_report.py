#!/usr/bin/env python3
"""SAMPLES.md for a compose job: each sample's measurements (PC samples.jsonl) + what Inkling heard (heard.jsonl).

    samples_report.py PACK_DIR OUT.md
"""
import json, sys
from pathlib import Path

P, out = Path(sys.argv[1]), Path(sys.argv[2])
meta = [json.loads(l) for l in open(P / "samples.jsonl")]
heard = {}
for h in (json.loads(l) for l in open(P / "heard.jsonl")):
    heard.setdefault(h["track"], []).append((h["question"], h["audio"]))
L = ["# The sample pack, as you heard it", "",
     "You listened to every sample before composing. For each: the render farm's measurements, then what you heard. "
     "Your ears are good on balance (sub, mids, highs) and broad character; trust the measurements for pitch, "
     "decay and transients.", ""]
for m in meta:
    name = Path(m["file"]).stem
    keys = ["kind", "source", "frames", "sample_rate", "bars", "bpm", "root_hz", "midi", "decay_ms", "peak_dbfs",
            "sub", "low", "lowmid", "high", "air", "centroid_hz"]
    L += [f"## {m['file']}", "", "- " + ", ".join(f"{k} {m[k]}" for k in keys if m.get(k) is not None)]
    L += [f"- *{q}* {a}" for q, a in heard.get(name, heard.get(m["file"], []))] + [""]
out.write_text("\n".join(L) + "\n"); print(f"{len(meta)} samples -> {out}")
