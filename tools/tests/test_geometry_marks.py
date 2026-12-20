"""CPU checks for bounded geometry evidence, independently of native gameplay."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze_geometry_marks as geo
from build_gpu import ROOT


def samples():
    p = bytearray(geo.BASE + 12)
    d = bytearray(geo.BASE + geo.INDEX + 20)
    struct.pack_into('<III', p, geo.BASE, 0, 1, 2)
    struct.pack_into('<III', d, geo.BASE, 0, 1, 2)
    struct.pack_into('<IIIiI', d, geo.BASE+geo.INDEX, 3, 1, 0, 0, 0)
    return p, d


class GeometryTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'darwin', 'requires Metal headers')
    def test_metal_copies_with_cpu_buffers(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'copies'
            subprocess.run(['clang++', '-std=c++20', '-I', str(ROOT/'runtime/src'), '-fobjc-arc',
                            '-framework', 'Foundation', '-framework', 'Metal',
                            Path(__file__).with_name('geometry_capture.mm'), '-o', str(exe)], check=True)
            subprocess.run([exe], check=True)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Metal headers')
    def test_counter_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'budget'
            subprocess.run(['clang++', '-std=c++23', '-I', str(ROOT/'runtime/src'), '-fobjc-arc',
                            '-framework', 'Foundation', '-framework', 'Metal',
                            Path(__file__).with_name('counter_budget.mm'), '-o', str(exe)], check=True)
            import os
            subprocess.run([exe], check=True, env=dict(os.environ, SOTC_ENCODER_TIMES='1'))

    def test_exact_and_changed_snapshots(self):
        p, d = samples()
        r = geo.compare(p, d)
        self.assertEqual((r['shared_vertices'], r['changed_positions'], r['changed_attributes']), (3, 0, 0))
        struct.pack_into('<f', d, 12, float('inf'))
        d[geo.POS] = 81
        struct.pack_into('<I', d, geo.BASE + 8, 1)
        r = geo.compare(p, d)
        self.assertEqual((r['shared_vertices'], r['changed_positions'], r['changed_attributes']), (2, 1, 1))
        self.assertEqual((r['nonfinite_draw_vertices'], r['index_words_changed']), (1, 1))

    def test_nonfinite_positions_before_and_after_transfer(self):
        p, d = samples()
        struct.pack_into('<f', p, 0, float('nan'))
        d[:12] = p[:12]
        struct.pack_into('<f', d, 12, float('inf'))
        struct.pack_into('<f', p, 24, float('-inf'))
        struct.pack_into('<f', d, 24, float('nan'))
        result = geo.compare(p, d)
        self.assertEqual(result['nonfinite_shared_producer'], 2)
        self.assertEqual(result['nonfinite_draw_vertices'], 3)
        self.assertEqual(result['nonfinite_shared_unchanged'], 1)
        self.assertEqual(result['nonfinite_shared_new_at_draw'], 1)
        # A draw-only vertex cannot be classified as newly nonfinite.
        struct.pack_into('<I', p, geo.BASE+4, 0)
        self.assertEqual(geo.compare(p, d)['nonfinite_shared_new_at_draw'], 0)

    def test_attribute_counts_use_unique_shared_vertices(self):
        p, d = samples()
        struct.pack_into('<4e', d, geo.POS, float('nan'), float('inf'), 0, 0)
        struct.pack_into('<I', d, geo.BASE + 8, 0)
        result = geo.compare(p, d)
        self.assertEqual(result['shared_attributes_f16x4'],
                         dict(producer_nonfinite=0, draw_nonfinite=1, draw_all_bytes_zero=1))
        self.assertEqual(result['changed_positions'], 0)

    def test_bounds_and_signed_base_vertex(self):
        p, d = samples()
        at = geo.BASE + geo.INDEX
        struct.pack_into('<IIIiI', d, at, 2, 1, 1, -1, 0)
        d[24] = 7
        r = geo.compare(p, d)
        self.assertEqual((r['changed_positions'], r['shared_vertices'], r['index_words_compared']), (0, 2, 2))
        struct.pack_into('<i', d, at+12, -2)
        self.assertEqual(geo.compare(p, d)['outside_vertex_array'], 1)
        struct.pack_into('<I', d, at, geo.INDEX//4)
        self.assertIn('exceeds', geo.compare(p, d)['status'])
        struct.pack_into('<I', d, at, 0)
        self.assertEqual(geo.compare(p, d)['status'], 'empty draw')
        with self.assertRaises(ValueError):
            geo.compare(p[:-1], d)
        with self.assertRaises(ValueError):
            geo.compare(p, d[:-4])

    def test_closed_trace_required_and_cannot_mix_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            folder = run / 'captures'
            folder.mkdir()
            trace = folder / 'frame_123_artifact.txt'
            lines = ['presented buffer 0x80', 'animation mark artifact requested_us 123 begin_us 125 end_us 140']
            log = run / 'console.log'
            messages = []
            for n, data in enumerate(samples()):
                kind, group, shader, ps, slots, role = (
                    ('dispatch_indirect', 'COMPUTE dispatches', 0xd5618fb5, 0, (12, 9, 1), 'P'),
                    ('draw_indirect', 'PASS draws', 0x6fc416cb, 0xdc8ee4e9, (2, 3, 4), 'D'))[n]
                lines += [f'#{n} {group} 1', f'  command {n} shaders {shader:016x}/{ps:016x} counts 0/0 {kind} tick 1 completed_cached 0']
                for i, size in enumerate((geo.POS, geo.ATTR, geo.INDEX)):
                    bound = 'index' if n and i == 2 else 'shader'
                    stage = 0 if bound == 'index' else shader
                    mode = 'write' if not n and i < 2 else 'read'
                    lines.append(f'    {bound} stage {stage:016x} slot {slots[i]} guest {i+1:#x} bytes {size} host_base 0x8 offset 0 {mode}')
                binary = folder / f'geometry-123-{role}-1-2-3-{n+1}.bin'
                binary.write_bytes(data)
                messages.append(f'SOTC_GEOMETRY id={n+1} saved=1 bytes={len(data)}')
            trace.write_text('\n'.join(lines)+'\n')
            log.write_text('\n'.join(messages))
            self.assertFalse(geo.analyze(run)['comparisons'])
            messages.append(f'Frame capture: 2 passes written to {trace.resolve()}')
            log.write_text('\n'.join(messages))
            self.assertEqual(geo.analyze(run)['comparisons'][0]['shared_vertices'], 3)
            extra = binary.with_name('geometry-123-D-1-2-3-3.bin')
            extra.write_bytes(b'')
            self.assertFalse(geo.analyze(run)['comparisons'])
            extra.unlink()
            binary.rename(binary.with_name(binary.name.replace('123', '124')))
            self.assertFalse(geo.analyze(run)['comparisons'])

    def test_partial_overlaps_exclude_the_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp)/'frame.txt'
            lines = []
            for n in range(3):
                lines.append(f'  command {n} shaders 0000000000000011/0000000000000000 counts 0/0 dispatch tick 1 completed_cached 0')
                for address, access in ((0x100-8, 'read'), (0x100-4, 'write'), (0x100+geo.POS, 'read')):
                    lines.append(f'    shader stage 0000000000000011 slot 2 guest {address:#x} bytes 8 host_base 0x8 offset 0 {access}')
            trace.write_text('\n'.join(lines))
            result = geo.intervening_bindings(trace, (0x100, 0x1000000, 0x2000000), 0, 2)
            self.assertEqual((result['reads'], result['writes']), (0, 1))
            self.assertEqual(result['examples'][0]['overlap_bytes'], 4)

    def test_slow_intervals(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run/'frames.csv').write_text('t_s,frame_ms,wall_s,compiles,submissions\n0,100,1,1,1\n1,500,2,0,9\n')
            (run/'console.log').write_text(''.join(f'SOTC_LONG_METAL wall_us={us} sample=1 admission=1.0 queue=3.0 gpu={gpu}.0 callback=0.1 commands=12\n'
                                                   for us, gpu in [(1500000, 65), (1900000, 21), (2000001, 93)]))
            slow = geo.analyze(run)['slow_frames']
            self.assertEqual(slow['count'], 1)
            self.assertEqual(slow['longest'][0]['max_ms']['gpu'], 21)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires native clang++')
    def test_deferred_tags_and_wrong_stages(self):
        code = r"""
#include "gpu_geometry_mark.h"
#include <cassert>
#include <thread>
using namespace SotcGeometry;
int main() {
    Tag copy;
    {
        Recording mark(11,true);
        Note(CS,1,1,1,Indices,0,false);
        Note(CS,9,9,2,Attributes,0,true);
        Note(CS,12,12,3,Positions,4,true);
        assert(pending.Matches(CS,0));
        copy=pending;
        Note(CS,12,12,4,Positions,4,true);
        assert(!pending.Matches(CS,0));
    }
    assert(!pending.stamp);
    std::thread worker([copy]{
        assert(!current);
        {Playback play(copy);assert(current->stamp==11 && current->pos.adjust==4);}
        assert(!current);
    });
    worker.join();
    Recording draw(12,false);
    Note(VS,2,2,3,Positions,0,false);
    Note(VS,3,3,2,Attributes,0,false);
    Index(1,Indices,2);
    assert(!pending.Matches(VS,PS));
    Index(1,Indices,4);
    assert(pending.Matches(VS,PS) && !pending.Matches(VS,0));
    Slow(1,1.01,1.02,1.03,0,3);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'tags'
            subprocess.run(['clang++', '-std=c++20', '-I', str(ROOT/'runtime/src'), '-x', 'c++', '-', '-o', str(exe)],
                           input=code, text=True, check=True)
            result = subprocess.run([exe], capture_output=True, text=True, check=True)
            self.assertRegex(result.stderr, geo.SLOW)
