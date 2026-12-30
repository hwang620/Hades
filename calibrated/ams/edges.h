#pragma once
using Quad = std::array<double,4>;
constexpr double period=125e-9;
constexpr Quad voc={3.70,3.50,3.25,3.40}, lo={.40,.40,.38,.39}, hi={.86,.84,.76,.80};
constexpr int header[]={
#include "../../sim/header.inc"
};
static Vlive *dut;
static bool conditioned, match_window, coupled, focus;
static Quad port_v,port_low,port_high,port_peak;
static FILE *out;
static bool recurring, waiting, fixed_pairs;
// Per-source assignment audit. Exclude disconnection/reconnection to
// the same bank, and keep a separate mask of banks actually selected.
static int assigned[4], bank_mask[4], moves[4], direct_moves[4];
static int retired, last_signature, last_cycles, issued, last_load;
static double overhead;
// Dynamic energy in pJ/clock. Park also covers skipped, settled clocks.
static bool post_layout;
static double park_pj, run_pj, handoff_pj, match_pj;
static int tick, length, bin, inject, single, ramp, active, sent, bit, jobs;
static bool cut;
static double reference, idle, tap, power, lut_v[512], lut_uW[512];
static bool sar;
static Quad selected, sources;
static double remap_pj, toggle_pj, scan_pj, wake_pj;
static int code[13], loads[8000][2];
static std::vector<Quad> trace;

static void require(bool ok, const char *what) {
    if (!ok) {
        fprintf(stderr,"AMS at tick %d: %s\n",tick,what);
        exit(1);
    }
}

// Fixed selector wiring. The pulsed rectifier gets first access to
// low series resistance, followed by continuous boost, bridge and PV.
// Counters and analog source IDs always remain in physical input order.
static int source_pin(int j) {
    constexpr int by_class[]={3,0,2,1};
    return coupled ? by_class[j] : (j+1)%4;
}

static void edge(const Quad &v, double ready) {
    auto &m=*dut;
    const auto &p=trace.at((tick+1)/bin);
    int last_route=m.route;
    m.rst_n=tick>=4;
    m.brownout=inject && !cut && active==100;
    if (m.brownout) cut=true;
    m.ready=ready>=1.65;
    m.match_window=match_window;
    m.coupled=coupled;
    m.focus=focus && !fixed_pairs;
    m.above_floor=m.rail_capable=0;
    if(coupled) for(int i=0;i<4;++i) {
        if(v[i]>=1.56) m.above_floor|=1<<i;
        if(port_high[i]>=1.56) m.rail_capable|=1<<source_pin(i);
    }
    m.present=m.below=m.inside_window=m.preferred=m.bank_less=0;
    for (int i=0;i<4;i++) {
        require(v[i]>=(recurring?0:1.5) && v[i]<=3.3,"outside calibrated voltage range");
        for (int j=0;j<4;j++) {
            if (v[j]+.2<v[i]) m.bank_less|=1<<(4*i+j);
            if ((conditioned?port_high[j]:p[j])<=0 || (fixed_pairs && i!=j)) continue;
            int pin=source_pin(j), mask=1<<(4*pin+i);
            m.present|=1<<pin;
            double u=voc[j]-.05*(voc[j]-v[i]);
            bool held=m.route&mask;
            if (conditioned) {
                // One ladder step on RF entry; release at the same
                // characterized ceiling as the ordinary window.
                double gap=(focus && j==1)?port_v[j]/64:.01;
                if(v[i]<port_low[j]) m.below|=mask;
                else if(v[i]<=port_high[j]-(held?0:gap)) m.inside_window|=mask;
                if(v[i]<port_peak[j]+(held?.04:-.04)*port_v[j]) m.preferred|=mask;
                continue;
            }
            if (v[i]<lo[j]*u) m.below|=mask;
            else if (v[i]<=hi[j]*u-(held?0:.01) && v[i]<3.3) m.inside_window|=mask;
            if (v[i]<(.5+(held?.04:-.04))*u) m.preferred|=mask;
        }
    }
    bool send=m.rst_n && sent<jobs && (sent!=6 || !m.pending || bit);
    m.serial_valid=send;
    m.serial_start=send && !bit;
    m.enable=m.rst_n && !send && !waiting;
    if (send) {
        unsigned id=single?single:sent+1;
        unsigned frame=((id&7)<<29)|(1<<28)|(id<<24)|(1<<20)|(id<<12)|(code[id]<<5);
        if (recurring) frame|=1u<<11;
        m.serial_bit=(frame>>(31-bit))&1;
    }
    m.eval();
    bool route_busy=m.changing;
    bool handoff=(m.armed && m.ready) || (m.ldo_en && !m.grant) || (m.grant && m.task_done);
    bool in_run=m.grant;
    int completed_cycles=active;
    int qualified=m.armed && m.ready;
    bool scan=m.rst_n && !waiting && (!m.grant || m.task_done) && !(m.armed && !m.ready);
    int done=(m.grant && m.task_done)?m.task_id:0, result=done?m.result:0;
    m.clk=1; m.eval();
    m.clk=0; m.eval();
    require(!m.malformed,"malformed descriptor");
    if (m.brownout) require(!m.grant && !m.ldo_en && !m.reset_n && m.pending,"brownout reset");
    if (send && ++bit==32) {
        require(m.accepted,"descriptor not accepted");
        bit=0; sent++;
    }
    // Hold the new controls for all Newton iterations of the next interval.
    tap=sar?lut_v[m.dac]:reference-.00125*m.vref_code;
    selected={}; sources=p;
    for (int j=0;j<4;j++) {
        bool used=false;
        for (int i=0;i<4;i++) if (m.route & (1<<(4*source_pin(j)+i))) {
            require(!used && !selected[i],"crossbar conflict");
            if(assigned[j] && assigned[j]!=i+1) {
                moves[j]++;
                if(last_route & (15<<(4*source_pin(j)))) direct_moves[j]++;
            }
            assigned[j]=i+1;
            bank_mask[j]|=1<<i;
            used=true; selected[i]=j+1;
        }
    }
    int load=0;
    if (!m.ldo_en) ramp=0;
    else if (!m.grant) {
        require(ramp<49,"header timeout");
        if (ramp<48) load=100*header[ramp];
        ramp++;
    }
    if (m.grant) {
        require(ramp>=48 && m.power_uw<8000,"invalid launch");
        load=loads[m.power_uw][m.wr];
        require(load>0,"uncharacterized MCU state");
        active++;
    } else active=0;
    // Account for clocked control activity, remapping and switch transitions.
    int flips=__builtin_popcount(last_route^m.route);
    double control=scan ? scan_pj : 0;
    if (post_layout) {
        // The baseline clock energy is already in idle for every elapsed
        // cycle, including the compressed waiting intervals in window.cpp.
        double edge_pj=handoff ? handoff_pj : in_run ? run_pj : scan ? scan_pj : park_pj;
        control=edge_pj-park_pj;
        if(route_busy) {
            // The matching trace cycles the reference state machine too.
            // Account for that clock tree once even if RUN was parked.
            control+=match_pj+(!scan && !handoff ? scan_pj-edge_pj : 0);
        }
    }
    if (active==1) control+=wake_pj;
    if (flips) control+=remap_pj+flips*toggle_pj;
    if (done) {
        retired++;
        last_signature=result;
        last_cycles=completed_cycles;
    }
    issued+=qualified;
    last_load=load;
    overhead=control*1e-6;
    power=(idle+load+8*control)*1e-6;
    if (!out) return;
    fprintf(out,",%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d\n",m.route,m.vref_code,m.task_id,
            qualified,m.ldo_en,m.grant,load,done,result,m.brownout,m.pending);
}
