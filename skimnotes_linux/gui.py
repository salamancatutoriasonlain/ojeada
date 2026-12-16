"""Notas de Skim: pequeña aplicación gráfica (Tk) para ver y gestionar las
notas de Skim de un PDF en Linux."""

import datetime
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__
from . import notes as N
from . import storage as S

APP_NAME = "Notas de Skim"


def _fmt_date(d):
    if isinstance(d, datetime.datetime):
        local = d.replace(tzinfo=datetime.timezone.utc).astimezone()
        return local.strftime("%d/%m/%Y %H:%M")
    return ""


def _hex(color):
    c = N.normalize_color(color)
    if not c:
        return None
    r, g, b, _ = (max(0.0, min(1.0, v)) for v in c)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


class App:
    def __init__(self, root, path=None):
        self.root = root
        self.path = None
        self.notes = []
        self.source = S.NotesSource.NONE
        root.title(APP_NAME)
        root.geometry("900x600")
        root.minsize(640, 400)
        self._icon()
        self._build()
        if path:
            self.open(path)
        else:
            self._update_state()

    # -- interfaz ----------------------------------------------------------

    def _icon(self):
        for base in (os.path.dirname(__file__), sys.prefix + "/share/icons/hicolor/256x256/apps",
                     "/usr/share/icons/hicolor/256x256/apps"):
            p = os.path.join(base, "skimnotes.png")
            if os.path.isfile(p):
                try:
                    self._img = tk.PhotoImage(file=p)
                    self.root.iconphoto(True, self._img)
                except tk.TclError:
                    pass
                break

    def _build(self):
        style = ttk.Style()
        if "clam" in style.theme_names() and style.theme_use() in ("default", "classic"):
            style.theme_use("clam")

        bar = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        bar.pack(fill="x")
        self.btn_open = ttk.Button(bar, text="Abrir…", command=self.ask_open)
        self.btn_open.pack(side="left")

        self.mb_export = ttk.Menubutton(bar, text="Exportar")
        menu = tk.Menu(self.mb_export, tearoff=False)
        menu.add_command(label="Notas como texto (.txt)…", command=lambda: self.export("text"))
        menu.add_command(label="Notas como RTF (.rtf)…", command=lambda: self.export("rtf"))
        menu.add_command(label="Archivo de notas de Skim (.skim)…", command=lambda: self.export("skim"))
        self.mb_export["menu"] = menu
        self.mb_export.pack(side="left", padx=(6, 0))

        self.btn_embed = ttk.Button(bar, text="Crear PDF con las notas incrustadas…", command=self.embed)
        self.btn_embed.pack(side="left", padx=(6, 0))
        self.btn_unembed = ttk.Button(bar, text="Convertir anotaciones en notas…", command=self.unembed)
        self.btn_unembed.pack(side="left", padx=(6, 0))

        self.mb_more = ttk.Menubutton(bar, text="Más")
        more = tk.Menu(self.mb_more, tearoff=False)
        more.add_command(label="Importar notas desde un archivo .skim…", command=self.import_skim)
        more.add_command(label="Guardar las notas en los atributos del PDF", command=self.adopt)
        more.add_separator()
        more.add_command(label="Eliminar las notas del PDF…", command=self.remove)
        more.add_separator()
        more.add_command(label="Acerca de", command=self.about)
        self.more_menu = more
        self.mb_more["menu"] = more
        self.mb_more.pack(side="right")

        paned = ttk.PanedWindow(self.root, orient="vertical")
        paned.pack(fill="both", expand=True, padx=8, pady=4)

        top = ttk.Frame(paned)
        cols = ("page", "type", "contents", "date")
        self.tree = ttk.Treeview(top, columns=cols, show="headings", selectmode="browse")
        for c, label, w, anchor in (("page", "Pág.", 50, "e"), ("type", "Tipo", 140, "w"),
                                     ("contents", "Contenido", 480, "w"), ("date", "Modificada", 130, "w")):
            self.tree.heading(c, text=label)
            self.tree.column(c, width=w, anchor=anchor, stretch=(c == "contents"))
        sb = ttk.Scrollbar(top, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        paned.add(top, weight=3)

        bottom = ttk.Frame(paned)
        meta = ttk.Frame(bottom)
        meta.pack(fill="x", pady=(4, 2))
        self.swatch = tk.Canvas(meta, width=16, height=16, highlightthickness=1, highlightbackground="#888")
        self.swatch.pack(side="left", padx=(0, 6))
        self.meta_label = ttk.Label(meta, text="")
        self.meta_label.pack(side="left")
        self.detail = tk.Text(bottom, height=8, wrap="word", relief="flat", padx=6, pady=6, font="TkTextFont")
        self.detail.pack(fill="both", expand=True)
        self.detail.configure(state="disabled")
        paned.add(bottom, weight=2)

        self.status = ttk.Label(self.root, anchor="w", padding=(8, 2, 8, 6))
        self.status.pack(fill="x")

        self.root.bind("<Control-o>", lambda e: self.ask_open())
        self.root.bind("<Control-q>", lambda e: self.root.destroy())

    def _update_state(self):
        is_pdf = self.path is not None and S.ext(self.path) in (S.PDF_EXTENSION, S.PDFD_EXTENSION)
        has = bool(self.notes)
        self.mb_export.state(["!disabled"] if has else ["disabled"])
        self.btn_embed.state(["!disabled"] if (is_pdf and has and not S.is_bundle(self.path)) else ["disabled"])
        self.btn_unembed.state(["!disabled"] if (is_pdf and not S.is_bundle(self.path)) else ["disabled"])
        self.more_menu.entryconfigure(0, state="normal" if is_pdf else "disabled")
        adopt = is_pdf and has and self.source in (S.NotesSource.APPLEDOUBLE, S.NotesSource.SIDECAR)
        self.more_menu.entryconfigure(1, state="normal" if adopt else "disabled")
        self.more_menu.entryconfigure(3, state="normal" if (is_pdf and has) else "disabled")
        if self.path is None:
            self.status.configure(text="Abra un PDF (o un archivo .skim) para ver sus notas de Skim.")
        else:
            n = len(self.notes)
            txt = f"{os.path.basename(self.path)} — {n} nota{'s' if n != 1 else ''}"
            if n:
                txt += f" (origen: {self.source})"
            self.status.configure(text=txt)
        self.root.title(f"{os.path.basename(self.path)} — {APP_NAME}" if self.path else APP_NAME)

    # -- datos -------------------------------------------------------------

    def ask_open(self):
        p = filedialog.askopenfilename(parent=self.root, title="Abrir",
                                       filetypes=[("PDF y notas de Skim", "*.pdf *.PDF *.skim"),
                                                  ("PDF", "*.pdf *.PDF"), ("Notas de Skim", "*.skim"),
                                                  ("Todos los archivos", "*")])
        if p:
            self.open(p)

    def open(self, path):
        path = os.path.abspath(path)
        try:
            notes, source = S.read_notes(path, with_source=True)
        except (S.NotesError, N.NotesFormatError, OSError) as e:
            messagebox.showerror(APP_NAME, f"No se pudieron leer las notas de\n{path}\n\n{e}", parent=self.root)
            return
        self.path, self.notes, self.source = path, notes or [], source
        self.refresh()

    def reload(self):
        if self.path:
            self.open(self.path)

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        order = sorted(range(len(self.notes)), key=lambda i: (N.page_index(self.notes[i]),
                                                             -N.rect_from_string(self.notes[i].get("bounds"))[1]))
        for i in order:
            n = self.notes[i]
            typ = N.note_type(n)
            contents = n.get("contents") if isinstance(n.get("contents"), str) else ""
            if not contents:
                contents = N.note_text(n)
            self.tree.insert("", "end", iid=str(i), values=(
                N.page_index(n) + 1, N.TYPE_NAMES_ES.get(typ, typ),
                " ".join(contents.split())[:200], _fmt_date(n.get("modificationDate"))))
        self._show(None)
        self._update_state()

    def on_select(self, _event=None):
        sel = self.tree.selection()
        self._show(self.notes[int(sel[0])] if sel else None)

    def _show(self, note):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.swatch.delete("all")
        if note is None:
            self.meta_label.configure(text="")
        else:
            parts = [N.TYPE_NAMES_ES.get(N.note_type(note), N.note_type(note)),
                     f"página {N.page_index(note) + 1}"]
            if isinstance(note.get("userName"), str) and note["userName"]:
                parts.append(f"autor: {note['userName']}")
            if note.get("modificationDate"):
                parts.append(_fmt_date(note["modificationDate"]))
            self.meta_label.configure(text=" · ".join(parts))
            col = _hex(note.get("color"))
            if col:
                self.swatch.create_rectangle(0, 0, 17, 17, fill=col, outline="")
            contents = note.get("contents") if isinstance(note.get("contents"), str) else ""
            text = N.note_text(note)
            self.detail.insert("1.0", contents + ("\n\n" + text if text else ""))
        self.detail.configure(state="disabled")

    # -- acciones ----------------------------------------------------------

    def _base(self):
        return os.path.splitext(self.path)[0]

    def export(self, fmt):
        if not self.notes:
            return
        ext = {"text": ".txt", "rtf": ".rtf", "skim": ".skim"}[fmt]
        p = filedialog.asksaveasfilename(parent=self.root, title="Exportar notas",
                                         initialdir=os.path.dirname(self.path),
                                         initialfile=os.path.basename(self._base()) + ext,
                                         defaultextension=ext)
        if not p:
            return
        try:
            if fmt == "text":
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(N.text_notes(self.notes))
            elif fmt == "rtf":
                with open(p, "wb") as fh:
                    fh.write(N.rtf_notes(self.notes))
            else:
                with open(p, "wb") as fh:
                    fh.write(N.data_from_notes(self.notes))
        except OSError as e:
            messagebox.showerror(APP_NAME, f"No se pudo guardar el archivo:\n{e.strerror or e}", parent=self.root)
            return
        self.status.configure(text=f"Exportado: {os.path.basename(p)}")

    def _warn(self, warnings):
        if warnings:
            messagebox.showwarning(APP_NAME, "\n\n".join(warnings), parent=self.root)

    def embed(self):
        from . import cli_skimpdf as C
        from . import pdfnotes as P
        out = filedialog.asksaveasfilename(parent=self.root, title="Guardar PDF con las notas incrustadas",
                                           initialdir=os.path.dirname(self.path),
                                           initialfile=os.path.basename(self._base()) + " (con notas).pdf",
                                           defaultextension=".pdf")
        if not out:
            return
        try:
            pdf = C._open(self.path)
            P.embed_notes(pdf, self.notes)
            warnings = C.write_pdf_and_notes(pdf, os.path.abspath(out), None, True)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"No se pudo crear el PDF:\n{e}", parent=self.root)
            return
        self._warn(warnings)
        messagebox.showinfo(APP_NAME, f"Listo. Las notas se ven ahora en cualquier visor de PDF:\n{out}", parent=self.root)

    def unembed(self):
        from . import cli_skimpdf as C
        from . import pdfnotes as P
        try:
            pdf = C._open(self.path)
            new = P.unembed_notes(pdf)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"No se pudo leer el PDF:\n{e}", parent=self.root)
            return
        if not new:
            messagebox.showinfo(APP_NAME, "Este PDF no tiene anotaciones que se puedan convertir en notas de Skim.", parent=self.root)
            return
        out = filedialog.asksaveasfilename(parent=self.root, title=f"Guardar PDF con {len(new)} notas de Skim",
                                           initialdir=os.path.dirname(self.path),
                                           initialfile=os.path.basename(self._base()) + " (notas Skim).pdf",
                                           defaultextension=".pdf")
        if not out:
            return
        try:
            warnings = C.write_pdf_and_notes(pdf, os.path.abspath(out), self.notes + new, True)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"No se pudo guardar el PDF:\n{e}", parent=self.root)
            return
        self._warn(warnings)
        self.open(out)

    def import_skim(self):
        p = filedialog.askopenfilename(parent=self.root, title="Importar notas de Skim",
                                       initialdir=os.path.dirname(self.path),
                                       filetypes=[("Notas de Skim", "*.skim"), ("Todos los archivos", "*")])
        if not p:
            return
        try:
            with open(p, "rb") as fh:
                data = fh.read()
            N.notes_from_data(data)
            if self.notes and not messagebox.askyesno(APP_NAME, "Las notas actuales del PDF se sustituirán. ¿Continuar?", parent=self.root):
                return
            warnings = S.write_notes_data(self.path, data)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"No se pudieron importar las notas:\n{e}", parent=self.root)
            return
        self._warn(warnings)
        self.reload()

    def adopt(self):
        try:
            warnings = S.write_notes(self.path, self.notes)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"No se pudieron guardar las notas:\n{e}", parent=self.root)
            return
        self._warn(warnings)
        self.reload()

    def remove(self):
        if not messagebox.askyesno(APP_NAME, f"¿Eliminar las {len(self.notes)} notas de Skim de este PDF?\n"
                                   "El contenido del PDF no cambia.", icon="warning", parent=self.root):
            return
        try:
            warnings = S.remove_notes(self.path)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"No se pudieron eliminar las notas:\n{e}", parent=self.root)
            return
        self._warn(warnings)
        self.reload()

    def about(self):
        messagebox.showinfo(APP_NAME, f"{APP_NAME} {__version__}\n\n"
                            "Lee, exporta e incrusta las notas que Skim (macOS) guarda en los PDF.\n"
                            "Basado en SkimNotes 1.6.6 © Christiaan Hofman y colaboradores (licencia BSD).\n\n"
                            "Herramientas de terminal: skimnotes y skimpdf.", parent=self.root)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    root = tk.Tk(className="skimnotes")
    App(root, argv[1] if len(argv) > 1 else None)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
