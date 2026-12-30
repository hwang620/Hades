"""Characterize the four-input GF180 sensor without experiment tables."""
from itertools import product

import numpy as np
from . import sim
from .sensor import CORE


def main():
    # One independent source per 11.75 uF bank. Sweep one at a time with
    # the other three at the minimum operating voltage.
    core = CORE.split("Vb0 v0")[0].replace("Rsum hi sum 12Meg", "Rsum hi sum 4.8Meg") + "".join(
        f"Vb{i} v{i} 0 1.5\n" for i in range(4)
    ) + "Vref tap 0 1.2\nRtap tap ref 22500000\n"
    core = core.replace("tied to BUS", "with independent inputs")
    with sim.workspace() as tmp:
        cmd = []
        for i in range(4):
            cmd += [f"dc vb{i} 0 3.3 .01", f"wrdata b{i} v(sum)", "destroy all"]
        sim.simulate(tmp, core, "\n".join(cmd))
        sweep = np.array([np.loadtxt(tmp/f"b{i}")[:, 1] for i in range(4)])
        curves = sweep[:,150:]
        assert curves.shape == (4, 181) and np.all(np.diff(curves)<0)
        base = curves[0, 0]
        drops = base - curves
        # Check superposition against direct four-input DC operating points.
        rng = np.random.default_rng(42)
        points = np.vstack(([0]*4, [180]*4, [40]*4, rng.integers(0,181,(64,4))))
        train = len(points)
        points = np.vstack((points, list(product([0,180], repeat=4)),
                            np.random.default_rng(2026).integers(0,181,(128,4)),
                            np.repeat(np.arange(1,180,2)[:,None],4,axis=1)))
        cmd = []
        for n, point in enumerate(points):
            cmd.extend(f"alter vb{i} {1.5+k*.01:.3f}" for i,k in enumerate(point))
            cmd += ["op",f"wrdata op{n} v(sum) i(vhi) i(voff) i(vdd) i(vlogic) i(vref) i(vb0) i(vb1) i(vb2) i(vb3)","destroy all"]
        sim.simulate(tmp, core, "\n".join(cmd))
        data = np.array([np.loadtxt(tmp/f"op{n}")[1:] for n in range(len(points))])
        actual = data[:,0]
        rails = np.column_stack((np.tile([1.30,.45,1.8,3.30,1.20],(len(points),1)),1.5+.01*points))
        power = np.maximum(-rails*data[:,1:],0).sum(axis=1)+1.30*.53/90e6
        print(f"Peak sampled DC {max(power)*1e6:.5f} uW (1.2 V tap)")
        predicted = base - drops[np.arange(4),points].sum(axis=1)
        delta = np.max(abs(actual-predicted))
        print(f"Sum range {actual.min():.6f}..{actual.max():.6f} V, max residual {delta*1e3:.3f} mV")
        assert delta < .003
        # Sweep reference from the off side to the on side at every point.
        # Check the effective comparator offset for the synthetic tap ladder.
        cmd = []
        for n, point in enumerate(points):
            cmd.extend(f"alter vb{i} {1.5+k*.01:.3f}" for i,k in enumerate(point))
            cmd += [f"dc vref {actual[n]-.010} {actual[n]+.010} .0001",
                    f"wrdata ref{n} v(ready)", "destroy all"]
        sim.simulate(tmp, core, "\n".join(cmd))
        trips = []
        for n in range(len(points)):
            ref, y = np.loadtxt(tmp/f"ref{n}").T
            assert y[0]<1.65 and y[-1]>1.65
            trips.append(ref[np.argmax(y>1.65)])
        offset = np.median((trips-actual)[:train])
        residual = max(abs(trips-predicted-offset))
        print(f"Comparator offset {offset*1e3:.3f} mV, max trip error {residual*1e3:.3f} mV")
        err = trips-predicted-offset
        print(f"Held out {len(points)-train}, max absolute error {max(abs(err[train:]))*1e3:.3f} mV")
        assert residual < .004
        sim.write("distributed/checks.csv", [
            dict(sample=i, fit=int(i<train), **{f"bank{j}_V":v for j,v in enumerate(rails[i,5:])},
                 sum_V=actual[i], trip_V=trips[i], error_V=err[i], dc_uW=power[i]*1e6)
            for i in range(len(points))])
        (sim.OUT/"distributed/sensor.cir").write_text(core+"\n.op\n.end\n")
        # Step each bank separately across a fixed threshold, then return.
        for i in range(4):
            low = [1.55, 1.6, 1.65, 1.7]
            transient = core.replace("Vref tap 0 1.2", f"Vref tap 0 {base+offset-.036}")
            for j, v in enumerate(low):
                drive = f"pwl(0 {v} 1u {v} 2u 3.3 36u 3.3 37u {v})" if j==i else str(v)
                transient = transient.replace(f"Vb{j} v{j} 0 1.5", f"Vb{j} v{j} 0 {drive}")
            sim.simulate(tmp, transient, "tran 50n 71u\nwrdata pulse v(ready)")
            time, y = np.loadtxt(tmp/"pulse").T
            for start, high in [(0, False), (34, True), (69, False)]:
                mask = (time >= start*1e-6) & (time <= (start+1)*1e-6)
                assert mask.any() and np.all((y[mask]>1.65)==high), (i,start)
        print("PASS four independent bank steps and returns")
        sim.write("distributed/taps.csv", [
            dict(code=i, tap_V=base+offset-i*.00125) for i in range(64)])
        sim.OUT.mkdir(exist_ok=True, parents=True)
        # Extend the model below the operating region for cold charging.
        np.savetxt(sim.OUT/"distributed/startup.txt",(base-sweep).T,fmt="%.12g")
        np.savetxt(sim.OUT/"branches.txt",drops.T,fmt="%.12g")


if __name__ == "__main__":
    main()
