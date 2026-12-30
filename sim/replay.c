// Two sequential pages on a persistent supply. Units: V, ohm, uF, W, us, uJ.
#include <stdlib.h>
#ifdef NDEBUG
#error "Replay requires assertions for input and energy validation."
#endif
#include "wave.h"
#include "passive.h"
#include "banks.h"

enum { JOBS = 14, BINS = 300, END_US = 3000000 };
// Six successive 1 us power envelopes from analog/power_gate.py.
static const double ramp_mw[]={6,3,2,1,1,5};
// Integer units of 0.1 mW per 125 ns tick, checked by analog/power_gate.py.
static const unsigned char header[] = {
#include "header.inc"
};
_Static_assert(sizeof header == 48, "wrong header duration");

static double ramp_watts(int mode, int tick) {
    return mode == 2 ? header[tick] * .0001 : ramp_mw[tick/8] * .001;
}

static double prefix_uj(int mode) {
    if (mode != 2) return mode ? .018 : .25;
    int sum = 0;
    for (int i = 0; i < 48; i++) sum += header[i];
    return sum / 80000.;
}

static const double open_v[] = {3.70, 3.50, 3.25, 3.40}, high_frac[] = {.86, .84, .76, .80};
static double source[3][BINS][4];
static FILE *events, *vectors;

typedef struct {
    Pulse *load;
    int n;
    double energy;
} Image;
static Image rom[JOBS + 1];
typedef struct {
    int id, code, weight[4];
    unsigned frame;
    double trip;
} Row;
typedef struct {
    int window, split, cpu, capture;
    int policy, quota, reuse;
    double cap, ohm, step, poll, standby, scan, remap, toggle, source_ohm, top;
    double band;
    int staged, poll_mode;
    double accept, accept_us;
    double gate, wake, setup, setup_us, service, service_us, reject, reject_us;
    Row row[JOBS];
} Config;

typedef struct {
    Banks banks;
    double cap, retained, voltage_max;
    int changes, checks, sessions, aborted, reused;
    double time, v, ctrl, cold_in, backup_gain, aon, incident, charged;
    double path_loss, backup_loss;
    int polls_ok, polls_denied, polls_skipped, rail_starts;
    double accept_cost, deny_cost, activate_cost, abort_cost;
    double platform, cpu, nvm, service, first, min_bus, min_reserve, blank;
    int retired[JOBS + 1];
    double first_round, delay, latest, credit;
    int last_bin, routed, started, inactive, waits, rejects;
    int admitted, ramp_ticks;
    double startup;
    int remaps, flips, grants, done, rounds, first_event, updates, reads;
} Run;

enum { MIXED, RESIDENT, INTERRUPT, THREADS, SENTINEL, BANKED, BUFFER, STAGES, COLD_BANKED, LIVE };

static double balance(const Run *s, const Config *q) {
    return q->split ? banks_left(&s->banks) : s->cap * sq(s->v) / 2;
}

static double reserve(const Run *s, const Config *q) {
    return q->split ? banks_energy(&s->banks)
                    : balance(s, q) - q->cap * sq(1.56 + rail_peak * q->ohm / 1.55) / 2;
}

// The two storage models use capacitor-side task power. Check peak droop
// separately, as in the single-job replay. No charge sharing across banks.
static double take(Run *s, const Config *q, double watts, double dt) {
    if (q->split)
        return banks_draw(&s->banks, watts, dt);
    double end = sq(s->v) - 2 * watts * dt / s->cap;
    if (end <= 0)
        return 0;
    // Ideal series/parallel reconfiguration preserves C*V^2. The smallest
    // stage defines the residual energy that cannot be used by a task.
    int contract = q->policy == STAGES && end < sq(1.60) && s->cap > q->cap;
    if (contract)
        end *= 4;
    double bus = sqrt(end) - .010 - q->ohm * watts / sqrt(end);
    if (bus < 1.50)
        return 0;
    if (contract) {
        s->cap /= 4;
        s->changes++;
    }
    s->v = sqrt(end);
    return bus;
}

// Integrate the common path from terminal to capacitor. With active source
// conductance g and equivalent voltage voc, I=(voc-v)*g/(1+gR).
// Thus integral(R I^2 dt) = C R g/(1+gR) * integral((voc-v) dv).
static void rail_energy(Run *s, double end, double voc, double gr) {
    double start = s->v;
    s->path_loss += .5 * s->cap * (end-start) * (2*voc-start-end) * (gr/(1+gr));
    s->charged += s->cap * (sq(end) - sq(start)) / 2;
}

static void charge(Run *s, const Config *q, const double *p, double dt) {
    if (q->split) {
        double lost = fmin(s->blank, dt);
        s->blank -= lost;
        if (dt > lost)
            s->charged += banks_charge(&s->banks, p, dt - lost, q->source_ohm, &s->path_loss);
        return;
    }
    double g = 0, i = 0;
    for (int j = 0; j < 4; j++) {
        double u = open_v[j];
        if (s->v >= (q->policy == STAGES ? u : high_frac[j] * (u - .05 * (u - s->v))))
            continue;
        double y = p[j] * 1e-6 / sq(u);
        g += y;
        i += u * y;
    }
    if (!g)
        return;
    double v = s->v + (i / g - s->v) * (-expm1(-dt * g / (s->cap * (1 + g * q->ohm))));
    if (q->policy == STAGES && v >= 3.20 && s->cap < 47) {
        // Split at the actual expansion event. Overshooting 3.2 V by an
        // idle step changes the next 50 ms software polling decision.
        double tau = s->cap * (1 + g * q->ohm) / g;
        double used = tau * log1p((3.20 - s->v) / (i / g - 3.20));
        assert(used >= 0 && used <= dt + 1e-7);
        rail_energy(s, 3.20, i/g, g*q->ohm);
        s->cap *= 4;
        s->changes++;
        s->v = 1.60;
        if (used < dt)
            charge(s, q, p, dt - used);
        return;
    }
    rail_energy(s, v, i/g, g*q->ohm);
    s->voltage_max = fmax(s->voltage_max, v);
    s->v = v;
}

#ifndef STAGE_SUBSTEPS
#define STAGE_SUBSTEPS 1
#endif
_Static_assert(STAGE_SUBSTEPS > 0, "invalid stage subdivision");

// The time integrator splits every load at the original 10 ms boundaries.
// The startup path exclusively charges the 1 uF control capacitor.
static int advance(Run *s, const Config *q, double span, double watts, double *ledger) {
    double until = s->time + span;
    while (s->time < END_US && until - s->time > 1e-8) {
        int k = (int)(s->time / 10000);
        double stop = fmin(until, 10000. * (k + 1));
        double dt = fmin(stop - s->time, watts ? 2. : q->step);
        // Resolve repeated 1.6/3.2 V crossings on the smallest CapDYN
        // stage without changing the software timer or the load waveform.
        if (q->policy == STAGES && !watts)
            dt = fmin(dt, q->step / STAGE_SUBSTEPS);
        const double *p = source[q->window][k];
        double power = 0, g = 0, i = 0;
        for (int j = 0; j < 4; j++) {
#ifdef PULSE_PORT
            // Same pin order as the controller input adapter, also during POR.
            int port = q->policy==LIVE ? (j+3)%4 : j;
#else
            int port = j;
#endif
            double y = p[port] * 1e-6 / sq(open_v[port]);
#ifdef INTEGRATED
            // Passive bootstrap selects the first present source. Other
            // sources still count towards the incident energy ledger.
            if (q->policy == LIVE && !s->started && g > 0)
                y = 0;
#endif
            g += y;
            i += y * (open_v[port] - .18);
            power += p[j] * 1e-6;
        }
        double used = 0;
        if (!q->cpu) {
            if (s->started) {
                double leak = q->standby * 1e-6 * dt;
                s->ctrl -= leak;
                s->aon += leak;
                assert(s->ctrl > .72);
            }
            double before = s->ctrl;
            used = backup(&s->ctrl, g, i, dt);
            s->cold_in += power * used;
            s->backup_gain += s->ctrl - before;
            // Terminal-side diode loss Vd*dQ on the 1 uF backup capacitor.
            s->backup_loss += .18 * (sqrt(2*s->ctrl) - sqrt(2*before));
        }
        s->incident += power * dt;
        s->time = dt == stop - s->time ? stop : s->time + dt;
        if (!s->started)
            continue;
        s->blank = fmax(0, s->blank - used);
        // During staged idle charging, apply the software retention load
        // halfway through the step. A full debit immediately after expansion
        // can otherwise trigger an artificial contraction at 1.60 V.
        int midpoint = q->policy == STAGES && !watts;
        charge(s, q, p, midpoint ? dt * .5 : dt - used);
        if (q->cpu && !watts && q->standby && s->v >= 1.56) {
            double idle = q->standby * 1e-6;
            if (take(s, q, idle, dt) > 0) {
                s->retained += idle * dt;
                s->service += idle * dt;
            }
        }
        double aux = (watts ? 1.46 : .101) * 1e-6;
        if (take(s, q, aux, dt) > 0)
            s->platform += aux * dt;
        if (midpoint)
            charge(s, q, p, dt * .5);
        if (watts) {
            double bus = take(s, q, watts, dt);
            assert(bus >= 1.55);
            s->min_bus = fmin(s->min_bus, bus);
            *ledger += watts * dt;
        }
    }
    return until <= END_US;
}

static void debit(Run *s, double uj) {
    s->ctrl -= uj;
    s->aon += uj;
    assert(s->ctrl > .72);
}

static void match(Run *s, const Config *q, const Row *r) {
    int k = (int)(s->time / 10000);
    if (!q->split || k >= BINS || (s->routed && s->last_bin == k))
        return;
    const int *w = r->weight;
    unsigned next = banks_pick(&s->banks, source[q->window][k], w, q->capture ? vectors : NULL);
    if (next != s->banks.route) {
        int count = __builtin_popcount(s->banks.route ^ next);
        double uj = q->remap + count * q->toggle;
        debit(s, uj);
        s->flips += count;
        s->remaps++;
        s->blank = 2.25;
        s->banks.route = next;
        advance(s, q, 2.25, 0, NULL);
    }
    s->last_bin = k;
    s->routed = 1;
}

static void trace(Run *s, const Config *q, int pos, unsigned frame, int action) {
    if (q->capture && !q->split) {
        assert(events);
        fprintf(events, "%d %d %06x %d %d\n", !s->first_event, pos, frame, action == 1, action);
        s->first_event = 1;
    }
}

static int spend(Run *s, const Config *q, double uj, double us, double *ledger) {
    return us <= 0 || advance(s, q, us, uj / us, ledger);
}

static int execute(Run *s, const Config *q, const Row *r, int warm) {
    Image job = rom[r->id];
    double extra = !s->grants ? q->setup : 0;
    double delay = !s->grants ? q->setup_us : 0;
    s->min_reserve =
        fmin(s->min_reserve, reserve(s, q) - job.energy - .08 - extra - q->service - q->gate);
    assert(s->min_reserve > 0);
    if (!s->grants)
        s->first = s->time;
    s->grants++;
    if (!spend(s, q, extra + q->service + q->gate, delay + q->service_us + q->wake, &s->service))
        return 0;
    if (!warm && !spend(s, q, .25, 50, &s->cpu))
        return 0;
    for (int j = 0; j < job.n; j++) {
        Pulse p = job.load[j];
        if (!advance(s, q, p.duration, p.watts, &s->cpu))
            return 0;
    }
    if (!spend(s, q, .04, 6, &s->nvm))
        return 0;
    s->updates++;
    s->reused += warm;
    s->retired[r->id]++;
    s->done++;
    return 1;
}

// An immutable 14-word program spans two host pages. The initial page
// is resident. A page switch pays the full read even for six active rows.
static int refill(Run *s, const Config *q, int start) {
    while (reserve(s, q) < .21) {
        match(s, q, &q->row[start]);
        if (!advance(s, q, q->step, 0, NULL))
            return 0;
    }
    if (!spend(s, q, .19, 25.2, &s->nvm))
        return 0;
    s->reads++;
    s->credit = fmax(0, s->credit - .19);
    return 1;
}

static void schedule(Run *s, const Config *q) {
    if (!q->cpu) {
        while (s->ctrl < por && s->time < END_US)
            advance(s, q, q->step, 0, NULL);
        if (s->time >= END_US)
            return;
        advance(s, q, 25.2, 0, NULL);
        debit(s, .19);
    }
    s->started = 1;
    int start = 0, pos = 0, parked = 0, warm = 0;
    double arrival = 0;
    while (s->time < END_US) {
        // Slots 6 and 7 of the second page are masked until the slot wraps.
        int valid = start + pos < JOBS;
        const Row *r = valid ? &q->row[start + pos] : NULL;
        if (!valid) {
            if (!advance(s, q, 32.125, 0, NULL))
                break;
            if (!q->cpu)
                debit(s, q->scan);
            s->inactive++;
            trace(s, q, pos, 0, 2);
        } else {
            match(s, q, r);
            if (!parked) {
                // A certified pair allows an 8 us tap change and two 125 ns
                // pulses. Include retention and four active reset clocks.
                const double hold_us = 8.25;
                if (warm ? !spend(s, q, .0039 + 38.010e-6 * hold_us, hold_us, &s->service)
                         : !advance(s, q, 32.25, 0, NULL))
                    break;
                if (!q->cpu)
                    debit(s, q->scan);
            }
            if (q->poll) {
                double tick = (floor(s->time / q->poll) + 1) * q->poll;
                if (!advance(s, q, tick - s->time, 0, NULL) || s->time >= END_US)
                    break;
            }
            if (s->time >= END_US)
                break;
            int ready = q->split ? banks_ready(&s->banks, r->code, r->weight) : s->v >= r->trip;
            if (q->top) {
                // Power-good refreshes a conservative batch budget. No ADC
                // lookahead between releases and no credit for unseen intake.
                if (s->v >= q->top)
                    s->credit = q->cap * (sq(q->top) - sq(1.56 + rail_peak * q->ohm / 1.55)) / 2;
                double cost = 1.1 * (rom[r->id].energy + .15) + .08;
                ready = s->credit >= cost;
                if (ready)
                    s->credit -= cost;
            }
            if (!q->cpu)
                ready = ready && s->ctrl >= sq(1.45) / 2;
            if (ready) {
                double issue = s->time;
                if (!execute(s, q, r, warm))
                    break;
                warm = (r->frame & 1) && pos < 7 && start + pos + 1 < JOBS;
                s->delay += issue - arrival;
                s->latest = fmax(s->latest, issue - arrival);
                trace(s, q, pos, r->frame, 1);
                if (start + pos == JOBS - 1) {
                    s->rounds++;
                    if (s->rounds == 1)
                        s->first_round = s->time;
                }
            } else {
                warm = 0;
                if (q->poll && reserve(s, q) > .035) {
                    if (!spend(s, q, q->reject, q->reject_us, &s->service))
                        break;
                    s->rejects++;
                }
                if (!parked) {
                    s->waits++;
                    trace(s, q, pos, r->frame, 3);
                }
                parked = 1;
                if (!q->poll && !advance(s, q, q->step, 0, NULL))
                    break;
                continue;
            }
        }
        parked = 0;
        s->routed = 0;
        pos = (pos + 1) % 8;
        if (!pos && s->time < END_US) {
            start = start ? 0 : 8;
            arrival = s->time;
            if (!refill(s, q, start))
                break;
        }
    }
}

#include "kernel.h"
#include "lifecycle.h"

#ifdef INTEGRATED
#include "integrated.h"
#endif

static void replay(const Config *q) {
    Run s = {.cap = q->cap, .min_bus = 9, .min_reserve = 1e5, .first = -1, .first_round = -1};
#ifdef INTEGRATED
    if (q->policy == LIVE)
        integrated(&s, q);
    else
#endif
    if (q->policy)
        kernel(&s, q);
    else
        schedule(&s, q);
    assert(fabs(s.time - END_US) < 1e-5);
    assert(s.grants - s.aborted == s.done || s.grants - s.aborted == s.done + 1);
    double terminal = s.charged + s.path_loss + s.backup_gain + s.backup_loss;
    assert(s.path_loss >= 0 && s.backup_loss >= 0);
    assert(terminal <= s.incident / 4 + 1e-6);
    assert(s.backup_gain <= s.cold_in / 4 + 1e-6);
    assert(s.charged <= (s.incident - s.cold_in) / 4 + 1e-6);
    assert(fabs(s.ctrl + s.aon - s.backup_gain) < 1e-6);
    assert(fabs(s.charged - balance(&s, q) - s.service - s.cpu - s.nvm - s.platform) < 1e-5);
#ifdef INTEGRATED
    if (q->policy == LIVE) {
#ifdef SWEEP_BANKS
        assert(s.admitted >= s.grants && s.admitted <= s.grants+1);
        assert(s.sessions == s.grants);
        printf("%d,%.9f,",s.admitted,s.startup);
        for (int i=0; i<BANK_COUNT; ++i)
            printf("%.9f,%.9f,", s.banks.v[i], s.banks.charged[i]);
#endif
        printf("%.9f,%d,%d,%.9f,", s.nvm, s.rounds, s.reads, s.min_reserve);
    }
#endif
    if (q->policy) {
        if (q->poll)
            assert(s.checks == s.polls_ok + s.polls_denied);
        printf("%d,%d,%d,%d,%.9f,%.9f,%.9f,%.9f,%.9f,", s.polls_ok, s.polls_denied,
               s.polls_skipped, s.rail_starts, s.accept_cost, s.deny_cost, s.activate_cost,
               s.abort_cost, s.startup);
        printf("%d,%d,%d,%d,%d,%d,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,", s.done,
               s.grants, s.sessions, s.checks, s.changes, s.aborted, terminal, s.charged, s.cpu,
               s.aon, s.service, s.retained, s.platform, balance(&s, q), s.first, s.min_bus,
               s.cold_in);
        printf("%.9f,%.9f,%.9f,%.9f\n", s.incident, s.path_loss, s.backup_gain, s.backup_loss);
        return;
    }
    printf("%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d", s.rounds, s.done, s.grants, s.inactive, s.waits,
           s.rejects, s.remaps, s.flips, s.updates, s.reads, s.reused);
    double values[] = {terminal,    s.charged, s.cpu,          s.service,
                       s.platform,    s.nvm,     balance(&s, q), s.cold_in,
                       s.backup_gain, s.aon,     s.ctrl,         s.first,
                       s.first_round, s.min_bus, s.min_reserve,  s.delay / fmax(s.done, 1),
                       s.latest, s.incident, s.path_loss, s.backup_loss};
    for (unsigned n = 0; n < sizeof values / sizeof *values; n++)
        printf(",%.9f", values[n]);
    for (int i = 1; i <= JOBS; i++)
        printf(",%d", s.retired[i]);
    putchar('\n');
}

static void read_window(int w) {
    char file[256], line[256];
    assert(scanf("%255s", file) == 1);
    FILE *f = fopen(file, "r");
    assert(f && fgets(line, sizeof line, f));
    for (int i = 0; i < BINS; i++) {
        double t, *p = source[w][i];
        assert(fscanf(f, "%lf,%lf,%lf,%lf,%lf", &t, p, p + 1, p + 2, p + 3) == 5 &&
               t == i * 10000);
    }
    fclose(f);
}

static void read_image(int j) {
    char file[256];
    double energy, cycles;
    assert(scanf("%255s%lf%lf", file, &energy, &cycles) == 3);
    read_wave(file, energy, cycles);
    for (int i=0; i<pulses; ++i) rail_peak=fmax(rail_peak,wave[i].watts);
    Pulse *load = malloc(sizeof *load * pulses);
    assert(load);
    memcpy(load, wave, sizeof *load * pulses);
    rom[j] = (Image){load, pulses, energy};
}

static void kernel_header(void) {
#ifdef INTEGRATED
    printf("fram_uJ,rounds,page_reads,min_reserve_uJ,");
#endif
    puts("poll_pass,poll_fail,poll_skipped,rail_starts,poll_pass_uJ,poll_fail_uJ,activation_uJ,"
         "aborted_app_uJ,rail_start_uJ,completed,grants,sessions,checks,changes,aborted,terminal_uJ,charged_uJ,application_"
         "uJ,controller_uJ,"
         "service_uJ,retained_uJ,platform_uJ,remaining_uJ,first_us,min_bus_V,backup_input_uJ,"
         "trace_uJ,path_loss_uJ,backup_gain_uJ,backup_loss_uJ");
}

#ifdef SWEEP_BANKS
// A single independent experiment. Only the integrated controller uses the
// parameterized switch matrix. Keep the legacy baseline protocol separate.
static void bank_sweep(int characterized) {
    // Four-bank routed reference at 8 MHz. Use the mixed-activity average
    // for all clocks, including ramp ticks. Hold costs fixed in bank sweeps.
    // Standby includes digital leakage, fillers, sensor, ladder and support.
    Config q = {.split=1, .policy=LIVE, .quota=1, .step=25, .source_ohm=22,
                .standby=.4847271805706768, .scan=18.887625e-6,
                .remap=751.318286874e-6, .toggle=8e-6, .gate=110.366169598e-6, .wake=1.625};
    if (characterized) {
        double gate_pj, toggle_pj;
        assert(scanf("%lf%lf%lf", &gate_pj, &q.source_ohm, &toggle_pj)==3);
        assert(gate_pj > 0 && q.source_ohm > 0 && toggle_pj > 0);
        q.gate = gate_pj * 1e-6;
        q.toggle = toggle_pj * 1e-6;
    }
    int jobs, count;
    assert(scanf("%d%d%d%lf%lf%d", &count, &jobs, &q.row->id, &q.band, &q.step, &q.staged)==6);
    assert(count==BANK_COUNT && (jobs==1 || jobs==JOBS));
    assert(q.row->id>=0 && q.row->id<=jobs && (jobs==JOBS || q.row->id==1));
    assert(q.band>=0 && q.band<=.1 && q.step>=.125 && q.step<=50);
    assert(q.staged>=0 && q.staged<=2);
    if (q.staged) q.standby += q.staged==2 ? .060 : .070; // conservative off-state header leakage
    for (int i=0; i<BANK_COUNT; ++i) {
        assert(scanf("%lf%lf", &banks_cap[i], &banks_r[i])==2);
        assert(isfinite(banks_cap[i]) && banks_cap[i]>0 && isfinite(banks_r[i]) && banks_r[i]>0);
        q.cap += banks_cap[i];
    }
    read_window(0);
    for (int j=1; j<=jobs; ++j)
        read_image(j);
    printf("admissions,startup_uJ,");
    for (int i=0; i<BANK_COUNT; ++i)
        printf("bank%d_V,bank%d_charged_uJ,", i, i);
    kernel_header();
    replay(&q);
    for (int j=1; j<=jobs; ++j)
        free(rom[j].load);
}
#endif

int main(int argc, char **argv) {
#ifdef SWEEP_BANKS
    assert(argc==2);
    int characterized = !strcmp(argv[1], "--banks-characterized");
    assert(characterized || !strcmp(argv[1], "--banks"));
    bank_sweep(characterized);
    return 0;
#endif
    if (argc==2 && (!strcmp(argv[1],"--mcu") || !strcmp(argv[1],"--boundary"))) {
        read_window(0);
        for (int j=1;j<=JOBS;j++) read_image(j);
        lifecycle(!strcmp(argv[1],"--boundary"));
        return 0;
    }
    int staged = argc == 2 && !strcmp(argv[1], "--kernels-shaped") ? 2 :
                 argc == 2 && !strcmp(argv[1], "--kernels-staged");
    int kernels = staged || (argc == 2 && !strcmp(argv[1], "--kernels"));
    assert(argc == 1 || argc == 3 || kernels);
    if (argc == 3) {
        events = fopen(argv[1], "w");
        vectors = fopen(argv[2], "w");
        assert(events && vectors);
    }
    if (!kernels) banks_init();
    for (int w = 0; w < 3; w++)
        read_window(w);
    for (int j = 1; j <= JOBS; j++)
        read_image(j);
    if (kernels) {
        kernel_header();
    } else {
        printf("rounds,completed,grants,inactive,holds,rejects,remaps,flips,writes,page_reads,reused,"
               "terminal_uJ,charged_uJ,application_uJ,service_uJ,platform_uJ,fram_uJ,remaining_uJ,"
               "backup_input_uJ,backup_gain_uJ,controller_uJ,backup_left_uJ,first_us,round_us,"
               "min_bus_V,min_reserve_uJ,mean_wait_us,max_wait_us,trace_uJ,path_loss_uJ,backup_loss_uJ");
        for (int j = 1; j <= JOBS; j++)
            printf(",job%d", j);
        putchar('\n');
    }
    Config q = {.staged=staged};
    while (scanf("%d", &q.window) == 1) {
        assert(scanf("%d%d%d", &q.split, &q.cpu, &q.capture) == 3);
        assert(q.window >= 0 && q.window < 3 && (!q.capture || events) && !(q.split && q.cpu));
        assert(scanf("%lf%lf%lf%lf%lf%lf%lf%lf%lf%lf", &q.cap, &q.ohm, &q.step, &q.poll, &q.standby,
                     &q.scan, &q.remap, &q.toggle, &q.source_ohm, &q.top) == 10);
        assert(scanf("%lf%lf%lf%lf%lf%lf%lf%lf", &q.gate, &q.wake, &q.setup, &q.setup_us,
                     &q.service, &q.service_us, &q.reject, &q.reject_us) == 8);
        if (kernels) {
            q.poll_mode = 0;
            if (q.poll) {
                assert(scanf("%lf%lf%d", &q.accept, &q.accept_us, &q.poll_mode) == 3);
                assert(q.accept >= q.reject && q.accept_us > 0 && q.poll_mode >= 0 && q.poll_mode <= 3);
            }
            assert(scanf("%d%d%lf%d%d", &q.policy, &q.row->id, &q.row->trip, &q.quota, &q.reuse) ==
                   5);
            assert(q.quota >= 1 && q.quota <= 15);
            if (staged) {
                assert(q.policy>=THREADS && q.policy<=STAGES && q.quota==1);
                q.standby+=staged==2 ? .060 : .070;
            }
#ifdef INTEGRATED
            if (q.policy == LIVE) {
                assert(q.split && !q.cpu && q.row->id >= 0 && q.row->id <= JOBS);
                replay(&q);
                continue;
            }
#endif
            assert(q.policy >= RESIDENT && q.policy <= COLD_BANKED && q.row->id >= 1 &&
                   q.row->id <= JOBS);
            replay(&q);
            continue;
        }
        for (int j = 0; j < JOBS; j++) {
            Row *r = q.row + j;
            assert(scanf("%x%lf%d%d%d%d", &r->frame, &r->trip, r->weight, r->weight + 1,
                         r->weight + 2, r->weight + 3) == 6);
            r->id = r->frame >> 20;
            r->code = (r->frame >> 4) & 63;
            assert(r->id >= 1 && r->id <= JOBS && (r->frame & 0x400c) == 8);
            assert(!(r->frame & 0x8000));
        }
        replay(&q);
    }
    for (int j = 1; j <= JOBS; j++)
        free(rom[j].load);
    return 0;
}
