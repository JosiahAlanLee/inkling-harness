"""Stereo measurements shared by the meter and reference-card builder."""

from functools import lru_cache
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import subprocess
from threading import Thread
import time

import numpy as np
from scipy import fft, signal

import comfort_check

SR = 48000
STEP = SR // 10
HOP = SR // 20
FFT_SIZE = 32768
BLOCK = SR * 5
EPS = 1e-20
BANDS = {
    'sub_20_80': (20, 80), 'bass_80_250': (80, 250), 'lowmid_250_800': (250, 800),
    'mid_800_2k': (800, 2000), 'high_2k_6k': (2000, 6000), 'air_6k_20k': (6000, 20000),
}
OCTAVES = (25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630,
           800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000)
OCTAVE_KEYS = tuple(f'octave_{hz:g}_db' for hz in OCTAVES)
MASKING_KEYS = ('masking_overlap_pct', 'masking_kick_onsets', 'masking_overlap_onsets',
                'masking_dominant_hz')
PAUSE_FLAG = Path(os.environ.get('INKLING_PAUSE_FLAG', str(Path.home() / '.inkling-pause')))
ARCHIVE_ROOT = Path(os.environ.get('INKLING_ARCHIVE_ROOT', str(Path.home() / 'audio-archive')))
# Existing comfort gate reads this environment variable. Record the active level in the cache.
VERSION = f'1-comfort-{comfort_check.RELAX:g}'
EBU_FRAME = re.compile(
    r't:\s*([\d.]+).*?S:\s*(-?[\d.]+).*?FTPK:\s*(\S+)\s+(\S+)\s+dBFS')
EBU_SUMMARY = {
    'integrated_lufs': re.compile(r'I:\s*(-?[\d.]+)\s+LUFS'),
    'lra_lu': re.compile(r'LRA:\s*(-?[\d.]+)\s+LU'),
    'true_peak_dbtp': re.compile(r'Peak:\s*(-?[\d.]+)\s+dBFS'),
}


def wait_for_playtest():
    while PAUSE_FLAG.exists():
        time.sleep(5)


def local_file(path):
    """Do not follow archive symlinks outside ARCHIVE_ROOT."""
    source = Path(path).expanduser()
    resolved = source.resolve(strict=True)
    if (ARCHIVE_ROOT.exists() and source.absolute().is_relative_to(ARCHIVE_ROOT)
            and not resolved.is_relative_to(ARCHIVE_ROOT.resolve())):
        raise ValueError('input resolves outside ARCHIVE_ROOT')
    if not resolved.is_file():
        raise ValueError('input is not a regular file')
    return resolved


def probe(path):
    result = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
         '-of', 'default=nw=1:nk=1', str(path)], capture_output=True, text=True, check=True)
    duration = float(result.stdout.strip())
    if not np.isfinite(duration) or duration <= 0:
        raise ValueError('no positive audio duration')
    return duration


def db(power):
    return 10 * np.log10(np.maximum(power, EPS))


def dbfs(amplitude):
    return 20 * np.log10(np.maximum(amplitude, 1e-10))


def decode(path, start, length, loudness=False):
    cmd = ['ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-xerror',
           '-v', 'info' if loudness else 'error', '-threads', '1']
    if start:
        cmd += ['-ss', f'{start:.6f}']
    cmd += ['-i', str(path), '-map', '0:a:0', '-vn', '-sn', '-dn', '-filter_threads', '1']
    filters = f'aformat=sample_fmts=flt:sample_rates={SR}:channel_layouts=stereo'
    if length:
        filters += f',atrim=duration={length:.6f}'
    if loudness:
        filters += ',asetpts=PTS-STARTPTS,ebur128=peak=true'
    cmd += ['-af', filters, '-f', 'f32le', '-']
    frames, summary, messages = [], {}, []

    def read_log(stream):
        for raw in stream:
            line = raw.decode(errors='replace')
            match = EBU_FRAME.search(line)
            if match:
                stamp, short, left, right = map(float, match.groups())
                frames.append((stamp, short, max(left, right)))
                continue
            if 't:' in line and 'FTPK:' in line:
                continue
            for key, pattern in EBU_SUMMARY.items():
                match = pattern.search(line)
                if match:
                    summary[key] = float(match[1])
            if 'error' in line.casefold() or 'invalid' in line.casefold():
                messages.append(line.strip())

    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        reader = Thread(target=read_log, args=(process.stderr,))
        reader.start()
        try:
            raw = process.stdout.read()
        finally:
            reader.join()
        code = process.wait()
    if code or not raw:
        raise ValueError(f'ffmpeg decode failed ({code}): {" ".join(messages[-3:])}')
    return np.frombuffer(raw, dtype='<f4').reshape(-1, 2), frames, summary


def correlation(left, right, cross):
    denominator = np.sqrt(max(left, 0) * max(right, 0))
    return float(np.clip(cross / denominator, -1, 1)) if denominator > EPS else None


def power_ratio(numerator, denominator, scale=1):
    return float(scale * numerator / denominator) if denominator > EPS else None


@lru_cache(maxsize=1)
def spectrum_setup():
    hz = fft.rfftfreq(FFT_SIZE, 1 / SR)
    # Exact geometric spacing from 1 kHz, with the familiar nominal centre labels.
    centres = 1000 * 10 ** (np.arange(-16, 13) / 10)
    edges = np.r_[centres / 10 ** 0.05, centres[-1] * 10 ** 0.05]
    band_slices = [slice(*np.searchsorted(hz, edges)) for edges in BANDS.values()]
    octave_edges = np.searchsorted(hz, edges)
    return (signal.windows.hann(FFT_SIZE, sym=False).astype(np.float32),
            band_slices, octave_edges, np.searchsorted(hz, 120))


def spectrum(x, metrics):
    window, bands, octave_edges, bass_end = spectrum_setup()
    powers = np.zeros((FFT_SIZE // 2 + 1, 3))
    chunk_frames = 16
    for start in range(0, len(x), chunk_frames * FFT_SIZE):
        block = x[start:start + chunk_frames * FFT_SIZE]
        if len(block) % FFT_SIZE:
            block = np.pad(block, ((0, FFT_SIZE - len(block) % FFT_SIZE), (0, 0)))
        blocks = block.reshape(-1, FFT_SIZE, 2) * window[None, :, None]
        result = fft.rfft(blocks, axis=1)
        l, r = result.transpose(2, 0, 1)
        powers[:, 0] += (l.real ** 2 + l.imag ** 2).sum(axis=0, dtype=np.float64)
        powers[:, 1] += (r.real ** 2 + r.imag ** 2).sum(axis=0, dtype=np.float64)
        powers[:, 2] += (l.real * r.real + l.imag * r.imag).sum(axis=0, dtype=np.float64)
    powers[1:-1] *= 2  # Fold negative frequencies into the one-sided sums.
    left, right, cross = powers.T
    mid = np.maximum((left + right + 2 * cross) / 4, 0)
    side = np.maximum((left + right - 2 * cross) / 4, 0)
    stereo = mid + side
    total_mid, total_stereo = mid.sum(), stereo.sum()
    for (key, band) in zip(BANDS, bands):
        metrics[f'{key}_share_pct'] = power_ratio(mid[band].sum(), total_mid, 100)
        metrics[f'{key}_correlation'] = correlation(left[band].sum(), right[band].sum(), cross[band].sum())
        metrics[f'{key}_side_mid_db'] = (float(db(side[band].sum() / mid[band].sum()))
                                         if mid[band].sum() > EPS else None)
    metrics['bass_side_share_pct'] = power_ratio(side[1:bass_end].sum(), stereo[1:bass_end].sum(), 100)

    curve = []
    for key, lo, hi in zip(OCTAVE_KEYS, octave_edges[:-1], octave_edges[1:]):
        fraction = power_ratio(stereo[lo:hi].sum(), total_stereo)
        level = float(db(fraction)) if fraction is not None else None
        metrics[key] = level
        curve.append(level)
    indices = [i for i, hz in enumerate(OCTAVES) if 100 <= hz <= 10000]
    metrics['tonal_tilt_db_oct'] = (
        float(np.polyfit(np.log2(np.array(OCTAVES)[indices]), np.array(curve)[indices], 1)[0])
        if total_stereo > EPS else None)


@lru_cache(maxsize=None)
def band_filter(lo, hi):
    # Float32 and two biquads per band keep the whole-file crest pass bounded.
    return signal.butter(2, (lo, hi), 'bandpass', fs=SR, output='sos').astype(np.float32)


def windows_of_power(block, hop):
    full, rest = divmod(len(block), hop)
    result = np.square(block[:full * hop]).reshape(full, hop, 2).mean(axis=(1, 2), dtype=np.float64)
    if rest:
        result = np.r_[result, np.square(block[-rest:]).mean(dtype=np.float64)]
    return result


def onset_indices(energy):
    if len(energy) < 3 or np.max(energy) <= EPS:
        return np.array([], dtype=int)
    active = energy[energy > max(EPS, np.max(energy) * 1e-4)]
    if not len(active):
        return np.array([], dtype=int)
    # Relative prominence and a low absolute floor avoid treating tails as hits.
    level = db(energy)
    hits, _ = signal.find_peaks(level, distance=3, prominence=2,
                                height=float(db(np.percentile(active, 40))) - 3)
    return hits


def dynamics(x, metrics, locations, start):
    peak = np.zeros(len(BANDS))
    squares = np.zeros(len(BANDS))
    state = np.zeros((len(BANDS), 2, 2, 2), dtype=np.float32)
    short = []
    for pos in range(0, len(x), BLOCK):
        block = x[pos:pos + BLOCK]
        frame = []
        for i, ((lo, hi), history) in enumerate(zip(BANDS.values(), state)):
            filtered, state[i] = signal.sosfilt(band_filter(lo, hi), block, axis=0, zi=history)
            peak[i] = max(peak[i], np.abs(filtered).max())
            frame.append(windows_of_power(filtered, HOP))
            # The partial final 50 ms window must carry its actual duration.
            weights = np.full(len(frame[-1]), HOP)
            weights[-1] = (len(block) - 1) % HOP + 1
            squares[i] += frame[-1] @ weights
        short.append(np.array(frame))
    powers = np.concatenate(short, axis=1)
    for i, key in enumerate(BANDS):
        rms_power = squares[i] / len(x)
        metrics[f'{key}_crest_db'] = float(dbfs(peak[i]) - db(rms_power)) if rms_power > EPS else None
    low = powers[:2].sum(axis=0)
    bed = powers[2:].sum(axis=0)
    hits = onset_indices(low)
    hits = hits[(hits >= 3) & (hits + 4 <= len(bed))]
    if len(hits):
        before = (bed[hits - 3] + bed[hits - 2]) / 2
        after = (bed[hits + 1] + bed[hits + 2]) / 2
        active = before > max(EPS, np.max(bed) * 1e-4)
        hits, before, after = hits[active], before[active], after[active]
    metrics['pumping_onset_count'] = int(len(hits))
    dips = db(before) - db(after) if len(hits) else np.array([])
    metrics['pumping_depth_db'] = float(np.median(dips)) if len(dips) else None
    if len(dips):
        locations['pumping_depth_db'] = [start + (hits[i] + 0.5) / 20
                                         for i in np.argsort(dips)[-3:][::-1]]
    for key, power in zip(('high', 'air'), powers[-2:]):
        width = min(60, len(power))
        averaged = np.convolve(power, np.ones(width) / width, mode='valid')
        top = int(np.argmax(averaged))
        end = min((top + width) / 20, len(x) / SR)
        locations[f'loudest_{key}_window'] = [start + top / 20, start + end]
        metrics[f'loudest_{key}_window_dbfs'] = float(db(averaged[top]))


def peak_stats(x, metrics, locations, start):
    peaks, max_positions = [], []
    lr = np.zeros(2)
    squares = np.zeros(2)
    cross = 0
    for pos in range(0, len(x), BLOCK):
        block = x[pos:pos + BLOCK]
        absmax = np.abs(block).max(axis=1)
        full, tail = divmod(len(block), STEP)
        peaks.extend(absmax[:full * STEP].reshape(-1, STEP).max(axis=1))
        if tail:
            peaks.append(absmax[-tail:].max())
        max_positions.append(pos + int(absmax.argmax()))
        lr += block.sum(axis=0, dtype=np.float64)
        squares += np.square(block).sum(axis=0, dtype=np.float64)
        cross += (block[:, 0] * block[:, 1]).sum(dtype=np.float64)

    peaks = np.asarray(peaks)
    sample_peak = float(peaks.max())
    metrics['sample_peak_dbfs'] = float(dbfs(sample_peak))
    rms_power = squares.sum() / (2 * len(x))
    metrics['rms_dbfs'] = float(db(rms_power))
    metrics['crest_db'] = float(dbfs(sample_peak) - db(rms_power)) if rms_power > EPS else None
    metrics['stereo_correlation'] = correlation(*(squares - lr * lr / len(x)),
                                                cross - np.prod(lr) / len(x))
    metrics['left_right_balance_db'] = (float(db(squares[0]) - db(squares[1]))
                                         if squares.sum() > EPS else None)
    locations['sample_peak_dbfs'] = [start + max(max_positions, key=lambda i: np.abs(x[i]).max()) / SR]

    near_count, run_count, longest = 0, 0, 0
    first_runs = []
    if sample_peak > 0:
        near = sample_peak * 10 ** (-1 / 20)
        flat = sample_peak * 10 ** (-0.1 / 20)
        for pos in range(0, len(x), BLOCK):
            near_count += np.count_nonzero(np.abs(x[pos:pos + BLOCK]).max(axis=1) >= near)
        for channel in x.T:
            for sign in (1, -1):
                over = channel >= flat if sign == 1 else channel <= -flat
                edges = np.flatnonzero(np.diff(over, prepend=False, append=False))
                lengths = edges[1::2] - edges[::2]
                runs = lengths >= 3
                run_count += int(runs.sum())
                if np.any(runs):
                    longest = max(longest, int(lengths.max()))
                    first_runs.extend(edges[::2][runs][:3])
    metrics['near_ceiling_pct'] = 100 * near_count / len(x)
    metrics['flat_top_runs'] = run_count
    metrics['flat_top_runs_per_min'] = run_count * 60 * SR / len(x)
    metrics['flat_top_longest_samples'] = longest
    if first_runs:
        times = sorted({int(p) // HOP * HOP for p in first_runs})
        locations['flat_top_runs'] = [start + p / SR for p in times[:3]]
        locations['flat_top_runs_per_min'] = locations['flat_top_runs']
        locations['flat_top_longest_samples'] = locations['flat_top_runs']
    return peaks


def loudness_stats(frames, summary, sample_peaks, metrics, locations, start):
    metrics.update({key: summary.get(key) for key in EBU_SUMMARY})
    integrated, true_peak = metrics['integrated_lufs'], metrics['true_peak_dbtp']
    metrics['plr_db'] = true_peak - integrated if integrated is not None and true_peak is not None else None
    metrics['max_short_term_lufs'] = None
    metrics['median_psr_db'] = None
    metrics['intersample_over_blocks'] = 0
    metrics['intersample_over_pct'] = 0.0
    if not frames:
        metrics['intersample_over_db'] = None
        return
    times, short, peaks = np.asarray(frames).T
    full_windows = (times >= 2.9999) & (short > -70)
    if np.any(full_windows):
        win_end = int(np.argmax(np.where(full_windows, short, -np.inf)))
        metrics['max_short_term_lufs'] = float(short[win_end])
        locations['loudest_short_term_window'] = [start + times[win_end] - 3, start + times[win_end]]
        aligned = np.lib.stride_tricks.sliding_window_view(peaks, 30).max(axis=1)
        psr = aligned[full_windows[29:]] - short[29:][full_windows[29:]]
        finite = psr[np.isfinite(psr)]
        if len(finite):
            metrics['median_psr_db'] = float(np.median(finite))
    if true_peak is not None:
        top = int(np.argmax(peaks))
        locations['true_peak_dbtp'] = [start + max(0, times[top] - 0.1), start + times[top]]
    n = min(len(sample_peaks), len(peaks))
    overs = (peaks[:n] > 0) & (sample_peaks[:n] <= 1)
    metrics['intersample_over_blocks'] = int(overs.sum())
    metrics['intersample_over_pct'] = 100 * float(overs.mean()) if n else 0.0
    metrics['intersample_over_db'] = float(peaks[:n][overs].max()) if np.any(overs) else 0.0
    locations['intersample_over_db'] = [start + max(0, times[i] - 0.1)
                                       for i in np.flatnonzero(overs)[:3]]
    locations['intersample_over_pct'] = locations['intersample_over_db']


@lru_cache(maxsize=1)
def comfort_thresholds():
    return comfort_check.load_thresholds()


def measure(path, *, duration=None, crop_long=False):
    path = local_file(path)
    duration = probe(path) if duration is None else duration
    length = 600 if crop_long and duration > 900 else None
    start = (duration - length) / 2 if length else 0.0
    metrics, locations = {}, {}
    x, frames, summary = decode(path, start, length, loudness=True)
    if not summary.keys() >= EBU_SUMMARY.keys() and (len(x) >= STEP and np.any(x)):
        raise ValueError('ffmpeg did not return a complete EBU R128 summary')
    sample_peaks = peak_stats(x, metrics, locations, start)
    spectrum(x, metrics)
    dynamics(x, metrics, locations, start)
    loudness_stats(frames, summary, sample_peaks, metrics, locations, start)
    measured_seconds = len(x) / SR
    del x
    try:
        comfort = comfort_check.check(path, comfort_thresholds(), duration)
    except (ValueError, subprocess.SubprocessError) as error:
        comfort = {'verdict': 'ERROR', 'why': [str(error)]}
    for key in ('band_high', 'band_air', 'shimmer_p90', 'hf_transient_db', 'steady_hf_tone_s'):
        value = comfort.get(key)
        if value is not None and key in ('band_high', 'band_air', 'shimmer_p90'):
            value *= 100
        suffix = '_pct' if key in ('band_high', 'band_air', 'shimmer_p90') else ''
        metrics[f'comfort_{key}{suffix}'] = value
    return {'version': VERSION, 'file': str(path), 'duration_s': duration, 'start_s': start,
            'measured_s': measured_seconds, 'cropped': bool(length),
            'metrics': metrics, 'locations_s': locations, 'comfort': comfort}
