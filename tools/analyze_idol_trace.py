"""Summarize bounded Metal counter snapshots and match completion times to flips."""
from bisect import bisect_left
from collections import Counter, defaultdict
import json
import re
from statistics import median

from analyze_trial_performance import read_frames

TARGETS = ('6f3a6841ab17f74c', 'a892ac833446dc67', '81e7bdbb05b64e1a', '101121e6c397cce4')
FIELDS = ('seq target wall_us valid entered atomic total_max request_max base limit prior_min '
          'prior_max bound_max loop_max iterations mismatch wrap past_limit mixed').split()
SAMPLE = re.compile('SOTC_IDOL sample ' + ' '.join(k + r'=(\d{1,20})' for k in FIELDS))
EXPECTED = Counter([0, 1, 2, 2, 3])


def parse(lines):
    samples, gaps, seen = [], Counter(), set()
    for line in lines:
        if not line.startswith('SOTC_IDOL '):
            continue
        match = SAMPLE.fullmatch(line.strip())
        if not match:
            gaps[line.split()[1] if len(line.split()) >= 2 else 'malformed'] += 1
            continue
        row = dict(zip(FIELDS, map(int, match.groups())))
        n = row['seq']
        if (n >= 512 or row['target'] >= 4 or not 0 < row['wall_us'] < 2**63 or
                row['valid'] != 256 or not row['atomic'] <= row['entered'] <= 256 or
                row['prior_min'] > row['prior_max'] or
                any(row[k] > row['atomic'] for k in ('mismatch', 'wrap', 'past_limit', 'mixed')) or
                any(row[k] >= 2**32 for k in FIELDS if k not in ('iterations', 'wall_us')) or
                not row['loop_max'] <= row['iterations'] <= row['loop_max'] * row['atomic']):
            gaps['invalid_or_partial'] += 1
        elif n in seen:
            gaps['duplicate'] += 1
        else:
            samples.append(row)
            seen.add(n)
    if not samples:
        gaps['no_valid_samples'] += 1
    return sorted(samples, key=lambda x: x['seq']), dict(gaps)


def summarize(rows):
    return [dict(shader=shader, samples=len(group),
                 iterations_median=median(r['iterations'] for r in group),
                 lane_max=max(r['loop_max'] for r in group),
                 counter_min=min((r['prior_min'] for r in group if r['atomic']), default=None),
                 counter_max=max((r['prior_max'] for r in group if r['atomic']), default=None),
                 **{k: sum(r[k] for r in group) for k in ('mismatch', 'wrap', 'past_limit', 'mixed')})
            for t, shader in enumerate(TARGETS) if (group := [r for r in rows if r['target'] == t])]


def align(frames, samples):
    if not frames or max(abs((r['wall']-frames[0]['wall']) - (r['t']-frames[0]['t']))
                         for r in frames) >= .1:
        return None
    ends = [r['wall'] for r in frames]
    groups = defaultdict(list)
    for row in samples:
        stamp = row['wall_us'] / 1e6
        i = bisect_left(ends, stamp)
        if i < len(ends) and stamp > ends[i] - frames[i]['ms']/1000:
            groups[i].append(row)
    batches = [dict(t_s=frames[i]['t'], frame_ms=frames[i]['ms'],
                    iterations=sum(r['iterations'] for r in batch),
                    sequences=[r['seq'] for r in batch])
               for i, batch in sorted(groups.items()) if Counter(r['target'] for r in batch) == EXPECTED]
    return dict(matched_samples=sum(map(len, groups.values())), complete_groups=batches,
                slow_groups=sum(b['frame_ms'] >= 1000 for b in batches))



def comparison(run, meta, alignment):
    """Compare only with the exact cold run that seeded this run, if present."""
    if meta.get('cache') != 'copied':
        return dict(available=False, reason='no copied cache')
    source = meta.get('cache_source')
    if not source or not (meta.get('last_archive_report') or {}).get('hits'):
        return dict(available=False, reason='archive hits unconfirmed')
    if meta.get('returncode') != 0 or not alignment or not alignment['complete_groups']:
        return dict(available=False, reason='no completed warm groups')
    prefix = next((v for v in ('ref22h_fluidez', 'ref22g_espera', 'ref22f_curva', 'ref22e_limites') if run.name.startswith(v+'-')), 'ref22d_idolo')
    for sibling in run.parent.glob(prefix + '-1-*'):
        if sibling == run or sibling.is_symlink():
            continue
        try:
            old = json.loads((sibling/'run.json').read_text())
            if (old.get('returncode') != 0 or old.get('cache') != 'cold' or
                    any(not meta.get(k) or old.get(k) != meta[k] for k in ('host', 'library', 'machine'))):
                continue
            with (sibling/'console.log').open(errors='replace') as stream:
                states = [match[1] for line in stream if
                          (match := re.match(r'^GPU flip statistics: .*/(gpu-game-state-\w+)/frames\.csv\b', line))]
            if states != [source]:
                continue
            cold = json.loads((sibling/'idol-trace.json').read_text())
            prior = (cold.get('alignment') or {}).get('complete_groups')
            if not prior:
                continue
            def metrics(groups):
                return dict(groups=len(groups), slow=sum(b['frame_ms'] >= 1000 for b in groups),
                            median_ms=median(b['frame_ms'] for b in groups),
                            median_iterations=median(b['iterations'] for b in groups))
            return dict(available=True, seed_run=sibling.name, cold=metrics(prior),
                        warm=metrics(alignment['complete_groups']),
                        scope='Same cache lineage and binaries. Camera and scene equivalence unverified.')
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return dict(available=False, reason='no matched cold groups in seed run')


def save_idol(run):
    meta = json.loads((run/'run.json').read_text())
    with (run/'console.log').open(errors='replace') as stream:
        samples, gaps = parse(stream)
    frames = read_frames(run/'frames.csv')[0] if (run/'frames.csv').is_file() else []
    result = dict(schema=1, cache=meta.get('cache'), source=meta.get('cache_source'),
                  archive=meta.get('last_archive_report'), targets=TARGETS, samples=samples,
                  summary=summarize(samples), alignment=align(frames, samples), gaps=gaps,
                  scope='One snapshot per dispatch, ordered by host selection. Counter extrema span active lanes. '
                        'Only complete 256-lane samples are included. Completion overlap does not establish '
                        'frame ownership or equivalent scene content. A signed negative bound runs zero iterations.')
    result['comparison'] = comparison(run, meta, result['alignment'])
    (run/'idol-trace.json').write_text(json.dumps(result, indent=2)+'\n')
    print(f"Ídolo · caché {result['cache']} · {len(samples)} muestras completas · {sum(gaps.values())} avisos.")
    pair = result['comparison']
    if pair['available']:
        for key, title in [('cold', 'Fría'), ('warm', 'Caliente')]:
            values = pair[key]
            print(f"{title} · grupos lentos {values['slow']}/{values['groups']} · "
                  f"mediana {values['median_ms']:.1f} ms · {values['median_iterations']} iteraciones")
    for row in result['summary']:
        print(f"{row['shader'][:8]} · {row['samples']} envíos · mediana de iteraciones por envío "
              f"{row['iterations_median']} · máximo por hilo {row['lane_max']}")
    return result
