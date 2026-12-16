"""Dibujo de las notas de Skim sobre las páginas y prueba de impacto.

Todo trabaja en coordenadas de Poppler (puntos, origen arriba a la
izquierda de la página); quien llama aplica la escala y la rotación.
"""

import math

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

from skimnotes_linux import notes as N  # noqa: E402
from skimnotes_linux.inkpath import smooth_segments  # noqa: E402

from . import icons  # noqa: E402

HANDLE = 4.0


def _rgba(cr, c, a=None):
    cr.set_source_rgba(c[0], c[1], c[2], c[3] if a is None else a)


def _dash(cr, note, lw):
    dash = note.d.get("dashPattern")
    style = note.d.get("borderStyle", 0)
    if isinstance(dash, list) and dash:
        cr.set_dash([max(float(d), 0.1) for d in dash])
    elif style == 1:
        cr.set_dash([3 * max(lw, 1)])
    else:
        cr.set_dash([])


def note_rect(doc, note):
    """Rectángulo de la nota en coordenadas de Poppler (x, y, w, h)."""
    return doc.rect_to_poppler(note.page, note.bounds)


def quads(doc, note):
    """Lista de cuadriláteros (4 puntos Poppler) de una nota de marcado."""
    x, y, w, h = note.bounds
    pts = [N.point_from_string(p) for p in note.d.get("quadrilateralPoints") or [] if isinstance(p, str)]
    pts = [doc.to_poppler(note.page, x + px, y + py) for px, py in pts]
    if len(pts) < 4:
        px, py, pw, ph = doc.rect_to_poppler(note.page, (x, y, w, h))
        pts = [(px, py), (px + pw, py), (px, py + ph), (px + pw, py + ph)]
    return [pts[i:i + 4] for i in range(0, len(pts) // 4 * 4, 4)]


def line_points(doc, note):
    x, y, _w, _h = note.bounds
    sp = N.point_from_string(note.d.get("startPoint"))
    ep = N.point_from_string(note.d.get("endPoint"))
    return doc.to_poppler(note.page, x + sp[0], y + sp[1]), doc.to_poppler(note.page, x + ep[0], y + ep[1])


def ink_paths(doc, note):
    x, y, _w, _h = note.bounds
    out = []
    for plist in note.d.get("pointLists") or []:
        if isinstance(plist, list):
            pts = [N.point_from_string(p) for p in plist if isinstance(p, str)]
            out.append([doc.to_poppler(note.page, x + px, y + py) for px, py in pts])
    return out


# --------------------------------------------------------------------------


def trace_smooth(cr, pts):
    """Traza los puntos como curva suave (el mismo algoritmo que usa Skim)."""
    for seg in smooth_segments(pts):
        if seg[0] == "M":
            cr.move_to(*seg[1])
        elif seg[0] == "L":
            cr.line_to(*seg[1])
        else:
            cr.curve_to(*seg[1], *seg[2], *seg[3])


def _line_end(cr, style, tip, other, lw):
    if style <= 0:
        return
    dx, dy = tip[0] - other[0], tip[1] - other[1]
    L = math.hypot(dx, dy) or 1.0
    ux, uy = dx / L, dy / L
    s = max(3 * lw, 4.0)
    if style in (4, 5):  # flecha abierta / cerrada
        bx, by = tip[0] - ux * s * 1.5, tip[1] - uy * s * 1.5
        cr.move_to(bx - uy * s * 0.75, by + ux * s * 0.75)
        cr.line_to(*tip)
        cr.line_to(bx + uy * s * 0.75, by - ux * s * 0.75)
        if style == 5:
            cr.close_path()
            cr.fill_preserve()
        cr.stroke()
    elif style == 1:
        cr.rectangle(tip[0] - s / 2, tip[1] - s / 2, s, s)
        cr.fill_preserve()
        cr.stroke()
    elif style == 2:
        cr.new_sub_path()
        cr.arc(tip[0], tip[1], s / 2, 0, 2 * math.pi)
        cr.fill_preserve()
        cr.stroke()
    elif style == 3:
        h = s / 2
        cr.move_to(tip[0], tip[1] - h)
        cr.line_to(tip[0] + h, tip[1])
        cr.line_to(tip[0], tip[1] + h)
        cr.line_to(tip[0] - h, tip[1])
        cr.close_path()
        cr.fill_preserve()
        cr.stroke()


def _anchored_icon(cr, x, y, w, h, color, icon):
    """Icono de nota anclada (16 x 16) relleno con su color."""
    cr.save()
    cr.translate(x, y)
    cr.scale(w / 16.0, h / 16.0)
    cr.set_line_width(0.75)
    dark = (color[0] * 0.45, color[1] * 0.45, color[2] * 0.45, 1)
    if icon == 2:      # Note: hoja con esquina doblada
        cr.move_to(2.5, 0.5)
        cr.line_to(10.5, 0.5)
        cr.line_to(13.5, 3.5)
        cr.line_to(13.5, 15.5)
        cr.line_to(2.5, 15.5)
        cr.close_path()
        _rgba(cr, color, 1)
        cr.fill_preserve()
        _rgba(cr, dark)
        cr.stroke()
        for yy in (6, 8.5, 11):
            cr.move_to(4.5, yy)
            cr.line_to(11.5, yy)
        cr.stroke()
    elif icon in (3, 5, 4, 6, 1):  # Help, Paragraph, NewParagraph, Insert, Key
        cr.new_sub_path()
        cr.arc(8, 8, 7.4, 0, 2 * math.pi)
        _rgba(cr, color, 1)
        cr.fill_preserve()
        _rgba(cr, dark)
        cr.stroke()
        ch = {3: "?", 5: "¶", 4: "¶", 6: "^", 1: "⚿"}[icon]
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(Pango.FontDescription("Sans Bold 9"))
        layout.set_text(ch, -1)
        _iw, _ih = layout.get_pixel_size()
        cr.move_to(8 - _iw / 2, 8 - _ih / 2)
        PangoCairo.show_layout(cr, layout)
    else:              # Comment: bocadillo
        cr.translate(0, 16)
        cr.scale(16 / 21.0, -16 / 20.0)
        cr.set_line_width(1.0)
        cr.move_to(12.15, 5.0)
        icons.arc_from(cr, (18, 5), (18, 15.5), 6)
        icons.half_ellipse(cr, (10, 17), (2, 11))
        cr.arc(8, 11, 6, math.pi, math.radians(260))
        cr.line_to(7.6, 2.4)
        cr.close_path()
        _rgba(cr, color, 1)
        cr.fill_preserve()
        _rgba(cr, dark)
        cr.stroke()
        cr.set_source_rgba(dark[0], dark[1], dark[2], 0.6)
        cr.move_to(6.5, 12)
        cr.line_to(13.5, 12)
        cr.move_to(6.5, 9.5)
        cr.line_to(11.5, 9.5)
        cr.stroke()
    cr.restore()


def font_description(note, scale_size=None):
    name = note.d.get("fontName") or "Helvetica"
    size = float(note.d.get("fontSize") or 11.0)
    family = {"LucidaGrande": "Sans", "Helvetica": "Helvetica, Liberation Sans, Sans",
              "Helvetica-Bold": "Helvetica, Liberation Sans, Sans Bold", "Times-Roman": "Times, Liberation Serif, Serif",
              "Courier": "Courier, Liberation Mono, Monospace"}.get(name, name)
    fd = Pango.FontDescription.from_string(family)
    if "Bold" in name:
        fd.set_weight(Pango.Weight.BOLD)
    if "Italic" in name or "Oblique" in name:
        fd.set_style(Pango.Style.ITALIC)
    fd.set_absolute_size((scale_size or size) * Pango.SCALE)
    return fd


def draw_note(cr, doc, note, selected=False):
    t = note.type
    c = note.color
    lw = note.line_width
    cr.save()
    cr.set_dash([])
    if t == "Note":
        x, y, w, h = note_rect(doc, note)
        _anchored_icon(cr, x, y, w, h, c, int(note.d.get("iconType", 0) or 0))

    elif t in ("Square", "Circle"):
        x, y, w, h = note_rect(doc, note)
        ic = note.interior_color
        inset = lw / 2
        if t == "Square":
            cr.rectangle(x + inset, y + inset, max(w - lw, 0), max(h - lw, 0))
        else:
            icons.oval(cr, x + inset, y + inset, max(w - lw, 0.1), max(h - lw, 0.1))
        if ic and ic[3] > 0:
            _rgba(cr, ic)
            cr.fill_preserve()
        if lw > 0:
            cr.set_line_width(lw)
            _dash(cr, note, lw)
            _rgba(cr, c)
            cr.stroke()
        cr.new_path()

    elif t in N.MARKUP_TYPES:
        qs = quads(doc, note)
        if t == "Highlight":
            cr.set_operator(cairo.OPERATOR_MULTIPLY)
            _rgba(cr, c, min(c[3], 1.0))
            for p0, p1, p2, p3 in qs:
                cr.move_to(*p0)
                cr.line_to(*p1)
                cr.line_to(*p3)
                cr.line_to(*p2)
                cr.close_path()
            cr.fill()
        else:
            _rgba(cr, c)
            for p0, p1, p2, p3 in qs:
                qh = math.hypot(p0[0] - p2[0], p0[1] - p2[1])
                th = max(qh / 14.0, 0.75)
                cr.set_line_width(th)
                if t == "StrikeOut":
                    cr.move_to((p0[0] + p2[0]) / 2, (p0[1] + p2[1]) / 2)
                    cr.line_to((p1[0] + p3[0]) / 2, (p1[1] + p3[1]) / 2)
                elif t == "Squiggly":
                    n = max(int(math.hypot(p3[0] - p2[0], p3[1] - p2[1]) / (2 * th + 2)), 1)
                    cr.move_to(p2[0], p2[1] - th)
                    for k in range(1, n + 1):
                        cr.line_to(p2[0] + (p3[0] - p2[0]) * k / n, p2[1] + (p3[1] - p2[1]) * k / n - (th if k % 2 == 0 else 3 * th))
                else:
                    cr.move_to(p2[0], p2[1] - th)
                    cr.line_to(p3[0], p3[1] - th)
                cr.stroke()

    elif t == "Line":
        p1, p2 = line_points(doc, note)
        cr.set_line_width(lw)
        cr.set_line_cap(cairo.LINE_CAP_BUTT)
        _dash(cr, note, lw)
        _rgba(cr, c)
        cr.move_to(*p1)
        cr.line_to(*p2)
        cr.stroke()
        cr.set_dash([])
        ic = note.interior_color
        ss = int(note.d.get("startLineStyle", 0) or 0)
        es = int(note.d.get("endLineStyle", 0) or 0)
        for style, tip, other in ((ss, p1, p2), (es, p2, p1)):
            if style:
                cr.save()
                cr.set_line_width(lw)
                if ic and ic[3] > 0 and style != 5:
                    _rgba(cr, ic)
                else:
                    _rgba(cr, c)
                # el relleno usa el color interior; el trazo, el color de la nota
                _line_end_fill_stroke(cr, style, tip, other, lw, c, ic)
                cr.restore()

    elif t == "Ink":
        cr.set_line_width(lw)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _dash(cr, note, lw)
        _rgba(cr, c)
        for pts in ink_paths(doc, note):
            if not pts:
                continue
            if len(pts) == 1:
                cr.move_to(*pts[0])
                cr.line_to(pts[0][0] + 0.01, pts[0][1])
            else:
                trace_smooth(cr, pts)
            cr.stroke()

    elif t == "FreeText":
        x, y, w, h = note_rect(doc, note)
        if c[3] > 0:
            _rgba(cr, c)
            cr.rectangle(x, y, w, h)
            cr.fill()
        blw = float(note.d.get("lineWidth", 1.0) or 0.0)
        if blw > 0:
            cr.set_line_width(blw)
            _dash(cr, note, blw)
            cr.set_source_rgba(0, 0, 0, 1)
            cr.rectangle(x + blw / 2, y + blw / 2, w - blw, h - blw)
            cr.stroke()
        fc = N.normalize_color(note.d.get("fontColor")) or (0, 0, 0, 1)
        cr.rectangle(x, y, w, h)
        cr.clip()
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(font_description(note))
        layout.set_width(int(max(w - 4 - 2 * blw, 1) * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        al = int(note.d.get("alignment", 0) or 0)
        layout.set_alignment({1: Pango.Alignment.RIGHT, 2: Pango.Alignment.CENTER}.get(al, Pango.Alignment.LEFT))
        layout.set_text(note.contents, -1)
        _rgba(cr, fc)
        cr.move_to(x + 2 + blw, y + 1 + blw)
        PangoCairo.show_layout(cr, layout)
    cr.restore()

    if selected:
        draw_selection(cr, doc, note)


def _line_end_fill_stroke(cr, style, tip, other, lw, c, ic):
    dx, dy = tip[0] - other[0], tip[1] - other[1]
    L = math.hypot(dx, dy) or 1.0
    ux, uy = dx / L, dy / L
    s = max(3 * lw, 4.0)
    path = []
    if style in (4, 5):
        bx, by = tip[0] - ux * s * 1.5, tip[1] - uy * s * 1.5
        cr.move_to(bx - uy * s * 0.75, by + ux * s * 0.75)
        cr.line_to(*tip)
        cr.line_to(bx + uy * s * 0.75, by - ux * s * 0.75)
        if style == 5:
            cr.close_path()
            _rgba(cr, ic if ic and ic[3] > 0 else c)
            cr.fill_preserve()
        _rgba(cr, c)
        cr.stroke()
        return
    if style == 1:
        cr.rectangle(tip[0] - s / 2, tip[1] - s / 2, s, s)
    elif style == 2:
        cr.new_sub_path()
        cr.arc(tip[0], tip[1], s / 2, 0, 2 * math.pi)
    elif style == 3:
        h = s / 2
        cr.move_to(tip[0], tip[1] - h)
        cr.line_to(tip[0] + h, tip[1])
        cr.line_to(tip[0], tip[1] + h)
        cr.line_to(tip[0] - h, tip[1])
        cr.close_path()
    else:
        return
    if ic and ic[3] > 0:
        _rgba(cr, ic)
        cr.fill_preserve()
    _rgba(cr, c)
    cr.stroke()
    del path


def selection_bbox(doc, note):
    t = note.type
    if t in N.MARKUP_TYPES:
        pts = [p for q in quads(doc, note) for p in q]
    elif t == "Line":
        pts = list(line_points(doc, note))
    elif t == "Ink":
        pts = [p for path in ink_paths(doc, note) for p in path]
    else:
        pts = []
    if pts:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
    return note_rect(doc, note)


def resizable(note):
    return note.type in ("FreeText", "Square", "Circle")


def handles(doc, note):
    """Tiradores: lista de (nombre, x, y) en coordenadas Poppler."""
    if note.type == "Line":
        p1, p2 = line_points(doc, note)
        return [("start", p1[0], p1[1]), ("end", p2[0], p2[1])]
    if not resizable(note):
        return []
    x, y, w, h = note_rect(doc, note)
    return [("nw", x, y), ("n", x + w / 2, y), ("ne", x + w, y), ("e", x + w, y + h / 2),
            ("se", x + w, y + h), ("s", x + w / 2, y + h), ("sw", x, y + h), ("w", x, y + h / 2)]


def draw_selection(cr, doc, note):
    m = cr.get_matrix()
    px = 1.0 / max(abs(m.xx) + abs(m.xy), 1e-6)  # un píxel en puntos
    x, y, w, h = selection_bbox(doc, note)
    cr.save()
    cr.set_line_width(px)
    if note.type != "Line":
        cr.set_source_rgba(0.1, 0.35, 0.85, 0.9)
        cr.set_dash([3 * px, 2 * px])
        cr.rectangle(x - px, y - px, w + 2 * px, h + 2 * px)
        cr.stroke()
    cr.set_dash([])
    hs = HANDLE * px
    for _n, hx, hy in handles(doc, note):
        cr.rectangle(hx - hs, hy - hs, 2 * hs, 2 * hs)
        cr.set_source_rgba(1, 1, 1, 1)
        cr.fill_preserve()
        cr.set_source_rgba(0.1, 0.35, 0.85, 1)
        cr.stroke()
    cr.restore()


# --------------------------------------------------------------------------
# prueba de impacto


def _dist_seg(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def hit(doc, note, x, y, tol):
    t = note.type
    if t in N.MARKUP_TYPES:
        for p0, p1, p2, p3 in quads(doc, note):
            xs = [p[0] for p in (p0, p1, p2, p3)]
            ys = [p[1] for p in (p0, p1, p2, p3)]
            if min(xs) - tol <= x <= max(xs) + tol and min(ys) - tol <= y <= max(ys) + tol:
                return True
        return False
    if t == "Line":
        a, b = line_points(doc, note)
        return _dist_seg((x, y), a, b) <= max(tol, note.line_width)
    if t == "Ink":
        for pts in ink_paths(doc, note):
            for a, b in zip(pts, pts[1:] or pts):
                if _dist_seg((x, y), a, b) <= max(tol, note.line_width):
                    return True
        return False
    rx, ry, rw, rh = note_rect(doc, note)
    if t == "Circle" and not (note.interior_color and note.interior_color[3] > 0):
        cx, cy = rx + rw / 2, ry + rh / 2
        if rw <= 0 or rh <= 0:
            return False
        d = math.hypot((x - cx) / (rw / 2), (y - cy) / (rh / 2))
        edge = tol / max(min(rw, rh) / 2, 1)
        return abs(d - 1) <= edge + 0.08
    if t == "Square" and not (note.interior_color and note.interior_color[3] > 0):
        inside = rx - tol <= x <= rx + rw + tol and ry - tol <= y <= ry + rh + tol
        deep = rx + tol < x < rx + rw - tol and ry + tol < y < ry + rh - tol
        return inside and not deep
    return rx - tol <= x <= rx + rw + tol and ry - tol <= y <= ry + rh + tol


def handle_at(doc, note, x, y, tol):
    for name, hx, hy in handles(doc, note):
        if abs(x - hx) <= tol and abs(y - hy) <= tol:
            return name
    return None
