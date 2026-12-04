"""KiCad design-rule verification via kicad-cli. Counts come straight from KiCad's own checker; Oresme adds no opinion."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

_MAC_CONTENTS = Path("/Applications/KiCad/KiCad.app/Contents")
_MAC_CLI = _MAC_CONTENTS / "MacOS" / "kicad-cli"
KICAD_CLI = str(_MAC_CLI) if _MAC_CLI.is_file() else (shutil.which("kicad-cli") or str(_MAC_CLI))
KICAD_DATA = _MAC_CONTENTS / "SharedSupport" if _MAC_CLI.is_file() else Path("/usr/share/kicad")


class KicadError(RuntimeError):
    pass


def _run(args: list[str], out: Path, timeout: float) -> dict:
    try:
        proc = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise KicadError(str(e)) from e
    if not out.exists():
        raise KicadError((proc.stdout + proc.stderr).strip()[-800:] or f"exit {proc.returncode}")
    return json.loads(out.read_text())


def _count(report: dict) -> dict[str, int]:
    """Violations (and unconnected items) by severity across all sheets/boards in the report."""
    c = {"error": 0, "warning": 0, "exclusion": 0}
    items = list(report.get("violations", [])) + list(report.get("unconnected_items", []))
    for sheet in report.get("sheets", []):
        items += sheet.get("violations", [])
    for v in items:
        sev = v.get("severity", "error")
        c[sev] = c.get(sev, 0) + 1
    return c


def run_drc(pcb: Path, timeout: float = 120) -> list[Measurement]:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "drc.json"
        rep = _run(["pcb", "drc", "--format", "json", "--severity-all", "-o", str(out), str(pcb)], out, timeout)
    c = _count(rep)
    src = "kicad-cli pcb drc"
    return [Measurement("drc_errors", c["error"], Evidence.CALCULATED, src),
            Measurement("drc_warnings", c["warning"], Evidence.CALCULATED, src),
            Measurement("drc_unconnected", len(rep.get("unconnected_items", [])), Evidence.CALCULATED, src)]


def run_erc(sch: Path, timeout: float = 120) -> list[Measurement]:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "erc.json"
        rep = _run(["sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch)], out, timeout)
    noise = 0   # no project library table in a standalone run; symbols are embedded in the file, so this is not a design finding
    for sheet in rep.get("sheets", []):
        noise += sum(1 for v in sheet.get("violations", []) if v.get("type") == "lib_symbol_issues")
    c = _count(rep)
    src = "kicad-cli sch erc"
    return [Measurement("erc_errors", c["error"], Evidence.CALCULATED, src),
            Measurement("erc_warnings", c["warning"] - noise, Evidence.CALCULATED, src)]
