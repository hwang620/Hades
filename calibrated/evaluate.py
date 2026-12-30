"""Paired, cold-start Rev E and single-input AMS runs."""
import csv
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from scripts.banks import prefix_uj
from .common import INPUT, OUT, WINDOWS, SOURCES, FE_FIELDS, read, save
from .policies import ports
from .profile import STATES
from .reserve import certificate
from .sources import Recordings

# GF180 Rev E: nominal post-route standby (uW), park/run/handoff/scan
# and incremental rematch (pJ). External switch costs come from make inputs.
CONTROL = (.992081201806, .179051125, .179051125, 14.0925725, 10.40906125, 51.31062625)
# TT step response of the four sensor branches. When the extracted table
# is active, the polynomial is unused. The sense time constants remain live.
RESPONSE = (.00011591126264531848, 7.765439742556371e-7, 9.395701037304171e-7,
            .004584054296018612,.0010218825055076871,5.4359216495830194e-5,
            -1.2276526338645146e-5,1.028401094840139e-6,-4.578075826929245e-8,
            8.757920378493766e-10)
# Sustained lift profile. Index by firmware task, never by trace.
NOMINAL = [57,56,58,59,57,57,62,63,58,56,63,61]


def line(values):
    return " ".join(map(str,values))


def configure(tasks):
    platform=json.loads((INPUT/'platform.json').read_text())
    path=platform['isolated']
    base,offset=np.loadtxt(OUT/'sensor.txt')
    table=np.loadtxt(OUT/'startup.txt')
    _,targets,bounds=certificate(tasks,table)
    center,energy=np.loadtxt(OUT/'boot.txt')
    dac=np.loadtxt(OUT/'dac.txt')
    trials=np.loadtxt(OUT/'calibration.txt',dtype=int)
    assert trials.shape==(36,2) and dac.shape==(512,2) and energy>0
    with (OUT/'curve.txt').open('w') as f:
        print(energy,file=f)
        np.savetxt(f,dac)
        np.savetxt(f,trials,fmt='%d')
    # Maximum observed analog recharge energy for the TT acquisition fixture.
    (OUT/'acquire.txt').write_text('480 0.00010947669890573716\n')
    def index(code):
        return min(511,max(0,int(center)+56-code))
    tuned=[]
    details=[]
    for task,code,limit in zip(tasks,NOMINAL,bounds,strict=True):
        # Minimize DC loss within two nominal tap steps. Retain the
        # certified reserve and the actual post-layout voltage guard.
        v0,p0=dac[index(code)]
        assert base+offset-v0>=limit
        candidates=[k for k in range(1,64) if abs(dac[index(k),0]-v0)<=.0025
                    and base+offset-dac[index(k),0]>=limit]
        best=min(candidates,key=lambda k:(dac[index(k),1],abs(k-code)))
        v,p=dac[index(best)]
        tuned.append(best)
        details.append(dict(task=task['name'],nominal=code,selected=best,
                            nominal_uW=p0,selected_uW=p,delta_mV=(v-v0)*1000,
                            headroom_mV=(base+offset-v-limit)*1000))
    save(OUT/'descriptors.csv',details)
    header=line([path['source_ohm'],base,offset,*RESPONSE])
    timing=[24000000,int(platform['period_us']*8),base+offset,CONTROL[0],
            path['remap_pJ'],path['toggle_pJ'],CONTROL[4],platform['auxiliary']['cycle_pJ']]
    assert timing[1]*300==timing[0]
    return header,timing,targets,tuned


def run_hades(lines,task,config,mode):
    header,timing,targets,tuned=config
    codes=NOMINAL if mode=='Nominal' else tuned
    i=int(task['id'])-1
    cost=float(task['energy_uJ'])-.25+prefix_uj('shaped')
    data=[header,line([i+1,task['cycles'],int(task['result'],16),cost,1,*timing]),
          line(codes),*[line([state,*power]) for state,power in STATES.items()],
          str(targets[i]),*lines,line(CONTROL)]
    cmd=[OUT/'window','+rom=build/public/build/firmware/firmware.hex','+shared_reserve',
         '+intake_metrics','+focus_banks','+post_layout','+conditioned']
    if mode=='Fixed':
        cmd.append('+fixed_pairs')
    env=dict(os.environ,HADES_CONDITIONED='1',HADES_PORTS='2',HADES_AUX_UF='1',
             HADES_EXTRACTED_TABLE=str(OUT/'startup.txt'),HADES_SAR=str(OUT/'curve.txt'),
             HADES_ACQUIRE=str(OUT/'acquire.txt'))
    env.pop('HADES_LEGACY_COSTS',None)
    res=subprocess.run(cmd,input='\n'.join(data)+'\n',text=True,capture_output=True,env=env)
    if res.returncode:
        raise RuntimeError(f"{task['name']} {mode}: {res.stderr[-1200:]}")
    output=res.stdout.splitlines()
    row,=csv.DictReader(output[:2])
    row.update(zip(FE_FIELDS,output.pop().split(),strict=True))
    fields=[f'bank{j}_{k}' for j in range(4) for k in ('V','in_uJ','draw_uJ','leak_uJ')]
    fields+=('floor_uJ usable_uJ target_uJ signal_mV wait_input_us wait_route_us '
             'wait_ref_us wait_energy_us tap_code drained in_flight').split()
    fields+=[f'{s}_uJ' for s in SOURCES]+[f'paths{i}_us' for i in range(5)]
    fields.extend(f'{s}_{k}' for k in ('mask','moves','direct_moves') for s in SOURCES)
    row.update(zip(fields,output[-1].split(),strict=True))
    _,boot,dac,cap,low=next(x for x in res.stderr.splitlines() if x.startswith('SAR ')).split()
    row.update(cal_uJ=boot,dac_uJ=dac,aux_uF=cap,min_aux_V=low)
    assert int(row['tap_code'])==codes[i] and float(row['margin_uJ'])>=0
    assert int(row['completed'])<=int(row['grants'])<=int(row['completed'])+1
    assert float(low)>=1.2 and float(row['min_bus_V'])>=1.55
    if mode=='Fixed':
        for j,s in enumerate(SOURCES):
            assert int(row[s+'_mask']) in (0,1<<j) and int(row[s+'_moves'])==0
    return dict(method=mode,task=task['name'],**row)


def main():
    if not __debug__:
        raise RuntimeError('Enable Python assertions')
    tasks=read(OUT/'profiles.csv')
    assert len(tasks)==12
    rec=Recordings()
    config=configure(tasks)
    jobs=[]
    for w in WINDOWS:
        data,table=rec.window(w,'base')
        save(OUT/f'input-{w}.csv',table)
        for mode in ('Hades','Fixed','Nominal',*SOURCES):
            x=data if mode not in SOURCES else data*(np.arange(4)==SOURCES.index(mode))
            lines=[line(row) for row in x]
            jobs.extend((w,mode,lines,task) for task in tasks)
    def run(job):
        w,mode,lines,task=job
        rows=ports(lines,task) if mode in SOURCES else [run_hades(lines,task,config,mode)]
        for row in rows:
            assert abs(float(row['residual_uJ']))<1e-5 and abs(float(row['fe_residual_uJ']))<1e-5
            assert abs(sum(float(row[f'out_{s}_uJ']) for s in SOURCES)-float(row['terminal_uJ']))<1e-5
        return [dict(window=w,source=mode if mode in SOURCES else 'all',**r) for r in rows]
    groups=[]
    with ThreadPoolExecutor(int(os.environ.get('AMS_WORKERS',4))) as pool:
        for i,group in enumerate(pool.map(run,jobs),1):
            groups.extend(group)
            if i%12==0:
                print('Completed',i,'of',len(jobs),'AMS cases',flush=True)
    save(OUT/'banks.csv',[x for x in groups if x['source']=='all'])
    save(OUT/'baselines.csv',[x for x in groups if x['source']!='all'])


if __name__=='__main__':
    main()
