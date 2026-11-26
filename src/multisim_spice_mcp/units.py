"""SPICE engineering-notation values.

SPICE is case-insensitive and reads ``1M`` as one *milli*. Multisim's
schematic editor shows values like ``1kΩ``, ``10µF`` or ``2.2 MOhm``. This
module accepts both styles and always writes plain SPICE.
"""

from __future__ import annotations

import math
import re

# Longest suffixes first so "meg" wins over "m" and "mil" over "m".
_SUFFIXES: list[tuple[str, float]] = [
    ("meg", 1e6),
    ("mil", 25.4e-6),
    ("t", 1e12),
    ("g", 1e9),
    ("k", 1e3),
    ("m", 1e-3),
    ("u", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
    ("a", 1e-18),
]

# Whole unit words that carry no scale. A rest that is exactly one of these
# is ignored. Single letters that are also SPICE scale factors ("f" femto,
# "a" atto, "m" milli) keep their SPICE meaning, exactly like ngspice does.
_UNIT_WORDS = {
    "ohm",
    "ohms",
    "ω",
    "farad",
    "farads",
    "henry",
    "henries",
    "henrys",
    "volt",
    "volts",
    "amp",
    "amps",
    "hz",
    "sec",
    "s",
    "v",
    "h",
    "w",
    "deg",
}

_NUMBER = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")


class ValueError_(ValueError):
    """Raised when a string is not a SPICE value."""


def parse_value(text: str | float | int) -> float:
    """Parse ``"4.7k"``, ``"10uF"``, ``"1 MΩ"``, ``"2meg"`` or ``1e3`` to a float.

    SPICE rules apply: the first letter after the number is a scale factor
    when it is one (``1M`` is one *milli*, ``1MEG`` is one mega) and the rest
    is ignored. One exception follows Multisim: ``M`` directly followed by an
    ohm unit (``1MΩ``, ``1MOhm``) is mega, because Multisim shows megaohms
    that way.
    """
    if isinstance(text, (int, float)):
        return float(text)
    raw = str(text).strip().replace("µ", "u").replace("μ", "u")
    m = _NUMBER.match(raw)
    if not m:
        raise ValueError_(f"not a numeric value: {text!r}")
    number = float(m.group(1))
    rest = m.group(2).replace(" ", "")
    if not rest:
        return number
    if rest[0] == "M" and rest[1:].lower() in ("ω", "ohm", "ohms"):
        return number * 1e6
    low = rest.lower()
    if low in _UNIT_WORDS:
        return number
    for suffix, scale in _SUFFIXES:
        if low.startswith(suffix):
            return number * scale
    if low.isalpha() or low in ("ω",) or low.startswith("ω"):
        return number
    raise ValueError_(f"unrecognised suffix {rest!r} in {text!r}")


def format_value(value: float, digits: int = 4) -> str:
    """Format a float in SPICE engineering notation, e.g. ``4700 -> '4.7k'``."""
    if not math.isfinite(value):
        return repr(value)
    value = float(f"{value:.{digits}g}")  # round first so 999999 -> 1meg
    if value == 0:
        return "0"
    for suffix, scale in (
        ("t", 1e12),
        ("g", 1e9),
        ("meg", 1e6),
        ("k", 1e3),
        ("", 1.0),
        ("m", 1e-3),
        ("u", 1e-6),
        ("n", 1e-9),
        ("p", 1e-12),
        ("f", 1e-15),
    ):
        if abs(value) >= scale * (1 - 1e-12):
            return f"{value / scale:.{digits}g}{suffix}"
    return f"{value:.{digits}g}"


def format_si(value: float, unit: str = "", digits: int = 4) -> str:
    """Human-readable SI string, e.g. ``format_si(1590, 'Hz') -> '1.59 kHz'``."""
    text = format_value(value, digits)
    m = re.match(r"^([-+0-9.]+)([a-z]*)$", text)
    if not m:
        return f"{text} {unit}".strip()
    num, suf = m.groups()
    prefix = {"meg": "M", "u": "µ", "t": "T", "g": "G"}.get(suf, suf)
    return f"{num} {prefix}{unit}".strip()
