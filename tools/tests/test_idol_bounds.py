"""22e source guards, signed-bound replay and diagnostic integrity."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import analyze_idol_bounds as bounds
import analyze_idol_trace as trace


def origin(**changes):
    row = dict.fromkeys(bounds.FIELDS, 0)
    row.update(valid=256, active=256, corrected=1, avoided=8388608,
               first=0x7f800000, unsafe_x=256, converted_x=0x7fffffff)
    row.update(changes)
    return 'SOTC_IDOL_ORIGIN ' + ' '.join(f'{k}={v}' for k,v in row.items())


def sample():
    values = dict.fromkeys(trace.FIELDS, 0)
    values.update(valid=256, entered=256, atomic=256, total_max=0x7fffffff, wall_us=1234,
                  base=7236, limit=8236, request_max=8388608, loop_max=1000, iterations=1000)
    return values


class IdolBounds(unittest.TestCase):
    def test_valid(self):
        result = bounds.review(['SOTC_IDOL_BOUND target=0 applied=1', origin()], [sample()])
        self.assertFalse(result['gaps'])
        self.assertEqual(result['origins'][0]['decoded']['first'], 'inf')
        self.assertEqual(result['totals']['avoided'], 8388608)
        self.assertEqual(result['totals']['unsafe_x'], 256)
        self.assertEqual(result['totals']['over_limit'], 0)
        json.dumps(result, allow_nan=False)

    def test_reject_incomplete(self):
        for bad in (origin(valid=255), origin(target=3), origin(active=1), origin(lane=256),
                    origin(seq=123), origin(converted_x=0), origin(avoided=0), origin(first=2**32),
                    origin(corrected=257), origin(unsafe_y=257), origin()+'oops'):
            result = bounds.review([bad], [sample()])
            self.assertFalse(result['origins'])
            self.assertIn('no_valid_origins', result['gaps'])
        duplicate = bounds.review([origin(),origin()], [sample()])
        self.assertFalse(duplicate['origins'])
        self.assertEqual(duplicate['gaps']['duplicate_origin'], 1)
        self.assertIn('unrecognized_source', bounds.review(['SOTC_IDOL_BOUND target=0 applied=0'], [])['gaps'])

    def test_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'run.json').write_text('{"cache":"cold"}')
            (root/'console.log').write_text('SOTC_IDOL_BOUND target=0 applied=1\n' + origin() +
                    '\nSOTC_IDOL sample ' + ' '.join(f'{k}={v}' for k,v in sample().items())+'\n')
            result = bounds.save_bounds(root)
            self.assertEqual(result['totals']['dispatches_with_correction'], 1)
            self.assertFalse(result['trace_gaps'])
            self.assertFalse(result['gaps'])
            self.assertEqual(json.loads((root/'idol-bounds.json').read_text())['cache'], 'cold')

    @unittest.skipUnless(shutil.which('clang++'), 'requires clang++')
    def test_bounds_and_emitted_math(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def compile_cpp(name, source):
                path = root/name
                subprocess.run(['clang++','-std=c++20','-Wall','-Wextra','-Werror','-O1',
                                '-fsanitize=address,undefined','-I',str(TOOLS.parent/'runtime/src'),
                                '-x','c++','-','-o',str(path)], input=source,text=True,check=True)
                return path
            gen = compile_cpp('generate',r"""
#include "gpu_idol_bounds.h"
#include <cassert>
#include <iostream>
using namespace SotcIdolBounds;
int main() {
    std::string a="uint _411 = uint(min(int(_402), int(_390 + _408))) - _408;";
    std::string b="uint _387 = uint(min(int(_378), int(_366 + _384))) - _384;";
    std::string duplicate=a+a;
    assert(!ReplaceBound(0,duplicate) && !ReplaceBound(1,a));
    assert(Regular("foreign",a).empty() && Instrument(0,a).empty());
    assert(ReplaceBound(0,a) && ReplaceBound(1,b));
    std::cout << "uint first(uint _399,uint _402,uint _405,uint _390){" << a << "return _411;}\n"
              << "uint other(uint _375,uint _378,uint _381,uint _366){" << b << "return _387;}\n";
}
""")
            emitted = subprocess.check_output([gen],text=True)
            test = compile_cpp('test',r"""
#include "gpu_idol_bounds.h"
#include <cassert>
#include <random>
using namespace SotcIdolBounds;
using uint=U32;
using std::min;
""" + emitted + r"""
void check(uint base,uint limit,uint prior,uint request) {
    const std::uint64_t begin=std::uint64_t(base)+prior;
    const auto want=limit>INT32_MAX || begin>=limit ? 0u : uint(min<std::uint64_t>(request,limit-begin));
    assert(Available(base,limit,prior,request)==want);
    assert(first(base,limit,prior,request)==want && other(base,limit,prior,request)==want);
    if(limit<=INT32_MAX && begin+request<=INT32_MAX)
        assert(Previous(base,limit,prior,request)==want);
}
int main() {
    for (uint base:{0u,7236u,0x7fffffffu,0xffffffffu})
        for (uint end:{0u,8236u,0x7fffffffu,0x80000000u})
            for (uint prior:{0u,999u,1000u,2139095039u,0xffffffffu})
                for (uint count:{0u,1u,8388608u,0xffffffffu}) check(base,end,prior,count);
    assert(Previous(7236,8236,2139095039u,8388608)==8388608);
    assert(Available(7236,8236,2139095039u,8388608)==0);
    assert(Available(7236,8236,999,8388608)==1);
    std::mt19937 rng(22);
    for(unsigned i=0;i<100000;++i) {
        check(rng(),rng(),rng(),rng());
        check(rng()%10000,rng()%25000,rng()%15000,rng()%4000);
    }
}
""")
            subprocess.run([test],check=True)
