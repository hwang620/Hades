"""Summarize every source and window without dropping zero-work runs."""
from itertools import product
from math import isfinite
from statistics import geometric_mean

from .common import OUT, SOURCES, WINDOWS, read, save

CHIP = ('Hades', 'Fixed', 'Nominal')
POLICIES = ('REACT', 'REACT-2.5V', 'CapDYN3-auto', 'CapDYN3-WKP')
CASES = [('all', m) for m in CHIP] + list(product(SOURCES, POLICIES))


def load():
    tasks = [t['name'] for t in read(OUT/'profiles.csv')]
    expected = set(product(CASES, WINDOWS, tasks))
    data = {}
    for row in read(OUT/'banks.csv') + read(OUT/'baselines.csv'):
        case = row.pop('source'), row.pop('method')
        key = (case, row.pop('window'), row.pop('task'))
        x = {k: float(v) for k, v in row.items()}
        assert key not in data and all(map(isfinite, x.values())), key
        assert x['terminal_uJ'] >= 0 and x['completed'] >= 0 and x['completed'].is_integer()
        assert not x['completed'] or x['terminal_uJ'] > 0
        assert max(abs(x[f]) for f in ('residual_uJ', 'fe_residual_uJ')) < 1e-5
        assert abs(sum(x['out_'+s+'_uJ'] for s in SOURCES)-x['terminal_uJ']) < 1e-5
        if case[0] == 'all':
            assert x['margin_uJ'] >= 0 and x['min_aux_V'] >= 1.2 and x['min_bus_V'] >= 1.55
        else:
            assert x['adc_samples'] == 0 and x['monitor_checks'] <= x['irq']
            assert all(x['out_'+s+'_uJ'] == 0 for s in SOURCES if s != case[0])
        data[key] = x
    assert len(set(tasks)) == 12 and set(data) == expected
    for w, t in product(WINDOWS, tasks):
        assert data[('all','Hades'), w, t]['tap_code'] == data[('all','Fixed'), w, t]['tap_code']
    return tasks, data


def main():
    if not __debug__:
        raise RuntimeError('Enable Python assertions')
    tasks, data = load()
    details, summary = [], []
    for scope, windows in [('primary', WINDOWS[:2]), ('extra', WINDOWS[2:]), ('pooled', WINDOWS)]:
        ref = {}
        for case in CASES:
            source, method = case
            group = dict(scope=scope, source=source, method=method)
            rows = []
            for task in tasks:
                run = [data[case,w,task] for w in windows]
                row = dict(group, task=task)
                for f in ('completed','terminal_uJ','controller_uJ','dac_uJ','cal_uJ'):
                    row[f] = sum(x[f] for x in run) if f in run[0] else ''
                row['completed'] = int(row['completed'])
                row['jobs_per_J'] = 1e6*row['completed']/row['terminal_uJ'] if row['terminal_uJ'] else ''
                if method == 'Hades':
                    ref[task] = row
                for f in ('completed','jobs_per_J'):
                    row[f+'_ratio'] = ref[task][f]/row[f] if row[f] else ''
                rows.append(row)
            details.extend(rows)
            for f in ('completed','terminal_uJ','controller_uJ','dac_uJ','cal_uJ'):
                group[f] = sum(r[f] for r in rows) if rows[0][f] != '' else ''
            for f in ('completed','jobs_per_J'):
                ratios = [r[f+'_ratio'] for r in rows]
                group[f+'_gmean'] = geometric_mean(ratios) if all(ratios) else ''
                group[f+'_wins'] = sum(ref[r['task']][f] > r[f] for r in rows if r[f] != '')
            summary.append(group)
            if scope == 'pooled':
                print(source, method, group['completed'], group['completed_gmean'] or 'n/a',
                      group['jobs_per_J_gmean'] or 'n/a')
    save(OUT/'tasks.csv', details)
    save(OUT/'summary.csv', summary)


if __name__ == '__main__':
    main()
