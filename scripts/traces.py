"""Rebuild a synchronized power window from the inputs used by plotTrace.m."""

import argparse
import csv
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from scipy.signal import bilinear, butter, lfilter

BIN = 0.010  # s


def average(t, power, edges):
    """Integrate a left-held signal over bins, including partial samples."""
    if t[0] > edges[0] or t[-1] < edges[-1] or np.any(np.diff(t) <= 0):
        raise ValueError("missing coverage or nonmonotonic timestamps")
    first = np.searchsorted(t, edges[0], side="right") - 1
    last = np.searchsorted(t, edges[-1])
    t, power = t[first : last + 1], power[first:last]
    if not np.all(np.isfinite(power)) or np.any(power < 0):
        raise ValueError("invalid sample in window")
    integral = np.r_[0, np.cumsum(power * np.diff(t))]
    values = np.diff(np.interp(edges, t, integral)) / BIN
    # A direct sum of the clipped sample intervals provides an energy check.
    expected = power @ np.diff(np.clip(t, edges[0], edges[-1]))
    np.testing.assert_allclose(values.sum() * BIN, expected, rtol=1e-10, atol=1e-10)
    return values


def kinetic(root, stop, *, gravity=1.0):
    # Filter the entire prefix to preserve the state before the window.
    data = np.loadtxt(
        root / "kinetic_M2_day2.csv", delimiter=",", max_rows=int(np.ceil(stop * 100)) + 3
    )
    t, xyz = data[:, 0], data[:, 1:]
    np.testing.assert_allclose(np.diff(t), BIN, atol=1e-8)
    magnitude = np.linalg.norm(xyz, axis=1) * gravity
    a = lfilter(*butter(3, 0.1, "high", fs=100), magnitude)
    z = lfilter(*bilinear([1], [1, 0.0055 / 0.001, 0.17 / 0.001], fs=100), a)
    speed = np.diff(np.clip(z, -0.010, 0.010)) / BIN
    return t[:-1], 0.0055 * speed**2 * 1e6


def thermal(root, stop):
    h5 = root / "TP001_env1.h5"
    if h5.exists():
        import h5py
        with h5py.File(h5, "r") as f:
            group = f["TP001_env1"]
            assert group["block0_items"][1] == b"teg_mpp_uw"
            stamp = group["axis1"][:1024]
            t = (stamp - stamp[0]) / 1e9
            n = np.searchsorted(t, stop) + 1
            if n > len(t) or np.max(np.diff(t[:n])) > 1:
                raise ValueError("insufficient thermal coverage")
            power = group["block0_values"][:n, 1]
            power[group["block1_values"][:n].any(axis=1)] = np.nan
            return t[:n], power
    samples = []
    with (root / "TP001_env1_computed_combined.csv").open() as f:
        rows = csv.reader(f)
        next(rows)
        for row in rows:
            if not samples:
                origin = int(row[0])
            t = (int(row[0]) - origin) / 1e9
            value = float(row[2]) if row[6:8] == ["0", "0"] and row[2] else np.nan
            samples.append((t, value))
            if t >= stop:
                break
    a = np.asarray(samples)
    if np.max(np.diff(a[:, 0])) > 1.0:
        raise ValueError("thermal gap exceeds 1 second")
    return a.T


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--start", type=float, default=89.5, help="relative seconds")
    parser.add_argument("--seconds", type=float, default=1.0)
    parser.add_argument("--solar-offset", type=float, default=28800, help="Setup B seconds")
    parser.add_argument("--output", type=Path, default=Path("build/window.csv"))
    args = parser.parse_args()
    if args.seconds <= 0 or any(
        abs(x * 100 - round(x * 100)) > 1e-7 for x in [args.start, args.seconds]
    ):
        parser.error("use a positive duration and multiples of 10 ms")
    edges = (round(args.start * 100) + np.arange(round(args.seconds * 100) + 1)) / 100
    stop = edges[-1]
    if args.start < 0.01 or stop > 312.94:
        parser.error("choose an interval inside the common [0.01, 312.94] s support")
    solar = loadmat(args.root / "setupb_merged_2010_11_3_2010_11_24.mat")[
        "SetupB_merged_2010_11_3_2010_11_24"
    ]
    rf = np.loadtxt(args.root / "rf-obstruction.trace", skiprows=1)
    sources = {
        "solar": (solar[:, 0] - args.solar_offset, solar[:, 1] * 1000),
        "rf": (rf[:, 0], np.maximum(rf[:, 1] * 1000 - 30, 0)),
        "kinetic": kinetic(args.root, stop),
        "thermal": thermal(args.root, stop),
    }
    print(f"Aligned [{args.start}, {stop}) s, solar offset {args.solar_offset} s")
    columns = [np.arange(len(edges) - 1) * 10000]
    for name, (time, power) in sources.items():
        values = average(time, power, edges)
        print(f"{name:8} {values.mean():9.4f} uW mean, {values.sum() * BIN:9.4f} uJ")
        columns.append(values)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    np.savetxt(
        args.output,
        np.column_stack(columns),
        delimiter=",",
        fmt=["%d"] + ["%.6f"] * 4,
        header="time_us,solar_uW,rf_uW,kinetic_uW,thermal_uW",
        comments="",
    )


if __name__ == "__main__":
    main()
