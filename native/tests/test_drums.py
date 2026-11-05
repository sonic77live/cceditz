"""Kicks, snares and hi-hats are told apart: "hits" are the drums that matter, not every tick."""

import unittest

import numpy as np

from cceditz import beats, edit_ops as ops
from cceditz.model import Asset, Clip, Project

SR = beats.SR
BPM, BEAT = 120, 0.5


def kick(n=SR // 5):
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * np.cumsum(50 + 90 * np.exp(-t * 30)) / SR) * np.exp(-t * 14)


def snare(n=SR // 6):
    t = np.arange(n) / SR
    noise = np.random.default_rng(1).standard_normal(n)
    return (0.6 * noise + 0.6 * np.sin(2 * np.pi * 190 * t)) * np.exp(-t * 22)


def hat(n=SR // 25):
    t = np.arange(n) / SR
    return np.diff(np.random.default_rng(2).standard_normal(n + 1)) * np.exp(-t * 120)


def loop(seconds=32, hats=True):
    """Kicks on 1 and 3 and an extra one, snares on 2 and 4, hi-hats on every eighth. Returns the sound and the true times."""
    y = np.zeros(int(seconds * SR))
    truth = {"kick": [], "snare": [], "hat": []}

    def put(sample, t, gain):
        i = int(t * SR)
        y[i:i + len(sample)] += gain * sample[:len(y) - i]

    for bar in range(int(seconds / (4 * BEAT))):
        t0 = bar * 4 * BEAT
        for t in (0, 2 * BEAT):
            put(kick(), t0 + t, 1.0)
            truth["kick"].append(t0 + t)
        put(kick(), t0 + 2.5 * BEAT, 0.8)
        truth["kick"].append(t0 + 2.5 * BEAT)
        for t in (BEAT, 3 * BEAT):
            put(snare(), t0 + t, 0.9)
            truth["snare"].append(t0 + t)
        if hats:
            for k in range(8):
                put(hat(), t0 + k * BEAT / 2, 0.25)
                truth["hat"].append(t0 + k * BEAT / 2)
    return (y / np.abs(y).max()).astype(np.float32), {k: np.array(v) for k, v in truth.items()}


def matched(found, truth, tolerance=0.03):
    found = np.asarray(found, dtype=float)
    return sum(1 for t in truth if len(found) and np.min(np.abs(found - t)) < tolerance)


class DrumTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples, cls.truth = loop()
        cls.info = beats.analyze_samples(cls.samples)

    def test_the_tempo_is_still_found(self):
        self.assertAlmostEqual(self.info.bpm, 120.0, delta=0.5)

    def test_kicks_are_found_and_nothing_else_is_called_a_kick(self):
        kicks = np.array(self.info.kicks)
        self.assertGreaterEqual(matched(kicks, self.truth["kick"]), 0.85 * len(self.truth["kick"]))
        stray = [k for k in kicks if np.min(np.abs(self.truth["kick"] - k)) > 0.03]
        self.assertLessEqual(len(stray), 2)

    def test_snares_are_found(self):
        snares = np.array(self.info.snares)
        self.assertGreaterEqual(matched(snares, self.truth["snare"]), 0.95 * len(self.truth["snare"]))

    def test_hi_hats_are_left_out_of_the_hits(self):
        hits = np.array(self.info.hits)
        drums = np.concatenate([self.truth["kick"], self.truth["snare"]])
        stray = [h for h in hits if np.min(np.abs(drums - h)) > 0.03]
        self.assertLessEqual(len(stray), 3)                           # the hits are the kicks and snares ...
        self.assertLess(len(hits), 0.7 * len(self.truth["hat"]))      # ... not the 128 hi-hat ticks

    def test_hits_are_kicks_and_snares_together(self):
        merged = beats.merge_hits(np.array(self.info.kicks), np.array(self.info.snares))
        self.assertEqual(len(merged), len(self.info.hits))
        self.assertGreater(len(self.info.hits), len(self.info.beats))  # more than the beat grid: the off-beat kicks are in

    def test_a_track_of_only_hi_hats_has_no_hits(self):
        y = np.zeros(32 * SR)
        for k in range(64):
            i = int(k * BEAT / 2 * SR)
            y[i:i + SR // 25] += hat()[: len(y) - i]
        flux_levels = beats.band_levels((y / np.abs(y).max()).astype(np.float32))
        kicks, snares = beats.find_drums(flux_levels, beats.flux_of(flux_levels))
        self.assertEqual(len(kicks) + len(snares), 0)

    def test_nearby_times_count_as_one_hit(self):
        merged = beats.merge_hits(np.array([1.0, 2.0]), np.array([1.01, 3.0]))
        self.assertEqual(list(np.round(merged, 2)), [1.0, 2.0, 3.0])


class DrumKindsOnTheTimelineTests(unittest.TestCase):
    def test_kicks_snares_and_hits_each_give_their_own_times(self):
        p = Project(name="d", fps=30)
        song = Asset("song", "audio", "s.mp3", "s.mp3", 20.0, 0, 0, True, bpm=120.0, beats=[i * 0.5 for i in range(40)],
                     hits=[1.0, 1.5, 2.0, 2.25], kicks=[1.0, 2.0, 2.25], snares=[1.5])
        p.assets.append(song)
        p.tracks[4].clips.append(Clip("media", 0.0, 10.0, asset_id="song"))
        p.beat_asset = "song"
        self.assertEqual(list(ops.project_beats(p, "kicks")), [1.0, 2.0, 2.25])
        self.assertEqual(list(ops.project_beats(p, "snares")), [1.5])
        self.assertEqual(list(ops.project_beats(p, "hits")), [1.0, 1.5, 2.0, 2.25])
        self.assertEqual(len(ops.project_beats(p, "beats")), 21)

    def test_a_project_saved_before_kicks_and_snares_existed_still_loads(self):
        p = Project(name="old")
        p.assets.append(Asset("a", "audio", "a.mp3", "a.mp3", 5.0, 0, 0, True, hits=[1.0, 2.0]))
        data = p.to_dict()
        for asset in data["assets"]:
            asset.pop("kicks")
            asset.pop("snares")
        loaded = Project.from_dict(data)
        self.assertEqual((loaded.assets[0].hits, loaded.assets[0].kicks, loaded.assets[0].snares), ([1.0, 2.0], [], []))


if __name__ == "__main__":
    unittest.main()
