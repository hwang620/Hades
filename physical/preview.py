"""Export the native KLayout viewport with make physical-preview."""
from pathlib import Path

import pya

window = pya.Application.instance().main_window()
cellview = window.load_layout("physical/connected.gds", 1)
if cellview.cell.name != "HADES_CONNECTED":
    raise RuntimeError("Unexpected GDS top cell")

view = window.current_view()
view.max_hier()
view.set_config("text-visible", "false")
view.resize(3200, 1920)
view.zoom_fit()
output = Path("build/physical/layout.png")
output.parent.mkdir(parents=True, exist_ok=True)
view.save_image(str(output), 3200, 1920)
