"""Compare measured flip cadence and whole-device GPU samples in explicit windows.

No game data is required by this reader. Missing telemetry remains unavailable;
GPU percentage is not inferred from Metal command-buffer durations.
"""
import csv
import math
from pathlib import Path
import statistics


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)] if values else None


def read_frames(path):
    valid, rejected = [], 0
    with Path(path).open(newline='') as file:
        for row in csv.DictReader(file):
            t, ms, wall = (number(row.get(k)) for k in ('t_s', 'frame_ms', 'wall_s'))
            if (None in (t, ms, wall) or t < 0 or ms <= 0 or wall <= 0 or
                    any(v is None for v in row.values())):
                rejected += 1
                continue
            if valid and (t <= valid[-1]['t'] or wall <= valid[-1]['wall']):
                rejected += 1
                continue
            valid.append(dict(t=t, ms=ms, wall=wall,
                              compiles=number(row.get('compiles')),
                              draws=number(row.get('draws'))))
    return valid, rejected


def frame_stats(rows, start, end):
    selected = [r for r in rows if r['wall'] - r['ms'] / 1000 >= start and r['wall'] <= end]
    ms = [r['ms'] for r in selected]
    if not ms:
        return {'available': False, 'frames': 0}
    slowest = sorted(ms, reverse=True)[:max(1, math.ceil(len(ms) * .01))]
    covered = sum(ms) / 1000
    return dict(available=True, frames=len(ms), measured_seconds=covered,
                coverage=min(1, covered / (end - start)),
                fps=len(ms) / covered, frame_ms_p50=percentile(ms, .50),
                frame_ms_p95=percentile(ms, .95), frame_ms_p99=percentile(ms, .99),
                frame_ms_max=max(ms), low_1pct_fps=1000 / statistics.mean(slowest),
                low_1pct_frames=len(slowest),
                over_250ms=sum(v > 250 for v in ms), over_500ms=sum(v > 500 for v in ms),
                over_1000ms=sum(v > 1000 for v in ms),
                compiles=sum(r['compiles'] or 0 for r in selected),
                draws_per_frame=statistics.mean(r['draws'] or 0 for r in selected))


def gpu_stats(path, start, end):
    if path is None or not Path(path).is_file():
        return {'available': False, 'reason': 'missing GPU samples'}
    adapters = {}
    with Path(path).open(newline='') as file:
        for row in csv.DictReader(file):
            wall, value = number(row.get('wall_s')), number(row.get('device_percent'))
            if wall is not None:
                adapters.setdefault(row.get('adapter', ''), []).append(
                    (wall, value if row.get('status') == 'ok' and value is not None and 0 <= value <= 100 else None))
    result = {}
    for adapter, rows in adapters.items():
        area = covered = 0
        for (a, av), (b, bv) in zip(rows, rows[1:]):
            if av is None or bv is None or not 0 < b - a <= 12:
                continue
            lo, hi = max(a, start), min(b, end)
            if hi <= lo:
                continue
            left = av + (bv - av) * (lo - a) / (b - a)
            right = av + (bv - av) * (hi - a) / (b - a)
            area += (left + right) * .5 * (hi - lo)
            covered += hi - lo
        values = [v for t, v in rows if start <= t <= end and v is not None]
        result[adapter] = dict(samples=len(values), covered_seconds=covered,
                               coverage=min(1, covered / (end - start)),
                               mean_percent=area / covered if covered else None,
                               p95_percent=percentile(values, .95), max_percent=max(values) if values else None)
    return dict(available=any(v['covered_seconds'] > 0 for v in result.values()),
                scope='whole_device_including_other_apps', adapters=result)


def analyze(frames, gpu, marker=None):
    rows, rejected = read_frames(frames)
    if not rows:
        return dict(schema=1, available=False, rejected_rows=rejected, reason='no complete timestamped frames')
    first = rows[0]['wall'] - rows[0]['t']
    end = rows[-1]['wall']
    drift = max(abs((r['wall'] - first) - r['t']) for r in rows)
    bounds = [('startup_30s', first, min(first + 30, end)),
              ('after_startup', first + 30, end),
              ('fixed_30_90s', first + 30, first + 90)]
    if marker is not None:
        bounds.append(('manual_60s', marker, marker + 60))
    windows = {}
    for name, start, stop in bounds:
        if stop <= start:
            continue
        frames_result = frame_stats(rows, start, stop)
        gpu_result = gpu_stats(gpu, start, stop) if drift < 1 else {'available': False, 'reason': 'wall clock discontinuity'}
        windows[name] = dict(start_wall_s=start, end_wall_s=stop, complete=end >= stop,
                             frames=frames_result, gpu=gpu_result)
    manual = windows.get('manual_60s', {})
    qualified = bool(manual.get('complete') and marker >= first + 30 and drift < 1 and
                     manual['frames'].get('coverage', 0) >= .95)
    return dict(schema=1, available=True, frame_scope='completed flip intervals, not GPU execution time',
                rejected_rows=rejected, clock_drift_max_s=drift, windows=windows,
                comparable_window='manual_60s' if qualified else None,
                limits=['Same scene/camera/route and graphics settings must be controlled by the owner.',
                        'Cold shader caches can cause compilation during measured play.',
                        'GPU samples include other applications; missing samples are not zero load.',
                        'A short run and a 1% low from few frames do not establish sustained stability.'])
