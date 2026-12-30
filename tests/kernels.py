"""Independent accounting and regression checks for the per-kernel study."""

import csv
from hashlib import sha256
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
    names = "Hades ReadyIRQ InK InKSession InKBootOnPass InKColdAttempt FailureSentinels Capybara REACT CapDYN3Event CapDYN4Event CapDYN3Poll50 CapDYN4Poll50 CapybaraBoot CapybaraFree InKFree HadesSingle ReadyGroup CapybaraGroup HadesNoReuse InKOracle Hades47".split()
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
        near(x["trace_uJ"], incident[window])
        terms = ("charged", "path_loss", "backup_gain", "backup_loss")
        near(x["terminal_uJ"], sum(x[k + "_uJ"] for k in terms))
        assert 0 < x["terminal_uJ"] <= x["trace_uJ"]/4 + 1e-6
        assert x["backup_gain_uJ"] >= x["controller_uJ"]
        if method.startswith("CapDYN"):
            near(x["initial_uF"], 47 / (64 if method.startswith("CapDYN4") else 16))
            assert x["quota"] == 1 and x["changes"] > 0
            if method.endswith("Poll50"):
                assert x["checks"] <= 60 and x["retained_uJ"] > 0
            else:
                assert x["retained_uJ"] == 0
                assert x["checks"] == x["sessions"] == x["grants"]
        near(
            x["charged_uJ"],
            sum(x[k + "_uJ"] for k in ("application", "remaining", "service", "platform")),
        )
        assert x["charged_uJ"] * 4 + x["backup_input_uJ"] <= x["trace_uJ"] + 1e-6
        assert x["retained_uJ"] <= x["service_uJ"] and x["min_bus_V"] >= 1.55
        n, q = int(x["completed"]), int(x["quota"])
        assert n > 0 and 1 <= q <= 15 and 0 < x["first_us"] < 3e6
        assert x["grants"] - x["aborted"] in (n, n + 1)
        if x["aborted"]:
            assert method in ("InK", "InKFree", "InKSession", "InKBootOnPass", "InKColdAttempt")
        paid = n * (costs[task] - 0.25)
        startups = n if method == "HadesNoReuse" else (n + q - 1) // q
        if method in ("InKSession", "InKBootOnPass", "InKColdAttempt"):
            startups = x["rail_starts"]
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

    def efficiency(task, method):
        energy = sum(float(frames[task, method, w, "25"]["terminal_uJ"]) for w in incident)
        return 1e6 * count(task, method) / energy

    details = read("build/kernels.csv")
    assert len(details) == len(tasks)*len(names)
    for row in details:
        t, m = row["task"], row["method"]
        near(row["jobs_s"], count(t, m)/6)
        near(row["jobs_trace_J"], 1e6 * count(t, m) / sum(incident.values()))
        near(row["jobs_J"], efficiency(t, m))
        near(row["efficiency_ratio"], efficiency(t, "Hades") / efficiency(t, m))

    summaries = read("build/kernel_summary.csv")
    # Regression fingerprint for discrete counters across the ordered runs.
    fields = ('completed', 'wins', 'ties', 'losses')
    counts_text = "".join(",".join(row[k] for k in fields) + "\n" for row in summaries)
    if sha256(counts_text.encode()).hexdigest() != "d5bcf351fcbd02b309a29a675c41c9a835e749ea0d990c16ee14dd058603784f":
        raise ValueError("Unexpected replay counters in kernels checks")
    for source, m in zip(summaries, names, strict=True):
        assert source["method"] == m
        counts = [count(task, m) for task in costs]
        ratios = [count(task, "Hades") / n for task, n in zip(costs, counts, strict=True)]
        near(source["hades_ratio"], geometric_mean(ratios))
        eff = geometric_mean(efficiency(t, "Hades") / efficiency(t, m) for t in costs)
        near(source["efficiency_ratio"], eff)
        assert int(source["completed"]) == sum(counts)
        assert int(source["wins"]) == sum(x > 1 for x in ratios)
        assert int(source["ties"]) == sum(x == 1 for x in ratios)
        assert int(source["losses"]) == sum(x < 1 for x in ratios)
    print(f"PASS {len(runs)} kernel trials, work bounds, supply margins and geometric means")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("verification requires Python assertions")
    verify()
