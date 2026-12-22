"""Renderer and report controls using synthetic counters, without a game or GPU."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import analyze_idol_trace as trace


def sample(seq, t, **kwargs):
    row = dict.fromkeys(trace.FIELDS, 0)
    row.update(seq=seq, target=t, wall_us=4000000, valid=256, entered=256, atomic=2,
               request_max=5, loop_max=4, iterations=7, limit=10)
    row.update(kwargs)
    return 'SOTC_IDOL sample ' + ' '.join(f'{k}={v}' for k, v in row.items())


class IdolTrace(unittest.TestCase):
    def test_parse(self):
        rows, gaps = trace.parse([sample(0, 0), sample(0, 0), sample(1, 0, valid=255),
                                  sample(2, 1, iterations=9), sample(3, 5), sample(512, 0),
                                  'SOTC_IDOL skipped seq=4 target=1 reason=layout', 'SOTC_IDOL sample seq=5'])
        self.assertEqual([r['seq'] for r in rows], [0])
        self.assertEqual(gaps, dict(duplicate=1, invalid_or_partial=4, skipped=1, sample=1))
        self.assertIn('no_valid_samples', trace.parse([])[1])
        self.assertEqual(trace.summarize(rows)[0]['iterations_median'], 7)

    def test_completion_alignment(self):
        rows, gaps = trace.parse([sample(i, t) for i, t in enumerate([0, 1, 2, 2, 3])])
        self.assertFalse(gaps)
        frames = [dict(t=3, wall=4, ms=2200)]
        a = trace.align(frames, rows)
        self.assertEqual(a['slow_groups'], 1)
        self.assertEqual(a['complete_groups'][0]['iterations'], 35)
        self.assertEqual(trace.align(frames, rows[:-1])['complete_groups'], [])
        self.assertEqual(trace.align(frames, rows + rows)['complete_groups'], [])
        frames.append(dict(t=4, wall=5.2, ms=200))
        self.assertIsNone(trace.align(frames, rows))

    def test_cache_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root/'ref22d_idolo-1-test'
            seed.mkdir()
            (seed/'console.log').write_text('GPU flip statistics: /test/gpu-game-state-x/frames.csv (live)\n')
            common = dict(host={'sha256': 'h'}, library={'sha256': 'l'}, machine=['M1'], returncode=0)
            (seed/'run.json').write_text(json.dumps(dict(cache='cold', **common)))
            groups = dict(complete_groups=[dict(frame_ms=1200, iterations=35)])
            (seed/'idol-trace.json').write_text(json.dumps(dict(alignment=groups)))
            warm = dict(cache='copied', cache_source='gpu-game-state-x', last_archive_report={'hits': 1}, **common)
            result = trace.comparison(root/'new', warm, groups)
            self.assertTrue(result['available'])
            self.assertEqual(result['cold']['slow'], 1)
            for change in (dict(cache_source='gpu-game-state-other'), dict(last_archive_report={'hits': 0}),
                           dict(library={'sha256': 'wrong'}), dict(returncode=23)):
                self.assertFalse(trace.comparison(root/'new', {**warm, **change}, groups)['available'])

    @unittest.skipUnless(shutil.which('clang++'), 'requires clang++')
    def test_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'idol'
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-I',
                            str(TOOLS.parent/'runtime/src'), '-x', 'c++', '-', '-o', str(out)],
                           text=True, check=True, input=r"""
#include "gpu_idol_trace.h"
#include <cassert>
int main() {
    using namespace SotcIdol;
    assert(Groups(true,19968)==312 && Groups(true,32768)==512);
    assert(!Groups(false,64) && !Groups(true,0) && !Groups(true,32769));
    assert(!Groups(true,63) && !Groups(true,UINT64_MAX));
    assert(Fits(7,1,1,1,256,1,1) && !Fits(8,1,1,1,256,1,1));
    assert(!Fits(7,2,1,1,256,1,1) && !Fits(7,1,1,1,64,1,1));
    assert(Instrument(-1,"").empty() && Instrument(1,std::string(7344,'a')).empty());
    Row r[Lanes]{};
    assert(!Review(r).valid);
    for (unsigned i=0;i<Lanes;++i) {r[i].lane=i; r[i].stamp=0x1d0122u;}
    r[0]={0,1,256,6,0,10,3,3,6,6,1,0x1d0122u};
    r[1]={1,1,256,2,0,10,11,11,UINT32_MAX,0,1,0x1d0122u};
    auto s=Review(r);
    assert(s.valid==Lanes && s.entered==2 && s.atomic==2 && s.iterations==6);
    assert(s.prior_min==3 && s.prior_max==11 && !s.mismatch && !s.past_limit);
    r[0].prior=UINT32_MAX; r[0].iterations=9;
    s=Review(r);
    assert(s.wrap==1 && s.past_limit==1 && s.mismatch==1);
    r[1].lane=4;
    assert(Review(r).valid==Lanes-1);
}
""")
            subprocess.run([str(out)], check=True)
