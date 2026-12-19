"""CPU checks for bounded encoder records, manual screen requests and local reports."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[2]
from analyze_metal_timing import save_temple
from analyze_savedata import record_save_activity


class TempleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Metal frameworks')
    def test_completion_handler_owns_entry_and_limits(self):
        d = self.directory
        header = ROOT / 'runtime/src/gpu_encoder_times.h'
        template = Path(__file__).with_name('counter_budget.mm').read_text()
        template = template.replace('{100}, {200}', '{100}, {3387000100}')
        template = template.replace('            [active addObject:cmd];', '''
            char name[] = "compute_test";
            for (int j=0;j<2;++j)
                Dispatch((id<MTLCommandBuffer>)cmd, name, false, 32,2,1, 64,1,1);
            name[0]='X';
            if (!i) Dispatch((id<MTLCommandBuffer>)cmd, "other", true, 0,0,0, 8,8,1);
            [active addObject:cmd];''')
        template = template.replace('        Device* device = [Device new];', '''
        SotcTemple::Trace trace;
        for (unsigned i=0;i<300;++i) trace.Add(2, "cs", false, i,1,1, 64,1,1);
        assert(trace.records.size()==256 && trace.omitted[2]==44);
        trace.Add(256,"ignored",false,1,1,1, 1,1,1);
        trace.Add(0,"",false,1,1,1, 1,1,1);
        assert(trace.omitted[0]==1);
        SotcIsolation::Window selection;
        auto now = SotcIsolation::Clock::now();
        assert(!selection.Learn(trace,2,2000,now));
        SotcTemple::Trace training;
        training.Add(0,"cs",false,2,1,1, 64,1,1);
        training.Add(0,"other",true,0,0,0, 64,1,1);
        assert(!selection.Learn(training,0,999,now));
        assert(selection.Learn(training,0,1000,now)==1);
        assert(!selection.Select("other",now));
        assert(!selection.Select("cs",now+std::chrono::seconds(15)));
        now += std::chrono::seconds(16);
        assert(selection.Learn(training,0,1001,now)==1);
        for (unsigned i=0;i<selection.Budget;++i) assert(selection.Select("cs",now));
        assert(!selection.Select("cs",now));
        SotcTemple::Screens screens;
        char path[128];
        assert(!screens.Select(path,128,"/dir","auto",2,4,4));
        assert(!screens.Select(path,4,"/dir","artifact",2,4,4));
        assert(screens.Select(path,128,"/dir","artifact",2,4,4));
        assert(!std::strcmp(path,"/dir/mark_2_artifact_4x4_bgra.raw"));
        assert(!screens.Select(path,128,"/dir","artifact",2,4,4));
        for (int n=3;n<=13;++n) assert(screens.Select(path,128,"/dir","normal",n,4,4));
        assert(!screens.Select(path,128,"/dir","normal",14,4,4));
        Device* device = [Device new];''')
        template = template.replace('        Command* reused = command();', '''
        Command* isolated = command();
        auto native = (id<MTLCommandBuffer>)isolated;
        assert(!Separate(native,"unseen"));
        assert(Separate(native,"compute_test"));
        auto* s = sample(isolated);
        assert(s && Next(s,"compute")==0);
        Dispatch(native,"compute_test",false,32,2,1,64,1,1,true);
        isolated.handler(native);
        Command* reused = command();''')
        src = d / 'test.mm'
        src.write_text(template)
        binary = d / 'trial'
        subprocess.run(['clang++', '-std=c++23', '-O1', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-fobjc-arc', '-framework', 'Foundation', '-framework',
                        'Metal', '-I'+str(header.parent), '-I'+str(ROOT/'runtime/src'), src, '-o', binary], check=True)
        result = subprocess.run([binary], check=True, capture_output=True, text=True,
                                env=dict(os.environ, SOTC_ENCODER_TIMES='1', SOTC_ISOLATE_COMPUTE='1'))
        (d / 'console.log').write_text(result.stderr)
        report = save_temple(d)
        self.assertEqual(report['single_shader_peaks_at_least_1s'], {'compute_test': 8})
        isolation = report['isolation']
        self.assertEqual(isolation['windows'], [{'entries': 1, 'budget': 1024}])
        self.assertEqual(isolation['ranked'][0]['at_least_1s'], 1)
        self.assertEqual(isolation['intervals'][0]['grid'], '32x2x1')
        self.assertEqual(report['rejected'], 0)
        first = report['peaks'][0]
        self.assertIsNone(first['sole_recorded_shader'])
        self.assertEqual(first['dispatches'][0]['repeats'], 2)
        self.assertEqual(first['dispatches'][0]['grid'], '32x2x1')
        self.assertIsNone(first['dispatches'][1]['grid'])

    def test_partial_or_uncertain_evidence(self):
        d = self.directory
        (d/'captures').mkdir()
        (d/'console.log').write_text(
            'SOTC_COMPUTE_PEAK wall_us=1 ms=3000.000 encoder=1 omitted=1 work=x@3x1x2/1x1x1*1\n'
            'SOTC_COMPUTE_PEAK truncated\n'
            'SOTC_TEXTURE_PRESSURE wall_us=5000 evicted=111 written=0 used_mib=1000 limit_mib=999\n'
            'SOTC_SCREEN_REQUEST mark=normal request_us=1000 present_us=2000\n'
            'SOTC_SCREEN_REQUEST mark=artifact request_us=6000 present_us=7000\n')
        (d/'captures/mark_1000_normal_2x2_bgra.raw').write_bytes(bytes(16))
        (d/'captures/mark_6000_artifact_2x2_bgra.raw').write_bytes(bytes(15))
        result = save_temple(d)
        self.assertEqual(result['rejected'], 1)
        self.assertFalse(result['single_shader_peaks_at_least_1s'])
        self.assertTrue(result['screens'][0]['image'])
        self.assertIsNone(result['screens'][1]['image'])
        self.assertEqual(result['screens'][1]['nearest_pressure_report_delta_ms'], -2)

    def test_initialization_without_commit_is_not_progress(self):
        (self.directory/'console.log').write_text('Save trial: initialized persistent root /example\n')
        message = StringIO()
        with redirect_stdout(message):
            report = record_save_activity(self.directory)
        self.assertTrue(report['initialized'])
        self.assertIn('No confirmed save writes', message.getvalue())
        self.assertNotIn('Load Game', message.getvalue())
