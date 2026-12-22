import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze_frame_pacing import review


class FramePacing(unittest.TestCase):
    def measure(self, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'frames.csv'
            path.write_text('t_s,frame_ms\n'+rows)
            return review(path)

    def test_adjacent(self):
        r = self.measure('29.9,200\n30.1,100\n30.2,100\n30.5,300\n30.75,250\n')
        self.assertEqual((r['frames'], r['pairs'], r['p95_change_ms']), (4, 3, 200))
        self.assertEqual(r['median_change_ms'], 50)
        self.assertAlmostEqual(r['over_250ms_per_minute'], 60/.75)

    def test_no_bridge(self):
        r = self.measure('30.1,100\n31.2,100\n31.3,nan\n31.4,100\n')
        self.assertEqual((r['pairs'], r['gaps'], r['rejected']), (0, 1, 1))
        self.assertIsNone(r['p95_change_ms'])
        self.assertIsNone(self.measure('')['over_250ms_per_minute'])
