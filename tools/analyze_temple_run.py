"""Read only local diagnostic output once the game process has stopped."""
import json
import os
from analyze_texture_overlap import save_overlap
from analyze_ordered import save_ordered
from pathlib import Path
import sys

from analyze_finite_trace import save_finite
from analyze_frame_pacing import save_pacing
from analyze_gpu_wait import save_wait
from analyze_idol_trace import save_idol
from analyze_idol_bounds import save_bounds
from analyze_idol_curve import save_curve


def summarize(run, status):
    cache = 'unknown'
    seed = run/'cache-start.log'
    if seed.is_file():
        for line in seed.read_text().splitlines():
            if line.startswith('Shader cache: cold run;'):
                cache = 'cold'
            elif line.startswith('Shader cache: copied compatible completed run '):
                cache = 'copied'
    (run/'run.json').write_text(json.dumps(dict(cache=cache, returncode=status))+'\n')
    reports = [save_wait, save_idol, save_bounds, save_curve, save_pacing]
    profile = os.environ.get('SOTC_IDOL_PROFILE')
    if profile in ('22i', '22j'):
        reports.append(save_overlap)
    if profile == '22j':
        reports.append(save_ordered)
    if (run/'scatter').is_dir():
        reports.append(save_finite)
    failed = []
    for report in reports:
        try:
            report(run)
        except (OSError, KeyError, ValueError) as error:
            failed.append(report.__name__)
            print(f'{report.__name__} unavailable ({error})', file=sys.stderr)
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(summarize(Path(sys.argv[1]), int(sys.argv[2])))
