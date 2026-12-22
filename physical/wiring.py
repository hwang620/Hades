"""Compare routed DEF pins with independent GDS metal/via clusters."""
from pathlib import Path
import re

import os
import klayout.db as db

folder = Path(os.environ.get("ROUTE_DIR","build/route"))
layout = db.Layout()
layout.read(str(folder/"substrate.gds"))
top = layout.top_cell()
design = (folder/"substrate.def").read_text()
assert top.name == "substrate" and layout.dbu == .0005
placed = re.findall(r"^\s*- (\S+) (gf180\w+) .*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", design, re.M)
cells = {(c, int(x), int(y)): name for name, c, x, y in placed}
assert len(cells) == int(re.search(r"\nCOMPONENTS (\d+)",design)[1])
wires = re.findall(r"^\s*- (\S+) (.*?)\+ USE \w+", design.split("\nNETS")[1], re.M | re.S)
nets = {n: re.findall(r"\( (\S+) (\S+) \)", body) for n, body in wires}
assert len(nets)==int(re.search(r"\nNETS (\d+)",design)[1])


def verify_gates():
    """Check the OpenROAD structural Verilog against the exact DEF used for stream-out."""
    verilog = (folder / "substrate.v").read_text().replace("\\", "")
    gates = re.findall(r"^\s*(gf180\w+)\s+(\S+)\s+\((.*?)\);", verilog, re.M | re.S)
    expected = {name.replace("\\", ""): master for name, master, _, _ in placed
                if not re.search(r"__fill(cap)?_", master)}
    actual = {name: master for master, name, _ in gates}
    assert len(gates) == len(actual) and actual == expected, (
        list(expected.items() - actual.items())[:3], list(actual.items() - expected.items())[:3])
    aliases = dict(re.findall(r"assign\s+(\S+)\s*=\s*(\S+)\s*;", verilog))
    pins = {(name, pin): net for _, name, ports in gates
            for pin, net in re.findall(r"\.(\w+)\(\s*([^\s)]+)\s*\)", ports)}
    physical = {(owner.replace("\\", ""), pin): net.replace("\\", "")
                for net, endpoints in nets.items() for owner, pin in endpoints}
    for owner, pin in physical:
        if owner == "PIN":
            pins[owner, pin] = aliases.get(pin, pin)
    assert pins == physical, (list(physical.items() - pins.items())[:3],
                              list(pins.items() - physical.items())[:3])
    print(f"PASS routed Verilog vs DEF: {len(actual)} instances, {len(pins)} signal endpoints")


if "BANK_PORTS" in os.environ:
    verify_gates()

for supply in ("VDD","VSS"):
    nets[supply] = [(name,supply) for name in ("PIN",*cells.values())]

l2n = db.LayoutToNetlist(top.name, layout.dbu)
regions = {}
previous = None
for layer in (30,33,34,35,36,38,42,40,46,41,81):
    region = db.Region(top.begin_shapes_rec(layout.layer(layer, 0))).merged()
    l2n.register(region, str(layer))
    l2n.connect(region)
    if previous is not None:
        l2n.connect(previous, region)
    previous = regions[layer] = region
l2n.extract_netlist()
pins = {}


def probe(cell, owner, trans, layer):
    for s in cell.shapes(layout.layer(layer,10)).each():
        if s.is_text():
            point = trans * s.text.trans.disp.to_p()
            net = l2n.probe_net(regions[layer],point)
            key = owner,s.text.string
            assert net and pins.setdefault(key,net.cluster_id)==net.cluster_id, key


for layer in (36,42,46,81):
    probe(top,"PIN",db.Trans(),layer)
for inst in top.each_inst():
    if inst.cell.name.startswith("gf180"):
        box = inst.bbox(layout.layer(0,0))
        probe(inst.cell,cells[inst.cell.name,box.left,box.bottom],inst.trans,34)

used = set()
for name, endpoints in nets.items():
    ids = {pins[pin] for pin in endpoints}
    assert len(ids)==1 and used.isdisjoint(ids), (name, ids)
    used.update(ids)
print(f"PASS {len(used)} routed DEF nets including supplies, "
      f"{sum(map(len,nets.values()))} endpoints, {len(cells)} cells")
