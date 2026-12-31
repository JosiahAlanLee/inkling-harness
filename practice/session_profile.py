"""Declarative SessionProfile JSON schema loader & prompt renderer (shared Mac/PC contract v1)."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"

HAND_DRUM_DEFAULTS = {
    "conga": 112.0,
    "djembe": 96.0,
    "quinto": 124.0,
    "tumba": 92.0,
    "frame": 86.0,
}

SUSTAINED_SYNTH_PARAMS = {
    "czpd": {"Amp Release": 0.75, "DCW Decay": 0.65},
    "otis": {"Decay": 0.75},
    "k26": {"Decay": 0.76},
    "prism": {"Decay": 0.78},
    "fs77": {"Decay": 0.75, "FormantHz": 0.42, "FilterCut": 0.56},
    "ens": {"Decay": 0.75},
    "west": {"VactrolDecay": 0.74, "LpgMode": 0.55},
    "otis2": {"Decay": 0.75},
    "coda": {"CodaDur": 0.42, "Echo": 0.62},
    "ion": {"Decay": 0.75},
    "esq1": {"Decay": 0.76},
    "fm4": {"Decay": 0.74},
    "gendyn": {"Release": 0.72},
}

L3_PERC_RECIPES = {
    "west_bongo": (
        "west", "bongo",
        {"0": 0.22, "1": 0.16, "2": 0.48, "3": 0.06, "4": 0.34, "5": 0.0, "6": 0.18, "7": 0.55},
        'Buchla west LPG wooden bongos (MIDI 44-53 + >=4 per-step "lock"s on "0" VactrolDecay & "7" Strike!)',
    ),
    "west_udu": (
        "west", "bongo",
        {"0": 0.28, "1": 0.12, "2": 0.42, "3": 0.08, "4": 0.28, "5": 0.0, "6": 0.22, "7": 0.52},
        'Buchla west LPG hollow ceramic udu (MIDI 39-47 + >=4 per-step "lock"s on "0" VactrolDecay & "7" Strike!)',
    ),
    "air_cabasa": (
        "air", "shaker",
        {"0": 0.08, "1": 0.42, "2": 0.26, "3": 0.22},
        'brushed air cabasa (STRICTLY P2 Cutoff=0.26 < 0.34; alternate vel 32-42 pull vs 72-86 push + >=4 per-step "lock"s on "0"/"2"!)',
    ),
    "anadrum_talking": (
        "anadrum", "toms",
        {"0": 0.46, "1": 0.36, "2": 0.24, "3": 0.18, "4": 0.14, "5": 0.34, "6": 0.40, "7": 0.66},
        'warm anadrum talking drum (MIDI 42-52 + >=4 per-step "lock"s on "0"/"1"/"2"/"3"/"5"!)',
    ),
}


def parse_hand_drum(token: str) -> tuple[str, float]:
    """Parse 'conga_112', 'frame_86', or 'djembe' into (style, base_hz)."""
    tok = str(token or "conga_112").strip().lower()
    if "_" in tok:
        parts = tok.rsplit("_", 1)
        try:
            return parts[0], float(parts[1])
        except ValueError:
            pass
    return tok, HAND_DRUM_DEFAULTS.get(tok, 112.0)


def parse_l3_perc(token: str) -> tuple[str, str, dict[str, float], str]:
    tok = str(token or "west_bongo").strip().lower()
    if tok in L3_PERC_RECIPES:
        return L3_PERC_RECIPES[tok]
    if "air" in tok or "cabasa" in tok or "shaker" in tok:
        return L3_PERC_RECIPES["air_cabasa"]
    if "talking" in tok or "anadrum" in tok:
        return L3_PERC_RECIPES["anadrum_talking"]
    if "udu" in tok:
        return L3_PERC_RECIPES["west_udu"]
    return L3_PERC_RECIPES["west_bongo"]


def kick_min_gap_steps(profile: dict[str, Any]) -> int:
    """Convert kick_min_gap (beats if <= 2.0, else 16th steps) into 16th-note step gap."""
    raw = profile.get("kick_min_gap", 1.0)
    if raw is None:
        return 0
    v = float(raw)
    if v <= 0.0:
        return 0
    return int(round(v * 4.0)) if v <= 2.0 else int(round(v))


def validate_profile(data: dict[str, Any]) -> dict[str, Any]:
    """Validate required fields of a SessionProfile v1 dict while preserving all optional fields."""
    if not isinstance(data, dict):
        raise ValueError("SessionProfile must be a JSON object")
    if int(data.get("schema_version", 1)) != 1:
        raise ValueError(f"Unsupported SessionProfile schema_version: {data.get('schema_version')!r}")
    for key in ("name", "bpm_range", "swing_range", "min_seconds"):
        if key not in data:
            raise ValueError(f"SessionProfile missing required key {key!r}")
    bpm_lo, bpm_hi = float(data["bpm_range"][0]), float(data["bpm_range"][1])
    sw_lo, sw_hi = float(data["swing_range"][0]), float(data["swing_range"][1])
    if not (40.0 <= bpm_lo <= bpm_hi <= 220.0):
        raise ValueError(f"Invalid bpm_range: {data['bpm_range']}")
    if not (0.500 <= sw_lo <= sw_hi <= 0.650):
        raise ValueError(f"Invalid swing_range: {data['swing_range']}")
    out = dict(data)
    out.setdefault("title", out["name"])
    out.setdefault("min_onsets", 0.45)
    out.setdefault("max_onsets", 5.4)
    out.setdefault("lra_range", [3.0, 14.5])
    out.setdefault("sub_lo", 0.10)
    out.setdefault("sub_bass_min", 0.34)
    out.setdefault("kick_min_gap", 1.0)
    out.setdefault("kick_pct_min", 58.0)
    out.setdefault("dt_kicks_max", 0)
    out.setdefault("take_floor", 0)
    out.setdefault("house_rules", {
        "dry_kick": True,
        "wet_leads": True,
        "snare_wire": 0.0,
        "max_hand_drum_base_hz": 135.0,
        "ban_machines": ["fmperc", "studio_hats", "perc"],
    })
    out.setdefault("seq_rotation", ["shield_geomancy", "lattice_bindubba", "parametron_vote", "yarrow_kamea", "double_helix"])
    out.setdefault("hand_drum_rotation", ["conga_112", "djembe_96", "quinto_124", "tumba_92", "frame_86"])
    out.setdefault("slots", [])
    out.setdefault("brief_text", "")
    return out


def resolve_profile_path(name_or_path: str) -> Path | None:
    """Resolve a profile name (e.g. 'booka_perlon') or file path to a JSON file if it exists."""
    s = str(name_or_path or "").strip()
    if s.startswith("profile:"):
        s = s.split(":", 1)[1].strip()
    if not s:
        return None
    p = Path(s)
    if p.is_file():
        return p
    cand = PROFILES_DIR / (s if s.endswith(".json") else f"{s}.json")
    if cand.is_file():
        return cand
    return None


def load_profile(name_or_path: str) -> dict[str, Any]:
    p = resolve_profile_path(name_or_path)
    if p is None:
        raise FileNotFoundError(f"SessionProfile not found: {name_or_path!r} (looked in {PROFILES_DIR})")
    data = json.loads(p.read_text())
    return validate_profile(data)


def profile_hand_drum(profile: dict[str, Any], passed_count: int) -> tuple[str, float]:
    slots = profile.get("slots") or []
    if slots:
        sl = slots[passed_count % len(slots)]
        if sl.get("hand_drum"):
            return parse_hand_drum(sl["hand_drum"])
    rot = profile.get("hand_drum_rotation") or ["conga_112", "djembe_96", "quinto_124", "tumba_92", "frame_86"]
    return parse_hand_drum(rot[passed_count % len(rot)])


def render_profile_brief(profile: dict[str, Any], room, st: dict[str, Any],
                         compose_min: float, nxt_preset: str, nxt_call: str) -> str:
    """Render a clean, slot-aware study prompt directly from a declarative SessionProfile JSON."""
    have = room.page(only="form")
    pieces = room.s.get("pieces", [])
    floor = int(profile.get("take_floor", 0))
    passed = [pc for pc in pieces if pc.get("gate_pass") and pc.get("take", 0) >= floor]
    bpm_lo, bpm_hi = profile["bpm_range"]
    sw_lo, sw_hi = profile["swing_range"]
    min_s = float(profile["min_seconds"])
    slots = profile.get("slots") or []
    slot = slots[len(passed) % len(slots)] if slots else {}
    h_style, h_hz = profile_hand_drum(profile, len(passed))
    l3_m, l3_r, l3_p, l3_note = parse_l3_perc(slot.get("l3_perc", "west_bongo"))
    s_bpm = slot.get("bpm", round(0.5 * (bpm_lo + bpm_hi), 1))
    s_sw = slot.get("swing", round(0.5 * (sw_lo + sw_hi), 3))
    s_key = slot.get("key", "A minor / Dorian")
    s_bass = slot.get("bass_machine", "sub")
    s_blvl = slot.get("bass_level", 0.72 if s_bass == "sub" else 1.08)
    leads = slot.get("lead_machines") or ["czpd", "otis"]
    s_chrd = leads[0] if len(leads) >= 1 else "czpd"
    s_lead = leads[1] if len(leads) >= 2 else "otis"
    s_clvl = slot.get("chords_level", 0.42 if s_chrd in ("ens", "digiwave") else (0.76 if s_chrd in ("fs77", "otis", "otis2", "west", "czpd", "gendyn") else 0.64))
    s_llvl = slot.get("lead_level", 0.26 if s_lead in ("coda", "ens", "digiwave") else 0.48)
    s_cparams = slot.get("chords_params") or SUSTAINED_SYNTH_PARAMS.get(s_chrd, {})
    s_lparams = slot.get("lead_params") or SUSTAINED_SYNTH_PARAMS.get(s_lead, {})
    s_vibe = slot.get("vibe", profile.get("brief_text", ""))
    s_title = slot.get("title_hint", f"Slot {len(passed) + 1}")
    chain_lo = max(16, math.ceil((min_s + 12.0) * float(s_bpm) / 960.0))
    chain_hi = max(chain_lo + 3, math.ceil((min_s + 55.0) * float(s_bpm) / 960.0))
    done = "\n".join(
        f'- take {pc["take"]:04d}: {pc["seconds"] / 60:.1f} min, {pc["bpm"]} bpm, {" ".join(pc["machines"])}'
        + (f' [patch: {"+".join(pc["sequencers"])}]' if pc.get("sequencers") else "")
        + f': "{pc["expect"]}"'
        for pc in passed[-8:]
    )
    return (
        f'Study {st["n"]}: {profile["title"]} (Track {len(passed) + 1} of {max(5, len(slots))} — '
        f'STRICT >= {min_s:.1f}s, Target 3:45-4:45!) You have about {compose_min:.0f} minutes.\n'
        f'CREATIVE DIRECTION:\n  - {profile.get("brief_text", "")}\n'
        f'  - SLOT FOCUS ({s_title}): bpm={s_bpm} ({bpm_lo:g}-{bpm_hi:g}), swing={s_sw} ({sw_lo:.3f}-{sw_hi:.3f}), '
        f'key={s_key}. Vibe: {s_vibe}\n\n'
        'PERMANENT LIVING HAND PERCUSSION & POLICY 113 GUARDRAILS:\n'
        f'  - Lane 0: dry dead-center anadrum kick (level=0.90, pan=0.0, delay_send=0.0, fx_send=0.0, vel 116-126, min step gap >= {kick_min_gap_steps(profile)} steps; put >=8 kicks per 4-bar groove section, active in >=60% of chain sections!).\n'
        f'  - Lane 1: elastic breathing "{s_bass}" bass (level={s_blvl}, pan=0.0, MIDI 33-44, 6-10 notes per 4-bar section with gates 0.45-0.85, 0% kick overlap!).\n'
        f'  - Lane 2 (bessel_membrane hand drum — {h_style} @ {h_hz:g} Hz is AUTO-WIRED by song_patch; do NOT put hand_style/base_hz in lane 2!): '
        'anadrum role="toms" (level=0.58, pan=-0.18, delay_send=0.18, fx_send=0.22), '
        '4-stroke dynamics vel 26-124 (MUST span >= 55 e.g. ghosts vel 28-36 + open 78-96 + slaps 110-122, med MIDI <= 56!).\n'
        f'  - Lane 3 (organic secondary percussion): {l3_m} role="{l3_r}" (level=0.44, pan=0.22, params={json.dumps(l3_p)}) — {l3_note} '
        'Include >=4 per-step "lock" dicts across your sections (e.g. {"row": 12, "midi": 45, "vel": 82, "lock": {"0": 0.28, "7": 0.52}}).\n'
        f'  - Lane 4 (Group B SUSTAINED warm chords): "{s_chrd}" (level={s_clvl}, pan=-0.30, delay_send=0.78, fx_send=0.92, params={json.dumps(s_cparams)}, MIDI 50-64, active in >=65% sections). '
        'CRITICAL: include those sustained Decay/Release params in song_setup and write 4-8 notes per 4-bar section (vel 82-98, gate 0.85) so chords ring out and feed fx_return >= -44 dBFS!\n'
        f'  - Lane 5 (Group C wet-diffused lingering hook): "{s_lead}" (level={s_llvl}, pan=0.32, delay_send=0.88, fx_send=0.95, params={json.dumps(s_lparams)}, MIDI 54-67, active in >=55% sections). '
        'Include those sustained Decay params and write 4-6 notes per 4-bar section (vel 66-82, gate 0.80) so B-C >= 4.5 dB and fx_return blooms at -38..-43 dBFS!\n'
        f'  - Sequencer Preset: "{nxt_preset}" ({nxt_call}).\n'
        f'  - Structure & Length: write 10-12 distinct 4-bar sections (64 rows each, zero empty sections, >=3 genuine kick+bass drop breakdown sections with ONLY hand percussion + echoing wet synths for dramatic cinematic LRA >= 2.5-4.0 LU!), '
        f'then pass a permuted chain of {chain_lo}-{chain_hi} entries (~3:50-4:35 at {s_bpm} BPM) in song_play(expect="{s_title} — ...", chain=[...]).\n'
        '  - Fast ~3-4s single-pattern --stems pre-flight runs automatically before full render to verify K-A, K-B, K-C, B-C, Wet-C, and fx_return!\n'
        + (f'\nTracks ALREADY PROMOTED in this session (do not repeat BPM/key/pairing!):\n{done}\n' if done else "")
        + (f'\nYour form notes so far: {have}' if have else "")
    )
