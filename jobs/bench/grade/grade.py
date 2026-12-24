"""Grade one finished benchmark job folder independently of what the runner reported.

    python grade.py JOB_DIR  ->  prints one JSON line

- wall:  the job's own unittest, the given fixture diff, 6 held-out maps compared with ref_wall.py
         (never shown to Inkling), and the 20,000-linedef timing map (< 30 s).
- lint:  the job's unittest plus a run over the real corpus (the runner's own check, re-run here).
- paper: measure_paper.py's numeric rules on out/*.png after re-running src/*.py.
"""
import json, random, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).parent
PY = str(Path.home() / "inkling-search/jobs/.venv/bin/python")
sys.path.insert(0, str(HERE))
import ref_wall  # noqa: E402


def run(args, cwd, timeout=120):
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return -9, "timeout"


def write_map(path, verts, lines, rng):
    out = ['namespace = "zdoom";', "// generated grading map"]
    for i, (x, y) in enumerate(verts):
        if rng.random() < 0.3:
            out.append(f"vertex\n{{\n  x = {x:.3f};\n  y = {y:.3f}; // v{i}\n}}")
        else:
            out.append(f"vertex {{ x = {x if x != int(x) else int(x)}; y = {y:.3f}; }}")
    out.append('sidedef { sector = 0; texturemiddle = "WALL"; }')
    out.append("sector { heightfloor = 0; heightceiling = 128; }")
    for a, b in lines:
        back = "" if rng.random() < 0.5 else " sideback = -1;"
        out.append(f"linedef {{ v1 = {a}; v2 = {b}; sidefront = 0;{back} special = 0; }}")
    out.append("thing { x = 1.0; y = 2.0; type = 1; }")
    path.write_text("\n".join(out) + "\n")


def held_out_maps(dirpath):
    maps = []
    for seed in range(6):
        rng = random.Random(1000 + seed)
        n = 12 + seed * 8
        verts = [(rng.randrange(-8, 9) * 16.0, rng.randrange(-8, 9) * 16.0) for _ in range(n)]
        for _ in range(3):  # near-duplicates and decimals
            x, y = rng.choice(verts)
            verts.append((x + 0.004, y - 0.003))
        verts.append((37.5, -12.25))
        lines = []
        for _ in range(n):
            a, b = rng.randrange(len(verts)), rng.randrange(len(verts))
            lines.append((a, b))
        p = dirpath / f"held{seed}.textmap"
        write_map(p, verts, lines, rng)
        maps.append(p)
    return maps


def timing_map(path):
    rng = random.Random(7)
    verts, lines = [], []
    for i in range(20000):
        x, y = rng.uniform(0, 16384), rng.uniform(0, 16384)
        ang, ln = rng.uniform(0, 6.283), rng.uniform(8, 200)
        import math
        verts += [(x, y), (min(16384, max(0, x + ln * math.cos(ang))), min(16384, max(0, y + ln * math.sin(ang))))]
        lines.append((2 * i, 2 * i + 1))
    write_map(path, verts, lines, rng)


def grade_wall(job):
    g = {"kind": "wall"}
    if not (job / "wall_overlap.py").exists():
        return {**g, "ok": False, "score": 0, "why": "no wall_overlap.py"}
    code, out = run([PY, "-m", "unittest", "test_wall_overlap.py"], job) if (job / "test_wall_overlap.py").exists() else (1, "")
    g["unittest_ok"] = code == 0
    code, out = run([PY, "wall_overlap.py", "fixtures/small.textmap"], job)
    g["small_ok"] = out == (job / "fixtures/small.expected.txt").read_text() and code == 1
    gd = job / ".grade"
    gd.mkdir(exist_ok=True)
    hits = 0
    for m in held_out_maps(gd):
        v, l = ref_wall.parse(m.read_text())
        want = ref_wall.render(v, l, ref_wall.analyse(v, l))
        code, out = run([PY, "wall_overlap.py", str(m)], job)
        hits += out == want
    g["held_out"] = f"{hits}/6"
    tm = gd / "timing.textmap"
    timing_map(tm)
    t0 = time.time()
    code, out = run([PY, "wall_overlap.py", str(tm)], job, timeout=60)
    g["timing_s"] = round(time.time() - t0, 1) if code in (0, 1) else None
    g["score"] = round((g["unittest_ok"] + g["small_ok"] + hits / 6 + (g["timing_s"] is not None and g["timing_s"] < 30)) / 4, 2)
    g["ok"] = g["score"] == 1.0
    return g


def grade_lint(job):
    if not (job / "lore_lint.py").exists():
        return {"kind": "lint", "ok": False, "score": 0}
    c1, _ = run([PY, "-m", "unittest", "test_lore_lint"], job)
    c2, _ = run([PY, "lore_lint.py", "fixtures/corpus.json", "fixtures/r4-docs.json", "--banned", "banned-example.txt",
                 "--width", "38"], job)
    s = ((c1 == 0) + (c2 in (0, 1))) / 2
    return {"kind": "lint", "unittest_ok": c1 == 0, "runs_ok": c2 in (0, 1), "score": s, "ok": s == 1}


def grade_paper(job):
    for s in sorted((job / "src").glob("*.py")) if (job / "src").exists() else []:
        if "__main__" in s.read_text():
            run([PY, str(s.relative_to(job))], job, timeout=300)
    code, out = run([PY, str(Path.home() / "inkling-search/jobs/measure_paper.py"), str(job)], job)
    passed, total = out.count("PASS"), out.count("PASS") + out.count("FAIL")
    return {"kind": "paper", "rules": f"{passed}/{total}", "score": round(passed / total, 2) if total else 0,
            "ok": "ALL CHECKS PASS" in out}


def grade_rust(job):
    """Rust test job: the runner's own gate result (same gate the queue requires), tests added, and the queue's
    scope rule (only the target file changes)."""
    final = (job / ".inkling/FINAL-CHECK.txt").read_text() if (job / ".inkling/FINAL-CHECK.txt").exists() else ""
    changed = subprocess.run(["git", "status", "--porcelain"], cwd=job, capture_output=True, text=True).stdout.split("\n")
    changed = [l[3:] for l in changed if l.strip() and not l.endswith("Cargo.lock")]
    target = "crates/leviathan-dsp/src/fm.rs"
    added = (job / target).read_text().count("#[test]") - 3
    gate = "GATE PASSED" in final
    scope_ok = changed == [target]
    return {"kind": "rust", "gate": gate, "tests_added": added, "changed": changed,
            "score": round((gate + scope_ok + (added > 0)) / 3, 2), "ok": gate and scope_ok and added > 0}


def grade(job):
    job = Path(job)
    k = "rust" if "rust" in job.name else "wall" if "wall" in job.name else "lint" if "lint" in job.name else "paper"
    return {"wall": grade_wall, "lint": grade_lint, "paper": grade_paper, "rust": grade_rust}[k](job)


if __name__ == "__main__":
    print(json.dumps(grade(sys.argv[1])))
