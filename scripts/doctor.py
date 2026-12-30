"""Check the local tools and inputs without fetching or changing anything."""

import argparse
import os
from importlib import import_module
from pathlib import Path
import platform
from shutil import which
import sys

from scripts.fetch import MIRROR, OFFLINE

RAW = (
    "setupb_merged_2010_11_3_2010_11_24.mat",
    "rf-obstruction.trace",
    "kinetic_M2_day2.csv",
    "TP001_env1_computed_combined.csv",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--sta", default="sta")
    parser.add_argument("--traces", default="")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    print(platform.system(), platform.machine(), "Python", platform.python_version())
    core = [t for t in (args.cc, "make", "iverilog", "vvp") if not which(t)]
    if sys.version_info < (3, 11) or not __debug__:
        core.append("Python >= 3.11 with assertions enabled")
    if not args.full:
        tools = ("g++", "verilator", "ngspice", os.getenv("OPENVAF", "openvaf"))
        core.extend(tool for tool in tools if not which(tool))
        for lib in ("numpy", "scipy", "h5py"):
            try:
                import_module(lib)
            except (ImportError, OSError):
                core.append(lib)
    if core:
        sys.exit("Missing build dependencies: " + ", ".join(core))
    print("Core tools available")
    print("Dependency source:", MIRROR if OFFLINE else "local build cache or pinned downloads")
    extra = [t for t in ("ngspice", "yosys", args.sta, "klayout", "gzip", "cmp") if not which(t)]
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        extra.append("x86-64 Linux for the supplied MSP430 compiler")
    if sys.version_info < (3, 12):
        extra.append("Python >= 3.12")
    for name in ("numpy", "scipy", "klayout.db"):
        try:
            mod = import_module(name)
            print(name, mod.__version__)
        except (ImportError, OSError) as err:
            extra.append(f"{name} ({err})")
    if not args.traces or not all((Path(args.traces) / f).is_file() for f in RAW):
        extra.append("TRACE_DIR containing all four recordings")
    if OFFLINE and not MIRROR.is_dir():
        extra.append(f"offline dependency directory {MIRROR}")
    if extra:
        print("Missing for make full:", ", ".join(extra))
        if args.full:
            sys.exit(1)
    else:
        print("Extended tools and trace files found. Run make full to verify measurements.")


if __name__ == "__main__":
    main()
