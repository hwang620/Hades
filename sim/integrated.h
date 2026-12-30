// Optional Verilated top. q.scan is dynamic energy per controller clock (uJ).
extern unsigned sample(int, unsigned, unsigned, unsigned, unsigned, unsigned long long, int, int, int,
                       int, int, int, int, unsigned *);
enum { LDO=1<<15, ARMED=1<<26, GRANT=1<<27, CHANGING=1<<28, ACCEPTED=1<<29, PENDING=1<<30 };
#ifdef SWEEP_BANKS
// Capacitance-weighted branch drops in mV. Only the edge sees the ESR
// cutoffs and profiled isolation budgets when programming the ladder.
static double drop[331][BANK_COUNT], threshold_step;
#else
static double drop[331][4];
#endif
static int taps[JOBS+1], order[JOBS];

static void load_design(int single) {
#ifdef SWEEP_BANKS
    assert(scanf("%lf", &threshold_step)==1 && threshold_step>0);
    for (int k=0; k<=330; ++k)
        for (int i=0; i<BANK_COUNT; ++i)
            assert(scanf("%lf",&drop[k][i])==1 && isfinite(drop[k][i]));
    for (int i=single ? single : 1; i<=(single ? single : JOBS); ++i)
        assert(scanf("%d",&taps[i])==1 && taps[i]>=5 && taps[i]<=33);
#else
#ifdef PULSE_PORT
    FILE *f = fopen("build/pulse/sc_startup.txt", "r");
#elif defined(FAST_PORT)
    FILE *f = fopen("build/fast/sc_startup.txt", "r");
#else
    FILE *f = fopen("build/route/sc_startup.txt", "r");
#endif
    assert(f);
    for (int i=0; i<=330; ++i)
        for (int j=0; j<4; ++j)
            assert(fscanf(f, "%lf", &drop[i][j]) == 1 && isfinite(drop[i][j]));
    fclose(f);
#ifdef PULSE_PORT
    f = fopen("build/firmware/pulse.txt", "r");
#elif defined(FAST_PORT)
    f = fopen("build/firmware/fast.txt", "r");
#else
    f = fopen("build/firmware/switched.txt", "r");
#endif
    assert(f);
    for (int i=1; i<=JOBS; ++i) {
        int id, cycles;
        unsigned signature;
        assert(fscanf(f,"%d%d%d%x",&id,&taps[i],&cycles,&signature)==4);
        assert(i==id && taps[i]>0 && taps[i]<64);
    }
    fclose(f);
#endif
    if (single) return;
    for (int i=1; i<=JOBS; ++i) {
        // Same page-local stable energy sort as scripts/replay.py.
        int k=i-1;
        while (k > (i>8 ? 8 : 0) && rom[order[k-1]].energy > rom[i].energy) {
            order[k]=order[k-1];
            --k;
        }
        order[k]=i;
    }
}

// Clock parking is external. During a grant the route is held across the
// recorded MCU waveform. At an armed wait, wake on ready or a route change.
static unsigned step_top(Run *s, const Config *q, int bit, unsigned word, int done) {
    const double lo[] = {.40,.40,.38,.39};
    const double *p = source[q->window][(int)(s->time/10000)];
    unsigned under=0, valid=0, present=0, prefer=0;
    unsigned long long bank_less=0;
    double sum=0;
#ifndef SWEEP_BANKS
    const double threshold_step=.00125;
#endif
    for (int i=0; i<BANK_COUNT; i++) {
        double v=s->banks.v[i];
        assert(v>=0 && v<=3.3);
        double x=v*100;
        int k=(int)fmin(329,x);
#ifdef SWEEP_BANKS
        // One comparator bit per ordered pair. Ignore close voltages to
        // avoid chattering between nearly equal banks at cold start.
        for (int j=0; j<BANK_COUNT; ++j)
            if (s->banks.v[j]+.20<v) bank_less |= 1ULL<<(i*BANK_COUNT+j);
        // Same piecewise transfer as the offline calibration.
        double frac=(x*x-k*k)/(2*k+1);
#else
        double frac=x-k;
#endif
        sum += drop[k][i]+frac*(drop[k+1][i]-drop[k][i]);
        for (int j=0; j<4; j++) {
            if (p[j]<=0) continue;
            // PULSE board wiring: thermal, solar, RF, kinetic. No source
            // sensing oracle. Convert the switch word back to trace order.
#ifdef PULSE_PORT
            int pin=(j+1)%4;
#else
            int pin=j;
#endif
            present |= 1u<<pin;
            unsigned mask=1u<<(BANK_COUNT*pin+i);
            double u=open_v[j]-.05*(open_v[j]-v);
            double upper=high_frac[j]*u;
#ifdef SWEEP_BANKS
            int held=(s->banks.route>>(BANK_COUNT*j+i))&1;
            // Disconnect at the characterized upper limit. A disconnected
            // pair must return 10 mV inside it before reconnecting.
            if (!held) upper-=.010;
#endif
            if (v<lo[j]*u) under |= mask;
            else if (v<=upper && v<3.3) valid |= mask;
#ifdef SWEEP_BANKS
            if (v<(.5+(held ? q->band : -q->band))*u) prefer |= mask;
#else
            if (fabs(v-.5*u)<.10*u) prefer |= mask;
#endif
        }
    }
    unsigned route;
    unsigned state=sample(0,present,under,valid,prefer,bank_less,bit<0,0,done==1,bit>=0,bit==31,
                          bit>=0 ? (word>>bit)&1 : 0,0,&route);
    // Blank admission for reset, track and 32 us of settling every 2 ms.
    int ready=fmod(s->time,2000.)>=36 && sum >= threshold_step*((state>>20)&63);
#ifdef SWEEP_BANKS
    int admitted=(state&ARMED) && ready;
    if (admitted) {
        assert(!(state&(GRANT|LDO|CHANGING)) && s->admitted==s->grants);
        // Verification only. This assertion cannot affect ready.
        int id=(state>>16)&15;
        assert(id && id<=JOBS && ((state>>20)&63)==(unsigned)taps[id]);
        double energy=rom[id].energy-(.25-prefix_uj(q->staged));
        if (!q->row->id) {
            energy+=.04;
            if (id==order[7] || id==order[JOBS-1]) energy+=.19;
        }
        assert(reserve(s,q)>=1.10*(energy+.15));
        ++s->admitted;
        ++s->rail_starts;
        s->ramp_ticks=0;
    }
#endif
    int sleep=(state&ARMED) && !ready && bit<0 && !done;
    if (!sleep) {
        state=sample(0,present,under,valid,prefer,bank_less,bit<0,ready,done==1,bit>=0,bit==31,
                     bit>=0 ? (word>>bit)&1 : 0,1,&route);
        debit(s,q->scan);
        ++s->checks;
    }
    const unsigned mask=(1u<<BANK_COUNT)-1;
#ifdef PULSE_PORT
    route=(route>>BANK_COUNT) | ((route&mask)<<(3*BANK_COUNT));
#endif
    if (route!=s->banks.route) {
        debit(s,q->remap+q->toggle*__builtin_popcount(route^s->banks.route));
        ++s->changes;
        s->banks.route=route;
    }
    unsigned used=0;
    for (int j=0; j<4; j++) {
        unsigned row=(route>>(BANK_COUNT*j))&mask;
        assert(__builtin_popcount(row)<=1 && !(used&row));
        used|=row;
    }
#ifdef SWEEP_BANKS
    // Debit the switched rail on the actual LDO-only edges. The
    // envelopes bound precharge and main switch current in analog/power_gate.py.
    if ((state&LDO) && !(state&GRANT)) {
        assert(s->admitted==s->grants+1 && s->ramp_ticks<49);
        int tick=s->ramp_ticks++;
        double watts=q->staged ? (tick<48 ? ramp_watts(q->staged,tick) : 0) : .005;
        double before=s->cpu;
        advance(s,q,.125,watts,&s->cpu);
        s->startup+=s->cpu-before;
        return state;
    }
    assert(!admitted);
#endif
    if (done==2) {
        assert(!sleep);
        advance(s,q,.125,.0078,&s->service);
    } else advance(s,q,sleep ? q->step : .125,0,NULL);
    return state;
}

static void integrated(Run *s, const Config *q) {
    int single=q->row->id, page=0;
    load_design(single);
    unsigned route;
    sample(1,0,0,0,0,0,0,0,0,0,0,0,1,&route);
#if defined(FAST_PORT) && !defined(SWEEP_BANKS)
    if (single) {
        assert(q->row->trip>0 && q->row->trip<64);
        taps[single]=(int)q->row->trip;
    }
#else
    assert(q->quota==1);
#endif
    while (s->ctrl < por && s->time < END_US)
        advance(s,q,q->step,0,NULL);
    if (!advance(s,q,25.2,0,NULL)) return;
    debit(s,.19);
    s->started=1;
    while (s->time < END_US) {
        int n=single ? 1 : page ? 6 : 8;
        unsigned state=0;
        for (int i=0; i<n; ++i) {
            unsigned id=single ? single : order[page+i];
            unsigned frame=((unsigned)i<<29)|(1u<<28)|(id<<24)|(2u<<20)|((8-i)<<12)
                          |(!!single<<11)|(taps[id]<<5)|((q->quota-1)<<1);
            for (int bit=31; bit>=0; --bit) {
                if (s->time>=END_US) return;
                state=step_top(s,q,bit,frame,0);
            }
            assert(state&ACCEPTED);
        }
        for (int i=0; single || i<n; ++i) {
            while (!(state&GRANT)) {
                if (s->time>=END_US) return;
                state=step_top(s,q,-1,0,0);
            }
            int id=(state>>16)&15;
            assert(id==(single ? single : order[page+i]) && ((state>>20)&63)==(unsigned)taps[id]);
            Image job=rom[id];
            // The certificate covers the entire session even with zero new input.
            double cost=q->quota*job.energy-(q->quota-1)*(.25-.0039);
#ifdef SWEEP_BANKS
            assert(s->ramp_ticks==49 && s->admitted==s->grants+1);
            // The ramp is already in the ledger. Only budget the remaining load here.
            cost-=q->staged ? .25 : 49*.125*.005;
#endif
            double margin=reserve(s,q)-cost-q->gate-(single ? 0 : .04);
            assert(margin>0);
#ifdef FAST_PORT
            double budget=1.10*cost+(single ? .165 : .15);
            assert(reserve(s,q)>=budget);
#endif
            s->min_reserve=fmin(s->min_reserve,margin);
            if (!s->grants) s->first=s->time;
            ++s->sessions;
#ifdef SWEEP_BANKS
            ++s->grants; // count the hardware grant even when the trace ends during startup
#endif
            if (!spend(s,q,q->gate,q->wake,&s->service)) return;
#ifdef SWEEP_BANKS
            if (!q->staged) {
                double before=s->cpu;
                int ok=advance(s,q,50-49*.125,.005,&s->cpu);
                s->startup+=s->cpu-before;
                if (!ok) return;
            }
#else
            if (!spend(s,q,.25,50,&s->cpu)) return;
#endif
            for (int item=0; item<q->quota; ++item) {
                if (item) {
                    // Clock the real four-cycle reset gap. The load is charged
                    // over the same four cycles, without advancing time twice.
                    for (int k=0;k<4;k++) {
                        if (s->time>=END_US) return;
                        assert(!(state&GRANT));
                        state=step_top(s,q,-1,0,2);
                    }
                }
                assert((state&GRANT) && ((state>>16)&15)==(unsigned)id);
#ifndef SWEEP_BANKS
                ++s->grants;
#endif
                for (int j=0; j<job.n; ++j)
                    if (!advance(s,q,job.load[j].duration,job.load[j].watts,&s->cpu)) return;
                if (!single && !spend(s,q,.04,6,&s->nvm)) return;
                ++s->done;
                ++s->retired[id];
                if (s->time>=END_US) return;
                state=step_top(s,q,-1,0,1);
                assert(!(state&GRANT));
            }
        }
        assert(!(state&PENDING));
        if (page) ++s->rounds;
        page=8-page;
#ifndef SWEEP_BANKS
        while (reserve(s,q)<.21) {
            if (s->time>=END_US) return;
            step_top(s,q,-1,0,0);
        }
#endif
        if (!spend(s,q,.19,25.2,&s->nvm)) return;
        ++s->reads;
    }
}
