#!/usr/bin/env python3
# "hit sameness" detector for spotting overly repetitive drum/snare hits across bars; also the
# "Woodpecker on loop" problem). Onsets in the snare/crack band (1.5-5 kHz); per hit a 60 ms log-band spectrum
# (24 bands, 150 Hz-10 kHz) plus level; similarity of each hit to the previous hit.
# Reports: median cosine similarity of consecutive hit spectra (after removing the track's mean hit),
# share of near-identical consecutive hits, hit level spread (dB). Lower sameness = more varied.
# usage: hit_sameness.py FILE [...]  (audio-taste or stems env)
import sys, json, subprocess
import numpy as np
from scipy.signal import butter, sosfiltfilt, find_peaks
SR = 22050
def load(p, t=120.0):
    d = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p], capture_output=True, text=True).stdout.strip() or 0)
    b = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '%.2f' % max(0, (d - t) / 2), '-t', '%.2f' % t, '-i', p, '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True).stdout
    return np.frombuffer(b, np.float32).astype(np.float64)
def measure(p):
    x = load(p); band = sosfiltfilt(butter(4, [1500, 5000], 'bandpass', fs=SR, output='sos'), x)
    hop = 256; env = np.sqrt(np.convolve(band ** 2, np.ones(hop) / hop, 'same'))[::hop]
    flux = np.maximum(0, np.diff(np.log(env + 1e-6), prepend=0))
    pk, _ = find_peaks(flux, height=np.percentile(flux, 97), distance=int(0.09 * SR / hop))
    n, edges = int(0.06 * SR), np.geomspace(150, 10000, 25)
    f = np.fft.rfftfreq(n, 1 / SR); feats, lv = [], []
    for i in pk:
        s = i * hop; seg = x[s:s + n]
        if len(seg) < n: continue
        P = np.abs(np.fft.rfft(seg * np.hanning(n))) ** 2
        feats.append(np.log([P[(f >= a) & (f < b)].sum() + 1e-12 for a, b in zip(edges[:-1], edges[1:])])); lv.append(10 * np.log10((seg ** 2).mean() + 1e-12))
    if len(feats) < 8: return {'file': p, 'hits': len(feats), 'error': 'too few hits'}
    F = np.array(feats); F = F - F.mean(0); F /= np.linalg.norm(F, axis=1, keepdims=True) + 1e-9
    cs = (F[1:] * F[:-1]).sum(1)
    return {'file': p, 'hits': len(F), 'hits_per_s': round(len(F) / (len(x) / SR), 2), 'sameness_median': round(float(np.median(cs)), 3),
            'near_identical_share': round(float((cs > 0.9).mean()), 3), 'level_spread_db': round(float(np.std(lv)), 2)}
if __name__ == '__main__':
    for p in sys.argv[1:]: print(json.dumps(measure(p)), flush=True)
