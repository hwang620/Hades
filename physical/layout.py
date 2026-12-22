"""Extract conductor clusters from the released GDS, independent of net names."""
import klayout.db as db

STACK = (30, 33, 34, 35, 36, 38, 42, 40, 46, 41, 81)
LINKS = {
    "ready": ("sensor.READY", "serial.ready"),
    "ctrl_ready": ("guard.Q4", "serial.ctrl_ready"),
    "VDD": ("sensor.VDD", "guard.VDD", "serial.VDD"),
    "VSS": ("sensor.VSS", "guard.VSS", "serial.VSS"),
}


def extract(layout, cells, nets):
    top = layout.top_cell()
    l2n = db.LayoutToNetlist(top.name, layout.dbu)
    regions = {}
    previous = None
    for layer in STACK:
        region = db.Region(top.begin_shapes_rec(layout.layer(layer, 0))).merged()
        l2n.register(region, str(layer))
        l2n.connect(region)
        if previous is not None:
            l2n.connect(previous, region)
        previous = regions[layer] = region
    l2n.extract_netlist()

    def labels(cell, transform, layers):
        for layer in layers:
            for shape in cell.shapes(layout.layer(layer, 10)).each():
                if shape.is_text():
                    point = transform * shape.text.trans.disp.to_p()
                    net = l2n.probe_net(regions[layer], point)
                    assert net, (cell.name, shape.text.string)
                    yield shape.text.string, net.cluster_id

    pins, digital = {}, {}
    for inst in top.each_inst():
        owner = inst.cell.name.lower().removeprefix("rail_")
        for name, net in labels(inst.cell, inst.trans, (36, 42, 46, 81)):
            pins[f"{owner}.{name}"] = net
            if owner == "serial":
                digital["PIN", name] = net
        if owner == "serial":
            for gate in inst.cell.each_inst():
                if gate.cell.name.startswith("gf180"):
                    box = gate.bbox(layout.layer(0, 0))
                    key = cells[gate.cell.name, box.left, box.bottom]
                    for name, net in labels(gate.cell, inst.trans * gate.trans, (34,)):
                        digital[key, name] = net
    used = set()
    for name, endpoints in nets.items():
        ids = {digital[pin] for pin in endpoints}
        assert len(ids) == 1 and used.isdisjoint(ids), name
        used.update(ids)
    return pins, sum(1 for _ in l2n.netlist().top_circuit().each_net())


def verify(gds, cells, nets, metrics, output):
    layout = db.Layout()
    layout.read(str(gds))
    top = layout.top_cell()
    assert top.name == metrics["top"] and layout.dbu == .0005
    box = top.dbbox()
    assert (box.width(), box.height()) == (metrics["width_um"], metrics["height_um"])
    assert round(box.area(), 6) == metrics["envelope_um2"]
    areas = {i.cell.name: round(i.cell.dbbox().area(), 6) for i in top.each_inst()}
    assert areas == metrics["macro_um2"]
    print(f"GDS: macro sum {sum(areas.values()):.5f}, envelope {box.area():.5f} um^2")
    if output:
        output.mkdir(parents=True, exist_ok=True)
        for name in ("sensor", "guard"):
            sub = db.Layout()
            sub.dbu = .001
            sub.create_cell("HADES_A").copy_tree(layout.cell("RAIL_" + name.upper()))
            sub.write(str(output / f"{name}.gds"))

    # Remove only the top-level interconnect in memory to reconstruct the
    # three isolated macros. Match every pair of labeled pins in both views.
    after, n1 = extract(layout, cells, nets)
    for layer in layout.layer_indexes():
        top.shapes(layer).clear()
    before, n0 = extract(layout, cells, nets)
    assert before.keys() == after.keys()
    assert dict(pins=len(after), before=n0, after=n1) == metrics["connectivity"]
    expected = before.copy()
    for group in LINKS.values():
        assert len({before[p] for p in group}) == len(group)
        for pin in group:
            expected[pin] = before[group[0]]
    assert n0 - n1 == sum(len(group) - 1 for group in LINKS.values())
    for a in after:
        for b in after:
            assert (after[a] == after[b]) == (expected[a] == expected[b]), (a, b)
    print(f"GDS: {len(nets)} digital nets, {len(after)} macro pins, {n0} to {n1} conductor clusters")
