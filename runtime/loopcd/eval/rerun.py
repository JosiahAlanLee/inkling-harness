"""Re-ask the SimpleQA items a config left empty (hidden reasoning used the whole 512-token budget).

    python rerun.py CONFIG_NAME

The same rule applies to every config: any empty QA answer is asked again with a system prompt that
requires a visible final answer, and a 2048-token budget. "I don't know" is still allowed, so the
abstention metric still means something. Writes results/CONFIG-rerun.jsonl and appends a merged
summary (original answers, with empty ones replaced by the re-asked answers) to results/summary.jsonl.
"""
import json, sys, urllib.request
from pathlib import Path
from eval import OLLAMA, MODEL, grade_qa

HERE = Path(__file__).parent
SYSTEM = ("You must always end your reply with a visible final answer. Keep any reasoning short. "
          "Never reply with nothing. If you are not confident, the final answer is exactly: I don't know.")


def chat(prompt, max_tokens):
    body = {"model": MODEL, "stream": False, "think": "none", "keep_alive": "30m",
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": max_tokens, "seed": 1}}
    req = urllib.request.Request(f"{OLLAMA}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        d = json.load(r)
    return d["message"]["content"], d.get("eval_count", 0), d.get("eval_duration", 0) / 1e9


def main():
    name = sys.argv[1]
    rows = [json.loads(l) for l in open(HERE / f"results/{name}.jsonl")]
    qa = [r for r in rows if r["task"] == "qa"]
    redo = {}
    with open(HERE / f"results/{name}-rerun.jsonl", "w") as out:
        for r in qa:
            if r["answer"].strip():
                continue
            prompt = ("Answer the question with just the answer, in a few words. Do not search; answer from memory. "
                      "If you are not confident you know the answer, reply exactly: I don't know.\n\nQuestion: " + r["q"])
            ans, toks, secs = chat(prompt, 2048)
            g = grade_qa(ans, r["gold"]) if ans.strip() else "empty"
            redo[r["i"]] = g
            out.write(json.dumps({**r, "answer": ans, "grade": g, "tokens": toks, "secs": secs}) + "\n")
            out.flush()
    stats = {"correct": 0, "wrong": 0, "abstain": 0, "empty": 0}
    for r in qa:
        stats[redo.get(r["i"], r["grade"])] += 1
    n = len(qa)
    wrong_all = stats["wrong"] + stats["empty"]  # an answer that is still empty counts as wrong, as before
    summary = {"config": f"{name}+rerun", "reasked": len(redo), "still_empty": stats["empty"], "qa_n": n,
               **{f"qa_{k}": v for k, v in stats.items()},
               "qa_index": round(100 * (stats["correct"] - wrong_all) / n, 1),
               "qa_non_hallucination": round(100 * (1 - wrong_all / max(1, wrong_all + stats["abstain"])), 1)}
    print(json.dumps(summary))
    with open(HERE / "results/summary.jsonl", "a") as f:
        f.write(json.dumps(summary) + "\n")


if __name__ == "__main__":
    main()
