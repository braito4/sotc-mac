"""Summarize existing Metal completion and admission logs without blocking the renderer."""
import argparse
import json
import math
from pathlib import Path
import re
import statistics

from analyze_geometry_marks import SLOW
from analyze_trial_performance import frame_stats, gpu_stats, read_frames


AVERAGES = ('commands_per_buffer', 'gpu_avg_ms', 'precommit_to_gpu_avg_ms',
            'admission_avg_ms', 'callback_lag_avg_ms')


def stall_report(run, rows, samples, clocks_ok):
    """Find sustained slow flip intervals. Never align untimestamped Metal windows to frames."""
    streaks = []
    current = []
    for row in rows:
        if row['ms'] < 1000:
            current = []
            continue
        if current and abs(row['t'] - current[-1]['t'] - row['ms']/1000) > .05:
            current = []
        if not current:
            streaks.append(current)
        current.append(row)
    sustained = [group for group in streaks if len(group) >= 3]
    result = dict(streaks=len(sustained), clock_alignment=clocks_ok,
                  scope='At least three consecutive flip intervals of 1 s or longer. '
                        'Sampled completions within a wall interval do not imply frame ownership.')
    if not sustained:
        return result
    group = max(sustained, key=lambda g: sum(r['ms'] for r in g))
    start = group[0]['t'] - group[0]['ms']/1000
    end = group[-1]['t']
    def describe(data):
        ms = [r['ms'] for r in data]
        return dict(frames=len(ms), fps=len(ms)*1000/sum(ms), median_ms=statistics.median(ms),
                    frames_without_compiles=sum(r['compiles'] == 0 for r in data))
    result.update(start_s=start, end_s=end, longest=describe(group))
    before = [r for r in rows if start-60 <= r['t']-r['ms']/1000 and r['t'] <= start + .0001]
    if before and sum(r['ms'] for r in before) >= 57000:
        result['prior_60s'] = describe(before)
    if clocks_ok:
        left, right = group[0]['wall']-group[0]['ms']/1000, group[-1]['wall']
        result['device'] = gpu_stats(run / 'gpu.csv', left, right)
        hits = [s for s in samples if left < s['wall_us']/1e6 <= right]
        result['sampled_completions'] = len(hits)
        if hits:
            result['peak_samples'] = {k: max(hits, key=lambda s: s[k])
                                      for k in ('gpu_ms', 'admission_ms', 'queue_ms')}
    return result


def summarize(lines):
    # Each timing window resets. Admission snapshots are cumulative across producers.
    weighted = dict.fromkeys(AVERAGES, 0.0)
    seconds = 0.0
    buffers = invalid = rejected = windows = 0
    admission = None
    coverage = None
    stages = {}
    long_stages = {}
    warnings = set()
    requested = None
    segments = set()
    interval = None
    peaks = []
    samples = []
    for line in lines:
        if line.startswith('Referencias '):
            option = re.search(r'\bSOTC_ENCODER_TIMES=([01])\b', line)
            if option:
                requested = option[1] == '1'
        elif line.startswith('GPU: '):
            match = re.search(r'recording threads?, segments of (\d+) KiB', line)
            if match:
                segments.add(int(match[1]))
        elif line.startswith('Metal binary archive: background write interval='):
            match = re.search(r'interval=(\d+) s', line)
            if match:
                interval = int(match[1])
        elif line.startswith('SOTC_LONG_METAL '):
            event = SLOW.fullmatch(line.strip())
            if not event:
                rejected += 1
                continue
            durations = list(map(float, event.groups()[2:6]))
            if not all(map(math.isfinite, durations)):
                rejected += 1
                continue
            samples.append(dict(wall_us=int(event[1]), sample=int(event[2]), commands=int(event[7]),
                                **dict(zip(('admission_ms', 'queue_ms', 'gpu_ms', 'callback_ms'), durations))))
        elif line.startswith('Metal timing: '):
            fields = dict(re.findall(r'(\w+)=([0-9]+(?:\.[0-9]+)?)(?=[ ;])', line))
            try:
                n, bad = int(fields['valid']), int(fields['invalid'])
                length = float(fields['window_s'])
                values = {k: float(fields[k]) for k in AVERAGES}
                if length <= 0 or not all(math.isfinite(x) for x in (length, *values.values())):
                    raise ValueError
            except (KeyError, ValueError):
                rejected += 1
                continue
            windows += 1
            if n:
                gpu_max = float(fields.get('gpu_max_ms', 'nan'))
                queue_max = float(fields.get('precommit_to_gpu_max_ms', 'nan'))
                if math.isfinite(gpu_max) and math.isfinite(queue_max):
                    peaks.append((gpu_max, queue_max))
            invalid += bad
            buffers += n
            seconds += length
            for key, value in values.items():
                weighted[key] += value * n
        elif line.startswith('Metal inflight: reason='):
            match = re.search(r'acquired=(\d+) completed=\d+ abandoned=\d+ waits=(\d+) wait_ms=([0-9]+\.[0-9]+)\s*$', line)
            if not match:
                rejected += 1
                continue
            acquired, waits, wait_ms = int(match[1]), int(match[2]), float(match[3])
            if not acquired or not math.isfinite(wait_ms):
                rejected += 1
                continue
            if admission is None or acquired > admission['acquired']:
                admission = dict(acquired=acquired, waits=waits, cumulative_wait_ms=wait_ms,
                                 wait_percent=100 * waits / acquired,
                                 mean_wait_ms=wait_ms / waits if waits else None)
        elif line.startswith('Metal encoder coverage:'):
            match = re.search(r'resolved=(\d+) skipped=(\d+) allocation_failures=(\d+)', line)
            if match:
                coverage = dict(resolved=int(match[1]), skipped=int(match[2]),
                                allocation_failures=int(match[3]))
            else:
                rejected += 1
        elif line.startswith('Metal encoder timing:'):
            match = re.search(r'peak=(\w+) encoder=\d+ stage=(\d+) ms=(\d+\.\d+) valid_intervals=(\d+)', line)
            if not match or not int(match[4]) or not math.isfinite(float(match[3])):
                rejected += 1
                continue
            key = match[1] + '/' + match[2]
            if float(match[3]) >= 1000:
                long_stages[key] = long_stages.get(key, 0) + 1
            stage = stages.setdefault(key, dict(samples=0, max_ms=0.0))
            stage['samples'] += 1
            stage['max_ms'] = max(stage['max_ms'], float(match[3]))
        elif line.startswith(('Metal encoder timing unavailable', 'Metal encoder timing allocation')):
            warnings.add(line.strip())
    sync = dict(windows_with_peaks=len(peaks), sampled_completions=len(samples),
                encoder_peaks_at_least_1s=long_stages,
                scope='Maxima can come from different buffers. Admission and queue waits may overlap '
                      'GPU execution. Slow samples are sparse and selected by latency.')
    if peaks:
        sync.update(max_gpu_ms=max(g for g, q in peaks), max_queue_ms=max(q for g, q in peaks),
                    gpu_over_1s=sum(g >= 1000 for g, q in peaks),
                    queue_over_1s=sum(q >= 1000 for g, q in peaks),
                    both_over_1s=sum(min(g, q) >= 1000 for g, q in peaks))
    return dict(schema=1, synchronization=sync, slow_samples=samples,
                recorded_segment_kib=sorted(segments), archive_interval_s=interval,
                windows=windows, window_seconds=seconds, valid_buffers=buffers, invalid_buffers=invalid,
                rejected_lines=rejected, last_admission=admission,
                buffers_per_second=buffers/seconds if seconds and buffers else None,
                averages={k: v/buffers for k, v in weighted.items()} if buffers else None,
                encoder_counters_requested=requested, sampled_encoder_peaks=stages,
                last_encoder_coverage=coverage,
                warnings=sorted(warnings),
                scope='Owned completed buffers including startup. Concurrent waits and GPU intervals may '
                      'overlap. Encoder logs favor slow peaks. Missing observations are unknown.')


def save_timing(run):
    with (run / 'console.log').open(errors='replace') as stream:
        result = summarize(stream)
    record = json.loads((run / 'run.json').read_text()) if (run / 'run.json').is_file() else {}
    result['archive_writes'] = record.get('archive_writes')
    result['cache'] = record.get('cache')
    perf = run / 'performance.json'
    measurement = {}
    if perf.is_file():
        measurement = json.loads(perf.read_text())
        result['settings_match'] = measurement.get('settings_match')
        result['manual_window'] = measurement.get('comparable_window')
    # The automatic capture marks the same target draw, not a verified camera position.
    # Skip its immediate readback and report only a full, well-covered window.
    geometry = run / 'geometry-report.json'
    samples = result.pop('slow_samples')
    rows = []
    if (run / 'frames.csv').is_file():
        rows, _ = read_frames(run / 'frames.csv')
        if rows:
            drift = max(abs((r['wall']-rows[0]['wall']) - (r['t']-rows[0]['t'])) for r in rows)
            result['synchronization']['slow_flips'] = stall_report(run, rows, samples, drift < .1)
    if rows and geometry.is_file() and measurement.get('settings_match'):
        marks = [m for m in json.loads(geometry.read_text()).get('marks', []) if m.get('mark') == 'auto']
        if len(marks) == 1 and measurement.get('clock_drift_max_s', 1) < 1:
            start = int(marks[0]['stamp']) / 1e6 + 2
            if rows and rows[0]['wall'] <= start and rows[-1]['wall'] >= start + 60:
                stats = frame_stats(rows, start, start + 60)
                if stats.get('coverage', 0) >= .95:
                    result['after_auto_60s'] = dict(start_wall_s=start, scene_verified=False, frames=stats)
    (run / 'metal-timing.json').write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
    avg = result['averages']
    if avg:
        print(f"Metal · {result['valid_buffers']} buffers · {avg['commands_per_buffer']:.1f} commands/buffer · "
              f"admission {avg['admission_avg_ms']:.3f} ms · precommit queue {avg['precommit_to_gpu_avg_ms']:.3f} ms · "
              f"GPU {avg['gpu_avg_ms']:.3f} ms per buffer")
    if result['last_admission']:
        print(f"Submissions with a wait through last sample · {result['last_admission']['wait_percent']:.1f} %")
    sync = result['synchronization']
    if sync['windows_with_peaks']:
        print(f"CPU and GPU · maximum GPU {sync['max_gpu_ms']:.2f} ms · maximum queue {sync['max_queue_ms']:.2f} ms · "
              f"{sync['both_over_1s']} windows with both maxima at least 1 s")
    for key, count in sync['encoder_peaks_at_least_1s'].items():
        print(f"Stage {key} · {count} recorded peaks of at least 1 s · "
              f"maximum {result['sampled_encoder_peaks'][key]['max_ms']:.2f} ms")
    stall = sync.get('slow_flips', {})
    if stall.get('streaks'):
        print(f"Slow interval from {stall['start_s']:.1f} to {stall['end_s']:.1f} s · "
              f"{stall['longest']['frames']} frames · {stall['longest']['fps']:.2f} FPS")
    if result['encoder_counters_requested'] and not result['sampled_encoder_peaks']:
        print('No valid Metal stage timing samples.')
    if result.get('after_auto_60s'):
        stats = result['after_auto_60s']['frames']
        print(f"60 s after automatic capture · {stats['fps']:.2f} FPS · p95 {stats['frame_ms_p95']:.1f} ms")
    return result


def save_temple(run):
    """Keep unknown dispatch sizes, truncated traces and mixed encoders explicit."""
    peak = re.compile(r'SOTC_COMPUTE_PEAK wall_us=(\d+) ms=(\d+\.\d+) encoder=(\d+) omitted=(\d+) work=(\S+)')
    work = re.compile(r'(\w+)@(indirect|\d+x\d+x\d+)/(\d+x\d+x\d+)\*([1-9]\d*)')
    pressure = re.compile(r'SOTC_TEXTURE_PRESSURE wall_us=(\d+) evicted=(\d+) written=(\d+) used_mib=(\d+) limit_mib=(\d+)')
    screen = re.compile(r'SOTC_SCREEN_REQUEST mark=(normal|artifact) request_us=(\d+) present_us=(\d+)')
    isolated = re.compile(r'SOTC_ISOLATED wall_us=(\d+) ms=(\d+\.\d+) shader=(\w+) grid=(\d+x\d+x\d+) threads=(\d+x\d+x\d+)')
    arms = re.compile(r'SOTC_ISOLATION_ARM entries=(\d+) budget=(\d+)')
    intervals, windows = [], []
    peaks, cache, requests, rejected = [], [], [], 0
    with (run / 'console.log').open(errors='replace') as stream:
        for line in stream:
            if line.startswith('SOTC_ISOLATED '):
                item = isolated.fullmatch(line.strip())
                if item and math.isfinite(float(item[2])) and float(item[2]) >= 25:
                    intervals.append(dict(wall_us=int(item[1]), ms=float(item[2]), shader=item[3],
                                          grid=item[4], threads=item[5]))
                else:
                    rejected += 1
            elif line.startswith('SOTC_ISOLATION_ARM '):
                item = arms.fullmatch(line.strip())
                if item and int(item[1]) and int(item[2]):
                    windows.append(dict(entries=int(item[1]), budget=int(item[2])))
                else:
                    rejected += 1
            elif line.startswith('SOTC_COMPUTE_PEAK '):
                m = peak.fullmatch(line.strip())
                if not m or not math.isfinite(float(m[2])):
                    rejected += 1
                    continue
                groups = [] if m[5] == '-' else [work.fullmatch(item) for item in m[5].split(',')]
                if len(groups) > 256 or not all(groups):
                    rejected += 1
                    continue
                dispatches = [dict(shader=g[1], grid=None if g[2] == 'indirect' else g[2],
                                   threads=g[3], repeats=int(g[4])) for g in groups]
                names = {g[1] for g in groups}
                only = next(iter(names)) if len(names) == 1 and not int(m[4]) else None
                peaks.append(dict(wall_us=int(m[1]), ms=float(m[2]), encoder=int(m[3]),
                                  omitted=int(m[4]), sole_recorded_shader=only, dispatches=dispatches))
            elif line.startswith('SOTC_TEXTURE_PRESSURE '):
                m = pressure.fullmatch(line.strip())
                if m:
                    cache.append(dict(zip(('wall_us', 'evicted', 'written', 'used_mib', 'limit_mib'),
                                          map(int, m.groups()))))
                else:
                    rejected += 1
            elif line.startswith('SOTC_SCREEN_REQUEST '):
                m = screen.fullmatch(line.strip())
                if not m:
                    rejected += 1
                    continue
                requests.append(dict(label=m[1], request_us=int(m[2]), present_us=int(m[3])))
    captures = run / 'captures'
    for req in requests:
        stem = f"mark_{req['request_us']}_{req['label']}_"
        files = list(captures.glob(stem + '*_bgra.raw'))
        req['image'] = None
        if len(files) == 1 and not files[0].is_symlink() and files[0].is_file():
            dims = re.fullmatch(r'(\d+)x(\d+)_bgra.raw', files[0].name[len(stem):])
            if dims and all(0 < int(n) <= 4096 for n in dims.groups()):
                if files[0].stat().st_size == int(dims[1]) * int(dims[2]) * 4:
                    req['image'] = files[0].name
        if cache:
            closest = min(cache, key=lambda event: abs(event['wall_us'] - req['present_us']))
            req['nearest_pressure_report_delta_ms'] = (closest['wall_us'] - req['present_us']) / 1000
    counts = {}
    for item in peaks:
        name = item['sole_recorded_shader']
        if name and item['ms'] >= 1000:
            counts[name] = counts.get(name, 0) + 1
    groups = {}
    for item in intervals:
        groups.setdefault(item['shader'], []).append(item['ms'])
    ranked = sorted((dict(shader=name, intervals=len(times), median_ms=statistics.median(times),
                          max_ms=max(times), at_least_1s=sum(t >= 1000 for t in times))
                     for name, times in groups.items()), key=lambda g: (-g['at_least_1s'], -g['max_ms']))
    report = dict(schema=2, peaks=peaks, single_shader_peaks_at_least_1s=counts,
                  isolation=dict(windows=windows, intervals=intervals, ranked=ranked,
                                 scope='Direct dispatches only, isolated intervals >=25 ms. Splitting changes '
                                       'timing. Intervals can overlap the reported buffer peak. Missing data '
                                       'does not establish that a shader was fast.'), rejected=rejected,
                  texture_pressure=cache, screens=requests,
                  scope='Sampled compute encoder peaks >=250 ms. Durations apply to the entire encoder. '
                        'Screen requests and command captures may cover different frames. Pressure reports '
                        'are cumulative since the previous report and do not identify invalid textures.')
    (run / 'temple-report.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    print(f"Temple · {len(peaks)} compute peaks · {len(cache)} cache pressure reports · "
          f"{sum(bool(r['image']) for r in requests)}/{len(requests)} complete images")
    for row in ranked[:5]:
        print(f"Isolated dispatch · {row['shader']} · {row['at_least_1s']} intervals of at least 1 s · "
              f"maximum {row['max_ms']:.3f} ms")
    if windows and not ranked:
        print('Isolation armed. No individual interval of at least 25 ms was recorded.')
    for shader, n in sorted(counts.items(), key=lambda p: -p[1])[:5]:
        print(f'{shader} · only shader recorded in {n} peaks of at least 1 s')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    run = parser.parse_args().run
    save_temple(run)
    save_timing(run)
