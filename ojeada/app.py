"""Aplicación GTK: ventanas por documento, atajos de teclado y diálogos generales."""

import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, __version__  # noqa: E402
from .settings import settings              # noqa: E402

ACCELS = {
    "win.open": ["<Primary>o"], "win.save": ["<Primary>s"], "win.save-as": ["<Primary><Shift>s"],
    "win.export": ["<Primary>e"], "win.print": ["<Primary>p"], "win.info": ["<Primary>i"],
    "win.close": ["<Primary>w"], "app.quit": ["<Primary>q"],
    "win.undo": ["<Primary>z"], "win.redo": ["<Primary><Shift>z", "<Primary>y"],
    "win.copy": ["<Primary>c"], "win.select-all": ["<Primary>a"], "win.select-none": ["<Primary><Shift>a"],
    "win.find": ["<Primary>f"], "win.find-next": ["<Primary>g", "F3"], "win.find-previous": ["<Primary><Shift>g", "<Shift>F3"],
    "win.left-pane": ["F9"], "win.right-pane": ["<Shift>F9"],
    "win.fullscreen": ["F11"], "win.presentation": ["F5", "<Primary><Alt>p"], "win.reading-bar": ["<Primary>r"],
    "win.zoom-in": ["<Primary>plus", "<Primary>equal", "<Primary>KP_Add"],
    "win.zoom-out": ["<Primary>minus", "<Primary>KP_Subtract"], "win.zoom-actual": ["<Primary>0"],
    "win.fit-page": ["<Primary>9"], "win.auto-scale": ["<Primary>8"], "win.zoom-selection": ["<Primary><Shift>0"],
    "win.rotate-left": ["<Primary>Left"], "win.rotate-right": ["<Primary>Right"],
    "win.next-page": ["<Primary>Page_Down"], "win.previous-page": ["<Primary>Page_Up"],
    "win.first-page": ["<Primary>Home"], "win.last-page": ["<Primary>End"],
    "win.back": ["<Alt>Left"], "win.forward": ["<Alt>Right"], "win.goto-page": ["<Primary>l"],
    "win.edit-note": ["<Primary><Shift>e"],
    "win.tool::text": ["<Primary>1"], "win.tool::move": ["<Primary>2"], "win.tool::magnify": ["<Primary>3"],
    "win.tool::select": ["<Primary>4"], "win.tool::note": ["<Primary>5"],
    "win.new-note::FreeText": ["<Primary><Alt>1"], "win.new-note::Note": ["<Primary><Alt>2"],
    "win.new-note::Circle": ["<Primary><Alt>3"], "win.new-note::Square": ["<Primary><Alt>4"],
    "win.new-note::Highlight": ["<Primary><Alt>5"], "win.new-note::Underline": ["<Primary><Alt>6"],
    "win.new-note::StrikeOut": ["<Primary><Alt>7"], "win.new-note::Line": ["<Primary><Alt>8"],
    "win.new-note::Ink": ["<Primary><Alt>9"],
    "win.cut": ["<Primary>x"], "win.paste": ["<Primary>v"], "win.preferences": ["<Primary>comma"],
    "win.snapshot": ["<Primary><Shift>n"], "win.add-bookmark": ["<Primary>d"],
    "win.mark-page": ["<Primary><Shift>m"], "win.goto-mark": ["<Primary><Alt>m"],
    "win.organize": ["<Primary><Shift>o"], "win.speak": ["<Primary><Shift>r"],
    "win.crop-page": ["<Primary><Shift>c"], "win.rotate-page-left": ["<Primary><Shift>Left"],
    "win.rotate-page-right": ["<Primary><Shift>Right"], "win.insert-blank": ["<Primary><Shift>b"],
}

SHORTCUTS = [
    ("Documento", [("<Primary>o", "Abrir"), ("<Primary>s", "Guardar las notas"), ("<Primary>e", "Exportar"),
                   ("<Primary>p", "Imprimir"), ("<Primary>i", "Información"), ("<Primary>w", "Cerrar")]),
    ("Navegación", [("Page_Down space", "Bajar una pantalla"), ("<Primary>Page_Down", "Página siguiente"),
                    ("<Primary>Page_Up", "Página anterior"), ("<Primary>Home <Primary>End", "Primera / última página"),
                    ("<Alt>Left <Alt>Right", "Atrás / adelante"), ("<Primary>l", "Ir a página")]),
    ("Vista", [("<Primary>plus <Primary>minus", "Acercar / alejar"), ("<Primary>0", "Tamaño real"),
               ("<Primary>8", "Ajustar al ancho de página"), ("<Primary>9", "Ajustar a la página completa"), ("F9 <Shift>F9", "Panel de contenido / de notas"),
               ("F11", "Pantalla completa"), ("F5", "Presentación"), ("<Primary>r", "Barra de lectura")]),
    ("Herramientas y notas", [("<Primary>1", "Texto"), ("<Primary>2", "Desplazamiento"), ("<Primary>3", "Lupa (Mayús: más grande)"),
                              ("<Primary>4", "Selección de área"), ("<Primary>5", "Nota"),
                              ("<Primary><Alt>1", "Nueva nota de texto"), ("<Primary><Alt>5", "Resaltar la selección"),
                              ("Delete", "Eliminar la nota seleccionada"), ("<Primary>f", "Buscar")]),
    ("Edición y páginas", [("<Primary>x <Primary>c <Primary>v", "Cortar / copiar / pegar notas"),
                           ("<Primary><Shift>o", "Catálogo de páginas"), ("<Primary><Shift>b", "Insertar página en blanco"),
                           ("<Primary><Shift>Left <Primary><Shift>Right", "Girar la página (en el PDF)"),
                           ("<Primary><Shift>c", "Recortar la página a la selección")]),
    ("Otros", [("<Primary><Shift>n", "Tomar captura"), ("<Primary>d", "Añadir a marcadores"),
               ("<Primary><Shift>m", "Marcar la página"), ("<Primary><Shift>r", "Leer en voz alta"),
               ("<Primary>comma", "Preferencias")]),
]


class OjeadaApp(Gtk.Application):
    def __init__(self):
        flags = Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        if sys.platform.startswith("win") or "--self-test" in sys.argv:
            # Windows no tiene bus de sesión D-Bus: cada ventana, su proceso
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id=APP_ID, flags=flags)
        GLib.set_application_name(APP_NAME)
        GLib.set_prgname("ojeada")

    def do_startup(self):
        Gtk.Application.do_startup(self)
        Gtk.Window.set_default_icon_name("ojeada")
        for name, cb in (("quit", self._quit), ("about", self._about), ("shortcuts", self._shortcuts)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", cb)
            self.add_action(a)
        for action, keys in ACCELS.items():
            self.set_accels_for_action(action, keys)

    def do_activate(self):
        win = self.get_active_window()
        if win is None:
            from .window import DocumentWindow
            win = DocumentWindow(self)
        win.present()

    def do_open(self, files, n_files, hint):
        for f in files:
            path = f.get_path()
            if path:
                self.open_path(path)

    def do_command_line(self, cmdline):
        """ojeada [archivos…]  |  ojeada --displayline LÍNEA archivo.pdf [archivo.tex]"""
        args = cmdline.get_arguments()[1:]
        cwd = cmdline.get_cwd() or os.getcwd()

        def absp(p):
            if p.startswith("file://"):
                p = GLib.filename_from_uri(p)[0]
            return os.path.normpath(os.path.join(cwd, p))
        if args and args[0] in ("--displayline", "-displayline"):
            rest = [a for a in args[1:] if a not in ("-r", "-b", "-g", "--revert", "--background", "--readingbar")]
            if len(rest) < 2:
                cmdline.printerr_literal("Uso: ojeada --displayline LÍNEA archivo.pdf [archivo.tex]\n")
                return 1
            try:
                line = int(rest[0])
            except ValueError:
                cmdline.printerr_literal("La línea debe ser un número.\n")
                return 1
            pdf = absp(rest[1])
            tex = absp(rest[2]) if len(rest) > 2 else None
            win = self.open_path(pdf)
            if win is not None and win.doc is not None:
                GLib.timeout_add(250, lambda: win.display_line(line, tex) and False)
            return 0
        if args and args[0] == "--self-test":
            from . import selftest
            selftest.run(self, absp(args[1]) if len(args) > 1 else None)
            return 0
        if args and args[0] in ("--version", "-v"):
            cmdline.print_literal(f"{APP_NAME} {__version__}\n")
            return 0
        if args and args[0] in ("--help", "-h"):
            cmdline.print_literal("Uso: ojeada [ARCHIVO.pdf…]\n"
                                  "     ojeada --displayline LÍNEA ARCHIVO.pdf [ARCHIVO.tex]   (SyncTeX)\n")
            return 0
        files = [a for a in args if not a.startswith("-")]
        if not files:
            self.activate()
        for f in files:
            self.open_path(absp(f))
        return 0

    def open_path(self, path, from_window=None):
        from .window import DocumentWindow
        path = os.path.abspath(path)
        for w in self.get_windows():
            if isinstance(w, DocumentWindow) and w.doc is not None and w.doc.path == path:
                w.present()
                return w
        target = None
        if from_window is not None and from_window.doc is None:
            target = from_window
        else:
            for w in self.get_windows():
                if isinstance(w, DocumentWindow) and w.doc is None:
                    target = w
                    break
        if target is None:
            target = DocumentWindow(self)
        target.present()
        if not target.open_file(path) and target.doc is None and len(self.get_windows()) > 1:
            target.destroy()
        return target

    def ask_open(self, parent=None):
        dlg = Gtk.FileChooserNative.new("Abrir PDF", parent, Gtk.FileChooserAction.OPEN, "_Abrir", "_Cancelar")
        dlg.set_select_multiple(True)
        f = Gtk.FileFilter()
        f.set_name("Documentos PDF")
        f.add_mime_type("application/pdf")
        f.add_pattern("*.pdf")
        f.add_pattern("*.PDF")
        dlg.add_filter(f)
        fa = Gtk.FileFilter()
        fa.set_name("Todos los archivos")
        fa.add_pattern("*")
        dlg.add_filter(fa)
        if parent is not None and parent.doc is not None:
            dlg.set_current_folder(os.path.dirname(parent.doc.path))
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            for path in dlg.get_filenames():
                self.open_path(path, parent)

    def _quit(self, *_a):
        for w in list(self.get_windows()):
            if w.emit("delete-event", None):
                return
            w.destroy()
        settings.save()
        self.quit()

    def _about(self, *_a):
        d = Gtk.AboutDialog(transient_for=self.get_active_window(), modal=True)
        d.set_program_name(APP_NAME)
        d.set_version(__version__)
        d.set_logo_icon_name("ojeada")
        d.set_comments("Lector y editor de PDF para Linux inspirado en Skim.\n"
                       "Las notas son compatibles con Skim para macOS.")
        d.set_authors(["Cuco R. Estampa <empunto@hotmail.com>"])
        d.set_copyright("© 2026 Cuco R. Estampa <empunto@hotmail.com>\n"
                        "Iconos y formato de notas basados en Skim\n"
                        "© Christiaan Hofman, Adam Maxwell y colaboradores (licencia BSD)")
        d.set_license_type(Gtk.License.GPL_3_0)
        d.set_website("https://skim-app.sourceforge.io/")
        d.set_website_label("Skim, el original para macOS")
        d.run()
        d.destroy()

    def _shortcuts(self, *_a):
        win = Gtk.ShortcutsWindow(transient_for=self.get_active_window(), modal=True)
        section = Gtk.ShortcutsSection(visible=True, section_name="main", max_height=12)
        for title, items in SHORTCUTS:
            g = Gtk.ShortcutsGroup(visible=True, title=title)
            for accel, label in items:
                g.add(Gtk.ShortcutsShortcut(visible=True, accelerator=accel, title=label))
            section.add(g)
        win.add(section)
        win.show_all()


def main(argv=None):
    app = OjeadaApp()
    app.exit_code = None
    status = app.run(argv if argv is not None else sys.argv)
    return app.exit_code if app.exit_code is not None else status
