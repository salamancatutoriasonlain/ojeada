"""Vista de PDF: dibujo de páginas, zoom, modos de presentación, selección de
texto, enlaces, barra de lectura, lupa y edición de notas de Skim."""

import math
import time
from collections import OrderedDict

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GLib, GObject, Gtk, Poppler  # noqa: E402

from skimnotes_linux import notes as N  # noqa: E402

from . import render  # noqa: E402
from skimnotes_linux.inkpath import simplify, smooth_input  # noqa: E402

# modos de presentación (como PDFDisplayMode)
SINGLE, SINGLE_CONT, TWO_UP, TWO_UP_CONT = range(4)

# herramientas (como SKToolMode)
TOOL_TEXT, TOOL_MOVE, TOOL_MAGNIFY, TOOL_SELECT, TOOL_NOTE = range(5)

NOTE_TYPES = ["FreeText", "Note", "Circle", "Square", "Highlight", "Underline", "StrikeOut", "Line", "Ink"]

MIN_SCALE, MAX_SCALE = 0.1, 20.0
MAX_CACHE = 28
MAX_PIXELS = 16_000_000          # por encima, se dibuja directamente sin caché
READING_BAR_COLOR = (1.0, 1.0, 0.041)


def _rect_union(a, b):
    if a is None:
        return b
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


def prect(x0, y0, x1, y1):
    r = Poppler.Rectangle()
    r.x1, r.y1, r.x2, r.y2 = x0, y0, x1, y1
    return r


class PDFView(Gtk.DrawingArea, Gtk.Scrollable):
    __gtype_name__ = "OjeadaPDFView"

    __gsignals__ = {
        "page-changed": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "scale-changed": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "selection-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "note-selected": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "note-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "context-menu": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        "tool-changed": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "history-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "message": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "synctex-click": (GObject.SignalFlags.RUN_FIRST, None, (int, float, float)),
        "image-transform": (GObject.SignalFlags.RUN_FIRST, None, (int, object, object)),
        "image-selected": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    hscroll_policy = GObject.Property(type=Gtk.ScrollablePolicy, default=Gtk.ScrollablePolicy.MINIMUM)
    vscroll_policy = GObject.Property(type=Gtk.ScrollablePolicy, default=Gtk.ScrollablePolicy.MINIMUM)

    def __init__(self):
        self._hadj = None
        self._vadj = None
        super().__init__()
        self.doc = None
        self.scale = 1.0
        self.auto_scale = False
        self.fit_page = False
        self.mode = SINGLE_CONT
        self.book_mode = False
        self.page_breaks = True
        self.rotation = 0
        self.presentation = False
        self.background = None            # color de fondo forzado (pantalla completa/presentación)
        self.tool = TOOL_TEXT
        self.note_type = "FreeText"
        self.hide_notes = False

        self.cur_row = 0
        self.current_page = 0
        self.rows = []
        self.page_rect = {}               # índice -> (x, y, w, h) en coordenadas de la maqueta
        self.doc_w = self.doc_h = 1
        self._cache = OrderedDict()
        self._pending = set()
        self._render_source = None
        self._text_lines = {}

        self.selection = None             # (página, x0, y0, x1, y1, estilo) en puntos Poppler
        self.area = None                  # (página, x, y, w, h) herramienta de selección
        self.search_hits = []             # [(página, (x, y, w, h))]
        self.current_hit = None
        self.selected_note = None
        self.reading_bar = None           # (página, línea) o None
        self._drag = None
        self._loupe = None
        self.history = []
        self.history_pos = -1
        self.transition = "fade"
        self.transition_duration = 0.6
        self._anim = None
        self._flash = None
        self.selected_image = None        # (página, (nombre, aparición, rect, w, h))

        self.set_can_focus(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                        Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.KEY_PRESS_MASK |
                        Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK |
                        Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("draw", self._on_draw)
        self.connect("size-allocate", self._on_size_allocate)
        self.connect("button-press-event", self._on_press)
        self.connect("button-release-event", self._on_release)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("scroll-event", self._on_scroll)
        self.connect("key-press-event", self._on_key)

    # ------------------------------------------------------------------
    # Gtk.Scrollable

    @GObject.Property(type=Gtk.Adjustment)
    def hadjustment(self):
        return self._hadj

    @hadjustment.setter
    def hadjustment(self, adj):
        self._set_adj("_hadj", adj)

    @GObject.Property(type=Gtk.Adjustment)
    def vadjustment(self):
        return self._vadj

    @vadjustment.setter
    def vadjustment(self, adj):
        self._set_adj("_vadj", adj)

    def _set_adj(self, attr, adj):
        old = getattr(self, attr)
        if old is not None:
            try:
                old.disconnect_by_func(self._on_adj_changed)
            except TypeError:
                pass
        if adj is None:
            adj = Gtk.Adjustment()
        setattr(self, attr, adj)
        adj.connect("value-changed", self._on_adj_changed)
        self._update_adjustments()

    def _on_adj_changed(self, adj):
        self.queue_draw()
        self._update_current_page()

    def _update_adjustments(self):
        alloc = self.get_allocation()
        w, h = max(alloc.width, 1), max(alloc.height, 1)
        if self._hadj is not None:
            v = min(self._hadj.get_value(), max(self.doc_w - w, 0))
            self._hadj.configure(v, 0, max(self.doc_w, w), 40, w * 0.9, w)
        if self._vadj is not None:
            v = min(self._vadj.get_value(), max(self.doc_h - h, 0))
            self._vadj.configure(v, 0, max(self.doc_h, h), 40, h * 0.9, h)

    # ------------------------------------------------------------------
    # documento y maqueta

    def set_document(self, doc):
        self.doc = doc
        self._cache.clear()
        self._pending.clear()
        self._text_lines.clear()
        self.selection = self.area = None
        self.selected_image = None
        self.search_hits = []
        self.selected_note = None
        self.reading_bar = None
        self.history = []
        self.history_pos = -1
        self.cur_row = 0
        self.current_page = 0
        self.relayout()
        if self._vadj:
            self._vadj.set_value(0)
        self.queue_draw()

    def reload_document(self):
        """El PDF cambió (páginas añadidas, quitadas, recortadas…): rehacer la maqueta."""
        page = min(self.current_page, self.doc.n_pages - 1)
        self._cache.clear()
        self._pending.clear()
        self._text_lines.clear()
        self.selection = self.area = None
        self.selected_image = None
        self.search_hits = []
        self.reading_bar = None
        if self.selected_note is not None and self.selected_note not in self.doc.notes:
            self.selected_note = None
        self.history = [h for h in self.history if h[0] < self.doc.n_pages]
        self.history_pos = min(self.history_pos, len(self.history) - 1)
        self.rows = self._build_rows()
        self.cur_row = self.row_of(page)
        self.current_page = page
        self.relayout()
        self.go_to_page(page, record=False)
        self.emit("page-changed", page)

    def invalidate(self):
        """Las páginas cambiaron (p. ej. al convertir anotaciones): volver a dibujar."""
        self._cache.clear()
        self._pending.clear()
        self.queue_draw()

    @property
    def gap(self):
        return 10 if self.page_breaks and not self.presentation else 0

    @property
    def margin(self):
        return 0 if self.presentation else (12 if self.page_breaks else 4)

    def page_size(self, i):
        w, h = self.doc.sizes[i]
        if self.rotation in (90, 270):
            w, h = h, w
        return w, h

    def _build_rows(self):
        n = self.doc.n_pages
        if self.mode in (TWO_UP, TWO_UP_CONT) and not self.presentation:
            rows = []
            idx = list(range(n))
            if self.book_mode and n:
                rows.append([None, 0])
                idx = idx[1:]
            for k in range(0, len(idx), 2):
                rows.append(idx[k:k + 2])
            return rows
        return [[i] for i in range(n)]

    def row_of(self, page):
        for r, row in enumerate(self.rows):
            if page in row:
                return r
        return 0

    def continuous(self):
        return self.mode in (SINGLE_CONT, TWO_UP_CONT) and not self.presentation

    def _fit_scale(self):
        alloc = self.get_allocation()
        aw = max(alloc.width - 2 * self.margin, 50)
        ah = max(alloc.height - 2 * self.margin, 50)
        two = self.mode in (TWO_UP, TWO_UP_CONT) and not self.presentation
        maxw = maxh = 1
        rows = self.rows or self._build_rows()
        # ajustar a la página que se está viendo (no a la más grande del documento)
        ref = getattr(self, "_fit_ref", None)
        if ref is None or not (0 <= ref < self.doc.n_pages):
            ref = self.current_page if self.page_rect else 0
        sel = [r for r in rows if ref in r]
        for row in sel or rows:
            ws = [self.page_size(i)[0] for i in row if i is not None]
            hs = [self.page_size(i)[1] for i in row if i is not None]
            if not ws:
                continue
            rw = sum(ws) if not (two and len(row) == 1) else ws[0]
            if two and None in row:
                rw = ws[0] * 2
            maxw = max(maxw, rw + (self.gap if two and len(row) > 1 else 0))
            maxh = max(maxh, max(hs))
        sw = aw / maxw
        if self.fit_page or self.presentation:
            return max(MIN_SCALE, min(MAX_SCALE, min(sw, ah / maxh)))
        # ancho de página: dejar sitio para la barra de desplazamiento
        return max(MIN_SCALE, min(MAX_SCALE, (aw - 16) / maxw if self.continuous() else sw))

    def relayout(self):
        if self.doc is None:
            self.rows = []
            self.page_rect = {}
            self.doc_w = self.doc_h = 1
            self._update_adjustments()
            return
        self.rows = self._build_rows()
        if self.auto_scale or self.fit_page or self.presentation:
            new = self._fit_scale()
            if abs(new - self.scale) > 1e-4:
                self.scale = new
                self.emit("scale-changed", self.scale)
        s = self.scale
        rows = self.rows if self.continuous() else [self.rows[min(self.cur_row, len(self.rows) - 1)]]
        m, g = self.margin, self.gap
        y = m
        rects = {}
        maxw = 0
        row_geom = []
        for row in rows:
            sizes = []
            for i in row:
                if i is None:
                    other = next(j for j in row if j is not None)
                    w, h = self.page_size(other)
                else:
                    w, h = self.page_size(i)
                sizes.append((w * s, h * s))
            rw = sum(w for w, _ in sizes) + g * (len(sizes) - 1)
            rh = max(h for _, h in sizes)
            row_geom.append((row, sizes, rw, rh, y))
            maxw = max(maxw, rw)
            y += rh + g
        total_h = y - g + m
        total_w = maxw + 2 * m
        for row, sizes, rw, rh, ry in row_geom:
            x = m + (maxw - rw) / 2
            for i, (w, h) in zip(row, sizes):
                if i is not None:
                    rects[i] = (x, ry + (rh - h) / 2, w, h)
                x += w + g
        self.page_rect = rects
        self.doc_w, self.doc_h = total_w, total_h
        self._update_adjustments()
        self.queue_draw()

    # -- conversión de coordenadas ---------------------------------------

    def _offset(self):
        alloc = self.get_allocation()
        ox = (alloc.width - self.doc_w) / 2 if self.doc_w < alloc.width else -self._hadj.get_value()
        oy = (alloc.height - self.doc_h) / 2 if self.doc_h < alloc.height else -self._vadj.get_value()
        return ox, oy

    def widget_rect(self, i):
        x, y, w, h = self.page_rect[i]
        ox, oy = self._offset()
        return (x + ox, y + oy, w, h)

    def page_matrix(self, i, widget=True):
        if widget:
            x, y, w, h = self.widget_rect(i)
        else:
            x, y, w, h = 0, 0, *self.page_rect[i][2:]
        m = cairo.Matrix()
        m.translate(x, y)
        r = self.rotation
        if r == 90:
            m.translate(w, 0)
            m.rotate(math.pi / 2)
        elif r == 180:
            m.translate(w, h)
            m.rotate(math.pi)
        elif r == 270:
            m.translate(0, h)
            m.rotate(3 * math.pi / 2)
        m.scale(self.scale, self.scale)
        return m

    def to_page(self, wx, wy, clamp=False):
        """Punto del widget -> (página, x, y) en puntos Poppler, o (None, ...)."""
        best = None
        for i in self.page_rect:
            x, y, w, h = self.widget_rect(i)
            if x <= wx <= x + w and y <= wy <= y + h:
                best = i
                break
            if clamp:
                dx = max(x - wx, 0, wx - (x + w))
                dy = max(y - wy, 0, wy - (y + h))
                d = dx * dx + dy * dy
                if best is None or d < best[1]:
                    best = (i, d)
        if clamp and isinstance(best, tuple):
            best = best[0]
        if best is None:
            return None, 0, 0
        m = self.page_matrix(best)
        m.invert()
        px, py = m.transform_point(wx, wy)
        if clamp:
            pw, ph = self.doc.sizes[best]
            px, py = max(0, min(pw, px)), max(0, min(ph, py))
        return best, px, py

    def from_page(self, i, px, py):
        return self.page_matrix(i).transform_point(px, py)

    def visible_pages(self):
        alloc = self.get_allocation()
        out = []
        for i in self.page_rect:
            x, y, w, h = self.widget_rect(i)
            if y + h >= 0 and y <= alloc.height and x + w >= 0 and x <= alloc.width:
                out.append(i)
        return out

    # ------------------------------------------------------------------
    # navegación

    def _update_current_page(self):
        if not self.page_rect:
            return
        alloc = self.get_allocation()
        if self.continuous():
            cy = alloc.height * 0.35
            best, bd = None, None
            for i in self.page_rect:
                x, y, w, h = self.widget_rect(i)
                d = 0 if y <= cy <= y + h else min(abs(y - cy), abs(y + h - cy))
                if bd is None or d < bd or (d == bd and i < best):
                    best, bd = i, d
            page = best
        else:
            page = min(self.page_rect)
        if page is not None and page != self.current_page:
            self.current_page = page
            self.emit("page-changed", page)

    def go_to_page(self, i, y_pts=None, record=True, x_pts=None):
        if self.doc is None:
            return
        i = max(0, min(self.doc.n_pages - 1, i))
        if record:
            self.record_history()
        if self.fit_page and getattr(self, "_fit_sticky", False) and getattr(self, "_fit_ref", None) != i:
            # con «página completa», cada página que se visita se ve entera
            self._fit_ref = i
            if self.continuous():
                self.relayout()
        if not self.continuous():
            row = self.row_of(i)
            if row != self.cur_row:
                old = None
                animate = (self.presentation and self.transition != "none" and self.get_realized()
                           and self.transition_duration > 0)
                if animate:
                    old = self._capture()
                forward = row > self.cur_row
                self.cur_row = row
                self.relayout()
                if animate:
                    self._start_transition(old, forward)
        x, y, w, h = self.page_rect[i]
        if y_pts is not None:
            # posición dentro de la página (puntos Poppler)
            m = self.page_matrix(i, widget=False)
            _, oy = m.transform_point(x_pts or 0, y_pts)
            target = y + oy - 20
        else:
            target = y - self.margin
        self._vadj.set_value(max(0, min(target, self._vadj.get_upper() - self._vadj.get_page_size())))
        if self.current_page != i:
            self.current_page = i
            self.emit("page-changed", i)
        self.queue_draw()
        if record:
            self.record_history()

    def next_page(self):
        if self.doc is None:
            return
        row = self.row_of(self.current_page)
        if row + 1 < len(self.rows):
            nxt = next(i for i in self.rows[row + 1] if i is not None)
            self.go_to_page(nxt, record=False)

    def previous_page(self):
        if self.doc is None:
            return
        row = self.row_of(self.current_page)
        if row > 0:
            prv = next(i for i in self.rows[row - 1] if i is not None)
            self.go_to_page(prv, record=False)

    def first_page(self):
        self.go_to_page(0)

    def last_page(self):
        if self.doc:
            self.go_to_page(self.doc.n_pages - 1)

    # -- historial (Atrás/Adelante) ---------------------------------------

    def location(self):
        if self.doc is None or not self.page_rect:
            return None
        i = self.current_page
        if i not in self.page_rect:
            return (i, None)
        _p, _x, y = self.to_page(self.get_allocated_width() / 2, 25)
        return (i, y if _p == i else None)

    def record_history(self):
        loc = self.location()
        if loc is None:
            return
        if self.history_pos >= 0 and self.history[self.history_pos][0] == loc[0]:
            self.history[self.history_pos] = loc
        else:
            del self.history[self.history_pos + 1:]
            self.history.append(loc)
            self.history_pos = len(self.history) - 1
        self.emit("history-changed")

    def can_go_back(self):
        return self.history_pos > 0

    def can_go_forward(self):
        return 0 <= self.history_pos < len(self.history) - 1

    def go_back(self):
        if self.can_go_back():
            self.record_history()
            self.history_pos -= 1
            p, y = self.history[self.history_pos]
            self.go_to_page(p, y, record=False)
            self.emit("history-changed")

    def go_forward(self):
        if self.can_go_forward():
            self.history_pos += 1
            p, y = self.history[self.history_pos]
            self.go_to_page(p, y, record=False)
            self.emit("history-changed")

    # ------------------------------------------------------------------
    # zoom y modos

    def _anchor(self, ax=None, ay=None):
        alloc = self.get_allocation()
        if ax is None:
            ax, ay = alloc.width / 2, alloc.height / 2
        page, px, py = self.to_page(ax, ay, clamp=True)
        return (ax, ay, page, px, py)

    def _restore_anchor(self, a):
        ax, ay, page, px, py = a
        if page is None or page not in self.page_rect:
            return
        m = self.page_matrix(page, widget=False)
        lx, ly = m.transform_point(px, py)
        x, y, _w, _h = self.page_rect[page]
        self._hadj.set_value(max(0, min(x + lx - ax, self._hadj.get_upper() - self._hadj.get_page_size())))
        self._vadj.set_value(max(0, min(y + ly - ay, self._vadj.get_upper() - self._vadj.get_page_size())))

    def set_scale(self, s, anchor=None):
        s = max(MIN_SCALE, min(MAX_SCALE, s))
        a = self._anchor(*(anchor or (None, None)))
        self.auto_scale = self.fit_page = self._fit_sticky = False
        self.scale = s
        self.relayout()
        self._restore_anchor(a)
        self.emit("scale-changed", s)

    def zoom_in(self):
        self.set_scale(self.scale * 1.25 if self.scale < 4 else self.scale * 1.5)

    def zoom_out(self):
        self.set_scale(self.scale / 1.25 if self.scale <= 4 else self.scale / 1.5)

    def zoom_actual(self):
        self.set_scale(1.0)

    def set_auto_scale(self, on=True):
        a = self._anchor()
        self._fit_ref = self.current_page
        self.auto_scale, self.fit_page = on, False
        self._fit_sticky = False
        self.relayout()
        self._restore_anchor(a)
        self.emit("scale-changed", self.scale)

    def set_fit_page(self, on=True):
        """Ajuste permanente a la página completa: la página entera cabe en la
        ventana y se reajusta al cambiar el tamaño o el modo."""
        page = self.current_page
        self._fit_ref = page
        self.fit_page, self.auto_scale = on, False
        self._fit_sticky = on
        self.relayout()
        if on:
            self.go_to_page(page, record=False)
        self.emit("scale-changed", self.scale)

    def zoom_to_fit(self):
        page = self.current_page
        self.auto_scale, self.fit_page = False, True
        self.relayout()
        self.fit_page = getattr(self, "_fit_sticky", False)
        self.go_to_page(page, record=False)
        self.emit("scale-changed", self.scale)

    def zoom_to_area(self):
        if not self.area:
            return
        page, x, y, w, h = self.area
        if w < 2 or h < 2:
            return
        alloc = self.get_allocation()
        s = min(alloc.width / (w * 1.08), alloc.height / (h * 1.08))
        self.set_scale(s)
        cx, cy = self.from_page(page, x + w / 2, y + h / 2)
        self._hadj.set_value(self._hadj.get_value() + cx - alloc.width / 2)
        self._vadj.set_value(self._vadj.get_value() + cy - alloc.height / 2)

    def set_mode(self, mode):
        a = self._anchor()
        self.mode = mode
        self.cur_row = self.row_of(self.current_page) if self.rows else 0
        self.rows = self._build_rows()
        self.cur_row = self.row_of(self.current_page)
        self.relayout()
        if self.continuous():
            self._restore_anchor(a)
        else:
            self._vadj.set_value(0)
        self.queue_draw()

    def set_book_mode(self, on):
        self.book_mode = on
        self.set_mode(self.mode)

    def set_page_breaks(self, on):
        a = self._anchor()
        self.page_breaks = on
        self.relayout()
        self._restore_anchor(a)

    def rotate(self, delta):
        page = self.current_page
        self.rotation = (self.rotation + delta) % 360
        self._cache.clear()
        self.relayout()
        self.go_to_page(page, record=False)

    # ------------------------------------------------------------------
    # renderizado

    def _cache_key(self, i):
        return (i, round(self.scale * self.get_scale_factor(), 4), self.rotation)

    def _render_surface(self, i):
        dev = self.get_scale_factor()
        _x, _y, w, h = self.page_rect[i]
        pw, ph = int(math.ceil(w * dev)), int(math.ceil(h * dev))
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, max(pw, 1), max(ph, 1))
        surf.set_device_scale(dev, dev)
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.transform(self.page_matrix(i, widget=False))
        self.doc.pages[i].render(cr)
        surf.flush()
        return surf

    def _too_big(self, i):
        dev = self.get_scale_factor()
        _x, _y, w, h = self.page_rect[i]
        return w * h * dev * dev > MAX_PIXELS

    def _schedule_render(self):
        if self._render_source is None and self._pending:
            self._render_source = GLib.idle_add(self._render_one, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def _render_one(self):
        self._render_source = None
        visible = set(self.visible_pages())
        self._pending &= set(self.page_rect)
        if not self._pending:
            return False
        order = sorted(self._pending, key=lambda i: (i not in visible, abs(i - self.current_page)))
        i = order[0]
        self._pending.discard(i)
        key = self._cache_key(i)
        if key not in self._cache and i in self.page_rect:
            try:
                self._cache[key] = self._render_surface(i)
            except Exception:
                pass
            while len(self._cache) > MAX_CACHE:
                self._cache.popitem(last=False)
            self.queue_draw()
        self._schedule_render()
        return False

    def _fallback_surface(self, i):
        for key in reversed(self._cache):
            if key[0] == i and key[2] == self.rotation:
                return self._cache[key]
        return None

    # ------------------------------------------------------------------
    # dibujo

    def _bg_color(self):
        if self.background is not None:
            return self.background
        ctx = self.get_style_context()
        fg = ctx.get_color(Gtk.StateFlags.NORMAL)
        dark = (fg.red + fg.green + fg.blue) / 3 > 0.6
        return (0.20, 0.20, 0.21) if dark else (0.603, 0.603, 0.603)

    def _on_draw(self, widget, cr):
        if self._anim is not None:
            self._draw_transition(cr)
            return False
        self._paint(cr)
        self._schedule_render()
        return False

    def _paint(self, cr, sync=False):
        cr.set_source_rgb(*self._bg_color())
        cr.paint()
        if self.doc is None:
            return
        vis = self.visible_pages()
        for i in vis:
            if sync and not self._too_big(i) and self._cache_key(i) not in self._cache:
                try:
                    self._cache[self._cache_key(i)] = self._render_surface(i)
                except Exception:
                    pass
            self._draw_page(cr, i)
        self._draw_overlays(cr, vis)
        if self._loupe:
            self._draw_loupe(cr)

    # -- transiciones de presentación --------------------------------------

    def _capture(self):
        alloc = self.get_allocation()
        dev = self.get_scale_factor()
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, max(alloc.width * dev, 1), max(alloc.height * dev, 1))
        surf.set_device_scale(dev, dev)
        self._paint(cairo.Context(surf), sync=True)
        return surf

    def _start_transition(self, old, forward):
        new = self._capture()
        self._anim = {"old": old, "new": new, "start": None, "forward": forward}
        self.add_tick_callback(self._tick)
        self.queue_draw()

    def _tick(self, widget, clock):
        a = self._anim
        if a is None:
            return False
        now = clock.get_frame_time() / 1e6
        if a["start"] is None:
            a["start"] = now
        a["t"] = min(1.0, (now - a["start"]) / max(self.transition_duration, 0.05))
        self.queue_draw()
        if a["t"] >= 1.0:
            self._anim = None
            return False
        return True

    def _draw_transition(self, cr):
        a = self._anim
        t = a.get("t", 0.0)
        e = t * t * (3 - 2 * t)          # suavizado
        alloc = self.get_allocation()
        W, H = alloc.width, alloc.height
        old, new = a["old"], a["new"]
        sgn = 1 if a["forward"] else -1
        kind = self.transition
        cr.set_source_rgb(0, 0, 0)
        cr.paint()
        if kind == "push":
            cr.set_source_surface(old, -sgn * e * W, 0)
            cr.paint()
            cr.set_source_surface(new, sgn * (1 - e) * W, 0)
            cr.paint()
        elif kind == "cover":
            cr.set_source_surface(old, 0, 0)
            cr.paint()
            cr.set_source_surface(new, sgn * (1 - e) * W, 0)
            cr.paint()
        elif kind == "wipe":
            cr.set_source_surface(old, 0, 0)
            cr.paint()
            cr.save()
            if sgn > 0:
                cr.rectangle(0, 0, e * W, H)
            else:
                cr.rectangle((1 - e) * W, 0, e * W, H)
            cr.clip()
            cr.set_source_surface(new, 0, 0)
            cr.paint()
            cr.restore()
        elif kind == "zoom":
            cr.set_source_surface(old, 0, 0)
            cr.paint_with_alpha(1 - e)
            z = 0.7 + 0.3 * e
            cr.save()
            cr.translate(W / 2, H / 2)
            cr.scale(z, z)
            cr.translate(-W / 2, -H / 2)
            cr.set_source_surface(new, 0, 0)
            cr.paint_with_alpha(e)
            cr.restore()
        else:  # fundido
            cr.set_source_surface(new, 0, 0)
            cr.paint()
            cr.set_source_surface(old, 0, 0)
            cr.paint_with_alpha(1 - e)

    # -- destello (SyncTeX) ------------------------------------------------

    def flash_rect(self, page, rect):
        self._flash = (page, rect)
        self.queue_draw()
        GLib.timeout_add(3000, self._end_flash, (page, rect))

    def _end_flash(self, key):
        if self._flash == key:
            self._flash = None
            self.queue_draw()
        return False

    def _draw_page(self, cr, i):
        x, y, w, h = self.widget_rect(i)
        if self.page_breaks and not self.presentation:
            for k, a in ((3, 0.06), (2, 0.08), (1, 0.12)):
                cr.set_source_rgba(0, 0, 0, a)
                cr.rectangle(x - k + 1, y - k + 2, w + 2 * k - 2, h + 2 * k - 1)
                cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(x, y, w, h)
        cr.fill()
        if self._too_big(i):
            cr.save()
            cr.rectangle(x, y, w, h)
            cr.clip()
            cr.transform(self.page_matrix(i))
            self.doc.pages[i].render(cr)
            cr.restore()
        else:
            key = self._cache_key(i)
            surf = self._cache.get(key)
            if surf is not None:
                self._cache.move_to_end(key)
                cr.save()
                cr.set_source_surface(surf, x, y)
                cr.paint()
                cr.restore()
            else:
                fb = self._fallback_surface(i)
                if fb is not None:
                    cr.save()
                    cr.translate(x, y)
                    sx = w / (fb.get_width() / fb.get_device_scale()[0])
                    sy = h / (fb.get_height() / fb.get_device_scale()[1])
                    cr.scale(sx, sy)
                    cr.set_source_surface(fb, 0, 0)
                    cr.paint()
                    cr.restore()
                self._pending.add(i)
        # notas
        if not self.hide_notes:
            cr.save()
            cr.rectangle(x, y, w, h)
            cr.clip()
            cr.transform(self.page_matrix(i))
            for note in self.doc.notes_on_page(i):
                try:
                    render.draw_note(cr, self.doc, note, note is self.selected_note)
                except Exception:
                    pass
            cr.restore()

    def _draw_overlays(self, cr, vis):
        # resultados de búsqueda
        for page, (rx, ry, rw, rh) in self.search_hits:
            if page not in vis:
                continue
            cr.save()
            cr.transform(self.page_matrix(page))
            cur = self.current_hit is not None and self.search_hits[self.current_hit] == (page, (rx, ry, rw, rh))
            cr.set_operator(cairo.OPERATOR_MULTIPLY)
            cr.set_source_rgba(*((1.0, 0.62, 0.0, 1.0) if cur else (1.0, 0.95, 0.35, 1.0)))
            cr.rectangle(rx - 1, ry - 1, rw + 2, rh + 2)
            cr.fill()
            cr.restore()
        # selección de texto
        if self.selection and self.selection[0] in vis:
            page = self.selection[0]
            region = self._selection_region()
            if region is not None:
                cr.save()
                cr.transform(self.page_matrix(page))
                c = self.get_style_context().lookup_color("theme_selected_bg_color")
                col = c[1] if c[0] else Gdk.RGBA(0.26, 0.55, 0.89, 1)
                cr.set_operator(cairo.OPERATOR_MULTIPLY)
                cr.set_source_rgba(col.red * 0.6 + 0.4, col.green * 0.6 + 0.4, col.blue * 0.6 + 0.4, 1)
                for k in range(region.num_rectangles()):
                    r = region.get_rectangle(k)
                    cr.rectangle(r.x, r.y, r.width, r.height)
                cr.fill()
                cr.restore()
        # área (herramienta de selección)
        if self.area and self.area[0] in vis:
            page, ax, ay, aw, ah = self.area
            cr.save()
            cr.transform(self.page_matrix(page))
            m = cr.get_matrix()
            px = 1 / max(abs(m.xx) + abs(m.xy), 1e-6)
            cr.set_line_width(px)
            cr.set_source_rgba(0, 0, 0, 0.15)
            cr.rectangle(ax, ay, aw, ah)
            cr.fill_preserve()
            cr.set_dash([4 * px, 3 * px])
            cr.set_source_rgba(0.1, 0.1, 0.1, 0.9)
            cr.stroke()
            cr.restore()
        # imagen seleccionada (herramienta de selección)
        if self.selected_image is not None and self.selected_image[0] in vis:
            page, img = self.selected_image
            rect = img[2]
            if d0 := self._drag:
                if d0.get("kind") == "img":
                    rect = d0["new"]
            cr.save()
            cr.transform(self.page_matrix(page))
            m = cr.get_matrix()
            px = 1 / max(abs(m.xx) + abs(m.xy), 1e-6)
            x, y, w, h = rect
            if rect != img[2]:
                ox, oy, ow, oh = img[2]
                cr.set_source_rgba(0.1, 0.35, 0.85, 0.12)
                cr.rectangle(x, y, w, h)
                cr.fill()
            cr.set_line_width(px * 1.5)
            cr.set_dash([5 * px, 3 * px])
            cr.set_source_rgba(0.1, 0.35, 0.85, 0.95)
            cr.rectangle(x, y, w, h)
            cr.stroke()
            cr.set_dash([])
            hs = 4 * px
            for _n, hx, hy in self._image_handles(rect):
                cr.rectangle(hx - hs, hy - hs, 2 * hs, 2 * hs)
                cr.set_source_rgba(1, 1, 1, 1)
                cr.fill_preserve()
                cr.set_source_rgba(0.1, 0.35, 0.85, 1)
                cr.stroke()
            cr.restore()
        # barra de lectura
        if self.reading_bar and self.reading_bar[0] in vis:
            page, line = self.reading_bar
            lines = self.text_lines(page)
            if lines:
                line = max(0, min(line, len(lines) - 1))
                lx, ly, lw, lh = lines[line]
                pw, _ph = self.doc.sizes[page]
                cr.save()
                cr.transform(self.page_matrix(page))
                cr.set_operator(cairo.OPERATOR_MULTIPLY)
                cr.set_source_rgba(*READING_BAR_COLOR, 1)
                cr.rectangle(0, ly - 1, pw, lh + 2)
                cr.fill()
                cr.restore()
        # destello de SyncTeX
        if self._flash and self._flash[0] in vis:
            page, (fx, fy, fw, fh) = self._flash
            cr.save()
            cr.transform(self.page_matrix(page))
            m = cr.get_matrix()
            px = 1 / max(abs(m.xx) + abs(m.xy), 1e-6)
            cr.set_source_rgba(1.0, 0.85, 0.0, 0.35)
            cr.rectangle(fx - 2, fy - 2, fw + 4, fh + 4)
            cr.fill_preserve()
            cr.set_line_width(2 * px)
            cr.set_source_rgba(0.9, 0.1, 0.1, 0.9)
            cr.stroke()
            cr.restore()
        # nota en creación
        d = self._drag
        if d and d.get("kind") == "create":
            cr.save()
            cr.transform(self.page_matrix(d["page"]))
            m = cr.get_matrix()
            px = 1 / max(abs(m.xx) + abs(m.xy), 1e-6)
            t = d["type"]
            col = d.get("color", (0.1, 0.35, 0.85, 1))
            cr.set_source_rgba(col[0], col[1], col[2], 0.9)
            cr.set_line_width(max(2 * px, d.get("lw", 1)))
            if t == "Ink":
                pts = d["points"]
                if pts:
                    cr.set_line_cap(cairo.LINE_CAP_ROUND)
                    cr.set_line_join(cairo.LINE_JOIN_ROUND)
                    render.trace_smooth(cr, pts)
                    cr.stroke()
            elif t == "Line":
                cr.move_to(d["x0"], d["y0"])
                cr.line_to(d["x1"], d["y1"])
                cr.stroke()
            else:
                x0, y0, x1, y1 = d["x0"], d["y0"], d["x1"], d["y1"]
                if t == "Circle":
                    from .icons import oval
                    oval(cr, min(x0, x1), min(y0, y1), abs(x1 - x0) or 0.1, abs(y1 - y0) or 0.1)
                else:
                    cr.rectangle(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
                cr.stroke()
            cr.restore()

    def _draw_loupe(self, cr):
        wx, wy, big = self._loupe
        alloc = self.get_allocation()
        lw, lh = (600, 400) if big else (450, 300)
        lw, lh = min(lw, alloc.width), min(lh, alloc.height)
        x0, y0 = wx - lw / 2, wy - lh / 2
        z = 2.5
        cr.save()
        for k, a in ((6, 0.05), (4, 0.08), (2, 0.12)):
            cr.set_source_rgba(0, 0, 0, a)
            cr.rectangle(x0 - k, y0 - k + 2, lw + 2 * k, lh + 2 * k)
            cr.fill()
        cr.rectangle(x0, y0, lw, lh)
        cr.clip()
        cr.set_source_rgb(*self._bg_color())
        cr.paint()
        cr.translate(wx, wy)
        cr.scale(z, z)
        cr.translate(-wx, -wy)
        for i in self.visible_pages():
            x, y, w, h = self.widget_rect(i)
            if x + w < wx - lw / (2 * z) or x > wx + lw / (2 * z) or y + h < wy - lh / (2 * z) or y > wy + lh / (2 * z):
                continue
            cr.save()
            cr.set_source_rgb(1, 1, 1)
            cr.rectangle(x, y, w, h)
            cr.fill()
            cr.rectangle(x, y, w, h)
            cr.clip()
            cr.transform(self.page_matrix(i))
            self.doc.pages[i].render(cr)
            if not self.hide_notes:
                for note in self.doc.notes_on_page(i):
                    try:
                        render.draw_note(cr, self.doc, note)
                    except Exception:
                        pass
            cr.restore()
        cr.restore()
        cr.save()
        cr.set_source_rgba(0.3, 0.3, 0.3, 0.9)
        cr.set_line_width(1)
        cr.rectangle(x0 + 0.5, y0 + 0.5, lw - 1, lh - 1)
        cr.stroke()
        cr.restore()

    def _on_size_allocate(self, widget, alloc):
        # conservar la línea que está arriba del todo al cambiar el tamaño
        a = None
        if self.page_rect and getattr(self, "_last_alloc", None) is not None:
            lw, lh = self._last_alloc
            if lw > 1 and lh > 1:
                page, px, py = self.to_page(lw / 2, 0, clamp=True)
                a = (alloc.width / 2, 0, page, px, py)
        self._last_alloc = (alloc.width, alloc.height)
        if a and a[2] is not None:
            self._fit_ref = a[2]
        self.relayout()
        if a and (self.auto_scale or self.presentation or self.fit_page):
            self._restore_anchor(a)

    # ------------------------------------------------------------------
    # texto: líneas, selección

    def text_lines(self, i):
        if i in self._text_lines:
            return self._text_lines[i]
        page = self.doc.pages[i]
        text = page.get_text() or ""
        ok, rects = page.get_text_layout()
        lines = []
        cur = None
        if ok and rects:
            for ch, r in zip(text, rects):
                if ch == "\n":
                    if cur:
                        lines.append(cur)
                    cur = None
                    continue
                if ch.isspace():
                    continue
                rr = (min(r.x1, r.x2), min(r.y1, r.y2), abs(r.x2 - r.x1), abs(r.y2 - r.y1))
                cur = _rect_union(cur, rr)
            if cur:
                lines.append(cur)
        # fusionar líneas que se solapan en vertical (columnas en la misma altura)
        lines.sort(key=lambda r: (r[1], r[0]))
        merged = []
        for r in lines:
            if merged and r[1] < merged[-1][1] + merged[-1][3] * 0.5:
                merged[-1] = _rect_union(merged[-1], r)
            else:
                merged.append(r)
        self._text_lines[i] = merged
        return merged

    def _selection_region(self):
        if not self.selection:
            return None
        page, x0, y0, x1, y1, style = self.selection
        try:
            return self.doc.pages[page].get_selected_region(1.0, style, prect(x0, y0, x1, y1))
        except Exception:
            return None

    def selected_text(self):
        if not self.selection:
            return ""
        page, x0, y0, x1, y1, style = self.selection
        return self.doc.pages[page].get_selected_text(style, prect(x0, y0, x1, y1)) or ""

    def selection_quads(self):
        """Cuadriláteros (en coordenadas Skim) de la selección, uno por línea."""
        region = self._selection_region()
        if region is None:
            return None, []
        page = self.selection[0]
        rects = [region.get_rectangle(k) for k in range(region.num_rectangles())]
        rects = [(r.x, r.y, r.width, r.height) for r in rects if r.width > 0 and r.height > 0]
        # unir rectángulos de la misma línea
        rects.sort(key=lambda r: (round(r[1] + r[3] / 2), r[0]))
        lines = []
        for r in rects:
            if lines:
                l = lines[-1]
                same = abs((l[1] + l[3] / 2) - (r[1] + r[3] / 2)) < max(l[3], r[3]) * 0.5
                if same:
                    lines[-1] = _rect_union(l, r)
                    continue
            lines.append(r)
        return page, lines

    def clear_selection(self):
        if self.selection or self.area:
            self.selection = None
            self.area = None
            self.queue_draw()
            self.emit("selection-changed")

    def select_all_page(self):
        if self.doc is None:
            return
        i = self.current_page
        w, h = self.doc.sizes[i]
        self.selection = (i, 0, 0, w, h, Poppler.SelectionStyle.GLYPH)
        self.queue_draw()
        self.emit("selection-changed")

    # ------------------------------------------------------------------
    # búsqueda

    def set_search_hits(self, hits, current=None):
        self.search_hits = hits
        self.current_hit = current
        self.queue_draw()

    def show_hit(self, k):
        if not (0 <= k < len(self.search_hits)):
            return
        self.current_hit = k
        page, (x, y, w, h) = self.search_hits[k]
        self.record_history()
        self.go_to_page(page, record=False)
        # centrar la coincidencia
        wx, wy = self.from_page(page, x + w / 2, y + h / 2)
        alloc = self.get_allocation()
        self._vadj.set_value(max(0, min(self._vadj.get_value() + wy - alloc.height / 3,
                                        self._vadj.get_upper() - self._vadj.get_page_size())))
        if wx < 0 or wx > alloc.width:
            self._hadj.set_value(self._hadj.get_value() + wx - alloc.width / 2)
        self.queue_draw()

    # ------------------------------------------------------------------
    # barra de lectura

    def toggle_reading_bar(self):
        if self.reading_bar:
            self.reading_bar = None
        else:
            page = self.current_page
            lines = self.text_lines(page)
            line = 0
            # empezar en la primera línea visible
            alloc = self.get_allocation()
            for k, (lx, ly, lw, lh) in enumerate(lines):
                wx, wy = self.from_page(page, lx, ly)
                if wy >= 0:
                    line = k
                    break
            self.reading_bar = (page, line)
        self.queue_draw()
        return self.reading_bar is not None

    def move_reading_bar(self, delta):
        page, line = self.reading_bar
        line += delta
        while True:
            lines = self.text_lines(page)
            if 0 <= line < len(lines):
                break
            if line < 0:
                if page == 0:
                    line = 0
                    break
                page -= 1
                line = len(self.text_lines(page)) - 1
            else:
                if page >= self.doc.n_pages - 1:
                    line = max(len(lines) - 1, 0)
                    break
                page += 1
                line = 0
        self.reading_bar = (page, line)
        lines = self.text_lines(page)
        if not self.continuous() and self.row_of(page) != self.cur_row:
            self.go_to_page(page, record=False)
        if lines:
            lx, ly, lw, lh = lines[line]
            if page in self.page_rect:
                _wx, wy0 = self.from_page(page, lx, ly)
                _wx, wy1 = self.from_page(page, lx, ly + lh)
                alloc = self.get_allocation()
                top, bot = min(wy0, wy1), max(wy0, wy1)
                if top < 20 or bot > alloc.height - 20:
                    self._vadj.set_value(max(0, min(self._vadj.get_value() + top - alloc.height * 0.3,
                                                    self._vadj.get_upper() - self._vadj.get_page_size())))
        if page != self.current_page:
            self.current_page = page
            self.emit("page-changed", page)
        self.queue_draw()

    # ------------------------------------------------------------------
    # notas

    def select_note(self, note, scroll=False):
        if note is not self.selected_note:
            self.selected_note = note
            self.emit("note-selected", note)
        if note is not None and scroll:
            self.scroll_to_note(note)
        self.queue_draw()

    def scroll_to_note(self, note):
        page = note.page
        if not self.continuous() and self.row_of(page) != self.cur_row:
            self.go_to_page(page, record=False)
        if page not in self.page_rect:
            return
        x, y, w, h = render.selection_bbox(self.doc, note)
        wx0, wy0 = self.from_page(page, x, y)
        wx1, wy1 = self.from_page(page, x + w, y + h)
        alloc = self.get_allocation()
        top, bot = min(wy0, wy1), max(wy0, wy1)
        if top < 0 or bot > alloc.height:
            self.record_history()
            self._vadj.set_value(max(0, min(self._vadj.get_value() + top - alloc.height / 3,
                                            self._vadj.get_upper() - self._vadj.get_page_size())))
        left, right = min(wx0, wx1), max(wx0, wx1)
        if left < 0 or right > alloc.width:
            self._hadj.set_value(max(0, self._hadj.get_value() + left - alloc.width / 3))
        if self.current_page != page:
            self.current_page = page
            self.emit("page-changed", page)

    def note_at(self, wx, wy):
        page, px, py = self.to_page(wx, wy)
        if page is None or self.hide_notes:
            return None, page, px, py
        tol = 3 / self.scale
        notes = self.doc.notes_on_page(page)
        # la seleccionada primero; después de arriba abajo en orden de dibujo
        if self.selected_note in notes:
            notes.remove(self.selected_note)
            notes.append(self.selected_note)
        for note in reversed(notes):
            if render.hit(self.doc, note, px, py, tol):
                return note, page, px, py
        return None, page, px, py

    def _create_note(self, d):
        doc = self.doc
        t = d["type"]
        page = d["page"]
        note = None
        if t == "Ink":
            pts = d["points"]
            if len(pts) < 2:
                return None
            lw = doc.new_note("Ink", page, (0, 0, 1, 1)).line_width
            # quitar el temblor del lápiz y los puntos redundantes; la curva se suaviza al dibujar
            pts = smooth_input(pts, 1 if len(pts) < 40 else 2)
            pts = simplify(pts, 0.12)
            sk = [doc.from_poppler(page, x, y) for x, y in pts]
            xs, ys = [p[0] for p in sk], [p[1] for p in sk]
            bx, by = min(xs) - lw, min(ys) - lw
            bw, bh = max(xs) - min(xs) + 2 * lw, max(ys) - min(ys) + 2 * lw
            note = doc.new_note("Ink", page, (bx, by, bw, bh),
                                pointLists=[[N.string_from_point((x - bx, y - by)) for x, y in sk]])
        elif t == "Line":
            p1 = doc.from_poppler(page, d["x0"], d["y0"])
            p2 = doc.from_poppler(page, d["x1"], d["y1"])
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 3:
                p2 = (p1[0] + 72, p1[1])
            pad = 8.0
            bx, by = min(p1[0], p2[0]) - pad, min(p1[1], p2[1]) - pad
            bw, bh = abs(p2[0] - p1[0]) + 2 * pad, abs(p2[1] - p1[1]) + 2 * pad
            note = doc.new_note("Line", page, (bx, by, bw, bh),
                                startPoint=N.string_from_point((p1[0] - bx, p1[1] - by)),
                                endPoint=N.string_from_point((p2[0] - bx, p2[1] - by)))
        elif t == "Note":
            sx, sy = doc.from_poppler(page, d["x1"], d["y1"])
            note = doc.new_note("Note", page, (sx - 8, sy - 8, 16, 16))
        elif t in ("FreeText", "Square", "Circle"):
            x0, y0, x1, y1 = d["x0"], d["y0"], d["x1"], d["y1"]
            if abs(x1 - x0) < 4 and abs(y1 - y0) < 4:
                w, h = (128.0, 64.0) if t == "FreeText" else (64.0, 64.0)
                x0, y0, x1, y1 = x0, y0, x0 + w, y0 + h
            r = doc.rect_from_poppler(page, (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)))
            note = doc.new_note(t, page, r)
        if note is not None:
            doc.add_note(note)
            self.select_note(note)
            if t in ("FreeText", "Note"):
                self.emit("note-activated", note)
        return note

    def add_markup_from_selection(self, kind):
        page, lines = self.selection_quads()
        if page is None or not lines:
            return None
        doc = self.doc
        sk = [doc.rect_from_poppler(page, r) for r in lines]
        bx = min(r[0] for r in sk)
        by = min(r[1] for r in sk)
        bx1 = max(r[0] + r[2] for r in sk)
        by1 = max(r[1] + r[3] for r in sk)
        pts = []
        for x, y, w, h in sk:
            # orden de Skim: arriba-izq., arriba-der., abajo-izq., abajo-der.
            pts += [(x, y + h), (x + w, y + h), (x, y), (x + w, y)]
        note = doc.new_note(kind, page, (bx, by, bx1 - bx, by1 - by),
                            quadrilateralPoints=[N.string_from_point((px - bx, py - by)) for px, py in pts])
        note.contents = " ".join(self.selected_text().split())
        doc.add_note(note)
        self.clear_selection()
        self.select_note(note)
        return note

    def add_note_default(self, kind):
        """Botón «Nueva nota» sin arrastrar: crea la nota en el centro visible."""
        if self.doc is None:
            return None
        if kind in render.N.MARKUP_TYPES:
            if self.selection:
                return self.add_markup_from_selection(kind)
            self.set_tool(TOOL_NOTE, kind)
            self.emit("message", "Seleccione el texto que quiere marcar.")
            return None
        if kind == "Ink":
            self.set_tool(TOOL_NOTE, kind)
            self.emit("message", "Dibuje a mano alzada sobre la página.")
            return None
        alloc = self.get_allocation()
        page, px, py = self.to_page(alloc.width / 2, alloc.height / 2, clamp=True)
        if page is None:
            return None
        if self.area and self.area[0] == page and kind in ("FreeText", "Square", "Circle"):
            _p, x, y, w, h = self.area
            d = {"type": kind, "page": page, "x0": x, "y0": y, "x1": x + w, "y1": y + h}
            self.area = None
        elif kind == "Line":
            d = {"type": kind, "page": page, "x0": px - 36, "y0": py, "x1": px + 36, "y1": py}
        elif kind == "Note":
            d = {"type": kind, "page": page, "x1": px, "y1": py}
        else:
            w, h = (128.0, 64.0) if kind == "FreeText" else (64.0, 64.0)
            d = {"type": kind, "page": page, "x0": px - w / 2, "y0": py - h / 2, "x1": px + w / 2, "y1": py + h / 2}
        return self._create_note(d)

    def delete_selected_note(self):
        if self.selected_note is not None:
            note = self.selected_note
            self.select_note(None)
            self.doc.remove_note(note)
            self.queue_draw()

    def _move_note(self, note, dx, dy):
        """Desplaza la nota dx, dy en puntos Poppler."""
        x, y, w, h = note.bounds
        note.bounds = (x + dx, y - dy, w, h)

    def _resize_note(self, note, handle, px, py, start_bounds, start_line):
        doc = self.doc
        page = note.page
        if note.type == "Line":
            p1, p2 = start_line
            if handle == "start":
                p1 = (px, py)
            else:
                p2 = (px, py)
            s1 = doc.from_poppler(page, *p1)
            s2 = doc.from_poppler(page, *p2)
            pad = 8.0
            bx, by = min(s1[0], s2[0]) - pad, min(s1[1], s2[1]) - pad
            note.bounds = (bx, by, abs(s2[0] - s1[0]) + 2 * pad, abs(s2[1] - s1[1]) + 2 * pad)
            note.d["startPoint"] = N.string_from_point((s1[0] - bx, s1[1] - by))
            note.d["endPoint"] = N.string_from_point((s2[0] - bx, s2[1] - by))
            return
        x, y, w, h = doc.rect_to_poppler(page, start_bounds)
        x0, y0, x1, y1 = x, y, x + w, y + h
        if "w" in handle:
            x0 = min(px, x1 - 4)
        if "e" in handle:
            x1 = max(px, x0 + 4)
        if "n" in handle:
            y0 = min(py, y1 - 4)
        if "s" in handle:
            y1 = max(py, y0 + 4)
        note.bounds = doc.rect_from_poppler(page, (x0, y0, x1 - x0, y1 - y0))

    # ------------------------------------------------------------------
    # herramientas

    def set_tool(self, tool, note_type=None):
        if tool != TOOL_SELECT and self.selected_image is not None:
            self.selected_image = None
            self.queue_draw()
        self.tool = tool
        if note_type:
            self.note_type = note_type
        self.emit("tool-changed", tool)
        self._update_cursor(None)

    def _set_cursor(self, name):
        win = self.get_window()
        if win is None:
            return
        cur = Gdk.Cursor.new_from_name(self.get_display(), name) if name else None
        win.set_cursor(cur)

    def _update_cursor(self, event):
        if self.doc is None:
            self._set_cursor(None)
            return
        t = self.tool
        if self._drag and self._drag.get("kind") == "pan":
            self._set_cursor("grabbing")
            return
        if t == TOOL_MOVE:
            self._set_cursor("grab")
            return
        if t == TOOL_MAGNIFY:
            self._set_cursor("zoom-in")
            return
        if event is not None:
            if self.selected_note is not None:
                page, px, py = self.to_page(event.x, event.y)
                if page == self.selected_note.page:
                    hname = render.handle_at(self.doc, self.selected_note, px, py, 5 / self.scale)
                    if hname:
                        self._set_cursor({"n": "n-resize", "s": "s-resize", "e": "e-resize", "w": "w-resize",
                                          "ne": "ne-resize", "nw": "nw-resize", "se": "se-resize",
                                          "sw": "sw-resize"}.get(hname, "crosshair"))
                        return
            note, page, px, py = self.note_at(event.x, event.y)
            if note is not None and t in (TOOL_TEXT, TOOL_NOTE):
                self._set_cursor("move" if note.type not in render.N.MARKUP_TYPES else "pointer")
                return
            if page is not None and t in (TOOL_TEXT,) and self._link_at(page, px, py) is not None:
                self._set_cursor("pointer")
                return
            if t == TOOL_TEXT and page is not None:
                self._set_cursor("text" if self._over_text(page, px, py) else None)
                return
        if t in (TOOL_SELECT, TOOL_NOTE):
            self._set_cursor("crosshair")
            return
        self._set_cursor(None)

    def _over_text(self, page, px, py):
        for lx, ly, lw, lh in self.text_lines(page):
            if lx - 2 <= px <= lx + lw + 2 and ly - 2 <= py <= ly + lh + 2:
                return True
        return False

    # -- enlaces -----------------------------------------------------------

    def _page_links(self, i):
        return self.doc.links(i)

    def _link_at(self, page, px, py):
        for (x, y, w, h), target in self._page_links(page):
            if x <= px <= x + w and y <= py <= y + h:
                return target
        return None

    def follow_link(self, target):
        kind, value = target
        if kind == "page":
            page, y = value
            self.record_history()
            self.go_to_page(page, y, record=False)
            self.record_history()
        elif kind == "uri":
            try:
                Gtk.show_uri_on_window(self.get_toplevel(), value, Gdk.CURRENT_TIME)
            except GLib.Error as e:
                self.emit("message", f"No se pudo abrir el enlace: {e.message}")
        elif kind == "named":
            {"NextPage": self.next_page, "PrevPage": self.previous_page,
             "FirstPage": self.first_page, "LastPage": self.last_page}.get(value, lambda: None)()
        else:
            self.emit("message", "Este enlace apunta a otro archivo y no se puede seguir desde aquí.")

    # ------------------------------------------------------------------
    # eventos

    # -- imágenes ---------------------------------------------------------

    @staticmethod
    def _image_handles(r):
        x, y, w, h = r
        return [("nw", x, y), ("n", x + w / 2, y), ("ne", x + w, y), ("e", x + w, y + h / 2),
                ("se", x + w, y + h), ("s", x + w / 2, y + h), ("sw", x, y + h), ("w", x, y + h / 2)]

    def _image_handle_at(self, r, px, py, tol):
        for name, hx, hy in self._image_handles(r):
            if abs(px - hx) <= tol and abs(py - hy) <= tol:
                return name
        x, y, w, h = r
        if x <= px <= x + w and y <= py <= y + h:
            return "move"
        return None

    def _image_rect_drag(self, d, px, py, free):
        x, y, w, h = d["rect"]
        dx, dy = px - d["px"], py - d["py"]
        hd = d["handle"]
        if hd == "move":
            return (x + dx, y + dy, w, h)
        x0, y0, x1, y1 = x, y, x + w, y + h
        if "w" in hd:
            x0 = min(x0 + dx, x1 - 4)
        if "e" in hd:
            x1 = max(x1 + dx, x0 + 4)
        if "n" in hd:
            y0 = min(y0 + dy, y1 - 4)
        if "s" in hd:
            y1 = max(y1 + dy, y0 + 4)
        if not free and len(hd) == 2:
            # esquinas: conservar proporciones (Mayús para deformar)
            ratio = w / max(h, 1e-6)
            nw, nh = x1 - x0, y1 - y0
            if nw / max(nh, 1e-6) > ratio:
                nw = nh * ratio
            else:
                nh = nw / ratio
            if "w" in hd:
                x0 = x1 - nw
            else:
                x1 = x0 + nw
            if "n" in hd:
                y0 = y1 - nh
            else:
                y1 = y0 + nh
        return (x0, y0, x1 - x0, y1 - y0)

    def _on_press(self, widget, event):
        self.grab_focus()
        if self.doc is None:
            return False
        if event.button == 3:
            note, page, px, py = self.note_at(event.x, event.y)
            if note is not None:
                self.select_note(note)
            elif self.tool == TOOL_SELECT and page is not None:
                img = self.doc.image_at(page, px, py)
                if img is not None:
                    self.selected_image = (page, img)
                    self.emit("image-selected")
                    self.queue_draw()
            self.emit("context-menu", event, note)
            return True
        if event.button != 1:
            return False
        if self.presentation:
            self.next_page()
            return True
        if event.type == Gdk.EventType._2BUTTON_PRESS:
            note, page, px, py = self.note_at(event.x, event.y)
            if note is not None:
                self._drag = None
                self.emit("note-activated", note)
                return True
            if self.tool == TOOL_TEXT and page is not None:
                self.selection = (page, px, py, px, py, Poppler.SelectionStyle.WORD)
                self.queue_draw()
                self.emit("selection-changed")
                self._drag = None
            return True
        if event.type == Gdk.EventType._3BUTTON_PRESS:
            page, px, py = self.to_page(event.x, event.y)
            if self.tool == TOOL_TEXT and page is not None:
                self.selection = (page, px, py, px, py, Poppler.SelectionStyle.LINE)
                self.queue_draw()
                self.emit("selection-changed")
            return True

        tool = self.tool
        state = event.state
        if (state & Gdk.ModifierType.CONTROL_MASK) and (state & Gdk.ModifierType.SHIFT_MASK):
            page, px, py = self.to_page(event.x, event.y)
            if page is not None:
                self.emit("synctex-click", page, px, py)
            return True
        if state & Gdk.ModifierType.CONTROL_MASK and tool == TOOL_TEXT:
            tool = TOOL_SELECT
        start = dict(x=event.x, y=event.y, moved=False, t=time.monotonic())

        if tool == TOOL_MOVE or event.button == 2:
            self._drag = dict(start, kind="pan", h=self._hadj.get_value(), v=self._vadj.get_value())
            self._update_cursor(event)
            return True
        if tool == TOOL_MAGNIFY:
            self._loupe = (event.x, event.y, bool(state & Gdk.ModifierType.SHIFT_MASK))
            self._drag = dict(start, kind="loupe")
            self.queue_draw()
            return True

        # tiradores de la nota seleccionada
        sel = self.selected_note
        if sel is not None and tool in (TOOL_TEXT, TOOL_NOTE):
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            if page == sel.page:
                hname = render.handle_at(self.doc, sel, px, py, 5 / self.scale)
                if hname:
                    self._drag = dict(start, kind="resize", note=sel, handle=hname, bounds=sel.bounds,
                                      line=render.line_points(self.doc, sel) if sel.type == "Line" else None,
                                      snap=False)
                    return True

        if tool in (TOOL_TEXT, TOOL_NOTE):
            note, page, px, py = self.note_at(event.x, event.y)
            if note is not None:
                self.select_note(note)
                movable = note.type not in render.N.MARKUP_TYPES
                self._drag = dict(start, kind="move" if movable else "noop", note=note, px=px, py=py, snap=False)
                return True
            if sel is not None:
                self.select_note(None)

        page, px, py = self.to_page(event.x, event.y)
        if tool == TOOL_TEXT:
            if page is not None and self._link_at(page, px, py) is not None:
                self._drag = dict(start, kind="link", page=page, px=px, py=py)
                return True
            if state & Gdk.ModifierType.SHIFT_MASK and self.selection and page == self.selection[0]:
                s = self.selection
                self.selection = (s[0], s[1], s[2], px, py, s[5])
                self.queue_draw()
                self.emit("selection-changed")
                self._drag = dict(start, kind="select", page=page, px=s[1], py=s[2])
                return True
            self.clear_selection()
            if page is not None:
                self._drag = dict(start, kind="select", page=page, px=px, py=py)
            return True
        if tool == TOOL_SELECT:
            page, px, py = self.to_page(event.x, event.y)
            si = self.selected_image
            if si is not None and page == si[0]:
                hname = self._image_handle_at(si[1][2], px, py, 6 / self.scale)
                if hname:
                    self._drag = dict(start, kind="img", page=page, img=si[1], handle=hname,
                                      px=px, py=py, rect=si[1][2], new=si[1][2])
                    return True
            img = self.doc.image_at(page, px, py) if page is not None and not (state & Gdk.ModifierType.SHIFT_MASK) else None
            if img is not None:
                self.clear_selection()
                self.selected_image = (page, img)
                self.emit("image-selected")
                self.queue_draw()
                self._drag = dict(start, kind="img", page=page, img=img, handle="move",
                                  px=px, py=py, rect=img[2], new=img[2])
                return True
            if self.selected_image is not None:
                self.selected_image = None
                self.emit("image-selected")
            self.clear_selection()
            if page is not None:
                self._drag = dict(start, kind="area", page=page, px=px, py=py)
            return True
        if tool == TOOL_NOTE:
            page, px, py = self.to_page(event.x, event.y)
            if page is None:
                return True
            t = self.note_type
            if t in render.N.MARKUP_TYPES:
                self.clear_selection()
                self._drag = dict(start, kind="select", page=page, px=px, py=py, markup=t)
            else:
                col = self.doc.new_note(t, page, (0, 0, 1, 1))
                self._drag = dict(start, kind="create", type=t, page=page, x0=px, y0=py, x1=px, y1=py,
                                  points=[(px, py)], color=col.color, lw=col.line_width * self.scale)
                if t == "Ink":
                    self._set_compression(False)
            return True
        return False

    def _on_motion(self, widget, event):
        d = self._drag
        if d is None:
            self._update_cursor(event)
            return False
        if abs(event.x - d["x"]) + abs(event.y - d["y"]) > 3:
            d["moved"] = True
        kind = d["kind"]
        if kind == "pan":
            self._hadj.set_value(d["h"] - (event.x - d["x"]))
            self._vadj.set_value(d["v"] - (event.y - d["y"]))
        elif kind == "loupe":
            self._loupe = (event.x, event.y, bool(event.state & Gdk.ModifierType.SHIFT_MASK))
            self.queue_draw()
        elif kind == "select":
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            if page == d["page"] and d["moved"]:
                self.selection = (page, d["px"], d["py"], px, py, Poppler.SelectionStyle.GLYPH)
                self.queue_draw()
            self._autoscroll(event)
        elif kind == "area":
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            if page == d["page"] and d["moved"]:
                x0, y0 = min(px, d["px"]), min(py, d["py"])
                self.area = (page, x0, y0, abs(px - d["px"]), abs(py - d["py"]))
                self.queue_draw()
            self._autoscroll(event)
        elif kind == "img":
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            if page == d["page"] and d["moved"]:
                d["new"] = self._image_rect_drag(d, px, py, bool(event.state & Gdk.ModifierType.SHIFT_MASK))
                self.queue_draw()
        elif kind == "create":
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            if page == d["page"]:
                d["x1"], d["y1"] = px, py
                if d["type"] == "Ink":
                    lx, ly = d["points"][-1]
                    if math.hypot(px - lx, py - ly) * self.scale > 0.4:
                        d["points"].append((px, py))
                self.queue_draw()
        elif kind == "move" and d["moved"]:
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            note = d["note"]
            if not d["snap"]:
                self.doc.snapshot()
                d["snap"] = True
            if page is not None and page != note.page and note.type in ("Note", "FreeText", "Square", "Circle"):
                # arrastrar a otra página
                note.page = page
                d["px"], d["py"] = px, py
            if page == note.page:
                self._move_note(note, px - d["px"], py - d["py"])
                d["px"], d["py"] = px, py
                self.doc.changed(note, "moved")
                self.queue_draw()
        elif kind == "resize":
            page, px, py = self.to_page(event.x, event.y, clamp=True)
            note = d["note"]
            if page == note.page and d["moved"]:
                if not d["snap"]:
                    self.doc.snapshot()
                    d["snap"] = True
                self._resize_note(note, d["handle"], px, py, d["bounds"], d["line"])
                self.doc.changed(note, "moved")
                self.queue_draw()
        return True

    def _set_compression(self, on):
        """Con la compresión activada GTK descarta movimientos intermedios del lápiz
        (los trazos salen poligonales); al dibujar se desactiva."""
        win = self.get_window()
        for w in (win, win.get_toplevel() if win else None):
            if w is not None:
                try:
                    w.set_event_compression(on)
                except Exception:
                    pass

    def _autoscroll(self, event):
        alloc = self.get_allocation()
        if event.y < 10:
            self._vadj.set_value(self._vadj.get_value() - 20)
        elif event.y > alloc.height - 10:
            self._vadj.set_value(self._vadj.get_value() + 20)

    def _on_release(self, widget, event):
        d = self._drag
        self._drag = None
        if d is None:
            return False
        kind = d["kind"]
        if kind == "loupe":
            self._loupe = None
            self.queue_draw()
        elif kind == "pan":
            self._update_cursor(event)
        elif kind == "link":
            if not d["moved"]:
                action = self._link_at(d["page"], d["px"], d["py"])
                if action is not None:
                    self.follow_link(action)
        elif kind == "select":
            if d.get("markup") and self.selection:
                self.add_markup_from_selection(d["markup"])
            self.emit("selection-changed")
        elif kind == "area":
            self.emit("selection-changed")
        elif kind == "img":
            if d["moved"] and d["new"] != d["rect"]:
                self.emit("image-transform", d["page"], d["img"], d["new"])
            self.queue_draw()
        elif kind == "create":
            if d["type"] == "Ink":
                self._set_compression(True)
            self._create_note(d)
            self.queue_draw()
        elif kind in ("move", "resize"):
            if d.get("snap"):
                self.doc.changed(d["note"], "changed")
        return True

    def _on_scroll(self, widget, event):
        if self.doc is None:
            return False
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            ok, dx, dy = event.get_scroll_deltas()
            if event.direction == Gdk.ScrollDirection.UP:
                dy = -1
            elif event.direction == Gdk.ScrollDirection.DOWN:
                dy = 1
            if dy:
                factor = 1.1 ** (-dy)
                self.set_scale(self.scale * factor, anchor=(event.x, event.y))
            return True
        if not self.continuous():
            # al llegar al borde, pasar de página
            ok, dx, dy = event.get_scroll_deltas()
            if event.direction == Gdk.ScrollDirection.DOWN:
                dy = 1
            elif event.direction == Gdk.ScrollDirection.UP:
                dy = -1
            v = self._vadj
            at_bottom = v.get_value() >= v.get_upper() - v.get_page_size() - 1
            at_top = v.get_value() <= 0
            if dy > 0 and at_bottom:
                self.next_page()
                return True
            if dy < 0 and at_top and self.row_of(self.current_page) > 0:
                self.previous_page()
                self._vadj.set_value(self._vadj.get_upper())
                return True
        return False

    def _on_key(self, widget, event):
        if self.doc is None:
            return False
        k = event.keyval
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        v = self._vadj
        h = self._hadj
        page_h = v.get_page_size()
        if self.presentation:
            if k in (Gdk.KEY_Right, Gdk.KEY_Down, Gdk.KEY_Page_Down, Gdk.KEY_space, Gdk.KEY_Return, Gdk.KEY_n):
                self.next_page()
                return True
            if k in (Gdk.KEY_Left, Gdk.KEY_Up, Gdk.KEY_Page_Up, Gdk.KEY_BackSpace, Gdk.KEY_p):
                self.previous_page()
                return True
            if k == Gdk.KEY_Home:
                self.first_page()
                return True
            if k == Gdk.KEY_End:
                self.last_page()
                return True
            return False
        if self.selected_note is not None and not ctrl:
            if k in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
                self.delete_selected_note()
                return True
            if k in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down) and \
                    self.selected_note.type not in render.N.MARKUP_TYPES:
                step = 10 if shift else 1
                dx = {Gdk.KEY_Left: -step, Gdk.KEY_Right: step}.get(k, 0)
                dy = {Gdk.KEY_Up: -step, Gdk.KEY_Down: step}.get(k, 0)
                self.doc.snapshot()
                self._move_note(self.selected_note, dx, dy)
                self.doc.changed(self.selected_note, "changed")
                self.queue_draw()
                return True
            if k == Gdk.KEY_Escape:
                self.select_note(None)
                return True
            if k == Gdk.KEY_Return:
                self.emit("note-activated", self.selected_note)
                return True
        if self.reading_bar is not None and k in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.move_reading_bar(-1 if k == Gdk.KEY_Up else 1)
            return True
        if k == Gdk.KEY_Escape:
            if self.selection or self.area:
                self.clear_selection()
                return True
            return False
        if k in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            v.set_value(v.get_value() + 40)
            return True
        if k in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            v.set_value(v.get_value() - 40)
            return True
        if k in (Gdk.KEY_Left, Gdk.KEY_Right):
            if h.get_upper() > h.get_page_size() + 1:
                h.set_value(h.get_value() + (40 if k == Gdk.KEY_Right else -40))
            elif k == Gdk.KEY_Right:
                self.next_page()
            else:
                self.previous_page()
            return True
        if self.fit_page and k in (Gdk.KEY_Page_Down, Gdk.KEY_Page_Up, Gdk.KEY_space):
            # con la página entera a la vista, avanzar y retroceder de página en página
            if k == Gdk.KEY_Page_Up or (k == Gdk.KEY_space and shift):
                self.previous_page()
            else:
                self.next_page()
            return True
        if k in (Gdk.KEY_Page_Down, Gdk.KEY_space) and not (k == Gdk.KEY_space and shift):
            if not self.continuous() and v.get_value() >= v.get_upper() - page_h - 1:
                self.next_page()
            else:
                v.set_value(v.get_value() + page_h * 0.9)
            return True
        if k == Gdk.KEY_Page_Up or (k == Gdk.KEY_space and shift):
            if not self.continuous() and v.get_value() <= 0:
                self.previous_page()
                v.set_value(v.get_upper())
            else:
                v.set_value(v.get_value() - page_h * 0.9)
            return True
        if k == Gdk.KEY_Home and not ctrl:
            self.first_page()
            return True
        if k == Gdk.KEY_End and not ctrl:
            self.last_page()
            return True
        return False
