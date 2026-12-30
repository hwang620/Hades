"""Derive safe task thresholds without sampling a trace or a task completion."""

from bisect import bisect_right
from math import ceil, sqrt
import json

from scripts.replay import INPUT, OUT, read, storage, write

BIN = 0.05  # uJ
WEIGHTS = {0: (4, 4, 4, 4), 13: (5, 5, 5, 1)}


def budget(task):
    # 10% guard, 0.15 uJ platform allowance and 80 nJ service margin.
    return 1.10 * (float(task["energy_uJ"]) + 0.15) + 0.08


def required(task, mask):
    cap, r = storage(mask)
    cutoff = 1.56 + r * float(task["peak_uW"]) * 1e-6 / 1.55
    return sqrt(cutoff**2 + 2 * budget(task) / cap)


def isolated(tasks):
    """Maximize sensed drop over all energy allocations below a safe launch.

    Round each bank's usable energy down to a bin, then evaluate the
    monotone transfer at that bin's upper edge. This overestimates each
    unsafe state's signal. The comparator threshold must exceed this bound.
    """
    data = list(map(float, (INPUT / "banks/transfer.dat").read_text().split()))
    drop, limits = data[:331], [1.30 - v for v in data[331:]]
    assert len(limits) == 64
    for curve in (drop, limits):
        assert all(x < y for x, y in zip(curve, curve[1:]))

    def interpolate(v):
        x = min(330, 100 * v)
        i = min(int(x), 329)
        return drop[i] + (x - i) * (drop[i + 1] - drop[i])

    peak = max(float(t["peak_uW"]) for t in tasks) * 1e-6
    count = max(ceil(budget(t) / BIN) for t in tasks)
    bounds = {}
    for pid, weights in WEIGHTS.items():
        best = [0.0] * count
        for weight, r in zip(weights, (2, 4.5, 9.5, 18.5), strict=True):
            cutoff = 1.56 + r * peak / 1.55
            steps = [
                weight * 0.25 * interpolate(sqrt(cutoff**2 + 2 * (i + 1) * BIN / 11.75))
                for i in range(count)
            ]
            best = [max(steps[j] + best[i - j] for j in range(i + 1)) for i in range(count)]
        bounds[pid] = best
    for task in tasks:
        name = task["name"]
        pid = 0 if name in ("SHA", "JPEG", "ConvTile") else 13
        bound = bounds[pid][ceil(budget(task) / BIN) - 1]
        tap = bisect_right(limits, bound + 0.002)
        assert tap < len(limits)
        yield dict(task=name, profile=pid, tap=tap, weights=" ".join(map(str, WEIGHTS[pid])))


def verify():
    tasks = read(INPUT / "mcu/profiles.csv")
    mask = json.loads((INPUT / "platform.json").read_text())["controller"]["mask"]
    cap, r = storage(mask)
    for file in ("queue.csv", "sensor/selected.csv"):
        for t, row in zip(tasks, read(INPUT / file), strict=True):
            assert t["name"] == row["task"] and int(row["mask"]) == mask
            assert abs(float(row["required_V"]) - required(t, mask)) < 1e-8
            assert abs(float(row["cap_uF"]) - cap) < 1e-8 and float(row["R_ohm"]) == r
            assert float(row["fall_V"]) - 0.0004 * r >= required(t, mask)
    write("certificates.csv", list(isolated(tasks)))
    assert read(OUT / "certificates.csv") == read(INPUT / "banks/profiles.csv")
    print("PASS shared-rail margins and independent-bank certificates for all 14 tasks")


if __name__ == "__main__":
    verify()
