"""Require timing coverage for the GF180 integrated gate enables after extraction."""
import os
from pathlib import Path
import re

p = Path(os.environ.get("ROUTE_DIR", "build/pulse"))
expected = set(re.findall(r"__icgtp_\d+\s+\\?(\S+)\s*\(", (p/"substrate.v").read_text()))
assert expected
for kind in ("min", "max", "enable"):
    text = (p/f"{kind}.rpt").read_text()
    slack = [float(s) for s in re.findall(r"(-?\d+\.\d+)\s+slack \(MET\)", text)]
    assert slack and min(slack) >= 0 and "VIOLATED" not in text, kind
    if kind == "enable":
        points = re.findall(r"Endpoint: (\S+).*?Path Type: (min|max)", text, re.S)
        assert set(points) == {(n,t) for n in expected for t in ("min","max")}, points
        assert len(slack) == len(points)
    print(kind, len(slack), "checks, worst slack ns", min(slack))

# Independent OpenSTA readback of the routed netlist and SPEF. Supply
# ports are ideal. Clock test enables must be wired to physical tie cells.
if "BANK_PORTS" in os.environ:
    netlist = (p/"substrate.v").read_text()
    tie_low = set(re.findall(r"__tiel\s+\S+\s+\(\.ZN\((\w+)\)\)", netlist))
    enables = re.findall(r"\.TE\((\w+)\)", netlist)
    assert len(enables) == len(expected) and set(enables) <= tie_low, enables
    coverage = (p/"coverage.rpt").read_text()
    allowed = {"VDD", "VSS"} | {name + "/TE" for name in expected}
    for line in coverage.splitlines():
        if line.startswith(" "):
            assert line.strip() in allowed, line
    assert "Found 0 partially unannotated drivers." in coverage
    drivers = re.search(r"Found (\d+) unannotated drivers\.(.*?)Found", coverage, re.S)
    assert drivers and set(drivers[2].split()) <= {"VDD", "VSS"}
    worst = re.findall(r"worst slack\s+(-?\d+\.\d+)", coverage)
    assert len(worst) == 2 and min(map(float, worst)) >= 0, worst
    print("OpenSTA setup/hold ns", *worst)
