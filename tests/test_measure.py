import math

import pytest

from multisim_spice_mcp import measure as m
from multisim_spice_mcp.rawfile import Plot, Vector


def tran(ys, dt=1.0):
    xs = [i * dt for i in range(len(ys))]
    return Plot("t", "Transient Analysis", False, [Vector("time", "time", xs), Vector("v(out)", "voltage", ys)])


def sine(n=2001, cycles=5, amp=1.0):
    return [amp * math.sin(2 * math.pi * cycles * i / (n - 1)) for i in range(n)]


def test_basic_stats():
    plot = tran(sine(), dt=1e-3 / 2000)
    assert m.measure(plot, "out", "max")["value"] == pytest.approx(1, abs=1e-3)
    assert m.measure(plot, "out", "peak_to_peak")["value"] == pytest.approx(2, abs=1e-3)
    assert m.measure(plot, "out", "rms")["value"] == pytest.approx(1 / math.sqrt(2), rel=1e-3)
    assert m.measure(plot, "out", "average")["value"] == pytest.approx(0, abs=1e-6)
    assert m.measure(plot, "out", "frequency")["value"] == pytest.approx(5000, rel=1e-3)


def test_value_at_and_cross():
    plot = tran([0, 1, 2, 3, 4])
    assert m.measure(plot, "out", "value_at", at=2.5)["value"] == 2.5
    assert m.measure(plot, "out", "cross", level=1.5, edge="rise")["value"] == 1.5
    assert m.measure(plot, "out", "cross", level=1.5, edge="fall")["value"] is None


def test_rise_time_overshoot_settling():
    tau = 1.0
    xs = [i * 0.01 for i in range(1001)]
    ys = [1 - math.exp(-x / tau) for x in xs]
    plot = Plot("t", "Transient Analysis", False, [Vector("time", "time", xs), Vector("v(out)", "voltage", ys)])
    # 10-90 % rise of an RC step is tau*ln(9)
    assert m.measure(plot, "out", "rise_time")["value"] == pytest.approx(math.log(9), rel=0.02)
    assert m.measure(plot, "out", "overshoot")["value"] == pytest.approx(0, abs=1e-9)
    st = m.measure(plot, "out", "settling_time", tolerance=0.05)["value"]
    assert 2.5 < st < 3.2  # ~ 3 tau for 5 %


def test_window():
    plot = tran([0, 10, 0, 0, 5, 0])
    assert m.measure(plot, "out", "max", start=3)["value"] == 5


def lowpass(fc=1000.0):
    fs = [10 ** (k / 20) for k in range(0, 121)]  # 1 Hz .. 1 MHz
    zs = [1 / complex(1, f / fc) for f in fs]
    return Plot("ac", "AC Analysis", True, [Vector("frequency", "frequency", fs), Vector("v(out)", "voltage", zs)])


def test_ac_measurements():
    plot = lowpass()
    bw = m.measure(plot, "out", "bandwidth_3db")
    assert bw["value"] == pytest.approx(1000, rel=0.01)
    assert m.measure(plot, "out", "gain_db_at", at="1k")["value"] == pytest.approx(-3.01, abs=0.02)
    assert m.measure(plot, "out", "phase_at", at=1000)["value"] == pytest.approx(-45, abs=0.5)


def test_unity_gain_and_phase_margin():
    # integrator-like loop gain: 1e3/(jf) crosses 0 dB at 1 kHz with -90 deg
    fs = [10 ** (k / 20) for k in range(0, 121)]
    zs = [1e3 / complex(0, f) for f in fs]
    plot = Plot("ac", "AC Analysis", True, [Vector("frequency", "frequency", fs), Vector("v(out)", "voltage", zs)])
    assert m.measure(plot, "out", "unity_gain_frequency")["value"] == pytest.approx(1000, rel=0.01)
    assert m.measure(plot, "out", "phase_margin")["value"] == pytest.approx(90, abs=0.5)


def test_summary_ac_band_edges():
    s = m.summarize(lowpass(), max_points=10)
    out = s["signals"]["out"]
    assert out["lower_3db_frequency"] is None
    assert out["upper_3db_frequency"] == pytest.approx(1000, rel=0.01)
    assert len(s["samples"]["frequency"]) == 10


def test_summary_thins_table():
    s = m.summarize(tran(sine()), max_points=25)
    assert len(s["samples"]["time"]) == 25
    assert s["signals"]["out"]["unit"] == "V"


def test_errors():
    plot = tran([0, 1])
    with pytest.raises(KeyError):
        m.measure(plot, "nope", "max")
    with pytest.raises(ValueError):
        m.measure(plot, "out", "wat")
    with pytest.raises(ValueError):
        m.measure(plot, "out", "value_at")
    with pytest.raises(ValueError):
        m.measure(plot, "out", "gain_db_at", at=1)
