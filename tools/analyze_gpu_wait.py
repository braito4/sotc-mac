"""Summarize bounded Metal progress for the exact tick named by the watchdog."""
import json
import re

from analyze_gpu_submission import analyze

WATCHDOG = re.compile(r'^GPU watchdog: submission (\d+) not finished after (\d+) s '
                      r'\(the GPU finished (\d+), recording (\d+)\)', re.M)
UNSUBMITTED = re.compile(r'^GPU watchdog: waited (\d+) s for submission (\d+), not submitted yet '
                         r'\(the GPU finished (\d+), recording (\d+), draw pipe backlog (\d+) bytes\)', re.M)
INTERVAL = re.compile(r'^Metal binary archive: background write interval=(\d+) s', re.M)


def checkpoint(batch, buffer, chunk):
    progress = chunk.get('progress', {})
    callback = chunk['callback']
    native = chunk.get('native', {})
    if (callback.get('completed_callback') != 0 or callback.get('error') or native.get('error')
            or native.get('status') == 5 or progress.get('enabled') != 1
            or progress.get('available') != 1 or not progress.get('event')):
        return None
    reached, encoded = progress.get('reached'), progress.get('encoded')
    if not (isinstance(reached, int) and isinstance(encoded, int) and 0 <= reached < encoded):
        return None
    # A submission can contain several recordings and event counters restart at one.
    matches = [p for p in batch.get('checkpoints', [])
               if p.get('recording') == buffer['recording'] and p.get('event') == progress['event']
               and p.get('checkpoint') == reached + 1]
    return matches[0] if len(matches) == 1 else None


def review(text):
    intervals = list(map(int, INTERVAL.findall(text)))
    data = dict(schema=1, intervals_s=intervals, waits=[],
                writes=len(re.findall(r'^Metal binary archive: wrote ', text, re.M)),
                scope='Sampled command status and first unconfirmed signal per pending chunk. '
                      'The preceding CPU operation is a candidate only. Signals may affect timing.')
    for hit in UNSUBMITTED.finditer(text):
        seconds, tick, done, recording, backlog = map(int, hit.groups())
        data['waits'].append(dict(tick=tick, seconds=seconds, completed=done, recording=recording,
                                  submitted=False, backlog_bytes=backlog, chunks=[], gaps=[]))
    if not WATCHDOG.search(text):
        return data
    reports = analyze(text)['reports']
    for hit in WATCHDOG.finditer(text):
        tick, seconds, done, recording = map(int, hit.groups())
        wait = dict(tick=tick, seconds=seconds, completed=done, recording=recording,
                    submitted=True, chunks=[], gaps=[])
        data['waits'].append(wait)
        matches = [(r, b) for r in reports
                   if r['header'].get('awaited') == tick and r['header'].get('completed') == done
                   for b in r['submissions'] if b['role'] == 'AWAITED' and b.get('tick') == tick]
        if len(matches) != 1:
            wait['gaps'].append('missing or ambiguous awaited submission')
            continue
        report, batch = matches[0]
        wait['gaps'].extend(report['evidence_gaps'])
        wait.update(submit_returned=batch.get('submit_returned'), waits=batch['waits'],
                    signals=batch['signals'], coverage=batch.get('checkpoint_coverage'))
        for buffer in batch['buffers']:
            for chunk in buffer['chunks']:
                point = checkpoint(batch, buffer, chunk)
                wait['chunks'].append(dict(recording=buffer['recording'], first_unconfirmed=point, **chunk))
        if not wait['chunks']:
            wait['gaps'].append('no Metal chunks retained')
    return data


def save_wait(run):
    result = review((run/'console.log').read_text(errors='replace'))
    (run/'gpu-wait.json').write_text(json.dumps(result, indent=2)+'\n')
    print(f"Metal · escrituras de caché {result['writes']} · esperas fuera de plazo {len(result['waits'])}.")
    if result['intervals_s'] != [600]:
        print('No se pudo confirmar el intervalo de 600 s en Metal.')
    for wait in result['waits']:
        if not wait['submitted']:
            print(f"Envío {wait['tick']} pendiente de enviar al vencer el plazo de {wait['seconds']} s.")
            continue
        points = sum(c['first_unconfirmed'] is not None for c in wait['chunks'])
        print(f"Envío {wait['tick']} · último completado {wait['completed']} · "
              f"señales pendientes identificadas {points} · avisos {len(wait['gaps'])}.")
    return result
