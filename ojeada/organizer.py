"""Catálogo de páginas (como PDF-Shuffler / PDF Arranger): cuadrícula de
miniaturas para reordenar arrastrando, girar, duplicar, eliminar, cortar,
copiar y pegar páginas, cambiar su tamaño, dividirlas y fusionarlas, añadir
páginas de otros PDF o imágenes (también arrastrándolos desde el gestor de
archivos), exportar como PDF o como imágenes, y deshacer cualquier paso.

Las miniaturas se dibujan en un hilo aparte (catalog_render.ThumbWorker),
empezando por las que están a la vista, y se guardan en caché."""

import os
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango, Poppler  # noqa: E402

from . import catalog_dialogs as dialogs  # noqa: E402
from . import catalog_render as cr  # noqa: E402
from . import pdfedit  # noqa: E402
from .settings import settings  # noqa: E402

THUMB = 160
SIZES = (90, 120, 160, 220, 300, 400)
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif")
IMAGE_PATTERNS = ["*" + e for e in IMAGE_EXT]
SOURCE_COLORS = [(0.95, 0.55, 0.1), (0.2, 0.6, 0.9), (0.55, 0.75, 0.2), (0.8, 0.3, 0.6), (0.5, 0.4, 0.9)]
UNDO_LIMIT = 200


class Organizer(Gtk.Window):
    def __init__(self, parent, doc, on_apply):
        super().__init__(title=f"Catálogo de páginas — {os.path.basename(doc.path)}")
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(max(900, int(parent.get_allocated_width() * 0.9)),
                              max(640, int(parent.get_allocated_height() * 0.9)))
        self.doc = doc
        self.on_apply = on_apply
        self.doc_bytes = doc._source_bytes()
        self.others = {}
        self.colors = {}
        self.clip = []
        self.undo_stack, self.redo_stack = [], []
        self.size = settings["catalog_thumb"] if settings["catalog_thumb"] in SIZES else THUMB
        self.dirty = False
        self._ph_cache = {}
        self._resched_id = None
        self.worker = cr.ThumbWorker(self.doc_bytes, self._on_thumbs, self._stripe)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(root)
        root.pack_start(self._build_toolbar(), False, False, 0)

        self.store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, object)
        self.view = Gtk.IconView(model=self.store)
        # celdas propias: con set_text_column el IconView hace las columnas enormes
        rp = Gtk.CellRendererPixbuf()
        self.view.pack_start(rp, False)
        # la miniatura se toma de la caché al dibujar: al llegar una nueva no se
        # cambia el modelo (eso obligaba al IconView a recolocarlo todo y perdía
        # los clics mientras se generaban las miniaturas)
        self.view.set_cell_data_func(rp, lambda layout, cell, model, it, *_d:
                                     cell.set_property("pixbuf", self._pixbuf(model[it][2])))
        self._rt = Gtk.CellRendererText(xalign=0.5, alignment=Pango.Alignment.CENTER,
                                        wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.view.pack_start(self._rt, False)
        self.view.add_attribute(self._rt, "text", 1)
        self.view.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self.view.set_reorderable(True)
        self.view.set_margin(12)
        self.view.set_column_spacing(14)
        self.view.set_row_spacing(14)
        self.view.set_item_padding(4)
        self.connect("key-press-event", self._on_key)
        self.view.connect("button-press-event", self._on_button)
        self.view.connect("scroll-event", self._on_scroll)
        self.view.connect("selection-changed", lambda _v: self._update_info())
        self.view.connect("item-activated", lambda _v, path: self._preview(path))
        self.view.connect("drag-begin", lambda *_: self._push())
        self.view.connect("drag-end", lambda *_: (self._mark(), self._relabel()))
        # soltar archivos desde Nemo / Nautilus: los arrastres externos los
        # gestionamos nosotros (el IconView solo sabe de sus propias filas)
        tl = self.view.drag_dest_get_target_list() or Gtk.TargetList.new([])
        tl.add_uri_targets(77)
        self.view.drag_dest_set_target_list(tl)
        self.view.connect("drag-motion", self._on_drag_motion)
        self.view.connect("drag-drop", self._on_drag_drop)
        self.view.connect("drag-data-received", self._on_drop)
        # y en el resto de la ventana (barra de herramientas, pie…): al final
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._on_drop_window)
        self.store.connect("row-deleted", lambda *_: self._queue_relabel())
        self._apply_size()
        sw = Gtk.ScrolledWindow()
        sw.add(self.view)
        sw.get_vadjustment().connect("value-changed", lambda *_: self._reschedule())
        root.pack_start(sw, True, True, 0)
        root.pack_start(Gtk.Separator(), False, False, 0)
        root.pack_start(self._build_bottom(), False, False, 0)

        rows = []
        for i in range(doc.n_pages):
            item = {"src": i}
            rows.append([None, "", item])
        for r in rows:
            self.store.append(r)
        self._relabel()
        self._update_undo()
        self.connect("delete-event", lambda *_: not self._confirm_close())
        self.connect("destroy", lambda *_: self.worker.stop())
        self.connect("size-allocate", lambda *_: self._reschedule())
        self.show_all()
        self.view.grab_focus()
        self._reschedule()

    # -- interfaz ----------------------------------------------------------------

    def _btn(self, label, icon, cb, tip):
        b = Gtk.Button(label=label) if label else Gtk.Button()
        b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        b.set_always_show_image(True)
        b.set_tooltip_text(tip)
        b.connect("clicked", lambda _b: cb())
        return b

    @staticmethod
    def _linked(*buttons):
        box = Gtk.Box()
        box.get_style_context().add_class("linked")
        for b in buttons:
            box.pack_start(b, False, False, 0)
        return box

    def _menu_button(self, label, icon, entries, tip):
        mb = Gtk.MenuButton()
        mb.set_tooltip_text(tip)
        ib = Gtk.Box(spacing=4)
        ib.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON), False, False, 0)
        ib.pack_start(Gtk.Label(label=label), False, False, 0)
        ib.pack_start(Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        mb.add(ib)
        menu = Gtk.Menu()
        for lab, cb in entries:
            if lab is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            mi = Gtk.MenuItem(label=lab)
            mi.connect("activate", lambda _m, f=cb: f())
            menu.append(mi)
        menu.show_all()
        mb.set_popup(menu)
        return mb

    def _build_toolbar(self):
        bar = Gtk.Box(spacing=6, margin=8)
        self.b_undo = self._btn("", "edit-undo", self.undo, "Deshacer (Ctrl+Z)")
        self.b_redo = self._btn("", "edit-redo", self.redo, "Rehacer (Ctrl+Mayús+Z)")
        bar.pack_start(self._linked(self.b_undo, self.b_redo), False, False, 0)
        bar.pack_start(self._linked(
            self._btn("", "object-rotate-left", lambda: self.rotate(-90), "Girar a la izquierda (Ctrl+←)"),
            self._btn("", "object-rotate-right", lambda: self.rotate(90), "Girar a la derecha (Ctrl+→)")), False, False, 0)
        bar.pack_start(self._linked(
            self._btn("", "edit-cut", self.cut, "Cortar páginas (Ctrl+X)"),
            self._btn("", "edit-copy", self.copy, "Copiar páginas (Ctrl+C)"),
            self._btn("", "edit-paste", self.paste, "Pegar detrás de la selección (Ctrl+V)")), False, False, 0)
        bar.pack_start(self._btn("", "list-add", self.duplicate, "Duplicar las páginas seleccionadas (Ctrl+D)"),
                       False, False, 0)
        bar.pack_start(self._btn("", "edit-delete", self.delete, "Eliminar las páginas seleccionadas (Supr)"),
                       False, False, 0)
        bar.pack_start(self._menu_button("Añadir", "document-open", [
            ("Páginas de otros PDF…", self.insert_pdf), ("Imágenes como páginas…", self.insert_image),
            ("Página en blanco", self.insert_blank)],
            "Añadir páginas detrás de la selección. También puede arrastrar\n"
            "archivos PDF o imágenes desde el gestor de archivos."), False, False, 0)
        bar.pack_start(self._menu_button("Páginas", "document-page-setup", [
            ("Tamaño de página…", self.page_size), ("Dividir páginas…", self.split_pages),
            ("Fusionar páginas…", self.merge_pages), (None, None),
            ("Invertir el orden", self.reverse), ("Seleccionar las impares", lambda: self.select_odd_even(0)),
            ("Seleccionar las pares", lambda: self.select_odd_even(1))],
            "Tamaño, división y fusión de las páginas seleccionadas"), False, False, 0)
        bar.pack_start(self._menu_button("Exportar", "document-save-as", [
            ("Exportar selección como PDF…", self.extract), ("Exportar como imágenes (PNG/JPG)…", self.export_images),
            (None, None), ("Dividir el documento en varios PDF…", self.split_document)],
            "Guardar páginas en otros archivos"), False, False, 0)
        bar.pack_end(self._linked(self._btn("", "zoom-out", lambda: self.zoom(-1), "Miniaturas más pequeñas (Ctrl+−)"),
                                  self._btn("", "zoom-in", lambda: self.zoom(1), "Miniaturas más grandes (Ctrl+más)")),
                     False, False, 0)
        self.info = Gtk.Label(xalign=1)
        self.info.get_style_context().add_class("dim-label")
        bar.pack_end(self.info, False, False, 6)
        return bar

    def _build_bottom(self):
        hint = Gtk.Label(label="Arrastre las miniaturas para cambiar el orden; suelte aquí archivos PDF o imágenes "
                               "para añadirlos. Mayús/Ctrl para seleccionar varias; clic derecho para más opciones.",
                         xalign=0, margin_start=10, wrap=True)
        hint.get_style_context().add_class("dim-label")
        bottom = Gtk.Box(spacing=8, margin=8)
        bottom.pack_start(hint, True, True, 0)
        cancel = Gtk.Button(label="Cancelar")
        cancel.connect("clicked", lambda _b: self._cancel())
        saveas = Gtk.Button(label="Guardar como…")
        saveas.set_tooltip_text("Guardar el resultado en un PDF nuevo sin tocar el documento abierto (Ctrl+S)")
        saveas.connect("clicked", lambda _b: self.save_as())
        apply = Gtk.Button(label="Aplicar cambios")
        apply.get_style_context().add_class("suggested-action")
        apply.set_tooltip_text("Aplicar al documento abierto (luego Ctrl+S para guardarlo; Ctrl+Z deshace)")
        apply.connect("clicked", lambda _b: self.apply())
        bottom.pack_end(apply, False, False, 0)
        bottom.pack_end(saveas, False, False, 0)
        bottom.pack_end(cancel, False, False, 0)
        return bottom

    # -- tamaños y miniaturas ----------------------------------------------------------

    def _poppler_for(self, path):
        d = self.others.get(path)
        if d is None:
            d = Poppler.Document.new_from_file(Gio.File.new_for_path(path).get_uri(), None)
            self.others[path] = d
        return d

    def _base_sizes(self, item):
        if item.get("src") is not None:
            return self.doc.sizes[item["src"]]
        if item.get("file"):
            return self._poppler_for(item["file"]).get_page(item.get("fpage", 0)).get_size()
        _f, w, h = GdkPixbuf.Pixbuf.get_file_info(item["image"])
        return (w or 400) * 72 / cr.IMAGE_DPI, (h or 400) * 72 / cr.IMAGE_DPI

    def vsize(self, item):
        return cr.visual_size(item, self._base_sizes)

    def _stripe(self, item):
        f = item.get("file") or item.get("image")
        return self.colors.get(f) if f else None

    def _note_colors(self, item):
        for sub in item.get("merge", ()):
            self._note_colors(sub)
        f = item.get("file") or item.get("image")
        if f and f not in self.colors:
            self.colors[f] = SOURCE_COLORS[len(self.colors) % len(SOURCE_COLORS)]

    def _pixbuf(self, item):
        pix = self.worker.get((cr.item_key(item), self.size))
        if pix is not None:
            return pix
        w, h = self.vsize(item)
        stripe = self._stripe(item)
        k = (round(w), round(h), self.size, stripe)
        ph = self._ph_cache.get(k)
        if ph is None:
            ph = cr.placeholder(w, h, self.size, stripe)
            self._ph_cache[k] = ph
        return ph

    def _apply_size(self):
        self._rt.set_property("wrap-width", self.size + 12)
        self.view.set_item_width(self.size + 24)

    def zoom(self, step):
        k = SIZES.index(self.size) if self.size in SIZES else 2
        k = max(0, min(len(SIZES) - 1, k + step))
        if SIZES[k] == self.size:
            return
        self.size = SIZES[k]
        settings["catalog_thumb"] = self.size
        self._apply_size()
        self._reschedule()

    def _reschedule(self):
        if self._resched_id is None:
            self._resched_id = GLib.timeout_add(60, self._do_reschedule)

    def _do_reschedule(self):
        self._resched_id = None
        n = len(self.store)
        if not n:
            return False
        vis = [x for x in (self.view.get_visible_range() or ()) if isinstance(x, Gtk.TreePath)]
        a, b = (vis[0].get_indices()[0], vis[1].get_indices()[0]) if len(vis) == 2 else (0, min(n - 1, 30))
        span = b - a + 1
        order = list(range(a, b + 1)) + list(range(b + 1, min(n, b + 1 + 2 * span))) + \
            list(range(max(0, a - span), a)) + list(range(min(n, b + 1 + 2 * span), n)) + list(range(0, max(0, a - span)))
        jobs = []
        for k in order:
            item = self.store[k][2]
            jobs.append(((cr.item_key(item), self.size), item, self.size))
        self.worker.schedule(jobs)
        return False

    def _on_thumbs(self, results):
        self.view.queue_draw()

    # -- etiquetas e información --------------------------------------------------------

    def _label(self, n, item):
        if item.get("merge"):
            txt = f"{n}  · fusión de {len(item['merge'])}"
        elif item.get("src") is not None:
            orig = self.doc.page_label(item["src"])
            txt = f"{n}" + (f"  (era {orig})" if str(n) != orig else "")
        elif item.get("file"):
            txt = f"{n}  · {os.path.basename(item['file'])} p. {item.get('fpage', 0) + 1}"
        elif item.get("image"):
            txt = f"{n}  · {os.path.basename(item['image'])}"
        else:
            txt = f"{n}  · en blanco"
        if item.get("crop"):
            txt += "  ✂"
        if item.get("resize"):
            rz = item["resize"]
            txt += f"  ⤢{rz['scale'] * 100:g} %" if "scale" in rz else "  ⤢"
        if item.get("rotate"):
            txt += f"  ↻{item['rotate']}°"
        return txt

    def _queue_relabel(self):
        if not getattr(self, "_relabel_id", None):
            self._relabel_id = GLib.idle_add(self._relabel)

    def _relabel(self):
        self._relabel_id = None
        for n, row in enumerate(self.store, 1):
            txt = self._label(n, row[2])
            if row[1] != txt:
                row[1] = txt
        self._update_info()
        return False

    def _update_info(self):
        sel = len(self.view.get_selected_items())
        n = len(self.store)
        self.info.set_text(f"{n} páginas" + (f" · {sel} seleccionadas" if sel else ""))

    def _flash(self, text):
        self.info.set_text(text)

    # -- deshacer ----------------------------------------------------------------------------

    def _snapshot(self):
        return [cr.clean(r[2]) for r in self.store]

    def _push(self):
        self.undo_stack.append(self._snapshot())
        del self.undo_stack[:-UNDO_LIMIT]
        self.redo_stack.clear()
        self._update_undo()

    def _mark(self):
        self.dirty = True
        self._update_undo()

    def _update_undo(self):
        self.b_undo.set_sensitive(bool(self.undo_stack))
        self.b_redo.set_sensitive(bool(self.redo_stack))

    def _restore(self, state, select=None):
        self.store.clear()
        for item in state:
            item = cr.clean(item)
            self.store.append([None, "", item])
        if select:
            for k in select:
                if 0 <= k < len(self.store):
                    self.view.select_path(Gtk.TreePath.new_from_indices([k]))
        self.dirty = True
        self._relabel()
        self._update_undo()
        self._reschedule()

    def _sel_indices(self):
        return sorted(p.get_indices()[0] for p in self.view.get_selected_items())

    def undo(self):
        cur = self._snapshot()
        while self.undo_stack:
            state = self.undo_stack.pop()
            if state != cur:
                self.redo_stack.append(cur)
                self._restore(state)
                self._flash("Deshecho")
                return
        self._update_undo()

    def redo(self):
        cur = self._snapshot()
        while self.redo_stack:
            state = self.redo_stack.pop()
            if state != cur:
                self.undo_stack.append(cur)
                self._restore(state)
                self._flash("Rehecho")
                return
        self._update_undo()

    # -- selección e inserción ---------------------------------------------------------------

    def _selected_rows(self):
        return [self.store.get_iter(Gtk.TreePath.new_from_indices([k])) for k in self._sel_indices()]

    def _targets(self):
        """Filas seleccionadas o, si no hay ninguna, todas."""
        rows = self._selected_rows()
        return rows if rows else [r.iter for r in self.store]

    def _insert_pos(self):
        sel = self._sel_indices()
        return sel[-1] + 1 if sel else len(self.store)

    def _add(self, items, pos, push=True):
        if not items:
            return
        if push:
            self._push()
        self.view.unselect_all()
        for k, item in enumerate(items):
            item = cr.clean(item)
            self._note_colors(item)
            self.store.insert(pos + k, [None, "", item])
        for k in range(len(items)):
            self.view.select_path(Gtk.TreePath.new_from_indices([pos + k]))
        self.view.scroll_to_path(Gtk.TreePath.new_from_indices([pos]), False, 0, 0)
        self._mark()
        self._relabel()
        self._reschedule()

    def _replace(self, it, item):
        item = cr.clean(item)
        self.store[it][2] = item

    # -- acciones básicas ---------------------------------------------------------------------

    def rotate(self, delta):
        rows = self._selected_rows()
        if not rows:
            return
        self._push()
        for it in rows:
            item = cr.clean(self.store[it][2])
            item["rotate"] = (int(item.get("rotate", 0) or 0) + delta) % 360
            if not item["rotate"]:
                del item["rotate"]
            self._replace(it, item)
        self._mark()
        self._relabel()
        self._reschedule()

    def duplicate(self):
        rows = self._selected_rows()
        if rows:
            self._add([self.store[it][2] for it in rows], self._insert_pos())

    def delete(self):
        rows = self._selected_rows()
        if not rows:
            return
        if len(rows) >= len(self.store):
            self._msg("No se pueden eliminar todas las páginas.")
            return
        self._push()
        first = self.store.get_path(rows[0]).get_indices()[0]
        for it in reversed(rows):
            self.store.remove(it)
        if len(self.store):
            self.view.select_path(Gtk.TreePath.new_from_indices([min(first, len(self.store) - 1)]))
        self._mark()
        self._relabel()
        self._reschedule()
        self._flash(f"{len(rows)} páginas eliminadas · Ctrl+Z para deshacer")

    def copy(self):
        rows = self._selected_rows()
        if rows:
            self.clip = [cr.clean(self.store[it][2]) for it in rows]
            self._flash(f"{len(self.clip)} páginas copiadas")

    def cut(self):
        rows = self._selected_rows()
        if not rows:
            return
        if len(rows) >= len(self.store):
            self._msg("No se pueden cortar todas las páginas.")
            return
        self.copy()
        self._push()
        for it in reversed(rows):
            self.store.remove(it)
        self._mark()
        self._relabel()
        self._reschedule()

    def paste(self):
        if self.clip:
            self._add([dict(c) for c in self.clip], self._insert_pos())

    def reverse(self):
        idx = self._sel_indices()
        if len(idx) < 2:
            idx = list(range(len(self.store)))
        self._push()
        items = [self.store[k][2] for k in idx]
        for k, item in zip(idx, reversed(items)):
            self.store[k][2] = item
        self._mark()
        self._relabel()

    def select_odd_even(self, parity):
        self.view.unselect_all()
        for k in range(parity, len(self.store), 2):
            self.view.select_path(Gtk.TreePath.new_from_indices([k]))

    def insert_blank(self):
        sel = self._sel_indices()
        size = self.vsize(self.store[sel[-1]][2]) if sel else (595.28, 841.89)
        self._add([{"blank": tuple(size)}], self._insert_pos())

    def _choose(self, title, patterns, name):
        dlg = Gtk.FileChooserNative.new(title, self, Gtk.FileChooserAction.OPEN, "_Abrir", "_Cancelar")
        dlg.set_select_multiple(True)
        f = Gtk.FileFilter()
        f.set_name(name)
        for p in patterns:
            f.add_pattern(p)
            f.add_pattern(p.upper())
        dlg.add_filter(f)
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        return dlg.get_filenames() if dlg.run() == Gtk.ResponseType.ACCEPT else []

    def _items_from_files(self, paths):
        items, bad = [], []
        for path in paths:
            low = path.lower()
            try:
                if low.endswith(".pdf"):
                    d = self._poppler_for(path)
                    items += [{"file": path, "fpage": k} for k in range(d.get_n_pages())]
                elif low.endswith(IMAGE_EXT):
                    if GdkPixbuf.Pixbuf.get_file_info(path)[0] is None:
                        raise ValueError
                    items.append({"image": path})
                else:
                    bad.append(path)
            except (GLib.Error, ValueError):
                bad.append(path)
        if bad:
            self._msg("No se pudieron añadir:\n" + "\n".join(os.path.basename(b) for b in bad))
        return items

    def insert_pdf(self):
        paths = self._choose("Añadir páginas de otros PDF", ["*.pdf"], "Documentos PDF")
        if paths:
            self._add(self._items_from_files(paths), self._insert_pos())

    def insert_image(self):
        paths = self._choose("Añadir imágenes como páginas", IMAGE_PATTERNS, "Imágenes")
        if paths:
            self._add(self._items_from_files(paths), self._insert_pos())

    _URI_ATOM = Gdk.Atom.intern("text/uri-list", False)

    def _external(self, context):
        """¿Es un arrastre de archivos desde fuera (no de nuestras miniaturas)?"""
        if Gtk.drag_get_source_widget(context) is self.view:
            return False
        return any(t.name() == "text/uri-list" for t in context.list_targets())

    def _drop_position(self, x, y):
        """Posición de inserción y marca visual para soltar en (x, y)."""
        n = len(self.store)
        hit = self.view.get_dest_item_at_pos(x, y)
        hit = hit if isinstance(hit, tuple) else (hit,)
        path = next((h for h in hit if isinstance(h, Gtk.TreePath)), None)
        where = next((h for h in hit if isinstance(h, Gtk.IconViewDropPosition)), Gtk.IconViewDropPosition.DROP_INTO)
        if path is not None:
            k = path.get_indices()[0]
            if where in (Gtk.IconViewDropPosition.DROP_RIGHT, Gtk.IconViewDropPosition.DROP_BELOW):
                return k + 1, path, where
            if where == Gtk.IconViewDropPosition.DROP_INTO:
                # en mitad de una miniatura: delante si está en su mitad izquierda
                r = self.view.get_cell_rect(path, None)[1]
                bx, by = self.view.convert_widget_to_bin_window_coords(x, y)
                if bx < r.x + r.width / 2:
                    return k, path, Gtk.IconViewDropPosition.DROP_LEFT
                return k + 1, path, Gtk.IconViewDropPosition.DROP_RIGHT
            return k, path, where
        if n:
            last = Gtk.TreePath.new_from_indices([n - 1])
            return n, last, Gtk.IconViewDropPosition.DROP_RIGHT
        return 0, None, Gtk.IconViewDropPosition.DROP_LEFT

    def _on_drag_motion(self, view, context, x, y, time):
        if not self._external(context):
            return False                      # reordenar miniaturas: lo hace el IconView
        _pos, path, where = self._drop_position(x, y)
        view.set_drag_dest_item(path, where)
        Gdk.drag_status(context, Gdk.DragAction.COPY, time)
        return True

    def _on_drag_drop(self, view, context, x, y, time):
        if not self._external(context):
            return False
        self._drop_at = self._drop_position(x, y)[0]
        view.drag_get_data(context, self._URI_ATOM, time)
        return True

    def _paths_from_uris(self, uris):
        paths = []
        for u in uris or ():
            try:
                p = GLib.filename_from_uri(u)[0]
            except GLib.Error:
                continue
            if os.path.isdir(p):
                paths += sorted(os.path.join(p, f) for f in os.listdir(p)
                                if f.lower().endswith((".pdf",) + IMAGE_EXT))
            else:
                paths.append(p)
        return paths

    def _on_drop(self, view, context, x, y, data, info, time):
        uris = data.get_uris() if data is not None else None
        if not uris or not self._external(context):
            return  # arrastre interno de miniaturas: lo gestiona el IconView
        GObject.signal_stop_emission_by_name(view, "drag-data-received")
        view.set_drag_dest_item(None, Gtk.IconViewDropPosition.DROP_LEFT)
        pos = getattr(self, "_drop_at", None)
        if pos is None:
            pos = self._drop_position(x, y)[0]
        self._drop_at = None
        paths = self._paths_from_uris(uris)
        Gtk.drag_finish(context, bool(paths), False, time)
        GLib.idle_add(self._add_dropped, paths, min(pos, len(self.store)))

    def _on_drop_window(self, win, context, x, y, data, info, time):
        uris = data.get_uris() if data is not None else None
        paths = self._paths_from_uris(uris) if uris else []
        Gtk.drag_finish(context, bool(paths), False, time)
        if paths:
            GLib.idle_add(self._add_dropped, paths, len(self.store))

    def _add_dropped(self, paths, pos):
        # fuera del arrastre: aquí ya se pueden mostrar avisos sin bloquear nada
        items = self._items_from_files(paths)
        if not items:
            return False
        self._add(items, pos)
        files = {i.get("file") or i.get("image") for i in items}
        self._flash(f"Añadidas {len(items)} páginas de {len(files)} archivo{'s' if len(files) != 1 else ''}"
                    " · Ctrl+Z para deshacer")
        self.present()
        return False

    # -- tamaño, división y fusión ---------------------------------------------------------

    def page_size(self):
        rows = self._targets()
        w, h = self.vsize(self.store[rows[0]][2])
        res = dialogs.page_size(self, w, h)
        if not res:
            return
        self._push()
        for it in rows:
            item = cr.clean(self.store[it][2])
            old = item.get("resize")
            if "scale" in res:
                f = res["scale"]
                if old and "scale" not in old:
                    item["resize"] = {"w": old["w"] * f, "h": old["h"] * f, "mode": old.get("mode", "scale")}
                else:
                    sc = (old or {}).get("scale", 1.0) * f
                    item["resize"] = {"scale": sc}
                    if abs(sc - 1) < 1e-6:
                        del item["resize"]
            else:
                rw, rh = res["w"], res["h"]
                if int(item.get("rotate", 0) or 0) % 180:
                    rw, rh = rh, rw          # el tamaño se aplica antes del giro
                item["resize"] = {"w": rw, "h": rh, "mode": res["mode"]}
            self._replace(it, item)
        self._mark()
        self._relabel()
        self._reschedule()
        self._flash(f"Tamaño cambiado en {len(rows)} páginas · Ctrl+Z para deshacer")

    def _wrap(self, item):
        """Convierte un elemento en una página base (fusión de uno solo) para poder
        recortarlo después de haberle cambiado el tamaño."""
        w, h = self.vsize(item)
        return {"merge": [cr.clean(item)], "cols": 1, "rows": 1, "margin": 0, "cell": (w, h)}

    def split_pages(self):
        rows = self._targets()
        res = dialogs.split_pages(self)
        if not res:
            return
        cols, rws = res
        self._push()
        positions = [self.store.get_path(it).get_indices()[0] for it in rows]
        for pos in reversed(positions):
            item = cr.clean(self.store[pos][2])
            if item.get("resize"):
                item = self._wrap(item)
            rot = int(item.get("rotate", 0) or 0) % 360
            pieces = []
            for v0, v1 in rws:
                for u0, u1 in cols:
                    piece = cr.clean(item)
                    pre = cr.unrotate_frac((u0, v0, u1, v1), rot)
                    piece["crop"] = cr.compose_crop(item.get("crop"), pre)
                    pieces.append(piece)
            self.store.remove(self.store.get_iter(Gtk.TreePath.new_from_indices([pos])))
            for k, piece in enumerate(pieces):
                self.store.insert(pos + k, [None, "", piece])
        self.view.unselect_all()
        self._mark()
        self._relabel()
        self._reschedule()
        self._flash(f"{len(rows)} páginas divididas en {len(cols) * len(rws)} partes · Ctrl+Z para deshacer")

    def merge_pages(self):
        rows = self._selected_rows()
        if len(rows) < 2:
            self._msg("Seleccione al menos dos páginas para fusionarlas.\n"
                      "(Ctrl+A selecciona todas.)")
            return
        items = [cr.clean(self.store[it][2]) for it in rows]
        sizes = [self.vsize(i) for i in items]
        cw, ch = max(s[0] for s in sizes), max(s[1] for s in sizes)
        res = dialogs.merge_pages(self, cw, ch, len(items))
        if not res:
            return
        per = res["cols"] * res["rows"]
        sheets = []
        for k in range(0, len(items), per):
            sheet = dict(res)
            sheet["merge"] = items[k:k + per]
            sheet["cell"] = (cw, ch)
            sheets.append(sheet)
        self._push()
        pos = self.store.get_path(rows[0]).get_indices()[0]
        for it in reversed(rows):
            self.store.remove(it)
        self._add(sheets, pos, push=False)
        self._flash(f"{len(items)} páginas fusionadas en {len(sheets)} · Ctrl+Z para deshacer")

    # -- exportar ------------------------------------------------------------------------------

    def plan(self, rows=None):
        rows = rows if rows is not None else [r.iter for r in self.store]
        return [cr.clean(self.store[it][2]) for it in rows]

    def _save_dialog(self, title, name):
        dlg = Gtk.FileChooserNative.new(title, self, Gtk.FileChooserAction.SAVE, "_Guardar", "_Cancelar")
        dlg.set_do_overwrite_confirmation(True)
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        dlg.set_current_name(name)
        return dlg.get_filename() if dlg.run() == Gtk.ResponseType.ACCEPT else None

    def _write(self, path, plan):
        try:
            data = pdfedit.rebuild(self.doc_bytes, plan)
            with open(path, "wb") as fh:
                fh.write(data)
        except Exception as e:
            self._msg(f"No se pudo guardar: {e}")
            return False
        return True

    def extract(self):
        rows = self._selected_rows()
        if not rows:
            self._msg("Seleccione las páginas que quiere exportar.")
            return
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        path = self._save_dialog("Exportar selección", base + " (selección).pdf")
        if path and self._write(path, self.plan(rows)):
            self._flash(f"{len(rows)} páginas guardadas en {os.path.basename(path)}")

    def save_as(self):
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        path = self._save_dialog("Guardar como", base + " (reorganizado).pdf")
        if path and self._write(path, self.plan()):
            self._flash(f"Guardado en {os.path.basename(path)}")

    def export_images(self):
        res = dialogs.export_images(self, len(self.store), self._sel_indices())
        if not res:
            return
        dlg = Gtk.FileChooserNative.new("Carpeta para las imágenes", self, Gtk.FileChooserAction.SELECT_FOLDER,
                                        "_Elegir", "_Cancelar")
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        if dlg.run() != Gtk.ResponseType.ACCEPT:
            return
        folder = dlg.get_filename()
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        digits = max(3, len(str(len(self.store))))
        jobs = []
        for k in res["pages"]:
            name = f"{base}-p{k + 1:0{digits}d}.{res['fmt']}"
            jobs.append((cr.clean(self.store[k][2]), os.path.join(folder, name)))
        self._run_export(jobs, res)

    def _run_export(self, jobs, res):
        d = Gtk.Dialog(title="Exportando imágenes", transient_for=self, modal=True)
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        bar = Gtk.ProgressBar(show_text=True, margin=16)
        bar.set_size_request(360, -1)
        d.get_content_area().pack_start(bar, True, True, 0)
        d.show_all()
        state = {"cancel": False, "done": 0, "error": None}
        scale = res["dpi"] / 72

        def work():
            src = cr.Sources(self.doc_bytes)
            for k, (item, path) in enumerate(jobs):
                if state["cancel"]:
                    break
                try:
                    surf = cr.render_surface(item, src, scale=scale)
                    if res["fmt"] == "png":
                        surf.write_to_png(path)
                    else:
                        from PIL import Image
                        img = Image.frombuffer("RGBA", (surf.get_width(), surf.get_height()), bytes(surf.get_data()),
                                               "raw", "BGRA", surf.get_stride(), 1).convert("RGB")
                        img.save(path, "JPEG", quality=res["quality"], dpi=(res["dpi"], res["dpi"]))
                except Exception as e:  # noqa: BLE001
                    state["error"] = f"{os.path.basename(path)}: {e}"
                    break
                state["done"] = k + 1
                GLib.idle_add(lambda k=k: bar.set_fraction((k + 1) / len(jobs)) or
                              bar.set_text(f"{k + 1} de {len(jobs)}") or False)
            GLib.idle_add(lambda: d.response(Gtk.ResponseType.OK) or False)

        th = threading.Thread(target=work, daemon=True)
        th.start()
        r = d.run()
        if r != Gtk.ResponseType.OK:
            state["cancel"] = True
        d.destroy()
        if state["error"]:
            self._msg("No se pudo exportar " + state["error"])
        else:
            self._flash(f"{state['done']} imágenes guardadas en {os.path.dirname(jobs[0][1])}")

    def split_document(self):
        d = Gtk.Dialog(title="Dividir el documento", transient_for=self, modal=True)
        d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Dividir…", Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(8)
        for side in ("start", "end", "top"):
            getattr(box, f"set_margin_{side}")(14)
        r1 = Gtk.RadioButton.new_with_label(None, "Cada")
        spin = Gtk.SpinButton.new_with_range(1, 9999, 1)
        spin.set_value(1)
        h = Gtk.Box(spacing=6)
        h.pack_start(r1, False, False, 0)
        h.pack_start(spin, False, False, 0)
        h.pack_start(Gtk.Label(label="páginas"), False, False, 0)
        box.pack_start(h, False, False, 0)
        r2 = Gtk.RadioButton.new_with_label_from_widget(r1, "Por intervalos (p. ej. 1-3, 4-10, 11-):")
        entry = Gtk.Entry(placeholder_text="1-3, 4-10, 11-")
        entry.connect("changed", lambda e: r2.set_active(True))
        box.pack_start(r2, False, False, 0)
        box.pack_start(entry, False, False, 0)
        d.show_all()
        resp = d.run()
        every, spec, by_every = int(spin.get_value()), entry.get_text(), r1.get_active()
        d.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        n = len(self.store)
        try:
            if by_every:
                ranges = [(a, min(a + every, n) - 1) for a in range(0, n, every)]
            else:
                ranges = []
                for part in spec.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    a, dash, b = part.partition("-")
                    a = int(a) - 1
                    b = (int(b) - 1 if b.strip() else n - 1) if dash else a
                    if 0 <= a <= b < n:
                        ranges.append((a, b))
            if not ranges:
                raise ValueError
        except ValueError:
            self._msg("Intervalos no válidos.")
            return
        dlg = Gtk.FileChooserNative.new("Carpeta de destino", self, Gtk.FileChooserAction.SELECT_FOLDER,
                                        "_Elegir", "_Cancelar")
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        if dlg.run() != Gtk.ResponseType.ACCEPT:
            return
        base = os.path.join(dlg.get_filename(), os.path.splitext(os.path.basename(self.doc.path))[0])
        try:
            data = pdfedit.rebuild(self.doc_bytes, self.plan())
            paths = pdfedit.split(data, ranges, base)
        except Exception as e:
            self._msg(f"No se pudo dividir: {e}")
            return
        self._flash(f"Creados {len(paths)} archivos ({os.path.basename(paths[0])}…)")

    # -- vista ampliada y menús -------------------------------------------------------------

    def _preview(self, path):
        """Doble clic: ver la página en grande."""
        item = cr.clean(self.store[path][2])
        d = Gtk.Window(title=self.store[path][1], transient_for=self, modal=True)
        d.set_default_size(760, 860)
        surf = cr.render_surface(item, cr.Sources(self.doc_bytes), size=1400)
        area = Gtk.DrawingArea()

        def draw(w, c):
            aw, ah = w.get_allocated_width(), w.get_allocated_height()
            c.set_source_rgb(0.25, 0.25, 0.27)
            c.paint()
            s = min((aw - 20) / surf.get_width(), (ah - 20) / surf.get_height())
            c.translate((aw - surf.get_width() * s) / 2, (ah - surf.get_height() * s) / 2)
            c.scale(s, s)
            c.set_source_surface(surf, 0, 0)
            c.paint()
        area.connect("draw", draw)
        d.add(area)
        d.connect("key-press-event", lambda w, e: (w.destroy(), True)[1])
        d.connect("button-press-event", lambda w, e: (w.destroy(), True)[1])
        d.show_all()

    def _on_button(self, view, event):
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS:
            return self._on_left_click(view, event)
        if event.button != 3:
            return False
        path = view.get_path_at_pos(int(event.x), int(event.y))
        if path is not None and not view.path_is_selected(path):
            view.unselect_all()
            view.select_path(path)
        has = bool(view.get_selected_items())
        menu = Gtk.Menu()
        entries = (("Deshacer", self.undo, "undo"), ("Rehacer", self.redo, "redo"), (None, None, None),
                   ("Girar a la izquierda", lambda: self.rotate(-90), True),
                   ("Girar a la derecha", lambda: self.rotate(90), True), (None, None, None),
                   ("Cortar", self.cut, True), ("Copiar", self.copy, True),
                   ("Pegar detrás", self.paste, "paste"), ("Duplicar", self.duplicate, True),
                   ("Eliminar", self.delete, True), (None, None, None),
                   ("Tamaño de página…", self.page_size, None), ("Dividir páginas…", self.split_pages, None),
                   ("Fusionar páginas…", self.merge_pages, "two"), (None, None, None),
                   ("Exportar selección como PDF…", self.extract, True),
                   ("Exportar como imágenes…", self.export_images, None),
                   ("Invertir el orden", self.reverse, None), (None, None, None),
                   ("Añadir páginas de otros PDF…", self.insert_pdf, None),
                   ("Añadir imágenes como páginas…", self.insert_image, None),
                   ("Añadir página en blanco", self.insert_blank, None), (None, None, None),
                   ("Seleccionar todo", view.select_all, None),
                   ("Seleccionar las impares", lambda: self.select_odd_even(0), None),
                   ("Seleccionar las pares", lambda: self.select_odd_even(1), None))
        for label, cb, need in entries:
            if label is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda _m, f=cb: f())
            ok = {True: has, "undo": bool(self.undo_stack), "redo": bool(self.redo_stack),
                  "paste": bool(self.clip), "two": len(view.get_selected_items()) >= 2}.get(need, True)
            mi.set_sensitive(ok)
            menu.append(mi)
        menu.show_all()
        menu.attach_to_widget(view, None)
        menu.popup_at_pointer(event)
        return True

    # -- selección por orden de páginas (no por rectángulos) -------------------------

    def _on_left_click(self, view, event):
        path = view.get_path_at_pos(int(event.x), int(event.y))
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        if path is None:
            return False
        k = path.get_indices()[0]
        if shift:
            anchor = getattr(self, "_anchor", None)
            if anchor is None or anchor >= len(self.store):
                anchor = k
            self._select_range(anchor, k, keep=bool(ctrl))
            view.set_cursor(path, None, False)
            view.grab_focus()
            return True
        self._anchor = k
        return False

    def _select_range(self, a, b, keep=False):
        if not keep:
            self.view.unselect_all()
        lo, hi = min(a, b), max(a, b)
        for i in range(lo, hi + 1):
            self.view.select_path(Gtk.TreePath.new_from_indices([i]))

    def _columns(self):
        n = len(self.store)
        for k in range(1, n):
            if self.view.get_item_row(Gtk.TreePath.new_from_indices([k])) > 0:
                return k
        return max(n, 1)

    def _key_move(self, keyval, shift):
        """Flechas: mover el cursor; con Mayús, ampliar la selección en orden."""
        n = len(self.store)
        if not n:
            return False
        ok, cur, _cell = self.view.get_cursor()
        k = cur.get_indices()[0] if ok and cur is not None else 0
        cols = self._columns()
        step = {Gdk.KEY_Left: -1, Gdk.KEY_Right: 1, Gdk.KEY_Up: -cols, Gdk.KEY_Down: cols,
                Gdk.KEY_Home: -n, Gdk.KEY_End: n}[keyval]
        j = max(0, min(n - 1, k + step))
        path = Gtk.TreePath.new_from_indices([j])
        if shift:
            if getattr(self, "_anchor", None) is None or self._anchor >= n:
                self._anchor = k
            self._select_range(self._anchor, j)
        else:
            self._anchor = j
            self.view.unselect_all()
            self.view.select_path(path)
        self.view.set_cursor(path, None, False)
        self.view.scroll_to_path(path, False, 0, 0)
        return True

    def _on_scroll(self, view, event):
        if not event.state & Gdk.ModifierType.CONTROL_MASK:
            return False
        ok, dx, dy = event.get_scroll_deltas()
        if event.direction == Gdk.ScrollDirection.UP or (ok and dy < 0):
            self.zoom(1)
        elif event.direction == Gdk.ScrollDirection.DOWN or (ok and dy > 0):
            self.zoom(-1)
        return True

    # -- aplicar y cerrar ---------------------------------------------------------------------

    def apply(self):
        plan = self.plan()
        unchanged = (len(plan) == self.doc.n_pages and
                     all(p.get("src") == k and cr.is_plain(p) and not p.get("rotate") for k, p in enumerate(plan)))
        if not unchanged:
            try:
                self.on_apply(plan)
            except Exception as e:
                self._msg(f"No se pudieron aplicar los cambios: {e}")
                return
        self.dirty = False
        self.destroy()

    def _confirm_close(self):
        if not self.dirty:
            return True
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text="¿Aplicar los cambios al documento?")
        d.format_secondary_text("Si cierra sin aplicar, se perderá la nueva organización de las páginas.")
        d.add_buttons("Descartar", Gtk.ResponseType.NO, "Cancelar", Gtk.ResponseType.CANCEL,
                      "Aplicar", Gtk.ResponseType.YES)
        r = d.run()
        d.destroy()
        if r == Gtk.ResponseType.YES:
            GLib.idle_add(self.apply)
            return False
        return r == Gtk.ResponseType.NO

    def _cancel(self):
        if self._confirm_close():
            self.destroy()

    def _on_key(self, w, event):
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        k = Gdk.keyval_to_lower(event.keyval)
        if k in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            self.delete()
        elif ctrl and k == Gdk.KEY_z:
            self.redo() if shift else self.undo()
        elif ctrl and k == Gdk.KEY_y:
            self.redo()
        elif ctrl and k == Gdk.KEY_Left:
            self.rotate(-90)
        elif ctrl and k == Gdk.KEY_Right:
            self.rotate(90)
        elif ctrl and k == Gdk.KEY_d:
            self.duplicate()
        elif ctrl and k == Gdk.KEY_x:
            self.cut()
        elif ctrl and k == Gdk.KEY_c:
            self.copy()
        elif ctrl and k == Gdk.KEY_v:
            self.paste()
        elif ctrl and k == Gdk.KEY_a:
            self.view.select_all()
        elif ctrl and k == Gdk.KEY_s:
            self.save_as()
        elif ctrl and k in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom(1)
        elif ctrl and k in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom(-1)
        elif k in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Home, Gdk.KEY_End) \
                and not ctrl and self.view.has_focus():
            return self._key_move(k, bool(shift))
        elif k == Gdk.KEY_Escape:
            self._cancel()
        else:
            return False
        return True

    def _msg(self, text):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.CLOSE, text=text)
        d.run()
        d.destroy()
