from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from oresme.harness.requirements import Evidence
from oresme.harness.validation import Measurement

NGSPICE = shutil.which("ngspice") or "/opt/homebrew/bin/ngspice"
_MEAS = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*([-+0-9.eE]+)", re.M)


class SpiceError(RuntimeError):
    pass


def run_spice(netlist: str, workdir: Path, timeout: float = 60) -> list[Measurement]:
    """Run an ngspice batch simulation and return every `.measure` result as a SIMULATED measurement.

    The netlist must contain its own analysis (.tran/.ac/.op) and `.measure` statements.
    Metric names are the lower-cased measure names.
    """
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    cir = workdir / "circuit.cir"
    cir.write_text(netlist if netlist.rstrip().lower().endswith(".end") else netlist.rstrip() + "\n.end\n")
    try:
        proc = subprocess.run([NGSPICE, "-b", str(cir)], capture_output=True, text=True,
                              timeout=timeout, cwd=workdir)
    except subprocess.TimeoutExpired as e:
        raise SpiceError(f"simulation exceeded {timeout}s") from e
    out = proc.stdout + proc.stderr
    if proc.returncode != 0 or "fatal" in out.lower() or "no such file" in out.lower():
        raise SpiceError(out.strip()[-1500:])
    results = {m.group(1).lower(): float(m.group(2)) for m in _MEAS.finditer(proc.stdout)
               if "failed" not in m.group(0).lower()}
    # ngspice prints "name = value" for each .measure; anything else matched is noise we drop below
    names = {n.lower() for n in re.findall(r"^\s*\.meas\w*\s+\w+\s+(\w+)", netlist, re.M | re.I)}
    return [Measurement(k, v, Evidence.SIMULATED, "ngspice") for k, v in results.items() if k in names]


def run_spice_vectors(netlist: str, nodes: list[str], workdir: Path, timeout: float = 60):
    """Run the analysis in the netlist and return raw vectors for `nodes` as numpy arrays.

    Returns (x, {node: values}); x is frequency (.ac) or time (.tran). AC values are complex.
    Use this instead of `.meas` for AC magnitude/phase: ngspice's `.meas` exposes only the real part.
    """
    import numpy as np

    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    body = netlist.rstrip()
    if body.lower().endswith(".end"):
        body = body[:-4].rstrip()
    is_ac = bool(re.search(r"^\s*\.ac\b", body, re.M | re.I))
    ex = [n if ("(" in n or n.startswith("@")) else f"v({n})" for n in nodes]      # a node name, or a raw ngspice expression such as i(v_vin) / @d_d1[id]
    vecs = " ".join(ex)
    saves = "".join(f"save {e}\n" for e in ex if e.startswith("@"))
    ctl = f"\n.control\nsave all\n{saves}set wr_singlescale\nset wr_vecnames\nrun\nwrdata vectors.txt {vecs}\n.endc\n.end\n"
    (workdir / "circuit.cir").write_text(body + ctl)
    try:
        proc = subprocess.run([NGSPICE, "-b", "circuit.cir"], capture_output=True, text=True,
                              timeout=timeout, cwd=workdir)
    except subprocess.TimeoutExpired as e:
        raise SpiceError(f"simulation exceeded {timeout}s") from e
    vf = workdir / "vectors.txt"
    if (proc.returncode != 0 or not vf.exists()) and "operating point" in (proc.stdout + proc.stderr) and re.search(r"^\s*\.tran\b", body, re.M | re.I) \
            and "uic" not in body.lower():
        # free-running circuits (oscillators, latches) have no DC operating point: start the transient from zero state
        return run_spice_vectors(re.sub(r"^(\s*\.tran\b.*)$", r"\1 uic", body, flags=re.M | re.I), nodes, workdir, timeout)
    if proc.returncode != 0 or not vf.exists():
        raise SpiceError((proc.stdout + proc.stderr).strip()[-1500:])
    data = np.loadtxt(vf, skiprows=1)
    x = data[:, 0]
    out = {}
    for i, n in enumerate(nodes):
        if is_ac:
            out[n] = data[:, 1 + 2 * i] + 1j * data[:, 2 + 2 * i]
        else:
            out[n] = data[:, 1 + i]
    return x, out


def ac_metrics(f, h, gains_at_hz: list[float] | None = None, windows: list | None = None) -> dict[str, float]:
    """Derived AC figures from a complex transfer vector (assumes unit AC stimulus): low-frequency gain, -3 dB
    corner, peak, and gain at requested frequencies. NaN when the quantity does not exist in the swept range."""
    import numpy as np

    f = np.asarray(f, float)
    db = 20 * np.log10(np.maximum(np.abs(h), 1e-30))
    out = {"dc_gain_db": float(db[0]), "peak_gain_db": float(db.max())}
    ref = db[0]
    idx = np.where(db <= ref - 3.0103)[0]
    if idx.size and idx[0] > 0:
        i = idx[0]
        lf0, lf1 = np.log10(f[i - 1]), np.log10(f[i])
        t = (ref - 3.0103 - db[i - 1]) / (db[i] - db[i - 1])
        out["f3db_hz"] = float(10 ** (lf0 + t * (lf1 - lf0)))
    else:
        out["f3db_hz"] = float("nan")
    ipk = int(np.argmax(db))
    out["peak_freq_hz"] = float(f[ipk])
    lo_i = np.where(db[:ipk + 1] <= db[ipk] - 3.0103)[0]
    hi_i = np.where(db[ipk:] <= db[ipk] - 3.0103)[0]
    if lo_i.size and hi_i.size:
        def cross(i0, i1):
            t = (db[ipk] - 3.0103 - db[i0]) / (db[i1] - db[i0])
            return 10 ** (np.log10(f[i0]) + t * (np.log10(f[i1]) - np.log10(f[i0])))
        a = lo_i[-1]; b = ipk + hi_i[0]
        out["bw3db_hz"] = float(cross(b - 1, b) - cross(a, a + 1))
    else:
        out["bw3db_hz"] = float("nan")
    for w in windows or []:
        sel = (f >= w[0]) & (f <= w[1])
        key = f"{w[0]:g}-{w[1]:g}"
        out[f"max_gain_db@{key}"] = float(db[sel].max()) if sel.any() else float("nan")
        out[f"min_gain_db@{key}"] = float(db[sel].min()) if sel.any() else float("nan")
    for g in gains_at_hz or []:
        out[f"gain_db@{g:g}"] = float(np.interp(np.log10(g), np.log10(f), db)) if f[0] <= g <= f[-1] else float("nan")
    return out


def run_op(netlist: str, voltages: list[str], source_currents: list[str], workdir: Path, timeout: float = 60) -> dict[str, float]:
    """DC operating point. source_currents are voltage-source refs (e.g. "V1"); the result is the current each source
    DELIVERS (positive when sourcing), computed from ngspice's i(v_V1) which is negative for a sourcing supply."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    body = netlist.rstrip()
    body = body[:-4].rstrip() if body.lower().endswith(".end") else body
    items = [f"v({n.lower()})" for n in voltages] + [f"i(v_{r.lower()})" for r in source_currents]
    ctl = "\n.control\nop\n" + "".join(f"print {it}\n" for it in items) + ".endc\n.end\n"
    (workdir / "op.cir").write_text(body + ctl)
    try:
        proc = subprocess.run([NGSPICE, "-b", "op.cir"], capture_output=True, text=True, timeout=timeout, cwd=workdir)
    except subprocess.TimeoutExpired as e:
        raise SpiceError(f"simulation exceeded {timeout}s") from e
    vals = {m.group(1).lower(): float(m.group(2)) for m in re.finditer(r"^\s*([vi]\([^)]+\))\s*=\s*([-+0-9.eE]+)", proc.stdout, re.M)}
    out = {}
    for n in voltages:
        k = f"v({n.lower()})"
        if k not in vals:
            raise SpiceError(f"no operating-point value for {k}: {(proc.stdout + proc.stderr)[-600:]}")
        out[f"v({n})"] = vals[k]
    for r in source_currents:
        k = f"i(v_{r.lower()})"
        if k not in vals:
            raise SpiceError(f"no current for source {r}: {(proc.stdout + proc.stderr)[-600:]}")
        out[f"isrc({r})"] = -vals[k]
    return out


def tran_metrics(t, v, window: list[float]) -> dict[str, float]:
    """Steady-state figures of a transient waveform over [t0, t1]: mean, peak-to-peak ripple, min, max."""
    import numpy as np
    t, v = np.asarray(t, float), np.asarray(v, float)
    sel = (t >= window[0]) & (t <= window[1])
    if not sel.any():
        return {k: float("nan") for k in ("mean_v", "ripple_pp_v", "min_v", "max_v")}
    w = v[sel]
    return {"mean_v": float(w.mean()), "ripple_pp_v": float(w.max() - w.min()), "min_v": float(w.min()), "max_v": float(w.max())}


def run_exprs(netlist: str, exprs: list[str], workdir: Path, timeout: float = 120):
    """Like run_spice_vectors for raw expressions, but also works for a DC operating point (no analysis line, or only .op):
    returns (x, {expr: array}); for .op x=[0] and every array has one element."""
    import numpy as np
    body = netlist.rstrip()
    body = body[:-4].rstrip() if body.lower().endswith(".end") else body
    if re.search(r"^\s*\.(tran|ac|dc)\b", body, re.M | re.I):
        return run_spice_vectors(body, exprs, workdir, timeout)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    body = "\n".join(l for l in body.splitlines() if not l.strip().lower().startswith(".op"))
    saves = "".join(f"save {e}\n" for e in exprs if e.startswith("@"))
    ctl = "\n.control\nsave all\n" + saves + "op\n" + "".join(f"print {e}\n" for e in exprs) + ".endc\n.end\n"
    (workdir / "op.cir").write_text(body + ctl)
    try:
        proc = subprocess.run([NGSPICE, "-b", "op.cir"], capture_output=True, text=True, timeout=timeout, cwd=workdir, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise SpiceError(f"simulation exceeded {timeout}s") from e
    vals = {m.group(1).lower(): float(m.group(2)) for m in re.finditer(r"^\s*([^\s=]+)\s*=\s*([-+0-9.eE]+)\s*$", proc.stdout, re.M)}
    out = {}
    for e in exprs:
        if e.lower() not in vals:
            raise SpiceError(f"no operating-point value for {e}: {(proc.stdout + proc.stderr)[-500:]}")
        out[e] = np.array([vals[e.lower()]])
    return np.array([0.0]), out


def run_noise(netlist: str, out_node: str, src_ref: str, f1: float, f2: float, workdir: Path, pts: int = 20, timeout: float = 120) -> dict[str, float]:
    """ngspice .noise: total output noise (V rms) over [f1, f2] and the input-referred equivalent for the AC source V_<src_ref>."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    body = netlist.rstrip()
    body = body[:-4].rstrip() if body.lower().endswith(".end") else body
    body = "\n".join(l for l in body.splitlines() if not re.match(r"\s*\.(tran|ac|dc|op|meas)", l, re.I))
    ctl = (f"\n.control\nnoise v({out_node}) v_{src_ref.lower()} dec {pts} {f1:g} {f2:g}\nsetplot noise2\n"
           "print onoise_total inoise_total\n.endc\n.end\n")
    (workdir / "noise.cir").write_text(body + ctl)
    try:
        proc = subprocess.run([NGSPICE, "-b", "noise.cir"], capture_output=True, text=True, timeout=timeout, cwd=workdir, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise SpiceError(f"simulation exceeded {timeout}s") from e
    vals = {m.group(1).lower(): float(m.group(2)) for m in re.finditer(r"^\s*(\w+)\s*=\s*([-+0-9.eE]+)", proc.stdout, re.M)}
    if "onoise_total" not in vals:
        raise SpiceError(f"noise analysis produced nothing: {(proc.stdout + proc.stderr)[-500:]}")
    return {"onoise_v": vals["onoise_total"], "inoise_v": vals.get("inoise_total", float("nan"))}
