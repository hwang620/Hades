"""Verify the frozen replay, independent energy balances and published totals."""

import csv
from math import isclose
from pathlib import Path

WINDOWS = (29.5, 89.5, 149.5)
METHODS = ("Hades", "HadesSingle", "ReadyChain", "ReadyIRQ", "CheckedIRQ", "Polling",
           "FixedThreshold", "Isolated")


def read(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def check(actual, expected, label):
    if isinstance(expected, float):
        ok = isclose(float(actual), expected, rel_tol=0, abs_tol=1e-6)
    else:
        ok = actual == expected
    if not ok:
        raise ValueError(f"{label}: got {actual!r}, expected {expected!r}")


def terminal(window):
    bins = read(f"inputs/traces/{window}.csv")
    check([int(b["time_us"]) for b in bins], list(range(0, 3000000, 10000)), window)
    ports = ("solar", "rf", "kinetic", "thermal")
    powers = [float(b[f"{p}_uW"]) for b in bins for p in ports]
    check(min(powers) >= 0, True, f"{window} input power")
    return sum(powers) * 0.01


def verify_program(ring):
    """Decode the ROM independently and bound each handoff with no incoming energy."""
    taps = {int(t["code"]): t for t in read("inputs/sensor/edges.csv")}
    transitions = read("inputs/sensor/retarget.csv")
    check(len(transitions), 144, "retarget coverage")
    check(max(float(t["valid_ns"]) for t in transitions) * 1.5 <= 8000, True, "warm settle")
    single = {t["task"]: t for t in read("inputs/sensor/selected.csv")}
    words = [int(w, 16) for w in Path("build/program.hex").read_text().splitlines()]
    check(len(words), 14, "ring length")
    for i, (task, word) in enumerate(zip(ring, words, strict=True)):
        base = single[task["name"]]
        check(word >> 20, int(task["id"]), "task ID")
        check(word >> 10 & 15, int(base["mask"]), "bank mask")
        low = float(taps[word >> 4 & 63]["fall_V"]) - .0004 * float(base["R_ohm"])
        check(low >= float(base["required_V"]), True, (i, "cold recovery"))
        if word & 1:
            check(i not in (7, 13) and not words[i + 1] & 1, True, (i, "pair boundary"))
            high = float(taps[words[i + 1] >> 4 & 63]["rise_V"])
            remaining = float(base["cap_uF"]) * low**2 / 2 - float(task["energy_uJ"]) - .08
            bus = (2 * remaining / float(base["cap_uF"])) ** .5 - .0078 * float(base["R_ohm"]) / 1.55
            check(bus >= high + .001, True, (i, "loaded pair reserve"))
    return [word & 1 for word in words]


def verify_runs():
    tasks = read("inputs/mcu/profiles.csv")
    pages = (tasks[:8], tasks[8:])
    ring = [t for page in pages for t in sorted(page, key=lambda t: float(t["energy_uJ"]))]
    requests = verify_program(ring)
    check([int(t["id"]) for t in tasks], list(range(1, 15)), "task IDs")
    energy = {w: terminal(w) for w in WINDOWS}
    runs = read("build/runs.csv")
    keys = [(m, w, s) for m in METHODS for w in WINDOWS for s in (25, 50)]
    for row, reference, key in zip(runs, read("tests/reference.csv"), keys, strict=True):
        check((row["method"], float(row["window"]), int(row["step_us"])), key, "run order")
        check(row.keys(), reference.keys(), key)
        for field, value in reference.items():
            # Preserve exact counts. Allow rounding in continuous measurements.
            expected = float(value) if "." in value else value
            check(row[field], expected, (key, field))

        r = {k: float(v) for k, v in row.items() if k != "method"}
        n = int(r["completed"])
        counts = [r["job" + t["id"]] for t in tasks]
        work = sum(c * float(t["energy_uJ"]) for c, t in zip(counts, tasks, strict=True))
        check(sum(counts), n, (key, "completed"))
        check(r["rounds"], n // 14, (key, "rounds"))
        check(r["writes"], n, (key, "cursor commits"))
        # A task still running at the right edge consumes energy but earns
        # no completion. Bound it using the actual next FIFO descriptor.
        for i, task in enumerate(ring):
            check(r["job" + task["id"]], n // 14 + int(i < n % 14), (key, "FIFO", i))
        pending = r["grants"] - n
        check(pending in (0, 1), True, (key, "in-flight work"))
        warm = int(r["reused"])
        can_hold = key[0] in ("Hades", "ReadyChain")
        expected = sum(requests[i % 14] for i in range(n - 1)) if can_hold else 0
        check(warm, expected, (key, "qualified warm launches"))
        tail = r["application_uJ"] - (work - .25 * warm)
        check(
            -1e-6 <= tail <= pending * float(ring[n % 14]["energy_uJ"]) + 1e-6,
            True,
            (key, "payload accounting"),
        )
        check(r["fram_uJ"], n * 0.04 + r["page_reads"] * 0.19, (key, "FRAM"))
        check(r["terminal_uJ"], energy[key[1]], (key, "power integral"))
        check(r["backup_gain_uJ"], r["backup_left_uJ"] + r["controller_uJ"], (key, "backup"))
        sinks = ("remaining", "application", "platform", "service", "fram")
        check(r["charged_uJ"], sum(r[k + "_uJ"] for k in sinks), (key, "main storage"))
        check(4 * r["backup_gain_uJ"] <= r["backup_input_uJ"] + 1e-6, True, (key, "backup limit"))
        check(
            4 * r["charged_uJ"] + r["backup_input_uJ"] <= energy[key[1]] + 1e-6,
            True,
            (key, "intake limit"),
        )
        check(r["min_bus_V"] >= 1.55 and r["min_reserve_uJ"] > 0, True, (key, "supply margin"))
    return runs, tasks


def verify_totals(runs, tasks):
    counts = read("build/tasks.csv")
    check(len(counts), len(METHODS) * len(tasks), "task breakdown")
    by_name = {(r["method"], r["task"]): int(r["completed"]) for r in counts}
    for m, summary in zip(METHODS, read("build/summary.csv"), strict=True):
        rows = [
            r
            for r in runs
            if r["method"] == m and r["step_us"] == "25" and float(r["window"]) in WINDOWS[1:]
        ]

        def total(field):
            return sum(float(r[field]) for r in rows)

        n = int(total("completed"))
        check(summary["method"], m, m)
        check(int(summary["completed"]), n, m)
        check(int(summary["rounds"]), int(total("rounds")), m)
        check(int(summary["reused"]), int(total("reused")), m)
        for t in tasks:
            check(by_name[m, t["name"]], int(total("job" + t["id"])), (m, t["name"]))
        useful = sum(total("job" + t["id"]) * float(t["energy_uJ"]) for t in tasks)
        check(summary["completed_work_uJ"], useful, m)
        check(summary["tasks_per_J"], n * 1e6 / total("terminal_uJ"), m)
        wait = sum(float(r["mean_wait_us"]) * int(r["completed"]) for r in rows)
        check(summary["mean_wait_ms"], wait / n / 1000, m)
        overhead = total("controller_uJ") + total("service_uJ")
        check(summary["admission_nJ"], overhead * 1000 / n, m)
        check(summary["overhead_nJ"], (overhead + total("fram_uJ")) * 1000 / n, m)


if __name__ == "__main__":
    verify_totals(*verify_runs())
    print("PASS 48 runs, 14 tasks, pair reserves, energy balances and held-out totals")
