"""Build the public example from simulated firmware and measured traces."""
import csv
import json
from functools import partial
import subprocess
import sys
from pathlib import Path
from shutil import copyfile

from firmware import run
from scripts.certify import isolated, required
from scripts.replay import INPUT, WINDOWS, read, storage
from scripts.characterize import characterize, platform, protection, switches
from scripts.sources import fetch


def table(name, rows):
    rows = list(rows)
    with (INPUT / name).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def configure(tasks, taps, settings):
    (INPUT / "platform.json").write_text(json.dumps(settings, indent=2) + "\n")
    mask = settings["controller"]["mask"]
    cap, r = storage(mask)
    rows = []
    for task in tasks:
        floor = required(task, mask)
        tap = next(t for t in taps if t["fall_V"] >= floor + .0004 * r)
        rows.append(dict(task=task["name"], mask=mask, cap_uF=cap, R_ohm=r,
                         required_V=floor, code=tap["code"], fall_V=tap["fall_V"],
                         trip_V=tap["rise_V"]))
    table("queue.csv", rows)
    table("sensor/selected.csv", rows)
    table("banks/profiles.csv", isolated(tasks))


def main():
    if Path.cwd().name != "public" or Path.cwd().parent.name != "build":
        raise SystemExit("Run make inputs from the repository root")
    root = fetch()
    run.generate(partial(run.save, compare=False))
    for folder in ("mcu/waves", "sensor", "banks", "traces"):
        (INPUT / folder).mkdir(parents=True, exist_ok=True)
    firmware = Path("build/firmware")
    tasks = read(firmware / "profiles.csv")
    for name in ["profiles.csv", "service.csv", "waves/summary.csv", *(f"waves/{t['name']}.csv" for t in tasks)]:
        copyfile(firmware / name, INPUT / "mcu" / name)
    for window in WINDOWS:
        subprocess.run([sys.executable, "scripts/traces.py", root, "--start", str(window),
                        "--seconds", "3", "--output", INPUT / f"traces/{window}.csv"], check=True)
    taps, summary = characterize()
    settings = platform(summary, protection(), switches("wide"), switches("tiny"))
    configure(tasks, taps, settings)
    run.check_groups()
    run.check_mixed()
    print("Generated public inputs: simulated MCU profiles, measured source windows and GF180 characterization")


if __name__ == "__main__":
    main()
