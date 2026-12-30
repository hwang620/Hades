"""Two GF180 transmission gates with a continuously powered 3.3 V well."""
import numpy as np

from . import sim

VDD, FLOOR, TOP = 3.3, 1.55, 2.70
SIZES = {"wide": (220, 770), "tiny": (5, 18)}


def circuit(n, p, diffusion=True):
    # Isolated 0.66 um diffusion extensions. NRD and NRS approximate
    # 0.48 um of current path between the gate and a row of contacts.
    def mos(name, pins, kind, width, m):
        squares = .48/width if diffusion else 0.
        area = width*.66
        perimeter = 2*(width+.66)
        return (f"M{name} {pins} {kind}mos_3p3 w={width}u l=.28u m={m} "
                f"ad={area}p as={area}p pd={perimeter}u ps={perimeter}u "
                f"nrd={squares} nrs={squares}\n")

    # Three tapered inverters. The intermediate true phase drives N.
    # Extra wire capacitance (0.25 fF/um) is an estimate, not extracted.
    stages = [(1, "en", "mid"), (max(1, round(n/10)), "mid", "gn"),
              (max(1, round(p/20)), "gn", "gp")]
    deck = f"""Storage transmission gate
.include design.ngspice
.param sw_stat_global=0 sw_stat_mismatch=0
.lib sm141064.ngspice typical
.temp 25
.option method=gear reltol=1e-6 abstol=1e-16 gmin=1e-16 trtol=2 chgtol=1e-17
Vdd dd 0 {VDD}
Vwell well 0 {VDD}
Vbank bank 0 1.55
Vcmd cmd 0 0
Rcmd cmd en 500
Ccmd en 0 12f
Cgn gn 0 {5*n}f
Cgp gp 0 {5*p}f
"""
    for m, gate, out in stages:
        deck += mos(out+"p", f"{out} {gate} dd dd", "p", 2.0, m)
        deck += mos(out+"n", f"{out} {gate} 0 0", "n", 1.0, m)
    deck += mos("bn", "bank gn bus 0", "n", 20, n)
    deck += mos("bp", "bank gp bus well", "p", 20, p)
    width = 20*(n+p)+sum(3*m for m, _, _ in stages)
    areas = dict(n_width_um=n*20, p_width_um=p*20, channel_um2=.28*width,
                 isolated_active_um2=1.60*width)
    return deck, areas


def resistance(tmp, deck):
    currents = (.00010, .00040, .00504)
    tests = [sign*i for i in currents for sign in (-1, 1)]
    commands = ["alter vcmd 3.3"]
    for k, current in enumerate(tests):
        sweep = ".01 3.29" if abs(current) <= .0004 else "1.55 2.7"
        commands += [f"alter ibus {current}", f"dc vbank {sweep} .01",
                     f"wrdata r{k} v(bus) i(vbank) i(vdd) i(vwell)", "destroy all"]
    sim.simulate(tmp, deck+"Ibus bus 0 0\n", "\n".join(commands))
    rows = []
    for k, current in enumerate(tests):
        v, bus, ib, idd, iw = np.loadtxt(tmp/f"r{k}").T
        r = (v-bus)/current
        assert len(v) == (329 if abs(current) <= .0004 else 116)
        assert min(r) > 0 and max(abs(current+ib)) < 2e-6
        assert min(bus) > 0 and max(bus) < VDD
        for tag, select in (("operating", (v >= FLOOR-1e-8) & (v <= TOP+1e-8)),
                            ("source", np.full(len(v), abs(current) <= .0004))):
            if select.any():
                rows.append(dict(range=tag, current_mA=current*1000, min_ohm=min(r[select]),
                    max_ohm=max(r[select]), worst_bank_V=v[select][r[select].argmax()],
                    worst_drop_mV=max(abs(v[select]-bus[select]))*1e3,
                    on_control_nW=VDD*1e9*max((-idd-iw)[select])))
    return rows


def extremes(tmp, deck, closed):
    # Ideal terminal clamps span both polarities. Open-state current is a
    # terminal bound, not a claim that all current enters the other bank.
    # In the off-state, omit fractional diffusion squares to avoid losing
    # sub-pA differences in the kA/V internal-node conductances.
    if closed:
        deck = deck.replace("Vcmd cmd 0 0", "Vcmd cmd 0 3.3")
        deck = deck.replace("abstol=1e-16", "abstol=1e-10")
    sim.simulate(tmp, deck+"Vbus bus 0 0\n",
                   "dc vbank 0 3.30 .05 vbus 0 3.30 .05\n"
                   "wrdata grid v(bus) i(vbank) i(vbus) i(vdd) i(vwell)")
    data = np.loadtxt(tmp/"grid")
    assert len(data) == 67**2 and np.isfinite(data).all()
    v, u, i, j, idd, iw = data.T
    span = abs(v-u)
    if closed:
        # No ESR. These clamp currents are not device current ratings.
        unequal = span > .001
        r = (u[unequal]-v[unequal])/i[unequal]
        assert min(r) > 0
        return dict(mismatch_min_ohm=min(r), mismatch_max_ohm=max(r),
                    clamped_peak_mA=max(abs(i))*1e3)
    leak = np.maximum(abs(i), abs(j))
    power = sum(np.maximum(-x, 0.) for x in (v*i, u*j, VDD*idd, VDD*iw))
    far = span > 1.
    return dict(points=len(v), off_nW=max(power)*1e9, terminal_nA=max(leak)*1e9,
                worst_bank_V=v[leak.argmax()], worst_bus_V=u[leak.argmax()],
                min_Gohm_1V=1e-9/max(leak[far]/span[far]))


def switching(tmp, deck):
    # 5 ns command slopes, 150 ns between edges, nominally equal rails.
    deck = deck.replace("abstol=1e-16", "abstol=1e-10")
    deck = deck.replace("Vcmd cmd 0 0", "Vcmd cmd 0 pulse(0 3.3 20n 5n 5n 145n 1u)")
    deck += "Vbus bus 0 1.55\n"
    commands = []
    volts = (0., .1, .5, 1., 1.3, 1.55, 1.8, 2., 2.2, 2.4, 2.55, 2.7, 3., 3.3)
    for k, v in enumerate(volts):
        commands += [f"alter vbank {v}", f"alter vbus {v}", "tran .25n 320n",
            f"wrdata t{k} v(gn) v(gp) i(vcmd) i(vdd) i(vwell) i(vbank) i(vbus)", "destroy all"]
    sim.simulate(tmp, deck, "\n".join(commands))
    rows = []
    for k, v in enumerate(volts):
        t, gn, gp, cmd, dd, well, a, b = np.loadtxt(tmp/f"t{k}").T
        assert abs(t[-1]-320e-9) < 1e-14
        # Bill all positive command current at the full 3.3 V driver rail.
        control = VDD*sum(np.maximum(0., -i) for i in (cmd, dd, well))
        banks = v*(np.maximum(0., -a)+np.maximum(0., -b))
        power = control+banks
        row = dict(bank_V=v, drive_pJ=sim.integrate(t, control, 0, t[-1]),
                   terminal_pJ=sim.integrate(t, banks, 0, t[-1]),
                   cycle_pJ=sim.integrate(t, power, 0, t[-1]))
        for edge, start, end, on in (("close", 20, 170, True), ("open", 170, 320, False)):
            ok = np.maximum(abs(gn-(VDD if on else 0)), abs(gp-(0 if on else VDD))) <= .01*VDD
            bad = np.flatnonzero((t >= start*1e-9) & (t < end*1e-9) & ~ok)
            assert len(bad) and t[bad[-1]+1] < end*1e-9
            row[edge+"_ns"] = t[bad[-1]+1]*1e9-start
            row[edge+"_pJ"] = sim.integrate(t, power, 0. if on else 170e-9, end*1e-9)
        assert abs(row["close_pJ"]+row["open_pJ"]-row["cycle_pJ"]) < 1e-6
        rows.append(row)
    return rows


def main():
    limits, loads, gates = [], [], []
    for size, fingers in SIZES.items():
        with sim.workspace() as tmp:
            deck, area = circuit(*fingers)
            off, _ = circuit(*fingers, diffusion=False)
            on = resistance(tmp, deck)
            gate = switching(tmp, deck)
            idle = extremes(tmp, off, False)
            closed = extremes(tmp, deck, True)
        peaks = {k: max(q[k] for q in gate) for k in gate[0] if k != "bank_V"}
        limits.append(dict(size=size, process="typical", temp_C=25, range="full", **area,
                           load_ohm=max(q["max_ohm"] for q in on if q["range"] == "operating"),
                           source_ohm=max(q["max_ohm"] for q in on if q["range"] == "source"),
                           on_control_nW=max(q["on_control_nW"] for q in on),
                           **closed, **idle, **peaks))
        loads.extend(dict(size=size, **row) for row in on)
        gates.extend(dict(size=size, **row) for row in gate)
        print(f"Switch {size}: {limits[-1]['load_ohm']:.4f} ohm load, "
              f"{limits[-1]['source_ohm']:.4f} ohm source, {peaks['cycle_pJ']:.4f} pJ cycle")
    sim.write("resistance.csv", loads)
    sim.write("gate.csv", gates)
    sim.write("switches.csv", limits)
    sim.compare("switches.csv", limits, ["size", "process", "temp_C", "range"],
                {"load_ohm": .0001, "source_ohm": .0001, "off_nW": .005, "terminal_nA": .005,
                 "close_ns": .2, "open_ns": .2, "close_pJ": .1, "open_pJ": .1,
                 "channel_um2": 1e-6, "isolated_active_um2": 1e-6})


if __name__ == "__main__":
    main()
