"""Evaluate the optimized four-bank RTL. Fit burst sizes on the first window only."""
from math import ceil, floor
import os
import csv
from statistics import geometric_mean
import subprocess

import numpy as np

from firmware.closed import BIN, TAP, limits
from scripts.replay import INPUT, OUT, WINDOWS, controls, read, workload, write

PULSE=os.environ.get("PULSE_ROUTE")=="1"
FAST=OUT/("pulse" if PULSE else "fast")
if PULSE:
    from scripts.pulse_bounds import BIN, limits, tap
else:
    def tap(bound):
        return ceil((bound+.004)/TAP)
CASES=[(1,25),(1,50),(.5,25),(2,25)]


def choices(tasks):
    curves=np.loadtxt(FAST/"sc_startup.txt")[150:]
    assert curves.shape==(181,4) and np.all(np.diff(curves,axis=0)>0)
    # Pay one cold start per powered session. The subsequent resets take
    # four cycles at peak load. Brownout always requires fresh admission.
    # Keep the original per-invocation cold reserve as a calibration option.
    bounds=limits(curves,round(35/BIN))
    for t in tasks[:12]:
        for quota in range(1,16):
            cold=float(t["energy_uJ"])*quota
            session=cold-(quota-1)*(.25-.0039)
            budget=1.10*(session+.15)
            k=ceil(budget/BIN)
            if k>len(bounds):
                break
            code=tap(bounds[k-1])
            if code>(33 if PULSE else 63):
                break
            yield dict(task=t["name"],id=int(t["id"]),quota=quota,tap=code,budget_uJ=budget)
            k=ceil(1.10*(cold+.15)/BIN)
            if k<=len(bounds):
                other=tap(bounds[k-1])
                if code<other<=(33 if PULSE else 63):
                    yield dict(task=t["name"],id=int(t["id"]),quota=quota,tap=other,budget_uJ=budget)
    yield dict(task="Mixed",id=0,quota=1,tap=0,budget_uJ=0)


def run(tasks,candidates,windows,cases,costs):
    from scripts.kernels import COST, PLATFORM
    pulse,idle=costs
    (_,_,remap,toggle,link),timing=controls("Isolated",PLATFORM,COST)
    lines=workload(tasks)
    meta=[]
    for task in candidates:
        for scale,step in cases:
            for idx in windows:
                fields=[idx,1,0,0,47,2,step,0,idle,scale*pulse,remap,toggle,link,0,
                        *timing,9,task["id"],task["tap"],task["quota"],0]
                lines.append(" ".join(map(str,fields)))
                meta.append(dict(**task,window=WINDOWS[idx],step_us=step,clock_scale=scale))
    result=subprocess.run([FAST/"vlt/Vsubstrate","--kernels"],input="\n".join(lines)+"\n",
                          stdout=subprocess.PIPE,check=True,text=True)
    rows=[]
    for cfg,r in zip(meta,csv.DictReader(result.stdout.splitlines()),strict=True):
        v={k:float(x) if "." in x else int(x) for k,x in r.items()}
        v["active_edges"]=v.pop("checks")
        assert v["completed"]>0 and v["aborted"]==0 and v["min_bus_V"]>=1.55
        assert v["min_reserve_uJ"]>0 and v["controller_uJ"]>=v["active_edges"]*pulse*cfg["clock_scale"]
        assert 0 <= v["sessions"]*cfg["quota"]-v["completed"] <= cfg["quota"]
        if not cfg["id"]:
            assert v["rounds"]==v["completed"]//14
        rows.append({**cfg,**v})
    return rows


def storage_bound(window):
    # Grant a perfect harvester to each bank which ever supplies the load.
    # Even if it tracks Voc/2 at every instant, a passive branch only
    # receives P/4. No more than k such branches can charge simultaneously.
    trace=read(INPUT/f"traces/{window}.csv")
    ports=("solar","rf","kinetic","thermal")
    pw=np.array([[float(r[p+"_uW"]) for p in ports] for r in trace])
    assert pw.shape==(300,4) and pw.min()>=0
    available=np.sort(pw,axis=1)*.01/4
    # A contributing bank starts empty, crosses 1.51 V before supplying
    # current, and retains at least 1.50 V after any accepted load step.
    residual=.5*11.75*1.50**2
    return [dict(window=window,banks=k,ideal_in_uJ=available[:,-k:].sum(),
                 residual_uJ=k*residual,usable_uJ=available[:,-k:].sum()-k*residual)
            for k in range(1,5)]


def main():
    from scripts.integrated import power, report
    tasks=read(INPUT/"mcu/profiles.csv")
    assert tasks==read(OUT/"firmware/profiles.csv")
    for task in tasks:
        name=task["name"]+".csv"
        assert (OUT/"firmware/waves"/name).read_bytes()==(INPUT/"mcu/waves"/name).read_bytes()
    costs=power(FAST.name)
    print("pJ/edge, standby uW",costs[0]*1e6,costs[1],flush=True)
    if PULSE:
        trace=read(INPUT/f"traces/{WINDOWS[0]}.csv")
        sources=("solar","rf","kinetic","thermal")
        avg=[sum(float(r[p+"_uW"]) for r in trace)/len(trace) for p in sources]
        assert np.argmax(avg)==3, "Review bootstrap wiring with a new training trace"
        print("Training mean uW, thermal first",avg)
    candidates=list(choices(tasks))
    trained=run(tasks,candidates,[0],CASES[:1],costs)
    write(FAST.name+"_training.csv",trained)
    best={}
    for opt,r in zip(candidates,trained,strict=True):
        # At equal useful work, prefer fewer cold starts, then the
        # smallest certified TAP. No held-out trace is used for training.
        score=((r["completed"],-r["sessions"],-opt["tap"],-r["controller_uJ"])
               if PULSE else (r["completed"],-r["controller_uJ"],-opt["quota"]))
        if opt["id"] not in best or score>best[opt["id"]][0]:
            best[opt["id"]]=score,opt
    chosen=[v[1] for v in best.values()]
    assert len(chosen)==13
    write(FAST.name+"_descriptors.csv",chosen)
    for name,design,cases in [(FAST.name+"_single",[r for r in candidates if r["quota"]==1],CASES[:1]),
                              (FAST.name,chosen,CASES)]:
        rows=run(tasks,design,[1,2],cases,costs)
        write(name+"_runs.csv",rows)
        if name==FAST.name:
            report(tasks,rows,FAST.name)
    # Keep the trained descriptors fixed when increasing standby to the
    # largest 25 C equal-bank measurement in the independent voltage sweep.
    refresh=np.loadtxt(FAST/"refresh_2ms.txt")[4:].sum()*1e6
    peak=max(float(i["front_nW"]) for i in read(FAST/"standby.csv") if float(i["temp_C"])==25)
    worst=(costs[0],costs[1]+peak/1000-refresh)
    stressed=run(tasks,chosen,[1,2],CASES[:1],worst)
    write(FAST.name+"_peak.csv",stressed)
    print("Stress standby uW",worst[1])
    ratios=read(OUT/(FAST.name+"_ratios.csv"))
    ref=[r for r in ratios if r["method"]=="InK" and int(r["step_us"])==25 and float(r["clock_scale"])==1]
    single=read(OUT/(FAST.name+"_single_runs.csv"))
    budgets=[storage_bound(w) for w in WINDOWS[1:]]
    write(FAST.name+"_storage.csv",sum(budgets,[]))
    upper_uj=[max(row["usable_uJ"] for row in b) for b in budgets]
    cap=[]
    for t,r in zip(tasks[:12],ref,strict=True):
        name=t["name"]
        assert name==r["task"]
        jobs=sum(int(i["completed"]) for i in single if i["task"]==name)
        e=float(t["energy_uJ"])-.25
        assert e>0
        upper=sum(floor(float(i["terminal_uJ"])/4/e) for i in single if i["task"]==name)
        usable=sum(floor(uj/e) for uj in upper_uj)
        ink=int(r["baseline"])
        assert int(r["integrated"])<=usable<=upper
        cap.append(dict(task=name,InK=ink,one=jobs,scheduled=int(r["integrated"]),
                        ideal_upper_jobs=upper,one_ratio=jobs/ink,upper_ratio=upper/ink,
                        storage_upper_jobs=usable,storage_ratio=usable/ink))
    write(FAST.name+"_bounds.csv",cap)
    print("One job/session vs InK, input and storage bounds",
          *(geometric_mean(a[k] for a in cap) for k in ("one_ratio","upper_ratio","storage_ratio")))


if __name__=="__main__":
    main()
