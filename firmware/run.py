"""Compile firmware, simulate openMSP430 and verify generated MCU profiles."""
import csv
from hashlib import sha256
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile

from scripts.fetch import DEST, FILES, core_hash, fetch_file
from . import profile, service

SRC = Path("firmware")
OUT = Path("build/firmware")
CORE = OUT / "core"
INPUTS = Path("inputs/mcu")
TOOLCHAIN = "msp430-gcc-9.3.1.11_linux64"
TI = "https://software-dl.ti.com/msp430/msp430_public_sw/mcu/msp430/MSPGCC/9_3_1_2/export/"
ARCHIVE_SHA = "b60851b61565e3ddd2193298a3fac5120c2402597174106cc5f8482b9e9986e6"
CORE_SHA = "5735e688ae5764fb05d214f4ddee2c02e529a72c0050fd8d5aeaf1364a1b3ec0"
ROM_SHA = "f3d98f9b9560c8c5b5b6f33ede3123ba14f9fa61dc3c17f5ce846468614b94f6"


def compiler():
    name = "msp430-elf-gcc"
    local = DEST / TOOLCHAIN / "bin" / name
    candidates = [Path("/opt") / TOOLCHAIN / "bin" / name, local]
    if installed := shutil.which(name):
        candidates.append(Path(installed))
    for gcc in candidates:
        if gcc.is_file() and "9.3.1.11" in subprocess.check_output([gcc, "--version"], text=True):
            return gcc
    archive = TOOLCHAIN + ".tar.bz2"
    fetch_file(archive, TI + archive, ARCHIVE_SHA)
    with tarfile.open(DEST / archive) as package:
        package.extractall(DEST, filter="data")
    return local


def configure_core():
    CORE.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        text = (DEST / "msp430" / name).read_text()
        if name == "openMSP430_defines.v":
            for old, new in (("PMEM_SIZE_4_KB", "PMEM_SIZE_32_KB"),
                             ("DMEM_SIZE_1_KB", "DMEM_SIZE_8_KB")):
                text = text.replace("`define " + old, "//`define " + old)
                text = text.replace("//`define " + new, "`define " + new)
        (CORE / name).write_text(text)
    if core_hash({name: (CORE / name).read_bytes() for name in FILES}) != CORE_SHA:
        raise ValueError("unexpected 32 KiB ROM / 8 KiB RAM configuration")


def compile_bench(top, flags=()):
    extra = {
        "closed_tb": ["rtl/dispatch.sv", "rtl/substrate.sv", "rtl/intake.sv", "rtl/intake_fast.sv"],
        "resident_tb": ["rtl/resident.sv", "rtl/paced.sv"],
        "mixed_tb": ["rtl/hades.sv", "rtl/page_cursor.sv", "rtl/paced.sv"],
    }.get(top, [])
    subprocess.run(["iverilog", "-g2012", *flags, f"-I{CORE}", "-s", top, "-o", OUT / top,
                    SRC / "mcu.sv", SRC / f"{top}.sv", *extra,
                    *(CORE / name for name in sorted(FILES))],
                   check=True)


def link(gcc, name, sources):
    elf, binary, image = [OUT / f"{name}.{suffix}" for suffix in ("elf", "bin", "hex")]
    subprocess.run([gcc, "-mcpu=msp430", "-nostdlib", "-T", SRC / "memory.ld",
                    *sources, "-o", elf], check=True)
    subprocess.run([gcc.with_name("msp430-elf-objcopy"), "-O", "binary", elf, binary], check=True)
    data = binary.read_bytes()
    if name == "firmware" and sha256(data).hexdigest() != ROM_SHA:
        raise ValueError("14-task ROM digest mismatch")
    words = struct.unpack("<16384H", data)
    image.write_text("".join(f"{w:04x}\n" for w in words))
    symbols = subprocess.check_output([gcc.with_name("msp430-elf-nm"), "-n", elf], text=True)
    labels = {key: int(pc, 16) for pc, _, key in map(str.split, symbols.splitlines())}
    assert words[-1] == labels["_start"]
    return words, labels


def simulate(top, name):
    result = subprocess.run(["vvp", OUT / top, f"+rom={OUT}/{name}.hex", "+" + name],
                            stdout=subprocess.PIPE, text=True)
    if result.returncode:
        raise RuntimeError(result.stdout[-500:])
    return result.stdout.splitlines()


def save(name, columns, rows, ending="\n", *, compare=True):
    path = OUT / name
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator=ending)
        writer.writerow(columns.split())
        writer.writerows(rows)
    # Permit Git's LF normalization without tolerating any changed value.
    if compare and INPUTS.is_dir() and path.read_text() != (INPUTS / name).read_text():
        raise ValueError(f"{path} differs from {INPUTS / name}")


def check_groups():
    from scripts.kernels import config
    from scripts.replay import read

    with (OUT / "groups.txt").open("w") as stream:
        for t in read(INPUTS / "profiles.csv")[:12]:
            case, mask, tap = config("Hades", t)
            row = (int(t["id"]) << 20) | 0x94008 | (mask << 10) | (tap << 4)
            load = round((float(t["energy_uJ"]) - .25)*8e6)
            print(f"{row:06x}", case[-1], t["cycles"], t["result"], load, file=stream)
    compile_bench("resident_tb")
    for line in simulate("resident_tb", "firmware"):
        if line.startswith("PASS"):
            print(line)
            return
    raise ValueError("group verification did not finish")


def check_mixed():
    from scripts.replay import frames, read

    tasks = read(INPUTS / "profiles.csv")
    with (OUT / "mixed.txt").open("w") as stream:
        for word, *_ in frames("Hades", tasks):
            t = tasks[(int(word, 16) >> 20) - 1]
            load = round((float(t["energy_uJ"]) - .25) * 8e6)
            print(word, t["cycles"], t["result"], load, file=stream)
    compile_bench("mixed_tb")
    for line in simulate("mixed_tb", "firmware"):
        if line.startswith("PASS"):
            print(line)
            return
    raise ValueError("mixed queue verification did not finish")


def generate(writer=save):
    if not __debug__:
        raise RuntimeError("verification requires Python assertions enabled")
    configure_core()
    gcc = compiler()
    compile_bench("dispatch_tb")
    costs = []
    for name in ("ready", "dispatch", "checked", "gpio"):
        args = ["-DRECHECK"] if name == "checked" else []
        source = "dispatch" if name == "checked" else name
        rom, labels = link(gcc, name, [*args, SRC / "service" / f"{source}.S"])
        costs.extend(service.measure(name, rom, labels, simulate("dispatch_tb", name)))
    writer("service.csv", "name cycles energy_uJ result", costs)
    print(f"PASS {len(costs)} CPU service paths", flush=True)

    (OUT / "waves").mkdir(exist_ok=True)
    compile_bench("profile_tb")
    tasks = [SRC / "tasks" / f"{name}.c" for name in ("crypto", "signal", "workloads", "tiles")]
    link(gcc, "firmware", ["-O3", "-mmax-inline-shift=16", "-funroll-loops", "-frename-registers",
                           "-mhwmult=16bit", "-std=c11", "-Wall", "-Wextra", "-ffreestanding",
                           *tasks, "-lmul_16", "-lgcc"])
    profile.check(simulate("profile_tb", "firmware"), writer)


def main():
    generate()
    if INPUTS.is_dir():
        check_groups()
        check_mixed()
    else:
        print(f"Generated MCU profiles in {OUT}. Queue checks require local experiment inputs.")


if __name__ == "__main__":
    main()
