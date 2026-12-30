"""Replay the frozen 14-task workload. Run from the repository root."""

import csv
import json
import subprocess
from math import log, sqrt
from pathlib import Path
from statistics import mean

OUT = Path("build")
INPUT = Path("inputs")
WINDOWS = (29.5, 89.5, 149.5)
METHODS = ("Hades", "HadesSingle", "ReadyChain", "ReadyIRQ", "CheckedIRQ", "Polling",
           "FixedThreshold", "Isolated")
CPU = {"ReadyChain", "ReadyIRQ", "CheckedIRQ", "Polling", "FixedThreshold"}


def read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def write(name, rows):
    with (OUT / name).open("w", newline="") as stream:
        table = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        table.writeheader()
        for r in rows:
            table.writerow({k: round(v, 9) if isinstance(v, float) else v for k, v in r.items()})


def storage(mask):
    # Fixed total capacitance. Equal RC makes the selected parallel group
    # reducible to one voltage state under an initially discharged rail.
    conductance = [1 / r for r in (18.5, 9.5, 4.5, 2.0)]
    connected = sum(g for i, g in enumerate(conductance) if mask & (1 << i))
    return 47 * connected / sum(conductance), 1 / connected


def equivalent_source():
    """Approximate the selection window by one Thevenin source."""
    trace = read(INPUT / f"traces/{WINDOWS[0]}.csv")
    ports = ("solar", "rf", "kinetic", "thermal")
    power = [sum(float(row[p + "_uW"]) for row in trace) * 1e-6 / len(trace) for p in ports]
    voc = (3.70, 3.50, 3.25, 3.40)
    conductance = sum(p / u**2 for p, u in zip(power, voc))
    return conductance, sum(p / u for p, u in zip(power, voc)) / conductance


def chain(page, low):
    """Partition one FIFO page into singles and adjacent pairs.

    Work backwards from the last job in each candidate chain. Require the
    current tap to cover a cold launch and leave the next tap ready even
    with no intake. A fresh comparator sample still gates every launch.
    Limit lookahead to one successor to bound head-of-line blocking.
    """
    taps = read(INPUT / "sensor/edges.csv")
    _, voc = equivalent_source()
    cap, r = storage(int(low[page[0]["name"]]["mask"]))
    best = {len(page): (0, [])}
    for end in reversed(range(1, len(page) + 1)):
        future, tail = best[end]
        group, load, next_trip = [], 0, 0
        for i in reversed(range(max(0, end - 2), end)):
            task = page[i]
            base = low[task["name"]]
            job = float(task["energy_uJ"])
            keep = bool(group)
            # Allow 80 nJ for commit, switching, IRQ and the reset interval.
            floor = float(base["required_V"])
            if keep:
                # Keep BUS at least 1 mV beyond the next rising trip even
                # under peak reset current, as in the retarget simulation.
                held = next_trip + .001 + .0078 * r / 1.55
                floor = max(floor, sqrt(held**2 + 2 * (job + .08) / cap))
            tap = next((t for t in taps if float(t["fall_V"]) >= floor + .0004 * r), None)
            if tap is None:
                break
            next_trip = float(tap["rise_V"])
            group.insert(0, (int(tap["code"]), next_trip, int(keep)))
            load += job + .04 - (.25 - .0039 - 38.010e-6 * 8.25 if keep else 0)
            after = sqrt(next_trip**2 - 2 * load / cap)
            score = future + log((voc - after) / (voc - next_trip))
            if i not in best or score < best[i][0]:
                best[i] = score, group + tail
    return best[0][1]


def controls(method, platform, service):
    """Convert the measured input table to the solver's microjoules and us."""

    def cost(*names):
        energy = sum(float(service[k]["energy_uJ"]) for k in names)
        delay = sum(int(service[k]["cycles"]) / 8 for k in names)
        return energy, delay

    gate = platform["auxiliary"]["cycle_pJ"] * 1e-6
    wake = platform["auxiliary"]["wake_us"]
    standby = scan = remap = toggle = link = 0
    setup = hit = miss = (0, 0)
    if method == "Isolated":
        cfg = platform["isolated"]
        standby = cfg["logic_uW"] + cfg["matrix_nW"] / 1000
        scan = cfg["arm_pJ"] * 1e-6
        remap = cfg["remap_pJ"] * 1e-6
        toggle = cfg["toggle_pJ"] * 1e-6
        link = cfg["source_ohm"]
        wake += cfg["delay_us"]
    elif method in ("Hades", "HadesSingle"):
        cfg = platform["controller"]
        sensor = read(INPUT / "sensor/summary.csv")[0]
        standby = (cfg["support_nW"] + float(sensor["peak_nW"])) / 1000
        scan = cfg["handoff_pJ"] * 1e-6
        wake += (float(sensor["up_ns"]) + cfg["grant_ns"]) / 1000
        if method == "Hades":
            # Allow an extra control event and 10 nW for the rail hold register.
            standby += .010
            gate += scan
    elif method == "FixedThreshold":
        setup = cost("mask_program")
    elif method in ("ReadyIRQ", "ReadyChain"):
        setup, hit = cost("mask_program"), cost("ready_irq")
    else:
        setup = cost("mask_program", "checked_setup")
        hit = cost("checked_irq")
        if method == "Polling":
            energy, delay = cost("checked_reject")
            miss = energy + gate, delay + wake
    return (standby, scan, remap, toggle, link), (gate, wake, *setup, *hit, *miss)


def frames(method, tasks):
    """Build one-shot FIFO descriptors in the fixed page order."""
    low = {r["task"]: r for r in read(INPUT / "sensor/selected.csv")}
    banks = {r["task"]: r for r in read(INPUT / "banks/profiles.csv")}
    for page in (tasks[:8], tasks[8:]):
        page = sorted(page, key=lambda t: float(t["energy_uJ"]))
        plan = chain(page, low) if method in ("Hades", "ReadyChain") else None
        for i, task in enumerate(page):
            name = task["name"]
            keep = 0
            if method == "Isolated":
                r = banks[name]
                profile, code = int(r["profile"]), int(r["tap"])
                trip, weights = 0, r["weights"].split()
            else:
                r = low[name]
                profile, code = int(r["mask"]), int(r["code"])
                trip, weights = r["trip_V"], [0] * 4
                if plan:
                    code, trip, keep = plan[i]
            # Priority 2, timeliness 1, live, one shot, hold on rejection.
            word = (int(task["id"]) << 20) | 0x90008 | (profile << 10) | (code << 4) | keep
            yield [f"{word:06x}", trip, *weights]


def workload(tasks):
    lines = [str(INPUT / f"traces/{w}.csv") for w in WINDOWS]
    for t in tasks:
        lines.append(f"inputs/mcu/waves/{t['name']}.csv {t['energy_uJ']} {t['cycles']}")
    return lines


def replay(tasks):
    platform = json.loads((INPUT / "platform.json").read_text())
    service = {r["name"]: r for r in read(INPUT / "mcu/service.csv")}
    lines = workload(tasks)

    metadata = []
    for method in METHODS:
        isolated = method == "Isolated"
        power, timing = controls(method, platform, service)
        top = platform["fixed"]["voltage_V"] if method == "FixedThreshold" else 0
        period = platform["period_us"] if method == "Polling" else 0
        group = storage(platform["fixed"]["mask"] if top else platform["controller"]["mask"])
        table = list(frames(method, tasks))
        if method == "Hades":
            (OUT / "program.hex").write_text("".join(r[0] + "\n" for r in table))
        for i, window in enumerate(WINDOWS):
            for step in (25, 50):
                capture = step == 25 and method in ("Hades", "Isolated")
                config = [
                    i,
                    int(isolated),
                    int(method in CPU),
                    int(capture),
                    *group,
                    step,
                    period,
                    *power,
                    top,
                    *timing,
                ]
                lines.append(" ".join(map(str, config)))
                lines.extend(" ".join(map(str, r)) for r in table)
                metadata.append(dict(method=method, window=window, step_us=step))

    cmd = [OUT / "replay", OUT / "events.txt", OUT / "routes.txt"]
    run = subprocess.run(
        cmd, input="\n".join(lines) + "\n", text=True, stdout=subprocess.PIPE, check=True
    )
    results = []
    for case, row in zip(metadata, csv.DictReader(run.stdout.splitlines()), strict=True):
        results.append({**case, **{k: float(x) if "." in x else int(x) for k, x in row.items()}})
    write("runs.csv", results)
    return results


def summarize(tasks, results):
    summary, counts = [], []
    for method in METHODS:
        block = [
            r
            for r in results
            if r["method"] == method and r["step_us"] == 25 and r["window"] != WINDOWS[0]
        ]

        def total(key):
            return sum(r[key] for r in block)

        n = total("completed")
        work = 0
        for t in tasks:
            num = total("job" + t["id"])
            work += num * float(t["energy_uJ"])
            counts.append(dict(method=method, task=t["name"], completed=num))
        admission = total("controller_uJ") + total("service_uJ")
        wait = sum(r["completed"] * r["mean_wait_us"] for r in block) / n
        summary.append(
            dict(
                method=method,
                completed=n,
                reused=total("reused"),
                rounds=total("rounds"),
                completed_work_uJ=work,
                tasks_per_J=1e6 * n / total("terminal_uJ"),
                tasks_per_trace_J=1e6 * n / total("trace_uJ"),
                first_ms=mean(r["first_us"] for r in block) / 1000,
                mean_wait_ms=wait / 1000,
                max_wait_ms=max(r["max_wait_us"] for r in block) / 1000,
                admission_nJ=1000 * admission / n,
                writes=total("writes"),
                page_reads=total("page_reads"),
                nvm_uJ=total("fram_uJ"),
                overhead_nJ=1000 * (admission + total("fram_uJ")) / n,
                min_bus_V=min(r["min_bus_V"] for r in block),
            )
        )
    write("summary.csv", summary)
    write("tasks.csv", counts)
    print("Held-out windows     Jobs    Rounds     Wait (ms)   Overhead (nJ/job)")
    for r in summary:
        print(
            f"{r['method']:18} {r['completed']:6} {r['rounds']:9} "
            f"{r['mean_wait_ms']:13.2f} {r['overhead_nJ']:19.2f}"
        )


if __name__ == "__main__":
    tasks = read(INPUT / "mcu/profiles.csv")
    summarize(tasks, replay(tasks))
