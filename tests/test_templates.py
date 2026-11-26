import math

import pytest

from multisim_spice_mcp import netlist as nl
from multisim_spice_mcp import templates
from multisim_spice_mcp.server import measure, simulate


def test_every_template_is_valid():
    for name in templates.TEMPLATES:
        r = templates.render(name)
        issues = nl.validate(nl.parse(r["netlist"]))
        assert not [i for i in issues if i.severity in ("error", "warning")], (name, issues)
        assert "{" not in r["netlist"], name


def test_parameter_override_and_errors():
    r = templates.render("voltage_divider", {"r2": "10k"})
    assert "R2 out 0 10k" in r["netlist"]
    assert r["hand_calculation"]["vout"] == "6 V"
    with pytest.raises(KeyError):
        templates.render("voltage_divider", {"r9": "1"})
    with pytest.raises(KeyError):
        templates.render("does_not_exist")


@pytest.mark.ngspice
@pytest.mark.parametrize("name", list(templates.TEMPLATES))
def test_every_template_simulates(name):
    r = templates.render(name)
    out = simulate(r["netlist"], r["suggested_analysis"], r["suggested_probes"])
    assert out["result_id"].startswith("sim")


@pytest.mark.ngspice
def test_simulation_matches_theory():
    r = templates.render("voltage_divider")
    assert simulate(r["netlist"])["node_voltages"]["out"] == pytest.approx(4.0)

    r = templates.render("rc_lowpass", {"r": "1k", "c": "100n"})
    out = simulate(r["netlist"], {"type": "ac", "fstart": 10, "fstop": "1meg", "points": 50}, ["out"])
    fc = 1 / (2 * math.pi * 1e3 * 100e-9)
    assert out["signals"]["out"]["upper_3db_frequency"] == pytest.approx(fc, rel=0.002)
    assert measure(out["result_id"], "out", "phase_at", at=fc)["value"] == pytest.approx(-45, abs=0.5)

    r = templates.render("rlc_series")
    out = simulate(r["netlist"], {"type": "ac", "fstart": 1000, "fstop": "30k", "points": 200}, ["out"])
    peak = measure(out["result_id"], "out", "max")
    assert peak["at"] == pytest.approx(1 / (2 * math.pi * math.sqrt(10e-3 * 100e-9)), rel=0.02)

    r = templates.render("rc_step_response")
    out = simulate(r["netlist"], r["suggested_analysis"], ["out"])
    assert measure(out["result_id"], "out", "value_at", at="0.1")["value"] == pytest.approx(
        5 * (1 - math.exp(-1)), rel=0.01
    )

    r = templates.render("inverting_amplifier")
    out = simulate(r["netlist"], {"type": "tran", "stop": "2m"}, ["out"])
    # gain -10: 0.1 V sine in -> 1 V negative peak at a quarter period
    assert measure(out["result_id"], "out", "value_at", at="0.25m")["value"] == pytest.approx(-1.0, rel=0.01)

    r = templates.render("rc_astable_comparator")
    out = simulate(r["netlist"], r["suggested_analysis"], ["out"])
    f = measure(out["result_id"], "out", "frequency", start="5m")["value"]
    assert f == pytest.approx(1 / (2 * 10e3 * 100e-9 * math.log(3)), rel=0.05)
