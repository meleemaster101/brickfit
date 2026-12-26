"""Genuine Bambu Studio / OrcaSlicer .3mf project archive exporter with plate thumbnails."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import numpy as np
from PIL import Image, ImageDraw


def _render_plate_thumbnail(
    plate: dict[str, Any],
    area: list[float],
    excludes: list[list[float]],
    size: int = 512,
) -> bytes:
    """Render a crisp top-down PNG thumbnail of a packed build plate."""
    img = Image.new("RGBA", (size, size), (24, 26, 30, 255))
    draw = ImageDraw.Draw(img)
    x0, y0, x1, y1 = area
    bw = max(1.0, x1 - x0)
    bh = max(1.0, y1 - y0)
    pad = 26
    scale = min((size - 2 * pad) / bw, (size - 2 * pad) / bh)
    ox = (size - bw * scale) * 0.5
    oy = (size - bh * scale) * 0.5

    def to_px(px: float, py: float) -> tuple[float, float]:
        # Flip Y so bed +Y points up in thumbnail
        return ox + (px - x0) * scale, oy + (y1 - py) * scale

    # Bed grid lines
    draw.rectangle([ox, oy, ox + bw * scale, oy + bh * scale], fill=(38, 42, 48, 255), outline=(88, 94, 104, 255), width=2)
    step = 20.0
    gx = x0 + step
    while gx < x1:
        p0, p1 = to_px(gx, y0), to_px(gx, y1)
        draw.line([p0, p1], fill=(52, 57, 65, 255), width=1)
        gx += step
    gy = y0 + step
    while gy < y1:
        p0, p1 = to_px(x0, gy), to_px(x1, gy)
        draw.line([p0, p1], fill=(52, 57, 65, 255), width=1)
        gy += step

    # Exclude keep-out regions
    for ex in excludes:
        a = to_px(ex[0], ex[3])
        b = to_px(ex[2], ex[1])
        draw.rectangle([a[0], a[1], b[0], b[1]], fill=(140, 40, 32, 160), outline=(220, 80, 68, 220), width=1)

    # Placed parts
    for p in plate.get("placements", []):
        a = to_px(p["x"], p["y"] + p["depth"])
        b = to_px(p["x"] + p["width"], p["y"])
        hex_c = (p.get("color_hex") or "#C3F04B").lstrip("#")
        if len(hex_c) == 6:
            rgb = (int(hex_c[0:2], 16), int(hex_c[2:4], 16), int(hex_c[4:6], 16), 255)
        else:
            rgb = (195, 240, 75, 255)
        draw.rectangle([a[0], a[1], b[0], b[1]], fill=rgb, outline=(20, 22, 26, 220), width=2)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _mesh_to_model_xml(verts: np.ndarray, faces: np.ndarray, obj_id: int = 1, name: str = "part") -> str:
    """Serialize a single watertight mesh into 3D/Objects/object_K.model XML."""
    v_lines = [
        f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}"/>'
        for v in verts
    ]
    t_lines = [
        f'          <triangle v1="{int(t[0])}" v2="{int(t[1])}" v3="{int(t[2])}"/>'
        for t in faces
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">\n'
        '  <resources>\n'
        f'    <object id="{obj_id}" type="model" name={quoteattr(name)}>\n'
        '      <mesh>\n'
        '        <vertices>\n'
        + "\n".join(v_lines)
        + '\n        </vertices>\n'
        '        <triangles>\n'
        + "\n".join(t_lines)
        + '\n        </triangles>\n'
        '      </mesh>\n'
        '    </object>\n'
        '  </resources>\n'
        '</model>\n'
    )


def export_3mf_project(
    plate_plan: dict[str, Any],
    meshes_by_part_id: dict[str, tuple[np.ndarray, np.ndarray]],
    fit_settings: dict[str, float],
    scale_percent: float = 100.0,
    project_name: str = "BrickFit Project",
) -> bytes:
    """Generate a valid Bambu Studio / OrcaSlicer .3mf OPC ZIP archive."""
    printer = plate_plan.get("printer") or {}
    brand = printer.get("brand", "Bambu Lab")
    model = printer.get("model", "P1S")
    slicer = printer.get("slicer", "bambu" if brand == "Bambu Lab" else "orca")
    app_str = "BambuStudio-01.10.00.89" if slicer == "bambu" else "OrcaSlicer-2.2.0"

    area = plate_plan.get("area") or [0, 0, 256, 256]
    excludes = plate_plan.get("exclude") or []
    bed_w = float(area[2] - area[0])
    bed_h = float(area[3] - area[1])
    plates = plate_plan.get("plates") or []

    # Build 0-based filament slot list from matched spools or LEGO colors
    slot_by_color_code: dict[int, int] = {}
    filament_colours: list[str] = []
    filament_types: list[str] = []
    filament_densities: list[str] = []
    filament_diameters: list[str] = []
    filament_ids: list[str] = []

    for plate in plates:
        for c in plate.get("colors_used", []):
            cc = int(c["code"])
            if cc not in slot_by_color_code:
                slot_idx = len(filament_colours)
                slot_by_color_code[cc] = slot_idx
                spool = None
                if plate.get("matched_spool") and int(plate["matched_spool"]["color_code"]) == cc:
                    spool = plate["matched_spool"].get("spool")
                hex_c = (spool["hex"] if spool else c.get("hex", "#C3F04B")).upper()
                if not hex_c.startswith("#"):
                    hex_c = "#" + hex_c
                mat = spool.get("material", "PLA") if spool else "PLA"
                filament_colours.append(hex_c)
                filament_types.append(mat)
                filament_densities.append("1.27" if mat.upper() == "PETG" else "1.24")
                filament_diameters.append("1.75")
                filament_ids.append("GFB98A2CA6" if mat.upper() == "PLA" else "GFG99PETG")

    if not filament_colours:
        filament_colours = ["#C3F04B"]
        filament_types = ["PLA"]
        filament_densities = ["1.24"]
        filament_diameters = ["1.75"]
        filament_ids = ["GFB98A2CA6"]

    # Deduplicated sub-object files inside 3D/Objects/object_{k}.model
    unique_part_to_file: dict[str, tuple[int, str]] = {}
    object_files: dict[str, str] = {}
    obj_counter = 1
    for pid, (verts, faces) in meshes_by_part_id.items():
        obj_path = f"3D/Objects/object_{obj_counter}.model"
        object_files[obj_path] = _mesh_to_model_xml(verts, faces, obj_id=1, name=pid)
        unique_part_to_file[pid] = (obj_counter, f"/{obj_path}")
        obj_counter += 1

    # Assemble root 3D/3dmodel.model resources + build items
    # Multi-plate horizontal offset matching Bambu Studio / OrcaSlicer grid layout
    resource_lines: list[str] = []
    build_lines: list[str] = []
    model_settings_objects: list[str] = []
    model_settings_plates: list[str] = []

    next_root_id = 1
    plate_stride_x = bed_w + 40.0
    plate_cols = max(1, int(np.ceil(np.sqrt(max(1, len(plates))))))

    for plate in plates:
        p_idx = int(plate["plate_index"])
        col_i = (p_idx - 1) % plate_cols
        row_i = (p_idx - 1) // plate_cols
        plate_ox = col_i * plate_stride_x
        plate_oy = -row_i * (bed_h + 40.0)
        plate_instances_xml: list[str] = []

        for p_item in plate.get("placements", []):
            pid = p_item["part_id"]
            if pid not in unique_part_to_file:
                continue
            _k, rel_path = unique_part_to_file[pid]
            root_id = next_root_id
            next_root_id += 1
            cc = int(p_item["color_code"])
            # IMPORTANT: model_settings.config extruder is 1-based!
            extruder_1b = slot_by_color_code.get(cc, 0) + 1
            rotated = bool(p_item.get("rotated", False))
            tx = float(p_item["cx"]) + plate_ox
            ty = float(p_item["cy"]) + plate_oy
            tz = 0.0

            if rotated:
                # 90-deg CCW rotation around Z
                transform = f"0 1 0 -1 0 0 0 0 1 {tx:.4f} {ty:.4f} {tz:.4f}"
            else:
                transform = f"1 0 0 0 1 0 0 0 1 {tx:.4f} {ty:.4f} {tz:.4f}"

            part_label = f"{pid} {p_item['name']}"
            resource_lines.append(
                f'    <object id="{root_id}" type="model" name={quoteattr(part_label)}>\n'
                '      <components>\n'
                f'        <component p:path="{rel_path}" objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
                '      </components>\n'
                '    </object>'
            )
            build_lines.append(
                f'    <item objectid="{root_id}" transform="{transform}" printable="1"/>'
            )
            model_settings_objects.append(
                f'  <object id="{root_id}">\n'
                f'    <metadata key="name" value={quoteattr(part_label)}/>\n'
                f'    <metadata key="extruder" value="{extruder_1b}"/>\n'
                '  </object>'
            )
            plate_instances_xml.append(
                '    <model_instance>\n'
                f'      <metadata key="object_id" value="{root_id}"/>\n'
                '      <metadata key="instance_id" value="0"/>\n'
                f'      <metadata key="identify_id" value="{root_id}"/>\n'
                '    </model_instance>'
            )

        spool = (plate.get("matched_spool") or {}).get("spool")
        plater_name = plate["name"] + (f" ({spool['brand']} {spool['name']})" if spool else "")
        model_settings_plates.append(
            '  <plate>\n'
            f'    <metadata key="plater_id" value="{p_idx}"/>\n'
            f'    <metadata key="plater_name" value={quoteattr(plater_name)}/>\n'
            f'    <metadata key="thumbnail_file" value="Metadata/plate_{p_idx}.png"/>\n'
            f'    <metadata key="top_file" value="Metadata/top_plate_{p_idx}.png"/>\n'
            '    <metadata key="gcode_file" value=""/>\n'
            + "\n".join(plate_instances_xml)
            + '\n  </plate>'
        )

    root_model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">\n'
        f'  <metadata name="Application">{escape(app_str)}</metadata>\n'
        f'  <metadata name="Title">{escape(project_name)}</metadata>\n'
        '  <metadata name="Designer">BrickFit</metadata>\n'
        f'  <metadata name="Description">13-zone fit-compensated bricks ({scale_percent:.0f}% scale) for {escape(brand)} {escape(model)}</metadata>\n'
        '  <resources>\n'
        + "\n".join(resource_lines)
        + '\n  </resources>\n'
        '  <build>\n'
        + "\n".join(build_lines)
        + '\n  </build>\n'
        '</model>\n'
    )

    model_settings_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<config>\n'
        + "\n".join(model_settings_objects)
        + "\n"
        + "\n".join(model_settings_plates)
        + '\n</config>\n'
    )

    any_supports = any(bool(p.get("supports_needed")) for p in plates)
    project_settings = {
        "printer_model": f"{brand} {model}".strip(),
        "printer_variant": "0.4",
        "nozzle_diameter": ["0.4"],
        "layer_height": "0.16",
        "initial_layer_print_height": "0.2",
        "wall_loops": "2",
        "top_shell_layers": "5",
        "bottom_shell_layers": "4",
        "sparse_infill_density": "15%",
        "sparse_infill_pattern": "gyroid",
        "enable_support": "1" if any_supports else "0",
        "support_type": "tree(auto)",
        "filament_colour": filament_colours,
        "filament_type": filament_types,
        "filament_density": filament_densities,
        "filament_diameter": filament_diameters,
        "filament_ids": filament_ids,
        "brickfit_scale_percent": scale_percent,
        "brickfit_fit_settings": fit_settings,
    }

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '  <Default Extension="png" ContentType="image/png"/>\n'
        '  <Default Extension="config" ContentType="text/plain"/>\n'
        '</Types>\n'
    )

    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        '</Relationships>\n'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", root_model_xml)
        for obj_path, obj_xml in object_files.items():
            zf.writestr(obj_path, obj_xml)
        zf.writestr("Metadata/model_settings.config", model_settings_xml)
        zf.writestr("Metadata/project_settings.config", json.dumps(project_settings, indent=2))
        for plate in plates:
            png = _render_plate_thumbnail(plate, area, excludes)
            p_idx = int(plate["plate_index"])
            zf.writestr(f"Metadata/plate_{p_idx}.png", png)
            zf.writestr(f"Metadata/top_plate_{p_idx}.png", png)

    return buf.getvalue()
