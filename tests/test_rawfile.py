from multisim_spice_mcp.rawfile import parse_raw

REAL = """Title: test
Date: today
Plotname: Transient Analysis
Flags: real
No. Variables: 3
No. Points: 2
Variables:
\t0\ttime\ttime
\t1\tv(out)\tvoltage
\t2\ti(v1)\tcurrent
Values:
 0\t0.000000e+00
\t1.0
\t-1e-3

 1\t1.000000e-03
\t2.0
\t-2e-3

"""

COMPLEX = """Title: ac
Plotname: AC Analysis
Flags: complex
No. Variables: 2
No. Points: 2
Variables:
\t0\tfrequency\tfrequency grid=3
\t1\tv(out)\tvoltage
Values:
 0\t1.0e+01,0.0e+00
\t1.0e+00,-1.0e+00
 1\t1.0e+02,0.0e+00
\t5.0e-01,0.0e+00
"""


def test_real_plot():
    (plot,) = parse_raw(REAL)
    assert plot.plotname == "Transient Analysis"
    assert not plot.complex
    assert [v.name for v in plot.vectors] == ["time", "v(out)", "i(v1)"]
    assert plot.scale.values == [0.0, 1e-3]
    assert plot.get("out").values == [1.0, 2.0]
    assert plot.get("V(OUT)").values == [1.0, 2.0]
    assert plot.get("i(V1)").values == [-1e-3, -2e-3]
    assert plot.get("v1#branch").values == [-1e-3, -2e-3]
    assert plot.get("nope") is None


def test_complex_plot():
    (plot,) = parse_raw(COMPLEX)
    assert plot.complex
    assert plot.get("out").values == [complex(1, -1), complex(0.5, 0)]


def test_multiple_plots():
    plots = parse_raw(REAL + COMPLEX)
    assert [p.plotname for p in plots] == ["Transient Analysis", "AC Analysis"]
