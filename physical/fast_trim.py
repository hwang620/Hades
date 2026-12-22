"""Build external trim values for the operating codes. Verify with separate stimuli."""
from concurrent.futures import ThreadPoolExecutor
import csv
import re

import numpy as np

from analog import sim
from physical.fast_sweep import out, base, period, taps

curves=np.loadtxt(out/"sc_startup.txt")
nodes=set(re.findall(r"^XM\d+ \S+ VDD (\w+) 0 nmos_3p3",base,re.M))
node,=nodes
temps=(-20,25,85)
codes=range(14,34)


def tune(item, guard=.004):
    temp,code,mode=item
    goal=.00125*code
    v=np.interp(goal,curves.sum(axis=1),np.arange(331)*.01)
    source=base.replace(".temp 25",f".temp {temp}")
    pins="\n".join(f"Vin{j} B{j} 0 {v}" for j in range(4))
    with sim.workspace() as tmp:
        sim.simulate(tmp,source+period+pins,f"tran .1u 80u\nwrdata anchor v({node})")
        center=np.loadtxt(tmp/"anchor")[-1,1]
        drive=f"pwl(0 {center-.009} 36u {center-.009} 486u {center+.009})"
        sweep=source.replace("Vtap TAP 0 1.25","Vtap TAP 0 "+drive)+period+pins
        sim.simulate(tmp,sweep,"tran .25u 490u\nwrdata tune v(tap) v(ready)")
        ts,refs,ready=np.loadtxt(tmp/"tune").T
        idx,=np.flatnonzero((ts[1:]>36e-6)&(np.diff((ready>1.65).astype(int))==1))+1
        # Round down to 0.25 mV on the external reference to favor safe release.
        ref=np.floor(refs[idx]*4000)/4000
        uniform=ref
        # Characterize the most concentrated allocation as a second anchor.
        # Leave intermediate and asymmetric allocations for validation.
        z=np.interp(goal,curves[:,0],np.arange(331)*.01)
        extreme="\n".join(f"Vin{j} B{j} 0 {z if not j else 1.5}" for j in range(4))
        sim.simulate(tmp,source+period+extreme,f"tran .5u 2m\nwrdata one v({node})")
        t,x=np.loadtxt(tmp/"one").T
        skew=min(0.0,min(x[t>=36e-6])-center)
        robust=np.floor((refs[idx]+skew)*4000)/4000
        if mode=="robust":
            ref=robust
        if mode=="balanced":
            # Estimate the usable reference interval from the two extreme
            # allocations. Keep a 0.5 mV comparator headroom on the unsafe side.
            offset=refs[idx]-center
            low,high=[],[]
            for sign,values in [(-1,low),(1,high)]:
                for k in (1,4):
                    z=np.interp((goal+sign*guard)/k,curves[:,0],np.arange(331)*.01)
                    pins="\n".join(f"Vin{j} B{j} 0 {z if j<k else 1.5}" for j in range(4))
                    sim.simulate(tmp,source+period+pins,f"tran 1u 2m\nwrdata level v({node})")
                    t,x=np.loadtxt(tmp/"level").T
                    values.extend(x[t>=36e-6]+offset)
            cap=min(low)-.0005
            midpoint=(min(low)+max(high))/2
            ref=np.floor(min(cap,midpoint)*4000)/4000
        trial=source.replace("Vtap TAP 0 1.25",f"Vtap TAP 0 {ref}")
        # Slow common-mode ramp checks both sides of the Schmitt transition.
        values="\n".join(f"Vin{j} B{j} 0 pwl(0 1.5 40u 1.5 440u 2.3 840u 1.5)" for j in range(4))
        sim.simulate(tmp,trial+period+values,"tran .25u 860u\nwrdata sweep v(b0) v(ready)")
        t,x,y=np.loadtxt(tmp/"sweep").T
        changes=np.flatnonzero((t[1:]>36e-6)&np.diff(y>1.65))+1
        assert len(changes)==2 and y[-1]<.33, (temp,code,changes)
        up,down=x[changes]
        lo,hi=np.interp([down,up],np.arange(331)*.01,curves.sum(axis=1))
        row=dict(temp_C=temp,code=code,nominal_V=taps[code],target_bank_V=v,trim_V=ref,uniform_V=uniform,skew_mV=skew*1e3,
                 in_range=int(.77<=ref<=1.30),rise_V=up,fall_V=down,
                 low_err_mV=1000*(lo-goal),high_err_mV=1000*(hi-goal))
        # Five static bank allocations on each side of the specified guard.
        for sign,key in ((-1,"early"),(1,"late")):
            bad=0
            for shape in ([1,0,0,0],[.5,.5,0,0],[.25]*4,[1/3]*3+[0],[.08,.65,.25,.02]):
                z=np.interp((goal+sign*guard)*np.array(shape),curves[:,0],np.arange(331)*.01)
                pins="\n".join(f"Vin{j} B{j} 0 {z[j]}" for j in range(4))
                sim.simulate(tmp,trial+period+pins,"tran 1u 2m\nwrdata hold v(ready)")
                study=np.loadtxt(tmp/"hold")
                value=study[study[:,0]>=36e-6,1]
                bad+=int(np.any(value>=1.65 if sign<0 else value<1.65))
                if shape==[.25]*4:
                    row[key+"_initial3"]=bad
            row[key]=bad
        return row


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["uniform","robust","balanced"])
    parser.add_argument("--rail", choices=[1.8,1.45], type=float, default=1.8)
    args=parser.parse_args()
    mode=args.mode
    name=f"trim_{mode}.csv"
    if args.rail != 1.8:
        assert mode=="balanced" and "Vcore VDD18 0 1.8" in base
        base=base.replace("Vcore VDD18 0 1.8",f"Vcore VDD18 0 {args.rail}")
        name=f"trim_{args.rail}.csv"
    with ThreadPoolExecutor(max_workers=6) as pool, (out/name).open("w") as f:
        for i,row in enumerate(pool.map(tune,[(t,c,mode) for t in temps for c in codes])):
            if i==0:
                table=csv.DictWriter(f,fieldnames=row)
                table.writeheader()
            table.writerow(row)
            f.flush()
            print(row["temp_C"],row["code"],row["early"],row["late"],flush=True)
