import sys, time, os
sys.path.insert(0, os.path.dirname(__file__))
import mlx.core as mx, numpy as np
import ears_core as ec
t0 = time.time(); model, tok = ec.load(); print(f"loaded in {time.time()-t0:.0f}s; {type(model).__name__}", flush=True)
ids = tok.encode("A slow, dark ambient drone with distant bells and a deep sub bass.")
t0 = time.time(); s = ec.prelude_states(model, ids); mx.eval(s)
print("prelude", s.shape, s.dtype, f"{(time.time()-t0)*1000:.0f} ms; mean token norm", float(mx.sqrt((s.astype(mx.float32)**2).sum(-1)).mean()), flush=True)
try:
    out = model(mx.array(ids)[None], capture_layer_ids=[6])
    cap = out[1][0] if isinstance(out, tuple) else None
    if cap is not None:
        print("model capture[6] vs prelude max diff:", float(mx.abs(cap[0].astype(mx.float32) - s.astype(mx.float32)).max()))
    else:
        print("model output type", type(out))
except Exception as e:
    print("capture check skipped:", repr(e)[:200])
caps = ["Upbeat electronic dance track with a four on the floor kick and bright synth chords."] * 32
t0 = time.time()
for c in caps: mx.eval(ec.pool8(ec.prelude_states(model, tok.encode(c))))
print(f"32 captions prelude+pool8 in {time.time()-t0:.2f}s", flush=True)
