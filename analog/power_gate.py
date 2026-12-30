"""Transient check of a two-stage MCU header downstream of a regulated rail."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product

import numpy as np

from . import sim
from scripts.banks import header_mw

# Precharge through a current limiter. Turn on the parallel header after
# five microseconds and allow another microsecond before the MCU load.
# The regulated rail and the gate drives are external boundary conditions.
DECK = """GF180 two-stage power gate
.include design.ngspice
.param sw_stat_global=0 sw_stat_mismatch=0
.lib sm141064.ngspice {corner}
.temp {temp}
.option tnom=25 method=gear reltol=1e-5 num_threads=1
Vreg reg 0 {rail}
Vpre pre 0 pulse({rail} 0 1u {slew}n {slew}n 11u 20u)
Vmain main 0 pulse({rail} 0 6u {slew}n {slew}n 6u 20u)
Mpre p pre reg reg pmos_3p3 w=10u l=0.28u as=5p ad=5p ps=21u pd=21u m={pre}
Rlimit p core {limit}
Mmain core main reg reg pmos_3p3 w=10u l=0.28u as=5p ad=5p ps=21u pd=21u m={main}
Cdomain core 0 {cap}n
Icore core 0 pulse(0 5.033m 7u 10n 10n 3u 20u)
Rleak core 0 1meg
"""


def measure(case):
    corner, temp, rail, cap, *settings = case
    limit, slew = settings or (820, 50)
    pre_count, main_count = (6, 300) if settings else (10, 360)
    deck = DECK.format(corner=corner, temp=temp, rail=rail, cap=cap, limit=limit,
                       slew=slew, pre=pre_count, main=main_count)
    with sim.workspace() as tmp:
        sim.simulate(tmp, deck,
                     "tran 2n 11u\nwrdata gate v(core) i(vreg) i(vpre) i(vmain)")
        t, v, supply, pre, main = np.loadtxt(tmp / "gate").T
    ramp = (t >= 1e-6) & (t < 7e-6)
    active = (t >= 7e-6) & (t <= 10e-6)
    # Bound input energy with a 3.3 V upstream rail, including gate charge
    # in both directions. No credit for charge returned to the source.
    current = np.maximum(-supply, 0) + abs(pre) + abs(main)
    # Check each 8 MHz interval including its interpolated endpoints.
    profile = header_mw() if settings else (6, 3, 2, 1, 1, 5)
    edges = np.linspace(1e-6, 7e-6, len(profile)+1)
    for k, mw in enumerate(profile):
        a, b = edges[k:k+2]
        # The external MCU current pulse begins at 7 us.
        observed = max(current[(t >= a) & (t < b)])
        assert 3300 * max(observed, *np.interp([a, b], t, current)) <= mw, (case, k)
    assert t[-1] >= 11e-6 - 1e-12 and v[0] < .05
    return dict(limit_ohm=limit, slew_ns=slew,
                corner=corner, temp_C=temp, regulated_V=rail, load_nF=cap,
                off_nW=current[0] * 3.3e9,
                before_V=np.interp(7e-6, t, v), min_active_V=min(v[active]),
                peak_ramp_mA=1000 * max(current[ramp]),
                startup_nJ=sim.integrate(t, 3.3 * current, 1e-6, 7e-6) / 1000)


if __name__ == "__main__":
    cases = list(product(("ss", "sf", "typical", "fs", "ff"), (-20, 25, 85),
                    (1.53, 1.54), (.5, 1.)))
    # ±5% precharge resistor and 240–360 ns gate transitions.
    shaped = [(*case, r, t) for case in cases for r in (855, 900, 945) for t in (240, 300, 360)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = list(pool.map(measure, cases))
        optimized = list(pool.map(measure, shaped))
    sim.write("power_gate.csv", rows)
    sim.write("power_gate_shaped.csv", optimized)
    for r in optimized:
        assert r["off_nW"] < 60 and r["startup_nJ"] <= sum(header_mw()) / 8
    for name, group in (("staged", rows), ("shaped", optimized)):
        for field in ("off_nW", "min_active_V", "peak_ramp_mA", "startup_nJ"):
            print(name, field, min(r[field] for r in group), max(r[field] for r in group))
    for r in rows + optimized:
        assert r["min_active_V"] >= 1.5 and r["before_V"] >= 1.5
        assert r["peak_ramp_mA"] * 3.3 <= 7.8 and r["startup_nJ"] <= 12
        assert r["off_nW"] < 70
