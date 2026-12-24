"""Offline tests for the v2 runner features. No Ollama calls.

    RUNNER=/path/to/runner.py .venv/bin/python tests/test_v2.py
"""
import base64, importlib.util, json, os, shutil, sys, tempfile
from pathlib import Path

RUNNER = os.environ.get("RUNNER", str(Path(__file__).resolve().parent.parent / "run_job.py"))
spec = importlib.util.spec_from_file_location("rj", RUNNER)
rj = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rj)


def call(name, **args):
    return {"function": {"name": name, "arguments": args}}


W = lambda p, c="x": call("write_file", path=p, content=c)
EMPTY_LENGTH = "LENGTH"


def run(script, check_results, extra_args=(), name="inkling-paper-test", brief="Make src/x.py. Also NOTES.md.",
        fake_check_on=True):
    root = Path(tempfile.mkdtemp()) / name
    root.mkdir()
    (root / "BRIEF.md").write_text(brief)
    turns, checks, seen = iter(script), iter(check_results), []

    def fake_chat(messages, tools, think, temperature=None):
        seen.append({"think": think, "tools": sorted(t["name"] for t in tools), "n": len(messages),
                     "last": messages[-1]})
        try:
            calls = next(turns)
        except StopIteration:
            calls = [call("list_files")]
        if calls == EMPTY_LENGTH:
            return {"message": {"content": "", "thinking": "hmm" * 100}, "eval_count": 12288, "eval_duration": 1,
                    "done_reason": "length"}
        return {"message": {"content": "", "tool_calls": calls}, "eval_count": 1, "eval_duration": 1,
                "done_reason": "stop"}

    def fake_check(self):
        self.status["checks_run"] += 1
        try:
            ok = next(checks)
        except StopIteration:
            ok = True
        self.status["last_check_ok"] = ok
        return "ALL CHECKS PASS" if ok else "FAIL"

    rj.chat = fake_chat
    orig = rj.Job.run_check
    if fake_check_on:
        rj.Job.run_check = fake_check
    sys.argv = ["run_job.py", str(root), "--max-rounds", "30"] + list(extra_args)
    try:
        rj.main()
    finally:
        rj.Job.run_check = orig
    st = json.load(open(root / "STATUS.json"))
    notes = (root / "NOTES.md").read_text() if (root / "NOTES.md").exists() else ""
    log = [json.loads(l) for l in open(root / "INKLING-LOG.jsonl")]
    shutil.rmtree(root.parent)
    return st, notes, log, seen


results = {}

# Old scenarios still hold (auto-check off so the scripted check order is unchanged)
st, *_ = run([[W("src/x.py")], [call("run_check")]], [True], ["--no-auto-check"])
assert st["state"] == "done" and st.get("auto_finished"), st
st, *_ = run([], [True], ["--max-rounds", "5", "--no-auto-check"])
assert st["state"] == "failed", st
results["old: pass->auto-finish, nothing written->failed"] = "ok"

# G: a reply cut off inside thinking is discarded, not treated as the model ending; next rounds think less
st, notes, log, seen = run([EMPTY_LENGTH, [W("src/x.py")], [call("run_check")], [W("NOTES.md", "n")],
                            [call("finish", summary="s")]], [True], ["--no-auto-check"])
assert st["state"] == "done", st
assert any(e["event"] == "think_overflow" for e in log)
assert seen[0]["think"] == "medium" and seen[1]["think"] == "low", [s["think"] for s in seen]
assert "write_file with a complete first version" in seen[1]["last"]["content"]
results["G think overflow recovered, think lowered"] = [s["think"] for s in seen[:3]]

# H: four overflows in a row -> clear error, not 'ended without finish'
st, notes, log, seen = run([EMPTY_LENGTH] * 6, [True], ["--no-auto-check"])
assert st["state"] == "failed" and "thinking used the whole" in st["error"], st
assert [s["think"] for s in seen[:4]] == ["medium", "low", "none", "none"], [s["think"] for s in seen]
results["H repeated overflow -> clear error"] = st["error"]

# I: generic job with a 'Check command:' line runs the real commands in the sandbox
brief = ("Make x.py.\n\n## How it will be checked\nCheck command: `python -m unittest test_x.py` and "
         "`python x.py | diff - fixtures/exp.txt`.\n")
root = Path(tempfile.mkdtemp()) / "inkling-gen"
(root / "fixtures").mkdir(parents=True)
(root / "BRIEF.md").write_text(brief)
(root / "fixtures/exp.txt").write_text("hello\n")
job = rj.Job(root, "medium")
assert job.check_cmds == ["python -m unittest test_x.py", "python x.py | diff - fixtures/exp.txt"], job.check_cmds
(root / "x.py").write_text("def f():\n    return 'hello'\n\nif __name__ == '__main__':\n    print(f())\n")
(root / "test_x.py").write_text("import unittest, x\nclass T(unittest.TestCase):\n    def test_f(self):\n"
                                "        self.assertEqual(x.f(), 'hello')\n")
rep = job.run_check()
assert job.status["last_check_ok"] is True and rep.startswith("ALL CHECKS PASSED"), rep
(root / "x.py").write_text("def f():\n    return 'hullo'\n\nif __name__ == '__main__':\n    print(f())\n")
rep = job.run_check()
assert job.status["last_check_ok"] is False and "FAIL" in rep and "hullo" in rep, rep
(root / "x.py").write_text("import urllib.request\nurllib.request.urlopen('http://example.com', timeout=5)\n")
rep = job.run_check()
assert job.status["last_check_ok"] is False, "network must be blocked"
shutil.rmtree(root.parent)
results["I brief check commands run sandboxed (pass, fail, no network)"] = "ok"

# J: auto-check after an edit: model never calls run_check, the runner does, and wrap-up follows the pass
st, notes, log, seen = run([[W("src/x.py")], [call("list_files")], [call("list_files")], [call("list_files")],
                            [W("NOTES.md", "n")], [call("finish", summary="s")]], [True])
ev = [e["event"] for e in log]
assert "auto_check" in ev and "wrapup" in ev and st["state"] == "done", (ev, st)
assert "I ran the check after your edit" in seen[1]["last"]["content"]
results["J auto-check after edit"] = ev.count("auto_check")

# J2: no auto-check when the model checks in the same round, or for NOTES-only edits
st, notes, log, seen = run([[W("src/x.py"), call("run_check")], [W("NOTES.md", "n")], [call("finish", summary="s")]],
                           [True])
assert "auto_check" not in [e["event"] for e in log], log
results["J2 no duplicate auto-check"] = "ok"

# K: history is passed through untouched while it fits; compaction leaves headroom and is written back
msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "b"}] + \
       [{"role": "tool", "content": "r" * 2000} for _ in range(10)]
assert rj.fit(msgs, 10 ** 6) is msgs
small = rj.fit(msgs, 15000)
assert rj._size(small) <= 15000 * 0.7 and small is not msgs, rj._size(small)
results["K cache-friendly history"] = rj._size(small)

# L: contact sheet for paper jobs
from PIL import Image  # noqa: E402
root = Path(tempfile.mkdtemp()) / "inkling-paper-sheet"
(root / "ref").mkdir(parents=True)
(root / "out").mkdir()
Image.new("RGBA", (320, 240), (200, 190, 160, 255)).save(root / "ref/NRPAGEBG.png")
for i in range(4):
    Image.new("RGBA", (320, 240), (50 * i, 100, 100, 255)).save(root / f"out/NRPAGE_L{i + 1}.png")
b = rj.contact_sheet(root)
im = Image.open(__import__("io").BytesIO(base64.b64decode(b)))
assert im.size == (960, 512), im.size
shutil.rmtree(root.parent)
results["L contact sheet"] = im.size

for k, v in results.items():
    print("PASS", k, v)

# ---- v3 features (skipped on runners without them) ----
if hasattr(rj, "KEEP_THINKING"):
    # M: reasoning of recent turns is kept (trimmed); old turns lose it on compaction
    holder = {}
    def chat_keep(messages, tools, think, temperature=None):
        holder.setdefault("msgs", []).append([dict(m) for m in messages])
        n = len(holder["msgs"])
        calls = [W("src/x.py")] if n == 1 else [call("finish", summary="s")] if n > 2 else [W("NOTES.md", "n")]
        return {"message": {"content": "", "thinking": "T" * 9000, "tool_calls": calls}, "eval_count": 1,
                "eval_duration": 1, "done_reason": "stop"}
    root = Path(tempfile.mkdtemp()) / "inkling-paper-think"; root.mkdir(); (root / "BRIEF.md").write_text("b")
    rj.chat = chat_keep
    orig = rj.Job.run_check
    rj.Job.run_check = lambda self: (self.status.__setitem__("last_check_ok", True), "ok")[1]
    sys.argv = ["run_job.py", str(root), "--no-auto-check"]; rj.main(); rj.Job.run_check = orig
    a_msgs = [m for m in holder["msgs"][1] if m["role"] == "assistant"]
    assert a_msgs and a_msgs[0]["thinking"].startswith("[...] ") and len(a_msgs[0]["thinking"]) == 4006, a_msgs
    old = [{"role": "system", "content": "s"}, {"role": "user", "content": "b"}] + \
          [{"role": "assistant", "content": "", "thinking": "t" * 3000} for _ in range(20)]
    c = rj.compact(old, 6)
    assert "thinking" not in c[3] and "thinking" in c[-1]
    shutil.rmtree(root.parent)
    results["M reasoning kept for recent turns"] = "ok"

    # N: stall breaker after a failing check and 5 rounds of reading
    script = [[W("src/x.py")], [call("run_check")]] + [[call("list_files")]] * 6 + \
             [[W("src/x.py", "fixed")], [call("run_check")], [W("NOTES.md", "n")], [call("finish", summary="s")]]
    st, notes, log, seen = run(script, [False, True], ["--no-auto-check"])
    ev = [e["event"] for e in log]
    assert "stall_break" in ev, ev
    i = next(k for k, s_ in enumerate(seen) if "switched off" in str(s_["last"].get("content", "")))
    assert "list_files" not in seen[i]["tools"] and "replace_in_file" in seen[i]["tools"], seen[i]["tools"]
    results["N stall breaker"] = ev.count("stall_break")
    for k, v in list(results.items())[-2:]:
        print("PASS", k, v)
