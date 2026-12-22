"""Check the programmable bank ladder against the extracted four-branch frontend."""
import csv
from concurrent.futures import ThreadPoolExecutor
from math import isfinite

import numpy as np

from physical.fast_sweep import out, retarget
from physical.fast_trim import curves, temps, tune
from physical.fast_validate import check
from scripts.bank_sensor import MIN_TAP, MAX_TAP, TAP_MV, guard_mv

CODES = range(MIN_TAP, MAX_TAP + 1)


def characterize(item):
    temp, code = item
    guard = guard_mv(code)
    row = tune((temp, code, "balanced"), guard=guard / 1000)
    return dict(**row, guard_mV=guard)


def validate(row):
    return check(row, seed=813703, guard=row["guard_mV"] / 1000)


def transition(item):
    temp, refs, signal = item
    voltage = np.interp(signal / 1000, curves.sum(axis=1), np.arange(331) * .01)
    return dict(temp_C=temp, signal_mV=signal, **retarget(voltage, references=refs, temp=temp))


def save(name, rows):
    with (out / f"bank_{name}.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def main():
    with ThreadPoolExecutor(max_workers=8) as pool:
        grid = list(pool.map(characterize, [(t, c) for t in temps for c in CODES]))
        save("trim", grid)
        cases = []
        low = MIN_TAP * TAP_MV + guard_mv(MIN_TAP)
        high = MAX_TAP * TAP_MV - guard_mv(MAX_TAP)
        for temp in temps:
            refs = [r["trim_V"] for r in grid if r["temp_C"] == temp]
            if not all(a > b for a, b in zip(refs, refs[1:])):
                raise ValueError(f"nonmonotone reference at {temp} C")
            # Exercise both directions at the two guard edges and in between.
            cases.extend((temp, (refs[-1], refs[0]), x) for x in np.linspace(low, high, 7))
        timing = list(pool.map(transition, cases))
        save("settling", timing)
        independent = [r for batch in pool.map(validate, grid) for r in batch]
        save("validation", independent)

    for r in grid:
        margin = r["guard_mV"]
        if not (r["in_range"] and -margin <= r["low_err_mV"] <= r["high_err_mV"] <= margin):
            raise ValueError(f"reference or ramp outside guard at {r['temp_C']} C, code {r['code']}")
    for r in grid + independent:
        if r["early"] or r["late"]:
            raise ValueError(f"wrong static decision at {r['temp_C']} C, code {r['code']}")
    for r in timing:
        for edge in ("up", "down"):
            delay = r[edge + "_valid_us"]
            if not (r[edge + "_switch"] and r[edge + "_at_32us"] and isfinite(delay) and delay <= 32):
                raise ValueError(f"unsettled {edge} at {r['temp_C']} C, {r['bank_V']} V")
    print("PASS bank references, guard edges and settling")


if __name__ == "__main__":
    main()
