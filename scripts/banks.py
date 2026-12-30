"""Sweep storage configurations with the PULSE RTL and a behavioral comparator."""
import argparse
from contextlib import nullcontext
import csv
from dataclasses import dataclass
from itertools import product
from math import fsum, isfinite
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .bank_sensor import calibrate, curves

ROOT = Path(__file__).resolve().parents[1]
STARTUPS = ("standard", "staged", "shaped")


def header_mw():
    ticks = tuple(int(x) / 10 for x in (ROOT / "sim/header.inc").read_text().split(","))
    if len(ticks) != 48 or not all(0 < x <= 7.8 for x in ticks):
        raise ValueError("invalid header power envelope")
    return ticks


def prefix_uj(startup):
    if startup == "shaped":
        return fsum(header_mw()) / 8000
    return {"standard": .25, "staged": .018}[startup]


TRACE_HEADER = ("time_us", "solar_uW", "rf_uW", "kinetic_uW", "thermal_uW")


@dataclass(frozen=True)
class BankConfig:
    """Branch capacitances in uF and effective series resistances in ohms."""

    caps_uf: tuple[float, ...]
    esr_ohm: tuple[float, ...] | float = (2.0,)

    def __post_init__(self):
        caps = tuple(self.caps_uf)
        esr = self.esr_ohm
        esr = (esr,) if isinstance(esr, (int, float)) else tuple(esr)
        if not 1 <= len(caps) <= 8:
            raise ValueError("select 1 to 8 banks")
        if len(esr) == 1:
            esr *= len(caps)
        if len(esr) != len(caps):
            raise ValueError("supply one resistance or one per bank")
        if not all(isfinite(x) and x > 0 for x in caps + esr):
            raise ValueError("capacitance and resistance must be finite and positive")
        object.__setattr__(self, "caps_uf", caps)
        object.__setattr__(self, "esr_ohm", esr)

    @classmethod
    def partition(cls, banks=4, total_uf=47.0, heterogeneity=None, esr_ohm=(2.0,)):
        """Assign share H to bank 0 and divide the rest equally. Default to equal banks."""
        if type(banks) is not int or not 1 <= banks <= 8:
            raise ValueError("select 1 to 8 banks")
        h = heterogeneity
        if h is None or h == 1 / banks:
            caps = (total_uf / banks,) * banks
        elif banks > 1 and 1 / banks < h < 1:
            caps = (total_uf * h,) + (total_uf * (1 - h) / (banks - 1),) * (banks - 1)
        else:
            raise ValueError("require 1/N <= H < 1 (H = 1 for one bank)")
        return cls(caps, esr_ohm)


def _window(path, out):
    """Validate one 3 s source window, or make a deterministic four-source stimulus."""
    if path is None:
        levels = [(360, 120, 40, 240), (80, 280, 0, 220),
                  (0, 100, 480, 210), (500, 0, 60, 230)]
        rows = [(i * 10000, *levels[(i // 25) % len(levels)]) for i in range(300)]
    else:
        with Path(path).open(newline="") as f:
            reader = csv.reader(f)
            if tuple(next(reader, ())) != TRACE_HEADER:
                raise ValueError("expected " + ",".join(TRACE_HEADER))
            rows = [tuple(map(float, row)) for row in reader]
        if len(rows) != 300 or any(len(r) != 5 or r[0] != i * 10000 or
                                   not all(isfinite(x) and x >= 0 for x in r[1:])
                                   for i, r in enumerate(rows)):
            raise ValueError("expected 300 nonnegative source samples at 10 ms intervals from 0")
    with (out / "trace.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(TRACE_HEADER)
        writer.writerows(rows)


def _images(firmware, out, *, limit=7800):
    if firmware is None:
        # One 1 ms load at 4 mW, plus the simulator's standard 0.25 uJ wake-up.
        (out / "load.csv").write_text("cycles,uW\n8000,4000\n")
        return ["synthetic"], ["load.csv 4.25 8000"]
    folder = Path(firmware)
    with (folder / "profiles.csv").open(newline="") as f:
        profiles = list(csv.DictReader(f))
    if [int(r["id"]) for r in profiles] != list(range(1, 15)):
        raise ValueError("expected firmware profiles for task IDs 1 through 14")
    images = []
    for row in profiles:
        name = row["name"]
        if not name.isidentifier():
            raise ValueError("invalid firmware task name")
        energy, cycles = float(row["energy_uJ"]), int(row["cycles"])
        if not isfinite(energy) or energy <= .25 or cycles <= 0 or not 0 < int(row["peak_uW"]) <= limit:
            raise ValueError(f"unsupported firmware profile for {name}")
        wave = folder / "waves" / f"{name}.csv"
        dest = out / f"task{row['id']}.csv"
        with wave.open(newline="") as f:
            samples = csv.reader(f)
            if next(samples, None) != ["cycles", "uW"]:
                raise ValueError(f"invalid waveform header for {name}")
            pulses = [tuple(map(int, r)) for r in samples]
        if (not 0 < len(pulses) <= 200000 or any(c <= 0 or not 0 < p <= limit for c, p in pulses)
                or sum(c for c, _ in pulses) != cycles
                or max(p for _, p in pulses) != int(row["peak_uW"])
                or abs(.25 + sum(c*p for c, p in pulses) / 8e6 - energy) >= 1e-8):
            raise ValueError(f"waveform does not match the profile for {name}")
        dest.write_bytes(wave.read_bytes())
        images.append(f"{dest.name} {energy} {cycles}")
    names = [p["name"] for p in profiles]
    if len({s.casefold() for s in names}) != len(names):
        raise ValueError("firmware task names must be unique")
    return names, images


def _run(command, data=""):
    # Native Windows Python can drive the same Linux build through WSL.
    if os.name == "nt":
        command = ["wsl.exe", "--exec", *command]
    process = subprocess.run(command, cwd=ROOT, input=data, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
    if process.returncode:
        raise RuntimeError(f"{command[0]} failed\n{process.stderr.strip() or process.stdout.strip()}")
    return process.stdout


def sweep(configs, *, trace=None, firmware=None, task=None, band=.04, step_us=25,
          transfer=None, startup="standard", platform=None, peak_uw=7800):
    """Run independent cold starts and return one metrics dictionary per BankConfig."""
    configs = list(configs)
    counts = sorted({len(c.caps_uf) for c in configs})
    if not counts:
        raise ValueError("provide at least one bank configuration")
    if not 0 <= band <= .1 or not .125 <= step_us <= 50:
        raise ValueError("require 0 <= band <= 0.1 and 0.125 <= step_us <= 50")
    if task and not firmware:
        raise ValueError("--task requires --firmware")
    if startup not in STARTUPS:
        raise ValueError("unknown startup model")
    table = curves(transfer)
    build = ROOT / "build" / "banks"
    build.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=build) as tmp:
        folder = Path(tmp)
        prefix = folder.relative_to(ROOT).as_posix()
        _window(trace, folder)
        names, files = _images(firmware, folder, limit=peak_uw)
        images = [f"{prefix}/{row}" for row in files]
        # The original profile includes a fixed 250 nJ rail prefix. The
        # recorded 8 MHz waveform already contains reset and trampoline.
        loads = [float(row.split()[1]) - (.25 - prefix_uj(startup))
                 for row in files]
        mixed = bool(firmware and not task)
        ids = [0 if mixed else 1]
        if task:
            selected = [name.casefold() for name in names]
            if task.casefold() == "suite":
                ids = range(1, 13)
            elif task.casefold() in selected:
                ids = [selected.index(task.casefold()) + 1]
            else:
                raise ValueError("choose suite or one of " + ", ".join(names))
        _run(["make", "-s", *(f"build/banks/{n}/Vsubstrate" for n in counts)])
        rows = []
        for c in configs:
            n = len(c.caps_uf)
            params = [f"{cap} {r}" for cap, r in zip(c.caps_uf, c.esr_ohm)]
            sensor, step, taps = calibrate(c, loads, table, mixed=mixed, peak=max(.0078,peak_uw*1e-6))
            ladder = [" ".join(map(str, v)) for v in zip(*sensor)]
            for idx in ids:
                codes = [taps[idx-1]] if idx else taps
                data = "\n".join([f"{n} {len(images)} {idx} {band} {step_us} {STARTUPS.index(startup)}", *params,
                                  f"{prefix}/trace.csv", *images, str(step), *ladder,
                                  " ".join(map(str, codes))]) + "\n"
                mode = "--banks"
                if platform:
                    mode = "--banks-characterized"
                    path = platform["isolated"]
                    switches = (platform["auxiliary"]["cycle_pJ"], path["source_ohm"], path["toggle_pJ"])
                    data = " ".join(map(str, switches)) + "\n" + data
                try:
                    stdout = _run([f"build/banks/{n}/Vsubstrate", mode], data)
                except RuntimeError as exc:
                    raise RuntimeError(f"{c}: {exc}") from exc
                record, = csv.DictReader(stdout.splitlines())
                metrics = {k: float(v) if "." in v else int(v) for k, v in record.items()}
                metrics["in_flight"] = metrics["grants"] - metrics["completed"] - metrics["aborted"]
                if not metrics["grants"]:
                    metrics.update(first_us=None, min_bus_V=None, min_reserve_uJ=None)
                total = fsum(c.caps_uf)
                rows.append(dict(banks=n, total_uF=total, H=max(c.caps_uf) / total,
                                 caps_uF=" ".join(map(str, c.caps_uf)),
                                 esr_ohm=" ".join(map(str, c.esr_ohm)),
                                 trace=Path(trace).name if trace else "synthetic",
                                 workload=names[idx-1] if idx else "mixed",
                                 sensor=Path(transfer).name if transfer else "fit",
                                 taps=" ".join(map(str, codes)), tap_step_mV=step,
                                 band=band, step_us=step_us, startup=startup,
                                 tasks_per_J=(metrics["completed"] * 1e6 / metrics["terminal_uJ"]
                                              if metrics["terminal_uJ"] else None),
                                 tasks_per_s=metrics["completed"] / 3, **metrics))
    return rows


def simulate(config, **kwargs):
    """Run one configuration with optional trace and firmware paths."""
    rows = sweep([config], **kwargs)
    if len(rows) != 1:
        raise ValueError("use sweep() for a task suite")
    return rows[0]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--banks", nargs="+", type=int, help="bank counts, 1 to 8 (default 4)")
    group.add_argument("--caps-uf", nargs="+", type=float, help="explicit capacitance per bank")
    parser.add_argument("--total-uf", nargs="+", type=float, help="total capacitances (default 47)")
    parser.add_argument("--heterogeneity", nargs="+", type=float, help="largest bank fractions H")
    parser.add_argument("--esr-ohm", nargs="+", type=float, default=[2.0],
                        help="series resistance, one value or one per bank (default 2)")
    parser.add_argument("--trace", type=Path, help="300 samples at 10 ms from zero, CSV header " +
                        ",".join(TRACE_HEADER))
    parser.add_argument("--firmware", type=Path, help="directory with profiles.csv and waves/")
    parser.add_argument("--task", help="one recurring firmware task or suite for 12 separate runs")
    parser.add_argument("--startup", choices=STARTUPS, default="standard",
                        help="original rail, two-stage gate, or slew-controlled gate")
    parser.add_argument("--transfer", type=Path, help="use sc_startup.txt from make pulse-analog")
    parser.add_argument("--band", type=float, default=.04, help="route hysteresis half-width (0 to .1)")
    parser.add_argument("--step-us", type=float, default=25, help="idle step in us (default 25)")
    parser.add_argument("--output", type=Path, help="CSV destination (default stdout)")
    args = parser.parse_args(argv)
    try:
        if args.caps_uf:
            if args.total_uf or args.heterogeneity:
                parser.error("--caps-uf already specifies total capacitance and partition")
            configs = [BankConfig(args.caps_uf, args.esr_ohm)]
        else:
            configs = [BankConfig.partition(n, c, h, args.esr_ohm) for n, c, h in
                       product(args.banks or [4], args.total_uf or [47.0], args.heterogeneity or [None])]
        rows = sweep(configs, trace=args.trace, firmware=args.firmware, task=args.task,
                     band=args.band, step_us=args.step_us, transfer=args.transfer, startup=args.startup)
        fields = list(max(rows, key=lambda row: row["banks"]))
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
        with (args.output.open("w", newline="") if args.output else nullcontext(sys.stdout)) as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
