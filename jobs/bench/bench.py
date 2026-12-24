"""Inkling regression bench: run fixed jobs through a runner version, grade them independently, log numbers.

    python bench.py LABEL [--runner PATH] [--jobs wall,lint,paper] [--reps 1] [--max-rounds 60] [--minutes 60]
                          [--extra "--flag value ..."]

One job at a time (never concurrent: overlapping requests on this Mac can panic the GPU driver).
Each run gets a fresh copy of templates/<job> in runs/LABEL/<job>-rN. Results go to results.jsonl:
graded score, runner state, rounds, generated tokens, wall minutes, tokens before the first file write, tok/s.
"""
import json, shlex, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).parent
PY = str(Path.home() / "inkling-search/jobs/.venv/bin/python")
sys.path.insert(0, str(HERE / "grade"))
from grade import grade  # noqa: E402


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def first_write_tokens(log):
    toks = 0
    for line in log.read_text().splitlines():
        r = json.loads(line)
        if r.get("event") == "assistant":
            toks += r.get("eval_count") or 0
            if any(c.get("name") in ("write_file", "replace_in_file") for c in r.get("tool_calls") or []):
                return toks
    return None


def main():
    label = sys.argv[1]
    runner = arg("--runner", str(Path.home() / "inkling-search/jobs/run_job.py"))
    jobs = arg("--jobs", "wall,lint,paper").split(",")
    reps = int(arg("--reps", "1"))
    extra = shlex.split(arg("--extra", ""))
    base = HERE / "runs" / label
    base.mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "runs" / "AGENTS.md", base / "AGENTS.md")
    for rep in range(1, reps + 1):
        for j in jobs:
            tname = f"inkling-{j}" if (HERE / "templates" / f"inkling-{j}").exists() else j
            d = base / f"{tname}-r{rep}"
            meta = d / ".inkling" if (HERE / "templates" / tname / ".inkling").exists() else d
            if (meta / "STATUS.json").exists() and json.loads((meta / "STATUS.json").read_text()).get("finished"):
                continue  # resumable
            shutil.rmtree(d, ignore_errors=True)
            shutil.copytree(HERE / "templates" / tname, d, symlinks=True)
            t0 = time.time()
            with open(d.parent / f"{d.name}.out", "w") as out:
                subprocess.run([PY, "-u", runner, str(d), "--max-rounds", arg("--max-rounds", "60"),
                                "--minutes", arg("--minutes", "60"), *extra], stdout=out, stderr=subprocess.STDOUT)
            mins = round((time.time() - t0) / 60, 1)
            st = json.loads((meta / "STATUS.json").read_text())
            g = grade(d)
            row = {"label": label, "job": j, "rep": rep, "score": g.get("score"), "ok": g.get("ok"), "grade": g,
                   "state": st.get("state"), "error": st.get("error"), "rounds": st.get("rounds"),
                   "gen_tokens": st.get("gen_tokens"), "minutes": mins, "tok_per_s": st.get("tok_per_s"),
                   "tokens_to_first_write": first_write_tokens(meta / "INKLING-LOG.jsonl"),
                   "checks_run": st.get("checks_run")}
            print(json.dumps(row), flush=True)
            with open(HERE / "results.jsonl", "a") as f:
                f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
