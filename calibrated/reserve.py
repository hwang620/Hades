"""Offline shared-rail admission certificate for the four-bank GF180 host."""
from math import ceil
import numpy as np
from firmware.closed import TAP, CAP
from scripts.banks import prefix_uj

# 1.55 V at the MCU plus the 10 mV reverse-blocking path.
FLOOR = 1.56
LIFT_V = 2 * 1.25  # RF reservoir turn-on reflected to the bank side
BIN = .01  # uJ
GUARD = .004  # same voltage allowance as the original calibration


def certificate(tasks, table, working_voltage=LIFT_V):
    assert table.shape == (331,4) and np.isfinite(table).all()
    energy = .5*CAP*np.maximum(0,(np.arange(331)/100)**2-FLOOR**2)
    # At the limiting rail, .5*C*(v²-f²) <= C*v*(v-f) for v >= f.
    # Thus shared energy above max(C*R)*Ppeak guarantees sufficient bus
    # power even if the entire usable charge resides on the weakest branch.
    peak = (max(max(float(t['peak_uW']) for t in tasks),7800)+1.46)*1e-6
    loss = CAP*18.5*peak
    targets = []
    for t in tasks:
        cost = float(t['energy_uJ'])-.25+prefix_uj('shaped')
        support = 1.46e-6*(int(t['cycles'])+50)/8
        targets.append(1.10*(cost+support+.15+loss))
    # Maximize sensor drop over every allocation below each energy
    # budget. Round each branch up in both energy and voltage.
    n = ceil(max(targets)/BIN)
    idx = np.searchsorted(energy, np.arange(1,n+1)*BIN)
    bound = np.zeros(n)
    for curve in table.T:
        high = np.maximum.accumulate(curve)[idx]
        bound = np.array([np.max(high[:j+1]+bound[j::-1]) for j in range(n)])
    codes = [ceil((bound[ceil(e/BIN)-1]+GUARD)/TAP) for e in targets]
    assert all(0<c<64 for c in codes)
    if working_voltage is not None:
        # Edge-side working point for sustained demand. Two equal banks
        # near the RF lift turn-on voltage, the other two fully discharged.
        # This target only raises a certified tap. The digital descriptor
        # and runtime comparator still use one 6-bit code per task.
        if not FLOOR <= working_voltage <= 3.3:
            raise ValueError("working voltage outside storage range")
        for i, target in enumerate(targets):
            high = np.sqrt(working_voltage**2 + target/CAP)
            branch = [np.interp(high,np.arange(331)/100,curve) for curve in table.T]
            peak = max(branch[a]+branch[b]+sum(table[0,j] for j in range(4) if j not in (a,b))
                       for a in range(4) for b in range(a+1,4))
            # Saturate only the operating-point request, never the safety bound.
            codes[i] = max(codes[i],min(63,ceil((peak+GUARD)/TAP)))
    return codes,targets,[bound[ceil(t/BIN)-1]+GUARD for t in targets]
