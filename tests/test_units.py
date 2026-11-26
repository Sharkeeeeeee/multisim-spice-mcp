import math

import pytest

from multisim_spice_mcp.units import ValueError_, format_si, format_value, parse_value


@pytest.mark.parametrize(
    "text,expected",
    [
        ("4.7k", 4.7e3),
        ("4.7K", 4.7e3),
        ("1meg", 1e6),
        ("1MEG", 1e6),
        ("1M", 1e-3),  # SPICE: M is milli
        ("1MΩ", 1e6),  # Multisim: MΩ is mega
        ("1 MOhm", 1e6),
        ("2.2kΩ", 2.2e3),
        ("10uF", 10e-6),
        ("10µF", 10e-6),
        ("10μF", 10e-6),
        ("100n", 100e-9),
        ("22p", 22e-12),
        ("3f", 3e-15),
        ("1e3", 1e3),
        ("-5", -5.0),
        (".5", 0.5),
        ("5V", 5.0),
        ("220Ω", 220.0),
        ("1kHz", 1e3),
        ("1mil", 25.4e-6),
        ("2g", 2e9),
        (12, 12.0),
        (1.5, 1.5),
    ],
)
def test_parse_value(text, expected):
    assert math.isclose(parse_value(text), expected, rel_tol=1e-12)


@pytest.mark.parametrize("bad", ["", "abc", "k1", "1.2.3x?"])
def test_parse_value_rejects(bad):
    with pytest.raises(ValueError_):
        parse_value(bad)


@pytest.mark.parametrize(
    "value,expected",
    [(4700, "4.7k"), (1e-7, "100n"), (1.5e6, "1.5meg"), (999999, "1meg"), (0, "0"), (-2.2e-3, "-2.2m"), (1, "1")],
)
def test_format_value(value, expected):
    assert format_value(value) == expected


@pytest.mark.parametrize("value", [1e-15, 3.3e-12, 4.7e-9, 0.1, 1, 47, 4.7e3, 2.2e6, 1e9])
def test_round_trip(value):
    assert math.isclose(parse_value(format_value(value, 6)), value, rel_tol=1e-6)


def test_format_si():
    assert format_si(1590, "Hz") == "1.59 kHz"
    assert format_si(1e-6, "F") == "1 µF"
    assert format_si(2e6, "Ω") == "2 MΩ"
