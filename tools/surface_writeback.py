"""Select checked surface outputs without distributing shader identities."""
import os
import re
import sys


def select(mode, guard, writeback):
    if mode not in ('positions', 'both'):
        raise ValueError('Surface mode must be positions or both.')
    profiles = [row.split(',') for row in guard.split(';')]
    if len(profiles) != 2 or len({p[0] for p in profiles}) != 2:
        raise ValueError('Two distinct, independently reviewed scatter entries are required.')
    for fields in profiles:
        if (len(fields) != 13 or not re.fullmatch(r'[A-Za-z0-9_]{1,160}', fields[0])
                or any(not re.fullmatch(r'[0-9]{1,10}', n) for n in fields[1:])
                or (fields[6], fields[8], fields[9], fields[11]) != ('10', '8', '13', '12')):
            raise ValueError('Unexpected attribute or position layout.')
    # The renderer retains the full guard, range and ownership checks. Only
    # the last two output selections may change. Preserve the upstream producers.
    records = writeback.split(';')
    if len(records) != 5 or any(not r for r in records):
        raise ValueError('Expected the initializer, two producers and two surface entries.')
    if len({r.split(',')[0] for r in records}) != 5:
        raise ValueError('Duplicate writeback entry.')
    names = {p[0] for p in profiles}
    slots = '10+13' if mode == 'both' else '13'
    for i in (3, 4):
        fields = records[i].split(',')
        if (len(fields) != 3 or fields[0] not in names or fields[1] not in ('13', '10+13')
                or fields[2] != '1048576'):
            raise ValueError('Surface writeback differs from the reviewed guard or size threshold.')
        records[i] = ','.join((fields[0], slots, fields[2]))
    return ';'.join(records)


if __name__ == '__main__':
    try:
        records = select(os.environ.get('SOTC_SURFACE_MODE', ''),
                         os.environ.get('SOTC_SCATTER_GUARD', ''),
                         os.environ.get('SOTC_FRAGMENT_WRITEBACK', ''))
        if sys.argv[1:] == ['--capture-entries']:
            print('|'.join(row.split(',')[0] for row in records.split(';')[3:]))
        elif len(sys.argv) == 1:
            print(records)
        else:
            raise ValueError('Unknown surface selector option.')
    except ValueError as exc:
        sys.exit(str(exc))
