"""Offline tests for run_job.py: scripted model turns, fake check. No Ollama calls."""
import json, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run_job

def call(name, **args): return {"function": {"name": name, "arguments": args}}

def run(script, check_results, extra_args=()):
    root = Path(tempfile.mkdtemp()) / "inkling-paper-test"
    root.mkdir(); (root / "BRIEF.md").write_text("Make src/x.py. Also NOTES.md.")
    turns = iter(script); checks = iter(check_results); seen_specs = []
    def fake_chat(messages, tools, think, temperature=None):
        seen_specs.append(sorted(t["function"]["name"] if "function" in t else t["name"] for t in tools))
        try: calls = next(turns)
        except StopIteration: calls = [call("list_files")]
        return {"message": {"content": "", "tool_calls": calls}, "eval_count": 1, "eval_duration": 1}
    def fake_check(self):
        self.status["checks_run"] += 1
        try: ok = next(checks)
        except StopIteration: ok = True
        self.status["last_check_ok"] = ok; return "ALL CHECKS PASS" if ok else "FAIL"
    run_job.chat = fake_chat; run_job.Job.run_check = fake_check
    sys.argv = ["run_job.py", str(root), "--max-rounds", "30", "--no-auto-check"] + list(extra_args)  # scripted check order assumes no auto-check (covered in test_v2.py)
    run_job.main()
    st = json.load(open(root / "STATUS.json")); notes = (root / "NOTES.md").read_text() if (root / "NOTES.md").exists() else ""
    log = [json.loads(l) for l in open(root / "INKLING-LOG.jsonl")]
    shutil.rmtree(root.parent)
    return st, notes, log, seen_specs

W = lambda p, c="x": call("write_file", path=p, content=c)
results = {}

# A: passes, then idles forever -> wrap-up at pass+3, auto-finish after grace, state done
st, notes, log, specs = run([[W("src/x.py")], [call("run_check")]], [True])
ev = [e["event"] for e in log]
assert "wrapup" in ev and "auto_finish" in ev, ev
assert st["state"] == "done" and st.get("auto_finished"), st
assert specs[-1] == ["finish", "write_file"], specs[-1]
assert "final check passes; model did not finish" in notes
results["A pass then idle -> auto-finished done"] = (st["rounds"], st["state"])

# B: passes, idles, then writes NOTES and finishes when asked -> done, model's notes kept
script = [[W("src/x.py")], [call("run_check")], [call("list_files")], [call("list_files")], [call("list_files")],
          [W("NOTES.md", "my notes")], [call("finish", summary="done")]]
st, notes, log, specs = run(script, [True])
assert st["state"] == "done" and not st.get("auto_finished") and notes == "my notes", (st, notes)
results["B wrap-up obeyed -> done with model notes"] = (st["rounds"], st["state"])

# C: during wrap-up, a code write is refused and does not reset the pass
script = [[W("src/x.py")], [call("run_check")], [call("list_files")], [call("list_files")], [call("list_files")],
          [W("src/x.py", "broken")], [W("NOTES.md", "n")], [call("finish", summary="s")]]
st, notes, log, specs = run(script, [True])
refused = [e for e in log if e.get("event") == "tool" and e.get("result", "").startswith("Refused")]
assert refused and st["state"] == "done", (st, refused)
results["C code write refused during wrap-up"] = (len(refused), st["state"])

# D: pass, then a code edit before wrap-up -> pass cleared, no wrap-up until it passes again
script = [[W("src/x.py")], [call("run_check")], [W("src/x.py", "v2")], [call("list_files")], [call("list_files")],
          [call("list_files")], [call("list_files")]]
st, notes, log, specs = run(script, [True, False, False])
assert "wrapup" not in [e["event"] for e in log], [e["event"] for e in log]
assert st["state"] == "failed", st  # final check fails (second result False)
results["D edit after pass clears it; failing final -> failed"] = (st["rounds"], st["state"])

# E: never writes anything; final check would pass on inputs alone -> still failed (no empty successes)
st, notes, log, specs = run([], [True], ["--max-rounds", "5"])
assert st["state"] == "failed", st
results["E nothing written -> failed even if check passes"] = (st["rounds"], st["state"])

# F: runner files hidden from list_files and read_file
root = Path(tempfile.mkdtemp()) / "inkling-paper-hide"; root.mkdir(); (root / "BRIEF.md").write_text("b")
job = run_job.Job(root, "medium")
assert "STATUS.json" not in job.list_files() and "INKLING-LOG" not in job.list_files(), job.list_files()
assert "belongs to the runner" in job.read_file("STATUS.json")
shutil.rmtree(root.parent)
results["F runner files hidden"] = "ok"

for k, v in results.items(): print("PASS", k, v)
