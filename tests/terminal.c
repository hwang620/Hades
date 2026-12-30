// Check against a terminal V*I integral independently of stored energy.
#define main replay_entry
#include "../sim/replay.c"
#undef main

int main(void) {
    const double p[] = {1000, 0, 0, 0};
    const double voc = open_v[0], g = .001 / sq(voc);
    Config q = {.cap=47, .ohm=2};
    Run s = {.cap=q.cap, .v=1.8};
    charge(&s, &q, p, 5000);
    double integral = 0;
    for (int t=0; t<5000; ++t) {
        double i = (voc-1.8)*g/(1+g*q.ohm) * exp(-(t+.5)*g/(q.cap*(1+g*q.ohm)));
        integral += (voc-i/g)*i;
    }
    assert(fabs(integral - s.charged - s.path_loss) < 1e-9 && s.path_loss > 0);
    Run open = {.cap=q.cap, .v=3.3};
    charge(&open, &q, p, 5000);
    assert(open.charged == 0 && open.path_loss == 0);
    q.policy = STAGES;
    q.cap = 47./16;
    Run stage = {.cap=q.cap, .v=3.199};
    double initial = balance(&stage, &q);
    charge(&stage, &q, p, 500);
    assert(stage.changes == 1 && stage.cap == 4*q.cap);
    assert(take(&stage, &q, .005, 30) >= 1.55);
    assert(stage.changes == 2 && stage.cap == q.cap);
    assert(fabs(balance(&stage, &q) - initial - stage.charged + .15) < 1e-10);
    puts("PASS terminal integral, disconnected source and energy-preserving stage transitions");
}
