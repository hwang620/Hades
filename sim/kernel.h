// Single recurring task, immutable descriptor, no page or cursor traffic.
// All policies use the mixed replay's time, source model and execution trace.
#ifndef HADES_KERNEL_H
#define HADES_KERNEL_H

static int wait_voltage(Run *s, const Config *q, double high) {
    while (s->v < high)
        if (!advance(s, q, q->step, 0, NULL) || s->time >= END_US)
            return 0;
    return 1;
}

// A low comparator protects an 8.192 ms checkpoint. Interrupt only at a
// waveform boundary and resume the exact next pulse, including near EOF.
static int protect(Run *s, const Config *q, double next_cost) {
    const double save = 112.5e-6 * 3 * 8192;
    double low = 1.55 + .05 + 113e-6 * 8192 / q->cap;
    double reserve_uj = q->cap * (sq(low) - sq(1.56 + .0078 * q->ohm / 1.55)) / 2;
    assert(reserve_uj > save);
    if (reserve(s, q) >= reserve_uj + next_cost)
        return 1;
    s->checks++;
    if (!spend(s, q, save, 8192, &s->service) || !wait_voltage(s, q, q->top))
        return 0;
    s->checks++;
    return spend(s, q, q->service, q->service_us, &s->service);
}

static void kernel(Run *s, const Config *q) {
    const Row *r = q->row;
    const Image job = rom[r->id];
    const double prefix = prefix_uj(q->staged);
    const double cost = q->staged ? job.energy-.25+prefix : job.energy;
    const double need = 1.1 * (cost + .15) + .08;
    const int stage_wake = q->policy == STAGES && q->poll == 0;
    const int timed = q->policy == THREADS || (q->policy == STAGES && !stage_wake);
    const int boot_in_check = q->poll_mode >= 2;
    const int rollback = q->policy == THREADS && (q->setup > 0 || boot_in_check);
    int active = 0;
    if (!q->cpu) {
        while (s->ctrl < por)
            if (!advance(s, q, q->step, 0, NULL))
                return;
        if (!advance(s, q, 25.2, 0, NULL))
            return;
        debit(s, .19);
    }
    s->started = 1;
    if (!q->cpu) {
        if (!advance(s, q, 32.25, 0, NULL))
            return;
        debit(s, q->scan);
    }
    while (s->time < END_US) {
        double entry = 0, overhead = 0;
        int continued = active && q->poll_mode != 0;
        if (stage_wake) {
            // Voltage monitor at the programmed stage. The transition to
            // 4*C at V/2 preserves the full-stage energy. Re-arm per task.
            while (balance(s, q) < q->top) {
                if (!advance(s, q, q->step, 0, NULL) || s->time >= END_US)
                    return;
            }
            s->checks++;
        } else if (timed && !active) {
            // Timer ticks during execution are skipped. Retained software
            // can dispatch a whole safe batch after a successful poll.
            double tick = (floor(s->time / q->poll) + 1) * q->poll;
            if (!advance(s, q, tick - s->time, 0, NULL) || s->time >= END_US)
                break;
            int pass = q->policy == STAGES ? balance(s, q) >= q->top : s->v >= q->top;
            double check = pass ? q->accept : q->reject;
            if (reserve(s, q) < check + .01) {
                ++s->polls_skipped;
                continue;
            }
            ++s->checks;
            if (pass) ++s->polls_ok;
            else ++s->polls_denied;
            double before = s->service;
            int finished = spend(s, q, check, pass ? q->accept_us : q->reject_us, &s->service);
            if (pass) s->accept_cost += s->service - before;
            else s->deny_cost += s->service - before;
            if (!finished)
                break;
            if (!pass)
                continue;
            if (rollback) {
                // Thread activation plus the reboot path on later wakes.
                int cycles = 75 + (s->grants && !boot_in_check ? 70 : 0);
                before = s->service;
                finished = spend(s, q, cycles * 5500 / 8e6, cycles / 8., &s->service);
                s->activate_cost += s->service - before;
                if (!finished)
                    break;
            }
            active = 1;
        } else if (q->policy == SENTINEL) {
            if (!s->grants) {
                if (!wait_voltage(s, q, q->top))
                    break;
                s->checks++;
                if (!spend(s, q, q->service, q->service_us, &s->service))
                    break;
            }
            if (!protect(s, q, prefix + q->gate))
                break;
        } else if (q->policy == BUFFER) {
            // The fastest buffer alone covers all 12 payloads. Its upper
            // supervisor threshold never fires under a continuous backlog.
            if (!active) {
                if (!wait_voltage(s, q, q->top))
                    break;
                active = 1;
                s->checks++;
                if (!spend(s, q, q->service, q->service_us, &s->service))
                    break;
            }
            assert(s->voltage_max < 3.1);
        } else if (!timed) {
            if (!wait_voltage(s, q, r->trip))
                break;
            if (!q->cpu) {
                assert(s->ctrl >= sq(1.45) / 2);
                debit(s, q->scan);
            } else {
                s->checks++;
            }
        }
        // An InK thread runs to the supply floor. Its first incomplete
        // invocation loses the work since the previous commit. Keep the
        // optimistic, exact-budget variant as a separate sensitivity.
        // The full-boot path already paid for power-up. In a retained
        // session, subsequent jobs run the ROM again with the rail still up.
        int start_rail = !continued && !boot_in_check;
        double gate = start_rail ? q->gate : 0;
        double minimum = rollback ? (start_rail ? prefix + gate : 0) : need;
        if ((timed || q->policy == BUFFER) && reserve(s, q) < minimum + q->service) {
            active = 0;
            continue;
        }
        if (q->policy != SENTINEL && q->policy != BUFFER) {
            entry = q->service;
            overhead = q->service_us;
        }
        if (!s->grants) {
            entry += q->setup;
            overhead += q->setup_us;
            s->first = s->time;
        }
        if (q->policy != SENTINEL && !rollback)
            assert(reserve(s, q) >= q->quota * cost + entry + q->gate);
        s->sessions++;
        if (!spend(s, q, entry + gate, overhead + (start_rail ? q->wake : 0), &s->service))
            break;
        for (int j = 0; j < q->quota; ++j) {
            // The rail stays up across four reset clocks. The next job
            // executes its entire ROM path. Only rail startup is shared.
            if (j && !spend(s, q, .0039, .5, &s->service))
                return;
            s->grants++;
            double before_job = s->cpu;
            int start = start_rail && (!j || !q->reuse);
            s->rail_starts += start;
            int powered = 1;
            if (start && q->staged) {
                int stride = q->staged == 2 ? 1 : 8;
                for (int k=0; k<48 && powered; k+=stride)
                    powered = advance(s,q,stride*.125,ramp_watts(q->staged,k),&s->cpu);
                if (powered) powered = advance(s,q,.125,0,NULL);
            } else if (start)
                powered = spend(s, q, .25, 50, &s->cpu);
            s->startup += s->cpu - before_job;
            if (!powered) return;
            for (int i = 0; i < job.n; ++i) {
                Pulse p = job.load[i];
                if (q->policy == SENTINEL && !protect(s, q, p.duration * p.watts))
                    return;
                if (rollback && reserve(s, q) < p.duration * p.watts) {
                    active = 0;
                    s->aborted++;
                    s->abort_cost += s->cpu - before_job;
                    break;
                }
                if (!advance(s, q, p.duration, p.watts, &s->cpu))
                    return;
            }
            if (rollback && !active)
                break;
            s->done++;
        }
    }
}
#endif
