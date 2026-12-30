"""Build conservative descriptors from fresh MCU profiles and GF180 sweeps."""
import argparse
import csv
from math import ceil, sqrt
import subprocess

import numpy as np

from .run import OUT, compile_bench

BIN = .1  # uJ
TAP = .00125  # V
FLOOR = 1.66
CAP = 11.75


def limits(curves, count):
    # Upper bound the sensor drop of *any* allocation below a given budget.
    # Each bank may hold up to one extra bin beyond its rounded-down energy.
    best = np.zeros(count)
    for curve in curves.T:
        high = [curve[min(len(curve)-1, ceil(100*(sqrt(FLOOR**2+2*(j+1)*BIN/CAP)-1.5)))]
                for j in range(count)]
        best = np.array([max(high[j]+best[i-j] for j in range(i+1))
                         for i in range(count)])
    return best


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--switched", action="store_true")
    parser.add_argument("--fast",action="store_true")
    parser.add_argument("--pulse",action="store_true")
    parser.add_argument("--staged", action="store_true", help="check per-task admission with the staged header")
    parser.add_argument("--shaped", action="store_true", help="use the slew-controlled header")
    parser.add_argument("--routed", metavar="DIR", help="use the routed four-bank controller")
    args=parser.parse_args()
    args.staged |= bool(args.routed) or args.shaped
    args.pulse |= args.staged
    args.fast |= args.pulse
    switched=args.switched or args.fast
    folder="pulse" if args.pulse else "fast" if args.fast else "route"
    curves = (np.loadtxt(f"build/{folder}/sc_startup.txt")[150:] if switched else
              np.loadtxt("build/analog/branches.txt"))
    assert (np.diff(curves,axis=0)>0).all()
    with (OUT/"profiles.csv").open() as f:
        tasks = list(csv.DictReader(f))
    assert len(tasks)==14 and curves.shape==(181,4)
    if args.pulse:
        from scripts.pulse_bounds import BIN as step, CUTOFF, PEAK_UW, limits as envelope, tap
        if any(float(t["peak_uW"]) > PEAK_UW for t in tasks):
            raise ValueError("MCU peak exceeds the calibrated branch current budget")
        np.savetxt(OUT/"pulse_cutoff.txt", CUTOFF, fmt="%.17g")
    else:
        step, envelope = BIN, limits
    if args.staged:
        from scripts import bank_sensor
        from scripts.banks import BankConfig, prefix_uj
        design = BankConfig.partition(esr_ohm=(2., 4.5, 9.5, 18.5))
        prefix = prefix_uj("shaped" if args.shaped else "staged")
        loads = [float(t["energy_uJ"]) - .25 + prefix for t in tasks]
        # closed_tb uses isolated converters with proportional load sharing.
        _, ladder, codes = bank_sensor.calibrate(
            design, loads, bank_sensor.curves("build/pulse/sc_startup.txt"), shared=False)
        assert ladder == bank_sensor.TAP_MV
        dest = "staged.txt"
    else:
        budgets = [ceil((1.10*float(t["energy_uJ"])+.15)/step) for t in tasks]
        bounds = envelope(curves,max(budgets))
        codes = [tap(bounds[n-1]) if args.pulse else ceil((bounds[n-1]+.004)/TAP) for n in budgets]
        dest = "pulse.txt" if args.pulse else "fast.txt" if args.fast else "switched.txt" if switched else "closed.txt"
    with (OUT/dest).open("w") as f:
        for task,code in zip(tasks,codes,strict=True):
            if not 0 < code <= (33 if args.pulse else 63):
                raise ValueError(f"No safe tap for {task['name']}")
            print(task["id"], code, task["cycles"], task["result"], file=f)
    if switched:
        np.savetxt(f"build/{folder}/sc_branches.txt",curves,fmt="%.12g")
    flags=["-DFAST_PORT"] if args.fast else []
    if args.pulse:
        flags.append("-DPULSE_PORT")
    if args.staged:
        flags.extend(["-DSTAGED", "-DBANK_WINDOW", f"-DHEADER_UJ={prefix:.9f}"])
    if args.routed:
        flags.extend(["-DBANK_POST", f"{args.routed}/cells.v", "physical/icg.sv", f"{args.routed}/routed.v"])
    compile_bench("closed_tb",flags)
    flags=["+switched"] if switched else []
    for args in (flags, [*flags,"+interrupt"]):
        subprocess.run(["vvp", OUT/"closed_tb", *args], check=True)


if __name__ == "__main__":
    main()
