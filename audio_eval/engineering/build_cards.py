#!/usr/bin/env python3
"""Build Inkling's local engineering reference cards and resume from measured files."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
for variable in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[variable] = '1'

import numpy as np

from card_report import write_card, write_index, write_owner_comparison
from eng_analysis import (ARCHIVE_ROOT, MASKING_KEYS, VERSION, local_file, measure, probe,
                          wait_for_playtest)

ARCHIVE = Path(os.environ.get('INKLING_ARCHIVE_DIR', str(ARCHIVE_ROOT / 'Archive')))
LIVE = Path(os.environ.get('INKLING_LIVE_DIR', str(ARCHIVE_ROOT / 'LiveRecordings')))
TASTE = Path(os.environ.get('AUDIO_TASTE_DIR', str(Path(__file__).resolve().parent.parent / 'taste')))
ELECTRO_PROFILE = TASTE / 'profiles/electro-profile.json'
SEED = 1202
CAP = 400
PERCENTILES = (10, 25, 50, 75, 90)
GENRES = (
    'Electro', 'Disco', 'House', 'Techno', 'Minimal + TechHouse', 'IDM', 'Breakbeat',
    'Industrial', 'Rave', 'Dubstep', 'UKG', 'Ambient', 'Academic Electronic',
    'Berlin School', 'Chiptune', 'Downtempo + Fourth World', 'DubstepMix2023',
    'EDM2010', 'Footwork + juke', 'Grime', 'Hardstyle', 'Noise', 'UK Funky',
)
AUDIO = frozenset(('.flac', '.wav', '.aif', '.aiff', '.aifc', '.mp3', '.mp2', '.m4a', '.aac',
                   '.ogg', '.opus', '.alac', '.wma', '.ape', '.m4b', '.mka', '.wv', '.caf'))
SKIP_OWNER_FOLDERS = {'dx7 patches', 'samples', 'audio files', 'project file backups',
                      'stems', 'loops', 'one shots', 'one-shots'}
OWNER_STEM = re.compile(
    r'(?:^|[ _.-])(?:stems?|loops?|one[ _-]?shots?|bip)(?:$|[ _.-])'
    r'|^\d+[- ](?:audio|midi|kick|snare|bass|drums?|hat|perc|return|track)\b'
    r'|^ultranovajam\s+.+', re.I)


def slug(name):
    return re.sub(r'[^a-z0-9]+', '-', name.casefold()).strip('-')


def walk_audio(root, owner=False):
    errors = []

    def on_error(error):
        errors.append({'file': str(error.filename), 'error': str(error)})

    for directory, children, filenames in os.walk(root, onerror=on_error):
        children[:] = sorted(name for name in children if not name.startswith('.')
                             and (not owner or name.casefold() not in SKIP_OWNER_FOLDERS))
        for name in sorted(filenames):
            path = Path(directory, name)
            if path.suffix.casefold() not in AUDIO or name.startswith('.'):
                continue
            if not owner or not OWNER_STEM.search(path.stem):
                yield path, None
    for error in errors:
        yield None, error


def release_for(path, root):
    if path.parent == root:
        return path
    release = path.parent
    while release.parent != root and re.fullmatch(
        r'(?:cd|disc|disk|vinyl|side)[ _.-]*[a-z0-9]+', release.name, re.I
    ):
        release = release.parent
    return release


def sample_groups(paths, root, *, seed=SEED, electro=False):
    groups = defaultdict(list)
    for path in sorted(paths, key=str):
        release = path.parent if electro else release_for(path, root)
        groups[release].append(path)
    rng = random.Random(seed)
    sample = []
    for release in sorted(groups, key=str):
        group = groups[release]
        sample.extend(rng.sample(group, min(2, len(group))))
    return sample


def electro_sample():
    profile = json.loads(ELECTRO_PROFILE.read_text())
    saved = profile['sample']
    paths = []
    with (TASTE / 'embeddings/index.jsonl').open() as index:
        for line in index:
            row = json.loads(line)
            if (row['top'] == 'Electro' and row['dur'] >= 60
                    and not row['err'] and row['nwin'] > 0):
                paths.append(Path(row['path']))
    original = sample_groups(paths, ARCHIVE / 'Electro', seed=saved['seed'], electro=True)
    refs = [Path(row['path']) for row in profile['references']]
    if len(original) != saved['tracks'] or not set(refs).issubset(original):
        raise ValueError(f'Electro reconstruction yielded {len(original)} tracks and {len(set(refs) - set(original))} missing references')
    others = sorted(set(original) - set(refs))
    return sorted(refs + random.Random(SEED).sample(others, min(CAP - len(refs), len(others)))), {
        'candidate_tracks': len(original), 'explicit_references_retained': len(refs),
        'notes': f'Reconstructed the original {len(original)}-track Electro sample by its index '
                 'and seed, retained every named reference, and seeded the cap from the remaining tracks.',
    }


def scan(root, owner=False):
    if not root.is_dir():
        return [], [{'file': str(root), 'error': 'source directory does not exist'}]
    paths, errors = [], []
    for path, error in walk_audio(root, owner):
        if error:
            errors.append(error)
        else:
            paths.append(path)
    return paths, errors


def eligible_owner(path):
    wait_for_playtest()
    try:
        seconds = probe(local_file(path))
        return path, seconds if seconds >= 60 else None, None
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return path, None, describe_error(error)


def describe_error(error):
    stderr = getattr(error, 'stderr', None)
    message = str(error)
    if isinstance(stderr, bytes):
        stderr = stderr.decode(errors='replace')
    return f'{message}: {stderr.strip()}' if stderr else message


def task(path, known_duration):
    wait_for_playtest()
    try:
        return measure(path, duration=known_duration, crop_long=True), None
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return None, describe_error(error)


def cache_key(path):
    st = local_file(path).stat()
    return str(path), st.st_size, st.st_mtime_ns, VERSION


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def stats(results):
    points = sorted({key for row in results for key in row['metrics']} | set(MASKING_KEYS))
    summary = {}
    for key in points:
        values = [row['metrics'].get(key) for row in results]
        values = [value for value in values if value is not None and np.isfinite(value)]
        summary[key] = {'n': len(values), **(
            {f'p{p}': float(value) for p, value in zip(PERCENTILES, np.percentile(values, PERCENTILES))}
            if values else {f'p{p}': None for p in PERCENTILES})}
    return summary


def make_card(name, results, errors, elapsed, metadata):
    verdicts = Counter(row['comfort']['verdict'] for row in results)
    valid = len(results) - verdicts['ERROR']
    return {
        'version': VERSION, 'name': name, 'slug': slug(name), 'n': len(results), 'sample': metadata,
        'elapsed_s': round(elapsed, 2), 'cropped_tracks': sum(row['cropped'] for row in results),
        'audio_hours_measured': round(sum(row['measured_s'] for row in results) / 3600, 3),
        'comfort': {'pass_pct': 100 * verdicts['PASS'] / valid if valid else None,
                    'valid': valid, 'relax': float(VERSION.rsplit('-', 1)[1]),
                    **{key: verdicts[key] for key in ('PASS', 'WARN', 'FAIL', 'ERROR')}},
        'percentiles': stats(results),
        'tracks': [{'path': row['file'], 'duration_s': row['duration_s'],
                    'start_s': row['start_s'], 'measured_s': row['measured_s'],
                    'comfort': row['comfort']['verdict']} for row in results],
        'unreadable': errors + [{'file': row['file'], 'error': '; '.join(row['comfort']['why']),
                                 'stage': 'comfort'}
                                for row in results if row['comfort']['verdict'] == 'ERROR'],
    }


def collect(paths, durations, errors, cache, pool, name):
    pending, results, hits = [], [], 0
    started = time.monotonic()
    for path in paths:
        try:
            key = cache_key(path)
        except (OSError, ValueError) as error:
            errors.append({'file': str(path), 'error': describe_error(error)})
            continue
        cached = cache.execute('SELECT data FROM measurements WHERE path=? AND size=? AND mtime=? AND version=?', key).fetchone()
        if cached:
            results.append(json.loads(cached[0]))
            hits += 1
        else:
            pending.append((path, key, pool.submit(task, path, durations.get(path))))
    for i, (path, key, future) in enumerate(pending, start=1):
        row, error = future.result()
        if error:
            errors.append({'file': str(path), 'error': error})
        else:
            results.append(row)
            if row['comfort']['verdict'] != 'ERROR':
                cache.execute('INSERT OR REPLACE INTO measurements VALUES (?, ?, ?, ?, ?)',
                              (*key, json.dumps(row, ensure_ascii=False, allow_nan=False)))
                cache.commit()
        if i % 25 == 0:
            print(f'{name}: {i}/{len(pending)} processed, {hits} cached', flush=True)
    print(f'{name}: {len(results)}/{len(paths)} measured, {len(errors)} read errors, '
          f'{hits} cached, {time.monotonic() - started:.1f} s analysis', flush=True)
    return sorted(results, key=lambda row: row['file']), hits


def selection(name):
    if name == 'Electro':
        paths, metadata = electro_sample()
        return paths, {}, [], metadata
    if name == 'live-takes':
        paths, errors = scan(LIVE)
        return sorted(paths), {}, errors, {'candidate_tracks': len(paths), 'notes': 'All raw audio takes.'}
    owner = name == 'my-tracks'
    root = ARCHIVE / ('My Tracks' if owner else name)
    paths, errors = scan(root, owner)
    durations = {}
    if owner:
        with ThreadPoolExecutor(max_workers=4) as probes:
            checked = probes.map(eligible_owner, paths)
            for path, seconds, error in checked:
                if error:
                    errors.append({'file': str(path), 'stage': 'duration', 'error': error})
                elif seconds is not None:
                    durations[path] = seconds
        paths = list(durations)
    sample = sample_groups(paths, root)
    if len(sample) > CAP:
        sample = random.Random(SEED).sample(sample, CAP)
    return sorted(sample), durations, errors, {
        'candidate_tracks': len(paths),
        'notes': ('Owner-folder full-track candidates after name, project-media and 60 s exclusions.'
                  if owner else 'All supported audio formats under the selected archive folder.'),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    archive_folders = sorted(path.name for path in ARCHIVE.iterdir() if path.is_dir())
    measurements = {}
    cards = []
    cache = sqlite3.connect(output.parent / 'measurements.sqlite3')
    cache.execute('CREATE TABLE IF NOT EXISTS measurements (path TEXT, size INTEGER, mtime INTEGER, '
                  'version TEXT, data TEXT NOT NULL, PRIMARY KEY(path, size, mtime, version))')
    with cache, ProcessPoolExecutor(max_workers=args.workers) as pool:
        for name in ('Electro', 'my-tracks', 'live-takes', *GENRES[1:]):
            card_start = time.monotonic()
            paths, durations, errors, metadata = selection(name)
            print(f'{name}: selected {len(paths)} tracks', flush=True)
            rows, hits = collect(paths, durations, errors, cache, pool, name)
            metadata.update({'selected_tracks': len(paths), 'seed': SEED,
                             'cap': CAP, 'tracks_per_release_cap': None if name == 'live-takes' else 2,
                             'cache_hits': hits})
            card = make_card(name, rows, errors, time.monotonic() - card_start, metadata)
            write_json(output / f'{card["slug"]}.json', card)
            write_card(output, card)
            if name in GENRES:
                measurements.update({row['file']: row for row in rows})
            cards.append(card)
    cache.close()
    pooled = sorted(measurements.values(), key=lambda row: row['file'])
    pool_start = time.monotonic()
    genre_errors = [error for card in cards if card['name'] in GENRES
                    for error in card['unreadable'] if error.get('stage') != 'comfort']
    pooled_card = make_card('pro-all', pooled, genre_errors, 0, {
        'selected_tracks': sum(card['sample']['selected_tracks'] for card in cards if card['name'] in GENRES),
        'cache_hits': 0, 'seed': SEED, 'cap': None, 'tracks_per_release_cap': None,
        'notes': 'Full pool of distinct files from all genre cards, each file weighted equally.',
    })
    pooled_card['elapsed_s'] = round(time.monotonic() - pool_start, 2)
    write_json(output / 'pro-all.json', pooled_card)
    write_card(output, pooled_card)
    cards.append(pooled_card)
    write_index(output, cards, archive_folders, GENRES, time.monotonic() - started)
    write_owner_comparison(output, {card['slug']: card for card in cards})
    print(f'Built {len(cards)} cards in {time.monotonic() - started:.1f} s', flush=True)


if __name__ == '__main__':
    main()
