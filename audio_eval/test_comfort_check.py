#!/usr/bin/env python3
"""The comfort gate on made-up sound with a known fault. Run: python3 audio_eval/test_comfort_check.py   (needs numpy, ffmpeg)"""
import os, sys, tempfile, unittest, wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comfort_check as cc

SR, SECONDS = 44100, 240
T = np.arange(SR * SECONDS) / SR


def noise(lo, hi, rms, seed):
    """Loops of band-limited noise."""
    n = SR * 4; X = np.fft.rfft(np.random.default_rng(seed).standard_normal(n)); f = np.fft.rfftfreq(n, 1 / SR)
    x = np.fft.irfft(np.where((f > lo) & (f < hi), X, 0), n)
    return np.resize(x * rms / x.std(), len(T))


BODY, HATS = noise(60, 900, 0.1, 1), noise(5000, 9000, 0.02, 2)
WHINE = 0.1 * np.sin(2 * np.pi * 4500 * T)
CASES = {                                                        # name: (left, right)
    'clean': (BODY, BODY),
    'whine_start': (BODY + WHINE * (T < 55),) * 2,
    'whine_middle': (BODY + WHINE * ((T > 90) & (T < 145)),) * 2,
    'whine_end': (BODY + WHINE * (T > 185),) * 2,
    'whine_sides': (BODY + WHINE, BODY - WHINE),
    'hats_intro': (BODY * (T > 40) + HATS,) * 2,                 # quiet hats alone, then the same hats under the song
    'silent_outro': (BODY * (T < 150) + np.random.default_rng(3).normal(0, 2e-5, len(T)),) * 2,
}


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            def run(name):
                p = os.path.join(d, name + '.wav')
                with wave.open(p, 'wb') as w:
                    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
                    w.writeframes((np.stack(CASES[name], 1) * 32767).round().astype('<i2').tobytes())
                return name, cc.check(p, cc.DEFAULT_THRESHOLDS, relax=0.5)
            with ThreadPoolExecutor(4) as ex:
                cls.r = dict(ex.map(run, CASES))
            bad = Path(d, 'bad.wav'); bad.write_bytes(b'not audio'); cls.bad = cc.check(bad, cc.DEFAULT_THRESHOLDS)

    def verdict(self, name, want):
        self.assertEqual(self.r[name]['verdict'], want, self.r[name]['why'])

    def test_clean_passes(self): self.verdict('clean', 'PASS')
    def test_whine_is_caught_anywhere(self):
        for name in ('whine_start', 'whine_middle', 'whine_end'):
            with self.subTest(name): self.verdict(name, 'FAIL')
    def test_whine_in_the_sides_is_caught(self): self.verdict('whine_sides', 'FAIL')
    def test_quiet_hat_intro_is_not_harsh(self): self.verdict('hats_intro', 'PASS')
    def test_inaudible_hiss_is_not_harsh(self): self.verdict('silent_outro', 'PASS')
    def test_unreadable_file_is_an_error(self): self.assertEqual(self.bad['verdict'], 'ERROR')


if __name__ == '__main__':
    unittest.main()
