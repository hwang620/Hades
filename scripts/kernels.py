"""Repeat one application per cold window, matching the papers' aggregation."""

import csv
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
from functools import lru_cache
from math import ceil, sqrt, log
from statistics import geometric_mean

from scripts.certify import budget, required
from scripts.replay import (
    INPUT, OUT, WINDOWS, controls, equivalent_source, read, storage, workload, write,
)

# Policies share charge and execution paths. The numeric keys select the
# corresponding state machines in sim/kernel.h.
POLICIES = {
    "Hades": 1,
    "ReadyIRQ": 2,
    "InK": 3,
    "InKSession": 3,
    "InKBootOnPass": 3,
    "InKColdAttempt": 3,
    "FailureSentinels": 4,
    "Capybara": 5,
    "REACT": 6,
    "CapDYN3Event": 7,
    "CapDYN4Event": 7,
    "CapDYN3Poll50": 7,
    "CapDYN4Poll50": 7,
    "CapybaraBoot": 8,
    "CapybaraFree": 5,
    "InKFree": 3,
    "HadesSingle": 1,
    "ReadyGroup": 2,
    "CapybaraGroup": 5,
    "HadesNoReuse": 1,
    "InKOracle": 3,
    "Hades47": 1,
}
PLATFORM = json.loads((INPUT / "platform.json").read_text()) if (INPUT / "platform.json").exists() else None
COST = {r["name"]: r for r in read(INPUT / "mcu/service.csv")} if (INPUT / "mcu/service.csv").exists() else None
TAPS = read(INPUT / "sensor/edges.csv") if (INPUT / "sensor/edges.csv").exists() else None
BANK = 47 / 4
RETAINED_UW = 38.010


@lru_cache(None)
def certified(energy, peak, grouping, full):
    """Rank feasible descriptors by cold start and recharge time.

    Reserve a full restart for every job. Only the ranking estimate
    amortizes rail startup. No evaluation samples enter this search.
    """
    g, v = equivalent_source()
    choices = []
    limit = max(1, min(15, int(10 / energy))) if grouping else 1
    for quota in range(1, limit + 1):
        group = dict(energy_uJ=energy * quota, peak_uW=peak)
        load = quota * energy - (quota - 1) * (0.25 - 0.0039)
        for mask in range(15 if full else 1, 16):
            c, r = storage(mask)
            threshold = required(group, mask) + 0.0004 * r
            for tap in TAPS:
                if float(tap["fall_V"]) < threshold:
                    continue
                high = float(tap["rise_V"])
                low = sqrt(high**2 - 2 * load / c)
                tau = c * (1 + g * r) / g
                cold = tau * log(v / (v - high))
                recharge = tau * log((v - low) / (v - high))
                jobs = quota * (1 + (3e6 - cold) / recharge)
                choices.append((jobs, quota, mask, int(tap["code"]), c, r, high))
    return max(choices)[1:]


def config(name, task, *, services=None):
    policy = POLICIES[name]
    def cost(*names):
        data = COST if services is None else services
        return (sum(float(data[n]["energy_uJ"]) for n in names),
                sum(int(data[n]["cycles"]) / 8 for n in names))

    grouping = name in ("Hades", "ReadyGroup", "CapybaraGroup", "HadesNoReuse", "Hades47")
    if services is not None:
        # Native comparator policies use their own thresholds and no Hades taps.
        if policy not in range(3, 8) or grouping:
            raise ValueError("expected a native single-job policy")
        quota, mask, code, c, r, trip = 1, 0, 0, 47, 2, 0
        idle, scan, gate, wake = 0, 0, 110.366169598e-6, .125
    else:
        quota, mask, code, c, r, trip = certified(
            float(task["energy_uJ"]), task["peak_uW"], grouping, name == "Hades47"
        )
        power, timing = controls("HadesSingle" if policy == 1 else "ReadyIRQ", PLATFORM, COST)
        idle, scan, *_ = power
        gate, wake = timing[:2]
    group = dict(task, energy_uJ=float(task["energy_uJ"]) * quota)
    setup = release = check = (0, 0)
    period = top = 0
    if grouping:
        # Conservative wrapper budget. Reserve one controller handoff per
        # completion and four pulses per reset gap, plus a leakage allowance.
        idle += 0.010
        gate += (5 * quota - 4) * PLATFORM["controller"]["handoff_pJ"] * 1e-6
        if policy == 1:
            # Substitute the mapped recurring path for the routed one-shot path.
            wake += (2.871 - 3.009) / 1000
    if policy >= 3:
        mask = code = 0
        c, r, trip = 47, 2, 0
    if policy == 2:
        setup, release = cost("mask_program"), cost("ready_irq")
    elif policy == 3:
        # Timer checks during recharge. The regular thread rolls back on depletion.
        period, top = 20000, 2.6
        idle = 0 if name.endswith("Free") else RETAINED_UW
        check = cost("checked_irq")
        release = (252 * 5500 / 8e6, 252 / 8)
        if name != "InKOracle":
            setup = (8678 * 5500 / 8e6, 8678 / 8)
    elif policy in (4, 6):
        c = BANK if policy == 6 else 47
        top = 2.5
        release = (70 * 5500 / 8e6, 70 / 8)
        assert 0.5 * c * (top**2 - (1.56 + 0.0078 * r / 1.55) ** 2) >= budget(task) + release[0]
    elif policy in (5, 8):
        # Fixed mode for the recurring task. Even an exact, free wake hint
        # is allowed. The CPU checks the voltage once per grant.
        setup = cost("capybara_select", "mask_program")
        if policy == 8:
            # Full software boot includes startup. The replay charges the
            # common 0.25 uJ/50 us prefix once in the application ledger.
            release = (2.51 - 0.25, 3200 - 50)
        else:
            idle += 0 if name.endswith("Free") else RETAINED_UW
            release = cost("checked_irq")
        need = budget(group) + release[0] + setup[0]
        floor = (1.56 + 0.0078 * r / 1.55) ** 2
        c = BANK * ceil(2 * need / (BANK * (2.5**2 - floor)))
        trip = sqrt(floor + 2 * need / c) + 0.0004 * r
        assert c <= 47
    elif policy == 7:
        # Four equal banks: 4S, 2S2P, 4P. D2 is a distinct four-stage
        # design. Keep the former polling wrapper as a paired control.
        c = 47 / (64 if name.startswith("CapDYN4") else 16)
        if name.endswith("Poll50"):
            period, idle = 50000, RETAINED_UW
            check = cost("checked_irq")
        top = c * 3.2**2 / 2
        while top < budget(task) + c * 1.6**2 / 2:
            top *= 4
        assert top <= .5 * 47 * 3.2**2
    # Keep the same timer, rail threshold, task binary and dispatch cost.
    # 0 models separate task rail starts, 1 one per burst, 2 boot per poll,
    # 3 full activation only on successful checks.
    poll_fields = []
    if period:
        mode = {"InKSession": 1, "InKColdAttempt": 2, "InKBootOnPass": 3}.get(name, 0)
        accepted, check = check, cost("checked_reject")
        if mode in (2, 3):
            # Hades Table II defines a complete software admission attempt.
            # Use its latency lower bound. This includes rail start and check.
            accepted = (2.51, 3200)
            if mode == 2:
                check = accepted
                idle = 0
            setup = (0, 0)
        poll_fields = [*accepted, mode]
    return (
        [
            0,
            int(policy != 1),
            0,
            c,
            r,
            period,
            idle,
            scan,
            0,
            0,
            0,
            top,
            gate,
            wake,
            *setup,
            *release,
            *check,
            *poll_fields,
            policy,
            task["id"],
            trip,
            quota,
        ],
        mask,
        code,
    )


def run_task(tasks, task):
    lines = workload(tasks)
    metadata = []
    for method in POLICIES:
        case, mask, code = config(method, task)
        for idx, w in enumerate(WINDOWS[1:], 1):
            for step in (25, 50):
                reuse = int(method != "HadesNoReuse")
                lines.append(" ".join(map(str, [idx, *case[:5], step, *case[5:], reuse])))
                metadata.append(
                    dict(
                        task=task["name"],
                        method=method,
                        window=w,
                        step_us=step,
                        mask=mask,
                        tap=code,
                        initial_uF=case[3],
                        trip_V=case[-2],
                        quota=case[-1],
                    )
                )
    proc = subprocess.run(
        [OUT / "replay", "--kernels"],
        input="\n".join(lines) + "\n",
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    rows = []
    for meta, data in zip(metadata, csv.DictReader(proc.stdout.splitlines()), strict=True):
        rows.append({**meta, **{k: float(v) if "." in v else int(v) for k, v in data.items()}})
    return rows


def run(tasks):
    # One independent process per workload, deterministic output order.
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [r for block in pool.map(lambda t: run_task(tasks, t), tasks[:12]) for r in block]
    write("kernel_runs.csv", rows)
    return rows


def report(tasks, rows):
    totals, ratios = [], []
    for task in tasks[:12]:
        for name in POLICIES:
            block = [
                r
                for r in rows
                if r["method"] == name and r["task"] == task["name"] and r["step_us"] == 25
            ]
            n = sum(r["completed"] for r in block)
            energy = sum(r["terminal_uJ"] for r in block)
            trace = sum(r["trace_uJ"] for r in block)
            if name == "Hades":
                reference, incident, ref_energy = n, trace, energy
            assert abs(trace - incident) < 1e-6 and n > 0, (task["name"], name, n)
            totals.append(
                dict(
                    task=task["name"],
                    method=name,
                    completed=n,
                    jobs_s=n / 6,
                    jobs_J=1e6 * n / energy,
                    jobs_trace_J=1e6 * n / trace,
                    terminal_uJ=energy,
                    efficiency_ratio=(reference / ref_energy) / (n / energy),
                    hades_ratio=reference / n,
                    admission_nJ=1000
                    * sum(r["controller_uJ"] + r["service_uJ"] for r in block)
                    / n,
                )
            )
    write("kernels.csv", totals)
    print("Shared rail                  Jobs     Throughput   Jobs/J     Wins / ties / losses")
    for name in POLICIES:
        block = [r for r in totals if r["method"] == name]
        n = sum(r["completed"] for r in block)
        values = [r["hades_ratio"] for r in block]
        wins, ties = sum(x > 1 for x in values), values.count(1)
        gm = geometric_mean(values)
        ratios.append(
            dict(
                method=name,
                completed=n,
                hades_ratio=gm,
                efficiency_ratio=geometric_mean(r["efficiency_ratio"] for r in block),
                wins=wins,
                ties=ties,
                losses=12 - wins - ties,
            )
        )
        print(f"{name:25s} {n:8} {gm:14.4f}x {ratios[-1]['efficiency_ratio']:8.4f}x {wins:8} / {ties:2} / {12 - wins - ties:2}")
    write("kernel_summary.csv", ratios)


if __name__ == "__main__":
    tasks = read(INPUT / "mcu/profiles.csv")
    report(tasks, run(tasks))
