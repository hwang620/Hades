"""Exercise the extracted 5LM GF180 device netlist. Interconnect RC is excluded."""
import os
from pathlib import Path
import re

import numpy as np
from analog import sim

out = Path(os.environ.get("ROUTE_DIR","build/route"))
raw = (out/"frontend.ext").read_text().replace("\n+ ", " ")
names = {a:b for a,b in re.findall(r"^\* net (\d+) (\S+)",raw,re.M)}
names = {k:{"VSS":"0"}.get(v,v) for k,v in names.items()}
gates = []
sums = set()
circuit = ["""GF180 distributed sensor from GDS
.include design.ngspice
.param sw_stat_global=0 sw_stat_mismatch=0
.lib sm141064.ngspice typical
.lib sm141064.ngspice res_typical
.lib sm141064.ngspice mimcap_typical
.temp 25
.option tnom=25 method=gear reltol=1e-5 abstol=1e-14 num_threads=1
Vdd VDD 0 3.3
Vcore VDD18 0 1.8
Vhi HI 0 1.30
Vb OFF 0 .45
Vtap TAP 0 1.25
Cload READY 0 100f"""]
for line in raw.splitlines():
    if line.startswith("M$"):
        _,d,g,s,b,*params = line.split()
        params[0] = {"nfet_03v3":"nmos_3p3","pfet_03v3":"pmos_3p3"}[params[0]]
        if params[0]=="nmos_3p3":
            assert names.get(b)=="0", line
        if names.get(g)=="VDD" and params[0]=="nmos_3p3":
            sums.add(s)
        circuit.append(" ".join(["X"+line.split()[0].replace("$",""), *(names.get(t,"n"+t)
                                for t in (d,g,s,b)),*params]))
    if line.startswith("R$"):
        key,a,b,sub,_,model,length,width = line.split()
        assert names[sub]=="0" and model=="ppolyf_u_3k"
        # Explicit 25 C linear equivalent of the model's zero-voltage-
        # coefficient body, two terminal resistances and two FOX shunts.
        l,w = float(length[2:-1])+.1864,float(width[2:-1])-.04512
        resistance = (3000*l+2*33.16)/w
        frac = 3000*l/(3000*l+2*33.16)
        tc1 = frac*(-.001669823)+(1-frac)*(-.003763316)
        tc2 = frac*3.74326e-6+(1-frac)*9.81166e-6
        shunt = 8.85e-5*l*w*.5e-12
        tag=key.replace("$","")
        a,b=names.get(a,"n"+a),names.get(b,"n"+b)
        circuit.append(f"{tag} {a} {b} {resistance} tc1={tc1} tc2={tc2}\nC{tag}a {a} 0 {shunt}\nC{tag}b {b} 0 {shunt}")
    if line.startswith("C$"):
        key,a,b,_,model,area,peri = line.split()
        size = float(peri[2:-1])/4
        assert model=="cap_mim_2f0fF" and abs(size**2-float(area[2:-1]))<1e-5
        if size<30:
            gates.append("n"+b)
        circuit.append(f"X{key.replace('$','')} {names.get(a,'n'+a)} {names.get(b,'n'+b)} "
                       f"mim_2p0fF c_length={size}u c_width={size}u")
assert len(circuit)==1+67+234+8 and len(gates)==4
assert len(sums)==1
sum_node = "n"+sums.pop()
clocks = """Vrst RESET 0 pwl(0 3.3 3u 3.3 3.05u 0)
Vtr TRACK 0 pwl(0 0 3.30u 0 3.35u 3.3)
Vinv INV 0 pwl(0 3.3 3.30u 3.3 3.35u 0)"""
base = "\n".join(circuit+[clocks])
probe = " ".join(f"v({g})" for g in gates)
stimulus = [f"Vin{i} B{i} 0 {v}" for i,v in enumerate((1.50,1.9,2.4,3.3))]
bench = base+"\n"+"\n".join(stimulus)
(out/"extracted.cir").write_text(bench+"\n.tran 1u 10m\n.end\n")
with sim.workspace() as tmp:
    for temp in (25,85,-20):
        sim.simulate(tmp,bench.replace(".temp 25",f".temp {temp}"),
                     "tran 1u 10m 0 2u\nwrdata hold "+probe+" v(READY) i(Vin0) i(Vin1) i(Vin2) i(Vin3)")
        data=np.loadtxt(tmp/"hold")
        a,b,h,c=[np.array([np.interp(t,data[:,0],v) for v in data.T[1:5]])
               for t in (32e-6,1e-3,.002,.010)]
        assert max(abs(c-a))<.002 and np.all(np.diff(a)>.03)
        q=-np.trapezoid(data[:,6:],data[:,0],axis=0)
        print(temp, "32us",a,"1ms drift mV",(b-a)*1000,"2ms drift mV",(h-a)*1000,"10ms drift mV",(c-a)*1000,
              "10ms charge pC", q*1e12)
        np.savetxt(out/f"hold_{temp}.csv",data,delimiter=",",header="s,g0,g1,g2,g3,ready,i0,i1,i2,i3")
    # Sweep all banks together after sampling. The lower plate tracks
    # input changes continuously during the high-impedance phase.
    ramp = base+"\n"+"\n".join(f"Vin{i} B{i} 0 pwl(0 1.5 35u 1.5 535u 3.3 1035u 1.5)" for i in range(4))
    sim.simulate(tmp,ramp,"tran .1u 1040u\nwrdata ramp v(B0) "+probe+" v(ready)")
    rampdata=np.loadtxt(tmp/"ramp")
    t,v,*g,y=rampdata.T
    z=np.flatnonzero(np.diff(y>1.65))
    print("Crossings",t[z],v[z],"gain",[(max(u)-np.interp(35e-6,t,u))/1.8 for u in g])
    np.savetxt(out/"ramp.csv",rampdata,delimiter=",",header="s,V,g0,g1,g2,g3,ready")
    assert len(z)==2 and v[z[0]]>v[z[1]] and y[-1]<.3
    assert all(.10<(max(u)-np.interp(35e-6,t,u))/1.8<.11 for u in g)
    # Input charge in the second and third periods, including reset.
    periodic = base.split("Vrst RESET")[0]+"""Vrst RESET 0 pulse(0 3.3 .3u 50n 50n 3u 1m)
Vtr TRACK 0 pulse(3.3 0 0 50n 50n 3.6u 1m)
Vinv INV 0 pulse(0 3.3 0 50n 50n 3.6u 1m)
"""
    loads=" i(Vin0) i(Vin1) i(Vin2) i(Vin3) i(Vrst) i(Vtr) i(Vinv) i(Vb) i(Vdd) i(Vcore) i(Vhi) i(Vtap)"
    periodic += "\n".join(stimulus)
    for ms in (1,2):
        sim.simulate(tmp,periodic.replace(" 1m)",f" {ms}m)"),f"tran .25u {3*ms}m\nwrdata repeat "+probe+" v(READY) v(RESET) v(TRACK) v(INV)"+loads)
        data=np.loadtxt(tmp/"repeat")
        t=data[:,0]
        volts=np.ones_like(data[:,9:])*[1.5,1.9,2.4,3.3,0,0,0,.45,3.3,1.8,1.3,1.25]
        volts[:,4:7]=data[:,6:9]
        mask=t>=ms*.001
        q=-np.trapezoid(data[mask,9:13],t[mask],axis=0)/2
        mean=np.trapezoid(np.maximum(0,-volts[mask]*data[mask,9:]),t[mask],axis=0)/(.002*ms)
        print(ms,"ms refresh Q pC",q*1e12,"input Gohm relative to OFF",(volts[0,:4]-.45)*ms*1e-12/q)
        print("Average uW by source",mean*1e6,"total",sum(mean)*1e6)
        assert (q>0).all()
        for i in range(3):
            assert all(abs(np.interp(i*ms*.001+.00004,t,v)-target)<.002 for v,target in
                       zip(data[:,1:5].T,[.562,.6045,.658,.753],strict=True))
        np.savetxt(out/f"refresh_{ms}ms.txt",np.r_[q,mean])

    # Single-input transient lookup for the system replay. Use the same
    # precharge for every bank, then ramp just one bank over 660 us.
    curves=[]
    for i in range(4):
        wave = base+"\n"+"\n".join(f"Vin{j} B{j} 0 "+(
            "pwl(0 0 36u 0 696u 3.3)" if j==i else "1.5") for j in range(4))
        sim.simulate(tmp,wave,f"tran .1u 700u\nwrdata one v(B{i}) v({sum_node})")
        _, bank, value = np.loadtxt(tmp/"one").T
        curves.append(np.interp(np.arange(331)*.01,bank,value))
    values=np.array(curves).T
    drops=values[150]-values
    print("Sum at 1.5, 3.3 V", values[150], values[150].mean()-drops[-1].sum(),
          "min change",np.diff(drops[150:],axis=0).min())
    np.savetxt(out/"sc_startup.txt",drops,fmt="%.12g")
    # Check against static points after switch release and at end of hold.
    tests=np.vstack(([0]*4,[180]*4,[40]*4,
                     np.random.default_rng(2026).integers(0,181,(16,4))))
    errors=[]
    for pins in tests:
        wave = base+"\n"+"\n".join(f"Vin{j} B{j} 0 {1.5+.01*n}" for j,n in enumerate(pins))
        sim.simulate(tmp,wave,f"tran 1u 2m\nwrdata point v({sum_node}) v(ready)")
        ts,actual,ready=np.loadtxt(tmp/"point").T
        predicted=values[150].mean()-drops[150+pins,np.arange(4)].sum()
        errors.append(np.interp([36e-6,999e-6,1999e-6],ts,actual)-predicted)
    print("Max sum residual (36 us, 999 us, 1999 us) mV",np.max(np.abs(errors),axis=0)*1000)
    np.savetxt(out/"sc_residuals.csv",np.column_stack((1.5+.01*tests,errors)),delimiter=",",
               header="B0,B1,B2,B3,36us_error_V,999us_error_V,1999us_error_V")
    assert np.max(abs(np.array(errors)))<.004
    # Calibrate the effective decision point with equal voltages on four banks.
    # Each 0.2 mV/us TAP ramp spans the expected crossing, well after reset.
    trips=[]
    for v in np.arange(1.5,2.151,.05):
        target=values[150].mean()-drops[round(v*100)].sum()
        drive=f"pwl(0 {target-.012} 36u {target-.012} 156u {target+.012})"
        wave=base.replace("Vtap TAP 0 1.25","Vtap TAP 0 "+drive)
        wave+="\n"+"\n".join(f"Vin{j} B{j} 0 {v}" for j in range(4))
        sim.simulate(tmp,wave,f"tran .05u 158u\nwrdata tap v(tap) v({sum_node}) v(ready)")
        ts,tap,meas,ready=np.loadtxt(tmp/"tap").T
        idx,=np.flatnonzero((ts[1:]>36e-6)&(np.diff((ready>1.65).astype(int))==1))+1
        trips.append([v,target,meas[idx],tap[idx],tap[idx]-target])
    offset=np.median(np.array(trips)[::2,-1])
    error=max(abs(np.array(trips)[:,-1]-offset))
    print("Dynamic TAP offset and residual mV",offset*1e3,error*1e3)
    assert error<.004
    np.savetxt(out/"sc_trip.csv",trips,delimiter=",",header="bank_V,predicted_V,measured_V,trip_V,offset_V")
    np.savetxt(out/"sc_taps.txt",values[150].mean()+offset-.00125*np.arange(64))
    # Temperature sensitivity of the actual comparator at one fixed TAP.
    # Rising and falling crossings include finite ramp speed and delay.
    temperature=[]
    for temp in (-20,25,85):
        if temp==25:
            test=rampdata
        else:
            sim.simulate(tmp,ramp.replace(".temp 25",f".temp {temp}"),
                         "tran .1u 1040u\nwrdata sweep_data v(B0) "+probe+" v(ready)")
            test=np.loadtxt(tmp/"sweep_data")
        dv=np.diff((test[:,-1]>1.65).astype(int))
        up=np.flatnonzero((test[1:,0]>36e-6)&(dv==1))
        down=np.flatnonzero((test[1:,0]>36e-6)&(dv==-1))
        pair=[test[idx[0],1] if len(idx)==1 else float("nan") for idx in (up,down)]
        print("Temperature",temp,"rising, falling (V)",pair)
        temperature.append([temp,*pair,int(np.interp(36e-6,test[:,0],test[:,-1])>1.65)])
    np.savetxt(out/"sc_temperature.csv",temperature,delimiter=",",header="temp_C,up_V,down_V,ready_at_36us")
    # One external TAP trim per temperature, using a single 1.83 V anchor.
    # Keep the original common-mode sweep as an independent test stimulus.
    trims=[]
    for temp in (-20,25,85):
        anchor=base.replace(".temp 25",f".temp {temp}")+"\n"
        anchor+="\n".join(f"Vin{j} B{j} 0 1.83" for j in range(4))
        sim.simulate(tmp,anchor,f"tran .1u 80u\nwrdata anchor v({sum_node})")
        center=np.loadtxt(tmp/"anchor")[-1,1]
        # A slow external reference ramp finds the local comparator offset.
        drive=f"pwl(0 {center-.008} 36u {center-.008} 436u {center+.008})"
        tune=anchor.replace("Vtap TAP 0 1.25","Vtap TAP 0 "+drive)
        sim.simulate(tmp,tune,"tran .2u 440u\nwrdata tune v(tap) v(ready)")
        ts,taps,ready=np.loadtxt(tmp/"tune").T
        crossing,=np.flatnonzero((ts[1:]>36e-6)&(np.diff((ready>1.65).astype(int))==1))+1
        ref=taps[crossing]
        trial=ramp.replace(".temp 25",f".temp {temp}").replace("Vtap TAP 0 1.25",f"Vtap TAP 0 {ref}")
        sim.simulate(tmp,trial,"tran .1u 1040u\nwrdata trimmed v(B0) v(ready)")
        ts,bank,ready=np.loadtxt(tmp/"trimmed").T
        edges=np.flatnonzero((ts[1:]>36e-6)&np.diff(ready>1.65))
        print("External TAP",temp,ref,"crossings",bank[edges],flush=True)
        assert len(edges)==2 and ready[-1]<.3 and bank[edges[0]]>bank[edges[1]]
        trims.append([temp,ref,*bank[edges]])
    np.savetxt(out/"sc_trim.csv",trims,delimiter=",",header="temp_C,tap_V,up_V,down_V")
