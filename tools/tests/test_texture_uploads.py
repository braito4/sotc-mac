"""Check the launch window and incomplete-run reporting with synthetic rows."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze_texture_uploads as textures


class TextureUploads(unittest.TestCase):
    def test_texture_peak_and_interrupted_run(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        with (self.d/'frames.csv').open('w', newline='') as stream:
            out = csv.writer(stream)
            out.writerow(textures.FIELDS)
            out.writerow([0]*7)
            out.writerow([1, 2000, 3, 10, 4, 16, 5])
            out.writerow([2, 1000, 123, 900, 2, 31, 0])
            out.writerow([3, 100, 10, 'nan', 1, 1, 1])
            out.writerow([4, 100, 1])
            out.writerows([t, 1000, 1, 990 if t > 60 else 1, 1, 10, 0] for t in range(31, 91))
        report = textures.save_texture_report(self.d, 0)
        self.assertEqual(report['startup_peak']['t_s'], 2)
        self.assertEqual(report['rejected_rows'], 2)
        self.assertEqual(report['fixed_30_90s']['refresh_ms_per_frame'], 10)
        self.assertEqual(json.loads((self.d/'texture-report.json').read_text()), report)
        failed = textures.save_texture_report(self.d, 23)
        self.assertFalse(failed['completed'])
        self.assertIsNone(failed['fixed_30_90s'])
        self.assertEqual(failed['startup_peak'], report['startup_peak'])
        (self.d/'frames.csv').write_text('t_s,frame_ms\n1,200\n')
        self.assertIsNone(textures.frame_summary(self.d/'frames.csv')['fixed_30_90s'])
