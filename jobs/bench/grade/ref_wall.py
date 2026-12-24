"""Reference wall_overlap implementation used only to grade benchmark runs (never shown to Inkling).

    python ref_wall.py TEXTMAP [--min-overlap 1.0]

Brute force over pairs: fine for the small and medium grading maps, not for the 20k timing map.
"""
import math, re, sys

EPS = 0.01


def parse(text):
    text = re.sub(r"//[^\n]*", "", text)
    verts, lines = [], []
    for kind, body in re.findall(r"(\w+)\s*\{([^}]*)\}", text):
        fields = dict((k, v.strip()) for k, v in re.findall(r"(\w+)\s*=\s*([^;]*);", body))
        if kind == "vertex":
            verts.append((float(fields["x"]), float(fields["y"])))
        elif kind == "linedef":
            lines.append((int(fields["v1"]), int(fields["v2"])))
    return verts, lines


def analyse(verts, lines, min_overlap=1.0):
    seg = [(verts[a], verts[b]) for a, b in lines]
    length = [math.dist(p, q) for p, q in seg]
    out = {"zerolen": [], "dupvert": [], "overlap": [], "cross": []}
    for i, l in enumerate(length):
        if l < EPS:
            out["zerolen"].append([i])
    for a in range(len(verts)):
        for b in range(a + 1, len(verts)):
            if math.dist(verts[a], verts[b]) <= EPS:
                out["dupvert"].append([a, b])
    for i in range(len(seg)):
        if length[i] < EPS:
            continue
        (x1, y1), (x2, y2) = seg[i]
        dx, dy = (x2 - x1) / length[i], (y2 - y1) / length[i]
        for j in range(i + 1, len(seg)):
            if length[j] < EPS:
                continue
            (x3, y3), (x4, y4) = seg[j]
            d3 = abs((x3 - x1) * dy - (y3 - y1) * dx)
            d4 = abs((x4 - x1) * dy - (y4 - y1) * dx)
            if d3 <= EPS and d4 <= EPS:
                t3 = (x3 - x1) * dx + (y3 - y1) * dy
                t4 = (x4 - x1) * dx + (y4 - y1) * dy
                shared = min(length[i], max(t3, t4)) - max(0.0, min(t3, t4))
                if shared >= min_overlap:
                    out["overlap"].append([i, j, round(shared, 3)])
                continue
            den = (x2 - x1) * (y4 - y3) - (y2 - y1) * (x4 - x3)
            if den == 0:
                continue
            t = ((x3 - x1) * (y4 - y3) - (y3 - y1) * (x4 - x3)) / den
            u = ((x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1)) / den
            if not (0 <= t <= 1 and 0 <= u <= 1):
                continue
            px, py = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
            if min(math.dist((px, py), e) for e in (seg[i][0], seg[i][1], seg[j][0], seg[j][1])) > EPS:
                out["cross"].append([i, j, round(px, 3), round(py, 3)])
    return out


def render(verts, lines, out):
    rows = [f"ZEROLEN  {l}" for [l] in out["zerolen"]]
    rows += [f"DUPVERT  {a}  {b}" for a, b in out["dupvert"]]
    rows += [f"OVERLAP  {a}  {b}  {s:.3f}" for a, b, s in out["overlap"]]
    rows += [f"CROSS  {a}  {b}  {x:.3f}  {y:.3f}" for a, b, x, y in out["cross"]]
    rows.append(f"SUMMARY  vertices={len(verts)}  linedefs={len(lines)}  zerolen={len(out['zerolen'])}  "
                f"dupvert={len(out['dupvert'])}  overlap={len(out['overlap'])}  cross={len(out['cross'])}")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    mo = float(sys.argv[sys.argv.index("--min-overlap") + 1]) if "--min-overlap" in sys.argv else 1.0
    v, l = parse(open(sys.argv[1]).read())
    o = analyse(v, l, mo)
    sys.stdout.write(render(v, l, o))
    sys.exit(1 if any(o.values()) else 0)
