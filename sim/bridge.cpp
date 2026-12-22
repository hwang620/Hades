// Stable C boundary between the energy solver and the synthesized RTL source.
#include "Vsubstrate.h"
#include <cassert>

extern "C" unsigned sample(int reset, unsigned present, unsigned under, unsigned valid,
                           unsigned prefer, unsigned long long bank_less, int enable, int ready, int done, int serial,
                           int start, int bit, int clock, unsigned *route) {
    static Vsubstrate dut;
    dut.rst_n = !reset;
    dut.backup_ok = !reset;
    dut.brownout = 0;
    dut.present = present;
    dut.below = under;
    dut.inside_window = valid;
    dut.preferred = prefer;
#ifdef BANK_WINDOW
    dut.bank_less = bank_less;
#else
    (void)bank_less;
#endif
    dut.enable = enable;
    dut.ready = ready;
    dut.task_done = done;
    dut.serial_valid = serial;
    dut.serial_start = start;
    dut.serial_bit = bit;
    dut.clk = 0;
    dut.eval();
    if (clock) {
        dut.clk = 1;
        dut.eval();
    }
    assert(!dut.malformed);
    assert(!dut.grant || (dut.ldo_en && dut.clk_en && dut.reset_n));
    *route = dut.route;
    return (unsigned(dut.ldo_en) << 15) | (unsigned(dut.task_id) << 16) | (unsigned(dut.vref_code) << 20)
        | (unsigned(dut.armed) << 26) | (unsigned(dut.grant) << 27)
        | (unsigned(dut.changing) << 28) | (unsigned(dut.accepted) << 29)
        | (unsigned(dut.pending != 0) << 30);
}
