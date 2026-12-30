"""Compare routed-controller replay with every native replay policy."""
import csv
import re
import subprocess
from statistics import geometric_mean

from scripts.kernels import COST, PLATFORM, POLICIES
from scripts.replay import INPUT, METHODS, OUT, WINDOWS, controls, read, workload, write


def power(folder="route", *, support_nw=None):
    lines = (OUT/folder/"power.rpt").read_text().splitlines()
    row, = [s.split() for s in lines if s.startswith("Total ")]
    assert any(s.startswith("Annotated ") and int(s.split()[1])>0 for s in lines)
    internal, switching, leakage = map(float, row[1:4])
    # Fixed periodic operating point, 12 rail powers (W), plus reference ladder.
    refresh = list(map(float,(OUT/folder/"refresh_2ms.txt").read_text().split()))
    assert len(refresh)==16 and all(x>=0 for x in refresh)
    sensor = sum(refresh[4:])*1e6 + 1.30*.53/90
    print(f"500 Hz sensor and ladder {sensor:.6f} uW")
    if support_nw is None:
        support_nw = PLATFORM["controller"]["support_nW"] + PLATFORM["isolated"]["matrix_nW"]
    overhead = support_nw / 1000
    # OpenROAD writes the timing netlist before physical filler insertion.
    lib = (OUT/"deps/gf180.lib").read_text()
    assert "leakage_power_unit : 1uW" in lib
    costs = {cell:float(v) for cell,v in re.findall(
        r"cell\((\w+__fill(?:cap)?_\d+)\) \{[^}]*?value : \"([0-9.e+-]+)", lib)}
    cells = re.findall(r"- FILLER_\S+ (\w+)", (OUT/folder/"substrate.def").read_text())
    assert cells and costs
    filler = sum(costs[c] for c in cells)
    print(f"Physical fillers {filler:.6f} uW")
    return (internal+switching)/8, leakage*1e6+sensor+overhead+filler


def evaluate(tasks):
    assert tasks == read(OUT/"firmware/profiles.csv")
    for task in tasks:
        name = task["name"]+".csv"
        assert (OUT/"firmware/waves"/name).read_text() == (INPUT/"mcu/waves"/name).read_text()
    pulse, idle = power()
    (_, _, remap, toggle, link), timing = controls("Isolated", PLATFORM, COST)
    print(f"Controller {pulse*1e6:.3f} pJ/edge, standby including sensor {idle:.5f} uW")
    cases = []
    lines = workload(tasks)
    for task in [*tasks[:12], dict(id=0, name="Mixed")]:
        for scale, step in [(1,25), (1,50), (.5,25), (2,25)]:
            for i,w in enumerate(WINDOWS[1:],1):
                config = [i,1,0,0,47,2,step,0,idle,scale*pulse,remap,toggle,link,0,
                          *timing,9,task["id"],0,1,0]
                lines.append(" ".join(map(str,config)))
                cases.append(dict(task=task["name"], window=w, step_us=step, clock_scale=scale))
    result = subprocess.run([OUT/"vlt/Vsubstrate","--kernels"], text=True, check=True,
                            input="\n".join(lines)+"\n", stdout=subprocess.PIPE)
    rows = []
    for case, row in zip(cases,csv.DictReader(result.stdout.splitlines()),strict=True):
        values = {k:float(v) if "." in v else int(v) for k,v in row.items()}
        values["active_edges"] = values.pop("checks")
        assert values["min_bus_V"] >= 1.55 and values["min_reserve_uJ"]>0
        assert values["completed"]>0 and values["aborted"]==0
        assert values["controller_uJ"] > pulse*case["clock_scale"]*values["active_edges"]
        if case["task"]=="Mixed":
            assert values["rounds"]==values["completed"]//14
        rows.append({**case, **values})
    write("integrated_runs.csv",rows)
    return rows


def report(tasks, rows, prefix="integrated"):
    native = read(OUT/"kernel_runs.csv")
    mixed = read(OUT/"runs.csv")
    ratios, summary = [], []
    for scale,step in [(1,25),(1,50),(.5,25),(2,25)]:
        for suite, methods in [("Single",POLICIES),("Mixed",METHODS)]:
            names = [t["name"] for t in tasks[:12]] if suite=="Single" else ["Mixed"]
            for method in methods:
                block = []
                for name in names:
                    live = [r for r in rows if r["task"]==name and r["clock_scale"]==scale
                            and r["step_us"]==step]
                    ref = [r for r in (mixed if name=="Mixed" else native)
                           if r.get("task","Mixed")==name and r["method"]==method
                           and int(r["step_us"])==step and float(r["window"]) in WINDOWS[1:]]
                    assert len(live)==len(ref)==2
                    for a,b in zip(live,ref,strict=True):
                        assert a["window"]==float(b["window"])
                        assert abs(a["trace_uJ"]-float(b["trace_uJ"]))<1e-6
                    energy = sum(r["terminal_uJ"] for r in live)*1e-6
                    ref_energy = sum(float(r["terminal_uJ"]) for r in ref)*1e-6
                    x = sum(r["completed"] for r in live)
                    y = sum(int(r["completed"]) for r in ref)
                    block.append(dict(task=name, method=method, step_us=step, clock_scale=scale,
                                      integrated=x, baseline=y, integrated_jobs_J=x/energy,
                                      baseline_jobs_J=y/ref_energy, efficiency_ratio=(x/energy)/(y/ref_energy),
                                      ratio=x/y, gain_pct=100*(x/y-1)))
                ratios.extend(block)
                gm = geometric_mean(r["ratio"] for r in block)
                summary.append(dict(suite=suite, method=method, step_us=step, clock_scale=scale,
                                    integrated=sum(r["integrated"] for r in block),
                                    baseline=sum(r["baseline"] for r in block),
                                    efficiency_ratio=geometric_mean(r["efficiency_ratio"] for r in block),
                                    ratio=gm, gain_pct=100*(gm-1),
                                    wins=sum(r["ratio"]>1 for r in block),
                                    ties=sum(r["ratio"]==1 for r in block),
                                    losses=sum(r["ratio"]<1 for r in block)))
    write(prefix+"_ratios.csv",ratios)
    write(prefix+"_summary.csv",summary)
    for r in summary:
        if r["step_us"]==25 and r["clock_scale"]==1:
            print("{suite:7} {method:18} {integrated:5} / {baseline:5} {ratio:.4f}x "
                  "{gain_pct:+6.2f}% {wins}/{ties}/{losses}".format(**r))


if __name__ == "__main__":
    tasks = read(INPUT/"mcu/profiles.csv")
    report(tasks,evaluate(tasks))
