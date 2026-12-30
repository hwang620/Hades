import csv
from pathlib import Path

AMS = Path('build/ams')
OUT = Path('build/calibrated')
INPUT = Path('build/public/inputs')
WINDOWS = ('89.5', '149.5', '29.5')
SOURCES = ('solar','rf','kinetic','thermal')
FE_FIELDS = [f'out_{k}_uJ' for k in SOURCES]
FE_FIELDS += [f'{k}_{m}' for k in ('rf','kinetic')
              for m in ('in_uJ','left_uJ','draw_uJ','bleed_uJ','starts')]
FE_FIELDS += ['supply_uJ','fe_residual_uJ']


def read(path):
    with path.open(newline='') as f:
        return list(csv.DictReader(f))


def save(path, rows):
    with path.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
