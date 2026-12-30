"""Run the extracted GF180 calibration deck and replay READY on RTL and gates."""
from pathlib import Path
import re
import subprocess

import numpy as np

from analog import sim

OUT = Path("build/calibrated")
DECK = Path("calibrated/physical/calibration.cir").read_text()
PHASE_US = 96
END = 36 * PHASE_US
VDD = 3.3


def samples(t, rx):
    times = np.arange(1, 37) * PHASE_US - 0.25
    return (np.interp(times, t, rx) > VDD / 2).astype(int)


def calibrate():
    with sim.workspace() as tmp:
        (tmp / "calibration.cir").write_text(DECK)
        with (OUT / "ngspice.log").open("w") as log:
            subprocess.run(["ngspice", "-b", "calibration.cir"], cwd=tmp,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        trace = np.loadtxt(tmp / "trace")
    t = trace[:, 0] * 1e6
    assert t[-1] >= END - 0.01 and np.isfinite(trace).all()
    bits = samples(t, trace[:, 3])
    words = np.rint(np.interp(np.arange(1, 37)*PHASE_US - 0.25, t, trace[:, 1])).astype(int)
    bounds = []
    for start in (0, 18):
        code = 0
        for i in range(9):
            j = start + 2*i
            trial = code | (256 >> i)
            assert words[j] == (511 if start == 0 else 0) and words[j+1] == trial
            if not bits[j+1]:
                code = trial
        bounds.append(code)
    center = (sum(bounds) + 1) // 2
    np.savetxt(OUT / "trial.bits", bits, fmt="%d")
    result = subprocess.check_output(["vvp", OUT / "cal", f"+bits={OUT}/trial.bits",
                                      f"+center={center}"], text=True)
    trials = np.array([list(map(int, line.split()[1:])) for line in result.splitlines()
                       if line.startswith("TRIAL ")])
    assert "PASS calibrated" in result
    np.testing.assert_array_equal(trials[:, 1], words)
    np.testing.assert_array_equal(trials[:, 2], bits)
    # Integrate positive rail delivery. Digital power is from the routed
    # calibration VCD, with separate filler, header and support allowances.
    rails = np.maximum(0, -trace[:, 4:9] * [1.31, .99, VDD, 1.8, 1.3])
    joules_u = np.sum(np.diff(t) * (rails[1:] + rails[:-1]).sum(axis=1) / 2)
    joules_u += (131.64 + .31284983895 + .06 + .11601119867) * END / 1e6
    np.savetxt(OUT/"calibration.txt", np.c_[words, bits], fmt="%d")
    np.savetxt(OUT/"boot.txt", [center, joules_u])
    print("PASS calibration", flush=True)
    return center, words, bits


def admission(center, words, bits, bank, expected):
    # Keep the analog state from the first trial through reconnection.
    change = END + (480 + 33) * 0.125
    bench = DECK.split("Bbit0 d0")[0]
    for source, signal, values in [
        ("Vrst", "RESET", "0 3.3 3u 3.3 3.05u 0 3456.25u 0 3456.30u 3.3 3459.30u 3.3 3459.35u 0"),
        ("Vtr", "TRACK", "0 0 3.30u 0 3.35u 3.3 3456u 3.3 3456.05u 0 3459.60u 0 3459.65u 3.3"),
        ("Vinv", "INV", "0 3.3 3.30u 3.3 3.35u 0 3456u 0 3456.05u 3.3 3459.60u 3.3 3459.65u 0"),
    ]:
        bench, count = re.subn("(?m)^"+source+" .*$", f"{source} {signal} 0 pwl({values})", bench)
        assert count == 1
    events = [(i*PHASE_US, word) for i, word in enumerate(words)]
    events += [(END, min(511, center+56)), (change, center)]
    for i in range(9):
        points = []
        prev = None
        for t, word in events:
            level = VDD * ((word >> i) & 1)
            if prev != level:
                if prev is not None:
                    points.append(f"{t}u {prev}")
                points.append(f"{t+.01 if t else 0}u {level}")
                prev = level
        bench += f"Vbit{i} d{i} 0 PWL({' '.join(points)})\nRdrv{i} d{i} BIT{i} 1000\nCdrv{i} BIT{i} 0 50f\n"
    for i in range(4):
        bench += f"Vin{i} B{i} 0 PWL(0 2.1525 3457u 2.1525 3457.01u {bank})\n"
    bench += ".option klu trtol=7 abstol=1e-12 itl4=180 chgtol=1e-14 vntol=1e-6 reltol=0.0005"
    with sim.workspace() as tmp:
        sim.simulate(tmp, bench, f"tran .2u {change+130}u 0 .8u uic\nwrdata x v(rx) v(tap)")
        wave = np.loadtxt(tmp / "x")
    t, rx = wave[:, 0]*1e6, wave[:, 1]
    assert t[-1] >= change+129.99 and np.isfinite(wave).all()
    np.testing.assert_array_equal(samples(t, rx), bits)
    path = OUT / f"ready-{bank}.txt"
    np.savetxt(path, np.interp(change+np.arange(.0625, 120, .125), t, rx)>VDD/2, fmt="%d")
    log = subprocess.check_output(["vvp", OUT / "admission", f"+center={center}",
                                   f"+bfile={OUT}/trial.bits", f"+wave={path}",
                                   "+code=56", "+mask=0", f"+high={expected}"], text=True)
    assert log.splitlines()[0] == "LATENCY 33"
    _, _, first, grant, _ = map(int, log.splitlines()[1].split(","))
    assert grant == expected == int(rx[-1] > VDD/2)
    assert first == (512 if expected else -1)
    print("PASS admission", bank, flush=True)


if __name__ == "__main__":
    trial = calibrate()
    admission(*trial, 2.1, 0)
    admission(*trial, 2.2, 1)
