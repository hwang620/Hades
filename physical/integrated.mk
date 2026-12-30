# Reference implementation. Generate the layout with make reroute.
.PHONY: sc-layout sc-check sc-drc sc-test sc-loop sc-view routed-power reroute integrated
sc-layout:
	test -s build/route/hades.gds && test -s build/route/frontend.cir

sc-check:
	python3 -m physical.assembly
	python3 -m physical.verify_ams lvs
	python3 scripts/fetch.py --models
	python3 -m physical.extracted > build/route/sim.log
	cat build/route/sim.log

sc-drc:
	python3 -m physical.verify_ams drc

sc-test: sc-layout
	$(MAKE) sc-check

sc-loop: sc-test firmware
	python3 -m firmware.closed --switched

sc-view:
	ASSEMBLY=1 QT_QPA_PLATFORM=offscreen klayout -z -nc -rx -r physical/view.py

reroute: substrate-gates
	mkdir -p build/route
	openroad -exit -threads 6 physical/substrate.tcl > build/route/openroad.log
	test ! -s build/route/route.drc
	python3 -m physical.stream
	python3 -m physical.wiring
	python3 -m physical.analog_layout
	$(MAKE) sc-check sc-drc sc-view routed-power

routed-power:
	iverilog -g2012 -DROUTE_ACTIVITY -s substrate_tb -o build/route/test build/substrate_cells.v build/route/substrate.v tests/substrate_tb.sv
	vvp build/route/test
	$(STA) -no_init -no_splash -exit physical/power.tcl > build/route/power.rpt

# Run after reroute. Local experiment inputs are required.
integrated: local-inputs replay firmware
	python3 -m scripts.kernels
	python3 -m firmware.closed --switched
	$(CC) -std=c11 -Wall -Wextra -Werror -O3 -DINTEGRATED -c sim/replay.c -o build/integrated.o
	verilator --cc --exe --build -j 6 -Wno-fatal --top-module substrate $(SUBSTRATE) --Mdir build/vlt "$(CURDIR)/sim/bridge.cpp" "$(CURDIR)/build/integrated.o"
	python3 -m scripts.integrated
