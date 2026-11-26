"""Ready-made circuits that cover the usual electronics-lab exercises.

Every template is a plain SPICE netlist with ``{placeholders}`` and a
suggested analysis, so a model can start from a known-good circuit and only
change values. All parts use built-in SPICE primitives or inline ``.model``
cards, so the netlists simulate in ngspice and import into Multisim without
extra libraries.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .units import format_si, parse_value


@dataclass
class Template:
    name: str
    title: str
    description: str
    netlist: str
    defaults: dict[str, str]
    analysis: dict[str, Any]
    probes: list[str]
    theory: str = ""
    expected: dict[str, Any] = field(default_factory=dict)


# Generic small-signal models with textbook-like parameters. They are close
# to the real 1N4148 / 2N3904 / 1N4733A, but not vendor models.
_D_SIGNAL = ".model DSIG D(Is=2.52n Rs=0.568 N=1.752 Cjo=4p M=0.4 tt=20n Bv=100 Ibv=100u)"
_Q_NPN = (
    ".model QNPN NPN(Is=6.734f Xti=3 Eg=1.11 Vaf=74.03 Bf=416.4 Ne=1.259 Ise=6.734f "
    "Ikf=66.78m Xtb=1.5 Br=.7371 Nc=2 Isc=0 Ikr=0 Rc=1 Cjc=3.638p Mjc=.3085 Vjc=.75 "
    "Fc=.5 Cje=4.493p Mje=.2593 Vje=.75 Tr=239.5n Tf=301.2p Itf=.4 Vtf=4 Xtf=2 Rb=10)"
)
_D_ZENER = ".model DZ D(Is=1n Rs=2 N=1 Bv={vz} Ibv=10m Cjo=50p)"
_D_LED = ".model DLED D(Is=1e-19 N=1.6 Rs=2 Cjo=10p Bv=5 Ibv=10u)"

TEMPLATES: dict[str, Template] = {}


def _add(t: Template) -> None:
    TEMPLATES[t.name] = t


_add(
    Template(
        name="voltage_divider",
        title="Voltage divider",
        description="Two resistors dividing a DC source. Vout = Vin * R2 / (R1 + R2).",
        netlist="""Voltage divider
V1 in 0 DC {vin}
R1 in out {r1}
R2 out 0 {r2}
""",
        defaults={"vin": "12", "r1": "10k", "r2": "5k"},
        analysis={"type": "op"},
        probes=["in", "out"],
        theory="Vout = Vin*R2/(R1+R2)",
    )
)

_add(
    Template(
        name="rc_lowpass",
        title="RC low-pass filter",
        description="First-order RC low-pass filter. Cut-off fc = 1 / (2*pi*R*C).",
        netlist="""RC low-pass filter
V1 in 0 DC 0 AC 1 PULSE(0 {vin} 0 1u 1u {pw} {period})
R1 in out {r}
C1 out 0 {c}
""",
        defaults={"vin": "1", "r": "1k", "c": "100n", "pw": "5m", "period": "10m"},
        analysis={"type": "ac", "sweep": "dec", "points": 20, "fstart": "10", "fstop": "1meg"},
        probes=["out"],
        theory="fc = 1/(2*pi*R*C); gain at fc = -3.01 dB, phase -45 deg; time constant tau = R*C",
    )
)

_add(
    Template(
        name="rc_highpass",
        title="RC high-pass filter",
        description="First-order RC high-pass filter. Cut-off fc = 1 / (2*pi*R*C).",
        netlist="""RC high-pass filter
V1 in 0 DC 0 AC 1
C1 in out {c}
R1 out 0 {r}
""",
        defaults={"r": "1k", "c": "100n"},
        analysis={"type": "ac", "sweep": "dec", "points": 20, "fstart": "10", "fstop": "1meg"},
        probes=["out"],
        theory="fc = 1/(2*pi*R*C); gain at fc = -3.01 dB, phase +45 deg",
    )
)

_add(
    Template(
        name="rlc_series",
        title="Series RLC band-pass",
        description="Series RLC driven by an AC source, output across R. Resonance f0 = 1/(2*pi*sqrt(L*C)).",
        netlist="""Series RLC band-pass
V1 in 0 DC 0 AC 1
L1 in n1 {l}
C1 n1 out {c}
R1 out 0 {r}
""",
        defaults={"r": "100", "l": "10m", "c": "100n"},
        analysis={"type": "ac", "sweep": "dec", "points": 50, "fstart": "100", "fstop": "100k"},
        probes=["out"],
        theory="f0 = 1/(2*pi*sqrt(L*C)); Q = (1/R)*sqrt(L/C); bandwidth = f0/Q",
    )
)

_add(
    Template(
        name="rc_step_response",
        title="RC charging (step response)",
        description="Capacitor charging through a resistor from a step. Reaches 63.2% at t = R*C.",
        netlist="""RC step response
V1 in 0 PULSE(0 {vin} 0 1n 1n 1 2)
R1 in out {r}
C1 out 0 {c}
""",
        defaults={"vin": "5", "r": "10k", "c": "10u"},
        analysis={"type": "tran", "step": "0.5m", "stop": "0.5"},
        probes=["out"],
        theory="Vc(t) = Vin*(1 - exp(-t/RC))",
    )
)

_add(
    Template(
        name="inverting_amplifier",
        title="Inverting op-amp amplifier",
        description="Inverting amplifier with a single-pole op-amp macromodel (gain A0, GBW). Gain = -Rf/Rin.",
        netlist="""Inverting amplifier
V1 in 0 DC 0 AC 1 SIN(0 {vin} {fin})
Rin in inv {rin}
Rf inv out {rf}
* Op-amp macromodel: open-loop gain A0, pole at 1/(2*pi*Cp), GBW = A0/(2*pi*Cp)
Gop n1 0 inv 0 {a0}
Rp n1 0 1
Cp n1 0 {cp}
Eout out 0 n1 0 1
""",
        defaults={"vin": "0.1", "fin": "1k", "rin": "10k", "rf": "100k", "a0": "100k", "cp": "15.9m"},
        analysis={"type": "ac", "sweep": "dec", "points": 20, "fstart": "10", "fstop": "10meg"},
        probes=["out"],
        theory="Closed-loop gain = -Rf/Rin; bandwidth ~= GBW/(1+Rf/Rin); default GBW = A0/(2*pi*Cp) ~= 1 MHz",
    )
)

_add(
    Template(
        name="non_inverting_amplifier",
        title="Non-inverting op-amp amplifier",
        description="Non-inverting amplifier with a single-pole op-amp macromodel. Gain = 1 + Rf/Rg.",
        netlist="""Non-inverting amplifier
V1 in 0 DC 0 AC 1 SIN(0 {vin} {fin})
Rg inv 0 {rg}
Rf inv out {rf}
Gop n1 0 inv in {a0}
Rp n1 0 1
Cp n1 0 {cp}
Eout out 0 n1 0 1
""",
        defaults={"vin": "0.1", "fin": "1k", "rg": "10k", "rf": "90k", "a0": "100k", "cp": "15.9m"},
        analysis={"type": "ac", "sweep": "dec", "points": 20, "fstart": "10", "fstop": "10meg"},
        probes=["out"],
        theory="Closed-loop gain = 1 + Rf/Rg; bandwidth ~= GBW/(1+Rf/Rg)",
    )
)

_add(
    Template(
        name="half_wave_rectifier",
        title="Half-wave rectifier with filter capacitor",
        description="Diode half-wave rectifier with a smoothing capacitor and resistive load.",
        netlist=f"""Half-wave rectifier
V1 in 0 SIN(0 {{vpeak}} {{freq}})
D1 in out DSIG
C1 out 0 {{c}}
RL out 0 {{rl}}
{_D_SIGNAL}
""",
        defaults={"vpeak": "10", "freq": "60", "c": "100u", "rl": "1k"},
        analysis={"type": "tran", "step": "20u", "stop": "100m"},
        probes=["in", "out"],
        theory="Vout_peak ~= Vpeak - 0.7 V; ripple ~= Iload/(f*C)",
    )
)

_add(
    Template(
        name="full_wave_bridge_rectifier",
        title="Full-wave bridge rectifier",
        description="Four-diode bridge with smoothing capacitor. The source is floating, so the load is referenced to the bridge's negative node.",
        netlist=f"""Full-wave bridge rectifier
V1 a b SIN(0 {{vpeak}} {{freq}})
Rref b 0 100meg
D1 a out DSIG
D2 b out DSIG
D3 0 a DSIG
D4 0 b DSIG
C1 out 0 {{c}}
RL out 0 {{rl}}
{_D_SIGNAL}
""",
        defaults={"vpeak": "12", "freq": "60", "c": "470u", "rl": "1k"},
        analysis={"type": "tran", "step": "20u", "stop": "100m"},
        probes=["out"],
        theory="Vout_peak ~= Vpeak - 2*0.7 V; ripple ~= Iload/(2*f*C)",
    )
)

_add(
    Template(
        name="zener_regulator",
        title="Zener shunt regulator",
        description="Series resistor and Zener diode regulating a DC supply; sweep the input to see regulation.",
        netlist=f"""Zener regulator
V1 in 0 DC {{vin}}
Rs in out {{rs}}
DZ1 0 out DZ
RL out 0 {{rl}}
{_D_ZENER}
""",
        defaults={"vin": "12", "rs": "220", "rl": "1k", "vz": "5.1"},
        analysis={"type": "dc", "source": "V1", "start": "0", "stop": "15", "step": "0.1"},
        probes=["out"],
        theory="Vout ~= Vz once Vin*RL/(Rs+RL) > Vz",
    )
)

_add(
    Template(
        name="led_driver",
        title="LED with current-limiting resistor",
        description="LED in series with a resistor from a DC supply. R = (Vs - Vf) / I.",
        netlist=f"""LED driver
V1 vcc 0 DC {{vs}}
R1 vcc a {{r}}
D1 a 0 DLED
{_D_LED}
""",
        defaults={"vs": "5", "r": "150"},
        analysis={"type": "op"},
        probes=["a", "i(v1)"],
        theory="I = (Vs - Vf)/R; this red-LED model has Vf ~= 1.7 V at 20 mA",
    )
)

_add(
    Template(
        name="common_emitter",
        title="BJT common-emitter amplifier",
        description="Voltage-divider-biased NPN common-emitter stage with emitter bypass capacitor.",
        netlist=f"""Common-emitter amplifier
VCC vcc 0 DC {{vcc}}
Vs sig 0 DC 0 AC 1 SIN(0 {{vin}} {{fin}})
Cin sig b 10u
R1 vcc b {{r1}}
R2 b 0 {{r2}}
RC vcc c {{rc}}
RE e 0 {{re}}
CE e 0 100u
Cout c out 10u
RL out 0 {{rl}}
Q1 c b e QNPN
{_Q_NPN}
""",
        defaults={
            "vcc": "12",
            "vin": "10m",
            "fin": "1k",
            "r1": "47k",
            "r2": "10k",
            "rc": "4.7k",
            "re": "1k",
            "rl": "10k",
        },
        analysis={"type": "ac", "sweep": "dec", "points": 20, "fstart": "10", "fstop": "10meg"},
        probes=["out"],
        theory="Midband gain ~= -gm*(RC||RL), gm = Ic/25 mV",
    )
)

_add(
    Template(
        name="rc_astable_comparator",
        title="Op-amp relaxation oscillator",
        description="Schmitt-trigger relaxation oscillator using a behavioural comparator. f ~= 1/(2*R*C*ln(3)) for equal feedback resistors.",
        netlist="""Relaxation oscillator
B1 out 0 V={vsat}*tanh(1000*(V(p)-V(n)))
R1 out p {rfb}
R2 p 0 {rfb}
Rt out n {r}
Ct n 0 {c} IC=-1
""",
        defaults={"vsat": "5", "rfb": "10k", "r": "10k", "c": "100n"},
        analysis={"type": "tran", "step": "5u", "stop": "20m", "uic": True},
        probes=["out", "n"],
        theory="With R1 = R2, f = 1/(2*R*C*ln(3)) ~= 455 Hz for 10k/100n",
    )
)


def list_templates() -> list[dict[str, Any]]:
    return [
        {"name": t.name, "title": t.title, "description": t.description, "parameters": t.defaults}
        for t in TEMPLATES.values()
    ]


def render(name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    if name not in TEMPLATES:
        raise KeyError(f"unknown template {name!r}; choose from {', '.join(TEMPLATES)}")
    t = TEMPLATES[name]
    values = dict(t.defaults)
    for k, v in (params or {}).items():
        if k not in values:
            raise KeyError(f"template {name} has no parameter {k!r}; parameters: {', '.join(values)}")
        values[k] = str(v)
    text = t.netlist
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    out: dict[str, Any] = {
        "name": t.name,
        "netlist": text,
        "parameters": values,
        "suggested_analysis": t.analysis,
        "suggested_probes": t.probes,
        "theory": t.theory,
    }
    calc = _hand_calc(name, values)
    if calc:
        out["hand_calculation"] = calc
    return out


def _hand_calc(name: str, p: dict[str, str]) -> dict[str, str]:
    """Textbook numbers to compare the simulation against."""
    try:
        v = {k: parse_value(x) for k, x in p.items()}
    except Exception:  # pragma: no cover - user passed an expression
        return {}
    if name == "voltage_divider":
        return {"vout": format_si(v["vin"] * v["r2"] / (v["r1"] + v["r2"]), "V")}
    if name in ("rc_lowpass", "rc_highpass"):
        return {"cutoff": format_si(1 / (2 * math.pi * v["r"] * v["c"]), "Hz"), "tau": format_si(v["r"] * v["c"], "s")}
    if name == "rlc_series":
        f0 = 1 / (2 * math.pi * math.sqrt(v["l"] * v["c"]))
        q = math.sqrt(v["l"] / v["c"]) / v["r"]
        return {"resonance": format_si(f0, "Hz"), "Q": f"{q:.3g}", "bandwidth": format_si(f0 / q, "Hz")}
    if name == "rc_step_response":
        return {"tau": format_si(v["r"] * v["c"], "s"), "v_at_tau": format_si(v["vin"] * (1 - math.exp(-1)), "V")}
    if name == "inverting_amplifier":
        g = v["rf"] / v["rin"]
        gbw = v["a0"] / (2 * math.pi * v["cp"])
        return {"gain": f"-{g:.4g} V/V ({20 * math.log10(g):.2f} dB)", "bandwidth": format_si(gbw / (1 + g), "Hz")}
    if name == "non_inverting_amplifier":
        g = 1 + v["rf"] / v["rg"]
        gbw = v["a0"] / (2 * math.pi * v["cp"])
        return {"gain": f"{g:.4g} V/V ({20 * math.log10(g):.2f} dB)", "bandwidth": format_si(gbw / g, "Hz")}
    if name == "led_driver":
        return {"current_if_vf_1v7": format_si((v["vs"] - 1.7) / v["r"], "A")}
    if name == "half_wave_rectifier":
        vp = v["vpeak"] - 0.7
        return {"vout_peak": format_si(vp, "V"), "ripple_pp": format_si(vp / v["rl"] / (v["freq"] * v["c"]), "V")}
    if name == "full_wave_bridge_rectifier":
        vp = v["vpeak"] - 1.4
        return {"vout_peak": format_si(vp, "V"), "ripple_pp": format_si(vp / v["rl"] / (2 * v["freq"] * v["c"]), "V")}
    if name == "zener_regulator":
        return {
            "vout_regulated": format_si(v["vz"], "V"),
            "regulates_above_vin": format_si(v["vz"] * (v["rs"] + v["rl"]) / v["rl"], "V"),
        }
    if name == "rc_astable_comparator":
        return {"frequency": format_si(1 / (2 * v["r"] * v["c"] * math.log(3)), "Hz")}
    return {}
