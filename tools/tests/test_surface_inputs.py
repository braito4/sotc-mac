import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('surface_inputs', Path(__file__).parents[1] / 'analyze_surface_inputs.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SurfaceInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'writeback-1-inputs.json'
        self.meta = {'sequence': 1, 'entry': 'fixture', 'guard_sequence': 7, 'active': 3,
                     'invalid_active_references': 0, 'rebound_for_dispatch': True,
                     'inputs': [{'slot': 9, 'snapshot_offset': 0, 'bytes': 40, 'adjust': 4, 'stride': 12}]}
        self.save()
        self.data = b'HEAD'+struct.pack('<9f', 1, 2, 3, float('nan'), 0, 0, 7, 8, 9)
        (self.root/'writeback-1-inputs.bin').write_bytes(self.data)
        (self.root/'writeback-1-indices.bin').write_bytes(struct.pack('<3I', 0, 2, 0))
        (self.root/'writeback-1-push.bin').write_bytes(bytes(256))

    def save(self):
        self.path.write_text(json.dumps(self.meta))

    def test_active_only_and_no_output(self):
        r = module.inspect(self.path, 13)
        self.assertFalse(r['completed_output_available'])
        self.assertEqual(r['inputs'][0]['nonfinite_vertices'], 0)
        self.assertEqual(r['inputs'][0]['finite_min'], [1, 2, 3])

    def test_history_nan_overlap_with_output(self):
        (self.root/'writeback-1-indices.bin').write_bytes(struct.pack('<3I', 0, 1, 1))
        out = {'sequence': 1, 'entry': 'fixture', 'completed': True, 'active_elements_known': True,
               'active_inputs': {'guard_sequence': 7, 'active': 3, 'outputs': [{'slot': 13, 'adjust': 4, 'stride': 12}]},
               'outputs': [{'slot': 13, 'bytes': 40}]}
        (self.root/'writeback-1.json').write_text(json.dumps(out))
        (self.root/'writeback-1-slot13-after.bin').write_bytes(self.data)
        r = module.inspect(self.path, 13)
        self.assertEqual(r['inputs'][0]['nonfinite_input_and_output_vertices'], 1)
        self.assertEqual(r['nonfinite_output_with_finite_selected_inputs'], 0)
        out['active_inputs']['guard_sequence'] = 8
        (self.root/'writeback-1.json').write_text(json.dumps(out))
        with self.assertRaises(ValueError):
            module.inspect(self.path, 13)

    def test_blocked_short_source_preserves_evidence(self):
        self.meta['inputs'][0]['bytes'] = 16
        self.meta['invalid_active_references'] = 1
        self.meta['rebound_for_dispatch'] = False
        self.save()
        r = module.inspect(self.path, 13)
        self.assertEqual(r['invalid_active_references'], 1)
        self.assertFalse(r['completed_output_available'])

    def test_truncated_indices(self):
        (self.root/'writeback-1-indices.bin').write_bytes(b'')
        with self.assertRaises(ValueError):
            module.inspect(self.path, 13)

    def test_truncated_source(self):
        (self.root/'writeback-1-inputs.bin').write_bytes(b'')
        with self.assertRaises(ValueError):
            module.inspect(self.path, 13)

    def test_mixed_parameter_words_not_float_flags(self):
        self.meta['inputs'][0]['stride'] = 0
        self.save()
        r = module.inspect(self.path, 13)
        self.assertEqual(r['inputs'][0]['first_u32_words'][0], '3f800000')
        self.assertNotIn('nonfinite_vertices', r['inputs'][0])


if __name__ == '__main__':
    unittest.main()
