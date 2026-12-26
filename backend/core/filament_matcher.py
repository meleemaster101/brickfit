"""CIELAB perceptual color matcher (CIEDE2000) for BrickFit's Filament Shelf."""

from __future__ import annotations

import math
from typing import Any


def hex_to_rgb(hex_str: str) -> tuple[float, float, float]:
    s = (hex_str or "#808080").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return 128.0, 128.0, 128.0
    try:
        return float(int(s[0:2], 16)), float(int(s[2:4], 16)), float(int(s[4:6], 16))
    except ValueError:
        return 128.0, 128.0, 128.0


def rgb_to_lab(r: float, g: float, b: float) -> tuple[float, float, float]:
    """Convert sRGB (0..255) to CIE L*a*b* (D65)."""
    def lin(c: float) -> float:
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    rl, gl, bl = lin(r), lin(g), lin(b)
    x = (rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375) / 0.95047
    y = (rl * 0.2126729 + gl * 0.7151522 + bl * 0.0721750) / 1.00000
    z = (rl * 0.0193339 + gl * 0.1191920 + bl * 0.9503041) / 1.08883

    def f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > 0.008856 else (7.787 * t) + (16.0 / 116.0)

    fx, fy, fz = f(x), f(y), f(z)
    return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)


def delta_e_2000(lab1: tuple[float, float, float], lab2: tuple[float, float, float]) -> float:
    """Compute perceptual CIEDE2000 color difference between two L*a*b* triples."""
    l1, a1, b1 = lab1
    l2, a2, b2 = lab2
    c1 = math.hypot(a1, b1)
    c2 = math.hypot(a2, b2)
    c_bar = 0.5 * (c1 + c2)
    c_bar7 = c_bar ** 7
    g = 0.5 * (1.0 - math.sqrt(c_bar7 / (c_bar7 + 25.0 ** 7)))
    a1p = a1 * (1.0 + g)
    a2p = a2 * (1.0 + g)
    c1p = math.hypot(a1p, b1)
    c2p = math.hypot(a2p, b2)

    def hue(a: float, b: float) -> float:
        if a == 0.0 and b == 0.0:
            return 0.0
        h = math.degrees(math.atan2(b, a))
        return h + 360.0 if h < 0.0 else h

    h1p = hue(a1p, b1)
    h2p = hue(a2p, b2)

    dl = l2 - l1
    dc = c2p - c1p
    if c1p * c2p == 0.0:
        dhp = 0.0
    else:
        diff = h2p - h1p
        if abs(diff) <= 180.0:
            dhp = diff
        elif diff > 180.0:
            dhp = diff - 360.0
        else:
            dhp = diff + 360.0
    dh = 2.0 * math.sqrt(c1p * c2p) * math.sin(math.radians(dhp * 0.5))

    l_bar = 0.5 * (l1 + l2)
    c_barp = 0.5 * (c1p + c2p)
    if c1p * c2p == 0.0:
        h_barp = h1p + h2p
    elif abs(h1p - h2p) <= 180.0:
        h_barp = 0.5 * (h1p + h2p)
    elif (h1p + h2p) < 360.0:
        h_barp = 0.5 * (h1p + h2p + 360.0)
    else:
        h_barp = 0.5 * (h1p + h2p - 360.0)

    t = (
        1.0
        - 0.17 * math.cos(math.radians(h_barp - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * h_barp))
        + 0.32 * math.cos(math.radians(3.0 * h_barp + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * h_barp - 63.0))
    )
    sl = 1.0 + (0.015 * (l_bar - 50.0) ** 2) / math.sqrt(20.0 + (l_bar - 50.0) ** 2)
    sc = 1.0 + 0.045 * c_barp
    sh = 1.0 + 0.015 * c_barp * t
    d_theta = 30.0 * math.exp(-(((h_barp - 275.0) / 25.0) ** 2))
    c_barp7 = c_barp ** 7
    rc = 2.0 * math.sqrt(c_barp7 / (c_barp7 + 25.0 ** 7))
    rt = -math.sin(math.radians(2.0 * d_theta)) * rc

    return math.sqrt(
        (dl / sl) ** 2 + (dc / sc) ** 2 + (dh / sh) ** 2 + rt * (dc / sc) * (dh / sh)
    )


def match_filaments(
    colors: list[dict[str, Any]],
    filaments: list[dict[str, Any]],
    overrides: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Match each project color to its closest spool on the Filament Shelf via CIEDE2000."""
    spool_labs = [
        (sp, rgb_to_lab(*hex_to_rgb(sp.get("hex", "#888888"))))
        for sp in filaments
    ]
    spool_by_id = {sp["id"]: sp for sp in filaments if "id" in sp}
    ov = overrides or {}
    results: list[dict[str, Any]] = []

    for col in colors:
        c_hex = col.get("hex", "#A0A5A9")
        c_code = str(col.get("code", 71))
        c_lab = rgb_to_lab(*hex_to_rgb(c_hex))

        if c_code in ov and ov[c_code] in spool_by_id:
            sp = spool_by_id[c_code]
            de = delta_e_2000(c_lab, rgb_to_lab(*hex_to_rgb(sp.get("hex", "#888888"))))
            results.append(
                {
                    "color_code": col.get("code"),
                    "color_name": col.get("name", f"Color {c_code}"),
                    "color_hex": c_hex,
                    "spool": sp,
                    "delta_e": round(de, 1),
                    "quality": "Manual",
                    "manual_override": True,
                }
            )
            continue

        best_sp = None
        best_de = 999.0
        for sp, sp_lab in spool_labs:
            de = delta_e_2000(c_lab, sp_lab)
            if de < best_de:
                best_de = de
                best_sp = sp

        if best_de < 6.0:
            quality = "Exact"
        elif best_de < 16.0:
            quality = "Close"
        elif best_de < 30.0:
            quality = "Approximate"
        else:
            quality = "Fallback"

        results.append(
            {
                "color_code": col.get("code"),
                "color_name": col.get("name", f"Color {c_code}"),
                "color_hex": c_hex,
                "spool": best_sp,
                "delta_e": round(best_de, 1) if best_sp else None,
                "quality": quality if best_sp else "None",
                "manual_override": False,
            }
        )

    return results
