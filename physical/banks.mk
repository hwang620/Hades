# Digital rebuilds for the ordered, per-task controller. Only the four-bank
# design includes the switched-capacitor frontend and the supply guard.
BANKS ?= 4
BANK_DIR = build/bank$(BANKS)
BANK_FLOW := bank-route bank-post bank-power bank-gates bank-bundled bank-routed-loop
.PHONY: $(BANK_FLOW) bank-width
$(BANK_FLOW): export ROUTE_DIR = $(BANK_DIR)
$(BANK_FLOW): export PULSE_ROUTE := 1
$(BANK_FLOW): export FAST_ROUTE := 1
$(BANK_FLOW): export BANK_PORTS = $(BANKS)

bank-width:
	@case "$(BANKS)" in 4|8) ;; *) echo "Select BANKS=4 or BANKS=8 for physical builds."; exit 1;; esac

bank-route: bank-width physical-liberty
	mkdir -p $(BANK_DIR)
	sed -e 's/read_verilog -sv/read_verilog -sv -DBANK_WINDOW/' \
	    -e 's/-set PULSE 1 substrate/-set PULSE 1 -set BANKS $(BANKS) -set PER_TASK 1 -set STARTUP 48 substrate/' \
	    -e 's@build/pulse@$(BANK_DIR)@g' scripts/pulse.ys > $(BANK_DIR)/synth.ys
	yosys -ql $(BANK_DIR)/map.log $(BANK_DIR)/synth.ys
	openroad -exit -threads 6 physical/substrate.tcl > $(BANK_DIR)/or.log
	$(MAKE) bank-post BANKS=$(BANKS)

bank-post: bank-width
	test -s $(BANK_DIR)/substrate.spef
	test -f $(BANK_DIR)/route.drc && test ! -s $(BANK_DIR)/route.drc
	test -f $(BANK_DIR)/electrical.rpt && test ! -s $(BANK_DIR)/electrical.rpt
	$(MAKE) bank-gates BANKS=$(BANKS)
	python3 scripts/normalize_vcd.py
	$(FAST_STA) > $(BANK_DIR)/power.rpt
	python3 -m scripts.pulse_timing
	grep -E '^Annotated [1-9][0-9]* pin activities' $(BANK_DIR)/power.rpt
	grep '^Total ' $(BANK_DIR)/power.rpt
	python3 -m physical.stream
	python3 -m physical.wiring
ifeq ($(BANKS),4)
	python3 -m physical.analog_layout
	$(MAKE) fast-extract fast-drc fast-view F=$(BANK_DIR)
	python3 -m physical.bank_trim
else
	python3 -m physical.verify_ams digital-drc
endif

bank-power: bank-gates
	python3 scripts/normalize_vcd.py
	$(FAST_STA) > $(BANK_DIR)/power.rpt
ifeq ($(BANKS),4)
	python3 -c 'from scripts.integrated import power; print("Clock uJ and standby uW", power("bank4", support_nw=116.011198666))'
endif
	vvp $(BANK_DIR)/post +recurring=$(BANK_DIR)/recurring.vcd
	python3 scripts/normalize_vcd.py $(BANK_DIR)/recurring.vcd
	RECURRING_VCD=$(BANK_DIR)/recurring.vcd $(FAST_STA) > $(BANK_DIR)/recurring.rpt
	grep -E '^Annotated [1-9][0-9]* pin activities' $(BANK_DIR)/recurring.rpt
	awk '/^Total / {print "Recurring digital dynamic pJ/decision", ($$2+$$3)*51*125e3}' $(BANK_DIR)/recurring.rpt

bank-gates: bank-width
	sed 's/^module substrate /module routed /' $(BANK_DIR)/substrate.v > $(BANK_DIR)/routed.v
	iverilog -g2012 -DBANK_WINDOW -s substrate_tb -Psubstrate_tb.BANKS=$(BANKS) \
	    -o $(BANK_DIR)/post $(FAST_RTL) $(BANK_DIR)/cells.v physical/icg.sv \
	    $(BANK_DIR)/routed.v tests/bank_post_tb.sv
	vvp $(BANK_DIR)/post +dump=$(BANK_DIR)/activity.vcd

# The packaged controller and a fresh physical build use separate directories.
bank-bundled: physical-liberty
	mkdir -p build/bundled
	cp physical/pulse/controller.v build/bundled/substrate.v
	yosys -ql build/bundled/cells.log -p 'read_liberty -ignore_miss_func build/deps/gf180.lib; write_verilog -noattr build/bundled/cells.v'
	$(MAKE) bank-gates BANKS=4 BANK_DIR=build/bundled

bank-routed-loop: bank-bundled firmware
	test -s build/pulse/sc_startup.txt || { echo "Run make pulse-analog first."; exit 1; }
	python3 -m firmware.closed --routed build/bundled
