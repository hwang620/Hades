"""Generate repeatable burst checks from the compiled firmware and GDS."""
import csv
from pathlib import Path

from scripts.fast import FAST, PULSE, choices, read

if __name__ == "__main__":
    assert PULSE, "Run with make pulse-loop"
    tasks = read(Path("build/firmware/profiles.csv"))
    # For each task, keep the largest burst at its single-job TAP.
    # No trace, tuning run or precomputed descriptor table is required.
    selected = {}
    for row in choices(tasks):
        name = row["task"]
        if name not in selected or row["tap"] == selected[name]["tap"]:
            selected[name] = row
    assert list(selected) == [t["name"] for t in tasks[:12]] + ["Mixed"]
    assert any(item["quota"] > 1 for item in selected.values())
    with (FAST / "demo.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=next(iter(selected.values())))
        writer.writeheader()
        writer.writerows(selected.values())
