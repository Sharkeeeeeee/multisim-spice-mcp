"""Waveform and Bode plot images (needs the optional matplotlib dependency)."""

from __future__ import annotations

import io

from . import measure as meas
from .rawfile import Plot


class PlotUnavailable(RuntimeError):
    pass


def render(plot: Plot, probes: list[str] | None = None, title: str | None = None, fmt: str = "png") -> bytes:
    """Draw a transient/DC waveform or an AC Bode plot and return the image bytes."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise PlotUnavailable(
            "plotting needs matplotlib: pip install 'multisim-spice-mcp[plot]' (or pip install matplotlib)"
        ) from exc
    if meas.is_single_point(plot):
        raise ValueError("this analysis has one value per signal; there is nothing to plot (use simulate's summary)")

    vectors = meas.select(plot, probes)
    if not probes:  # default: node voltages only; currents are usually on another scale
        volts = [v for v in vectors if v.kind == "voltage"]
        vectors = volts or vectors
    vectors = vectors[:8]
    xs = [abs(x) if isinstance(x, complex) else float(x) for x in plot.scale.values]
    heading = title or plot.title or plot.plotname
    if plot.complex:
        fig, (ax_mag, ax_ph) = plt.subplots(2, 1, figsize=(8, 6), sharex=True, constrained_layout=True)
        for v in vectors:
            db = [meas._db(z) for z in v.values]
            ph = meas._unwrap([meas._deg(z) for z in v.values])
            line = ax_mag.semilogx(xs, db, label=meas._short(v.name))[0]
            ax_ph.semilogx(xs, ph, color=line.get_color())
            low, high = meas._band_edges(xs, db)
            for edge, side in ((low, "left"), (high, "right")):
                if edge is not None:
                    ax_mag.axvline(edge, color=line.get_color(), linestyle=":", linewidth=1)
                    ax_mag.annotate(
                        f"-3 dB\n{meas.format_si(edge, 'Hz')}",
                        (edge, max(db) - meas.HALF_POWER_DB),
                        textcoords="offset points",
                        xytext=(-6 if side == "left" else 6, -28),
                        ha="right" if side == "left" else "left",
                        fontsize=8,
                        color=line.get_color(),
                    )
        ax_mag.set_ylabel("Gain (dB)")
        ax_ph.set_ylabel("Phase (°)")
        ax_ph.set_xlabel("Frequency (Hz)")
        ax_mag.set_title(heading)
        for ax in (ax_mag, ax_ph):
            ax.grid(True, which="both", alpha=0.3)
        ax_mag.legend(loc="best", fontsize=8)
    else:
        fig, ax = plt.subplots(figsize=(8, 4.5), constrained_layout=True)
        scale_name = meas._short(plot.scale.name)
        x_unit = meas._UNIT.get(plot.scale.kind, "")
        factor, prefix = _engineering_scale(max(abs(x) for x in xs) if xs else 1.0)
        volts = [v for v in vectors if v.kind != "current"]
        amps = [v for v in vectors if v.kind == "current"]
        xs_scaled = [x / factor for x in xs]
        ax_i = ax.twinx() if volts and amps else ax
        colors = iter(plt.rcParams["axes.prop_cycle"].by_key()["color"] * 2)
        handles = []
        for v in volts:
            handles += ax.plot(xs_scaled, [float(y) for y in v.values], color=next(colors), label=meas._short(v.name))
        for v in amps:
            handles += ax_i.plot(
                xs_scaled, [float(y) for y in v.values], color=next(colors), linestyle="--", label=meas._short(v.name)
            )
        if volts:
            ax.set_ylabel("Voltage (V)")
        if amps:
            ax_i.set_ylabel("Current (A)")
        ax.set_xlabel(f"{scale_name} ({prefix}{x_unit})" if x_unit else scale_name)
        ax.set_title(heading)
        ax.grid(True, alpha=0.3)
        ax.legend(handles=handles, loc="best", fontsize=8)
    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=110)
    plt.close(fig)
    return buf.getvalue()


def _engineering_scale(peak: float) -> tuple[float, str]:
    for factor, prefix in ((1e-9, "n"), (1e-6, "µ"), (1e-3, "m")):
        if peak < factor * 1000:
            return factor, prefix
    return 1.0, ""
