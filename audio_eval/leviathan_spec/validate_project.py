#!/usr/bin/env python3
"""Validate Leviathan `.leviathan.json` project files against the schema and loader rules.

Uses `jsonschema` (Draft 2020-12) when installed and always runs full loader-parity
structural and cross-field validation using only the Python standard library.

Exit codes:
  0  All files passed validation (warnings may still be printed)
  1  One or more files failed validation
  2  CLI usage / I/O error
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

MAX_PROJECT_BYTES = 8 * 1024 * 1024
NUM_LANES = 6
ROWS_PER_PATTERN = 64
SOUND_PARAMS = 8
PATTERN_BANK_CAPACITY = 16
MAX_CHAIN_ENTRIES = 64
NUM_BANKS = 4
MAX_WAVE_LEN = 8192
MAX_CAPTURE_FRAMES = 192_000
KIT_SLOTS = 8
MAX_KIT_FRAMES = 1_048_320
MAX_SHADER_PULSES = 32_768
MAX_CUSTOM_WGSL_BYTES = 256 * 1024
MACHINE_COUNT = 18

MACHINE_SLUGS = (
    "kick",
    "fm4",
    "sub",
    "air",
    "smpl",
    "acid",
    "chrd",
    "czpd",
    "pvx2",
    "vast",
    "perc",
    "west",
    "otis",
    "bbus",
    "otis2",
    "fs77",
    "k26",
    "okit",
)
MACHINE_SLUG_SET = frozenset(MACHINE_SLUGS)
PLAYBACK_RATES = frozenset({"Quarter", "Half", "OneX", "TwoX", "FourX", "EightX"})
FILL_CONDITIONS = frozenset({"Always", "WhenFill", "WhenNoFill"})
DELAY_MODES = frozenset({"slapback", "long_ping_pong"})
BYTE_LOOKUPS = frozenset({"identity", "invert", "square", "fold"})
ECHO_SYNCS = frozenset({"free", "transport", "byte_bus"})
ESP_MODES = frozenset({"off", "rate336", "rate224", "rate128"})
KIT_VELOCITY_CURVES = frozenset({"Chip", "Soft"})
KIT_FILTER_TAPERS = frozenset({"Linear", "Squared"})
BASE64_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
)

TOP_LEVEL_KEYS = frozenset(
    {
        "version",
        "bpm",
        "master_send",
        "delay_mode",
        "bender_params",
        "mute_mask",
        "solo_mask",
        "channels",
        "lane_patches",
        "patterns",
        "selected_pattern",
        "chain",
        "sample_banks",
        "sample_regions",
        "custom_shader",
        "voice_calibration",
        "instruments",
    }
)


def _is_bool(v: Any) -> bool:
    return isinstance(v, bool)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)) and math.isfinite(float(v))


def _check_unknown_keys(
    obj: dict[str, Any], allowed: frozenset[str], path: str, errors: list[str]
) -> None:
    extra = sorted(set(obj.keys()) - allowed)
    if extra:
        errors.append(
            f"{path}: unexpected field(s) {extra}; allowed: {sorted(allowed)}"
        )


def _check_bool(obj: dict[str, Any], key: str, path: str, errors: list[str]) -> bool | None:
    v = obj.get(key)
    if not _is_bool(v):
        errors.append(f"{path}.{key}: must be boolean, got {type(v).__name__}")
        return None
    return v


def _check_int_range(
    v: Any, lo: int, hi: int, path: str, errors: list[str]
) -> int | None:
    if not _is_int(v):
        errors.append(f"{path}: must be integer in [{lo}, {hi}], got {v!r}")
        return None
    if not (lo <= v <= hi):
        errors.append(f"{path}: integer {v} out of range [{lo}, {hi}]")
        return None
    return v


def _check_num_range(
    v: Any, lo: float, hi: float, path: str, errors: list[str]
) -> float | None:
    if not _is_num(v):
        errors.append(f"{path}: must be finite number in [{lo}, {hi}], got {v!r}")
        return None
    fv = float(v)
    if not (lo <= fv <= hi):
        errors.append(f"{path}: value {fv} out of range [{lo}, {hi}]")
        return None
    return fv


def _check_base64_pcm(
    data: Any, frame_count: int, channels: int, max_frames: int, path: str, errors: list[str]
) -> None:
    if not isinstance(data, str):
        errors.append(f"{path}: pcm_s16le must be a base64 string")
        return
    if frame_count <= 0 or frame_count > max_frames:
        errors.append(f"{path}: frame_count {frame_count} must be in 1..={max_frames}")
        return
    byte_count = frame_count * channels * 2
    expected_len = ((byte_count + 2) // 3) * 4
    if len(data) != expected_len:
        errors.append(
            f"{path}: pcm_s16le length {len(data)} != expected {expected_len} for {frame_count} frames ({channels} ch)"
        )
        return
    # Validate alphabet and canonical zero-bit padding (mirrors crates/leviathan-app/src/pcm.rs).
    rem = byte_count
    for idx in range(0, len(data), 4):
        a, b, c, d = data[idx], data[idx + 1], data[idx + 2], data[idx + 3]
        if a not in BASE64_CHARS or b not in BASE64_CHARS:
            errors.append(f"{path}: invalid base64 character at offset {idx}")
            return
        b_val = _b64_digit(b)
        if rem > 1:
            if c not in BASE64_CHARS:
                errors.append(f"{path}: invalid base64 character at offset {idx + 2}")
                return
            c_val = _b64_digit(c)
        else:
            if c != "=" or (b_val & 15) != 0:
                errors.append(f"{path}: invalid base64 padding at offset {idx + 2}")
                return
            c_val = 0
        if rem > 2:
            if d not in BASE64_CHARS:
                errors.append(f"{path}: invalid base64 character at offset {idx + 3}")
                return
        else:
            if d != "=" or (rem == 2 and (c_val & 3) != 0):
                errors.append(f"{path}: invalid base64 padding at offset {idx + 3}")
                return
        rem -= min(rem, 3)


def _b64_digit(ch: str) -> int:
    o = ord(ch)
    if 65 <= o <= 90:
        return o - 65
    if 97 <= o <= 122:
        return o - 97 + 26
    if 48 <= o <= 57:
        return o - 48 + 52
    return 62 if ch == "+" else 63


def _strip_wgsl_comments(src: str) -> tuple[str | None, str | None]:
    out: list[str] = []
    i = 0
    n = len(src)
    depth = 0
    while i < n:
        if depth > 0:
            if i + 1 < n and src[i] == "/" and src[i + 1] == "*":
                depth += 1
                i += 2
            elif i + 1 < n and src[i] == "*" and src[i + 1] == "/":
                depth -= 1
                out.append(" ")
                i += 2
            else:
                if src[i] == "\n":
                    out.append("\n")
                i += 1
        elif i + 1 < n and src[i] == "/" and src[i + 1] == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
        elif i + 1 < n and src[i] == "/" and src[i + 1] == "*":
            depth = 1
            i += 2
        else:
            out.append(src[i])
            i += 1
    if depth != 0:
        return None, "Unterminated /* ... */ block comment in WGSL source"
    return "".join(out), None


def _validate_wgsl_contract(source: str, path: str, errors: list[str]) -> None:
    if not source.strip():
        errors.append(f"{path}: WGSL shader source is empty")
        return
    raw_bytes = len(source.encode("utf-8"))
    if raw_bytes > MAX_CUSTOM_WGSL_BYTES:
        errors.append(
            f"{path}: WGSL shader exceeds max size ({raw_bytes} > {MAX_CUSTOM_WGSL_BYTES} bytes)"
        )
        return
    stripped, err = _strip_wgsl_comments(source)
    if err is not None or stripped is None:
        errors.append(f"{path}: {err}")
        return
    brace = 0
    paren = 0
    for ch in stripped:
        if ch == "{":
            brace += 1
        elif ch == "}":
            brace -= 1
            if brace < 0:
                errors.append(f"{path}: unbalanced '}}' in WGSL shader source")
                return
        elif ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
            if paren < 0:
                errors.append(f"{path}: unbalanced ')' in WGSL shader source")
                return
    if brace != 0:
        errors.append(f"{path}: unclosed '{{' in WGSL shader source")
    if paren != 0:
        errors.append(f"{path}: unclosed '(' in WGSL shader source")
    for marker in (
        "@group(0)",
        "@binding(0)",
        "@vertex",
        "fn vs_main",
        "@fragment",
        "fn fs_main",
    ):
        if marker not in stripped:
            errors.append(
                f"{path}: WGSL shader missing required Leviathan ABI marker `{marker}`"
            )
    for bad in ("@group(2)", "@group(3)"):
        if bad in stripped:
            errors.append(
                f"{path}: WGSL shader uses unsupported bind group `{bad}`"
            )
    if "@group(1)" in stripped and "texture_2d<f32>" not in stripped:
        errors.append(
            f"{path}: WGSL @group(1) @binding(0) `audio_tex` must be declared as `texture_2d<f32>`"
        )


def _validate_sample_region(
    reg: Any, path: str, errors: list[str], allow_inverted: bool = False
) -> None:
    if not isinstance(reg, dict):
        errors.append(f"{path}: must be object")
        return
    _check_unknown_keys(
        reg, frozenset({"trim_start", "trim_end", "loop_enabled"}), path, errors
    )
    for req in ("trim_start", "trim_end", "loop_enabled"):
        if req not in reg:
            errors.append(f"{path}: missing required field '{req}'")
    s = _check_num_range(reg.get("trim_start"), 0.0, 1.0, f"{path}.trim_start", errors)
    e = _check_num_range(reg.get("trim_end"), 0.0, 1.0, f"{path}.trim_end", errors)
    if "loop_enabled" in reg:
        _check_bool(reg, "loop_enabled", path, errors)
    if s is not None and e is not None and s > e and not allow_inverted:
        errors.append(f"{path}: trim_start ({s}) must be <= trim_end ({e})")


def _validate_routing(routing: Any, path: str, errors: list[str]) -> None:
    if not isinstance(routing, dict):
        errors.append(f"{path}: must be object")
        return
    _check_unknown_keys(
        routing,
        frozenset({"inputs", "region", "frame_size", "frame_bytebus", "bytebus"}),
        path,
        errors,
    )
    deps: list[int | None] = [None] * NUM_LANES
    if "inputs" in routing:
        inputs = routing["inputs"]
        if not isinstance(inputs, list) or len(inputs) != NUM_LANES:
            errors.append(f"{path}.inputs: must be an array of exactly {NUM_LANES} items")
        else:
            for i, item in enumerate(inputs):
                ip = f"{path}.inputs[{i}]"
                if item in ("instrument", "capture"):
                    continue
                if isinstance(item, dict) and set(item.keys()) == {"lane"}:
                    src = _check_int_range(item["lane"], 0, NUM_LANES - 1, f"{ip}.lane", errors)
                    if src is not None:
                        deps[i] = src
                else:
                    errors.append(
                        f"{ip}: must be 'instrument', 'capture', or {{\"lane\": 0..5}}, got {item!r}"
                    )
            # Check topological render_order() (acyclic)
            scheduled = [False] * NUM_LANES
            for _ in range(NUM_LANES):
                nxt = None
                for lane in range(NUM_LANES):
                    if scheduled[lane]:
                        continue
                    src = deps[lane]
                    if src is None or scheduled[src]:
                        nxt = lane
                        break
                if nxt is None:
                    errors.append(
                        f"{path}.inputs: cyclic lane routing detected (render_order fails)"
                    )
                    break
                scheduled[nxt] = True
    if "region" in routing:
        _validate_sample_region(routing["region"], f"{path}.region", errors)
    if "frame_size" in routing:
        _check_int_range(routing["frame_size"], 2, 65535, f"{path}.frame_size", errors)
    if "frame_bytebus" in routing:
        _check_bool(routing, "frame_bytebus", path, errors)
    if "bytebus" in routing:
        bb = routing["bytebus"]
        bp = f"{path}.bytebus"
        if not isinstance(bb, dict):
            errors.append(f"{bp}: must be object")
        else:
            _check_unknown_keys(bb, frozenset({"enabled", "reset_word", "lookup"}), bp, errors)
            if "enabled" in bb:
                _check_bool(bb, "enabled", bp, errors)
            if "reset_word" in bb:
                _check_int_range(bb["reset_word"], 0, 255, f"{bp}.reset_word", errors)
            if "lookup" in bb and bb["lookup"] not in BYTE_LOOKUPS:
                errors.append(
                    f"{bp}.lookup: must be one of {sorted(BYTE_LOOKUPS)}, got {bb['lookup']!r}"
                )


def _validate_instruments(
    inst: Any,
    num_patterns: int,
    errors: list[str],
    warnings: list[str],
) -> tuple[bool, bool]:
    """Return (has_kit_samples, note_gates_enabled)."""
    path = "instruments"
    if not isinstance(inst, dict):
        errors.append(f"{path}: must be object")
        return False, False
    _check_unknown_keys(
        inst,
        frozenset(
            {
                "routing",
                "take",
                "kit",
                "echo",
                "note_gates",
                "bbus",
                "otis",
                "oversample",
                "shader_bus",
            }
        ),
        path,
        errors,
    )
    if "routing" in inst:
        _validate_routing(inst["routing"], f"{path}.routing", errors)

    if "take" in inst and inst["take"] is not None:
        take = inst["take"]
        tp = f"{path}.take"
        if not isinstance(take, dict):
            errors.append(f"{tp}: must be null or object")
        else:
            has_compact = "frame_count" in take or "pcm_s16le" in take
            has_legacy = "frames" in take
            if has_compact and not has_legacy:
                _check_unknown_keys(
                    take, frozenset({"rate", "frame_count", "pcm_s16le"}), tp, errors
                )
                for req in ("rate", "frame_count", "pcm_s16le"):
                    if req not in take:
                        errors.append(f"{tp}: missing required field '{req}'")
                _check_int_range(take.get("rate"), 1, 10_000_000, f"{tp}.rate", errors)
                fc = _check_int_range(
                    take.get("frame_count"), 1, MAX_CAPTURE_FRAMES, f"{tp}.frame_count", errors
                )
                if fc is not None and "pcm_s16le" in take:
                    _check_base64_pcm(
                        take["pcm_s16le"], fc, 2, MAX_CAPTURE_FRAMES, f"{tp}.pcm_s16le", errors
                    )
            elif has_legacy and not has_compact:
                _check_unknown_keys(take, frozenset({"rate", "frames"}), tp, errors)
                _check_int_range(take.get("rate"), 1, 10_000_000, f"{tp}.rate", errors)
                frames = take.get("frames")
                if not isinstance(frames, list) or not (1 <= len(frames) <= MAX_CAPTURE_FRAMES):
                    errors.append(
                        f"{tp}.frames: must be array of 1..={MAX_CAPTURE_FRAMES} stereo [i16, i16] pairs"
                    )
                else:
                    for idx, pair in enumerate(frames):
                        if (
                            not isinstance(pair, list)
                            or len(pair) != 2
                            or not _is_int(pair[0])
                            or not _is_int(pair[1])
                            or not (-32768 <= pair[0] <= 32767)
                            or not (-32768 <= pair[1] <= 32767)
                        ):
                            errors.append(f"{tp}.frames[{idx}]: must be [i16, i16]")
                            break
            else:
                errors.append(
                    f"{tp}: must provide either (rate, frame_count, pcm_s16le) or (rate, frames)"
                )

    has_kit_samples = False
    if "kit" in inst and inst["kit"] is not None:
        kit = inst["kit"]
        kp = f"{path}.kit"
        if not isinstance(kit, dict):
            errors.append(f"{kp}: must be null or object")
        else:
            _check_unknown_keys(kit, frozenset({"samples", "params", "lanes"}), kp, errors)
            for req in ("samples", "params", "lanes"):
                if req not in kit:
                    errors.append(f"{kp}: missing required field '{req}'")
            samples = kit.get("samples")
            if not isinstance(samples, list) or len(samples) != KIT_SLOTS:
                errors.append(f"{kp}.samples: must be array of {KIT_SLOTS} items")
            else:
                total_frames = 0
                for sidx, s in enumerate(samples):
                    sp = f"{kp}.samples[{sidx}]"
                    if s is None:
                        continue
                    has_kit_samples = True
                    if not isinstance(s, dict):
                        errors.append(f"{sp}: must be null or object")
                        continue
                    _check_unknown_keys(
                        s, frozenset({"name", "rate", "frame_count", "pcm_s16le"}), sp, errors
                    )
                    for req in ("name", "rate", "frame_count", "pcm_s16le"):
                        if req not in s:
                            errors.append(f"{sp}: missing required field '{req}'")
                    name = s.get("name")
                    if not isinstance(name, str) or not (1 <= len(name.encode("utf-8")) <= 256):
                        errors.append(f"{sp}.name: must be 1..=256 byte string")
                    _check_int_range(s.get("rate"), 1000, 768_000, f"{sp}.rate", errors)
                    fc = _check_int_range(
                        s.get("frame_count"), 2, MAX_KIT_FRAMES, f"{sp}.frame_count", errors
                    )
                    if fc is not None:
                        total_frames += fc
                        if "pcm_s16le" in s:
                            _check_base64_pcm(
                                s["pcm_s16le"], fc, 1, MAX_KIT_FRAMES, f"{sp}.pcm_s16le", errors
                            )
                if total_frames > MAX_KIT_FRAMES:
                    errors.append(
                        f"{kp}.samples: total frames {total_frames} exceeds limit {MAX_KIT_FRAMES}"
                    )
            params = kit.get("params")
            if not isinstance(params, list) or len(params) != KIT_SLOTS:
                errors.append(f"{kp}.params: must be array of {KIT_SLOTS} KitSlot objects")
            else:
                for pidx, slot in enumerate(params):
                    sp = f"{kp}.params[{pidx}]"
                    if not isinstance(slot, dict):
                        errors.append(f"{sp}: must be object")
                        continue
                    _check_unknown_keys(
                        slot,
                        frozenset({"tune", "decay", "level", "filter", "start", "reverse"}),
                        sp,
                        errors,
                    )
                    for req in ("tune", "decay", "level", "filter", "start", "reverse"):
                        if req not in slot:
                            errors.append(f"{sp}: missing required field '{req}'")
                    _check_num_range(slot.get("tune"), -24.0, 24.0, f"{sp}.tune", errors)
                    for fld in ("decay", "level", "filter", "start"):
                        _check_num_range(slot.get(fld), 0.0, 1.0, f"{sp}.{fld}", errors)
                    if "reverse" in slot:
                        _check_bool(slot, "reverse", sp, errors)
            klanes = kit.get("lanes")
            if not isinstance(klanes, list) or len(klanes) != NUM_LANES:
                errors.append(f"{kp}.lanes: must be array of {NUM_LANES} KitLane objects")
            else:
                for lidx, kl in enumerate(klanes):
                    lp = f"{kp}.lanes[{lidx}]"
                    if not isinstance(kl, dict):
                        errors.append(f"{lp}: must be object")
                        continue
                    _check_unknown_keys(
                        kl,
                        frozenset(
                            {
                                "bytebus",
                                "clock",
                                "drop_samples",
                                "velocity",
                                "raw_output",
                                "filter_taper",
                            }
                        ),
                        lp,
                        errors,
                    )
                    for req in ("bytebus", "clock", "drop_samples"):
                        if req not in kl:
                            errors.append(f"{lp}: missing required field '{req}'")
                    if "bytebus" in kl:
                        _check_bool(kl, "bytebus", lp, errors)
                    _check_int_range(kl.get("clock"), 0, 2, f"{lp}.clock", errors)
                    if "drop_samples" in kl:
                        _check_bool(kl, "drop_samples", lp, errors)
                    if "velocity" in kl and kl["velocity"] not in KIT_VELOCITY_CURVES:
                        errors.append(
                            f"{lp}.velocity: must be 'Chip' or 'Soft', got {kl['velocity']!r}"
                        )
                    if "raw_output" in kl:
                        _check_bool(kl, "raw_output", lp, errors)
                    if "filter_taper" in kl and kl["filter_taper"] not in KIT_FILTER_TAPERS:
                        errors.append(
                            f"{lp}.filter_taper: must be 'Linear' or 'Squared', got {kl['filter_taper']!r}"
                        )

    if "echo" in inst:
        ec = inst["echo"]
        ep = f"{path}.echo"
        if not isinstance(ec, dict):
            errors.append(f"{ep}: must be object")
        else:
            req_echo = frozenset(
                {
                    "echo_mix",
                    "space_mix",
                    "time",
                    "sync",
                    "ratio",
                    "feedback",
                    "tone",
                    "spread",
                    "shift_hz",
                    "shift_in_loop",
                    "esp",
                    "limit_64k",
                }
            )
            _check_unknown_keys(ec, req_echo, ep, errors)
            for req in sorted(req_echo):
                if req not in ec:
                    errors.append(f"{ep}: missing required field '{req}'")
            for fld in ("echo_mix", "space_mix", "time", "tone", "spread"):
                if fld in ec:
                    _check_num_range(ec[fld], 0.0, 1.0, f"{ep}.{fld}", errors)
            if "sync" in ec and ec["sync"] not in ECHO_SYNCS:
                errors.append(
                    f"{ep}.sync: must be one of {sorted(ECHO_SYNCS)}, got {ec['sync']!r}"
                )
            if "ratio" in ec:
                _check_int_range(ec["ratio"], 0, 9, f"{ep}.ratio", errors)
            if "feedback" in ec:
                _check_num_range(ec["feedback"], 0.0, 1.1, f"{ep}.feedback", errors)
            if "shift_hz" in ec:
                _check_num_range(ec["shift_hz"], -200.0, 200.0, f"{ep}.shift_hz", errors)
            if "shift_in_loop" in ec:
                _check_bool(ec, "shift_in_loop", ep, errors)
            if "esp" in ec and ec["esp"] not in ESP_MODES:
                errors.append(
                    f"{ep}.esp: must be one of {sorted(ESP_MODES)}, got {ec['esp']!r}"
                )
            if "limit_64k" in ec:
                _check_bool(ec, "limit_64k", ep, errors)

    def _check_bool6(val: Any, fpath: str) -> None:
        if not isinstance(val, list) or len(val) != NUM_LANES or not all(_is_bool(x) for x in val):
            errors.append(f"{fpath}: must be array of exactly {NUM_LANES} booleans")

    note_gates_enabled = False
    if "note_gates" in inst:
        ng = inst["note_gates"]
        np = f"{path}.note_gates"
        if not isinstance(ng, dict):
            errors.append(f"{np}: must be object")
        else:
            _check_unknown_keys(ng, frozenset({"enabled", "one_shot"}), np, errors)
            if "enabled" in ng:
                res = _check_bool(ng, "enabled", np, errors)
                note_gates_enabled = bool(res)
            if "one_shot" in ng:
                _check_bool6(ng["one_shot"], f"{np}.one_shot")

    if "bbus" in inst:
        bb = inst["bbus"]
        bp = f"{path}.bbus"
        if not isinstance(bb, dict):
            errors.append(f"{bp}: must be object")
        else:
            _check_unknown_keys(bb, frozenset({"cycle_lock", "grit"}), bp, errors)
            if "cycle_lock" in bb:
                _check_bool(bb, "cycle_lock", bp, errors)
            if "grit" in bb:
                _check_bool6(bb["grit"], f"{bp}.grit")

    if "otis" in inst:
        ot = inst["otis"]
        op = f"{path}.otis"
        if not isinstance(ot, dict):
            errors.append(f"{op}: must be object")
        else:
            _check_unknown_keys(ot, frozenset({"warm_tables"}), op, errors)
            if "warm_tables" in ot:
                _check_bool(ot, "warm_tables", op, errors)

    if "oversample" in inst:
        ov = inst["oversample"]
        op = f"{path}.oversample"
        if not isinstance(ov, dict):
            errors.append(f"{op}: must be object")
        else:
            _check_unknown_keys(ov, frozenset({"enabled", "grit"}), op, errors)
            if "enabled" in ov:
                _check_bool(ov, "enabled", op, errors)
            if "grit" in ov:
                _check_bool6(ov["grit"], f"{op}.grit")

    if "shader_bus" in inst:
        sb = inst["shader_bus"]
        sp = f"{path}.shader_bus"
        if not isinstance(sb, dict):
            errors.append(f"{sp}: must be object")
        else:
            _check_unknown_keys(
                sb, frozenset({"route", "rotation", "threshold", "take"}), sp, errors
            )
            if "route" in sb:
                rt = sb["route"]
                rp = f"{sp}.route"
                if not isinstance(rt, dict):
                    errors.append(f"{rp}: must be object")
                else:
                    _check_unknown_keys(rt, frozenset({"lane", "feedback"}), rp, errors)
                    if "lane" in rt and rt["lane"] is not None:
                        _check_int_range(rt["lane"], 0, NUM_LANES - 1, f"{rp}.lane", errors)
                    if "feedback" in rt:
                        _check_bool(rt, "feedback", rp, errors)
            if "rotation" in sb:
                _check_int_range(sb["rotation"], 0, 359, f"{sp}.rotation", errors)
            if "threshold" in sb:
                _check_int_range(sb["threshold"], 0, 255, f"{sp}.threshold", errors)
            if "take" in sb and sb["take"] is not None:
                tk = sb["take"]
                tkp = f"{sp}.take"
                if not isinstance(tk, dict):
                    errors.append(f"{tkp}: must be null or object")
                else:
                    _check_unknown_keys(tk, frozenset({"target", "lane", "words"}), tkp, errors)
                    for req in ("target", "lane", "words"):
                        if req not in tk:
                            errors.append(f"{tkp}: missing required field '{req}'")
                    tgt = tk.get("target")
                    if tgt == "Chain":
                        pass
                    elif isinstance(tgt, dict) and set(tgt.keys()) == {"Pattern"}:
                        idx = _check_int_range(
                            tgt["Pattern"], 0, max(0, num_patterns - 1), f"{tkp}.target.Pattern", errors
                        )
                        if idx is not None and idx >= num_patterns:
                            errors.append(
                                f"{tkp}.target.Pattern: {idx} >= patterns.len() ({num_patterns})"
                            )
                    else:
                        errors.append(
                            f"{tkp}.target: must be 'Chain' or {{\"Pattern\": index}}"
                        )
                    _check_int_range(tk.get("lane"), 0, NUM_LANES - 1, f"{tkp}.lane", errors)
                    words = tk.get("words")
                    if not isinstance(words, list) or not (1 <= len(words) <= MAX_SHADER_PULSES):
                        errors.append(
                            f"{tkp}.words: must be array of 1..={MAX_SHADER_PULSES} integers in 0..=256"
                        )
                    else:
                        for widx, w in enumerate(words):
                            if not _is_int(w) or not (0 <= w <= 256):
                                errors.append(
                                    f"{tkp}.words[{widx}]: must be integer in 0..=256, got {w!r}"
                                )
                                break

    return has_kit_samples, note_gates_enabled


def validate_project_data(
    data: Any,
    *,
    schema_path: Path | None = None,
    strict_unit_locks: bool = True,
) -> tuple[list[str], list[str]]:
    """Validate parsed JSON data. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []

    # Optional jsonschema pass when installed.
    if schema_path is not None and schema_path.is_file():
        try:
            import jsonschema  # type: ignore

            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            validator = jsonschema.Draft202012Validator(schema)
            for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
                loc = ".".join(str(p) for p in err.path) or "<root>"
                errors.append(f"[schema] {loc}: {err.message}")
        except ImportError:
            pass

    if not isinstance(data, dict):
        return [f"<root>: project must be a JSON object, got {type(data).__name__}"], warnings

    _check_unknown_keys(data, TOP_LEVEL_KEYS, "<root>", errors)

    for req in ("version", "bpm", "patterns", "selected_pattern", "chain", "sample_banks"):
        if req not in data:
            errors.append(f"<root>: missing required field '{req}'")

    # version
    if "version" in data:
        v = data["version"]
        if not _is_int(v) or v not in (1, 2):
            errors.append(f"version: must be 1 or 2, got {v!r}")

    # bpm
    if "bpm" in data:
        _check_num_range(data["bpm"], 40.0, 240.0, "bpm", errors)

    # master_send
    master_send = 0.0
    if "master_send" in data:
        ms = _check_num_range(data["master_send"], 0.0, 1.0, "master_send", errors)
        if ms is not None:
            master_send = ms

    # delay_mode
    if "delay_mode" in data and data["delay_mode"] not in DELAY_MODES:
        errors.append(
            f"delay_mode: must be 'slapback' or 'long_ping_pong', got {data['delay_mode']!r}"
        )

    # bender_params
    if "bender_params" in data:
        bp = data["bender_params"]
        if not isinstance(bp, dict):
            errors.append("bender_params: must be object")
        else:
            _check_unknown_keys(
                bp, frozenset({"shift_norm", "feedback", "decay", "freeze"}), "bender_params", errors
            )
            for req in ("shift_norm", "feedback", "decay", "freeze"):
                if req not in bp:
                    errors.append(f"bender_params: missing required field '{req}'")
            for fld in ("shift_norm", "feedback", "decay"):
                if fld in bp:
                    _check_num_range(bp[fld], 0.0, 1.0, f"bender_params.{fld}", errors)
            if "freeze" in bp:
                _check_bool(bp, "freeze", "bender_params", errors)

    # lane_mix (flattened)
    mute_mask = 0
    solo_mask = 0
    if "mute_mask" in data:
        mm = _check_int_range(data["mute_mask"], 0, 63, "mute_mask", errors)
        if mm is not None:
            mute_mask = mm
    if "solo_mask" in data:
        sm = _check_int_range(data["solo_mask"], 0, 63, "solo_mask", errors)
        if sm is not None:
            solo_mask = sm

    level_sum = 0.0
    if "channels" in data:
        chs = data["channels"]
        if not isinstance(chs, list) or len(chs) != NUM_LANES:
            errors.append(f"channels: must be array of exactly {NUM_LANES} channel objects")
        else:
            for idx, ch in enumerate(chs):
                cp = f"channels[{idx}]"
                if not isinstance(ch, dict):
                    errors.append(f"{cp}: must be object")
                    continue
                _check_unknown_keys(
                    ch, frozenset({"level", "pan", "delay_send", "fx_send"}), cp, errors
                )
                for req in ("level", "pan", "delay_send"):
                    if req not in ch:
                        errors.append(f"{cp}: missing required field '{req}'")
                lv = _check_num_range(ch.get("level"), 0.0, 1.25, f"{cp}.level", errors)
                if lv is not None:
                    level_sum += lv
                _check_num_range(ch.get("pan"), -1.0, 1.0, f"{cp}.pan", errors)
                _check_num_range(ch.get("delay_send"), 0.0, 1.0, f"{cp}.delay_send", errors)
                if "fx_send" in ch:
                    _check_num_range(ch["fx_send"], 0.0, 1.0, f"{cp}.fx_send", errors)

    # lane_patches
    lane_machines: list[str] = ["kick", "fm4", "sub", "air", "smpl", "acid"]
    if "lane_patches" in data and data["lane_patches"] is not None:
        lps = data["lane_patches"]
        if not isinstance(lps, list) or len(lps) != NUM_LANES:
            errors.append(f"lane_patches: must be null or array of {NUM_LANES} patches")
        else:
            for idx, lp in enumerate(lps):
                pp = f"lane_patches[{idx}]"
                if not isinstance(lp, dict):
                    errors.append(f"{pp}: must be object")
                    continue
                _check_unknown_keys(lp, frozenset({"machine", "params"}), pp, errors)
                m = lp.get("machine")
                if not isinstance(m, str) or m not in MACHINE_SLUG_SET:
                    errors.append(
                        f"{pp}.machine: unknown slug {m!r}; valid slugs: {list(MACHINE_SLUGS)}"
                    )
                else:
                    lane_machines[idx] = m
                params = lp.get("params")
                if not isinstance(params, list) or len(params) != SOUND_PARAMS:
                    errors.append(f"{pp}.params: must be array of exactly {SOUND_PARAMS} floats")
                else:
                    for pidx, pv in enumerate(params):
                        _check_num_range(pv, 0.0, 1.0, f"{pp}.params[{pidx}]", errors)

    # voice_calibration
    voice_cal = False
    if "voice_calibration" in data:
        vc = _check_bool(data, "voice_calibration", "<root>", errors)
        voice_cal = bool(vc)
    if not voice_cal:
        warnings.append(
            "voice_calibration is false/omitted: project will load with legacy uncalibrated voice levels (up to 14 dB spread)"
        )

    # patterns
    patterns = data.get("patterns")
    num_patterns = 0
    uses_okit = "okit" in lane_machines
    total_active_notes = 0
    if not isinstance(patterns, list) or not (1 <= len(patterns) <= PATTERN_BANK_CAPACITY):
        errors.append(
            f"patterns: must be an array of 1..={PATTERN_BANK_CAPACITY} Pattern objects"
        )
    else:
        num_patterns = len(patterns)
        for pidx, pat in enumerate(patterns):
            pp = f"patterns[{pidx}]"
            if not isinstance(pat, dict):
                errors.append(f"{pp}: must be object")
                continue
            _check_unknown_keys(
                pat, frozenset({"length", "rate", "swing", "lanes", "automation"}), pp, errors
            )
            for req in ("length", "rate", "lanes", "automation"):
                if req not in pat:
                    errors.append(f"{pp}: missing required field '{req}'")
            pat_len = _check_int_range(pat.get("length"), 1, ROWS_PER_PATTERN, f"{pp}.length", errors)
            if "rate" in pat and pat["rate"] not in PLAYBACK_RATES:
                errors.append(
                    f"{pp}.rate: must be one of {sorted(PLAYBACK_RATES)}, got {pat['rate']!r}"
                )
            if "swing" in pat:
                _check_num_range(pat["swing"], 0.5, 0.75, f"{pp}.swing", errors)

            lanes = pat.get("lanes")
            if not isinstance(lanes, list) or len(lanes) != NUM_LANES:
                errors.append(f"{pp}.lanes: must be array of exactly {NUM_LANES} lanes")
            else:
                for lidx, lane in enumerate(lanes):
                    lp = f"{pp}.lanes[{lidx}]"
                    if not isinstance(lane, list) or len(lane) != ROWS_PER_PATTERN:
                        errors.append(
                            f"{lp}: must contain exactly {ROWS_PER_PATTERN} rows (got {len(lane) if isinstance(lane, list) else type(lane).__name__})"
                        )
                        continue
                    for ridx, cell in enumerate(lane):
                        cp = f"{lp}[{ridx}]"
                        if not isinstance(cell, dict):
                            errors.append(f"{cp}: must be object")
                            continue
                        _check_unknown_keys(
                            cell,
                            frozenset(
                                {
                                    "active",
                                    "air",
                                    "midi",
                                    "velocity",
                                    "gate_fraction",
                                    "probability",
                                    "fill",
                                    "lock",
                                    "micro_offset",
                                    "retrig",
                                }
                            ),
                            cp,
                            errors,
                        )
                        for req in (
                            "active",
                            "air",
                            "midi",
                            "velocity",
                            "gate_fraction",
                            "probability",
                            "fill",
                            "lock",
                        ):
                            if req not in cell:
                                errors.append(f"{cp}: missing required field '{req}'")
                        act = _check_bool(cell, "active", cp, errors) if "active" in cell else False
                        if act and (pat_len is None or ridx < pat_len):
                            total_active_notes += 1
                        if "air" in cell:
                            _check_bool(cell, "air", cp, errors)
                        if "midi" in cell:
                            _check_int_range(cell["midi"], 0, 127, f"{cp}.midi", errors)
                        if "velocity" in cell:
                            _check_int_range(cell["velocity"], 0, 127, f"{cp}.velocity", errors)
                        if "gate_fraction" in cell:
                            _check_num_range(
                                cell["gate_fraction"], 0.0, 1.0, f"{cp}.gate_fraction", errors
                            )
                        if "probability" in cell:
                            _check_int_range(
                                cell["probability"], 0, 100, f"{cp}.probability", errors
                            )
                        if "fill" in cell and cell["fill"] not in FILL_CONDITIONS:
                            errors.append(
                                f"{cp}.fill: must be one of {sorted(FILL_CONDITIONS)}, got {cell['fill']!r}"
                            )
                        if "micro_offset" in cell:
                            _check_int_range(
                                cell["micro_offset"], -24, 24, f"{cp}.micro_offset", errors
                            )
                        if "retrig" in cell:
                            _check_int_range(cell["retrig"], 1, 4, f"{cp}.retrig", errors)
                        lock = cell.get("lock")
                        if not isinstance(lock, dict):
                            errors.append(f"{cp}.lock: must be object")
                        else:
                            _check_unknown_keys(
                                lock, frozenset({"machine", "mask", "values"}), f"{cp}.lock", errors
                            )
                            for req in ("machine", "mask", "values"):
                                if req not in lock:
                                    errors.append(f"{cp}.lock: missing required field '{req}'")
                            lm = _check_int_range(
                                lock.get("machine"), -1, MACHINE_COUNT - 1, f"{cp}.lock.machine", errors
                            )
                            if lm == 17:
                                uses_okit = True
                            _check_int_range(lock.get("mask"), 0, 255, f"{cp}.lock.mask", errors)
                            vals = lock.get("values")
                            if not isinstance(vals, list) or len(vals) != SOUND_PARAMS:
                                errors.append(
                                    f"{cp}.lock.values: must be array of exactly {SOUND_PARAMS} numbers"
                                )
                            else:
                                for vidx, val in enumerate(vals):
                                    vp = f"{cp}.lock.values[{vidx}]"
                                    if strict_unit_locks:
                                        _check_num_range(val, 0.0, 1.0, vp, errors)
                                    elif not _is_num(val):
                                        errors.append(f"{vp}: must be finite number, got {val!r}")

            auto = pat.get("automation")
            if not isinstance(auto, list) or len(auto) != ROWS_PER_PATTERN:
                errors.append(
                    f"{pp}.automation: must contain exactly {ROWS_PER_PATTERN} rows"
                )
            else:
                prev_auto: tuple[float, float, float] | None = None
                flash_jumps = 0
                for ridx, row in enumerate(auto):
                    ap = f"{pp}.automation[{ridx}]"
                    if not isinstance(row, dict):
                        errors.append(f"{ap}: must be object")
                        continue
                    _check_unknown_keys(
                        row,
                        frozenset({"z", "roll", "feedback", "byte_word", "byte_override"}),
                        ap,
                        errors,
                    )
                    for req in ("z", "roll", "feedback", "byte_word"):
                        if req not in row:
                            errors.append(f"{ap}: missing required field '{req}'")
                    z = _check_num_range(row.get("z"), 0.0, 1.0, f"{ap}.z", errors)
                    roll = _check_num_range(row.get("roll"), -1.0, 1.0, f"{ap}.roll", errors)
                    fb = _check_num_range(row.get("feedback"), 0.0, 1.0, f"{ap}.feedback", errors)
                    _check_int_range(row.get("byte_word"), 0, 255, f"{ap}.byte_word", errors)
                    if "byte_override" in row:
                        _check_bool(row, "byte_override", ap, errors)
                    if (
                        pat_len is not None
                        and ridx < pat_len
                        and z is not None
                        and roll is not None
                        and fb is not None
                    ):
                        if prev_auto is not None:
                            if (
                                abs(z - prev_auto[0]) > 0.35
                                or abs(roll - prev_auto[1]) > 0.6
                                or abs(fb - prev_auto[2]) > 0.35
                            ):
                                flash_jumps += 1
                        prev_auto = (z, roll, fb)
                if flash_jumps > 0:
                    warnings.append(
                        f"{pp}.automation: {flash_jumps} large step-to-step visual jump(s) detected; keep z/roll/feedback curves smooth to avoid flashing"
                    )

    # selected_pattern
    if "selected_pattern" in data and num_patterns > 0:
        _check_int_range(
            data["selected_pattern"], 0, num_patterns - 1, "selected_pattern", errors
        )

    # chain
    if "chain" in data:
        chain = data["chain"]
        if not isinstance(chain, list) or len(chain) > MAX_CHAIN_ENTRIES:
            errors.append(f"chain: must be array of 0..={MAX_CHAIN_ENTRIES} pattern indices")
        else:
            for cidx, entry in enumerate(chain):
                if num_patterns > 0:
                    _check_int_range(entry, 0, num_patterns - 1, f"chain[{cidx}]", errors)
                else:
                    _check_int_range(entry, 0, PATTERN_BANK_CAPACITY - 1, f"chain[{cidx}]", errors)

    # sample_banks
    if "sample_banks" in data:
        sbs = data["sample_banks"]
        if not isinstance(sbs, list) or len(sbs) != NUM_BANKS:
            errors.append(f"sample_banks: must be array of exactly {NUM_BANKS} items (null or SampleFile)")
        else:
            for bidx, sb in enumerate(sbs):
                if sb is None:
                    continue
                bp = f"sample_banks[{bidx}]"
                if not isinstance(sb, dict):
                    errors.append(f"{bp}: must be null or object")
                    continue
                _check_unknown_keys(
                    sb,
                    frozenset({"name", "pcm", "c4_rate_hz", "original_frames", "original_sr"}),
                    bp,
                    errors,
                )
                for req in ("name", "pcm", "c4_rate_hz", "original_frames", "original_sr"):
                    if req not in sb:
                        errors.append(f"{bp}: missing required field '{req}'")
                if "name" in sb and not isinstance(sb["name"], str):
                    errors.append(f"{bp}.name: must be string")
                pcm = sb.get("pcm")
                pcm_len = 0
                if not isinstance(pcm, list) or not (2 <= len(pcm) <= MAX_WAVE_LEN):
                    errors.append(f"{bp}.pcm: must be array of 2..={MAX_WAVE_LEN} i16 integers")
                else:
                    pcm_len = len(pcm)
                    for idx, s in enumerate(pcm):
                        if not _is_int(s) or not (-32768 <= s <= 32767):
                            errors.append(f"{bp}.pcm[{idx}]: must be i16 integer (-32768..=32767)")
                            break
                c4 = sb.get("c4_rate_hz")
                if not _is_num(c4) or float(c4) <= 0.0:
                    errors.append(f"{bp}.c4_rate_hz: must be finite number > 0")
                orig_f = sb.get("original_frames")
                if not _is_int(orig_f) or orig_f < max(2, pcm_len):
                    errors.append(
                        f"{bp}.original_frames: must be integer >= pcm.len() ({pcm_len})"
                    )
                orig_sr = sb.get("original_sr")
                if not _is_int(orig_sr) or orig_sr <= 0:
                    errors.append(f"{bp}.original_sr: must be integer > 0")

    # sample_regions
    if "sample_regions" in data:
        srs = data["sample_regions"]
        if not isinstance(srs, list) or len(srs) != NUM_BANKS:
            errors.append(f"sample_regions: must be array of exactly {NUM_BANKS} SampleRegion objects")
        else:
            for ridx, reg in enumerate(srs):
                _validate_sample_region(reg, f"sample_regions[{ridx}]", errors)

    # custom_shader
    if "custom_shader" in data and data["custom_shader"] is not None:
        cs = data["custom_shader"]
        if not isinstance(cs, dict):
            errors.append("custom_shader: must be null or object")
        else:
            _check_unknown_keys(cs, frozenset({"name", "wgsl"}), "custom_shader", errors)
            name = cs.get("name")
            if not isinstance(name, str) or not name.strip() or len(name.encode("utf-8")) > 256:
                errors.append(
                    "custom_shader.name: must be non-empty string (<= 256 UTF-8 bytes)"
                )
            wgsl = cs.get("wgsl")
            if not isinstance(wgsl, str):
                errors.append("custom_shader.wgsl: must be string")
            else:
                _validate_wgsl_contract(wgsl, "custom_shader.wgsl", errors)

    # instruments
    has_kit_samples = False
    if "instruments" in data:
        has_kit_samples, _ = _validate_instruments(
            data["instruments"], num_patterns, errors, warnings
        )

    # Musical / mix sanity warnings
    if uses_okit and not has_kit_samples:
        warnings.append(
            "OtisKit ('okit' / machine 17) is referenced without any embedded instruments.kit.samples PCM; it will render silence"
        )
    if total_active_notes == 0 and num_patterns > 0:
        warnings.append("no active NoteCells found within pattern lengths; output will be silent")
    audible = (0x3F if (solo_mask & 0x3F) == 0 else (solo_mask & 0x3F)) & ~mute_mask
    if audible == 0:
        warnings.append("mute_mask/solo_mask mutes all 6 lanes; output will be silent")
    if level_sum > 4.8 or (master_send > 0.7 and level_sum > 3.5):
        warnings.append(
            f"high mixer gain sum ({level_sum:.2f}, master_send={master_send:.2f}): risk of heavy master limiter saturation"
        )

    return errors, warnings


def validate_file(
    path: Path,
    *,
    schema_path: Path | None = None,
    strict_unit_locks: bool = True,
) -> tuple[list[str], list[str]]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [f"{path}: cannot read file: {exc}"], []

    if len(raw) > MAX_PROJECT_BYTES:
        return [
            f"{path}: file size {len(raw)} bytes exceeds Leviathan's 8 MiB ({MAX_PROJECT_BYTES} B) limit"
        ], []

    def _reject_nonfinite(tok: str) -> Any:
        raise ValueError(f"Non-finite JSON number constant {tok!r} is rejected by serde_json")

    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_reject_nonfinite)
    except (UnicodeDecodeError, ValueError) as exc:
        return [f"{path}: JSON parse error: {exc}"], []

    return validate_project_data(
        data, schema_path=schema_path, strict_unit_locks=strict_unit_locks
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate .leviathan.json project files against schema and loader rules."
    )
    parser.add_argument("files", nargs="+", type=Path, help="Project JSON file(s) to validate")
    parser.add_argument(
        "--schema",
        type=Path,
        default=Path(__file__).resolve().with_name("leviathan_project.schema.json"),
        help="Path to leviathan_project.schema.json (used when jsonschema is installed)",
    )
    parser.add_argument(
        "--loader-exact",
        action="store_true",
        help="Allow any finite float in SoundLock.values (exact Rust loader behavior) instead of enforcing [0.0, 1.0]",
    )
    parser.add_argument(
        "--quiet-warnings",
        action="store_true",
        help="Suppress non-fatal [WARN] advisories",
    )
    args = parser.parse_args(argv)

    failed = 0
    for fpath in args.files:
        if not fpath.exists():
            print(f"ERROR: file not found: {fpath}", file=sys.stderr)
            return 2
        errors, warnings = validate_file(
            fpath,
            schema_path=args.schema,
            strict_unit_locks=not args.loader_exact,
        )
        if not args.quiet_warnings:
            for w in warnings:
                print(f"[WARN] {fpath}: {w}")
        if errors:
            failed += 1
            print(f"[FAIL] {fpath} ({len(errors)} error(s)):")
            for e in errors:
                print(f"  - {e}")
        else:
            print(f"[OK]   {fpath}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
