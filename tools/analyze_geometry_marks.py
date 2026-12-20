"""Correlate marked indirect compute/draw snapshots and sampled Metal delays."""
from bisect import bisect_right
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import re
import struct

from compare_polygon_frames import COMMAND, read_draws

# A triggered frame has no visual classification. Keep it out of F8/F9 comparisons.
MARK = re.compile(r'frame_(\d+)_(normal|artifact|auto)\.txt')

POS, ATTR, INDEX = 5719992, 3813328, 3645976
BASE = POS + ATTR
VERTICES = POS // 12
FILE = re.compile(r'geometry-(\d+)-([PD])-(\d+)-(\d+)-(\d+)-(\d+)\.bin')
SLOW = re.compile(r'SOTC_LONG_METAL wall_us=(\d+) sample=(\d+) admission=(\d+\.\d+) '
                  r'queue=(\d+\.\d+) gpu=(\d+\.\d+) callback=(\d+\.\d+) commands=(\d+)')
BIND = re.compile(r'    (shader|index) stage (\w+) slot (\d+) guest (0x\w+) bytes (\d+) .* (read|write)')
TARGETS = {
    ('dispatch_indirect', 0xd5618fb5, 0): ('P', (12, 9, 1)),
    ('draw_indirect', 0x6fc416cb, 0xdc8ee4e9): ('D', (2, 3, 4))
}


def commands(path):
    """Require the same three logical ranges, roles and command order in the closed trace."""
    result = defaultdict(lambda: defaultdict(list))
    target = None
    with path.open() as stream:
        for line in stream:
            if line.startswith('#'):
                target = None
            cmd = COMMAND.fullmatch(line.rstrip())
            if cmd:
                stage = int(cmd[2], 16)
                target = TARGETS.get((cmd[5], stage, int(cmd[3], 16)))
                number = int(cmd[1])
                addresses = {}
            elif target and (m := BIND.fullmatch(line.rstrip())):
                role, slots = target
                slot = int(m[3])
                if slot not in slots:
                    continue
                i = slots.index(slot)
                fixed = role == 'D' and i == 2
                write = role == 'P' and i < 2
                if (m[1] == ('index' if fixed else 'shader') and int(m[2], 16) == (0 if fixed else stage)
                        and int(m[5]) == (POS, ATTR, INDEX)[i] and m[6] == ('write' if write else 'read')):
                    addresses[i] = int(m[4], 16)
                    if len(addresses) == 3:
                        result[tuple(addresses[j] for j in range(3))][role].append(number)
    return result


def intervening_bindings(path, addresses, first, last):
    # Recorded guest overlaps are declarations. Copies and CPU writes may be absent.
    reads = writes = 0
    examples = []
    number = -1
    with path.open() as stream:
        for line in stream:
            if line.startswith('  command '):
                cmd = COMMAND.fullmatch(line.rstrip())
                if not cmd:
                    raise ValueError('incomplete command trace')
                number = int(cmd[1])
                if number >= last:
                    break
            if number <= first or not (m := BIND.fullmatch(line.rstrip())):
                continue
            start, length = int(m[4], 16), int(m[5])
            if not length:
                continue
            for name, base, size in zip(('positions', 'attributes', 'indices'), addresses, (POS, ATTR, INDEX)):
                overlap = min(start+length, base+size) - max(start, base)
                if overlap <= 0:
                    continue
                reads += m[6] == 'read'
                writes += m[6] == 'write'
                if len(examples) < 32:
                    examples.append(dict(command=number, stage=m[2], slot=int(m[3]), buffer=name,
                                         access=m[6], overlap_bytes=overlap))
    return dict(reads=reads, writes=writes, examples=examples)


def compare(producer, draw):
    active = len(producer) - BASE
    if not (0 < active <= INDEX and active % 4 == 0 and len(draw) == BASE + INDEX + 20):
        raise ValueError('invalid snapshot length')
    count, instances, start, base, first_instance = struct.unpack_from('<IIIiI', draw, BASE + INDEX)
    out = dict(index_count=count, instances=instances, first_index=start, base_vertex=base,
               first_instance=first_instance, producer_words=active // 4)
    if not count or not instances:
        return dict(out, status='empty draw')
    if start + count > INDEX // 4:
        return dict(out, status='draw index range exceeds captured buffer')
    # 1 = referenced by dispatch, 2 = referenced by draw. Repeated indices count once.
    seen = bytearray(VERTICES)
    for (v,) in struct.iter_unpack('<I', memoryview(producer)[BASE:]):
        if v >= VERTICES:
            raise ValueError('invalid guarded index')
        seen[v] = 1
    changed = outside = unmatched = checked = 0
    pos = attr = nonfinite_p = nonfinite_d = 0
    unchanged_bad = newly_bad = 0
    bad_attr_p = bad_attr_d = zero_attr_d = 0
    examples = []
    end = BASE + 4 * (start + count)
    for i, (raw,) in enumerate(struct.iter_unpack('<I', memoryview(draw)[BASE+4*start:end]), start):
        if i < active // 4:
            changed += raw != struct.unpack_from('<I', producer, BASE+4*i)[0]
        v = raw + base
        if not 0 <= v < VERTICES:
            outside += 1
            continue
        if seen[v] & 2:
            continue
        seen[v] |= 2
        p, a = 12*v, POS+8*v
        bad_d = not all(map(math.isfinite, struct.unpack_from('<fff', draw, p)))
        nonfinite_d += bad_d
        if seen[v] != 3:
            unmatched += 1
            continue
        checked += 1
        bad_p = not all(map(math.isfinite, struct.unpack_from('<fff', producer, p)))
        nonfinite_p += bad_p
        dp = producer[p:p+12] != draw[p:p+12]
        unchanged_bad += bad_p and not dp
        newly_bad += bad_d and not bad_p
        da = producer[a:a+8] != draw[a:a+8]
        # The reviewed surface layout uses four half floats. Count by vertex
        # and keep that interpretation separate from the byte comparison.
        bad_attr_p += not all(map(math.isfinite, struct.unpack_from('<4e', producer, a)))
        bad_attr_d += not all(map(math.isfinite, struct.unpack_from('<4e', draw, a)))
        zero_attr_d += draw[a:a+8] == bytes(8)
        pos += dp
        attr += da
        if (dp or da or bad_p or bad_d) and len(examples) < 6:
            examples.append(dict(vertex=v, position_changed=dp, attribute_changed=da,
                                 nonfinite_before=bad_p, nonfinite_after=bad_d))
    return dict(out, status='compared' if checked else 'no shared vertices',
                index_words_compared=max(0, min(start+count, active//4)-start), index_words_changed=changed,
                outside_vertex_array=outside, draw_only_vertices=unmatched, shared_vertices=checked,
                changed_positions=pos, changed_attributes=attr, nonfinite_shared_producer=nonfinite_p,
                nonfinite_draw_vertices=nonfinite_d, nonfinite_shared_unchanged=unchanged_bad,
                nonfinite_shared_new_at_draw=newly_bad, shared_attributes_f16x4=dict(
                    producer_nonfinite=bad_attr_p, draw_nonfinite=bad_attr_d, draw_all_bytes_zero=zero_attr_d),
                examples=examples)


def metal_window(times, events, start, end):
    hits = events[bisect_right(times, start):bisect_right(times, end)]
    result = dict(sampled_completions=len(hits))
    if hits:
        result['max_ms'] = {name: max(e[i] for e in hits) for i, name in
                            enumerate(('admission', 'queue', 'gpu', 'callback'), 1)}
    return result


def slow_frames(path, events):
    events.sort()
    times = [r[0] for r in events]
    rows = []
    with path.open() as stream:
        for row in csv.DictReader(stream):
            try:
                ms, wall, t = (float(row[k]) for k in ('frame_ms', 'wall_s', 't_s'))
                if ms < 250 or not all(map(math.isfinite, (ms, wall, t))):
                    continue
                item = dict(t_s=t, frame_ms=ms, compiles=int(row['compiles']), submissions=int(row['submissions']))
            except (TypeError, KeyError, ValueError):
                continue
            item.update(metal_window(times, events, wall-ms/1000, wall))
            rows.append(item)
    return dict(count=len(rows), longest=sorted(rows, key=lambda x: -x['frame_ms'])[:20])


PUBLISHED = re.compile(
    r'Fragment writeback group: sequence=(\d+) entry=(\w+) outputs=2 slots=10,13 '
    r'counter_slot=64 bytes=(\d+) completed=1 backing_published=1 staging_updated=1 '
    r'counter_binding_unchanged=1\b')


def surface_evidence(settings, published):
    """Keep the requested mode, sampled transfers and per-draw comparisons distinct."""
    records = (settings.get('SOTC_FRAGMENT_WRITEBACK') or '').split(';')
    outputs = [row.split(',') for row in records[3:]]
    entries = {row[0] for row in outputs}
    both = (len(outputs) == 2 and len(entries) == 2 and '' not in entries and
            all(row[1:] == ['10+13', '1048576'] for row in outputs))
    matching = {seq for seq, entry, size in published if entry in entries and size == BASE}
    return dict(mode=settings.get('SOTC_SURFACE_MODE'), both_outputs_configured=both,
                sampled_joint_transfers=len(matching),
                scope='Sampled completed transfers of the target sizes. No frame or allocation identity implied.')


def analyze(run):
    closed, saved, events = {}, {}, []
    settings, published = {}, set()
    report = dict(comparisons=[], marks=[], routes=[], gaps=[], scope='Byte changes can reflect intervening writes. '
                  'Sampled Metal completion times share a wall-clock interval with a frame, without causal attribution.')
    gaps = report['gaps']
    with (run / 'console.log').open(errors='replace') as stream:
        for line in stream:
            if line.startswith('GPU supervisor:') and 'settings=' in line:
                try:
                    value = json.loads(line.split('settings=', 1)[1])
                    if isinstance(value, dict):
                        settings = value
                except ValueError:
                    gaps.append('Incomplete supervisor settings.')
            if m := PUBLISHED.search(line):
                published.add((int(m[1]), m[2], int(m[3])))
            if m := re.search(r'Frame capture: (\d+) passes written to (.+)$', line):
                closed[m[2]] = int(m[1])
            if m := re.search(r'SOTC_GEOMETRY id=(\d+) saved=1 bytes=(\d+)', line):
                saved[m[1]] = int(m[2])
            if m := SLOW.search(line):
                events.append((int(m[1])/1e6, *map(float, m.group(3, 4, 5, 6))))
    surface = report['surface_writeback'] = surface_evidence(settings, published)
    if surface['mode'] == 'both':
        if not surface['both_outputs_configured']:
            gaps.append('Joint mode requested without both reviewed surface records.')
        if not surface['sampled_joint_transfers']:
            gaps.append('No sampled joint transfer at the target sizes.')
    events.sort()
    times = [r[0] for r in events]
    if (run / 'frames.csv').is_file():
        report['slow_frames'] = slow_frames(run / 'frames.csv', events)
    else:
        gaps.append('missing frame timings')
    folder = run / 'captures'
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for path in folder.glob('geometry-*.bin'):
        if (m := FILE.fullmatch(path.name)) and not path.is_symlink() and path.is_file():
            groups[m[1]][tuple(map(int, m.group(3, 4, 5)))][m[2]].append((path, m[6]))
    for trace in sorted(folder.glob('frame_*.txt')):
        if not (mark := MARK.fullmatch(trace.name)) or trace.is_symlink():
            continue
        stamp, label = mark.groups()
        try:
            if str(trace.resolve()) not in closed:
                raise ValueError('unconfirmed frame')
            read_draws(trace, closed[str(trace.resolve())], mark_pattern=MARK)
            with trace.open() as stream:
                next(stream)
                header = next(stream).split()
            begin, end = int(header[-3]), int(header[-1])
            if not int(stamp) <= begin <= end:
                raise ValueError('inconsistent mark timestamps')
            report['marks'].append(dict(mark=label, stamp=stamp, request_to_begin_ms=(begin-int(stamp))/1000,
                                        capture_ms=(end-begin)/1000,
                                        **metal_window(times, events, begin/1e6, end/1e6)))
            targets = commands(trace)
        except (ValueError, OSError) as exc:
            gaps.append(f'{trace.name} {exc}')
            continue
        samples = groups.pop(stamp, {})
        if not targets:
            gaps.append(f'{trace.name} no matching geometry commands')
        for key in sorted(targets.keys() | samples.keys()):
            try:
                pair = samples.get(key, {})
                routes = targets.get(key, {})
                if any(len(routes.get(role, [])) != 1 for role in 'PD'):
                    raise ValueError(f"unpaired commands P={routes.get('P', [])} D={routes.get('D', [])}")
                first, last = routes['P'][0], routes['D'][0]
                if first >= last:
                    raise ValueError('producer recorded after draw')
                report['routes'].append(dict(mark=label, stamp=stamp, addresses=list(map(hex, key)),
                    producer=first, draw=last, intermediate_shader_index_bindings=intervening_bindings(
                        trace, key, first, last)))
                if any(len(pair.get(role, [])) != 1 for role in 'PD'):
                    raise ValueError(f"commands {routes['P'][0]} and {routes['D'][0]} with "
                                     f"{len(pair.get('P', []))} producer and {len(pair.get('D', []))} draw snapshots")
                payload = []
                for role in 'PD':
                    path, seq = pair[role][0]
                    size = path.stat().st_size
                    if size > BASE+INDEX+20 or saved.get(seq) != size:
                        raise ValueError('incomplete snapshot')
                    payload.append(path.read_bytes())
                report['comparisons'].append(dict(mark=label, stamp=stamp, addresses=list(map(hex, key)),
                    producer=routes['P'][0], draw=routes['D'][0], **compare(*payload)))
            except (ValueError, OSError) as exc:
                gaps.append(f'{trace.name} {hex(key[0])} {exc}')
    gaps.extend(f'{stamp} snapshots without a confirmed mark' for stamp in groups)
    if not report['comparisons']:
        gaps.append('No complete geometry comparison.')
    return report


def save_report(run):
    report = analyze(run)
    output = run / 'geometry-report.json'
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    count = sum(r['status'] == 'compared' for r in report['comparisons'])
    print(f"Geometría · {count} comparaciones con vértices comunes · {output}", flush=True)
    surface = report['surface_writeback']
    if surface['mode'] == 'both':
        print(f"Transferencias conjuntas registradas del tamaño esperado · {surface['sampled_joint_transfers']}",
              flush=True)
    labels = {'normal': 'F8', 'artifact': 'F9', 'auto': 'Automática'}
    for pair in report['comparisons']:
        if pair['status'] == 'compared':
            print(f"{labels[pair['mark']]} · {pair['shared_vertices']} vértices comunes · "
                  f"{pair['nonfinite_shared_producer']} posiciones no finitas al calcular · "
                  f"{pair['nonfinite_shared_unchanged']} de ellas idénticas al dibujar · "
                  f"{pair['nonfinite_shared_new_at_draw']} nuevas no finitas al dibujar · "
                  f"{pair['changed_positions']} posiciones distintas · "
                  f"{pair['changed_attributes']} atributos distintos · "
                  f"{pair['shared_attributes_f16x4']['draw_nonfinite']} atributos no finitos al dibujar",
                  flush=True)
    if not count:
        print('No hay pares comparables. Se han registrado los motivos en el informe.', flush=True)


if __name__ == '__main__':
    import sys
    save_report(Path(sys.argv[1]).resolve())
