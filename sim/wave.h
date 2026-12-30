#ifndef HADES_WAVE_H
#define HADES_WAVE_H
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

// Consecutive cycles at equal power are stored as one pulse.
typedef struct {
    double duration, watts;
} Pulse;
static Pulse wave[200000];
static int pulses;

static void read_wave(const char *name, double energy, double cycles_expected) {
    FILE *file = fopen(name, "r");
    char header[64];
    int cycles, uw;
    double cost = .25, total = 0;
    assert(file && fgets(header, sizeof header, file));
    pulses = 0;
    while (fscanf(file, "%d,%d", &cycles, &uw) == 2) {
        assert(cycles > 0 && uw > 0 && pulses < 200000);
        wave[pulses++] = (Pulse){cycles / 8., uw * 1e-6};
        total += cycles;
        cost += cycles * (double)uw / 8e6;
    }
    assert(feof(file) && total == cycles_expected && fabs(cost - energy) < 1e-8);
    fclose(file);
}

#endif
