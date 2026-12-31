#!/usr/bin/env python3
# Hearing-comfort spectral safety gate for auditioning and generated renders.
# Flags: (1) bright band shares above the reference distribution (2-6 kHz and >6 kHz; WARN > p75, FAIL > p95),
# (2) sustained 4-10 kHz shimmer (90th percentile of the per-frame 4-10 kHz share), (3) sharp high-band transients
# (crest of the 4-10 kHz band), (4) steady high tones (a narrow peak >= 15 dB above its neighbourhood, above 3 kHz, held > 2 s),
# (5) 12-07: an unmodulated sine drone 60 Hz-3 kHz (level range < 2 dB, > 5 % of the power at full strength) = FAIL.
# The whole file is checked, in overlapping 120 s windows (the length the limits were calibrated on), and the worst window
# decides. Left and right are measured as energy and added, so sound that lives only in the stereo sides counts too.
# usage: comfort_check.py [--relax R] FILE_OR_DIR [...]   -> one JSON line per file, verdict PASS / WARN / FAIL
# --relax R (or env COMFORT_RELAX; DEFAULT 0.5 since 12-06, half strength; 0 = the old full-strength gate): the gate at (1 - R) strength. Every limit allows 1 / (1 - R) times as
# much: band shares, shimmer and steady-tone time scale by it, the transient limit rises by 10*log10 of it (R 0.5 = twice the
# energy, +3 dB). Default relax=0.5 prevents ear-fatiguing high-frequency glare without over-darkening mixes.
import os, sys, json, subprocess
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); SR = 22050
RELAX = float(os.environ.get('COMFORT_RELAX', '0.5'))

DEFAULT_THRESHOLDS = {
    'band_high': (0.0632205290403622, 0.19016190169535965),
    'band_air': (0.017267792542975696, 0.05240925954523518),
}

def load_thresholds():
    prof = os.environ.get('COMFORT_PROFILE_JSONL', os.path.join(HERE, 'profile-rows.jsonl'))
    prefix = os.environ.get('COMFORT_ARCHIVE_PREFIX', '')
    if not os.path.isfile(prof):
        return dict(DEFAULT_THRESHOLDS)
    rows = [r for r in (json.loads(l) for l in open(prof)) if (not prefix or r.get('path', '').startswith(prefix))]
    if not rows:
        return dict(DEFAULT_THRESHOLDS)
    t = {}
    for k in ('band_high', 'band_air'):
        v = np.array([r[k] for r in rows]); t[k] = (float(np.percentile(v, 75)), float(np.percentile(v, 95)))
    return t

WINDOW, HOP_S = 120.0, 60.0          # seconds; the middle, the start and the end are always among the windows
N_FFT, HOP = 2048, 512; FPS = SR / HOP
QUIET = 1e-6                         # frames 60 dB under the song's loud frames are inaudible: fades and dither don't count
DECODE_TIMEOUT_S = float(os.environ.get('COMFORT_DECODE_TIMEOUT', '120'))

def decode(p):
    """The whole file as [samples, 2] float32 at SR; None if ffmpeg could not read it all."""
    try:
        r = subprocess.run(
            ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(p), '-map', '0:a:0', '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-'],
            capture_output=True,
            timeout=DECODE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return None
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2) if r.returncode == 0 else None

def window_starts(d):
    """Window starts in seconds, the middle window first."""
    if d <= WINDOW: return [0.0]
    last = d - WINDOW
    return [last / 2, *sorted({*np.arange(0.0, last, HOP_S).tolist(), last})]

def frame_stats(x):
    """Per frame, over the whole song: total and band powers (left + right) and which bins above 3 kHz hold a narrow peak."""
    w = np.hanning(N_FFT); f = np.fft.rfftfreq(N_FFT, 1 / SR); k = 9; i0 = int(np.argmax(f > 3000))
    v = np.lib.stride_tricks.sliding_window_view(x, N_FFT, axis=0)[::HOP]; out = []
    for i in range(0, len(v), 1000):
        S = (np.abs(np.fft.rfft(v[i:i + 1000] * w, axis=2)) ** 2).mean(1)
        band = lambda a, b: S[:, (f >= a) & (f < b)].sum(1)
        # 15 dB over the median of the 19 bins around it, i.e. at least 10 of the 19 are 15 dB lower
        pad = np.pad(S + 1e-12, ((0, 0), (k, k)), mode='edge'); limit = (S[:, i0:] + 1e-12) / 10 ** 1.5; lower = np.zeros(limit.shape, np.uint8)
        for o in range(2 * k + 1): lower += pad[:, i0 + o:i0 + o + limit.shape[1]] < limit
        out.append((S.sum(1) + 1e-12, band(2000, 6000), band(6000, SR / 2), band(4000, 10000), lower >= k + 1))
    return dict(zip(('tot', 'hi', 'air', 'shim', 'peaks'), (np.concatenate(c) for c in zip(*out))))

def static_sine(x):
    # static sine drone (unmodulated sine tones are fatiguing; a partially modulated drone is fine):
    # the strongest spectral lines 60 Hz-3 kHz, each band-passed +-2 Hz; level range (p5-p95 of 100 ms RMS) under 2 dB = unmodulated.
    # Calibrated on the score bank: marwa 184 Hz (16 % of power, 1.6 dB) and malkauns 209 Hz (15 %, 1.1 dB) fail; the 33 Hz
    # sub lines several scores carry sit below the 60 Hz floor (heard without complaint).
    x = x.astype(np.float64); N = len(x)
    X = np.fft.rfft(x, axis=0); fx = np.fft.rfftfreq(N, 1 / SR); Ax = np.sqrt((np.abs(X) ** 2).sum(1)); totp = float((x ** 2).mean()) + 1e-12
    bi = np.where((fx > 60) & (fx < 3000))[0]; ab = Ax[bi]
    peaks = bi[1:-1][(ab[1:-1] > ab[:-2]) & (ab[1:-1] > ab[2:])]
    best_share, best_hz, best_rng = 0.0, 0.0, 0.0
    for kk in sorted(peaks, key=lambda q: -Ax[q])[:12]:
        lo, hi = np.searchsorted(fx, (fx[kk] - 2, fx[kk] + 2)); share = float((Ax[lo:hi] ** 2).sum() / N ** 2 / totp)
        if share <= max(best_share, 0.01): continue                  # far under the limit, or already beaten
        # the line's level every 100 ms, from its 4 Hz band alone
        z = np.fft.ifft(X[lo:hi], n=int(10 * N / SR), axis=0); r = 10 * np.log10((np.abs(z) ** 2).sum(1) + 1e-24)
        rng = float(np.percentile(r, 95) - np.percentile(r, 5))
        if rng < 2.0: best_share, best_hz, best_rng = share, float(fx[kk]), rng
    return best_share, best_hz, best_rng

def longest_run(held):
    """Longest run of True down any column."""
    run = np.zeros(held.shape[1], int); best = 0
    for row in held:
        run = (run + 1) * row; best = max(best, int(run.max()))
    return best

def measure(st, x, body):
    """One window's measures. body: the middle window's mean power, or None when this is the middle window. Elsewhere a passage
    quieter than the body is judged against the body's level: hats alone in an intro are most of the sound there, but no louder."""
    a = st['audible']
    if a.sum() < 2 * FPS: return None                            # nothing audible in this window
    tot = st['tot'][a]; e = st['shim'][a] + 1e-12; whole = tot.sum(); shim = st['shim'][a] / tot
    if body is not None:
        whole = max(whole, body * len(tot)); shim = shim * np.minimum(1, st['near'][a] / body)
    sine = static_sine(x)
    return {'band_high': float(st['hi'][a].sum() / whole), 'band_air': float(st['air'][a].sum() / whole),
            'shimmer_p90': float(np.percentile(shim, 90)),
            # high-band transient crest: per-frame 4-10 kHz energy peak vs median (dB)
            'hf_transient_db': float(10 * np.log10(np.percentile(e, 99.5) / np.median(e))),
            # steady high tones: narrow peaks above 3 kHz held for more than 2 s
            'steady_hf_tone_s': longest_run(st['peaks'] & a[:, None]) / FPS,
            'static_sine_share': sine[0], 'static_sine_hz': sine[1], 'static_sine_range_db': sine[2]}

def check(p, T, relax=None):
    relax = RELAX if relax is None else relax
    if not 0 <= relax < 0.95: raise ValueError('relax must be in [0, 0.95)')
    g = 1.0 / (1.0 - relax); gdb = 10 * np.log10(g)
    p = str(p); x = decode(p)
    if x is None or len(x) < SR * 2: return {'file': p, 'verdict': 'ERROR', 'why': ['too short or undecodable']}
    st = frame_stats(x); st['audible'] = st['tot'] >= QUIET * np.percentile(st['tot'], 95)
    n = int(5 * FPS); c = np.cumsum(np.pad(st['tot'], (n + 1, n), mode='edge')); st['near'] = (c[2 * n + 1:] - c[:-2 * n - 1]) / (2 * n + 1)    # mean power, 10 s around
    rows, body = [], None
    for start in window_starts(len(x) / SR):
        i, j = int(start * FPS), int((start + WINDOW) * FPS); part = {k: v[i:j] for k, v in st.items()}
        r = measure(part, x[int(start * SR):int((start + WINDOW) * SR)], body)
        if body is None: body = float(part['tot'].mean())
        if r: rows.append((start, r))
    if not rows: return {'file': p, 'verdict': 'ERROR', 'why': ['less than 2 s of audible sound']}
    # every limit is an upper one, so the worst window of each measure decides
    m, at = {}, {}
    for k in ('band_high', 'band_air', 'shimmer_p90', 'hf_transient_db', 'steady_hf_tone_s', 'static_sine_share'):
        at[k], r = max(rows, key=lambda q: q[1][k]); m[k] = r[k]; at[k] = round(at[k], 1)
        if k == 'static_sine_share': m['static_sine_hz'], m['static_sine_range_db'] = r['static_sine_hz'], r['static_sine_range_db']
    why, verdict = [], 'PASS'
    def flag(level, k, msg):
        nonlocal verdict
        if len(rows) > 1: msg += f' [worst from {int(at[k]) // 60}:{int(at[k]) % 60:02d}]'
        why.append(level + ': ' + msg)
        if level == 'FAIL' or (level == 'WARN' and verdict == 'PASS'): verdict = level
    for k_ in ('band_high', 'band_air'):
        w75, w95 = T[k_][0] * g, T[k_][1] * g
        if m[k_] > w95: flag('FAIL', k_, f'{k_} {m[k_]:.4f} above archive p95 {w95:.4f}')
        elif m[k_] > w75: flag('WARN', k_, f'{k_} {m[k_]:.4f} above archive p75 {w75:.4f}')
    if m['shimmer_p90'] > 0.08 * g: flag('FAIL', 'shimmer_p90', f'sustained 4-10 kHz shimmer p90 {m["shimmer_p90"]:.3f} (ride-cymbal territory)')
    elif m['shimmer_p90'] > 0.04 * g: flag('WARN', 'shimmer_p90', f'4-10 kHz shimmer p90 {m["shimmer_p90"]:.3f}')
    if m['hf_transient_db'] > 30 + gdb: flag('WARN', 'hf_transient_db', f'sharp high-band transients ({m["hf_transient_db"]:.0f} dB over median)')
    if m['steady_hf_tone_s'] > 2.0 * g: flag('WARN', 'steady_hf_tone_s', f'steady tone above 3 kHz held {m["steady_hf_tone_s"]:.1f} s (fatiguing narrowband HF tone)')
    if m['static_sine_share'] > 0.05 * g: flag('FAIL', 'static_sine_share', f'unmodulated sine drone at {m["static_sine_hz"]:.0f} Hz, {100 * m["static_sine_share"]:.0f} % of the power, level range {m["static_sine_range_db"]:.1f} dB (fatiguing static tone)')
    out = {'file': p, 'verdict': verdict, 'why': why, **{k: round(v, 4) for k, v in m.items()}}
    out['relax'] = relax; out['windows'] = len(rows); out['worst_at_s'] = at
    return out

if __name__ == '__main__':
    T = load_thresholds(); files = []; args = sys.argv[1:]
    if args[:1] == ['--relax']: RELAX = float(args[1]); args = args[2:]
    for a in args:
        if os.path.isdir(a):
            for r, ds, fs in os.walk(a): files += [os.path.join(r, x) for x in sorted(fs) if x.lower().endswith(('.wav', '.flac', '.mp3', '.ogg'))]
        else: files.append(a)
    for p in files: print(json.dumps(check(p, T)), flush=True)
