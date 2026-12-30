"""Measure input-dependent standby and TAP retargeting at the extracted frontend."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import csv
import os

import numpy as np

from analog import sim

out=Path(os.environ.get("ROUTE_DIR","build/fast"))
base=(out/"extracted.cir").read_text().split("Vrst RESET")[0]
period="""Vrst RESET 0 pulse(0 3.3 .3u 50n 50n 3u 2m)
Vtr TRACK 0 pulse(3.3 0 0 50n 50n 3.6u 2m)
Vinv INV 0 pulse(0 3.3 0 50n 50n 3.6u 2m)
"""
taps=np.loadtxt(out/"sc_taps.txt")
loads=" ".join(f"i(v{x})" for x in ("in0","in1","in2","in3","rst","tr","inv","b","dd","core","hi","tap"))


def sample(pair):
    temp,v=pair
    with sim.workspace() as tmp:
        circuit=base.replace(".temp 25",f".temp {temp}")+period
        circuit+="\n".join(f"Vin{i} B{i} 0 {v}" for i in range(4))
        sim.simulate(tmp,circuit,"tran 1u 4m\nwrdata periodic v(ready) v(reset) v(track) v(inv) "+loads)
        data=np.loadtxt(tmp/"periodic")
        data=data[data[:,0]>=.002]
        volts=np.ones_like(data[:,5:])*[v,v,v,v,0,0,0,.45,3.3,1.8,1.3,1.25]
        volts[:,4:7]=data[:,2:5]
        power=np.maximum(0,-volts*data[:,5:]).sum(axis=1)
        avg=np.trapezoid(power,data[:,0])/.002*1e9
        return dict(temp_C=temp,bank_V=v,front_nW=avg,ready=int(data[-2,1]>1.65))


def retarget(v,core_v=1.8,*,references=None,temp=25):
    with sim.workspace() as tmp:
        # Give the reference a full period to settle before each change.
        a,b=references if references is not None else (taps[33],taps[14])
        drive=f"pwl(0 {a} 60u {a} 60.05u {b} 130u {b} 130.05u {a})"
        circuit=base.replace(".temp 25",f".temp {temp}").replace("Vtap TAP 0 1.25","Vtap TAP 0 "+drive)+period
        circuit+="\n".join(f"Vin{i} B{i} 0 {v}" for i in range(4))
        sim.simulate(tmp,circuit,"tran .05u 195u\nwrdata pulse v(ready) v(tap) "+loads)
        x=np.loadtxt(tmp/"pulse")
        t=x[:,0]*1e6
        y=x[:,1]
        volts=np.ones_like(x[:,3:])*[v,v,v,v,0,3.3,0,.45,3.3,core_v,1.3,0]
        volts[:,-1]=x[:,2]
        power=np.maximum(0,-volts*x[:,3:]).sum(axis=1)
        result=dict(bank_V=v)
        for name,start,stop in (("up",60,129),("down",130,194)):
            mask=(t>=start)&(t<stop)
            u=t[mask]-start
            value=y[mask]
            final=value[-1]>1.65
            before=value[0]>1.65
            bad=np.flatnonzero(value<2.97 if final else value>.33)
            result[name+"_switch"]=int(before!=final)
            result[name+"_valid_us"]=u[bad[-1]+1] if len(bad) and bad[-1]<len(u)-1 else (np.nan if len(bad) else 0)
            idle=power[mask][-1]
            result[name+"_excess_pJ"]=np.trapezoid(np.maximum(0,power[mask]-idle),u)*1e6
            result[name+"_at_32us"]=int((np.interp(32,u,value)>1.65)==final)
        return result


if __name__=="__main__":
    with ThreadPoolExecutor(max_workers=5) as pool:
        for name,func,tests in [
                ("standby",sample,[(t,v) for t in (-20,25,85) for v in (1.5,1.7,1.83,1.9,2.1,2.5,3.3)]),
                ("retarget",retarget,[round(v,3) for v in np.arange(1.7,2.121,.02)])]:
            rows=list(pool.map(func,tests))
            with (out/(name+".csv")).open("w") as f:
                w=csv.DictWriter(f,fieldnames=rows[0])
                w.writeheader()
                w.writerows(rows)
            print(name,len(rows),flush=True)
