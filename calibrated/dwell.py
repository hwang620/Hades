"""Compare SAR dwell times using the extracted analog deck and a standalone RTL instance."""
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor


import numpy as np

from analog import sim
from .common import OUT, save
from .replay import DECK, VDD


def sweep(case):
    corner, temp, bias, cycles = case
    us = cycles / 8
    name = f'dwell-{corner}-{temp}-{bias}-{cycles}'
    deck = DECK.replace('sm141064.ngspice typical', 'sm141064.ngspice '+corner)
    deck = deck.replace('Vb OFF 0 .45', f'Vb OFF 0 {bias/1000}')
    deck = deck.replace('.temp 25', f'.temp {temp}')
    deck = deck.replace('96u 10n 10n 95.99u 192u', f'{us}u 10n 10n {us-.01}u {2*us}u')
    steps = iter(range(1,36))
    deck, n = re.subn(r'stop when time = [0-9.]+u',
                      lambda _: f'stop when time = {next(steps)*us-.3125}u', deck)
    assert n == 35
    deck = deck.replace('tran .5u 3456u', f'tran .5u {36*us}u')
    with sim.workspace() as tmp:
        (tmp/'dwell.cir').write_text(deck)
        with (OUT/(name+'.log')).open('w') as f:
            subprocess.run(['ngspice','-b','dwell.cir'],cwd=tmp,stdout=f,
                           stderr=subprocess.STDOUT,check=True)
        raw = np.loadtxt(tmp/'trace')
    t = raw[:,0]*1e6
    assert t[-1] >= us*36-.01 and np.isfinite(raw).all()
    sample = np.arange(1,37)*us-.25
    rx = np.interp(sample,t,raw[:,3])
    word = np.rint(np.interp(sample,t,raw[:,1])).astype(int)
    bits = (rx > VDD/2).astype(int)
    path = OUT/(name+'.txt')
    np.savetxt(path, np.c_[word,bits],fmt='%d')
    power = np.maximum(0,-raw[:,4:9]*[1.31,.99,VDD,1.8,1.3]).sum(axis=1)
    analog = np.sum(np.diff(t)*(power[1:]+power[:-1])/2)
    # Scale the routed nominal activity estimate by elapsed time.
    digital = (131.64+.31284983895+.06+.11601119867)*us*36/1e6
    return dict(corner=corner,temp_C=temp,bias_mV=bias,cycles=cycles,analog_uJ=analog,
                estimated_uJ=analog+digital,rx_margin_V=min(abs(rx-VDD/2)))


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    settings = [('typical',25,450),('ss',-20,450),('ff',85,450),('ff',85,250)]
    cases = [(c,t,b,n) for c,t,b in settings for n in (768,640,512)]
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(sweep,cases))
    for n in (768,640,512):
        subprocess.run(['iverilog','-g2012','-s','dwell_tb',f'-Pdwell_tb.N={n}',
                        '-o',OUT/f'dwell{n}', 'calibrated/rtl/dispatch.sv',
                        'calibrated/rtl/trim.sv','calibrated/tests/dwell_tb.sv'],check=True)
    centers = {}
    for (c,t,b,n), row in zip(cases,rows,strict=True):
        path = OUT/f'dwell-{c}-{t}-{b}-{n}.txt'
        text = subprocess.check_output(['vvp',OUT/f'dwell{n}',f'+trace={path}'],text=True)
        status, value = re.search(r'(CENTER|REJECT) ([0-9]+)',text).groups()
        row['locked'] = status == 'CENTER'
        row['center'] = int(value) if row['locked'] else ''
        row['reject_phase'] = '' if row['locked'] else int(value)
        if not row['locked']:
            # The forced analog sweep ran past rejection. Do not charge it as a lock.
            row['analog_uJ'] = row['estimated_uJ'] = ''
        if n == 768:
            centers[c,t,b] = row['center']
        base = centers[c,t,b]
        row['delta_codes'] = row['center']-base if base and row['locked'] else ''
        if c == 'typical' and n == 768:
            assert row['locked'] and path.read_bytes() == (OUT/'calibration.txt').read_bytes()
        print(c,t,b,n,status,value,flush=True)
    save(OUT/'dwell.csv',rows)


if __name__ == '__main__':
    main()
