"""Profile 22j. Separate completed render waits, queued releases and pipeline warmup."""
import json
import re


def review(lines):
    last_flip = last_queue = warm = None
    slow = []
    method = None
    for line in lines:
        if seed := re.search(r'Shader seed: keys=\d+ shaders=\d+ method=([\w-]+)', line):
            method = seed[1]
        if match := re.search(r'SOTC_ORDER flip n=(\d+) total_us=(\d+) us=(\d+)', line):
            n, total, latest = map(int, match.groups())
            if n and total >= latest and (not last_flip or last_flip['n'] < n):
                last_flip = dict(n=n, total_us=total, mean_ms=total / n / 1000)
        elif match := re.search(r'SOTC_ORDER queued n=(\d+) irq=(\d+) submitted=(\d+)', line):
            n, irq, submitted = map(int, match.groups())
            if 0 <= submitted <= irq <= n and (not last_queue or last_queue['n'] < n):
                last_queue = dict(n=n, irq=irq, submitted=submitted)
        elif match := re.search(r'SOTC_ORDER warm status=(cold|ready|disabled|incompatible|damaged) '
                                r'total=(\d+) loaded=(\d+) us=(\d+)', line):
            total, loaded, us = map(int, match.groups()[1:])
            if loaded <= total:
                warm = dict(status=match[1], total=total, loaded=loaded, ms=us / 1000)
        elif match := re.search(r'(?:SOTC_ORDER (?:render|library)|SOTC_SLOW_COMPUTE_PIPELINE) '
                                r'[^\n]{1,420}? us=(\d+) (?:archive=[01] )?success=[01]', line):
            slow.append(dict(us=int(match[1]), event=match[0]))
    return dict(seed_method=method, warmup=warm, render_waits=last_flip,
                queued_releases=last_queue, slow_count=len(slow),
                slowest=sorted(slow, key=lambda x: -x['us'])[:12],
                scope='Last cumulative samples. Waits precede display submission. Queued IRQs '
                      'do not prove delivery. Pipeline loads do not imply binary archive hits.')


def save_ordered(run):
    from itertools import chain
    seed = run/'cache-start.log'
    prefix = seed.read_text(errors='replace').splitlines() if seed.is_file() else []
    with (run/'console.log').open(errors='replace') as stream:
        result = review(chain(prefix, stream))
    (run/'ordered.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    if warm := result['warmup']:
        print(f"Warmup · {warm['status']} · {warm['loaded']}/{warm['total']} pipelines · "
              f"{warm['ms']:.1f} ms")
    else:
        print('No warmup sample recorded.')
    if waits := result['render_waits']:
        print(f"Render wait · {waits['mean_ms']:.2f} ms on average across {waits['n']} frames")
    if queued := result['queued_releases']:
        print(f"Compute · {queued['n']} queued releases · {queued['irq']} with interrupts")
    return result
