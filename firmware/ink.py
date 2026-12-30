"""Time the InK kernel on openMSP430. Use decode boundaries, no GPIO markers."""
import json
from pathlib import Path
from struct import iter_unpack
from subprocess import check_output, run

from scripts.fetch import DEST, fetch_file
from .run import compile_bench, compiler, OUT, SRC
from .calibrate import TARGET, probe, model, STATES, write

REV = '2a954057011c93d1517ba579eceec3ae19a0556b'
BUILD = Path('build/ink')


def kernel_sources():
    root = DEST/'ink'
    sources = []
    for line in (SRC/'ink.sha256').read_text().splitlines():
        digest, name = line.split()
        (root/name).parent.mkdir(parents=True, exist_ok=True)
        fetch_file('ink/'+name, f'https://raw.githubusercontent.com/TUDSSL/InK/{REV}/{name}', digest)
        if name.endswith('.c'):
            sources.append(root/name)
    return sources


def kernel():
    root = DEST / "ink"
    sources = kernel_sources()
    gcc = compiler()
    def tool(name):
        return gcc.with_name('msp430-elf-'+name)
    BUILD.mkdir(parents=True, exist_ok=True)
    elf = BUILD/'test.elf'
    run([gcc,'-O2','-std=gnu11','-fgnu89-inline','-mcpu=msp430','-nostdlib',
         '-Ifirmware/service',f'-I{root}/Kernel','-T',SRC/'service/ink.ld',
         SRC/'service/ink.c',*sources,'-lgcc','-lc','-lgcc','-o',elf],check=True)
    for name, sections in [('nv',['-j','.nv']), ('test',['-j','.text','-j','.reset'])]:
        binary = BUILD/(name+'.bin')
        run([tool('objcopy'),'-O','binary',*sections,elf,binary],check=True)
        data=binary.read_bytes()
        if name=='nv':
            data=data.ljust(8192,b'\0')
        assert len(data)==(8192 if name=='nv' else 32768)
        binary.with_suffix('.hex').write_text(''.join('%04x\n'%i for i in iter_unpack('<H',data)))
    syms = check_output([tool('nm'),elf],text=True)
    pc={t[2]:int(t[0],16) for t in map(str.split,syms.splitlines()) if len(t)==3}
    probe('ink_tb','ink',BUILD,[f'+task_pc={pc["next"]:x}'])
    compile_bench('ink_tb')
    result=check_output(['vvp',OUT/'ink_tb',f'+rom={BUILD}/test.hex',
                         f'+task_pc={pc["next"]:x}'],text=True)
    assert 'PASS InK' in result
    gate_trace=(BUILD/'trace').read_text().splitlines()
    assert [s for s in gate_trace if s.startswith('RUN ')]==[s for s in result.splitlines() if s.startswith('RUN ')]
    (BUILD/'result').write_text(result)
    lines=[r.split()[1:] for r in result.splitlines() if r.startswith('RUN ')]
    def at(label):
        return [i for i,(_,addr,decode,*_) in enumerate(lines)
                if decode=='1' and int(addr,16)==pc[label]]
    a,=at('activate')
    b,=at('entry')
    c,d,e,f,g,h,i,j=at('next')
    r=next(k for k,t in enumerate(lines) if t[0]=='1')
    assert 0<a<b<c and g+1==r<h and d-c==e-d==f-e==g-f==j-i
    return lines, dict(init=(0,a),activate=(a,b),first=(b,c),dispatch=(c,d),
                       resume=(r,h),after_resume=(h,i))


def main():
    lines, spans = kernel()
    samples,core,_=model(BUILD)
    memory=json.loads((TARGET/'memory.json').read_text())
    load=[]
    for (_,_,_,ref,ram,write_enable),(state,_,d,w) in zip(lines,samples,strict=True):
        assert (int(ref),int(ram),int(write_enable))==(state,d,w)
        load.append(round(core[state]+memory['leakage']+(memory['write'] if w else memory['read'] if d else 0)))
    write(TARGET/'runtime_states.csv',[dict(state=STATES[k],logic_uW=v) for k,v in core.items()])
    costs={k:[(b-a)/8,sum(load[a:b])/8e6] for k,(a,b) in spans.items()}
    print('InK cycles', {k:b-a for k,(a,b) in spans.items()})
    (TARGET/'runtime.json').write_text(json.dumps(costs,indent=2)+'\n')


if __name__=='__main__':
    main()
