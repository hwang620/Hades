"""Calibrate the common-rail sensor and check all queue codes and changes."""
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
from pathlib import Path

import numpy as np

from . import sim

CORE = Path(__file__).with_suffix(".cir").read_text()
SUPPLIES = "i(vb0) i(vhi) i(voff) i(vdd) i(vlogic) i(vref)"
STRING = 90e6
LADDER_W = 1.30 * (1.30 - .77) / STRING


def deck(bus, tap):
    return CORE.replace("@BUS@", str(bus)).replace("@TAP@", str(tap))


def watts(currents, bus, tap):
    # Charge positive delivery separately on every rail.
    rails = (bus, 1.30, .45, 1.80, 3.30, tap)
    return LADDER_W + sum(np.maximum(0., -v*i) for v, i in zip(rails, currents, strict=True))


def calibrate(tmp, targets, *, verify=True):
    sim.simulate(tmp, deck(0, 1.18), "dc vb0 0 3.3 .001\nwrdata curve v(sum)")
    v, s = np.loadtxt(tmp/"curve").T
    assert np.all(np.diff(s[1500:]) < 0)
    commands = []
    for code, (_, fall) in targets.items():
        # Offset calibration at the required falling trip plus 150 uV
        # to cover rounding in the subsequent independent 100 uV sweep.
        target = fall + .00015
        mid = np.interp(target, v, s) + .002
        commands.extend([f"alter vb0 {target}", f"dc vref {mid+.0015} {mid-.0005} -2u",
                         f"wrdata offset{code} v(ready)", "destroy all"])
    sim.simulate(tmp, deck(1.5, 1.1), "\n".join(commands))
    taps = {}
    for code in targets:
        t, y = np.loadtxt(tmp/f"offset{code}").T
        i, = np.flatnonzero(np.diff(y > 1.65))
        taps[code] = t[i+1]
    # Fill unused codes by interpolation, preserving the two end margins.
    nodes = np.interp(np.arange(-1, 65), [-1, *taps, 64], [1.30, *taps.values(), .77])
    resist = -np.diff(nodes) * STRING / .53
    assert min(resist) > 0 and abs(sum(resist) - STRING) < 1e-5
    ladder = [dict(code=i if i < 64 else "", tap_V=nodes[i+1], resistance_ohm=r)
              for i, r in enumerate(resist)]
    sim.write("sensor/ladder.csv", ladder)
    if verify:
        sim.compare("sensor/ladder.csv", ladder, ["code"], {"tap_V": 2e-6, "resistance_ohm": 350})
    return taps


def sweep(tmp, taps):
    rows = {c: dict(code=c, tap_V=v, state="ok", peak_nW=0.) for c, v in taps.items()}
    for step in (.01, .0001):
        commands = []
        for code, row in rows.items():
            for key, direction in (("rise_V", 1), ("fall_V", -1)):
                a, b = (0., 3.3) if step == .01 else (row[key]-.03, row[key]+.03)
                if direction < 0:
                    a, b = b, a
                commands += [f"alter vref {taps[code]}", f"dc vb0 {a:g} {b:g} {direction*step:g}",
                             f"wrdata {key}{code} v(ready) {SUPPLIES}", "destroy all"]
        sim.simulate(tmp, deck(0, 1.), "\n".join(commands))
        for code, row in rows.items():
            for key in ("rise_V", "fall_V"):
                v, y, *currents = np.loadtxt(tmp/f"{key}{code}").T
                assert len(v) == (331 if step == .01 else 601)
                i, = np.flatnonzero(np.diff(y > 1.65))
                assert (y[-1] > 1.65) == (key == "rise_V")
                row[key] = v[i+1]
                row["peak_nW"] = max(row["peak_nW"], max(watts(currents, v, taps[code]))*1e9)
    return rows


def pulse(tmp, rows, targets):
    net = deck("pulse(0 .1 1u 20n 20n 4.98u 12u)", 1.)
    net = net.replace("Vb0 v0 0 pulse", "Vb0 v0 base pulse") + "Vbase base 0 1\n"
    commands = []
    for code, row in rows.items():
        commands += [f"alter vbase {row['rise_V']-.05}", f"alter vref {row['tap_V']}",
                     "tran 2n 11u", f"wrdata p{code} v(v0) v(ready) {SUPPLIES}", "destroy all"]
    sim.simulate(tmp, net, "\n".join(commands))
    for code, row in rows.items():
        t, v, y, *currents = np.loadtxt(tmp/f"p{code}").T
        p = watts(currents, v, row["tap_V"])
        baseline = max(p[0], np.interp(5.9e-6, t, p), p[-1])
        edges = t[np.flatnonzero(np.diff(y > 1.65))+1]
        assert len(edges) == 2 and max(y[0], y[-1]) < .33
        for name, start, edge in zip(("up", "down"), (1e-6, 6e-6), edges, strict=True):
            assert start < edge < start+2e-6
            row[name+"_ns"] = (edge-start)*1e9
            row[name+"_pJ"] = sim.integrate(t, p, start, start+2e-6)
            row[name+"_extra_pJ"] = sim.integrate(t, np.maximum(0., p-baseline), start, start+2e-6)
        rise, fall = targets[code]
        assert row["rise_V"] > row["fall_V"] >= fall-1e-9
        row.update(pulse="ok", cycle_pJ=row["up_pJ"]+row["down_pJ"], trip_V=row["rise_V"],
                   bias_V=.45, Rsum_Mohm=12, Rbn_Mohm=60,
                   delta_rise_mV=1000*(row["rise_V"]-rise), delta_fall_mV=1000*(row["fall_V"]-fall))


def changes(args):
    """Every directed pair at 1 mV outside the destination hysteresis band."""
    rows, pairs = args
    records = []
    with sim.workspace() as tmp:
        for old, new in pairs:
            a, b = rows[old]["tap_V"], rows[new]["tap_V"]
            tap = f"pwl(0 {a} 1u {a} 1.02u {b})"
            for high in (0, 1):
                bus = rows[new]["rise_V"]+.001 if high else rows[new]["fall_V"]-.001
                sim.simulate(tmp, deck(bus, tap),
                             f"tran 25n 33u\nwrdata trace v(tap) v(ref) v(ready) {SUPPLIES}")
                t, source, _, y, *currents = np.loadtxt(tmp/"trace").T
                assert abs(t[-1]-33e-6) < 1e-12
                good = y >= 2.97 if high else y <= .33
                bad = np.flatnonzero((t >= 1e-6) & ~good)
                assert good[-1], (old, new, high)
                delay = (t[bad[-1]+1]-1e-6)*1e9 if len(bad) else 0.
                edges = np.count_nonzero(np.diff(y > 1.65) & (t[1:] >= 1e-6))
                p = watts(currents, bus, source)
                extra = np.maximum(0., p-max(p[0], p[-1]))
                records.append(dict(old=old, new=new, bus_V=bus, expected=high, final=int(y[-1]>1.65),
                                    valid_ns=delay, edges=edges,
                                    event_excess_pJ=sim.integrate(t, extra, 1e-6, t[-1])))
    return records


def retarget(rows):
    pairs = list(permutations(rows, 2))
    with ProcessPoolExecutor(2) as pool:
        tests = [r for block in pool.map(changes, [(rows, pairs[i::2]) for i in range(2)]) for r in block]
    tests.sort(key=lambda r: (r["old"], r["new"], r["expected"]))
    sim.write("sensor/retarget.csv", tests)
    return tests


def summarize(rows, tests):
    peaks = {k: max(q[k] for q in rows.values())
             for k in ("peak_nW", "up_ns", "down_ns", "up_pJ", "down_pJ", "cycle_pJ")}
    latest = max(r["valid_ns"] for r in tests)
    assert len(tests) == 144 and 1.5 * latest <= 8000
    summary = dict(group="selected", **peaks, tests=len(tests), resolved=len(tests),
                   settled_8us=len(tests), last_valid_ns=latest,
                   event_excess_pJ=max(r["event_excess_pJ"] for r in tests))
    sim.write("sensor/summary.csv", [summary])
    return summary


def main():
    jobs = sim.read("queue.csv")
    # A tap may only be needed for a group, not for a cold single task.
    targets = {int(r["code"]): (float(r["trip_V"]), float(r["fall_V"]))
               for r in sim.read("sensor/targets.csv")}
    targets = dict(sorted(targets.items()))
    assert len(jobs) == 14 and len(targets) == 9
    assert all(targets[int(r["code"])] == (float(r["trip_V"]), float(r["fall_V"])) for r in jobs)
    with sim.workspace() as tmp:
        rows = sweep(tmp, calibrate(tmp, targets))
        pulse(tmp, rows, targets)
    for job in jobs:
        q = rows[int(job["code"])]
        assert q["fall_V"] - .0004*float(job["R_ohm"]) >= float(job["required_V"])
        job.update(trip_V=q["rise_V"], fall_V=q["fall_V"])
    sim.write("sensor/selected.csv", jobs)
    sim.write("sensor/edges.csv", list(rows.values()))
    sim.compare("sensor/selected.csv", jobs, ["task"], {"code": 0, "trip_V": 1e-6, "fall_V": 1e-6})
    sim.compare("sensor/edges.csv", list(rows.values()), ["code"],
                {"peak_nW": .01, "up_ns": 5, "down_ns": 5, "up_pJ": .005, "down_pJ": .005})
    tests = retarget(rows)
    sim.compare("sensor/retarget.csv", tests, ["old", "new", "expected"],
                {"valid_ns": 75, "edges": 0, "final": 0, "event_excess_pJ": .005})
    summary = summarize(rows, tests)
    # The selected set already contains both tested endpoint codes.
    reference = [q for q in sim.read("sensor/summary.csv") if q["group"] == "selected"]
    assert len(reference) == 1
    for k, value in summary.items():
        if k != "group":
            tol = 75 if k.endswith("_ns") else (.01 if k.endswith("_nW") or k.endswith("_pJ") else 0)
            assert abs(value - float(reference[0][k])) <= tol, k
    print(f"Sensor: {summary['peak_nW']:.3f} nW, {summary['cycle_pJ']:.4f} pJ, "
          f"{len(tests)} changes settled within {summary['last_valid_ns']/1000:.4f} us")


if __name__ == "__main__":
    main()
