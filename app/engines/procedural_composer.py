"""Mode B: Local Procedural SVG Vector Composer driven by AI JSON Blueprints & 6D Concept Specs.

Synthesizes rich, structurally distinct, 100% Adobe-Stock-compliant vector graphics
(clean #RRGGBB RGB hex, zero <text>/<image>/<filter>, 20-55+ meaningful geometric/organic paths)
without consuming additional API quota.
"""

from __future__ import annotations

import math
import random
import re
from typing import Any

from app.engines.concept_matrix import ConceptSpec

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _safe_hex(val: Any, fallback: str) -> str:
    s = str(val or "").strip()
    return s.upper() if HEX_RE.match(s) else fallback.upper()


def _mix_hex(hex_a: str, hex_b: str, t: float) -> str:
    """Linear RGB blend between two #RRGGBB colors (pure solid flat RGB output)."""
    t = max(0.0, min(1.0, t))
    a = hex_a.lstrip("#")
    b = hex_b.lstrip("#")
    r = round(int(a[0:2], 16) * (1 - t) + int(b[0:2], 16) * t)
    g = round(int(a[2:4], 16) * (1 - t) + int(b[2:4], 16) * t)
    bl = round(int(a[4:6], 16) * (1 - t) + int(b[4:6], 16) * t)
    return f"#{r:02X}{g:02X}{bl:02X}"


def _pick_archetype(concept: ConceptSpec, blueprint: dict[str, Any] | None) -> str:
    valid = {
        "landscape_layers",
        "architectural_arch",
        "isometric_blocks",
        "botanical_emblem",
        "radial_orb",
        "geometric_waves",
        "infographic_pillars",
        "festive_lanterns",
    }
    if blueprint and blueprint.get("archetype") in valid:
        return str(blueprint["archetype"])

    key = concept.category_key.lower()
    style = concept.style_id.lower()
    if style == "isometric_clean" or concept.composition_id == "isometric_diorama_cluster":
        return "isometric_blocks"
    if key in ("ramadan_eid", "lunar_new_year", "christmas_winter", "new_year", "halloween"):
        return "festive_lanterns"
    if key in ("botanical_flora_nature", "spring_earth_day", "autumn_harvest", "valentines_day"):
        return "botanical_emblem"
    if key in ("architecture_interior",):
        return "architectural_arch"
    if key in ("business_finance", "education_science_infographics", "back_to_school", "black_friday_cyber_monday"):
        return "infographic_pillars"
    if key in ("technology_ai_ui", "health_medical_wellness"):
        return "radial_orb"
    if key in ("summer_vacation", "sustainability_green_energy"):
        return "landscape_layers"
    return "geometric_waves"


def _composition_anchor(comp_id: str, w: int, h: int, rng: random.Random) -> tuple[float, float, float]:
    """Return (cx, cy, scale_factor) based on composition layout."""
    if comp_id == "rule_of_thirds_asymmetric":
        side = rng.choice([0.34, 0.66])
        return w * side, h * rng.uniform(0.46, 0.56), 0.88
    if comp_id == "diagonal_dynamic_flow":
        return w * rng.uniform(0.45, 0.58), h * rng.uniform(0.44, 0.54), 0.94
    if comp_id == "editorial_framed_arch":
        return w * 0.5, h * 0.54, 0.86
    if comp_id == "modular_bento_grid":
        return w * 0.5, h * 0.5, 0.92
    return w * 0.5, h * 0.5, 0.96


def _add_accent_motifs(
    elems: list[str],
    accent_type: str,
    w: int,
    h: int,
    pal: dict[str, str],
    rng: random.Random,
    monoline: bool,
) -> None:
    stroke_w = max(4, round(min(w, h) * 0.004))
    count = rng.randint(6, 12)
    if accent_type == "stars":
        for _ in range(count):
            sx = rng.uniform(w * 0.08, w * 0.92)
            sy = rng.uniform(h * 0.08, h * 0.48)
            r = rng.uniform(min(w, h) * 0.012, min(w, h) * 0.028)
            pts = []
            for k in range(8):
                ang = k * math.pi / 4.0
                rad = r if k % 2 == 0 else r * 0.28
                pts.append(f"{sx + math.cos(ang)*rad:.1f},{sy + math.sin(ang)*rad:.1f}")
            fill = pal["accent"] if rng.random() > 0.35 else pal["light"]
            elems.append(f'<polygon points="{" ".join(pts)}" fill="{fill}" />')
    elif accent_type == "concentric_rings":
        rx = rng.uniform(w * 0.14, w * 0.86)
        ry = rng.uniform(h * 0.16, h * 0.42)
        for i in range(4):
            rad = min(w, h) * (0.04 + i * 0.035)
            col = pal["secondary"] if i % 2 == 0 else pal["accent"]
            elems.append(
                f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="{rad:.1f}" fill="none" '
                f'stroke="{col}" stroke-width="{stroke_w}" />'
            )
    elif accent_type == "hexagons":
        for _ in range(count):
            hx = rng.uniform(w * 0.08, w * 0.92)
            hy = rng.uniform(h * 0.10, h * 0.88)
            rad = rng.uniform(min(w, h) * 0.018, min(w, h) * 0.042)
            pts = [
                f"{hx + rad*math.cos(math.radians(60*k + 30)):.1f},{hy + rad*math.sin(math.radians(60*k + 30)):.1f}"
                for k in range(6)
            ]
            if monoline or rng.random() > 0.5:
                elems.append(
                    f'<polygon points="{" ".join(pts)}" fill="none" stroke="{pal["secondary"]}" '
                    f'stroke-width="{stroke_w}" />'
                )
            else:
                elems.append(f'<polygon points="{" ".join(pts)}" fill="{pal["light"]}" />')
    elif accent_type == "diagonal_lines":
        base_x = rng.uniform(w * 0.05, w * 0.25)
        for i in range(7):
            dx = base_x + i * (w * 0.032)
            elems.append(
                f'<line x1="{dx:.1f}" y1="{h*0.08:.1f}" x2="{dx + w*0.09:.1f}" y2="{h*0.24:.1f}" '
                f'stroke="{pal["accent"] if i % 2 == 0 else pal["primary"]}" '
                f'stroke-width="{stroke_w * 1.4:.1f}" stroke-linecap="round" />'
            )
    else:  # dots / sparkles / leaves
        for i in range(count):
            dx = rng.uniform(w * 0.07, w * 0.93)
            dy = rng.uniform(h * 0.08, h * 0.90)
            r = rng.uniform(min(w, h) * 0.008, min(w, h) * 0.024)
            col = [pal["accent"], pal["secondary"], pal["light"], pal["primary"]][i % 4]
            if monoline and i % 2 == 0:
                elems.append(
                    f'<circle cx="{dx:.1f}" cy="{dy:.1f}" r="{r:.1f}" fill="none" '
                    f'stroke="{col}" stroke-width="{stroke_w}" />'
                )
            else:
                elems.append(f'<circle cx="{dx:.1f}" cy="{dy:.1f}" r="{r:.1f}" fill="{col}" />')


def _draw_landscape_layers(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    # Celestial body (sun or moon)
    sun_x = rng.uniform(w * 0.2, w * 0.8)
    sun_y = rng.uniform(h * 0.18, h * 0.38)
    sun_r = min(w, h) * rng.uniform(0.10, 0.17)
    elems.append(f'<circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="{sun_r*1.28:.1f}" fill="{pal["light"]}" />')
    elems.append(f'<circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="{sun_r:.1f}" fill="{pal["accent"]}" />')

    # Cloud ribbons
    for i in range(3):
        clx = rng.uniform(w * 0.1, w * 0.72)
        cly = rng.uniform(h * 0.10, h * 0.34)
        cw = w * rng.uniform(0.12, 0.22)
        ch = h * rng.uniform(0.025, 0.045)
        elems.append(
            f'<rect x="{clx:.1f}" y="{cly:.1f}" width="{cw:.1f}" height="{ch:.1f}" '
            f'rx="{ch/2:.1f}" fill="{pal["light"]}" />'
        )

    # 5 layered sculpted horizon hills (paper-cut / flat editorial style)
    layer_colors = [
        _mix_hex(pal["light"], pal["secondary"], 0.35),
        pal["secondary"],
        _mix_hex(pal["secondary"], pal["primary"], 0.5),
        pal["primary"],
        pal["dark"],
    ]
    for idx, col in enumerate(layer_colors):
        base_y = h * (0.44 + idx * 0.105)
        p1x = w * rng.uniform(0.18, 0.35)
        p1y = base_y - h * rng.uniform(0.06, 0.16)
        p2x = w * rng.uniform(0.55, 0.82)
        p2y = base_y + h * rng.uniform(-0.12, 0.08)
        d = (
            f"M 0 {base_y:.1f} "
            f"C {p1x:.1f} {p1y:.1f}, {p2x:.1f} {p2y:.1f}, {w} {base_y + rng.uniform(-h*0.06, h*0.06):.1f} "
            f"L {w} {h} L 0 {h} Z"
        )
        stroke_attr = f' stroke="{pal["dark"]}" stroke-width="6"' if monoline else ""
        elems.append(f'<path d="{d}" fill="{col}"{stroke_attr} />')

    # Foreground stylized geometric trees / wind-turbine masts / sailboats
    motif_kind = rng.choice(["pines", "turbines", "arches"])
    for i in range(5):
        tx = w * (0.14 + i * 0.17 + rng.uniform(-0.04, 0.04))
        ty = h * rng.uniform(0.68, 0.84)
        th = h * rng.uniform(0.10, 0.18)
        if motif_kind == "pines":
            tw = th * 0.48
            elems.append(
                f'<polygon points="{tx:.1f},{ty-th:.1f} {tx-tw:.1f},{ty:.1f} {tx+tw:.1f},{ty:.1f}" '
                f'fill="{pal["accent"] if i % 2 == 0 else pal["light"]}" />'
            )
            elems.append(
                f'<rect x="{tx-tw*0.14:.1f}" y="{ty:.1f}" width="{tw*0.28:.1f}" height="{th*0.22:.1f}" '
                f'fill="{pal["dark"]}" />'
            )
        elif motif_kind == "turbines":
            elems.append(
                f'<rect x="{tx-5:.1f}" y="{ty-th:.1f}" width="10" height="{th:.1f}" fill="{pal["light"]}" />'
            )
            for b in range(3):
                ang = math.radians(b * 120 + i * 25)
                bx = tx + math.cos(ang) * th * 0.42
                by = (ty - th) + math.sin(ang) * th * 0.42
                elems.append(
                    f'<line x1="{tx:.1f}" y1="{ty-th:.1f}" x2="{bx:.1f}" y2="{by:.1f}" '
                    f'stroke="{pal["accent"]}" stroke-width="10" stroke-linecap="round" />'
                )
        else:
            aw = th * 0.7
            elems.append(
                f'<path d="M {tx-aw/2:.1f} {ty:.1f} L {tx-aw/2:.1f} {ty-th*0.6:.1f} '
                f'A {aw/2:.1f} {aw/2:.1f} 0 0 1 {tx+aw/2:.1f} {ty-th*0.6:.1f} L {tx+aw/2:.1f} {ty:.1f} Z" '
                f'fill="{pal["light"] if i % 2 == 0 else pal["accent"]}" />'
            )
    return elems


def _draw_isometric_blocks(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    unit = min(w, h) * rng.uniform(0.075, 0.095)
    cos30 = math.cos(math.radians(30))
    sin30 = 0.5

    def iso_cube(gx: float, gy: float, gz: float, ch_mult: float, top_c: str, left_c: str, right_c: str) -> None:
        px = cx + (gx - gy) * unit * cos30 * 1.45
        py = cy + (gx + gy) * unit * sin30 * 1.45 - gz * unit
        bh = unit * ch_mult
        dx = unit * cos30
        dy = unit * sin30

        top_pts = f"{px:.1f},{py-bh-dy:.1f} {px+dx:.1f},{py-bh:.1f} {px:.1f},{py-bh+dy:.1f} {px-dx:.1f},{py-bh:.1f}"
        left_pts = f"{px-dx:.1f},{py-bh:.1f} {px:.1f},{py-bh+dy:.1f} {px:.1f},{py+dy:.1f} {px-dx:.1f},{py:.1f}"
        right_pts = f"{px+dx:.1f},{py-bh:.1f} {px:.1f},{py-bh+dy:.1f} {px:.1f},{py+dy:.1f} {px+dx:.1f},{py:.1f}"

        st = f' stroke="{pal["dark"]}" stroke-width="5" stroke-linejoin="round"' if monoline else ""
        elems.append(f'<polygon points="{left_pts}" fill="{left_c}"{st} />')
        elems.append(f'<polygon points="{right_pts}" fill="{right_c}"{st} />')
        elems.append(f'<polygon points="{top_pts}" fill="{top_c}"{st} />')

    # Base isometric platform shadow
    plat_w = unit * 4.8
    plat_h = unit * 2.6
    elems.append(
        f'<polygon points="{cx:.1f},{cy-plat_h*0.4:.1f} {cx+plat_w:.1f},{cy+plat_h*0.2:.1f} '
        f'{cx:.1f},{cy+plat_h*0.85:.1f} {cx-plat_w:.1f},{cy+plat_h*0.2:.1f}" fill="{pal["light"]}" />'
    )

    grid_coords = [(x, y) for x in range(-2, 3) for y in range(-2, 3)]
    rng.shuffle(grid_coords)
    chosen = sorted(grid_coords[: rng.randint(9, 14)], key=lambda p: (p[0] + p[1]))

    color_sets = [
        (pal["light"], pal["secondary"], pal["primary"]),
        (pal["accent"], _mix_hex(pal["accent"], pal["primary"], 0.45), pal["dark"]),
        (_mix_hex(pal["light"], pal["accent"], 0.4), pal["primary"], pal["dark"]),
    ]

    for idx, (gx, gy) in enumerate(chosen):
        height_mult = rng.uniform(0.65, 2.35)
        cset = color_sets[idx % len(color_sets)]
        iso_cube(gx * 0.72, gy * 0.72, 0.0, height_mult, cset[0], cset[1], cset[2])

    # Floating connector orbital arcs
    elems.append(
        f'<ellipse cx="{cx:.1f}" cy="{cy - unit*1.2:.1f}" rx="{unit*3.4:.1f}" ry="{unit*1.25:.1f}" '
        f'fill="none" stroke="{pal["accent"]}" stroke-width="6" stroke-dasharray="22 14" />'
    )
    return elems


def _draw_architectural_arch(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    arch_w = min(w, h) * rng.uniform(0.42, 0.56)
    arch_h = h * rng.uniform(0.66, 0.76)
    bottom_y = h * 0.88
    top_y = bottom_y - arch_h
    r = arch_w / 2.0

    # Outer geometric wall panel
    elems.append(
        f'<rect x="{cx - arch_w*0.88:.1f}" y="{top_y - h*0.04:.1f}" width="{arch_w*1.76:.1f}" '
        f'height="{arch_h + h*0.04:.1f}" rx="24" fill="{pal["light"]}" />'
    )

    # Nested architectural arches creating perspective tunnel
    arch_colors = [pal["primary"], pal["secondary"], _mix_hex(pal["secondary"], pal["light"], 0.5), pal["bg"]]
    for i, col in enumerate(arch_colors):
        scale = 1.0 - i * 0.17
        rw = r * scale
        ah = arch_h * (1.0 - i * 0.08)
        offset_x = i * rng.uniform(-18, 22)
        ax = cx + offset_x
        ay_top = bottom_y - ah + rw
        d = (
            f"M {ax - rw:.1f} {bottom_y:.1f} L {ax - rw:.1f} {ay_top:.1f} "
            f"A {rw:.1f} {rw:.1f} 0 0 1 {ax + rw:.1f} {ay_top:.1f} "
            f"L {ax + rw:.1f} {bottom_y:.1f} Z"
        )
        st = f' stroke="{pal["dark"]}" stroke-width="6"' if monoline else ""
        elems.append(f'<path d="{d}" fill="{col}"{st} />')

    # Sun orb inside arch
    elems.append(
        f'<circle cx="{cx:.1f}" cy="{top_y + arch_h*0.36:.1f}" r="{r*0.34:.1f}" fill="{pal["accent"]}" />'
    )

    # Stepped modernist staircase leading into arch
    steps = 6
    for s in range(steps):
        sw = arch_w * (0.45 + s * 0.12)
        sh = h * 0.028
        sy = bottom_y - (steps - s) * sh * 0.75 + sh
        col = pal["dark"] if s % 2 == 0 else pal["primary"]
        elems.append(f'<rect x="{cx - sw/2:.1f}" y="{sy:.1f}" width="{sw:.1f}" height="{sh:.1f}" fill="{col}" />')

    # Side columns & windows
    for side in (-1, 1):
        col_x = cx + side * arch_w * 0.72
        for row in range(3):
            wy = top_y + h * (0.14 + row * 0.16)
            elems.append(
                f'<rect x="{col_x - 38:.1f}" y="{wy:.1f}" width="76" height="110" rx="38" '
                f'fill="{pal["secondary"] if row % 2 == 0 else pal["accent"]}" />'
            )
    return elems


def _draw_botanical_emblem(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    rad = min(w, h) * rng.uniform(0.30, 0.36)

    # Geometric backdrop badge (circle or arch)
    if rng.random() > 0.45:
        elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rad*1.12:.1f}" fill="{pal["light"]}" />')
        elems.append(
            f'<circle cx="{cx + rad*0.22:.1f}" cy="{cy - rad*0.18:.1f}" r="{rad*0.62:.1f}" fill="{pal["accent"]}" />'
        )
    else:
        elems.append(
            f'<rect x="{cx - rad*0.95:.1f}" y="{cy - rad*1.05:.1f}" width="{rad*1.9:.1f}" '
            f'height="{rad*2.1:.1f}" rx="{rad*0.95:.1f}" fill="{pal["light"]}" />'
        )

    # Ceramic minimalist vase at base
    vase_y = cy + rad * 0.32
    vase_w = rad * rng.uniform(0.45, 0.62)
    vase_h = rad * rng.uniform(0.55, 0.68)
    elems.append(
        f'<path d="M {cx - vase_w*0.42:.1f} {vase_y:.1f} '
        f'C {cx - vase_w*0.85:.1f} {vase_y + vase_h*0.45:.1f}, {cx - vase_w*0.65:.1f} {vase_y + vase_h:.1f}, '
        f'{cx:.1f} {vase_y + vase_h:.1f} '
        f'C {cx + vase_w*0.65:.1f} {vase_y + vase_h:.1f}, {cx + vase_w*0.85:.1f} {vase_y + vase_h*0.45:.1f}, '
        f'{cx + vase_w*0.42:.1f} {vase_y:.1f} Z" fill="{pal["primary"]}" />'
    )

    # Multi-branch curved botanical leaves
    stems = rng.randint(5, 8)
    for s in range(stems):
        angle = math.radians(-145 + (110.0 * s / max(1, stems - 1)) + rng.uniform(-8, 8))
        length = rad * rng.uniform(0.85, 1.38)
        ex = cx + math.cos(angle) * length
        ey = vase_y + math.sin(angle) * length
        ctrl_x = (cx + ex) / 2.0 + rng.uniform(-rad * 0.25, rad * 0.25)
        ctrl_y = (vase_y + ey) / 2.0 - rad * 0.12
        elems.append(
            f'<path d="M {cx:.1f} {vase_y + 10:.1f} Q {ctrl_x:.1f} {ctrl_y:.1f} {ex:.1f} {ey:.1f}" '
            f'fill="none" stroke="{pal["dark"]}" stroke-width="8" stroke-linecap="round" />'
        )

        # Pair of sculpted botanical leaves along each stem
        for t in (0.48, 0.78, 1.0):
            lx = (1 - t) ** 2 * cx + 2 * (1 - t) * t * ctrl_x + t**2 * ex
            ly = (1 - t) ** 2 * vase_y + 2 * (1 - t) * t * ctrl_y + t**2 * ey
            leaf_len = rad * rng.uniform(0.18, 0.30) * (1.15 - 0.3 * t)
            leaf_w = leaf_len * 0.48
            leaf_ang = angle + (0.55 if (s + int(t * 10)) % 2 == 0 else -0.55)
            tip_x = lx + math.cos(leaf_ang) * leaf_len
            tip_y = ly + math.sin(leaf_ang) * leaf_len
            perp_x = -math.sin(leaf_ang) * leaf_w
            perp_y = math.cos(leaf_ang) * leaf_w
            mid_x = (lx + tip_x) / 2.0
            mid_y = (ly + tip_y) / 2.0
            lcol = pal["secondary"] if (s + int(t * 10)) % 2 == 0 else _mix_hex(pal["secondary"], pal["primary"], 0.45)
            st = f' stroke="{pal["dark"]}" stroke-width="5"' if monoline else ""
            elems.append(
                f'<path d="M {lx:.1f} {ly:.1f} Q {mid_x+perp_x:.1f} {mid_y+perp_y:.1f} {tip_x:.1f} {tip_y:.1f} '
                f'Q {mid_x-perp_x:.1f} {mid_y-perp_y:.1f} {lx:.1f} {ly:.1f} Z" fill="{lcol}"{st} />'
            )

    # Decorative berry / blossom circles
    for b in range(6):
        ang = rng.uniform(-math.pi * 0.9, -math.pi * 0.1)
        dist = rad * rng.uniform(0.5, 1.15)
        bx = cx + math.cos(ang) * dist
        by = vase_y + math.sin(ang) * dist
        br = rad * rng.uniform(0.04, 0.08)
        elems.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{br:.1f}" fill="{pal["accent"]}" />')
    return elems


def _draw_radial_orb(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    max_r = min(w, h) * rng.uniform(0.36, 0.43)

    # Concentric precision rings
    ring_count = rng.randint(5, 7)
    for i in range(ring_count):
        r = max_r * (1.0 - i / (ring_count + 0.8))
        if i == 0:
            elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{pal["light"]}" />')
        elif i % 2 == 1:
            elems.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" '
                f'stroke="{pal["secondary"]}" stroke-width="{10 if not monoline else 6}" '
                f'stroke-dasharray="{28 + i*10} {16 + i*4}" />'
            )
        else:
            elems.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" '
                f'stroke="{pal["primary"]}" stroke-width="6" />'
            )

    # Radial neural / lotus / atomic petals & satellite nodes
    spokes = rng.randint(8, 14)
    for k in range(spokes):
        ang = (2.0 * math.pi * k) / spokes + rng.uniform(-0.08, 0.08)
        r_inner = max_r * rng.uniform(0.22, 0.34)
        r_outer = max_r * rng.uniform(0.62, 0.95)
        x1, y1 = cx + math.cos(ang) * r_inner, cy + math.sin(ang) * r_inner
        x2, y2 = cx + math.cos(ang) * r_outer, cy + math.sin(ang) * r_outer
        elems.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{pal["dark"]}" stroke-width="6" stroke-linecap="round" />'
        )
        node_r = max_r * rng.uniform(0.045, 0.085)
        col = [pal["primary"], pal["secondary"], pal["accent"]][k % 3]
        elems.append(f'<circle cx="{x2:.1f}" cy="{y2:.1f}" r="{node_r:.1f}" fill="{col}" />')

    # Core geometric polygon emblem
    sides = rng.choice([6, 8, 12])
    core_r = max_r * 0.28
    pts = [
        f"{cx + core_r*math.cos(2*math.pi*i/sides):.1f},{cy + core_r*math.sin(2*math.pi*i/sides):.1f}"
        for i in range(sides)
    ]
    elems.append(f'<polygon points="{" ".join(pts)}" fill="{pal["primary"]}" />')
    elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{core_r*0.52:.1f}" fill="{pal["accent"]}" />')
    return elems


def _draw_geometric_waves(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    # Bauhaus / modern presentation wave bands + geometric anchors
    band_count = rng.randint(6, 9)
    palette_cycle = [
        pal["light"],
        _mix_hex(pal["light"], pal["secondary"], 0.45),
        pal["secondary"],
        _mix_hex(pal["secondary"], pal["primary"], 0.55),
        pal["primary"],
        pal["accent"],
        pal["dark"],
    ]
    orientation = rng.choice(["horizontal", "diagonal"])

    for i in range(band_count):
        col = palette_cycle[i % len(palette_cycle)]
        if orientation == "horizontal":
            y0 = h * (0.14 + i * (0.76 / band_count))
            amp = h * rng.uniform(0.08, 0.18)
            c1x = w * rng.uniform(0.22, 0.42)
            c2x = w * rng.uniform(0.58, 0.78)
            d = (
                f"M 0 {y0:.1f} C {c1x:.1f} {y0 - amp:.1f}, {c2x:.1f} {y0 + amp:.1f}, {w} {y0 - amp*0.35:.1f} "
                f"L {w} {h} L 0 {h} Z"
            )
        else:
            x0 = w * (-0.1 + i * (1.2 / band_count))
            d = (
                f"M {x0:.1f} 0 C {x0 + w*0.18:.1f} {h*0.33:.1f}, {x0 - w*0.16:.1f} {h*0.66:.1f}, "
                f"{x0 + w*0.12:.1f} {h} L {w} {h} L {w} 0 Z"
            )
        st = f' stroke="{pal["dark"]}" stroke-width="5"' if monoline else ""
        elems.append(f'<path d="{d}" fill="{col}"{st} />')

    # Crisp Bauhaus geometric foreground shapes
    for j in range(6):
        gx = rng.uniform(w * 0.14, w * 0.86)
        gy = rng.uniform(h * 0.14, h * 0.84)
        size = min(w, h) * rng.uniform(0.06, 0.16)
        shape = j % 3
        col = [pal["accent"], pal["light"], pal["primary"]][j % 3]
        if shape == 0:
            elems.append(f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="{size*0.5:.1f}" fill="{col}" />')
        elif shape == 1:
            elems.append(
                f'<rect x="{gx-size*0.5:.1f}" y="{gy-size*0.5:.1f}" width="{size:.1f}" '
                f'height="{size:.1f}" rx="{size*0.12:.1f}" fill="{col}" />'
            )
        else:
            elems.append(
                f'<path d="M {gx-size*0.5:.1f} {gy:.1f} A {size*0.5:.1f} {size*0.5:.1f} 0 0 1 '
                f'{gx+size*0.5:.1f} {gy:.1f} Z" fill="{col}" />'
            )
    return elems


def _draw_infographic_pillars(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    # Clean dashboard card backdrop
    card_w = w * 0.76
    card_h = h * 0.72
    card_x = cx - card_w / 2.0
    card_y = cy - card_h / 2.0
    elems.append(
        f'<rect x="{card_x:.1f}" y="{card_y:.1f}" width="{card_w:.1f}" height="{card_h:.1f}" '
        f'rx="48" fill="{pal["light"]}" />'
    )

    # Horizontal subtle grid lines
    for g in range(1, 5):
        gy = card_y + card_h * (g / 5.0)
        elems.append(
            f'<line x1="{card_x + card_w*0.08:.1f}" y1="{gy:.1f}" '
            f'x2="{card_x + card_w*0.92:.1f}" y2="{gy:.1f}" '
            f'stroke="{pal["bg"]}" stroke-width="6" />'
        )

    # Ascending geometric bars / modular stages
    bars = rng.randint(5, 7)
    bar_area_w = card_w * 0.78
    bar_step = bar_area_w / bars
    bar_w = bar_step * 0.58
    base_y = card_y + card_h * 0.84
    points: list[str] = []

    for i in range(bars):
        bx = card_x + card_w * 0.11 + i * bar_step
        ratio = 0.22 + (0.62 * (i + 1) / bars) + rng.uniform(-0.07, 0.06)
        bh = card_h * 0.65 * max(0.18, min(0.92, ratio))
        by = base_y - bh
        col = [pal["secondary"], pal["primary"], pal["accent"]][i % 3]
        st = f' stroke="{pal["dark"]}" stroke-width="5"' if monoline else ""
        elems.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
            f'rx="{bar_w*0.18:.1f}" fill="{col}"{st} />'
        )
        points.append(f"{bx + bar_w/2:.1f},{by - 32:.1f}")

    # Ascending trajectory curve + nodes + arrowhead
    elems.append(
        f'<polyline points="{" ".join(points)}" fill="none" stroke="{pal["dark"]}" '
        f'stroke-width="12" stroke-linecap="round" stroke-linejoin="round" />'
    )
    for pt in points:
        px, py = pt.split(",")
        elems.append(f'<circle cx="{px}" cy="{py}" r="22" fill="{pal["accent"]}" stroke="{pal["dark"]}" stroke-width="7" />')

    # Decorative geometric KPI ring at top-left
    kpi_x = card_x + card_w * 0.16
    kpi_y = card_y + card_h * 0.20
    kpi_r = min(w, h) * 0.07
    elems.append(f'<circle cx="{kpi_x:.1f}" cy="{kpi_y:.1f}" r="{kpi_r:.1f}" fill="none" stroke="{pal["bg"]}" stroke-width="20" />')
    elems.append(
        f'<circle cx="{kpi_x:.1f}" cy="{kpi_y:.1f}" r="{kpi_r:.1f}" fill="none" '
        f'stroke="{pal["primary"]}" stroke-width="20" stroke-dasharray="{kpi_r*4.1:.1f} {kpi_r*3:.1f}" />'
    )
    return elems


def _draw_festive_lanterns(
    w: int, h: int, pal: dict[str, str], rng: random.Random, monoline: bool, cx: float, cy: float
) -> list[str]:
    elems: list[str] = []
    # Layered festive night/holiday backdrop with crescent or sunburst
    orb_x = cx + rng.uniform(-w * 0.12, w * 0.12)
    orb_y = h * rng.uniform(0.32, 0.44)
    orb_r = min(w, h) * rng.uniform(0.20, 0.28)
    elems.append(f'<circle cx="{orb_x:.1f}" cy="{orb_y:.1f}" r="{orb_r:.1f}" fill="{pal["accent"]}" />')
    if rng.random() > 0.4:
        # Crescent cutout illusion using bg color circle
        elems.append(
            f'<circle cx="{orb_x + orb_r*0.36:.1f}" cy="{orb_y - orb_r*0.18:.1f}" '
            f'r="{orb_r*0.86:.1f}" fill="{pal["bg"]}" />'
        )

    # Stylized festive silhouette horizon (domes / pagoda / winter pines)
    horizon_y = h * 0.78
    elems.append(f'<rect x="0" y="{horizon_y:.1f}" width="{w}" height="{h - horizon_y:.1f}" fill="{pal["dark"]}" />')
    for i in range(7):
        dx = w * (0.08 + i * 0.14)
        dr = w * rng.uniform(0.05, 0.09)
        elems.append(
            f'<path d="M {dx-dr:.1f} {horizon_y+10:.1f} Q {dx:.1f} {horizon_y - dr*1.45:.1f} '
            f'{dx+dr:.1f} {horizon_y+10:.1f} Z" fill="{pal["primary"] if i % 2 == 0 else pal["secondary"]}" />'
        )

    # Hanging ornate geometric lanterns from top edge
    lantern_count = rng.randint(4, 6)
    for i in range(lantern_count):
        lx = w * (0.14 + (0.72 * i / max(1, lantern_count - 1)))
        cord_len = h * rng.uniform(0.12, 0.36)
        lw = min(w, h) * rng.uniform(0.055, 0.085)
        lh = lw * rng.uniform(1.35, 1.75)
        elems.append(f'<line x1="{lx:.1f}" y1="0" x2="{lx:.1f}" y2="{cord_len:.1f}" stroke="{pal["dark"]}" stroke-width="6" />')
        # Cap
        elems.append(f'<rect x="{lx - lw*0.38:.1f}" y="{cord_len:.1f}" width="{lw*0.76:.1f}" height="{lh*0.12:.1f}" rx="6" fill="{pal["dark"]}" />')
        # Lantern body
        body_y = cord_len + lh * 0.10
        col = [pal["primary"], pal["secondary"], pal["accent"]][i % 3]
        st = f' stroke="{pal["dark"]}" stroke-width="5"' if monoline else ""
        elems.append(
            f'<ellipse cx="{lx:.1f}" cy="{body_y + lh*0.42:.1f}" rx="{lw*0.58:.1f}" ry="{lh*0.45:.1f}" fill="{col}"{st} />'
        )
        # Inner luminous core
        elems.append(
            f'<ellipse cx="{lx:.1f}" cy="{body_y + lh*0.42:.1f}" rx="{lw*0.26:.1f}" ry="{lh*0.30:.1f}" fill="{pal["light"]}" />'
        )
        # Tassel
        tassel_y = body_y + lh * 0.87
        elems.append(
            f'<line x1="{lx:.1f}" y1="{tassel_y:.1f}" x2="{lx:.1f}" y2="{tassel_y + lh*0.26:.1f}" '
            f'stroke="{pal["accent"]}" stroke-width="8" stroke-linecap="round" />'
        )
    return elems


def compose_svg_from_blueprint(
    concept: ConceptSpec,
    blueprint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Synthesize a structurally unique, Adobe-Stock-compliant SVG and metadata from a ConceptSpec
    and optional AI JSON blueprint (Mode B).
    """
    rng = random.Random(concept.variation_seed)
    w, h = concept.svg_width, concept.svg_height

    # Merge palette cleanly with safe RGB Hex checks
    base_pal = dict(concept.palette)
    overrides = (blueprint or {}).get("palette_overrides") or {}
    pal = {
        "bg": _safe_hex(overrides.get("bg"), base_pal["bg"]),
        "primary": _safe_hex(overrides.get("primary"), base_pal["primary"]),
        "secondary": _safe_hex(overrides.get("secondary"), base_pal["secondary"]),
        "accent": _safe_hex(overrides.get("accent"), base_pal["accent"]),
        "dark": _safe_hex(overrides.get("dark"), base_pal["dark"]),
        "light": _safe_hex(overrides.get("light"), base_pal["light"]),
    }

    archetype = _pick_archetype(concept, blueprint)
    monoline = (concept.style_id == "clean_monoline") or (
        (blueprint or {}).get("stroke_mode") == "monoline_accent"
    )
    cx, cy, _ = _composition_anchor(concept.composition_id, w, h, rng)

    bg_layer = [f'<rect x="0" y="0" width="{w}" height="{h}" fill="{pal["bg"]}" />']

    # Subtle framing or modular bento background structure for layout diversity
    if concept.composition_id == "modular_bento_grid":
        pad = min(w, h) * 0.05
        bg_layer.append(
            f'<rect x="{pad:.1f}" y="{pad:.1f}" width="{w - 2*pad:.1f}" height="{h - 2*pad:.1f}" '
            f'rx="44" fill="none" stroke="{pal["light"]}" stroke-width="14" />'
        )
    elif concept.composition_id == "editorial_framed_arch":
        pad = min(w, h) * 0.045
        bg_layer.append(
            f'<rect x="{pad:.1f}" y="{pad:.1f}" width="{w - 2*pad:.1f}" height="{h - 2*pad:.1f}" '
            f'rx="28" fill="none" stroke="{pal["primary"]}" stroke-width="6" />'
        )

    draw_fn = {
        "landscape_layers": _draw_landscape_layers,
        "isometric_blocks": _draw_isometric_blocks,
        "architectural_arch": _draw_architectural_arch,
        "botanical_emblem": _draw_botanical_emblem,
        "radial_orb": _draw_radial_orb,
        "geometric_waves": _draw_geometric_waves,
        "infographic_pillars": _draw_infographic_pillars,
        "festive_lanterns": _draw_festive_lanterns,
    }[archetype]

    main_layer = draw_fn(w, h, pal, rng, monoline, cx, cy)

    accent_layer: list[str] = []
    accent_type = (blueprint or {}).get("accent_motif") or rng.choice(
        ["stars", "concentric_rings", "hexagons", "diagonal_lines", "dots"]
    )
    _add_accent_motifs(accent_layer, str(accent_type), w, h, pal, rng, monoline)

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">\n'
        f'  <g id="background-layer">\n    ' + "\n    ".join(bg_layer) + "\n  </g>\n"
        f'  <g id="main-artwork">\n    ' + "\n    ".join(main_layer) + "\n  </g>\n"
        f'  <g id="accent-details">\n    ' + "\n    ".join(accent_layer) + "\n  </g>\n"
        f"</svg>\n"
    )

    # Construct commercial English metadata (using AI blueprint templates when available)
    bp_title = (blueprint or {}).get("title_template")
    if bp_title and isinstance(bp_title, str) and len(bp_title.strip()) >= 15:
        title = f"{bp_title.strip()} in {concept.composition_label} {concept.style_label}"
    else:
        subj_cap = concept.subject[0].upper() + concept.subject[1:]
        prefix = f"{concept.season_event} " if concept.season_event else ""
        title = (
            f"{prefix}{subj_cap} {concept.style_label} illustration "
            f"with {concept.composition_label.lower()} layout for commercial design"
        )

    bp_keywords = (blueprint or {}).get("keywords")
    combined_kw: list[str] = []
    combined_kw.extend(concept.core_keywords)
    if isinstance(bp_keywords, list):
        combined_kw.extend([str(k) for k in bp_keywords])
    # Extract descriptive words from style, composition, palette, subject
    for token in re.findall(r"[a-zA-Z]{3,}", f"{concept.subject} {concept.style_label} {concept.composition_label}"):
        combined_kw.append(token.lower())
    combined_kw.extend(concept.secondary_keywords)

    cat_id = int((blueprint or {}).get("category_id") or concept.adobe_category_id)

    return {
        "svg": svg,
        "title": title,
        "keywords": combined_kw,
        "category_id": cat_id,
        "archetype": archetype,
    }
