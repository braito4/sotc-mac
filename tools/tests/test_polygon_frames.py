from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compare_polygon_frames import compare_session


VS, PS = '0000000000000001', '0000000000000002'


class PolygonFramesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name).resolve()
        (self.run / 'captures').mkdir()
        (self.run / 'console.log').touch()

    def frame(self, stamp, label, indices, closed=True, truncated=False, declared=None):
        path = self.run / 'captures' / f'frame_{stamp}_{label}.txt'
        lines = ['presented buffer 0x123',
                 f'animation mark {label} requested_us {stamp} begin_us {stamp} end_us {stamp}',
                 f'#0 PASS draws {len(indices) if declared is None else declared} (indices 6), vs/ps']
        for i, address in enumerate(indices):
            lines.extend([f'  command {i} shaders {VS}/{PS} counts 3/1 draw tick {stamp} completed_cached 0',
                          f'    index stage {VS} slot 2 guest {address} bytes 6 host_base 0x200 offset 4 read',
                          f'    vertex stage {VS} slot 0 guest 0x123 bytes 48 host_base 0x555 offset 0 read',
                          f'    shader stage {VS} slot 2 guest 0x123 bytes 12 host_base 0x888 offset 8 read',
                          f'    shader stage {PS} slot 0 guest 0x456 bytes 12 host_base 0x999 offset {stamp} read'])
        if truncated:
            lines.append('    bindings truncated at 128')
        path.write_text('\n'.join(lines) + '\n')
        if closed:
            with (self.run / 'console.log').open('a') as console:
                print(f'Frame capture: 1 passes written to {path}', file=console)
        return path

    def test_reordering_and_pixel_bindings_do_not_change_geometry(self):
        self.frame(9, 'normal', ['0x100', '0x110'])
        self.frame(10, 'artifact', ['0x110', '0x100'])
        pair, = compare_session(self.run)['pairs']
        self.assertEqual(pair['changed_groups'], 0)
        self.assertEqual(pair['artifact_draws'], 2)

    def test_changed_range_and_repeated_draws(self):
        self.frame(1, 'normal', ['0x100'])
        self.frame(2, 'artifact', ['0x100', '0x100', '0x110'])
        pair, = compare_session(self.run)['pairs']
        changes = pair['differences']
        self.assertEqual([(d['normal_count'], d['artifact_count']) for d in changes], [(1, 2), (0, 1)])
        self.assertEqual(changes[1]['artifact_pass_command'], [(0, 2)])
        self.assertEqual([b.split()[0] for b in changes[1]['bindings']], ['index', 'shader', 'vertex'])
        self.assertIn('guest 0x110', changes[1]['bindings'][0])

    def test_unfinished_or_truncated_frames_cannot_form_a_pair(self):
        self.frame(1, 'normal', ['0x100'])
        self.frame(2, 'artifact', ['0x110'], closed=False)
        self.frame(3, 'artifact', ['0x110'], truncated=True)
        self.frame(4, 'normal', ['0x100'], declared=2)
        self.frame(5, 'artifact', ['0x110'])
        report = compare_session(self.run)
        self.assertFalse(report['pairs'])
        self.assertEqual(len(report['gaps']), 5)
