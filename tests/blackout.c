// Drive the physical rail solver with no new charge, including peak and tail loads.
#include "sim/banks.h"
#include "sim/wave.h"

static const int header[] = {
#include "sim/header.inc"
};

static double low;
static void consume(Banks *b, double us, double watts) {
    while (us > 1e-10) {
        double dt = fmin(us, 2.);
        assert(banks_draw(b, 1.46e-6, dt) >= 1.55);
        double bus = banks_draw(b, watts, dt);
        assert(bus >= 1.55);
        low = fmin(low, bus);
        us -= dt;
    }
}

int main(void) {
    for (int i=0; i<BANK_COUNT; ++i)
        assert(scanf("%lf%lf", &banks_cap[i], &banks_r[i]) == 2);
    char path[256];
    double energy, cycles;
    int trials;
    while (scanf("%255s%lf%lf%d", path, &energy, &cycles, &trials) == 4) {
        read_wave(path, energy, cycles);
        low = 9;
        assert(trials > 0);
        for (int k=0; k<trials; ++k) {
            Banks b = {0};
            for (int i=0; i<BANK_COUNT; ++i)
                assert(scanf("%lf", &b.v[i]) == 1);
            // Exercise the full headroom at peak after the actual MCU waveform.
            double budget = energy - .25;
            for (int i=0; i<48; ++i) {
                consume(&b, .125, header[i]*.0001);
                budget += header[i]/80000.;
            }
            for (int i=0; i<pulses; ++i)
                consume(&b, wave[i].duration, wave[i].watts);
            consume(&b, (.165 + .10*budget)/.0078, .0078);
        }
        printf("%d %.9f\n", trials, low);
    }
    assert(feof(stdin));
}
