"""Run from the repository root after make mcu-boundary. Match waveform costs only."""
from scripts.boundary import images
from scripts.banks import sweep,BankConfig
from scripts.mcu import write,read,PUBLIC
import json


def main():
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    base=PUBLIC/"build"
    for append in [False,True]:
        name="matched_commit" if append else "matched"
        folder=base/name
        folder.mkdir(exist_ok=True)
        images(base,folder)
        if append:
            costs=json.loads((base/"boundary/costs.json").read_text())
            profiles=read(folder/"profiles.csv")
            for task in profiles[:12]:
                path=folder/"waves"/(task["name"]+".csv")
                pulses=read(path)
                for key in ["seal","finish","flip"]:
                    us,uj=costs[key]
                    c=round(us*8)
                    # Preserve both cycle count and total energy with integer uW samples.
                    p,r=divmod(round(uj*8e6),c)
                    pulses.append(dict(cycles=c-r,uW=p))
                    if r: pulses.append(dict(cycles=r,uW=p+1))
                    task["cycles"]=int(task["cycles"])+c
                    task["energy_uJ"]=float(task["energy_uJ"])+uj
                write(path,pulses)
            write(folder/"profiles.csv",profiles)
        jobs=[]
        for window in ("89.5","149.5"):
            jobs+=sweep([BankConfig.partition(esr_ohm=(2,4.5,9.5,18.5))],trace=PUBLIC/"inputs/traces"/(window+".csv"),firmware=folder,task="suite",step_us=25,startup="shaped",platform=json.loads((PUBLIC/"inputs/platform.json").read_text()),peak_uw=max(int(t["peak_uW"]) for t in read(folder/"profiles.csv")))
        write(base/(name+".csv"),jobs)
        print(name,len(jobs))


if __name__=="__main__":
    main()
