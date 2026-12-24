#!/usr/bin/env python3
# Hearing-comfort spectral safety gate for auditioning and generated renders.
# Flags: (1) bright band shares above the reference distribution (2-6 kHz and >6 kHz; WARN > p75, FAIL > p95),
# (2) sustained 4-10 kHz shimmer (90th percentile of the per-frame 4-10 kHz share), (3) sharp high-band transients
# (crest of the 4-10 kHz band), (4) steady high tones (a narrow peak >= 15 dB above its neighbourhood, above 3 kHz, held > 2 s),
# (5) 12-07: an unmodulated sine drone 60 Hz-3 kHz (level range < 2 dB, > 5 % of the power at full strength) = FAIL.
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

def decode(p, t=120.0):
    d = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p], capture_output=True, text=True).stdout.strip()
    d = float(d) if d else 0.0; ss = max(0.0, (d - t) / 2)
    b = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '%.2f' % ss, '-t', '%.2f' % t, '-i', p, '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True).stdout
    return np.frombuffer(b, np.float32)

def check(p, T, relax=None):
    relax = RELAX if relax is None else relax
    if not 0 <= relax < 0.95: raise ValueError('relax must be in [0, 0.95)')
    g = 1.0 / (1.0 - relax); gdb = 10 * np.log10(g)
    x = decode(p)
    if x.size < SR * 2: return {'file': p, 'verdict': 'ERROR', 'why': ['too short or undecodable']}
    n, hop = 2048, 512; w = np.hanning(n)
    S = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * w, axis=1)) ** 2
    f = np.fft.rfftfreq(n, 1 / SR); tot = S.sum(1) + 1e-12
    band = lambda a, b: S[:, (f >= a) & (f < b)].sum(1)
    hi, air, shim = band(2000, 6000) / tot, band(6000, SR / 2) / tot, band(4000, 10000) / tot
    m = {'band_high': float(band(2000, 6000).sum() / tot.sum()), 'band_air': float(band(6000, SR / 2).sum() / tot.sum()),
         'shimmer_p90': float(np.percentile(shim, 90))}
    # high-band transient crest: per-frame 4-10 kHz energy peak vs median (dB)
    e = band(4000, 10000) + 1e-12; m['hf_transient_db'] = float(10 * np.log10(np.percentile(e, 99.5) / np.median(e)))
    # steady high tones: narrow peaks above 3 kHz held for more than 2 s
    L = 10 * np.log10(S + 1e-12); fps = SR / hop; sel = np.where(f > 3000)[0]
    k = 9; pad = np.pad(L, ((0, 0), (k, k)), mode='edge')
    neigh = np.median(np.lib.stride_tricks.sliding_window_view(pad, 2 * k + 1, axis=1), axis=2)
    prom = (L - neigh)[:, sel]
    held = (prom > 15).astype(np.int8); best = 0.0
    for j in range(held.shape[1]):
        run = 0; mx = 0
        for v in held[:, j]:
            run = run + 1 if v else 0; mx = max(mx, run)
        best = max(best, mx / fps)
    m['steady_hf_tone_s'] = float(best)
    # static sine drone (unmodulated sine tones are fatiguing; a partially modulated drone is fine):
    # the strongest spectral lines 60 Hz-3 kHz, each band-passed +-2 Hz; level range (p5-p95 of 100 ms RMS) under 2 dB = unmodulated.
    # Calibrated on the score bank: marwa 184 Hz (16 % of power, 1.6 dB) and malkauns 209 Hz (15 %, 1.1 dB) fail; the 33 Hz
    # sub lines several scores carry sit below the 60 Hz floor (heard without complaint).
    X = np.fft.rfft(x.astype(np.float64)); fx = np.fft.rfftfreq(x.size, 1 / SR); Ax = np.abs(X); totp = float((x.astype(np.float64) ** 2).mean()) + 1e-12
    bi = np.where((fx > 60) & (fx < 3000))[0]; ab = Ax[bi]
    peaks = [bi[j] for j in range(1, len(bi) - 1) if ab[j] > ab[j - 1] and ab[j] > ab[j + 1]]
    best_share, best_hz, best_rng = 0.0, 0.0, 99.0; wlen = int(0.1 * SR)
    for kk in sorted(peaks, key=lambda q: -Ax[q])[:12]:
        fc = fx[kk]; Y = X.copy(); Y[(fx < fc - 2) | (fx > fc + 2)] = 0; y = np.fft.irfft(Y, x.size)
        nw = y.size // wlen; r = 20 * np.log10(np.sqrt((y[:nw * wlen].reshape(nw, wlen) ** 2).mean(1)) + 1e-12)
        rng = float(np.percentile(r, 95) - np.percentile(r, 5)); share = float((y ** 2).mean() / totp)
        if rng < 2.0 and share > best_share: best_share, best_hz, best_rng = share, float(fc), rng
    m['static_sine_share'] = best_share; m['static_sine_hz'] = best_hz; m['static_sine_range_db'] = best_rng if best_share else 0.0
    why, verdict = [], 'PASS'
    def flag(level, msg):
        nonlocal verdict
        why.append(level + ': ' + msg)
        if level == 'FAIL' or (level == 'WARN' and verdict == 'PASS'): verdict = level
    for k_ in ('band_high', 'band_air'):
        w75, w95 = T[k_][0] * g, T[k_][1] * g
        if m[k_] > w95: flag('FAIL', f'{k_} {m[k_]:.4f} above archive p95 {w95:.4f}')
        elif m[k_] > w75: flag('WARN', f'{k_} {m[k_]:.4f} above archive p75 {w75:.4f}')
    if m['shimmer_p90'] > 0.08 * g: flag('FAIL', f'sustained 4-10 kHz shimmer p90 {m["shimmer_p90"]:.3f} (ride-cymbal territory)')
    elif m['shimmer_p90'] > 0.04 * g: flag('WARN', f'4-10 kHz shimmer p90 {m["shimmer_p90"]:.3f}')
    if m['hf_transient_db'] > 30 + gdb: flag('WARN', f'sharp high-band transients ({m["hf_transient_db"]:.0f} dB over median)')
    if m['steady_hf_tone_s'] > 2.0 * g: flag('WARN', f'steady tone above 3 kHz held {m["steady_hf_tone_s"]:.1f} s (fatiguing narrowband HF tone)')
    if m['static_sine_share'] > 0.05 * g: flag('FAIL', f'unmodulated sine drone at {m["static_sine_hz"]:.0f} Hz, {100 * m["static_sine_share"]:.0f} % of the power, level range {m["static_sine_range_db"]:.1f} dB (fatiguing static tone)')
    out = {'file': p, 'verdict': verdict, 'why': why, **{k: round(v, 4) for k, v in m.items()}}
    out['relax'] = relax
    return out

if __name__ == '__main__':
    T = load_thresholds(); files = []; args = sys.argv[1:]
    if args[:1] == ['--relax']: RELAX = float(args[1]); args = args[2:]
    for a in args:
        if os.path.isdir(a):
            for r, ds, fs in os.walk(a): files += [os.path.join(r, x) for x in sorted(fs) if x.lower().endswith(('.wav', '.flac', '.mp3', '.ogg'))]
        else: files.append(a)
    for p in files: print(json.dumps(check(p, T)), flush=True)
