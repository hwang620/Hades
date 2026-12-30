# Calibrated four-bank controller

Run from the repository root under Ubuntu or WSL2.

```sh
sudo apt-get install -y make iverilog python3 python3-numpy ngspice
make calibrated-test
make calibrated-spice
```

- `calibrated-test` exercises the pipelined matcher, clock gating, restarts,
  stuck comparator inputs and loss of backup power. It uses Icarus Verilog.
- `calibrated-spice` runs the extracted [calibration deck](physical/calibration.cir)
  with ngspice and KLU. It checks the SAR trial sequence against RTL and the
  routed netlist, reconnects the banks and checks both grant and rejection.
  Look in `build/calibrated/` for the comparator samples and ngspice log.

## Interface

Hold the four inputs at the external calibration level specified in the
deck. Keep backup power valid, disable the controller and wait for the
LDO to turn off. Pulse `cal_req` for one clock. Wait for `cal_valid` and
check `cal_error` before enabling admission. Repeat after loss of backup
power. The [test fixture](replay.py) supplies the reference rails and
sequences RESET, TRACK and INV when reconnecting the banks.

## Files

| Path | Contents |
| --- | --- |
| [rtl](rtl/) | Bank matching, dispatch, clock gating and SAR control |
| [tests](tests/) | RTL and routed gate testbenches |
| [physical](physical/) | [GDS](physical/hades.gds), [analog detail](physical/analog.png), SPICE, routed Verilog and SPEF |
| [ams](ams/) | Verilog-A source models, MCU wrapper and C++ simulation host |

## Workload replay

Follow the [input setup](../README.md#replay-measured-source-traces) and
run `make reproduce` from the root. To repeat just the workload simulations
after a successful build, run

```sh
python3 -m calibrated.evaluate
make ams-report
```

Each run starts cold with one continuously pending task. The four ports
receive solar, RF, motion and thermal recordings aligned by elapsed time.
Each source has its own voltage and current limits. The host couples the
Verilated controller and openMSP430 to the Verilog-A harvester models
through OSDI. The sensor and DAC use extracted TT response tables.

Open the following files in `build/calibrated/`.

- `banks.csv` compares dynamic assignment (Hades) with fixed source-to-bank
  wiring (Fixed) on the same four inputs. Nominal retains dynamic assignment
  with the original task codes. `descriptors.csv` records the lowest DC power
  codes within 2.5 mV of each nominal setting and above the admission bound.
- `baselines.csv` runs REACT and CapDYN policy models separately on each
  single input with the same task power waveform. Use `terminal_uJ` for
  energy delivered at the storage interface. Frontend and controller
  components are itemized separately.
- `tasks.csv` pools counts and energy for each task before division.
  `summary.csv` reports the geometric mean of Hades-to-comparator ratios
  over all tasks. Undefined ratios stay blank. The primary windows start
  at 89.5 and 149.5 s. The extra window starts at 29.5 s. Pooled includes
  all three. Each window lasts three seconds.

Run `make calibrated-dwell` after `make calibrated-spice` to compare SAR
timing in the extracted analog model and standalone trim RTL. At the fast
MOS corner, the sweep also tests a second external reset bias. Inspect
`dwell.csv` for lock state, center code and energy estimates. The sweep holds
digital power at the nominal activity estimate. The routed controller
and workload replay use 768 clock cycles per phase.
