"""`oresme ui`: a local web app (stdlib WSGI, no extra dependencies). Binds 127.0.0.1 only, no cloud, no telemetry.

The WSGI `App` is a plain callable so tests drive it in-process. Mutating requests need the per-run token (header
X-Oresme-Token, embedded in the served page) and a loopback Host/Origin, which blocks CSRF and DNS rebinding.
Long work (create / edit / export / print) runs in a background thread; the page polls /api/jobs/<id>?since=N for the
agent's on_event lines."""
from __future__ import annotations

import json
import mimetypes
import re
import secrets
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from . import config, detect, project as P

UI_DIR = Path(__file__).parent / "ui"
STATIC_DIR = Path(__file__).parent / "static"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
EVIDENCE = ("assumed", "calculated", "simulated", "needs_physical_test", "needs_certification")
ROW = re.compile(r"^(PASS|FAIL|UNMEASURED|ADVICE|MANUAL)\s+([^:]+):\s*(.*?)(?:\s*->\s*(.*?))?(?:\s*\[(\w+)(?: via (.*))?\])?$")
ROW_TARGET = re.compile(r" {2}\(needs ((?:<=|>=|==|<|>) .+)\)$")


class HttpError(Exception):
    def __init__(self, code: int, msg: str):
        self.code, self.msg = code, msg


def parse_report(md: str) -> dict:
    """Pull the requirement rows and the 'what was NOT verified' lists out of REPORT.md (best effort, raw text kept)."""
    reqs = []
    blk = re.search(r"## Requirements and hard process rules\s*```\n(.*?)```", md, re.S)
    for line in (blk.group(1).splitlines() if blk else []):
        line = line.strip()
        target = ROW_TARGET.search(line)
        m = ROW.match(line[:target.start()] if target else line)
        if m:
            st, rid, text, val, ev, via = m.groups()
            reqs.append({"status": st, "id": rid.strip(), "text": text.strip(), "value": val or "",
                         "target": target.group(1) if target else "",
                         "evidence": ev if ev in EVIDENCE else "", "via": via or ""})

    def bullets(title):
        m = re.search(rf"## {re.escape(title)}[^\n]*\n(.*?)(?=\n## |\Z)", md, re.S)
        return [l[2:].strip() for l in (m.group(1).splitlines() if m else []) if l.startswith("- ") and l.strip() != "- none"]
    status = re.search(r"\*\*Status: (.*?)\*\*", md)
    return {"status": status.group(1) if status else "", "requirements": reqs,
            "not_verified": bullets("Assumptions and limits") + bullets("Open items") + bullets("Manual checks")
            + bullets("Scope of verification"), "advisories": bullets("Advisories"),
            "brief_details": bullets("Assumptions made on your behalf")}


def project_view(d: Path) -> dict:
    st = P.load_state(d)
    last = (st.get("runs") or [{}])[-1]
    rep = (d / "REPORT.md").read_text() if (d / "REPORT.md").exists() else ""
    ex = d / "export"
    files = sorted(f.name for f in ex.iterdir() if f.is_file()) if ex.exists() else []
    svgs = sorted(f"svg/{f.name}" for f in (ex / "svg").glob("*.svg")) if (ex / "svg").exists() else []
    hist = sorted(p.name for p in (d / "history").iterdir()) if (d / "history").exists() else []
    try:
        changed = P.user_changes(d, st)
    except Exception:
        changed = []
    return {"name": d.name, "discipline": st.get("discipline"), "request": st.get("request", ""),
            "delivered": last.get("delivered"), "runs": st.get("runs", []), "changes": st.get("changes", []),
            "report_md": rep, "report": parse_report(rep), "exports": files + svgs, "history": hist, "user_changes": changed,
            "has_glb": "model.glb" in files, "previews": [f for f in files if f.endswith(".png")], "svgs": svgs,
            "print_md": (d / "PRINT.md").read_text() if (d / "PRINT.md").exists() else ""}


def default_provider(cfg: dict):
    from types import SimpleNamespace
    from .cli import _provider
    return _provider(SimpleNamespace(provider=None, model=None))


def run_print(d: Path, layer: float = 0.2, infill: float = 0.15) -> dict:
    from oresme.tools.print3d import export_print
    step = d / "design.step"
    if not step.exists():
        raise P.AppError("no design.step in the project; build the part first")
    r = export_print(d, d / "print", step, layer, infill)
    if not r["details"]:
        return {"printable": False, "text": "Not a printable-polymer project (metal/CNC material): nothing to do."}
    (d / "PRINT.md").write_text((d / "print" / "PRINT.md").read_text())
    b, sl = r["details"]["orientation"], r["details"]["slice"] or {}
    return {"printable": True, "orientation": b["label"], "support_pct": round(b["support_fraction"] * 100, 1),
            "bed_mm2": round(b["bed_contact_mm2"]), "bridge_mm": round(b["longest_bridge_mm"], 1), "slice": sl.get("stats"),
            "slicer": "sliced" if sl.get("stats") else "no slicer installed: estimates only (assumed)", "warnings": r["details"]["warnings"]}


class Job:
    def __init__(self, kind: str, project: str = ""):
        self.id, self.kind, self.project = secrets.token_hex(6), kind, project
        self.events: list[str] = []
        self.status, self.result, self.error = "running", None, ""
        self.started = time.time()

    def emit(self, msg: str) -> None:
        self.events.append(str(msg))

    def view(self, since: int = 0) -> dict:
        status = self.status
        end = len(self.events)
        return {"id": self.id, "kind": self.kind, "project": self.project, "status": status, "error": self.error,
                "result": self.result, "events": self.events[since:end], "next": end}


class App:
    def __init__(self, token: str | None = None, provider_factory: Callable = default_provider, detector: Callable = detect.detect_all,
                 opener: Callable = P.open_in_app, printer: Callable = run_print, exporter: Callable | None = None,
                 sync: bool = False):
        self.token = token or secrets.token_urlsafe(24)
        self.provider_factory, self.detector, self.opener, self.printer = provider_factory, detector, opener, printer
        self.exporter, self.sync = exporter, sync       # sync=True runs jobs inline (tests)
        self.jobs: dict[str, Job] = {}
        self.busy: set[str] = set()
        self.lock = threading.Lock()

    # ------------------------------------------------------------ plumbing
    def projects_dir(self) -> Path:
        return config.projects_dir()

    def project_path(self, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name) or name.startswith("."):
            raise HttpError(400, "bad project name")
        d = self.projects_dir() / name
        if not (d / ".oresme" / "state.json").exists():
            raise HttpError(404, "no such project")
        return d

    def start_job(self, kind: str, project: str, fn: Callable[[Job], object], busy_key: str) -> Job:
        with self.lock:
            if busy_key in self.busy:
                raise HttpError(409, "something is already running for this project")
            self.busy.add(busy_key)
        job = Job(kind, project)
        self.jobs[job.id] = job

        def work():
            try:
                job.result = fn(job)
                job.status = "done"
            except (P.AppError, ValueError, OSError) as e:
                job.error = str(e)
                job.status = "error"
            except Exception as e:      # never leave a job hanging; the message is shown to the user
                job.error = f"{type(e).__name__}: {e}"
                job.status = "error"
            finally:
                with self.lock:
                    self.busy.discard(busy_key)
        if self.sync:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()
        return job

    def outcome(self, o: P.Outcome) -> dict:
        return {"project": o.project.name, "delivered": o.result.delivered, "summary": o.summary, "opened": o.opened}

    # ------------------------------------------------------------ routes
    def api_get(self, path: str, q: dict):
        if path == "/api/state":
            cfg = config.load()
            return {"config": cfg, "configured": config.exists(), "projects_dir": str(config.projects_dir(cfg)),
                    "providers": [{"name": p.name, "found": p.found, "auth": p.auth, "usable": p.usable, "models": p.models,
                                   "note": p.note} for p in self.detector()],
                    "projects": P.list_projects(config.projects_dir(cfg)), "disciplines": list(P.DISCIPLINES)}
        if path == "/api/projects":
            return P.list_projects(self.projects_dir())
        m = re.fullmatch(r"/api/jobs/([0-9a-f]+)", path)
        if m:
            job = self.jobs.get(m.group(1))
            if not job:
                raise HttpError(404, "no such job")
            return job.view(int(q.get("since", ["0"])[0] or 0))
        m = re.fullmatch(r"/api/projects/([^/]+)", path)
        if m:
            return project_view(self.project_path(m.group(1)))
        raise HttpError(404, "not found")

    def api_post(self, path: str, body: dict):
        if path == "/api/config":
            cfg = config.load()
            for k in ("provider", "model", "projects_dir"):
                if isinstance(body.get(k), str):
                    cfg[k] = body[k]
            if isinstance(body.get("editors"), dict):
                cfg["editors"].update({str(k): str(v) for k, v in body["editors"].items()})
            config.save(cfg)
            return {"ok": True}
        if path == "/api/coach":   # deterministic: no provider call. Without answers -> the ranked questions; with answers -> brief + ideal prompt
            from oresme.harness.coach import plan_questions, run_coach
            request = str(body.get("request", "")).strip()
            if not request:
                raise HttpError(400, "describe what you want to make")
            ans = body.get("answers")
            if not isinstance(ans, dict) and not body.get("defaults"):
                return {"questions": [q.to_dict() for q in plan_questions(request)]}
            return run_coach(request, {str(k): str(v) for k, v in (ans or {}).items()}, bool(body.get("defaults"))).to_dict()
        if path == "/api/projects":
            request = str(body.get("request", "")).strip()
            if not request:
                raise HttpError(400, "describe what you want to make")
            dis = body.get("discipline") or None
            if dis not in (None, *P.DISCIPLINES):
                raise HttpError(400, "unknown discipline")
            answers = body.get("coach_answers")
            brief = None
            if answers is not None:
                if not isinstance(answers, dict) or not all(isinstance(value, str) for value in answers.values()):
                    raise HttpError(400, "brief answers must be text")
                from oresme.harness.coach import run_coach
                brief = run_coach(request, answers, use_defaults=True).brief
            prov, pname = self.provider_factory(config.load())
            parent = self.projects_dir()
            return self.start_job("create", "", lambda job: self.outcome(P.create(
                request, prov, parent, dis, 25, None, job.emit, True, provider_name=pname, brief=brief)), "new:" + request[:40]).view()
        m = re.fullmatch(r"/api/projects/([^/]+)/(edit|open|export|print)", path)
        if not m:
            raise HttpError(404, "not found")
        name, action = m.groups()
        d = self.project_path(name)
        if action == "open":
            cmd = self.opener(d, P.load_state(d))
            return {"opened": cmd, "message": f"opened with: {cmd}" if cmd else f"nothing to open here (macOS only); files are in {d}"}
        if action == "edit":
            change = str(body.get("change", "")).strip()
            if not change:
                raise HttpError(400, "describe the change")
            prov, _ = self.provider_factory(config.load())
            return self.start_job("edit", name, lambda job: self.outcome(P.edit(d, change, prov, 25, job.emit, True)), name).view()
        if action == "export":
            from oresme.export import export_project
            fn = self.exporter or export_project
            return self.start_job("export", name, lambda job: {"files": {k: v if isinstance(v, str) else "FAILED" for k, v in fn(d)["files"].items()}}, name).view()
        try:
            layer, infill = float(body.get("layer_height", 0.2)), float(body.get("infill", 0.15))
        except (TypeError, ValueError):
            raise HttpError(400, "layer_height and infill must be numbers")
        if not (0.04 <= layer <= 1.0 and 0 <= infill <= 1):
            raise HttpError(400, "layer_height 0.04-1.0 mm, infill 0-1")
        return self.start_job("print", name, lambda job: self.printer(d, layer, infill), name).view()

    def serve_file(self, path: str):
        m = re.fullmatch(r"/files/([^/]+)/(.+)", path)
        d = self.project_path(urllib.parse.unquote(m.group(1)))
        rel = Path(urllib.parse.unquote(m.group(2)))
        f = (d / rel).resolve()
        allowed = rel.parts[0] in ("export", "print") or (len(rel.parts) == 1 and rel.name in ("REPORT.md", "PRINT.md"))
        root = (d / rel.parts[0]).resolve() if len(rel.parts) > 1 else d.resolve()
        if not allowed or rel.parts[0].startswith(".") or (root != f.parent and root not in f.parents) or not f.is_file():
            raise HttpError(404, "not found")
        dl = ("Content-Disposition", f'attachment; filename="{f.name}"') if rel.suffix in (".step", ".3mf", ".zip", ".csv", ".dxf") else None
        return f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream", dl

    # ------------------------------------------------------------ WSGI
    def __call__(self, environ, start_response):
        try:
            code, ctype, data, extra = self.dispatch(environ)
        except HttpError as e:
            code, ctype, data, extra = e.code, "application/json", json.dumps({"error": e.msg}).encode(), None
        except P.AppError as e:
            code, ctype, data, extra = 400, "application/json", json.dumps({"error": str(e)}).encode(), None
        headers = [("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                   ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                   ("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                    "script-src 'self'; connect-src 'self' blob: data:; worker-src blob:; frame-ancestors 'none'")]
        if extra:
            headers.append(extra)
        start_response({200: "200 OK", 400: "400 Bad Request", 403: "403 Forbidden", 404: "404 Not Found", 409: "409 Conflict",
                        413: "413 Too Large"}.get(code, f"{code} Error"), headers)
        return [data]

    def dispatch(self, environ):
        if urllib.parse.urlparse("//" + environ.get("HTTP_HOST", "")).hostname not in LOOPBACK:
            raise HttpError(403, "loopback host only")
        method, path = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "/")
        q = urllib.parse.parse_qs(environ.get("QUERY_STRING", ""))
        js = lambda o: (200, "application/json", json.dumps(o).encode(), None)
        if method == "GET":
            if path == "/":
                page = (UI_DIR / "index.html").read_text().replace("__TOKEN__", self.token)
                return 200, "text/html; charset=utf-8", page.encode(), None
            if path in ("/app.js", "/app.css"):
                return 200, mimetypes.guess_type(path)[0] or "text/plain", (UI_DIR / path[1:]).read_bytes(), None
            if path == "/model-viewer.min.js":
                return 200, "text/javascript", (STATIC_DIR / "model-viewer.min.js").read_bytes(), None
            if path.startswith("/files/"):
                data, ct, extra = self.serve_file(path)
                return 200, ct, data, extra
            return js(self.api_get(path, q))
        if method == "POST":
            origin = environ.get("HTTP_ORIGIN")
            if origin and urllib.parse.urlparse(origin).hostname not in {"127.0.0.1", "localhost", "::1"}:
                raise HttpError(403, "cross-origin request refused")
            if not secrets.compare_digest(environ.get("HTTP_X_ORESME_TOKEN", ""), self.token):
                raise HttpError(403, "missing or wrong token; reload the page")
            n = int(environ.get("CONTENT_LENGTH") or 0)
            if n > 200_000:
                raise HttpError(413, "request too large")
            try:
                body = json.loads(environ["wsgi.input"].read(n) or b"{}")
            except ValueError:
                raise HttpError(400, "body must be JSON")
            if not isinstance(body, dict):
                raise HttpError(400, "body must be a JSON object")
            return js(self.api_post(path, body))
        raise HttpError(404, "not found")


def serve(port: int = 0, open_browser: bool = True) -> int:
    import webbrowser
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    class Quiet(WSGIRequestHandler):
        def log_message(self, *a):
            pass

    class Threaded(ThreadingMixIn, WSGIServer):
        daemon_threads = True
    app = App()
    srv = make_server("127.0.0.1", port, app, server_class=Threaded, handler_class=Quiet)
    url = f"http://127.0.0.1:{srv.server_port}/"
    print(f"Oresme UI at {url}  (local only; Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
