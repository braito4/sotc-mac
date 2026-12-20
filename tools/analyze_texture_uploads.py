"""Summarize texture registrations and refresh costs from existing frame counters."""
import csv
import json
from pathlib import Path

from analyze_trial_performance import number, percentile


FIELDS = ('t_s', 'frame_ms', 'images', 'image_mb', 'create_ms', 'refresh_ms', 'compiles')


def frame_summary(path):
    rows = []
    rejected = 0
    with path.open(newline='') as stream:
        for record in csv.DictReader(stream):
            row = {k: number(record.get(k)) for k in FIELDS}
            if (any(v is None or v < 0 for v in row.values()) or
                    not row['images'].is_integer() or not row['compiles'].is_integer() or
                    (rows and row['t_s'] <= rows[-1]['t_s'])):
                rejected += 1
                continue
            if row['t_s'] == row['frame_ms'] == 0:
                continue  # Initial clock sample.
            if not row['frame_ms']:
                rejected += 1
                continue
            rows.append(row)
    startup = [r for r in rows if r['t_s'] <= 60 and r['image_mb'] > 0]
    steady = [r for r in rows if r['t_s'] - r['frame_ms']/1000 >= 30 and r['t_s'] <= 90]
    seconds = sum(r['frame_ms'] for r in steady)/1000
    summary = None
    if 57 <= seconds <= 60.1:
        summary = dict(frames=len(steady), seconds=seconds, fps=len(steady)/seconds,
                       refresh_ms_per_frame=sum(r['refresh_ms'] for r in steady)/len(steady),
                       refresh_p95_ms=percentile([r['refresh_ms'] for r in steady], .95),
                       create_ms_per_frame=sum(r['create_ms'] for r in steady)/len(steady),
                       over_250ms=sum(r['frame_ms'] > 250 for r in steady))
    return dict(rejected_rows=rejected, fixed_30_90s=summary,
                startup_peak=max(startup, key=lambda r: r['image_mb'], default=None))


def save_texture_report(run, returncode):
    report = frame_summary(run / 'frames.csv')
    report.update(schema=1, completed=returncode == 0, returncode=returncode,
                  scope='Largest image MB sample in the first 60 s. Image registrations include '
                        'candidate bytes before filtering. The scene may differ between runs.')
    if returncode:
        report['fixed_30_90s'] = None
    (run / 'texture-report.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    return report


if __name__ == '__main__':
    import sys
    save_texture_report(Path(sys.argv[1]), int(sys.argv[2]))
