"""Funciones añadidas en Ojeada 0.2: capturas, marcadores, SyncTeX, recorte,
lectura en voz alta, preferencias, edición de páginas, imágenes y texto del
PDF. Se mezclan en DocumentWindow (FeaturesMixin)."""

import io
import os

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from . import pdfedit, render, speech, synctex  # noqa: E402
from .bookmarks import bookmarks                 # noqa: E402
from .settings import settings                   # noqa: E402
from .snapshots import Snapshot, SnapshotWindow  # noqa: E402

TRANSITIONS = [("none", "Ninguna"), ("fade", "Fundido"), ("push", "Empujar"), ("cover", "Cubrir"),
               ("wipe", "Barrido"), ("zoom", "Zoom")]
FONTS = [("Helvetica", "Helvetica (sin remates)"), ("Times-Roman", "Times (con remates)"),
         ("Courier", "Courier (monoespaciada)"), ("Helvetica-Bold", "Helvetica negrita"),
         ("Times-Bold", "Times negrita")]
IMAGE_PATTERNS = ["*.png", "*.jpg", "*.jpeg", "*.tif", "*.tiff", "*.webp", "*.bmp", "*.gif"]


class FeaturesMixin:
    # ------------------------------------------------------------------
    # acciones y menús

    def _build_feature_actions(self):
        A = self._add
        self.snapshots = []
        self._mark = None
        self._note_clip = None
        self.speaker = speech.Speaker(on_chunk=self._on_speech_chunk, on_done=self._on_speech_done,
                                      rate=settings["speech_rate"])
        # edición
        A("cut", lambda *_: self.cut())
        A("paste", lambda *_: self.paste())
        A("preferences", lambda *_: self.preferences())
        A("export-text", lambda *_: self.export_text())
        # capturas y marcadores
        A("snapshot", lambda *_: self.take_snapshot())
        A("add-bookmark", lambda *_: self.add_bookmark())
        A("edit-bookmarks", lambda *_: self.edit_bookmarks())
        A("open-bookmark", lambda a, p: self.open_bookmark(p.get_int32()), "i")
        A("mark-page", lambda *_: self.mark_page())
        A("goto-mark", lambda *_: self.goto_mark())
        # recorte
        A("crop-all", lambda *_: self.crop(all_pages=True))
        A("crop-page", lambda *_: self.crop(all_pages=False))
        A("autocrop-all", lambda *_: self.autocrop(separate=False))
        A("autocrop-separate", lambda *_: self.autocrop(separate=True))
        A("uncrop", lambda *_: self.uncrop())
        # voz y LaTeX
        A("speak", lambda *_: self.speak())
        A("speak-stop", lambda *_: self.speaker.stop())
        A("synctex-help", lambda *_: self.synctex_help())
        # páginas
        A("organize", lambda *_: self.organize())
        A("insert-blank", lambda *_: self._page_op(lambda: self.doc.insert_blank(self.view.current_page + 1),
                                                   "Página en blanco insertada.", self.view.current_page + 1))
        A("insert-pdf", lambda *_: self.insert_pdf_pages())
        A("insert-image-page", lambda *_: self.insert_image_page())
        A("delete-page", lambda *_: self.delete_current_page())
        A("duplicate-page", lambda *_: self.duplicate_page())
        A("move-page-up", lambda *_: self.move_page(-1))
        A("move-page-down", lambda *_: self.move_page(1))
        A("rotate-page-left", lambda *_: self.rotate_page(-90))
        A("rotate-page-right", lambda *_: self.rotate_page(90))
        A("extract-pages", lambda *_: self.extract_pages())
        # imágenes
        A("image-insert", lambda *_: self.image_insert())
        A("image-save", lambda *_: self.image_save())
        A("image-copy", lambda *_: self.image_copy())
        A("image-replace", lambda *_: self.image_replace())
        A("image-delete", lambda *_: self.image_delete())
        # contenido del PDF
        A("add-text", lambda *_: self.add_permanent_text())
        A("whiteout", lambda *_: self.whiteout())
        A("replace-text", lambda *_: self.replace_text())
        A("redact", lambda *_: self.redact())
        A("flatten-notes", lambda *_: self.flatten_notes())
        A("optimize", lambda *_: self.optimize())

        bookmarks.listeners.append(self._fill_bookmarks)
        self.connect("destroy", lambda *_: (bookmarks.listeners.remove(self._fill_bookmarks)
                                            if self._fill_bookmarks in bookmarks.listeners else None,
                                            self.speaker.stop()))

    def _feature_menus(self):
        """Devuelve (secciones extra de Edición, menú Páginas, menú Marcadores,
        secciones extra de Herramientas, secciones extra de PDF)."""
        edit_extra = [[("Cortar", "win.cut"), ("Copiar", "win.copy"), ("Pegar", "win.paste")],
                      [("Preferencias…", "win.preferences")]]
        pages = Gio.Menu()
        for sec in (
            [("Catálogo de páginas…", "win.organize")],
            [("Insertar página en blanco", "win.insert-blank"), ("Insertar páginas de otro PDF…", "win.insert-pdf"),
             ("Insertar imagen como página…", "win.insert-image-page"), ("Duplicar página", "win.duplicate-page")],
            [("Eliminar página", "win.delete-page"), ("Subir página", "win.move-page-up"),
             ("Bajar página", "win.move-page-down")],
            [("Girar página a la izquierda", "win.rotate-page-left"),
             ("Girar página a la derecha", "win.rotate-page-right")],
            [("Recortar todas a la selección", "win.crop-all"), ("Recortar esta página a la selección", "win.crop-page"),
             ("Recorte automático (igual para todas)", "win.autocrop-all"),
             ("Recorte automático (cada página)", "win.autocrop-separate"), ("Quitar el recorte", "win.uncrop")],
            [("Extraer páginas…", "win.extract-pages")],
        ):
            s = Gio.Menu()
            for label, action in sec:
                s.append(label, action)
            pages.append_section(None, s)

        contenido = Gio.Menu()
        for sec in (
            [("Añadir texto a la página…", "win.add-text"), ("Sustituir el texto seleccionado…", "win.replace-text"),
             ("Tapar con blanco", "win.whiteout"), ("Censura definitiva…", "win.redact")],
            [("Insertar imagen en la página…", "win.image-insert"), ("Guardar imagen…", "win.image-save"),
             ("Copiar imagen", "win.image-copy"), ("Sustituir imagen…", "win.image-replace"),
             ("Eliminar imagen", "win.image-delete")],
            [("Aplanar las notas en el PDF…", "win.flatten-notes"), ("Reducir tamaño del archivo…", "win.optimize")],
        ):
            s = Gio.Menu()
            for label, action in sec:
                s.append(label, action)
            contenido.append_section(None, s)

        marks = Gio.Menu()
        s = Gio.Menu()
        s.append("Añadir a marcadores", "win.add-bookmark")
        s.append("Editar marcadores…", "win.edit-bookmarks")
        marks.append_section(None, s)
        s = Gio.Menu()
        s.append("Marcar esta página", "win.mark-page")
        s.append("Ir a la página marcada", "win.goto-mark")
        marks.append_section(None, s)
        self._bookmark_section = Gio.Menu()
        marks.append_section(None, self._bookmark_section)
        self._fill_bookmarks()

        tools_extra = [[("Tomar captura", "win.snapshot")],
                       [("Leer en voz alta", "win.speak"), ("Parar la lectura", "win.speak-stop")],
                       [("Sincronización con LaTeX…", "win.synctex-help"), ("Exportar texto…", "win.export-text")]]
        return edit_extra, pages, contenido, marks, tools_extra

    def _fill_bookmarks(self):
        m = getattr(self, "_bookmark_section", None)
        if m is None:
            return
        m.remove_all()
        for k, b in enumerate(bookmarks.items[:40]):
            item = Gio.MenuItem.new(b["label"].replace("_", "__"), None)
            item.set_action_and_target_value("win.open-bookmark", GLib.Variant.new_int32(k))
            m.append_item(item)

    def _sync_features(self):
        has = self.doc is not None
        v = self.view
        for name in ("snapshot", "add-bookmark", "mark-page", "crop-all", "crop-page", "autocrop-all",
                     "autocrop-separate", "uncrop", "speak", "organize", "insert-blank", "insert-pdf",
                     "insert-image-page", "delete-page", "duplicate-page", "move-page-up", "move-page-down",
                     "rotate-page-left", "rotate-page-right", "extract-pages", "image-insert", "add-text",
                     "flatten-notes", "optimize", "export-text", "paste", "synctex-help"):
            self._enable(name, has)
        self._enable("goto-mark", has and self._mark is not None and self._mark[0] == self.doc.path)
        self._enable("speak-stop", self.speaker.speaking)
        img = has and v.selected_image is not None
        for name in ("image-save", "image-copy", "image-replace", "image-delete"):
            self._enable(name, img)
        self._enable("crop-all", has and v.area is not None)
        self._enable("crop-page", has and v.area is not None)
        self._enable("whiteout", has and (v.area is not None or bool(v.selection)))
        self._enable("redact", has and (v.area is not None or bool(v.selection)))
        self._enable("replace-text", has and bool(v.selection))
        self._enable("cut", has and v.selected_note is not None)
        if has:
            self._enable("delete-page", self.doc.n_pages > 1)
            self._enable("move-page-up", v.current_page > 0)
            self._enable("move-page-down", v.current_page < self.doc.n_pages - 1)

    def _connect_feature_signals(self):
        v = self.view
        v.connect("synctex-click", self._on_synctex_click)
        v.connect("image-transform", self._on_image_transform)
        v.connect("image-selected", lambda w: (self._sync_ui(), self._image_status()))
        self.notes_pane.connect("snapshot-activated", lambda w, s: self._snap_goto(s, open_window=True))
        self.notes_pane.connect("snapshot-remove", lambda w, s: self.remove_snapshot(s))

    def _apply_view_prefs(self):
        self.view.transition = settings["transition"]
        self.view.transition_duration = settings["transition_duration"]

    # ------------------------------------------------------------------
    # utilidades

    def _choose_file(self, title, patterns, name, save=False, current_name=None):
        dlg = Gtk.FileChooserNative.new(title, self, Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN,
                                        "_Guardar" if save else "_Abrir", "_Cancelar")
        if patterns:
            f = Gtk.FileFilter()
            f.set_name(name)
            for p in patterns:
                f.add_pattern(p)
            dlg.add_filter(f)
        if save:
            dlg.set_do_overwrite_confirmation(True)
            if current_name:
                dlg.set_current_name(current_name)
        if self.doc is not None:
            dlg.set_current_folder(os.path.dirname(self.doc.path))
        return dlg.get_filename() if dlg.run() == Gtk.ResponseType.ACCEPT else None

    def _try(self, what, func, *args):
        try:
            return func(*args)
        except Exception as e:
            self.error(f"No se pudo {what}.", str(e))
            return None

    def _page_op(self, func, msg, goto=None):
        if self.doc is None:
            return
        r = self._try("modificar el documento", func)
        if r is False:
            return
        if goto is not None:
            GLib.idle_add(lambda: self.view.go_to_page(min(goto, self.doc.n_pages - 1)) and False)
        self.flash(msg + " Guarde (Ctrl+S) para escribir el PDF; Ctrl+Z deshace.")

    def _target_boxes(self):
        """Cajas Poppler (página, [rects]) del área seleccionada o de la selección de texto."""
        v = self.view
        if v.area is not None:
            page, x, y, w, h = v.area
            return page, [(x, y, w, h)]
        if v.selection:
            page, lines = v.selection_quads()
            if page is not None and lines:
                return page, [(x - 0.5, y - 0.5, w + 1, h + 1) for x, y, w, h in lines]
        return None, []

    # ------------------------------------------------------------------
    # documento recargado (páginas cambiadas)

    def _on_reloaded(self):
        self.view.reload_document()
        self.contents.set_document(self.doc, self.view, keep_mode=True)
        self.notes_pane.rebuild()
        for snap in list(self.snapshots):
            if snap.page >= self.doc.n_pages:
                self.remove_snapshot(snap)
            elif snap.window is not None:
                snap.window.refresh()
        self.notes_pane.refresh_snapshots()

    # ------------------------------------------------------------------
    # cortar, copiar y pegar

    def copy_note(self, note):
        self._note_clip = note.copy()
        clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clip.set_text((note.contents + ("\n\n" + note.text if note.text else "")).strip() or note.type, -1)
        self._clip_marker = clip.wait_for_text()

    def cut(self):
        ed = self._focused_editable()
        if ed is not None:
            ed.emit("cut-clipboard")
            return
        n = self.view.selected_note
        if n is None:
            return
        self.copy_note(n)
        self.view.select_note(None)
        self.doc.remove_note(n)
        self.flash("Nota cortada. Ctrl+V la pega en la página actual.")

    def paste(self):
        ed = self._focused_editable()
        if ed is not None:
            ed.emit("paste-clipboard")
            return
        if self.doc is None:
            return
        clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        page = self.view.current_page
        text = clip.wait_for_text()
        if self._note_clip is not None and text is not None and text == getattr(self, "_clip_marker", None):
            n = self._note_clip.copy()
            x, y, w, h = n.bounds
            pw, ph = self.doc.sizes[page]
            if n.page == page:
                x, y = x + 12, y - 12
            n.page = page
            n.bounds = (max(0, min(x, pw - w)), max(0, min(y, ph - h)), w, h)
            self.doc.add_note(n)
            self.view.select_note(n, scroll=True)
            self._note_clip = n.copy()
            return
        if clip.wait_is_image_available():
            pix = clip.wait_for_image()
            if pix is not None:
                tmp = os.path.join(GLib.get_tmp_dir(), f"ojeada-pegado-{os.getpid()}.png")
                pix.savev(tmp, "png", [], [])
                self._place_image_file(tmp, page)
                return
        if text:
            pw, ph = self.doc.sizes[page]
            w = min(260, pw * 0.6)
            lines = max(1, min(12, text.count("\n") + 1 + len(text) // 45))
            h = 16 * lines + 8
            sk = self.doc.rect_from_poppler(page, ((pw - w) / 2, ph * 0.25, w, h))
            note = self.doc.new_note("FreeText", page, sk)
            note.contents = text
            self.doc.add_note(note)
            self.view.select_note(note, scroll=True)
            self.flash("Texto pegado como nota de texto.")

    # ------------------------------------------------------------------
    # exportar texto

    def export_text(self):
        if self.doc is None:
            return
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        path = self._choose_file("Exportar texto", ["*.txt"], "Texto", save=True, current_name=base + ".txt")
        if not path:
            return
        text = pdfedit.document_text(self.doc)
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError as e:
            self.error("No se pudo guardar el texto.", str(e))
            return
        self.flash(f"Texto exportado a {os.path.basename(path)}.")

    # ------------------------------------------------------------------
    # capturas

    def take_snapshot(self):
        if self.doc is None:
            return
        v = self.view
        if v.area is not None:
            page, x, y, w, h = v.area
        else:
            page = v.current_page
            pw, ph = self.doc.sizes[page]
            # zona visible de la página actual
            alloc = v.get_allocation()
            pg0, _x0, y0 = v.to_page(alloc.width / 2, 0, clamp=True)
            pg1, _x1, y1 = v.to_page(alloc.width / 2, alloc.height, clamp=True)
            y0 = y0 if pg0 == page else 0
            y1 = y1 if pg1 == page else ph
            x, y, w, h = 0, y0, pw, max(y1 - y0, 40)
        snap = Snapshot(self.doc, page, (x, y, max(w, 10), max(h, 10)))
        self._add_snapshot(snap, open_window=True)
        v.clear_selection()
        self.flash("Captura creada. Está en el panel de notas › Capturas.")

    def _add_snapshot(self, snap, open_window=False, size=None):
        self.snapshots.append(snap)
        self.notes_pane.add_snapshot(snap)
        if open_window:
            snap.window = SnapshotWindow(self, snap, lambda s: self._snap_goto(s), size)
            snap.window.show()

    def _snap_goto(self, snap, open_window=False):
        if open_window:
            if snap.window is None:
                snap.window = SnapshotWindow(self, snap, lambda s: self._snap_goto(s))
            snap.window.present()
            return
        x, y, w, h = snap.rect
        self.view.go_to_page(snap.page, y_pts=y, x_pts=x)
        self.present()

    def remove_snapshot(self, snap):
        if snap in self.snapshots:
            self.snapshots.remove(snap)
        if snap.window is not None:
            snap.window.destroy()
            snap.window = None
        self.notes_pane.remove_snapshot(snap)

    def _clear_snapshots(self):
        for s in list(self.snapshots):
            self.remove_snapshot(s)

    def _snapshots_state(self):
        return [s.to_state() for s in self.snapshots] if settings["remember_snapshots"] else []

    def _restore_snapshots(self, states):
        for st in states or []:
            try:
                p = int(st["page"])
                if 0 <= p < self.doc.n_pages:
                    snap = Snapshot(self.doc, p, tuple(st["rect"]))
                    self._add_snapshot(snap, open_window=bool(st.get("open")), size=st.get("size"))
            except (KeyError, ValueError, TypeError):
                continue

    # ------------------------------------------------------------------
    # marcadores

    def add_bookmark(self):
        if self.doc is None:
            return
        page = self.view.current_page
        default = f"{self.doc.title} — p. {self.doc.page_label(page)}"
        label = self._ask_text("Añadir a marcadores", "Nombre del marcador:", default)
        if label:
            bookmarks.add(label, self.doc.path, page)
            self.flash("Marcador añadido.")

    def open_bookmark(self, k):
        if not (0 <= k < len(bookmarks.items)):
            return
        b = bookmarks.items[k]
        if not os.path.exists(b["path"]):
            self.error("El documento del marcador ya no existe.", b["path"])
            return
        if self.doc is not None and self.doc.path == b["path"]:
            self.view.go_to_page(b["page"])
            return
        win = self.app.open_path(b["path"], self)
        if win is not None and win.doc is not None:
            GLib.idle_add(lambda: win.view.go_to_page(b["page"]) and False)

    def edit_bookmarks(self):
        d = Gtk.Dialog(title="Marcadores", transient_for=self, modal=True)
        d.add_button("Cerrar", Gtk.ResponseType.CLOSE)
        d.set_default_size(520, 360)
        store = Gtk.ListStore(str, str, int)
        tree = Gtk.TreeView(model=store)
        rt = Gtk.CellRendererText(editable=True)
        rt.connect("edited", lambda r, path, text: bookmarks.rename(int(path), text) or fill())
        c = Gtk.TreeViewColumn("Nombre", rt, text=0)
        c.set_expand(True)
        tree.append_column(c)
        tree.append_column(Gtk.TreeViewColumn("Página", Gtk.CellRendererText(), text=2))
        tree.append_column(Gtk.TreeViewColumn("Archivo", Gtk.CellRendererText(), text=1))

        def fill():
            store.clear()
            for b in bookmarks.items:
                store.append([b["label"], os.path.basename(b["path"]), b["page"] + 1])

        def sel():
            m, it = tree.get_selection().get_selected()
            return m.get_path(it).get_indices()[0] if it else None

        def act(f):
            k = sel()
            if k is not None:
                f(k)
                fill()
        fill()
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.add(tree)
        box = d.get_content_area()
        box.pack_start(sw, True, True, 0)
        bar = Gtk.Box(spacing=6, margin=6)
        for label, f in (("Abrir", lambda k: (self.open_bookmark(k))), ("Subir", lambda k: bookmarks.move(k, -1)),
                         ("Bajar", lambda k: bookmarks.move(k, 1)), ("Eliminar", bookmarks.remove)):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, f=f: act(f))
            bar.pack_start(b, False, False, 0)
        box.pack_start(bar, False, False, 0)
        tree.connect("row-activated", lambda t, p, c: self.open_bookmark(p.get_indices()[0]))
        d.show_all()
        d.run()
        d.destroy()

    def mark_page(self):
        if self.doc is None:
            return
        self._mark = (self.doc.path, self.view.current_page)
        self.flash(f"Página {self.doc.page_label(self.view.current_page)} marcada.")
        self._sync_ui()

    def goto_mark(self):
        if self._mark and self.doc is not None and self._mark[0] == self.doc.path:
            self.view.go_to_page(self._mark[1])

    # ------------------------------------------------------------------
    # SyncTeX

    def _on_synctex_click(self, view, page, x, y):
        if not synctex.available():
            self.error("Falta la orden «synctex».", "Instale TeX Live (paquete texlive-binaries).")
            return
        try:
            r = synctex.inverse(self.doc.path, page, x, y)
        except synctex.SyncTeXError as e:
            self.error("SyncTeX no encontró el código fuente.", str(e))
            return
        if r is None:
            self.flash("SyncTeX no encontró esa posición. ¿Compiló con -synctex=1?")
            return
        path, line = r
        try:
            synctex.open_in_editor(settings["latex_editor"], path, line)
        except synctex.SyncTeXError as e:
            self.error("No se pudo abrir el editor.", str(e))
            return
        self.flash(f"{os.path.basename(path)}, línea {line}")

    def display_line(self, line, tex=None):
        """Sincronización directa (del editor al PDF)."""
        if self.doc is None:
            return
        if tex is None:
            tex = os.path.splitext(self.doc.path)[0] + ".tex"
        try:
            hits = synctex.forward(self.doc.path, tex, line)
        except synctex.SyncTeXError as e:
            self.flash(str(e))
            return
        if not hits:
            self.flash(f"SyncTeX: nada en la línea {line} de {os.path.basename(tex)}.")
            return
        page, rect = hits[0]
        x, y, w, h = rect
        self.view.go_to_page(page, y_pts=max(y - 60, 0))
        for p, r in hits:
            if p == page:
                self.view.flash_rect(p, r)
                break
        self.present()

    def synctex_help(self):
        cmd = settings["latex_editor"]
        self.info_msg("Sincronización con LaTeX (SyncTeX)\n\n"
                      "• Compile con «pdflatex -synctex=1» (latexmk y TeXstudio lo hacen por defecto).\n"
                      "• Del PDF al código: Ctrl+Mayús+clic sobre el PDF. Se abre el editor en la línea.\n"
                      f"  Editor actual: {cmd or '(ninguno)'} — se cambia en Edición › Preferencias.\n"
                      "• Del código al PDF: configure su editor para ejecutar\n"
                      "  ojeada --displayline %line %pdf %file\n"
                      "  (en TeXstudio: Opciones › Compilar › Visor externo).\n"
                      "• Ojeada recarga el PDF solo cuando cambia en disco al recompilar.")

    # ------------------------------------------------------------------
    # recorte

    def crop(self, all_pages):
        v = self.view
        if self.doc is None or v.area is None:
            self.flash("Seleccione antes una zona con la herramienta de selección (Ctrl+4).")
            return
        page, x, y, w, h = v.area
        box = self.doc.crop_rect_to_pdf(page, (x, y, w, h))
        pages = range(self.doc.n_pages) if all_pages else [page]
        self._page_op(lambda: self.doc.set_crop_boxes({i: box for i in pages}), "Páginas recortadas.", page)

    def autocrop(self, separate):
        if self.doc is None:
            return
        boxes = {}
        union = None
        for i in range(self.doc.n_pages):
            r = self.doc.content_bbox(i)
            if r is None:
                continue
            b = self.doc.crop_rect_to_pdf(i, r)
            boxes[i] = b
            if union is None:
                union = list(b)
            else:
                union = [min(union[0], b[0]), min(union[1], b[1]), max(union[2], b[2]), max(union[3], b[3])]
        if not boxes:
            return
        if not separate:
            boxes = {i: union for i in boxes}
        self._page_op(lambda: self.doc.set_crop_boxes(boxes), "Márgenes recortados.")

    def uncrop(self):
        if self.doc is None:
            return
        self._page_op(lambda: self.doc.set_crop_boxes({i: None for i in range(self.doc.n_pages)}),
                      "Recorte eliminado.")

    # ------------------------------------------------------------------
    # lectura en voz alta

    def speak(self):
        if self.doc is None:
            return
        v = self.view
        self.speaker.rate = settings["speech_rate"]
        if v.selection:
            chunks = [(v.selected_text(), None)]
        else:
            chunks = []
            for p in range(v.current_page, self.doc.n_pages):
                text = self.doc.pages[p].get_text() or ""
                buf = ""
                for para in text.replace("-\n", "").split("\n"):
                    buf += para.strip() + " "
                    if para.strip().endswith((".", ":", "?", "!", ";")) and len(buf) > 200:
                        chunks.append((buf, p))
                        buf = ""
                if buf.strip():
                    chunks.append((buf, p))
        it = iter(chunks)
        try:
            self.speaker.start(lambda: next(it, None))
        except RuntimeError as e:
            self.error("No se puede leer en voz alta.", str(e))
            return
        self.flash("Leyendo… (Herramientas › Parar la lectura o Esc)")
        self._sync_ui()

    def _on_speech_chunk(self, page):
        if page is not None and page != self.view.current_page:
            self.view.go_to_page(page, record=False)

    def _on_speech_done(self):
        self._sync_ui()

    # ------------------------------------------------------------------
    # preferencias

    def preferences(self):
        d = Gtk.Dialog(title="Preferencias", transient_for=self, modal=True)
        d.add_button("Cerrar", Gtk.ResponseType.CLOSE)
        grid = Gtk.Grid(column_spacing=12, row_spacing=10, margin=16)
        d.get_content_area().pack_start(grid, True, True, 0)
        row = [0]

        def add(label, widget, hint=None):
            lab = Gtk.Label(label=label, xalign=1)
            grid.attach(lab, 0, row[0], 1, 1)
            grid.attach(widget, 1, row[0], 1, 1)
            row[0] += 1
            if hint:
                h = Gtk.Label(label=hint, xalign=0, wrap=True, max_width_chars=50)
                h.get_style_context().add_class("dim-label")
                grid.attach(h, 1, row[0], 1, 1)
                row[0] += 1

        def section(title):
            lab = Gtk.Label(xalign=0)
            lab.set_markup(f"<b>{title}</b>")
            grid.attach(lab, 0, row[0], 2, 1)
            row[0] += 1

        section("LaTeX (SyncTeX)")
        combo = Gtk.ComboBoxText.new_with_entry()
        for name, cmd in synctex.EDITORS:
            combo.append(cmd, name)
        entry = combo.get_child()
        entry.set_text(settings["latex_editor"])
        entry.set_width_chars(34)
        combo.connect("changed", lambda c: c.get_active_id() and entry.set_text(c.get_active_id()))
        add("Editor:", combo, "%line es la línea y %file el archivo. Ctrl+Mayús+clic en el PDF abre el código.")

        section("Presentación")
        trans = Gtk.ComboBoxText()
        for key, name in TRANSITIONS:
            trans.append(key, name)
        trans.set_active_id(settings["transition"])
        add("Transición:", trans)
        dur = Gtk.SpinButton.new_with_range(0.1, 3.0, 0.1)
        dur.set_value(settings["transition_duration"])
        add("Duración (s):", dur)

        section("Lectura en voz alta")
        rate = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -60, 60, 5)
        rate.set_value(settings["speech_rate"])
        rate.set_hexpand(True)
        eng = speech.engine()
        add("Velocidad:", rate, f"Sintetizador: {speech.engine_name(eng)}")

        section("Documentos")
        snaps = Gtk.CheckButton(label="Recordar las capturas de cada documento")
        snaps.set_active(settings["remember_snapshots"])
        grid.attach(snaps, 1, row[0], 1, 1)
        row[0] += 1
        page = Gtk.CheckButton(label="Volver a la última página leída")
        page.set_active(settings["remember_page"])
        grid.attach(page, 1, row[0], 1, 1)

        d.show_all()
        d.run()
        settings["latex_editor"] = entry.get_text().strip()
        settings["transition"] = trans.get_active_id() or "fade"
        settings["transition_duration"] = round(dur.get_value(), 2)
        settings["speech_rate"] = int(rate.get_value())
        settings["remember_snapshots"] = snaps.get_active()
        settings["remember_page"] = page.get_active()
        settings.save()
        d.destroy()
        for w in self.app.get_windows():
            if hasattr(w, "_apply_view_prefs"):
                w._apply_view_prefs()

    # ------------------------------------------------------------------
    # páginas

    def organize(self):
        if self.doc is None:
            return
        from .organizer import Organizer
        Organizer(self, self.doc, lambda plan: (self.doc.reorganize(plan),
                                                self.flash("Páginas reorganizadas. Guarde (Ctrl+S) para escribir el PDF.")))

    def insert_pdf_pages(self):
        path = self._choose_file("Insertar páginas de otro PDF", ["*.pdf", "*.PDF"], "Documentos PDF")
        if path:
            at = self.view.current_page + 1
            self._page_op(lambda: self.doc.insert_pdf(at, path), f"Insertadas las páginas de {os.path.basename(path)}.", at)

    def insert_image_page(self):
        path = self._choose_file("Insertar imagen como página", IMAGE_PATTERNS, "Imágenes")
        if path:
            at = self.view.current_page + 1
            self._page_op(lambda: self.doc.insert_image_page(at, path), "Imagen insertada como página.", at)

    def delete_current_page(self):
        if self.doc is None or self.doc.n_pages < 2:
            return
        p = self.view.current_page
        n = len(self.doc.notes_on_page(p))
        if n and not self.confirm(f"¿Eliminar la página {self.doc.page_label(p)}?",
                                  f"Tiene {n} notas que también se eliminarán.", "Eliminar"):
            return
        self._page_op(lambda: self.doc.delete_pages([p]), "Página eliminada.", p)

    def duplicate_page(self):
        p = self.view.current_page
        plan = [{"src": i} for i in range(self.doc.n_pages)]
        plan.insert(p + 1, {"src": p})
        self._page_op(lambda: self.doc.reorganize(plan), "Página duplicada.", p + 1)

    def move_page(self, delta):
        p = self.view.current_page
        q = p + delta
        if 0 <= q < self.doc.n_pages:
            self._page_op(lambda: self.doc.move_page(p, q), "Página movida.", q)

    def rotate_page(self, delta):
        p = self.view.current_page
        plan = [{"src": i} for i in range(self.doc.n_pages)]
        plan[p]["rotate"] = delta % 360
        self._page_op(lambda: self.doc.reorganize(plan), "Página girada.", p)

    def extract_pages(self):
        if self.doc is None:
            return
        n = self.doc.n_pages
        spec = self._ask_text("Extraer páginas", f"Páginas que quiere extraer (1-{n}), p. ej. «1-3, 7, 10-»:",
                              str(self.view.current_page + 1))
        if not spec:
            return
        idx = []
        try:
            for part in spec.split(","):
                part = part.strip()
                if not part:
                    continue
                a, dash, b = part.partition("-")
                a = int(a) - 1
                b = (int(b) - 1 if b.strip() else n - 1) if dash else a
                idx += [i for i in range(a, b + 1) if 0 <= i < n]
        except ValueError:
            self.error("Intervalo de páginas no válido.", spec)
            return
        if not idx:
            return
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        path = self._choose_file("Guardar páginas extraídas", ["*.pdf"], "PDF", save=True,
                                 current_name=f"{base} (páginas {spec.replace(' ', '')}).pdf")
        if not path:
            return
        data = self._try("extraer las páginas", pdfedit.rebuild, self.doc._source_bytes(), [{"src": i} for i in idx])
        if data:
            with open(path, "wb") as fh:
                fh.write(data)
            self.flash(f"{len(idx)} páginas guardadas en {os.path.basename(path)}.")

    def _thumb_menu(self, event, page):
        self.view.go_to_page(page)
        menu = Gtk.Menu()
        for label, action in (("Insertar página en blanco después", "win.insert-blank"),
                              ("Insertar páginas de otro PDF…", "win.insert-pdf"),
                              ("Insertar imagen como página…", "win.insert-image-page"),
                              ("Duplicar", "win.duplicate-page"), (None, None),
                              ("Girar a la izquierda", "win.rotate-page-left"),
                              ("Girar a la derecha", "win.rotate-page-right"),
                              ("Subir", "win.move-page-up"), ("Bajar", "win.move-page-down"), (None, None),
                              ("Eliminar página", "win.delete-page"), ("Extraer páginas…", "win.extract-pages"),
                              (None, None), ("Catálogo de páginas…", "win.organize")):
            if label is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            mi = Gtk.MenuItem(label=label)
            mi.set_action_name(action)
            menu.append(mi)
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(event)

    # ------------------------------------------------------------------
    # imágenes

    def _image_status(self):
        si = self.view.selected_image
        if si is not None:
            _page, (name, occ, rect, w, h) = si
            self.flash(f"Imagen {w}×{h} px. Arrástrela o use los tiradores (Mayús: deformar). "
                       "Clic derecho para más opciones.", 8)

    def _on_image_transform(self, view, page, img, new_rect):
        name, occ, rect, w, h = img
        if new_rect is None:
            self._page_op(lambda: self.doc.pdf_edit(pdfedit.remove_image, page, name, occ), "Imagen eliminada.")
            return
        old_box = self.doc.pdf_box_from_poppler(page, rect)
        new_box = self.doc.pdf_box_from_poppler(page, new_rect)
        self._page_op(lambda: self.doc.pdf_edit(pdfedit.transform_image, page, name, occ, old_box, new_box),
                      "Imagen modificada.")
        # volver a seleccionar la imagen en su nueva posición
        cx, cy = new_rect[0] + new_rect[2] / 2, new_rect[1] + new_rect[3] / 2
        img2 = self.doc.image_at(page, cx, cy)
        if img2 is not None:
            self.view.selected_image = (page, img2)
            self.view.queue_draw()
        self._sync_ui()

    def _place_image_file(self, path, page):
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file(path)
        except GLib.Error as e:
            self.error("No se pudo leer la imagen.", e.message)
            return
        pw, ph = self.doc.sizes[page]
        iw, ih = pix.get_width(), pix.get_height()
        s = min(pw * 0.5 / iw, ph * 0.5 / ih, 1.0)
        w, h = iw * s, ih * s
        r = ((pw - w) / 2, (ph - h) / 2, w, h)
        if self.view.area is not None and self.view.area[0] == page:
            _p, ax, ay, aw, ah = self.view.area
            s = min(aw / iw, ah / ih)
            r = (ax + (aw - iw * s) / 2, ay + (ah - ih * s) / 2, iw * s, ih * s)
        box = self.doc.pdf_box_from_poppler(page, r)
        self._page_op(lambda: self.doc.pdf_edit(pdfedit.place_image, page, path, box),
                      "Imagen insertada. Con la herramienta de selección puede moverla y redimensionarla.")
        img = self.doc.image_at(page, r[0] + r[2] / 2, r[1] + r[3] / 2)
        if img is not None:
            self.view.selected_image = (page, img)
            self.view.queue_draw()
        self._sync_ui()

    def image_insert(self):
        path = self._choose_file("Insertar imagen en la página", IMAGE_PATTERNS, "Imágenes")
        if path:
            self._place_image_file(path, self.view.current_page)

    def image_save(self):
        si = self.view.selected_image
        if si is None:
            return
        page, (name, occ, rect, w, h) = si
        data = self._try("extraer la imagen", pdfedit.extract_image, self.doc._source_bytes(), page, name)
        if not data:
            return
        raw, ext = data
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        path = self._choose_file("Guardar imagen", ["*" + ext], "Imagen", save=True,
                                 current_name=f"{base} p{page + 1} {name.strip('/')}{ext}")
        if path:
            with open(path, "wb") as fh:
                fh.write(raw)
            self.flash(f"Imagen guardada: {os.path.basename(path)}")

    def image_copy(self):
        si = self.view.selected_image
        if si is None:
            return
        page, (name, occ, rect, w, h) = si
        im = self._try("leer la imagen", pdfedit.image_as_pil, self.doc._source_bytes(), page, name)
        if im is None:
            return
        buf = io.BytesIO()
        im.save(buf, "PNG")
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(buf.getvalue())
        loader.close()
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_image(loader.get_pixbuf())
        self.flash("Imagen copiada.")

    def image_replace(self):
        si = self.view.selected_image
        if si is None:
            return
        page, (name, occ, rect, w, h) = si
        path = self._choose_file("Sustituir imagen", IMAGE_PATTERNS, "Imágenes")
        if path:
            self._page_op(lambda: self.doc.pdf_edit(pdfedit.replace_image, page, name, path), "Imagen sustituida.")

    def image_delete(self):
        si = self.view.selected_image
        if si is None:
            return
        page, img = si
        self.view.selected_image = None
        self._on_image_transform(self.view, page, img, None)

    def _image_menu(self, event):
        menu = Gtk.Menu()
        for label, action in (("Guardar imagen…", "win.image-save"), ("Copiar imagen", "win.image-copy"),
                              ("Sustituir imagen…", "win.image-replace"), (None, None),
                              ("Eliminar imagen", "win.image-delete")):
            if label is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            mi = Gtk.MenuItem(label=label)
            mi.set_action_name(action)
            menu.append(mi)
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(event)

    # ------------------------------------------------------------------
    # texto y contenido del PDF

    def _text_dialog(self, title, initial="", size=12.0):
        d = Gtk.Dialog(title=title, transient_for=self, modal=True)
        d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Aceptar", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        d.set_default_size(460, 260)
        box = d.get_content_area()
        box.set_spacing(8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(8)
        tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        tv.get_buffer().set_text(initial)
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.IN)
        sw.add(tv)
        box.pack_start(sw, True, True, 0)
        row = Gtk.Box(spacing=8)
        font = Gtk.ComboBoxText()
        for key, name in FONTS:
            font.append(key, name)
        font.set_active_id(settings["pdf_text_font"])
        sp = Gtk.SpinButton.new_with_range(4, 96, 0.5)
        sp.set_value(size)
        col = Gtk.ColorButton.new_with_rgba(Gdk.RGBA(0, 0, 0, 1))
        row.pack_start(font, False, False, 0)
        row.pack_start(Gtk.Label(label="Tamaño:"), False, False, 0)
        row.pack_start(sp, False, False, 0)
        row.pack_start(Gtk.Label(label="Color:"), False, False, 0)
        row.pack_start(col, False, False, 0)
        box.pack_start(row, False, False, 0)
        note = Gtk.Label(label="El texto se escribe en el PDF con una fuente estándar (no es una nota).",
                         xalign=0, wrap=True)
        note.get_style_context().add_class("dim-label")
        box.pack_start(note, False, False, 0)
        d.show_all()
        tv.grab_focus()
        r = d.run()
        b = tv.get_buffer()
        text = b.get_text(b.get_start_iter(), b.get_end_iter(), False)
        rgba = col.get_rgba()
        res = (text, font.get_active_id() or "Helvetica", sp.get_value(), (rgba.red, rgba.green, rgba.blue))
        d.destroy()
        if r != Gtk.ResponseType.OK or not text.strip():
            return None
        settings["pdf_text_font"] = res[1]
        return res

    def add_permanent_text(self):
        if self.doc is None:
            return
        v = self.view
        if v.area is not None:
            page, x, y, w, h = v.area
        else:
            page = v.current_page
            pw, ph = self.doc.sizes[page]
            x, y, w, h = 72, 72, pw - 144, 40
            self.flash("Consejo: seleccione antes una zona (Ctrl+4) para elegir dónde va el texto.")
        res = self._text_dialog("Añadir texto a la página")
        if res is None:
            return
        text, font, size, color = res
        box = self.doc.pdf_box_from_poppler(page, (x, y, w, h))
        self._page_op(lambda: self.doc.pdf_edit(pdfedit.write_text, page, text.split("\n"), box[0] + 1, box[3] - 1,
                                                size, font, color), "Texto añadido al PDF.")

    def whiteout(self):
        page, rects = self._target_boxes()
        if page is None:
            return
        boxes = [self.doc.pdf_box_from_poppler(page, r) for r in rects]
        self._page_op(lambda: self.doc.pdf_edit(pdfedit.cover_boxes, page, boxes, (1, 1, 1)),
                      "Zona tapada. Ojo: el texto de debajo sigue en el archivo; para borrarlo use Censura definitiva.")

    def replace_text(self):
        v = self.view
        if not v.selection:
            return
        old = " ".join(v.selected_text().split())
        page, rects = self._target_boxes()
        if page is None:
            return
        size = max(5.0, min(r[3] for r in rects) * 0.82)
        res = self._text_dialog("Sustituir texto", old, round(size * 2) / 2)
        if res is None:
            return
        text, font, size, color = res
        boxes = [self.doc.pdf_box_from_poppler(page, r) for r in rects]
        x0 = min(b[0] for b in boxes)
        top = max(b[3] for b in boxes)
        self._page_op(lambda: self.doc.pdf_edit(pdfedit.write_text, page, text.split("\n"), x0 + 0.5, top - 0.5,
                                                size, font, color, boxes), "Texto sustituido.")

    def redact(self):
        page, rects = self._target_boxes()
        if page is None:
            return
        if not self.confirm("¿Aplicar censura definitiva?",
                            "Las zonas se taparán de negro y la página se convertirá en imagen, de modo que el "
                            "texto oculto no se pueda recuperar. Esa página dejará de tener texto seleccionable.",
                            "Censurar"):
            return

        def do():
            dpi = 200
            z = dpi / 72
            pw, ph = self.doc.sizes[page]
            surf = cairo.ImageSurface(cairo.FORMAT_RGB24, max(int(pw * z), 1), max(int(ph * z), 1))
            cr = cairo.Context(surf)
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            cr.scale(z, z)
            self.doc.pages[page].render_for_printing(cr)
            cr.set_source_rgb(0, 0, 0)
            for x, y, w, h in rects:
                cr.rectangle(x, y, w, h)
            cr.fill()
            buf = io.BytesIO()
            surf.write_to_png(buf)
            data = buf.getvalue()
            rot = self.doc.page_rotation(page)
            if rot:
                from PIL import Image
                im = Image.open(io.BytesIO(data)).rotate(rot, expand=True)
                b2 = io.BytesIO()
                im.save(b2, "PNG")
                data = b2.getvalue()
            self.doc.pdf_edit(pdfedit.rasterize_redact, page, data, list(self.doc._box[page]))
        self._page_op(do, "Censura aplicada.")

    def flatten_notes(self):
        if self.doc is None or not self.doc.notes:
            self.info_msg("No hay notas que aplanar.")
            return
        if not self.confirm("¿Aplanar las notas en el PDF?",
                            "Las notas pasarán a formar parte del contenido de las páginas: se verán en "
                            "cualquier lector pero ya no se podrán editar.", "Aplanar"):
            return

        def do():
            notes = self.doc.notes_dicts()
            self.doc.snapshot(pdf=True)
            self.doc.notes = []
            self.doc._replace_pdf(pdfedit.flatten_notes(self.doc._source_bytes(), notes))
        self._page_op(do, "Notas aplanadas en el PDF.")

    def optimize(self):
        if self.doc is None:
            return
        d = Gtk.Dialog(title="Reducir tamaño", transient_for=self, modal=True)
        d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Reducir", Gtk.ResponseType.OK)
        g = Gtk.Grid(column_spacing=10, row_spacing=8, margin=14)
        dpi = Gtk.SpinButton.new_with_range(50, 600, 10)
        dpi.set_value(150)
        q = Gtk.SpinButton.new_with_range(20, 100, 5)
        q.set_value(80)
        g.attach(Gtk.Label(label="Resolución máxima de las imágenes (ppp):", xalign=1), 0, 0, 1, 1)
        g.attach(dpi, 1, 0, 1, 1)
        g.attach(Gtk.Label(label="Calidad JPEG:", xalign=1), 0, 1, 1, 1)
        g.attach(q, 1, 1, 1, 1)
        d.get_content_area().pack_start(g, True, True, 0)
        d.show_all()
        r = d.run()
        vals = int(dpi.get_value()), int(q.get_value())
        d.destroy()
        if r != Gtk.ResponseType.OK:
            return
        before = len(self.doc._source_bytes())
        self._page_op(lambda: self.doc.pdf_edit(pdfedit.optimize, *vals), "")
        after = len(self.doc._source_bytes())
        self.flash(f"Tamaño: {before / 1e6:.2f} MB → {after / 1e6:.2f} MB. Guarde para aplicarlo.")

    # ------------------------------------------------------------------

    def _ask_text(self, title, prompt, default=""):
        d = Gtk.Dialog(title=title, transient_for=self, modal=True)
        d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Aceptar", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(6)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(10)
        box.pack_start(Gtk.Label(label=prompt, xalign=0), False, False, 0)
        e = Gtk.Entry(text=default, activates_default=True, width_chars=40)
        box.pack_start(e, False, False, 0)
        d.show_all()
        r = d.run()
        text = e.get_text().strip()
        d.destroy()
        return text if r == Gtk.ResponseType.OK else None
