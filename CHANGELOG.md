# Changelog

## 0.2.0 (2026-11-26)

New
- `monte_carlo`: component-tolerance analysis with mean, standard deviation, percentiles, yield against a spec and worst cases.
- `plot`: waveform and Bode plot images (PNG, or saved as PNG/SVG) with -3 dB markers. Optional `plot` extra (matplotlib).
- `sweep_parameter` can sweep a `.param` value as well as a component.
- `simulate` supports `.tf` (gain, input/output resistance) and `.noise` (integrated noise).

Fixed
- A DC sweep of a source that does not exist, or an AC analysis without an `AC` source, returned meaningless numbers; both are now reported before simulating, and any ngspice run that does not produce the requested analysis raises an error with the ngspice message.
- `from_multisim` turned `R1 a b 1 MΩ` (space before the unit) into a 1 Ω resistor; value and unit are now joined, without touching node names such as `m` or `k`.
- ngspice could add a phantom `v(all)` signal to operating-point results.
- `sweep_parameter` no longer replaces a diode or transistor model name when given such an element, and reports `value` misuse on tran/ac results clearly.
- ngspice error lines are passed back as warnings even when the run succeeds.

## 0.1.0 (2026-11-26)

First release.

- ngspice backend: `op`, `dc`, `ac` and `tran` analyses, compact summaries, CSV export.
- Measurements: max/min/peak-to-peak/average/RMS, crossings, rise/fall time, frequency, overshoot, settling time, AC gain/phase, -3 dB bandwidth, unity-gain frequency, phase margin.
- Netlist validator: ground, floating nodes, DC path, models/subcircuits, duplicates, source loops, title-line trap.
- 13 circuit templates with hand calculations.
- `sweep_parameter` for component value sweeps.
- Multisim interoperability: Arbitrary SPICE Block export, Multisim-style value clean-up, experimental Windows Automation API tools.
- Works with `mcp` 1.x and 2.x.
