"""Compare the twelve recurring tasks with four independent Hades banks and native baseline storage."""
import argparse
import csv
import json
from math import floor, isclose
from pathlib import Path
from statistics import geometric_mean
from tempfile import TemporaryDirectory

from .banks import ROOT, STARTUPS, BankConfig, _images, _run, _window, prefix_uj, sweep
from .kernels import config
from .replay import read

POLICIES = ("InK", "InKSession", "InKBootOnPass", "InKColdAttempt", "FailureSentinels", "Capybara", "REACT", "CapDYN3Event", "CapDYN4Event", "CapDYN3Poll50", "CapDYN4Poll50")


def baselines(firmware, trace, startup, step_us, platform):
    tasks = read(firmware / "profiles.csv")[:12]
    services = {r["name"]: r for r in read(firmware / "service.csv")}
    with TemporaryDirectory(dir=ROOT / "build") as tmp:
        folder = Path(tmp)
        prefix = folder.relative_to(ROOT).as_posix()
        _window(trace, folder)
        _, files = _images(firmware, folder)
        # The original solver accepts three paths. Use window zero only.
        data = [f"{prefix}/trace.csv"] * 3 + [f"{prefix}/{f}" for f in files]
        keys = []
        for task in tasks:
            if startup != "standard":
                task = dict(task, energy_uJ=float(task["energy_uJ"]) - .25 + prefix_uj(startup))
            for method in POLICIES:
                case, _, _ = config(method, task, services=services)
                if platform:
                    case[12] = platform["auxiliary"]["cycle_pJ"] * 1e-6
                data.append(" ".join(map(str, [0, *case[:5], step_us, *case[5:], 1])))
                keys.append((task["name"], method))
        mode = "--kernels" if startup == "standard" else f"--kernels-{startup}"
        out = _run(["build/replay", mode], "\n".join(data) + "\n")
    return dict(zip(keys, csv.DictReader(out.splitlines()), strict=True))


def compare(traces, firmware, startup, transfer, step_us, platform=None):
    _run(["make", "-s", "build/replay"])
    design = BankConfig.partition(esr_ohm=(2, 4.5, 9.5, 18.5))
    rows = []
    costs = {r["name"]: float(r["energy_uJ"]) - .25 + prefix_uj(startup)
             for r in read(firmware / "profiles.csv")[:12]}
    for trace in traces:
        jobs = sweep([design], trace=trace, firmware=firmware, task="suite",
                     startup=startup, transfer=transfer, step_us=step_us, platform=platform)
        other = baselines(firmware, trace, startup, step_us, platform)
        for job in jobs:
            name = job["workload"]
            for method in ("Hades", *POLICIES):
                r = job if method == "Hades" else other[name, method]
                energy = float(r["terminal_uJ"])
                trace_energy = float(r["trace_uJ"])
                if not isclose(trace_energy, job["trace_uJ"], abs_tol=1e-6, rel_tol=0):
                    raise ValueError("trace energy differs between policies")
                n = int(r["completed"])
                # P_sample = Voc * Isc in this Thevenin model. Even ideal
                # matching delivers at most P_sample/4 at each instant.
                # Allow all of it for the MCU, with zero cold-start losses.
                ceiling = floor((trace_energy / 4 + 1e-6) / costs[name])
                if method == "Hades" and n > ceiling:
                    raise ValueError("completed work exceeds passive input budget")
                if method == "Hades":
                    assert job["grants"] == job["sessions"] and not job["aborted"]
                ledger = {k: float(r[k]) for k in (
                    "charged_uJ", "application_uJ", "service_uJ", "retained_uJ", "platform_uJ",
                    "controller_uJ", "remaining_uJ", "path_loss_uJ", "backup_loss_uJ", "backup_gain_uJ",
                    "poll_pass_uJ", "poll_fail_uJ", "activation_uJ", "aborted_app_uJ", "rail_start_uJ")}
                for field in ("poll_pass", "poll_fail", "poll_skipped", "rail_starts"):
                    ledger[field] = int(r[field])
                rows.append(dict(trace=trace.name if trace else "synthetic",
                                 task=name, startup=startup, method=method,
                                 step_us=step_us, completed=n, trace_uJ=trace_energy, terminal_uJ=energy,
                                 tasks_per_s=n/3, tasks_per_J=n*1e6/energy if energy else None,
                                 grants=r["grants"], aborted=r["aborted"], min_bus_V=r["min_bus_V"],
                                 task_uJ=costs[name], ideal_max_completed=ceiling,
                                 checks=r["checks"], changes=r["changes"], **ledger))
    return rows


def summarize(rows, *, ideal=False, efficiency=False):
    # Sum cold windows within each task before computing paired ratios.
    tasks = sorted({r["task"] for r in rows})
    def totals(method):
        key = "ideal_max_completed" if ideal and method == "Hades" else "completed"
        result = []
        for t in tasks:
            block = [r for r in rows if r["task"] == t and r["method"] == method]
            n = sum(r[key] for r in block)
            energy = sum(r["terminal_uJ"] for r in block)
            result.append(n / energy if efficiency and energy else n)
        return result
    hades = totals("Hades")
    for method in POLICIES:
        other = totals(method)
        ratio = geometric_mean(h / b for h, b in zip(hades, other)) if min(hades+other) > 0 else None
        yield method, ratio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", nargs="+", type=Path, default=[None],
                        help="source windows (default: one synthetic window)")
    parser.add_argument("--firmware", type=Path, default=Path("build/firmware"))
    parser.add_argument("--transfer", type=Path)
    parser.add_argument("--platform", type=Path, help="GF180 switch characterization JSON")
    parser.add_argument("--step-us", type=float, default=25)
    parser.add_argument("--startup", choices=STARTUPS, default="standard")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        platform = json.loads(args.platform.read_text()) if args.platform else None
        rows = compare(args.trace, args.firmware, args.startup, args.transfer, args.step_us, platform)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        print(args.startup, "four equal banks, Hades / method")
        ceilings = dict(summarize(rows, ideal=True))
        efficiencies = dict(summarize(rows, efficiency=True))
        for method, ratio in summarize(rows):
            if ratio is None:
                print(method, "undefined (zero completions)")
            else:
                print(method, f"{ratio:.5f}x throughput, {efficiencies[method]:.5f}x jobs/J (ideal supply limit {ceilings[method]:.5f}x)")
    except (ValueError, KeyError, OSError, RuntimeError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
