"""Editor de notas en una ventana emergente: texto, color, línea y fuente."""

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk, Pango  # noqa: E402

from skimnotes_linux import notes as N  # noqa: E402

from . import icons, render  # noqa: E402

PALETTE = [
    (1.0, 1.0, 0.427), (1.0, 1.0, 0.041), (1.0, 0.62, 0.0), (0.986, 0.0, 0.027),
    (0.95, 0.4, 0.75), (0.6, 0.3, 0.9), (0.0, 0.0, 0.998), (0.25, 0.75, 1.0),
    (0.135, 1.0, 0.025), (0.057, 0.437, 0.005), (0.55, 0.55, 0.55), (0.0, 0.0, 0.0),
]
ICON_NAMES = ["Comentario", "Clave", "Nota", "Ayuda", "Párrafo nuevo", "Párrafo", "Insertar"]
LINE_ENDS = ["Ninguno", "Cuadrado", "Círculo", "Rombo", "Flecha abierta", "Flecha cerrada"]


def _swatch(color, cb, size=16):
    b = Gtk.Button()
    b.set_relief(Gtk.ReliefStyle.NONE)
    b.get_style_context().add_class("flat")
    b.set_tooltip_text("Color")
    da = Gtk.DrawingArea()
    da.set_size_request(size, size)

    def draw(w, cr):
        a = w.get_allocation()
        cr.rectangle(1.5, 1.5, a.width - 3, a.height - 3)
        if color is None:
            cr.set_source_rgb(1, 1, 1)
            cr.fill_preserve()
            cr.set_source_rgb(0.85, 0.1, 0.1)
            cr.move_to(2, a.height - 2)
            cr.line_to(a.width - 2, 2)
            cr.stroke()
            cr.rectangle(1.5, 1.5, a.width - 3, a.height - 3)
        else:
            cr.set_source_rgb(*color[:3])
            cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.35)
        cr.set_line_width(1)
        cr.stroke()
    da.connect("draw", draw)
    b.add(da)
    b.connect("clicked", lambda _b: cb(color))
    return b


class NoteEditor(Gtk.Popover):
    def __init__(self, view, note):
        super().__init__()
        self.view = view
        self.doc = view.doc
        self.note = note
        self._snap = False
        self.set_relative_to(view)
        self.set_position(Gtk.PositionType.BOTTOM)
        self._point_at()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        self.add(box)

        t = note.type
        head = Gtk.Box(spacing=6)
        img = Gtk.Image.new_from_pixbuf(icons.note_pixbuf(t, note.color, 18))
        head.pack_start(img, False, False, 0)
        lab = Gtk.Label(xalign=0)
        lab.set_markup(f"<b>{N.TYPE_NAMES_ES.get(t, t)}</b>  ·  página {self.doc.page_label(note.page)}")
        head.pack_start(lab, True, True, 0)
        box.pack_start(head, False, False, 0)
        self.head_img = img

        if t == "Note":
            self.entry = Gtk.Entry(text=note.contents, placeholder_text="Título de la nota")
            self.entry.connect("changed", self._on_contents_entry)
            box.pack_start(self.entry, False, False, 0)
            self.textview = self._textview(note.text, self._on_text)
            box.pack_start(self._scrolled(self.textview, 160), True, True, 0)
            self.focus_widget = self.textview if note.contents else self.entry
        elif t == "FreeText":
            self.textview = self._textview(note.contents, self._on_contents_text)
            box.pack_start(self._scrolled(self.textview, 100), True, True, 0)
            self.focus_widget = self.textview
        else:
            self.entry = Gtk.Entry(text=note.contents, placeholder_text="Comentario")
            self.entry.connect("changed", self._on_contents_entry)
            box.pack_start(self.entry, False, False, 0)
            self.focus_widget = self.entry

        # colores
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        box.pack_start(grid, False, False, 0)
        row = 0
        grid.attach(Gtk.Label(label="Color", xalign=1), 0, row, 1, 1)
        grid.attach(self._palette(self._set_color, note.color, custom=True), 1, row, 1, 1)
        row += 1
        if t in ("Square", "Circle", "Line"):
            grid.attach(Gtk.Label(label="Relleno", xalign=1), 0, row, 1, 1)
            grid.attach(self._palette(self._set_interior, note.interior_color, none=True), 1, row, 1, 1)
            row += 1
        if t in ("Square", "Circle", "Line", "Ink", "FreeText"):
            grid.attach(Gtk.Label(label="Línea", xalign=1), 0, row, 1, 1)
            lbox = Gtk.Box(spacing=6)
            lw = float(note.d.get("lineWidth", note.line_width) or 0.0)
            self.spin = Gtk.SpinButton.new_with_range(0, 20, 0.5)
            self.spin.set_value(lw)
            self.spin.set_digits(1)
            self.spin.connect("value-changed", self._on_width)
            lbox.pack_start(self.spin, False, False, 0)
            lbox.pack_start(Gtk.Label(label="pt"), False, False, 0)
            self.style_combo = Gtk.ComboBoxText()
            for s in ("Sólida", "Discontinua"):
                self.style_combo.append_text(s)
            self.style_combo.set_active(1 if note.d.get("borderStyle") == 1 or note.d.get("dashPattern") else 0)
            self.style_combo.connect("changed", self._on_style)
            lbox.pack_start(self.style_combo, False, False, 0)
            grid.attach(lbox, 1, row, 1, 1)
            row += 1
        if t == "Line":
            grid.attach(Gtk.Label(label="Extremos", xalign=1), 0, row, 1, 1)
            ebox = Gtk.Box(spacing=6)
            for key in ("startLineStyle", "endLineStyle"):
                c = Gtk.ComboBoxText()
                for s in LINE_ENDS:
                    c.append_text(s)
                c.set_active(int(note.d.get(key, 0) or 0) % len(LINE_ENDS))
                c.connect("changed", self._on_line_end, key)
                ebox.pack_start(c, False, False, 0)
            grid.attach(ebox, 1, row, 1, 1)
            row += 1
        if t == "Note":
            grid.attach(Gtk.Label(label="Icono", xalign=1), 0, row, 1, 1)
            c = Gtk.ComboBoxText()
            for s in ICON_NAMES:
                c.append_text(s)
            c.set_active(int(note.d.get("iconType", 0) or 0) % len(ICON_NAMES))
            c.connect("changed", self._on_icon)
            grid.attach(c, 1, row, 1, 1)
            row += 1
        if t == "FreeText":
            grid.attach(Gtk.Label(label="Fuente", xalign=1), 0, row, 1, 1)
            fbox = Gtk.Box(spacing=6)
            fb = Gtk.FontButton()
            fd = render.font_description(note)
            fd.set_size(int(float(note.d.get("fontSize") or 11.0) * Pango.SCALE))
            fb.set_font_desc(fd)
            fb.connect("font-set", self._on_font)
            fbox.pack_start(fb, False, False, 0)
            fc = N.normalize_color(note.d.get("fontColor")) or (0, 0, 0, 1)
            cb = Gtk.ColorButton.new_with_rgba(Gdk.RGBA(*fc))
            cb.set_tooltip_text("Color del texto")
            cb.connect("color-set", self._on_font_color)
            fbox.pack_start(cb, False, False, 0)
            al = Gtk.ComboBoxText()
            for s in ("Izquierda", "Derecha", "Centro"):
                al.append_text(s)
            al.set_active(int(note.d.get("alignment", 0) or 0) % 3)
            al.connect("changed", self._on_align)
            fbox.pack_start(al, False, False, 0)
            grid.attach(fbox, 1, row, 1, 1)
            row += 1

        bottom = Gtk.Box(spacing=6)
        date = note.d.get("modificationDate")
        info = []
        if isinstance(note.d.get("userName"), str) and note.d["userName"]:
            info.append(note.d["userName"])
        if date is not None and hasattr(date, "strftime"):
            info.append(date.strftime("%d/%m/%Y %H:%M"))
        il = Gtk.Label(label=" · ".join(info), xalign=0)
        il.get_style_context().add_class("dim-label")
        bottom.pack_start(il, True, True, 0)
        delete = Gtk.Button(label="Eliminar")
        delete.get_style_context().add_class("destructive-action")
        delete.connect("clicked", self._on_delete)
        bottom.pack_end(delete, False, False, 0)
        box.pack_start(bottom, False, False, 0)
        box.show_all()
        self.connect("closed", self._on_closed)

    # -- utilidades --------------------------------------------------------

    def _point_at(self):
        note = self.note
        if note.page not in self.view.page_rect:
            return
        x, y, w, h = render.selection_bbox(self.doc, note)
        pts = [self.view.from_page(note.page, px, py) for px, py in ((x, y), (x + w, y + h))]
        r = Gdk.Rectangle()
        r.x = int(min(p[0] for p in pts))
        r.y = int(min(p[1] for p in pts))
        r.width = max(int(abs(pts[1][0] - pts[0][0])), 1)
        r.height = max(int(abs(pts[1][1] - pts[0][1])), 1)
        self.set_pointing_to(r)

    def _textview(self, text, cb):
        tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=4, right_margin=4, top_margin=4)
        tv.get_buffer().set_text(text or "")
        tv.get_buffer().connect("changed", cb)
        return tv

    def _scrolled(self, child, h):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.set_shadow_type(Gtk.ShadowType.IN)
        sw.set_size_request(320, h)
        sw.add(child)
        return sw

    def _palette(self, cb, current, custom=False, none=False):
        n = len(PALETTE) + (1 if none else 0) + (1 if custom else 0)
        box = Gtk.FlowBox(min_children_per_line=(n + 1) // 2, max_children_per_line=(n + 1) // 2,
                          selection_mode=Gtk.SelectionMode.NONE, column_spacing=0, row_spacing=0,
                          homogeneous=True)
        if none:
            box.add(_swatch(None, cb))
        for c in PALETTE:
            box.add(_swatch(c, cb))
        if custom:
            btn = Gtk.ColorButton.new_with_rgba(Gdk.RGBA(*(current or (1, 1, 0, 1))))
            btn.set_use_alpha(True)
            btn.set_tooltip_text("Otro color…")
            btn.connect("color-set", lambda b: cb((b.get_rgba().red, b.get_rgba().green, b.get_rgba().blue, b.get_rgba().alpha)))
            box.add(btn)
        return box

    def _begin(self):
        if not self._snap:
            self.doc.snapshot()
            self._snap = True

    def _changed(self, what="changed"):
        self.doc.changed(self.note, what)
        self.view.queue_draw()

    # -- cambios -------------------------------------------------------------

    def _on_contents_entry(self, entry):
        self._begin()
        self.note.contents = entry.get_text()
        self._changed()

    def _on_contents_text(self, buf):
        self._begin()
        self.note.contents = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        self._changed()

    def _on_text(self, buf):
        self._begin()
        self.note.text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        self._changed()

    def _set_color(self, c):
        self._begin()
        a = c[3] if len(c) > 3 else 1.0
        self.note.color = (c[0], c[1], c[2], a)
        self.head_img.set_from_pixbuf(icons.note_pixbuf(self.note.type, self.note.color, 18))
        self._changed()

    def _set_interior(self, c):
        self._begin()
        if c is None:
            self.note.d.pop("interiorColor", None)
        else:
            self.note.d["interiorColor"] = [c[0], c[1], c[2], 1.0]
        self._changed()

    def _on_width(self, spin):
        self._begin()
        self.note.d["lineWidth"] = spin.get_value()
        self.note.d.setdefault("borderStyle", 0)
        self._changed()

    def _on_style(self, combo):
        self._begin()
        dashed = combo.get_active() == 1
        self.note.d["borderStyle"] = 1 if dashed else 0
        if dashed:
            self.note.d["dashPattern"] = [3.0, 3.0]
        else:
            self.note.d.pop("dashPattern", None)
        self._changed()

    def _on_line_end(self, combo, key):
        self._begin()
        self.note.d[key] = combo.get_active()
        self._changed()

    def _on_icon(self, combo):
        self._begin()
        self.note.d["iconType"] = combo.get_active()
        self._changed()

    def _on_font(self, fb):
        self._begin()
        fd = fb.get_font_desc()
        family = fd.get_family() or "Helvetica"
        name = family.replace(" ", "")
        suffix = []
        if fd.get_weight() >= Pango.Weight.BOLD:
            suffix.append("Bold")
        if fd.get_style() != Pango.Style.NORMAL:
            suffix.append("Italic")
        if suffix:
            name += "-" + "".join(suffix)
        self.note.d["fontName"] = name
        self.note.d["fontSize"] = fd.get_size() / Pango.SCALE if fd.get_size() else 11.0
        self._changed()

    def _on_font_color(self, cb):
        self._begin()
        c = cb.get_rgba()
        self.note.d["fontColor"] = [c.red, c.green, c.blue, c.alpha]
        self._changed()

    def _on_align(self, combo):
        self._begin()
        self.note.d["alignment"] = combo.get_active()
        self._changed()

    def _on_delete(self, _b):
        note = self.note
        self.popdown()
        self.view.select_note(None)
        self.doc.remove_note(note)
        self.view.queue_draw()

    def _on_closed(self, _p):
        if self._snap and self.note in self.doc.notes:
            self.doc.changed(self.note, "changed")
        self.view.grab_focus()

    def show_editor(self):
        self.popup()
        self.focus_widget.grab_focus()
