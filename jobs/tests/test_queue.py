"""Offline tests for the queue daemon: one bad job must not hold up the rest. No model, network or git calls.

    python3 jobs/tests/test_queue.py
"""
import importlib.util, json, os, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

QUEUE = Path(__file__).resolve().parent.parent / "inkling_queue.py"
GOOD = "---\nslug: good-one\ntitle: A good brief\nscope: code\n---\nDo the thing.\n"


class Stop(BaseException):
    """Ends the daemon's endless loop; not an Exception, so its catch-all handler lets it through."""


class QueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        with mock.patch.dict(os.environ, {"HOME": tmp.name}):
            spec = importlib.util.spec_from_file_location("inkling_queue", QUEUE)
            self.q = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.q)
        self.q.AGENT_JOBS.mkdir()
        self.calls = []

    def brief(self, name, text):
        (self.q.LEV / "pending" / name).write_text(text)

    def job(self, name):
        d = self.q.AGENT_JOBS / name
        d.mkdir()
        (d / "BRIEF.md").write_text("Make something.")
        return d

    def drain(self, sh, passes=12):
        """Run the loop with `sh` standing in for every command, until it idles or has gone round too often."""
        left = [passes]

        def counted_sh(args, **kw):
            self.calls.append([str(a) for a in args])
            left[0] -= 1
            if left[0] < 0:
                raise Stop
            return sh([str(a) for a in args])

        def sleep(seconds):
            left[0] -= 1
            if seconds == self.q.IDLE_SLEEP or left[0] < 0:
                raise Stop

        with mock.patch.object(self.q, "sh", counted_sh), mock.patch.object(self.q.time, "sleep", sleep):
            with self.assertRaises(Stop):
                self.q.main()

    def folder(self, name):
        return sorted(p.name for p in (self.q.LEV / name).glob("*.md"))

    @staticmethod
    def ok(args, out="", code=0, err=""):
        return subprocess.CompletedProcess(args, code, out, err)

    def github(self, args):
        """No open pull requests, no existing branches; every other command fails."""
        if args[:3] == ["gh", "pr", "list"]:
            return self.ok(args, "[]")
        if "rev-parse" in args:
            return self.ok(args, code=1)
        if "ls-remote" in args:
            return self.ok(args)
        return self.ok(args, code=1, err="no such worktree")

    def test_brief_with_a_bad_header_does_not_block_later_briefs(self):
        self.brief("01-broken.md", "slug: forgot the dashes\n\nDo a thing.\n")
        self.brief("02-good.md", GOOD)
        self.drain(self.github)
        self.assertTrue(any("leviathan-job" in c[0] for c in self.calls), "the good brief never ran")
        self.assertEqual(self.folder("pending"), [])
        self.assertIn("01-broken.md", self.folder("failed"))
        self.assertIn("missing --- header", (self.q.LEV / "failed" / "01-broken.why.txt").read_text())

    def test_brief_whose_job_raises_is_not_retried_forever(self):
        self.brief("01-slow.md", GOOD)
        self.brief("02-next.md", GOOD.replace("good-one", "next-one"))

        def sh(args):
            if "leviathan-job" in args[0] and args[1] == "good-one":
                raise subprocess.TimeoutExpired(args, 1)
            return self.github(args)

        self.drain(sh)
        started = [c[1] for c in self.calls if "leviathan-job" in c[0]]
        self.assertEqual(started, ["good-one", "next-one"])
        self.assertIn("TimeoutExpired", (self.q.LEV / "failed" / "01-slow.why.txt").read_text())

    def test_priority_job_that_dies_without_a_status_runs_once(self):
        job = self.job("inkling-crash")
        self.brief("01-good.md", GOOD)

        def sh(args):
            if any("run_job.py" in a for a in args):
                return self.ok(args, code=1, err="Traceback ...\nModuleNotFoundError: No module named 'numpy'\n")
            return self.github(args)

        self.drain(sh)
        self.assertEqual(sum(any("run_job.py" in a for a in c) for c in self.calls), 1)
        self.assertTrue(any("leviathan-job" in c[0] for c in self.calls), "Leviathan work never got a turn")
        status = json.loads((job / "STATUS.json").read_text())
        self.assertEqual(status["state"], "failed")
        self.assertIn("No module named 'numpy'", status["error"])

    def test_priority_job_that_times_out_is_marked_failed(self):
        job = self.job("inkling-slow")

        def sh(args):
            if any("run_job.py" in a for a in args):
                (job / "STATUS.json").write_text(json.dumps({"state": "running", "rounds": 7}))
                raise subprocess.TimeoutExpired(args, 3)
            return self.github(args)

        self.drain(sh)
        status = json.loads((job / "STATUS.json").read_text())
        self.assertEqual((status["state"], status["rounds"]), ("failed", 7))

    def test_finished_priority_job_keeps_its_own_status(self):
        job = self.job("inkling-fine")

        def sh(args):
            if any("run_job.py" in a for a in args):
                (job / "STATUS.json").write_text(json.dumps({"state": "done", "error": None}))
                return self.ok(args)
            return self.github(args)

        self.drain(sh)
        self.assertEqual(json.loads((job / "STATUS.json").read_text()), {"state": "done", "error": None})


if __name__ == "__main__":
    unittest.main()
