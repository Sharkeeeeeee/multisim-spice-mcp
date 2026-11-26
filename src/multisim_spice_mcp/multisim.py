"""NI Multisim interoperability.

Two directions are covered:

* **SPICE -> Multisim.** Multisim's *Arbitrary SPICE Block* component accepts
  a pasted SPICE netlist and simulates it with Multisim's own engine.
  :func:`to_multisim` prepares a netlist for it (and as a plain ``.cir``).
* **Multisim -> SPICE.** Values typed in Multisim use symbols such as ``Ω``,
  ``µ`` and ``MΩ`` that SPICE misreads. :func:`from_multisim` turns a
  netlist exported from Multisim (or written in Multisim's style) into clean
  SPICE that ngspice runs.

On Windows with Multisim installed, :class:`MultisimCOM` drives Multisim
itself through NI's Automation API (``MultisimInterface.MultisimApp``).
This needs ``pywin32`` and a licensed Multisim, and is marked experimental:
the API has no published Python signatures, so the calls follow NI's member
list and community examples.
"""

from __future__ import annotations

import os
import re
from typing import Any

from .netlist import GROUND_NAMES, Netlist, parse
from .units import ValueError_, format_value, parse_value

_VALUE_KINDS = frozenset({"r", "c", "l"})
_NUMBER_TOKEN = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$", re.I)
_UNIT_TOKEN = re.compile(r"^((meg|[tgkmunpfµμ])(Ω|ohms?|f|h)?|Ω|ohms?)$", re.I)


def _normalise_value_token(tok: str) -> str:
    """``'4.7kΩ' -> '4.7k'``, ``'1MΩ' -> '1meg'``, ``'10µF' -> '10u'``."""
    if "=" in tok or tok.startswith("{"):
        return tok
    try:
        val = parse_value(tok)
    except ValueError_:
        return tok
    plain = tok.replace("µ", "u").replace("μ", "u")
    # Keep the user's spelling when SPICE already reads it the same way.
    try:
        if re.fullmatch(r"[+-]?[\d.]+(e[+-]?\d+)?(meg|[tgkmunpf])?", plain, re.I) and parse_value(plain) == val:
            return plain
    except ValueError_:
        pass
    return format_value(val, 6)


def from_multisim(text: str) -> dict[str, Any]:
    """Clean a Multisim-style netlist so that ngspice reads it the same way."""
    changes: list[str] = []
    # "1 MΩ" / "4.7 kΩ" / "10 µF": Multisim allows a space before the unit, SPICE then
    # reads only the number. Join them on R/C/L lines before parsing.
    fixed_lines = []
    for line in text.splitlines():
        toks = line.split()
        # R/C/L name n1 n2 value [unit]: only the token right after the value can be a unit.
        if (
            len(toks) >= 5
            and re.match(r"^[rcl]", toks[0], re.I)
            and _NUMBER_TOKEN.match(toks[3])
            and _UNIT_TOKEN.match(toks[4])
        ):
            joined = toks[:3] + [toks[3] + toks[4]] + toks[5:]
            new = " ".join(joined)
            changes.append(f"joined value and unit: {line.strip()!r} -> {new!r}")
            line = new
        fixed_lines.append(line)
    net = parse("\n".join(fixed_lines))
    for el in net.elements:
        new_nodes = []
        for n in el.nodes:
            if n.lower() in GROUND_NAMES and n != "0":
                changes.append(f"{el.name}: ground node {n!r} -> 0")
                n = "0"
            new_nodes.append(n)
        el.nodes = new_nodes
        if el.kind in _VALUE_KINDS and el.rest:
            idx = next((i for i, t in enumerate(el.rest) if "=" not in t), None)
            if idx is not None:
                old = el.rest[idx]
                new = _normalise_value_token(old)
                if new != old:
                    changes.append(f"{el.name}: value {old!r} -> {new!r}")
                    el.rest[idx] = new
        # Sources: DC values such as "5V" are fine in SPICE; fix unicode only.
        el.rest = [t.replace("µ", "u").replace("μ", "u").replace("Ω", "") for t in el.rest]
    if net.control_blocks:
        changes.append(f"removed {net.control_blocks} .control block(s)")
    return {"netlist": net.to_text(), "changes": changes, "summary": net.summary()}


def to_multisim(net: Netlist | str) -> dict[str, Any]:
    """Prepare a netlist for Multisim.

    Returns the body for an Arbitrary SPICE Block (elements and models, no
    title, analysis or ``.control`` lines) and a complete ``.cir`` file.
    """
    if isinstance(net, str):
        net = parse(net)
    body = net.to_text(analyses=False, end=False).split("\n", 1)[1]
    block = body.rstrip("\n") + "\n.end\n"
    cir = net.to_text(analyses=True, end=True)
    steps = [
        "In Multisim choose Place > Component, group Basic, family BASIC_VIRTUAL "
        "(or search for 'ARBITRARY_SPICE_BLOCK') and place an Arbitrary SPICE Block.",
        "Double-click the block and paste the arbitrary_spice_block text into it.",
        "Run the analysis from Simulate > Analyses and simulation; pick the nodes to plot "
        "on the Output tab. Analysis cards are not needed inside the block.",
        "Node 0 is ground. Other node names in the block are internal to it.",
    ]
    return {
        "arbitrary_spice_block": block,
        "cir_file": cir,
        "steps": steps,
        "analyses_to_set_in_multisim": [a for a in net.analyses],
    }


# ----------------------------------------------------------------------
# Windows COM backend (experimental)
# ----------------------------------------------------------------------

PROG_ID = "MultisimInterface.MultisimApp"


class MultisimUnavailable(RuntimeError):
    pass


def com_status() -> dict[str, Any]:
    """Report whether the Multisim Automation API can be reached."""
    if os.name != "nt":
        return {"available": False, "reason": "Multisim automation needs Windows"}
    try:
        import win32com.client  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return {"available": False, "reason": "pywin32 is not installed (pip install 'multisim-spice-mcp[windows]')"}
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client

        pythoncom.CoInitialize()
        win32com.client.Dispatch(PROG_ID)
    except Exception as exc:  # pragma: no cover - needs Windows
        return {"available": False, "reason": f"cannot create {PROG_ID}: {exc}. Is Multisim installed and licensed?"}
    return {"available": True, "prog_id": PROG_ID}


class MultisimCOM:
    """Thin wrapper over NI's Multisim Automation API.

    One Multisim instance can have one circuit open at a time. ``dispatch``
    can be injected for testing.
    """

    def __init__(self, dispatch: Any = None):
        self._dispatch = dispatch
        self.app: Any = None
        self.circuit: Any = None
        self.path: str | None = None

    # -- connection -----------------------------------------------------
    def connect(self) -> None:
        if self.app is not None:
            return
        if self._dispatch is None:
            if os.name != "nt":
                raise MultisimUnavailable("Multisim automation needs Windows")
            try:
                import pythoncom  # type: ignore[import-not-found]
                import win32com.client  # type: ignore[import-not-found]
            except ImportError as exc:
                raise MultisimUnavailable("pywin32 is not installed") from exc
            pythoncom.CoInitialize()
            self._dispatch = win32com.client.Dispatch
        try:
            app = self._dispatch(PROG_ID)
            app.Connect()
        except MultisimUnavailable:
            raise
        except Exception as exc:
            raise MultisimUnavailable(f"could not start Multisim: {exc}") from exc
        self.app = app

    def disconnect(self) -> None:
        if self.app is not None:
            try:
                self.app.Disconnect()
            finally:
                self.app = None
                self.circuit = None
                self.path = None

    # -- circuits -------------------------------------------------------
    def open(self, path: str) -> dict[str, Any]:
        full = os.path.abspath(path)
        if not os.path.exists(full):
            raise FileNotFoundError(full)
        self.connect()
        self.circuit = self.app.OpenFile(full)
        self.path = full
        return {"opened": full, "components": self.components()}

    def _need_circuit(self) -> Any:
        if self.circuit is None:
            raise RuntimeError("no Multisim circuit is open; call multisim_open first")
        return self.circuit

    def components(self) -> list[str]:
        names = self._need_circuit().EnumComponents()
        return [str(n) for n in (names or [])]

    def get_value(self, refdes: str) -> float:
        return float(self._need_circuit().RLCValue(refdes))

    def set_value(self, refdes: str, value: str | float) -> float:
        """Set the value of a resistor, capacitor or inductor."""
        circuit = self._need_circuit()
        v = parse_value(value)
        try:
            circuit.SetRLCValue(refdes, v)  # makepy-generated wrappers name the setter like this
        except Exception:
            try:
                # Late-bound dispatch: RLCValue is a parameterised property put.
                import pythoncom  # type: ignore[import-not-found]

                dispid = circuit._oleobj_.GetIDsOfNames("RLCValue")
                circuit._oleobj_.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYPUT, False, refdes, v)
            except ImportError:
                circuit.RLCValue = (refdes, v)  # test doubles
        return self.get_value(refdes)

    def netlist(self) -> str:
        """Ask Multisim for the circuit's SPICE netlist (ReportNetList)."""
        circuit = self._need_circuit()
        result = circuit.ReportNetList()
        if isinstance(result, (tuple, list)):
            result = "\n".join(str(x) for x in result)
        return str(result)

    def save(self, path: str | None = None) -> str:
        circuit = self._need_circuit()
        if path:
            circuit.SaveAs(os.path.abspath(path))
            self.path = os.path.abspath(path)
        else:
            circuit.Save()
        return self.path or ""
