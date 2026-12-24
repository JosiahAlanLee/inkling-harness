#!/usr/bin/env python3
"""Ears v4 eval: v3 against v4 on practice takes from machines neither trained on, plus a check on real music.

    v4_eval.py DATA_DIR OUT_DIR ADAPTER_DIR [ADAPTER_DIR ...] [--n 40]     (inside gpu_turn.sh, oMLX python)

1. Questions (low end, highs, busyness, attacks, sides) on held-out takes: each answer is reduced to a category and
   compared with the measured one, with the take's own audio and with another held-out take's audio. Chance is the
   commonest category.
2. "Describe this sound in one sentence." on held-out takes, the question the practice room asks: how often the words
   speak of heavy low end, by measured low end, and of brightness, by measured highs.
3. "Describe this music in one sentence." on held-out real tracks, to see whether practice wording leaks into real music.
"""
import argparse, json, os, random, re, sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from adapter import END, Prompter, embed_with_audio, make_adapter
from v4_data import low, top

CLASSES = {
    "p_low": [("sub-heavy", "sub"), ("sub dominates", "sub"), ("almost none", "none"), ("no low", "none"),
              ("no bass", "none"), ("light", "light"), ("full", "full"), ("solid", "full")],
    "p_top": [("dark", "dark"), ("dull", "dark"), ("muffled", "dark"), ("balanced", "balanced"), ("bright", "bright"),
              ("fizzy", "bright")],
    "p_busy": [("sparse", "sparse"), ("steady", "steady"), ("busy", "busy")],
    "p_attack": [("sharp", "sharp"), ("soft", "soft")],
    "p_side": [("very little", "faint"), ("almost mono", "faint"), ("faint", "faint"), ("some", "some"),
               ("modest", "some"), ("wide", "wide")],
}
# "low end" alone is not a heavy claim ("a light low end", "almost no low end").
LOW_WORDS = re.compile(r"\b(sub|bass|deep|boom|rumbl|heavy low|full,? (solid )?low[- ]end|solid low[- ]end)", re.I)
BRIGHT_WORDS = re.compile(r"\b(bright|crisp|airy|sparkl|shimmer|sizzl|fizz|glassy|metallic)", re.I)
TEMPLATE = re.compile(r"groove of drums and synth|\bsynth part\b|drum pattern with", re.I)


def cls(kind, text):
    t = text.lower()
    hits = [(t.find(k), c) for k, c in CLASSES[kind] if k in t]
    return min(hits)[1] if hits else "other"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("data"); ap.add_argument("out"); ap.add_argument("adapters", nargs="+")
    ap.add_argument("--n", type=int, default=40); a = ap.parse_args()
    import mlx.core as mx
    from mlx_lm.generate import generate_step
    from mlx_lm.sample_utils import make_sampler
    import ears_core as ec
    D, O = Path(a.data), Path(a.out); O.mkdir(parents=True, exist_ok=True)
    X = {p.stem[2:]: np.load(p, mmap_mode="r") for p in D.glob("X_*.npy")}
    model, tok = ec.load(); P = Prompter(tok); sampler = make_sampler(temp=0.0)
    qa = [json.loads(l) for l in open(D / "qa_practice.jsonl")]
    va = [r for r in qa if r["split"] == "valid"]
    meta = [json.loads(l) for l in open(D / "practice_rows.jsonl")]
    held = [m for m in meta if m["split"] == "valid"]
    mix = sorted({r["row"] for r in (json.loads(l) for l in open(D / "qa_v3keep.jsonl"))
                  if r.get("source") == "mix" and r["split"] == "valid"})
    rng = random.Random(0)
    picks = {k: rng.sample([r for r in va if r["kind"] == k], min(a.n, sum(r["kind"] == k for r in va))) for k in CLASSES}
    others = {src: sorted({r["row"] for r in va if r["source"] == src}) for src in ("practice", "pside")}
    shuf = {(k, i): rng.choice([x for x in others[r["source"]] if x != r["row"]]) for k in picks for i, r in enumerate(picks[k])}
    desc_rows = rng.sample(held, min(2 * a.n, len(held)))
    real_rows = rng.sample(mix, min(20, len(mix)))
    report, results = [], {}
    for A in map(Path, a.adapters):
        z = np.load(A / "mert_norm.npz"); mu, sd = z["mu"], z["sd"]
        ad = make_adapter(); ad.load_weights(str(A / "adapter.safetensors"))

        def ask(q, src, row):
            ids, _, s = P.ids(q)
            x = mx.array(((np.asarray(X[src][row], np.float32) - mu) / sd)[None])
            h = embed_with_audio(model, mx.array(ids)[None], [s], ad(x))[0]
            out = []
            for t, _ in generate_step(mx.array(ids), model, max_tokens=60, sampler=sampler, input_embeddings=h):
                if int(t) in P.end:
                    break
                out.append(int(t))
            return tok.decode(out).split(END)[0].strip()

        res = {"qa": [], "desc": [], "real": []}
        for k, rs in picks.items():
            for i, r in enumerate(rs):
                res["qa"].append({**r, "audio": ask(r["question"], r["source"], r["row"]),
                                  "shuffled": ask(r["question"], r["source"], shuf[(k, i)])})
            print(f"[v4-eval] {A.name} {k} done", flush=True)
        for m in desc_rows:
            res["desc"].append({"take": m["take"], "machines": m["machines"], "low": low(m["profile"])[0],
                                "top": top(m["profile"])[0],
                                "heard": ask("Describe this sound in one sentence.", "practice", m["row"])})
        for row in real_rows:
            res["real"].append({"row": row, "heard": ask("Describe this music in one sentence.", "mix", row)})
        print(f"[v4-eval] {A.name} descriptions done", flush=True)
        results[A.name] = res
        (O / f"{A.name}_answers.json").write_text(json.dumps(res, indent=1))

    names = list(results)
    L = ["# Ears v4 against v3", "",
         f"Held-out machines (no take using them was trained on): {', '.join(sorted({x for m in held for x in m['machines']} - {x for m in meta if m['split'] == 'train' for x in m['machines']}))}.",
         f"{len(held)} held-out distinct etudes. Greedy decoding, the training prompt (no take label).", "",
         "## 1. Questions on held-out takes", "",
         "Share of answers in the measured category. 'other audio' gives the model another held-out take's sound instead.", "",
         "| question | n | chance (commonest) | " + " | ".join(f"{n}, own audio | {n}, other audio" for n in names) + " |",
         "|---|---|---|" + "---|---|" * len(names)]
    for k in CLASSES:
        rs = picks[k]
        if not rs:
            continue
        lab = [r["cls"] for r in rs]
        maj = Counter(lab).most_common(1)[0][1] / len(lab)
        cells = []
        for n in names:
            got = [r for r in results[n]["qa"] if r["kind"] == k]
            cells += [f"{np.mean([cls(k, r['audio']) == r['cls'] for r in got]):.2f}",
                      f"{np.mean([cls(k, r['shuffled']) == r['cls'] for r in got]):.2f}"]
        L.append(f"| {k[2:]} | {len(rs)} | {maj:.2f} | " + " | ".join(cells) + " |")
    L += ["", "## 2. One-sentence descriptions of held-out takes (the practice room's question)", "",
          "Share of descriptions that speak of heavy low end (sub, bass, deep, boom, rumble), by measured low end; and of "
          "brightness (bright, crisp, airy, shimmer, fizz...), by measured highs. Good ears: low where the measure is low.", "",
          "| measured | n | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for field, words, groups in (("low", LOW_WORDS, ("none", "light", "full", "sub")), ("top", BRIGHT_WORDS, ("dark", "balanced", "bright"))):
        for g in groups:
            rows = {n: [d for d in results[n]["desc"] if d[field] == g] for n in names}
            if rows[names[0]]:
                L.append(f"| {field} {g} | {len(rows[names[0]])} | " +
                         " | ".join(f"{np.mean([bool(words.search(d['heard'])) for d in rows[n]]):.2f}" for n in names) + " |")
    L += ["", "## 3. Real music (held-out mix windows): does practice wording leak in?", "",
          "| adapter | descriptions | with practice wording |", "|---|---|---|"]
    for n in names:
        rr = results[n]["real"]
        L.append(f"| {n} | {len(rr)} | {sum(bool(TEMPLATE.search(r['heard'])) for r in rr)} |")
    L += ["", "## Examples", ""]
    for d0 in results[names[0]]["desc"][:8]:
        L.append(f"- take {d0['take']} ({', '.join(d0['machines'])}; measured low {d0['low']}, highs {d0['top']}): " +
                 " / ".join(f"{n}: \"{next(d for d in results[n]['desc'] if d['take'] == d0['take'])['heard']}\"" for n in names))
    L += [""] + [f"- real {r0['row']}: " + " / ".join(f"{n}: \"{next(r for r in results[n]['real'] if r['row'] == r0['row'])['heard']}\"" for n in names)
                 for r0 in results[names[0]]["real"][:4]]
    (O / "REPORT-v4-eval.md").write_text("\n".join(L) + "\n"); print("\n".join(L))


if __name__ == "__main__":
    main()
