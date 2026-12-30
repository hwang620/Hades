"""Evaluate the external comparator supply option without altering the reference model."""
import csv
from concurrent.futures import ThreadPoolExecutor
import numpy as np

from analog import sim
from physical import fast_sweep as sweep

out = sweep.out
rail = 1.45
delta = .0005


def power(inputs):
    tap = 1.25 + delta
    circuit = sweep.base.replace("Vtap TAP 0 1.25",f"Vtap TAP 0 {tap}")+sweep.period
    circuit += "\n".join(f"Vin{i} B{i} 0 {v}" for i,v in enumerate(inputs))
    with sim.workspace() as tmp:
        sim.simulate(tmp,circuit,"tran .25u 6m\nwrdata power v(ready) v(reset) v(track) v(inv) "+sweep.loads)
        x=np.loadtxt(tmp/"power")
    assert x[-1,0]>=.006-1e-12 and np.all(np.isfinite(x))
    t=x[:,0]
    volts=np.tile([*inputs,0,0,0,.45,3.3,rail,1.30,tap],(len(t),1))
    volts[:,4:7]=x[:,2:5]
    watts=np.maximum(0,-volts*x[:,5:]).sum(axis=1)
    keep=t>.002
    avg=np.trapezoid(np.r_[np.interp(.002,t,watts),watts[keep]],np.r_[.002,t[keep]])/.004
    return dict(**{f"B{i}":v for i,v in enumerate(inputs)},tap_V=tap,front_nW=avg*1e9,
                ready_V=x[-1,1])


if __name__=="__main__":
    sweep.base=sweep.base.replace("Vcore VDD18 0 1.8",f"Vcore VDD18 0 {rail}")
    sweep.taps=sweep.taps+delta
    with ThreadPoolExecutor(max_workers=5) as pool:
        for kind,func,cases in [
            ("retarget",lambda v: sweep.retarget(v,rail),[round(v,3) for v in np.arange(1.7,2.121,.02)]),
            ("power",power,[(1.5,1.9,2.4,3.3)]+[(v,)*4 for v in (1.5,1.7,1.83,1.9,2.1,2.5,3.3)])]:
            rows=list(pool.map(func,cases))
            with (out/f"{kind}_{rail}.csv").open("w") as f:
                w=csv.DictWriter(f,fieldnames=rows[0])
                w.writeheader()
                w.writerows(rows)
            print(kind,len(rows),flush=True)
