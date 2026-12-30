"""Export the integrated controller's GDS directly from KLayout."""
import os
from pathlib import Path

import pya

folder = Path(os.environ.get("ROUTE_DIR", "build/route"))
window = pya.Application.instance().main_window()
assembly = "hades" if os.environ.get("ASSEMBLY") else "substrate"
cv = window.load_layout(str(folder/(assembly+".gds")), 1)
assert cv.cell.name in ("HADES_4BANK","substrate")
view = window.current_view()
view.max_hier()
for key, value in {"background-color":"#000000", "text-visible":"false",
                   "grid-visible":"true", "grid-color":"#b3b6be", "grid-style1":"dots",
                   "grid-style2":"dots", "grid-axis-color":"#404048", "grid-micron":"20"}.items():
    view.set_config(key, value)

# GF180 layers. Show the rails in outline to keep lower metal visible.
styles = {14:(0x8F56FF,1), 22:(0xEF9934,4), 30:(0x926BFF,6), 33:(0xFFB638,0),
          34:(0x2435FF,4), 35:(0x49CFFF,0), 36:(0x2543EF,3), 38:(0x4FFFFB,0),
          42:(0x00D9E8,4), 40:(0xFA9B39,0), 46:(0xFFCC1D,1),
          41:(0xFFBB4D,0), 81:(0x00FFBC,1)}
if assembly=="hades":
    styles.update({30:(0x263EFF,4),49:(0x0D32E0,1),62:(0x00FDED,1),
                   75:(0xFD9706,4),117:(0x964CFF,1),46:(0x00F4E7,1),42:(0xF2CF14,4)})
aligned = (assembly == "hades" and os.environ.get("FAST_ROUTE")
           and cv.cell.dbbox().top < 810 and cv.cell.dbbox().bottom > 150)
if aligned:
    # Draw the upper metals in relief over the denser standard-cell layers.
    view.set_config("background-color", "#030712")
    styles.update({14:(0x6857A3,1),22:(0xB58349,4),30:(0x345DFF,4),
                   33:(0x997853,0),34:(0x1A349B,4),35:(0x3265A6,0),
                   36:(0x274BC6,3),38:(0x3674BB,0),40:(0x9D8A6E,0),
                   42:(0xEDBA53,4),46:(0x38E7DB,1),49:(0x244CEF,1),
                   62:(0x4DE9EF,1),75:(0xFFAB36,4),81:(0x5ABADD,1),
                   117:(0x956CC9,1)})
it = view.begin_layers()
while not it.at_end():
    layer = it.current()
    layer.visible = layer.source_layer in styles and (layer.source_datatype == 0 or layer.source_layer==117 and layer.source_datatype==5)
    if layer.visible:
        c, pattern = styles[layer.source_layer]
        layer.frame_color = c
        layer.fill_color = c
        layer.dither_pattern = pattern
        layer.width = 1
    view.set_layer_properties(it, layer)
    it.next()

views = [
    ("substrate",cv.cell.dbbox().enlarged(15),3200,3200),
    ("detail",pya.DBox(172,174,284,258),2400,1800),
    ("preview",cv.cell.dbbox().enlarged(15),900,900),
]
if assembly=="hades":
    views = [("hades",pya.DBox(-24,-10,636,890),3300,4500),
             ("front",pya.DBox(-24,476,636,872),3300,1980),
             ("front_small",pya.DBox(-24,476,636,872),1100,660),
             ("analog",pya.DBox(100,596,184,646),2352,1400),
             ("overview",pya.DBox(-24,-10,636,890),748,1020)]
if assembly=="hades" and os.environ.get("FAST_ROUTE"):
    frame = pya.DBox(-10,115,422,871)
    views = [("hades",frame,2592,4536),("overview",frame,576,1008),
             ("front",pya.DBox(-10,491,422,869),2592,2268)]
    if aligned:
        frame = pya.DBox(-15,129,390,828)
        views = [("hades",frame,2430,4194),("overview",frame,810,1398),
                 ("front",pya.DBox(-15,480,390,822),2430,2052)]
for name, box, width, height in views:
    view.set_config("grid-micron",str((box.width()*24)/width))
    view.resize(width, height)
    view.zoom_box(box)
    path = str(folder/(name+".png"))
    if aligned:
        samples = 4 if name == "overview" else 2
        view.save_image_with_options(path, width, height, 1, samples, 1/samples, box, False)
    else:
        view.save_image(path, width, height)
