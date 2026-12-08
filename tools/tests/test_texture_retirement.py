"""Exercise the renderer's direct download branch with a deliberately delayed GPU copy."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_gpu import backport_state, source_path


@unittest.skipUnless(source_path().is_dir(), "requires a prepared native renderer checkout")
class TextureRetirementTest(unittest.TestCase):
    def setUp(self):
        self.assertEqual(backport_state(source_path()), 'after')

    def test_guest_page_reuse(self):
        relative = 'gpu/shadps4/video_core/texture_cache/texture_cache.cpp'
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            baseline = stage / 'original.cpp'
            baseline.write_bytes(subprocess.check_output(
                ['git', '-C', source_path(), 'show', 'HEAD:' + relative]))
            source = source_path() / relative
            for path, fixed in ((baseline, False), (source, True)):
                contents = path.read_text()
                start = contents.index('    if (GuestInPlace()', contents.index('void TextureCache::DownloadImageMemory'))
                end = contents.index('    const auto download =', start)
                branch = contents[start:end]
                if fixed:
                    self.assertIn('DownloadImageMemory(image_id, DownloadMode::BeforeFence);', contents)
                    self.assertIn('DownloadImageMemory(image_id, DownloadMode::BeforeFree);', contents)
                fixture = Path(__file__).with_name('texture_retirement.cpp').read_text()
                generated = stage / 'test.cpp'
                generated.write_text(fixture.replace('// DIRECT_DOWNLOAD', branch))
                binary = stage / 'test'
                subprocess.run(['clang++', '-std=c++20', '-O2', f'-DFIXED={int(fixed)}',
                                generated, '-o', binary], check=True)
                subprocess.run([binary], check=True)

    def test_drawable_access_before_acquisition(self):
        relative = 'gpu/shadps4/video_core/renderer_metal/mtl_present.mm'
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            source = (source_path() / relative).read_text()
            start = source.index('        const BOOL render_only')
            acquire = 'id<CAMetalDrawable> drawable = [layer nextDrawable];'
            end = source.index(acquire, start) + len(acquire)
            self.assertIn('layer.framebufferOnly = YES;', source[:source.index('bool Present(')])
            self.assertIn('[blit copyFromTexture:target', source[end:])
            fixture = Path(__file__).with_name('present_drawable.mm').read_text()
            generated = stage / 'present.mm'
            generated.write_text(fixture.replace('// ACQUIRE_DRAWABLE', source[start:end]))
            binary = stage / 'present'
            subprocess.run(['clang++', '-std=c++20', '-fobjc-arc', '-framework', 'Foundation',
                            generated, '-o', binary], check=True)
            subprocess.run([binary], check=True)
