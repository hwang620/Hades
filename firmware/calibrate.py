"""Activity-based logic and data-memory model for the 8 MHz replay."""
import csv
import json
import math
import re
from collections import Counter
from pathlib import Path
from subprocess import run
from itertools import groupby
from os import environ
from . import profile

from scripts.fetch import fetch_file
from .run import compiler, link, SRC

POWER = Path('build/power')
IRQ = Path('build/irqpower')
FREE = Path('build/freepower')
SLEEP = Path('build/sleeppower')
TARGET = Path('build/gf180-mcu')
STATES = {2000:'reset', 2500:'other', 4300:'fetch', 5500:'decode', 6800:'data',
          7200:'execute', 7800:'peripheral'}


def write(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


def probe(top, rom, out, args=()):
    out.mkdir(parents=True, exist_ok=True)
    net = Path('build/firmware/core')
    run(['iverilog', '-g2012', '-DPOWER_PROBE', f'-I{net}', '-s', top, '-o', out/'bench',
         'firmware/mcu.sv', f'firmware/{top}.sv', *sorted(net.glob('omsp_*.v')), net/'openMSP430.v',
         POWER/'core.v', POWER/'cells.v'], check=True)
    image = "build/ink/test.hex" if top=="ink_tb" else f"build/firmware/{rom}.hex"
    with (out/'trace').open('w') as f:
        run(['vvp', out/'bench', f'+rom={image}', '+'+rom, *args,
             f'+dump={out}/core.vcd', *(['+timer'] if out==FREE else [])], stdout=f, check=True)
    with (out/'timing').open('w') as f:
        run([environ.get('STA','sta'), '-no_init', '-exit', 'firmware/core_power.tcl'],
            env=dict(environ, PROBE_DIR=str(out), SCOPE=top+'/cpu/shadow'), stdout=f, check=True)


def model(out):
    with (out/'activity').open('w') as f:
        run(['build/activity', out/'trace', out/'core.vcd'], stdout=f, check=True)
    lines = (out/'trace').read_text().splitlines()
    samples = [tuple(map(int,r.split()[2:])) for r in lines if r.startswith('STATE ')]
    assert all(d == (s==6800) and w<=d for s,_,d,w in samples)
    counts = Counter(s for s,*_ in samples)
    assert set(counts)==set(STATES)
    # Divide the internal dynamic power of combinational cells and output
    # switching power by actual toggle shares. Clocked internal and leakage
    # terms are uniform per active cycle. Conserve the OpenSTA total.
    timing=(out/'timing').read_text()
    assert int(re.search(r'Annotated (\d+) pin', timing)[1]) > 10000
    total=float(re.search(r'^Total\s+\S+\s+\S+\s+\S+\s+(\S+)',timing,re.M)[1])*1e6
    weights={k:(pin,list(map(int,c))) for k,pin,*c in
             (r.split() for r in (out/'activity').read_text().splitlines())}
    core=dict.fromkeys(STATES,0.)
    for row in (out/'cells.rpt').read_text().splitlines()[3:]:
        ip,sw,leak,_,name=row.split()
        pin,toggles=weights.pop(name)
        dyn=(float(sw)+(float(ip) if pin!='Q' else 0))*1e6
        uniform=(float(leak)+(float(ip) if pin=='Q' else 0))*1e6
        for k,n in zip(STATES,toggles,strict=True):
            share=n*len(samples)/sum(toggles)/counts[k] if sum(toggles) else 1
            core[k]+=uniform+dyn*share
    assert not weights and math.isclose(total,sum(core[k]*counts[k] for k in core)/len(samples),rel_tol=.001)
    print(out, 'OpenSTA total uW',total, 'cycles',len(samples),flush=True)
    return samples,core,lines


def process():
    TARGET.mkdir(exist_ok=True)
    (TARGET/'waves').mkdir(exist_ok=True)
    # TT 3.3 V, 25 C. GF180 SRAM spec in uW at 1 MHz per x8 macro.
    # Two active byte lanes and sixteen macros for 8 KiB. ROM excluded.
    macro='gf180mcu_fd_ip_sram__sram512x8m8wm1'
    fetch_file('sram.lib','https://raw.githubusercontent.com/google/globalfoundries-pdk-ip-gf180mcu_fd_ip_sram/'
               f'9c411928870ce15226228fa52ddb6ecc0ea4ffbe/cells/{macro}/{macro}__tt_025C_3v30.lib',
               'f62f27fc04b557c2e0b99d95b5ba363eb4ea7ae52064cfb4964f253613ce7a9b')
    lib=Path('build/deps/sram.lib').read_text()
    def mem(op):
        section=lib.split('/* '+op+' POWER */')[1]
        return 16*float(re.search(r'values\s*\("([\d.]+)',section)[1])
    assert re.search(r'leakage_power_unit\s*:\s*"1mW"',lib)
    leakage=16000*float(re.search(r'cell_leakage_power\s*:\s*([\d.]+);',lib[lib.rindex('cell_leakage_power'):])[1])
    read,write_mem=mem('READ'),mem('WRITE')
    (TARGET/'memory.json').write_text(json.dumps(dict(read=read,write=write_mem,leakage=leakage),indent=2)+'\n')
    states=[]
    assert 'PASS sleep' in (SLEEP/'trace').read_text()
    idle=(SLEEP/'timing').read_text()
    assert int(re.search(r'Annotated (\d+) pin', idle)[1])>10000
    _,_,leak,clocked=map(float,re.search(r'^Total\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)',idle,re.M).groups())
    (TARGET/'idle.json').write_text(json.dumps(dict(clocked=clocked*1e6+leakage,
                                    stopped=leak*1e6+leakage),indent=2)+'\n')
    for folder in (IRQ,FREE,POWER):
        samples,core,lines=model(folder)
        def power(s,d,w):
            return round(core[s]+leakage+(write_mem if w else read if d else 0))
        for k,v in core.items():
            states.append(dict(trace=folder.name,state=STATES[k],reference_uW=k,logic_uW=v,
                               load_uW=power(k,k==6800,0),write_uW=power(k,1,1) if k==6800 else ''))
        if folder in (IRQ,FREE):
            assert "PASS dispatch" in lines
            phases={}
            edges=[r.split() for r in lines if r.startswith('EDGE ')]
            for (s,_,d,w),e in zip(samples,edges,strict=True):
                assert int(e[2])==s
                phases.setdefault(int(e[1]),[]).append((e,power(s,d,w)))
            costs={}
            for i,label in [(0,'setup'),(1,'pass'),(3,'fail')]:
                path=phases[i]
                chunks={'init':path} if not i else {}
                if i:
                    at,=[j for j,(e,_) in enumerate(path) if int(e[10],16)==0x196]
                    if folder==IRQ:
                        stop,arm=[j for j,(e,_) in enumerate(path) if int(e[10],16)==0x180]
                        assert stop<at<arm and int(path[stop][0][12],16)==0
                        assert int(path[arm][0][12],16)==0x214
                        assert any(int(e[10],16)==0x182 and int(e[12],16)==40000 for e,_ in path)
                    else:
                        stop,=[j for j,(e,_) in enumerate(path) if int(e[10],16)==0x19e and e[11]=='1']
                    restore,=[j for j,(e,_) in enumerate(path) if e[4]=='1' and e[5]=='1300']
                    restore -= 1
                    if folder==FREE:
                        arm=restore-1
                    assert arm+1==restore
                    chunks={'entry':path[:stop+1], 'sample':path[stop+1:at],
                            label:path[at:restore], 'restore':path[restore:]}
                for name,chunk in chunks.items():
                    item=[len(chunk)/8,sum(v for _,v in chunk)/8e6]
                    if not chunk: continue
                    if name in costs:
                        assert item==costs[name]
                    costs[name]=item
            for phase,key in ((1,'pass'),(3,'fail')):
                assert sum(v[0] for k,v in costs.items() if k in ('entry','sample',key,'restore'))==len(phases[phase])/8
            (TARGET/('irq.json' if folder==IRQ else 'free.json')).write_text(json.dumps(costs,indent=2)+'\n')
        else:
            profile.check(lines,lambda *args:None)
            assert [s for s,_,_,_ in samples]==[int(x.split()[1]) for x in lines if x.startswith("POWER ")]
            # Apply the measured state means to every instruction and verify
            # that both replay modes use identical task binaries and cycles.
            original=list(csv.DictReader(open('inputs/mcu/profiles.csv')))
            pos=0
            for t in original:
                end=pos+int(t['cycles'])
                load=[power(s,d,w) for s,_,d,w in samples[pos:end]]
                assert len(load)==end-pos and min(load)>0
                t.update(energy_uJ=f'{.25+sum(load)/8e6:.9f}',peak_uW=max(load))
                write(TARGET/'waves'/(t['name']+'.csv'),
                      [dict(cycles=len(list(g)),uW=v) for v,g in groupby(load)])
                pos=end
            assert pos==len(samples)
            write(TARGET/'profiles.csv', original)
            mean=sum(power(s,d,w) for s,_,d,w in samples)/len(samples)
            (TARGET/'active_uW.txt').write_text(str(mean)+'\n')
    write(TARGET/'states.csv',states)


if __name__=='__main__':
    import sys
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    if '--reuse' not in sys.argv:
        POWER.mkdir(exist_ok=True)
        run(['yosys','-ql',POWER/'synth.log','firmware/core_power.ys'],check=True)
        link(compiler(), 'timer', ['-DTIMER_ADAPTER','-DRECHECK','-DTRIP_LEVEL=2600',SRC/'service/dispatch.S'])
        probe('dispatch_tb','timer',IRQ)
        link(compiler(), 'free', ['-DTIMER_ADAPTER','-DFREE_RUN','-DRECHECK','-DTRIP_LEVEL=2600',SRC/'service/dispatch.S'])
        probe('dispatch_tb','free',FREE)
        Path('build/firmware/sleep.hex').write_bytes(Path('build/firmware/timer.hex').read_bytes())
        probe('dispatch_tb','sleep',SLEEP)
        probe('profile_tb','firmware',POWER)
    run(['g++','-O3','-std=c++17','firmware/activity.cpp','-o','build/activity'],check=True)
    process()
