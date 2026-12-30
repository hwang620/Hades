#ifndef HADES_BANKS_H
#define HADES_BANKS_H

// Independent banks. Units are V, A, ohm, uF, us and uJ.
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

// Four harvesters share a 32-bit switch word in the replay bridge.
#ifdef SWEEP_BANKS
enum { BANK_COUNT = SWEEP_BANKS };
_Static_assert(BANK_COUNT >= 1 && BANK_COUNT <= 8, "unsupported switch word width");
#else
enum { BANK_COUNT = 4 };
#endif

typedef struct {
    double v[8];
#ifdef SWEEP_BANKS
    double charged[BANK_COUNT];
#endif
    unsigned route; // Bit BANK_COUNT*source+bank in trace order.
    unsigned logged, valid, under, ranks, profile;
} Banks;

static double rail_peak = .0078; // original load bound, raised for characterized profiles
static double banks_cap[8] = {11.75, 11.75, 11.75, 11.75};
static double banks_r[8] = {2, 4.5, 9.5, 18.5};
static const double banks_voc[] = {3.70, 3.50, 3.25, 3.40};
static double banks_drop[331], banks_ref[64];

static void banks_init(void) {
    FILE *f = fopen("inputs/banks/transfer.dat", "r");
    if (!f) {
        perror("transfer.dat");
        exit(EXIT_FAILURE);
    }
    for (int i = 0; i < 395; i++) {
        double *value = i < 331 ? &banks_drop[i] : &banks_ref[i - 331];
        if (fscanf(f, "%lf", value) != 1 || !isfinite(*value)) {
            fputs("Invalid bank transfer table\n", stderr);
            exit(EXIT_FAILURE);
        }
    }
    fclose(f);
}

static double banks_left(const Banks *b) {
    double sum = 0;
    for (int i = 0; i < BANK_COUNT; i++)
        sum += banks_cap[i] * b->v[i] * b->v[i];
    return .5 * sum;
}

static double banks_energy(const Banks *b) {
    double sum = 0;
#ifdef SWEEP_BANKS
    double shared = 0, loss = 0;
#endif
    for (int i = 0; i < BANK_COUNT; i++) {
        double cutoff = 1.56 + banks_r[i] * rail_peak / 1.55;
        double v2 = b->v[i] * b->v[i];
        sum += banks_cap[i] * fmax(0, v2 - cutoff * cutoff);
#ifdef SWEEP_BANKS
        shared += banks_cap[i] * fmax(0, v2 - 1.56 * 1.56);
        loss = fmax(loss, rail_peak * banks_cap[i] * banks_r[i]);
#endif
    }
#ifdef SWEEP_BANKS
    // Independent cross-check at admission. The hardware sees only ready.
    return fmax(.5 * sum, .5 * shared - loss);
#else
    return .5 * sum;
#endif
}

// Use the same interpolated branch drops and comparator guard as the calibration run.
static int banks_ready(const Banks *b, int code, const int *weights) {
    assert(code >= 0 && code < 64);
    double sum = 1.30;
    for (int i = 0; i < 4; i++) {
        double x = fmin(330, fmax(0, b->v[i] * 100));
        int k = x < 330 ? (int)x : 329;
        double d = banks_drop[k] + (x - k) * (banks_drop[k + 1] - banks_drop[k]);
        sum -= weights[i] * .25 * d;
    }
    return sum <= banks_ref[code] - .00304;
}

// Solve sum(V_i * I_i) = P on the storage side. Reverse-blocking removes
// every branch below the new bus voltage, so at most BANK_COUNT passes suffice.
static double banks_bus(const double *v, double watts) {
    double bus = 0;
    for (int pass = 0; pass < BANK_COUNT; pass++) {
        double top = -watts, den = 0;
        for (int i = 0; i < BANK_COUNT; i++)
            if (v[i] - .010 > bus) {
                double g = v[i] / banks_r[i];
                top += g * (v[i] - .010);
                den += g;
            }
        if (!den)
            break;
        double next = top / den;
        if (next <= bus + 1e-13)
            break;
        bus = next;
    }
    return bus;
}

// Match the pooled rail's 1.50 V auxiliary floor. The caller also checks
// payload draws against 1.55 V. Failed debits leave all voltages intact.
static double banks_draw(Banks *b, double watts, double us) {
    assert(watts >= 0 && us >= 0);
    double bus = banks_bus(b->v, watts), end[BANK_COUNT];
    if (bus < 1.50)
        return 0;
    if (!watts || !us)
        return bus;
    for (int i = 0; i < BANK_COUNT; i++) {
        double v = b->v[i], current = fmax(0, (v - .010 - bus) / banks_r[i]);
        double left = v * v - 2 * v * current * us / banks_cap[i];
        if (left < 0)
            return 0;
        end[i] = sqrt(left);
    }
    bus = banks_bus(end, watts);
    if (bus < 1.50)
        return 0;
    for (int i = 0; i < BANK_COUNT; i++)
        b->v[i] = end[i];
    return bus;
}

// Exclusive source-bank pairs, each with its own Thevenin and series ESR.
// The caller applies break-before-make and passes only conducting time.
static double banks_charge(Banks *b, const double *powers, double us, double sw, double *loss) {
    double added = 0;
    for (int j = 0; j < 4; j++) {
        double voc = banks_voc[j], g = powers[j] * 1e-6 / (voc * voc);
        if (g <= 0)
            continue;
        for (int i = 0; i < BANK_COUNT; i++)
            if (b->route & (1u << (BANK_COUNT * j + i))) {
                double v = b->v[i];
                if (v >= voc || v >= 3.3)
                    continue;
                // Replace only the charge switch. The discharge path remains wide.
                double a = us * g / (banks_cap[i] * (1 + g * (banks_r[i] - .5 + sw)));
                double end = fmin(3.3, v + (voc - v) * (-expm1(-a)));
                double energy = .5 * banks_cap[i] * (end - v) * (end + v);
                // Integral of I^2 R dt for an exponential charge, up to cutoff.
                double r = banks_r[i] - .5 + sw;
                *loss += .5 * banks_cap[i] * (end-v) * (2*voc-v-end) * (g*r/(1+g*r));
                added += energy;
#ifdef SWEEP_BANKS
                b->charged[i] += energy;
#endif
                b->v[i] = end;
            }
    }
    return added;
}

// Fill unused pairs. Work in pin order 3012 so ties match the intake RTL
// and the recorded vectors can be replayed directly by tests/intake_tb.sv.
static unsigned banks_pick(Banks *b, const double *powers, const int *weights, FILE *log) {
    static const double lo[] = {.40, .40, .38, .39}, hi[] = {.86, .84, .76, .80};
    unsigned valid = 0, under = 0, ranks = 0, old = 0, profile = 0;
    for (int s = 0; s < 4; s++) {
        int j = (s + 3) % 4;
        old |= ((b->route >> (4 * j)) & 15u) << (4 * s);
        assert(weights[s] >= 0 && weights[s] < 8);
        profile |= (unsigned)weights[s] << (3 * s);
        if (powers[j] <= 0)
            continue;
        unsigned rank = 0;
        for (int k = 0; k < 4; k++)
            rank += powers[j] > powers[k];
        ranks |= (0x55u * rank) << (8 * s);
        for (int i = 0; i < 4; i++) {
            double u = banks_voc[j] - .05 * (banks_voc[j] - b->v[i]);
            unsigned bit = 1u << (4 * s + i);
            if (b->v[i] < lo[j] * u)
                under |= bit;
            else if (b->v[i] <= hi[j] * u && b->v[i] < 3.3)
                valid |= bit;
        }
    }
    unsigned avail = valid | under, target = 0;
    while (avail) {
        int best = -1, choice = -1;
        for (int p = 0; p < 16; p++)
            if (avail & (1u << p)) {
                int score = 8 * weights[p % 4];
                if (valid & (1u << p))
                    score += 64 + 2 * ((ranks >> (2 * p)) & 3u) + ((old >> p) & 1u);
                if (score > best) {
                    best = score;
                    choice = p;
                }
            }
        target |= 1u << choice;
        avail &= ~((15u << (4 * (choice / 4))) | (0x1111u << (choice % 4)));
    }
    if (log && (!b->logged || old != target || valid != b->valid || under != b->under ||
                ranks != b->ranks || profile != b->profile)) {
        fprintf(log, "%d 1 %03x %04x %04x %08x %04x %04x\n", !b->logged, profile, valid, under,
                ranks, old, target);
        b->logged = 1;
        b->valid = valid;
        b->under = under;
        b->ranks = ranks;
        b->profile = profile;
    }
    return (target >> 4) | ((target & 15u) << 12);
}
#endif
