"""Reproduce timer sensitivities with the same GF180 task waveforms on both rails."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import geometric_mean
from tempfile import TemporaryDirectory

from .banks import ROOT, BankConfig, _images, _run, _window, sweep
from .replay import read

PUBLIC = Path("build/public")
DEFAULT = PUBLIC / "build/gf180-mcu"


def compare_period(hz, divider, ccr0):
    if not math.isfinite(hz) or hz <= 0 or divider not in (1, 2, 4, 8) or not 1 <= ccr0 <= 65535:
        raise ValueError("require a positive clock, /1, /2, /4 or /8 divider and 16-bit CCR0 > 0")
    return (ccr0 + 1) * divider * 1e6 / hz


def fields(folder, clock, period, first, step, por, threshold, free_running, adc_sample, idle_model, one_shot):
    # TI SLAS704G tables 5-9, 5-10, 5-22, 5-23. At 3 V,
    # nAs * V = nJ. Wake charge excludes software. BOR includes rail start.
    irq = json.loads((folder/("free.json" if free_running else "irq.json")).read_text())
    rt = json.loads((folder/"runtime.json").read_text())
    # At 8 MHz LPM0 retains SMCLK. LPM3 uses VLO. The alternate port
    # load is for isolating the timer effect from the sleep-current effect.
    wake = (.4 + 1.5/8, .0044*3) if clock=="smclk" else (7, .0165*3)
    idle = 38.010 if idle_model=="port" else (160*3 if clock=="smclk" else .4*3)
    if idle_model in ("clocked","stopped"):
        idle=json.loads((folder/"idle.json").read_text())[idle_model]
    # External rail sense at Ax with REFON=0. CPU parked in LPM0 during MODCLK.
    adc_us = .1 + adc_sample + 2.6
    adc = (adc_us, adc_us*(145*3 + 160*3)*1e-6)
    stages = [(1000, .075*3), rt["init"], irq["init"], rt["resume"], wake,
              irq["entry"], irq["sample"], adc, irq["pass"], irq["restore"],
              rt["activate"], rt["first"], rt["dispatch"], rt["after_resume"], irq["fail"]]
    if first <= sum(x[0] for x in stages[4:10]) or not 1.8 <= por <= threshold <= 3.3:
        raise ValueError("unsupported timer period or supply thresholds")
    data = [int(free_running), int(one_shot), period, first, step, threshold, por, idle]
    data.extend(x for pair in stages for x in pair)
    if not all(math.isfinite(x) and x>0 for x in data[2:]):
        raise ValueError("invalid MCU model")
    return data


def write(path, rows):
    with path.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def audit(row):
    assert row["boots"]-row["lost_state"] in (0,1)
    assert row["off_uJ"]==0
    assert row["resumes"]<=row["passed"] and row["resumes"]<=row["lost_state"]
    assert 0<=row["wakes"]+row["pending_irq"]-row["irq"]<=1
    assert row["passed"]+row["rejected"]==row["returns"]
    assert row["returns"]<=row["adc_samples"]<=row["irq"]<=row["returns"]+1
    assert row["irq"]+row["coalesced"]+row["dropped"]==row["compares"]
    assert row["completed"]+row["aborted"]<=row["grants"]<=row["completed"]+row["aborted"]+1
    assert row["aborted_app_uJ"]<=row["app_uJ"]+1e-8
    assert row["min_bus_V"]>=1.55
    elapsed=sum(v for k,v in row.items() if k.endswith("_us"))
    assert abs(elapsed-3e6)<1e-4
    load=sum(v for k,v in row.items() if k.endswith("_uJ") and k not in ("terminal_uJ","aborted_app_uJ"))
    assert abs(load-row["terminal_uJ"])<1e-5


def simulate(folder, trace, specs, timers, peak):
    tasks = read(folder/"profiles.csv")[:12]
    with TemporaryDirectory(dir=ROOT/"build") as tmp:
        path=Path(tmp)
        prefix=path.relative_to(ROOT).as_posix()
        _window(trace,path)
        _, images=_images(folder,path,limit=peak)
        lines=[prefix+"/trace.csv",*(prefix+"/"+i for i in images)]
        meta=[]
        for name,values in specs.items():
            for task in tasks:
                lines.append(" ".join(map(str,[task["id"],*values])))
                meta.append((name,task["name"]))
        output=_run(["build/replay","--mcu"],"\n".join(lines)+"\n")
    rows=[]
    for (name,task),raw in zip(meta,csv.DictReader(output.splitlines()),strict=True):
        row={k:float(v) if "." in v else int(v) for k,v in raw.items()}
        audit(row)
        _,wkup,*_=specs[name]
        assert not wkup or not row["pending_irq"]
        assert row["wakes"]<=row["irq"]+1
        # At most one ADC conversion can be truncated by the window.
        adc_us=specs[name][8+2*7]
        assert -1e-5<=row["adc_us"]-row["adc_samples"]*adc_us<=adc_us+1e-5
        rows.append(dict(trace=trace.name,task=task,profile=name,source=timers[name]["source"],
                         timer_irq=row["irq"],adc_irq=0,period_us=specs[name][2],
                         initial_us=specs[name][3],standby_uW=specs[name][7],**row))
    return rows


def report(rows, out):
    # Never substitute an epsilon for zero completions. Pool both exposure
    # windows per task, then compute the unweighted geometric mean of ratios.
    details=[]
    totals=[]
    for name in dict.fromkeys(r["profile"] for r in rows):
        for t in dict.fromkeys(r["task"] for r in rows):
            def total(m,k):
                return sum(r[k] for r in rows if r["task"]==t and r["profile"]==m)
            n,e=total(name,"completed"),total(name,"terminal_uJ")
            h,j=total("Hades","completed"),total("Hades","terminal_uJ")
            details.append(dict(profile=name,task=t,completed=n,irq=total(name,"irq"),
                terminal_uJ=e,tasks_per_s=n/6,tasks_per_J=n*1e6/e if e else None,
                irq_per_task=total(name,"irq")/n if n else None,
                throughput=h/n if n else None,efficiency=h*e/(n*j) if n else None))
        group=[r for r in details if r["profile"]==name]
        def gm(k):
            return geometric_mean(r[k] for r in group) if all(r[k] for r in group) else None
        totals.append(dict(profile=name,completed=sum(r["completed"] for r in group),
                           irq=sum(r["irq"] for r in group),throughput=gm("throughput"),
                           efficiency=gm("efficiency")))
        print(totals[-1])
    write(out/"mcu_tasks.csv",details)
    write(out/"mcu_summary.csv",totals)
    breakdown=[]
    for name in dict.fromkeys(r["profile"] for r in rows if r["profile"]!="Hades"):
        raw=[r for r in rows if r["profile"]==name]
        def add(*keys):
            return sum(r[k] for k in keys for r in raw)
        wake=add("osc_uJ")
        timer=add("entry_uJ","sample_uJ","adc_uJ","isr_uJ","restore_uJ")
        runtime=add("setup_uJ","init_uJ","recovery_uJ","activate_uJ","first_uJ",
                    "dispatch_uJ","after_resume_uJ")
        active=add("app_uJ")
        sleep=add("sleep_uJ")
        boot=add("boot_uJ")
        total=active+timer+wake+runtime+sleep+boot
        assert math.isclose(total+add("remaining_uJ","platform_uJ","path_loss_uJ"),
                            add("terminal_uJ"),abs_tol=1e-5)
        breakdown.append(dict(profile=name,wakes=add("wakes"),pending=add("pending_irq"),
                              rejected=add("rejected"),boot_uJ=boot,wake_uJ=wake,timer_uJ=timer,
                              runtime_uJ=runtime,app_uJ=active,sleep_uJ=sleep,mcu_uJ=total,
                              wake_timer_fraction=(wake+timer)/total if total else None))
    write(out/"mcu_energy.csv",breakdown)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--firmware",type=Path,default=DEFAULT)
    p.add_argument("--inputs",type=Path,default=PUBLIC/"inputs")
    p.add_argument("--output",type=Path,default=PUBLIC/"build/lifecycle")
    p.add_argument("--clock",choices=("smclk","aclk"),default="smclk")
    p.add_argument("--hz",type=float)
    p.add_argument("--divider",type=int,default=1)
    p.add_argument("--ccr0",type=int)
    p.add_argument("--free-running",action="store_true",help="leave timer running during service")
    p.add_argument("--idle",choices=("port","ti","clocked","stopped"),default="port")
    p.add_argument("--source",choices=("ta0-wkup","ta1-pdc"),default="ta1-pdc",
                   help="single management source, re-armed wakeup or periodic")
    p.add_argument("--por",type=float,default=1.8)
    p.add_argument("--threshold",type=float,default=2.6)
    p.add_argument("--sample-us",type=float,default=1.)
    p.add_argument("--step-us",type=float,default=25)
    p.add_argument("--startup",choices=("standard","shaped"),default="shaped")
    args=p.parse_args()
    if not __debug__ or not 1<=args.sample_us or not .125<=args.step_us<=50:
        p.error("enable assertions, sample >= 1 us and step in [0.125,50] us")
    folder=args.firmware
    timers={}
    specs={}
    def case(name,clock,hz,divider,ccr0,free=False,idle="port",wake=False):
        period=compare_period(hz,divider,ccr0)
        first=ccr0*divider*1e6/hz
        source=("ta0-wkup" if wake else args.source) if clock=="smclk" else "aclk-sensitivity"
        if source=="ta0-wkup" and free:
            p.error("a one-shot wake must stop on admission")
        if clock=="aclk" and args.source=="ta0-wkup":
            p.error("upstream TA0 uses SMCLK")
        timers[name]=dict(source=source,clock=clock,hz=hz,divider=divider,ccr0=ccr0,
                          free_running=free,idle=idle,first_us=first,period_us=period)
        specs[name]=fields(folder,clock,period,first,args.step_us,args.por,
                           args.threshold,free,args.sample_us,idle,source=="ta0-wkup")
    if args.ccr0 is None:
        if (args.hz is not None or args.free_running or args.clock!="smclk" or
                args.divider!=1 or args.idle!="port" or args.source!="ta1-pdc"):
            p.error("set --ccr0 for a custom timer")
        case("SMCLK-20ms","smclk",8e6,4,40000)
        case("SMCLK-10ms","smclk",8e6,2,40000)
        case("SMCLK-1ms","smclk",8e6,1,8000)
        case("ACLK-20ms","aclk",9400,1,188)
        case("SMCLK-1ms-free","smclk",8e6,1,7999,True)
        case("TA0-1ms","smclk",8e6,1,8000,wake=True)
        case("GF-clocked-20ms","smclk",8e6,4,40000,idle="clocked")
        case("GF-stopped-20ms","aclk",9400,1,188,idle="stopped")
        case("TI-LPM0-20ms","smclk",8e6,4,40000,idle="ti")
        case("TI-LPM3-20ms","aclk",9400,1,188,idle="ti")
    else:
        hz=args.hz if args.hz is not None else (8e6 if args.clock=="smclk" else 9400)
        if args.idle in ("ti","clocked","stopped") and hz!=(8e6 if args.clock=="smclk" else 9400):
            p.error("current model requires the characterized clock frequency")
        case("custom",args.clock,hz,args.divider,args.ccr0,args.free_running,args.idle)
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"config.json").write_text(json.dumps(dict(args=vars(args),timers=timers,
                                                   profiles=specs),default=str,indent=2))
    peak=max(int(r["peak_uW"]) for r in read(folder/"profiles.csv"))
    if not 0<peak<=50000:
        raise ValueError("invalid characterized peak")
    platform=json.loads((args.inputs/"platform.json").read_text())
    _run(["make","-s","build/replay"])
    design=BankConfig.partition(esr_ohm=(2,4.5,9.5,18.5))
    rows=[]
    for window in ("89.5","149.5"):
        trace=args.inputs/"traces"/(window+".csv")
        trial=simulate(folder,trace,specs,timers,peak)
        rows.extend(trial)
        jobs=sweep([design],trace=trace,firmware=folder,task="suite",step_us=args.step_us,
                   startup=args.startup,platform=platform,peak_uw=peak)
        write(args.output/f"hades_{window}.csv",jobs)
        for job in jobs:
            assert not job["aborted"] and job["min_bus_V"]>=1.55
            rows.append(dict(trace=trace.name,task=job["workload"],profile="Hades",
                        completed=job["completed"],terminal_uJ=job["terminal_uJ"],irq=0))
    write(args.output/"lifecycle.csv",[r for r in rows if r["profile"]!="Hades"])
    report(rows,args.output)


if __name__=="__main__":
    main()
