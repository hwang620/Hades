"""TT, 25 C. Sweep every operating code near its equal-bank trip."""
import csv
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from analog import sim
from physical.fast_trim import codes
from physical.fast_sweep import base, period, loads, out


def measure(case):
    code, tap, v, step, rail = case
    net = base.replace("Vtap TAP 0 1.25",f"Vtap TAP 0 {tap}")+period
    net = net.replace("Vcore VDD18 0 1.8",f"Vcore VDD18 0 {rail}")
    net += "\n".join(f"Vin{i} B{i} 0 {v}" for i in range(4))
    with sim.workspace() as tmp:
        for dt in (.5,.25,.125,.0625):
            try:
                sim.simulate(tmp,net,f"tran {dt}u 4m\nwrdata cycle v(ready) v(reset) v(track) v(inv) "+loads)
                break
            except RuntimeError as err:
                if "Timestep too small" not in str(err) or dt==.0625:
                    raise
        wave = np.loadtxt(tmp/"cycle")
    t = wave[:,0]
    assert np.all(np.isfinite(wave)) and abs(t[-1]-.004)<1e-12
    rails = np.tile([v,v,v,v,0,0,0,.45,3.3,rail,1.30,tap],(len(t),1))
    rails[:,4:7] = wave[:,2:5]
    watts = np.maximum(0,-rails*wave[:,5:]).sum(axis=1)
    keep = t>.002
    m = np.r_[.002,t[keep]]
    w = np.r_[np.interp(.002,t,watts),watts[keep]]
    avg = np.trapezoid(w,m)/.002
    return dict(rail_V=rail,dt_us=dt,code=code,tap_V=tap,bank_V=v,step_mV=step,front_nW=avg*1e9,
                ready_V=wave[-1,1],eval_V=np.interp(.002036,t,wave[:,1]))


def main(rail=1.8):
    filename = "trim_balanced.csv" if rail == 1.8 else f"trim_{rail}.csv"
    with (out/filename).open() as f:
        trim = {int(a["code"]):a for a in csv.DictReader(f) if a["temp_C"]=="25"}
    assert set(trim) == set(codes)
    trials = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for step in (4,1,.25):
            cases = []
            for code in sorted(codes):
                row = trim[code]
                prev = [r for r in trials if r["code"]==code]
                # Anchor the refinement to a logic transition, even for a low
                # power comparator whose sharp peak is missed by the first grid.
                v = float(row["target_bank_V"])
                if prev:
                    low = max(r["bank_V"] for r in prev if r["ready_V"]<1.65)
                    high = min(r["bank_V"] for r in prev if r["ready_V"]>=1.65)
                    assert high>low
                    v = (low+high)/2
                for i in range(-4,5):
                    bank = round(v+i*step/1000,8)
                    if all(abs(bank-a["bank_V"])>1e-9 for a in prev):
                        cases.append((code,float(row["trim_V"]),bank,step,rail))
            trials.extend(pool.map(measure,cases))
            with (out/("trip_scan.csv" if rail==1.8 else f"trip_{rail}.csv")).open("w") as f:
                w = csv.DictWriter(f,fieldnames=trials[0])
                w.writeheader()
                w.writerows(trials)
            print(len(trials),max(trials,key=lambda r:r["front_nW"]),flush=True)


def paired():
    # Measure all original voltage points at the new supply as well.
    # Reuse records from its independent search when the stimulus is identical.
    def records(name):
        with (out/name).open() as f:
            return list(csv.DictReader(f))
    ref=records("trip_scan.csv")
    low=records("trip_1.45.csv")
    def key(r):
        return (int(r["code"]),float(r["bank_V"]))
    taps={int(r["code"]):float(r["tap_V"]) for r in low}
    seen={key(r):r for r in low}
    missing=[(int(r["code"]),taps[int(r["code"])],float(r["bank_V"]),
              float(r["step_mV"]),1.45) for r in ref if key(r) not in seen]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for r in pool.map(measure,missing):
            seen[key(r)]=r
    with (out/"matched_1.45.csv").open("w") as f:
        writer=csv.DictWriter(f,fieldnames=ref[0])
        writer.writeheader()
        for anchor in ref:
            r=seen[key(anchor)]
            assert float(r["tap_V"]) == taps[int(anchor["code"])]
            writer.writerow(r)
    print("paired",len(ref),"additional",len(missing),flush=True)


if __name__=="__main__":
    main()
    main(1.45)
    paired()
