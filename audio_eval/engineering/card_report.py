"""Markdown views of the engineering reference measurements."""

from eng_analysis import OCTAVES, OCTAVE_KEYS

METHODS = (
    'Audio is measured at 48 kHz stereo. Files over 15 minutes use their middle 10 minutes. '
    'Comfort separately uses the source gate’s central window of up to 120 seconds, at its active default.',
    'Loudness and inter-sample peaks use FFmpeg EBU R128. PLR is true peak minus integrated loudness. '
    'Median PSR uses 3 s true-peak minus short-term loudness windows above −70 LUFS.',
    'The third-octave curve gives stereo power relative to each recording’s total stereo power. '
    'Six-band shares use the mid (L+R) signal and the existing evaluator’s edges. '
    'Tilt is a fitted slope from 100 Hz to 10 kHz.',
    'Crest is peak level above average level. Each band uses a two-biquad bandpass. '
    'Pumping depth is the median drop in the above-250 Hz bed around detected low-band hits.',
    'Flat runs count three or more same-polarity samples per channel within 0.1 dB of the sample peak. '
    'Ceiling share is the fraction of stereo sample frames within 1 dB of that peak. '
    'An inter-sample over block has a true peak above 0 dBTP and no sample above 0 dBFS in that 100 ms block.',
    'Masking needs aligned kick and bass stems. Source timestamps stay with each meter reading.',
)


def esc(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def number(value, digits=2):
    return '—' if value is None else f'{value:.{digits}f}'


def write_card(output, card):
    metadata = card['sample']
    comfort = card['comfort']
    lines = [
        f'# {card["name"]}', '',
        f'{card["n"]} files measured out of {metadata["selected_tracks"]} selected. '
        f'{card["audio_hours_measured"]:.1f} hours of audio measured, with '
        f'{card["cropped_tracks"]} middle-10-minute crops. '
        f'Processing took {card["elapsed_s"]:.1f} s with {metadata["cache_hits"]} cache hits.',
        '', metadata['notes'], '',
        f'Comfort passed on {number(comfort["pass_pct"], 1)}% of {comfort["valid"]} files '
        f'with a verdict ({comfort["PASS"]} PASS, {comfort["WARN"]} WARN, '
        f'{comfort["FAIL"]} FAIL, {comfort["ERROR"]} ERROR). Gate relaxation {comfort["relax"]:g}.',
        '', '## Measurement notes', '',
        *[f'- {method}' for method in METHODS],
        '', '## Reference percentiles', '',
        '| Measurement | N | P10 | P25 | P50 | P75 | P90 |',
        '|---|---:|---:|---:|---:|---:|---:|',
    ]
    summary = card['percentiles']
    ordered = [key for key in summary if key not in OCTAVE_KEYS]
    ordered.extend(key for key in OCTAVE_KEYS if key in summary)
    for key in ordered:
        label = key
        if key in OCTAVE_KEYS:
            label = f'{OCTAVES[OCTAVE_KEYS.index(key)]:g} Hz third octave (dB relative)'
        quantiles = ' | '.join(number(summary[key].get(f'p{p}')) for p in (10, 25, 50, 75, 90))
        lines.append(f'| {label} | {summary[key]["n"]} | {quantiles} |')
    if card['unreadable']:
        lines += ['', '## Read errors', '']
        lines += [f'- `{error["file"]}` — {esc(error["error"])}' for error in card['unreadable']]
    (output / f'{card["slug"]}.md').write_text('\n'.join(lines) + '\n')


def p50(card, key):
    return card['percentiles'].get(key, {}).get('p50')


def write_index(output, cards, folders, genres, elapsed):
    lines = [
        '# Inkling engineering reference cards', '',
        'N counts files with stereo measurements. Pro-all pools all measured genre tracks. '
        'Comfort percentages use files with a valid comfort verdict.', '',
        '| Card | N | LUFS P50 | PLR P50 (dB) | LRA P50 (LU) | Tilt (dB/oct) | Bass side share | Comfort pass | Time |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for card in cards:
        values = [p50(card, key) for key in ('integrated_lufs', 'plr_db', 'lra_lu', 'tonal_tilt_db_oct')]
        side = p50(card, 'bass_side_share_pct')
        comfort = card['comfort']['pass_pct']
        lines.append(f'| [{card["name"]}]({card["slug"]}.md) | {card["n"]} | '
                     + ' | '.join(number(value, 1 if i < 3 else 2) for i, value in enumerate(values))
                     + f' | {number(side, 2)}% | {number(comfort, 1)}% | {card["elapsed_s"]:.1f} s |')
    lines += ['', f'Card build took {elapsed / 60:.1f} minutes.',
              '', '## Archive folders', '',
              ', '.join(folders) + '.',
              '', 'Genre cards use ' + ', '.join(genres) + '. '
              'The mixed internet folder, broad pop and instrument-based folders sit outside this selection.',
              '', 'Owner comparison is in [OWNER-BEFORE-AFTER.md](OWNER-BEFORE-AFTER.md).']
    (output / 'INDEX.md').write_text('\n'.join(lines) + '\n')


def mean_region(card, lo, hi):
    values = [p50(card, key) for key, hz in zip(OCTAVE_KEYS, OCTAVES) if lo <= hz <= hi]
    return sum(values) / len(values) if values and None not in values else None


def relative(a, b):
    return a - b if a is not None and b is not None else None


def shifted(value, unit):
    if value is None:
        return 'unavailable'
    return f'{value:+.1f} {unit}'


def write_owner_comparison(output, by_name):
    live, owner, pro = (by_name[key] for key in ('live-takes', 'my-tracks', 'pro-all'))
    group = (live, owner, pro)
    contrasts = []
    for card in group:
        mid = mean_region(card, 250, 1600)
        contrasts.append((relative(mean_region(card, 40, 125), mid),
                          relative(mean_region(card, 2500, 10000), mid)))
    low_move = relative(contrasts[1][0], contrasts[0][0])
    high_move = relative(contrasts[1][1], contrasts[0][1])

    def change(key):
        return relative(p50(owner, key), p50(live, key))

    if low_move is None or high_move is None:
        picture = 'There were too few readable files to compare the tonal shapes.'
    elif low_move > 0 and high_move > 0:
        picture = 'The median curves show the disco smile in the full-track group.'
    elif low_move > 0 or high_move > 0:
        picture = 'The median curves show one lifted end of the disco smile.'
    else:
        picture = 'The median curves give little evidence of a stronger disco smile in the full-track group.'
    density = [change(key) for key in ('plr_db', 'crest_db', 'flat_top_runs_per_min')]
    if None in density:
        support = 'Some density indicators were unavailable.'
    elif density[0] < 0 and density[1] < 0:
        support = ('The whole-track peak-to-average gaps are only slightly smaller, pointing to a modest density change.'
                   if min(density[:2]) > -1 else
                   'The lower peak-to-average gaps support a denser full-track group.')
    elif density[0] >= 0 and density[1] >= 0:
        support = 'The peak-to-average gaps give little evidence of a denser full-track group.'
    else:
        support = 'The two peak-to-average measures give mixed evidence for a denser full-track group.'
    flat = (' The drop gives little evidence of added peak flattening.'
            if density[2] is not None and density[2] < 0 else '')
    lines = [
        '# Owner recordings and full tracks', '',
        f'The comparison uses {live["n"]} raw live takes, {owner["n"]} full-track candidates from '
        f'My Tracks and {pro["n"]} genre references. The takes and tracks are unpaired. '
        'Arrangement, source material and recording level can all contribute to the differences.',
        '', f'{picture} From the live-take curve to the full-track curve, lows move '
        f'{shifted(low_move, "dB")} against the mids and highs move {shifted(high_move, "dB")}. '
        f'Against Pro-all, the live takes sit {shifted(relative(contrasts[0][0], contrasts[2][0]), "dB")} '
        f'in lows and {shifted(relative(contrasts[0][1], contrasts[2][1]), "dB")} in highs. '
        f'My Tracks sits {shifted(relative(contrasts[1][0], contrasts[2][0]), "dB")} in lows and '
        f'{shifted(relative(contrasts[1][1], contrasts[2][1]), "dB")} in highs on the same mid-relative basis.',
        '', '| Median curve | Live takes | My Tracks | Pro-all |', '|---|---:|---:|---:|',
    ]
    for label, lo, hi in (('40–125 Hz, lows', 40, 125), ('160–200 Hz', 160, 200),
                          ('250–500 Hz', 250, 500), ('630 Hz–1.6 kHz', 630, 1600),
                          ('2.5–5 kHz', 2500, 5000), ('6.3–10 kHz', 6300, 10000),
                          ('12.5–16 kHz', 12500, 16000)):
        cells = ' | '.join(number(mean_region(card, lo, hi), 1) for card in group)
        lines.append(f'| {label} | {cells} |')
    lines += ['', 'Each cell averages the relevant bands of the median curve, in dB relative to '
              'total stereo power.', '',
              f'{support} My Tracks shifts {shifted(change("integrated_lufs"), "LU")} in loudness, '
              f'{shifted(density[0], "dB")} in true-peak-to-loudness gap, and '
              f'{shifted(density[1], "dB")} in sample peak-to-average level. '
              f'The typical three-second peak-to-loudness gap changes by '
              f'{shifted(change("median_psr_db"), "dB")}. '
              f'Near-flat runs change by {shifted(density[2], "per minute")}.{flat} '
              'Soft clipping and saturation can lower peaks without leaving a flat shelf. '
              'A flat shelf can also come from limiting or from a slow bass wave.',
              '', '| Density and level (P50) | Live takes | My Tracks | Pro-all |',
              '|---|---:|---:|---:|']
    for label, key in (('Loudness (LUFS)', 'integrated_lufs'), ('Loudness range (LU)', 'lra_lu'),
                       ('True peak minus loudness (dB)', 'plr_db'),
                       ('Median 3-second peak minus loudness (dB)', 'median_psr_db'),
                       ('Crest (dB)', 'crest_db'),
                       ('Near-flat runs per minute', 'flat_top_runs_per_min'),
                       ('Time within 1 dB of ceiling (%)', 'near_ceiling_pct')):
        cells = ' | '.join(number(p50(card, key), 2) for card in group)
        lines.append(f'| {label} | {cells} |')
    (output / 'OWNER-BEFORE-AFTER.md').write_text('\n'.join(lines) + '\n')
