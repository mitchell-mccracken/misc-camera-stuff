"""Convert a simple 2D DXF (LWPOLYLINE with arcs, LINE, ARC, CIRCLE) to a real-size SVG.

usage: python3 dxf2svg.py in.dxf [out.svg]

Units come from $INSUNITS (1 = inches, 4 = mm). The SVG's width/height are in inches
and its viewBox uses 72 units per inch, so Cricut Design Space (which assumes 72 dpi)
and inch-aware programs both import it at the right size.
"""
import math
import sys

MARGIN_IN = 0.1
PT = 72.0


def pairs(path):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    for i in range(0, len(lines) - 1, 2):
        yield int(lines[i].strip()), lines[i + 1].strip()


def entities(path):
    """Yield (type, [(code, value), ...]) for each entity, plus header vars."""
    header, ents = {}, []
    section, cur, var = None, None, None
    prev_was_section = False
    for code, val in pairs(path):
        if code == 0:
            if cur:
                ents.append(cur)
                cur = None
            if val == "SECTION":
                prev_was_section = True
                continue
            if val == "ENDSEC":
                section = None
            elif section == "ENTITIES":
                cur = (val, [])
            continue
        if code == 2 and prev_was_section:
            section = val
            prev_was_section = False
            continue
        if section == "HEADER":
            if code == 9:
                var = val
            elif var:
                header[var] = val
        elif cur:
            cur[1].append((code, val))
    return header, ents


def to_in_factor(header):
    return {1: 1.0, 4: 1 / 25.4, 5: 1 / 2.54, 6: 1 / 0.0254, 2: 12.0}.get(int(header.get("$INSUNITS", 1)), 1.0)


def bulge_arc(p1, p2, b):
    """SVG arc params for a DXF bulge segment, in DXF coordinates (y up)."""
    theta = 4 * math.atan(abs(b))
    c = math.dist(p1, p2)
    r = c / (2 * math.sin(theta / 2))
    large = 1 if theta > math.pi else 0
    return r, large, b > 0  # b>0: counter-clockwise in DXF


def build(path):
    header, ents = entities(path)
    k = to_in_factor(header)
    shapes = []  # list of (kind, data) in inches, DXF y-up
    for typ, g in ents:
        if typ == "LWPOLYLINE":
            pts, closed = [], False
            for code, val in g:
                if code == 70:
                    closed = bool(int(val) & 1)
                elif code == 10:
                    pts.append([float(val) * k, 0.0, 0.0])
                elif code == 20:
                    pts[-1][1] = float(val) * k
                elif code == 42:
                    pts[-1][2] = float(val)
            shapes.append(("poly", (pts, closed)))
        elif typ == "LINE":
            d = {c: float(v) for c, v in g if c in (10, 20, 11, 21)}
            shapes.append(("poly", ([[d[10] * k, d[20] * k, 0], [d[11] * k, d[21] * k, 0]], False)))
        elif typ in ("ARC", "CIRCLE"):
            d = {c: float(v) for c, v in g if c in (10, 20, 40, 50, 51)}
            shapes.append((typ.lower(), (d[10] * k, d[20] * k, d[40] * k, d.get(50, 0), d.get(51, 360))))
        else:
            print(f"warning: skipping {typ}", file=sys.stderr)
    return shapes


def bounds(shapes):
    xs, ys = [], []
    for kind, data in shapes:
        if kind == "poly":
            pts, closed = data
            n = len(pts)
            for i, (x, y, b) in enumerate(pts):
                xs.append(x); ys.append(y)
                if b and (i + 1 < n or closed):
                    # sample the arc so the bounding box includes its bulge
                    x2, y2, _ = pts[(i + 1) % n]
                    for t in [j / 32 for j in range(1, 32)]:
                        px, py = arc_point((x, y), (x2, y2), b, t)
                        xs.append(px); ys.append(py)
        else:
            cx, cy, r, *_ = data
            xs += [cx - r, cx + r]; ys += [cy - r, cy + r]
    return min(xs), min(ys), max(xs), max(ys)


def arc_point(p1, p2, b, t):
    theta = 4 * math.atan(b)
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    c = math.hypot(dx, dy)
    h = c / 2 / math.tan(theta / 2)  # centre offset from chord midpoint
    cx, cy = mx - dy / c * h, my + dx / c * h
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    r = math.hypot(p1[0] - cx, p1[1] - cy)
    a = a1 + theta * t
    return cx + r * math.cos(a), cy + r * math.sin(a)


def svg(shapes):
    x0, y0, x1, y1 = bounds(shapes)
    W, H = x1 - x0 + 2 * MARGIN_IN, y1 - y0 + 2 * MARGIN_IN

    def P(x, y):  # inches, y-up -> viewBox units, y-down
        return (x - x0 + MARGIN_IN) * PT, (y1 - y + MARGIN_IN) * PT

    paths = []
    for kind, data in shapes:
        if kind == "poly":
            pts, closed = data
            n = len(pts)
            d = "M%.3f,%.3f" % P(*pts[0][:2])
            for i in range(n if closed else n - 1):
                x, y, b = pts[i]
                x2, y2, _ = pts[(i + 1) % n]
                ex, ey = P(x2, y2)
                if abs(b) > 1e-9:
                    r, large, ccw = bulge_arc((x, y), (x2, y2), b)
                    # SVG sweep=1 is clockwise on screen; flipping y keeps the picture's
                    # orientation, so DXF counter-clockwise is sweep=0
                    d += " A%.3f,%.3f 0 %d %d %.3f,%.3f" % (r * PT, r * PT, large, 0 if ccw else 1, ex, ey)
                else:
                    d += " L%.3f,%.3f" % (ex, ey)
            if closed:
                d += " Z"
        elif kind == "circle":
            cx, cy, r, *_ = data
            X, Y = P(cx, cy)
            d = "M%.3f,%.3f a%.3f,%.3f 0 1 0 %.3f,0 a%.3f,%.3f 0 1 0 %.3f,0 Z" % (
                X - r * PT, Y, r * PT, r * PT, 2 * r * PT, r * PT, r * PT, -2 * r * PT)
        else:  # arc, counter-clockwise from a0 to a1 in DXF
            cx, cy, r, a0, a1 = data
            sweep = (a1 - a0) % 360 or 360
            sx, sy = P(cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
            ex, ey = P(cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1)))
            d = "M%.3f,%.3f A%.3f,%.3f 0 %d 0 %.3f,%.3f" % (sx, sy, r * PT, r * PT, 1 if sweep > 180 else 0, ex, ey)
        paths.append(f'  <path d="{d}" fill="none" stroke="#000" stroke-width="0.5"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.4f}in" height="{H:.4f}in" '
        f'viewBox="0 0 {W * PT:.3f} {H * PT:.3f}">\n' + "\n".join(paths) + "\n</svg>\n"
    ), (x1 - x0, y1 - y0)


if __name__ == "__main__":
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else src.rsplit(".", 1)[0] + "-cricut.svg"
    text, (w, h) = svg(build(src))
    open(out, "w").write(text)
    print(f"{out}: shape {w:.3f} x {h:.3f} in")
