#!/usr/bin/env python3
"""Measure a local stereo mix and compare it with an Inkling reference card."""

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
for variable in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[variable] = '1'

import numpy as np

from eng_analysis import BANDS, MASKING_KEYS, OCTAVES, OCTAVE_KEYS, measure, wait_for_playtest
from eng_masking import measure_masking

BAND_LABELS = ('20–80 Hz', '80–250 Hz', '250–800 Hz', '800 Hz–2 kHz', '2–6 kHz', '6–20 kHz')
GENERAL = {
    'integrated_lufs': ('Overall loudness', 'LU', 2),
    'lra_lu': ('Loudness range', 'LU', 2),
    'max_short_term_lufs': ('Loudest 3 seconds', 'LU', 2),
    'true_peak_dbtp': ('True peak', 'dB', 1),
    'plr_db': ('True peak above average loudness', 'dB', 2),
    'median_psr_db': ('Typical 3-second peak above loudness', 'dB', 2),
    'sample_peak_dbfs': ('Sample peak', 'dB', 1),
    'rms_dbfs': ('Average sample level', 'dB', 2),
    'crest_db': ('Sample peak above average level', 'dB', 2),
    'pumping_depth_db': ('Post-kick dip in the upper mix', 'dB', 1),
    'stereo_correlation': ('Left/right similarity', '', 0.15),
    'bass_side_share_pct': ('Bass energy in the stereo difference below 120 Hz', 'pp', 0.5),
    'left_right_balance_db': ('Left relative to right', 'dB', 1),
    'near_ceiling_pct': ('Time within 1 dB of peak', 'pp', 0.05),
    'flat_top_runs_per_min': ('Near-flat peak runs per minute', '', 15),
    'flat_top_longest_samples': ('Longest near-flat peak run', 'samples', 3),
    'intersample_over_db': ('Peak between samples above digital full scale', 'dB', 0.3),
    'intersample_over_pct': ('Time blocks with peaks between samples above full scale', 'pp', 0.05),
    'tonal_tilt_db_oct': ('Overall spectral slope', 'dB/oct', 0.5),
    'loudest_high_window_dbfs': ('Loudest 2–6 kHz window', 'dB', 3),
    'loudest_air_window_dbfs': ('Loudest 6–20 kHz window', 'dB', 3),
    'comfort_band_high_pct': ('Comfort-window 2–6 kHz share', 'pp', 2),
    'comfort_band_air_pct': ('Comfort-window high-frequency share', 'pp', 1),
    'comfort_shimmer_p90_pct': ('Sustained 4–10 kHz energy', 'pp', 2),
    'comfort_hf_transient_db': ('Sharp high-frequency hits', 'dB', 5),
    'comfort_steady_hf_tone_s': ('Longest steady high tone', 's', 0.5),
}
BAND_FIELDS = {
    'share_pct': ('energy share', 'pp', 0.1),
    'crest_db': ('peak above average level', 'dB', 2),
    'correlation': ('left/right similarity', '', 0.15),
    'side_mid_db': ('stereo difference versus centre', 'dB', 3),
}
FIELDS = {
    **GENERAL,
    **{key: (f'{hz:g} Hz energy', 'dB', 4) for key, hz in zip(OCTAVE_KEYS, OCTAVES)},
    **{f'{key}_{field}': (f'{label} {descriptor}', unit, floor)
       for key, label in zip(BANDS, BAND_LABELS)
       for field, (descriptor, unit, floor) in BAND_FIELDS.items()},
}
WINDOWS = {'true_peak_dbtp', 'max_short_term_lufs', 'loudest_high_window_dbfs', 'loudest_air_window_dbfs'}
LOCATION_NAMES = {
    'max_short_term_lufs': 'loudest_short_term_window',
    'loudest_high_window_dbfs': 'loudest_high_window',
    'loudest_air_window_dbfs': 'loudest_air_window',
}


def clock(seconds):
    secs = max(0, round(seconds, 2))
    minutes, remainder = divmod(secs, 60)
    return f'{int(minutes)}:{remainder:05.2f}'


def value(number, unit):
    if number is None:
        return 'unavailable'
    return f'{number:.1f} {unit}'


def hz_label(hz):
    return f'{hz / 1000:g} kHz' if hz >= 1000 else f'{hz:g} Hz'


def amount(diff, limit=3):
    return min(limit, max(0, round(abs(diff) * 2) / 2))


def eq_move(diff, region, kind='wide'):
    gain = amount(diff)
    if gain == 0:
        return f'Leave the EQ around {region} as is.'
    verb = 'Lift' if diff > 0 else 'Cut'
    return f'{verb} about {gain:g} dB around {region}, {kind}.'


def suggested_move(key, measured, target, direction):
    delta = (target - measured) / 2
    size = amount(delta)
    effect = 'raise' if delta > 0 else 'lower'
    higher = direction == 'above'

    if key in OCTAVE_KEYS:
        return eq_move(delta, hz_label(OCTAVES[OCTAVE_KEYS.index(key)]))
    for band, region in zip(BANDS, BAND_LABELS):
        if not key.startswith(band + '_'):
            continue
        if key.endswith('_share_pct'):
            gain = 5 * np.log10(max(target, 1e-10) / max(measured, 1e-10))
            return eq_move(gain, region, 'with a broad EQ band')
        if key.endswith('_crest_db'):
            if not size:
                return f'Keep the current dynamics in {region}.'
            action = 'Tame peaks by' if higher else 'Let peaks rise by'
            return f'{action} about {size:g} dB in {region}.'
        if key.endswith('_side_mid_db'):
            if measured < -90:
                if band == 'sub_20_80':
                    return 'Keep the sub centred.'
                return 'If the mix needs width here, blend in a stereo layer about 24 dB below the centre.'
            if not size:
                return f'Keep the current stereo width in {region}.'
            return f'{effect.capitalize()} the stereo difference in {region} by about {size:g} dB.'
        width = amount(abs(delta) * 6)
        verb = 'reduce' if direction == 'below' else 'raise'
        return (f'{verb.capitalize()} the stereo difference about {width:g} dB in {region}.'
                if width else f'Keep the current stereo width in {region}.')

    if key in ('integrated_lufs', 'rms_dbfs', 'true_peak_dbtp', 'sample_peak_dbfs'):
        if not size:
            return 'Keep the current level.'
        if effect == 'raise':
            return f'Try about {size:g} dB more output gain if the true peak leaves room.'
        return f'Pull the output down about {size:g} dB.'
    if key in ('plr_db', 'median_psr_db', 'crest_db'):
        if not size:
            return 'Keep the current peak control.'
        polarity = 'less' if delta > 0 else 'more'
        return f'Try about {size:g} dB {polarity} limiting on the peaks.'
    if key in ('lra_lu', 'max_short_term_lufs'):
        if not size:
            return 'Keep the current section levels.'
        if key == 'lra_lu':
            action = 'Lift the quiet sections' if higher else 'Pull the quiet sections down'
        else:
            action = 'Pull the loudest sections down' if higher else 'Lift the loudest sections'
        return f'{action} around {size:g} dB with level automation.'
    if key == 'pumping_depth_db':
        if not size:
            return 'Keep the current kick-triggered dynamics.'
        action = 'Back off' if higher else 'Try'
        return f'{action} about {size:g} dB of kick-triggered gain reduction.'
    if key == 'left_right_balance_db':
        if not size:
            return 'Keep the current left/right balance.'
        return f'Trim the {"left" if higher else "right"} by about {size:g} dB.'
    if key == 'bass_side_share_pct':
        if higher:
            return 'Try blending the stereo difference below 120 Hz halfway toward mono.'
        return 'Keep the bass centred and audition width above 120 Hz.'
    if key == 'stereo_correlation':
        width = amount(abs(delta) * 6)
        verb = 'reduce' if direction == 'below' else 'raise'
        return (f'{verb.capitalize()} the stereo difference above 120 Hz about {width:g} dB.'
                if width else 'Keep the current stereo width.')
    if key.startswith('flat_top') or key == 'near_ceiling_pct':
        if higher:
            return 'Try around 1 dB less level into the clipper or limiter.'
        return 'Keep the current ceiling and audition density with about 0.5 dB more peak control if needed.'
    if key.startswith('intersample_over'):
        return 'Pull the true-peak ceiling down at least 0.5 dB.' if higher else 'Keep the current ceiling.'
    if key == 'tonal_tilt_db_oct':
        return eq_move(delta * 2, '4 kHz', 'with a high shelf')
    if key == 'comfort_steady_hf_tone_s':
        return 'Try about 1 dB less on the steady high tone.' if higher else 'Keep the current high-tone level.'
    if key == 'comfort_hf_transient_db':
        return (f'Tame the sharp high hits by about {size:g} dB.' if higher and size
                else 'Keep the current high-frequency dynamics.')
    if key.startswith('comfort_') and key.endswith('_pct'):
        region = {'comfort_band_high_pct': '4 kHz', 'comfort_band_air_pct': '8 kHz',
                  'comfort_shimmer_p90_pct': '6 kHz'}[key]
        if not higher:
            return 'Keep the current high-frequency balance.'
        gain = 5 * np.log10(max(target, 1e-10) / max(measured, 1e-10))
        return eq_move(gain, region)
    return eq_move(delta, '4 kHz' if 'high_' in key else '8 kHz')


def compare(metrics, card):
    if card is None:
        return []
    comparisons = []
    for key, quantiles in card.get('percentiles', {}).items():
        value = metrics.get(key)
        lo, target, hi = (quantiles.get(f'p{p}') for p in (10, 50, 90))
        if None in (value, lo, target, hi):
            continue
        label, unit, floor = FIELDS.get(key, (key, '', 1))
        distance = lo - value if value < lo else value - hi if value > hi else 0
        status = 'below' if value < lo else 'above' if value > hi else 'in range'
        comparisons.append({'metric': key, 'label': label, 'value': value, 'unit': unit,
                            'p10': lo, 'p50': target, 'p90': hi, 'status': status,
                            'outside_by': distance, 'rank': distance / max(hi - lo, floor),
                            'move': suggested_move(key, value, target, status)
                            if distance and key in FIELDS else None})
    return sorted(comparisons, key=lambda row: row['rank'], reverse=True)


def location_text(key, locations, direction='above'):
    if key == 'pumping_depth_db' and direction == 'below':
        return ''
    points = locations.get(LOCATION_NAMES.get(key, key))
    if not points:
        return ''
    if key in WINDOWS:
        return f' at {clock(points[0])}–{clock(points[1])}'
    return ' near ' + ', '.join(clock(point) for point in points)


def difference(delta, unit):
    number = f'{delta:.2f}' if delta >= .005 else f'{delta:.2g}'
    if unit == 'pp':
        return f'{number} percentage points'
    return number + (f' {unit}' if unit else '')


def finding_lines(comparisons, locations):
    visible = {row['metric']: row for row in comparisons if row['move'] is not None}
    findings = []

    def description(row):
        key, direction = row['metric'], row['status']
        border = 'P90' if direction == 'above' else 'P10'
        place = location_text(key, locations, direction)
        return f'{row["label"]} — {direction} {border} by {difference(row["outside_by"], row["unit"])}{place}'

    def combine(keys):
        rows = [visible[key] for key in keys if key in visible]
        if len(rows) < 2 or len({row['status'] for row in rows}) != 1:
            return
        primary = rows[0]
        parts = [description(row) for row in rows]
        findings.append((max(row['rank'] for row in rows), '. '.join(parts) + '. ' + primary['move']))
        for row in rows:
            del visible[row['metric']]

    combine(('true_peak_dbtp', 'sample_peak_dbfs'))
    combine(('integrated_lufs', 'rms_dbfs'))
    mono_bands = [key for key in visible if key.endswith('_side_mid_db') and visible[key]['value'] < -90]
    if len(mono_bands) > 2:
        rows = [visible.pop(key) for key in mono_bands]
        distances = [row['outside_by'] for row in rows]
        bands = [label for key, label in zip(BANDS, BAND_LABELS) if f'{key}_side_mid_db' in mono_bands]
        findings.append((max(row['rank'] for row in rows),
                         f'Effectively mono in {", ".join(bands)}. Stereo difference is '
                         f'{min(distances):.0f}–{max(distances):.0f} dB below P10 across these bands. '
                         'If the track needs width, blend a stereo layer above 120 Hz about 24 dB below the centre.'))

    runs = []
    for i, key in enumerate(OCTAVE_KEYS):
        row = visible.get(key)
        if row is None:
            continue
        if runs and runs[-1][-1][0] == i - 1 and runs[-1][-1][1]['status'] == row['status']:
            runs[-1].append((i, row))
        else:
            runs.append([(i, row)])
    for run in runs:
        if len(run) < 2:
            continue
        lo, hi = OCTAVES[run[0][0]], OCTAVES[run[-1][0]]
        direction = run[0][1]['status']
        deltas = [row['outside_by'] for _, row in run]
        target = float(np.median([(row['p50'] - row['value']) / 2 for _, row in run]))
        centre = hz_label(float(f'{np.sqrt(lo * hi):.2g}'))
        if hi == OCTAVES[-1]:
            move = eq_move(target, hz_label(lo), 'with a high shelf')
        else:
            move = eq_move(target, centre)
        border = 'P90' if direction == 'above' else 'P10'
        findings.append((max(row['rank'] for _, row in run),
                         f'{hz_label(lo)}–{hz_label(hi)} energy — {direction} {border} by '
                         f'{min(deltas):.2f}–{max(deltas):.2f} dB. {move}'))
        for _, row in run:
            del visible[row['metric']]
    findings.extend((row['rank'], f'{description(row)}. {row["move"]}') for row in visible.values())
    return [body for _, body in sorted(findings, key=lambda item: item[0], reverse=True)]


def comfort_text(report):
    comfort = report['comfort']
    verdict = comfort['verdict']
    reasons = []
    for source in comfort['why']:
        reason = source.split(': ', 1)[-1]
        reason = (reason.replace('band_high ', '2–6 kHz share ').replace('band_air ', 'above-6 kHz share ')
                  .replace('p95', '95th percentile').replace('p75', '75th percentile'))
        reasons.append(reason)
    result = f'Comfort gate **{verdict}**'
    if reasons:
        result += ' (' + '. '.join(reasons) + ')'
    time_ranges = [report['locations_s'].get(f'loudest_{key}_window') for key in ('high', 'air')]
    if all(time_ranges):
        high, air = [f'{clock(start)}–{clock(end)}' for start, end in time_ranges]
        result += f'. Loudest 3 s windows — 2–6 kHz {high}, 6–20 kHz {air}'
    return result + '.'


def markdown(report):
    metrics, locations = report['metrics'], report['locations_s']
    card = report['reference']
    lines = [f'# Engineering — {Path(report["file"]).stem}', '']
    if card:
        label = 'My Tracks' if card['name'] == 'my-tracks' else card['name']
        lines.append(f'Compared with **{label}** ({card["n"]} files). P10–P90 covers the middle 80% of the reference.')
    else:
        lines.append('No reference card supplied.')
    lines += [
        f'{value(metrics["integrated_lufs"], "LUFS")} average loudness, '
        f'{value(metrics["lra_lu"], "LU")} loudness range, '
        f'{value(metrics["true_peak_dbtp"], "dBTP")} true peak, '
        f'{value(metrics["plr_db"], "dB")} peak above average loudness, '
        f'{value(metrics["median_psr_db"], "dB")} typical 3-second peak above loudness.',
        comfort_text(report),
    ]
    masking = report['masking']
    if masking['status'] == 'measured':
        region = masking['overlap_band_hz']
        overlap = f' Strongest overlap is {region[0]}–{region[1]} Hz.' if region else ''
        timestamps = masking['overlap_onsets_s']
        local = (' Near ' + ', '.join(clock(stamp) for stamp in timestamps[:3]) + '.') if timestamps else ''
        move = ' Try about 1 dB less bass in that band during kick hits.' if region else ''
        lines.append(f'Kick and bass overlap on {masking["overlap_pct"]:.1f}% of kick hits '
                     f'({masking["overlap_onsets"]}/{masking["kick_onsets"]}, within 50 ms).'
                     f'{overlap}{local}{move}')
    else:
        lines.append(f'Masking was not measured. {masking["reason"]}')
    if metrics['true_peak_dbtp'] is not None and metrics['true_peak_dbtp'] > 0:
        gain = metrics['true_peak_dbtp'] + 0.5
        place = location_text('true_peak_dbtp', locations)
        lines.append(f'True peak crosses full scale{place}. Trim about {gain:.1f} dB to leave 0.5 dB of headroom.')
    visible = finding_lines(report['comparisons'], locations)
    if visible:
        lines += ['', '## Outside the reference range', '']
        lines.extend(f'- {body}' for body in visible[:24])
        if len(visible) > 24:
            lines.append(f'- {len(visible) - 24} further comparisons are in engineering.json.')
    if card:
        inside = sum(row['status'] == 'in range' for row in report['comparisons'])
        lines += ['', f'In range — {inside} measurements.']
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    parser.add_argument('--card', type=Path)
    parser.add_argument('--stems', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    card = json.loads(args.card.read_text()) if args.card else None
    wait_for_playtest()
    report = measure(args.file)
    masking = measure_masking(args.stems, report['measured_s'])
    report['masking'] = masking
    for key in MASKING_KEYS:
        report['metrics'][key] = masking.get(key.removeprefix('masking_'))
    report['reference'] = (None if card is None else
                           {'name': card['name'], 'n': card['n'], 'file': str(args.card.resolve())})
    report['comparisons'] = compare(report['metrics'], card)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'engineering.json').write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + '\n')
    (args.out / 'engineering.md').write_text(markdown(report))
    print(args.out / 'engineering.md')


if __name__ == '__main__':
    main()
