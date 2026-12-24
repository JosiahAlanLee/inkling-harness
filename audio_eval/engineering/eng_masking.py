"""Estimate kick/bass overlap using aligned Leviathan-exported WAV lanes."""

from pathlib import Path
import re
import subprocess

import numpy as np
from scipy import signal

from eng_analysis import (BLOCK, EPS, SR, band_filter, db, decode, local_file,
                          wait_for_playtest, windows_of_power)

HOP = SR // 100
REGIONS = ((40, 60), (60, 80), (80, 100), (100, 120))
KICK_NAMES = (r'kick|bd', r'anadrum|k26')
BASS_NAMES = (r'bass(?:line)?|sub(?:bass)?', r'acid')


def matches(path, patterns):
    stem = re.sub(r'(?<=\d)(?=[a-zA-Z])', '-', path.stem.casefold())
    return any(re.search(rf'(?:^|[ _.-])(?:{role})(?:$|[ _.-])', stem) for role in patterns)


def select_lanes(paths, names):
    for pattern in names:
        found = [path for path in paths if matches(path, [pattern])]
        if found:
            return found
    return []


def envelopes(paths, expected_seconds):
    regions = ((40, 120), *REGIONS)
    combined = None
    for path in paths:
        wait_for_playtest()
        x, _, _ = decode(local_file(path), 0, expected_seconds + 0.06)
        if abs(len(x) / SR - expected_seconds) > 0.05:
            raise ValueError(f'{path.name} length differs from the master by more than 50 ms')
        filtered_powers = []
        for lo, hi in regions:
            sos = band_filter(lo, hi)
            memory = np.zeros((2, 2, 2), dtype=np.float32)
            slices = []
            for start in range(0, len(x), BLOCK):
                filtered, memory = signal.sosfilt(sos, x[start:start + BLOCK], axis=0, zi=memory)
                slices.append(windows_of_power(filtered, HOP))
            filtered_powers.append(np.concatenate(slices))
        del x
        lane = np.asarray(filtered_powers)
        if combined is None:
            combined = lane
        else:
            common = min(combined.shape[1], lane.shape[1])
            combined = combined[:, :common] + lane[:, :common]
    return combined


def measure_masking(directory, expected_seconds):
    if directory is None:
        return {'status': 'unmeasured', 'reason': 'No aligned kick and bass stems supplied.'}
    directory = Path(directory)
    if not directory.is_dir():
        return {'status': 'unavailable', 'reason': f'Stem directory does not exist: {directory}'}
    candidates = sorted(path for path in directory.iterdir() if path.suffix.casefold() == '.wav')
    kicks = select_lanes(candidates, KICK_NAMES)
    basses = select_lanes([path for path in candidates if path not in kicks], BASS_NAMES)
    if not kicks or not basses:
        return {'status': 'unavailable', 'reason': 'Kick or bass lane could not be identified from the WAV names.'}

    try:
        kick = envelopes(kicks, expected_seconds)
        bass = envelopes(basses, expected_seconds)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        return {'status': 'unavailable', 'reason': str(error)}
    n = min(kick.shape[1], bass.shape[1])
    k = kick[0, :n]
    b = bass[0, :n]
    k_floor = float(db(k.max())) - 22
    # The 40–120 Hz envelope's rise precedes the low-frequency peak. Record
    # the steepest increase in the 40 ms leading into each prominent hit.
    hits, _ = signal.find_peaks(np.r_[float(db(EPS)), db(k), float(db(EPS))],
                                prominence=4, height=k_floor, distance=10)
    hits -= 1
    if not len(hits) or k.max() <= EPS:
        return {'status': 'unavailable', 'reason': 'No kick onsets detected in 40–120 Hz.'}
    rises = np.diff(db(k), prepend=float(db(EPS)))
    onsets = [max(0, hit - 4) + int(np.argmax(rises[max(0, hit - 4):hit + 1]))
              for hit in hits]
    active_bass = b[b > max(EPS, b.max() * 10 ** (-45 / 10))]
    bass_floor = max(1e-8, float(np.percentile(active_bass, 90)) * 10 ** (-24 / 10)) if len(active_bass) else 1e-8
    overlap = []
    band_scores = np.zeros(len(REGIONS))
    for hit, onset in zip(hits, onsets):
        before, after = max(0, onset - 5), min(n, onset + 6)
        if np.any(b[before:after] >= bass_floor):
            overlap.append(onset / 100)
            near_kick = kick[1:, max(0, hit - 2):min(n, hit + 3)].max(axis=1)
            near_bass = bass[1:, before:after].max(axis=1)
            band_scores += np.minimum(near_kick, near_bass)
    lo, hi = REGIONS[int(band_scores.argmax())]
    return {'status': 'measured', 'kick_lanes': [path.name for path in kicks],
            'bass_lanes': [path.name for path in basses], 'window_ms': 50,
            'bass_threshold_dbfs': float(db(bass_floor)),
            'kick_onsets': len(onsets), 'overlap_onsets': len(overlap),
            'overlap_pct': 100 * len(overlap) / len(onsets), 'overlap_onsets_s': overlap,
            'overlap_band_hz': [lo, hi] if overlap else None,
            'dominant_hz': (lo + hi) / 2 if overlap else None}
