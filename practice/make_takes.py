#!/usr/bin/env python3
"""MERT features -> the ears adapter's 32 audio tokens, saved where the Zap worker with ears looks for them.

    make_takes.py ADAPTER_DIR SPOOL  NNNN=X.npy:ROW [NNNN=X.npy:ROW ...]

Run with an interpreter that has MLX (the Zap runtime's, through zap/study/performance.sh).
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path.home() / "clip-diffusion/ears"))


def tokens(adapter_dir, feats):
    """feats [N, 8, 1024] MERT -> [N, 32, H] float32 audio tokens."""
    import mlx.core as mx
    from adapter import make_adapter
    A = Path(adapter_dir)
    z = np.load(A / "mert_norm.npz")
    ad = make_adapter(); ad.load_weights(str(A / "adapter.safetensors"))
    x = mx.array((feats.astype(np.float32) - z["mu"]) / z["sd"])
    return np.array(ad(x).astype(mx.float32))


if __name__ == "__main__":
    A, spool = sys.argv[1], Path(sys.argv[2]); spool.mkdir(parents=True, exist_ok=True)
    for spec in sys.argv[3:]:
        n, src = spec.split("=")
        path, row = src.rsplit(":", 1)
        t = tokens(A, np.load(path)[int(row)][None])[0]
        np.save(spool / f"take-{int(n):04d}.npy", t)
        print(f"take {int(n):04d}: {t.shape}, rms {float(np.sqrt((t ** 2).mean())):.3f}")
