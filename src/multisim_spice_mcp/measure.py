"""Measurements and compact summaries of simulation results.

Language models do badly with thousands of raw samples, so results are
returned as a few numbers per signal plus an evenly thinned table, and the
:func:`measure` function answers the usual lab questions (peak, RMS, rise
time, -3 dB bandwidth, ...) exactly.
"""

from __future__ import annotations

import cmath
import math
from typing import Any

from .rawfile import Plot, Vector
from .units import format_si, parse_value

# "-3 dB" points are the half-power points: 10*log10(2) = 3.0103 dB.
HALF_POWER_DB = 10 * math.log10(2)

_UNIT = {"voltage": "V", "current": "A", "time": "s", "frequency": "Hz"}


def _unit(vec: Vector) -> str:
    return _UNIT.get(vec.kind, "")


def _short(name: str) -> str:
    """``v(out) -> out``; keep currents as ``i(v1)``."""
    n = name.lower()
    if n.startswith("v(") and n.endswith(")"):
        return n[2:-1]
    return n


def _db(z: complex) -> float:
    mag = abs(z)
    return 20 * math.log10(mag) if mag > 0 else -400.0


def _deg(z: complex) -> float:
    return math.degrees(cmath.phase(z))


def _unwrap(deg: list[float]) -> list[float]:
    out: list[float] = []
    offset = 0.0
    for i, d in enumerate(deg):
        if i:
            diff = d + offset - out[-1]
            if diff > 180:
                offset -= 360
            elif diff < -180:
                offset += 360
        out.append(d + offset)
    return out


def _interp(xs: list[float], ys: list[float], x: float, log_x: bool = False) -> float:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    lo, hi = 0, len(xs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xs[mid] <= x:
            lo = mid
        else:
            hi = mid
    x0, x1 = xs[lo], xs[hi]
    if log_x and x0 > 0 and x1 > 0 and x > 0:
        t = (math.log10(x) - math.log10(x0)) / (math.log10(x1) - math.log10(x0))
    else:
        t = 0.0 if x1 == x0 else (x - x0) / (x1 - x0)
    return ys[lo] + t * (ys[hi] - ys[lo])


def _crossings(
    xs: list[float], ys: list[float], level: float, edge: str = "either", log_x: bool = False
) -> list[float]:
    out = []
    for i in range(1, len(ys)):
        a, b = ys[i - 1] - level, ys[i] - level
        rising = a < 0 <= b
        falling = a > 0 >= b
        if (rising and edge in ("rise", "either")) or (falling and edge in ("fall", "either")):
            t = a / (a - b) if a != b else 0.0
            if log_x and xs[i - 1] > 0 and xs[i] > 0:
                lx = math.log10(xs[i - 1]) + t * (math.log10(xs[i]) - math.log10(xs[i - 1]))
                out.append(10**lx)
            else:
                out.append(xs[i - 1] + t * (xs[i] - xs[i - 1]))
    return out


def _band_edges(xs: list[float], db: list[float]) -> tuple[float | None, float | None]:
    """-3 dB points around the peak: (lower, upper). None when not crossed."""
    peak = max(range(len(db)), key=db.__getitem__)
    level = db[peak] - HALF_POWER_DB
    lower = upper = None
    for i in range(peak, 0, -1):
        if db[i - 1] < level <= db[i]:
            c = _crossings(xs[i - 1 : i + 1], db[i - 1 : i + 1], level, "either", log_x=True)
            lower = c[0] if c else xs[i]
            break
    for i in range(peak, len(db) - 1):
        if db[i + 1] < level <= db[i]:
            c = _crossings(xs[i : i + 2], db[i : i + 2], level, "either", log_x=True)
            upper = c[0] if c else xs[i]
            break
    return lower, upper


def _trapz_mean(xs: list[float], ys: list[float], square: bool = False) -> float:
    if len(xs) < 2 or xs[-1] == xs[0]:
        vals = [y * y for y in ys] if square else ys
        return sum(vals) / len(vals)
    area = 0.0
    for i in range(1, len(xs)):
        a, b = ys[i - 1], ys[i]
        if square:
            # exact integral of a linear segment squared
            seg = (a * a + a * b + b * b) / 3
        else:
            seg = (a + b) / 2
        area += seg * (xs[i] - xs[i - 1])
    return area / (xs[-1] - xs[0])


def _thin(n: int, max_points: int) -> list[int]:
    if n <= max_points:
        return list(range(n))
    step = (n - 1) / (max_points - 1)
    return sorted({round(i * step) for i in range(max_points)})


# ----------------------------------------------------------------------
# Summaries
# ----------------------------------------------------------------------


def is_single_point(plot: Plot) -> bool:
    """Operating point, transfer function and integrated noise have one value per signal."""
    return plot.plotname.lower().startswith(("operating", "transfer function", "integrated noise"))


def select(plot: Plot, probes: list[str] | None) -> list[Vector]:
    """Vectors to report: the requested probes, or every signal."""
    signals = plot.vectors if is_single_point(plot) else plot.vectors[1:]
    if not probes:
        return signals
    out = []
    for name in probes:
        vec = plot.get(name)
        if vec is None:
            known = ", ".join(_short(v.name) for v in signals)
            raise KeyError(f"no signal {name!r}; available: {known}")
        out.append(vec)
    return out


def summarize(plot: Plot, probes: list[str] | None = None, max_points: int = 40) -> dict[str, Any]:
    name = plot.plotname.lower()
    vectors = select(plot, probes)
    if name.startswith("operating"):
        volts = {_short(v.name): v.values[0] for v in vectors if v.kind == "voltage"}
        amps = {_short(v.name): v.values[0] for v in vectors if v.kind == "current"}
        return {
            "analysis": "op",
            "node_voltages": volts,
            "branch_currents": amps,
            "readable": {
                **{k: format_si(v, "V") for k, v in volts.items()},
                **{k: format_si(v, "A") for k, v in amps.items()},
            },
        }

    if name.startswith(("transfer function", "integrated noise")):
        values = {
            _short(v.name): (abs(v.values[0]) if isinstance(v.values[0], complex) else v.values[0])
            for v in plot.vectors
        }
        out: dict[str, Any] = {"analysis": "tf" if name.startswith("transfer") else "noise", "values": values}
        if name.startswith("integrated"):
            out["note"] = "onoise_total / inoise_total are the RMS output / input-referred noise over the swept band"
        return out

    scale = plot.scale
    xs = [float(abs(x)) if isinstance(x, complex) else float(x) for x in scale.values]
    idx = _thin(len(xs), max(2, max_points))
    if plot.complex:  # AC
        signals: dict[str, Any] = {}
        table: dict[str, list[float]] = {"frequency": [xs[i] for i in idx]}
        for v in vectors:
            db = [_db(z) for z in v.values]
            ph = _unwrap([_deg(z) for z in v.values])
            peak = max(range(len(db)), key=db.__getitem__)
            low, high = _band_edges(xs, db)
            signals[_short(v.name)] = {
                "gain_db_start": round(db[0], 3),
                "gain_db_end": round(db[-1], 3),
                "peak_gain_db": round(db[peak], 3),
                "peak_frequency": xs[peak],
                "lower_3db_frequency": low,
                "upper_3db_frequency": high,
                "phase_deg_start": round(ph[0], 2),
                "phase_deg_end": round(ph[-1], 2),
            }
            table[f"{_short(v.name)} dB"] = [round(db[i], 3) for i in idx]
            table[f"{_short(v.name)} deg"] = [round(ph[i], 2) for i in idx]
        return {
            "analysis": "ac",
            "points": len(xs),
            "frequency_range": [xs[0], xs[-1]],
            "signals": signals,
            "samples": table,
            "note": "lower/upper_3db_frequency: where the gain is 3 dB below its peak (None if it stays within 3 dB on that side)",
        }

    is_tran = name.startswith("transient")
    signals = {}
    table = {_short(scale.name): [xs[i] for i in idx]}
    for v in vectors:
        ys = [float(y) for y in v.values]
        stats: dict[str, Any] = {
            "min": min(ys),
            "max": max(ys),
            "initial": ys[0],
            "final": ys[-1],
        }
        if is_tran:
            stats["average"] = _trapz_mean(xs, ys)
            stats["rms"] = math.sqrt(max(_trapz_mean(xs, ys, square=True), 0.0))
            stats["peak_to_peak"] = stats["max"] - stats["min"]
        stats["unit"] = _unit(v)
        signals[_short(v.name)] = stats
        table[_short(v.name)] = [ys[i] for i in idx]
    return {
        "analysis": "tran" if is_tran else "dc",
        "points": len(xs),
        "sweep": {"name": _short(scale.name), "from": xs[0], "to": xs[-1]},
        "signals": signals,
        "samples": table,
    }


# ----------------------------------------------------------------------
# Measurements
# ----------------------------------------------------------------------

MEASUREMENTS = {
    "max": "largest value (and where it occurs)",
    "min": "smallest value (and where it occurs)",
    "peak_to_peak": "max - min",
    "average": "time-weighted mean (tran) or plain mean",
    "rms": "root-mean-square over the window",
    "value_at": "value at x=at (time, frequency or sweep value)",
    "cross": "x where the signal crosses level (edge rise|fall|either, nth crossing)",
    "rise_time": "10%-90% rise time between the window's min and max",
    "fall_time": "90%-10% fall time between the window's min and max",
    "frequency": "signal frequency from mid-level rising crossings",
    "overshoot": "percent overshoot above the final value",
    "settling_time": "time after which the signal stays within tolerance (default 2%) of its final value",
    "gain_db_at": "AC: gain in dB at frequency at",
    "phase_at": "AC: phase in degrees at frequency at",
    "bandwidth_3db": "AC: -3 dB bandwidth around the gain peak (also returns the lower/upper -3 dB frequencies)",
    "unity_gain_frequency": "AC: frequency where gain crosses 0 dB",
    "phase_margin": "AC: 180 + phase at the unity-gain frequency (loop-gain signals)",
}


def measure(
    plot: Plot,
    signal: str,
    kind: str,
    *,
    at: Any = None,
    level: Any = None,
    edge: str = "either",
    nth: int = 1,
    start: Any = None,
    stop: Any = None,
    tolerance: float = 0.02,
) -> dict[str, Any]:
    kind = kind.lower()
    if kind not in MEASUREMENTS:
        raise ValueError(f"unknown measurement {kind!r}; choose from {', '.join(MEASUREMENTS)}")
    vec = plot.get(signal)
    if vec is None:
        known = ", ".join(_short(v.name) for v in plot.vectors[1:])
        raise KeyError(f"no signal {signal!r}; available: {known}")
    if is_single_point(plot):
        v0 = vec.values[0]
        v0 = abs(v0) if isinstance(v0, complex) else v0
        return _readable(
            {
                "signal": _short(vec.name),
                "measurement": "value",
                "value": v0,
                "unit": _unit(vec),
                "note": "this analysis has a single value per signal",
            },
            "",
        )
    xs_all = [abs(x) if isinstance(x, complex) else float(x) for x in plot.scale.values]
    ys_raw = list(vec.values)
    lo = parse_value(start) if start is not None else -math.inf
    hi = parse_value(stop) if stop is not None else math.inf
    keep = [i for i, x in enumerate(xs_all) if lo <= x <= hi]
    if len(keep) < 2:
        raise ValueError("the start/stop window contains fewer than 2 points")
    xs = [xs_all[i] for i in keep]
    unit_x = _UNIT.get(plot.scale.kind, "")
    res: dict[str, Any] = {"signal": _short(vec.name), "measurement": kind}

    if plot.complex:
        zs = [ys_raw[i] for i in keep]
        db = [_db(z) for z in zs]
        ph = _unwrap([_deg(z) for z in zs])
        if kind == "gain_db_at":
            f = parse_value(_need(at, "at"))
            res.update(value=_interp(xs, db, f, log_x=True), unit="dB", at=f)
        elif kind == "phase_at":
            f = parse_value(_need(at, "at"))
            res.update(value=_interp(xs, ph, f, log_x=True), unit="deg", at=f)
        elif kind == "bandwidth_3db":
            low, high = _band_edges(xs, db)
            if low is not None and high is not None:
                bw = high - low
            else:
                bw = high if high is not None else None
            res.update(
                value=bw,
                unit="Hz",
                peak_db=max(db),
                lower_3db_frequency=low,
                upper_3db_frequency=high,
                note="value is upper-lower for band-pass, upper for low-pass, None for high-pass (see lower_3db_frequency)",
            )
        elif kind in ("unity_gain_frequency", "phase_margin"):
            c = _crossings(xs, db, 0.0, "either", log_x=True)
            if not c:
                res.update(value=None, note="gain never crosses 0 dB in this range")
            elif kind == "unity_gain_frequency":
                res.update(value=c[0], unit="Hz")
            else:
                p = _interp(xs, ph, c[0], log_x=True)
                res.update(value=180 + p, unit="deg", unity_gain_frequency=c[0])
        elif kind in ("max", "min"):
            i = (max if kind == "max" else min)(range(len(db)), key=db.__getitem__)
            res.update(value=db[i], unit="dB", at=xs[i])
        else:
            raise ValueError(
                f"{kind} is not available for AC results; use gain_db_at, phase_at, bandwidth_3db, unity_gain_frequency or phase_margin"
            )
        return _readable(res, unit_x)

    ys = [float(ys_raw[i]) for i in keep]
    unit = _unit(vec)
    res["unit"] = unit
    if kind in ("max", "min"):
        i = (max if kind == "max" else min)(range(len(ys)), key=ys.__getitem__)
        res.update(value=ys[i], at=xs[i])
    elif kind == "peak_to_peak":
        res.update(value=max(ys) - min(ys))
    elif kind == "average":
        res.update(value=_trapz_mean(xs, ys))
    elif kind == "rms":
        res.update(value=math.sqrt(max(_trapz_mean(xs, ys, square=True), 0.0)))
    elif kind == "value_at":
        x = parse_value(_need(at, "at"))
        res.update(value=_interp(xs, ys, x), at=x)
    elif kind == "cross":
        lvl = parse_value(_need(level, "level"))
        c = _crossings(xs, ys, lvl, edge)
        res.update(value=c[nth - 1] if len(c) >= nth else None, unit=unit_x, crossings_found=len(c), level=lvl)
    elif kind in ("rise_time", "fall_time"):
        lo_v, hi_v = min(ys), max(ys)
        span = hi_v - lo_v
        if span == 0:
            res.update(value=None, note="signal is flat")
        else:
            e = "rise" if kind == "rise_time" else "fall"
            a = _crossings(xs, ys, lo_v + 0.1 * span if e == "rise" else hi_v - 0.1 * span, e)
            b = _crossings(xs, ys, lo_v + 0.9 * span if e == "rise" else hi_v - 0.9 * span, e)
            first = a[0] if a else None
            second = next((x for x in b if first is not None and x >= first), None)
            res.update(value=(second - first) if first is not None and second is not None else None, unit=unit_x)
    elif kind == "frequency":
        mid = (max(ys) + min(ys)) / 2
        c = _crossings(xs, ys, mid, "rise")
        if len(c) < 2:
            res.update(value=None, note="fewer than two rising edges in the window")
        else:
            period = (c[-1] - c[0]) / (len(c) - 1)
            res.update(value=1 / period, unit="Hz", period=period, cycles=len(c) - 1)
    elif kind == "overshoot":
        final, initial = ys[-1], ys[0]
        step = final - initial
        if step == 0:
            res.update(value=None, note="no net step in the window")
        else:
            peak = max(ys) if step > 0 else min(ys)
            res.update(value=max(0.0, (peak - final) / step * 100), unit="%", peak=peak, final=final)
    elif kind == "settling_time":
        final, initial = ys[-1], ys[0]
        band = abs(final - initial) * tolerance or abs(final) * tolerance or tolerance
        t = xs[0]
        for x, y in zip(xs, ys, strict=True):
            if abs(y - final) > band:
                t = x
        res.update(value=t - xs[0], unit=unit_x, tolerance=tolerance)
    else:
        raise ValueError(f"{kind} is only available for AC results")
    return _readable(res, unit_x)


def _need(value: Any, name: str) -> Any:
    if value is None:
        raise ValueError(f"this measurement needs '{name}'")
    return value


def _readable(res: dict[str, Any], unit_x: str) -> dict[str, Any]:
    v = res.get("value")
    if isinstance(v, (int, float)) and math.isfinite(v):
        unit = res.get("unit", "")
        res["readable"] = f"{v:.4g} {unit}".strip() if unit in ("dB", "deg", "%") else format_si(v, unit)
    if isinstance(res.get("at"), (int, float)):
        res["at_readable"] = format_si(res["at"], unit_x)
    return res
