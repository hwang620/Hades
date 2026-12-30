"""Build the GF180 7t/5LM controller stream from OpenROAD DEF and cell masters."""
import os
from pathlib import Path

import klayout.db as k

p = Path(os.environ.get("GF180_PLATFORM", "build/pdk")).resolve()
out = Path(os.environ.get("ROUTE_DIR","build/route"))
tech = k.Technology()
tech.load(str(p / "KLayout/gf180mcu_5LM_1TM_9K_7t.lyt"))
options = tech.load_layout_options
cfg = options.lefdef_config
cfg.lef_files = [str(p / f"lef/gf180mcu_5LM_1TM_9K_7t_{name}.lef") for name in ("tech", "sc")]
cfg.read_lef_with_def = False
cfg.dbu = .0005
# Current KLayout also uses bare routing layer names for DEF paths.
mapping = cfg.layer_map
for name, number in zip(("Metal1","Via1","Metal2","Via2","Metal3","Via3","Metal4","Via4","Metal5"),
                        (34,35,36,38,42,40,46,41,81)):
    mapping.map(f"{name} : {number}/0")
    mapping.map(f"{name}.LABEL : {number}/10")
cfg.layer_map = mapping
options.lefdef_config = cfg
# The router can use M1 above a spare site. Fit decaps only where
# their internal metal leaves this routing clear. Both masters share a site.
import re
filled = (out/"filled.def").read_text()
plain = filled.replace("__fillcap_", "__fill_")
(out/"substrate.def").write_text(plain)
pre = k.Layout()
pre.read(str(out/"substrate.def"), options)
m1 = next(i for i in pre.layer_indices() if pre.get_info(i).layer==34)
obstacles = k.Region(pre.top_cell().shapes(m1))
for inst in pre.top_cell().each_inst():
    if inst.cell.name.startswith("VIA"):
        obstacles += k.Region(inst.cell.shapes(m1)).transformed(inst.trans)
# Power stripes on the row boundaries are legal. Avoid all signal paths.
keepout = k.Region([poly for poly in obstacles.each() if poly.bbox().height()!=1200 or poly.bbox().width()<100000]).sized(500)
candidates = {}
for m in re.finditer(r"^    - (FILLER_\S+) (\S+__fillcap_(\d+)) .*?PLACED \( (\d+) (\d+) \)",filled,re.M):
    name, master, n, x, y = m.groups()
    candidates[name] = k.Box(int(x),int(y),int(x)+int(n)*1120,int(y)+7840)
boxes = k.Region(list(candidates.values()))
boxes.merged_semantics = False
unsafe = {poly.bbox() for poly in boxes.interacting(keepout).each()}
def replace(match):
    name = match[1]
    if name in candidates and candidates[name] in unsafe:
        return match[0].replace("__fillcap_","__fill_")
    return match[0]
final = re.sub(r"^    - (FILLER_\S+) .*",replace,filled,flags=re.M)
print("candidate decaps",len(candidates),"preserved",final.count("__fillcap_"))
(out/"substrate.def").write_text(final)
layout = k.Layout()
layout.read(str(out/"substrate.def"), options)
top = layout.top_cell()
assert top.name == "substrate"
masters = 0
for cell in list(layout.each_cell()):
    if cell.name.startswith("gf180"):
        src = k.Layout()
        src.read(str(p/"gds/7t"/(cell.name+".gds")))
        assert src.top_cell().name == cell.name and not src.top_cell().is_empty()
        cell.clear()
        cell.copy_tree(src.top_cell())
        masters += 1
    elif cell.is_empty():
        raise ValueError(cell.name)
print(masters, "masters", top.dbbox(), layout.layer_infos())
for layer in (34,35,36,38,42,40,46,41,81):
    assert not top.begin_shapes_rec(layout.layer(layer, 0)).at_end(), layer
top.write(str(out/"substrate.gds"))
