# Hades on GF180MCU

Hades checks whether a batteryless device has enough energy to complete
a task before waking the microcontroller. We ported Hades to GF180MCU
so others can run the design with an open process design kit. The commercial
PDK used in the paper is subject to redistribution restrictions.

<p align="center">
  <a href="calibrated/physical/layout.png"><img src="calibrated/physical/layout.png" width="320" alt="GF180MCU layout of the sensing frontend, supply guard and admission controller"></a>
</p>

## Quick start

Run these commands from the repository root on x86-64 Ubuntu 24.04 or WSL2.
On WSL2, clone the repository in the Linux filesystem.

```sh
sudo apt-get update
sudo apt-get install -y build-essential iverilog verilator python3
make test build/replay bank-test
```

This runs the RTL and gate-level tests, builds the replay executable, and
checks controller configurations from one to eight storage banks. The
first run compiles a Verilator model for each bank count. Subsequent runs
reuse the models in `build/banks/`.

## Test the calibrated four-bank design

Run the pipelined matcher and compare the controller with its routed gates.
For the extracted circuit test, install ngspice with KLU and NumPy.

```sh
make calibrated-test
sudo apt-get install -y ngspice python3-numpy
make calibrated-spice
```

The [calibrated design](calibrated/) includes the layout, reference DAC,
SAR controller and test fixtures. The circuit test fetches the GF180 models,
samples the comparator during calibration and replays both admission paths.

## Replay measured source traces

Install the quick-start tools and [OpenVAF](https://github.com/pascalkuthe/OpenVAF)
23.5.0 (OSDI 0.3). Use ngspice with KLU. Download `M2.zip` from the
[Columbia kinetic dataset](https://doi.org/10.15783/C73W29) with a DataPort
account. Set `HADES_M2` to the archive or the extracted day 2 CSV.

```sh
sudo apt-get install -y ngspice python3-numpy python3-scipy python3-h5py
export HADES_M2=/absolute/path/to/M2.zip
export OPENVAF=/absolute/path/to/openvaf
make reproduce
```

If OpenVAF is on your PATH, omit the `OPENVAF` setting. For a signed
download use `HADES_M2_URL` in place of `HADES_M2`. The first run needs
network access. The build verifies the [recordings](THIRD_PARTY.md#replay-inputs),
profiles the firmware, tests the Rev E RTL and routed gates, characterizes
the sensor and DAC with ngspice, then runs the mixed-signal comparison.
Set `AMS_WORKERS` to change the number of concurrent replay jobs.

Open `build/calibrated/summary.csv` for the comparison and `tasks.csv` for
each workload. See the [experiment guide](calibrated/#workload-replay)
for the input configurations and energy accounting. Run `make ams-report`
to check and summarize an existing run.

For the pulse controller and software baselines, run `make reproduce-pulse`.
Open `build/public/build/` for the mixed workload (`summary.csv`), shared
rail (`kernel_summary.csv`) and bank sweeps (`banks_summary.csv` and
`banks_tasks.csv`).

## Characterize MCU activity

After `make reproduce-pulse`, install Yosys and put OpenSTA 2.6 on your PATH.
Set `STA` to your OpenSTA executable. Allow several GB for waveform files.

```sh
sudo apt-get install -y yosys
make mcu-power STA=sta
make mcu-replay
make mcu-boundary
python3 -m scripts.boundary_pair
```

- `mcu-power` fetches the pinned SRAM model and InK sources and builds MCU power profiles.
- `mcu-replay` simulates timer and power states. Use `python3 -m scripts.mcu --help` for clock and timer options.
- `mcu-boundary` links the workloads with InK and tests interrupts, power cuts and recovery. Inspect `boundary/` and `boundary-replay/` under `build/public/build/`.
- `scripts.boundary_pair` runs the four-bank controller with the linked payloads and a separate [commit-cost sensitivity](THIRD_PARTY.md#ink-task-boundaries).

## Simulate storage banks

Start with a synthetic power trace and workload. The following sweep
divides 47 µF equally among four, six, and eight banks in separate runs.

```sh
python3 -m scripts.banks --banks 4 6 8 --total-uf 47 --output build/banks/runs.csv
```

To assign individual capacitances and equivalent series resistances (ESR),
list the values in bank order. This example defines five banks.

```sh
python3 -m scripts.banks --caps-uf 20 10 8 6 3 --esr-ohm 2 3 5 8 12 \
    --output build/banks/custom.csv
```

Each CSV row describes one run. Compare `completed`, `aborted`,
`min_bus_V`, and `remaining_uJ` across configurations. Omit `--output`
to print the CSV to the terminal.

### Use a power trace

Add `--trace window.csv` to either command. Supply 300 samples at 10 ms
intervals, starting at 0 µs. Use nonnegative power values in microwatts
and the following header.

```csv
time_us,solar_uW,rf_uW,kinetic_uW,thermal_uW
```

Run `python3 -m scripts.banks --help` for the full set of parameters.

## Run firmware and compare policies

`make firmware` builds the workloads and runs them on openMSP430. The first
build fetches the core and MSP430 GCC 9.3.1.11 as needed. Task names and
energy profiles are in `build/firmware/profiles.csv`, with per-task power
waveforms in `build/firmware/waves/`.

```sh
make firmware
python3 -m scripts.banks --firmware build/firmware --task AES --banks 4 6 8 \
    --output build/banks/aes.csv
```

Replace `AES` with another task name or use `--task suite` to run each
recurring workload separately.

```sh
python3 -m scripts.bank_compare --startup shaped --output build/compare.csv
python3 -m scripts.bank_blackout
```

The comparison runs Hades and five baseline families with the same startup
model. Group `build/compare.csv` by `task` and `method` to compare throughput
and energy efficiency. The blackout test cuts input power at admission
and writes `build/banks/blackout.csv`.

## Verify the pulse-gated four-bank layout

Install the standalone KLayout application with Ruby support (tested with
0.30.0) and put `klayout` on your PATH. Then install Yosys, ngspice, and the
[Python dependencies](requirements.txt) as shown below.
The verification flow caches GF180MCU models and rules in `build/deps/`.

```sh
sudo apt-get install -y python3-venv yosys ngspice
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
klayout -v
make pulse-lvs
```

`make pulse-lvs` checks supply connections, substrate and well ties, and
the frontend against its schematic. For DRC, extracted simulation,
reference calibration, and closed-loop execution, run these steps in order.

```sh
make pulse-analog
make bank-trim
make bank-routed-loop
python3 -m firmware.closed --shaped --routed build/bundled
```

To use the extracted frontend curves in a bank simulation, run

```sh
python3 -m scripts.banks --banks 4 --transfer build/pulse/sc_startup.txt \
    --output build/banks/extracted.csv
```

See the [four-bank layout guide](physical/pulse/) for report locations
and instructions for rebuilding the layout.

## Repository guide

| Path | Contents |
| --- | --- |
| [calibrated](calibrated/) | Pipelined four-bank controller, mixed-signal models and calibrated layout |
| [rtl](rtl/) · [tests](tests/) | Intake, admission, task scheduling and testbenches |
| [firmware](firmware/) | [Workloads](firmware/tasks/), [service routines](firmware/service/) and MCU simulation |
| [analog](analog/) | SPICE circuits for sensing, switching and supply monitoring |
| [physical](physical/pulse/) | Frontend schematic, GDS, verification and routing instructions |
| [sim](sim/) · [scripts](scripts/) | Energy model, trace replay and build tools |

Run `make help` for more targets.

## Acknowledgments

We thank the developers and maintainers of the open-source projects that
made this port of Hades possible.

We use [Icarus Verilog](https://github.com/steveicarus/iverilog) and
[Verilator](https://github.com/verilator/verilator) for RTL simulation,
[MSP430 GCC](https://www.ti.com/tool/MSP430-GCC-OPENSOURCE) to build the
firmware, and [openMSP430](https://github.com/olgirard/openmsp430) to run
it in simulation. [NumPy](https://numpy.org/) and [SciPy](https://scipy.org/)
support waveform analysis and trace processing.

The [GF180MCU PDK](https://gf180mcu-pdk.readthedocs.io/en/latest/) provides
the device models, [standard cells](THIRD_PARTY.md), and
[verification rules](https://github.com/fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv).
We use [Yosys](https://yosyshq.net/yosys/) for logic synthesis,
[OpenROAD](https://github.com/The-OpenROAD-Project/OpenROAD) for placement
and routing, [OpenSTA](https://github.com/parallaxsw/OpenSTA) for timing
analysis, [KLayout](https://www.klayout.de/) for layout and physical
verification, and [ngspice](https://ngspice.sourceforge.io/) for circuit
simulation.
