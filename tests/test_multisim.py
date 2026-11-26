import pytest

from multisim_spice_mcp import multisim as ms
from multisim_spice_mcp import netlist as nl
from multisim_spice_mcp.units import parse_value


def test_from_multisim_fixes_units_and_ground():
    out = ms.from_multisim(
        "Exported\nV1 in GND 5V\nR1 in out 1MΩ\nR2 out GND 4.7kΩ\nC1 out GND 10µF\nL1 out x 1mH\nR3 x GND 1M\n"
    )
    net = nl.parse(out["netlist"])
    assert parse_value(net.element("R1").value) == pytest.approx(1e6)
    assert parse_value(net.element("R2").value) == pytest.approx(4.7e3)
    assert parse_value(net.element("C1").value) == pytest.approx(10e-6)
    assert parse_value(net.element("L1").value) == pytest.approx(1e-3)
    # A bare SPICE "1M" stays milli; we do not guess.
    assert parse_value(net.element("R3").value) == pytest.approx(1e-3)
    assert net.element("V1").nodes == ["in", "0"]
    assert "Ω" not in out["netlist"] and "µ" not in out["netlist"]
    assert any("1MΩ" in c for c in out["changes"])


def test_from_multisim_keeps_clean_values():
    out = ms.from_multisim("t\nV1 a 0 1\nR1 a 0 4.7k\n")
    assert out["changes"] == []
    assert "R1 a 0 4.7k" in out["netlist"]


def test_to_multisim_block():
    text = "RC\nV1 in 0 AC 1\nR1 in out 1k\nC1 out 0 1u\n.model DX D\n.ac dec 10 1 1meg\n.control\nrun\n.endc\n.end\n"
    out = ms.to_multisim(text)
    block = out["arbitrary_spice_block"]
    assert not block.startswith("RC")  # no title line inside the block
    assert ".ac" not in block and ".control" not in block
    assert ".model DX D" in block and block.rstrip().endswith(".end")
    assert out["cir_file"].startswith("RC\n") and ".ac dec 10 1 1meg" in out["cir_file"]
    assert out["analyses_to_set_in_multisim"] == [".ac dec 10 1 1meg"]
    assert any("Arbitrary SPICE Block" in s for s in out["steps"])


class FakeCircuit:
    def __init__(self):
        self.values = {"R1": 1000.0, "C1": 1e-6}
        self.saved = None

    def EnumComponents(self):
        return ("R1", "C1", "V1")

    def RLCValue(self, name):
        return self.values[name]

    def SetRLCValue(self, name, value):
        self.values[name] = value

    def ReportNetList(self):
        return ("Multisim export", "V1 1 0 5V", "R1 1 2 1kΩ", "C1 2 0 1µF")

    def Save(self):
        self.saved = "same"

    def SaveAs(self, path):
        self.saved = path


class FakeApp:
    def __init__(self):
        self.connected = False
        self.circuit = FakeCircuit()

    def Connect(self):
        self.connected = True

    def Disconnect(self):
        self.connected = False

    def OpenFile(self, path):
        return self.circuit


def test_com_wrapper_with_fake_dispatch(tmp_path):
    app = FakeApp()
    seen = []

    def dispatch(prog_id):
        seen.append(prog_id)
        return app

    design = tmp_path / "amp.ms14"
    design.write_bytes(b"")
    com = ms.MultisimCOM(dispatch=dispatch)
    opened = com.open(str(design))
    assert seen == [ms.PROG_ID] and app.connected
    assert opened["components"] == ["R1", "C1", "V1"]
    assert com.get_value("R1") == 1000.0
    assert com.set_value("R1", "2.2k") == pytest.approx(2200)
    cleaned = ms.from_multisim(com.netlist())
    assert "R1 1 2 1k" in cleaned["netlist"]
    com.save(str(tmp_path / "copy.ms14"))
    assert app.circuit.saved.endswith("copy.ms14")
    com.disconnect()
    assert not app.connected


def test_com_requires_open_circuit():
    com = ms.MultisimCOM(dispatch=lambda _: FakeApp())
    with pytest.raises(RuntimeError):
        com.components()


def test_com_open_missing_file(tmp_path):
    com = ms.MultisimCOM(dispatch=lambda _: FakeApp())
    with pytest.raises(FileNotFoundError):
        com.open(str(tmp_path / "missing.ms14"))


def test_com_status_off_windows():
    import os

    if os.name == "nt":
        pytest.skip("Windows reports the real status")
    assert ms.com_status()["available"] is False


def test_from_multisim_joins_spaced_units_only_in_value_position():
    out = ms.from_multisim("t\nV1 a 0 1\nR1 a m 1 MΩ\nC1 m 0 10 µF\nR2 a k 2.2 k\nR3 k 0 1k\n")
    net = nl.parse(out["netlist"])
    assert net.element("R1").nodes == ["a", "m"]  # node "m" is not a unit
    assert parse_value(net.element("R1").value) == pytest.approx(1e6)
    assert parse_value(net.element("C1").value) == pytest.approx(10e-6)
    assert parse_value(net.element("R2").value) == pytest.approx(2.2e3)
    assert any("joined" in c for c in out["changes"])
