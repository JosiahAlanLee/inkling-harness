"""Measure where Inkling's memory goes as the prompt grows. Read-only: no engine changes.

    python measure_mem.py [--sizes 1000,4000,8000,12000,16000,20000,24000]

For each prompt size, sends ONE request (num_predict 1, num_ctx 32768) to the Ollama on 127.0.0.1:11434
and samples the runner process's phys_footprint (unified memory, includes Metal buffers) every ~0.4 s
with `footprint`. Records memory before the request, the peak during prefill, and what stays after.
Each prompt starts with a unique nonce so the prefix cache cannot reuse earlier prompts.
Compare growth against the config estimate for the attention (KV) cache: 8 full-attention layer
visits x 2 (K,V) x 8 KV heads x 128 dims x 2 bytes = 32 KiB per token (sliding layers cap at 1024 tokens).
Stops early on an HTTP error (out of memory) instead of pushing further.
"""
import csv, json, re, subprocess, sys, threading, time, urllib.request, uuid
from pathlib import Path

HERE = Path(__file__).parent
OLLAMA = "http://127.0.0.1:11434"
KV_EST_PER_TOKEN = 8 * 2 * 8 * 128 * 2


def runner_pid():
    out = subprocess.run(["pgrep", "-f", "ollama runner"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def footprint(pid):
    out = subprocess.run(["footprint", "-p", str(pid), "-f", "bytes"], capture_output=True, text=True).stdout
    m = re.search(r"Footprint:\s*(\d+) B", out)
    return round(int(m.group(1)) / 2**20) if m else None  # MiB


def request(prompt):
    body = {"model": "inkling-2-mini", "stream": False, "think": "none", "keep_alive": "30m",
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": 32768, "num_predict": 1}}
    req = urllib.request.Request(f"{OLLAMA}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.load(r)


def main():
    label = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else "unlabelled"
    sizes = [int(x) for x in (sys.argv[sys.argv.index("--sizes") + 1] if "--sizes" in sys.argv
                              else "1000,4000,8000,12000,16000,20000,24000").split(",")]
    text = " ".join(r["problem"] + " " + r["answer"] for r in csv.DictReader(open(HERE / "data/simple_qa_test_set.csv")))
    request("Say OK.")  # load the model
    pid = runner_pid()
    results = []
    for n in sizes:
        chars = int(n * 4.2)  # ~4.2 chars per token for this English text; actual count comes back from Ollama
        prompt = f"[{uuid.uuid4()}] Reply with OK.\n\n" + text[:chars]
        before = footprint(pid)
        peak = [before or 0]
        stop = threading.Event()

        def sample():
            while not stop.is_set():
                v = footprint(pid)
                if v:
                    peak[0] = max(peak[0], v)
                time.sleep(0.4)

        t = threading.Thread(target=sample)
        t.start()
        t0 = time.time()
        try:
            d = request(prompt)
            err = None
        except Exception as e:
            d, err = {}, str(e)
        stop.set()
        t.join()
        after = footprint(pid)
        row = {"label": label, "target_tokens": n, "prompt_tokens": d.get("prompt_eval_count"), "secs": round(time.time() - t0, 1),
               "before_mib": before, "peak_mib": round(peak[0]), "after_mib": after,
               "kv_estimate_mib": round((d.get("prompt_eval_count") or n) * KV_EST_PER_TOKEN / 2**20), "error": err}
        results.append(row)
        print(json.dumps(row), flush=True)
        if err:
            break
        pid = runner_pid() or pid
    with open(HERE / "results/memory.jsonl", "a") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
