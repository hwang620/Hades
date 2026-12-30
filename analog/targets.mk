.PHONY: analog
analog:
	python3 scripts/fetch.py --models
	python3 -B -m analog.sensor
	python3 -B -m analog.route
	python3 -B -m analog.guard
