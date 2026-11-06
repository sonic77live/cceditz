"""The points where an edit could cut: big hits, bars, parts (changes of the music) and breaks (a stop and the return)."""

import unittest

import numpy as np

from cceditz import beats
from cceditz.model import Asset, Project

SR = beats.SR
BEAT = 0.5  # 120 bpm


def tone(freq, n, decay):
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * decay)


def song(seconds=48, gap_at=20.0, gap=0.8):
    """A kick on every beat (the first of each bar with an extra low bass note). The second half is louder and fuller.
    The music stops for `gap` seconds at `gap_at`."""
    y = np.zeros(int(seconds * SR))

    def put(sample, t, gain):
        i = int(t * SR)
        y[i:i + len(sample)] += gain * sample[:len(y) - i]

    for k in range(int(seconds / BEAT)):
        t = k * BEAT
        if gap_at <= t < gap_at + gap:
            continue
        loud = t >= seconds / 2
        put(tone(60, SR // 5, 14), t, 0.5 if loud else 0.3)
        if k % 4 == 0:
            put(tone(70, SR // 3, 6), t, 1.0)
    half = int(seconds / 2 * SR)  # the second half also has a steady bright pad: a clearly different sound, but no new starts
    t = np.arange(len(y) - half) / SR
    y[half:] += 0.25 * (np.sin(2 * np.pi * 880 * t) + np.sin(2 * np.pi * 1320 * t))
    return (y / np.abs(y).max()).astype(np.float32)


class EditPointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = beats.analyze_samples(song())

    def test_the_tempo_and_hits_are_unchanged(self):
        self.assertAlmostEqual(self.info.bpm, 120.0, delta=0.5)
        self.assertGreater(len(self.info.hits), len(self.info.beats))

    def test_bars_are_every_fourth_beat_on_the_bass_note(self):
        bars = np.array(self.info.bars)
        self.assertAlmostEqual(float(np.median(np.diff(bars))), 4 * BEAT, delta=0.05)
        on_the_one = [b for b in bars if abs(b / (4 * BEAT) - round(b / (4 * BEAT))) < 0.05]
        self.assertGreaterEqual(len(on_the_one), 0.9 * len(bars))

    def test_the_change_of_the_music_is_a_part(self):
        self.assertTrue(len(self.info.parts) >= 1)
        self.assertLess(min(abs(p - 24.0) for p in self.info.parts), 2.0)

    def test_the_stop_and_the_return_are_breaks(self):
        breaks = np.array(self.info.breaks)
        self.assertLess(np.min(np.abs(breaks - 20.0)), 0.4)    # where the music stops ...
        self.assertLess(np.min(np.abs(breaks - 20.8)), 0.4)    # ... and where it comes back

    def test_a_steady_song_has_no_breaks(self):
        self.assertEqual(len(beats.find_breaks(beats.band_levels(song(gap_at=1000.0)))), 0)

    def test_big_hits_are_fewer_than_hits(self):
        self.assertLess(len(self.info.accents), len(self.info.hits))

    def test_all_merges_every_kind_of_point(self):
        a = Asset("a", "audio", "a.mp3", "a.mp3", 48.0)
        beats.apply(a, self.info)
        merged = a.everything
        self.assertEqual(merged, sorted(merged))
        for b in (a.bars + a.parts + a.breaks):
            self.assertLess(min(abs(m - b) for m in merged), 0.06)

    def test_an_older_project_without_these_lists_still_loads(self):
        p = Project(name="old")
        p.assets.append(Asset("a", "audio", "a.mp3", "a.mp3", 5.0, hits=[1.0]))
        data = p.to_dict()
        for asset in data["assets"]:
            for key in ("accents", "bars", "parts", "breaks"):
                asset.pop(key)
        self.assertEqual(Project.from_dict(data).assets[0].bars, [])


if __name__ == "__main__":
    unittest.main()
