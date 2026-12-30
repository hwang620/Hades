"""Generate the TT sensor and DAC models directly from extracted SPICE."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from analog import sim

OUT = Path("build/calibrated")
PHY = Path("calibrated/physical")


def sweep():
    deck = (PHY/"calibration.cir").read_text()
    dc = deck.split("Vcore ")[0] + (PHY/"dac.inc").read_text()
    dc += "\nVlo " + deck.split("\nVlo ")[1].split("Bbit0 d0")[0]
    for i in range(9):
        dc += (f"Bbit{i} d{i} 0 V=V(VDD)*(floor((V(word)+0.25)/{2**i})-2*floor((V(word)+0.25)/{2**(i+1)}))\n"
               f"Rdrv{i} d{i} BIT{i} 1000\nCdrv{i} BIT{i} 0 50f\n")
    with sim.workspace() as tmp:
        sim.simulate(tmp, dc+"Vword word 0 0", "dc Vword 0 511 1\nwrdata x v(tap) i(Vupper) i(Vlo) i(Vdd)")
        x = np.loadtxt(tmp/"x")
    assert x.shape == (512, 5) and (np.diff(x[:,1]) > 0).all()
    uW = np.maximum(0, -x[:,2:]*[1.31, .99, 3.3]).sum(axis=1)*1e6
    np.savetxt(OUT/"dac.txt", np.c_[x[:,1], uW])


def sensor():
    base = (PHY/"sensor.inc").read_text().rstrip()
    def ramp(i):
        wave = base+"\n"+"\n".join(f"Vin{j} B{j} 0 "+(
            "pwl(0 0 36u 0 696u 3.3)" if j==i else "1.5") for j in range(4))
        with sim.workspace() as tmp:
            sim.simulate(tmp,wave,f"tran .1u 700u\nwrdata one v(B{i}) v(n51)")
            _,bank,value = np.loadtxt(tmp/"one").T
            return np.interp(np.arange(331)*.01,bank,value)
    with ThreadPoolExecutor(4) as pool:
        values=np.array(list(pool.map(ramp,range(4)))).T
        drops=values[150]-values
        def trip(v):
            target=values[150].mean()-drops[round(v*100)].sum()
            drive=f"pwl(0 {target-.012} 36u {target-.012} 156u {target+.012})"
            wave=base.replace("Vtap TAP 0 1.25","Vtap TAP 0 "+drive)
            wave+="\n"+"\n".join(f"Vin{j} B{j} 0 {v}" for j in range(4))
            with sim.workspace() as tmp:
                sim.simulate(tmp,wave,"tran .05u 158u\nwrdata tap v(tap) v(n51) v(ready)")
                ts,tap,meas,ready=np.loadtxt(tmp/"tap").T
                idx,=np.flatnonzero((ts[1:]>36e-6)&(np.diff((ready>1.65).astype(int))==1))+1
                return tap[idx]-target
        offsets=np.array(list(pool.map(trip,np.arange(1.5,2.151,.05))))
        offset=np.median(offsets[::2])
        assert max(abs(offsets-offset)) < .004
        np.savetxt(OUT/"startup.txt", drops, fmt="%.12g")
        np.savetxt(OUT/"sensor.txt", [values[150].mean(),offset])


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    sweep()
    sensor()
