"""Multi-format parts list importer: Rebrickable CSV, BrickLink XML, LDraw .ldr/.mpd, and plain text."""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from typing import Any

from .ldraw_manager import ldraw_manager


SAMPLE_PROJECTS: list[dict[str, Any]] = [
    {
        "id": "mini-spaceship",
        "name": "Retro Mini Spaceship",
        "filename": "mini-spaceship.ldr",
        "format": "ldraw",
        "description": "Classic blue-and-gray spaceship MOC with slopes, Technic axles, clips, and a patterned tile.",
        "content": """0 Retro Mini Spaceship
0 Name: mini-spaceship.ldr
1 71 0 0 0 1 0 0 0 1 0 0 0 1 3020.dat
1 71 0 -8 0 1 0 0 0 1 0 0 0 1 3021.dat
1 1 0 -16 0 1 0 0 0 1 0 0 0 1 3001.dat
1 1 0 -40 0 1 0 0 0 1 0 0 0 1 3001.dat
1 1 0 -40 40 1 0 0 0 1 0 0 0 1 3040b.dat
1 1 0 -40 -40 1 0 0 0 1 0 0 0 1 3040b.dat
1 14 40 -40 0 1 0 0 0 1 0 0 0 1 3024.dat
1 14 -40 -40 0 1 0 0 0 1 0 0 0 1 3024.dat
1 4 0 -48 0 1 0 0 0 1 0 0 0 1 3004.dat
1 4 20 -48 0 1 0 0 0 1 0 0 0 1 3004.dat
1 72 0 -24 60 1 0 0 0 1 0 0 0 1 3700.dat
1 72 0 -24 -60 1 0 0 0 1 0 0 0 1 3700.dat
1 0 0 -24 80 1 0 0 0 1 0 0 0 1 2780.dat
1 0 0 -24 -80 1 0 0 0 1 0 0 0 1 2780.dat
1 4 0 -56 20 1 0 0 0 1 0 0 0 1 3069bp01.dat
1 71 0 -16 60 1 0 0 0 1 0 0 0 1 2555.dat
1 71 0 -16 -60 1 0 0 0 1 0 0 0 1 2555.dat
1 14 0 -48 -40 1 0 0 0 1 0 0 0 1 4073.dat
1 14 0 -48 40 1 0 0 0 1 0 0 0 1 4073.dat
1 72 0 0 100 1 0 0 0 1 0 0 0 1 32062.dat
1 1 0 -64 0 1 0 0 0 1 0 0 0 1 3003.dat
1 15 0 -80 0 1 0 0 0 1 0 0 0 1 3626c.dat
1 4 0 0 -100 1 0 0 0 1 0 0 0 1 3022.dat
1 4 0 0 -120 1 0 0 0 1 0 0 0 1 3022.dat
""",
    },
    {
        "id": "mini-house",
        "name": "Cottage Starter Pack",
        "filename": "mini-house.csv",
        "format": "csv",
        "description": "Rebrickable-style CSV parts list with red roof slopes, white walls, green plates, and one spare.",
        "content": """Part,Color,Quantity,Is Spare
3001,15,6,False
3004,15,8,False
3003,15,4,False
3040,4,10,False
3039,4,6,False
3020,2,2,False
3021,2,4,False
3069b,19,6,False
3023,71,8,False
3005,14,4,False
3005,14,1,True
30383,72,2,False
30365,72,2,False
3062b,4,4,False
3024,4,2,False
""",
    },
    {
        "id": "technic-rig",
        "name": "Technic Linkage Rig",
        "filename": "technic-rig.xml",
        "format": "xml",
        "description": "BrickLink XML wanted list testing pins, axles, connectors, beams, and ball joints.",
        "content": """<?xml version="1.0" encoding="UTF-8"?>
<INVENTORY>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>3700</ITEMID><COLOR>86</COLOR><MINQTY>4</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>3701</ITEMID><COLOR>86</COLOR><MINQTY>2</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>32062</ITEMID><COLOR>5</COLOR><MINQTY>4</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>32013</ITEMID><COLOR>85</COLOR><MINQTY>4</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>2780</ITEMID><COLOR>11</COLOR><MINQTY>10</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>3673</ITEMID><COLOR>86</COLOR><MINQTY>6</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>14417</ITEMID><COLOR>85</COLOR><MINQTY>2</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>14418</ITEMID><COLOR>85</COLOR><MINQTY>2</MINQTY></ITEM>
  <ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>32524</ITEMID><COLOR>7</COLOR><MINQTY>4</MINQTY></ITEM>
</INVENTORY>
""",
    },
]


def _parse_rebrickable_csv(text: str, include_spares: bool) -> list[tuple[str, int | str, int, str]]:
    out: list[tuple[str, int | str, int, str]] = []
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return out
    fields = {f.strip().lower(): f for f in reader.fieldnames}
    part_col = fields.get("part") or fields.get("part_num") or fields.get("item") or fields.get("part id")
    color_col = fields.get("color") or fields.get("color_id") or fields.get("ldraw_color")
    qty_col = fields.get("quantity") or fields.get("qty") or fields.get("count")
    spare_col = fields.get("is spare") or fields.get("is_spare") or fields.get("spare")
    if not part_col:
        return out
    for row in reader:
        pid = (row.get(part_col) or "").strip()
        if not pid:
            continue
        if spare_col and not include_spares:
            sp = (row.get(spare_col) or "").strip().lower()
            if sp in ("true", "1", "yes", "y", "t"):
                continue
        col_val = (row.get(color_col) or "71").strip() if color_col else "71"
        qty_raw = (row.get(qty_col) or "1").strip() if qty_col else "1"
        try:
            qty = max(1, int(float(qty_raw)))
        except ValueError:
            qty = 1
        out.append((pid, col_val, qty, "rebrickable"))
    return out


def _parse_bricklink_xml(text: str) -> list[tuple[str, int | str, int, str]]:
    out: list[tuple[str, int | str, int, str]] = []
    root = ET.fromstring(text.strip())
    for item in root.iter("ITEM"):
        pid = (item.findtext("ITEMID") or "").strip()
        if not pid:
            continue
        col = (item.findtext("COLOR") or "86").strip()
        qty_s = (
            item.findtext("MINQTY")
            or item.findtext("QTY")
            or item.findtext("MAXQTY")
            or "1"
        ).strip()
        try:
            qty = max(1, int(float(qty_s)))
        except ValueError:
            qty = 1
        out.append((pid, col, qty, "bricklink"))
    return out


def _parse_ldraw_model(text: str) -> list[tuple[str, int | str, int, str]]:
    """Parse LDraw .ldr or multi-part .mpd recursively, summing leaf part occurrences."""
    models: dict[str, list[tuple[int, str]]] = {}
    current_name = "__main__"
    models[current_name] = []
    first_file_seen = False

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("0 FILE "):
            name = line[7:].strip().lower()
            current_name = name
            models.setdefault(current_name, [])
            if not first_file_seen:
                models["__main__"] = models[current_name]
                first_file_seen = True
            continue
        if line.startswith("0 NOFILE"):
            continue
        if line.startswith("1 "):
            parts = line.split()
            if len(parts) >= 15:
                try:
                    col = int(parts[1])
                except ValueError:
                    col = 16
                ref = " ".join(parts[14:]).replace("\\", "/").lower()
                models[current_name].append((col, ref))

    counts: list[tuple[str, int | str, int, str]] = []

    def walk(model_name: str, inherited_color: int, depth: int) -> None:
        if depth > 12:
            return
        for col, ref in models.get(model_name, []):
            eff_col = inherited_color if col == 16 else col
            if ref in models and ref != model_name:
                walk(ref, eff_col, depth + 1)
            else:
                pid = ref.rsplit("/", 1)[-1]
                if pid.endswith(".dat"):
                    pid = pid[:-4]
                counts.append((pid, eff_col, 1, "ldraw"))

    walk("__main__", 71, 0)
    return counts


def _parse_plain_text(text: str) -> list[tuple[str, int | str, int, str]]:
    out: list[tuple[str, int | str, int, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("0 "):
            continue
        # Patterns like "3001 x4", "3001, 4, Red", "3004 10"
        m = re.match(r"^([0-9]+[a-zA-Z0-9]*)\s*(?:[x×*,;\s]+(\d+))?(?:[,\s]+(.+))?$", line)
        if not m:
            continue
        pid = m.group(1)
        qty = int(m.group(2)) if m.group(2) else 1
        col = (m.group(3) or "71").strip()
        out.append((pid, col, max(1, qty), "ldraw"))
    return out


def parse_and_classify_import(
    content: str,
    filename: str = "import.txt",
    include_spares: bool = False,
) -> dict[str, Any]:
    """Detect format, parse rows, aggregate duplicates, and classify printable/similar/unsupported."""
    fn_lower = (filename or "").lower()
    stripped = content.lstrip()
    fmt = "text"
    raw_rows: list[tuple[str, int | str, int, str]] = []

    if fn_lower.endswith(".xml") or stripped.startswith("<?xml") or stripped.startswith("<INVENTORY"):
        fmt = "xml"
        raw_rows = _parse_bricklink_xml(content)
    elif fn_lower.endswith((".ldr", ".mpd")) or re.search(r"^1\s+\d+\s+[-\d.]+\s+[-\d.]+\s+[-\d.]+\s+.*\.dat\s*$", content, re.MULTILINE | re.IGNORECASE):
        fmt = "ldraw"
        raw_rows = _parse_ldraw_model(content)
    elif fn_lower.endswith(".csv") or ("," in content.splitlines()[0] if content.splitlines() else False and re.search(r"part|qty|color|item", content.splitlines()[0], re.IGNORECASE)):
        fmt = "csv"
        raw_rows = _parse_rebrickable_csv(content, include_spares=include_spares)
    else:
        fmt = "text"
        raw_rows = _parse_plain_text(content)

    # Aggregate by (resolved_status_key, color_code)
    agg: dict[tuple[str, str, int], dict[str, Any]] = {}
    order: list[tuple[str, str, int]] = []

    for pid, col_ref, qty, source in raw_rows:
        info = ldraw_manager.resolve_import_part(pid)
        color = ldraw_manager.resolve_color(col_ref, source=source)
        key = (info["original_part_id"].lower(), info["status"], color["code"])
        if key not in agg:
            entry = {
                "id": f"{info['original_part_id'].lower()}_c{color['code']}",
                "original_part_id": info["original_part_id"],
                "resolved_part_id": info["resolved_part_id"],
                "name": info["name"],
                "category": info["category"],
                "status": info["status"],
                "reason": info["reason"],
                "included": info["included"],
                "color_code": color["code"],
                "color_name": color["name"],
                "color_hex": color["hex"],
                "quantity": qty,
            }
            agg[key] = entry
            order.append(key)
        else:
            agg[key]["quantity"] += qty

    items = [agg[k] for k in order]
    # Sort printable -> similar -> unsupported, then quantity desc
    rank = {"printable": 0, "similar": 1, "unsupported": 2}
    items.sort(key=lambda x: (rank.get(x["status"], 9), -x["quantity"], x["original_part_id"]))

    total_pieces = sum(i["quantity"] for i in items)
    printable_pieces = sum(i["quantity"] for i in items if i["status"] == "printable")
    similar_pieces = sum(i["quantity"] for i in items if i["status"] == "similar")
    unsupported_pieces = sum(i["quantity"] for i in items if i["status"] == "unsupported")
    unique_colors = len({i["color_code"] for i in items if i["status"] in ("printable", "similar")})

    return {
        "filename": filename,
        "format": fmt,
        "items": items,
        "summary": {
            "total_lines": len(items),
            "total_pieces": total_pieces,
            "printable_pieces": printable_pieces,
            "similar_pieces": similar_pieces,
            "unsupported_pieces": unsupported_pieces,
            "printable_lines": sum(1 for i in items if i["status"] == "printable"),
            "similar_lines": sum(1 for i in items if i["status"] == "similar"),
            "unsupported_lines": sum(1 for i in items if i["status"] == "unsupported"),
            "unique_colors": unique_colors,
        },
    }
