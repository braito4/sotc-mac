"""Correlate per-invocation diagnostics with completed surface snapshots."""
from collections import Counter
import hashlib
import json
import re
import struct

NAMES = ('compute_0d6ee92cefb0c77f_0d6ee92cefb0c77f', 'compute_1c9a6f2e4fa9bb91_1c9a6f2e4fa9bb91')
MAPS = ('39055e87775e9d590acf7e3c0578001d21a36877b7e6657d22502d6fe2c99467',
        'fa126b556542dbb3e17461d42282824ef62da0143abc5d6668323e5dc69bf500')
ROW = struct.Struct('<12I')
XYZ = struct.Struct('<3I')
MAGIC = 0x53465431
MAX_LANES = 32768


def invalid(bits):
    return bits & 0x7f800000 == 0x7f800000


def load_map(raw, target):
    if hashlib.sha256(raw).hexdigest() != MAPS[target]:
        raise ValueError('unrecognized source map')
    sites = {}
    for line in raw.decode('ascii').splitlines():
        key, name, category = line.split()
        sites[int(key)] = dict(variable=name, operation=category, msl_line=int(key)//4)
    return sites


def compare_rows(rows, target, sites, indices, positions, adjust, sources=None):
    """Match by invocation first. Repeated vertex indices can have distinct results."""
    if len(rows) % ROW.size or not 0 < len(indices) <= len(rows)//ROW.size <= MAX_LANES:
        raise ValueError('incorrect trace extent')
    ranking, invalid_outputs = Counter(), Counter()
    seen, different, bad = {}, set(), set()
    examples = {}
    missed = finite_history_bad = differing_modes = 0
    for lane, row in enumerate(ROW.iter_unpack(rows)):
        if lane >= len(indices):
            if any(row):
                raise ValueError('inactive invocation wrote a trace')
            continue
        site, bits, prev, prev_bits, vertex, x, y, z, magic, thread, mode, shader = row
        if magic != MAGIC or thread != lane or shader != target or indices[lane] != vertex:
            raise ValueError('missing or mismatched invocation, shader or vertex')
        if (site and (site not in sites or not invalid(bits))) or (not site and bits):
            raise ValueError('inconsistent nonfinite record')
        if (prev and (prev not in sites or invalid(prev_bits))) or (not prev and prev_bits):
            raise ValueError('invalid preceding value')
        offset = adjust + vertex*XYZ.size
        if offset < 0 or offset + XYZ.size > len(positions):
            raise ValueError('position outside captured buffer')
        xyz = (x, y, z)
        if seen.setdefault(vertex, xyz) != xyz:
            different.add(vertex)
        if XYZ.unpack_from(positions, offset) != xyz:
            missed += 1
        output_bad = any(map(invalid, xyz))
        if sources is not None:
            differing_modes += int(mode != sources['mode_word'])
            if output_bad and mode == 0 and vertex not in sources['invalid']:
                finite_history_bad += 1
        if output_bad:
            bad.add(vertex)
            if not site:
                raise ValueError('invalid output without any recorded nonfinite operation')
        if site:
            ranking[site] += 1
            invalid_outputs[site] += int(output_bad)
            if site not in examples or (output_bad and not examples[site]['invalid_result']):
                examples[site] = dict(lane=lane, vertex=vertex, bits=f'{bits:08x}', mode_word=mode,
                                      previous=sites.get(prev), previous_bits=f'{prev_bits:08x}' if prev else None,
                                      invalid_result=output_bad)
    return dict(active=len(indices), unique_vertices=len(seen), invalid_vertices=len(bad),
                invalid_results_with_finite_histories=finite_history_bad if sources is not None else None,
                mode_word_mismatch_lanes=differing_modes if sources is not None else None,
                nonfinite_lanes=sum(ranking.values()), invalid_result_lanes=sum(invalid_outputs.values()),
                different_duplicate_vertices=len(different), lanes_differing_from_output=missed,
                first_sites=[dict(site=key, **sites[key], lanes=n, invalid_result_lanes=invalid_outputs[key],
                                  example=examples[key]) for key,n in ranking.most_common()])


def histories(meta, desc, raw, indices):
    """Distinguish a bad result on finite histories from recirculation."""
    active = meta['active_inputs']
    if (meta['sequence'] != desc['sequence'] or meta['entry'] != desc['entry'] or
            active['guard_sequence'] != desc['guard_sequence'] or len(indices) != desc['active'] or
            not desc['rebound_for_dispatch'] or not desc['dispatch_inputs_validated']):
        raise ValueError('unmatched input snapshot')
    inputs = {}
    for slot in (11, 12, 14):
        item, = [v for v in desc['inputs'] if v['slot'] == slot]
        start, size, offset = item['snapshot_offset'], item['bytes'], item['adjust']
        if (item['dispatch_binding'] != 'snapshot' or not 0 <= offset < size or
                start < 0 or start+size > len(raw) or item['stride'] != (0 if slot==14 else 12)):
            raise ValueError('invalid input extent or layout')
        inputs[slot] = memoryview(raw)[start+offset:start+size]
    if len(inputs[14]) < 108 or any((max(indices)+1)*12 > len(inputs[k]) for k in (11,12)):
        raise ValueError('active inputs outside snapshot')
    affected = {i for i in set(indices) if any(invalid(w) for k in (11,12)
                                               for w in XYZ.unpack_from(inputs[k], i*12))}
    return dict(mode_word=struct.unpack_from('<I',inputs[14],104)[0], invalid=affected)


def review(base):
    def read(suffix, limit):
        path = base.with_name(base.name + suffix)
        if not path.is_file() or path.stat().st_size > limit:
            raise ValueError('missing or oversized '+suffix)
        return path.read_bytes()
    meta = json.loads(read('.json', 16384))
    seq = int(base.name.split('-')[1])
    if meta['sequence'] != seq or not meta['completed'] or not meta['backing_published']:
        raise ValueError('incomplete or foreign writeback')
    target = NAMES.index(meta['entry'])
    active = meta['active_inputs']
    layout, = [v for v in active['outputs'] if v['slot']==13]
    transfer, = [v for v in meta['outputs'] if v['slot']==13]
    ids = read('-indices.bin', 4*MAX_LANES)
    data = read('-slot13-after.bin', 8<<20)
    rows = read('-finite.bin', ROW.size*MAX_LANES)
    if (len(ids) != active['active']*4 or len(rows) != active['threads']*ROW.size or
            layout['stride'] != XYZ.size or layout['adjust'] < 0 or not transfer['staging_equal'] or
            len(data) != transfer['bytes']):
        raise ValueError('inconsistent output or invocation metadata')
    sites = load_map(read('-finite.sites', 32768), target)
    indices = [v for v, in struct.iter_unpack('<I', ids)]
    sources = histories(meta, json.loads(read('-inputs.json', 32768)), read('-inputs.bin', 32<<20), indices)
    report = compare_rows(rows, target, sites, indices, data, layout['adjust'], sources)
    report['history_nonfinite_vertices'] = len(sources['invalid'])
    report['snapshot_mode_word'] = sources['mode_word']
    return dict(sequence=seq, ordinal=meta['capture_ordinal'], entry=meta['entry'], **report)


def save_finite(run):
    records, gaps = [], []
    for path in sorted((run/'scatter').glob('writeback-*.json')):
        if not re.fullmatch(r'writeback-\d+\.json', path.name):
            continue
        try:
            if json.loads(path.read_bytes()).get('entry') in NAMES:
                records.append(review(path.with_suffix('')))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            gaps.append(dict(capture=path.name, reason=str(error)))
    records.sort(key=lambda r:r['sequence'])
    if not records:
        gaps.append(dict(reason='No validated per-invocation Metal traces'))
    result = dict(schema=1, captures=records, gaps=gaps,
                  scope='First nonfinite named value in generated MSL source order for each sampled lane. '
                        'A compound expression may have more than one operation. An earlier anomaly can be '
                        'independent of the final result. Duplicate writes and tracing can change timing.')
    (run/'finite-trace.json').write_text(json.dumps(result, indent=2)+'\n')
    print(f'Posiciones · {len(records)} capturas verificadas · {len(gaps)} incidencias.')
    for row in records:
        if row['invalid_result_lanes']:
            site = max(row['first_sites'], key=lambda x:x['invalid_result_lanes'])
            print(f"Secuencia {row['sequence']} · vértices con resultados no finitos {row['invalid_vertices']} · "
                  f"primer punto más frecuente {site['variable']} ({site['operation']}, línea MSL {site['msl_line']}).")
    return result
