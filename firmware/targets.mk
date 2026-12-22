.PHONY: firmware
firmware:
	python3 -B scripts/fetch.py --core
	python3 -B -m firmware.run
