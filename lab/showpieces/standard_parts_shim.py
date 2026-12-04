from oresme.tools.standard_parts import lookup
def bearing_dims(des):
    r = lookup("bearing", des)
    return r["bore_mm"], r["outer_d_mm"], r["width_mm"]
