"""Edge-side calibration for a bank array. Units are uF, ohm, V, mV and uJ."""
from functools import lru_cache
from math import fsum, isfinite
from pathlib import Path

GRID = tuple((i / 100) ** 2 for i in range(331))
TAP_MV = 1.25
MIN_TAP, MAX_TAP = 5, 33  # range exercised by the PULSE trim flow


def guard_mv(code):
    """Input-referred margin for the temperature-trimmed PULSE ladder."""
    if not MIN_TAP <= code <= MAX_TAP:
        raise ValueError("tap outside the calibrated range")
    return max(2., .20 * code)


def safe_mv(code):
    return TAP_MV * code - guard_mv(code)


def fit(v2):
    """Nominal fit to mean GF180 single-branch drop, relative to 1.5 V."""
    # Least squares on all 331 samples from physical/extracted.py. Subtract
    # the constant term so the zero is at the same bias as the extracted table.
    x = v2 - 2.25
    return x * (4.73918669 + x * (1.06999761 + x * (.0487120023 +
                x * (-.00935254221 + x * .000415077507))))


def curves(path=None):
    if path is None:
        return (tuple(map(fit, GRID)),) * 4
    rows = [tuple(1000 * float(v) for v in line.split()) for line in
            Path(path).read_text().splitlines()]
    if len(rows) != 331 or any(len(r) != 4 or not all(map(isfinite, r)) for r in rows):
        raise ValueError("expected 331 rows of four extracted branch drops in volts")
    return tuple(zip(*rows))


def interpolate(curve, v2):
    k = min(329, int(100 * v2 ** .5))
    t = (v2 - GRID[k]) / (GRID[k + 1] - GRID[k])
    return curve[k] + t * (curve[k + 1] - curve[k])


def _envelope(caps, floors, curves):
    n = len(caps)
    branches = [(cap, floor, .5 * cap * (GRID[-1] - floor), curve)
                for cap, floor, curve in zip(caps, floors, curves)]
    # Above each ESR cutoff the drop is convex in usable energy. Below it
    # the largest possible drop is at the cutoff. A maximum at fixed total
    # energy therefore has at most one partially filled branch. Enumerate
    # the full ones offline, never during a dispatch.
    base = [interpolate(curve, floor) for _, floor, _, curve in branches]

    @lru_cache(None)
    def upper(budget):
        best = sum(base)
        for mask in range(1 << n):
            available, signal = budget, 0.
            for i, (_, _, capacity, curve) in enumerate(branches):
                full = (mask >> i) & 1
                if full:
                    available -= capacity
                signal += curve[-1] if full else base[i]
            if available < 0:
                continue
            best = max(best, signal)
            for i, (cap, floor, capacity, curve) in enumerate(branches):
                if not mask & (1 << i):
                    v2 = min(GRID[-1], floor + 2 * min(available, capacity) / cap)
                    best = max(best, signal + interpolate(curve, v2) - base[i])
        return best

    return upper


def calibrate(config, loads, transfer, *, mixed=False, shared=True, peak=.0078):
    """Return weighted branch curves, ladder step and one code per descriptor."""
    n = len(config.caps_uf)
    if n != 4:
        # Replicate the nominal unit cell. Width is fixed by branch capacitance.
        transfer = (tuple(fsum(v) / 4 for v in zip(*transfer)),) * n
    branches = []
    for cap, curve in zip(config.caps_uf, transfer):
        slope = [(curve[j+1] - curve[j]) / (GRID[j+1] - GRID[j])
                 for j in range(150, 330)]
        if (min(slope) <= 0 or any(a > b for a, b in zip(slope, slope[1:]))
                or max(curve[:150]) > curve[150]):
            raise ValueError("calibration requires increasing convex drop vs V² above 1.5 V")
        current = tuple(v * cap / 11.75 for v in curve)
        branches.append(current)

    # Include the commit and the next page fetch in the last descriptor.
    # Ties use the same stable ascending order as the RTL replay host.
    costs = list(loads)
    if mixed:
        for page in (range(8), range(8, len(costs))):
            last = max(page, key=lambda i: (costs[i], i))
            for i in page:
                costs[i] += .04 + (.19 if i == last else 0)
    budgets = [1.10 * (energy + .15) + .002 for energy in costs]
    floors = [min(3.3, 1.56 + r * peak / 1.55) ** 2 for r in config.esr_ohm]
    isolated = _envelope(config.caps_uf, floors, branches)
    bounds = [isolated(b) for b in budgets]
    if shared:
        # At the minimum bus, f = 1.55 V + isolation drop. For v > f,
        # C(v²-f²)/2 <= CR v(v-f)/R. Sum over conducting branches.
        # At loss of peak support at most max(CR)*P_peak remains above f.
        # Either certificate suffices, including on heterogeneous arrays.
        pooled = _envelope(config.caps_uf, [1.56**2] * n, branches)
        loss = peak * max(c*r for c, r in zip(config.caps_uf, config.esr_ohm))
        bounds = [min(a, pooled(b + loss)) for a, b in zip(bounds, budgets)]
    # Keep the nominal ladder unless a different storage organization needs
    # less TIA gain to fit the profiled task set. Leave a full tap at the top.
    scale = max(1., max(bounds) / safe_mv(MAX_TAP - 1))
    ladder = range(MIN_TAP, MAX_TAP + 1)
    codes = [next(c for c in ladder if safe_mv(c) * scale >= bound) for bound in bounds]
    return tuple(branches), TAP_MV * scale, codes
