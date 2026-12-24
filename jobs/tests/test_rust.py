import json, shutil, sys, tempfile, subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run_job
def call(name, **args): return {"function": {"name": name, "arguments": args}}
root = Path(tempfile.mkdtemp()) / "leviathan-test"; (root / ".inkling").mkdir(parents=True); (root / "src").mkdir()
(root / ".inkling/BRIEF.md").write_text("add tests"); (root / "Cargo.toml").write_text("[package]"); (root / "AGENTS.md").write_text("rules")
(root / "src/lib.rs").write_text("fn a(){}\n#[cfg(test)]\nmod tests {}\n")
subprocess.run(["git", "init", "-q"], cwd=root)
script = iter([[call("replace_in_file", path="src/lib.rs", old="mod tests {}", new="mod tests { #[test] fn t(){} }")],
               [call("run_check")], [call("list_files")], [call("list_files")], [call("list_files")],
               [call("write_file", path=".inkling/NOTES.md", content="rust notes")], [call("finish", summary="ok")]])
def fake_chat(m, tools, think, temperature=None):
    try: c = next(script)
    except StopIteration: c = [call("list_files")]
    return {"message": {"content": "", "tool_calls": c}, "eval_count": 1, "eval_duration": 1}
def fake_check(self):
    self.status["checks_run"] += 1; self.status["last_check_ok"] = True; return "GATE PASSED"
run_job.chat = fake_chat; run_job.Job.run_check = fake_check
sys.argv = ["run_job.py", str(root), "--max-rounds", "30"]; run_job.main()
st = json.load(open(root / ".inkling/STATUS.json")); ev = [json.loads(l)["event"] for l in open(root / ".inkling/INKLING-LOG.jsonl")]
assert st["state"] == "done" and (root / ".inkling/NOTES.md").read_text() == "rust notes" and "wrapup" in ev, (st, ev)
print("PASS rust layout: wrap-up and .inkling/NOTES.md", st["rounds"], st["state"])
shutil.rmtree(root.parent)
