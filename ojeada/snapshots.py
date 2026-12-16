"""Capturas (snapshots) al estilo de Skim: ventanas pequeñas que muestran
una zona del PDF y se mantienen abiertas mientras se lee otra parte."""

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk  # noqa: E402

from . import render  # noqa: E402


class Snapshot(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, doc, page, rect):
        super().__init__()
        self.doc = doc
        self.page = page
        self.rect = rect           # (x, y, w, h) en puntos Poppler
        self.window = None

    def thumbnail(self, width=120, scale=1):
        x, y, w, h = self.rect
        th = max(int(width * h / max(w, 1)), 8)
        th = min(th, int(width * 1.4))
        s = min(width / w, th / h)
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, int(width * scale), int(th * scale))
        surf.set_device_scale(scale, scale)
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.translate((width - w * s) / 2, (th - h * s) / 2)
        cr.scale(s, s)
        cr.translate(-x, -y)
        draw_page(cr, self.doc, self.page)
        return surf

    def to_state(self):
        st = {"page": self.page, "rect": list(self.rect)}
        if self.window is not None:
            st["size"] = list(self.window.get_size())
            st["open"] = self.window.get_visible()
        return st


def draw_page(cr, doc, page):
    cr.save()
    w, h = doc.sizes[page]
    cr.rectangle(0, 0, w, h)
    cr.clip()
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    doc.pages[page].render(cr)
    for note in doc.notes_on_page(page):
        try:
            render.draw_note(cr, doc, note)
        except Exception:
            pass
    cr.restore()


class SnapshotWindow(Gtk.Window):
    """Ventana flotante de una captura. Doble clic: ir a esa zona."""

    def __init__(self, parent, snap, on_goto, size=None):
        super().__init__(title=f"Página {snap.doc.page_label(snap.page)}")
        self.snap = snap
        self.on_goto = on_goto
        self.set_transient_for(parent)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_skip_taskbar_hint(True)
        x, y, w, h = snap.rect
        if size:
            self.set_default_size(*size)
        else:
            s = min(1.5, 420 / max(w, 1), 420 / max(h, 1))
            self.set_default_size(max(int(w * s), 120), max(int(h * s), 80))
        self.area = Gtk.DrawingArea()
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.SCROLL_MASK)
        self.area.connect("draw", self._draw)
        self.area.connect("button-press-event", self._press)
        self.add(self.area)
        self.area.show()
        self.set_tooltip_text("Doble clic para ir a esta zona del documento")
        self.connect("delete-event", lambda *_: (self.hide(), True)[1])

    def _draw(self, w, cr):
        alloc = w.get_allocation()
        x, y, rw, rh = self.snap.rect
        cr.set_source_rgb(0.6, 0.6, 0.6)
        cr.paint()
        s = min(alloc.width / rw, alloc.height / rh)
        cr.translate((alloc.width - rw * s) / 2, (alloc.height - rh * s) / 2)
        cr.rectangle(0, 0, rw * s, rh * s)
        cr.clip()
        cr.scale(s, s)
        cr.translate(-x, -y)
        draw_page(cr, self.snap.doc, self.snap.page)
        return False

    def _press(self, w, event):
        if event.type == Gdk.EventType._2BUTTON_PRESS and event.button == 1:
            self.on_goto(self.snap)
        return True

    def refresh(self):
        self.area.queue_draw()
