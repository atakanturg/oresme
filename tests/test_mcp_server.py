"""MCP server: tool listing, ledger writes through the real tools, server-side finish gate, persistence integrity, stdio smoke."""
import json
import os
import sys

import pytest

mcp = pytest.importorskip("mcp")
anyio = pytest.importorskip("anyio")
from mcp.client import Client

from oresme.mcp.core import Service
from oresme.mcp.server import build_server
from oresme.mcp.session import Session, spec_load, spec_to_dict

PLATE = 'from build123d import *\nresult = Box(20, 20, P["h"])\n'
SPEC = {"material": "PLA", "requirements": [
    {"id": "R1", "text": "mass at most 2 g", "metric": "mass_g", "comparator": "<=", "target": 2.0},
    {"id": "R2", "text": "valid solid", "metric": "is_valid", "comparator": "==", "target": 1}]}


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("ORESME_MCP_ROOT", str(tmp_path))
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("ORESME_VISUAL_GATE", "off")


def _text(res) -> str:
    return "\n".join(getattr(c, "text", "") for c in res.content)


def _is_error(res) -> bool:
    return bool(getattr(res, "is_error", None) or getattr(res, "isError", False))


def run(coro_fn):
    return anyio.run(coro_fn)


def test_tool_listing_resources_and_prompts():
    async def go():
        async with Client(build_server(Service())) as c:
            names = {t.name for t in (await c.list_tools()).tools}
            uris = {str(r.uri) for r in (await c.list_resources()).resources}
            prompts = {p.name for p in (await c.list_prompts()).prompts}
            pb = await c.read_resource("oresme://playbook")
            return names, uris, prompts, pb
    names, uris, prompts, pb = run(go)
    assert {"new_project", "open_project", "status", "finish", "render", "set_design", "build", "fea", "verify",
            "concept", "backer", "weakest", "set_circuit", "simulate", "claim"} <= names
    assert "ask_user" not in names
    # integrity: no tool may write a measured value directly
    assert not {n for n in names if any(w in n for w in ("record", "measure", "ledger", "set_value", "set_metric"))}
    assert {"oresme://playbook", "oresme://spec-format", "oresme://tools", "oresme://knowledge/printing"} <= uris
    assert {"design", "review"} <= prompts
    assert "finish" in pb.contents[0].text


def test_measurement_writes_ledger_and_finish_gate(tmp_path):
    async def go():
        async with Client(build_server(Service())) as c:
            out = {}
            out["new"] = await c.call_tool("new_project", {"request": "a flat test plate", "spec": SPEC, "project": "plate", "playbook": False})
            out["early"] = await c.call_tool("finish", {})
            await c.call_tool("set_design", {"script": PLATE, "params": {"h": 10}})
            out["build_heavy"] = await c.call_tool("build", {})
            out["refused"] = await c.call_tool("finish", {})
            await c.call_tool("set_design", {"script": PLATE, "params": {"h": 2}})
            out["stale"] = await c.call_tool("finish", {})      # old (passing-shape) ledger is stale for the new hash
            out["build"] = await c.call_tool("build", {})
            out["ok"] = await c.call_tool("finish", {})
            return out
    out = run(go)
    proj = tmp_path / "plate"
    assert not _is_error(out["new"]) and (proj / "BRIEF.md").exists()
    assert _is_error(out["early"]) and "REFUSED" in _text(out["early"]) and "R1" in _text(out["early"])
    assert "mass_g = 4.96" in _text(out["build_heavy"])
    assert _is_error(out["refused"]) and "R1" in _text(out["refused"]) and "fail" in _text(out["refused"])
    assert _is_error(out["stale"])
    # ledger written by the build tool, stamped with the design hash, persisted and signed
    state = json.loads((proj / ".oresme" / "mcp_state.json").read_text())
    led = state["payload"]["design"]["ledger"]
    assert led["mass_g"]["value"] == pytest.approx(0.992, rel=1e-3) and led["mass_g"]["evidence"] == "calculated"
    assert state["sig"]
    assert not _is_error(out["ok"]) and "VERIFIED" in _text(out["ok"])
    assert (proj / "REPORT.md").exists() and (proj / "design.step").exists() and (proj / "design.py").exists()
    assert "Spec provenance (MCP)" in (proj / "REPORT.md").read_text()
    st = json.loads((proj / ".oresme" / "state.json").read_text())
    assert st["runs"][-1]["delivered"] is True


def test_state_survives_restart_and_tamper_is_refused(tmp_path):
    svc = Service()
    svc.new_project("a flat test plate", spec=SPEC, project="p2", playbook=False)
    svc.call("set_design", {"script": PLATE, "params": {"h": 2}})
    svc.call("build", {})
    fresh = Service()                       # new server process: state comes back from disk
    assert "PASS" in fresh.status(str(tmp_path / "p2")).text
    f = tmp_path / "p2" / ".oresme" / "mcp_state.json"
    d = json.loads(f.read_text())
    d["payload"]["design"]["ledger"]["mass_g"]["value"] = 0.001     # forge a measurement
    f.write_text(json.dumps(d))
    from oresme.mcp.session import SessionError
    with pytest.raises(SessionError, match="modified outside Oresme"):
        Service().status(str(tmp_path / "p2"))


def test_playbook_concept_gate_blocks_design(tmp_path):
    svc = Service()
    svc.new_project("a flat test plate", spec=SPEC, project="p3", playbook=True)
    r = svc.call("set_design", {"script": PLATE, "params": {"h": 2}})
    assert "concept" in r.text.lower()
    assert Session.load(tmp_path / "p3").st.script == ""


def test_spec_revision_is_recorded(tmp_path):
    svc = Service()
    svc.new_project("a flat test plate", spec=SPEC, project="p4", playbook=False)
    with pytest.raises(Exception, match="already holds"):
        svc.new_project("a flat test plate", spec=SPEC, project="p4", playbook=False)
    easy = {**SPEC, "requirements": [dict(SPEC["requirements"][0], target=50.0), SPEC["requirements"][1]]}
    r = svc.new_project("a flat test plate", spec=easy, project="p4", playbook=False, replace=True)
    assert "REVISED" in r.text
    revs = Session.load(tmp_path / "p4").meta["spec_revisions"]
    assert revs and revs[0]["changed"] == ["R1"]


def test_spec_roundtrip():
    sp, _, _ = Service.build_spec("a flat test plate", "mechanical", {**SPEC, "load_cases": [
        {"id": "LC1", "fixed": [{"axis": "x", "side": "min"}], "loads": [{"axis": "x", "side": "max", "force": [0, 0, -5]}]}],
        "manual_checks": [{"text": "looks nice"}]}, True)
    assert spec_to_dict(spec_load(spec_to_dict(sp))) == spec_to_dict(sp)


def test_unknown_metric_becomes_manual_check():
    sp, _, _ = Service.build_spec("a plate", "mechanical", {"requirements": [
        {"id": "R1", "text": "snaps shut", "metric": "snap_fit_ok", "comparator": "==", "target": 1}]}, False)
    assert not [r for r in sp.requirements if r.metric == "snap_fit_ok"]
    assert any("snaps shut" in m["text"] for m in sp.manual_checks)


def test_stdio_smoke(tmp_path):
    from mcp.client.stdio import StdioServerParameters

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "oresme.cli", "mcp", "--root", str(tmp_path)],
                                       env={**os.environ, "ORESME_CONFIG_DIR": str(tmp_path / "cfg")})
        async with Client(params) as c:
            names = {t.name for t in (await c.list_tools()).tools}
            r = await c.call_tool("new_project", {"request": "a flat test plate", "spec": SPEC, "project": "s1", "playbook": False})
            return names, r
    names, r = run(go)
    assert "finish" in names and not _is_error(r)
    assert (tmp_path / "s1" / ".oresme" / "mcp_state.json").exists()
