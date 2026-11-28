from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_gpu import backport_state, source_path


@unittest.skipUnless(source_path().is_dir(), "requires a prepared native renderer checkout")
class ReferenceUpdatesTest(unittest.TestCase):
    def test_ranges_and_metadata_reads(self):
        base = source_path()
        self.assertEqual(backport_state(base), "after")
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            video = base / 'gpu/shadps4/video_core'
            files = {path.name: path.read_text() for path in
                     (video / 'texture_cache/texture_cache.h', video / 'buffer_cache/buffer_cache.cpp')}

            compiler = ['clang++', '-std=c++23', '-O2',
                        '-I' + str(base / 'gpu/shadps4'), '-I' + str(base / 'deps/macos-arm64/include')]
            binary = stage / 'fixture'
            subprocess.run(compiler + [Path(__file__).with_name('upstream_range_set.cpp'), '-o', binary],
                           check=True)
            subprocess.run([binary], check=True, timeout=30)

            # Exercise the actual lookup and fill paths with a recorder instead of a Metal device.
            header = files['texture_cache.h']
            lookup = header[header.index('    std::optional<MetaType> IsMeta('):
                            header.index('    /// Returns true if a slice', header.index('    std::optional<MetaType> IsMeta('))]
            source = files['buffer_cache.cpp']
            start = source.index('bool BufferCache::SynchronizeMemoryFromImage(')
            handler = source[start:source.index('    // bbport: most texel buffers', start)]
            fixture = Path(__file__).with_name('metadata_fill.cpp').read_text()
            target = stage / 'metadata.cpp'
            target.write_text(fixture.replace('// LOOKUP', lookup)
                              .replace('// SYNC', handler + '    return false;\n}'))
            subprocess.run(compiler + [target, '-o', binary], check=True)
            subprocess.run([binary], check=True)
