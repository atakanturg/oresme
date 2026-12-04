"""Project sessions for the MCP server: one DesignState + tool box per project folder, persisted between server runs.

Layout of a project folder (the same one `oresme new` produces, so `oresme list/open/export/testplan` work on it):
    <project>/BRIEF.md                     deterministic brief (harness/intent.compile_offline)
    <project>/.oresme/state.json           app bookkeeping (discipline, request, installed files, runs)
    <project>/.oresme/spec.json            readable copy of the harness-owned spec (informational)
    <project>/.oresme/mcp_state.json       signed design state + measurement ledger (the source of truth for the server)
    <project>/.oresme/runs/mcp/            work directory: builds, analyses, history.jsonl, deliverable/
    <project>/design.py, design.step, REPORT.md, ...   installed only when `finish` passes the gate

Integrity: the ledger is written only by the existing tool box (agent/tools.py, agent/etools.py). The state file is HMAC-signed with a
per-user key (~/.config/oresme/mcp.key) so a ledger edited outside Oresme is detected and refused on load. This is tamper-evidence
against casual edits, not a security boundary against a local process that can read the key."""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from oresme.agent.state import DesignState
from oresme.calc.materials import get_material
from oresme.harness.history import ProjectHistory
from oresme.harness.requirements import Evidence, Requirement
from oresme.harness.spec import ProjectSpec, spec_from_dict
from oresme.harness.validation import Measurement

STATE_VERSION = 1
WORK = Path(".oresme") / "runs" / "mcp"
STATE_FILE = Path(".oresme") / "mcp_state.json"


class SessionError(Exception):
    """User-facing problem (shown to the host model as a tool error)."""


# ---------------------------------------------------------------- spec (de)serialization
def spec_to_dict(spec: ProjectSpec) -> dict:
    return dataclasses.asdict(spec)


def spec_load(d: dict) -> ProjectSpec:
    """Inverse of spec_to_dict, built on harness.spec.spec_from_dict plus the fields it does not carry."""
    spec = spec_from_dict(d)
    spec.requirements = [Requirement(**r) for r in d.get("requirements", [])]
    spec.manual_checks = list(d.get("manual_checks") or [])
    for k in ("materials", "agent_chooses_material", "service_temp_c", "detail_min", "detail_min_parts", "joints_gate", "detail_objects", "k_factor"):
        if k in d:
            setattr(spec, k, d[k])
    return spec


# ---------------------------------------------------------------- signing
def _key() -> bytes:
    base = os.environ.get("ORESME_CONFIG_DIR")
    p = (Path(base) if base else Path.home() / ".config" / "oresme") / "mcp.key"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    return p.read_text().strip().encode()


def _sign(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(_key(), blob, hashlib.sha256).hexdigest()


def _dump_state(st: DesignState) -> dict:
    return {"script": st.script, "params": st.params, "step": str(st.step) if st.step else None, "pcb": str(st.pcb) if st.pcb else None,
            "pcb_hash": st.pcb_hash, "built_hash": st.built_hash, "build_n": st.build_n, "delivered": st.delivered, "delivered_hash": st.delivered_hash,
            "pcb_fixes": list(st.pcb_fixes or []), "part_materials": st.part_materials, "robot": st.robot, "frame": st.frame,
            "concept": st.concept, "backers": st.backers, "refine_log": st.refine_log, "xchecks": getattr(st, "xchecks", []),
            "ledger": {k: {"metric": m.metric, "value": m.value, "evidence": m.evidence.value, "source": m.source, "hash": h}
                       for k, (m, h) in st.ledger.items()}}


def _restore_state(st: DesignState, d: dict) -> None:
    st.script, st.params = d.get("script", ""), {k: float(v) for k, v in (d.get("params") or {}).items()}
    st.step = Path(d["step"]) if d.get("step") else None
    st.pcb = Path(d["pcb"]) if d.get("pcb") else None
    for k in ("pcb_hash", "built_hash", "build_n", "delivered", "delivered_hash", "pcb_fixes", "part_materials", "robot", "frame",
              "concept", "backers", "refine_log"):
        if k in d:
            setattr(st, k, d[k])
    if d.get("xchecks"):
        st.xchecks = d["xchecks"]
    st.ledger = {k: (Measurement(e["metric"], float(e["value"]), Evidence(e["evidence"]), e["source"]), e["hash"])
                 for k, e in (d.get("ledger") or {}).items()}


# ---------------------------------------------------------------- session
class Session:
    def __init__(self, project: Path, spec: ProjectSpec, meta: dict):
        from oresme.agent import etools
        from oresme.agent.tools import Toolbox
        self.project = Path(project).resolve()
        self.meta = meta          # {"request", "discipline", "spec_revisions": [...], "created"}
        self.work = self.project / WORK
        self.work.mkdir(parents=True, exist_ok=True)
        self.hist = ProjectHistory(self.work)
        self.st = DesignState(spec, get_material(spec.material), self.work)
        self.box = etools.ElecBox(self.st, self.hist) if spec.discipline == "electronics" else Toolbox(self.st, self.hist)
        self.box.ask_fn = None       # the host model asks the user itself; ask_user is not exposed
        self.lock = threading.RLock()

    @property
    def spec(self) -> ProjectSpec:
        return self.st.spec

    def save(self) -> None:
        payload = {"version": STATE_VERSION, "meta": self.meta, "spec": spec_to_dict(self.spec), "design": _dump_state(self.st)}
        path = self.project / STATE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"payload": payload, "sig": _sign(payload)}, indent=1, default=str))
        tmp.replace(path)
        (self.project / ".oresme" / "spec.json").write_text(json.dumps(payload["spec"], indent=2, default=str))

    @classmethod
    def load(cls, project: Path) -> Session:
        path = Path(project) / STATE_FILE
        if not path.exists():
            raise SessionError(f"{project} is not an Oresme MCP project (no {STATE_FILE}); call new_project first")
        try:
            raw = json.loads(path.read_text())
            payload, sig = raw["payload"], raw["sig"]
        except (ValueError, KeyError, TypeError) as e:
            raise SessionError(f"{path} is unreadable: {e}") from e
        if not hmac.compare_digest(_sign(payload), str(sig)):
            raise SessionError(f"{path} was modified outside Oresme (signature mismatch). The ledger cannot be trusted; "
                               "call new_project with replace=true to start a fresh ledger for this folder.")
        s = cls(project, spec_load(payload["spec"]), payload.get("meta") or {})
        _restore_state(s.st, payload.get("design") or {})
        return s

    def revise_spec(self, spec: ProjectSpec, reason: str) -> None:
        """Replace the spec (requirements changed). Measurements stay (they are facts about a design hash) but delivery is revoked."""
        old = {r.id: f"{r.metric} {r.comparator} {r.target:g}" for r in self.spec.requirements}
        new = {r.id: f"{r.metric} {r.comparator} {r.target:g}" for r in spec.requirements}
        self.meta.setdefault("spec_revisions", []).append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": reason,
                                                            "removed": sorted(set(old) - set(new)),
                                                            "changed": sorted(k for k in set(old) & set(new) if old[k] != new[k]),
                                                            "added": sorted(set(new) - set(old))})
        self.st.spec = spec
        self.st.material = get_material(spec.material)
        self.st.delivered, self.st.delivered_hash = False, None
        self.hist.record("spec_revised", **self.meta["spec_revisions"][-1])
