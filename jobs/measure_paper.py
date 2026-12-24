"""Measure out/NRPAGE_L*.png against the paper-stocks brief. Usage: python measure_paper.py JOB_DIR"""
import itertools, sys
from pathlib import Path
import numpy as np
from PIL import Image

root = Path(sys.argv[1])
names = [f"NRPAGE_L{i}.png" for i in range(1, 5)]
fails, lines, means = 0, [], {}


def check(ok, msg):
    global fails
    fails += not ok
    lines.append(("PASS " if ok else "FAIL ") + msg)


for n in names:
    p = root / "out" / n
    if not p.exists():
        check(False, f"{n}: missing")
        continue
    im = Image.open(p)
    check(im.size == (320, 240), f"{n}: size {im.size[0]}x{im.size[1]} (need 320x240)")
    check(im.mode == "RGBA", f"{n}: mode {im.mode} (need RGBA)")
    a = np.asarray(im.convert("RGBA")).astype(float)
    check(a[..., 3].min() == 255, f"{n}: alpha min {int(a[..., 3].min())} (need fully opaque, 255)")
    c = a[36:204, 48:272, :3]
    lum = 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]
    check(175 <= lum.mean() <= 215, f"{n}: central mean luminance {lum.mean():.1f} (need 175..215)")
    check(lum.std() <= 6, f"{n}: central luminance std {lum.std():.2f} (need <= 6)")
    means[n] = a[..., :3].reshape(-1, 3).mean(0)
    lines.append(f"     {n}: mean RGB {tuple(round(float(x), 1) for x in means[n])}")

for x, y in itertools.combinations(means, 2):
    d = float(np.linalg.norm(means[x] - means[y]))
    check(d >= 8, f"mean colour distance {x[7:9]} vs {y[7:9]}: {d:.1f} (need >= 8)")

print("MEASUREMENTS (out/)\n" + "\n".join(lines))
print("ALL CHECKS PASS" if fails == 0 else f"{fails} CHECK(S) FAIL")
