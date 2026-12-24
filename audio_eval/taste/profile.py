#!/usr/bin/env python3
# Claude 12-02: interpretable sound profile (brightness, tilt, band balance, width, crest, onset density, tempo) for
#  (a) a file-weighted random sample of a reference audio archive, (b) a target score bank, (c) any extra folders.
# Used to steer Carbon's Leviathan music from "bright synth" toward the archive + soundtrack mean.
# usage: profile.py OUT.json [--archive N] [--reel PATH CUESHEET] [--dir NAME PATH ...]
import os, sys, json, random, subprocess, re
import numpy as np

SR = 22050
def decode(path, ss, t):
    b = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '%.2f' % ss, '-t', '%.2f' % t, '-i', path, '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-'],
                       capture_output=True, timeout=180).stdout
    a = np.frombuffer(b, np.float32)
    return a.reshape(-1, 2) if a.size >= 2 * SR * 4 else None

def dur(p):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p], capture_output=True, text=True, timeout=60)
    try: return float(r.stdout.strip())
    except ValueError: return 0.0

def feats(st):
    mono = st.mean(1); side = (st[:, 0] - st[:, 1]) / 2
    n, hop = 2048, 512; w = np.hanning(n)
    frames = np.lib.stride_tricks.sliding_window_view(mono, n)[::hop] * w
    S = np.abs(np.fft.rfft(frames, axis=1)) ** 2  # T x F
    f = np.fft.rfftfreq(n, 1 / SR); P = S.mean(0) + 1e-12
    cen = float((f * P).sum() / P.sum())
    cs = np.cumsum(P) / P.sum(); roll = float(f[np.searchsorted(cs, 0.85)])
    # tilt over 1/3-octave bands 63 Hz..10 kHz
    centers = 63 * 2 ** (np.arange(0, 22) / 3); centers = centers[centers < 10000]
    bdb = []
    for c in centers:
        m = (f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))
        bdb.append(10 * np.log10(P[m].mean()) if m.any() else np.nan)
    bdb = np.array(bdb); ok = ~np.isnan(bdb)
    tilt = float(np.polyfit(np.log2(centers[ok]), bdb[ok], 1)[0])
    edges = [(0, 60, 'sub'), (60, 250, 'low'), (250, 2000, 'lowmid'), (2000, 6000, 'high'), (6000, SR / 2, 'air')]
    tot = P.sum(); bands = {name: float(P[(f >= a) & (f < b)].sum() / tot) for a, b, name in edges}
    rms = float(np.sqrt((mono ** 2).mean()) + 1e-12); peak = float(np.abs(mono).max() + 1e-12)
    width = float(10 * np.log10(((side ** 2).mean() + 1e-12) / ((mono ** 2).mean() + 1e-12)))
    L = np.log(S + 1e-10); flux = np.maximum(L[1:] - L[:-1], 0).sum(1)
    env = flux - np.convolve(flux, np.ones(16) / 16, 'same')
    thr = env.mean() + env.std(); pk = (env[1:-1] > thr) & (env[1:-1] > env[:-2]) & (env[1:-1] >= env[2:])
    secs = len(mono) / SR; onsets = float(pk.sum() / secs)
    e = env - env.mean(); ac = np.correlate(e, e, 'full')[len(e) - 1:]
    fps = SR / hop; lags = np.arange(len(ac)); bpm_l = 60 * fps / np.maximum(lags, 1)
    sel = (bpm_l >= 60) & (bpm_l <= 190); bpm = float(bpm_l[sel][np.argmax(ac[sel])]) if sel.any() else 0.0
    return {'centroid_hz': cen, 'rolloff85_hz': roll, 'tilt_db_oct': tilt, **{'band_' + k: v for k, v in bands.items()},
            'rms_dbfs': 20 * np.log10(rms), 'crest_db': 20 * np.log10(peak / rms), 'width_db': width, 'onsets_per_s': onsets, 'bpm_est': bpm}

def summarize(rows):
    keys = [k for k in rows[0] if k not in ('path', 'group')]
    return {k: {'p25': float(np.percentile([r[k] for r in rows], 25)), 'median': float(np.median([r[k] for r in rows])),
                'p75': float(np.percentile([r[k] for r in rows], 75))} for k in keys} | {'n': len(rows)}

def main():
    out = sys.argv[1]; args = sys.argv[2:]; res = {'groups': {}, 'per_top': {}}
    rows_all = []
    if '--archive' in args:
        N = int(args[args.index('--archive') + 1]); root = os.environ.get('INKLING_ARCHIVE_DIR', './archive')
        skip = {'agent-archive-2026-11-01', 'agent-archive-linked-2026-11-12', 'nullrun-catalog-backup'}
        ext = {'.flac', '.mp3', '.wav', '.aiff', '.aif', '.m4a'}
        allf = []
        for top in sorted(os.listdir(root)):
            if top in skip or not os.path.isdir(os.path.join(root, top)): continue
            for r, ds, fs in os.walk(os.path.join(root, top)):
                allf += [(os.path.join(r, x), top) for x in fs if os.path.splitext(x)[1].lower() in ext and not x.startswith('._')]
        random.seed(1202); sample = random.sample(allf, min(N, len(allf)))
        rows = []
        for i, (p, top) in enumerate(sample):
            d = dur(p)
            if d < 6: continue
            t = min(60.0, d); st = decode(p, max(0, (d - t) / 2), t)
            if st is None: continue
            try: r = feats(st)
            except Exception: continue
            r['path'] = p; r['group'] = top; rows.append(r)
            if i % 100 == 0: print('archive', i, len(rows), flush=True)
        res['groups']['archive'] = summarize(rows); rows_all += rows
        tops = {}
        for r in rows: tops.setdefault(r['group'], []).append(r)
        res['per_top'] = {k: summarize(v) for k, v in tops.items() if len(v) >= 8}
    if '--reel' in args:
        reel, cue = args[args.index('--reel') + 1], args[args.index('--reel') + 2]
        cues = [l.split() for l in open(cue) if re.match(r'^\d+:\d\d', l)]
        rows = []
        for c in cues:
            mm, ss = c[0].split(':'); t0 = int(mm) * 60 + int(ss)
            st = decode(reel, t0 + 1, 23)
            if st is None: continue
            r = feats(st); r['path'] = f'{reel}#{c[-1]}'; r['group'] = 'soundtrack'; rows.append(r)
        res['groups']['soundtrack'] = summarize(rows); rows_all += rows
    i = 0
    while '--dir' in args[i:]:
        j = args.index('--dir', i); name, d = args[j + 1], args[j + 2]; i = j + 3
        rows = []
        for r_, ds, fs in os.walk(d):
            for x in sorted(fs):
                if os.path.splitext(x)[1].lower() in ('.wav', '.flac', '.mp3'):
                    p = os.path.join(r_, x); dd = dur(p)
                    if dd < 4: continue
                    st = decode(p, max(0, (dd - min(60, dd)) / 2), min(60, dd))
                    if st is None: continue
                    rr = feats(st); rr['path'] = p; rr['group'] = name; rows.append(rr)
        if rows: res['groups'][name] = summarize(rows); rows_all += rows
    json.dump(res, open(out, 'w'), indent=1)
    with open(out.replace('.json', '-rows.jsonl'), 'w') as f:
        for r in rows_all: f.write(json.dumps(r) + '\n')
    print('DONE', {k: v['n'] for k, v in res['groups'].items()})

if __name__ == '__main__':
    main()
