"""Analyses on simulated waveforms for power supplies and analog stages. Pure numpy: every function takes vectors a ngspice run produced
and returns named figures (the harness records them as SIMULATED measurements). No figure here is an assertion about a physical board."""
from __future__ import annotations

import copy
import math

import numpy as np

NAN = float("nan")


def _win(t, window):
    t = np.asarray(t, float)
    sel = (t >= window[0]) & (t <= window[1])
    return sel


def supply_metrics(t, vout, vin, iin, iout, window) -> dict[str, float]:
    """Steady-state figures over `window`: mean/ripple of Vout, Pin/Pout from time-averaged products (so switching loss is included),
    efficiency = mean(Pout) / mean(Pin). iin = current DELIVERED by the input source (positive), iout = current into the load."""
    t, vout, vin, iin, iout = (np.asarray(a, float) for a in (t, vout, vin, iin, iout))
    s = _win(t, window)
    if s.sum() < 3:
        return {}
    tt = t[s]
    avg = lambda y: float(np.trapezoid(y[s], tt) / (tt[-1] - tt[0]))
    pin, pout = avg(vin * iin), avg(vout * iout)
    return {"pwr:vout_mean_v": avg(vout), "pwr:ripple_mv": 1e3 * float(vout[s].max() - vout[s].min()),
            "pwr:ripple_rms_mv": 1e3 * math.sqrt(max(avg((vout - avg(vout)) ** 2), 0.0)),
            "pwr:iin_mean_a": avg(iin), "pwr:iout_mean_a": avg(iout), "pwr:pin_w": pin, "pwr:pout_w": pout, "pwr:loss_w": pin - pout,
            "pwr:efficiency_pct": 100.0 * pout / pin if pin > 1e-12 else NAN}


def step_metrics(t, v, t_step: float, t_end: float, band_pct: float = 2.0) -> dict[str, float]:
    """Load-step response of an output node: deviation from the pre-step mean (undershoot/overshoot, mV) and the settling time after
    the step until the node stays inside +/- band_pct of the new settled value (mean of the last 20 % before t_end), in microseconds."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    pre = _win(t, (t_step - 0.15 * (t_step - t[0]), t_step - 1e-9))
    post = (t >= t_step) & (t <= t_end)
    if pre.sum() < 3 or post.sum() < 3:
        return {}
    v0 = float(v[pre].mean())
    fin = _win(t, (t_end - 0.2 * (t_end - t_step), t_end))
    vf = float(v[fin].mean())
    tol = abs(vf) * band_pct / 100.0
    vp, tp = v[post], t[post]
    bad = np.where(np.abs(vp - vf) > tol)[0]
    settle = (tp[bad[-1]] - t_step) * 1e6 if bad.size else 0.0
    if bad.size and bad[-1] >= vp.size - 2:
        settle = NAN                        # never settled inside the window
    return {"pwr:step_undershoot_mv": 1e3 * max(0.0, v0 - float(vp.min())), "pwr:step_overshoot_mv": 1e3 * max(0.0, float(vp.max()) - v0),
            "pwr:step_settle_us": float(settle), "pwr:step_dv_mv": 1e3 * (vf - v0)}


def startup_metrics(t, v, final_window) -> dict[str, float]:
    """Start-up: overshoot above the settled value (%), time to reach 90 % of it (us)."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    f = _win(t, final_window)
    if f.sum() < 3:
        return {}
    vf = float(v[f].mean())
    over = 100.0 * (float(v[t < final_window[0]].max()) - vf) / vf if vf else NAN
    idx = np.where(v >= 0.9 * vf)[0]
    return {"pwr:startup_overshoot_pct": max(over, 0.0), "pwr:startup_time_us": float(t[idx[0]] * 1e6) if idx.size else NAN}


def thd_percent(t, v, f0: float, window=None, nharm: int = 9, ppc: int = 4096) -> dict[str, float]:
    """THD (%) of a transient waveform: resample an integer number of periods to a uniform grid, FFT, sqrt(sum harmonics^2)/fundamental."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    T = 1.0 / f0
    t0, t1 = window if window else (t[0], t[-1])
    n = int(math.floor((t1 - t0) / T + 1e-9))
    if n < 1:
        return {}
    N = n * ppc
    tg = t0 + np.arange(N) * (n * T / N)
    y = np.interp(tg, t, v)
    y = y - y.mean()
    F = np.abs(np.fft.rfft(y)) / N * 2
    fund = F[n]
    harm = np.array([F[k * n] for k in range(2, nharm + 1) if k * n < F.size])
    return {"thd:thd_pct": 100.0 * float(np.sqrt((harm ** 2).sum()) / fund) if fund > 0 else NAN, "thd:fund_v": float(fund)}


def loop_margins(f, T) -> dict[str, float]:
    """Phase/gain margin of a loop gain T(jw) = -v(return)/v(inject) (positive = stable at unity gain with PM > 0).
    PM = 180 deg + unwrapped angle(T) at the first |T| = 1 crossing from above; GM = -20log|T| at the first -180 deg crossing after it."""
    f, T = np.asarray(f, float), np.asarray(T, complex)
    mag = np.abs(T)
    ph = np.unwrap(np.angle(T)) * 180 / math.pi
    idx = np.where((mag[:-1] >= 1) & (mag[1:] < 1))[0]
    out = {"stab:crossover_hz": NAN, "stab:phase_margin_deg": NAN, "stab:gain_margin_db": NAN, "stab:dc_gain_db": float(20 * math.log10(max(mag[0], 1e-30)))}
    if not idx.size:
        return out
    i = idx[0]
    a = (1 - mag[i]) / (mag[i + 1] - mag[i])
    lf = math.log10(f[i]) + a * (math.log10(f[i + 1]) - math.log10(f[i]))
    p = ph[i] + a * (ph[i + 1] - ph[i])        # unwrapped, ~0 deg at DC for a negative-feedback loop
    out.update({"stab:crossover_hz": 10 ** lf, "stab:phase_margin_deg": float(180.0 + p)})
    j = np.where(ph[i:] <= -180.0)[0]
    if j.size:
        out["stab:gain_margin_db"] = float(-20 * math.log10(max(mag[i + j[0]], 1e-30)))
    return out


def insert_loop_break(circuit: dict, net: str, downstream_pins: list[str], src_ref: str = "VLB") -> tuple[dict, str]:
    """Break a feedback loop for a loop-gain .ac run. `net` is the feedback net; `downstream_pins` are the pins on it that SIT AFTER the
    break (the ones that receive the signal that goes around the loop). They move to a new net `<net>_LB`; a 0 V DC / 1 V AC source
    V<src_ref> (pin1 on the new net, pin2 on the old one) is inserted. Then T = -v(net)/v(<net>_LB).
    Valid when the point drives a high impedance and is driven from a low one (e.g. break at an op-amp inverting input, not its output)."""
    c = copy.deepcopy(circuit)
    pins = c["nets"][net]
    miss = [p for p in downstream_pins if p not in pins]
    if miss:
        raise ValueError(f"pins {miss} are not on net {net}")
    c["nets"][net] = [p for p in pins if p not in downstream_pins] + [f"{src_ref}.2"]
    c["nets"][f"{net}_LB"] = list(downstream_pins) + [f"{src_ref}.1"]
    c["parts"].append({"ref": src_ref, "lib": "Simulation_SPICE:VDC", "value": "DC 0 AC 1"})
    return c, f"{net}_LB"
