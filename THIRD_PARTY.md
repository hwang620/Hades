# Third-party material and attribution

The [MIT license](LICENSE) covers the original code and documentation in
this repository. Third-party data, tools and design libraries retain their
own terms.

## GF180MCU standard cells

Copyright 2022 GlobalFoundries PDK Authors

[Upstream 7-track library](https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_sc_mcu7t5v0/tree/43beb45e4d323a76239de436db2df6732e9a689b)
 · [Authors](https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_sc_mcu7t5v0/blob/43beb45e4d323a76239de436db2df6732e9a689b/AUTHORS)
 · [Apache License 2.0](LICENSES/Apache-2.0.txt)

The [control plane](physical/connected.gds), [four-bank layout](physical/pulse/hades.gds) and [calibrated layout](calibrated/physical/hades.gds)
use standard cell masters from the
[OpenROAD GF180 platform](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/5c761de72dd0d76d5b541b726afebaf98c8020b4/flow/platforms/gf180/gds/7t).
The master geometry is preserved. Hades supplies the placement, routing,
analog blocks and top-level interconnect. The functional models in
[calibrated/physical/cells.v](calibrated/physical/cells.v) were generated
with Yosys from GF180 standard-cell models.

## Replay inputs

### Rev E mixed-signal replay

Use [OpenVAF](https://github.com/pascalkuthe/OpenVAF) and its
[OSDI interface](https://github.com/pascalkuthe/OpenVAF/blob/a9697ae7780518f021f9f64e819b3a57033bd39f/openvaf/osdi/header/osdi_0_3.h)
to compile and load the Verilog-A models. The recordings come from
independent deployments. Align them by elapsed time using 10 ms bins
and the Setup B offset of eight hours.

| Input | Source and conditioning |
| --- | --- |
| Solar | [Setup B](https://enhants.ee.columbia.edu/indoor-irradiance-meas) reports irradiance in µW/cm². A diode and shunt approximate the [AM-1816](https://panasonic.net/electricworks/amorton/assets/pdf/spec_PDF/indoor/AM-1816.pdf) curves at 50 and 200 lx. The [CFL reference](https://www.sciencedirect.com/science/article/abs/pii/S0306261915008600) implies 8/0.124 µW/cm² at 200 lx. Spectrum and low-light extrapolation affect this conversion. |
| RF | Treat [REACT RSSI](https://github.com/FoRTE-Research/REACT-Artifact/tree/4f7bb547fa68b5971617209559aa9fee0adb0a94/traces) as incident mW. Interpolate the [P2110B](https://www.powercastco.com/hubfs/Products/RF%20Power/P2110B-Datasheet-Rev-3.pdf) 915 MHz curve before averaging. Assume it describes conversion to VCAP at 1.2 V. Use a power-capped rectifier, 1.25/1.02 V hysteresis and the typical 85% boost efficiency. |
| Motion | Convert [M2 acceleration](https://enhants.ee.columbia.edu/kinetic-datasets) from g before filtering and travel limiting. Scale the [mechanical model](https://maria.gorlatova.com/wp-content/uploads/2019/09/MoversAndShakers.pdf) damping power by the conversion fraction. A [V21BL](https://media.digikey.com/pdf/Data%20Sheets/Mide%20Technology%20PDFs/Volture.pdf) series reference point at 40 Hz defines an equivalent load line. Apply the bridge drop before the bank load line. |

The thermal port uses both [computed](https://dataverse.lib.virginia.edu/api/access/datafile/36359)
and [load sweep](https://dataverse.lib.virginia.edu/api/access/datafile/36325)
data for TP001 env1. Limit charge current using the measured load points,
the supplied maximum-power estimate and the Thévenin bound. Use the
direct motion path and the RF reservoir with a fixed 2:1 voltage lift.
See [conditioner.h](calibrated/ams/conditioner.h) for path losses.

The [policy models](calibrated/ams/event_policies.cpp) implement the
[REACT](https://github.com/FoRTE-Research/REACT-Artifact)
and [CapDYN](https://github.com/muninn-research/capdyn/tree/9332dafdd1eeffa176e6cf8a7785cf9522a6b906/ltspice)
storage and control rules with a common firmware load. Digital status
signals drive management events. The model accounts for controller
service, power monitoring and switching separately. State power,
interrupt costs and routed switching coefficients are characterized
inputs in [profile.py](calibrated/profile.py), [policies.py](calibrated/policies.py)
and [evaluate.py](calibrated/evaluate.py). The SAR estimate combines
integrated analog rail delivery and nominal routed digital power.

### Pulse replay inputs

- [EnHANTs Setup B](https://enhants.ee.columbia.edu/indoor-irradiance-meas), Columbia University. Use the original replay's 8 h offset and 1,000 scaling factor on the MAT file's second column.
- [REACT obstruction](https://github.com/FoRTE-Research/REACT-Artifact/tree/4f7bb547fa68b5971617209559aa9fee0adb0a94/traces), FoRTE Research. Convert mW to µW, subtract 30 µW and clamp at zero.
- [EnHANTs kinetic measurements](https://enhants.ee.columbia.edu/kinetic-datasets), M2 day 2, [CRAWDAD](https://doi.org/10.15783/C73W29). Filter from the start at 100 Hz before applying the motion harvester model.
- [Thermal Energy Harvesting Profiles in Residential Settings](https://doi.org/10.18130/V3/M9CP9C), UVA Dataverse, computed TP001 env1, file 36359. Use valid TEG maximum-power samples in µW.

The four independent recordings are aligned by elapsed time. Integrate
10 ms bins for three seconds starting at 29.5, 89.5 and 149.5 s. Only the
last two windows contribute to the per-task comparisons.

At GF180 TT, 25 °C, ngspice sweeps the rail sensor and switches, exercises
all directed tap changes and measures the guard. The bank model interpolates
a quarter of the shared-rail drop per unit branch. The controller estimate
uses OpenSTA 2.6.0 vectorless power from the routed serial core at 8 MHz.
Run `report_power -digits 8` after `physical/timing.tcl` to regenerate it.
See [characterize.py](scripts/characterize.py) for the event accounting.
The separate matcher budgets, hold-register allowance, MCU power per state
and software baselines use the port's cost models.

## Replay policies

The four-bank comparison uses four 11.75 µF branches, per-task admission,
the Verilated PULSE controller, and the nominal fitted bank response.
The switch costs come from the GF180 sweep. Both startup profiles apply
to all methods. The shaped profile uses the 48-clock envelope in
[header.inc](sim/header.inc), checked by [power_gate.py](analog/power_gate.py).
The separate shared-rail study selects parallel groups with equal RC
and permits multiple invocations per admission.

- [InK](https://github.com/TUDSSL/InK/blob/master/Kernel/scheduler/scheduler.c)
  models thread activation, dispatch, commit and rollback. See
  [the replay configuration](scripts/kernels.py) for timer and supply settings.
  `InK` restarts the application rail per task. `InKSession` shares a
  rail start across consecutive tasks. Both use the successful and denied
  paths in [dispatch.S](firmware/service/dispatch.S) for timer checks.
  Two sensitivity runs charge a complete software admission for the IRQ,
  initial setup and rail start.
  `InKBootOnPass` does so only on a successful check. `InKColdAttempt`
  does so on every powered check, without MCU retention between attempts.
  All keep the same task ROM including its reset and entry path.
  Scheduler cycle counts in [kernels.py](scripts/kernels.py) are estimates.
- [Failure Sentinels](https://github.com/FoRTE-Research/FailureSentinels-Artifact/blob/master/sim/overhead.py)
  uses the low-power checkpoint model and resumes at a waveform boundary.
  The port adapts the supervisor thresholds to its supply range.
- [Capybara](https://users.ece.cmu.edu/~eruppel/documents/asplos_colin.pdf)
  selects a fixed set of banks for each recurring workload.
- [REACT](https://arxiv.org/abs/2401.08806) stays in the fast-buffer regime.
  The replay checks that the expansion threshold is never reached.
- [CapDYN](https://doi.org/10.1145/3737288) uses autonomous voltage-driven
  reconfiguration. The three-stage model connects four equal capacitors
  in series, in two parallel pairs of series strings, then in parallel.
  The four-stage sensitivity uses the authors’ [D2 ratios](https://github.com/muninn-research/capdyn/blob/9332dafdd1eeffa176e6cf8a7785cf9522a6b906/data/stage_capacity_energy_from_paper_table_III.csv).
  Both assume ideal energy-preserving transitions at 3.2 and 1.6 V.
  `Event` models a wake at the first sufficient full stage and disconnects
  after one task, following the [later circuit study](https://github.com/muninn-research/capdyn/blob/9332dafdd1eeffa176e6cf8a7785cf9522a6b906/ltspice/cpdn_4stage_dim.asc).
  Stage programming and the auxiliary supply are idealized. `Poll50` retains
  the original port's 50 ms software check and batch execution as a control.

## Energy accounting

`trace_uJ` integrates the common source stimulus. The Thévenin model uses
each sample as Voc × Isc, so maximum matched power is one quarter of the
sample. This conversion is a modeling assumption, including for recordings
of maximum power. `terminal_uJ` integrates net electrical input at connected
source terminals. It includes charge delivered to main and backup storage,
charge-path resistance and the backup diode. Residual charge stays in the
denominator. The load waveforms use the storage-side power convention.
`jobs_J` uses terminal energy. `jobs_trace_J` uses the common stimulus.
Sum completions and energy across the two held-out windows within each
task, then take the geometric mean of the twelve Hades-to-policy ratios.

In `banks_mcu.csv`, poll counts refer to timer checks during recharge.
Hardware admission checks are separate from MCU interrupts. Retention,
polls, activation and other service partition the service total. Retention
includes the off-state header allowance for shaped startup. Rail energy
and aborted work are overlapping subsets of application energy. A rail
start bundled into a boot is charged only in the poll column.

## MCU characterization

- [InK](https://github.com/TUDSSL/InK/tree/2a954057011c93d1517ba579eceec3ae19a0556b/Kernel)
  supplies the scheduler and event queue. The harness executes one recurring
  thread with two bytes of state and a software copy. It retains RAM across a
  reset at task entry. Decode boundaries delimit initialization, event post,
  dispatch and recovery. The workload ROM runs separately.
- The replay models one Timer_A source at a time. TA0 wakes a waiting thread
  and stops on admission. TA1 continues during execution. Both use SMCLK.
  TA2 expiry is outside this recurring workload. ACLK is a clock sensitivity.
  After TACLR the first compare takes CCR0 ticks. Free-running matches recur
  every CCR0 + 1 ticks. The default ISR stops and re-arms the timer.
  Masked compares share one pending flag until a task boundary. The synchronous
  ADC read contributes no extra IRQ. The service ROM measures MMIO stop,
  reload, threshold test and RETI using a representative register image.
  Clock, divider, threshold and trigger policy are replay parameters.
- Yosys and OpenSTA use the GF180 3.3 V TT library at 25 °C, 8 MHz, 0.1 ns
  input slew and 20 fF output loads. State estimates allocate combinational
  and switching power by cell output transitions, with sequential internal
  power and leakage averaged across cycles. Data RAM uses sixteen
  [512 × 8 macros](https://github.com/google/globalfoundries-pdk-ip-gf180mcu_fd_ip_sram/tree/9c411928870ce15226228fa52ddb6ecc0ea4ffbe/cells/gf180mcu_fd_ip_sram__sram512x8m8wm1),
  two byte lanes per access. Program ROM, timer hardware and routed clock
  capacitance are outside the core estimate.
- [MSP430FR5969 SLAS704G](https://www.ti.com/lit/ds/symlink/msp430fr5969.pdf)
  sections 5.6–5.10 and ADC12_B specifications provide 3 V typical wake
  charge, stabilization, BOR and ADC timing. An external rail input uses
  MODCLK with the CPU parked in LPM0. The idle options select the original
  port budget, TI LPM0 or LPM3, GF180 CPUOFF with clock running, or a
  stopped-clock leakage floor. These are separate sensitivity cases.
- `mcu_tasks.csv` pools two 3 s windows per task. Ratios use Hades divided
  by the named timer case. Undefined ratios stay blank. The Hades rail
  startup is selectable with `--startup`. The timer model pays BOR per boot.

## InK task boundaries

The [thread implementation](https://github.com/TUDSSL/InK/blob/2a954057011c93d1517ba579eceec3ae19a0556b/Kernel/scheduler/thread.c)
copies a buffer, runs a task, records its state and publishes the new index.
The test thread stores a sequence number and an output signature. The bench
preserves only the linked nonvolatile section on reset. It checks result
words, index changes and IRQ entry and return. The compare probe starts at
task entry on a powered core and uses a short acknowledgement handler.

The energy replay uses the measured workload and scheduler state tables,
the ADC and timer service costs from the MCU experiment, and the same two
source windows. The timer is an adapter for a single management source.
It models compare flags at load boundaries and aggregates runtime operations
between task state changes. A power cut before TASK_FINISHED replays the body.
A later cut can resume a pending commit. The recurring thread has a backlog.

- `standalone` measures the separate ROM and scheduler model.
- `masked` links the task and scheduler and defers service to task boundaries.
- `linked` permits service during the normal payload and masks recovery work.
- `per-task` adds a new admission check after each committed instance.

`irq` counts accepted management requests. `wakes` counts transitions out of
sleep. `outputs` counts result writes and `completed` counts committed
instances in the linked cases. Each task is a single call to a bounded
[kernel](firmware/tasks/). Pooled ratios include all interrupts from both
windows. Per-window ratios are blank with no completions. `zero_windows`
and `irq_in_empty_windows` identify these cases.

The timer service reads the rail synchronously. Below-threshold checks
during execution return to the running task. The 1 ms cases compare
stopping on admission, rearming in the handler and free-running compares.
The RTL probe checks IRQ delivery separately from this energy replay.

`granularity.csv` repeats the same payload waveform 1 to 64 times per
atomic commit at a 1 ms rearm interval. This sensitivity holds journal size
and scheduler overhead fixed. A power loss before sealing discards all
calls in the group. Compare IRQs per commit and per committed call.

`matched.csv` uses the linked payload train with the four-bank controller.
For the recurring single-task configuration the controller counts task
completion without a separate InK journal store. `matched_commit.csv`
appends the three normal commit phases to the payload before computing
thresholds. This tests energy and duration with a common publication cost.
The bank replay does not execute the InK software scheduler.
