"""MCP server: SPICE simulation with ngspice, plus NI Multisim interoperability."""

from __future__ import annotations

import copy
import csv
import io
import math
import os
import random
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any, Literal

from . import __version__, ngspice, templates
from . import measure as meas
from . import multisim as ms
from . import netlist as nl
from .rawfile import Plot
from .units import format_value, parse_value

try:  # mcp >= 2
    from mcp.server.mcpserver import Image
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]
    from mcp.server.fastmcp import Image  # type: ignore[no-redef]

INSTRUCTIONS = """\
Simulate analog circuits with ngspice and move them in and out of NI Multisim.

Typical flow:
1. Start from get_template (voltage divider, RC/RLC filters, op-amp amplifiers,
   rectifiers, Zener regulator, BJT amplifier, oscillator) or write a SPICE
   netlist. The first line of a netlist is always the title. Ground is node 0.
2. validate_netlist catches floating nodes, missing ground, missing models
   and other mistakes before simulating.
3. simulate runs one analysis (op, dc, ac or tran) and returns a compact
   summary plus a result_id. Use measure on that result_id for exact numbers
   (rise time, RMS, -3 dB bandwidth, phase margin ...).
4. sweep_parameter repeats a simulation over component values.
5. to_multisim prepares the netlist for Multisim's Arbitrary SPICE Block;
   from_multisim cleans Multisim-style values (kΩ, µF, MΩ) for ngspice.
SPICE values: 1k = 1e3, 1meg = 1e6, 1m = 1e-3 (M is milli in SPICE!), 1u, 1n, 1p.
"""

mcp = _Server("multisim-spice", instructions=INSTRUCTIONS)

_MAX_RESULTS = 32
_results: OrderedDict[str, tuple[Plot, str, str]] = OrderedDict()
_counter = 0
_probes: dict[str, list[str] | None] = {}
_com: ms.MultisimCOM | None = None


def _store(plot: Plot, analysis: str, netlist_text: str) -> str:
    global _counter
    _counter += 1
    rid = f"sim{_counter}"
    _results[rid] = (plot, analysis, netlist_text)
    while len(_results) > _MAX_RESULTS:
        _results.popitem(last=False)
    return rid


def _get(result_id: str) -> Plot:
    if result_id not in _results:
        known = ", ".join(_results) or "none yet"
        raise ValueError(f"unknown result_id {result_id!r} (kept results: {known})")
    return _results[result_id][0]


def _issues(net: nl.Netlist) -> list[dict[str, Any]]:
    return [i.as_dict() for i in nl.validate(net)]


# ----------------------------------------------------------------------
# Status and templates
# ----------------------------------------------------------------------


@mcp.tool()
def backend_status() -> dict[str, Any]:
    """Show which simulators are available: ngspice (all platforms) and Multisim (Windows)."""
    exe = ngspice.find_ngspice()
    return {
        "server_version": __version__,
        "ngspice": {
            "available": exe is not None,
            "path": exe,
            "version": ngspice.ngspice_version(exe) if exe else None,
            "install": None
            if exe
            else "apt install ngspice | brew install ngspice | "
            "Windows: https://ngspice.sourceforge.io/download.html (or set NGSPICE_PATH)",
        },
        "multisim": ms.com_status(),
    }


@mcp.tool()
def list_templates() -> list[dict[str, Any]]:
    """List the built-in example circuits and their parameters."""
    return templates.list_templates()


@mcp.tool()
def get_template(name: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """Return a ready-to-simulate netlist for a template, with optional parameter overrides.

    Also returns the suggested analysis/probes and the textbook hand calculation,
    so the simulation can be checked against theory.
    """
    return templates.render(name, params)


# ----------------------------------------------------------------------
# Netlists
# ----------------------------------------------------------------------


@mcp.tool()
def parse_netlist(netlist: str) -> dict[str, Any]:
    """Parse a SPICE netlist into elements, nodes, models and analyses."""
    net = nl.parse(netlist)
    return {**net.summary(), "issues": _issues(net)}


@mcp.tool()
def validate_netlist(netlist: str) -> dict[str, Any]:
    """Check a netlist for mistakes: missing ground, floating nodes, no DC path,
    missing models/subcircuits, duplicate names, shorted or parallel sources."""
    net = nl.parse(netlist)
    issues = _issues(net)
    return {
        "ok": not any(i["severity"] == "error" for i in issues),
        "issues": issues,
        "element_count": len(net.elements),
        "nodes": net.nodes,
    }


@mcp.tool()
def build_netlist(
    title: str,
    components: list[dict[str, Any]],
    models: list[str] | None = None,
    directives: list[str] | None = None,
) -> dict[str, Any]:
    """Build a SPICE netlist from a list of components.

    Each component: {"name": "R1", "nodes": ["in", "out"], "value": "1k"}.
    Instead of "name" you may give "type" (resistor, capacitor, inductor,
    voltage_source, current_source, diode, bjt, mosfet, subcircuit ...) and it
    is numbered automatically. Diodes/transistors take "model". Use node "0"
    for ground. models are full .model lines; directives are other dot cards.
    """
    net = nl.build(title, components, models, directives)
    return {"netlist": net.to_text(), "issues": _issues(net)}


# ----------------------------------------------------------------------
# Simulation
# ----------------------------------------------------------------------

AnalysisSpec = dict[str, Any] | str


def _sim_error(exc: ngspice.SimulationError) -> RuntimeError:
    parts = [str(exc)]
    if exc.hints:
        parts.append("Hints: " + " ".join(exc.hints))
    if exc.log:
        parts.append("ngspice log (tail):\n" + exc.log)
    return RuntimeError("\n".join(parts))


def _analysis_issues(net: nl.Netlist, analysis: AnalysisSpec) -> list[dict[str, Any]]:
    """Catch analysis settings that would make ngspice silently do nothing useful."""
    card = ngspice.analysis_card(analysis).split()
    kind = card[0].lower()
    out: list[dict[str, Any]] = []
    if kind == "dc":
        for src in card[1::4]:
            if net.element(src) is None:
                out.append({"severity": "error", "message": f"dc sweep source {src!r} is not in the netlist"})
    if kind in ("ac", "noise"):
        has_ac = any(
            el.kind in ("v", "i") and any(t.lower() == "ac" or t.lower().startswith("ac=") for t in el.rest)
            for el in net.elements
        )
        if not has_ac:
            out.append(
                {
                    "severity": "error",
                    "message": "no source has an AC magnitude, so every AC result would be 0. "
                    "Add 'AC 1' to the input source, e.g. 'V1 in 0 DC 0 AC 1'.",
                }
            )
    return out


def _run(
    netlist: str | nl.Netlist, analysis: AnalysisSpec, workdir: str | None, check: bool
) -> tuple[ngspice.RunResult, list[dict[str, Any]]]:
    net = netlist if isinstance(netlist, nl.Netlist) else nl.parse(netlist)
    issues = _issues(net) + _analysis_issues(net, analysis)
    errors = [i for i in issues if i["severity"] == "error"]
    if check and errors:
        raise ValueError(
            "the netlist has errors (pass check=false to simulate anyway): " + "; ".join(i["message"] for i in errors)
        )
    try:
        result = ngspice.run(net, analysis, workdir=workdir)
    except ngspice.SimulationError as exc:
        raise _sim_error(exc) from exc
    return result, issues


def _measure_result(plot: Plot, signal: str, measurement: str, at: Any = None, level: Any = None) -> dict[str, Any]:
    if meas.is_single_point(plot):
        return meas.measure(plot, signal, "max")  # single-point plots return their value
    if measurement == "value":
        raise ValueError(
            "measurement 'value' only applies to op/tf/noise; pick one such as max, rms, value_at or bandwidth_3db"
        )
    return meas.measure(plot, signal, measurement, at=at, level=level)


@mcp.tool()
def simulate(
    netlist: str,
    analysis: AnalysisSpec = "op",
    probes: list[str] | None = None,
    max_points: int = 40,
    check: bool = True,
    workdir: str | None = None,
) -> dict[str, Any]:
    """Simulate a SPICE netlist with ngspice and return a compact summary.

    analysis is "op" or a dict:
      {"type": "op"}
      {"type": "dc", "source": "V1", "start": 0, "stop": 5, "step": 0.1}
      {"type": "ac", "sweep": "dec", "points": 20, "fstart": 10, "fstop": "1meg"}
      {"type": "tran", "stop": "5m", "step": "1u"}   (step optional)
    or a raw card such as ".tran 1u 5m". Analysis lines inside the netlist are replaced.
    probes: node names ("out") or currents ("i(V1)"); default is every signal.
    max_points: rows in the thinned sample table. Returns a result_id for measure/export_csv.
    workdir: folder used to resolve relative .include/.lib paths.
    """
    result, issues = _run(netlist, analysis, workdir, check)
    summary = meas.summarize(result.plot, probes, max_points=max(2, min(max_points, 500)))
    rid = _store(result.plot, result.analysis, netlist)
    _probes[rid] = probes
    out: dict[str, Any] = {"result_id": rid, "analysis_card": "." + result.analysis, **summary}
    notes = [i for i in issues if i["severity"] != "info"]
    if notes:
        out["netlist_issues"] = notes
    if result.warnings:
        out["simulator_warnings"] = result.warnings
    return out


@mcp.tool()
def measure(
    result_id: str,
    signal: str,
    measurement: str,
    at: str | float | None = None,
    level: str | float | None = None,
    edge: Literal["rise", "fall", "either"] = "either",
    nth: int = 1,
    start: str | float | None = None,
    stop: str | float | None = None,
    tolerance: float = 0.02,
) -> dict[str, Any]:
    """Measure a signal in a stored simulation result.

    measurement: max, min, peak_to_peak, average, rms, value_at (at=x), cross
    (level=, edge=, nth=), rise_time, fall_time, frequency, overshoot,
    settling_time (tolerance=0.02); AC only: gain_db_at (at=freq), phase_at,
    bandwidth_3db, unity_gain_frequency, phase_margin.
    start/stop limit the window (time, frequency or sweep value).
    """
    return meas.measure(
        _get(result_id),
        signal,
        measurement,
        at=at,
        level=level,
        edge=edge,
        nth=nth,
        start=start,
        stop=stop,
        tolerance=tolerance,
    )


def _value_index(el: nl.Element) -> int:
    """Index in ``el.rest`` of the token holding the element's value."""
    for i, tok in enumerate(el.rest):
        if "=" in tok or tok.upper() == "DC":
            continue
        return i
    raise ValueError(f"{el.name} has no value to change")


def _set_param(net: nl.Netlist, name: str, value: str) -> bool:
    pat = re.compile(rf"(?i)(\b{re.escape(name)}\s*=\s*)(\{{[^}}]*\}}|'[^']*'|\S+)")
    for i, line in enumerate(net.directives):
        if line.lower().startswith(".param") and pat.search(line):
            net.directives[i] = pat.sub(lambda m: m.group(1) + value, line, count=1)
            return True
    return False


@mcp.tool()
def sweep_parameter(
    netlist: str,
    element: str,
    values: list[str | float],
    analysis: AnalysisSpec,
    signal: str,
    measurement: str = "value",
    at: str | float | None = None,
    level: str | float | None = None,
) -> dict[str, Any]:
    """Re-run a simulation for each value of one component or .param and measure a signal each time.

    element: an R, C, L or source name ("C1", "V1"), or a .param name ("rload").
    Example: element="C1", values=["10n","100n","1u"], analysis={"type":"ac",...},
    signal="out", measurement="bandwidth_3db". For op analysis use measurement="value".
    Up to 50 values.
    """
    base = nl.parse(netlist)
    target = base.element(element)
    is_param = target is None
    if is_param:
        if not _set_param(copy.deepcopy(base), element, "0"):
            raise ValueError(f"no element or .param named {element!r} in the netlist")
    elif target.kind not in ("r", "c", "l", "v", "i"):
        raise ValueError(
            f"{target.name} is a {nl.ELEMENT_NAMES.get(target.kind, target.kind)}; "
            "sweep R, C, L, V or I values, or put the value in a .param"
        )
    rows = []
    for value in values[:50]:
        net = copy.deepcopy(base)
        if is_param:
            _set_param(net, element, str(value))
        else:
            el = net.element(element)
            el.rest[_value_index(el)] = str(value)
        try:
            result, _ = _run(net, analysis, None, check=False)
            m = _measure_result(result.plot, signal, measurement, at, level)
            rows.append({"value": str(value), "result": m.get("value"), "readable": m.get("readable")})
        except Exception as exc:  # keep the sweep going
            rows.append({"value": str(value), "error": str(exc).splitlines()[0]})
    return {"element": element if is_param else target.name, "signal": signal, "measurement": measurement, "rows": rows}


@mcp.tool()
def monte_carlo(
    netlist: str,
    analysis: AnalysisSpec,
    signal: str,
    measurement: str = "value",
    tolerances: dict[str, float] | None = None,
    runs: int = 50,
    distribution: Literal["uniform", "gaussian"] = "gaussian",
    spec_min: float | None = None,
    spec_max: float | None = None,
    at: str | float | None = None,
    level: str | float | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Component-tolerance (Monte Carlo) analysis: how much does a result spread with real parts?

    tolerances maps an element name or a type letter to a fractional tolerance, e.g.
    {"R": 0.05, "C": 0.1, "R1": 0.01}; names win over letters. Default: R 5 %, C 10 %, L 10 %.
    gaussian treats the tolerance as 3 sigma; uniform spreads values evenly within it.
    Gives nominal, mean, standard deviation, min/max, 5th/95th percentiles and, with
    spec_min/spec_max, the yield. Up to 200 runs.
    """
    base = nl.parse(netlist)
    tol = {k.lower(): float(v) for k, v in (tolerances or {"R": 0.05, "C": 0.10, "L": 0.10}).items()}
    nominal_vals: dict[str, float] = {}
    for el in base.elements:
        t = tol.get(el.name.lower(), tol.get(el.kind))
        if t is None or el.kind not in ("r", "c", "l"):
            continue
        try:
            nominal_vals[el.name] = parse_value(el.rest[_value_index(el)])
        except (ValueError, IndexError):
            continue  # expressions such as {rval} are left alone
    if not nominal_vals:
        raise ValueError("no R/C/L element with a numeric value matches the tolerances")

    def run_once(net: nl.Netlist) -> float | None:
        result, _ = _run(net, analysis, None, check=False)
        v = _measure_result(result.plot, signal, measurement, at, level).get("value")
        return float(v) if isinstance(v, (int, float)) else None

    nominal = run_once(base)
    rng = random.Random(seed)
    samples: list[float] = []
    failed = 0
    worst: list[tuple[float, dict[str, str]]] = []
    for _ in range(max(1, min(runs, 200))):
        net = copy.deepcopy(base)
        picked: dict[str, str] = {}
        for name, nom in nominal_vals.items():
            t = tol.get(name.lower(), tol.get(name[0].lower(), 0.0))
            if distribution == "uniform":
                f = rng.uniform(-t, t)
            else:
                f = max(-t, min(t, rng.gauss(0.0, t / 3)))
            el = net.element(name)
            new = format_value(nom * (1 + f), 6)
            el.rest[_value_index(el)] = new
            picked[name] = new
        try:
            v = run_once(net)
        except Exception:
            v = None
        if v is None:
            failed += 1
            continue
        samples.append(v)
        if nominal is not None:
            worst.append((abs(v - nominal), {"result": format_value(v, 5), **picked}))
    if not samples:
        raise RuntimeError("every Monte Carlo run failed; check the measurement on a single simulate first")
    samples.sort()
    n = len(samples)
    mean = sum(samples) / n
    std = math.sqrt(sum((x - mean) ** 2 for x in samples) / (n - 1)) if n > 1 else 0.0

    def pct(p: float) -> float:
        k = (n - 1) * p
        lo, hi = math.floor(k), math.ceil(k)
        return samples[lo] + (samples[hi] - samples[lo]) * (k - lo)

    out: dict[str, Any] = {
        "signal": signal,
        "measurement": measurement,
        "runs": n,
        "failed_runs": failed,
        "varied": {k: tol.get(k.lower(), tol.get(k[0].lower())) for k in nominal_vals},
        "distribution": distribution + (" (tolerance = 3 sigma)" if distribution == "gaussian" else ""),
        "nominal": nominal,
        "mean": mean,
        "std": std,
        "min": samples[0],
        "max": samples[-1],
        "p5": pct(0.05),
        "p95": pct(0.95),
        "spread_percent": (samples[-1] - samples[0]) / abs(nominal) * 100 if nominal else None,
    }
    if spec_min is not None or spec_max is not None:
        ok = sum(1 for x in samples if (spec_min is None or x >= spec_min) and (spec_max is None or x <= spec_max))
        out["yield_percent"] = ok / n * 100
        out["spec"] = {"min": spec_min, "max": spec_max}
    out["worst_cases"] = [w[1] for w in sorted(worst, key=lambda w: -w[0])[:3]]
    return out


@mcp.tool(structured_output=False)
def plot(
    result_id: str,
    probes: list[str] | None = None,
    title: str | None = None,
    path: str | None = None,
) -> list[Any]:
    """Draw a stored result as an image: waveforms for tran/dc, a Bode plot (gain + phase,
    with -3 dB markers) for ac. Optionally also saves it to path (.png or .svg).
    Needs matplotlib (pip install 'multisim-spice-mcp[plot]')."""
    from . import plotting

    data = _get(result_id)
    title = title or nl.parse(_results[result_id][2]).title or None
    probes = probes or _probes.get(result_id)
    png = plotting.render(data, probes, title, "png")
    out: list[Any] = []
    if path:
        p = Path(path).expanduser().resolve()
        fmt = "svg" if p.suffix.lower() == ".svg" else "png"
        if p.suffix.lower() not in (".png", ".svg"):
            p = p.with_suffix(".png")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(png if fmt == "png" else plotting.render(data, probes, title, "svg"))
        out.append(f"saved {p}")
    out.append(Image(data=png, format="png"))
    return out


@mcp.tool()
def export_csv(result_id: str, path: str | None = None, probes: list[str] | None = None) -> dict[str, Any]:
    """Export a stored result as CSV (all points). Writes to path if given, else returns the text.

    AC results get magnitude (dB) and phase (deg) columns per signal.
    """
    plot = _get(result_id)
    vectors = meas.select(plot, probes)
    buf = io.StringIO()
    w = csv.writer(buf)
    if meas.is_single_point(plot):
        w.writerow(["signal", "value"])
        for v in vectors:
            w.writerow([v.name, v.values[0]])
    else:
        scale = plot.scale
        header = [scale.name]
        cols: list[list[Any]] = [[abs(x) if isinstance(x, complex) else x for x in scale.values]]
        for v in vectors:
            if plot.complex:
                header += [f"{v.name} dB", f"{v.name} deg"]
                cols.append([meas._db(z) for z in v.values])
                cols.append([meas._deg(z) for z in v.values])
            else:
                header.append(v.name)
                cols.append(list(v.values))
        w.writerow(header)
        for row in zip(*cols, strict=True):
            w.writerow(row)
    text = buf.getvalue()
    if path:
        p = Path(path).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return {"written": str(p), "rows": text.count("\n") - 1}
    return {"csv": text if len(text) < 200_000 else text[:200_000], "truncated": len(text) >= 200_000}


# ----------------------------------------------------------------------
# Multisim interoperability
# ----------------------------------------------------------------------


@mcp.tool()
def to_multisim(netlist: str, path: str | None = None) -> dict[str, Any]:
    """Prepare a SPICE netlist for NI Multisim.

    Returns text for Multisim's Arbitrary SPICE Block plus a complete .cir file,
    with step-by-step instructions. If path is given, the .cir file is written there.
    """
    net = nl.parse(netlist)
    out = ms.to_multisim(net)
    out["issues"] = _issues(net)
    if path:
        p = Path(path).expanduser().resolve()
        if p.suffix.lower() not in (".cir", ".net", ".sp", ".spice", ".txt"):
            p = p.with_suffix(".cir")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out["cir_file"], encoding="utf-8")
        out["written"] = str(p)
    return out


@mcp.tool()
def from_multisim(netlist: str) -> dict[str, Any]:
    """Convert a netlist exported from (or written for) Multisim into clean SPICE.

    Fixes values such as 4.7kΩ, 10µF and 1MΩ (which SPICE would read as 1 milliohm),
    maps GND to node 0 and drops .control blocks. Returns the netlist and a list of changes.
    """
    out = ms.from_multisim(netlist)
    out["issues"] = _issues(nl.parse(out["netlist"]))
    return out


@mcp.tool()
def convert_value(value: str) -> dict[str, Any]:
    """Read a component value written in SPICE or Multisim style (e.g. '4.7kΩ', '1MEG', '1M', '10µF')."""
    from .units import format_si, parse_value

    v = parse_value(value)
    return {"value": v, "spice": format_value(v, 6), "readable": format_si(v)}


def _register_com_tools() -> None:
    """Multisim Automation API tools (Windows + licensed Multisim)."""

    def com() -> ms.MultisimCOM:
        global _com
        if _com is None:
            _com = ms.MultisimCOM()
        return _com

    @mcp.tool()
    def multisim_open(path: str) -> dict[str, Any]:
        """[Windows, experimental] Open a .ms14/.ms13 design in Multisim and list its components."""
        return com().open(path)

    @mcp.tool()
    def multisim_components() -> list[str]:
        """[Windows, experimental] List component reference designators in the open design."""
        return com().components()

    @mcp.tool()
    def multisim_get_value(refdes: str) -> dict[str, Any]:
        """[Windows, experimental] Read a resistor/capacitor/inductor value from the open design."""
        v = com().get_value(refdes)
        return {"refdes": refdes, "value": v, "spice": format_value(v, 6)}

    @mcp.tool()
    def multisim_set_value(refdes: str, value: str) -> dict[str, Any]:
        """[Windows, experimental] Change a resistor/capacitor/inductor value in the open design."""
        v = com().set_value(refdes, value)
        return {"refdes": refdes, "value": v, "spice": format_value(v, 6)}

    @mcp.tool()
    def multisim_export_netlist(
        simulate_with: AnalysisSpec | None = None, probes: list[str] | None = None
    ) -> dict[str, Any]:
        """[Windows, experimental] Get the open design's SPICE netlist from Multisim, cleaned for ngspice.

        If simulate_with is given (e.g. {"type": "op"}), the netlist is also simulated with ngspice.
        """
        raw = com().netlist()
        cleaned = ms.from_multisim(raw)
        out: dict[str, Any] = {"netlist": cleaned["netlist"], "changes": cleaned["changes"]}
        if simulate_with is not None:
            out["simulation"] = simulate(cleaned["netlist"], simulate_with, probes, check=False)
        return out

    @mcp.tool()
    def multisim_save(path: str | None = None) -> dict[str, Any]:
        """[Windows, experimental] Save the open design (optionally to a new path)."""
        return {"saved": com().save(path)}


if os.name == "nt" or os.environ.get("MULTISIM_SPICE_COM") == "1":
    _register_com_tools()


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="multisim-spice-mcp", description=__doc__)
    parser.add_argument("--transport", choices=["stdio", "sse", "streamable-http"], default="stdio")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    mcp.run(transport=args.transport)
