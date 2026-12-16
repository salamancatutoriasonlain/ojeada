"""Iconos de la barra de herramientas y de los tipos de nota.

Son traducciones a cairo de los dibujos vectoriales que Skim genera por
código en NSImage_SKExtensions.m (licencia BSD, © Christiaan Hofman y
colaboradores), para que Ojeada tenga el mismo aspecto. Las coordenadas
son las de Cocoa (origen abajo a la izquierda).
"""

import math

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

KAPPA = 0.5522847498

# Mano abierta de Skim (NSBezierPath_SKExtensions.m, openHandBezierPath)
HAND = [('M', 12.5559, 15.4258), ('C', 12.4578, 15.8008, 12.3598, 16.2727, 12.1496, 16.9777), ('C', 11.9828, 17.5348, 11.8078, 17.8367, 11.6797, 18.2109), ('C', 11.5246, 18.6656, 11.3766, 18.9316, 11.1836, 19.3918), ('C', 11.0445, 19.7207, 10.8195, 20.4398, 10.7266, 20.8316), ('C', 10.6078, 21.3406, 10.7598, 21.7559, 10.9707, 22.0379), ('C', 11.2238, 22.377, 11.9328, 22.5277, 12.3277, 22.3887), ('C', 12.6988, 22.259, 13.0719, 21.877, 13.2438, 21.6008), ('C', 13.5316, 21.1406, 13.6008, 20.9688, 13.9605, 20.059), ('C', 14.3535, 19.0668, 14.5246, 18.1406, 14.5719, 17.8277), ('L', 14.6566, 17.3758), ('C', 14.6559, 17.4156, 14.6137, 18.4977, 14.6129, 18.5379), ('C', 14.5777, 19.5668, 14.5527, 20.3609, 14.5746, 21.477), ('C', 14.5766, 21.6027, 14.6387, 22.0637, 14.6586, 22.1918), ('C', 14.7367, 22.6918, 14.9637, 22.9918, 15.3316, 23.1707), ('C', 15.7438, 23.3719, 16.2578, 23.3859, 16.7328, 23.1879), ('C', 17.1559, 23.0148, 17.3586, 22.6379, 17.4195, 22.1656), ('C', 17.4336, 22.0566, 17.5137, 21.1789, 17.5129, 21.059), ('C', 17.4996, 20.034, 17.5188, 19.418, 17.5277, 18.8848), ('C', 17.5316, 18.6539, 17.5309, 17.2598, 17.5445, 17.4156), ('C', 17.6059, 18.0719, 17.6387, 20.6047, 17.8887, 21.3578), ('C', 18.0328, 21.7906, 18.2938, 22.1039, 18.6828, 22.2867), ('C', 19.1137, 22.4898, 19.7957, 22.3566, 20.0867, 22.0438), ('C', 20.3719, 21.7387, 20.5328, 21.352, 20.5688, 20.8906), ('C', 20.6008, 20.4859, 20.5496, 19.9938, 20.5488, 19.6457), ('C', 20.5488, 18.7789, 20.5277, 18.3219, 20.5117, 17.5246), ('C', 20.5105, 17.4867, 20.4969, 17.227, 20.5348, 17.343), ('C', 20.6285, 17.6227, 20.7227, 17.8848, 20.8008, 18.0879), ('C', 20.8496, 18.2129, 21.0418, 18.702, 21.1598, 18.9469), ('C', 21.2738, 19.1809, 21.3707, 19.3156, 21.5746, 19.6348), ('C', 21.7746, 19.9477, 21.9898, 20.0828, 22.2426, 20.1957), ('C', 22.7828, 20.4309, 23.3516, 20.084, 23.5438, 19.6047), ('C', 23.6297, 19.3898, 23.5527, 18.8918, 23.5156, 18.4996), ('C', 23.4547, 17.8527, 23.2617, 17.1938, 23.1637, 16.852), ('C', 23.0355, 16.4047, 22.8898, 15.6168, 22.8238, 15.2508), ('C', 22.7516, 14.8566, 22.5898, 13.8688, 22.4648, 13.4309), ('C', 22.3785, 13.1297, 22.0938, 12.4527, 21.8129, 12.0469), ('C', 21.8129, 12.0469, 20.7387, 10.7969, 20.6207, 10.2348), ('C', 20.5035, 9.67188, 20.5426, 9.66797, 20.5195, 9.26992), ('C', 20.4957, 8.8707, 20.4957, 8.8707, 20.6406, 8.34688), ('C', 20.6406, 8.34688, 19.8387, 8.24297, 19.4066, 8.31289), ('C', 19.0156, 8.37461, 18.5316, 9.15391, 18.4066, 9.39063), ('C', 18.2348, 9.71875, 17.8676, 9.65586, 17.7246, 9.41367), ('C', 17.4996, 9.03086, 17.0156, 8.34375, 16.6738, 8.30078), ('C', 16.0059, 8.2168, 14.6195, 8.2707, 13.5348, 8.28086), ('C', 13.5348, 8.28086, 13.7195, 9.2918, 13.3078, 9.63867), ('C', 13.0027, 9.89883, 12.4777, 10.4227, 12.1637, 10.6988), ('L', 11.3316, 11.6199), ('C', 11.0477, 11.9797, 10.7027, 12.7129, 10.0887, 13.6047), ('C', 9.74063, 14.109, 9.06172, 14.6898, 8.80469, 15.184), ('C', 8.58164, 15.609, 8.47383, 16.1379, 8.61484, 16.509), ('C', 8.83984, 17.1027, 9.28984, 17.4059, 9.97656, 17.3406), ('C', 10.4957, 17.2906, 10.8246, 17.1348, 11.2148, 16.8039), ('C', 11.4398, 16.6137, 11.7879, 16.2699, 11.9648, 16.0559), ('C', 12.1277, 15.8609, 12.1676, 15.7797, 12.3418, 15.5469), ('C', 12.5719, 15.2398, 12.6438, 15.0879, 12.5559, 15.4258), ('Z',)]


# --------------------------------------------------------------------------
# primitivas al estilo NSBezierPath


def half_ellipse(cr, half, end):
    sx, sy = cr.get_current_point()
    hx, hy = half
    ex, ey = end
    d1 = (KAPPA * (hx - 0.5 * (ex + sx)), KAPPA * (hy - 0.5 * (ey + sy)))
    d2 = (KAPPA * 0.5 * (ex - sx), KAPPA * 0.5 * (ey - sy))
    cr.curve_to(sx + d1[0], sy + d1[1], hx - d2[0], hy - d2[1], hx, hy)
    cr.curve_to(hx + d2[0], hy + d2[1], ex + d1[0], ey + d1[1], ex, ey)


def arc_from(cr, p1, p2, r):
    """appendBezierPathWithArcFromPoint:toPoint:radius: (como arct de PostScript)."""
    x0, y0 = cr.get_current_point()
    x1, y1 = p1
    x2, y2 = p2
    v1 = (x0 - x1, y0 - y1)
    v2 = (x2 - x1, y2 - y1)
    l1, l2 = math.hypot(*v1), math.hypot(*v2)
    if l1 == 0 or l2 == 0:
        cr.line_to(x1, y1)
        return
    u1 = (v1[0] / l1, v1[1] / l1)
    u2 = (v2[0] / l2, v2[1] / l2)
    cosang = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))
    ang = math.acos(cosang)
    if ang < 1e-6 or abs(ang - math.pi) < 1e-6:
        cr.line_to(x1, y1)
        return
    t = r / math.tan(ang / 2)
    t1 = (x1 + u1[0] * t, y1 + u1[1] * t)
    t2 = (x1 + u2[0] * t, y1 + u2[1] * t)
    bis = (u1[0] + u2[0], u1[1] + u2[1])
    bl = math.hypot(*bis)
    d = r / math.sin(ang / 2)
    c = (x1 + bis[0] / bl * d, y1 + bis[1] / bl * d)
    a1 = math.atan2(t1[1] - c[1], t1[0] - c[0])
    a2 = math.atan2(t2[1] - c[1], t2[0] - c[0])
    cr.line_to(*t1)
    cross = u1[0] * u2[1] - u1[1] * u2[0]
    if cross > 0:
        cr.arc_negative(c[0], c[1], r, a1, a2)
    else:
        cr.arc(c[0], c[1], r, a1, a2)


def rounded_rect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def oval(cr, x, y, w, h):
    cr.save()
    cr.translate(x + w / 2, y + h / 2)
    cr.scale(w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(0, 0, 1, 0, 2 * math.pi)
    cr.restore()


def glyph(cr, ch, x, y, size, bold=False):
    """Letra rellena con la base en (x, y) en coordenadas Cocoa (centrada en x)."""
    cr.save()
    cr.select_font_face("Liberation Sans", cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    ext = cr.text_extents(ch)
    cr.translate(x - (ext.x_bearing + ext.width / 2), y)
    cr.scale(1, -1)
    cr.move_to(0, 0)
    cr.text_path(ch)
    cr.restore()


def page_bg(cr, x, y, w, h):
    """drawPageBackgroundInRect: hueco semitransparente."""
    cr.save()
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0.25)
    cr.rectangle(x, y, w, h)
    cr.fill()
    cr.restore()


# --------------------------------------------------------------------------
# tipos de nota (drawXXXNote)


def _set(cr, color, alpha=1.0, default=(0, 0, 0)):
    if color is None:
        cr.set_source_rgba(default[0], default[1], default[2], alpha)
    else:
        cr.set_source_rgba(color[0], color[1], color[2], alpha)


def note_text(cr, c):
    _set(cr, c, 0.75)
    cr.move_to(5, 5)
    cr.line_to(9, 6.5)
    half_ellipse(cr, (8.25, 8.25), (6.5, 9))
    cr.close_path()
    cr.move_to(16, 13)
    half_ellipse(cr, (15.1, 15.1), (13, 16))
    cr.line_to(7, 10)
    half_ellipse(cr, (9.1, 9.1), (10, 7))
    cr.close_path()
    cr.fill()


def note_anchored(cr, c):
    _set(cr, c)
    cr.move_to(12, 6.5)
    arc_from(cr, (16.5, 6.5), (16.5, 15.5), 4.5)
    half_ellipse(cr, (10, 15.5), (3.5, 11))
    arc_from(cr, (3.5, 6.5), (16.5, 6.5), 4.5)
    cr.line_to(8.5, 4.5)
    cr.close_path()
    cr.stroke()
    _set(cr, c, 0.333)
    cr.move_to(8, 11.5)
    cr.line_to(12, 11.5)
    cr.move_to(8, 10.5)
    cr.line_to(11, 10.5)
    cr.stroke()


def note_circle(cr, c):
    _set(cr, c)
    oval(cr, 4.5, 4.5, 12, 11)
    cr.stroke()


def note_square(cr, c):
    _set(cr, c)
    cr.rectangle(4.5, 4.5, 12, 11)
    cr.stroke()


def note_highlight(cr, c):
    _set(cr, c, 0.25)
    cr.rectangle(3, 2, 15, 16)
    cr.fill()
    _set(cr, c, 0.75)
    glyph(cr, "H", 10.5, 5, 14)
    cr.fill()


def note_underline(cr, c):
    _set(cr, c, 0.75)
    glyph(cr, "U", 10.5, 6, 14)
    cr.fill()
    _set(cr, c)
    cr.move_to(2, 4.5)
    cr.line_to(19, 4.5)
    cr.stroke()


def note_strikeout(cr, c):
    _set(cr, c, 0.75)
    glyph(cr, "S", 10.5, 5, 14)
    cr.fill()
    _set(cr, c)
    cr.move_to(2, 9.5)
    cr.line_to(19, 9.5)
    cr.stroke()


def note_line(cr, c):
    _set(cr, c)
    for i, p in enumerate([(3, 10), (15, 10), (15, 7.5), (18.5, 10.5), (15, 13.5), (15, 11), (3, 11)]):
        (cr.move_to if i == 0 else cr.line_to)(*p)
    cr.close_path()
    cr.fill()


def note_ink(cr, c):
    _set(cr, c)
    cr.move_to(4, 9)
    cr.curve_to(10, 5, 13, 5, 10.5, 10)
    cr.curve_to(8, 15, 11, 15, 17, 11)
    cr.stroke()


NOTE_DRAWERS = {
    "FreeText": note_text, "Note": note_anchored, "Circle": note_circle, "Square": note_square,
    "Highlight": note_highlight, "Underline": note_underline, "StrikeOut": note_strikeout,
    "Line": note_line, "Ink": note_ink,
}


def add_badge(cr):
    cr.save()
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0.6)
    cr.rectangle(16, 4, 5, 1)
    cr.rectangle(18, 2, 1, 5)
    cr.fill()
    cr.restore()


# --------------------------------------------------------------------------
# iconos de la barra (27 x 19 salvo indicación)


def _poly(cr, pts, close=True):
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    if close:
        cr.close_path()


def tb_page_up(cr):
    cr.move_to(9.5, 10.5)
    arc_from(cr, (9.5, 3.5), (17.5, 3.5), 1)
    arc_from(cr, (17.5, 3.5), (17.5, 10.5), 1)
    for p in ((17.5, 10.5), (20.5, 10.5), (13.5, 17.5), (6.5, 10.5)):
        cr.line_to(*p)
    cr.close_path()
    cr.stroke()


def tb_page_down(cr):
    cr.move_to(9.5, 9.5)
    arc_from(cr, (9.5, 16.5), (17.5, 16.5), 1)
    arc_from(cr, (17.5, 16.5), (17.5, 9.5), 1)
    for p in ((17.5, 9.5), (20.5, 9.5), (13.5, 2.5), (6.5, 9.5)):
        cr.line_to(*p)
    cr.close_path()
    cr.stroke()


def tb_back(cr):
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    _poly(cr, [(14, 3), (8.5, 8.5), (14, 14)], False)
    cr.stroke()


def tb_forward(cr):
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    _poly(cr, [(13, 3), (18.5, 8.5), (13, 14)], False)
    cr.stroke()


def _lens(cr):
    oval(cr, 6.5, 5.5, 10, 10)
    cr.move_to(15, 7)
    cr.line_to(20, 2)


def tb_zoom_in(cr):
    _lens(cr)
    cr.move_to(9, 10.5)
    cr.line_to(14, 10.5)
    cr.move_to(11.5, 8)
    cr.line_to(11.5, 13)
    cr.stroke()


def tb_zoom_out(cr):
    _lens(cr)
    cr.move_to(9, 10.5)
    cr.line_to(14, 10.5)
    cr.stroke()


def tb_zoom_actual(cr):
    _lens(cr)
    cr.move_to(9, 9.5)
    cr.line_to(14, 9.5)
    cr.move_to(9, 11.5)
    cr.line_to(14, 11.5)
    cr.stroke()


def tb_zoom_fit(cr):
    rounded_rect(cr, 5.5, 3.5, 16, 12, 1)
    oval(cr, 8.5, 5.5, 8, 8)
    cr.move_to(15.5, 6.5)
    cr.line_to(20, 2)
    cr.stroke()


def tb_auto_scales(cr):
    _lens(cr)
    cr.stroke()
    _poly(cr, [(8.5, 11), (14.5, 11), (11.5, 14)])
    _poly(cr, [(8.5, 10), (14.5, 10), (11.5, 7)])
    cr.fill()


def tb_fit_width(cr):
    # página con una flecha doble horizontal que la atraviesa de lado a lado
    cr.rectangle(9.5, 3.5, 8, 12)
    cr.move_to(4.5, 9.5)
    cr.line_to(22.5, 9.5)
    cr.stroke()
    _poly(cr, [(2, 9.5), (6, 6.5), (6, 12.5)])
    _poly(cr, [(25, 9.5), (21, 6.5), (21, 12.5)])
    cr.fill()


def tb_fit_page(cr):
    # página entera con una cruz de flechas que llega a sus cuatro bordes
    cr.rectangle(7.5, 1.5, 12, 16)
    cr.stroke()
    cr.move_to(13.5, 5.5)
    cr.line_to(13.5, 13.5)
    cr.move_to(11.5, 9.5)
    cr.line_to(15.5, 9.5)
    cr.stroke()
    _poly(cr, [(13.5, 16), (10.8, 13), (16.2, 13)])
    _poly(cr, [(13.5, 3), (10.8, 6), (16.2, 6)])
    _poly(cr, [(9, 9.5), (11.8, 7.3), (11.8, 11.7)])
    _poly(cr, [(18, 9.5), (15.2, 7.3), (15.2, 11.7)])
    cr.fill()


def tb_catalog(cr):
    # cuadrícula de páginas (catálogo, como PDF-Shuffler)
    for cx in (5.5, 11.5, 17.5):
        for cy in (1.5, 10.5):
            cr.rectangle(cx, cy, 4.5, 6.5)
    cr.stroke()
    cr.rectangle(17.5, 10.5, 4.5, 6.5)
    cr.fill()


def tb_rotate_left(cr):
    rounded_rect(cr, 7.5, 4.5, 9, 7, 1)
    cr.move_to(20.5, 8)
    cr.arc(14, 10, 6.5, 0, math.pi / 2)
    cr.stroke()
    _poly(cr, [(14, 14), (14, 19), (9.5, 16.5)])
    cr.fill()


def tb_rotate_right(cr):
    rounded_rect(cr, 10.5, 4.5, 9, 7, 1)
    cr.move_to(6.5, 8)
    cr.arc_negative(13, 10, 6.5, math.pi, math.pi / 2)
    cr.stroke()
    _poly(cr, [(13, 14), (13, 19), (17.5, 16.5)])
    cr.fill()


def tb_fullscreen(cr):
    rounded_rect(cr, 5.5, 3.5, 16, 12, 3)
    cr.stroke()
    cr.move_to(10, 11)
    arc_from(cr, (10, 6), (15, 6), 1)
    cr.line_to(15, 6)
    cr.close_path()
    cr.move_to(17, 8)
    arc_from(cr, (17, 13), (12, 13), 1)
    cr.line_to(12, 13)
    cr.close_path()
    cr.fill()


def tb_presentation(cr):
    rounded_rect(cr, 5.5, 3.5, 16, 12, 3)
    cr.stroke()
    _poly(cr, [(11, 6), (18, 9.5), (11, 13)])
    cr.fill()


def tb_single_page(cr):
    cr.rectangle(9, 4, 9, 12)
    cr.fill()
    page_bg(cr, 10, 5, 7, 10)


def tb_two_up(cr):
    cr.rectangle(5, 4, 17, 12)
    cr.fill()
    page_bg(cr, 6, 5, 7, 10)
    page_bg(cr, 14, 5, 7, 10)


def tb_single_continuous(cr):
    cr.rectangle(9, 4, 9, 12)
    cr.fill()
    cr.rectangle(9, 4, 9, 12)
    cr.clip()
    page_bg(cr, 10, 11, 7, 10)
    page_bg(cr, 10, 0, 7, 10)


def tb_two_continuous(cr):
    cr.rectangle(5, 4, 17, 12)
    cr.fill()
    cr.rectangle(4, 4, 19, 12)
    cr.clip()
    for x in (6, 14):
        page_bg(cr, x, 11, 7, 10)
        page_bg(cr, x, 0, 7, 10)


def tb_left_pane(cr):
    rounded_rect(cr, 6.5, 3.5, 14, 11, 1)
    cr.move_to(11.5, 4)
    cr.line_to(11.5, 14)
    cr.stroke()
    r, g, b, a = cr.get_source().get_rgba()
    cr.set_source_rgba(r, g, b, a * 0.5)
    for y in (8.5, 10.5, 12.5):
        cr.move_to(8, y)
        cr.line_to(10, y)
    cr.stroke()


def tb_right_pane(cr):
    rounded_rect(cr, 6.5, 3.5, 14, 11, 1)
    cr.move_to(15.5, 4)
    cr.line_to(15.5, 14)
    cr.stroke()
    r, g, b, a = cr.get_source().get_rgba()
    cr.set_source_rgba(r, g, b, a * 0.5)
    for y in (8.5, 10.5, 12.5):
        cr.move_to(17, y)
        cr.line_to(19, y)
    cr.stroke()


def tb_text_tool(cr):
    cr.rectangle(7.5, 3.5, 12, 12)
    cr.stroke()
    glyph(cr, "A", 13.5, 5, 12)
    cr.fill()


def tb_move_tool(cr):
    cr.translate(-3, -6)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    for op in HAND:
        if op[0] == "M":
            cr.move_to(op[1], op[2])
        elif op[0] == "L":
            cr.line_to(op[1], op[2])
        elif op[0] == "C":
            cr.curve_to(*op[1:])
        else:
            cr.close_path()
    cr.stroke()


def tb_magnify_tool(cr):
    cr.move_to(8.5, 13.5)
    cr.line_to(8.5, 11.5)
    half_ellipse(cr, (13.5, 9.5), (18.5, 11.5))
    cr.line_to(18.5, 13.5)
    half_ellipse(cr, (13.5, 11.5), (8.5, 13.5))
    cr.fill_preserve()
    half_ellipse(cr, (13.5, 15.5), (18.5, 13.5))
    cr.move_to(9.5, 10.5)
    cr.curve_to(8, 9, 7.5, 7.5, 7.5, 6)
    half_ellipse(cr, (13.5, 3.5), (19.5, 6))
    cr.curve_to(19.5, 7.5, 19, 9, 17.5, 10.5)
    cr.stroke()


def tb_select_tool(cr):
    segs = [[(7.5, 13), (7.5, 15.5), (10, 15.5)], [(12, 15.5), (15, 15.5)], [(17, 15.5), (19.5, 15.5), (19.5, 13)],
            [(19.5, 11), (19.5, 8)], [(19.5, 6), (19.5, 3.5), (17, 3.5)], [(15, 3.5), (12, 3.5)],
            [(10, 3.5), (7.5, 3.5), (7.5, 6)], [(7.5, 8), (7.5, 11)]]
    for s in segs:
        _poly(cr, s, False)
    cr.stroke()


def tb_info(cr):
    oval(cr, 6.5, 2.5, 15, 15)
    cr.stroke()
    glyph(cr, "i", 14, 6, 12, bold=True)
    cr.fill()


def tb_print(cr):
    rounded_rect(cr, 5.5, 6.5, 16, 7, 1)
    cr.stroke()
    cr.rectangle(8.5, 13.5, 10, 4)
    cr.rectangle(8.5, 3.5, 10, 6)
    cr.stroke()


def make_tb_note(kind):
    def draw(cr):
        cr.translate(3, 0)
        NOTE_DRAWERS[kind](cr, None)
        add_badge(cr)
    return draw


TOOLBAR = {
    "page-up": (tb_page_up, 27, 19), "page-down": (tb_page_down, 27, 19),
    "back": (tb_back, 27, 17), "forward": (tb_forward, 27, 17),
    "zoom-in": (tb_zoom_in, 27, 19), "zoom-out": (tb_zoom_out, 27, 19),
    "zoom-actual": (tb_zoom_actual, 27, 19), "zoom-fit": (tb_zoom_fit, 27, 19),
    "auto-scales": (tb_auto_scales, 27, 19),
    "catalog": (tb_catalog, 27, 19), "fit-width": (tb_fit_width, 27, 19), "fit-page": (tb_fit_page, 27, 19),
    "rotate-left": (tb_rotate_left, 27, 21), "rotate-right": (tb_rotate_right, 27, 21),
    "fullscreen": (tb_fullscreen, 27, 19), "presentation": (tb_presentation, 27, 19),
    "single-page": (tb_single_page, 27, 19), "two-up": (tb_two_up, 27, 19),
    "single-continuous": (tb_single_continuous, 27, 19), "two-continuous": (tb_two_continuous, 27, 19),
    "left-pane": (tb_left_pane, 27, 17), "right-pane": (tb_right_pane, 27, 17),
    "text-tool": (tb_text_tool, 27, 19), "move-tool": (tb_move_tool, 27, 19),
    "magnify-tool": (tb_magnify_tool, 27, 19), "select-tool": (tb_select_tool, 27, 19),
    "info": (tb_info, 27, 20), "print": (tb_print, 27, 20),
}
for _k in NOTE_DRAWERS:
    TOOLBAR["note-" + _k] = (make_tb_note(_k), 27, 19)


# --------------------------------------------------------------------------
# creación de imágenes


def _surface(draw, w, h, scale, color):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(math.ceil(w * scale)), int(math.ceil(h * scale)))
    s.set_device_scale(scale, scale)
    cr = cairo.Context(s)
    cr.translate(0, h)
    cr.scale(1, -1)
    cr.set_line_width(1.0)
    cr.set_source_rgba(*color)
    draw(cr)
    s.flush()
    return s


def theme_fg(widget):
    ctx = widget.get_style_context()
    c = ctx.get_color(Gtk.StateFlags.NORMAL)
    return (c.red, c.green, c.blue, 0.85 * c.alpha)


def toolbar_image(name, widget=None, scale=None):
    """Gtk.Image con el icono de barra `name`, en el color del tema."""
    draw, w, h = TOOLBAR[name]
    if scale is None:
        scale = widget.get_scale_factor() if widget is not None else 1
    color = theme_fg(widget) if widget is not None else (0.15, 0.15, 0.15, 0.9)
    img = Gtk.Image.new_from_surface(_surface(draw, w, h, scale, color))
    img.show()
    return img


def note_surface(kind, color, scale=1, size=21):
    """Icono de tipo de nota coloreado (para la lista de notas y menús)."""
    draw = NOTE_DRAWERS.get(kind, note_anchored)
    c = color[:3] if color else None

    def d(cr):
        cr.scale(size / 21.0, size / 20.0)
        draw(cr, c)
    return _surface(d, size, size, scale, (0, 0, 0, 1))


def note_pixbuf(kind, color, size=18):
    s = note_surface(kind, color, 1, size)
    return Gdk.pixbuf_get_from_surface(s, 0, 0, s.get_width(), s.get_height())
