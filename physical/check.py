"""Validate the release from the repository root. Network access is opt-in."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

SRC = Path("physical")
EV = SRC / "evidence"
OUT = Path("build/physical")
GDS = SRC / "connected.gds"
METRICS = json.loads((EV / "metrics.json").read_text())


def digital():
    """Compare every routed gate and signal pin against the final DEF."""
    design = gzip.decompress((EV / "controller.def.gz").read_bytes()).decode()
    verilog = (SRC / "controller.v").read_text()
    placed = re.findall(r"^\s*- (\S+) (gf180\w+) .*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", design, re.M)
    cells = {(c, int(x), int(y)): name for name, c, x, y in placed}
    wires = re.findall(r"^\s*- (\S+) (.*?)\+ USE \w+", design.split("\nNETS")[1], re.M | re.S)
    nets = {n: re.findall(r"\( (\S+) (\S+) \)", body) for n, body in wires}
    gates = re.findall(r"(gf180\w+) (\w+) \((.*?)\);", verilog, re.S)
    pins = {(n, p): k for c, n, body in gates for p, k in re.findall(r"\.(\w+)\(([^)]+)\)", body)}
    assert len(cells) == 119 and len(gates) == 49 and len(nets) == 80
    assert {(n, c) for c, n, _ in gates} == {
        (n, c) for (c, _, _), n in cells.items() if not re.search(r"__(fill|endcap)", c)}
    assert len(pins) == 138 and pins == {
        pin: n for n, group in nets.items() for pin in group if pin[0] != "PIN"}
    for supply in ("VDD", "VSS"):
        nets[supply] = [(name, supply) for name in ("PIN", *cells.values())]
    return cells, nets


def timing(report):
    assert "(VIOLATED)" not in report and "Found 0 partially unannotated" in report
    setup, hold = map(float, re.findall(r"^worst slack ([-.\d]+)", report, re.M))
    grant = float(re.search(r"([.\d]+) \^ grant \(out\)", report)[1])
    assert dict(setup_slack=setup, hold_slack=hold, clock_to_grant=grant) == METRICS["timing_ns"]
    assert min(setup, hold) >= 0 and 0 < grant < 125
    assert "6.555265 (MET)" in report and "0.085958 (MET)" in report
    print(f"TT digital timing: setup +{setup} ns, hold +{hold} ns, clock to grant {grant} ns")


def drc(xml):
    report = ET.fromstring(xml)
    assert report.findtext("top-cell") == "HADES_CONNECTED"
    count = len(report.findall(".//category"))
    assert count == METRICS["drc_categories"] and len(report.findall(".//item")) == METRICS["drc_markers"] == 0
    print(f"Flat GF180 DRC: {count} categories, 0 markers")


def deck(kind, design, **options):
    from scripts.fetch import DEST, MODELS, fetch_file
    DEST.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    name = "gf180mcu." + kind
    url = MODELS.split("models/")[0] + f"rules/klayout/{kind}/{name}"
    fetch_file(name, url, METRICS["deck_sha256"][kind])
    report = OUT / (f"{design.stem}.lyrdb" if kind == "drc" else f"{design.stem}.lvsdb")
    report.unlink(missing_ok=True)
    args = dict(input=design, report=report, thr=2, run_mode="flat",
                metal_level="5LM", metal_top="9K", **options)
    cmd = ["klayout", "-b", "-r", DEST / name]
    for key, value in args.items():
        if isinstance(value, Path):
            value = value.resolve()
        cmd.extend(["-rd", f"{key}={value}"])
    log = report.with_suffix(".log")
    with log.open("w") as out:
        subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, check=True)
    assert report.stat().st_size > 0
    if kind == "drc":
        drc(report.read_bytes())
    else:
        assert "Netlists match." in log.read_text(), log
        print(f"{design.stem} LVS: netlists match")


def main():
    if not __debug__:
        raise RuntimeError("Run validation with Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    for stage in ("layout", "drc", "lvs", "sta"):
        parser.add_argument("--" + stage, action="store_true")
    args = parser.parse_args()
    for name, expected in METRICS["sha256"].items():
        assert sha256(Path(name).read_bytes()).hexdigest() == expected, name
    cells, nets = digital()
    print("Frozen release: hashes, 49 gates and 138 DEF signal pins verified")
    area = METRICS["envelope_um2"]
    assert area == round(METRICS["width_um"] * METRICS["height_um"], 6)
    assert area > sum(METRICS["macro_um2"].values())
    print(f"Recorded outline: {area:.5f} um^2")
    report = (OUT if args.sta else EV) / "timing.rpt"
    if args.sta or report.exists():
        timing(report.read_text())
    if args.drc:
        deck("drc", GDS, mim_option="B")
    elif (EV / "drc.lyrdb.gz").exists():
        drc(gzip.decompress((EV / "drc.lyrdb.gz").read_bytes()))
    if args.layout or args.lvs or not (args.drc or args.sta):
        try:
            from .layout import verify
        except ModuleNotFoundError as err:
            if args.layout or args.lvs or err.name != "klayout":
                raise
            print("Install the klayout Python package to re-extract geometry and connectivity")
        else:
            verify(GDS, cells, nets, METRICS, OUT if args.lvs else None)
    if args.lvs:
        for block in ("sensor", "guard"):
            deck("lvs", OUT / f"{block}.gds", schematic=EV / f"{block}.cir", lvs_sub="VSS",
                 target_netlist=OUT / f"{block}.extracted.cir", top_lvl_pins="true")


if __name__ == "__main__":
    main()
