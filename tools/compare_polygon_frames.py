"""Compare the draw inputs observed in F8 and F9 captures within one session."""
from collections import defaultdict
import json
import re


MARK = re.compile(r'frame_(\d+)_(normal|artifact)\.txt')
COMMAND = re.compile(r'  command (\d+) shaders ([0-9a-f]{16})/([0-9a-f]{16}) counts (\d+/\d+) '
                     r'(draw|draw_indirect|dispatch|dispatch_indirect) tick \d+ completed_cached \d+')
BINDING = re.compile(r'    (\w+) stage ([0-9a-f]{16}) slot \d+ guest 0x[0-9a-f]+ bytes \d+ '
                     r'host_base 0x[0-9a-f]+ offset \d+ (?:read|write)')


def read_draws(path, passes, *, mark_pattern=MARK):
    stamp, label = mark_pattern.fullmatch(path.name).groups()
    draws = defaultdict(list)
    pass_id = -1
    remaining = command_count = 0
    draw = None
    bindings = []

    def store_draw():
        if draw is not None:
            number, vs, ps, counts, kind = draw
            draws[(kind, vs, ps, counts, tuple(sorted(bindings)))].append((pass_id, int(number)))

    with path.open() as stream:
        presented = stream.readline().strip()
        mark = stream.readline().strip()
        if not (re.fullmatch(r'presented buffer (?:0x[0-9a-f]+|0)', presented) and
                re.fullmatch(rf'animation mark {label} requested_us {stamp} begin_us \d+ end_us \d+', mark)):
            raise ValueError('capture header differs from its mark')
        for line in stream:
            line = line.rstrip('\n')
            if line.startswith('#'):
                store_draw()
                draw = None
                group = re.match(r'#(\d+) (?:PASS draws|COMPUTE dispatches) (\d+)\b', line)
                if not group or int(group[1]) != pass_id + 1 or remaining:
                    raise ValueError('missing pass or command records')
                pass_id += 1
                remaining = int(group[2])
            elif line.startswith('  command '):
                store_draw()
                bindings = []
                command = COMMAND.fullmatch(line)
                if not command or int(command[1]) != command_count or remaining <= 0:
                    raise ValueError('incomplete command trace')
                remaining -= 1
                command_count += 1
                draw = command.groups() if command[5].startswith('draw') else None
            elif line.startswith('    '):
                bound = BINDING.fullmatch(line)
                if not bound:
                    raise ValueError('incomplete or unrecognized binding trace')
                if draw and (bound[1] in ('index', 'vertex', 'indirect_args', 'indirect_count') or
                             (bound[1] == 'shader' and bound[2] == draw[1])):
                    bindings.append(line.strip())
        store_draw()
    if remaining or pass_id + 1 != passes or not draws:
        raise ValueError('missing passes, draws or detailed commands')
    return draws


def differences(normal, artifact):
    changes = []
    for key in sorted(normal.keys() | artifact.keys()):
        before, after = normal.get(key, ()), artifact.get(key, ())
        if len(before) == len(after):
            continue
        kind, vs, ps, counts, bindings = key
        changes.append(dict(kind=kind, vertex_shader=vs, pixel_shader=ps, counts=counts,
                            bindings=bindings, normal_count=len(before), artifact_count=len(after),
                            normal_pass_command=before[:3], artifact_pass_command=after[:3]))
    return changes


def compare_session(run):
    # A file can survive a crash in Write(). Accept only the renderer's successful close.
    closed = {}
    with (run / 'console.log').open(errors='replace') as stream:
        for line in stream:
            match = re.search(r'Frame capture: (\d+) passes written to (.+)$', line)
            if match:
                closed[match[2]] = int(match[1])

    report = dict(pairs=[], gaps=[],
                  scope='Draw frequency by command type, shaders, recorded counts and geometry bindings. '
                        'Command locations are examples within each frame. Buffer contents and draw order '
                        'are not compared. Binding differences do not establish the cause of a polygon.')
    paths = sorted((p for p in (run / 'captures').glob('frame_*.txt') if MARK.fullmatch(p.name)),
                   key=lambda p: int(MARK.fullmatch(p.name)[1]))
    normal = None
    for path in paths:
        label = MARK.fullmatch(path.name)[2]
        if label == 'normal':
            normal = None
        try:
            if str(path.resolve()) not in closed:
                raise ValueError('renderer did not confirm file completion')
            draws = read_draws(path, closed[str(path.resolve())])
        except (OSError, ValueError) as error:
            report['gaps'].append(f'{path.name}: {error}')
            continue
        if label == 'normal':
            normal = (path.name, draws)
        elif normal:
            changes = differences(normal[1], draws)
            report['pairs'].append(dict(normal=normal[0], artifact=path.name,
                                        normal_draws=sum(map(len, normal[1].values())),
                                        artifact_draws=sum(map(len, draws.values())),
                                        changed_groups=len(changes), differences=changes))
        else:
            report['gaps'].append(f'{path.name}: missing earlier F8 capture')
    if not report['pairs']:
        report['gaps'].append('No complete F8/F9 pair in this session.')
    return report


def save_comparison(run):
    report = compare_session(run)
    output = run / 'polygon-comparison.json'
    output.write_text(json.dumps(report, indent=2) + '\n')
    for pair in report['pairs']:
        print(f"F8/F9: {pair['normal_draws']} y {pair['artifact_draws']} dibujos, "
              f"{pair['changed_groups']} grupos con diferencias.")
    if not report['pairs']:
        print('Sin par F8/F9 completo para comparar.')
    print('Informe de polígonos: ' + str(output))
