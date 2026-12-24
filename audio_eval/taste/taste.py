#!/usr/bin/env python3
# Reference taste model over a curated music archive.
# Every archive file counts equally; there are no negatives, so taste = how densely a sound sits inside his archive.
#   build              file embedding = mean of the MERT mid-layer windows (embed_archive.py), centred + L2-normalised;
#                      score = mean cosine to the K nearest RELEASES (one file per folder; sample packs can't flood it);
#                      two models, like compared with like: 'tracks' (files >= 60 s in focus genres: Dubstep, DubstepMix2023,
#                      Techno, Industrial, African Music, Ambient) and 'samples' (every file < 60 s: packs, loops, one-shots);
#                      taste_pct = density percentile within the model; relative_pct (density / the neighbours' own) is reported, not used.
#   score FILE|DIR...  embeds with the same windows and model, prints one JSON line per file:
#                      taste_pct (percentile among archive files), knn_sim, nearest archive tracks (the reasons),
#                      the folder mix of the 50 nearest, and max_sim (>= 0.97: possible near-copy of an archive track).
# usage: taste.py build | taste.py score FILE_OR_DIR [...]   (run in the audio-taste env)
import os, sys, json
sys.path = [p for p in sys.path if p and os.path.abspath(p) != os.path.dirname(os.path.abspath(__file__))]   # profile.py here shadows the stdlib
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); os.environ.setdefault('HF_HOME', HERE + '/models/hf'); EMB = HERE + '/embeddings'
MODELS = {'tracks': HERE + '/taste-tracks.npz', 'samples': HERE + '/taste-samples.npz'}; TRACK_S = 60.0   # like is compared with like
# The tracks model uses focus genres only (musique concrete / noise / academic would pull everything toward test signals).
FOCUS = {'Dubstep', 'DubstepMix2023', 'Techno', 'Industrial', 'African Music', 'Ambient'}
K, DUP, NCAL, SEED = 25, 0.995, 6000, 1202

def load_archive():
    rows = [json.loads(l) for l in open(EMB + '/index.jsonl')]
    rows = [r for r in rows if not r['err'] and r['nwin'] > 0]
    by_shard = {}
    for r in rows: by_shard.setdefault(r['shard'], []).append(r)
    X, keep = [], []
    for s in sorted(by_shard):
        mid = np.load(EMB + '/shards/shard-%05d.npz' % s)['mid'].astype(np.float32)
        for r in by_shard[s]:
            X.append(mid[r['row0']:r['row0'] + r['nwin']].mean(0)); keep.append(r)
    return np.stack(X), keep

def norm(X, mu, W=None):
    Y = X - mu
    if W is not None: Y = Y @ W                                 # PCA whitening: simple signals stop sitting near everything
    return Y / (np.linalg.norm(Y, axis=-1, keepdims=True) + 1e-9)

def whitener(X, mu, dims=256, eps=1e-3):
    C = np.cov((X - mu).T); w, V = np.linalg.eigh(C); o = np.argsort(-w)[:dims]
    return (V[:, o] / np.sqrt(w[o] + eps * w[o].max())).astype(np.float32)

def knn(Y, q, rel, own=None):
    """mean cosine to the K nearest RELEASES (best file per parent folder); own = a release to leave out (calibration)."""
    s = Y @ q; s = np.where(s >= DUP, -1.0, s)
    cand = np.argpartition(-s, 4000)[:4000]; cand = cand[np.argsort(-s[cand])]
    got, seen = [], set()
    for i in cand:
        r = rel[i]
        if r == own or r in seen: continue
        seen.add(r); got.append(s[i])
        if len(got) == K: break
    return float(np.mean(got)), s

def release_knn_all(Y, rid, batch=1000, top=300):
    """for every archive file: mean cosine to its K nearest other releases, and those neighbours' indices."""
    d = np.zeros(len(Y), np.float32); nb = np.zeros((len(Y), K), np.int32)
    for a in range(0, len(Y), batch):
        S = Y[a:a + batch] @ Y.T
        S[S >= DUP] = -1.0; S[rid[None, :] == rid[a:a + batch, None]] = -1.0          # leave own release + duplicates out
        cand = np.argpartition(-S, top, axis=1)[:, :top]
        for j in range(S.shape[0]):
            c = cand[j][np.argsort(-S[j, cand[j]])]
            _, first = np.unique(rid[c], return_index=True)
            if len(first) < K:                                    # a big pack filled the top: search the whole row
                c = np.argsort(-S[j]); _, first = np.unique(rid[c], return_index=True)
            first.sort(); c = c[first[:K]]
            d[a + j] = S[j, c].mean(); nb[a + j] = c
    return d, nb

def build():
    Xall, rows_all = load_archive()
    for name, keep in (('tracks', lambda r: r['dur'] >= TRACK_S and r['top'] in FOCUS), ('samples', lambda r: r['dur'] < TRACK_S)):
        sel = [i for i, r in enumerate(rows_all) if keep(r)]; X = Xall[sel]; rows = [rows_all[i] for i in sel]
        mu = X.mean(0); W = whitener(X, mu) if os.environ.get('TASTE_WHITEN', '0') == '1' else None
        Y = norm(X, mu, W).astype(np.float32)
        rel = np.array([os.path.dirname(r['path']) for r in rows]); _, rid = np.unique(rel, return_inverse=True)
        d, nb = release_knn_all(Y, rid.astype(np.int32))
        lof = d / d[nb].mean(1)
        np.savez(MODELS[name], Y=Y.astype(np.float16), mu=mu, W=(W if W is not None else np.zeros(0)), d=d, rel=rel, cal_d=np.sort(d), cal_lof=np.sort(lof),
                 paths=np.array([r['path'] for r in rows]), tops=np.array([r['top'] for r in rows]))
        print(json.dumps({'model': name, 'archive_files': len(Y), 'releases': int(rid.max()) + 1, 'knn_k_releases': K,
                          'density_p5_p50_p95': [round(float(np.percentile(d, p)), 4) for p in (5, 50, 95)]}), flush=True)

def short(p):
    p = p.replace(os.environ.get('INKLING_ARCHIVE_DIR', './archive').rstrip('/') + '/', '')
    parts = p.split('/'); return ' / '.join(parts[-3:]) if len(parts) > 3 else p

def embed_files(paths):
    import importlib.util, torch
    sys.argv = [sys.argv[0]]   # embed_archive reads ROOT from argv at import; HERE stays off sys.path (profile.py would shadow the stdlib)
    spec = importlib.util.spec_from_file_location('embed_archive', HERE + '/embed_archive.py'); ea = importlib.util.module_from_spec(spec); spec.loader.exec_module(ea)
    from transformers import AutoModel, Wav2Vec2FeatureExtractor
    m = AutoModel.from_pretrained('m-a-p/MERT-v1-330M', trust_remote_code=True).to('cuda').half().eval()
    fe = Wav2Vec2FeatureExtractor.from_pretrained('m-a-p/MERT-v1-330M', trust_remote_code=True)
    out = {}
    for p in paths:
        wins = []
        for ss, t in ea.windows(ea.probe(p)):
            a = ea.decode(p, ss, t)
            if a.size >= ea.SR: wins.append(a)
        if not wins: out[p] = None; continue
        with torch.no_grad():
            v = []
            for a in wins:
                x = fe(a, sampling_rate=ea.SR, return_tensors='pt')['input_values'].to('cuda').half()
                hs = m(x, output_hidden_states=True).hidden_states
                v.append(torch.stack([hs[i][0].float().mean(0) for i in range(6, 19)]).mean(0).cpu().numpy())
        out[p] = np.mean(v, 0)
    return out

def score(args):
    sys.argv = sys.argv[:1]
    files = []
    for a in args:
        if os.path.isdir(a):
            for r, ds, fs in os.walk(a): files += [os.path.join(r, x) for x in sorted(fs) if x.lower().endswith(('.wav', '.flac', '.mp3', '.ogg'))]
        else: files.append(a)
    cache_p = HERE + '/query-cache.json'                      # query embeddings keyed by path + mtime + size
    try: cache = json.load(open(cache_p))
    except Exception: cache = {}
    key = lambda p: '%s|%d|%d' % (os.path.abspath(p), os.stat(p).st_mtime_ns, os.stat(p).st_size)
    todo = [p for p in files if key(p) not in cache]
    for p, v in (embed_files(todo) if todo else {}).items(): cache[key(p)] = None if v is None else [float(x) for x in v]
    json.dump(cache, open(cache_p, 'w'))
    E = {p: (None if cache[key(p)] is None else np.array(cache[key(p)], np.float32)) for p in files}; loaded = {}
    for p in files:
        if E[p] is None: print(json.dumps({'file': p, 'error': 'shorter than 1 s or undecodable'})); continue
        dur = float(__import__('subprocess').run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p], capture_output=True, text=True).stdout.strip() or 0)
        name = 'tracks' if dur >= TRACK_S else 'samples'
        if name not in loaded: loaded[name] = np.load(MODELS[name])
        M = loaded[name]; Y = M['Y'].astype(np.float32); mu = M['mu']; d_all = M['d']; paths = M['paths']; tops = M['tops']; rel = M['rel']
        W = M['W'] if M['W'].size else None
        q = norm(E[p], mu, W).astype(np.float32); k, s = knn(Y, q, rel)
        order = np.argsort(-s); near, seen, mix = [], set(), {}
        for i in order:                                        # the archive holds duplicate copies; list each track once
            if short(str(paths[i])) in seen: continue
            seen.add(short(str(paths[i]))); near.append(i)
            if len(near) == 5: break
        raw = Y @ q; nbr = []; seen_r = set()
        for i in order:
            if rel[i] in seen_r: continue
            seen_r.add(rel[i]); nbr.append(i)
            if len(nbr) == K: break
        for i in order[:50]: mix[str(tops[i])] = mix.get(str(tops[i]), 0) + 1
        lof = k / float(d_all[nbr].mean()); pct = lambda arr, v: round(100.0 * np.searchsorted(arr, v) / len(arr), 1)
        print(json.dumps({'file': p, 'model': name, 'taste_pct': pct(M['cal_d'], k), 'relative_pct': pct(M['cal_lof'], lof), 'knn_sim': round(k, 4),
                          'max_sim': round(float(raw.max()), 4), 'nearest': [[short(str(paths[i])), round(float(s[i]), 3)] for i in near],
                          'folder_mix_50': dict(sorted(mix.items(), key=lambda kv: -kv[1]))}), flush=True)

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'build': build()
    elif len(sys.argv) > 2 and sys.argv[1] == 'score': score(sys.argv[2:])
    else: print(__doc__ if __doc__ else 'usage: taste.py build | taste.py score FILE_OR_DIR [...]')
