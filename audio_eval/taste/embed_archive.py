#!/usr/bin/env python3
# MERT-v1-330M embeddings for a reference audio archive (taste model input).
# Every audio file under ROOT counts ("If it's in there I wanted it there"). Read-only on the archive.
# Per file: up to 3 windows of 10 s (15 %, 50 %, 85 % of the duration; short files: one window), 24 kHz mono via ffmpeg.
# Per window: time-mean of hidden layers 6..18 averaged (1024) and of the last layer (1024), float16, plus RMS.
# Output: shards/shard-NNNNN.npz + index.jsonl (one line per file). Resumable: files already in index.jsonl are skipped.
# GPU courtesy: pauses while ~/dev/shared/PLAYTEST-IN-PROGRESS exists or any uzdoom runs.
import os, sys, json, time, subprocess, threading, queue, signal
import numpy as np, torch
os.environ.setdefault('HF_HUB_OFFLINE', '1')
from transformers import AutoModel, Wav2Vec2FeatureExtractor

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('INKLING_ARCHIVE_DIR', './archive')
OUT = os.path.dirname(os.path.abspath(__file__)) + '/embeddings'
SKIP_TOP = {'agent-archive-2026-11-01', 'agent-archive-linked-2026-11-12', 'nullrun-catalog-backup', '$RECYCLE.BIN', 'System Volume Information'}
EXT = {'.flac', '.mp3', '.wav', '.aiff', '.aif', '.m4a', '.ogg', '.opus', '.wv', '.ape'}
SR, WIN, SHARD = 24000, 10.0, 2000
MARKER = os.path.expanduser('~/dev/shared/PLAYTEST-IN-PROGRESS')
os.makedirs(OUT + '/shards', exist_ok=True)
stop = False
signal.signal(signal.SIGTERM, lambda *a: globals().__setitem__('stop', True))

def gpu_free():
    if os.path.exists(MARKER): return False
    return subprocess.run(['pgrep', '-x', 'uzdoom'], capture_output=True).returncode != 0

def probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path], capture_output=True, text=True, timeout=60)
    try: return float(r.stdout.strip())
    except ValueError: return 0.0

def decode(path, ss, t):
    b = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '%.3f' % ss, '-t', '%.3f' % t, '-i', path, '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'],
                       capture_output=True, timeout=120).stdout
    return np.frombuffer(b, np.float32).copy()

def windows(dur):
    if dur <= WIN + 2: return [(0.0, max(dur, 1.0))]
    return [(max(0.0, min(dur - WIN, f * dur - WIN / 2)), WIN) for f in (0.15, 0.5, 0.85)]

def files():
    done = set()
    if os.path.exists(OUT + '/index.jsonl'):
        for l in open(OUT + '/index.jsonl'):
            try: done.add(json.loads(l)['path'])
            except Exception: pass
    for top in sorted(os.listdir(ROOT)):
        if top in SKIP_TOP or not os.path.isdir(os.path.join(ROOT, top)): continue
        for r, ds, fs in os.walk(os.path.join(ROOT, top)):
            ds.sort()
            if '__MACOSX' in r: continue
            for f in sorted(fs):
                if f.startswith('._') or os.path.splitext(f)[1].lower() not in EXT: continue
                p = os.path.join(r, f)
                if p not in done: yield p, top

def loader(q):
    from concurrent.futures import ThreadPoolExecutor
    def work(item):
        p, top = item
        try:
            dur = probe(p); out = []
            for ss, t in windows(dur):
                a = decode(p, ss, t)
                if a.size >= SR: out.append((ss, a))
            return p, top, dur, out, None
        except Exception as e:
            return p, top, 0.0, [], repr(e)[:200]
    with ThreadPoolExecutor(8) as ex:
        for res in ex.map(work, files()):
            q.put(res)
            if stop: break
    q.put(None)

def main():
    dev = 'cuda'
    m = AutoModel.from_pretrained('m-a-p/MERT-v1-330M', trust_remote_code=True).to(dev).half().eval()
    fe = Wav2Vec2FeatureExtractor.from_pretrained('m-a-p/MERT-v1-330M', trust_remote_code=True)
    q = queue.Queue(maxsize=64); threading.Thread(target=loader, args=(q,), daemon=True).start()
    shard = len([f for f in os.listdir(OUT + '/shards') if f.endswith('.npz')])
    buf_mid, buf_last, rows, n, t0 = [], [], [], 0, time.time()
    idx = open(OUT + '/index.jsonl', 'a')
    def flush():
        nonlocal shard, buf_mid, buf_last, rows
        if not rows: return
        np.savez(OUT + '/shards/shard-%05d.npz' % shard, mid=np.stack(buf_mid).astype(np.float16), last=np.stack(buf_last).astype(np.float16))
        for r in rows: r['shard'] = shard; idx.write(json.dumps(r) + '\n')
        idx.flush(); shard += 1; buf_mid, buf_last, rows = [], [], []
    while True:
        item = q.get()
        if item is None or stop: break
        p, top, dur, wins, err = item
        while not gpu_free():
            time.sleep(30)
        row = {'path': p, 'top': top, 'dur': round(dur, 2), 'err': err, 'win': [], 'rms': [], 'row0': len(buf_mid)}
        with torch.no_grad():
            for ss, a in wins:
                x = fe(a, sampling_rate=SR, return_tensors='pt')['input_values'].to(dev).half()
                hs = m(x, output_hidden_states=True).hidden_states
                h = torch.stack([hs[i][0].float().mean(0) for i in range(len(hs))])  # layers x 1024
                buf_mid.append(h[6:19].mean(0).cpu().numpy()); buf_last.append(h[-1].cpu().numpy())
                row['win'].append(round(ss, 2)); row['rms'].append(round(float(np.sqrt((a ** 2).mean())), 5))
        row['nwin'] = len(row['win']); rows.append(row); n += 1
        if len(rows) >= SHARD: flush()
        if n % 500 == 0:
            print('%d files  %.1f files/s  shard %d' % (n, n / (time.time() - t0), shard), flush=True)
    flush(); idx.close(); print('DONE', n, 'files', flush=True)

if __name__ == '__main__':
    main()
