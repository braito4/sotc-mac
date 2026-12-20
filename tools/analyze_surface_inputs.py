"""Review frozen source/history inputs against the same dispatch's active outputs.

Float3 strides come from a privately reviewed profile; scalar buffers stay raw words.
Numerical overlap is evidence, not proof of a faulty writer or shader instruction.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct


def vectors(data, offset, indices):
    bad = set()
    lo, hi = [None] * 3, [None] * 3
    for index in indices:
        values = struct.unpack_from('<3f', data, offset + index * 12)
        for axis, value in enumerate(values):
            if not math.isfinite(value):
                bad.add(index)
            else:
                lo[axis] = value if lo[axis] is None else min(lo[axis], value)
                hi[axis] = value if hi[axis] is None else max(hi[axis], value)
    return bad, {'nonfinite_vertices': len(bad), 'first_nonfinite_indices': sorted(bad)[:16],
                 'finite_min': lo, 'finite_max': hi}


def input_routes(meta):
    schema = meta.get('schema', 1)
    if schema not in (1, 2):
        raise ValueError('Unsupported input schema')
    routes = {r['slot']: ('snapshot' if schema == 1 else r['dispatch_binding']) for r in meta['inputs']}
    originals = [r for r in meta['inputs'] if routes[r['slot']] == 'original']
    if (any(v not in ('snapshot', 'original') for v in routes.values()) or len(originals) > 1 or
            any(r['stride'] != 0 for r in originals) or (originals and not meta.get('constant_audit_requested'))):
        raise ValueError('Invalid dispatch input route')
    valid = meta['invalid_active_references'] == 0
    if (schema == 2 and meta['dispatch_inputs_validated'] != valid or
            meta['rebound_for_dispatch'] != (valid and not originals)):
        raise ValueError('Input validation status mismatch')
    return routes


def inspect(path, output_slot):
    meta = json.loads(path.read_text())
    routes = input_routes(meta)
    stem = path.name.removesuffix('-inputs.json')
    raw = path.with_name(stem + '-inputs.bin').read_bytes()
    if len(raw) > 32 << 20:
        raise ValueError('Source budget exceeded')
    index_bytes = path.with_name(stem + '-indices.bin').read_bytes()
    if not 0 <= meta['active'] <= (8 << 20) // 4 or len(index_bytes) != meta['active'] * 4:
        raise ValueError('Incomplete active indices')
    indices = {x[0] for x in struct.iter_unpack('<I', index_bytes)}
    push = path.with_name(stem + '-push.bin').read_bytes()
    if len(push) != 256:
        raise ValueError('Incomplete push data')
    output_path = path.with_name(stem + '.json')
    output_bad = None
    completed_output = None
    if output_path.exists():
        out = json.loads(output_path.read_text())
        active = out['active_inputs']
        if not out['completed'] or not out['active_elements_known'] or out['entry'] != meta['entry'] or out['sequence'] != meta['sequence'] or active['guard_sequence'] != meta['guard_sequence'] or active['active'] != meta['active']:
            raise ValueError('Input/output dispatch mismatch')
        output = next((o for o in out['outputs'] if o['slot'] == output_slot), None)
        if output is not None:
            layout = next(o for o in active['outputs'] if o['slot'] == output_slot)
            data = path.with_name(f'{stem}-slot{output_slot}-after.bin').read_bytes()
            adjust = layout['adjust']
            if layout['stride'] != 12 or len(data) != output['bytes'] or not 0 <= adjust <= len(data) or (indices and max(indices) >= (len(data)-adjust)//12):
                raise ValueError('Output extent/format mismatch')
            output_bad, _ = vectors(data, adjust, indices)
            completed_output = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    seen, all_bad, inputs = set(), set(), []
    invalid = 0
    if not 1 <= len(meta['inputs']) <= 5:
        raise ValueError('Input count budget')
    for item in meta['inputs']:
        slot, offset, size, adjust, stride = (item[k] for k in ('slot', 'snapshot_offset', 'bytes', 'adjust', 'stride'))
        if slot in seen or not 0 <= slot < 64 or stride not in (0, 12) or not 0 <= offset <= len(raw) or not 0 <= adjust <= size <= len(raw)-offset or size > (8 << 20 if stride else 65536):
            raise ValueError('Input extent/format mismatch')
        seen.add(slot)
        data = raw[offset:offset+size]
        row = {'slot': slot, 'dispatch_binding': routes[slot], 'bytes': size, 'adjust': adjust, 'stride': stride,
               'sha256': hashlib.sha256(data).hexdigest(), 'binding_audit': item.get('binding_audit'),
               'fallback_observed': item.get('fallback_observed')}
        if stride:
            valid = {i for i in indices if i < (size-adjust)//12}
            invalid += sum(i[0] >= (size-adjust)//12 for i in struct.iter_unpack('<I', index_bytes))
            bad, stats = vectors(data, adjust, valid)
            all_bad.update(bad)
            row.update(stats, out_of_range_unique_indices=len(indices-valid))
            if output_bad is not None:
                row['nonfinite_input_and_output_vertices'] = len(bad & output_bad)
        else:
            # Mixed flags/integers/floats: retain exact words, not guessed float semantics.
            row['first_u32_words'] = [f'{v[0]:08x}' for v in struct.iter_unpack('<I', data[adjust:adjust+min((size-adjust)//4, 64)*4])]
        inputs.append(row)
    if invalid != meta['invalid_active_references']:
        raise ValueError('Input validation status mismatch')
    return {'sequence': meta['sequence'], 'entry': meta['entry'], 'unique_active_indices': len(indices),
            'completed_output_available': output_path.exists(), 'invalid_active_references': invalid,
            'completed_output_content': completed_output,
            'inputs': inputs, 'nonfinite_output_vertices': None if output_bad is None else len(output_bad),
            'nonfinite_output_with_finite_selected_inputs': None if output_bad is None else len(output_bad-all_bad),
            'limits': 'Selected float3 inputs only; finite values may still be wrong. Parameters are raw words. No texture snapshot or downstream draw proof.'}


def inspect_constants(path):
    meta = json.loads(path.read_text())
    stem = path.name.removesuffix('-constants.json')
    inputs = json.loads(path.with_name(stem+'-inputs.json').read_text())
    output = json.loads(path.with_name(stem+'.json').read_text())
    routes = input_routes(inputs)
    if meta.get('schema', 1) not in (1, 2):
        raise ValueError('Unsupported constant schema')
    if (not meta['completed'] or inputs['invalid_active_references'] or
            not output['completed'] or not output['backing_published'] or
            any(r['sequence'] != meta['sequence'] or r['entry'] != meta['entry'] for r in (inputs, output))):
        raise ValueError('Constant audit dispatch/completion mismatch')
    before = path.with_name(stem+'-inputs.bin').read_bytes()
    after = path.with_name(stem+'-constants-after.bin').read_bytes()
    if len(before) > 32 << 20 or len(after) > 5*65536 or not 1 <= len(meta['constants']) <= 5:
        raise ValueError('Constant audit budget')
    rows, seen = [], set()
    for item in meta['constants']:
        slot, size, src, dst = (item[k] for k in ('slot','bytes','before_offset','after_offset'))
        matches = [r for r in inputs['inputs'] if r['slot'] == slot]
        if (slot in seen or len(matches) != 1 or matches[0]['stride'] != 0 or
                matches[0]['snapshot_offset'] != src or matches[0]['bytes'] != size or
                not 0 < size <= 65536 or not 0 <= src <= len(before)-size or not 0 <= dst <= len(after)-size):
            raise ValueError('Constant audit extent/selection mismatch')
        source = 'snapshot' if meta.get('schema', 1) == 1 else item['consumed_source']
        if source != routes[slot]:
            raise ValueError('Constant audit route mismatch')
        seen.add(slot)
        a, b = before[src:src+size], after[dst:dst+size]
        changed = sum(x != y for x,y in zip(a,b))
        if changed != item['changed_bytes']:
            raise ValueError('Constant audit changed-byte count mismatch')
        words = [i for i in range(size//4) if a[i*4:i*4+4] != b[i*4:i*4+4]]
        rows.append(dict(slot=slot,consumed_source=source,bytes=size,changed_bytes=changed,changed_words=len(words),
                         first_changed_words=[dict(word=i,before=f'{struct.unpack_from("<I",a,i*4)[0]:08x}',
                                                  after=f'{struct.unpack_from("<I",b,i*4)[0]:08x}') for i in words[:16]],
                         before_sha256=hashlib.sha256(a).hexdigest(),after_sha256=hashlib.sha256(b).hexdigest()))
    if seen != {r['slot'] for r in inputs['inputs'] if r['stride'] == 0}:
        raise ValueError('Incomplete constant audit')
    if meta['consumed_frozen_snapshot'] != all(r['consumed_source'] == 'snapshot' for r in rows):
        raise ValueError('Constant audit route summary mismatch')
    return dict(sequence=meta['sequence'],entry=meta['entry'],constants=rows,
                limits='Original binding endpoints only; consumed_source records the selected route. Original-route bytes during dispatch are not observed. Equal endpoints do not exclude transient changes; differences do not identify a writer.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output-slot', required=True, type=int)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = {'schema': 1, 'captures': [], 'constant_audits': [], 'errors': []}
    prior_outputs = []
    paths = sorted(args.directory.glob('writeback-*-inputs.json'),
                   key=lambda p: int(p.name.split('-')[1]))
    for path in paths:
        try:
            capture = inspect(path, args.output_slot)
            if (json.loads(path.read_text()).get('constant_audit_requested') and
                    not path.with_name(path.name.replace('-inputs.json','-constants.json')).is_file()):
                raise ValueError('Missing requested post-dispatch constant audit')
            for source in capture['inputs']:
                source['prior_captured_output_content_matches'] = [
                    old['sequence'] for old in prior_outputs
                    if old['entry'] == capture['entry'] and old['sequence'] < capture['sequence']
                    and old['bytes'] == source['bytes'] and old['sha256'] == source['sha256']]
            if capture['completed_output_content']:
                prior_outputs.append(dict(sequence=capture['sequence'], entry=capture['entry'],
                                          **capture['completed_output_content']))
            result['captures'].append(capture)
        except (OSError, KeyError, ValueError, TypeError, StopIteration, struct.error) as error:
            result['errors'].append({'file': path.name, 'error': str(error)})
    for path in sorted(args.directory.glob('writeback-*-constants.json')):
        try:
            result['constant_audits'].append(inspect_constants(path))
        except (OSError, KeyError, ValueError, TypeError, struct.error) as error:
            result['errors'].append({'file': path.name, 'error': str(error)})
    result['content_match_limits'] = ('Exact whole-buffer content matches with earlier captured outputs of the same entry; '
                                     'not proof of allocation identity or exclusive writer. No match is not a failure: '
                                     'intermediate outputs are usually not captured.')
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
    print(f"Surface inputs: {len(result['captures'])} captures, {len(result['errors'])} errors; selected inputs only")
    if result['constant_audits']:
        changed = sum(r['changed_bytes'] > 0 for c in result['constant_audits'] for r in c['constants'])
        print(f"Constant audit: {len(result['constant_audits'])} captures, {changed} changed original bindings; writer unknown")
    if result['errors'] or any(r['invalid_active_references'] for r in result['captures']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
