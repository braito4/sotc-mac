"""Summarize bounded texture-cache samples from the 22i renderer."""
import json
import re


EVENT = re.compile(r'SOTC_OVERLAP (mark|protect|upload|capped) n=(\d{1,20}) ')
REQUEST = re.compile(r'SOTC_GEOMETRY requested=(normal|artifact|auto) wall_us=(\d{1,20})\b')
IMAGE = re.compile(r'uid=(\d{1,20}) image=(0x[\da-f]+)')


def review(lines):
    counts = dict.fromkeys(('mark', 'protect', 'upload', 'capped'), 0)
    pending = {}
    pairs = []
    # These are boundaries in the combined log. stdout and stderr can arrive
    # out of order, so do not treat them as timestamps for individual writes.
    window = 0
    samples = {}
    requests = []
    for line in lines:
        if line.startswith('Frame stats:'):
            window += 1
        if request := REQUEST.search(line):
            requests.append(dict(mark=request[1], wall_us=int(request[2]), window=window))
        event = EVENT.search(line)
        if not event:
            continue
        kind, number = event.groups()
        samples.setdefault(window, dict.fromkeys(counts, 0))[kind] += 1
        counts[kind] = max(counts[kind], int(number))
        image = IMAGE.match(line, event.end())
        if not image:
            continue
        key = image.groups()
        if kind == 'mark':
            pending[key] = int(number)
        elif kind == 'upload' and key in pending:
            pairs.append(dict(uid=int(key[0]), base=key[1], mark=pending.pop(key), upload=int(number)))
    for request in requests:
        request['logged_events'] = samples.get(request['window'], dict.fromkeys(counts, 0))
    return dict(sampled_lower_bounds=counts, sampled_pairs=pairs, capture_requests=requests,
                window_scope='Event lines between the same Frame stats boundaries as each request. '
                             'Log ordering is approximate. No sample does not imply no writes.',
                scope='Sampled UID and base matches only. Binding ranges can exceed actual writes. '
                      'An upload is recorded on the CPU and does not prove completion or pixel correctness.')


def save_overlap(run):
    with (run/'console.log').open(errors='replace') as lines:
        report = review(lines)
    (run/'texture-overlap.json').write_text(json.dumps(report, indent=2)+'\n')
    n = report['sampled_lower_bounds']
    print(f"Texture overlaps · sampled lower bounds · {n['mark']} marks · {n['upload']} uploads · "
          f"{n['protect']} protected · {n['capped']} capped ranges")
    return report
