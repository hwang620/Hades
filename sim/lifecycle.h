// InK-style timer adapter for a recurring task. All states share the replay
// integrator. A single compare flag coalesces while firmware masks interrupts.
enum Phase {OFF, BOOT, INIT, SETUP, RECOVER, SLEEP, CLOCK, ENTRY, SAMPLE, ADC, ISR, RESTORE, ACTIVATE, FIRST, DISPATCH, NEXT, APP, SEAL, FINISH, FLIP, PHASES};
static const char *phase_name[]={"off","boot","init","setup","recovery","sleep","osc","entry","sample","adc","isr",
                                 "restore","activate","first","dispatch","after_resume","app","seal","finish","flip"};
typedef struct {
    double us, uj;
} Work;
typedef struct {
    double time[PHASES], energy[PHASES];
    int interrupted, outputs, repaired, dropped, boots, lost, ticks, wakes, resumes, pending, coalesced, delivered, adc, returned, rejected, passed;
} Ledger;

static int phase(Run *s, const Config *q, Ledger *l, int id, Work w) {
    assert(w.us>0 && w.uj>=0);
    double *account=id==APP ? &s->cpu : &s->service;
    double t=s->time, e=*account;
    int ok=spend(s,q,w.uj,w.us,account);
    l->time[id]+=s->time-t;
    l->energy[id]+=*account-e;
    return ok && s->time<END_US;
}

static void expire(Ledger *l, double now, double next, double period) {
    if (now+1e-7<next) return;
    int ticks=1+(int)floor((now+1e-7-next)/period);
    l->ticks+=ticks;
    l->coalesced+=ticks-1;
    ++l->dropped;
}

static void life_header(void) {
    printf("completed,grants,aborted,boots,lost_state,compares,dropped,wakes,resumes,pending_irq,coalesced,irq,adc_samples,"
           "returns,passed,rejected,terminal_uJ,platform_uJ,remaining_uJ,path_loss_uJ,min_bus_V,aborted_app_uJ,outputs,repaired,application_irq");
    for(int i=0;i<PHASES;i++) printf(",%s_us,%s_uJ",phase_name[i],phase_name[i]);
    puts("");
}

// Persistent status at a power cut. Only the index store counts as completion.
enum Boundary {NEW, READY, FINISHED, COMMITTING, COMMITTED};
enum Segment {COLD, SELECT_TASK, SAVE, FINISH_TASK, FLIP_INDEX, RETRY, RETRY_SAVE,
              RETRY_FINISH, RETRY_FLIP, RECOVER_FINISHED, RECOVER_FLIP, AFTER, RESUME_NEXT, SEGMENTS};

static void lifecycle(int integrated) {
    int id, periodic, one_shot;
    double por_v, first_tick;
    Config cfg={.cpu=1,.cap=47,.ohm=2,.policy=THREADS};
    Work segments[SEGMENTS]={0};
    if(integrated) {
        for(int i=0;i<SEGMENTS;i++) {
            assert(scanf("%lf%lf",&segments[i].us,&segments[i].uj)==2);
            assert(segments[i].us>0 && segments[i].uj>0);
        }
    }
    life_header();
    while(scanf("%d",&id)==1) {
        assert(id>=1 && id<=JOBS);
        assert(scanf("%d%d%lf%lf%lf%lf%lf%lf",&periodic,&one_shot,&cfg.poll,&first_tick,&cfg.step,&cfg.top,
                     &por_v,&cfg.standby)==8);
        assert(first_tick>0 && cfg.poll>=first_tick && cfg.step>0 && por_v>1.56 && por_v<=cfg.top && cfg.standby>0);
        Work work[PHASES]={0}, deny;
        int fields[]={BOOT,INIT,SETUP,RECOVER,CLOCK,ENTRY,SAMPLE,ADC,ISR,RESTORE,ACTIVATE,FIRST,DISPATCH,NEXT};
        for(unsigned i=0;i<sizeof(fields)/sizeof(*fields);i++) {
            Work *w=&work[fields[i]];
            assert(scanf("%lf%lf",&w->us,&w->uj)==2 && w->us>0 && w->uj>0);
        }
        assert(scanf("%lf%lf",&deny.us,&deny.uj)==2 && deny.us>0 && deny.uj>0);
        int preempt=0, per_task=0, calls=1;
        if(integrated) {
            assert(scanf("%d%d%d",&preempt,&per_task,&calls)==3);
            assert(calls>=1 && calls<=64);
            assert((preempt==0 || preempt==1) && (per_task==0 || per_task==1));
        }
        Run run={.cap=cfg.cap,.min_bus=9,.started=1};
        Run *s=&run;
        const Image job=rom[id];
        Ledger l={0};
        double next=INFINITY, standby=cfg.standby;
        int powered=0, running=0, persistent=0, dispatch=0;
        enum Boundary state=NEW;
        int in_app=0, cursor=0, retry=0;
        double app_start=0;
        const double max_irq=work[CLOCK].uj+work[ENTRY].uj+work[SAMPLE].uj+work[ADC].uj+
                             fmax(work[ISR].uj,deny.uj)+work[RESTORE].uj;
        while(s->time<END_US) {
            if (!powered) {
                if(in_app && state==READY) {
                    ++s->aborted;
                    s->abort_cost+=s->cpu-app_start;
                }
                in_app=0;
                cfg.standby=0;
                if(s->v<por_v) {
                    if(!phase(s,&cfg,&l,OFF,(Work){cfg.step,0})) break;
                    continue;
                }
                assert(reserve(s,&cfg)>work[BOOT].uj+work[INIT].uj+work[SETUP].uj+max_irq);
                next=INFINITY;
                ++l.boots;
                if(!phase(s,&cfg,&l,BOOT,work[BOOT])) break;
                if(!integrated && l.boots==1 && !phase(s,&cfg,&l,INIT,work[INIT])) break;
                if(!phase(s,&cfg,&l,SETUP,work[SETUP])) break;
                cfg.standby=standby;
                powered=1;
                running=0;
                dispatch=0;
                next=s->time+first_tick;
            }
            if(reserve(s,&cfg)<.001) {
                expire(&l,s->time,next,cfg.poll);
                ++l.lost;
                powered=0;
                continue;
            }
            if(!running && s->time+1e-7<next) {
                double dt=fmin(cfg.step,next-s->time);
                if(!phase(s,&cfg,&l,SLEEP,(Work){dt,0})) break;
                continue;
            }
            // GIE is set for normal InK payloads and masked in __task_commit
            // after a reset. A pending flag survives a masked interval.
            if(s->time+1e-7>=next && (!in_app || (preempt && !retry))) {
                int ticks=1+(int)floor((s->time+1e-7-next)/cfg.poll);
                l.ticks+=ticks;
                l.coalesced+=ticks-1;

                next+=ticks*cfg.poll;
                double peak=running ? rail_peak : fmax(rail_peak,work[CLOCK].uj/work[CLOCK].us);
                double margin=balance(s,&cfg)-cfg.cap*sq(1.56+peak*cfg.ohm/1.55)/2;
                if(margin<max_irq+.001) {
                    ++l.dropped;
                    ++l.lost;
                    powered=0;
                    continue;
                }
                if(!running) {
                    ++l.wakes;
                    if(!phase(s,&cfg,&l,CLOCK,work[CLOCK])) {
                        ++l.dropped;
                        break;
                    }
                }
                l.pending+=running;
                l.interrupted+=in_app;
                ++l.delivered;
                if(!phase(s,&cfg,&l,ENTRY,work[ENTRY])) break;
                if(!periodic) next=INFINITY;
                if(!phase(s,&cfg,&l,SAMPLE,work[SAMPLE])) break;
                // ADC12_B uses a synchronous read with the CPU clock parked.
                if(!phase(s,&cfg,&l,ADC,work[ADC])) break;
                ++l.adc;
                int pass=s->v>=cfg.top;
                if(!phase(s,&cfg,&l,ISR,pass ? work[ISR] : deny)) break;
                // Re-arm at the MMIO write, before POP and RETI.
                if(!periodic) next=(one_shot && pass) ? INFINITY : s->time+first_tick;
                if(!phase(s,&cfg,&l,RESTORE,work[RESTORE])) break;
                ++l.returned;
                l.passed+=pass;
                l.rejected+=!pass;
                // A per-task check releases an already powered, queued task.
                if(!running && pass && per_task && dispatch) {
                    running=1;
                    continue;
                }
                if(!running && pass) {
                    // A retained ready thread is already in the run queue.
                    // Resume goes directly to task entry. Only a new thread
                    // requires an event post and first scheduler transition.
                    if(integrated) {
                        retry=state==READY;
                        if(state!=NEW) ++l.resumes;
                        if(state==FINISHED || state==COMMITTING) {
                            int which=state==FINISHED ? RECOVER_FINISHED : RECOVER_FLIP;
                            if(!phase(s,&cfg,&l,RECOVER,segments[which])) break;
                            ++s->done;
                            ++l.repaired;
                            state=COMMITTED;
                            if(!phase(s,&cfg,&l,NEXT,segments[AFTER])) break;
                        } else {
                            int which=state==NEW ? COLD : retry ? RETRY : RESUME_NEXT;
                            if(!phase(s,&cfg,&l,state==NEW ? INIT : RECOVER,segments[which])) break;
                        }
                        dispatch=0;
                    } else if(persistent) {
                        ++l.resumes;
                        if(!phase(s,&cfg,&l,RECOVER,work[RECOVER])) break;
                        dispatch=0;
                    } else {
                        if(!phase(s,&cfg,&l,ACTIVATE,work[ACTIVATE])) break;
                        persistent=1;
                        dispatch=FIRST;
                    }
                    running=1;
                }
                continue;
            }
            if(integrated) {
                if(!in_app) {
                    if(dispatch) {
                        Work w=segments[SELECT_TASK];
                        if(reserve(s,&cfg)<w.uj+.001) goto loss;
                        if(!phase(s,&cfg,&l,DISPATCH,w)) break;
                    }
                    ++s->grants;
                    app_start=s->cpu;
                    state=READY;
                    in_app=1;
                    cursor=0;
                }
                // Suspend at a load boundary, service, then continue this
                // same invocation. Masked retries run to TASK_FINISHED.
                // Batch sensitivity repeats the pulse train without a commit
                // between calls. Loss resets the cursor to the first call.
                for(;cursor<job.n*calls;cursor++) {
                    if(preempt && !retry && s->time+1e-7>=next) break;
                    Pulse p=job.load[cursor%job.n];
                    Work w={p.duration,p.watts*p.duration};
                    if(reserve(s,&cfg)<w.uj+.001) goto loss;
                    if(!phase(s,&cfg,&l,APP,w)) goto finish;
                }
                if(cursor<job.n*calls) continue;
                ++l.outputs;
                for(int i=0;i<3;i++) {
                    Work w=segments[(retry ? RETRY_SAVE : SAVE)+i];
                    if(reserve(s,&cfg)<w.uj+.001) goto loss;
                    if(!phase(s,&cfg,&l,SEAL+i,w)) goto finish;
                    state=i==0 ? FINISHED : i==1 ? COMMITTING : COMMITTED;
                }
                ++s->done;
                retry=0;
                dispatch=1;
                if(per_task) {
                    running=0;
                    if(one_shot) next=s->time+first_tick;
                }
                in_app=0;
                continue;
            }
            if(reserve(s,&cfg)<work[dispatch].uj+.001) {
                expire(&l,s->time,next,cfg.poll);
                ++l.lost;
                powered=0;
                continue;
            }
            if(dispatch && !phase(s,&cfg,&l,dispatch,work[dispatch])) break;
            dispatch=dispatch ? DISPATCH : NEXT;
            ++s->grants;
            double start=s->cpu;
            for(int i=0;i<job.n;i++) {
                Pulse p=job.load[i];
                Work w={p.duration,p.watts*p.duration};
                if(reserve(s,&cfg)<w.uj+.001) {
                    expire(&l,s->time,next,cfg.poll);
                    ++s->aborted;
                    ++l.lost;
                    s->abort_cost+=s->cpu-start;
                    powered=0;
                    break;
                }
                if(!phase(s,&cfg,&l,APP,w)) goto finish;
            }
            if(powered) {
                ++s->done;
                ++l.outputs;
            }
            continue;
loss:
            expire(&l,s->time,next,cfg.poll);
            ++l.lost;
            powered=0;
        }
finish:
        if(powered) expire(&l,s->time,next,cfg.poll);
        double energy=0,time=0;
        for(int i=0;i<PHASES;i++){energy+=l.energy[i];time+=l.time[i];}
        assert(fabs(time-END_US)<1e-4 && fabs(energy-s->cpu-s->service)<1e-5);
        assert(fabs(s->charged-energy-balance(s,&cfg)-s->platform)<1e-5);
        assert(s->done+s->aborted<=s->grants && s->grants<=s->done+s->aborted+1);
        assert(l.passed+l.rejected==l.returned && l.returned<=l.adc && l.adc<=l.delivered);
        assert(l.ticks==l.dropped+l.delivered+l.coalesced);
        printf("%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f",
               s->done,s->grants,s->aborted,l.boots,l.lost,l.ticks,l.dropped,l.wakes,l.resumes,l.pending,l.coalesced,
               l.delivered,l.adc,l.returned,l.passed,l.rejected,s->charged+s->path_loss,
               s->platform,balance(s,&cfg),s->path_loss,s->min_bus,s->abort_cost);
        printf(",%d,%d,%d",l.outputs,l.repaired,l.interrupted);
        for(int i=0;i<PHASES;i++) printf(",%.9f,%.9f",l.time[i],l.energy[i]);
        puts("");
    }
}
