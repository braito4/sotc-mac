"""Cross-check 22f curve dispatches against the existing completed Metal traces."""
from collections import Counter
import json
import re

from analyze_idol_trace import TARGETS

TABLE = re.compile(r'SOTC_CURVE_TABLE target=([0-3]) reads=(\d{1,2}) offsets=((?:\d{1,10},){6}\d{1,10}) '
                   r'extended=([01]) words=(\d{1,6})')
CALL = re.compile(r'SOTC_CURVE seq=(\d{1,3}) target=([0-3]) extended=([01]) ready=([01])')


def review(lines, bounds, cache):
    tables, calls, seen, gaps = [], {}, set(), Counter()
    for line in lines:
        if not line.startswith('SOTC_CURVE'):
            continue
        table = TABLE.fullmatch(line.strip())
        call = CALL.fullmatch(line.strip())
        if table:
            target = int(table[1])
            count = int(table[2])
            offsets = list(map(int, table[3].split(',')))
            extended = table[4] == '1'
            words = int(table[5])
            valid = (extended and count == (6 if target else 7) and words == (66 if target else 68)
                     and offsets[count-1] in (1, 2, 3) and offsets[count-3] == offsets[count-1]
                     and all(v == 0 for i, v in enumerate(offsets) if i not in (count-3, count-1)))
            if not valid:
                gaps['unconfirmed_table'] += 1
            tables.append(dict(target=target, count=count, offsets=offsets, words=words, verified=valid))
        elif call:
            seq, target, extended, ready = map(int, call.groups())
            if seq in seen or seq >= 512:
                gaps['duplicate_or_invalid_dispatch'] += 1
                calls.pop(seq, None)
                continue
            seen.add(seq)
            if not (extended and ready):
                gaps['missing_table_or_pipeline'] += 1
            else:
                calls[seq] = target
        else:
            gaps['malformed_or_skipped'] += 1
    confirmed = {t['target'] for t in tables if t['verified']}
    by_target = [[] for _ in TARGETS]
    for row in bounds['origins']:
        t = row['target']
        if calls.pop(row['seq'], None) != t:
            gaps['unmatched_origin'] += 1
        elif cache == 'cold' and t not in confirmed:
            gaps['cold_without_table'] += 1
        else:
            by_target[t].append(row)
    if calls:
        gaps['missing_completion'] += len(calls)
    summary = []
    for shader, rows in zip(TARGETS, by_target):
        if not rows:
            gaps['unobserved_target'] += 1
            continue
        summary.append(dict(shader=shader, dispatches=len(rows),
                            active_lanes=sum(r['active'] for r in rows),
                            unsafe_x=sum(r['unsafe_x'] for r in rows),
                            unsafe_y=sum(r['unsafe_y'] for r in rows),
                            corrected_dispatches=sum(r['corrected'] > 0 for r in rows),
                            extreme_totals=sum((r['converted_x']+r['converted_y']) % 2**32 == 0x7fffffff
                                               for r in rows)))
    return dict(schema=1, cache=cache, tables=tables, summary=summary, gaps=dict(gaps),
                scope='Counts match compiled and bound variants to completed samples. '
                      'The per-key fallback and visual correctness are not measured. '
                      'A cached pipeline may not emit a new table record.')


def save_curve(run):
    bounds = json.loads((run/'idol-bounds.json').read_text())
    with (run/'console.log').open(errors='replace') as stream:
        result = review(stream, bounds, bounds['cache'])
    (run/'idol-curve.json').write_text(json.dumps(result, indent=2)+'\n')
    rows = result['summary']
    print(f"Curva · {len(rows)}/4 shaders · {sum(r['dispatches'] for r in rows)} muestras verificadas · "
          f"{sum(r['extreme_totals'] for r in rows)} contadores extremos · {sum(result['gaps'].values())} avisos.")
