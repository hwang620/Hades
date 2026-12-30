// Behavioural storage/firmware ports driven by the compiled harvester.
// Time in 8 MHz ticks, capacitance in uF, energy in uJ.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <iomanip>
#include <numeric>
#include <string>
#include <vector>
#include "conditioner.h"
using namespace std;

constexpr int end_tick=24000000, bin_ticks=80000;
constexpr int ramp[]={
#include "../../sim/header.inc"
};
static Device source;
static double sq(double x) {return x*x;}
static double input(double v,const array<double,4> &p) {
    double x[8]={v,p[0],p[1],p[2],p[3],1,0,0},r[8]={};
    evaluate(&source,x,r);
    return -r[7];
}

struct Bank {
    double c,v=0;
    int count=1, mode=2;
    double energy() const {return .5*c*v*v;}
    void set(int next) {
        // Off retains the charge of the individual series cells.
        assert(next>=0 && next<=2);
        double k=(next==2?count:1)/double(mode==2?count:1);
        c*=k*k; v/=k; mode=next;
    }
};

struct React {
    vector<Bank> banks;
    int cooldown=0;
    double lost=0;
    explicit React(bool table) {
        if(table) {
            constexpr double scale=47./18030;
            banks.push_back({770*scale});
            for(int c:{220,440,880,880,5000}) {
                int n=c==5000?2:3;
                banks.push_back({scale*c/n,0,n,0});
            }
        } else banks={{11.75},{11.75/3,0,3,0}};
    }
    double energy() const {
        double e=0;
        for(auto &b:banks) e+=b.energy();
        return e;
    }
    void reset() {
        for(auto &b:banks) if(&b!=&banks.front()) b.set(0);
        cooldown=0;
    }
    bool poll(double high,double low) {
        if(cooldown) {--cooldown;return false;}
        Bank &last=banks[0];
        bool up=last.v>high;
        if(!up && last.v>=low) return false;
        for(int k=1;k<int(banks.size());k++) {
            Bank &b=banks[up?k:banks.size()-k];
            if(b.mode==(up?2:0)) continue;
            b.set(b.mode+(up?1:-1));
            if(b.mode && b.v>last.v) {
                // REACT Eq. 1. Only the buffer and this branch share charge.
                double before=last.energy()+b.energy();
                b.v=last.v=(b.v*b.c+last.v*last.c)/(b.c+last.c);
                lost+=before-last.energy()-b.energy();
            }
            cooldown=3;
            return true;
        }
        return false;
    }
    // Ideal diodes. Harvester fills the lowest exposed group; the
    // load drains the last-level buffer and branches at its voltage.
    double input_voltage() const {
        double v=banks[0].v;
        for(auto &b:banks) if(b.mode) v=min(v,b.v);
        return v;
    }
    double group(bool drain,double amount,double top=3.3) {
        if(!amount) return 0;
        double v=drain?banks[0].v:input_voltage();
        double c=0,limit=drain?0:top;
        for(auto &b:banks) if(b.mode) {
            if(b.v==v) c+=b.c;
            else if(drain) limit=max(limit,b.v);
            else limit=min(limit,b.v);
        }
        assert(c>0 && (drain?limit<=v:limit>=v));
        double used=min(amount,.5*c*abs(sq(limit)-sq(v)));
        double next=used<amount ? limit : sqrt(max(0.,sq(v)+(drain?-2:2)*used/c));
        next=clamp(next,min(limit,v),max(limit,v));
        for(auto &b:banks) if(b.mode && b.v==v) b.v=next;
        if(used<amount && (drain?limit>0:limit<top))
            used+=group(drain,amount-used,top);
        return used;
    }
};

// Energy in uJ. Each column is a subdivision of controller_uJ.
// Component assumptions and operating rails are documented in front.md.
struct Ledger {
    double isr=0, gpio=0, idle=0, timer=0, comparator=0, diode=0;
    double reference=0, logic=0, switches=0, init=0;
    double sum() const {
        return isr+gpio+idle+timer+comparator+diode+reference+logic+switches+init;
    }
    void print() const {
        for(double x:{isr,gpio,idle,timer,comparator,diode,reference,logic,switches,init})
            cout<<' '<<x;
        cout<<" 0 0"; // No ADC conversion in these admission paths.
    }
};

struct D2 {
    int n,stage=1,requested=1,word=0;
    double aux=0,full,minimum,control=0;
    bool enabled=false;
    Bank store;
    static constexpr double hi=3.2,lo=hi*1.80/3.65;
    explicit D2(int count):n(count),store{47./(count==3?16:64)} {
        double c=47*(count==3?970./350000:1020./348000);
        full=.5*c*sq(5.5); minimum=.5*c*sq(3.85);
    }
    void configure(double cost) {
        // Full-stage energy above the empty first stage, including header.
        double c=store.c;
        while(.5*(c*sq(hi)-store.c*sq(lo))<cost && requested<n) {
            requested++; c*=4;
        }
        assert(.5*(c*sq(hi)-store.c*sq(lo))>=cost);
        program();
    }
    void program() {
        int pattern=256-(1<<(8-requested));
        for(int i=7;i>=0;i--) word=((word<<1)|((pattern>>i)&1))&255;
        assert(word==pattern);
    }
    bool wkp() const {
        int full_stages=stage-1+(store.v>=hi);
        return full_stages>=__builtin_popcount(unsigned(word));
    }
    bool transition() {
        if(store.v>=hi && stage<n) {
            stage++; store.c*=4; store.v*=.5;
        } else if(store.v<=lo && stage>1) {
            stage--; store.c*=.25; store.v*=2;
        } else return false;
        return true;
    }
    // EN1_CAP hysteresis and top-up before EN2. Ideal matched-power
    // boost on the separate 5.5 V rail, never double-use the input.
    double steer(double dt,double available,bool topup,double &terminal, Ledger &book,bool audited) {
        double volts=5.5*sqrt(aux/full);
        // B9 already includes both voltage monitors and dividers.
        // B10 and B20 are loads on the backup node in the D2 schematic.
        double monitor=1.4*volts, logic=(n==3?28:33)*.03;
        double reference=audited?.85*volts:0, switches=audited?(n==3?13:23)*.001*volts:0;
        double draw=monitor+logic+reference+switches;
        double spent=enabled ? min(aux,draw*dt*1e-6) : 0;
        book.comparator+=spent*monitor/draw;
        book.logic+=spent*logic/draw;
        book.reference+=spent*reference/draw;
        book.switches+=spent*switches/draw;
        control+=spent; aux-=spent;
        if(aux<=minimum) enabled=false;
        if(!enabled || topup) {
            double taken=min(full-aux,dt*available);
            aux+=taken; terminal+=taken;
            if(aux>=full-1e-12) enabled=true;
            dt=available>0?max(0.,dt-taken/available):0;
        }
        return enabled?dt:0;
    }
};

struct Pulse {int ticks; double uj;};
struct Experiment {
    int split,offered;
    array<array<double,4>,300> trace;
    vector<int> events;
    vector<double> wave{0};
    Pulse skip,check,change,program,setup;
    double stopped;
    Experiment() {
        cin>>split>>offered;
        for(auto &p:trace) for(auto &x:p) cin>>x;
        events.resize(max(0,offered));
        for(auto &t:events) cin>>t;
        for(auto *p:{&skip,&check,&change,&program}) cin>>p->ticks>>p->uj;
        cin>>setup.ticks>>setup.uj>>stopped;
        for(int x:ramp) wave.push_back(wave.back()+x*100./8e6);
        int runs; cin>>runs;
        for(int i=0;i<runs;i++) {
            int ticks,p; cin>>ticks>>p;
            while(ticks-->0) wave.push_back(wave.back()+p/8e6);
        }
        assert(cin && split>0 && wave.size()>49 && is_sorted(events.begin(),events.end()));
    }
    void run(string name,int stages,bool scheduler=false,bool cut=false) const {
        fe::Front front;
        if(getenv("HADES_CONDITIONED")) front.init(.5,getenv("HADES_PORTS")?atoi(getenv("HADES_PORTS")):0);
        const bool audited=front.active && !getenv("HADES_LEGACY_COSTS");
        Ledger book;
        double *account=nullptr;
        int starts=0,reads=0;
        bool react=!stages, literal=name=="REACT-voltages";
        bool legacy=name=="REACT-2.5V";
        React r(name=="REACT-table" || literal);
        D2 d(stages?stages:3);
        d.configure(wave.back()+program.uj);
        Bank &bus=react?r.banks[0]:d.store;
        // Matched-port thresholds, plus an unscaled voltage control.
        double scale=literal?1.:3.2/3.4;
        double on=legacy?2.5:3.3*scale;
        double low=react?(legacy?1.8:1.8*scale):D2::lo;
        bool full_only=name.find("-AB")!=string::npos;
        bool automatic=!react && !scheduler && !full_only;
        if(full_only) {d.requested=stages;d.program();}
        double ceiling=literal?3.65:3.3;
        int done=0,seen=0,peak=0,grants=0,aborts=0,changes=0,irq=0,eot=0;
        int cursor=-1,timer=end_tick,remaining=0;
        double terminal=0,loss=0,app=0,header=0,control=0,platform=0,service=0;
        vector<int> latency;
        bool online=false,send=false;
        for(int t=0;t<end_tick;) {
            while(seen<offered && events[seen]<=t) seen++;
            peak=max(peak,seen-done);
            bool queued=offered<0 || seen>done;
            if(!react && d.transition()) changes++;
            if(online && (bus.v<=low || (!react && !d.enabled))) {
                if(cursor>=0) aborts++;
                online=false; cursor=-1; timer=end_tick; remaining=0; send=false;
                if(react) r.reset();
            }
            bool ready=react ? bus.v>=on : automatic ? d.stage>1 : d.wkp();
            if(!online && ready && (react || (d.enabled && d.aux>=d.full-1e-12 && queued))) {
                online=true;
                starts++;
                if(react) {
                    timer=t+800000;
                    if(audited) {
                        remaining=setup.ticks; service=setup.uj/remaining;
                        account=&book.init;
                    }
                }
            }
            if(online && react && t==timer) {
                irq++; timer+=800800;
                bool blocked=r.cooldown!=0;
                bool changed=r.poll(3.4*scale,legacy?2.:2.*scale);
                changes+=changed;
                Pulse p=blocked?skip:changed?change:check;
                remaining=p.ticks; service=p.uj/remaining;
                account=&book.isr;
                if(!blocked) ++reads;
            }
            if(online && !remaining && cursor<0) {
                if(scheduler && send) {
                    d.program(); send=false;
                    if(!queued || !d.wkp()) {online=false; eot++;}
                }
                if(online && queued) {cursor=0;grants++;}
            }
            int dt=min({(cursor>=0 || remaining?16:200)/split,end_tick-t,
                        bin_ticks-t%bin_ticks,timer-t});
            if(seen<offered) dt=min(dt,events[seen]-t);
            if(remaining) dt=min(dt,remaining);
            else if(cursor>=0) dt=min(dt,(cursor<48?48:int(wave.size())-1)-cursor);
            assert(dt>0);
            double us=dt*.125;
            auto &p=trace[t/bin_ticks];
            double charging=us;
            bool enabled=!(cut && online);
            if(front.active) {
                front.update(enabled?p:fe::Vec{},us);
                front.available(us);
            }
            if(!react) {
                bool topup=!online && ready;
                double matched=accumulate(p.begin(),p.end(),0.)*.25e-6;
                fe::Vec backup_current={};
                if(front.active) {
                    matched=0;
                    for(int j=0;j<4;j++) {
                        backup_current[j]=front.current(j,0,3.);
                        matched+=3*backup_current[j];
                    }
                }
                charging=d.steer(us,cut && online?0.:matched,topup,terminal,book,audited);
                if(front.active && enabled && matched>0) {
                    for(int j=0;j<4;j++) {
                        double q=backup_current[j]*(us-charging);
                        front.debit(j,q,3*q);
                    }
                    if(charging>0) front.available(charging);
                }
                if(cut && online) charging=0;
            }
            double v=react?r.input_voltage():bus.v;
            if(charging>0 && v<ceiling) {
                double current=0;
                double c=react?0:bus.c;
                if(react) for(auto &b:r.banks) if(b.mode && b.v==v) c+=b.c;
                assert(c>0);
                fe::Vec currents={};
                if(front.active) {
                    for(int j=0;j<4;j++) {
                        currents[j]=front.mode ? front.bounded(j,0,v,charging,c) : front.current(j,0,v);
                        current+=currents[j];
                    }
                } else current=input(v,p);
                double q=current*charging;
                q=min(q,c*max(0.,(front.active?3.3:ceiling)-v));
                if(front.active) {
                    // End of step, including ESR, must stay below the rail.
                    double limited=min(current,max(0.,3.3-v)/(2+charging/c));
                    if(current>0) for(double &x:currents) x*=limited/current;
                    current=limited;
                    q=current*charging;
                }
                double du=q*(v+.5*q/c);
                if(react) du=r.group(false,du,ceiling);
                else bus.v+=q/c;
                if(front.active && current>0)
                    for(int j=0;j<4;j++) front.debit(j,q*currents[j]/current,
                                                     (du+2*current*q)*currents[j]/current);
                terminal+=du+2*current*q; loss+=2*current*q;
            }
            double load=0;
            if(remaining) {
                load=service*dt;*account+=load;control+=load;remaining-=dt;
            } else if(cursor>=0) {
                load=wave[cursor+dt]-wave[cursor];
                (cursor<48?header:app)+=load;
                cursor+=dt;
            } else if(online) {
                load=(audited?stopped:38.010)*1e-6*us; book.idle+=load; control+=load;
            }
            double overhead=(bus.v>=1.57?(load?1.46:.101):0.)*1e-6*us;
            if(audited && react) {
                // Use the buffer rail for the monitor pair and two active
                // ideal-diode ICs in the exposed path. VLO/Timer_A are off
                // when the MCU power gate is open.
                double mon=bus.v>=.9 ? 2*.075*bus.v*us*1e-6 : 0;
                double iq=bus.v>=1.5 ? 2*.150*bus.v*us*1e-6 : 0;
                double timer_cost=online ? (.100+3*.010)*bus.v*us*1e-6 : 0;
                book.timer+=timer_cost; book.diode+=iq; book.comparator+=mon;
                control+=mon+iq+timer_cost; load+=mon+iq+timer_cost;
            }
            platform+=overhead;load+=overhead;
            if(load>0) {
                if(react) {
                    double paid=r.group(true,load);
                    assert(abs(paid-load)<1e-10);
                }
                else {
                    assert(bus.energy()>=load);
                    bus.v=sqrt(sq(bus.v)-2*load/bus.c);
                }
            }
            t+=dt;
            if(cursor==int(wave.size())-1 && t<end_tick &&
               (bus.v>low || (!react && d.stage>1)) && (react || d.enabled)) {
                if(offered>=0) {
                    assert(done<seen);
                    latency.push_back(t-events[done]);
                }
                done++; cursor=-1;
                if(full_only) {online=false; eot++;}
                if(scheduler) {
                    remaining=program.ticks;service=program.uj/remaining;send=true;account=&book.gpio;
                }
            }
        }
        double left=react?r.energy():bus.energy();
        double residual=terminal-loss-r.lost-left-d.aux-control-d.control-app-header-platform;
        if(abs(residual)>=1e-5) cerr<<name<<" residual "<<residual<<" sharing "<<r.lost<<" terminal "<<terminal<<" left "<<left<<" done "<<done<<endl;
        assert(abs(residual)<1e-5 && (offered<0 || done<=offered));
        cout<<name<<' '<<done<<' '<<grants<<' '<<irq<<' '<<terminal<<' '<<app<<' '
            <<header<<' '<<control+d.control<<' '<<platform<<' '<<left<<' '<<d.aux<<' '
            <<loss<<' '<<r.lost<<' '<<aborts<<' '<<changes<<' '<<eot<<' '<<residual<<' '<<peak;
        assert(abs(book.sum()-control-d.control)<1e-6);
        assert(reads<=irq);
        book.print();
        cout<<' '<<starts<<' '<<reads;
        if(front.active) {
            front.audit(terminal);
            cout<<' ';front.print(false);
        }
        for(int x:latency) cout<<' '<<x;
        cout<<endl;
    }
};
static void unit_tests() {
    React r(false);
    r.banks[0].v=3.24;
    double before=r.energy();
    assert(r.group(false,0)==0 && r.energy()==before);
    assert(r.poll(3.2,1.8) && r.banks[1].mode==1);
    for(int i=0;i<3;i++) assert(!r.poll(3.2,1.8));
    r.group(false,3);
    assert(r.poll(3.2,1.8) && r.banks[1].mode==2);
    assert(abs(r.energy()-before-3)<1e-10);
    r.banks[0].v=1.7; r.banks[1].v=1.7;
    before=r.energy();
    for(int i=0;i<3;i++) assert(!r.poll(3.2,1.8));
    assert(r.poll(3.2,1.8) && r.lost>0 && abs(r.energy()+r.lost-before)<1e-10);
    D2 d(4);
    d.configure(4);
    assert(d.word==192 && !d.wkp());
    d.store.v=D2::hi;
    before=d.store.energy();
    assert(d.transition() && !d.wkp() && abs(d.store.energy()-before)<1e-10);
    d.store.v=D2::hi;
    assert(d.wkp() && d.transition() && d.wkp());
    d.store.v=D2::lo;
    assert(d.transition() && !d.wkp() && !d.transition());
}

int main() {
    unit_tests();
    source=device("hades_pool"); start_device(source);
    cout<<setprecision(13);
    Experiment e;
    e.run("REACT",0);
    if(getenv("HADES_CONDITIONED")) {
        e.run("REACT-2.5V",0);
        e.run("CapDYN3-auto",3);
        e.run("CapDYN3-WKP",3,true);
        return 0;
    }
    e.run("REACT-2.5V",0);
    e.run("REACT-table",0);
    e.run("REACT-voltages",0);
    for(int n:{3,4}) {
        string label="CapDYN"+to_string(n);
        e.run(label+"-auto",n);
        e.run(label+"-AB",n);
        e.run(label+"-WKP",n,true);
        e.run(label+"-WKP-cut",n,true,true);
    }
}
