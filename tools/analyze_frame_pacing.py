"""Measure changes in adjacent completed flip intervals without extra GPU instrumentation."""
import csv
import json
from pathlib import Path
import math
import statistics


def review(path):
    previous = None
    changes = []
    frames = []
    rejected = gaps = 0
    with path.open(newline='') as stream:
        for row in csv.DictReader(stream):
            try:
                t, ms = float(row['t_s']), float(row['frame_ms'])
            except (TypeError, ValueError, KeyError):
                t = ms = math.nan
            if not (math.isfinite(t) and math.isfinite(ms) and t >= 0 and ms > 0):
                rejected += 1
                previous = None
                continue
            if t - ms / 1000 < 30:
                previous = None
                continue
            if previous:
                elapsed = (t - previous[0]) * 1000
                # Ignore missing rows and clock discontinuities. The log rounds timestamps.
                if elapsed > 0 and abs(elapsed - ms) <= 1:
                    changes.append(abs(ms - previous[1]))
                else:
                    gaps += 1
            previous = t, ms
            frames.append(ms)
    seconds = sum(frames) / 1000
    return dict(schema=1, start_s=30, frames=len(frames), seconds=seconds, pairs=len(changes),
                rejected=rejected, gaps=gaps,
                median_change_ms=statistics.median(changes) if changes else None,
                p95_change_ms=sorted(changes)[math.ceil(.95*len(changes))-1] if changes else None,
                over_250ms_per_minute=60*sum(v > 250 for v in frames)/seconds if seconds else None,
                scope='Absolute change between adjacent flip intervals after startup. '
                      'Route and camera can affect these results.')


def save_pacing(run):
    result = review(run/'frames.csv')
    (run/'frame-pacing.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    if result['pairs']:
        print(f"Frame pacing · p95 |Δ| {result['p95_change_ms']:.1f} ms · "
              f">250 ms/min {result['over_250ms_per_minute']:.2f}")
    return result


if __name__ == '__main__':
    import sys
    save_pacing(Path(sys.argv[1]))
