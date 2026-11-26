"""Parse, check and write SPICE netlists.

The parser is deliberately forgiving: it keeps every line it does not
understand so that a netlist can be round-tripped, and it only reports
problems through :func:`validate`. It knows enough about each element type
to find its nodes, which is what the electrical checks need.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .units import ValueError_, parse_value

GROUND_NAMES = frozenset({"0", "gnd", "gnd!"})

ANALYSIS_CARDS = frozenset({".op", ".dc", ".ac", ".tran", ".noise", ".tf", ".disto", ".pz", ".sens", ".four"})

# Fixed node counts. Elements not listed here are handled in _node_count.
_FIXED_NODES = {
    "r": 2,
    "c": 2,
    "l": 2,
    "v": 2,
    "i": 2,
    "d": 2,
    "b": 2,
    "e": 4,
    "g": 4,
    "f": 2,
    "h": 2,
    "s": 4,
    "w": 2,
    "t": 4,
    "m": 4,
    "j": 3,
    "z": 3,
    "o": 4,
    "u": 3,
    "y": 4,
    "p": 0,
}

# Elements that need a .model card.
_NEEDS_MODEL = {"d": 1, "q": None, "m": 1, "j": 1, "z": 1, "s": 1, "w": 1}

# Elements that conduct at DC (used to find nodes with no DC path to ground).
_DC_BLOCKING = frozenset({"c", "i"})

ELEMENT_NAMES = {
    "r": "resistor",
    "c": "capacitor",
    "l": "inductor",
    "k": "coupling",
    "v": "voltage source",
    "i": "current source",
    "d": "diode",
    "q": "BJT",
    "m": "MOSFET",
    "j": "JFET",
    "z": "MESFET",
    "e": "VCVS",
    "g": "VCCS",
    "f": "CCCS",
    "h": "CCVS",
    "b": "behavioural source",
    "s": "voltage switch",
    "w": "current switch",
    "t": "transmission line",
    "x": "subcircuit",
    "a": "XSPICE model",
    "o": "lossy line",
    "u": "RC line",
    "y": "txl line",
    "p": "coupled lines",
}


@dataclass
class Element:
    name: str
    kind: str  # lower-case first letter
    nodes: list[str]
    rest: list[str]  # tokens after the nodes (value, model, params)
    line: int

    @property
    def model(self) -> str | None:
        if self.kind in ("d", "q", "m", "j", "z", "s", "w") and self.rest:
            return self.rest[0] if self.kind not in ("w",) else (self.rest[1] if len(self.rest) > 1 else None)
        return None

    @property
    def value(self) -> str:
        return " ".join(self.rest)

    def to_line(self) -> str:
        return " ".join([self.name, *self.nodes, *self.rest]).rstrip()

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "type": ELEMENT_NAMES.get(self.kind, self.kind),
            "nodes": self.nodes,
            "value": self.value,
        }
        if self.model:
            out["model"] = self.model
        return out


@dataclass
class Subckt:
    name: str
    pins: list[str]
    lines: list[str]


@dataclass
class Netlist:
    title: str
    elements: list[Element] = field(default_factory=list)
    models: dict[str, str] = field(default_factory=dict)  # name(lower) -> line
    subckts: dict[str, Subckt] = field(default_factory=dict)  # name(lower)
    analyses: list[str] = field(default_factory=list)
    directives: list[str] = field(default_factory=list)  # other dot cards
    includes: list[str] = field(default_factory=list)
    control_blocks: int = 0
    parse_errors: list[str] = field(default_factory=list)

    # -- queries --------------------------------------------------------
    @property
    def nodes(self) -> list[str]:
        seen: dict[str, None] = {}
        for el in self.elements:
            for n in el.nodes:
                seen.setdefault(n, None)
        return list(seen)

    def element(self, name: str) -> Element | None:
        for el in self.elements:
            if el.name.lower() == name.lower():
                return el
        return None

    # -- output ---------------------------------------------------------
    def to_text(self, *, analyses: bool = True, end: bool = True) -> str:
        out = [self.title or "untitled"]
        out += [line for line in self.includes]
        out += list(self.models.values())
        for sub in self.subckts.values():
            out.append(f".subckt {sub.name} {' '.join(sub.pins)}".rstrip())
            out += sub.lines
            out.append(f".ends {sub.name}")
        out += [el.to_line() for el in self.elements]
        out += self.directives
        if analyses:
            out += self.analyses
        if end:
            out.append(".end")
        return "\n".join(out) + "\n"

    def summary(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "elements": [el.as_dict() for el in self.elements],
            "nodes": self.nodes,
            "models": sorted(m.split()[1] for m in self.models.values()),
            "subcircuits": [s.name for s in self.subckts.values()],
            "analyses": self.analyses,
            "directives": self.directives + self.includes,
        }


# ----------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """Join ``+`` continuation lines and drop comments. Returns (line_no, text)."""
    out: list[tuple[int, str]] = []
    for no, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        line = raw.rstrip()
        stripped = line.lstrip()
        if no == 1:
            out.append((no, line.strip()))  # title line, kept verbatim
            continue
        if not stripped or stripped.startswith("*"):
            continue
        # Inline comments: ';' anywhere, '$ ' (ngspice) after whitespace.
        stripped = re.split(r";|\s\$\s", stripped, maxsplit=1)[0].rstrip()
        if not stripped:
            continue
        if stripped.startswith("+") and len(out) > 1:
            prev_no, prev = out[-1]
            out[-1] = (prev_no, f"{prev} {stripped[1:].strip()}")
        else:
            out.append((no, stripped))
    return out


def _tokens(line: str) -> list[str]:
    # Keep {expr} and 'expr' groups and key=value pairs as single tokens, and
    # treat "( , )" as separators only outside of them.
    line = re.sub(r"\s*=\s*", "=", line)
    tokens: list[str] = []
    buf = ""
    depth = 0
    quote = False
    for ch in line:
        if ch == "'":
            quote = not quote
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch.isspace() and depth == 0 and not quote:
            if buf:
                tokens.append(buf)
                buf = ""
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def _node_count(kind: str, toks: list[str], net: Netlist) -> int:
    """How many of ``toks`` (after the name) are nodes."""
    if kind in _FIXED_NODES:
        n = _FIXED_NODES[kind]
        # E/G in POLY, VALUE or TABLE form only have the 2 output nodes.
        if kind in ("e", "g") and len(toks) > 2 and re.match(r"^(poly|value|table|vol|cur)\b", toks[2], re.I):
            return 2
        return min(n, len(toks))
    if kind == "q":
        # Q c b e [s] model ...  Pick 4 nodes when the 5th token is a known model.
        if len(toks) >= 5 and toks[4].lower() in net.models and toks[3].lower() not in net.models:
            return 4
        return min(3, len(toks))
    if kind == "x":
        # X n1 n2 ... subname [params]: subname is the last token without '='.
        plain = [i for i, t in enumerate(toks) if "=" not in t and t.lower() != "params:"]
        return plain[-1] if plain else 0
    if kind == "k":
        return 0
    return 0


def parse(text: str) -> Netlist:
    """Parse a SPICE netlist. The first line is always the title (SPICE rule)."""
    lines = _logical_lines(text)
    if not lines:
        return Netlist(title="")
    net = Netlist(title=lines[0][1])

    # First pass: models and subcircuits, so element parsing can use them.
    body: list[tuple[int, str]] = []
    in_sub: Subckt | None = None
    in_control = False
    for no, line in lines[1:]:
        low = line.lower()
        word = low.split()[0]
        if in_control:
            if word == ".endc":
                in_control = False
            continue
        if word == ".control":
            in_control = True
            net.control_blocks += 1
            continue
        if in_sub is not None:
            if word == ".ends":
                net.subckts[in_sub.name.lower()] = in_sub
                in_sub = None
            else:
                in_sub.lines.append(line)
            continue
        if word == ".subckt":
            toks = line.split()
            if len(toks) < 2:
                net.parse_errors.append(f"line {no}: .subckt without a name")
                continue
            pins = [t for t in toks[2:] if "=" not in t and t.lower() != "params:"]
            in_sub = Subckt(name=toks[1], pins=pins, lines=[])
            continue
        if word == ".model":
            toks = line.split()
            if len(toks) < 3:
                net.parse_errors.append(f"line {no}: incomplete .model card")
                continue
            net.models[toks[1].lower()] = line
            continue
        body.append((no, line))
    if in_sub is not None:
        net.parse_errors.append(f".subckt {in_sub.name} has no matching .ends")
    if in_control:
        net.parse_errors.append(".control block has no matching .endc")

    for no, line in body:
        low = line.lower()
        word = low.split()[0]
        if word == ".end":
            break
        if word.startswith("."):
            if word in ANALYSIS_CARDS:
                net.analyses.append(line)
            elif word in (".include", ".inc", ".lib"):
                net.includes.append(line)
            else:
                net.directives.append(line)
            continue
        toks = _tokens(line)
        name, args = toks[0], toks[1:]
        kind = name[0].lower()
        if not kind.isalpha():
            net.parse_errors.append(f"line {no}: cannot parse {line!r}")
            continue
        count = _node_count(kind, args, net)
        nodes = args[:count]
        net.elements.append(Element(name=name, kind=kind, nodes=nodes, rest=args[count:], line=no))
    return net


# ----------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------


@dataclass
class Issue:
    severity: str  # "error" | "warning" | "info"
    message: str
    element: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d = {"severity": self.severity, "message": self.message}
        if self.element:
            d["element"] = self.element
        return d


def _is_ground(node: str) -> bool:
    return node.lower() in GROUND_NAMES


def validate(net: Netlist) -> list[Issue]:
    """Find the mistakes that make ngspice or Multisim refuse a circuit."""
    issues: list[Issue] = [Issue("error", e) for e in net.parse_errors]
    title = net.title.strip()
    if title and (re.match(r"^[rclvidqmjxebfgh]\d+\w*\s+\S+\s+\S+", title, re.I) or title.startswith(".")):
        issues.append(
            Issue(
                "warning",
                f"the first line {title!r} looks like a circuit element, but SPICE always "
                "treats the first line as the title and ignores it. Add a title line.",
            )
        )
    if not net.elements:
        issues.append(Issue("error", "the netlist has no circuit elements"))
        return issues

    # Duplicate names.
    seen: dict[str, str] = {}
    for el in net.elements:
        key = el.name.lower()
        if key in seen:
            issues.append(Issue("error", f"duplicate element name {el.name}", el.name))
        seen[key] = el.name

    # Ground.
    if not any(_is_ground(n) for n in net.nodes):
        issues.append(
            Issue(
                "error",
                "no ground node. Connect the reference node to 0 (Multisim: place a Ground symbol).",
            )
        )

    # Element-level checks.
    has_includes = bool(net.includes)
    for el in net.elements:
        expected = _FIXED_NODES.get(el.kind)
        if el.kind in ("r", "c", "l", "v", "i", "d") and len(el.nodes) < 2:
            issues.append(Issue("error", f"{el.name} needs 2 nodes", el.name))
            continue
        if el.kind in ("r", "c", "l"):
            val = next((t for t in el.rest if "=" not in t), None)
            if val is None:
                issues.append(Issue("error", f"{el.name} has no value", el.name))
            elif not val.startswith("{"):
                try:
                    v = parse_value(val)
                    if v == 0 and el.kind == "r":
                        issues.append(
                            Issue("warning", f"{el.name} is 0 Ω, use a wire or a 0 V source instead", el.name)
                        )
                    elif v < 0:
                        issues.append(Issue("warning", f"{el.name} has a negative value", el.name))
                except ValueError_:
                    issues.append(Issue("error", f"{el.name}: cannot read value {val!r}", el.name))
        if expected and expected > 2 and len(el.nodes) < expected and el.kind not in ("e", "g"):
            issues.append(Issue("error", f"{el.name} needs {expected} nodes, got {len(el.nodes)}", el.name))
        if el.kind in ("r", "c", "l") and len(el.nodes) == 2 and el.nodes[0] == el.nodes[1]:
            issues.append(Issue("warning", f"{el.name} is shorted (both ends on node {el.nodes[0]})", el.name))
        # Models.
        if el.kind in _NEEDS_MODEL:
            model = el.model
            if not model:
                issues.append(Issue("error", f"{el.name} needs a model name", el.name))
            elif model.lower() not in net.models:
                issues.append(
                    Issue(
                        "warning" if has_includes else "error",
                        f"{el.name} uses model {model!r} but there is no .model {model} card"
                        + (" (it may come from an .include)" if has_includes else ""),
                        el.name,
                    )
                )
        if el.kind == "x":
            sub = el.rest[0] if el.rest else None
            if not sub:
                issues.append(Issue("error", f"{el.name} has no subcircuit name", el.name))
            elif sub.lower() not in net.subckts:
                issues.append(
                    Issue(
                        "warning" if has_includes else "error",
                        f"{el.name} uses subcircuit {sub!r} which is not defined"
                        + (" here (it may come from an .include)" if has_includes else ""),
                        el.name,
                    )
                )
            else:
                pins = len(net.subckts[sub.lower()].pins)
                if pins != len(el.nodes):
                    issues.append(
                        Issue(
                            "error",
                            f"{el.name} connects {len(el.nodes)} nodes but subcircuit {sub} has {pins} pins",
                            el.name,
                        )
                    )
        if el.kind in ("f", "h", "w"):
            ctrl = el.rest[0] if el.rest else ""
            if ctrl and not ctrl.lower().startswith("poly") and not net.element(ctrl):
                issues.append(Issue("error", f"{el.name} is controlled by {ctrl!r}, which does not exist", el.name))

    # Parallel ideal voltage sources (a loop of voltage sources is singular).
    vpairs: dict[frozenset[str], str] = {}
    for el in net.elements:
        if el.kind == "v" and len(el.nodes) == 2:
            key = frozenset(n.lower() if not _is_ground(n) else "0" for n in el.nodes)
            if len(key) == 1:
                issues.append(Issue("error", f"{el.name} is shorted (both terminals on one node)", el.name))
            elif key in vpairs:
                issues.append(
                    Issue(
                        "error",
                        f"{el.name} is in parallel with {vpairs[key]}; two ideal voltage sources "
                        "in parallel cannot be solved",
                        el.name,
                    )
                )
            else:
                vpairs[key] = el.name

    # Dangling nodes (connected to only one terminal).
    counts: dict[str, int] = defaultdict(int)
    for el in net.elements:
        for n in el.nodes:
            counts[n.lower()] += 1
    for node, cnt in counts.items():
        if cnt == 1 and not _is_ground(node):
            owner = next(el.name for el in net.elements if node in (x.lower() for x in el.nodes))
            issues.append(
                Issue(
                    "warning",
                    f"node {node!r} is only connected to {owner}; it is floating",
                    owner,
                )
            )

    # Nodes with no DC path to ground (e.g. only capacitors). ngspice reports
    # these as a singular matrix in the operating point.
    adj: dict[str, set[str]] = defaultdict(set)
    for el in net.elements:
        if el.kind in _DC_BLOCKING or len(el.nodes) < 2:
            continue
        ns = ["0" if _is_ground(n) else n.lower() for n in el.nodes]
        if el.kind in ("e", "g") and len(ns) >= 4:
            ns_out = ns[:2]  # control pins draw no current
            adj[ns_out[0]].add(ns_out[1])
            adj[ns_out[1]].add(ns_out[0])
            continue
        for a in ns:
            for b in ns:
                if a != b:
                    adj[a].add(b)
    reach = {"0"}
    stack = ["0"]
    while stack:
        cur = stack.pop()
        for nxt in adj[cur]:
            if nxt not in reach:
                reach.add(nxt)
                stack.append(nxt)
    if any(_is_ground(n) for n in net.nodes):
        orphan = sorted(n for n in counts if n not in reach and not _is_ground(n))
        if orphan:
            issues.append(
                Issue(
                    "warning",
                    "no DC path to ground from node(s) "
                    + ", ".join(orphan)
                    + ". Add a large resistor (e.g. 100meg) to ground or the operating point will fail.",
                )
            )

    if net.control_blocks:
        issues.append(
            Issue(
                "info",
                ".control blocks are ignored by this server (they can run shell commands); "
                "pass the analysis to the simulate tool instead",
            )
        )
    if not net.analyses:
        issues.append(Issue("info", "no analysis card (.op/.dc/.ac/.tran); the simulate tool adds one"))
    return issues


# ----------------------------------------------------------------------
# Building
# ----------------------------------------------------------------------

_PREFIX_BY_TYPE = {
    "resistor": "R",
    "capacitor": "C",
    "inductor": "L",
    "voltage_source": "V",
    "current_source": "I",
    "diode": "D",
    "bjt": "Q",
    "mosfet": "M",
    "jfet": "J",
    "vcvs": "E",
    "vccs": "G",
    "cccs": "F",
    "ccvs": "H",
    "subcircuit": "X",
    "switch": "S",
    "behavioral": "B",
}


def build(
    title: str,
    components: list[dict[str, Any]],
    models: list[str] | None = None,
    directives: list[str] | None = None,
) -> Netlist:
    """Build a netlist from structured components.

    Each component is ``{"name": "R1", "nodes": ["in", "out"], "value": "1k"}``.
    ``name`` may be replaced by ``type`` (``"resistor"``, ``"capacitor"`` ...)
    and is then numbered automatically. ``model`` is appended after the value
    for diodes and transistors.
    """
    lines = [title.strip() or "untitled"]
    counters: dict[str, int] = defaultdict(int)
    used = {str(c.get("name", "")).lower() for c in components}
    for comp in components:
        name = str(comp.get("name") or "").strip()
        if not name:
            ctype = str(comp.get("type", "")).lower().replace(" ", "_")
            prefix = _PREFIX_BY_TYPE.get(ctype)
            if not prefix:
                raise ValueError(f"component needs a name or a known type, got {comp!r}")
            while True:
                counters[prefix] += 1
                name = f"{prefix}{counters[prefix]}"
                if name.lower() not in used:
                    used.add(name.lower())
                    break
        nodes = [str(n) for n in comp.get("nodes", [])]
        parts = [name, *nodes]
        if comp.get("model"):
            parts.append(str(comp["model"]))
        if comp.get("value") not in (None, ""):
            parts.append(str(comp["value"]))
        if comp.get("params"):
            parts += [f"{k}={v}" for k, v in dict(comp["params"]).items()]
        lines.append(" ".join(parts))
    lines += list(models or [])
    lines += list(directives or [])
    return parse("\n".join(lines))
