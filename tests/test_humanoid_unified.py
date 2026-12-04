"""lab/projects/humanoid/unified: mate-solved assembly, CAD mass properties, MuJoCo model consistency, tipping closed form."""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

UNI = Path(__file__).resolve().parents[1] / "lab" / "projects" / "humanoid" / "unified"
sys.path.insert(0, str(UNI))
mujoco = pytest.importorskip("mujoco")
import props as PR  # noqa: E402
import sim as S  # noqa: E402
import studies as ST  # noqa: E402


@pytest.fixture(scope="module")
def U():
    return PR.assemble()


def test_part_props_match_box_closed_form():
    from build123d import Box, Pos
    p = PR.part_props(Pos(5, 6, 7) * Box(10, 20, 30), 1.27)
    m = 1.27e-3 * 6000 * 1e-3                                    # kg: 1.27 g/cm3 * 6 cm3
    assert p["mass"] == pytest.approx(m)
    assert p["com"] == pytest.approx([5, 6, 7])
    assert np.diag(p["I"]) == pytest.approx([m * (0.02**2 + 0.03**2) / 12, m * (0.01**2 + 0.03**2) / 12, m * (0.01**2 + 0.02**2) / 12], rel=1e-6)


def test_assembly_is_mate_solved_with_19_spin_dof_and_no_clash(U):
    rep = U["rep"]
    assert rep.converged and rep.residual_max < 1e-9
    assert rep.dof_total == len(U["robot"]["joints"]) == 19         # exactly one free spin per revolute joint
    assert U["clash"] == []
    assert 3.0 < U["mass"] < 4.5
    assert sum(L["mass"] for L in U["links"].values()) == pytest.approx(U["mass"])


def test_mujoco_model_reproduces_cad_mass_and_com(U, tmp_path):
    H = S.Humanoid(U, tmp_path)
    assert H.total_mass == pytest.approx(U["mass"], rel=1e-6)   # MJCF text carries 9 significant digits
    H.reset(np.zeros(19))
    com_world = H.com()
    assert com_world[:2] == pytest.approx(U["com"][:2], abs=1e-6)                      # pelvis frame is at the origin in x/y
    assert com_world[2] - H.z0 == pytest.approx(U["com"][2], abs=1e-6)


def test_straight_stand_is_static(U, tmp_path):
    H = S.Humanoid(U, tmp_path)
    H.reset(np.zeros(19))
    for _ in range(1500):
        H.step(np.zeros(19))
    zmp, c = H.zmp()
    assert c["left"]["Fz"] + c["right"]["Fz"] == pytest.approx(H.total_mass * S.G, rel=0.02)
    assert zmp == pytest.approx(H.com()[:2], abs=2e-3)                                  # static: CoP under the COM projection
    assert H.d.qpos[2] == pytest.approx(H.z0, abs=2e-3)


def test_rigid_tipping_impulse_matches_mujoco_box():
    """Point-mass body on a flat foot: the impulse that just tips it about the toe (closed form) vs a MuJoCo bisection."""
    a, h, M, g = 0.05, 0.30, 2.0, S.G
    xml = f"""<mujoco><option timestep="0.0005"/><worldbody><geom type="plane" size="2 2 .1" friction="5 .01 .001"/>
      <body pos="0 0 0.0105"><freejoint/><geom type="box" size="{a} .04 .005" mass="0.2" solref="0.004 1" solimp="0.95 0.99 0.001"/>
      <geom type="sphere" size=".01" pos="0 0 {h}" mass="{M}" contype="0" conaffinity="0"/></body></worldbody></mujoco>"""
    m = mujoco.MjModel.from_xml_string(xml)

    def tips(J):
        d = mujoco.MjData(m)
        mujoco.mj_forward(m, d)
        dur = 0.002
        for k in range(int(dur / m.opt.timestep)):
            d.xfrc_applied[1, 0] = J / dur
            d.xfrc_applied[1, 4] = 0.0
            mujoco.mj_step(m, d)
        d.xfrc_applied[1, :] = 0
        for _ in range(int(2.0 / m.opt.timestep)):
            mujoco.mj_step(m, d)
        return d.qpos[3:7][0] < 0.9            # base rotated far away from upright => fell over
    lo, hi = 0.0, 5.0
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if not tips(mid) else (lo, mid)
    M_tot, h_c = M + 0.2, (M * h + 0.2 * 0.0105) / (M + 0.2)       # composite body: sphere + base plate
    J_cf = ST.rigid_tipping_impulse(M_tot, h_c, a)
    assert lo == pytest.approx(J_cf, rel=0.12)
