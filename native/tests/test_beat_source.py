"""The timeline's beats come from the song that was chosen in the Beats tab, not from every clip with sound."""

import unittest

import numpy as np

from cceditz import edit_ops as ops
from cceditz.model import Asset, Clip, Project


def make_project():
    p = Project(name="b", fps=30)
    song = Asset("song", "audio", "song.mp3", "song.mp3", 20.0, 0, 0, True, bpm=120.0, beats=[i * 0.5 for i in range(40)])
    video = Asset("vid", "video", "vid.mp4", "vid.mp4", 10.0, 640, 360, True, bpm=90.0, beats=[i * 0.667 for i in range(15)])
    p.assets += [song, video]
    music = Clip("media", 0.0, 10.0, asset_id="song")
    footage = Clip("media", 2.0, 5.0, asset_id="vid")
    p.tracks[4].clips.append(music)
    p.tracks[1].clips.append(footage)
    return p, music, footage


class BeatSourceTests(unittest.TestCase):
    def test_only_the_chosen_song_gives_beats(self):
        p, music, footage = make_project()
        p.beat_asset = "song"
        beats = ops.project_beats(p)
        self.assertTrue(np.allclose(beats, np.arange(0, 10.01, 0.5)))
        self.assertEqual(len(beats), 21)  # 0 .. 10 (the song clip), nothing from the video

    def test_moving_a_video_does_not_change_the_beats(self):
        p, music, footage = make_project()
        p.beat_asset = "song"
        before = ops.project_beats(p).copy()
        footage.start = 5.3
        footage.duration = 3.0
        self.assertTrue(np.array_equal(before, ops.project_beats(p)))
        p.tracks[1].clips.clear()
        self.assertTrue(np.array_equal(before, ops.project_beats(p)))

    def test_choosing_the_video_as_the_source_uses_its_beats(self):
        p, music, footage = make_project()
        p.beat_asset = "vid"
        beats = ops.project_beats(p)
        self.assertEqual(len(beats), 8)  # the 5 s the clip shows, at 90 BPM spacing
        self.assertTrue(beats.min() >= footage.start - 1e-6 and beats.max() < footage.end + 1e-6)

    def test_without_a_choice_music_wins_over_video_sound(self):
        p, music, footage = make_project()  # an older project: nothing was chosen
        self.assertEqual(ops.beat_source_ids(p), {"song"})
        self.assertEqual(len(ops.project_beats(p)), 21)

    def test_without_any_music_the_analyzed_video_is_used(self):
        p, music, footage = make_project()
        p.assets = [a for a in p.assets if a.id != "song"]
        p.tracks[4].clips.clear()
        self.assertEqual(ops.beat_source_ids(p), {"vid"})
        self.assertGreater(len(ops.project_beats(p)), 0)

    def test_nothing_analyzed_gives_no_beats(self):
        p = Project(name="n")
        p.assets.append(Asset("v", "video", "v.mp4", "v.mp4", 5.0, 640, 360, True))
        p.tracks[0].clips.append(Clip("media", 0.0, 5.0, asset_id="v"))
        self.assertEqual(len(ops.project_beats(p)), 0)

    def test_a_removed_song_falls_back_instead_of_breaking(self):
        p, music, footage = make_project()
        p.beat_asset = "gone"
        self.assertEqual(ops.beat_source_ids(p), {"song"})

    def test_the_choice_is_saved_with_the_project(self):
        p, music, footage = make_project()
        p.beat_asset = "song"
        self.assertEqual(Project.from_dict(p.to_dict()).beat_asset, "song")
        data = p.to_dict()
        data.pop("beat_asset")  # a project saved before this existed
        self.assertEqual(Project.from_dict(data).beat_asset, "")


if __name__ == "__main__":
    unittest.main()
