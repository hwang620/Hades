"""Audit each paired, one-task-per-grant RTL trial and export geometric means."""

import csv
from math import isclose
from pathlib import Path
from statistics import geometric_mean

OUT = Path("build/public/build")
METHODS = ("Hades", "InK", "InKSession", "InKBootOnPass", "InKColdAttempt", "FailureSentinels", "Capybara", "REACT",
           "CapDYN3Event", "CapDYN4Event", "CapDYN3Poll50", "CapDYN4Poll50")


def read(name):
    with (OUT / name).open(newline="") as f:
        return list(csv.DictReader(f))


def verify():
    details, summary, breakdown = [], [], []
    service = {r["name"]: float(r["energy_uJ"]) for r in read("../inputs/mcu/service.csv")}
    payload = {r["name"]: float(r["energy_uJ"]) - .25 for r in read("../inputs/mcu/profiles.csv")}
    kernels = {(r["task"], r["method"], r["window"]): r for r in read("kernel_runs.csv")
               if r["step_us"] == "25"}
    tasks = list(dict.fromkeys(t for t, _, _ in kernels))
    assert len(tasks) == 12
    for mode in ("standard", "shaped"):
        rows = read(f"banks_{mode}.csv")
        expected = [(w, t, m) for w in ("89.5", "149.5") for t in tasks for m in METHODS]
        for row, (window, task, method) in zip(rows, expected, strict=True):
            assert (window + ".csv", task, method, mode) == tuple(
                row[k] for k in ("trace", "task", "method", "startup"))
            ref = kernels[task, method, window]
            x = {k: float(v) for k, v in row.items() if k.endswith("_uJ")}
            assert abs(x["trace_uJ"] - float(ref["trace_uJ"])) < 1e-6
            assert 0 < x["terminal_uJ"] <= x["trace_uJ"]/4 + 1e-6
            terms = ("application", "remaining", "platform", "service", "path_loss",
                     "backup_gain", "backup_loss")
            assert abs(x["terminal_uJ"] - sum(x[k+"_uJ"] for k in terms)) < 1e-5
            n = int(row["completed"])
            assert isclose(float(row["tasks_per_J"]), n*1e6/x["terminal_uJ"])
            assert float(row["min_bus_V"]) >= 1.55
            if method.startswith("InK") or method.endswith("Poll50"):
                hits, misses = int(row["poll_pass"]), int(row["poll_fail"])
                assert hits + misses == int(row["checks"])
                assert hits + misses + int(row["poll_skipped"]) <= (149 if method.startswith("InK") else 59)
                boot = method in ("InKColdAttempt", "InKBootOnPass")
                hit = 2.51 if boot else service["checked_irq"]
                miss = 2.51 if method == "InKColdAttempt" else service["checked_reject"]
                assert isclose(x["poll_pass_uJ"], hits * hit, abs_tol=1e-6)
                assert isclose(x["poll_fail_uJ"], misses * miss, abs_tol=1e-6)
                assert x["service_uJ"] + 1e-6 >= sum(x[k+"_uJ"] for k in
                    ("retained", "poll_pass", "poll_fail", "activation"))
                assert int(row["rail_starts"]) <= (0 if boot else hits if method == "InKSession" else int(row["grants"]))
                assert n * payload[task] + x["aborted_app_uJ"] <= x["application_uJ"] + 1e-6
            if method == "Hades":
                assert int(row["poll_pass"]) == int(row["poll_fail"]) == 0
                assert n <= int(row["rail_starts"]) <= n+1
                assert int(row["aborted"]) == 0 and n <= int(row["ideal_max_completed"])
                assert n*x["task_uJ"] <= x["application_uJ"] + 1e-6
            elif mode == "standard":
                for k in ("completed", "grants", "aborted", "terminal_uJ", "service_uJ"):
                    assert isclose(float(row[k]), float(ref[k]), abs_tol=1e-6), (method, task, k)
        for t in tasks:
            for m in METHODS:
                block = [r for r in rows if r["task"] == t and r["method"] == m]
                jobs = sum(int(r["completed"]) for r in block)
                energy = sum(float(r["terminal_uJ"]) for r in block)
                if m == "Hades":
                    base, joules = jobs, energy
                details.append(dict(startup=mode, task=t, method=m, completed=jobs,
                                    terminal_uJ=energy, jobs_s=jobs/6, jobs_J=jobs*1e6/energy,
                                    throughput_ratio=base/jobs, efficiency_ratio=(base/joules)/(jobs/energy)))
        for m in METHODS:
            block = [r for r in details if r["startup"] == mode and r["method"] == m]
            if m.startswith("InK") or m == "Hades":
                group = [r for r in rows if r["method"] == m]
                def total(k):
                    return sum(float(r[k]) for r in group)
                fields = ("completed", "grants", "aborted", "rail_starts", "poll_pass", "poll_fail",
                          "poll_skipped", "terminal_uJ", "application_uJ", "rail_start_uJ", "aborted_app_uJ",
                          "service_uJ", "retained_uJ", "poll_pass_uJ", "poll_fail_uJ", "activation_uJ")
                breakdown.append(dict(startup=mode, method=m, **{k: total(k) for k in fields},
                    polls_per_job=(total("poll_pass")+total("poll_fail"))/total("completed"),
                    other_service_uJ=total("service_uJ") - sum(total(k+"_uJ") for k in
                        ("retained", "poll_pass", "poll_fail", "activation"))))
            summary.append(dict(startup=mode, method=m, completed=sum(r["completed"] for r in block),
                                throughput_ratio=geometric_mean(r["throughput_ratio"] for r in block),
                                efficiency_ratio=geometric_mean(r["efficiency_ratio"] for r in block)))
    for name, records in (("tasks", details), ("summary", summary), ("mcu", breakdown)):
        with (OUT / f"banks_{name}.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=records[0])
            writer.writeheader()
            writer.writerows(records)
    print("PASS paired four-bank RTL comparisons, terminal balances and standard baseline parity")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("verification requires Python assertions")
    verify()
