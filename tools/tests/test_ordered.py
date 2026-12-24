"""22j controls for portable cache inputs and bounded runtime evidence."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze_ordered
import reuse_shader_cache as cache
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shader_cache_trial as fixtures


class RecipeTransfer(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.ShaderCacheTrial()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.target, self.db, self.archive = fixture.target, fixture.db, fixture.archive
        fixture.identity.update(library='old', system='test')
        self.expected = dict(fixture.identity)
        self.source = fixture.seed('old', 2)
        (self.source / cache.COMPLETE).rename(self.source / cache.TRIAL_COMPLETE)
        self.metal = self.archive.parent / 'shader.metal'
        (self.source / self.metal).write_text('fixture')
        self.fixture = fixture

    def prepare(self):
        return cache.prepare(self.target, self.expected, 'auto', recipes=True)

    def test_only_inputs_transfer_and_are_independent(self):
        (self.source / self.archive).rename(self.source / self.archive.with_suffix('.binaryarchive.loading'))
        (self.source / self.archive.parent / 'tmp.metallib').touch()
        self.assertTrue(self.prepare())
        self.assertEqual(list((self.target / self.archive.parent).iterdir()), [self.target / self.metal])
        (self.target / self.metal).write_text('changed')
        self.assertEqual((self.source / self.metal).read_text(), 'fixture')
        self.assertTrue((self.source / self.archive.with_suffix('.binaryarchive.loading')).is_file())
        self.assertEqual(cache.metal_inventory(self.target / 'cache', recipes_only=True), (2, 1))

    def test_missing_archive_only_accepted_with_opt_in(self):
        (self.source / self.archive).unlink()
        self.expected['library'] = 'old'
        self.assertFalse(cache.prepare(self.target, self.expected, 'auto'))
        with self.assertRaises(ValueError):
            cache.prepare(self.target, self.expected, 'best', recipes=True)
        self.assertTrue(self.prepare())

    def test_identity_and_completion_required(self):
        for field in ('library', 'image', 'system', 'settings', 'toggles'):
            with self.subTest(field=field):
                (self.source / cache.MARKER).write_text(json.dumps(
                    dict(self.fixture.identity, **{field: 'other'})))
                self.assertFalse(self.prepare())
        (self.source / cache.MARKER).write_text(json.dumps(self.fixture.identity))
        (self.source / cache.TRIAL_COMPLETE).unlink()
        self.assertFalse(self.prepare())
        self.assertFalse((self.target / 'cache').exists())

    def test_reject_link_or_damaged_header(self):
        link = self.source / self.archive.parent / 'extra.metal'
        link.symlink_to(self.source / self.metal)
        self.assertFalse(self.prepare())
        link.unlink()
        (self.source / self.db / 'module_0.spv').write_bytes(bytes(48))
        self.assertFalse(self.prepare())
        self.assertFalse((self.target / 'cache').exists())

    def test_complete_native_snapshot_takes_priority_without_merging(self):
        (self.source / self.archive).unlink()
        self.fixture.identity = self.expected
        self.fixture.seed('native', 1)
        self.assertTrue(self.prepare())
        self.assertFalse((self.target / self.metal).exists())
        self.assertEqual(cache.metal_inventory(self.target / 'cache'), (1, 1))


class OrderedProfile(unittest.TestCase):
    def test_last_valid_samples(self):
        summary = analyze_ordered.review([
            'Shader seed: keys=22 shaders=5 method=recipes prepare_ms=10',
            'SOTC_ORDER warm status=ready total=22 loaded=17 us=8000',
            'SOTC_ORDER flip n=120 total_us=240000 us=3000',
            'SOTC_ORDER flip n=121 total_us=12 us=30',
            'SOTC_ORDER queued n=4096 irq=8 submitted=7',
            'SOTC_ORDER queued n=8192 irq=8 submitted=10',
            'SOTC_ORDER render vs=a fs=b us=345000 archive=0 success=1',
            'SOTC_ORDER library entry=x us=420000 success=0',
            'SOTC_SLOW_COMPUTE_PIPELINE key=11 entry=y us=650000 archive=1 success=1'])
        self.assertEqual(summary['warmup'], dict(status='ready', loaded=17, total=22, ms=8))
        self.assertEqual(summary['seed_method'], 'recipes')
        self.assertEqual(summary['render_waits']['mean_ms'], 2)
        self.assertEqual(summary['queued_releases']['submitted'], 7)
        self.assertEqual(summary['slow_count'], 3)
        self.assertEqual(summary['slowest'][0]['us'], 650000)

    def test_missing_and_failed_warmup(self):
        result = analyze_ordered.review(['SOTC_ORDER warm status=ready total=2 loaded=3 us=4'])
        for key in ('warmup', 'render_waits', 'queued_releases', 'seed_method'):
            self.assertIsNone(result[key])
        for status in ('disabled', 'cold', 'incompatible', 'damaged'):
            report = analyze_ordered.review([f'SOTC_ORDER warm status={status} total=0 loaded=0 us=1'])
            self.assertEqual(report['warmup']['status'], status)
