"""Fetch just the required GF180 files and openMSP430 RTL. Verify on every run."""

from concurrent.futures import ThreadPoolExecutor
from gzip import decompress
from hashlib import sha256
from http.client import IncompleteRead
import os
import tarfile
from pathlib import Path
from time import sleep
from urllib.request import urlopen

DEST = Path("build/deps")
# The private workstation image keeps its immutable mirror outside the checkout.
MIRROR = Path(os.environ.get("HADES_DEPS", "/opt/hades/deps"))
OFFLINE = "HADES_DEPS" in os.environ or MIRROR.is_dir()
RAW = "https://raw.githubusercontent.com/"
PDK = "google/globalfoundries-pdk-libs-gf180mcu_fd_pr"
PDK_REV = "9f992d5a9186d1f7820c58f039c484ad35b2edea"
MODELS = f"{RAW}{PDK}/{PDK_REV}/models/ngspice/"
LIB = (
    RAW + "The-OpenROAD-Project/OpenROAD-flow-scripts/"
    "5c761de72dd0d76d5b541b726afebaf98c8020b4/flow/platforms/gf180/lib/"
    "gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib.gz"
)
REVISION = "92c883abb4518dbc35b027e6cad5ffef5b2fbb81"
CORE = RAW + f"olgirard/openmsp430/{REVISION}/core/rtl/verilog/"
MODULES = """alu and_gate clock_gate clock_module clock_mux dbg dbg_hwbrk dbg_i2c
dbg_uart execution_unit frontend mem_backbone multiplier register_file scan_mux sfr
sync_cell sync_reset wakeup_cell watchdog""".split()
FILES = [f"omsp_{m}.v" for m in MODULES] + [
    "openMSP430.v",
    "openMSP430_defines.v",
    "openMSP430_undefines.v",
]
CORE_HASH = "f98b80bf61283932ee11609d4a581d5bc3df9134b4105b8dc9e06aec3d35689c"


def download(url):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=45) as response:
                return response.read()
        except (OSError, IncompleteRead):
            if attempt == 2:
                raise
            sleep(2**attempt)


def fetch_file(name, url, digest):
    path = DEST / name
    if path.exists() and sha256(path.read_bytes()).hexdigest() == digest:
        return
    if OFFLINE:
        data = (MIRROR / name).read_bytes()
    else:
        print("Fetching", name, flush=True)
        if url.startswith(MODELS):
            # Same pinned PDK revision, including hosts without raw GitHub access.
            mirror = f"https://cdn.jsdelivr.net/gh/{PDK}@{PDK_REV}/models/ngspice/{name}"
            try:
                with urlopen(mirror, timeout=20) as response:
                    data = response.read()
            except (OSError, IncompleteRead):
                data = download(url)
        else:
            data = download(url)
        if url.endswith(".gz"):
            data = decompress(data)
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"checksum mismatch for {MIRROR / name if OFFLINE else url}")
    path.write_bytes(data)


def core_hash(files):
    return sha256(
        b"".join(name.encode() + data for name, data in sorted(files.items()))
    ).hexdigest()


def core_archive():
    """Stream only the selected RTL into memory. Never extract archive paths."""
    url = f"https://codeload.github.com/olgirard/openmsp430/tar.gz/{REVISION}"
    wanted = {f"openmsp430-{REVISION}/core/rtl/verilog/{name}": name for name in FILES}
    files = {}
    with urlopen(url, timeout=45) as response, tarfile.open(fileobj=response, mode="r|gz") as tar:
        for member in tar:
            if member.name in wanted and member.isfile():
                files[wanted[member.name]] = tar.extractfile(member).read()
                if len(files) == len(wanted):
                    return files
    raise OSError("incomplete openMSP430 source archive")


def fetch_core():
    directory = DEST / "msp430"
    directory.mkdir(exist_ok=True)
    local = {p.name: p.read_bytes() for p in directory.glob("*.v")}
    if core_hash(local) == CORE_HASH:
        return
    if set(local) - set(FILES):
        raise ValueError(f"unexpected RTL in {directory}")
    if OFFLINE:
        files = {name: (MIRROR / "msp430" / name).read_bytes() for name in FILES}
    else:
        print("Fetching openMSP430", flush=True)
        try:
            files = core_archive()
        except (OSError, IncompleteRead, tarfile.TarError) as error:
            print(f"Archive unavailable ({error}), fetching individual RTL files", flush=True)
            with ThreadPoolExecutor(6) as pool:
                files = dict(zip(FILES, pool.map(download, [CORE + name for name in FILES])))
    if core_hash(files) != CORE_HASH:
        raise ValueError("openMSP430 checksum mismatch")
    for name, data in files.items():
        (directory / name).write_bytes(data)


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", action="store_true", help="openMSP430 Verilog")
    parser.add_argument("--models", action="store_true", help="GF180 ngspice models")
    parser.add_argument("--liberty", action="store_true", help="GF180 TT standard cell library")
    args = parser.parse_args()
    all_inputs = not any(vars(args).values())
    DEST.mkdir(parents=True, exist_ok=True)
    if args.models or all_inputs:
        fetch_file(
            "design.ngspice",
            MODELS + "design.ngspice",
            "8d9721a5bf8f079d3fddbd03339af9a0c84d4feb06db8e06465fbd02c7500508",
        )
        fetch_file(
            "sm141064.ngspice",
            MODELS + "sm141064.ngspice",
            "73fc67d38747d95ce03f3c2ba5f0a25c98f56a293363a9df4c971a3a28a3dcda",
        )
    if args.liberty or all_inputs:
        fetch_file(
            "gf180.lib", LIB, "6bbb58ef6a7747dfb6f9490e1260fb72df691c8bbd0850f0ce6239e462e9c853"
        )
    if args.core or all_inputs:
        fetch_core()
    print("Verified requested dependencies")


if __name__ == "__main__":
    main()
