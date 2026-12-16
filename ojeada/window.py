"""Ventana de documento de Ojeada, con la disposición de Skim: barra de
herramientas, panel de contenido, vista del PDF, panel de notas y barra de
estado."""

import html
import io
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, Poppler  # noqa: E402

from skimnotes_linux import notes as N      # noqa: E402
from skimnotes_linux import storage as S    # noqa: E402

from . import APP_NAME, icons, render       # noqa: E402
from .document import Document, PasswordRequired  # noqa: E402
from .features import FeaturesMixin          # noqa: E402
from .noteeditor import NoteEditor          # noqa: E402
from .panes import ContentsPane, NotesPane  # noqa: E402
from .pdfview import (PDFView, SINGLE, SINGLE_CONT, TWO_UP, TWO_UP_CONT,  # noqa: E402
                      TOOL_TEXT, TOOL_MOVE, TOOL_MAGNIFY, TOOL_SELECT, TOOL_NOTE, NOTE_TYPES)
from .settings import settings              # noqa: E402

MODES = {"single": SINGLE, "single-cont": SINGLE_CONT, "two": TWO_UP, "two-cont": TWO_UP_CONT}
MODE_NAMES = {v: k for k, v in MODES.items()}
TOOLS = {"text": TOOL_TEXT, "move": TOOL_MOVE, "magnify": TOOL_MAGNIFY, "select": TOOL_SELECT, "note": TOOL_NOTE}
TOOL_NAMES = {v: k for k, v in TOOLS.items()}
NOTE_LABELS = {
    "FreeText": "Nota de texto", "Note": "Nota anclada", "Circle": "Círculo", "Square": "Caja",
    "Highlight": "Resaltado", "Underline": "Subrayado", "StrikeOut": "Tachado", "Line": "Línea",
    "Ink": "Mano alzada",
}
ZOOM_STEPS = [0.1, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0]


def _menu(*sections):
    m = Gio.Menu()
    for sec in sections:
        s = Gio.Menu()
        for item in sec:
            if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], Gio.Menu):
                s.append_submenu(item[0], item[1])
            elif isinstance(item, Gio.MenuItem):
                s.append_item(item)
            else:
                label, action = item
                s.append(label, action)
        m.append_section(None, s)
    return m


class DocumentWindow(FeaturesMixin, Gtk.ApplicationWindow):
    def __init__(self, app, path=None):
        super().__init__(application=app, title=APP_NAME)
        self.app = app
        self.doc = None
        self.monitor = None
        self._search_source = None
        self._fs_state = None
        self._cursor_timer = None
        self._editor = None
        self._thumb_refresh = set()
        self._thumb_timer = None

        self.set_default_size(settings["window_width"], settings["window_height"])
        if settings["maximized"]:
            self.maximize()
        self.set_icon_name("ojeada")

        self._build_actions()
        self._build_feature_actions()
        self._build_ui()
        self._connect_feature_signals()
        self._apply_view_prefs()
        self._setup_dnd()
        self.connect("delete-event", self._on_delete)
        self.connect("window-state-event", self._on_window_state)
        self.connect("key-press-event", self._on_key)
        self._sync_ui()
        if path:
            GLib.idle_add(lambda: self.open_file(path) and False)

    # ------------------------------------------------------------------
    # acciones

    def _add(self, name, cb, param=None, state=None):
        if state is not None:
            a = Gio.SimpleAction.new_stateful(name, GLib.VariantType(param) if param else None, state)
            a.connect("change-state", cb)
        else:
            a = Gio.SimpleAction.new(name, GLib.VariantType(param) if param else None)
            a.connect("activate", cb)
        self.add_action(a)
        return a

    def _build_actions(self):
        A = self._add
        b = GLib.Variant.new_boolean
        s = GLib.Variant.new_string
        A("open", lambda *_: self.app.ask_open(self))
        A("open-recent", lambda a, p: self.app.open_path(p.get_string(), self), "s")
        A("save", lambda *_: self.save())
        A("save-as", lambda *_: self.save_as())
        A("export", lambda *_: self.export())
        A("read-notes", lambda *_: self.read_notes())
        A("convert-notes", lambda *_: self.convert_notes())
        A("revert", lambda *_: self.revert())
        A("print", lambda *_: self.print_doc())
        A("info", lambda *_: self.show_info())
        A("close", lambda *_: self.close())
        A("undo", lambda *_: self.doc and self.doc.undo())
        A("redo", lambda *_: self.doc and self.doc.redo())
        A("copy", lambda *_: self.copy())
        A("select-all", lambda *_: self.select_all())
        A("select-none", lambda *_: self.view.clear_selection())
        A("delete-note", lambda *_: self.view.delete_selected_note())
        A("edit-note", lambda *_: self.view.selected_note and self.edit_note(self.view.selected_note))
        A("find", lambda *_: self.focus_search())
        A("find-next", lambda *_: self.find_step(1))
        A("find-previous", lambda *_: self.find_step(-1))
        A("left-pane", self._toggle_left, None, b(settings["left_pane"]))
        A("right-pane", self._toggle_right, None, b(settings["right_pane"]))
        A("show-toolbar", self._toggle_toolbar, None, b(settings["toolbar"]))
        A("show-statusbar", self._toggle_statusbar, None, b(settings["statusbar"]))
        A("fullscreen", lambda *_: self.toggle_fullscreen())
        A("presentation", lambda *_: self.toggle_presentation())
        A("reading-bar", self._toggle_reading_bar, None, b(False))
        A("hide-notes", self._toggle_hide_notes, None, b(False))
        A("display-mode", self._set_mode, "s", s(MODE_NAMES[settings["display_mode"]]))
        A("book-mode", self._toggle_book, None, b(settings["book_mode"]))
        A("page-breaks", self._toggle_breaks, None, b(settings["page_breaks"]))
        A("auto-scale", self._toggle_auto, None, b(settings["auto_scale"]))
        A("fit-page", self._toggle_fit_page, None, b(settings["fit_page"]))
        A("zoom-in", lambda *_: self.view.zoom_in())
        A("zoom-out", lambda *_: self.view.zoom_out())
        A("zoom-actual", lambda *_: self.view.zoom_actual())
        A("zoom-fit", lambda *_: self.view.zoom_to_fit())
        A("zoom-selection", lambda *_: self.view.zoom_to_area())
        A("rotate-left", lambda *_: self.view.rotate(-90))
        A("rotate-right", lambda *_: self.view.rotate(90))
        A("next-page", lambda *_: self.view.next_page())
        A("previous-page", lambda *_: self.view.previous_page())
        A("first-page", lambda *_: self.view.first_page())
        A("last-page", lambda *_: self.view.last_page())
        A("back", lambda *_: self.view.go_back())
        A("forward", lambda *_: self.view.go_forward())
        A("goto-page", lambda *_: self.goto_page_dialog())
        A("tool", self._set_tool, "s", s("text"))
        A("note-type", self._set_note_type, "s", s("FreeText"))
        A("new-note", lambda a, p: self.view.add_note_default(p.get_string()), "s")
        A("copy-area", lambda *_: self.copy_area())

    def _enable(self, name, on):
        a = self.lookup_action(name)
        if a is not None:
            a.set_enabled(bool(on))

    # ------------------------------------------------------------------
    # interfaz

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(root)

        model = self._menu_model()
        self.menubar = Gtk.MenuBar.new_from_model(model)
        root.pack_start(self.menubar, False, False, 0)
        if sys.platform == "darwin":
            # en el Mac, los menús van arriba, en la barra de menús del sistema
            app = self.get_application() or self.app
            if app is not None and app.get_menubar() is None:
                app.set_menubar(model)
            self.menubar.set_no_show_all(True)
            self.menubar.hide()

        self.toolbar = self._build_toolbar()
        root.pack_start(self.toolbar, False, False, 0)
        root.pack_start(Gtk.Separator(), False, False, 0)

        self.view = PDFView()
        self.view_sw = Gtk.ScrolledWindow()
        self.view_sw.add(self.view)
        self.view_sw.set_hexpand(True)
        self.view_sw.set_vexpand(True)

        self.empty = self._build_empty()
        self.center = Gtk.Stack()
        self.center.add_named(self.empty, "empty")
        self.center.add_named(self.view_sw, "view")

        self.contents = ContentsPane()
        self.notes_pane = NotesPane()
        self.lpaned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.rpaned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.lpaned.pack1(self.contents, False, False)
        self.lpaned.pack2(self.rpaned, True, False)
        self.rpaned.pack1(self.center, True, False)
        self.rpaned.pack2(self.notes_pane, False, False)
        self.lpaned.set_position(settings["left_width"])
        root.pack_start(self.lpaned, True, True, 0)

        self.statusbar = self._build_statusbar()
        root.pack_start(self.statusbar, False, False, 0)

        root.show_all()
        self.contents.set_visible(settings["left_pane"])
        self.notes_pane.set_visible(settings["right_pane"])
        self.toolbar.set_visible(settings["toolbar"])
        self.statusbar.set_visible(settings["statusbar"])
        self.center.set_visible_child_name("empty")
        self.connect("size-allocate", self._fix_right_pane)

        v = self.view
        v.connect("page-changed", self._on_page_changed)
        v.connect("scale-changed", lambda w, s: (self._update_status(), self._sync_fit_actions()))
        v.connect("selection-changed", lambda w: self._sync_ui())
        v.connect("note-selected", self._on_view_note_selected)
        v.connect("note-activated", lambda w, n: self.edit_note(n))
        v.connect("context-menu", self._on_view_context)
        v.connect("tool-changed", self._on_tool_changed)
        v.connect("history-changed", lambda w: self._sync_ui())
        v.connect("message", lambda w, m: self.flash(m))
        v.connect("motion-notify-event", self._on_view_motion)
        self.contents.connect("go-to-page", self._on_goto)
        self.contents.connect("page-context", lambda w, e, p: self._thumb_menu(e, p))
        self.contents.connect("show-hit", lambda w, k: self.view.show_hit(k))
        self.contents.connect("search", lambda w, t: self.search(t))
        self.notes_pane.connect("note-selected", lambda w, n: self.view.select_note(n, scroll=True))
        self.notes_pane.connect("note-activated", lambda w, n: (self.view.select_note(n, scroll=True), self.edit_note(n)))
        self.notes_pane.connect("note-context", lambda w, e, n: self._note_menu(e, n))

    def _fix_right_pane(self, *_a):
        # posición del panel derecho según su ancho guardado
        if getattr(self, "_rpane_done", False):
            return
        w = self.rpaned.get_allocated_width()
        if w > 100:
            self.rpaned.set_position(max(w - settings["right_width"], 200))
            self._rpane_done = True

    def _build_empty(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER,
                      halign=Gtk.Align.CENTER)
        img = Gtk.Image.new_from_icon_name("ojeada", Gtk.IconSize.DIALOG)
        img.set_pixel_size(128)
        box.pack_start(img, False, False, 0)
        lab = Gtk.Label()
        lab.set_markup(f"<span size='x-large' weight='bold'>{APP_NAME}</span>")
        box.pack_start(lab, False, False, 0)
        hint = Gtk.Label(label="Abra un PDF con Ctrl+O o arrástrelo aquí.")
        hint.get_style_context().add_class("dim-label")
        box.pack_start(hint, False, False, 0)
        btn = Gtk.Button(label="Abrir PDF…", halign=Gtk.Align.CENTER)
        btn.get_style_context().add_class("suggested-action")
        btn.set_action_name("win.open")
        box.pack_start(btn, False, False, 6)
        return box

    def _tb_group(self, label, widgets, linked=True):
        item = Gtk.ToolItem()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=4, margin_end=4)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.CENTER)
        if linked:
            row.get_style_context().add_class("linked")
        for w in widgets:
            row.pack_start(w, False, False, 0)
        box.pack_start(row, False, False, 0)
        lab = Gtk.Label(label=label)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_scale_new(0.85))
        lab.set_attributes(attrs)
        box.pack_start(lab, False, False, 0)
        item.add(box)
        return item

    def _tb_button(self, icon, tooltip, action, target=None, toggle=False):
        b = Gtk.ToggleButton() if toggle else Gtk.Button()
        b.set_image(icons.toolbar_image(icon, self))
        b.set_tooltip_text(tooltip)
        b.set_can_focus(False)
        b.set_action_name(action)
        if target is not None:
            b.set_action_target_value(GLib.Variant.new_string(target))
        return b

    def _build_toolbar(self):
        tb = Gtk.Toolbar()
        tb.set_style(Gtk.ToolbarStyle.ICONS)
        tb.get_style_context().add_class("primary-toolbar")
        B = self._tb_button
        tb.insert(self._tb_group("Contenidos", [B("left-pane", "Mostrar u ocultar el panel de contenido", "win.left-pane", toggle=True)]), -1)
        tb.insert(self._tb_group("Anterior/Siguiente", [B("page-up", "Página anterior", "win.previous-page"),
                                                       B("page-down", "Página siguiente", "win.next-page")]), -1)
        self.page_entry = Gtk.Entry(width_chars=4, xalign=1.0)
        self.page_entry.connect("activate", self._on_page_entry)
        self.page_of = Gtk.Label(label="")
        pbox = Gtk.Box(spacing=4)
        pbox.pack_start(self.page_entry, False, False, 0)
        pbox.pack_start(self.page_of, False, False, 0)
        tb.insert(self._tb_group("Página", [pbox], linked=False), -1)
        tb.insert(self._tb_group("Zoom", [B("zoom-in", "Acercar", "win.zoom-in"), B("zoom-actual", "Tamaño real", "win.zoom-actual"),
                                          B("zoom-out", "Alejar", "win.zoom-out"),
                                          B("fit-width", "Ajustar al ancho de página", "win.auto-scale", toggle=True),
                                          B("fit-page", "Ajustar a la página completa", "win.fit-page", toggle=True)]), -1)
        tools = [("text-tool", "Herramienta de texto", "text"), ("move-tool", "Herramienta de desplazamiento", "move"),
                 ("magnify-tool", "Herramienta de lupa", "magnify"), ("select-tool", "Herramienta de selección", "select")]
        tbtns = [B(icon, tip, "win.tool", target=t, toggle=True) for icon, tip, t in tools]
        tb.insert(self._tb_group("Modo herr.", tbtns), -1)
        nbtns = [B("note-" + t, f"Añadir {NOTE_LABELS[t].lower()}", "win.new-note", target=t) for t in NOTE_TYPES]
        tb.insert(self._tb_group("Añadir nota", nbtns), -1)
        sep = Gtk.SeparatorToolItem(draw=False)
        sep.set_expand(True)
        tb.insert(sep, -1)
        tb.insert(self._tb_group("Catálogo", [B("catalog", "Catálogo de páginas: reordenar, eliminar, girar, "
                                                           "añadir y exportar páginas (Ctrl+Mayús+O)", "win.organize")]), -1)
        tb.insert(self._tb_group("Presentación", [B("fullscreen", "Pantalla completa", "win.fullscreen"),
                                                  B("presentation", "Presentación", "win.presentation")]), -1)
        tb.insert(self._tb_group("Panel notas", [B("right-pane", "Mostrar u ocultar el panel de notas", "win.right-pane", toggle=True)]), -1)
        return tb

    def _build_statusbar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, margin_start=10, margin_end=10,
                      margin_top=3, margin_bottom=3)
        self.status_left = Gtk.Label(xalign=0)
        self.status_mid = Gtk.Label(xalign=0.5, ellipsize=Pango.EllipsizeMode.END)
        self.status_right = Gtk.Label(xalign=1)
        for lab in (self.status_left, self.status_mid, self.status_right):
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_scale_new(0.9))
            lab.set_attributes(attrs)
        bar.pack_start(self.status_left, False, False, 0)
        bar.pack_start(self.status_mid, True, True, 0)
        bar.pack_end(self.status_right, False, False, 0)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.pack_start(Gtk.Separator(), False, False, 0)
        outer.pack_start(bar, False, False, 0)
        return outer

    def _menu_model(self):
        recent = Gio.Menu()
        self._recent_menu = recent
        self._fill_recent()
        Gtk.RecentManager.get_default().connect("changed", lambda *_: self._fill_recent())

        archivo = _menu(
            [("Abrir…", "win.open"), ("Abrir reciente", recent)],
            [("Guardar", "win.save"), ("Guardar como…", "win.save-as"), ("Revertir", "win.revert")],
            [("Exportar…", "win.export"), ("Exportar texto…", "win.export-text"),
             ("Leer notas…", "win.read-notes"), ("Convertir notas…", "win.convert-notes")],
            [("Obtener información", "win.info"), ("Imprimir…", "win.print")],
            [("Cerrar", "win.close"), ("Salir", "app.quit")],
        )
        edit_extra, paginas, contenido, marcadores, tools_extra = self._feature_menus()
        edicion = _menu(
            [("Deshacer", "win.undo"), ("Rehacer", "win.redo")],
            [("Cortar", "win.cut"), ("Copiar", "win.copy"), ("Pegar", "win.paste"),
             ("Copiar área como imagen", "win.copy-area")],
            [("Seleccionar todo", "win.select-all"), ("No seleccionar nada", "win.select-none")],
            [("Buscar…", "win.find"), ("Buscar siguiente", "win.find-next"), ("Buscar anterior", "win.find-previous")],
            [("Preferencias…", "win.preferences")],
        )
        vista = _menu(
            [("Mostrar panel de contenido", "win.left-pane"), ("Mostrar panel de notas", "win.right-pane")],
            [("Mostrar barra de herramientas", "win.show-toolbar"), ("Mostrar barra de estado", "win.show-statusbar")],
            [("Mostrar barra de lectura", "win.reading-bar"), ("Ocultar notas", "win.hide-notes")],
            [("Pantalla completa", "win.fullscreen"), ("Presentación", "win.presentation"),
             ("Catálogo de páginas…", "win.organize")],
        )
        modes = [Gio.MenuItem.new(lab, f"win.display-mode::{m}") for lab, m in
                 (("Una página", "single"), ("Una página continua", "single-cont"),
                  ("Dos páginas", "two"), ("Dos páginas continuas", "two-cont"))]
        pdf = _menu(
            modes,
            [("Modo libro", "win.book-mode"), ("Saltos de página", "win.page-breaks")],
            [("Ajustar al ancho de página", "win.auto-scale"), ("Ajustar a la página completa", "win.fit-page"),
             ("Tamaño real", "win.zoom-actual"),
             ("Acercar", "win.zoom-in"), ("Alejar", "win.zoom-out"), ("Zoom para ajustar", "win.zoom-fit"),
             ("Zoom a la selección", "win.zoom-selection")],
            [("Rotar a la izquierda", "win.rotate-left"), ("Rotar a la derecha", "win.rotate-right")],
        )
        ir = _menu(
            [("Siguiente", "win.next-page"), ("Anterior", "win.previous-page"),
             ("Primera", "win.first-page"), ("Última", "win.last-page")],
            [("Atrás", "win.back"), ("Adelante", "win.forward")],
            [("Ir a página…", "win.goto-page")],
        )
        tools = [Gio.MenuItem.new(lab, f"win.tool::{t}") for lab, t in
                 (("Herramienta de texto", "text"), ("Herramienta de desplazamiento", "move"),
                  ("Herramienta de lupa", "magnify"), ("Herramienta de selección", "select"),
                  ("Herramienta de nota", "note"))]
        types = Gio.Menu()
        for t in NOTE_TYPES:
            types.append(NOTE_LABELS[t], f"win.note-type::{t}")
        news = [Gio.MenuItem.new(f"Nueva {NOTE_LABELS[t].lower()}" if t not in ("Circle", "Underline", "StrikeOut", "Highlight")
                                 else "Nuevo " + NOTE_LABELS[t].lower(), f"win.new-note::{t}") for t in NOTE_TYPES]
        herramientas = _menu(
            tools,
            [("Tipo de nota", types)],
            news,
            [("Editar nota", "win.edit-note"), ("Eliminar nota", "win.delete-note")],
            *tools_extra,
        )
        ayuda = _menu([("Atajos de teclado", "app.shortcuts"), (f"Acerca de {APP_NAME}", "app.about")])
        top = Gio.Menu()
        for label, m in (("_Archivo", archivo), ("_Edición", edicion), ("_Vista", vista), ("_PDF", pdf),
                         ("Pá_ginas", paginas), ("_Contenido", contenido), ("_Ir a", ir),
                         ("_Marcadores", marcadores), ("_Herramientas", herramientas), ("Ay_uda", ayuda)):
            top.append_submenu(label, m)
        return top

    def _fill_recent(self):
        m = self._recent_menu
        m.remove_all()
        items = [i for i in Gtk.RecentManager.get_default().get_items()
                 if i.get_mime_type() == "application/pdf" and i.exists()]
        items.sort(key=lambda i: i.get_modified(), reverse=True)
        for it in items[:12]:
            path = GLib.filename_from_uri(it.get_uri())[0]
            item = Gio.MenuItem.new(it.get_display_name().replace("_", "__"), None)
            item.set_action_and_target_value("win.open-recent", GLib.Variant.new_string(path))
            m.append_item(item)

    def _setup_dnd(self):
        self.drag_dest_set(Gtk.DestDefaults.ALL, [Gtk.TargetEntry.new("text/uri-list", 0, 0)], Gdk.DragAction.COPY)
        self.connect("drag-data-received", self._on_drop)

    def _on_drop(self, w, ctx, x, y, data, info, time):
        for uri in data.get_uris():
            try:
                path = GLib.filename_from_uri(uri)[0]
            except GLib.Error:
                continue
            if path.lower().endswith(".pdf") or path.lower().endswith(".pdfd"):
                self.app.open_path(path, self)

    # ------------------------------------------------------------------
    # abrir y guardar

    def open_file(self, path, password=None):
        try:
            doc = Document(path, password)
        except PasswordRequired:
            pw = self._ask_password(path)
            if pw is None:
                return False
            return self.open_file(path, pw)
        except GLib.Error as e:
            self.error(f"No se pudo abrir «{os.path.basename(path)}».", e.message)
            return False
        except Exception as e:
            self.error(f"No se pudo abrir «{os.path.basename(path)}».", str(e))
            return False
        self.set_document(doc)
        try:
            rd = Gtk.RecentData()
            rd.mime_type = "application/pdf"
            rd.app_name = "ojeada"
            rd.app_exec = "ojeada %u"
            Gtk.RecentManager.get_default().add_full(Gio.File.new_for_path(doc.path).get_uri(), rd)
        except Exception:
            Gtk.RecentManager.get_default().add_item(Gio.File.new_for_path(doc.path).get_uri())
        for w in doc.load_warnings:
            self.flash(w)
        if doc.notes_source in (S.NotesSource.APPLEDOUBLE, S.NotesSource.SIDECAR) and doc.notes:
            self.flash(f"Notas leídas de {doc.notes_source}. Guarde (Ctrl+S) para pasarlas al PDF.")
        return True

    def set_document(self, doc):
        if self.doc is not None:
            self._remember_state()
            try:
                self.doc.listeners.remove(self._on_doc_event)
            except ValueError:
                pass
            self.doc.close()
        self._clear_snapshots()
        self.speaker.stop()
        self.doc = doc
        doc.listeners.append(self._on_doc_event)
        v = self.view
        v.mode = settings["display_mode"]
        v.book_mode = settings["book_mode"]
        v.page_breaks = settings["page_breaks"]
        v.auto_scale = settings["auto_scale"]
        v.fit_page = v._fit_sticky = settings["fit_page"] and not v.auto_scale
        state = settings.doc_state(doc.path) if settings["remember_page"] else None
        if state:
            v.mode = state.get("mode", v.mode)
            v.auto_scale = state.get("auto", v.auto_scale)
            v.fit_page = v._fit_sticky = state.get("fit", v.fit_page) and not v.auto_scale
            v.scale = state.get("scale", v.scale)
            v.rotation = state.get("rotation", 0)
        self.center.set_visible_child_name("view")
        v.set_document(doc)
        self.contents.set_document(doc, v)
        self.notes_pane.set_document(doc)
        self.lookup_action("display-mode").set_state(GLib.Variant.new_string(MODE_NAMES[v.mode]))
        self._sync_fit_actions()
        page = state.get("page", 0) if state else 0
        if state and settings["remember_snapshots"]:
            self._restore_snapshots(state.get("snapshots"))
        GLib.idle_add(self._initial_page, page)
        self._watch(doc.path)
        self._sync_ui()
        self.view.grab_focus()

    def _initial_page(self, page):
        self.view.relayout()
        if 0 < page < self.doc.n_pages:
            self.view.go_to_page(page, record=False)
        self.view.record_history()
        self._on_page_changed(self.view, self.view.current_page)
        return False

    def _remember_state(self):
        if self.doc is None:
            return
        v = self.view
        settings.set_doc_state(self.doc.path, {"page": v.current_page, "scale": v.scale, "auto": v.auto_scale,
                                               "fit": v.fit_page,
                                               "mode": v.mode, "rotation": v.rotation,
                                               "snapshots": self._snapshots_state()})

    def _watch(self, path):
        if self.monitor is not None:
            self.monitor.cancel()
        try:
            self.monitor = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.monitor.set_rate_limit(800)
            self.monitor.connect("changed", self._on_file_changed)
        except GLib.Error:
            self.monitor = None

    def _on_file_changed(self, mon, f, other, event):
        if event != Gio.FileMonitorEvent.CHANGES_DONE_HINT or self.doc is None or getattr(self, "_saving", False):
            return
        # como Skim: si el PDF cambia en disco (p. ej. al recompilar LaTeX), recargar
        if self.doc.dirty:
            self.flash("El archivo ha cambiado en disco. Use Archivo › Revertir para recargarlo.")
            return
        GLib.timeout_add(300, self._reload_keep)

    def _reload_keep(self):
        if self.doc is None:
            return False
        page = self.view.current_page
        path = self.doc.path
        try:
            doc = Document(path, self.doc.password)
        except Exception:
            return False
        settings.set_doc_state(path, {"page": page, "scale": self.view.scale, "auto": self.view.auto_scale,
                                      "fit": self.view.fit_page,
                                      "mode": self.view.mode, "rotation": self.view.rotation,
                                      "snapshots": self._snapshots_state()})
        self.doc.listeners.clear()
        self.doc.close()
        self.doc = None
        self.set_document(doc)
        self.flash("Documento recargado.")
        return False

    def save(self):
        if self.doc is None:
            return True
        self._saving = True
        try:
            warnings = self.doc.save()
        except Exception as e:
            self.error("No se pudieron guardar las notas.", str(e))
            return False
        finally:
            GLib.timeout_add(1500, lambda: setattr(self, "_saving", False) or False)
        for w in warnings:
            self.flash(w)
        if not warnings:
            self.flash("Notas guardadas.")
        self._sync_ui()
        return True

    def save_as(self):
        if self.doc is None:
            return
        dlg = Gtk.FileChooserNative.new("Guardar como", self, Gtk.FileChooserAction.SAVE, "_Guardar", "_Cancelar")
        dlg.set_do_overwrite_confirmation(True)
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        dlg.set_current_name(os.path.basename(self.doc.path))
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            path = dlg.get_filename()
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            try:
                warnings = self.doc.save(path)
            except Exception as e:
                self.error("No se pudo guardar.", str(e))
                return
            for w in warnings:
                self.flash(w)
            self._watch(path)
            self._sync_ui()

    def revert(self):
        if self.doc is None:
            return
        if self.doc.dirty and not self.confirm("¿Descartar los cambios y volver a la versión guardada?",
                                               "Se perderán las notas que no haya guardado.", "Revertir"):
            return
        page = self.view.current_page
        path = self.doc.path
        try:
            doc = Document(path, self.doc.password)
        except Exception as e:
            self.error("No se pudo recargar el documento.", str(e))
            return
        self.doc.listeners.clear()
        self.doc.close()
        self.doc = None
        self.set_document(doc)
        GLib.idle_add(lambda: self.view.go_to_page(page, record=False) and False)

    def export(self):
        if self.doc is None:
            return
        dlg = Gtk.FileChooserNative.new("Exportar", self, Gtk.FileChooserAction.SAVE, "_Exportar", "_Cancelar")
        dlg.set_do_overwrite_confirmation(True)
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        filters = [("PDF con notas incrustadas", "*.pdf", "embed"), ("Notas de Skim (.skim)", "*.skim", "skim"),
                   ("Notas como texto (.txt)", "*.txt", "text"), ("Notas como RTF (.rtf)", "*.rtf", "rtf")]
        fmap = {}
        for name, pat, key in filters:
            f = Gtk.FileFilter()
            f.set_name(name)
            f.add_pattern(pat)
            dlg.add_filter(f)
            fmap[name] = (key, pat[1:])
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        dlg.set_current_name(base + " (con notas).pdf")
        if dlg.run() != Gtk.ResponseType.ACCEPT:
            return
        path = dlg.get_filename()
        chosen = dlg.get_filter()
        key, ext = fmap.get(chosen.get_name() if chosen else filters[0][0], ("embed", ".pdf"))
        if not path.lower().endswith(ext):
            path = os.path.splitext(path)[0] + ext
        notes = self.doc.notes_dicts()
        try:
            if key == "embed":
                import pikepdf
                from skimnotes_linux import pdfnotes as P
                src = self.doc.pdf_bytes if self.doc.pdf_bytes is not None else open(self.doc.path, "rb").read()
                with pikepdf.open(io.BytesIO(src)) as pdf:
                    P.embed_notes(pdf, notes)
                    pdf.save(path)
            elif key == "skim":
                with open(path, "wb") as fh:
                    fh.write(N.data_from_notes(notes))
            elif key == "text":
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(N.text_notes(notes))
            else:
                with open(path, "wb") as fh:
                    fh.write(N.rtf_notes(notes))
        except Exception as e:
            self.error("No se pudo exportar.", str(e))
            return
        self.flash(f"Exportado: {os.path.basename(path)}")

    def read_notes(self):
        if self.doc is None:
            return
        dlg = Gtk.FileChooserNative.new("Leer notas", self, Gtk.FileChooserAction.OPEN, "_Abrir", "_Cancelar")
        f = Gtk.FileFilter()
        f.set_name("Notas de Skim")
        f.add_pattern("*.skim")
        dlg.add_filter(f)
        dlg.set_current_folder(os.path.dirname(self.doc.path))
        if dlg.run() != Gtk.ResponseType.ACCEPT:
            return
        try:
            with open(dlg.get_filename(), "rb") as fh:
                notes = N.notes_from_data(fh.read())
        except Exception as e:
            self.error("No se pudieron leer las notas.", str(e))
            return
        replace = True
        if self.doc.notes:
            d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                  text="¿Sustituir las notas actuales o añadir las nuevas?")
            d.add_buttons("Cancelar", 0, "Añadir", 1, "Sustituir", 2)
            r = d.run()
            d.destroy()
            if r == 0:
                return
            replace = r == 2
        from .document import Note
        self.doc.snapshot()
        if replace:
            self.doc.notes = []
        for d in notes or []:
            if N.note_type(d) != "Widget":
                self.doc.notes.append(Note(d))
        self.doc.dirty = True
        self.doc.notify("notes")

    def convert_notes(self):
        if self.doc is None:
            return
        n = self.doc.convertible_annotation_count()
        if n == 0:
            self.info_msg("Este PDF no tiene anotaciones que se puedan convertir en notas.")
            return
        if not self.confirm(f"¿Convertir {n} anotaciones del PDF en notas de Skim?",
                            "Las anotaciones se quitarán del PDF y pasarán a ser notas editables. "
                            "El cambio se aplica al guardar.", "Convertir"):
            return
        try:
            k = self.doc.convert_annotations()
        except Exception as e:
            self.error("No se pudieron convertir las anotaciones.", str(e))
            return
        self.flash(f"{k} anotaciones convertidas en notas.")

    def print_doc(self):
        if self.doc is None:
            return
        op = Gtk.PrintOperation()
        op.set_n_pages(self.doc.n_pages)
        op.set_current_page(self.view.current_page)
        op.set_job_name(self.doc.title)
        op.set_use_full_page(False)

        def draw_page(op, ctx, i):
            cr = ctx.get_cairo_context()
            pw, ph = self.doc.sizes[i]
            cw, ch = ctx.get_width(), ctx.get_height()
            rotate = (pw > ph) != (cw > ch)
            if rotate:
                cr.translate(cw, 0)
                cr.rotate(1.5707963267948966)
                cw, ch = ch, cw
            s = min(cw / pw, ch / ph)
            cr.translate((cw - pw * s) / 2, (ch - ph * s) / 2)
            cr.scale(s, s)
            self.doc.pages[i].render_for_printing(cr)
            if not self.view.hide_notes:
                for note in self.doc.notes_on_page(i):
                    try:
                        render.draw_note(cr, self.doc, note)
                    except Exception:
                        pass
        op.connect("draw-page", draw_page)
        try:
            op.run(Gtk.PrintOperationAction.PRINT_DIALOG, self)
        except GLib.Error as e:
            self.error("No se pudo imprimir.", e.message)

    # ------------------------------------------------------------------
    # eventos del documento y la vista

    def _on_doc_event(self, what, note):
        if what in ("added", "removed", "notes", "reloaded"):
            self.notes_pane.rebuild()
            if what == "reloaded":
                self._on_reloaded()
            if self.view.selected_note is not None and self.view.selected_note not in self.doc.notes:
                self.view.select_note(None)
            self.view.queue_draw()
            pages = {note.page} if note is not None else set(range(self.doc.n_pages)) if what == "notes" else set()
            self._refresh_thumbs(pages)
        elif what in ("changed", "moved"):
            if note is not None:
                self.notes_pane.update_note(note)
                self._refresh_thumbs({note.page})
        self._sync_ui()

    def _refresh_thumbs(self, pages):
        self._thumb_refresh |= set(pages)
        if self._thumb_timer is None:
            self._thumb_timer = GLib.timeout_add(500, self._do_thumb_refresh)

    def _do_thumb_refresh(self):
        self._thumb_timer = None
        for p in self._thumb_refresh:
            self.contents.refresh_thumb(p)
        self._thumb_refresh.clear()
        return False

    def _on_page_changed(self, view, page):
        if self.doc is None:
            return
        if not self.page_entry.has_focus():
            self.page_entry.set_text(self.doc.page_label(page))
        self.contents.set_current_page(page)
        self._update_status()
        self._sync_ui()

    def _on_page_entry(self, entry):
        if self.doc is None:
            return
        p = self.doc.page_for_label(entry.get_text())
        if p is not None:
            self.view.go_to_page(p)
        self.view.grab_focus()

    def _on_goto(self, w, page, y):
        self.view.go_to_page(page, y if y is not None and y >= 0 else None)

    def _on_view_note_selected(self, view, note):
        self.notes_pane.select(note)
        self._sync_ui()

    def _on_tool_changed(self, view, tool):
        a = self.lookup_action("tool")
        a.set_state(GLib.Variant.new_string(TOOL_NAMES[tool]))
        self.lookup_action("note-type").set_state(GLib.Variant.new_string(view.note_type))

    def _update_status(self):
        if self.doc is None:
            self.status_left.set_text("")
            self.status_right.set_text("")
            return
        p = self.view.current_page
        label = self.doc.page_label(p)
        txt = f"Página {label} de {self.doc.n_pages}"
        if label != str(p + 1):
            txt += f"  ({p + 1})"
        self.status_left.set_text(txt)
        n = len(self.doc.notes)
        notes = f"{n} nota{'s' if n != 1 else ''}" if n else "Sin notas"
        self.status_right.set_text(f"{notes}   ·   {round(self.view.scale * 100)} %")
        self.page_of.set_text(f"de {self.doc.n_pages}")

    def flash(self, msg, seconds=6):
        self.status_mid.set_text(msg)
        if getattr(self, "_flash_id", None):
            GLib.source_remove(self._flash_id)
        self._flash_id = GLib.timeout_add_seconds(seconds, self._clear_flash)

    def _clear_flash(self):
        self.status_mid.set_text("")
        self._flash_id = None
        return False

    def _sync_ui(self):
        has = self.doc is not None
        v = self.view
        for name in ("save-as", "export", "read-notes", "convert-notes", "print", "info", "copy", "select-all",
                     "find", "find-next", "find-previous", "fullscreen", "presentation", "reading-bar",
                     "hide-notes", "display-mode", "book-mode", "page-breaks", "auto-scale", "zoom-in", "zoom-out",
                     "zoom-actual", "zoom-fit", "rotate-left", "rotate-right", "first-page", "last-page",
                     "goto-page", "tool", "note-type", "new-note", "select-none"):
            self._enable(name, has)
        self._enable("save", has and self.doc.dirty)
        self._enable("revert", has)
        self._enable("undo", has and bool(self.doc.undo_stack))
        self._enable("redo", has and bool(self.doc.redo_stack))
        self._enable("back", has and v.can_go_back())
        self._enable("forward", has and v.can_go_forward())
        self._enable("next-page", has and v.row_of(v.current_page) < len(v.rows) - 1)
        self._enable("previous-page", has and v.row_of(v.current_page) > 0)
        self._enable("edit-note", has and v.selected_note is not None)
        self._enable("delete-note", has and v.selected_note is not None)
        self._enable("zoom-selection", has and v.area is not None)
        self._enable("copy-area", has and v.area is not None)
        self._sync_features()
        self.page_entry.set_sensitive(has)
        if has:
            name = os.path.basename(self.doc.path)
            self.set_title(("• " if self.doc.dirty else "") + name)
        else:
            self.set_title(APP_NAME)
        self._update_status()

    # ------------------------------------------------------------------
    # paneles y modos

    def _toggle_left(self, a, value):
        a.set_state(value)
        self.contents.set_visible(value.get_boolean())
        settings["left_pane"] = value.get_boolean()

    def _toggle_right(self, a, value):
        a.set_state(value)
        self.notes_pane.set_visible(value.get_boolean())
        settings["right_pane"] = value.get_boolean()

    def _toggle_toolbar(self, a, value):
        a.set_state(value)
        self.toolbar.set_visible(value.get_boolean())
        settings["toolbar"] = value.get_boolean()

    def _toggle_statusbar(self, a, value):
        a.set_state(value)
        self.statusbar.set_visible(value.get_boolean())
        settings["statusbar"] = value.get_boolean()

    def _toggle_reading_bar(self, a, value):
        if self.doc is None:
            return
        on = self.view.toggle_reading_bar()
        a.set_state(GLib.Variant.new_boolean(on))
        if on:
            self.flash("Barra de lectura: use las flechas ↑ ↓ para avanzar línea a línea.")

    def _toggle_hide_notes(self, a, value):
        a.set_state(value)
        self.view.hide_notes = value.get_boolean()
        if self.view.hide_notes:
            self.view.select_note(None)
        self.view.queue_draw()

    def _set_mode(self, a, value):
        a.set_state(value)
        mode = MODES[value.get_string()]
        settings["display_mode"] = mode
        if self.doc is not None:
            self.view.set_mode(mode)
        else:
            self.view.mode = mode

    def _toggle_book(self, a, value):
        a.set_state(value)
        settings["book_mode"] = value.get_boolean()
        self.view.set_book_mode(value.get_boolean())

    def _toggle_breaks(self, a, value):
        a.set_state(value)
        settings["page_breaks"] = value.get_boolean()
        self.view.set_page_breaks(value.get_boolean())

    def _toggle_auto(self, a, value):
        on = value.get_boolean()
        settings["auto_scale"] = on
        if on:
            settings["fit_page"] = False
        self.view.set_auto_scale(on)
        self._sync_fit_actions()

    def _toggle_fit_page(self, a, value):
        on = value.get_boolean()
        settings["fit_page"] = on
        if on:
            settings["auto_scale"] = False
        self.view.set_fit_page(on)
        self._sync_fit_actions()

    def _sync_fit_actions(self):
        v = self.view
        for name, on in (("auto-scale", v.auto_scale), ("fit-page", bool(v.fit_page and getattr(v, "_fit_sticky", False)))):
            act = self.lookup_action(name)
            if act is not None and act.get_state().get_boolean() != on:
                act.set_state(GLib.Variant.new_boolean(on))

    def _set_tool(self, a, value):
        a.set_state(value)
        self.view.set_tool(TOOLS[value.get_string()])

    def _set_note_type(self, a, value):
        a.set_state(value)
        self.view.set_tool(TOOL_NOTE, value.get_string())

    def toggle_fullscreen(self, presentation=False):
        if self.doc is None:
            return
        if self._fs_state is None:
            self._fs_state = {
                "menubar": self.menubar.get_visible(), "toolbar": self.toolbar.get_visible(),
                "statusbar": self.statusbar.get_visible(), "left": self.contents.get_visible(),
                "right": self.notes_pane.get_visible(), "mode": self.view.mode, "auto": self.view.auto_scale,
                "fit": self.view.fit_page, "scale": self.view.scale, "page": self.view.current_page, "presentation": presentation,
            }
            for w in (self.menubar, self.toolbar, self.statusbar, self.contents, self.notes_pane):
                w.hide()
            self.view.background = (0.0, 0.0, 0.0) if presentation else (0.16, 0.16, 0.17)
            if presentation:
                self.view.presentation = True
                self.view.select_note(None)
                self.view.clear_selection()
                self.view.rows = self.view._build_rows()
                self.view.cur_row = self.view.row_of(self.view.current_page)
                self.view_sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
            self.fullscreen()
            self.view.relayout()
            GLib.idle_add(lambda: self.view.go_to_page(self._fs_state["page"] if self._fs_state else 0,
                                                       record=False) and False)
        else:
            self.unfullscreen()

    def toggle_presentation(self):
        if self._fs_state is not None:
            self.unfullscreen()
        else:
            self.toggle_fullscreen(presentation=True)

    def _restore_from_fullscreen(self):
        st = self._fs_state
        self._fs_state = None
        page = self.view.current_page
        self.menubar.set_visible(st["menubar"])
        self.toolbar.set_visible(st["toolbar"])
        self.statusbar.set_visible(st["statusbar"])
        self.contents.set_visible(st["left"])
        self.notes_pane.set_visible(st["right"])
        self.view.background = None
        if st["presentation"]:
            self.view.presentation = False
            self.view.auto_scale = st["auto"]
            self.view.fit_page = st.get("fit", False)
            self.view.scale = st["scale"]
            self.view_sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            self.view.rows = self.view._build_rows()
            self.view.cur_row = self.view.row_of(page)
            self.view.get_window().set_cursor(None) if self.view.get_window() else None
        self.view.relayout()
        GLib.idle_add(lambda: self.view.go_to_page(page, record=False) and False)

    def _on_window_state(self, w, event):
        if event.changed_mask & Gdk.WindowState.FULLSCREEN:
            if not (event.new_window_state & Gdk.WindowState.FULLSCREEN) and self._fs_state is not None:
                self._restore_from_fullscreen()
        if not (event.new_window_state & Gdk.WindowState.FULLSCREEN):
            settings["maximized"] = bool(event.new_window_state & Gdk.WindowState.MAXIMIZED)
        return False

    def _on_view_motion(self, w, event):
        if self.view.presentation:
            win = self.view.get_window()
            if win:
                win.set_cursor(None)
            if self._cursor_timer:
                GLib.source_remove(self._cursor_timer)
            self._cursor_timer = GLib.timeout_add(1800, self._hide_cursor)
        return False

    def _hide_cursor(self):
        self._cursor_timer = None
        if self.view.presentation and self.view.get_window():
            self.view.get_window().set_cursor(Gdk.Cursor.new_for_display(self.get_display(), Gdk.CursorType.BLANK_CURSOR))
        return False

    def _on_key(self, w, event):
        if event.keyval == Gdk.KEY_Escape and self.speaker.speaking:
            self.speaker.stop()
            self._sync_ui()
            return True
        if (event.keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace) and self.view.selected_image is not None
                and self.view.has_focus()):
            self.image_delete()
            return True
        if event.keyval == Gdk.KEY_Escape and self._fs_state is not None:
            self.unfullscreen()
            return True
        return False

    # ------------------------------------------------------------------
    # búsqueda

    def focus_search(self):
        if not self.contents.get_visible():
            self.lookup_action("left-pane").change_state(GLib.Variant.new_boolean(True))
        sel = self.view.selected_text().strip() if self.view.selection else ""
        if sel and len(sel) < 80:
            self.contents.search.set_text(sel)
        self.contents.search.grab_focus()

    def search(self, text):
        if self._search_source is not None:
            GLib.source_remove(self._search_source)
            self._search_source = None
        self.contents.clear_results()
        self.view.set_search_hits([])
        text = text.strip()
        if not text or self.doc is None:
            self.contents.show_results(False)
            return
        self.contents.show_results(True)
        flags = Poppler.FindFlags.DEFAULT
        if text != text.lower():
            flags |= Poppler.FindFlags.CASE_SENSITIVE
        self._hits = []
        self._search_text = text
        state = {"page": 0, "first": True}

        def step():
            doc = self.doc
            if doc is None:
                return False
            for _ in range(6):
                i = state["page"]
                if i >= doc.n_pages:
                    self._search_source = None
                    n = len(self._hits)
                    self.flash(f"«{text}»: {n} resultado{'s' if n != 1 else ''}." if n else f"No se encontró «{text}».")
                    return False
                page = doc.pages[i]
                h = doc.sizes[i][1]
                try:
                    rects = page.find_text_with_options(text, flags)
                except Exception:
                    rects = []
                for r in rects or []:
                    x0, x1 = min(r.x1, r.x2), max(r.x1, r.x2)
                    y0, y1 = h - max(r.y1, r.y2), h - min(r.y1, r.y2)
                    k = len(self._hits)
                    self._hits.append((i, (x0, y0, x1 - x0, y1 - y0)))
                    self.contents.add_result(i, self._context(page, x0, y0, x1, y1, text), k)
                state["page"] += 1
            self.view.set_search_hits(list(self._hits), self.view.current_hit)
            if state["first"] and self._hits:
                state["first"] = False
                self.view.show_hit(0)
            return True
        self._search_source = GLib.idle_add(step)

    def _context(self, page, x0, y0, x1, y1, text):
        pw = page.get_size()[0]
        try:
            line = page.get_text_for_area(_prect(0, y0, pw, y1)) or ""
        except Exception:
            line = text
        line = " ".join(line.split())
        low, t = line.lower(), text.lower()
        k = low.find(t)
        if k < 0:
            return html.escape(line[:80])
        a = max(0, k - 14)
        b = min(len(line), k + len(text) + 50)
        pre = ("…" if a > 0 else "") + line[a:k]
        post = line[k + len(text):b] + ("…" if b < len(line) else "")
        return f"{html.escape(pre)}<b>{html.escape(line[k:k + len(text)])}</b>{html.escape(post)}"

    def find_step(self, d):
        hits = getattr(self, "_hits", [])
        if not hits:
            self.focus_search()
            return
        cur = self.view.current_hit
        k = 0 if cur is None else (cur + d) % len(hits)
        self.view.show_hit(k)

    # ------------------------------------------------------------------
    # portapapeles y selección

    def _focused_editable(self):
        f = self.get_focus()
        return f if isinstance(f, (Gtk.Editable, Gtk.TextView)) else None

    def copy(self):
        ed = self._focused_editable()
        if ed is not None:
            ed.emit("copy-clipboard")
            return
        clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        if self.view.selection:
            clip.set_text(self.view.selected_text(), -1)
            self.flash("Texto copiado.")
        elif self.view.area:
            self.copy_area()
        elif self.view.selected_image is not None:
            self.image_copy()
        elif self.view.selected_note is not None:
            self.copy_note(self.view.selected_note)
            self.flash("Nota copiada. Ctrl+V la pega en la página actual.")

    def copy_area(self):
        if not self.view.area:
            return
        page, x, y, w, h = self.view.area
        import cairo
        z = 3.0
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, max(int(w * z), 1), max(int(h * z), 1))
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(z, z)
        cr.translate(-x, -y)
        self.doc.pages[page].render(cr)
        for note in self.doc.notes_on_page(page):
            try:
                render.draw_note(cr, self.doc, note)
            except Exception:
                pass
        pix = Gdk.pixbuf_get_from_surface(surf, 0, 0, surf.get_width(), surf.get_height())
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_image(pix)
        self.flash("Área copiada como imagen.")

    def select_all(self):
        ed = self._focused_editable()
        if isinstance(ed, Gtk.Editable):
            ed.select_region(0, -1)
            return
        self.view.select_all_page()

    # ------------------------------------------------------------------
    # notas

    def edit_note(self, note):
        if note is None or self.doc is None:
            return
        if self._editor is not None:
            self._editor.popdown()
        self.view.select_note(note)
        self.view.scroll_to_note(note)
        self._editor = NoteEditor(self.view, note)
        self._editor.show_editor()

    def _note_menu(self, event, note):
        menu = Gtk.Menu()

        def item(label, cb, sensitive=True):
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(sensitive)
            mi.connect("activate", lambda _m: cb())
            menu.append(mi)
        if note is not None:
            item("Editar nota…", lambda: self.edit_note(note))
            item("Ir a la nota", lambda: self.view.select_note(note, scroll=True))
            item("Copiar texto de la nota", lambda: (self.view.select_note(note), self.copy()))
            menu.append(Gtk.SeparatorMenuItem())
            item("Eliminar nota", lambda: (self.view.select_note(None), self.doc.remove_note(note)))
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(event)

    def _on_view_context(self, view, event, note):
        if note is not None:
            self._note_menu(event, note)
            return
        if view.selected_image is not None:
            page, px, py = view.to_page(event.x, event.y)
            img = view.selected_image[1]
            x, y, w, h = img[2]
            if page == view.selected_image[0] and x <= px <= x + w and y <= py <= y + h:
                self._image_menu(event)
                return
        menu = Gtk.Menu()

        def item(label, action, target=None):
            mi = Gtk.MenuItem(label=label)
            mi.set_action_name(action)
            if target is not None:
                mi.set_action_target_value(GLib.Variant.new_string(target))
            menu.append(mi)
        if self.view.selection:
            item("Copiar", "win.copy")
            for t in ("Highlight", "Underline", "StrikeOut"):
                item({"Highlight": "Resaltar", "Underline": "Subrayar", "StrikeOut": "Tachar"}[t], "win.new-note", t)
            item("Buscar «%s»" % (self.view.selected_text().strip()[:30]), "win.find")
            item("Leer en voz alta", "win.speak")
            menu.append(Gtk.SeparatorMenuItem())
            item("Sustituir el texto…", "win.replace-text")
            item("Tapar con blanco", "win.whiteout")
            item("Censura definitiva…", "win.redact")
            menu.append(Gtk.SeparatorMenuItem())
        if self.view.area:
            item("Copiar área como imagen", "win.copy-area")
            item("Tomar captura", "win.snapshot")
            item("Zoom a la selección", "win.zoom-selection")
            menu.append(Gtk.SeparatorMenuItem())
            item("Recortar esta página a la selección", "win.crop-page")
            item("Recortar todas a la selección", "win.crop-all")
            menu.append(Gtk.SeparatorMenuItem())
            item("Añadir texto aquí…", "win.add-text")
            item("Insertar imagen aquí…", "win.image-insert")
            item("Tapar con blanco", "win.whiteout")
            item("Censura definitiva…", "win.redact")
            menu.append(Gtk.SeparatorMenuItem())
        item("Pegar", "win.paste")
        item("Nueva nota de texto", "win.new-note", "FreeText")
        item("Nueva nota anclada", "win.new-note", "Note")
        menu.append(Gtk.SeparatorMenuItem())
        item("Atrás", "win.back")
        item("Adelante", "win.forward")
        menu.append(Gtk.SeparatorMenuItem())
        item("Acercar", "win.zoom-in")
        item("Alejar", "win.zoom-out")
        item("Zoom para ajustar", "win.zoom-fit")
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(event)

    # ------------------------------------------------------------------
    # diálogos

    def goto_page_dialog(self):
        if self.doc is None:
            return
        self.page_entry.grab_focus()
        self.page_entry.select_region(0, -1)

    def show_info(self):
        if self.doc is None:
            return
        d = self.doc.doc
        dlg = Gtk.Dialog(title="Información del documento", transient_for=self, modal=True)
        dlg.add_button("Cerrar", Gtk.ResponseType.CLOSE)
        grid = Gtk.Grid(column_spacing=14, row_spacing=6, margin=14)
        dlg.get_content_area().add(grid)

        def date(t):
            try:
                return GLib.DateTime.new_from_unix_local(t).format("%d/%m/%Y %H:%M") if t and t > 0 else ""
            except Exception:
                return ""
        w, h = self.doc.sizes[self.view.current_page]
        size = os.path.getsize(self.doc.path) if os.path.exists(self.doc.path) else 0
        rows = [
            ("Archivo", self.doc.path), ("Título", d.get_title() or ""), ("Autor", d.get_author() or ""),
            ("Asunto", d.get_subject() or ""), ("Palabras clave", d.get_keywords() or ""),
            ("Creador", d.get_creator() or ""), ("Productor", d.get_producer() or ""),
            ("Creado", date(d.get_creation_date())), ("Modificado", date(d.get_modification_date())),
            ("Versión PDF", d.get_pdf_version_string() or ""), ("Páginas", str(self.doc.n_pages)),
            ("Tamaño de página", f"{w * 25.4 / 72:.0f} × {h * 25.4 / 72:.0f} mm ({w:.0f} × {h:.0f} pt)"),
            ("Tamaño del archivo", f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1048576:.1f} MB"),
            ("Notas de Skim", f"{len(self.doc.notes)}  ({self.doc.notes_source})"),
        ]
        for k, (lab, val) in enumerate(rows):
            l1 = Gtk.Label(label=lab, xalign=1)
            l1.get_style_context().add_class("dim-label")
            l2 = Gtk.Label(label=val, xalign=0, selectable=True, wrap=True, max_width_chars=60)
            grid.attach(l1, 0, k, 1, 1)
            grid.attach(l2, 1, k, 1, 1)
        dlg.show_all()
        dlg.run()
        dlg.destroy()

    def _ask_password(self, path):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.OK_CANCEL,
                                text=f"«{os.path.basename(path)}» está protegido con contraseña.")
        entry = Gtk.Entry(visibility=False, activates_default=True)
        dlg.get_message_area().pack_start(entry, False, False, 0)
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.show_all()
        r = dlg.run()
        pw = entry.get_text()
        dlg.destroy()
        return pw if r == Gtk.ResponseType.OK else None

    def error(self, text, detail=""):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                              buttons=Gtk.ButtonsType.CLOSE, text=text)
        if detail:
            d.format_secondary_text(detail)
        d.run()
        d.destroy()

    def info_msg(self, text):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.CLOSE, text=text)
        d.run()
        d.destroy()

    def confirm(self, text, detail, ok_label):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION, text=text)
        d.format_secondary_text(detail)
        d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, ok_label, Gtk.ResponseType.OK)
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.OK

    # ------------------------------------------------------------------
    # cierre

    def _on_delete(self, w, event):
        if self.doc is not None and self.doc.dirty:
            d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                                  text=f"¿Guardar los cambios en las notas de «{os.path.basename(self.doc.path)}»?")
            d.format_secondary_text("Si no los guarda, se perderán.")
            d.add_buttons("Cerrar sin guardar", 1, "Cancelar", 0, "Guardar", 2)
            d.set_default_response(2)
            r = d.run()
            d.destroy()
            if r == 0 or r == Gtk.ResponseType.DELETE_EVENT:
                return True
            if r == 2 and not self.save():
                return True
        self._remember_state()
        if not self.is_maximized() and self._fs_state is None:
            w_, h_ = self.get_size()
            settings["window_width"], settings["window_height"] = w_, h_
        if self.contents.get_visible():
            settings["left_width"] = self.lpaned.get_position()
        if self.notes_pane.get_visible():
            settings["right_width"] = max(self.rpaned.get_allocated_width() - self.rpaned.get_position(), 150)
        settings.save()
        if self.monitor is not None:
            self.monitor.cancel()
        return False


def _prect(x0, y0, x1, y1):
    r = Poppler.Rectangle()
    r.x1, r.y1, r.x2, r.y2 = x0, y0, x1, y1
    return r
