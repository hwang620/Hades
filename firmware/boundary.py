"""Run real workload calls inside InK and observe its persistent index."""
import json
from struct import iter_unpack
from subprocess import check_output, run
from pathlib import Path
from .run import SRC, OUT, compiler, compile_bench
from .ink import kernel_sources
from scripts.fetch import DEST
from .profile import TASKS, vectors

HERE=Path("build/boundary")


def build():
    HERE.mkdir(parents=True, exist_ok=True)
    gcc=compiler()
    def tool(name):
        return gcc.with_name("msp430-elf-"+name)
    objects=[]
    for name in ("crypto","signal","workloads","tiles"):
        obj=HERE/(name+".o")
        run([gcc,"-mcpu=msp430","-O3","-mmax-inline-shift=16","-funroll-loops",
             "-frename-registers","-mhwmult=16bit","-std=c11","-ffreestanding",
             "-DINK_PAYLOAD","-c",SRC/"tasks"/(name+".c"),"-o",obj],check=True)
        objects.append(obj)
    elf=HERE/"test.elf"
    run([gcc,"-O2","-std=gnu11","-fgnu89-inline","-mcpu=msp430","-nostdlib",
         "-Ifirmware/service",f"-I{DEST}/ink/Kernel","-T",SRC/"service/boundary.ld",
         SRC/"service/commit.c",SRC/"service/compare.S",*kernel_sources(),*objects,
         "-lmul_16","-lgcc","-lc","-lgcc","-o",elf],check=True)
    for name,sections,length in [("nv",[".nv"],8192),("rom",[".text",".compare",".reset"],32768)]:
        raw=HERE/(name+".bin")
        run([tool("objcopy"),"-O","binary",*[v for k in sections for v in ("-j",k)],elf,raw],check=True)
        data=raw.read_bytes().ljust(length,b"\0")
        assert len(data)==length
        raw.with_suffix(".hex").write_text("".join("%04x\n"%i for i in iter_unpack("<H",data)))
    nm=check_output([tool("nm"),elf],text=True)
    pc={t[2]:int(t[0],16) for t in map(str.split,nm.splitlines()) if len(t)==3}
    return dict(idx=pc["_threads"]+pc["idx_offset"],state=pc["_threads"]+pc["state_offset"],
                journal=pc["journal"],nv_end=pc["__nv_end"],entry=pc["run_task"],isr=pc["timer_isr"])


def trial(params, id, cut=0, period=0, limit=2, profile=False):
    opts=dict(params,id=id,cut=cut,period=period,limit=limit)
    return check_output(["vvp",OUT/"boundary_tb","+rom=build/boundary/rom.hex",
                         *(f"+{k}={v}" for k,v in opts.items()), *(["+profile"] if profile else [])],text=True)


def inspect(text, ident):
    expected=list(vectors())[ident-1]
    words=[]
    events={}
    loads=[]
    for line in text.splitlines():
        tag,*values=line.split()
        if tag=="LOAD":
            loads.append(tuple(map(int,values)))
        elif tag=="WORD":
            words.append(int(values[0],16))
        elif tag=="RESULT":
            assert len(words)==len(expected)
            assert all(abs((w-e+32768)%65536-32768)<=int(ident==9)
                       for w,e in zip(words,expected,strict=True))
            sig=0
            for w in words:
                sig=(((sig<<5)&65535)|(sig>>11))^w
            assert int(values[1],16)==sig
            words=[]
        elif tag=="CUT":
            words=[]
        if tag in ("BEGIN","RESULT","COMMIT","ST","CUT","SUMMARY","ACK"):
            events.setdefault(tag,[]).append(values)
    assert [int(r[1]) for r in events["COMMIT"]]==[1,2]
    assert all(r[2]==events["RESULT"][0][1] for r in events["COMMIT"])
    ticks,ack,entries,posts,returns,merged=map(int,events["SUMMARY"][0])
    assert ack==entries==posts==returns and 0<=ticks-ack-merged<=1
    return events,loads


def generate(ident,pc):
    name=TASKS[ident-1]
    base=trial(pc,ident,profile=True)
    (HERE/name).write_text(base)
    events,_=inspect(base,ident)
    begin=int(events["BEGIN"][0][0])
    result=int(events["RESULT"][0][0])
    done=int(events["COMMIT"][0][0])
    sealed=next(int(t) for t,state in events["ST"] if state=="4")
    selected=ident in (2,7,9)
    if selected:
        for tag,pos in dict(body=(begin+result)//2,result=result,ready=sealed-1,
                            finished=sealed,flip=done-1,committed=done).items():
            s=trial(pc,ident,cut=pos,profile=True)
            (HERE/(name+"-"+tag)).write_text(s)
            e,_=inspect(s,ident)
            assert len(e["RESULT"])==2+int(result<=pos<sealed)
            assert len(e["BEGIN"])==2+int(pos<sealed)
            assert int(e["CUT"][0][1])==int(pos==done)
        for period in (8000,800):
            text=trial(pc,ident,period=period)
            (HERE/(name+"-"+str(period))).write_text(text)
            inspect(text,ident)
    print(name,begin,result,sealed,done,flush=True)


def profiles():
    from itertools import groupby
    from .calibrate import TARGET, write
    from scripts.replay import read
    logic={r['state']:float(r['logic_uW']) for r in read(TARGET/'runtime_states.csv')}
    rows=[r for r in read(TARGET/'states.csv') if r['trace']=='power']
    mem=json.loads((TARGET/'memory.json').read_text())
    def power(row,kernel):
        ref,w,gie=row
        state=next(r for r in rows if int(r['reference_uW'])==ref)
        if kernel:
            return int(state['write_uW' if w else 'load_uW'])
        p=logic[state['state']]+mem['leakage']
        return round(p+(mem['write'] if w else mem['read'] if ref==6800 else 0))
    def stage(loads,a,b):
        # Boundaries are counts of completed positive edges.
        return [(b-a)/8,sum(power(t,False) for t in loads[a:b])/8e6]
    cases=[]
    irq=[]
    cuts=[]
    costs={}
    for ident,name in enumerate(TASKS[:12],1):
        ev,loads=inspect((HERE/name).read_text(),ident)
        a,b=(int(r[0])-1 for r in ev['BEGIN'])
        x,y=(int(r[0]) for r in ev['RESULT'])
        c,d=(int(r[0]) for r in ev['COMMIT'])
        seal,flip=(int(t) for t,s in ev['ST'] if int(t)<c and s in ('4','8'))
        assert c-x==d-y and x-a==y-b and all(g for _,_,g in loads[a:x])
        costs[name]=dict(cold=stage(loads,0,a),dispatch=stage(loads,c,b),
                         seal=stage(loads,x,seal),finish=stage(loads,seal,flip),
                         flip=stage(loads,flip,c))
        load=[power(t,True) for t in loads[a:x]]
        write(HERE/(name+'.csv'),[dict(cycles=len(list(g)),uW=p) for p,g in groupby(load)])
        cases.append(dict(id=ident,name=name,cycles=x-a,energy_uJ=.25+sum(load)/8e6,
                          peak_uW=max(load),result=ev['RESULT'][0][1],commit_cycles=c-x,
                          dispatch_cycles=b-c,enabled=sum(t[2] for t in loads[a:x])))
        if ident not in (2,7,9):
            continue
        for tag in ('body','result','ready','finished','flip','committed'):
            e,v=inspect((HERE/(name+'-'+tag)).read_text(),ident)
            at,prior,state=map(int,e['CUT'][0])
            restored=int(e['BEGIN'][1][0])-1
            commit=int(e['COMMIT'][0][0])
            cuts.append(dict(task=name,cut=tag,cycle=at,state=state,prior=prior,
                             starts=len(e['BEGIN']),outputs=len(e['RESULT']),durable=len(e['COMMIT'])))
            if tag=='body':
                assert all(g==0 for _,_,g in v[restored:int(e['RESULT'][0][0])])
                end=int(e['RESULT'][0][0])
                k=next(int(t) for t,s in e['ST'] if s=='4')
                j=next(int(t) for t,s in e['ST'] if s=='8')
                costs[name].update(retry=stage(v,at,restored),retry_seal=stage(v,end,k),
                                   retry_finish=stage(v,k,j),retry_flip=stage(v,j,commit))
            if tag in ('finished','flip'):
                costs[name]['recover_'+tag]=stage(v,at,commit)
                costs[name]['post_recovery']=stage(v,commit,restored)
            if tag=='committed':
                costs[name]['resume_next']=stage(v,at,restored)
        for period in (8000,800):
            e,_=inspect((HERE/(name+'-'+str(period))).read_text(),ident)
            t,h,_,_,ret,m=map(int,e['SUMMARY'][0])
            irq.append(dict(task=name,period_cycles=period,compares=t,ack=h,
                            during=sum(int(r[1]) for r in e.get('ACK',[])),reti=ret,
                            coalesced=m,commits=len(e['COMMIT'])))
    # The kernel paths above are independent of the selected task.
    for name,t in costs.items():
        for k,v in costs['CRC32'].items():
            if k in t:
                assert t[k]==v,(name,k,t[k],v)
            else:
                t[k]=v
    write(HERE/'profiles.csv',cases)
    write(HERE/'interrupts.csv',irq)
    write(HERE/'cuts.csv',cuts)
    (HERE/'costs.json').write_text(json.dumps(costs['CRC32'],indent=2)+'\n')


if __name__=='__main__':
    from concurrent.futures import ThreadPoolExecutor
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    pc=build()
    compile_bench('boundary_tb')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: generate(i,pc),[7,9,2,11,8,12,1,3,4,5,6,10]))
    profiles()
