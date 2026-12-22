# Third-party material and attribution

The [MIT license](LICENSE) covers the original code and documentation in
this repository. Third-party data, tools and design libraries retain their
own terms.

## GF180MCU standard cells

Copyright 2022 GlobalFoundries PDK Authors

[Upstream 7-track library](https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_sc_mcu7t5v0/tree/43beb45e4d323a76239de436db2df6732e9a689b)
 · [Authors](https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_sc_mcu7t5v0/blob/43beb45e4d323a76239de436db2df6732e9a689b/AUTHORS)
 · [Apache License 2.0](LICENSES/Apache-2.0.txt)

The [control plane](physical/connected.gds) and [four-bank layout](physical/pulse/hades.gds)
use standard cell masters from the
[OpenROAD GF180 platform](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/5c761de72dd0d76d5b541b726afebaf98c8020b4/flow/platforms/gf180/gds/7t).
The master geometry is preserved. Hades supplies the placement, routing,
analog blocks and top-level interconnect.
