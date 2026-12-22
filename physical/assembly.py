"""Check metal paths, substrate and well ties across all three macros."""
from collections import Counter
import os
import klayout.db as k

layout = k.Layout()
layout.read(os.path.join(os.environ.get("ROUTE_DIR","build/route"),"hades.gds"))
top = layout.top_cell()
assert top.name == "HADES_4BANK"
ln = k.LayoutToNetlist(top.name,layout.dbu)
layers = {}


def region(cell, layer, datatype=0):
    return k.Region(cell.begin_shapes_rec(layout.layer(layer,datatype)))


previous = None
# A body tie needs a metal path, independent of shared diffusion, poly or SUB.
for layer in (34,35,36,38,42,40,46,41,81):
    shapes = region(top,layer)
    if layer == 41:
        shapes -= region(top,75)  # MIM top-plate vias do not contact M4
    shapes.merge()
    ln.register(shapes,str(layer))
    ln.connect(shapes)
    if previous is not None:
        ln.connect(previous,shapes)
    previous = layers[layer] = shapes
ln.extract_netlist()


def net(layer,point):
    cluster = ln.probe_net(layers[layer],point)
    assert cluster, (layer,point)
    return cluster.cluster_id


aliases = {"ready":"READY","backup_ok":"Q4"}
pins = {}
seen = {}
for inst in top.each_inst():
    cell = inst.cell
    for layer in (36,42,46,81):
        for label in cell.shapes(layout.layer(layer,10)).each():
            if not label.is_text():
                continue
            name = aliases.get(label.text.string,label.text.string)
            if cell.name=="CONTROL" and name not in ("VDD","VSS","READY","Q4"):
                continue
            value = net(layer,inst.trans*label.text.trans.disp.to_p())
            assert pins.setdefault(name,value)==value, name
            seen.setdefault(name,set()).add(cell.name)
assert len(pins)==len(set(pins.values()))==29, pins
assert seen["VSS"]==seen["VDD"]=={"FRONTEND","GUARD","CONTROL"}
assert seen["READY"]=={"FRONTEND","CONTROL"} and seen["Q4"]=={"GUARD","CONTROL"}
print("PASS VDD, VSS, READY, Q4 and port isolation")

# Probe M1 at each contact cut before any global substrate connection.
counts = Counter()
for inst in top.each_inst():
    cell = inst.cell
    contacts = region(cell,22) & region(cell,33)
    well = region(cell,21)
    substrate = (contacts & region(cell,31)) - well
    ntaps = contacts & region(cell,32) & well
    for body, taps in (("P-substrate",substrate), ("N-well",ntaps)):
        rails = ["VSS"] if body == "P-substrate" else ["VDD"]
        if body == "N-well" and cell.name == "FRONTEND":
            rails.append("VDD18")
        for tap in taps.each():
            point = inst.trans * tap.bbox().center()
            metal = ln.probe_net(layers[34],point)
            rail = next((r for r in rails if metal and metal.cluster_id == pins[r]), None)
            if rail is None:
                xy = point.to_dtype(layout.dbu)
                raise ValueError(f"{cell.name} {body} tap at {xy} um lacks a metal path to {rails}")
            counts[cell.name,rail] += 1
for cell, expected in (("FRONTEND",(17,5,1)), ("GUARD",(12,6,0))):
    if tuple(counts[cell,r] for r in ("VSS","VDD","VDD18")) != expected:
        raise ValueError(f"Unexpected {cell} body ties: {counts}")
if not counts["CONTROL","VSS"] or not counts["CONTROL","VDD"]:
    raise ValueError("Missing controller body ties")
for rail in ("VSS","VDD","VDD18"):
    print("PASS", rail, "body contacts", *(f"{c}={counts[c,rail]}" for c in ("FRONTEND","GUARD","CONTROL")))

# Check each MIM plate against its reset switch directly on the GDS.
# FuseTop contacts use via4 to M5 and are insulated from the M4 plate.
front, = [inst for inst in top.each_inst() if inst.cell.name == "FRONTEND"]
plates = sorted(region(front.cell,75).each(), key=lambda poly: poly.bbox().left)
assert len(plates) == 8
cuts = region(front.cell,41)
def point(x, y):
    return front.trans * k.Point(round(x/layout.dbu), round(y/layout.dbu))

internal = set()
for bank in range(4):
    ff, pad = plates[2*bank:2*bank+2]
    x = ff.bbox().left * layout.dbu
    pitch = (pad.bbox().left - ff.bbox().left) * layout.dbu
    if abs(pitch-25.5) < layout.dbu:
        assert abs(x - (16.14 + 90*bank)) < layout.dbu
        origin = x + 26
    else:
        origin = 72 if bank == 1 and x < 200 else x
    gate = net(34,point(origin+9,641))
    plate = net(34,point(origin+15,641))
    assert plate == net(34,point(origin+21,641)) == net(34,point(origin+27,641))
    for poly, lower in ((ff,plate),(pad,pins["OFF"])):
        via, = list((cuts & k.Region(poly)).each())
        assert net(81,front.trans*via.bbox().center()) == gate, ("top",bank)
        assert net(46,front.trans*poly.bbox().center()) == lower, ("bottom",bank)
    internal.update((gate,plate))
assert len(internal) == 8 and internal.isdisjoint(pins.values())
print("PASS MIM upper and lower plates, reset switches and bank isolation")
