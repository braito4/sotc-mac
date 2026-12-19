"""Regression controls for Metal batching, admission and timing summaries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze_metal_timing as timing


def window(n, gpu):
    return (f'Metal timing: window_s=5.000 valid={n} invalid=1 commands_per_buffer=16.5 '
            f'gpu_avg_ms={gpu} gpu_max_ms=11.2 precommit_to_gpu_avg_ms=0.1 '
            'precommit_to_gpu_max_ms=0.5 admission_avg_ms=0.3 callback_lag_avg_ms=0.2; scope=test')


class TimingTest(unittest.TestCase):
    def test_weighted_windows_and_cumulative_gate(self):
        lines = [window(100, 1), window(300, 3), window(0, 0),
                 'Metal inflight: reason=admission limit=2 acquired=20 completed=18 abandoned=0 waits=8 wait_ms=12.000',
                 'Metal inflight: reason=admission limit=2 acquired=40 completed=38 abandoned=0 waits=10 wait_ms=15.000']
        result = timing.summarize(lines)
        self.assertEqual(result['averages']['gpu_avg_ms'], 2.5)
        self.assertEqual(result['invalid_buffers'], 3)
        self.assertEqual(result['last_admission']['wait_percent'], 25)
        self.assertEqual(result['last_admission']['mean_wait_ms'], 1.5)
        self.assertEqual(result['last_admission']['cumulative_wait_ms'], 15)

    def test_missing_and_invalid_intervals_do_not_become_measurements(self):
        result = timing.summarize(['Metal timing: truncated', window(0, 0),
                                   window(1, 'nan'), 'Metal encoder timing unavailable on device'])
        self.assertIsNone(result['averages'])
        self.assertIsNone(result['last_admission'])
        self.assertEqual(result['rejected_lines'], 2)
        self.assertTrue(result['warnings'])

    def test_encoder_peaks_and_runtime_settings(self):
        log = ['GPU: 2 Vulkan recording threads, segments of 128 KiB',
               'Referencias ref18_metal_128_tiempos SOTC_ENCODER_TIMES=1',
               'Metal encoder coverage: resolved=42 skipped=2 allocation_failures=1',
               'Metal binary archive: background write interval=600 s; explicit flush unchanged',
               'Metal encoder timing: buffer=0x1 peak=render encoder=2 stage=1 ms=2.716 valid_intervals=3 observed=2 omitted=0',
               'Metal encoder timing: buffer=0x2 peak=render encoder=0 stage=1 ms=0.300 valid_intervals=2 observed=1 omitted=0']
        info = timing.summarize(log)
        peaks = timing.summarize(log + [log[4].replace('2.716', '3380.99')])
        self.assertEqual(peaks['synchronization']['encoder_peaks_at_least_1s'], {'render/1': 1})
        self.assertEqual(info['recorded_segment_kib'], [128])
        self.assertEqual(info['archive_interval_s'], 600)
        self.assertTrue(info['encoder_counters_requested'])
        self.assertEqual(info['last_encoder_coverage']['skipped'], 2)
        self.assertEqual(info['sampled_encoder_peaks'], {'render/1': dict(samples=2, max_ms=2.716)})

    def test_overlapping_peaks_and_selection_are_not_combined(self):
        slow = window(10, 5).replace('gpu_max_ms=11.2', 'gpu_max_ms=3400.0').replace(
            'precommit_to_gpu_max_ms=0.5', 'precommit_to_gpu_max_ms=3402.0')
        lines = [window(100, 1), slow, window(0, 0), 'SOTC_LONG_METAL truncated',
                 'SOTC_LONG_METAL wall_us=102000000 sample=1 admission=0.0 queue=0.1 gpu=2000.0 callback=0.1 commands=13',
                 'SOTC_LONG_METAL wall_us=103000000 sample=2 admission=2001.0 queue=0.1 gpu=0.1 callback=0.1 commands=15',
                 'SOTC_LONG_METAL wall_us=120000000 sample=3 admission=0.0 queue=0.1 gpu=5000.0 callback=0.1 commands=12']
        info = timing.summarize(lines)
        sync = info['synchronization']
        self.assertEqual(sync['windows_with_peaks'], 2)
        self.assertEqual(sync['both_over_1s'], 1)
        self.assertEqual(info['rejected_lines'], 1)
        rows = [dict(t=i, wall=100+i, ms=2000, compiles=0) for i in (2, 4, 6)]
        with tempfile.TemporaryDirectory() as tmp:
            report = timing.stall_report(Path(tmp), rows, info['slow_samples'], True)
            self.assertEqual(report['longest']['fps'], .5)
            self.assertEqual(report['sampled_completions'], 2)
            self.assertEqual(report['peak_samples']['gpu_ms']['sample'], 1)
            self.assertEqual(report['peak_samples']['admission_ms']['gpu_ms'], .1)
            self.assertNotIn('prior_60s', report)
            self.assertNotIn('peak_samples', timing.stall_report(Path(tmp), rows, info['slow_samples'], False))
            rows[-1]['t'] += 3
            self.assertFalse(timing.stall_report(Path(tmp), rows, [], True)['streaks'])

    def test_automatic_window_omits_capture_and_rejects_short_or_ambiguous_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / 'run.json').write_text('{}')
            (d / 'console.log').write_text(window(5, 1))
            (d / 'performance.json').write_text('{"clock_drift_max_s": 0.01, "settings_match": true}')
            mark = dict(mark='auto', stamp='1000000000')
            (d / 'geometry-report.json').write_text(json.dumps(dict(marks=[mark])))
            (d / 'frames.csv').write_text('t_s,frame_ms,wall_s,compiles,draws\n' +
                                           ''.join(f'{i},1000,{1000+i},{int(i<=2)},1\n' for i in range(63)))
            report = timing.save_timing(d)
            self.assertEqual(report['after_auto_60s']['frames']['compiles'], 0)
            self.assertEqual(report['after_auto_60s']['frames']['frames'], 60)
            for drift, matched in [(1.2, True), (0.01, False)]:
                (d / 'performance.json').write_text(json.dumps(dict(clock_drift_max_s=drift, settings_match=matched)))
                self.assertNotIn('after_auto_60s', timing.save_timing(d))
            (d / 'performance.json').write_text('{"clock_drift_max_s": 0.01, "settings_match": true}')
            for marks in ([mark, mark], [dict(mark='auto', stamp='1001000000')], []):
                (d / 'geometry-report.json').write_text(json.dumps(dict(marks=marks)))
                self.assertNotIn('after_auto_60s', timing.save_timing(d))
