"""Integrate mapped cell power over a known number of active clock pulses."""

import csv
from pathlib import Path
import re
import sys

OUT = Path("build/physical")
VCD = OUT / "activity.vcd"


def align(count):
    # OpenSTA normalizes by the last timestamp. Remove the initial 32 us
    # setup interval before integrating the 32 back-to-back sessions.
    wave = VCD.read_text()
    times = [int(x) for x in re.findall(r"^#(\d+)$", wave, re.M)]
    assert times[-1] - times[0] == 32 * (5 * count - 3) * 125000
    shifted = re.sub(r"^#(\d+)$", lambda x: f"#{int(x[1]) - times[0]}", wave, flags=re.M)
    VCD.write_text(shifted)


def report(count):
    text = (OUT / f"q{count}.rpt").read_text()
    assert "differs from SDC" not in text
    pins = int(re.search(r"Annotated (\d+) pin activities", text)[1])
    slack = float(re.search(r"worst slack ([-.\d]+)", text)[1])
    assert pins > 0 and slack > 0
    internal, switching, leakage = map(
        float, re.search(r"^Total\s+(.+)$", text, re.M)[1].split()[:3]
    )
    # Watts times nanoseconds times 1000 gives picojoules.
    digital = (internal + switching) * (5 * count - 3) * 125 * 1000
    with Path("inputs/sensor/summary.csv").open() as f:
        analog = float(next(csv.DictReader(f))["cycle_pJ"])
    event = digital + analog + 2.35
    assert event/count < 19 and leakage < 14.63e-9
    print(f"Mapped resident: {pins} pins, slack {slack:.4f} ns, leakage {leakage * 1e9:.2f} nW")
    print(
        f"Quota {count}: digital {digital:.3f} pJ, with sensor and guard {event:.3f} pJ "
        f"per session, {event / count:.3f} pJ/job"
    )


if __name__ == "__main__":
    action, q = sys.argv[1:]
    {"align": align, "report": report}[action](int(q))
