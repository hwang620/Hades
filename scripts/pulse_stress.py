"""Constant standby sensitivity at measured points. Keep launch model and bursts fixed."""
import csv
from statistics import geometric_mean

import numpy as np

from scripts.fast import FAST, CASES, INPUT, PULSE, read, run
from scripts.integrated import power

if __name__=="__main__":
    assert PULSE
    tasks=read(INPUT/"mcu/profiles.csv")
    trained=read(FAST/"pulse_descriptors.csv")
    chosen=[dict(task=r["task"],id=int(r["id"]),tap=int(r["tap"]),
                 quota=int(r["quota"]),budget_uJ=float(r["budget_uJ"])) for r in trained]
    clock,idle=power("pulse")
    fixed=idle-np.loadtxt(FAST/"refresh_2ms.txt")[4:].sum()*1e6
    ref=read(FAST/"pulse_bounds.csv")
    observations=[]
    for dataset in ("trip_scan","trip_1.45","power_1.45"):
        points=read(FAST/(dataset+".csv"))
        peak=max(float(r["front_nW"]) for r in points)
        standby=fixed+peak/1000
        rows=run(tasks,chosen,[1,2],CASES[:1],(clock,standby))
        single=[r for r in rows if r["id"]]
        ratio=geometric_mean(sum(r["completed"] for r in single if r["task"]==b["task"])/int(b["InK"]) for b in ref)
        stats=dict(dataset=dataset,front_nW=peak,standby_nW=standby*1000,
                   single=sum(r["completed"] for r in single),ink=ratio,
                   mixed=sum(r["completed"] for r in rows if not r["id"]),
                   aborted=sum(r["aborted"] for r in rows))
        observations.append(stats)
        print(stats,flush=True)
    with (FAST/"stress.csv").open("w") as f:
        w=csv.DictWriter(f,fieldnames=observations[0])
        w.writeheader()
        w.writerows(observations)
