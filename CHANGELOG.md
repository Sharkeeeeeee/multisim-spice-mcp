# Changelog

## 0.1.0 (2026-11-26)

First release.

- ngspice backend: `op`, `dc`, `ac` and `tran` analyses, compact summaries, CSV export.
- Measurements: max/min/peak-to-peak/average/RMS, crossings, rise/fall time, frequency, overshoot, settling time, AC gain/phase, -3 dB bandwidth, unity-gain frequency, phase margin.
- Netlist validator: ground, floating nodes, DC path, models/subcircuits, duplicates, source loops, title-line trap.
- 13 circuit templates with hand calculations.
- `sweep_parameter` for component value sweeps.
- Multisim interoperability: Arbitrary SPICE Block export, Multisim-style value clean-up, experimental Windows Automation API tools.
- Works with `mcp` 1.x and 2.x.
