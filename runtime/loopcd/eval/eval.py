"""A/B evaluation of LoopCD on Inkling 2 Mini through whatever Ollama is on 127.0.0.1:11434.

    python eval.py CONFIG_NAME [--qa 300] [--he 164]

Writes results/CONFIG_NAME.jsonl (one line per item) and prints a summary.
Greedy decoding (temperature 0), thinking off, so configs differ only by the decoder.

SimpleQA is scored like AA-Omniscience: correct +1, wrong -1, abstain 0
(index = 100 * (correct - wrong) / n). Grading is automatic string matching, so it is
noisy in absolute terms but identical across configs.
HumanEval completions run against the official tests in sandbox-exec with no network.
"""
import csv, gzip, json, random, re, subprocess, sys, tempfile, time, unicodedata, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
OLLAMA = "http://127.0.0.1:11434"
MODEL = "inkling-2-mini"
SANDBOX = "(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (subpath \"/private/var/folders\") (subpath \"/private/tmp\") (literal \"/dev/null\"))"


def chat(prompt, max_tokens):
    body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False, "think": "none",
            "keep_alive": "30m", "options": {"temperature": 0, "num_ctx": 4096, "num_predict": max_tokens, "seed": 1}}
    req = urllib.request.Request(f"{OLLAMA}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        d = json.load(r)
    return d["message"]["content"], d.get("eval_count", 0), d.get("eval_duration", 0) / 1e9


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(the|a|an)\b", " ", s)
    return " ".join(re.sub(r"[^a-z0-9.]", " ", s).split())


ABSTAIN = re.compile(r"\b(i don.?t know|not sure|unsure|cannot (determine|verify|confirm)|no reliable|unknown)\b", re.I)


def grade_qa(answer, gold):
    if ABSTAIN.search(answer) and len(answer) < 300:
        return "abstain"
    a, g = norm(answer), norm(gold)
    if not g:
        return "wrong"
    if g in a:
        return "correct"
    gt = [t for t in g.split() if len(t) > 1 or t.isdigit()]
    nums = [t for t in gt if re.fullmatch(r"[0-9.]+", t)]
    at = set(a.split())
    if nums and not all(n in at for n in nums):
        return "wrong"
    if gt and sum(t in at for t in gt) / len(gt) >= 0.6:
        return "correct"
    return "wrong"


DONE = {}  # (task, i) -> recorded row, filled from an earlier partial run


def run_qa(n, out):
    rows = list(csv.DictReader(open(HERE / "data/simple_qa_test_set.csv")))
    random.Random(2185).shuffle(rows)
    stats = {"correct": 0, "wrong": 0, "abstain": 0}
    for i, r in enumerate(rows[:n]):
        if ("qa", i) in DONE:
            stats[DONE["qa", i]["grade"]] += 1
            continue
        prompt = ("Answer the question with just the answer, in a few words. Do not search; answer from memory. "
                  "If you are not confident you know the answer, reply exactly: I don't know.\n\nQuestion: " + r["problem"])
        ans, toks, secs = chat(prompt, 512)
        g = grade_qa(ans, r["answer"])
        stats[g] += 1
        out.write(json.dumps({"task": "qa", "i": i, "q": r["problem"], "gold": r["answer"], "answer": ans,
                              "grade": g, "tokens": toks, "secs": secs}) + "\n")
        out.flush()
    return stats


def extract_code(text, entry):
    blocks = re.findall(r"```(?:python|py)?\n(.*?)```", text, re.S)
    for b in blocks:
        if f"def {entry}" in b:
            return b
    return blocks[0] if blocks else text


def run_humaneval(n, out):
    probs = [json.loads(l) for l in gzip.open(HERE / "data/HumanEval.jsonl.gz", "rt")][:n]
    passed = 0
    for i, p in enumerate(probs):
        if ("humaneval", i) in DONE:
            passed += DONE["humaneval", i]["pass"]
            continue
        prompt = ("Complete this Python function. Reply with the complete function (including the signature and any "
                  "imports it needs) in one ```python code block, and nothing else.\n\n```python\n" + p["prompt"] + "```")
        ans, toks, secs = chat(prompt, 2048)
        code = extract_code(ans, p["entry_point"])
        prog = p["prompt"] + "\n    pass\n\n" + code + "\n\n" + p["test"] + f"\n\ncheck({p['entry_point']})\n"
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write(prog)
        try:
            r = subprocess.run(["sandbox-exec", "-p", SANDBOX, sys.executable, "-I", f.name],
                               capture_output=True, text=True, timeout=20)
            ok = r.returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        Path(f.name).unlink(missing_ok=True)
        passed += ok
        out.write(json.dumps({"task": "humaneval", "i": i, "id": p["task_id"], "pass": ok, "completion": ans,
                              "tokens": toks, "secs": secs}) + "\n")
        out.flush()
    return passed, len(probs)


def main():
    name = sys.argv[1]
    nqa = int(sys.argv[sys.argv.index("--qa") + 1]) if "--qa" in sys.argv else 300
    nhe = int(sys.argv[sys.argv.index("--he") + 1]) if "--he" in sys.argv else 164
    (HERE / "results").mkdir(exist_ok=True)
    t0 = time.time()
    path = HERE / f"results/{name}.jsonl"
    if path.exists():
        for l in open(path):
            if l.strip():
                r = json.loads(l)
                DONE[r["task"], r["i"]] = r
        if DONE:
            print(f"resuming {name}: {len(DONE)} items already done", flush=True)
    with open(path, "a") as out:
        qa = run_qa(nqa, out) if nqa else None
        he = run_humaneval(nhe, out) if nhe else None
    rows = [json.loads(l) for l in open(HERE / f"results/{name}.jsonl")]
    toks, secs = sum(r["tokens"] for r in rows), sum(r["secs"] for r in rows)
    summary = {"config": name, "minutes": round((time.time() - t0) / 60, 1), "tok_per_s": round(toks / secs, 1) if secs else None}
    if qa:
        n = sum(qa.values())
        summary.update(qa_n=n, **{f"qa_{k}": v for k, v in qa.items()},
                       qa_index=round(100 * (qa["correct"] - qa["wrong"]) / n, 1),
                       qa_non_hallucination=round(100 * (1 - qa["wrong"] / max(1, qa["wrong"] + qa["abstain"])), 1))
    if he:
        summary.update(humaneval_pass1=round(100 * he[0] / he[1], 1), humaneval_n=he[1])
    print(json.dumps(summary))
    with open(HERE / "results/summary.jsonl", "a") as f:
        f.write(json.dumps(summary) + "\n")


if __name__ == "__main__":
    main()
