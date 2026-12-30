"""Pinned GF180MCU physical verification rules for the 5LM frontend."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import klayout.db as db

from scripts.fetch import DEST, MIRROR, OFFLINE, RAW, core_hash, download

REV = "b3eb7dd810646bf8f6b570626cee62048a799c9f"
URL = RAW + f"fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv/{REV}/klayout/lvs/"
DIGEST = "95e0e1c7b770c077b801112379c696cc05137374564e08f533c6280cb7d5e15d"
FILES = ["gf180mcu.lvs"] + [f"rule_decks/{name}.lvs" for name in """
bjt_connections bjt_derivations bjt_extraction custom_classes devices_connections
diode_extraction efuse_connections efuse_derivations efuse_extraction general_connections
general_derivations layers_definitions mimcap_connections mimcap_derivations mimcap_extraction
mos_connections mos_derivations mos_extraction mos_sab_derivations mos_sab_extraction
moscap_derivations moscap_extraction res_connections res_derivations res_extraction
substrate_connections""".split()]


def rules():
    directory = DEST / "gf180-pv"
    mirror = MIRROR / directory.name
    if OFFLINE and not mirror.is_dir():
        mirror = Path.home()/".cache"/"hades"/directory.name/REV
    files = {name: (directory/name).read_bytes() for name in FILES if (directory/name).is_file()}
    if core_hash(files) != DIGEST:
        if OFFLINE:
            files = {name: (mirror/name).read_bytes() for name in FILES}
        else:
            with ThreadPoolExecutor(6) as pool:
                files = dict(zip(FILES, pool.map(download, [URL+name for name in FILES])))
        if core_hash(files) != DIGEST:
            raise ValueError("GF180MCU LVS rule checksum mismatch")
        (directory/"rule_decks").mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (directory/name).write_bytes(data)
    return (directory/"gf180mcu.lvs").resolve()


# Translate only device model tokens between the ngspice and PV libraries.
MODELS = {"nmos_3p3": "nfet_03v3", "pmos_3p3": "pfet_03v3", "mim_single_2p0fF": "cap_mim_2f0fF"}


def schematic(out):
    lines = (out/"frontend.cir").read_text().splitlines()
    for i, line in enumerate(lines):
        if line.startswith(("M", "C")):
            fields = line.split()
            pos = 5 if line.startswith("M") else 3
            fields[pos] = MODELS[fields[pos]]
            lines[i] = " ".join(fields)
    path = out/"frontend-pv.cir"
    path.write_text("\n".join(lines)+"\n")
    return path


def check_frontend(report):
    # The Ruby CLI in KLayout 0.30.0 lacks flag_missing_ports.
    # Run that check on the saved cross-reference with Python KLayout.
    lvs = db.LayoutVsSchematic()
    lvs.read(str(report))
    layout = lvs.netlist().top_circuit()
    reference = lvs.reference.top_circuit()
    if not lvs.flag_missing_ports(reference):
        raise ValueError(f"Pin mismatch in {report}")
    if layout.name != "FRONTEND" or layout.pin_count() != reference.pin_count() or layout.pin_count() != 14:
        raise ValueError("Unexpected frontend or port count")
    for pin in layout.each_pin():
        net = layout.net_for_pin(pin.id())
        other = lvs.xref().other_net_for(net)
        if not other or other.name != net.name or other.name != pin.name():
            raise ValueError(f"Port mismatch at {pin.name()}")
    print("PASS 14 frontend ports")


    # Inspect actual extracted terminals, independently of SPICE net numbers.
    bodies = Counter()
    for device in layout.each_device():
        model = device.device_class().name
        if model == "cap_mim_2f0fF":
            continue
        terminal = "W" if model == "ppolyf_u_3k" else "B"
        bodies[model,device.net_for_terminal(terminal).name] += 1
    expected = {("nfet_03v3","VSS"):55, ("ppolyf_u_3k","VSS"):234,
                ("pfet_03v3","VDD"):6, ("pfet_03v3","VDD18"):6}
    if bodies != expected:
        raise ValueError(f"Unexpected frontend body connections: {bodies}")
    print("PASS 55 NMOS and 234 resistor bodies on VSS, 6 PMOS each on VDD and VDD18")
