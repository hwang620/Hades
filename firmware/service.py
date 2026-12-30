"""Locate the measured instruction ranges in the IRQ and GPIO simulations."""
from collections import defaultdict, namedtuple

Edge = namedtuple("Edge", "uW pc decode inst state irq_acc sp ram_we_n mmio write data fetch")


def cost(name, trace, result):
    return name, len(trace), f"{sum(e.uW for e in trace) / 8_000_000:.9f}", result


def gpio(trace, labels):
    # The decode edge may still carry the previous instruction's writeback.
    def after(label):
        return [i + 1 for i, e in enumerate(trace) if e.decode and e.pc == labels[label]]

    sites = ("measure_mask", "program_mask", "return_mask", "after_mask")
    cuts = list(zip(*(after(label) for label in sites), strict=True))
    assert len(cuts) == 16
    for mask, (start, body, end, stop) in enumerate(cuts):
        call, store = trace[start:stop], trace[body:end]
        assert [trace[i-1].inst for i in (start, body, end)] == [0x12b0, 0x4292, 0x4130]
        assert [(e.mmio, e.data) for e in call if e.write] == [(0x19a, mask)]
        assert store[-1].write and store[-1].data == mask
        if mask == 0:
            waveform = [e.uW for e in call]
        assert [e.uW for e in call] == waveform
        if mask == 7:
            yield cost("mask_program", call, mask)
            yield cost("mask_store", store, mask)

    start, = after("wait_begin")
    stop, = after("wait_end")
    delay = trace[start:stop]
    loop = after("count")
    assert len(delay) == 8191 and len(loop) == 2729
    assert all(b-a == 3 for a, b in zip(loop, loop[1:]))
    assert sum(e.decode and e.inst == 0x4303 for e in delay) == 2
    assert not any(e.mmio or e.irq_acc or e.state == 0xd for e in delay)
    yield cost("latch_wait", delay, 0)


def measure(name, rom, labels, log):
    assert "PASS dispatch" in log
    traces = defaultdict(list)
    for line in log:
        if line.startswith("EDGE "):
            _, event, power, *raw = line.split()
            edge = Edge(int(power), *(int(s, 16) if "x" not in s else None for s in raw))
            if edge.decode:
                assert edge.pc >= 0x8000 and edge.inst == rom[(edge.pc-0x8000)//2]
            traces[int(event)].append(edge)
    boot = traces.pop(0)
    if name == "gpio":
        yield from gpio(boot, labels)
        return
    if name == "ready":
        cold = next(i+1 for i, e in enumerate(boot) if e.write and e.mmio == 0x192)
        yield cost("cold_poll_high", boot[:cold], boot[cold-1].data)
        pc = labels["measure_select"]
        start, stop = [i for i, e in enumerate(boot) if e.decode and e.pc in (pc, pc+4)]
        assert boot[start].inst == 0x12b0 and boot[start].ram_we_n == 0
        mask, = [e.data for e in boot[start:stop] if e.write and e.mmio == 0x19a]
        yield cost("capybara_select", boot[start:stop], mask)
    else:
        yield cost(name + "_setup", boot, 0)
    handler = labels["ready_irq" if name == "ready" else "dispatch_irq"]
    assert rom[-14] == handler
    for event, trace in traces.items():
        vector, = [e for e in trace if e.irq_acc == 4]
        assert vector.fetch == 0xffe4
        entry = next(i for i, e in enumerate(trace) if e.decode and e.pc == handler)
        assert sum(e.ram_we_n == 0 for e in trace[:entry]) == 2
        assert trace[entry].sp == 0x21fc
        assert sum(e.decode and e.inst == 0x1300 for e in trace) == 1
        posted = next((e.data for e in trace if e.write and e.mmio == 0x19c), 0)
        suffix = {1: "_irq", 2: "_spurious", 3: "_reject", 4: "_equal"}[event]
        yield cost(name + suffix, trace, posted)
