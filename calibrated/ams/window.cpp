// Recurring workload host. Keep the RTL and MSP430 live, park only
// while the reference is settled, the switch matrix stable and ready low.
#include "Vlive.h"
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>
#include <algorithm>
#include <iostream>
#include "edges.h"
#include "conditioner.h"
static fe::Front front;
#include "../../sim/passive.h"

static Device bank[4], supply, branch, sense;
static double esr[]={2,4.5,9.5,18.5}, startup[331][4], cap, rise, fall;
static Quad intake={};
static Quad deposits={},discharges={},bleed={};
static double parallel_us[5]={};
static double loss, charged, leak, consumed, lowest=9;
static int subdivisions;
static double base;
static bool use_table=false;
static void models(std::istream &in) {
    double sw, offset, hyst;
    in>>sw>>base>>offset>>hyst>>rise>>fall;
    conditioned=Verilated::commandArgsPlusMatch("conditioned")[0];
    if(conditioned) {
        const char *mode=getenv("HADES_PORTS");
        front.init(sw,mode?atoi(mode):0);
        match_window=front.mode && !Verilated::commandArgsPlusMatch("minimum_bank")[0];
    }
    coupled=match_window && !Verilated::commandArgsPlusMatch("previous_match")[0];
    branch=device("hades_branch");
    for(int j=1;j<=7;j++) {
        double x; in>>x;
        param(branch,("a"+std::to_string(j)).c_str(),x);
    }
    start_device(branch);
    sense=device("hades_sense");
    param(sense,"base",base); param(sense,"offset",offset);
    param(sense,"rise",rise); param(sense,"fall",fall); param(sense,"hysteresis",hyst);
    start_device(sense);
    supply=device("hades_supply"); start_device(supply);
    for(int j=0;j<4;j++) {
        bank[j]=device("hades_bank");
        esr[j]+=sw-.5;
        param(bank[j],"series_r",esr[j]);
        start_device(bank[j]);
    }
    double a[7]={1},r[7]={},q[7]={};
    evaluate(bank,a,r);
    bank[0].d->load_residual_react(bank[0].instance,bank[0].model,q);
    cap=q[0]*1e6;
    require(fabs(cap-11.75)<1e-8,"bank capacitance");
    const char *lut=getenv("HADES_EXTRACTED_TABLE");
    use_table=lut!=nullptr;
    std::ifstream f(use_table ? lut : "build/analog/distributed/startup.txt");
    for(int i=0;i<(use_table?331:151);++i) for(double &x:startup[i]) f>>x;
    require(bool(f) && bool(in),"missing calibration");
}
static double aggregate(const Quad &v) {
    double sum=base;
    for(int j=0;j<4;j++) {
        if(use_table) {
            require(v[j]>=-1e-9 && v[j]<=3.3000001,"bank outside extracted table");
            double x=std::clamp(v[j]*100.,0.,330.);
            int k=std::min(329,int(x));
            sum-=startup[k][j]+(x-k)*(startup[k+1][j]-startup[k][j]);
        } else if(v[j]<1.5) {
            double x=v[j]*100;
            int k=int(x);
            sum-=startup[k][j]+(x-k)*(startup[k+1][j]-startup[k][j]);
        } else {
            double a[]={v[j],0},r[2]={};
            evaluate(&branch,a,r);
            sum-=r[1];
        }
    }
    return sum;
}
static double sensor(const Quad &v,double y,double dt) {
    double a[]={aggregate(v),tap,y},r[3]={};
    evaluate(&sense,a,r);
    double tau=(r[2]<0?rise:fall);
    // Integrate the piecewise constant target analytically over this step.
    return std::clamp(y+r[2]*tau*1e12*expm1(-dt*1e-6/tau),0.,3.3);
}
static double energy(const Quad &v) {
    double sum=0;
    for(double x:v) sum+=.5*cap*x*x;
    return sum;
}
static void step(Quad &v,double dt,double draw) {
    double a[]={v[0],v[1],v[2],v[3],draw,0},r[6]={};
    if(draw>0) {
        evaluate(&supply,a,r);
        lowest=std::min(lowest,-r[5]);
        require(-r[5]>=1.55,"rail underflow");
    }
    int paths=0;
    double paid=0;
    for(int j=0;j<4;j++) {
        double b[]={v[j],conditioned?0.:selected[j],sources[0],sources[1],sources[2],sources[3],0},z[7]={};
        evaluate(bank+j,b,z);
        double h=-z[6], leakage=std::max(0.,z[0]+h);
        double next=sqrt(std::max(0.,v[j]*v[j]-2*dt*v[j]*r[j]/cap));
        if(conditioned && selected[j])
            h=front.bounded(int(selected[j])-1,j,next,dt,cap);
        paid+=v[j]*r[j]*dt;
        discharges[j]+=v[j]*r[j]*dt;
        double end=next+dt*(h-leakage)/cap;
        charged+=dt*.5*(next+end)*h;
        deposits[j]+=dt*.5*(next+end)*h;
        bleed[j]+=dt*.5*(next+end)*leakage;
        if(h>0) {
            if(conditioned)
                front.debit(int(selected[j])-1,h*dt,h*dt*(.5*(next+end)+h*esr[j]));
            paths++;
            intake.at(int(selected[j])-1)+=dt*.5*(next+end)*h;
        }
        leak+=dt*.5*(next+end)*leakage;
        loss+=dt*h*h*esr[j];
        v[j]=end;
        require(v[j]>=0 && v[j]<=3.3,"bank voltage");
    }
    require(fabs(paid-draw*dt)<1e-10,"rail power balance");
    parallel_us[paths]+=dt;
    consumed+=paid;
}
static void check(std::istream &in) {
    double initial; in>>initial;
    Quad v; v.fill(initial);
    double y=0,watts=idle*1e-6;
    tap=reference;
    double maximum=0,edge_error=0,analog_edge=0,host_edge=0;
    int changes=0,detected=0,actual=0,prior=0;
    for(tick=0;tick<length;tick++) {
        int route,tapcode;
        double target[4],ref,prev;
        in>>prev>>route>>tapcode>>ref;
        for(double &x:target) in>>x;
        require(bool(in),"short comparison trace");
        watts=prev*1e-6;
        step(v,.125,watts);
        y=sensor(v,y,.125);
        for(int i=0;i<4;i++) maximum=std::max(maximum,fabs(target[i]-v[i]));
        if ((ref>=1.65)!=bool(prior)) {analog_edge=tick;changes++;}
        if ((y>=1.65)!=bool(actual)) {host_edge=tick;detected++;actual=1-actual;}
        if (actual==(ref>=1.65)) edge_error=std::max(edge_error,fabs(analog_edge-host_edge)*.125);
        prior=ref>=1.65;
        selected={}; sources=trace.at((tick+1)/bin);
        for(int i=0;i<4;i++) for(int j=0;j<4;j++)
            if(route & (1<<(4*((j+1)%4)+i))) selected[i]=j+1;
        tap=reference-.00125*tapcode;
    }
    printf("peak_V %.10g edge_us %.8g transitions %d\n",maximum,edge_error,changes);
    require(maximum<.0001 && changes==detected && edge_error<=.25 && actual==prior,"ngspice comparison");
}
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv);
    auto &in=std::cin;
    models(in);
    int cycles,signature;
    double cost;
    in>>single>>cycles>>signature>>cost>>subdivisions;
    in>>length>>bin>>reference>>idle>>remap_pj>>toggle_pj>>scan_pj>>wake_pj;
    for(int j=1;j<=12;j++) in>>code[j];
    for(int i=0;i<7;i++) {
        int k; in>>k; require(k>=0 && k<8000,"state");
        in>>loads[k][0]>>loads[k][1];
    }
    const bool blackout=Verilated::commandArgsPlusMatch("cut_after_admission")[0];
    double target=0;
    if(Verilated::commandArgsPlusMatch("shared_reserve")[0]) {
        in>>target;
        require(target>cost,"invalid shared reserve");
    }
    trace.resize(length==32000000?400:300);
    for(auto &row:trace) for(auto &x:row) in>>x;
    require(bool(in) && length<=int(trace.size())*bin && subdivisions>0,"input");
    if(!single) {check(in);return 0;}
    post_layout=Verilated::commandArgsPlusMatch("post_layout")[0];
    if(post_layout) {
        double standby;
        in>>standby>>park_pj>>run_pj>>handoff_pj>>scan_pj>>match_pj;
        require(in && standby>0 && park_pj>0 && run_pj>0 && handoff_pj>0 &&
                scan_pj>0 && match_pj>=0,"bad post-layout profile");
        idle=standby+8*park_pj;
        // The VCD includes the digital serial remap. External crossbar
        // transition energy and auxiliary switch wake remain separate.
        remap_pj=0;
    }
    fixed_pairs=Verilated::commandArgsPlusMatch("fixed_pairs")[0];
    focus=Verilated::commandArgsPlusMatch("focus_banks")[0];
    require(!focus || (coupled && front.mode==2),"focus needs lift ports");
    const bool limited=Verilated::commandArgsPlusMatch("arrivals")[0];
    std::vector<int> arrivals;
    int available=0;
    if(limited) {
        int n; in>>n;
        require(in && n>=0 && n<=length,"arrival count");
        arrivals.resize(n);
        for(int &t:arrivals) {
            in>>t;
            require(in && t>=0 && t<length,"arrival outside window");
        }
        require(std::is_sorted(arrivals.begin(),arrivals.end()),"arrival order");
    }
    recurring=true; jobs=1;
    Vlive top;
    dut=&top;
    top.rst_n=1; top.clk=0; top.eval();
    top.rst_n=0; top.eval();
    const char *path=getenv("HADES_SAR");
    sar=path && post_layout;
    double startup_uJ=0, added=0;
    int extra_ticks=0;
    double extra_uJ=0;
    if(const char *path2=getenv("HADES_ACQUIRE")){
        std::ifstream input(path2);
        input>>extra_ticks>>extra_uJ;
        require(input && sar && extra_ticks==480 && extra_uJ>0,"missing acquisition energy");
        extra_uJ+=idle*extra_ticks*.125e-6;
    }
    if(sar) {
        std::ifstream curve(path);
        curve>>startup_uJ;
        for(int i=0;i<512;i++) curve>>lut_v[i]>>lut_uW[i];
        top.rst_n=1;top.enable=0;top.cal_req=1;top.clk=0;top.eval();
        auto pulse=[&](){top.clk=1;top.eval();top.clk=0;top.eval();};
        pulse();top.cal_req=0;
        for(int j=0;j<36;j++){
            int word,rx;curve>>word>>rx;
            require(curve && top.cal_busy && top.dac==word,"SAR trial mismatch");
            top.ready=rx;
            for(int i=0;i<768;i++)pulse();
        }
        require(top.cal_valid && !top.cal_error && !top.cal_busy,"SAR lock");
        top.ready=0;
        reference=lut_v[top.dac];
    }
    Quad v={};
    const char *aux_size=getenv("HADES_AUX_UF");
    const double cu=aux_size?std::atof(aux_size):1.;
    require(cu>0 && (conditioned || cu==1.),"backup capacitance");
    const double full=cu*por;
    double min_aux=1.55;
    double y=0,ctrl=0,aux=0,diode=0,control=0,app=0,header_uj=0,platform=0;
    double first=-1,margin=1e6;
    double at_grant=0;
    double wait_ref=0, wait_energy=0, wait_route=0, wait_input=0;
    int peak_queue=0; std::vector<int> latency;
    int grants=0,active_edges=0;
    tap=reference;
    int start_cal=-1, boot=-1, sensed=-1;
    for(tick=0;tick<length;) {
        const auto &p=trace[tick/bin];
        bool started=boot>=0 && tick>=boot;
        int stride=1;
        if(!started || (waiting && sent && !top.ldo_en) || (top.armed && !top.ready && !top.ldo_en && y<1.65))
            stride=std::max(1,200/subdivisions);
        if(front.mode && top.changing && started) stride=1;
        stride=std::min({stride,bin-tick%bin,length-tick});
        if(!started && boot>=0) stride=std::min(stride,boot-tick);
        if(limited && available<int(arrivals.size()) && arrivals[available]>tick)
            stride=std::min(stride,arrivals[available]-tick);
        double dt=stride*.125;
        if(started && !top.ldo_en) {
            if(waiting) wait_input+=dt;
            else if(top.changing) wait_route+=dt;
            else if(!top.armed) wait_ref+=dt;
            else wait_energy+=dt;
        }
        double g=0,i=0;
        if(!conditioned) {
            for(int k=0;k<4;k++) {
                int j=(k+3)%4;
                if(!started && g>0) break;
                double a=p[j]*1e-6/sq(voc[j]);
                g+=a;i+=a*(voc[j]-.18);
            }
        }
        if(started) {
            double extra=sar?lut_uW[top.dac]*dt*1e-6:0;
            added+=extra;
            double u=idle*dt*1e-6+overhead+extra;
            control+=u;ctrl-=u;
            require(ctrl>.72*cu,"control rail");
        }
        if (sar && !started && start_cal>=0) {
            double u=startup_uJ*std::max(0,std::min(tick+stride,boot-extra_ticks)-std::max(tick,start_cal))/27649.;
            if(extra_ticks)u+=extra_uJ*std::max(0,std::min(tick+stride,boot)-std::max(tick,boot-extra_ticks))/extra_ticks;
            control+=u;ctrl-=u;
            require(ctrl>.72*cu,"calibration rail");
        }
        if(boot>=0) min_aux=std::min(min_aux,sqrt(2*ctrl/cu));
        double old=ctrl,used=0;
        Quad aux_current={};
        if(!conditioned) used=backup(&ctrl,g,i,dt);
        else {
            front.update(p,dt);
            front.available(dt);
            if(ctrl<full && !(blackout && issued)) {
                double v0=sqrt(2*ctrl/cu),amps=0;
                auto &supply_current=aux_current;
                for(int pin=0;pin<4;pin++) {
                    int j=front.mode ? (pin+3)%4 : pin;
                    // The backup path borrows only one input. It releases
                    // other sources for simultaneous delivery to their banks.
                    if(front.mode && (!started || coupled) && amps>0) break;
                    supply_current[j]=front.mode ? front.bounded(j,0,v0+.18,dt,1.) :
                                                   front.current(j,0,v0+.18);
                    amps+=supply_current[j];
                }
                used=amps>0?std::min(dt,(1.55-v0)*cu/amps):dt;
                double v1=v0+amps*used/cu;
                ctrl=used<dt?full:.5*cu*v1*v1;
                for(int j=0;j<4;j++) {
                    double q=supply_current[j]*used;
                    front.debit(j,q,q*(.18+.5*(v0+v1)));
                }
            }
            if(!coupled && used<dt) front.available(dt-used);
        }
        aux+=ctrl-old;
        diode+=.18*cu*(sqrt(2*ctrl/cu)-sqrt(2*old/cu));
        if(!started && ctrl>=full && boot<0) {
            boot=tick+stride+202+(sar?27649+extra_ticks:0);
            start_cal=tick+stride+202; ctrl-=.19; control+=.19;require(ctrl>.72*cu,"calibration brownout");
        }
        if(started) {
            Quad route=(blackout && issued)?Quad{}:selected;
            selected={};
            double support=(last_load?1.46:.101)*1e-6;
            if(*std::max_element(v.begin(),v.end())<1.57) support=0;
            double draw=last_load*1e-6+support;
            if(used>0) {
                if(coupled) {
                    for(int k=0;k<4;k++) if(route[k] && !aux_current[int(route[k])-1])
                        selected[k]=route[k];
                    front.available(used);
                }
                step(v,used,draw);
            }
            selected=route;
            if(dt>used) {
                if(coupled) front.available(dt-used);
                step(v,dt-used,draw);
            }
            y=sensor(v,y,dt);
            platform+=support*dt;
            if(top.grant) {app+=last_load*1e-6*dt;active_edges+=stride;}
            else header_uj+=last_load*1e-6*dt;
        }
        tick+=stride;
        while(available<int(arrivals.size()) && arrivals[available]<=tick) ++available;
        peak_queue=std::max(peak_queue,available-retired);
        waiting=limited && available==retired;
        if(!started || tick>=length) continue;
        int before=retired,prev=issued;
        if(conditioned) {
            // Refresh at source-bin boundaries. UVLO can change within a bin.
            if(sensed!=tick/bin) {
                sensed=tick/bin;
                port_v[0]=front.sensePV(trace[sensed][0]*1e-6);
                port_v[3]=std::min(3.3,trace[sensed][3]*2250.);
            }
            port_v[1]=front.rf.live?3.3:0;
            port_v[2]=front.kin.live?3.3:0;
            if(front.mode) {
                port_v[1]=front.mode==2 ? (front.rf.live?std::min(3.3,2*front.rf.voltage()):0.) :
                          (trace[tick/bin][1]>0?front.rfTop():0.);
                constexpr double r=13.2*13.2/(4*.000263);
                port_v[2]=std::min(3.3,std::max(0.,2*sqrt(trace[tick/bin][2]*1e-6*r)-.4)/(1+r/2.25e9));
            }
            for(int j=0;j<4;j++) {
                port_high[j]=front.highTap[j]*port_v[j];
                port_low[j]=front.lowTap[j]*port_v[j];
                port_peak[j]=front.peakTap[j]*port_v[j];
            }
        }
        --tick; edge(v,y); ++tick;
        if(issued>prev) {
            if(blackout) {
                // Remove all harvester power from the next interval,
                // before the startup envelope and application execution.
                at_grant=charged;
                sources={};
                for(auto &row:trace) row={};
            }
            double usable=0;
            for(double x:v) usable+=.5*cap*std::max(0.,x*x-sq(target>0?1.56:1.66));
            margin=std::min(margin,target>0?usable-target:usable-1.1*cost-.15);
            require(margin>=0,"admission reserve");
        }
        if(top.grant && active==1) {
            grants++;
            if(first<0) first=tick*.125;
        }
        if(retired>before) {
            if(limited) {
                require(retired<=available,"completion before arrival");
                latency.push_back(tick-arrivals[retired-1]);
                waiting=retired==available;
            }
            require(last_cycles==cycles && last_signature==signature,"ROM result");
            if(blackout) break;
        }
    }
    if(blackout) require(retired==1 && issued==1 && charged==at_grant,"blackout retirement");
    double residual=charged-consumed-leak-energy(v);
    require(fabs(residual)<1e-5 && fabs(aux-ctrl-control)<1e-5,"ledger");
    require(grants>=retired && grants<=retired+1 && grants<=issued && issued<=grants+1,"retirement");
    printf("completed,grants,irq,terminal_uJ,application_uJ,header_uJ,controller_uJ,platform_uJ,remaining_uJ,backup_left_uJ,path_loss_uJ,leakage_uJ,min_bus_V,margin_uJ,first_us,active_edges,residual_uJ\n");
    printf("%d,%d,0,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%.12g,%d,%.12g\n",
           retired,grants,charged+loss+aux+diode,app,header_uj,control,platform,energy(v),ctrl,loss+diode,leak,lowest,margin,first,active_edges,residual);
    if(limited) {
        require(issued<=available,"launch before arrival");
        printf("%d",peak_queue);
        for(int t:latency) printf(" %d",t);
        puts("");
    }
    if(Verilated::commandArgsPlusMatch("intake_metrics")[0]) {
        double usable=0;
        for(int j=0;j<4;j++) {
            double e=.5*cap*sq(v[j]);
            usable+=std::max(0.,e-.5*cap*sq(1.56));
            require(fabs(deposits[j]-discharges[j]-bleed[j]-e)<1e-5,"per-bank ledger");
            printf("%.12g %.12g %.12g %.12g ",v[j],deposits[j],discharges[j],bleed[j]);
        }
        printf("%.12g %.12g %.12g %.12g %.12g %.12g %.12g %.12g %d %d %d ",
               energy(v)-usable,usable,target,1000*(base-aggregate(v)),wait_input,wait_route,wait_ref,
               wait_energy,code[single],limited && available==retired,issued>retired);
        for(double x:intake) printf("%.12g ",x);
        for(double x:parallel_us) printf("%.12g ",x);
        for(int x:bank_mask) printf("%d ",x);
        for(int x:moves) printf("%d ",x);
        for(int x:direct_moves) printf("%d ",x);
        puts("");
    }
    if(conditioned) {
        front.audit(charged+loss+aux+diode);
        front.print();
    }
    if(sar)fprintf(stderr,"SAR %.12g %.12g %.12g %.12g\n",startup_uJ,added,cu,min_aux);
    top.final();
}
