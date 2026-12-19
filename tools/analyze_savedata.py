"""Count successful save operations independently of dialog responses."""
import json
from pathlib import Path
import re
import sys


def record_save_activity(run):
    # Count completed file operations separately from dialog acceptance and game progress.
    report = dict(initialized=False, dialogs=0, readonly_mounts=0, writable_mounts=0,
                  commits=0, failed_commits=0, backups=0, errors=[])
    with (run / 'console.log').open(errors='replace') as console:
        for line in console:
            if 'Save trial: initialized persistent root ' in line:
                report['initialized'] = True
            if 'Save dialog: open mode=' in line:
                report['dialogs'] += 1
            mount = re.search(r'Save trial: mounted .*? writable=([01]) ', line)
            if mount:
                report['writable_mounts' if mount[1] == '1' else 'readonly_mounts'] += 1
            commit = re.search(r'Save trace: close\(fd \d+, /savedata\d+/.*\) commit -> (-?\d+)', line)
            if commit:
                report['failed_commits' if int(commit[1]) else 'commits'] += 1
            if 'Save trial: completed backup ' in line:
                report['backups'] += 1
            error = re.search(r'Save trial: (\w+) result=(0x[0-9a-f]{8})', line)
            if error and int(error[2], 16) and len(report['errors']) < 20:
                report['errors'].append(dict(operation=error[1], code=error[2]))
    (run / 'save-report.json').write_text(json.dumps(report, indent=2) + '\n')
    if report['commits']:
        print(f"Save · {report['commits']} confirmed writes · {report['backups']} completed backups. "
              "Verify progress using Load Game.", flush=True)
    else:
        print('No confirmed save writes this session. Progress may be lost.', flush=True)
    if not report['initialized'] or report['errors'] or report['failed_commits']:
        print('Check the save report at', run / 'save-report.json', flush=True)
    return report


if __name__ == '__main__':
    record_save_activity(Path(sys.argv[1]))
