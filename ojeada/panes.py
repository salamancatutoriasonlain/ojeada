"""Paneles laterales al estilo de Skim: contenido (miniaturas, índice y
resultados de búsqueda) a la izquierda y notas a la derecha."""

import html

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GdkPixbuf, GLib, GObject, Gtk, Pango, Poppler  # noqa: E402

from . import icons, render  # noqa: E402
from skimnotes_linux import notes as N  # noqa: E402

THUMB_W = 128


def _segment(buttons):
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    box.get_style_context().add_class("linked")
    for b in buttons:
        box.pack_start(b, False, False, 0)
    return box


def _icon_toggle(draw, tooltip, group=None):
    b = Gtk.RadioButton.new_from_widget(group) if group is not None else Gtk.RadioButton()
    b.set_mode(False)
    b.set_tooltip_text(tooltip)
    b.set_image(draw(b))
    b.set_relief(Gtk.ReliefStyle.NORMAL)
    return b


def _draw_thumb_icon(widget):
    def d(cr):
        cr.rectangle(7.5, 2.5, 6, 7)
        cr.rectangle(7.5, 10.5, 6, 7)
        cr.stroke()
        for y in (5, 7, 13, 15):
            cr.move_to(15, y)
            cr.line_to(20, y)
        cr.stroke()
    return Gtk.Image.new_from_surface(icons._surface(d, 27, 19, widget.get_scale_factor(), icons.theme_fg(widget)))


def _draw_toc_icon(widget):
    def d(cr):
        for k, y in enumerate((15.5, 11.5, 7.5, 3.5)):
            x = 7 if k % 2 == 0 else 10
            cr.move_to(x, y)
            cr.line_to(20, y)
        cr.stroke()
    return Gtk.Image.new_from_surface(icons._surface(d, 27, 19, widget.get_scale_factor(), icons.theme_fg(widget)))


def _draw_notes_icon(widget):
    fg = icons.theme_fg(widget)

    def d(cr):
        cr.translate(3, 0)
        icons.note_text(cr, fg[:3])
    return Gtk.Image.new_from_surface(icons._surface(d, 27, 19, widget.get_scale_factor(), fg))


def _draw_snap_icon(widget):
    def d(cr):
        icons.rounded_rect(cr, 6.5, 4.5, 14, 10, 2)
        cr.stroke()
        icons.oval(cr, 10.5, 6.5, 6, 6)
        cr.stroke()
        cr.rectangle(9, 14.5, 4, 1.5)
        cr.fill()
    return Gtk.Image.new_from_surface(icons._surface(d, 27, 19, widget.get_scale_factor(), icons.theme_fg(widget)))


# --------------------------------------------------------------------------


class ContentsPane(Gtk.Box):
    """Panel izquierdo: miniaturas / tabla de contenidos / resultados."""

    __gsignals__ = {
        "go-to-page": (GObject.SignalFlags.RUN_FIRST, None, (int, float)),
        "show-hit": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "search": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "page-context": (GObject.SignalFlags.RUN_FIRST, None, (object, int)),
    }

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.doc = None
        self.view = None
        self._thumb_queue = []
        self._thumb_source = None
        self._syncing = False

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, margin=6)
        self.btn_thumbs = _icon_toggle(_draw_thumb_icon, "Miniaturas")
        self.btn_toc = _icon_toggle(_draw_toc_icon, "Tabla de contenidos", self.btn_thumbs)
        header.pack_start(_segment([self.btn_thumbs, self.btn_toc]), False, False, 0)
        self.search = Gtk.SearchEntry(placeholder_text="Buscar")
        self.search.set_width_chars(8)
        header.pack_start(self.search, True, True, 0)
        self.pack_start(header, False, False, 0)
        self.pack_start(Gtk.Separator(), False, False, 0)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.pack_start(self.stack, True, True, 0)

        # miniaturas
        self.thumbs = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.thumbs.connect("row-selected", self._on_thumb_selected)
        self.thumbs.connect("button-press-event", self._on_thumb_button)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(self.thumbs)
        self.thumb_scroller = sw
        self.stack.add_named(sw, "thumbs")

        # índice
        self.toc_store = Gtk.TreeStore(str, int, str)
        self.toc = Gtk.TreeView(model=self.toc_store, headers_visible=False, enable_search=True)
        r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        col = Gtk.TreeViewColumn("Título", r, text=0)
        col.set_expand(True)
        self.toc.append_column(col)
        r2 = Gtk.CellRendererText(xalign=1.0)
        r2.set_property("foreground-rgba", Gdk.RGBA(0.5, 0.5, 0.5, 1))
        self.toc.append_column(Gtk.TreeViewColumn("Página", r2, text=2))
        self.toc.get_selection().connect("changed", self._on_toc_selected)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(self.toc)
        self.toc_empty = Gtk.Label(label="Este PDF no tiene tabla de contenidos.", wrap=True, justify=Gtk.Justification.CENTER)
        self.toc_empty.get_style_context().add_class("dim-label")
        self.toc_stack = Gtk.Stack()
        self.toc_stack.add_named(sw, "toc")
        self.toc_stack.add_named(self.toc_empty, "empty")
        self.stack.add_named(self.toc_stack, "toc")

        # resultados de búsqueda
        self.res_store = Gtk.ListStore(str, str, int)
        self.results = Gtk.TreeView(model=self.res_store, headers_visible=True)
        rr = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        c1 = Gtk.TreeViewColumn("Resultado", rr, markup=1)
        c1.set_expand(True)
        self.results.append_column(c1)
        rp = Gtk.CellRendererText(xalign=1.0)
        self.results.append_column(Gtk.TreeViewColumn("Página", rp, text=0))
        self.results.get_selection().connect("changed", self._on_result_selected)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(self.results)
        self.stack.add_named(sw, "results")

        self.btn_thumbs.connect("toggled", self._on_mode)
        self.btn_toc.connect("toggled", self._on_mode)
        self.search.connect("activate", lambda e: self.emit("search", e.get_text()))
        self.search.connect("search-changed", self._on_search_changed)
        self.search.connect("stop-search", lambda e: (e.set_text(""), self.emit("search", "")))

    # -- documento ------------------------------------------------------

    def set_document(self, doc, view, keep_mode=False):
        mode = self.btn_toc.get_active()
        self.doc = doc
        self.view = view
        for child in self.thumbs.get_children():
            self.thumbs.remove(child)
        self.toc_store.clear()
        self.res_store.clear()
        if doc is None:
            return
        self._build_thumbs()
        self._build_toc()
        if keep_mode:
            (self.btn_toc if mode and len(self.toc_store) else self.btn_thumbs).set_active(True)
        elif len(self.toc_store):
            self.btn_toc.set_active(True)
        else:
            self.btn_thumbs.set_active(True)
        self._on_mode(None)

    def _on_mode(self, _btn):
        if self.search.get_text().strip() and self.stack.get_visible_child_name() == "results":
            return
        self.stack.set_visible_child_name("toc" if self.btn_toc.get_active() else "thumbs")

    def show_results(self, on):
        self.stack.set_visible_child_name("results" if on else ("toc" if self.btn_toc.get_active() else "thumbs"))

    def _on_search_changed(self, entry):
        if not entry.get_text().strip():
            self.emit("search", "")

    # -- miniaturas -------------------------------------------------------

    def _build_thumbs(self):
        doc = self.doc
        self._thumbs = []
        for i in range(doc.n_pages):
            w, h = doc.sizes[i]
            tw = THUMB_W
            th = max(int(THUMB_W * h / w), 10) if w > 0 else THUMB_W
            if th > THUMB_W * 1.5:
                th = int(THUMB_W * 1.5)
                tw = max(int(th * w / h), 10)
            img = Gtk.Image()
            img.set_size_request(tw, th)
            frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_top=6, margin_bottom=4)
            holder = Gtk.Box(halign=Gtk.Align.CENTER)
            holder.get_style_context().add_class("frame")
            holder.add(img)
            frame.pack_start(holder, False, False, 0)
            lab = Gtk.Label(label=doc.page_label(i))
            lab.get_style_context().add_class("dim-label")
            frame.pack_start(lab, False, False, 0)
            row = Gtk.ListBoxRow()
            row.add(frame)
            row.page = i
            self.thumbs.add(row)
            self._thumbs.append((img, tw, th))
        self.thumbs.show_all()
        self._thumb_queue = list(range(doc.n_pages))
        if self._thumb_source is None:
            self._thumb_source = GLib.idle_add(self._render_thumbs, priority=GLib.PRIORITY_LOW)

    def _render_thumbs(self):
        if self.doc is None or not self._thumb_queue:
            self._thumb_source = None
            return False
        # primero las cercanas a la página actual
        cur = self.view.current_page if self.view else 0
        self._thumb_queue.sort(key=lambda i: abs(i - cur))
        i = self._thumb_queue.pop(0)
        self._render_thumb(i)
        return True

    def _render_thumb(self, i):
        if i >= len(self._thumbs):
            return
        img, tw, th = self._thumbs[i]
        scale = img.get_scale_factor()
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, tw * scale, th * scale)
        surf.set_device_scale(scale, scale)
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        w, h = self.doc.sizes[i]
        cr.scale(tw / w, th / h)
        self.doc.pages[i].render(cr)
        for note in self.doc.notes_on_page(i):
            try:
                render.draw_note(cr, self.doc, note)
            except Exception:
                pass
        img.set_from_surface(surf)

    def refresh_thumb(self, i):
        if self.doc is not None and 0 <= i < self.doc.n_pages:
            if i not in self._thumb_queue:
                self._thumb_queue.append(i)
            if self._thumb_source is None:
                self._thumb_source = GLib.idle_add(self._render_thumbs, priority=GLib.PRIORITY_LOW)

    def refresh_all_thumbs(self):
        if self.doc is not None:
            self._thumb_queue = list(range(self.doc.n_pages))
            if self._thumb_source is None:
                self._thumb_source = GLib.idle_add(self._render_thumbs, priority=GLib.PRIORITY_LOW)

    def _on_thumb_button(self, lb, event):
        if event.button == 3 and self.doc is not None:
            row = lb.get_row_at_y(int(event.y))
            if row is not None:
                self.emit("page-context", event, row.page)
                return True
        return False

    def _on_thumb_selected(self, lb, row):
        if row is not None and not self._syncing:
            self.emit("go-to-page", row.page, -1)

    def set_current_page(self, page):
        self._syncing = True
        row = self.thumbs.get_row_at_index(page)
        if row is not None:
            self.thumbs.select_row(row)
            # desplazar para que se vea
            alloc = row.get_allocation()
            adj = self.thumb_scroller.get_vadjustment()
            if alloc.y < adj.get_value() or alloc.y + alloc.height > adj.get_value() + adj.get_page_size():
                adj.set_value(max(0, alloc.y - adj.get_page_size() / 3))
        self._select_toc_for_page(page)
        self._syncing = False

    # -- índice -------------------------------------------------------------

    def _build_toc(self):
        self._toc_y = {}
        items = self.doc.outline()
        if not items:
            self.toc_stack.set_visible_child_name("empty")
            return
        self.toc_stack.set_visible_child_name("toc")

        def add(items, parent):
            for title, page, y, children in items:
                label = self.doc.page_label(page) if page >= 0 else ""
                it = self.toc_store.append(parent, [title, page, label])
                self._toc_y[self.toc_store.get_string_from_iter(it)] = y if y is not None else -1.0
                add(children, it)
        add(items, None)
        # desplegar el primer nivel, como Skim
        it = self.toc_store.get_iter_first()
        while it is not None:
            self.toc.expand_row(self.toc_store.get_path(it), False)
            it = self.toc_store.iter_next(it)

    def _on_toc_selected(self, sel):
        if self._syncing:
            return
        model, it = sel.get_selected()
        if it is None:
            return
        page = model[it][1]
        if page >= 0:
            y = getattr(self, "_toc_y", {}).get(model.get_string_from_iter(it), -1.0)
            self.emit("go-to-page", page, y if y is not None else -1.0)

    def _select_toc_for_page(self, page):
        best = None

        def walk(it):
            nonlocal best
            while it is not None:
                p = self.toc_store[it][1]
                if 0 <= p <= page:
                    best = it
                if self.toc.row_expanded(self.toc_store.get_path(it)):
                    walk(self.toc_store.iter_children(it))
                it = self.toc_store.iter_next(it)
        walk(self.toc_store.get_iter_first())
        sel = self.toc.get_selection()
        if best is not None:
            sel.select_iter(best)
        else:
            sel.unselect_all()

    # -- resultados -----------------------------------------------------------

    def clear_results(self):
        self.res_store.clear()

    def add_result(self, page, context, index):
        self.res_store.append([self.doc.page_label(page), context, index])

    def _on_result_selected(self, sel):
        model, it = sel.get_selected()
        if it is not None:
            self.emit("show-hit", model[it][2])


# --------------------------------------------------------------------------


class NotesPane(Gtk.Box):
    """Panel derecho: lista de notas (como el panel de notas de Skim)."""

    __gsignals__ = {
        "note-selected": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "note-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "note-context": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        "snapshot-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "snapshot-remove": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.doc = None
        self._syncing = False
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, margin=6)
        self.btn_notes = _icon_toggle(_draw_notes_icon, "Notas")
        self.btn_snaps = _icon_toggle(_draw_snap_icon, "Capturas", self.btn_notes)
        header.pack_start(_segment([self.btn_notes, self.btn_snaps]), False, False, 0)
        self.btn_notes.connect("toggled", self._on_switch)
        self.search = Gtk.SearchEntry(placeholder_text="Buscar")
        self.search.set_width_chars(8)
        header.pack_start(self.search, True, True, 0)
        self.pack_start(header, False, False, 0)
        self.pack_start(Gtk.Separator(), False, False, 0)

        # icono, texto, página, nota, es_hijo, peso
        self.store = Gtk.TreeStore(GdkPixbuf.Pixbuf, str, str, object, bool, int)
        self.filter = self.store.filter_new()
        self.filter.set_visible_func(self._visible)
        self.tree = Gtk.TreeView(model=self.filter, headers_visible=True, enable_search=False)
        self.tree.set_tooltip_column(1)
        ri = Gtk.CellRendererPixbuf(xpad=2)
        c0 = Gtk.TreeViewColumn("Tipo", ri, pixbuf=0)
        self.tree.append_column(c0)
        rt = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        c1 = Gtk.TreeViewColumn("Nota", rt, text=1, weight=5)
        c1.set_expand(True)
        self.tree.append_column(c1)
        rp = Gtk.CellRendererText(xalign=1.0)
        self.tree.append_column(Gtk.TreeViewColumn("Página", rp, text=2))
        self.tree.get_selection().connect("changed", self._on_selected)
        self.tree.connect("row-activated", self._on_activated)
        self.tree.connect("button-press-event", self._on_button)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(self.tree)
        self.empty = Gtk.Label(label="No hay notas.\n\nUse la barra «Añadir nota»\no la herramienta de nota.",
                               justify=Gtk.Justification.CENTER)
        self.empty.get_style_context().add_class("dim-label")
        self.stack = Gtk.Stack()
        self.stack.add_named(sw, "list")
        self.stack.add_named(self.empty, "empty")
        # capturas
        self.snaps = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.snaps.connect("row-activated", lambda lb, row: self.emit("snapshot-activated", row.snap))
        self.snaps.set_placeholder(self._snap_placeholder())
        ssw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        ssw.add(self.snaps)
        self.outer = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.outer.add_named(self.stack, "notes")
        self.outer.add_named(ssw, "snaps")
        self.pack_start(self.outer, True, True, 0)
        self.outer.show_all()
        self.stack.set_visible_child_name("empty")
        self.search.connect("search-changed", lambda e: self.filter.refilter())

    def _snap_placeholder(self):
        lab = Gtk.Label(label="No hay capturas.\n\nSeleccione una zona con la\nherramienta de selección y use\nHerramientas › Tomar captura.",
                        justify=Gtk.Justification.CENTER)
        lab.get_style_context().add_class("dim-label")
        lab.show()
        return lab

    def _on_switch(self, _b):
        notes = self.btn_notes.get_active()
        self.outer.set_visible_child_name("notes" if notes else "snaps")
        self.search.set_sensitive(notes)

    def show_snapshots(self):
        self.btn_snaps.set_active(True)

    def add_snapshot(self, snap):
        row = Gtk.ListBoxRow()
        row.snap = snap
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin=6)
        img = Gtk.Image.new_from_surface(snap.thumbnail(150, self.get_scale_factor()))
        holder = Gtk.Box(halign=Gtk.Align.CENTER)
        holder.get_style_context().add_class("frame")
        holder.add(img)
        box.pack_start(holder, False, False, 0)
        line = Gtk.Box(spacing=4)
        lab = Gtk.Label(label=f"Página {snap.doc.page_label(snap.page)}", xalign=0)
        lab.get_style_context().add_class("dim-label")
        line.pack_start(lab, True, True, 0)
        rm = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        rm.set_relief(Gtk.ReliefStyle.NONE)
        rm.set_tooltip_text("Eliminar la captura")
        rm.connect("clicked", lambda _b: self.emit("snapshot-remove", snap))
        line.pack_end(rm, False, False, 0)
        box.pack_start(line, False, False, 0)
        row.add(box)
        row.img = img
        row.show_all()
        self.snaps.add(row)

    def remove_snapshot(self, snap):
        for row in self.snaps.get_children():
            if row.snap is snap:
                self.snaps.remove(row)

    def refresh_snapshots(self):
        for row in self.snaps.get_children():
            row.img.set_from_surface(row.snap.thumbnail(150, self.get_scale_factor()))

    def clear_snapshots(self):
        for row in self.snaps.get_children():
            self.snaps.remove(row)

    def _visible(self, model, it, _data):
        q = self.search.get_text().strip().lower()
        if not q:
            return True
        note = model[it][3]
        if note is None:
            return True
        return q in (note.contents + " " + note.text).lower() or q in N.TYPE_NAMES_ES.get(note.type, "").lower()

    def set_document(self, doc):
        self.doc = doc
        self.rebuild()

    def _sorted(self):
        def key(n):
            x, y, w, h = n.bounds
            return (n.page, -(y + h), x)
        return sorted(self.doc.notes, key=key)

    def rebuild(self):
        sel = self.selected()
        self._syncing = True
        self.store.clear()
        self._rows = {}
        if self.doc is not None:
            for note in self._sorted():
                self._append(note)
        self.stack.set_visible_child_name("list" if self.doc and self.doc.notes else "empty")
        self._syncing = False
        if sel is not None:
            self.select(sel)

    def _append(self, note):
        pix = icons.note_pixbuf(note.type, note.color, 18)
        it = self.store.append(None, [pix, note.summary() or N.TYPE_NAMES_ES.get(note.type, note.type),
                                      self.doc.page_label(note.page), note, False, 400])
        if note.type == "Note" and note.text.strip():
            self.store.append(it, [None, " ".join(note.text.split()), "", note, True, 400])
        self._rows[id(note)] = Gtk.TreeRowReference.new(self.store, self.store.get_path(it))

    def update_note(self, note):
        ref = self._rows.get(id(note)) if hasattr(self, "_rows") else None
        if ref is None or not ref.valid():
            self.rebuild()
            return
        it = self.store.get_iter(ref.get_path())
        self.store[it][0] = icons.note_pixbuf(note.type, note.color, 18)
        self.store[it][1] = note.summary() or N.TYPE_NAMES_ES.get(note.type, note.type)
        self.store[it][2] = self.doc.page_label(note.page)
        child = self.store.iter_children(it)
        text = " ".join(note.text.split()) if note.type == "Note" else ""
        if child is not None and not text:
            self.store.remove(child)
        elif child is not None:
            self.store[child][1] = text
        elif text:
            self.store.append(it, [None, text, "", note, True, 400])

    def selected(self):
        model, it = self.tree.get_selection().get_selected()
        return model[it][3] if it is not None else None

    def select(self, note):
        self._syncing = True
        sel = self.tree.get_selection()
        if note is None:
            sel.unselect_all()
        else:
            ref = getattr(self, "_rows", {}).get(id(note))
            if ref is not None and ref.valid():
                ok, fpath = self.filter.convert_child_path_to_path(ref.get_path()), None
                path = self.filter.convert_child_path_to_path(ref.get_path())
                if path is not None:
                    sel.select_path(path)
                    self.tree.scroll_to_cell(path, None, False, 0, 0)
        self._syncing = False

    def _on_selected(self, sel):
        if self._syncing:
            return
        model, it = sel.get_selected()
        if it is not None:
            self.emit("note-selected", model[it][3])

    def _on_activated(self, tree, path, col):
        it = self.filter.get_iter(path)
        self.emit("note-activated", self.filter[it][3])

    def _on_button(self, tree, event):
        if event.button == 3:
            res = tree.get_path_at_pos(int(event.x), int(event.y))
            note = None
            if res is not None:
                path = res[0]
                tree.get_selection().select_path(path)
                note = self.filter[self.filter.get_iter(path)][3]
            self.emit("note-context", event, note)
            return True
        return False
