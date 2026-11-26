import json
import sys

import pytest

from multisim_spice_mcp import server as s

DIVIDER = "Divider\nV1 in 0 DC 10\nR1 in out 1k\nR2 out 0 1k\n"
RC = "RC\nV1 in 0 DC 0 AC 1 PULSE(0 1 0 1n 1n 1 2)\nR1 in out 1k\nC1 out 0 1u\n"


def test_validate_and_build():
    assert s.validate_netlist(DIVIDER)["ok"]
    bad = s.validate_netlist("t\nV1 a b 1\nR1 a b 1k\n")
    assert not bad["ok"]
    built = s.build_netlist(
        "B",
        [
            {"type": "voltage_source", "nodes": ["a", "0"], "value": "1"},
            {"type": "resistor", "nodes": ["a", "0"], "value": "1k"},
        ],
    )
    assert built["netlist"].startswith("B\nV1 a 0 1\nR1 a 0 1k")


def test_convert_value():
    assert s.convert_value("1MΩ")["value"] == 1e6
    assert s.convert_value("1M")["spice"] == "1m"


def test_status_reports_ngspice():
    st = s.backend_status()
    assert "ngspice" in st and "multisim" in st


def test_simulate_refuses_errors():
    with pytest.raises(ValueError, match="no ground"):
        s.simulate("t\nV1 a b 1\nR1 a b 1k\n")


def test_missing_ngspice_message(no_ngspice):
    with pytest.raises(RuntimeError, match="ngspice was not found"):
        s.simulate(DIVIDER)


def test_unknown_result_id():
    with pytest.raises(ValueError, match="unknown result_id"):
        s.measure("sim999999", "out", "max")


@pytest.mark.ngspice
def test_op_dc_tran_ac():
    op = s.simulate(DIVIDER)
    assert op["node_voltages"]["out"] == pytest.approx(5)
    assert op["branch_currents"]["i(v1)"] == pytest.approx(-5e-3)

    dc = s.simulate(DIVIDER, {"type": "dc", "source": "V1", "start": 0, "stop": 10, "step": 1}, ["out"])
    assert dc["signals"]["out"]["max"] == pytest.approx(5)

    tr = s.simulate(RC, {"type": "tran", "stop": "5m"}, ["out"])
    assert s.measure(tr["result_id"], "out", "value_at", at="1m")["value"] == pytest.approx(0.632, abs=0.01)

    ac = s.simulate(RC, ".ac dec 20 1 100k", ["out"])
    assert s.measure(ac["result_id"], "out", "bandwidth_3db")["value"] == pytest.approx(159.15, rel=0.02)


@pytest.mark.ngspice
def test_analysis_in_netlist_is_replaced_and_control_ignored():
    out = s.simulate(DIVIDER + ".tran 1u 1m\n.control\nshell echo hacked\n.endc\n", "op")
    assert out["analysis"] == "op"


@pytest.mark.ngspice
def test_sweep_parameter():
    res = s.sweep_parameter(DIVIDER, "R2", ["1k", "3k"], "op", "out", "value")
    assert [r["result"] for r in res["rows"]] == [pytest.approx(5), pytest.approx(7.5)]
    res = s.sweep_parameter(
        RC, "C1", ["1u", "100n"], {"type": "ac", "fstart": 1, "fstop": "1meg"}, "out", "bandwidth_3db"
    )
    assert res["rows"][1]["result"] == pytest.approx(10 * res["rows"][0]["result"], rel=0.05)


@pytest.mark.ngspice
def test_export_csv(tmp_path):
    rid = s.simulate(RC, {"type": "tran", "stop": "1m"}, ["out"])["result_id"]
    text = s.export_csv(rid)["csv"]
    assert text.splitlines()[0].startswith("time,")
    path = tmp_path / "out" / "rc.csv"
    assert s.export_csv(rid, str(path))["rows"] > 10 and path.exists()
    ac = s.simulate(RC, {"type": "ac"}, ["out"])["result_id"]
    assert "v(out) dB" in s.export_csv(ac)["csv"].splitlines()[0]


@pytest.mark.ngspice
def test_simulation_error_has_hints():
    with pytest.raises(RuntimeError) as exc:
        s.simulate("t\nV1 a 0 1\nD1 a 0 NOPE\n", check=False)
    assert "ngspice" in str(exc.value)


def test_to_multisim_writes_file(tmp_path):
    out = s.to_multisim(DIVIDER + ".op\n", str(tmp_path / "divider"))
    assert out["written"].endswith("divider.cir")
    assert (tmp_path / "divider.cir").read_text().startswith("Divider")


def test_from_multisim_tool():
    out = s.from_multisim("t\nV1 a 0 5\nR1 a 0 1MΩ\n")
    assert "R1 a 0 1meg" in out["netlist"]


# ----------------------------------------------------------------------
# End to end over stdio, the way an MCP client talks to the server.
# ----------------------------------------------------------------------


def _payload(result):
    if getattr(result, "structuredContent", None):
        data = result.structuredContent
        return data.get("result", data) if isinstance(data, dict) and set(data) == {"result"} else data
    return json.loads(result.content[0].text)


@pytest.mark.ngspice
async def test_stdio_end_to_end():
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "multisim_spice_mcp"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert {"simulate", "measure", "get_template", "to_multisim", "from_multisim"} <= tools
            tpl = _payload(await session.call_tool("get_template", {"name": "rc_lowpass"}))
            sim = _payload(
                await session.call_tool(
                    "simulate",
                    {
                        "netlist": tpl["netlist"],
                        "analysis": tpl["suggested_analysis"],
                        "probes": ["out"],
                    },
                )
            )
            assert sim["signals"]["out"]["upper_3db_frequency"] == pytest.approx(1591.5, rel=0.02)
            m = _payload(
                await session.call_tool(
                    "measure",
                    {
                        "result_id": sim["result_id"],
                        "signal": "out",
                        "measurement": "gain_db_at",
                        "at": "1.5915k",
                    },
                )
            )
            assert m["value"] == pytest.approx(-3.01, abs=0.05)
