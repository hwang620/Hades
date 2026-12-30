"""Isolate interrupt delivery, InK persistence and application granularity."""
import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .banks import ROOT, _images, _run, _window
from .mcu import PUBLIC, fields, compare_period, audit, read, write

PHASES = ("cold dispatch seal finish flip retry retry_seal retry_finish retry_flip "
          "recover_finished post_recovery recover_flip resume_next").split()


def images(base, dest):
    source=base/"boundary"
    rows=read(source/"profiles.csv")
    original=read(base/"gf180-mcu/profiles.csv")
    assert len(rows)==12 and len(original)==14
    (dest/"waves").mkdir(exist_ok=True)
    for i,t in enumerate(original):
        name=t["name"]
        if i<12:
            r=rows[i]
            assert r["id"]==t["id"] and r["name"]==name and r["result"]==t["result"]
            t.update({k:r[k] for k in t})
        path=source if i<12 else base/"gf180-mcu/waves"
        (dest/"waves"/(name+".csv")).write_bytes((path/(name+".csv")).read_bytes())
    write(dest/"profiles.csv",original)
    return rows


def replay(base, path, trace, specs, mode, batch=False):
    folder=base/"gf180-mcu"
    prefix=path.relative_to(ROOT).as_posix()
    _window(trace,path)
    tasks=read(folder/"profiles.csv")[:12]
    cmd="--mcu"
    if mode!="standalone":
        cmd="--boundary"
        folder=path/"linked"
        folder.mkdir(exist_ok=True)
        tasks=images(base,folder)
    peak=max(int(t["peak_uW"]) for t in read(folder/"profiles.csv"))
    assert 0<peak<=50000
    _,files=_images(folder,path,limit=peak)
    lines=[prefix+"/trace.csv",*(prefix+"/"+i for i in files)]
    if cmd=="--boundary":
        costs=json.loads((base/"boundary/costs.json").read_text())
        lines.append(" ".join(str(v) for k in PHASES for v in costs[k]))
    meta=[]
    for label,values in specs.items():
        for task in tasks:
            args=[task["id"],*values]
            if cmd=="--boundary":
                args.extend([int(mode!="masked"),int(mode=="per-task"),int(label) if batch else 1])
            lines.append(" ".join(map(str,args)))
            meta.append((label,task["name"]))
    raw=_run(["build/replay",cmd],"\n".join(lines)+"\n")
    for (label,task),record in zip(meta,csv.DictReader(raw.splitlines()),strict=True):
        row={k:float(v) if "." in v else int(v) for k,v in record.items()}
        audit(row)
        assert row["completed"]<=row["outputs"]<=row["grants"]
        assert row["application_irq"]<=row["pending_irq"]<=row["irq"]
        assert mode in ("linked","per-task") or row["application_irq"]==0
        assert row["repaired"]<=row["resumes"]
        n=row["completed"]
        assert row["irq"]<=1+int(3e6/specs[label][3])
        yield dict(trace=trace.name,mode=mode,profile=label,task=task,**row,
                   irq_per_task=row["irq"]/n if n else None,zero_completion=int(not n))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public",type=Path,default=PUBLIC)
    parser.add_argument("--step-us",type=float,default=25)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if not __debug__ or not .125<=args.step_us<=50:
        parser.error("enable assertions and choose step in [0.125,50] us")
    base=args.public/"build"
    out=args.output or base/"boundary-replay"
    out.mkdir(parents=True,exist_ok=True)
    _run(["make","-s","build/replay"])
    specs={}
    for label,div,ccr,wake in [("20ms",4,40000,False),("10ms",2,40000,False),
                               ("1ms",1,8000,False),("0.5ms",1,4000,False),
                               ("0.25ms",1,2000,False),("0.125ms",1,1000,False),
                               ("wake-1ms",1,8000,True)]:
        specs[label]=fields(base/"gf180-mcu","smclk",compare_period(8e6,div,ccr),
                            ccr*div/8,args.step_us,1.8,2.6,False,1,"port",wake)
    specs["free-1ms"]=fields(base/"gf180-mcu","smclk",compare_period(8e6,1,7999),
                               7999/8,args.step_us,1.8,2.6,True,1,"port",False)
    (out/"settings.json").write_text(json.dumps(dict(step_us=args.step_us,
        por_v=1.8,threshold_v=2.6,idle_uW=38.010,clock_hz=8000000,
        first_tick_us={label:values[3] for label,values in specs.items()}),indent=2)+"\n")
    rows=[]
    batches=[]
    with TemporaryDirectory(dir=ROOT/"build") as tmp:
        for window in ("89.5","149.5"):
            trace=args.public/"inputs/traces"/(window+".csv")
            for mode in ("linked","per-task","standalone","masked"):
                rows.extend(replay(base,Path(tmp),trace,specs,mode))
                print(window,mode,len(rows),flush=True)
            grid={i:specs["1ms"] for i in (1,2,4,8,16,32,64)}
            for row in replay(base,Path(tmp),trace,grid,"linked",batch=True):
                size=row.pop("profile")
                if size==1:
                    assert dict(row,profile="1ms") in rows
                valid=size*row["completed"]
                batches.append(dict(calls_per_commit=size,committed_calls=valid,
                                    irq_per_committed_call=row["irq"]/valid if valid else None,**row))
    write(out/"granularity.csv",batches)
    write(out/"windows.csv",rows)
    summary=[]
    for mode in ("standalone","masked","linked","per-task"):
        for label in specs:
            for task in dict.fromkeys(r["task"] for r in rows):
                pair=[r for r in rows if (r["mode"],r["profile"],r["task"])==(mode,label,task)]
                assert len(pair)==2
                totals={k:sum(r[k] for r in pair) for k in
                        ("irq","application_irq","pending_irq","wakes","rejected","outputs","completed",
                         "aborted","repaired","coalesced","dropped","terminal_uJ","sleep_us","off_us")}
                n=totals["completed"]
                empty=sum(r["zero_completion"] for r in pair)
                summary.append(dict(mode=mode,profile=label,task=task,**totals,
                                    zero_windows=empty,
                                    irq_in_empty_windows=sum(r["irq"] for r in pair if r["zero_completion"]),
                                    mean_window_ratio=None if empty else sum(r["irq_per_task"] for r in pair)/2,
                                    irq_per_task=totals["irq"]/n if n else None))
    write(out/"per_task.csv",summary)


if __name__=="__main__":
    main()
