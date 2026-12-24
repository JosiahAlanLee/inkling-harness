#!/usr/bin/env python3
"""Ears v3 eval: engineer answers on held-out mix windows (whole tracks never trained on), audio vs another window's audio.

    v3_eval.py FEATURES_DIR ADAPTER_DIR OUT_DIR [--n 40]     (inside gpu_turn.sh, oMLX python)

Each answer is reduced to a category with the same phrases the labels use (harsh yes/no, low end, highs, dynamics,
distortion), and compared with the label. Chance is the majority class, reported alongside.
"""
import argparse, json, os, random, sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from adapter import END, Prompter, embed_with_audio, make_adapter

CLASSES = {
    "eng_harsh": [("yes", "yes"), ("no", "no")],
    "eng_dist": [("yes", "yes"), ("no", "no")],
    "eng_dyn": [("over-compressed", "crushed"), ("crushed", "crushed"), ("natural", "natural"), ("punch", "natural")],
    "eng_low": [("boomy", "boomy"), ("too much", "boomy"), ("thin", "thin"), ("sub dominates", "sub"), ("solid", "ok")],
    "eng_top": [("narrow peak", "peak"), ("resonance", "peak"), ("too bright", "bright"), ("muffled", "dull"),
                ("dull", "dull"), ("dark", "dark"), ("balanced", "ok")],
}


def cls(kind, text):
    t = text.lower().strip()
    for key, c in CLASSES[kind]:
        if t.startswith(key) or (kind not in ("eng_harsh", "eng_dist") and key in t):
            return c
    return "other"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("feat"); ap.add_argument("adapter"); ap.add_argument("out")
    ap.add_argument("--n", type=int, default=40); a = ap.parse_args()
    import mlx.core as mx
    from mlx_lm.generate import generate_step
    from mlx_lm.sample_utils import make_sampler
    import ears_core as ec
    F, A, O = Path(a.feat), Path(a.adapter), Path(a.out); O.mkdir(parents=True, exist_ok=True)
    X = {p.stem[2:]: np.load(p, mmap_mode="r") for p in F.glob("X_*.npy")}
    z = np.load(A / "mert_norm.npz"); mu, sd = z["mu"], z["sd"]
    model, tok = ec.load(); P = Prompter(tok)
    ad = make_adapter(); ad.load_weights(str(A / "adapter.safetensors"))
    sampler = make_sampler(temp=0.0)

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

    va = [json.loads(l) for l in open(F / "qa_mix.jsonl")]
    va = [r for r in va if r["split"] == "valid" and r["kind"] in CLASSES and r["source"] == "mix"]
    rng = random.Random(0); res = []
    rows_all = sorted({r["row"] for r in va})
    for kind in CLASSES:
        ks = [r for r in va if r["kind"] == kind]
        for r in rng.sample(ks, min(a.n, len(ks))):
            other = rng.choice([x for x in rows_all if x != r["row"]])
            res.append({**r, "audio": ask(r["question"], "mix", r["row"]), "shuffled": ask(r["question"], "mix", other)})
        print(f"[v3-eval] {kind} done", flush=True)
    with open(O / "eng_examples.jsonl", "w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in res)
    L = ["# Ears v3: engineer answers on held-out tracks", "",
         "Held-out tracks (never trained on): " + ", ".join(sorted({'salt_furnace r1', 'breakvault r1', 'ink03 run1', 'ink06 run1'})), "",
         "| question | n | accuracy, real audio | accuracy, other window's audio | majority-class baseline |", "|---|---|---|---|---|"]
    for kind in CLASSES:
        rs = [r for r in res if r["kind"] == kind]
        lab = [cls(kind, r["answer"]) for r in rs]
        acc = np.mean([cls(kind, r["audio"]) == l for r, l in zip(rs, lab)])
        acs = np.mean([cls(kind, r["shuffled"]) == l for r, l in zip(rs, lab)])
        maj = Counter(lab).most_common(1)[0][1] / len(lab)
        L.append(f"| {kind[4:]} | {len(rs)} | {acc:.2f} | {acs:.2f} | {maj:.2f} |")
    L += ["", "## Examples (label -> heard)", ""]
    for r in [r for r in res if r["kind"] in ("eng_harsh", "eng_top")][:12]:
        L.append(f"- *{r['question']}* label: {r['answer']} | heard: {r['audio']}")
    (O / "eng_report.md").write_text("\n".join(L) + "\n"); print("\n".join(L))


if __name__ == "__main__":
    main()
