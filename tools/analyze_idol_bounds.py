"""Validate 22e per-dispatch inputs and distinguish exercised fixes from idle kernels."""
from collections import Counter
import json
import math
import re
import struct

from analyze_idol_trace import TARGETS, parse

FIELDS = ('seq target valid active corrected avoided unexpected unsafe_x unsafe_y lane reset '
          'history_x history_y rate curve level first second converted_x converted_y').split()
ORIGIN = re.compile('SOTC_IDOL_ORIGIN ' + ' '.join(k + r'=(\d{1,20})' for k in FIELDS))
BUILD = re.compile(r'SOTC_IDOL_BOUND target=([0-3]) applied=([01])')
FLOATS = ('history_x', 'history_y', 'rate', 'curve', 'level', 'first', 'second')


def decode(bits):
    value, = struct.unpack('<f', struct.pack('<I', bits))
    return value if math.isfinite(value) else str(value)


def valid(row, sample):
    if (row['target'] != sample['target'] or row['valid'] != 256 or row['lane'] >= 256 or
            row['reset'] > 1 or any(row[k] >= 2**32 for k in FIELDS if k != 'avoided') or
            not sample['atomic'] <= row['active'] <= sample['entered'] or
            max(row['unsafe_x'], row['unsafe_y']) > row['active'] or
            max(row['corrected'], row['unexpected']) > sample['atomic'] or
            not row['corrected'] <= row['avoided'] <= row['corrected'] * (2**31 - 1)):
        return False
    if row['active'] == 0 and any(row[k] for k in ('converted_x', 'converted_y', 'first', 'second')):
        return False
    return (row['converted_x'] + row['converted_y']) % 2**32 == sample['total_max']


def review(lines, samples):
    index = {s['seq']: s for s in samples}
    applied, rejected, rows, gaps = set(), set(), {}, Counter()
    seen = set()
    for line in lines:
        if line.startswith('SOTC_IDOL_BOUND '):
            hit = BUILD.fullmatch(line.strip())
            if not hit:
                gaps['malformed_build'] += 1
            else:
                (applied if hit[2] == '1' else rejected).add(int(hit[1]))
        if not line.startswith('SOTC_IDOL_ORIGIN '):
            continue
        match = ORIGIN.fullmatch(line.strip())
        if not match:
            gaps['malformed_origin'] += 1
            continue
        row = dict(zip(FIELDS, map(int, match.groups())))
        seq = row['seq']
        if seq in seen:
            rows.pop(seq, None)
            gaps['duplicate_origin'] += 1
            continue
        seen.add(seq)
        if seq not in index or not valid(row, index[seq]):
            gaps['unmatched_or_invalid_origin'] += 1
            continue
        if row['active']:
            row['decoded'] = {key: decode(row[key]) for key in FLOATS}
        rows[seq] = row
    if not rows:
        gaps['no_valid_origins'] += 1
    if index.keys() - seen:
        gaps['missing_origins'] = len(index.keys() - seen)
    if rejected:
        gaps['unrecognized_source'] = len(rejected)
    if {s['target'] for s in samples} - applied:
        gaps['missing_build_confirmation'] += 1
    details = [rows[n] for n in sorted(rows)]
    totals = {k: sum(row[k] for row in details)
              for k in ('corrected', 'avoided', 'unexpected', 'unsafe_x', 'unsafe_y')}
    totals['over_limit'] = sum(s['past_limit'] for s in samples)
    totals['loop_mismatch'] = sum(s['mismatch'] for s in samples)
    totals['dispatches_with_correction'] = sum(row['corrected'] > 0 for row in details)
    totals['extreme_totals'] = sum(s['total_max'] == 0x7fffffff for s in samples)
    return dict(schema=1, targets=TARGETS, applied=sorted(applied), rejected=sorted(rejected),
                totals=totals, gaps=dict(gaps), origins=details,
                scope='One representative lane with maximal total per dispatch. Unsafe counts cover all lanes. '
                      'Avoided iterations replay the old signed limit on the same reservations. '
                      'Zero corrections may mean the problematic inputs did not recur.')


def save_bounds(run):
    with (run/'console.log').open(errors='replace') as stream:
        samples, trace_gaps = parse(stream)
        stream.seek(0)
        result = review(stream, samples)
    result['trace_gaps'] = trace_gaps
    result['cache'] = json.loads((run/'run.json').read_text()).get('cache')
    (run/'idol-bounds.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    t = result['totals']
    print(f"Ídolo · {len(result['applied'])}/4 shaders reconocidos · {len(result['origins'])} muestras "
          f"· {t['dispatches_with_correction']} envíos corregidos · {t['avoided']} iteraciones evitadas según el cálculo anterior.")
    if trace_gaps or result['gaps'] or t['unexpected'] or t['over_limit'] or t['loop_mismatch']:
        print('Revisa idol-bounds.json. Hay mediciones incompletas o resultados fuera de lo esperado.')
    elif not t['corrected']:
        print('No se observó el exceso de iteraciones en las muestras de esta partida.')
    return result
