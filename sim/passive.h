#ifndef HADES_PASSIVE_H
#define HADES_PASSIVE_H

#include <assert.h>
#include <math.h>

static const double por = 1.55 * 1.55 / 2;
static double sq(double x) { return x * x; }

// Give the backup capacitor exclusive access to the sources for at most
// dt. For C = 1 uF the RC time constant in us is 1/G. Return occupied us.
static double backup(double *e, double g, double i, double dt) {
    if (*e >= por || g == 0)
        return 0;
    double v = sqrt(2 * (*e)), asym = i / g;
    assert(asym > 1.55);
    double needed = log1p((1.55 - v) / (asym - 1.55)) / g;
    if (needed <= dt) {
        *e = por;
        return needed;
    }
    *e = sq(v + (asym - v) * (-expm1(-dt * g))) / 2;
    return dt;
}

#endif
