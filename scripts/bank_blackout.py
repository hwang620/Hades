"""Stress the shaped rail after loss of all sources at admission."""
import argparse
import csv
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from .bank_sensor import GRID, calibrate, curves, interpolate, safe_mv, TAP_MV
from .banks import BankConfig, ROOT, _images, _run, prefix_uj


def check(firmware, transfer, trials):
    rng = Random(98227)
    (ROOT / "build").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / "build") as tmp:
        folder = Path(tmp)
        names, paths = _images(firmware, folder)
        loads = [float(row.split()[1]) - .25 + prefix_uj("shaped") for row in paths]
        for n in range(1, 9):
            cfg = BankConfig.partition(n, esr_ohm=(2, 4.5, 9.5, 18.5) if n == 4 else 2)
            table, step, taps = calibrate(cfg, loads, curves(transfer))
            exe = (folder / "blackout").relative_to(ROOT).as_posix()
            _run(["cc", "-O3", "-std=c11", "-I.", f"-DSWEEP_BANKS={n}",
                  "tests/blackout.c", "-lm", "-o", exe])
            data = [f"{c} {r}" for c, r in zip(cfg.caps_uf, cfg.esr_ohm)]
            for path, tap in zip(paths[:12], taps):
                data.append(f"{folder.relative_to(ROOT).as_posix()}/{path} {trials}")
                # Approach the earliest possible grant from above along
                # different rays in V². Some banks start completely empty.
                threshold = safe_mv(tap) * step / TAP_MV
                for k in range(trials):
                    base = [rng.uniform(0, 1.56)**2 for _ in table]
                    weights = [rng.random()**4 for _ in table]
                    if k % 3 == 0:
                        weights = [float(j == k//3 % n) for j in range(n)]
                    if k % 3 == 1:
                        base = [rng.uniform(0, 1.56)**2] * n
                        weights = [1.] * n
                    elif k % 6 == 0:
                        base = [0.] * n
                    def voltage(x):
                        return [min(GRID[-1], v + w*x) for v, w in zip(base, weights)]
                    def signal(x):
                        return sum(interpolate(c, v) for c, v in zip(table, voltage(x)))
                    lo, hi = 0., GRID[-1] / max(weights)
                    if signal(hi) < threshold:
                        weights = [1.] * n
                        hi = GRID[-1]
                    if signal(hi) < threshold:
                        raise ValueError("unreachable reference")
                    for _ in range(42):
                        mid = (lo + hi) / 2
                        if signal(mid) >= threshold:
                            hi = mid
                        else:
                            lo = mid
                    data.append(" ".join(str(v**.5) for v in voltage(hi)))
            result = _run([exe], "\n".join(data) + "\n")
            for name, line in zip(names[:12], result.splitlines(), strict=True):
                count, low = line.split()
                if int(count) != trials or not 1.55 <= float(low) <= 3.3:
                    raise ValueError(f"invalid blackout result for {name}")
                yield dict(banks=n, task=name, passed=trials, min_bus_V=low)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, default=Path("build/firmware"))
    parser.add_argument("--transfer", type=Path)
    parser.add_argument("--trials", type=int, default=32)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("select at least one trial")
    rows = list(check(args.firmware, args.transfer, args.trials))
    path = ROOT / "build/banks/blackout.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    print("PASS", sum(r["passed"] for r in rows), "blackouts, minimum bus",
          min(float(r["min_bus_V"]) for r in rows), "V")
