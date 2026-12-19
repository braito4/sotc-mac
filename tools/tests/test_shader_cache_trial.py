"""Private cache trial controls. No game, driver or real cache required."""
import json
import os
import subprocess
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reuse_shader_cache as cache


class ShaderCacheTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'gpu-game-state-new'
        self.target.mkdir()
        self.identity = {'image': 'fixture'}
        self.db = Path('cache/CUSA08809-arm64-srt')
        self.archive = Path('cache/metal-shadow/pipelines.binaryarchive')

    def seed(self, name, keys):
        d = self.root / ('gpu-game-state-' + name)
        db = d / self.db
        db.mkdir(parents=True)
        (db / 'profile.bin').write_bytes(struct.pack('<4I', 0x42425043, 34, 11, 8) + bytes(72))
        for i in range(keys):
            (db / f'g_{i}.key').write_bytes(struct.pack('<IIQ', 8, 0, i))
        (db / '0x0000000000000001.meta').write_bytes(struct.pack('<IIQQI', 11, 34, 1, 0, 0))
        (db / 'module_0.spv').write_bytes(struct.pack('<I', 0x07230203) + bytes(16))
        (d / self.archive).parent.mkdir()
        (d / self.archive).write_bytes(bytes(60))
        (d / cache.MARKER).write_text(json.dumps(self.identity))
        (d / cache.COMPLETE).touch()
        return d

    def test_auto_first_run_then_reuse_completed_trial(self):
        image = self.root / 'image'
        image.write_bytes(b'game image fixture')
        library = self.root / 'renderer'
        library.write_bytes(b'new renderer fixture')
        env = dict(os.environ, SOTC_SHADER_SEED='auto')
        env.pop('BB_TOGGLE_FILE', None)
        self.identity = cache.identity(library, image, env)
        foreign = self.seed('previous', 6)
        (foreign / cache.MARKER).write_text(json.dumps(dict(self.identity, library='older')))
        (self.seed('bad', 5) / self.db / 'module_0.spv').write_bytes(bytes(40))
        def prepare(state):
            return subprocess.check_output(
                [sys.executable, cache.__file__, '--state', state, '--library', library, '--image', image],
                env=env, text=True)
        self.assertIn('Shader cache: cold run;', prepare(self.target))
        self.assertFalse((self.target / 'cache').exists())
        self.assertEqual(json.loads((self.target / cache.MARKER).read_text()), self.identity)
        self.assertFalse((self.target / cache.TRIAL_COMPLETE).exists())
        generated = self.seed('generated', 3)
        (generated / 'cache').rename(self.target / 'cache')
        subprocess.run([sys.executable, cache.__file__, '--state', self.target, '--complete'],
                       env=env, check=True)
        self.assertTrue((self.target / cache.TRIAL_COMPLETE).is_file())
        self.seed('smaller', 1)
        next_run = self.root / 'gpu-game-state-next'
        next_run.mkdir()
        log = prepare(next_run)
        self.assertIn('copied compatible completed run gpu-game-state-new;', log)
        self.assertIn('Shader seed: keys=3 ', log)
        (next_run / self.archive).write_bytes(b'independent')
        self.assertEqual((self.target / self.archive).read_bytes(), bytes(60))

    def test_auto_does_not_replace_existing_cache(self):
        (self.target / 'cache').mkdir()
        with self.assertRaisesRegex(ValueError, 'Refusing to replace'):
            cache.prepare(self.target, self.identity, 'auto')

    def test_best_complete_snapshot_can_precede_latest(self):
        old = self.seed('old', 4)
        self.seed('short', 1)
        (self.seed('partial', 6) / self.archive).unlink()
        (self.seed('foreign', 7) / cache.MARKER).write_text('{}')
        (self.seed('running', 8) / cache.COMPLETE).unlink()
        (self.seed('bad', 9) / self.db / 'module_0.spv').write_bytes(bytes(40))
        self.assertTrue(cache.prepare(self.target, self.identity, 'best'))
        self.assertEqual(len(list((self.target / self.db).glob('*.key'))), 4)
        (self.target / self.archive).write_bytes(b'changed')
        self.assertEqual((old / self.archive).read_bytes(), bytes(60))

    def test_cold_and_trial_markers_are_isolated(self):
        d = self.seed('trial', 2)
        (d / cache.COMPLETE).rename(d / cache.TRIAL_COMPLETE)
        self.assertFalse(cache.prepare(self.target, self.identity))
        self.assertFalse(cache.prepare(self.target, self.identity, 'cold'))
        self.assertFalse((self.target / 'cache').exists())
        self.assertTrue(cache.prepare(self.target, self.identity, 'best'))

    def test_incomplete_or_linked_cannot_be_reported_warm(self):
        (self.seed('interrupted', 3) / (str(self.archive) + '.loading')).touch()
        (self.seed('version', 4) / self.db / 'profile.bin').write_bytes(bytes(88))
        (self.seed('mismatch', 5) / self.db / 'module_0.spv').unlink()
        (self.seed('link', 6) / self.db / 'extra').symlink_to(self.target)
        with self.assertRaises(ValueError):
            cache.prepare(self.target, self.identity, 'best')
        self.assertFalse((self.target / 'cache').exists())

    def test_clone_failure_does_not_publish_partial_files(self):
        self.seed('old', 2)
        def fail(command, **_):
            d = Path(command[-1])
            d.mkdir()
            (d / 'partial').touch()
            raise OSError('unsupported')
        with patch.object(cache.platform, 'system', return_value='Darwin'), \
                patch.object(cache.subprocess, 'run', side_effect=fail):
            self.assertTrue(cache.prepare(self.target, self.identity, 'best'))
        self.assertFalse((self.target / 'cache/partial').exists())
