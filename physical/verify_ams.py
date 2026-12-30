"""Run the pinned GF180 DRC and frontend LVS decks."""
import argparse
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

from physical.check import METRICS
from scripts.fetch import DEST, MODELS, fetch_file

OUT = Path(os.environ.get("ROUTE_DIR","build/route")).resolve()


def run(deck, kind, name, *, digital=False):
    options = dict(thr=4, run_mode="flat", metal_level="5LM", metal_top="9K", mim_option="B")
    if kind == "drc":
        report = OUT / (name + ".lyrdb")
        design = "substrate" if digital else "hades"
        options.update(input=OUT/(design + ".gds"), report=report)
    else:
        from physical import frontend_lvs
        report = OUT / (name+".lvs.db")
        # Check ports in Python against the saved comparison database.
        options.update(input=OUT/"frontend.gds", report=report, poly_res="3k", mim_cap=2,
                       schematic=frontend_lvs.schematic(OUT), target_netlist=OUT/(name+".ext"),
                       top_lvl_pins="true", check_ports="false", implicit_connect="false",
                       spice_net_names="false", spice_comments="true")
        options["target_netlist"].unlink(missing_ok=True)
    args = ["klayout", "-b", "-r", str(deck)]
    for key, value in options.items():
        args.extend(["-rd", f"{key}={value}"])
    report.unlink(missing_ok=True)
    log = OUT / (name+".log")
    with log.open("w") as f:
        code = subprocess.run(args, stdout=f, stderr=subprocess.STDOUT, cwd=OUT).returncode
    assert report.is_file(), log
    if kind == "drc":
        tree = ET.parse(report)
        assert code == 0 and tree.findtext("top-cell") == ("substrate" if digital else "HADES_4BANK")
        categories, markers = [len(tree.findall(".//"+k)) for k in ("category","item")]
        print(f"{name.capitalize()} DRC, {categories} categories, {markers} markers")
        assert categories == 687 and markers == 0
    else:
        ok = "Netlists match." in log.read_text() and code == 0
        messages = [s.strip()[:160] for s in report.read_text().splitlines() if s.strip().startswith(("H(W ", "H(E "))]
        if not ok or messages or not options["target_netlist"].is_file():
            raise RuntimeError(f"Frontend LVS failed, see {log} {messages[:2]}")
        frontend_lvs.check_frontend(report)
        print("PASS frontend LVS")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["lvs","drc","digital-drc"])
    kind = parser.parse_args().kind
    if kind == "lvs":
        from physical.frontend_lvs import rules
        run(rules(), kind, "frontend")
        return
    digital = kind == "digital-drc"
    DEST.mkdir(parents=True,exist_ok=True)
    name = "gf180mcu.drc"
    fetch_file(name, MODELS.split("models/")[0]+f"rules/klayout/drc/{name}",
               METRICS["deck_sha256"]["drc"])
    run((DEST/name).resolve(), "drc", "digital" if digital else "assembly", digital=digital)


if __name__=="__main__":
    main()
