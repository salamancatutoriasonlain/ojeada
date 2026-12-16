"""Prueba automática de Ojeada (se usa al compilar en Windows y macOS):

    ojeada --self-test informe.txt

Crea un PDF de prueba, lo abre, dibuja páginas, edita el PDF, guarda notas,
abre la ventana principal y el catálogo, y escribe el resultado en el informe.
Sale con código 0 si todo ha ido bien."""

import os
import sys
import tempfile
import traceback

import cairo
from gi.repository import GLib, Gtk


def _make_pdf(path):
    surf = cairo.PDFSurface(path, 595, 842)
    cr = cairo.Context(surf)
    for k in range(4):
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.set_source_rgb(0.1, 0.2, 0.6)
        cr.rectangle(60, 60, 475, 120)
        cr.fill()
        cr.set_source_rgb(0, 0, 0)
        cr.select_font_face("Sans")
        cr.set_font_size(28)
        cr.move_to(70, 260)
        cr.show_text(f"Ojeada - pagina {k + 1}")
        surf.show_page()
    surf.finish()


def run(app, report):
    lines, ok = [], [True]

    def check(name, func):
        try:
            r = func()
            lines.append(f"OK    {name}" + (f": {r}" if r not in (None, True) else ""))
        except Exception:  # noqa: BLE001
            ok[0] = False
            lines.append(f"FALLO {name}\n" + traceback.format_exc())

    from . import __version__, catalog_render, pdfedit, speech, synctex
    from .document import Document
    lines.append(f"Ojeada {__version__} · Python {sys.version.split()[0]} · {sys.platform} · "
                 f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}")
    tmp = tempfile.mkdtemp(prefix="ojeada-test-")
    pdf = os.path.join(tmp, "prueba.pdf")
    state = {}

    check("crear PDF de prueba", lambda: _make_pdf(pdf))

    def open_doc():
        state["doc"] = Document(pdf)
        return f"{state['doc'].n_pages} páginas"
    check("abrir con Poppler y pikepdf", open_doc)

    def render():
        surf = catalog_render.render_surface({"src": 0}, catalog_render.Sources(state["doc"]._source_bytes()), size=200)
        return f"{surf.get_width()}×{surf.get_height()}"
    check("dibujar una página", render)

    def edit():
        plan = [{"src": 0, "crop": (0, 0, 0.5, 1)}, {"src": 1, "resize": {"w": 842, "h": 595, "mode": "scale"}},
                {"merge": [{"src": 2}, {"src": 3, "rotate": 90}], "cols": 2, "rows": 1, "margin": 10,
                 "cell": (595, 842)}]
        data = pdfedit.rebuild(state["doc"]._source_bytes(), plan)
        out = os.path.join(tmp, "editado.pdf")
        with open(out, "wb") as fh:
            fh.write(data)
        return f"{len(data)} bytes"
    check("editar páginas (recortar, tamaño, fusionar)", edit)

    def notes():
        d = state["doc"]
        n = d.new_note("Note", 0, (100, 100, 20, 20))
        n.contents = "Prueba de nota con acentos: áéíóú ñ"
        d.add_note(n)
        warnings = d.save()
        d2 = Document(pdf)
        assert len(d2.notes) == 1 and "ñ" in d2.notes[0].contents, "la nota no se ha recuperado"
        return "; ".join(warnings) or "guardadas y leídas"
    check("guardar y leer notas", notes)

    check("voz", lambda: speech.engine_name(speech.engine()))
    check("SyncTeX", lambda: synctex.synctex_cmd() or "no instalado (opcional)")

    def window():
        w = app.open_path(pdf)
        state["win"] = w
        assert w.doc is not None, "no se abrió el documento"
        return w.get_title()
    check("ventana principal", window)

    def finish():
        def catalog():
            from .organizer import Organizer
            o = Organizer(state["win"], state["win"].doc, lambda plan: None)
            o.dirty = False
            o.destroy()
        check("catálogo de páginas", catalog)
        lines.append("RESULTADO: " + ("todo correcto" if ok[0] else "HAY FALLOS"))
        text = "\n".join(lines) + "\n"
        if report:
            with open(report, "w", encoding="utf-8") as fh:
                fh.write(text)
        try:
            print(text)
        except Exception:  # noqa: BLE001
            pass
        app.exit_code = 0 if ok[0] else 1
        for w in list(app.get_windows()):
            w.destroy()
        app.quit()
        return False
    GLib.timeout_add(1500, finish)
