"""Exercise the native recorder route and the real capture boundaries without a GPU."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_gpu import backport_state, build_path, source_path
from compare_polygon_frames import compare_session
from analyze_geometry_marks import analyze


@unittest.skipUnless(sys.platform == 'darwin' and (build_path() / 'build.ninja').is_file(),
                     'requires prepared ARM64 renderer')
class NativeRecorderTest(unittest.TestCase):
    def test_auto_then_queued_f9_direct_metal(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve()
            self.assertEqual(backport_state(source_path()), 'after')
            video = source_path() / 'gpu/shadps4/video_core'
            capture = video / 'renderer_vulkan/vk_frame_capture.cpp'
            native = (video / 'renderer_metal/mtl_recorder.mm').read_text()
            start = native.index('    void Draw(const Backend::DrawCommand&')
            end = native.index('    void BindIndexBuffer(', start)
            (stage / 'metal_commands.inc').write_text(native[start:end])
            base = Path(__file__).with_name('animation_frame_marks.cpp').read_text()
            fixture = stage / 'frames.cpp'
            fixture.write_text('#include "gpu_geometry_animation.h"\n'
                               'extern "C" void exercise_recorder(std::uint64_t,std::uint64_t);\n'
                               + base[:base.index('    for (SDL_Scancode code')] + r"""
    SotcGeometry::RequestAutomatic();
    for (int i=0; i<2; ++i) {
        const auto mark = AnimationFrameMarks::snapshot();
        if (!mark.label || std::string_view(mark.label)!=(i ? "artifact" : "auto")) return 5;
        flip();
        exercise_recorder(mark.wall_us,0);
        FrameCapture::BeginPass(&screen,1,nullptr);
        FrameCapture::BeginPass(&target,1,nullptr);
        if (!i && (!key(SDL_SCANCODE_F9) || !key(SDL_SCANCODE_F8))) return 6;
        exercise_recorder(mark.wall_us,mark.wall_us);
        FrameCapture::BeginCommand("draw",12,10);
        FrameCapture::Binding("index",0,2,0x3000,6,0x100,0,false);
        FrameCapture::Draw(1,2,3,1);
        FrameCapture::BeginPass(&screen,1,nullptr);
        exercise_recorder(mark.wall_us,0);
    }
    SotcGeometry::RequestAutomatic();
    if (AnimationFrameMarks::snapshot().label) return 7;
    return 0;
}
""")
            commands = json.loads(subprocess.check_output(['ninja', '-t', 'compdb'], cwd=build_path()))
            src = capture
            args = shlex.split(next(c['command'] for c in commands if c['file'] == str(src)))
            for flag in ('-o', '-MF', '-MT'):
                at = args.index(flag)
                del args[at:at+2]
            args.remove('-c')
            args.remove(str(src))
            binary = stage / 'fixture'
            subprocess.run(args + ['-O0', '-UNDEBUG', '-I'+str(stage), str(capture), str(fixture),
                           str(Path(__file__).with_name('geometry_recorder.cpp')), '-o', str(binary)],
                           cwd=stage, check=True)
            folder = stage / 'captures'
            folder.mkdir()
            env = dict(os.environ, SOTC_GEOMETRY_MARK='1', SOTC_ANIMATION_MARKS='1',
                       BB_CAPTURE_DRAWS='1', BB_CAPTURE_DIR=str(folder))
            result = subprocess.run([binary], env=env, check=True, stdout=subprocess.PIPE, timeout=30)
            (stage/'console.log').write_bytes(result.stdout)
            self.assertEqual([x['mark'] for x in analyze(stage)['marks']], ['auto', 'artifact'])
            self.assertFalse(compare_session(stage)['pairs'])
