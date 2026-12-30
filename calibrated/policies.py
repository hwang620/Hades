"""Single-port policy costs and checks, in microseconds and microjoules."""
import os
import subprocess
from .common import AMS, OUT, INPUT, read, FE_FIELDS

# GF180 TT openMSP430 timer service, firmware.calibrate irqpower.
IRQ = {"init":(5.,.009732), "entry":(2.5,.006621), "sample":(.625,.0010285),
       "pass":(4.,.008138125), "restore":(.875,.003712125), "fail":(2.25,.004477375)}

CONTROL_FIELDS = ('isr_uJ gpio_uJ idle_uJ timer_uJ monitor_uJ ideal_diode_uJ '
                  'reference_uJ logic_uJ switch_iq_uJ setup_uJ adc_uJ adc_samples '
                  'online_starts monitor_checks').split()


def ports(lines,task):
    def service(*names):
        return (round(sum(IRQ[k][0] for k in names)*8),sum(IRQ[k][1] for k in names))
    mask=next(r for r in read(INPUT/'mcu/service.csv') if r['name']=='mask_program')
    pulses=[service('entry','restore'),service('entry','sample','fail','restore'),
            service('entry','sample','pass','restore'),(mask['cycles'],mask['energy_uJ'])]
    stopped=4.7684746187
    # GPIO call plus 8 x (CLK low, DATA, CLK high) and latch low/high.
    # The call includes one store. Remaining writes use the measured store.
    store=next(r for r in read(INPUT/'mcu/service.csv') if r['name']=='mask_store')
    pulses[-1]=(int(mask['cycles'])+25*int(store['cycles']),
                    float(mask['energy_uJ'])+25*float(store['energy_uJ']))
    pulses.append(service('init'))
    wave=read(OUT/'waves'/(task['name']+'.csv'))
    assert sum(int(r['cycles']) for r in wave)==int(task['cycles'])
    assert abs(sum(int(r['cycles'])*int(r['uW']) for r in wave)/8e6+.25-float(task['energy_uJ']))<1e-8
    # Default integration subdivision and a continuously pending job.
    data=['1 -1', *lines, *(f'{n} {u}' for n,u in pulses),
          str(stopped),str(len(wave)),*(r['cycles']+' '+r['uW'] for r in wave)]
    env=dict(os.environ,HADES_CONDITIONED='1',HADES_PORTS='2')
    env.pop('HADES_LEGACY_COSTS',None)
    proc=subprocess.run([AMS/'event_policies'],env=env,
                        input='\n'.join(data)+'\n',capture_output=True,text=True)
    if proc.returncode:
        raise ValueError((task['name'],proc.stderr,proc.stdout[-150:]))
    fields=('completed grants irq terminal_uJ application_uJ header_uJ controller_uJ '
            'platform_uJ remaining_uJ backup_left_uJ path_loss_uJ sharing_uJ aborts '
            'changes eot residual_uJ peak_queue').split()+CONTROL_FIELDS
    fields+=FE_FIELDS
    rows=[]
    for line in proc.stdout.splitlines():
        name,*values=line.split()
        r=dict(method=name,task=task['name'],**dict(zip(fields,values,strict=True)))
        total=sum(float(r[k]) for k in CONTROL_FIELDS if k.endswith('_uJ'))
        assert abs(total-float(r['controller_uJ']))<1e-6
        assert int(r['adc_samples'])==0 and int(r['monitor_checks'])<=int(r['irq'])
        rows.append(r)
    return rows
