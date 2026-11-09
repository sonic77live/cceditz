"""The timeline has unlimited lanes: an empty one always waits below the last used one."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz.model import LANES, Clip, Project

QApplication.instance() or QApplication([])


class LaneTests(unittest.TestCase):
    def test_spare_lane_grows_and_shrinks(self):
        p = Project(name="t")
        self.assertEqual(len(p.tracks), LANES)
        p.tracks[LANES - 1].clips.append(Clip("solid", 0.0, 1.0))
        p.fit_lanes()
        self.assertEqual(len(p.tracks), LANES + 1)  # one empty lane below the last used one
        p.tracks[LANES].clips.append(Clip("solid", 0.0, 1.0))
        p.fit_lanes()
        self.assertEqual(len(p.tracks), LANES + 2)
        p.tracks[LANES].clips.clear()
        p.tracks[LANES - 1].clips.clear()
        p.fit_lanes()
        self.assertEqual(len(p.tracks), LANES)

    def test_reload_keeps_lanes(self):
        p = Project(name="t")
        for _ in range(12):
            p.tracks[-1].clips.append(Clip("solid", 0.0, 1.0))
            p.fit_lanes()
        self.assertEqual(len(p.tracks), 17)
        q = Project.from_dict(p.to_dict())
        self.assertEqual(len(q.tracks), 17)


if __name__ == "__main__":
    unittest.main()
