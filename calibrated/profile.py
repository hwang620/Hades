"""Map live application cycles and memory writes onto the GF180 power states."""
from pathlib import Path
from itertools import groupby
import csv
import subprocess

OUT = Path("build/calibrated")
FIRMWARE = Path("build/public/build/firmware")
# Reference MCU state IDs, read and write power in uW. TT, 8 MHz.
# Source: firmware.calibrate, trace=power, with the GF180 SRAM model.
STATES = {2000:(1351,1351), 2500:(1634,1634), 4300:(1677,1677),
          5500:(1782,1782), 6800:(7736,8360), 7200:(1830,1830), 7800:(2010,2010)}


def main():
    core = FIRMWARE/"core"
    bench = OUT/"profile"
    (OUT/"waves").mkdir(parents=True,exist_ok=True)
    subprocess.run(["iverilog","-g2012","-DAMS_PROFILE",f"-I{core}","-s","profile_tb",
                    "-o",bench,"firmware/mcu.sv","firmware/profile_tb.sv",
                    *sorted(core.glob("omsp*.v")),core/"openMSP430.v"],check=True)
    log = subprocess.check_output(["vvp",bench,f"+rom={FIRMWARE}/firmware.hex"],text=True)
    with (FIRMWARE/"profiles.csv").open() as f:
        tasks=list(csv.DictReader(f))[:12]
    loads=[]
    for line in log.splitlines():
        if line.startswith("LOAD "):
            _,state,wr=line.split()
            loads.append(STATES[int(state)][int(wr)])
        elif line.startswith("DONE "):
            _,task,cycles,_,_,result=line.split()
            row=tasks[int(task)-1]
            assert (task,cycles,result.lower()) == (row["id"],row["cycles"],row["result"].lower())
            assert len(loads)==int(cycles)
            row.update(energy_uJ=f"{.25+sum(loads)/8e6:.9f}",peak_uW=max(loads))
            with (OUT/"waves"/(row["name"]+".csv")).open("w",newline="") as f:
                w=csv.writer(f)
                w.writerow(["cycles","uW"])
                w.writerows((len(list(group)),power) for power,group in groupby(loads))
            loads=[]
            if int(task)==12:
                break
    else:
        raise ValueError("incomplete MCU trace")
    with (OUT/"profiles.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=tasks[0])
        w.writeheader()
        w.writerows(tasks)


if __name__=="__main__":
    main()
