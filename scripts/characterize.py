"""Nominal GF180 characterization of the public replay platform."""
import json
from pathlib import Path
from shutil import copyfile

import numpy as np

from analog import guard, route, sensor, sim
from scripts.replay import INPUT

# Original GF180 calibration set points, in volts. The solver uses swept trips.
FALL = (1.670, 1.715, 1.785, 1.860, 1.880, 1.980, 2.030, 2.110, 2.355)


def characterize():
    targets = {6*i: (v + .008, v) for i, v in enumerate(FALL, 1)}
    with sim.workspace() as tmp:
        rows = sensor.sweep(tmp, sensor.calibrate(tmp, targets, verify=False))
        sensor.pulse(tmp, rows, targets)
        # One of four equal branches. The comparator ladder spans the measured
        # common-rail response over the usable 1.55 to 3.30 V range.
        v, signal = np.loadtxt(tmp / "curve").T
        drop = (1.30 - signal[::10]) / 4
        refs = np.interp(np.linspace(1.55, 3.30, 64), v, signal)
        assert len(drop) == 331 and np.all(np.diff(drop) > 0) and np.all(np.diff(refs) < 0)
        np.savetxt(INPUT / "banks/transfer.dat", np.r_[drop, refs], fmt="%.14g")
    sim.write("sensor/edges.csv", list(rows.values()))
    summary = sensor.summarize(rows, sensor.retarget(rows))
    for name in ("edges", "summary", "retarget", "ladder"):
        file = f"sensor/{name}.csv"
        copyfile(sim.OUT / file, INPUT / file)
    print("GF180 sensor", summary, flush=True)
    return list(rows.values()), summary


def protection():
    cases = [
        dict(case="boundary1", metric="scan_pJ", por_V=1.55, initial_bus_V=3.3,
             initial_backup_V=0, bus_V=2.469, backup_V=1.551),
        dict(case="cross5", metric="valid_ns", por_V=1.2, initial_bus_V=1.5,
             initial_backup_V=1.201, bus_V=1.5, backup_V=1.199),
    ]
    with sim.workspace() as tmp:
        rows = [guard.measure(tmp, case) for case in cases]
    sim.write("guard.csv", rows)
    return {k: max(r[k] for r in rows) for k in ("scan_pJ", "divider_nW", "idle_nW", "valid_ns")}


def switches(size):
    with sim.workspace() as tmp:
        deck, _ = route.circuit(*route.SIZES[size])
        gates = route.switching(tmp, deck)
        resistance = route.resistance(tmp, deck)
        off, _ = route.circuit(*route.SIZES[size], diffusion=False)
        leakage = route.extremes(tmp, off, False)
    sim.write(f"{size}_switch.csv", gates)
    sim.write(f"{size}_resistance.csv", resistance)
    return dict(cycle=max(r["cycle_pJ"] for r in gates),
                delay=max(r["close_ns"] for r in gates), off=leakage["off_nW"],
                source=max(r["max_ohm"] for r in resistance if r["range"] == "source"))


def platform(summary, guard_cost, load, source):
    # OpenSTA 2.6.0 vectorless TT estimate from physical/timing.tcl followed
    # by report_power -digits 8 (serial, SPEF, 125 ns). W -> pJ per cycle.
    clock_us = 1 / 8
    digital_pj = (8.65712173e-6 + 2.48058177e-6) * clock_us * 1e6
    leakage_nw = 2.98314995
    timing = json.loads(Path("physical/evidence/design.json").read_text())["timing_ns"]
    # One guard scan per input bin. Three unselected load paths on mask 4.
    support = (leakage_nw + guard_cost["divider_nW"] + guard_cost["idle_nW"] +
               guard_cost["scan_pJ"] / 10 + 3 * load["off"])
    # Arm, grant, retire. Charge a full sensor cycle and the worst retarget.
    handoff = 3 * digital_pj + summary["cycle_pJ"] + summary["event_excess_pJ"]
    return {
        "source": "EnHANTs Setup B, REACT obstruction, M2 day 2, UVA TP001 env1",
        "auxiliary": {"cycle_pJ": load["cycle"], "wake_us": clock_us},
        "controller": {"mask": 4, "support_nW": support, "handoff_pJ": handoff,
                       "grant_ns": timing["clock_to_grant"] + clock_us * 1000},
        # Original port's separate matcher budgets, not serial-controller power.
        "isolated": {"logic_uW": .648781382, "arm_pJ": 1016.181861564,
                     "remap_pJ": 751.318286874, "matrix_nW": 16 * source["off"],
                     "toggle_pJ": source["cycle"] / 2, "source_ohm": source["source"],
                     "delay_us": 1.5},
        "fixed": {"mask": 6, "voltage_V": 2.2},
        "period_us": 10000,
    }
