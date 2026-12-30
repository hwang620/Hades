.PHONY: physical physical-layout physical-drc physical-lvs physical-sta \
        physical-liberty physical-synth physical-cells physical-preview

physical:
	python3 -m physical.check

physical-preview:
	QT_QPA_PLATFORM=offscreen klayout -z -nc -rx -r physical/preview.py

physical-layout physical-drc physical-lvs:
	python3 -m physical.check --$(patsubst physical-%,%,$@)

physical-liberty:
	python3 scripts/fetch.py --liberty

physical-cells: physical-synth

physical-synth: physical-liberty
	mkdir -p build/physical
	yosys -ql build/physical/synth.log physical/synth.ys
	cat physical/icg.sv >> build/physical/cells.v

STA ?= sta
physical-sta: physical-liberty
	mkdir -p build/physical
	gzip -dc physical/evidence/controller.spef.gz > build/physical/controller.spef
	$(STA) -no_init -no_splash -exit physical/timing.tcl > build/physical/timing.rpt
	python3 -m physical.check --sta

.PHONY: physical-resident
physical-resident: physical-cells
	yosys -ql build/physical/resident.log physical/resident.ys
	grep 'Chip area' build/physical/resident.log
	iverilog -g2012 -s activity -o build/physical/activity build/physical/cells.v \
		build/physical/resident.v physical/activity.sv
	@set -e; for q in 1 2 3 4 5 14; do \
		vvp build/physical/activity +count=$$q; \
		python3 -m physical.energy align $$q; \
		$(STA) -no_init -no_splash -exit physical/resident.tcl > build/physical/q$$q.rpt; \
		python3 -m physical.energy report $$q; \
	done
