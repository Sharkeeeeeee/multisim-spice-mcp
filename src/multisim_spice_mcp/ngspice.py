"""Run circuits with the ngspice command-line program.

Each simulation runs one analysis in a fresh ngspice process, in batch mode,
in a temporary directory. ``.control`` blocks from the user's netlist are
dropped (they can run shell commands); this module writes its own.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .netlist import Netlist, parse
from .rawfile import Plot, parse_raw

DEFAULT_TIMEOUT = float(os.environ.get("MULTISIM_SPICE_TIMEOUT", "60"))

_WINDOWS_GUESSES = [
    r"C:\Spice64\bin\ngspice_con.exe",
    r"C:\Spice64\bin\ngspice.exe",
    r"C:\Program Files\Spice64\bin\ngspice_con.exe",
    r"C:\Program Files\ngspice\bin\ngspice_con.exe",
]


class SimulationError(RuntimeError):
    def __init__(self, message: str, log: str = "", hints: list[str] | None = None):
        super().__init__(message)
        self.log = log
        self.hints = hints or []


def find_ngspice() -> str | None:
    """Locate ngspice: $NGSPICE_PATH, then PATH, then the usual Windows folders."""
    env = os.environ.get("NGSPICE_PATH")
    if env and Path(env).exists():
        return env
    for name in ("ngspice_con", "ngspice"):
        found = shutil.which(name)
        if found:
            return found
    if os.name == "nt":
        for guess in _WINDOWS_GUESSES:
            if Path(guess).exists():
                return guess
    return None


def ngspice_version(path: str | None = None) -> str | None:
    exe = path or find_ngspice()
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"ngspice-?\s*([\w.+-]+)", out.stdout + out.stderr, re.I)
    return m.group(1) if m else (out.stdout.strip().splitlines() or ["unknown"])[0]


# ----------------------------------------------------------------------
# Analyses
# ----------------------------------------------------------------------


def analysis_card(spec: dict[str, Any] | str) -> str:
    """Turn an analysis spec into an ngspice control command.

    Accepts a raw card (``".tran 1u 5m"``) or a dict such as
    ``{"type": "ac", "fstart": 10, "fstop": "1meg", "points": 20}``.
    """
    if isinstance(spec, str):
        card = spec.strip()
        word = card.split()[0].lower().lstrip(".") if card else ""
        if word not in ("op", "dc", "ac", "tran", "noise", "tf", "pz", "sens", "disto"):
            raise ValueError(f"unsupported analysis {spec!r}")
        return card.lstrip(".")
    kind = str(spec.get("type", "op")).lower().lstrip(".")
    if kind == "op":
        return "op"
    if kind == "tran":
        step = spec.get("step")
        stop = spec.get("stop")
        if stop is None:
            raise ValueError("tran needs 'stop' (end time), e.g. '5m'")
        if step is None:
            step = f"{_num(stop) / 1000:g}"
        card = f"tran {step} {stop}"
        if spec.get("start") is not None or spec.get("max_step") is not None:
            card += f" {spec.get('start', 0)}"
        if spec.get("max_step") is not None:
            card += f" {spec['max_step']}"
        if spec.get("uic"):
            card += " uic"
        return card
    if kind == "ac":
        sweep = str(spec.get("sweep", "dec")).lower()
        if sweep not in ("dec", "oct", "lin"):
            raise ValueError("ac 'sweep' must be dec, oct or lin")
        points = int(spec.get("points", 20))
        fstart = spec.get("fstart", 1)
        fstop = spec.get("fstop", "1meg")
        return f"ac {sweep} {points} {fstart} {fstop}"
    if kind == "dc":
        src = spec.get("source")
        if not src:
            raise ValueError("dc needs 'source' (the V or I source to sweep), e.g. 'V1'")
        start, stop, step = spec.get("start", 0), spec.get("stop"), spec.get("step")
        if stop is None or step is None:
            raise ValueError("dc needs 'start', 'stop' and 'step'")
        card = f"dc {src} {start} {stop} {step}"
        if spec.get("source2"):
            card += f" {spec['source2']} {spec['start2']} {spec['stop2']} {spec['step2']}"
        return card
    raise ValueError(f"unsupported analysis type {kind!r}; use op, dc, ac or tran")


def _num(value: Any) -> float:
    from .units import parse_value

    return parse_value(value)


# ----------------------------------------------------------------------
# Running
# ----------------------------------------------------------------------


@dataclass
class RunResult:
    analysis: str
    plot: Plot
    log: str
    netlist: Netlist
    warnings: list[str] = field(default_factory=list)


_HINTS = [
    (
        r"singular matrix|gmin stepping failed|source stepping failed",
        "The operating point did not converge. Check for floating nodes, nodes with "
        "only capacitors to ground, or loops of voltage sources/inductors. Run validate_netlist.",
    ),
    (
        r"timestep too small",
        "The transient step collapsed. Try a smaller max step, add series resistance to "
        "ideal switches/diodes, or use 'uic' with initial conditions.",
    ),
    (
        r"(unknown|undefined) (model|subckt|subcircuit)|could not find (model|subckt)",
        "A model or subcircuit is missing. Add the .model/.subckt card or an .include for it.",
    ),
    (
        r"no such vector|vector .* not found",
        "A probe name is wrong. Use node names like out (or v(out)) and i(V1) for source currents.",
    ),
    (r"unknown parameter|unrecognized parameter", "A model or element parameter is not supported by ngspice."),
]


def _hints_for(log: str) -> list[str]:
    return [hint for pat, hint in _HINTS if re.search(pat, log, re.I)]


def run(
    netlist: str | Netlist,
    analysis: dict[str, Any] | str,
    *,
    workdir: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    ngspice: str | None = None,
) -> RunResult:
    """Simulate ``netlist`` with one analysis and return the parsed result."""
    exe = ngspice or find_ngspice()
    if not exe:
        raise SimulationError(
            "ngspice was not found. Install it (apt install ngspice / brew install ngspice / "
            "https://ngspice.sourceforge.io) or set NGSPICE_PATH.",
        )
    net = netlist if isinstance(netlist, Netlist) else parse(netlist)
    card = analysis_card(analysis)
    warnings: list[str] = []
    if net.control_blocks:
        warnings.append("ignored .control block(s) in the netlist")
    if net.analyses:
        warnings.append("analysis cards in the netlist were replaced by: " + card)

    with tempfile.TemporaryDirectory(prefix="msm-") as tmp:
        raw_path = Path(tmp) / "out.raw"
        if workdir:
            net = _absolute_includes(net, Path(workdir))
        deck = net.to_text(analyses=False, end=False)
        deck += f".control\nset filetype=ascii\nset noaskquit\n{card}\nwrite out.raw\n.endc\n.end\n"
        cir = Path(tmp) / "circuit.cir"
        cir.write_text(deck, encoding="utf-8")
        try:
            proc = subprocess.run(
                [exe, "-b", str(cir)],
                cwd=tmp,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout or DEFAULT_TIMEOUT,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as exc:
            raise SimulationError(
                f"ngspice did not finish within {timeout or DEFAULT_TIMEOUT:g} s",
                hints=["Shorten the simulation time, increase the step, or raise MULTISIM_SPICE_TIMEOUT."],
            ) from exc
        log = (proc.stdout or "") + (proc.stderr or "")
        if not raw_path.exists() or raw_path.stat().st_size == 0:
            raise SimulationError(
                "ngspice produced no results",
                log=_tail(log),
                hints=_hints_for(log),
            )
        plots = parse_raw(raw_path.read_text(encoding="utf-8", errors="replace"))
    if not plots:
        raise SimulationError("could not read ngspice output", log=_tail(log))
    plot = plots[-1]
    errors = [ln.strip() for ln in log.splitlines() if re.match(r"^\s*(fatal )?error\b", ln, re.I)]
    expected = _EXPECTED_PLOT.get(card.split()[0].lower())
    if expected and not plot.plotname.lower().startswith(expected):
        # ngspice wrote some other plot (e.g. "constants"): the analysis did not run.
        raise SimulationError(
            "ngspice did not run the analysis" + (f": {errors[0]}" if errors else ""),
            log=_tail(log),
            hints=_hints_for(log),
        )
    # ngspice sometimes adds a phantom "v(all)" vector; drop it unless "all" is a real node.
    if "all" not in {n.lower() for n in net.nodes}:
        plot.vectors = [v for v in plot.vectors if v.name.lower() != "v(all)"]
    for line in errors + [ln.strip() for ln in log.splitlines() if re.search(r"\bwarning\b", ln, re.I)]:
        if len(warnings) < 10 and line not in warnings:
            warnings.append(line)
    return RunResult(analysis=card, plot=plot, log=_tail(log), netlist=net, warnings=warnings)


_EXPECTED_PLOT = {
    "op": "operating point",
    "dc": "dc transfer",
    "ac": "ac analysis",
    "tran": "transient",
    "tf": "transfer function",
    "noise": "integrated noise",
}


def _absolute_includes(net: Netlist, workdir: Path) -> Netlist:
    """Resolve relative .include/.lib paths against ``workdir``."""
    import copy

    out = copy.copy(net)
    fixed = []
    for line in net.includes:
        parts = line.split(None, 2)
        if len(parts) >= 2:
            target = parts[1].strip("\"'")
            if not Path(target).is_absolute():
                target = str((workdir / target).resolve())
            parts[1] = f'"{target}"' if " " in target else target
        fixed.append(" ".join(parts))
    out.includes = fixed
    return out


def _tail(log: str, lines: int = 40) -> str:
    keep = [ln for ln in log.splitlines() if ln.strip() and not ln.startswith("Note: ")]
    return "\n".join(keep[-lines:])
