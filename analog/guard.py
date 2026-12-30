"""Recheck the guard reference vectors at 20 fF on all six outputs."""
from pathlib import Path

import numpy as np

from . import sim

CORE = Path(__file__).with_suffix(".cir").read_text()
TAPS = ["HI0", "HI1", "HI2", "HI3", "CTRL_REF", "POR_REF"]
SOURCES = np.array([3.70, 3.50, 3.25, 3.40, 3.30, 3.30])
REFS = list(SOURCES[:4] * [.86, .84, .76, .80]) + [1.45]
STRING, CAP = 1.2e9, 5e-12


def measure(tmp, case):
    bus, backup, por = [float(case[k+"_V"]) for k in ("bus", "backup", "por")]
    initial = [float(case["initial_"+k+"_V"]) for k in ("bus", "backup")]
    refs = REFS + [por]
    lines = [CORE]
    for i, (pin, v, r) in enumerate(zip(TAPS, SOURCES, refs, strict=True)):
        lines += [f"VS{i} S{i} 0 {v}", f"RT{i} S{i} {pin} {STRING*(1-r/v)}",
                  f"RB{i} {pin} 0 {STRING*r/v}", f"CT{i} {pin} 0 {CAP}"]
    for pin, a, b in zip(("BUS", "BACKUP"), initial, (bus, backup), strict=True):
        lines.append(f"V{pin} {pin} 0 pwl(0 {a} 13n {a} 15n {b})")
    probes = [f"v(Q{i})" for i in range(6)] + [f"v({pin})" for pin in TAPS]
    probes.extend(["i(VDD)", "i(VCK)", "i(VBUS)", "i(VBACKUP)"])
    sim.simulate(tmp, "\n".join(lines), "tran 10p 1u 0 5n\nwrdata trace " + " ".join(probes))
    wave = np.loadtxt(tmp/"trace").T
    t, q, taps, current = wave[0]*1e9, wave[1:7], wave[7:13], wave[13:]
    assert t[-1] >= 999.99 and np.isfinite(wave).all()

    def valid(v, b):
        high = [v < x for x in refs[:4]] + [b > x for x in refs[4:]]
        return np.where(np.array(high)[:, None], q > 2.97, q < .33).all(axis=0)

    assert valid(*initial)[(t >= 9) & (t < 22)].all()
    ok = valid(bus, backup)
    assert ok[t >= 29].all()
    delay = t[np.flatnonzero((t >= 22) & ~ok)[-1]+1] - 22
    # The first pulse sets the state. Bill the second clock at 3.3 V
    # plus positive supply draw above idle and replenishing tap charge.
    power = np.maximum(0., -current)*np.array([3.3, 3.3, bus, backup])[:, None]
    idle = power[:, t >= 900].mean(axis=1)
    use = t >= 22-1e-6
    p = np.maximum(0., power[:, use] - idle[:, None])
    costs = ((p[:, 1:]+p[:, :-1])*np.diff(t[use])).sum(axis=1)*500
    recharge = CAP*1e12*np.dot(np.maximum(0., taps[:, use][:, 0]-taps[:, -1]), SOURCES)
    return dict(case=case["case"], metric=case["metric"], bus_V=bus, backup_V=backup,
                por_V=por, valid_ns=delay, idle_nW=idle.sum()*1e9,
                divider_nW=SOURCES.dot(SOURCES)*1e9/STRING, scan_pJ=costs.sum()+recharge,
                vdd_pJ=costs[0], clock_pJ=costs[1], inputs_pJ=sum(costs[2:]), recharge_pJ=recharge)


if __name__ == "__main__":
    with sim.workspace() as tmp:
        rows = [measure(tmp, case) for case in sim.read("guard.csv")]
    sim.write("guard.csv", rows)
    sim.compare("guard.csv", rows, ["case", "metric"],
                {"valid_ns": .02, "idle_nW": .01, "scan_pJ": .002})
    worst = max(r["scan_pJ"] for r in rows)
    assert len(rows) == 2 and worst <= 2.35
    print(f"Guard: {worst:.5f} pJ max of two stress vectors")
