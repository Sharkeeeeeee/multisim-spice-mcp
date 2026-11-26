from multisim_spice_mcp import netlist as nl


def messages(text, severity=None):
    return [i.message for i in nl.validate(nl.parse(text)) if severity in (None, i.severity)]


def test_parse_basic_elements():
    net = nl.parse(
        """My circuit
* a comment
V1 in 0 DC 5 AC 1 ; inline comment
R1 in out
+ 1k
C1 out 0 100n
D1 out 0 DX
Q1 c b e QN
M1 d g s b NM W=1u L=1u
E1 o 0 in 0 10
X1 a b 0 MYSUB gain=2
.model DX D(Is=1n)
.model QN NPN
.model NM NMOS
.subckt MYSUB p q r
R1 p q 1k
.ends
.tran 1u 1m
.end
"""
    )
    assert net.title == "My circuit"
    by = {e.name: e for e in net.elements}
    assert by["V1"].nodes == ["in", "0"]
    assert by["R1"].nodes == ["in", "out"] and by["R1"].value == "1k"
    assert by["D1"].model == "DX"
    assert by["Q1"].nodes == ["c", "b", "e"] and by["Q1"].model == "QN"
    assert by["M1"].nodes == ["d", "g", "s", "b"] and by["M1"].model == "NM"
    assert by["E1"].nodes == ["o", "0", "in", "0"]
    assert by["X1"].nodes == ["a", "b", "0"] and by["X1"].rest[0] == "MYSUB"
    assert net.analyses == [".tran 1u 1m"]
    assert "mysub" in net.subckts and net.subckts["mysub"].pins == ["p", "q", "r"]
    assert set(net.models) == {"dx", "qn", "nm"}


def test_bjt_with_substrate_node():
    net = nl.parse("t\nQ1 c b e sub QN\n.model QN NPN\n")
    assert net.elements[0].nodes == ["c", "b", "e", "sub"]


def test_poly_vcvs_has_two_nodes():
    net = nl.parse("t\nE1 out 0 POLY(1) in 0 0 10\n")
    assert net.elements[0].nodes == ["out", "0"]


def test_control_block_is_dropped():
    net = nl.parse("t\nR1 a 0 1k\n.control\nshell rm -rf /\n.endc\nV1 a 0 1\n")
    assert [e.name for e in net.elements] == ["R1", "V1"]
    assert net.control_blocks == 1
    assert "shell" not in net.to_text()


def test_round_trip_simulatable_text():
    text = "Divider\nV1 in 0 5\nR1 in out 1k\nR2 out 0 1k\n.op\n.end\n"
    assert nl.parse(text).to_text() == text


def test_valid_circuit_has_no_errors():
    assert messages("Divider\nV1 in 0 5\nR1 in out 1k\nR2 out 0 1k\n", "error") == []


def test_missing_ground():
    assert any("no ground" in m for m in messages("t\nV1 a b 5\nR1 a b 1k\n"))


def test_gnd_counts_as_ground():
    assert not any("no ground" in m for m in messages("t\nV1 a gnd 5\nR1 a gnd 1k\n"))


def test_title_that_looks_like_an_element():
    msgs = messages("R1 in out 1k\nV1 in 0 5\nR2 out 0 1k\n")
    assert any("first line" in m for m in msgs)
    assert not any("first line" in m for m in messages("RC low-pass filter\nR1 a 0 1k\nV1 a 0 1\n"))


def test_floating_node():
    assert any("floating" in m for m in messages("t\nV1 a 0 5\nR1 a 0 1k\nR2 a dangling 1k\n"))


def test_no_dc_path():
    msgs = messages("t\nV1 a 0 5\nC1 a b 1u\nC2 b 0 1u\n")
    assert any("no DC path" in m and "b" in m for m in msgs)


def test_missing_model_and_subckt():
    errs = messages("t\nV1 a 0 5\nD1 a 0 DMISSING\nX1 a 0 NOSUB\n", "error")
    assert any("DMISSING" in m for m in errs)
    assert any("NOSUB" in m for m in errs)


def test_missing_model_is_only_warning_with_include():
    msgs = nl.validate(nl.parse("t\n.include models.lib\nV1 a 0 5\nD1 a 0 D1N4148\n"))
    assert [i.severity for i in msgs if "D1N4148" in i.message] == ["warning"]


def test_subckt_pin_count():
    errs = messages("t\n.subckt S a b\nR1 a b 1k\n.ends\nV1 x 0 1\nX1 x 0 y S\nR1 y 0 1k\n", "error")
    assert any("pins" in m for m in errs)


def test_duplicate_names_and_bad_values():
    errs = messages("t\nV1 a 0 5\nR1 a 0 1k\nR1 a 0 2k\nR2 a 0 lots\n", "error")
    assert any("duplicate" in m for m in errs)
    assert any("cannot read value" in m for m in errs)


def test_parallel_and_shorted_sources():
    errs = messages("t\nV1 a 0 5\nV2 0 a 3\nV3 b b 1\nR1 a b 1k\n", "error")
    assert any("in parallel" in m for m in errs)
    assert any("V3 is shorted" in m for m in errs)


def test_missing_controlling_source():
    errs = messages("t\nV1 a 0 1\nR1 a 0 1k\nF1 b 0 VSENSE 2\nR2 b 0 1k\n", "error")
    assert any("VSENSE" in m for m in errs)


def test_empty_netlist():
    assert any("no circuit elements" in m for m in messages("just a title\n"))


def test_build_numbers_components():
    net = nl.build(
        "Built",
        [
            {"type": "voltage_source", "nodes": ["in", "0"], "value": "DC 5"},
            {"type": "resistor", "nodes": ["in", "out"], "value": "1k"},
            {"name": "R1", "nodes": ["out", "0"], "value": "2k"},
            {"type": "resistor", "nodes": ["out", "0"], "value": "3k"},
            {"type": "diode", "nodes": ["out", "0"], "model": "DX"},
        ],
        models=[".model DX D"],
    )
    names = [e.name for e in net.elements]
    assert names == ["V1", "R2", "R1", "R3", "D1"]
    assert net.element("D1").model == "DX"
    assert not [i for i in nl.validate(net) if i.severity == "error"]


def test_build_rejects_unknown_type():
    import pytest

    with pytest.raises(ValueError):
        nl.build("t", [{"type": "flux_capacitor", "nodes": ["a", "0"]}])


def test_non_ascii_title_is_kept():
    net = nl.parse("分壓電路\nV1 in 0 10\nR1 in out 1k\nR2 out 0 1k\n")
    assert net.title == "分壓電路"
    assert net.to_text().startswith("分壓電路\n")
