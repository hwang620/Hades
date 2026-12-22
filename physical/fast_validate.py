"""Validate the chosen external TAP table on new asymmetric bank allocations."""
from concurrent.futures import ThreadPoolExecutor
import csv
import numpy as np

from analog import sim
from physical.fast_sweep import out, base, period
from physical.fast_trim import curves, temps, codes


def check(row, seed=20261221, guard=.004):
    temp,code=int(row["temp_C"]),int(row["code"])
    ref=float(row["trim_V"])
    net=base.replace(".temp 25",f".temp {temp}").replace("Vtap TAP 0 1.25",f"Vtap TAP 0 {ref}")
    rng=np.random.default_rng([seed,temp+20,code])
    result=[]
    with sim.workspace() as tmp:
        for case in range(8):
            weights=rng.dirichlet(np.full(4,[.1,.45,2,10][case%4]))
            for direction in (-1,1):
                demand=code*.00125+direction*guard
                bank=[np.interp(demand*w,c,np.arange(331)*.01) for c,w in zip(curves.T,weights,strict=True)]
                pins="\n".join(f"Vin{j} B{j} 0 {v}" for j,v in enumerate(bank))
                sim.simulate(tmp,net+period+pins,"tran 1u 2m\nwrdata check v(ready)")
                t,y=np.loadtxt(tmp/"check").T
                valid=y[(t>=36e-6)&(t<.002)]
                assert len(valid)>1800 and np.isfinite(valid).all()
                result.append(dict(temp_C=temp,code=code,case=case,direction=direction,
                    **{f"V{j}":v for j,v in enumerate(bank)},tap_V=ref,
                    early=int(direction<0 and max(valid)>=1.65),
                    late=int(direction>0 and min(valid)<1.65)))
    return result


if __name__=="__main__":
    with (out/"trim_balanced.csv").open() as f:
        grid=list(csv.DictReader(f))
    assert [(int(r["temp_C"]),int(r["code"])) for r in grid]==[(t,c) for t in temps for c in codes]
    early = 0
    with ThreadPoolExecutor(max_workers=6) as pool, (out/"trim_validation.csv").open("w") as f:
        for i,rows in enumerate(pool.map(check,grid)):
            if i==0:
                writer=csv.DictWriter(f,fieldnames=rows[0])
                writer.writeheader()
            early += sum(r["early"] for r in rows)
            writer.writerows(rows)
            f.flush()
            print(rows[0]["temp_C"],rows[0]["code"],sum(r["early"] for r in rows),
                  sum(r["late"] for r in rows),flush=True)

    assert early == 0, "Premature release on nominal supply"
