"""In-process tests of the local web app (WSGI callable; no socket is bound, no real AI)."""
import io
import json
import sys
from pathlib import Path

import pytest

from oresme.app import config, detect, project as P
from oresme.app.server import App, parse_report
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.validation import Measurement, validate

sys.path.insert(0, str(Path(__file__).parent))
from test_app_project import CUP, SPEC, Script, tool  # noqa: E402


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ORESME_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(P, "freecad_convert", lambda step, out: out.write_bytes(b"fcstd") or True)
    config.save({**config.load(), "provider": "script", "projects_dir": str(tmp_path / "proj")})


def call(app, method, path, body=None, token=True, host="127.0.0.1:5000", origin=None):
    raw = json.dumps(body).encode() if body is not None else b""
    env = {"REQUEST_METHOD": method, "PATH_INFO": path.split("?")[0], "QUERY_STRING": path.partition("?")[2], "HTTP_HOST": host,
           "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw)}
    if token:
        env["HTTP_X_ORESME_TOKEN"] = app.token
    if origin:
        env["HTTP_ORIGIN"] = origin
    out = {}
    data = b"".join(app(env, lambda s, h: out.update(status=int(s[:3]), headers=dict(h))))
    return out["status"], out["headers"], data


def jcall(*a, **k):
    s, h, d = call(*a, **k)
    return s, json.loads(d)


def fake_app(responses=None):
    prov = Script(responses or ["mechanical", SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")])
    ok = detect.ProviderInfo("script", True, "ok")
    return App(provider_factory=lambda cfg: (prov, "script"), detector=lambda: [ok], sync=True), prov


def test_page_has_token_and_security_headers():
    app, _ = fake_app()
    s, h, d = call(app, "GET", "/")
    assert s == 200 and app.token.encode() in d and b"__TOKEN__" not in d
    assert "script-src 'self'" in h["Content-Security-Policy"]
    assert call(app, "GET", "/model-viewer.min.js")[0] == 200


def test_rejects_non_loopback_host_missing_token_and_foreign_origin():
    app, _ = fake_app()
    assert call(app, "GET", "/api/state", host="evil.example.com")[0] == 403
    assert call(app, "GET", "/api/state", host="localhost:1")[0] == 200
    assert call(app, "POST", "/api/config", {"model": "x"}, token=False)[0] == 403
    assert call(app, "POST", "/api/config", {"model": "x"}, origin="https://evil.example.com")[0] == 403
    assert call(app, "POST", "/api/config", {"model": "x"}, origin="http://127.0.0.1:5000")[0] == 200


def test_state_lists_providers_without_secrets():
    app, _ = fake_app()
    s, j = jcall(app, "GET", "/api/state")
    assert s == 200 and j["configured"] and j["providers"][0]["usable"] and j["projects"] == []


def test_create_streams_events_then_project_view_and_files(tmp_path):
    app, prov = fake_app()
    s, job = jcall(app, "POST", "/api/projects", {"request": "a cup 40 mm wide"})
    assert s == 200 and job["status"] == "done", job
    assert any("discipline" in e for e in job["events"]) and job["result"]["delivered"]
    s, again = jcall(app, "GET", f"/api/jobs/{job['id']}?since={job['next']}")
    assert again["events"] == []
    s, p = jcall(app, "GET", "/api/projects/a-cup-40-mm-wide")
    assert p["discipline"] == "mechanical" and p["delivered"] is True
    assert p["report"]["requirements"] and {"R1", "R2"} <= {r["id"] for r in p["report"]["requirements"]}
    assert p["report"]["not_verified"]
    assert (tmp_path / "proj" / "a-cup-40-mm-wide" / "design.step").exists()
    s, lst = jcall(app, "GET", "/api/projects")
    assert [r["name"] for r in lst] == ["a-cup-40-mm-wide"]


def test_guided_build_keeps_original_request_and_default_provenance():
    create = [SPEC, tool("set_design", script=CUP, params={"wall": 2.0}), tool("build"), tool("finish")]
    edit = [SPEC, tool("set_design", script=CUP, params={"wall": 3.0}), tool("build"), tool("finish")]
    app, provider = fake_app(create + edit)
    request = "A small cup"
    status, job = jcall(app, "POST", "/api/projects", {
        "request": request, "discipline": "mechanical", "coach_answers": {"process": "Printed in PLA"},
    })
    assert status == 200 and job["status"] == "done", job
    name = job["result"]["project"]
    assert name == "a-small-cup"
    _, project = jcall(app, "GET", f"/api/projects/{name}")
    assert project["request"] == request
    brief = json.loads((config.projects_dir() / name / ".oresme" / "brief.json").read_text())
    assert any(row["source"] == "user" and row["answer"] == "Printed in PLA" for row in brief["answers"])
    assert any(row["source"] == "default" for row in brief["answers"])
    assert any("Printed in PLA (you answered)" in detail for detail in project["report"]["brief_details"])
    status, job = jcall(app, "POST", f"/api/projects/{name}/edit", {"change": "Make the wall thicker"})
    assert status == 200 and job["status"] == "done", job
    assert "Printed in PLA [user]" in provider.seen[len(create)][-1].content


def test_failure_becomes_job_error_not_crash():
    app, _ = fake_app(["mechanical", "not a spec at all"])
    s, job = jcall(app, "POST", "/api/projects", {"request": "a cup"})
    assert s == 200 and job["status"] == "error" and job["error"]


def test_validation_errors():
    app, _ = fake_app()
    assert call(app, "POST", "/api/projects", {"request": "  "})[0] == 400
    assert call(app, "POST", "/api/projects", {"request": "x", "discipline": "magic"})[0] == 400
    assert call(app, "POST", "/api/projects/..%2Fx/open", {})[0] in (400, 404)
    assert call(app, "GET", "/api/projects/nope")[0] == 404
    assert call(app, "GET", "/api/jobs/abcd")[0] == 404


def test_file_serving_is_confined(tmp_path):
    app, _ = fake_app()
    jcall(app, "POST", "/api/projects", {"request": "a cup"})
    d = tmp_path / "proj" / "a-cup"
    (d / "export").mkdir()
    (d / "export" / "model.stl").write_bytes(b"solid")
    (d / "secret.txt").write_text("no")
    assert call(app, "GET", "/files/a-cup/export/model.stl")[2] == b"solid"
    assert call(app, "GET", "/files/a-cup/REPORT.md")[0] == 200
    assert call(app, "GET", "/files/a-cup/secret.txt")[0] == 404
    assert call(app, "GET", "/files/a-cup/.oresme/state.json")[0] == 404
    assert call(app, "GET", "/files/a-cup/export/../secret.txt")[0] == 404
    assert call(app, "GET", "/files/a-cup/export/%2e%2e/secret.txt")[0] == 404


def test_edit_open_print_export_use_injected_runners(tmp_path):
    app, prov = fake_app()
    jcall(app, "POST", "/api/projects", {"request": "a cup"})
    prov.r += [SPEC, tool("set_design", script=CUP, params={"wall": 3.0}), tool("build"), tool("finish")]
    s, job = jcall(app, "POST", "/api/projects/a-cup/edit", {"change": "thicker wall"})
    assert job["status"] == "done", job
    assert P.load_state(tmp_path / "proj" / "a-cup")["changes"] == ["thicker wall"]
    calls = []
    app.opener = lambda d, st: calls.append(d.name) or "open -a FreeCAD x"
    assert jcall(app, "POST", "/api/projects/a-cup/open", {})[1]["opened"] and calls == ["a-cup"]
    app.printer = lambda d, l, i: {"printable": True, "layer": l, "infill": i}
    assert jcall(app, "POST", "/api/projects/a-cup/print", {"layer_height": 0.3})[1]["result"]["layer"] == 0.3
    assert call(app, "POST", "/api/projects/a-cup/print", {"layer_height": 9})[0] == 400
    app.exporter = lambda d: {"files": {"model.step": "model.step", "model.3mf": {"error": "x"}}}
    r = jcall(app, "POST", "/api/projects/a-cup/export", {})[1]["result"]["files"]
    assert r == {"model.step": "model.step", "model.3mf": "FAILED"}


def test_busy_project_rejects_second_job():
    app, _ = fake_app()
    gate = __import__("threading").Event()
    app.sync = False
    app.start_job("edit", "p", lambda job: gate.wait(5), "p")
    with pytest.raises(Exception, match="already running"):
        app.start_job("edit", "p", lambda job: None, "p")
    gate.set()


def test_parse_report_handles_statuses_and_evidence():
    md = ("**Status: VERIFIED against the stated requirements**\n\n## Requirements and hard process rules\n\n```\n"
          "PASS      R1: valid -> 1.0 [calculated via build123d]\nUNMEASURED R2: stiff -> n/a [needs_physical_test]\nNote: x\n```\n\n"
          "## Assumptions and limits\n\n- Nothing physically tested.\n\n## Open items\n\n- none\n")
    r = parse_report(md)
    assert [(x["status"], x["evidence"]) for x in r["requirements"]] == [("PASS", "calculated"), ("UNMEASURED", "needs_physical_test")]
    assert [(x["value"], x["target"], x["via"]) for x in r["requirements"]] == [("1.0", "", "build123d"), ("n/a", "", "")]
    assert r["not_verified"] == ["Nothing physically tested."]


def test_parse_report_roundtrips_rendered_validation_findings():
    requirements = [
        Requirement("R1", "limit deflection", "deflection", "<=", 2, "mm"),
        Requirement("R2", "check stiffness", "stiffness", ">=", 5, "N/mm"),
    ]
    source = "CalculiX [static [load case 1]]"
    report = validate(requirements, [Measurement("deflection", 1.5, Evidence.SIMULATED, source)])
    md = f"## Requirements and hard process rules\n\n```\n{report.render()}\n```\n"

    assert parse_report(md)["requirements"] == [
        {"status": "PASS", "id": "R1", "text": "limit deflection", "value": "1.5mm",
         "target": "<= 2mm", "evidence": "simulated", "via": source},
        {"status": "UNMEASURED", "id": "R2", "text": "check stiffness", "value": "no measurement",
         "target": ">= 5N/mm", "evidence": "", "via": ""},
    ]


def test_config_save_roundtrip(tmp_path):
    app, _ = fake_app()
    jcall(app, "POST", "/api/config", {"provider": "ollama", "model": "qwen", "projects_dir": str(tmp_path / "p2")})
    c = config.load()
    assert c["provider"] == "ollama" and c["model"] == "qwen"
