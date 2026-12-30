.DEFAULT_GOAL := test
.DELETE_ON_ERROR:
export PYTHONDONTWRITEBYTECODE := 1
TRACE_DIR ?= $(wildcard /opt/hades/traces)

.PHONY: doctor full explore
doctor:
	OPENVAF="$(OPENVAF)" python3 -m scripts.doctor --cc "$(CC)" --sta "$(STA)" --traces "$(TRACE_DIR)"

# Run each stage in order. Several physical targets share generated files.
full:
	python3 -m scripts.doctor --full --cc "$(CC)" --sta "$(STA)" --traces "$(TRACE_DIR)"
	$(MAKE) reproduce-local
	$(MAKE) traces
	$(MAKE) firmware
	$(MAKE) analog
	$(MAKE) gates-liberty CURSOR_ARGS="+rom=build/program.hex +events=build/events.txt"
	$(MAKE) physical-layout
	$(MAKE) physical-drc
	$(MAKE) physical-lvs
	$(MAKE) physical-sta
	$(MAKE) physical-resident
	$(MAKE) physical-preview
	@echo 'PASS full Hades artifact'

explore: replay
	python3 -m scripts.kernels

.PHONY: replay-rtl replay-gates replay-intake reproduce test replay check rtl gates gates-liberty intake traces help clean
# Run the same replay suite in a separate working directory. Link source
# files only, never the local inputs, trace directory or reference tables.
.PHONY: inputs reproduce-local
inputs:
	mkdir -p build/public/tests
	ln -sfnT ../../Makefile build/public/Makefile
	for src in analog firmware physical rtl scripts sim calibrated; do ln -sfnT ../../$$src build/public/$$src || exit 1; done
	for src in tests/*.sv tests/terminal.c tests/check.py tests/kernels.py; do ln -sfnT ../../../$$src build/public/$$src || exit 1; done
	cd build/public && python3 scripts/fetch.py --core --models
	cd build/public && python3 -m scripts.inputs

reproduce: inputs
	$(MAKE) ams-eval

.PHONY: reproduce-pulse
reproduce-pulse: inputs
	$(MAKE) -C build/public reproduce-local STAGE_SUBSTEPS=32
	$(MAKE) compare-banks
	@echo 'PASS public replay (measured source windows). Reports in build/public/build/'

.PHONY: compare-banks
PUBLIC := build/public
compare-banks: build/replay build/banks/4/Vsubstrate
	@set -e; for mode in standard shaped; do \
		python3 -m scripts.bank_compare --startup $$mode --firmware $(PUBLIC)/inputs/mcu \
			--platform $(PUBLIC)/inputs/platform.json \
			--trace $(PUBLIC)/inputs/traces/89.5.csv $(PUBLIC)/inputs/traces/149.5.csv \
			--output $(PUBLIC)/build/banks_$$mode.csv; \
	done
	python3 tests/compare.py

reproduce-local: check replay-rtl replay-gates replay-intake kernels physical
test: rtl gates physical substrate-test fast-test pulse-test
rtl: intake
replay-rtl replay-gates replay-intake: replay
replay-rtl replay-gates: CURSOR_ARGS = +rom=build/program.hex +events=build/events.txt
replay-intake: ROUTE_ARGS = +file=build/routes.txt

STAGE_SUBSTEPS ?= 32
build/replay: sim/replay.c sim/kernel.h sim/lifecycle.h sim/header.inc sim/passive.h sim/banks.h sim/wave.h Makefile
	mkdir -p build
	$(CC) -std=c11 -O3 -Wall -Wextra -Werror $(CFLAGS) -DSTAGE_SUBSTEPS=$(STAGE_SUBSTEPS) $< -lm -o $@

replay kernels analog: local-inputs
.PHONY: local-inputs
local-inputs:
	@test -d inputs || { echo "Provide the local inputs/ directory. For standalone checks, run make test."; exit 2; }

replay: build/replay
	python3 scripts/replay.py

check: replay
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror tests/terminal.c -lm -o build/terminal
	build/terminal
	python3 -m scripts.certify
	python3 tests/check.py

.PHONY: kernels
kernels: build/replay
	python3 -m scripts.kernels
	python3 tests/kernels.py

CURSOR_TB := rtl/page_cursor.sv rtl/hades.sv tests/page_cursor_tb.sv

rtl replay-rtl:
	mkdir -p build
	iverilog -g2012 -s page_cursor_tb -o build/rtl rtl/paced.sv $(CURSOR_TB)
	vvp build/rtl $(CURSOR_ARGS)
	iverilog -g2012 -s resident_tb -o build/group rtl/paced.sv rtl/resident.sv tests/resident_tb.sv
	vvp build/group

gates replay-gates:
	mkdir -p build
	iverilog -g2012 -DROUTED -s page_cursor_tb -o build/gates \
		tests/cells.sv physical/controller.v $(CURSOR_TB)
	vvp build/gates $(CURSOR_ARGS)
	iverilog -g2012 -DROUTED -s resident_tb -o build/group-gates \
		tests/cells.sv physical/controller.v rtl/resident.sv tests/resident_tb.sv
	vvp build/group-gates

gates-liberty: physical-cells
	iverilog -g2012 -DROUTED -s page_cursor_tb -o build/gates-liberty \
		build/physical/cells.v physical/controller.v $(CURSOR_TB)
	vvp build/gates-liberty $(CURSOR_ARGS)
	iverilog -g2012 -DROUTED -s resident_tb -o build/group-liberty \
		build/physical/cells.v physical/controller.v rtl/resident.sv tests/resident_tb.sv
	vvp build/group-liberty

intake replay-intake:
	mkdir -p build
	iverilog -g2012 -s intake_tb -o build/intake rtl/intake.sv tests/intake_tb.sv
	$(if $(ROUTE_ARGS),vvp build/intake $(ROUTE_ARGS))
	vvp build/intake

traces:
	@test -n "$(TRACE_DIR)" || { echo 'Usage: make traces TRACE_DIR=/path/to/raw/files'; exit 2; }
	@set -e; for start in 29.5 89.5 149.5; do \
		python3 scripts/traces.py "$(TRACE_DIR)" --start "$$start" --seconds 3 \
			--output "build/traces/$$start.csv"; \
		cmp "inputs/traces/$$start.csv" "build/traces/$$start.csv"; \
	done

SUBSTRATE := rtl/dispatch.sv rtl/intake.sv rtl/substrate.sv
.PHONY: substrate-test substrate-gates distributed closed-loop
substrate-test:
	mkdir -p build
	iverilog -g2012 -s dispatch_tb -o build/dispatch rtl/dispatch.sv tests/dispatch_tb.sv
	vvp build/dispatch
	iverilog -g2012 -s substrate_tb -o build/substrate $(SUBSTRATE) tests/substrate_tb.sv
	vvp build/substrate

substrate-gates:
	python3 scripts/fetch.py --liberty
	yosys -ql build/substrate.log scripts/substrate.ys
	iverilog -g2012 -s substrate_tb -o build/substrate_gate build/substrate_cells.v build/substrate.v tests/substrate_tb.sv
	vvp build/substrate_gate

.PHONY: substrate-sta
substrate-sta: substrate-gates
	$(STA) -no_init -no_splash -exit scripts/substrate.tcl > build/substrate.rpt
	tail -2 build/substrate.rpt

distributed:
	python3 scripts/fetch.py --models
	python3 -B -m analog.distributed

closed-loop: distributed firmware
	python3 -B -m firmware.closed

include analog/targets.mk
include firmware/targets.mk
include physical/targets.mk
include physical/integrated.mk
include physical/fast.mk
include physical/pulse.mk
include physical/banks.mk

# Compile both sides of the bridge for the same switch matrix. Changes to
# capacitance, resistance, inputs or workloads reuse the same executable.
BANK_SIM := sim/replay.c sim/bridge.cpp sim/integrated.h sim/kernel.h sim/lifecycle.h sim/header.inc sim/passive.h sim/banks.h sim/wave.h
build/banks/%/Vsubstrate: Makefile $(BANK_SIM) $(FAST_RTL)
	mkdir -p $(@D)
	$(CC) -std=c11 -O3 -Wall -Wextra -Werror $(CFLAGS) -DINTEGRATED -DFAST_PORT -DPULSE_PORT \
		-DSWEEP_BANKS=$* -c sim/replay.c -o $(@D)/replay.o
	verilator --cc --exe -Wno-fatal -GFAST=1 -GPULSE=1 -DBANK_WINDOW -CFLAGS -DBANK_WINDOW \
		"-GPER_TASK=1'b1" -GSTARTUP=48 -GBANKS=$* --top-module substrate $(FAST_RTL) --Mdir $(@D) \
		"$(CURDIR)/sim/bridge.cpp"
	$(MAKE) -C $(@D) -f Vsubstrate.mk -j 4 --eval='Vsubstrate: replay.o' Vsubstrate

.PHONY: bank-test bank-loop
bank-loop: firmware
	test -s build/pulse/sc_startup.txt || { echo "Run make pulse-analog first."; exit 1; }
	python3 -m analog.power_gate
	python3 -m firmware.closed --staged

bank-test:
	mkdir -p build/banks
	iverilog -g2012 -DPER_TASK -s dispatch_tb -o build/banks/dispatch rtl/dispatch.sv tests/dispatch_tb.sv
	vvp build/banks/dispatch
	iverilog -g2012 -s window_tb -o build/banks/window rtl/intake_fast.sv tests/window_tb.sv
	vvp build/banks/window
	@set -e; for n in 1 2 3 4 5 6 7 8; do \
		iverilog -g2012 -s fast_equiv_tb -Pfast_equiv_tb.BANKS=$$n -Pfast_equiv_tb.VECTORS=256 \
			-o build/banks/eq rtl/intake.sv rtl/intake_fast.sv tests/fast_equiv_tb.sv; \
		vvp build/banks/eq; \
		iverilog -g2012 -s ordered_tb -Pordered_tb.BANKS=$$n -o build/banks/ordered rtl/intake_fast.sv tests/ordered_tb.sv; \
		vvp build/banks/ordered; \
	done
	python3 -m unittest discover -s tests -p test_banks.py

clean:
	rm -rf build

help:
	@echo "make bank-test     Check configurable intake RTL and Python bank sweeps"
	@echo "make bank-route    Route and check BANKS=4 (full assembly) or 8 (digital)"
	@echo "make bank-bundled  Compare the bundled routed controller with RTL"
	@echo "make bank-routed-loop  Run openMSP430 with the bundled controller after pulse-analog"
	@echo "make bank-trim     Check bank thresholds and settling after pulse-analog"
	@echo "make bank-loop     Check the staged power gate and per-task MCU execution"
	@echo "make pulse-test    Compare the gated controller against its RTL reference"
	@echo "make pulse-lvs     Check body ties, metal connectivity and frontend LVS"
	@echo "make pulse-analog  Check the bundled GDS and simulate the extracted frontend"
	@echo "make pulse-loop    Run openMSP430 dispatch and recovery after pulse-analog"
	@echo "make pulse-scan    Sweep the external reference and comparator supply"
	@echo "make pulse-route   Rebuild the fixed-order PULSE variant"
	@echo "make fast-test     Optimized RTL equivalence, scheduling and recovery"
	@echo "make fast-analog   Recheck the FAST layout generated by make fast-route"
	@echo "make fast-route    Route, check and measure the clock-gated controller"
	@echo "make sc-test       Recheck the reference layout generated by make reroute"
	@echo 'make closed-loop   Four-bank sensor and live MCU feedback (synthetic sources)'
	@echo 'make substrate-gates    Synthesize and test the integrated GF180 controller'
	@echo 'make test          Standalone RTL, gate and layout checks'
	@echo 'make doctor        Check the host and report missing optional tools'
	@echo 'make full          Reproduce and rebuild all supported measurements (requires raw traces)'
	@echo 'make explore       Run both studies without verification'
	@echo 'make inputs        Generate public inputs in build/public/inputs/'
	@echo 'make reproduce     Run Rev E and the AMS comparisons'
	@echo 'make reproduce-pulse    Replay the pulse controller and software baselines'
	@echo 'make ams-report    Check and summarize the existing AMS runs'
	@echo 'make reproduce-local    Replay local inputs/ with tests/*.csv'
	@echo 'make check         Check replay accounting and task completion'
	@echo 'make kernels       Run the 12 recurring workloads and policy comparisons'
	@echo 'make physical-resident    Map recurring RTL and measure active switching'
	@echo 'make traces        Rebuild aligned windows with TRACE_DIR=/path/to/raw/files'
	@echo 'make firmware      Measure application and CPU service paths on openMSP430'
	@echo 'make analog        Simulate the sensor, guard and switches in ngspice'
	@echo 'make gates-liberty Test the routed core with GF180 Liberty cell models'
	@echo 'make physical-{layout,preview,drc,lvs,synth,sta}   GF180 design tools'
	@echo 'make clean         Remove generated files and dependency cache'

.PHONY: calibrated-test calibrated-spice
calibrated-test:
	bash calibrated/test.sh

calibrated-spice: calibrated-test
	python3 scripts/fetch.py --models
	python3 -m calibrated.replay
include calibrated/targets.mk
