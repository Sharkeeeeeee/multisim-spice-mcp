"""Read ngspice ASCII raw files."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Vector:
    name: str
    kind: str  # "voltage", "current", "time", "frequency", ...
    values: list[complex] | list[float]


@dataclass
class Plot:
    title: str
    plotname: str
    complex: bool
    vectors: list[Vector] = field(default_factory=list)

    @property
    def scale(self) -> Vector:
        return self.vectors[0]

    def get(self, name: str) -> Vector | None:
        key = _norm(name)
        for v in self.vectors:
            if _norm(v.name) == key:
                return v
        return None


def _norm(name: str) -> str:
    n = name.strip().lower().replace(" ", "")
    # Accept "out" for v(out) and "V1#branch" for i(v1).
    if n.endswith("#branch"):
        return f"i({n[:-7]})"
    if "(" not in n and n not in ("time", "frequency", "v-sweep", "i-sweep", "temp-sweep"):
        return f"v({n})"
    return n


def parse_raw(text: str) -> list[Plot]:
    """Parse an ASCII raw file into plots. Handles several plots in one file."""
    plots: list[Plot] = []
    lines = text.splitlines()
    i = 0
    header: dict[str, str] = {}
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        key, _, val = line.partition(":")
        key = key.strip().lower()
        if key == "variables":
            nvars = int(header.get("no. variables", "0"))
            npts = int(header.get("no. points", "0"))
            is_complex = "complex" in header.get("flags", "")
            names: list[tuple[str, str]] = []
            i += 1
            while len(names) < nvars and i < len(lines):
                parts = lines[i].split()
                if len(parts) >= 3:
                    names.append((parts[1], parts[2]))
                i += 1
            while i < len(lines) and not lines[i].lower().startswith("values:"):
                i += 1
            i += 1
            # Values: "idx<TAB>v0" then nvars-1 lines of "<TAB>vk".
            flat: list[str] = []
            need = nvars * npts
            while len(flat) < need and i < len(lines):
                parts = lines[i].split()
                if parts:
                    if len(flat) % nvars == 0 and len(parts) == 2:
                        flat.append(parts[1])
                    else:
                        flat.append(parts[-1])
                i += 1
            columns: list[list] = [[] for _ in range(nvars)]
            for k, tok in enumerate(flat):
                if is_complex:
                    re_, _, im = tok.partition(",")
                    columns[k % nvars].append(complex(float(re_), float(im or 0)))
                else:
                    columns[k % nvars].append(float(tok))
            plot = Plot(
                title=header.get("title", ""),
                plotname=header.get("plotname", ""),
                complex=is_complex,
                vectors=[Vector(n, t, columns[j]) for j, (n, t) in enumerate(names)],
            )
            plots.append(plot)
            header = {}
            continue
        header[key] = val.strip()
        i += 1
    return plots
