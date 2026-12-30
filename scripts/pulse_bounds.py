"""Upper bound on sensor output for any allocation at the given reserve."""
import numpy as np

from firmware.closed import CAP, TAP

BIN = .005  # uJ
# Same branch order and peak-load cutoff as banks_energy in sim/banks.h.
# Reserve the full peak current on each branch, even when several conduct.
PEAK_UW = 7800
CUTOFF = 1.56 + np.array([2., 4.5, 9.5, 18.5]) * (PEAK_UW * 1e-6 / 1.55)


def limits(curves, count):
    # The replay interpolates voltage (not energy) on the extracted 10 mV grid.
    # For each floor-quantized allocation take the next energy bin's upper edge.
    # Below cutoff a branch has zero usable energy but still affects the sensor.
    assert curves.shape == (181, 4) and np.all(np.diff(curves, axis=0) > 0)
    voltage = np.sqrt(CUTOFF[:, None]**2 + (2*BIN/CAP)*np.arange(1, count+1))
    assert voltage.max() <= 3.30
    grid = np.arange(150,331)/100
    best = None
    for branch, curve in zip(voltage, curves.T, strict=True):
        high = np.interp(branch, grid, curve)
        if best is None:
            best = high
        else:
            rev = high[::-1]
            best = np.array([np.max(best[:j]+rev[-j:]) for j in range(1, count+1)])
    # A strict sub-budget state cannot have sum(floor(E_i / BIN)) >= ceil(budget / BIN).
    # Bound floating-point rounding outwards. Keep the characterized TAP range.
    return np.nextafter(best, np.inf)


def tap(bound):
    return max(14, int(np.ceil((bound+.004)/TAP)))
