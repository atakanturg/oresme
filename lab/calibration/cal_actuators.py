"""(3) Motor DB (tools/actuators.py + data/motors.json) vs published datasheet numbers. tol 3% on catalogue constants."""
from _common import row
import math
from oresme.tools import actuators as A

KGCM = 0.0980665
DX = "https://emanual.robotis.com/docs/en/dxl/x/"
CORNELL = "TowerPro MG996R datasheet https://courses.ece.cornell.edu/ece5990/ECE5725_Spring2020_Projects/May_15_Demo/Smart%20Lock/W_pp445_yl656/datasheet/MG996R_Tower-Pro.pdf"
SG90 = "SG90 datasheet mirror https://bit.nkust.edu.tw/~csshieh/teach/111A/mc/datasheet/SG90.pdf"
ODR = "ODrive motor guide https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html"
NEMA = "17HS4401 listings https://www.datasheetcafe.com/17hs4401s-datasheet/ , https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm"
LX = "Hiwonder LX-16A manual https://cdn.robotshop.com/rbm/a5e9ab51-86bc-497b-adac-003de3088fb7/9/92896585-5e83-4c7c-a663-650b81e5978b/67e9729b_lx-16a-serial-bus-servo-user-manual.pdf"


def rows():
    g = A.get_motor
    o = []
    add = lambda *a, **k: o.append(row("motor", *a, **k))
    add("XL430-W250 stall torque @12V", g("XL430-W250")["stall_torque_nm"], 1.5, DX + "xl430-w250/", "N m", 0.03)
    add("XL430-W250 no-load speed @12V", g("XL430-W250")["no_load_rpm"], 61, DX + "xl430-w250/", "rpm", 0.03)
    add("XL430-W250 stall current @12V", g("XL430-W250")["rated_current_a"], 1.4, DX + "xl430-w250/ (DB field is the stall current)", "A", 0.03)
    add("XM430-W350 stall torque @12V", g("XM430-W350")["stall_torque_nm"], 4.1, DX + "xm430-w350", "N m", 0.03)
    add("XM430-W350 no-load speed @12V", g("XM430-W350")["no_load_rpm"], 46, DX + "xm430-w350", "rpm", 0.03)
    add("XM430-W350 stall current @12V", g("XM430-W350")["rated_current_a"], 2.3, DX + "xm430-w350", "A", 0.03)
    add("MG996R stall torque @6V (11 kgf cm)", g("MG996R")["stall_torque_nm"], 11 * KGCM, CORNELL, "N m", 0.03)
    add("MG996R no-load speed @6V (0.14 s/60deg)", g("MG996R")["no_load_rpm"], 60 / 0.14 / 6, CORNELL + " (DB had 100 rpm before the fix)", "rpm", 0.03)
    add("SG90 stall torque @4.8V (1.8 kgf cm)", g("SG90")["stall_torque_nm"], 1.8 * KGCM, SG90 + " (clone listings say 1.2: batch-dependent)", "N m", 0.03)
    add("SG90 no-load speed (0.1 s/60deg)", g("SG90")["no_load_rpm"], 100, SG90, "rpm", 0.03)
    add("LX-16A stall torque @7.4V (19.5 kgf cm)", g("LX-16A")["stall_torque_nm"], 19.5 * KGCM, LX, "N m", 0.03)
    add("LX-16A speed (0.19 s/60deg)", g("LX-16A")["no_load_rpm"], 60 / 0.19 / 6, LX + " (0.14 s in other listings: unresolved)", "rpm", 0.03)
    m = g("17HS4401")
    add("17HS4401 holding torque (40 N cm)", m["holding_torque_nm"], 0.40, NEMA + " (43 N cm in one listing)", "N m", 0.03)
    add("17HS4401 phase resistance", m["resistance_ohm"], 1.5, NEMA, "ohm", 0.03)
    add("17HS4401 inductance", m["inductance_mh"], 2.8, NEMA, "mH", 0.03)
    add("17HS4401 mass (220 g vs 280 g listings)", m["mass_kg"], 0.22, NEMA + " listings disagree 220-280 g", "kg", 0.30, unsafe="low", note="ambiguous reference")
    add("17HS4401 rotor inertia (54 g cm2)", m["rotor_inertia_kgcm2"], 0.054, NEMA, "kg cm2", 0.03)
    # derived: steady winding temperature at RATED current (both phases) must be ~ +80 K per vendor listings
    th = A.motor_thermal_check(m, m["holding_torque_nm"], ambient_c=25)
    add("17HS4401 winding rise at rated current (80 K vendor)", th["winding_c"] - 25, 80.0, "vendor listing: 80 C max rise, both phases on (https://thepihut.com/products/nema-17-stepper-motor-42mm-x-40mm); old DB gave 13 K", "K", 0.05, unsafe="low")
    d = g("ODrive-D6374-150KV")
    add("D6374 torque constant", d["kt_nm_a"], 0.055, ODR, "N m/A", 0.03)
    add("D6374 kv x V = no-load rpm", d["no_load_rpm"], 150 * d["voltage_v"], ODR + " (150 rpm/V)", "rpm", 0.03)
    add("D6374 phase resistance (phase-neutral 39 mohm)", d["resistance_ohm"], 0.039, ODR, "ohm", 0.03)
    add("D6374 DB continuous torque vs ODrive calc 2.76 N m (S1, 48 V)", d["rated_torque_nm"], 2.756, ODR + " (calculator output; thermal setup dependent)", "N m", 0.30, note="DB lower = conservative")
    # internal consistency: kt = 60/(2 pi kv) for BLDC
    for k in ("A2212-1000KV", "T-Motor-MN5008-KV340", "ODrive-D6374-150KV"):
        x = g(k)
        add(f"{k} kt vs 60/(2 pi Kv)", x["kt_nm_a"], 60 / (2 * math.pi * x["kv"]), "physics identity 9.55/Kv; ODrive publishes 8.27/Kv (FOC Iq convention), DB mixes both conventions", "N m/A", 0.15, note="kt convention differs ~13%: check which current (line/Iq) the sizing uses")
    return o


if __name__ == "__main__":
    for x in rows():
        print(f"{x['verdict']:12s} {x['item']:62s} tool={x['tool']:.5g} ref={x['ref']:.5g} err={x['err_pct']:+.1f}%")
