from __future__ import annotations

import math
import re

E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
SERIES = {"E12": E12, "E24": E24}
_SUFFIX = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9, "t": 1e12}


def parse_value(text: str) -> float:
    m = re.fullmatch(r"\s*([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*([a-zA-Zµ]*)\s*", str(text))
    if not m:
        raise ValueError(f"cannot parse component value {text!r}")
    num, suf = float(m.group(1)), m.group(2).lower()
    suf = re.sub(r"(ohm|f|h|r)$", "", suf) if suf not in _SUFFIX else suf   # "10kohm", "100nF", "1uH", "4k7" not supported
    return num * (_SUFFIX[suf] if suf else 1.0)


def is_standard(value: float, series: str = "E24", rel: float = 0.005) -> bool:
    if value <= 0:
        return False
    dec = math.floor(math.log10(value))
    mant = value / 10 ** dec
    return any(abs(mant - s) / s <= rel or abs(mant - s * 10) / (s * 10) <= rel for s in SERIES[series])


def nearest(value: float, series: str = "E24") -> float:
    dec = math.floor(math.log10(value))
    cands = [s * 10 ** (dec + k) for s in SERIES[series] for k in (-1, 0, 1)]
    return min(cands, key=lambda c: abs(math.log(c / value)))
