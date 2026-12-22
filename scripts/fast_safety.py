"""Synthetic boundary experiment, distinct from the paper's commercial PVT sweep."""
import csv
import os
from pathlib import Path
import numpy as np

from firmware.closed import BIN, CAP, FLOOR, TAP, limits

out=Path(os.environ.get("ROUTE_DIR","build/fast"))
pulse=out.name=="pulse"
if pulse:
    from scripts.pulse_bounds import BIN, CUTOFF, limits


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def trials(budgets,table,mode,descriptors=None,*,floor=FLOOR):
    # Independent synthetic battery states, common random numbers across guards.
    # Keep the original common-floor stimulus and test branch cutoffs separately.
    gen=np.random.default_rng(20261221)
    count=100_000
    index=gen.integers(0,len(budgets),size=count)
    need=budgets[index]
    charge=3*gen.random(count)*need
    fraction=gen.dirichlet(np.ones(4),size=count)
    v=np.sqrt(floor**2+2*charge[:,None]*fraction/CAP)
    assert np.all(v<=3.30)
    drop=sum(np.interp(v[:,j],np.arange(150,331)/100,curve) for j,curve in enumerate(table.T))
    observed=drop*gen.uniform(.95,1.05,size=count)
    feasible=charge>=need
    guards=(1,1.05,1.10,1.13,1.15,1.20,1.25)
    high=limits(table,int(np.ceil(max(budgets)*max(guards)/BIN)))
    for delta in guards:
        bins=np.ceil(budgets*delta/BIN).astype(int)
        codes=np.ceil((high[bins-1]+.004)/TAP).astype(int)
        if pulse:
            codes=np.maximum(codes,14)
        assert codes.max()<=63
        if delta==1.10 and descriptors is not None:
            assert (codes<=np.array([int(d["tap"]) for d in descriptors])).all()
            codes=np.array([int(d["tap"]) for d in descriptors])
        launch=observed>=codes[index]*TAP
        fp=np.sum(launch & ~feasible)
        fn=np.sum(~launch & feasible)
        pos=feasible.sum()
        yield dict(mode=mode,delta=delta,trials=count,feasible=pos,unsafe=count-pos,
                   granted=launch.sum(),FP=fp,FN=fn,FPR_pct=100*fp/(count-pos),FNR_pct=100*fn/pos)


if __name__=="__main__":
    profiles=read(Path("build/firmware/profiles.csv"))[:12]
    chosen=read(out/os.environ.get("DESCRIPTORS",out.name+"_descriptors.csv"))[:12]
    assert [t["name"] for t in profiles]==[r["task"] for r in chosen]
    transfer=np.loadtxt(out/"sc_startup.txt")
    curves=transfer[150:]
    energy=np.array([float(t["energy_uJ"]) for t in profiles])
    n=np.array([int(d["quota"]) for d in chosen])
    batch=energy*n-(n-1)*(.25-.0039)+.15
    assert np.allclose(batch*1.1,[float(d["budget_uJ"]) for d in chosen])
    rows=[*trials(energy+.15,curves,"one"),*trials(batch,curves,"burst",chosen)]
    if pulse:
        # The envelope starts at 1.50 V. A colder branch must not exceed it.
        assert transfer.shape==(331,4) and np.all(transfer[:150]<=transfer[150])
        assert np.allclose(np.loadtxt("build/firmware/pulse_cutoff.txt"),CUTOFF,rtol=0,atol=1e-12)
        assert all(14<=int(d["tap"])<=33 for d in chosen)
        # Compare against the original coarse, common-floor certificate.
        from firmware.closed import limits as old_limits
        k=np.ceil(batch*1.1/.1).astype(int)
        original=old_limits(curves,max(k))
        old=np.ceil((original[k-1]+.004)/TAP).astype(int)
        previous=[dict(tap=t) for t in old]
        rows.extend(r for r in trials(batch,curves,"coarse_same_groups",previous) if r["delta"]==1.1)
        rows.extend(trials(energy+.15,curves,"branch_one",floor=CUTOFF))
        rows.extend(trials(batch,curves,"branch_burst",chosen,floor=CUTOFF))
    with (out/"safety.csv").open("w") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        if row["delta"]==1.1:
            print(row)
            if pulse and row["mode"]!="coarse_same_groups":
                assert not row["FP"], "Unsafe admission under nominal guard"
