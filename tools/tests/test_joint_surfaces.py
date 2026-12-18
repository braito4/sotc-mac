"""Regression controls for paired attribute and position writeback."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze_geometry_marks as geo
from surface_writeback import select


class JointSurfaceTest(unittest.TestCase):
    def setUp(self):
        layout = ',1,4,0,2,4,10,8,8,13,12,12,32'
        self.guard = 'a'+layout+';b'+layout
        self.records = 'init,3,1048576;first,5,1048576,4;second,5,1048576,4;a,10+13,1048576;b,10+13,1048576'

    def test_selects_both_outputs_and_preserves_producers(self):
        control = self.records.replace('10+13', '13')
        self.assertEqual(select('positions', self.guard, self.records), control)
        self.assertEqual(select('both', self.guard, control), self.records)
        self.assertEqual(select('both', self.guard, self.records), self.records)

    def test_rejects_mixed_or_modified_settings(self):
        for guard, records in [('', self.records), (self.guard, ''),
                               (self.guard.replace('10,8,8', '10,8,4'), self.records),
                               (self.guard.replace('b,', 'a,'), self.records),
                               (self.guard, self.records.replace('b,10', 'z,10')),
                               (self.guard, self.records.replace('b,10', 'a,10')),
                               (self.guard, self.records.replace('10+13,1048576', '10+13,4'))]:
            with self.assertRaises(ValueError):
                select('both', guard, records)
        with self.assertRaises(ValueError):
            select('unknown', self.guard, self.records)

    def test_sampled_transfers_are_separate_from_draw_evidence(self):
        settings = {'SOTC_SURFACE_MODE':'both', 'SOTC_FRAGMENT_WRITEBACK':self.records}
        event = ('Fragment writeback group: sequence=11 entry=a outputs=2 slots=10,13 '
                 f'counter_slot=64 bytes={geo.BASE} completed=1 backing_published=1 staging_updated=1 '
                 'counter_binding_unchanged=1')
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            lines = ['GPU supervisor: settings='+json.dumps(settings),
                     event.replace('entry=a', 'entry=foreign'), event.replace('staging_updated=1', 'staging_updated=0'),
                     event.replace(str(geo.BASE), '512'), event.replace('slots=10,13', 'slots=13,64')]
            log = run / 'console.log'
            log.write_text('\n'.join(lines))
            result = geo.analyze(run)
            self.assertTrue(result['surface_writeback']['both_outputs_configured'])
            self.assertEqual(result['surface_writeback']['sampled_joint_transfers'], 0)
            log.write_text('\n'.join(lines+[event, event]))
            result = geo.analyze(run)
            self.assertEqual(result['surface_writeback']['sampled_joint_transfers'], 1)
            self.assertFalse(result['comparisons'])
