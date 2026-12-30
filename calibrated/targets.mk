OPENVAF ?= openvaf
AMS := build/ams
OSDI_H := build/deps/osdi_0_3.h
.PHONY: ams-build ams-profile ams-eval ams-report

$(OSDI_H):
	mkdir -p build/deps
	python3 -c "from scripts.fetch import fetch_file; fetch_file('osdi_0_3.h','https://raw.githubusercontent.com/pascalkuthe/OpenVAF/a9697ae7780518f021f9f64e819b3a57033bd39f/openvaf/osdi/header/osdi_0_3.h','6439631155ff0f6447428b65737aac4421216a067c687d74cb42b2d5a1910a24')"

$(AMS)/conditioned.osdi: calibrated/ams/hades.va calibrated/ams/conditioned.va
	mkdir -p $(AMS)
	cat $^ > $(AMS)/conditioned.va
	$(OPENVAF) $(AMS)/conditioned.va -o $@

$(AMS)/event_policies: calibrated/ams/event_policies.cpp calibrated/ams/device.h calibrated/ams/conditioner.h sim/header.inc $(OSDI_H)
	mkdir -p $(AMS)
	$(CXX) -O3 -std=c++17 -Ibuild/deps $< -ldl -o $@

ams-build: $(AMS)/conditioned.osdi $(AMS)/event_policies
	OSDI_INCLUDE=$(CURDIR)/build/deps bash calibrated/compile.sh

ams-profile: calibrated-spice
	python3 -m calibrated.characterize
	python3 -m calibrated.profile

ams-eval: ams-build ams-profile
	python3 -u -m calibrated.evaluate
	$(MAKE) ams-report

ams-report:
	python3 -m calibrated.report

.PHONY: calibrated-dwell
calibrated-dwell:
	@test -f build/calibrated/calibration.txt || { echo 'Run make calibrated-spice first'; exit 1; }
	python3 -m calibrated.dwell
