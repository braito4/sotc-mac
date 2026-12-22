"""Synthetic curve layout and dispatch matching controls for the 22f profile."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(TOOLS))
import analyze_idol_curve as curve


def origin(seq=0, target=0):
    return dict(seq=seq, target=target, active=256, unsafe_x=0, unsafe_y=0, corrected=0,
                converted_x=3, converted_y=2)


class Curve(unittest.TestCase):
    def test_reports(self):
        calls = [f'SOTC_CURVE seq={i} target={i} extended=1 ready=1' for i in range(4)]
        tables = ['SOTC_CURVE_TABLE target=0 reads=7 offsets=0,0,0,0,1,0,1 extended=1 words=68']
        tables += [f'SOTC_CURVE_TABLE target={i} reads=6 offsets=0,0,0,1,0,1,0 extended=1 words=66'
                   for i in range(1,4)]
        data = dict(origins=[origin(i,i) for i in range(4)])
        self.assertEqual(curve.review(tables+calls,data,'cold')['gaps'], {})
        self.assertEqual(curve.review(calls,data,'copied')['gaps'], {})
        self.assertEqual(curve.review(calls,data,'cold')['summary'], [])
        for bad in (tables[0].replace('0,1,0,1','0,1,0,2'), tables[0].replace('=68','=67'),
                    tables[0].replace('extended=1','extended=0')):
            result = curve.review([bad]+calls,data,'cold')
            self.assertIn('unconfirmed_table', result['gaps'])
        self.assertEqual(len(curve.review(calls+calls[:1],data,'copied')['summary']),3)
        self.assertEqual(len(curve.review([calls[0].replace('ready=1','ready=0')],data,'copied')['summary']),0)

    @unittest.skipUnless(shutil.which('clang++'), 'requires clang++')
    def test_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'test'
            subprocess.run(['clang++','-std=c++20','-Wall','-Wextra','-Werror','-O1',
                            '-fsanitize=address,undefined','-I',str(TOOLS.parent/'runtime/src'),
                            '-x','c++','-','-o',str(out)],input=r"""
#include "gpu_idol_curve.h"
#include <cassert>
#include <thread>
using namespace SotcCurve;
int main() {
    assert(!current);
    for(int t=0;t<4;t++) {
        Scope s(t);
        std::thread other([]{assert(!current);});
        other.join();
        assert(current==&s.reads);
        {Scope ignored(-1);assert(!current);}
        assert(current==&s.reads);
        if (!t) current->Record(0);
        for(unsigned v:{0,0,0,1,0,1}) current->Record(v);
        assert(current->Valid());
        assert(Extend(*current,Modules[t],Base(t),{}).empty());
        auto bad=*current;
        bad.Record(0);
        assert(!bad.Valid());
        bad=*current;
        bad.offsets[0]=1;
        assert(!bad.Valid());
        bad=*current;
        bad.offsets[bad.count-1]=4;
        assert(!bad.Valid());
        assert(Words(t)==(t?66:68));
        assert(Target(Programs[t])==t);
        std::string source;
        for(auto address:{"_243","_267","_285","_305","_309","_242","_263","_281"})
            source+="uint "+std::string(address)+" = _145 + 48u;\n";
        for(unsigned i=0;i<current->count;i++) source+="float a=as_type<float>(srt_flatbuf.data[0u]);\n";
        auto text=Lower(t,source);
        assert(!text.empty());
        assert(text.find(t?"srt_flatbuf.data[59u +":"srt_flatbuf.data[53u +")!=text.npos);
        assert(text.find(t?"sotcKey0 < 64u":"sotcKey0 < 128u")!=text.npos);
        assert(Lower(t,source+"srt_flatbuf.data[0u]").empty());
        source.erase(source.find(t?"_242":"_243"),4);
        assert(Lower(t,source).empty());
    }
    assert(!current && Target(0)==-1 && Lower(4,"unknown").empty());
}
""",text=True,check=True)
            subprocess.run([out],check=True)
