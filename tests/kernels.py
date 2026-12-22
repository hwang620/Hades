"""Independent accounting and regression checks for the per-kernel study."""

import csv
from math import isclose
from statistics import geometric_mean
from pathlib import Path


def read(path):
    with Path(path).open(newline="") as stream:
        return list(csv.DictReader(stream))


def near(actual, expected):
    assert isclose(float(actual), expected, abs_tol=1e-6, rel_tol=0), (actual, expected)


def verify():
    tasks = read("inputs/mcu/profiles.csv")[:12]
    policies = read("tests/kernels.csv")
    names = [p["method"] for p in policies]
    runs = read("build/kernel_runs.csv")
    keys = [
        (t["name"], m, str(w), str(s))
        for t in tasks
        for m in names
        for w in (89.5, 149.5)
        for s in (25, 50)
    ]
    assert [(r["task"], r["method"], r["window"], r["step_us"]) for r in runs] == keys
    frames = dict(zip(keys, runs, strict=True))
    incident = {}
    for w in ("89.5", "149.5"):
        bins = read(f"inputs/traces/{w}.csv")
        incident[w] = 0.01 * sum(float(v) for b in bins for k, v in b.items() if k.endswith("_uW"))

    costs = {t["name"]: float(t["energy_uJ"]) for t in tasks}
    for key, row in frames.items():
        task, method, window, step = key
        x = {k: float(v) for k, v in row.items() if k not in ("task", "method")}
        near(x["terminal_uJ"], incident[window])
        near(
            x["charged_uJ"],
            sum(x[k + "_uJ"] for k in ("application", "remaining", "service", "platform")),
        )
        assert x["charged_uJ"] * 4 + x["backup_input_uJ"] <= x["terminal_uJ"] + 1e-6
        assert x["retained_uJ"] <= x["service_uJ"] and x["min_bus_V"] >= 1.55
        n, q = int(x["completed"]), int(x["quota"])
        assert n > 0 and 1 <= q <= 15 and 0 < x["first_us"] < 3e6
        assert x["grants"] - x["aborted"] in (n, n + 1)
        if x["aborted"]:
            assert method in ("InK", "InKFree")
        paid = n * (costs[task] - 0.25)
        startups = n if method == "HadesNoReuse" else (n + q - 1) // q
        assert paid + startups * 0.25 <= x["application_uJ"] + 1e-6
        assert x["application_uJ"] <= x["grants"] * costs[task] + 1e-6
        if method.startswith("Hades"):
            assert x["checks"] == 0 and x["controller_uJ"] > 0
        else:
            assert x["checks"] > 0 and x["controller_uJ"] == 0
        if method in ("ReadyGroup", "HadesNoReuse"):
            matched = frames[task, "Hades", window, step]
            assert all(row[k] == matched[k] for k in ("quota", "mask", "tap", "trip_V"))
        if step == "50":
            primary = int(frames[task, method, window, "25"]["completed"])
            assert abs(n - primary) <= 3, key

    def count(task, name):
        return sum(int(frames[task, name, w, "25"]["completed"]) for w in incident)

    for source, saved in zip(read("build/kernel_summary.csv"), policies, strict=True):
        m = source["method"]
        assert m == saved["method"]
        counts = [count(task, m) for task in costs]
        ratios = [count(task, "Hades") / n for task, n in zip(costs, counts, strict=True)]
        near(source["hades_ratio"], geometric_mean(ratios))
        near(source["hades_ratio"], float(saved["hades_ratio"]))
        assert int(source["completed"]) == sum(counts) == int(saved["completed"])
        for key in ("wins", "ties", "losses"):
            assert source[key] == saved[key]
    print(f"PASS {len(runs)} kernel trials, work bounds, supply margins and geometric means")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("verification requires Python assertions")
    verify()
