.PHONY: firmware
firmware:
	python3 -B scripts/fetch.py --core
	python3 -B -m firmware.run

.PHONY: mcu-power mcu-replay
# Run after make inputs. Keep the gate-level results outside the source tree.
mcu-power:
	cd build/public && python3 scripts/fetch.py --liberty
	cd build/public && STA="$(STA)" python3 -m firmware.calibrate
	cd build/public && python3 -m firmware.ink

mcu-replay:
	python3 -m scripts.mcu
	python3 -m unittest discover -s tests -p test_mcu.py

.PHONY: mcu-boundary
mcu-boundary:
	cd build/public && python3 -B -m firmware.boundary
	python3 -B -m scripts.boundary
