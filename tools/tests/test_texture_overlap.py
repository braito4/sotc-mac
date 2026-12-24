"""22i selection, isolated build and bounded event reporting."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from analyze_texture_overlap import review, save_overlap


class OverlapTests(unittest.TestCase):
    def test_ranges_and_reporting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root/'check'
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-I', TOOLS.parent/'runtime/src',
                            TOOLS/'tests/texture_overlap.cpp', '-o', exe], check=True)
            (root/'console.log').write_bytes(subprocess.check_output([exe]))
            result = save_overlap(root)
            self.assertEqual(json.loads((root/'texture-overlap.json').read_text()), result)
            self.assertEqual(result['sampled_lower_bounds'], dict(mark=3, protect=1, upload=2, capped=1))
            self.assertEqual([p['uid'] for p in result['sampled_pairs']], [0, 4097])

    def test_address_reuse_and_sampling(self):
        report = review(['SOTC_OVERLAP mark n=128 uid=1 image=0x1000+32 range=0x1004+4',
                         'SOTC_OVERLAP upload n=64 uid=2 image=0x1000',
                         'SOTC_OVERLAP upload n=65 uid=1 image=0x2000',
                         'SOTC_OVERLAP mark n=2 uid=6 image=0x2000+32 range=0x2004+4'])
        self.assertEqual(report['sampled_pairs'], [])
        self.assertEqual(report['sampled_lower_bounds']['mark'], 128)
        self.assertEqual(review([])['sampled_pairs'], [])

    def test_capture_requests_share_only_their_log_interval(self):
        requests = review([
            'SOTC_GEOMETRY requested=normal wall_us=2357 queued=0',
            'Frame stats: 6 FPS',
            'SOTC_OVERLAP mark n=128 uid=1 image=0x1000+32 range=0x1004+4',
            'SOTC_GEOMETRY requested=artifact wall_us=2359 queued=0',
            'SOTC_OVERLAP upload n=64 uid=1 image=0x1000',
            'Frame stats: 5 FPS',
            'SOTC_OVERLAP protect n=1 uid=6 image=0x2000+32 range=0x2004+4',
        ])['capture_requests']
        self.assertEqual([r['mark'] for r in requests], ['normal', 'artifact'])
        self.assertEqual(requests[0]['logged_events']['mark'], 0)
        self.assertEqual(requests[1]['logged_events'], dict(mark=1, protect=0, upload=1, capped=0))
