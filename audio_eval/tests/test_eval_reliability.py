"""Unit tests for audio_eval + zap_ears reliability guards."""

from __future__ import annotations

import importlib
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "audio_eval"))
sys.path.insert(0, str(REPO_ROOT / "practice"))

import comfort_check  # noqa: E402


def test_comfort_decode_timeout_returns_none():
    with mock.patch.object(
        comfort_check.subprocess,
        "run",
        side_effect=subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=1),
    ):
        assert comfort_check.decode("fake.flac") is None


def test_eval_round_returncode_and_timeout(monkeypatch):
    # Stub torch/transformers if needed, or import directly
    import eval_inkling_round as eir

    fake_fail = subprocess.CompletedProcess(args=["ffmpeg"], returncode=1, stdout="", stderr="broken stream")
    with mock.patch.object(eir.subprocess, "run", return_value=fake_fail):
        res = eir.ebur128_stats(Path("bad.flac"))
        assert "error" in res and "rc=1" in res["error"]

        c_res = eir.run_comfort(Path("bad.flac"))
        assert c_res["verdict"] == "ERROR" and c_res["returncode"] == 1

        t_res = eir.run_taste(Path("bad.flac"))
        assert "error" in t_res and "rc=1" in t_res["error"]

    with mock.patch.object(
        eir.subprocess,
        "run",
        side_effect=subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=1),
    ):
        assert "timed out" in eir.ebur128_stats(Path("slow.flac"))["error"]
        assert "timed out" in eir.run_comfort(Path("slow.flac"))["error"]
        assert "timed out" in eir.run_taste(Path("slow.flac"))["error"]


def test_resolve_mert_device_fallbacks(monkeypatch):
    import eval_inkling_round as eir

    monkeypatch.delenv("INKLING_MERT_DEVICE", raising=False)
    fake_torch = types.SimpleNamespace(
        float16="fp16",
        float32="fp32",
        cuda=types.SimpleNamespace(is_available=lambda: False),
        backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: True)),
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    dev, dtype = eir.resolve_mert_device("auto")
    assert dev == "mps" and dtype == "fp32"

    fake_torch.backends.mps = types.SimpleNamespace(is_available=lambda: False)
    dev, dtype = eir.resolve_mert_device("auto")
    assert dev == "cpu" and dtype == "fp32"

    with pytest.raises(RuntimeError):
        eir.resolve_mert_device("cuda")


def test_zap_ears_validates_shape_and_finiteness(tmp_path, monkeypatch):
    # Provide minimal mlx/zap stubs so zap_ears imports cleanly on Linux CPU
    mlx_mod = types.ModuleType("mlx")
    mlx_core = types.ModuleType("mlx.core")
    zap_mod = types.ModuleType("zap")
    zap_native = types.ModuleType("zap.native")
    zap_native.Native = types.SimpleNamespace(prefill=lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "mlx", mlx_mod)
    monkeypatch.setitem(sys.modules, "mlx.core", mlx_core)
    monkeypatch.setitem(sys.modules, "zap", zap_mod)
    monkeypatch.setitem(sys.modules, "zap.native", zap_native)

    zap_ears = importlib.import_module("zap_ears")
    importlib.reload(zap_ears)
    monkeypatch.setattr(zap_ears, "SPOOL", tmp_path)

    good = np.ones((32, 2048), dtype=np.float32)
    bad_dim = np.ones((32, 512), dtype=np.float32)
    bad_nan = np.ones((32, 2048), dtype=np.float32)
    bad_nan[3, 7] = np.nan

    assert zap_ears._valid_audio_array(good, expected_dim=2048) is True
    assert zap_ears._valid_audio_array(bad_dim, expected_dim=2048) is False
    assert zap_ears._valid_audio_array(bad_nan, expected_dim=2048) is False
    assert zap_ears._valid_audio_array(np.ones((16, 2048), dtype=np.float32), expected_dim=2048) is False


def test_session_profile_contract_and_helpers():
    import session_profile as sp

    for name, expected_slots in (("booka_perlon", 5), ("carte_blanche", 0)):
        prof = sp.load_profile(name)
        assert prof["schema_version"] == 1
        assert prof["house_rules"]["dry_kick"] is True
        assert float(prof["house_rules"]["snare_wire"]) == 0.0
        assert len(prof["slots"]) == expected_slots

    assert sp.parse_hand_drum("frame_86") == ("frame", 86.0)
    assert sp.parse_hand_drum("djembe") == ("djembe", 96.0)
    assert sp.kick_min_gap_steps({"kick_min_gap": 1.0}) == 4
    assert sp.kick_min_gap_steps({"kick_min_gap": 6}) == 6
    assert sp.parse_l3_perc("air_cabasa")[0] == "air"
    assert sp.parse_l3_perc("anadrum_talking_drum")[0] == "anadrum"

