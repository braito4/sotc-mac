import os
from pathlib import Path
import subprocess
import unittest


class TempleProfiles(unittest.TestCase):
    def test_modes(self):
        for profile in ('22g', '22h', '22i', '22j', 'bad'):
            result = subprocess.run(['bash', '-ec', """
                source tools/reference-render-settings.sh
                sotc_idol_profile
                echo "${SOTC_TEXTURE_OVERLAP:-0} ${SOTC_ORDERED_RELEASES:-0} ${SOTC_ORDERED_RECIPES:-0} ${BB_HONEST_FLIPS:-0} ${BB_HONEST_LABELS:-0} ${BB_PIPELINE_CACHE:-0}"
                echo "$SOTC_GPU_SUBMIT_TRACE $SOTC_GPU_ENCODER_PROGRESS $SOTC_ARCHIVE_WRITE_SECONDS $SOTC_GPU_WATCHDOG_SECONDS $SOTC_IDOL_TRACE $SOTC_POOL_REGIONS $SOTC_LINEAR_VOLUME"
                """], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True,
                env=dict(PATH=os.environ["PATH"], SOTC_IDOL_PROFILE=profile,
                         SOTC_GPU_SUBMIT_TRACE='1', SOTC_GPU_ENCODER_PROGRESS='1'))
            if profile == 'bad':
                self.assertEqual(result.returncode, 24)
            else:
                self.assertEqual(result.returncode, 0)
                expected = '1 1 1 1 1 1' if profile == '22j' else (
                    '1 0 0 0 0 0' if profile == '22i' else '0 0 0 0 0 0')
                self.assertEqual(result.stdout.splitlines()[-2], expected)
                flags = '1 1' if profile == '22g' else '0 0'
                self.assertEqual(result.stdout.splitlines()[-1], flags+' 600 120 1 1 1')
