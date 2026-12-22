"""GF180 5LM. Four switched-capacitor dividers, sensor, guard and controller."""
from collections import defaultdict
from pathlib import Path
from math import ceil, sqrt
import os
import klayout.db as db

out = Path(os.environ.get("ROUTE_DIR","build/route"))
compact = os.environ.get("FAST_ROUTE") == "1"
ordered = compact and os.environ.get("BANK_PORTS") == "4"
src = db.Layout()
src.read("physical/connected.gds")
layout = db.Layout()
layout.dbu = .0005
top = layout.create_cell("FRONTEND")
metal = (0,34,36,42,46,81)
cut = (0,35,38,40,41)
ports = defaultdict(list)
spice = ["* Distributed analog frontend",
         ".subckt FRONTEND VDD VDD18 VSS HI OFF TAP B0 B1 B2 B3 READY RESET TRACK INV"]
bus = {n: 662 + 2*i for i,n in enumerate(
    "VDD VSS VDD18 READY G0 G1 G2 G3 SUM BN P X REF B0 B1 B2 B3 OFF HI TAP RESET TRACK INV PL0 PL1 PL2 PL3".split())}


if ordered:
    # Neighboring switch groups reuse disjoint PL and B spans. Gate buses
    # approach the sensor on separate tracks from opposite sides.
    for j in range(4):
        bus[f"PL{j}"] = 645
        bus[f"B{j}"] = 647
        bus[f"G{j}"] = (651,649,650,652)[j]
    bus.update(OFF=653, RESET=655, TRACK=657, INV=659, VSS=661, VDD=663,
               VDD18=665, READY=665, P=665, X=665, SUM=667, REF=669,
               BN=671, HI=673, TAP=675)


def coord(x):
    return round(x*200)*10


def rect(layer,x1,y1,x2,y2,dt=0):
    top.shapes(layout.layer(layer,dt)).insert(db.Box(*map(coord,(x1,y1,x2,y2))))


def track(m,x,y,u,v,w=.5):
    assert x==u or y==v
    rect(metal[m],min(x,u)-w/2,min(y,v)-w/2,max(x,u)+w/2,max(y,v)+w/2)


def via(x,y,a,b,pad=True):
    for m in range(a,b):
        rect(cut[m],x-.13,y-.13,x+.13,y+.13)
    if pad:
        for m in range(a,b+1):
            d = .4 if m==5 else .2
            rect(metal[m],x-d,y-d,x+d,y+d)


def attach(n,x,y):
    track(4,x,y,x,bus[n])
    via(x,bus[n],3,4)
    ports[n].append(x)


def label(m,n,x,y):
    top.shapes(layout.layer(metal[m],10)).insert(db.Text(n,coord(x),coord(y)))


def resistor(n,a,b,x,meg):
    # Size with the GF180 3k typical model including terminal resistance.
    # Even series count brings both ends of every array to the south.
    count = 2*ceil(meg*1e6*.95488/(3000*120*2))
    length = round(((meg*1e6*.95488/count-66.32)/3000-.1864)*200)/200
    pitch = 1.46 if compact else 1.6
    y = 682 if ordered else 730
    right = x+(count-1)*pitch
    rect(62,x-1.1,y-1.5,right+1.1,y+length+1.5)
    rect(49,x-.85,y-.1,right+.85,y+length+.1)
    for h,z in ((y,-1),(y+length,1)):
        rect(31,x-.8,h,right+.8,h+1.2*z)
    last = a
    for i in range(count):
        u = x+i*pitch
        rect(30,u-.5,y-.95,u+.5,y+length+.95)
        rect(110,u-.55,y,u+.55,y+length,5)
        for h in (y-.6,y+length+.6):
            rect(33,u-.11,h-.11,u+.11,h+.11)
            track(1,u,h,u,h)
        if i:
            h = y-.6 if i%2==0 else y+length+.6
            track(1,u-pitch,h,u,h)
        nxt = b if i==count-1 else f"{n}_{i}"
        spice.append(f"R{n}_{i} {last} {nxt} VSS ppolyf_u_3k W=1u L={length:g}u")
        last=nxt
    for name,u in ((a,x),(b,right)):
        via(u,y-.6,1,4)
        attach(name,u,y-.6)
    print(n, count, length, "um")
    return right+6.4


def capacitor(n,bottom,gate,x,ff):
    # M4 bottom plate, FuseTop, via4 and M5. Plate dimensions include fringe.
    d=round((sqrt(.9532**2+4*1.99*ff)-.9532)/3.98*200)/200
    y=546
    rect(46,x-3,y-1,x+d+1,y+d+1)
    rect(75,x,y,x+d,y+d)
    for datatype in (5,10):
        rect(117,x-.3,y-.3,x+d+.3,y+d+.3,datatype)
    for name,u in ((bottom,x-2),(gate,x+2)):
        contact = y+d-2 if ordered else y+2
        via(u,contact,4,5,False)
        h=635 if compact else 630
        track(5,u,contact,u,h,.8)
        via(u,h,4,5)
        attach(name,u,h)
    spice.append(f"C{n} {bottom} {gate} mim_single_2p0fF W={d}u L={d}u")


# Reuse the original MOS geometry. Gate inputs G0-G3 remain independent.
tx,ty = (169.67,610) if ordered else (115.33,610)
device = src.cell("RAIL_SENSOR")
for idx in src.layer_indices():
    info = src.get_info(idx)
    if info.datatype==10:
        continue
    top.shapes(layout.layer(info)).insert(device.shapes(idx),db.Trans(coord(tx),coord(ty)))
mos = Path("physical/evidence/sensor.cir").read_text().splitlines()[2:-2]
assert len(mos)==51
spice.extend(mos)
for j,y in enumerate((3.21,6.36,10.29,13.44)):
    x=tx+27.76
    u=tx+38+2*j
    via(x,ty+y,2,3)
    track(3,x,ty+y,u,ty+y,.38)
    via(u,ty+y,3,4)
    attach(f"G{j}",u,ty+y)
for name,x,y,first in [("VSS",52.74,12.82,3),("SUM",.84,12.82,3),
                      ("BN",1.87,16.04,2),("P",6.31,17.38,2),
                      ("REF",8.87,18.05,2),("X",12.41,16.04,2),
                      ("VDD",19.34,19.39,3),("READY",22.83,20.73,2),
                      ("VDD18",34.65,18.72,2)]:
    via(tx+x,ty+y,first,4)
    attach(name,tx+x,ty+y)
def switch(name,x,d,g,s,pmos=False):
    # Individual bulk tie, .6 um gate length and one M4 drop per terminal.
    y=641
    bulk="VDD" if pmos else "VSS"
    implant=31 if pmos else 32
    w=1.0 if pmos else .5
    if pmos:
        rect(21,x-3,y-1.2,x+2,y+1.2)
    rect(22,x-1.3,y-w/2,x+1.3,y+w/2)
    rect(implant,x-1.52,y-w/2-.25,x+1.52,y+w/2+.25)
    rect(30,x-.3,y-w/2-.4,x+.3,y+1.5)
    rect(22,x-2.45,y-.25,x-1.95,y+.25)
    rect(63-implant,x-2.65,y-.45,x-1.75,y+.45)
    for node,u,v in ((bulk,x-2.2,y),(s,x-1,y),(d,x+1,y),(g,x,y+1.2)):
        rect(33,u-.11,v-.11,u+.11,v+.11)
        track(1,u,v,u,v)
        via(u,v,1,4)
        attach(node,u,v)
    model="pmos_3p3" if pmos else "nmos_3p3"
    spice.append(f"M{name} {d} {g} {s} {bulk} {model} W={w}u L=.6u")


for j in range(4):
    b,g,plate=f"B{j}",f"G{j}",f"PL{j}"
    if ordered:
        # Leave the center channel clear for the READY line on M4.
        x = 16.14 + 90*j
    else:
        x=(24,128.33,222.33,316.33)[j] if compact else 215+100*j
    capacitor(f"FF{j}",plate,g,x,820)
    separation = 25.5 if ordered else (30 if compact else 32)
    capacitor(f"PAD{j}","OFF",g,x+separation,6800)
    if ordered:
        x += 26
    elif compact and j==1:
        x=72
    switch(f"RG{j}",x+8,g,"RESET","OFF")
    switch(f"RP{j}",x+14,plate,"RESET","OFF")
    switch(f"TN{j}",x+20,plate,"TRACK",b)
    switch(f"TP{j}",x+26,plate,"INV",b,True)
x=16.97 if ordered else 29
x=resistor("BN","HI" if compact else "VDD18","BN",x,60)
x=resistor("TAP","TAP","REF",x,22.5)
x=resistor("SUM","HI","SUM",x,4.8)
spans = defaultdict(list)
for name,xs in ports.items():
    y=bus[name]
    pad = .6 if ordered else 2
    left, right = min(xs)-pad, max(xs)+pad
    for lo, hi, other in spans[y]:
        assert left > hi+1 or right < lo-1, (name, other, y)
    spans[y].append((left, right, name))
    track(3,left,y,right,y)
    if name in spice[1].split()[2:]:
        label(3,name,left,y)
spice.extend([".ends FRONTEND",".end"])
(out/"frontend.cir").write_text("\n".join(spice)+"\n")
top.write(str(out/"frontend.gds"))
print("Analog",top.dbbox())

# Hierarchical block assembly with the backup guard and routed controller.
module = layout.create_cell("HADES_4BANK")
module.insert(db.CellInstArray(top.cell_index(),db.Trans()))
top=module
gx, gy0 = (206.4, 508) if ordered else (160.48, 515)
for name,cell,x,y in (("GUARD",src.cell("RAIL_GUARD"),gx,gy0),
                       ("CONTROL",None,20,20)):
    if cell is None:
        digital=db.Layout()
        digital.read(str(out/"substrate.gds"))
        cell=digital.top_cell()
    target=layout.create_cell(name)
    target.copy_tree(cell)
    trans=db.Trans(coord(x),coord(y))
    if compact and name=="CONTROL":
        trans=db.Trans(db.Trans.M0,coord(x),coord(499))
    top.insert(db.CellInstArray(target.cell_index(),trans))
if compact:
    # The compact floorplan flips the controller to face the frontend.
    def edge_pin(net,lo,hi):
        pos, = [s.text.trans.disp for s in target.shapes(layout.layer(46,10)).each()
                if s.is_text() and s.text.string==net]
        assert pos.y==coord(.26) and coord(lo)<=pos.x<=coord(hi)
        return 20+pos.x*layout.dbu
    rdy=edge_pin("ready",119,122)
    back=edge_pin("backup_ok",211,214)
    if ordered:
        # Straight guard drop and a central READY channel between banks 1 and 2.
        ready = tx + 22.83
        track(4,rdy,498.9,rdy,505,.28)
        track(4,rdy,505,ready,505,.28)
        track(4,ready,505,ready,ty+20.73,.28)
        qx, qy = gx+24.72, gy0+22.95
        track(4,back,498.9,back,qy,.28)
        track(4,back,qy,qx,qy,.28)
        via(qx,qy,2,4)
    else:
        track(4,rdy,498.9,rdy,510,.28)
        track(4,rdy,510,117.4,510,.28)
        track(4,117.4,510,117.4,610,.28)
        track(4,117.4,610,138.16,610,.28)
        track(4,138.16,610,138.16,630.73,.28)
        track(4,back,498.9,back,507,.28)
        track(4,back,507,185.2,507,.28)
        track(4,185.2,507,185.2,537.95,.28)
        via(185.2,537.95,2,4)
else:
    for net,x,y in (("ready",138.16,630.73),("backup_ok",185.2,537.95)):
        assert any(s.is_text() and s.text.string==net and
                   s.text.trans.disp.x==coord(x-20) and s.text.trans.disp.y==coord(449.74)
                   for s in target.shapes(layout.layer(46,10)).each())
        track(4,x,469.9,x,y,.28)
        if net=="backup_ok":
            via(x,y,2,4)
# The second VSS stripe from the top of the 364 um die is the top
# stripe at 312 um. The compact placement is reflected in Y.
for name,x,h,gy,px in (("VDD",8,214.52 if compact else 394.08,520.19,173.58),
                       ("VSS",14,(259.32 if os.environ.get("PULSE_ROUTE") else 169.72) if compact else 438.88,516.17,161.38)):
    if ordered:
        # Use the nearest two supply stripes on the 344 um controller.
        x, h = (4,394.08) if name=="VDD" else (9,438.88)
        px += gx - 160.48
        gy += gy0 - 515
    track(5,x,h,50,h,1.2)
    via(x,h,4,5)
    track(4,x,h,x,bus[name],1.2)
    via(x,bus[name],3,4)
    track(3,x,bus[name],min(ports[name]),bus[name])
    via(x,gy,4,5)
    via(px,gy,3,5)
    track(5,x,gy,px,gy,.8)
top.write(str(out/"hades.gds"))
print("Assembly",top.dbbox())
