"""Common GF180 batch simulation and frozen-table checks."""
import csv
import math
import subprocess
from contextlib import contextmanager
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import numpy as np

OUT = Path("build/analog")


@contextmanager
def workspace():
    with TemporaryDirectory() as d:
        tmp = Path(d)
        for model in ("design.ngspice", "sm141064.ngspice"):
            copyfile(Path("build/deps") / model, tmp / model)
        yield tmp


def simulate(tmp, circuit, commands):
    control = ".control\nset wr_singlescale\nset numdgt=12\nset num_threads=1\n"
    (tmp / "test.cir").write_text(f"{circuit}\n{control}{commands}\nquit\n.endc\n.end\n")
    result = subprocess.run(["ngspice", "-b", "test.cir"], cwd=tmp,
                            text=True, capture_output=True)
    if result.returncode or "Error" in result.stdout + result.stderr or "aborted" in result.stderr:
        raise RuntimeError(result.stdout[-400:] + result.stderr[-1000:])


def integrate(t, power, a, b):
    """Integrate over the closed window, returning pJ."""
    x = np.r_[a, t[(t > a) & (t < b)], b]
    y = np.interp(x, t, power)
    return float(np.sum(np.diff(x) * (y[:-1] + y[1:]) / 2) * 1e12)


def read(name):
    with (Path("inputs") / name).open() as f:
        return list(csv.DictReader(f))


def write(name, rows):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.12g}" if isinstance(v, (float, np.floating)) else v
                             for k, v in row.items()})


def compare(name, rows, keys, tolerances):
    """Compare independently measured values to the archived replay tables."""
    def index(records):
        table = {tuple(str(row[k]) for k in keys): row for row in records}
        assert len(table) == len(records), f"duplicate key in {name}"
        return table

    got, ref = index(rows), index(read(name))
    assert got.keys() == ref.keys(), f"case mismatch in {name}"
    for key, row in got.items():
        for field, tolerance in tolerances.items():
            a, b = float(row[field]), float(ref[key][field])
            assert math.isclose(a, b, abs_tol=tolerance), (name, key, field, a, b)
