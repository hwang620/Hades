"""Cross-check scheduled bursts using the live openMSP430 and no harvest during execution."""
import csv
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess
import re

from firmware.run import compiler


def rows(path):
    with Path(path).open() as f:
        return list(csv.DictReader(f))


def verify(d):
    n=int(d["quota"])
    data=subprocess.check_output(["vvp","build/firmware/closed_tb","+switched", "+probe", "+address="+symbols[kernels[int(d["id"])-1]],
           "+batch="+d["id"],"+quota="+d["quota"],"+tap="+d["tap"]], text=True)
    test=re.search(r"PASS task=(\d+) jobs=(\d+) gap_cycles=(\d+) energy_uJ=(\S+)",data)
    assert test and (test[1],test[2])==(d["id"],d["quota"])
    assert int(test[3])==4*(n-1)
    energy=float(tasks[int(d["id"])-1]["energy_uJ"])
    assert abs(float(test[4])-(n*energy-(n-1)*(.25-.0039))) < 1e-6
    assert float(test[4])<float(d["budget_uJ"])
    fetch=re.findall(r"FETCH task=(\d+) ready_to_kernel_ns=(\d+) grant_to_kernel_ns=(\d+)",data)
    assert len(fetch)==n and all(i==d["id"] for i,_,_ in fetch), data
    assert int(fetch[0][1])==int(fetch[0][2])+625
    return test[0]+" first_ready_to_kernel_ns="+fetch[0][1]+" grant_to_kernel_ns="+fetch[0][2]


if __name__=="__main__":
    kernels="bitcnt crc32 math_kernel qsort_kernel dijkstra patricia aes sha fft search jpeg gsm".split()
    names=subprocess.check_output([compiler().with_name("msp430-elf-nm"),"build/firmware/firmware.elf"],text=True)
    symbols={r[2]:r[0] for r in map(str.split,names.splitlines()) if len(r)==3}
    tasks=rows("build/firmware/profiles.csv")
    out=Path(os.environ.get("ROUTE_DIR","build/fast"))
    choices=rows(out/os.environ.get("DESCRIPTORS",out.name+"_descriptors.csv"))
    assert [row["task"] for row in choices]==[t["name"] for t in tasks[:12]]+["Mixed"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(verify,choices[:12]):
            print(result,flush=True)
