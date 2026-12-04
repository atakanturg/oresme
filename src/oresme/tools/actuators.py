"""Motor / actuator sizing from a curated motor DB (tools/data/motors.json). SI units unless the name says otherwise.
Everything here is evidence 'calculated'; each result lists its assumptions. DB entries flagged assumed_typical carry class-typical
numbers, not exact datasheet values: a pass is a sizing screen, not a purchase approval."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

G = 9.80665
GEAR_RATIOS = [1, 2, 3, 4, 5, 7.2, 10, 14, 15, 20, 25, 30, 40, 50, 60, 100]   # common planetary/belt/worm stock ratios
INERTIA_RATIO_MAX = 10.0   # J_load_reflected / J_rotor guideline for steppers/servos (rule of thumb, assumed)
_DB: dict | None = None


@dataclass
class ActResult:
    name: str
    value: float
    unit: str
    formula: str
    assumptions: list[str] = field(default_factory=list)
    evidence: str = "calculated"

    def __str__(self) -> str:
        return f"{self.name} = {self.value:.4g} {self.unit}  [{self.formula}]"


def motors() -> dict[str, dict]:
    global _DB
    if _DB is None:
        _DB = {m["id"]: m for m in json.loads((Path(__file__).parent / "data" / "motors.json").read_text())["motors"]}
    return _DB


def get_motor(motor: str) -> dict:
    db = motors()
    if motor in db:
        return db[motor]
    hit = [m for k, m in db.items() if k.lower() == motor.lower()]
    if hit:
        return hit[0]
    raise KeyError(f"unknown motor {motor!r}; family ids: {sorted({m['family'] for m in db.values()})}; motors: {sorted(db)}")


def family_members(family: str) -> list[dict]:
    return [m for m in motors().values() if m["family"].lower() == family.lower() or m["id"].lower() == family.lower()]


def required_torque(inertia_kgm2: float = 0.0, alpha_rad_s2: float = 0.0, mass_kg: float = 0.0, arm_m: float = 0.0,
                    friction_nm: float = 0.0, safety: float = 1.5, g: float = G) -> ActResult:
    """T = (J alpha + m g r + T_friction) * safety."""
    if safety < 1 or min(inertia_kgm2, mass_kg, arm_m) < 0:
        raise ValueError("safety must be >= 1 and inertia/mass/arm non-negative")
    T = (inertia_kgm2 * alpha_rad_s2 + mass_kg * g * arm_m + friction_nm) * safety
    return ActResult("required torque", T, "N.m", f"T = (J a + m g r + Tf) * {safety}",
                     ["rigid load, point mass at arm r", f"g = {g}", "friction torque given, constant", f"safety factor {safety} is an assumption"])


def torque_at_speed(motor: dict, rpm: float, peak: bool = False) -> float:
    """Available shaft torque at rpm: stepper pull-out curve (linear interpolation, 0 beyond the last point), else the
    stall-to-no-load line capped at the rated continuous torque (peak=True: line only)."""
    if rpm < 0:
        raise ValueError("rpm must be >= 0")
    if motor.get("ts_points"):
        pts = motor["ts_points"]
        if rpm > pts[-1][0]:
            return 0.0
        for (r0, t0), (r1, t1) in zip(pts, pts[1:]):
            if r0 <= rpm <= r1:
                return t0 + (t1 - t0) * (rpm - r0) / (r1 - r0)
        return pts[0][1]
    line = max(0.0, motor["stall_torque_nm"] * (1 - rpm / motor["no_load_rpm"]))
    return line if peak else min(line, motor["rated_torque_nm"])


def speed_limit_at_torque(motor: dict, torque_nm: float) -> float:
    """Highest rpm at which the motor still delivers torque_nm (0 if it cannot at standstill)."""
    if torque_at_speed(motor, 0.0) < torque_nm:
        return 0.0
    lo, hi = 0.0, float(motor["no_load_rpm"])
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if torque_at_speed(motor, mid) >= torque_nm else (lo, mid)
    return lo


def stepper_pullout_check(motor: str | dict, torque_nm: float, rpm: float, margin: float = 1.0) -> dict:
    m = get_motor(motor) if isinstance(motor, str) else motor
    if m["type"] != "stepper":
        raise ValueError(f"{m['id']} is not a stepper")
    avail = torque_at_speed(m, rpm)
    return {"available_nm": avail, "required_nm": torque_nm, "margin": avail / torque_nm if torque_nm > 0 else math.inf,
            "ok": avail >= torque_nm * margin, "max_rpm_at_torque": speed_limit_at_torque(m, torque_nm * margin),
            "assumptions": ["pull-out curve from the DB at its listed drive voltage and a typical microstepping driver", "resonance dips not modelled",
                            "DB curve shape is assumed_typical unless the entry says otherwise"]}


def leadscrew_drive(force_n: float, speed_mm_s: float, lead_mm: float, efficiency: float = 0.4, screw_inertia_kgm2: float = 0.0,
                    mass_kg: float = 0.0, accel_mm_s2: float = 0.0) -> dict:
    """Motor-shaft torque, rpm and reflected inertia of a lead screw: T = F p / (2 pi eta); n = v / p."""
    if not 0 < efficiency <= 1 or lead_mm <= 0:
        raise ValueError("lead > 0 and 0 < efficiency <= 1")
    p = lead_mm / 1000
    alpha = accel_mm_s2 / 1000 * 2 * math.pi / p
    J = screw_inertia_kgm2 + mass_kg * (p / (2 * math.pi)) ** 2
    return {"torque_static_nm": force_n * p / (2 * math.pi * efficiency), "rpm": speed_mm_s / lead_mm * 60, "inertia_kgm2": J, "alpha_rad_s2": alpha,
            "backdrives": efficiency > 0.5, "assumptions": [f"efficiency {efficiency} (typical trapezoidal 0.3-0.5, ball screw 0.9)", "no preload drag, axial load only",
                                                            "self-locking only if efficiency < 0.5 (rule of thumb)"]}


def belt_drive(force_n: float, speed_mm_s: float, pulley_radius_mm: float, efficiency: float = 0.95, mass_kg: float = 0.0, accel_mm_s2: float = 0.0,
               pulley_inertia_kgm2: float = 0.0) -> dict:
    r = pulley_radius_mm / 1000
    if r <= 0 or not 0 < efficiency <= 1:
        raise ValueError("pulley radius > 0 and 0 < efficiency <= 1")
    return {"torque_static_nm": force_n * r / efficiency, "rpm": speed_mm_s / 1000 / r * 60 / (2 * math.pi), "inertia_kgm2": pulley_inertia_kgm2 + mass_kg * r * r,
            "alpha_rad_s2": accel_mm_s2 / 1000 / r, "backdrives": True,
            "assumptions": [f"belt efficiency {efficiency}", "no belt stretch / tooth-skip limit checked", "pulley pitch radius given"]}


def select_ratio(motor: str | dict, load_torque_nm: float, load_rpm: float, load_inertia_kgm2: float = 0.0, efficiency: float = 0.9,
                 safety: float = 1.5, ratios: list[float] | None = None) -> dict:
    """Smallest stock ratio where motor torque (with safety) is available at the motor speed and reflected inertia is within INERTIA_RATIO_MAX."""
    m = get_motor(motor) if isinstance(motor, str) else motor
    rows = []
    for n in ratios or GEAR_RATIOS:
        eff = 1.0 if n == 1 else efficiency
        T_m, rpm_m = load_torque_nm * safety / (n * eff), load_rpm * n
        avail = torque_at_speed(m, rpm_m)
        J_rot = (m.get("rotor_inertia_kgcm2") or 0) * 1e-4
        jr = load_inertia_kgm2 / n**2 / J_rot if J_rot else None
        ok = avail >= T_m and (jr is None or jr <= INERTIA_RATIO_MAX)
        rows.append({"ratio": n, "motor_torque_nm": T_m, "motor_rpm": rpm_m, "available_nm": avail, "inertia_ratio": jr, "ok": ok})
    best = next((r for r in rows if r["ok"]), None)
    return {"best": best, "table": rows, "assumptions": [f"gearbox efficiency {efficiency}", f"inertia ratio limit {INERTIA_RATIO_MAX} (rule of thumb)",
                                                         "backlash and gearbox torque rating not checked"]}


def rms_torque(segments: list[tuple[float, float]]) -> float:
    """segments [(torque_nm, seconds), ...] -> RMS torque over the cycle."""
    t = sum(s for _, s in segments)
    if t <= 0:
        raise ValueError("cycle time must be > 0")
    return math.sqrt(sum(T * T * s for T, s in segments) / t)


def motor_thermal_check(motor: str | dict, torque_rms_nm: float, ambient_c: float = 25.0, derate: float = 1.0) -> dict:
    """Continuous-torque check (T_rms <= rated) plus winding temperature T = Ta + (T/kt)^2 R Rth when the DB has kt, R and Rth."""
    m = get_motor(motor) if isinstance(motor, str) else motor
    rated = m.get("rated_torque_nm", 0) * derate
    out = {"rated_nm": rated, "torque_ok": torque_rms_nm <= rated, "winding_c": None, "temp_ok": None,
           "assumptions": [f"derate {derate}", "rated continuous torque from the DB (assumed_typical unless exact)", "steady state, still air"]}
    if m.get("kt_nm_a") and m.get("resistance_ohm") and m.get("rth_c_w"):
        I = torque_rms_nm / m["kt_nm_a"]
        phases = 2 if m.get("type") == "stepper" else 1   # stepper kt = holding torque / rated current with BOTH phases on: loss = 2 I^2 R (calibration fix; was 1 phase)
        out["winding_c"] = ambient_c + phases * I * I * m["resistance_ohm"] * m["rth_c_w"]
        out["temp_ok"] = out["winding_c"] <= m["tmax_winding_c"]
        out["assumptions"] += ["copper loss only (no iron/driver loss; steppers: 2 phases), R at 25 C (hot R is ~30 % higher), Rth from the DB"]
    out["ok"] = out["torque_ok"] and out["temp_ok"] is not False
    return out


def battery_runtime(capacity_mah: float, voltage_v: float, avg_power_w: float, usable_fraction: float = 0.8, efficiency: float = 0.85) -> ActResult:
    if avg_power_w <= 0:
        raise ValueError("power must be > 0")
    h = capacity_mah / 1000 * voltage_v * usable_fraction * efficiency / avg_power_w
    return ActResult("battery runtime", h, "h", "t = C V u eta / P",
                     [f"usable fraction {usable_fraction}", f"converter/driver efficiency {efficiency}", "nominal voltage, no Peukert or cold derating", "constant average power"])


@dataclass
class Sizing:
    metrics: dict[str, float]
    lines: list[str]
    assumptions: list[str]
    ok: bool


def size_load_case(case: dict, motor: str, ratio: float = 1.0) -> Sizing:
    """Evaluate a spec-owned actuator case on one DB motor. case: {mass_kg, speed_mm_s, accel_mm_s2?, vertical?, friction_coeff?, safety?, drive:{...}}.
    motor_torque_margin = available / (required * safety) at the required speed (>= 1 passes); motor_speed_margin = max rpm at that torque / required rpm."""
    m = get_motor(motor)
    mass, v, a = float(case["mass_kg"]), float(case["speed_mm_s"]), float(case.get("accel_mm_s2", 0))
    safety, vertical, mu = float(case.get("safety", 1.5)), bool(case.get("vertical", True)), float(case.get("friction_coeff", 0.1))
    F = mass * (G + a / 1000) if vertical else mass * (a / 1000 + mu * G)
    d = dict(case.get("drive") or {"type": "belt", "pulley_radius_mm": 6.37})
    kind = d.pop("type", "belt")
    if kind == "leadscrew":
        dr = leadscrew_drive(F, v, mass_kg=mass, accel_mm_s2=a, **{k: x for k, x in d.items() if k in ("lead_mm", "efficiency", "screw_inertia_kgm2")})
    elif kind == "belt":
        dr = belt_drive(F, v, mass_kg=mass, accel_mm_s2=a, **{k: x for k, x in d.items() if k in ("pulley_radius_mm", "efficiency", "pulley_inertia_kgm2")})
    else:
        raise ValueError(f"unknown drive type {kind!r} (leadscrew|belt)")
    geff = 1.0 if ratio == 1 else float(case.get("gearbox_efficiency", 0.9))
    T_load = dr["torque_static_nm"]
    T_acc = dr["inertia_kgm2"] * dr["alpha_rad_s2"]
    T_motor = (T_load + T_acc) / (ratio * geff)
    J_rot = (m.get("rotor_inertia_kgcm2") or 0) * 1e-4
    T_acc_rot = J_rot * dr["alpha_rad_s2"] * ratio    # motor rotor accelerates ratio x faster than the drive shaft
    T_req = (T_motor + T_acc_rot) * safety
    rpm = dr["rpm"] * ratio
    avail = torque_at_speed(m, rpm)
    t_margin = avail / T_req if T_req > 0 else math.inf
    rpm_max = speed_limit_at_torque(m, T_req)
    s_margin = rpm_max / rpm if rpm > 0 else math.inf
    jr = (dr["inertia_kgm2"] / ratio**2 / J_rot) if J_rot else None
    ok = t_margin >= 1 and s_margin >= 1
    lines = [f"motor {m['id']} ({m['name']}) ratio {ratio:g}: load force {F:.2f} N, drive torque {T_load:.4g} N.m + accel {T_acc:.3g} N.m",
             f"required motor torque (incl. rotor accel, safety {safety}) = {T_req:.4g} N.m at {rpm:.0f} rpm; available {avail:.4g} N.m",
             f"motor_torque_margin = {t_margin:.3g}, motor_speed_margin = {s_margin:.3g} (max {rpm_max:.0f} rpm at that torque)"]
    if jr is not None:
        lines.append(f"inertia ratio load/rotor = {jr:.2f} (guideline <= {INERTIA_RATIO_MAX:g}) {'ok' if jr <= INERTIA_RATIO_MAX else 'HIGH'}")
    if m["type"] == "stepper":
        lines.append(f"stepper holding torque {m['holding_torque_nm']} N.m; do not size to holding torque alone")
    if m.get("assumed_typical"):
        lines.append(f"NOTE DB entry is assumed_typical (verify at {m['source']})")
    th = motor_thermal_check(m, T_motor)
    if not th["ok"]:
        lines.append(f"THERMAL: continuous torque {T_motor:.3g} N.m vs rated {th['rated_nm']:.3g}" + (f", winding {th['winding_c']:.0f} C" if th["winding_c"] else ""))
    assumptions = [f"safety factor {safety}", f"gearbox efficiency {geff}", "load modelled as a point mass on the drive", "constant-speed cruise point (accel torque added)",
                   "torque-speed data from the motor DB"] + dr["assumptions"] + ["motor DB entry is assumed_typical" if m.get("assumed_typical") else "motor DB entry is exact datasheet data"]
    return Sizing({"motor_torque_margin": t_margin, "motor_speed_margin": s_margin, "motor_thermal_ok": 1.0 if th["ok"] else 0.0}, lines, assumptions, ok)
