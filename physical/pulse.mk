# PULSE keeps the FAST protocol and uses a separate layout and report directory.
P := build/pulse
PULSE_TARGETS := pulse-lvs pulse-bundle pulse-test pulse-gates pulse-route pulse-post pulse-loop pulse-replay pulse-analog pulse-scan pulse-stress bank-trim
.PHONY: $(PULSE_TARGETS)
$(PULSE_TARGETS): export ROUTE_DIR := $(P)
$(PULSE_TARGETS): export PULSE_ROUTE := 1
pulse-route pulse-analog: export FAST_ROUTE := 1

pulse-test:
	mkdir -p $(P)
	iverilog -g2012 -s pulse_equiv_tb -o $(P)/eq $(FAST_RTL) tests/pulse_equiv_tb.sv
	vvp $(P)/eq
	iverilog -g2012 -DPULSE_PORT -s substrate_tb -o $(P)/rtl $(FAST_RTL) tests/fast_tb.sv
	vvp $(P)/rtl
	vvp $(P)/rtl +group

pulse-gates:
	mkdir -p $(P)
	python3 scripts/fetch.py --liberty
	yosys -ql $(P)/map.log scripts/pulse.ys
	iverilog -g2012 -DMAPPED -s substrate_tb -o $(P)/gt $(P)/cells.v physical/icg.sv $(P)/mapped.v tests/fast_tb.sv
	vvp $(P)/gt
	vvp $(P)/gt +group

pulse-post:
	test ! -s $(P)/route.drc && test -f $(P)/route.drc
	test ! -s $(P)/electrical.rpt && test -f $(P)/electrical.rpt
	python3 -m scripts.pulse_timing
	sed 's/^module substrate /module routed /' $(P)/substrate.v > $(P)/routed.v
	iverilog -g2012 -DCHECK_ROUTED -s pulse_equiv_tb -o $(P)/post $(FAST_RTL) $(P)/cells.v physical/icg.sv $(P)/routed.v tests/pulse_equiv_tb.sv
	vvp $(P)/post
	$(MAKE) fast-power F=$(P)

pulse-route: pulse-gates
	openroad -exit -threads 6 physical/substrate.tcl > $(P)/or.log
	$(MAKE) pulse-post
	python3 -m physical.stream
	python3 -m physical.wiring
	python3 -m physical.analog_layout
	$(MAKE) fast-extract fast-drc fast-view F=$(P)

pulse-bundle:
	mkdir -p $(P)
	cp physical/pulse/hades.gds physical/pulse/frontend.cir $(P)/
	python3 -c "import klayout.db as db; l=db.Layout(); l.read('$(P)/hades.gds'); l.cell('FRONTEND').write('$(P)/frontend.gds')"

pulse-lvs: pulse-bundle
	python3 -m physical.assembly
	python3 -m physical.verify_ams lvs

pulse-analog: pulse-bundle
	$(MAKE) fast-extract fast-drc F=$(P)

pulse-loop: firmware
	test -s $(P)/sc_startup.txt || { echo "Run make pulse-analog first."; exit 1; }
	python3 -m firmware.closed --pulse
	python3 -m scripts.pulse_demo
	DESCRIPTORS=demo.csv python3 -m scripts.fast_check
	DESCRIPTORS=demo.csv python3 -m scripts.fast_safety

pulse-replay: local-inputs replay pulse-loop
	python3 -m scripts.kernels
	$(CC) -std=c11 -Wall -Wextra -Werror -O3 -DINTEGRATED -DFAST_PORT -DPULSE_PORT -c sim/replay.c -o $(P)/replay.o
	verilator --cc --exe --build -j 6 -Wno-fatal -GFAST=1 -GPULSE=1 --top-module substrate $(FAST_RTL) --Mdir $(P)/vlt "$(CURDIR)/sim/bridge.cpp" "$(CURDIR)/$(P)/replay.o"
	python3 -m scripts.fast > $(P)/replay.log
	cp build/pulse_*.csv $(P)/
	python3 -m scripts.fast_check > $(P)/checked.log
	python3 -m scripts.fast_safety
	cat $(P)/checked.log $(P)/replay.log

bank-trim:
	test -s $(P)/sc_startup.txt || { echo "Run make pulse-analog first."; exit 1; }
	python3 -m physical.bank_trim

# Run after pulse-analog. Sweep the full set of operating codes.
pulse-scan:
	python3 -m physical.fast_trim balanced > $(P)/balanced.log
	python3 -m physical.fast_trim balanced --rail 1.45 > $(P)/reduced.log
	python3 -m physical.fast_validate > $(P)/validation.log
	python3 -m physical.pulse_scan
	python3 -m physical.pulse_rail
	python3 -m physical.pulse_margin

# Run after pulse-replay and pulse-scan.
pulse-stress: local-inputs
	python3 -m scripts.pulse_stress
