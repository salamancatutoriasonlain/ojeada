"""Documento PDF abierto: páginas (Poppler) y notas de Skim.

Las notas se guardan exactamente como las guarda Skim en el Mac (atributos
extendidos del PDF, mediante skimnotes_linux), así que un PDF anotado en
Ojeada se abre con sus notas en Skim y viceversa.

Coordenadas: las notas usan el sistema de Skim/PDF (puntos, origen abajo a
la izquierda de la página). Poppler dibuja con origen arriba a la izquierda;
`to_poppler` / `from_poppler` convierten entre ambos.
"""

import copy
import datetime
import os
import sys

import gi

gi.require_version("Poppler", "0.18")
from gi.repository import Gio, GLib, Poppler  # noqa: E402

from skimnotes_linux import notes as N          # noqa: E402
from skimnotes_linux import storage as S        # noqa: E402
from skimnotes_linux.rtf import text_to_rtf     # noqa: E402

# colores por omisión de Skim (InitialUserDefaults.plist)
DEFAULT_COLORS = {
    "FreeText": [1.0, 1.0, 0.427, 1.0],
    "Note": [1.0, 1.0, 0.427, 1.0],
    "Circle": [0.986, 0.0, 0.027, 1.0],
    "Square": [0.135, 1.0, 0.025, 1.0],
    "Highlight": [1.0, 1.0, 0.041, 1.0],
    "Underline": [0.057, 0.437, 0.005, 1.0],
    "StrikeOut": [0.986, 0.0, 0.027, 1.0],
    "Line": [0.0, 0.0, 0.998, 1.0],
    "Ink": [0.986, 0.0, 0.027, 1.0],
}
DEFAULT_LINE_WIDTH = {"Circle": 2.0, "Square": 2.0, "Line": 2.0, "Ink": 2.0, "FreeText": 1.0}
DEFAULT_NOTE_SIZE = (128.0, 64.0)
ANCHORED_SIZE = (16.0, 16.0)

MARKUP = {"Highlight", "Underline", "StrikeOut", "Squiggly", "MarkUp"}


class Note:
    """Una nota de Skim. `d` es el diccionario en formato plist de Skim."""

    def __init__(self, d):
        self.d = d
        self._text_cache = None

    # -- propiedades --
    @property
    def type(self):
        t = N.note_type(self.d)
        return "Note" if t in ("Text", "Stamp") else ("Highlight" if t == "MarkUp" else t)

    @property
    def page(self):
        return N.page_index(self.d)

    @page.setter
    def page(self, v):
        self.d["pageIndex"] = int(v)

    @property
    def bounds(self):
        x, y, w, h = N.rect_from_string(self.d.get("bounds"))
        if w < 0:
            x, w = x + w, -w
        if h < 0:
            y, h = y + h, -h
        return (x, y, w, h)

    @bounds.setter
    def bounds(self, r):
        self.d["bounds"] = N.string_from_rect(r)

    @property
    def color(self):
        return N.normalize_color(self.d.get("color")) or tuple(DEFAULT_COLORS.get(self.type, (1, 1, 0, 1)))

    @color.setter
    def color(self, c):
        self.d["color"] = [float(v) for v in c[:4]]

    @property
    def interior_color(self):
        return N.normalize_color(self.d.get("interiorColor"))

    @property
    def contents(self):
        c = self.d.get("contents")
        return c if isinstance(c, str) else ""

    @contents.setter
    def contents(self, s):
        self.d["contents"] = s or ""

    @property
    def text(self):
        if self._text_cache is None:
            self._text_cache = N.note_text(self.d)
        return self._text_cache

    @text.setter
    def text(self, s):
        self._text_cache = s or ""
        if s:
            self.d["text"] = text_to_rtf(s)
        else:
            self.d.pop("text", None)

    @property
    def line_width(self):
        lw = self.d.get("lineWidth")
        try:
            return float(lw) if lw is not None else DEFAULT_LINE_WIDTH.get(self.type, 1.0)
        except (TypeError, ValueError):
            return 1.0

    def touch(self):
        self.d["modificationDate"] = N.now()

    def summary(self):
        s = self.contents or self.text
        return " ".join(s.split())

    def copy(self):
        return Note(copy.deepcopy(self.d))


class Document:
    def __init__(self, path, password=None):
        self.path = os.path.abspath(path)
        self.pdf_bytes = None          # PDF reescrito (p. ej. al convertir anotaciones)
        self.pdf_modified = False
        self.password = password
        self.doc = self._load_poppler()
        self.n_pages = self.doc.get_n_pages()
        self._measure()
        self.notes = []
        self.notes_source = S.NotesSource.NONE
        self.load_warnings = []
        self.dirty = False
        self.undo_stack = []
        self.redo_stack = []
        self.listeners = []
        self.load_notes()

    def _measure(self):
        self.pages = [self.doc.get_page(i) for i in range(self.n_pages)]
        self.sizes = [p.get_size() for p in self.pages]
        self._box = []          # caja de recorte (x0, y0, x1, y1) en coordenadas PDF
        for p in self.pages:
            try:
                r = p.get_crop_box()
                self._box.append((min(r.x1, r.x2), min(r.y1, r.y2), max(r.x1, r.x2), max(r.y1, r.y2)))
            except Exception:
                w, h = p.get_size()
                self._box.append((0.0, 0.0, w, h))
        self._rot = [0] * self.n_pages
        pdf = self._pike()
        if pdf is not None:
            for i, page in enumerate(pdf.pages):
                obj, rot = page.obj, 0
                for _ in range(20):
                    if obj is None:
                        break
                    if "/Rotate" in obj:
                        try:
                            rot = int(obj.Rotate) % 360
                        except (TypeError, ValueError):
                            rot = 0
                        break
                    obj = obj.get("/Parent")
                if i < self.n_pages:
                    self._rot[i] = rot if rot in (0, 90, 180, 270) else 0
        # compatibilidad con el código que usa _crop (origen arriba-izquierda sin rotación)
        self._crop = [(b[0], b[3]) for b in self._box]

    def page_rotation(self, i):
        return self._rot[i] if 0 <= i < len(self._rot) else 0

    def _replace_pdf(self, data):
        """Sustituye el PDF en memoria (se escribe al guardar)."""
        self.pdf_bytes = data
        self.pdf_modified = True
        self.close()
        self.__dict__.pop("_links", None)
        self.__dict__.pop("_images", None)
        self.doc = self._load_poppler(data)
        self.n_pages = self.doc.get_n_pages()
        self._measure()
        self.dirty = True
        self.notify("reloaded")

    def _source_bytes(self):
        if self.pdf_bytes is not None:
            return self.pdf_bytes
        with open(self.path, "rb") as fh:
            return fh.read()

    # -- recorte de páginas (CropBox) -----------------------------------

    def crop_rect_to_pdf(self, i, r):
        """Rectángulo Poppler (x, y, w, h) -> caja PDF [x0, y0, x1, y1]."""
        return self.pdf_box_from_poppler(i, r)

    def set_crop_boxes(self, boxes):
        """boxes: {página: [x0, y0, x1, y1] o None (quitar el recorte)}."""
        import io
        import pikepdf
        self.snapshot(pdf=True)
        with pikepdf.open(io.BytesIO(self._source_bytes())) as pdf:
            for i, box in boxes.items():
                page = pdf.pages[i].obj
                if box is None:
                    for key in ("/CropBox", "/TrimBox", "/BleedBox", "/ArtBox"):
                        if key in page:
                            del page[key]
                else:
                    mb = [float(v) for v in page.get("/MediaBox", [0, 0, 612, 792])]
                    x0 = max(min(box[0], box[2]), min(mb[0], mb[2]))
                    y0 = max(min(box[1], box[3]), min(mb[1], mb[3]))
                    x1 = min(max(box[0], box[2]), max(mb[0], mb[2]))
                    y1 = min(max(box[1], box[3]), max(mb[1], mb[3]))
                    if x1 - x0 < 10 or y1 - y0 < 10:
                        continue
                    page.CropBox = pikepdf.Array([x0, y0, x1, y1])
            out = io.BytesIO()
            pdf.save(out)
        self._replace_pdf(out.getvalue())

    def content_bbox(self, i, margin=8.0):
        """Caja (Poppler) que contiene todo lo dibujado en la página."""
        import cairo
        w, h = self.sizes[i]
        s = 0.75
        W, H = max(int(w * s), 1), max(int(h * s), 1)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        cr = cairo.Context(surf)
        cr.set_source_rgba(1, 1, 1, 1)
        cr.paint()
        cr.scale(s, s)
        self.pages[i].render(cr)
        surf.flush()
        data = bytes(surf.get_data())
        stride = surf.get_stride()
        white = b"\xff" * (W * 4)
        top = bottom = None
        left, right = W, -1
        for y in range(H):
            row = data[y * stride: y * stride + W * 4]
            if row == white:
                continue
            if top is None:
                top = y
            bottom = y
            l = (len(row) - len(row.lstrip(b"\xff"))) // 4
            r = W - 1 - (len(row) - len(row.rstrip(b"\xff"))) // 4
            left, right = min(left, l), max(right, r)
        if top is None:
            return None
        x0 = max(left / s - margin, 0)
        y0 = max(top / s - margin, 0)
        x1 = min((right + 1) / s + margin, w)
        y1 = min((bottom + 1) / s + margin, h)
        return (x0, y0, x1 - x0, y1 - y0)

    # -- carga ---------------------------------------------------------

    def _load_poppler(self, data=None):
        try:
            if data is not None:
                return Poppler.Document.new_from_bytes(GLib.Bytes.new(data), self.password)
            if sys.platform.startswith("win"):
                # en Windows un archivo abierto no se puede sustituir al guardar: se lee entero
                with open(self.path, "rb") as fh:
                    return Poppler.Document.new_from_bytes(GLib.Bytes.new(fh.read()), self.password)
            return Poppler.Document.new_from_file(Gio.File.new_for_path(self.path).get_uri(), self.password)
        except GLib.Error as e:
            if "encrypted" in str(e).lower() or "password" in str(e).lower() or e.code == 1:
                raise PasswordRequired() from None
            raise

    def load_notes(self):
        try:
            notes, source = S.read_notes(self.path, with_source=True)
        except Exception as e:
            notes, source = [], S.NotesSource.NONE
            self.load_warnings.append(f"No se pudieron leer las notas: {e}")
        self.notes = [Note(d) for d in (notes or []) if N.note_type(d) != "Widget"]
        self.widgets = [d for d in (notes or []) if N.note_type(d) == "Widget"]
        self.notes_source = source
        if source in (S.NotesSource.APPLEDOUBLE, S.NotesSource.SIDECAR) and self.notes:
            # vienen de fuera del PDF: al guardar se pasarán a sus atributos
            self.dirty = True

    @property
    def title(self):
        t = self.doc.get_title()
        return t if t else os.path.basename(self.path)

    def page_label(self, i):
        lab = self.pages[i].get_label() if 0 <= i < self.n_pages else None
        return lab or str(i + 1)

    def page_for_label(self, label):
        label = label.strip()
        for i in range(self.n_pages):
            if self.pages[i].get_label() == label:
                return i
        try:
            n = int(label)
            return max(0, min(self.n_pages - 1, n - 1))
        except ValueError:
            return None

    # -- enlaces (con pikepdf: los PopplerAction de los enlaces no son fiables desde Python)

    def _pike(self):
        if getattr(self, "_pikepdf", None) is None:
            import io
            import pikepdf
            try:
                if self.pdf_bytes is not None:
                    self._pikepdf = pikepdf.open(io.BytesIO(self.pdf_bytes))
                else:
                    with open(self.path, "rb") as fh:      # sin dejar el archivo abierto
                        self._pikepdf = pikepdf.open(io.BytesIO(fh.read()), password=self.password or "")
                self._page_index = {p.objgen: k for k, p in enumerate(self._pikepdf.pages)}
            except Exception:
                self._pikepdf = False
        return self._pikepdf or None

    def close(self):
        pk = getattr(self, "_pikepdf", None)
        if pk:
            try:
                pk.close()
            except Exception:
                pass
        self._pikepdf = None

    def _resolve_dest(self, pdf, dest):
        import pikepdf
        try:
            if isinstance(dest, (pikepdf.String, pikepdf.Name, str)):
                key = str(dest)
                if isinstance(dest, pikepdf.Name):
                    key = key[1:]
                found = None
                root = pdf.Root
                if "/Dests" in root and pikepdf.Name("/" + key) in root.Dests:
                    found = root.Dests[pikepdf.Name("/" + key)]
                elif "/Names" in root and "/Dests" in root.Names:
                    nt = pikepdf.NameTree(root.Names.Dests)
                    if key in nt:
                        found = nt[key]
                if found is None:
                    return None
                dest = found
            if isinstance(dest, pikepdf.Dictionary) and "/D" in dest:
                dest = dest.D
            if not isinstance(dest, pikepdf.Array) or len(dest) < 1:
                return None
            target = dest[0]
            if isinstance(target, int) or (hasattr(target, "is_integer") and not hasattr(target, "objgen")):
                page = int(target)
            else:
                page = self._page_index.get(target.objgen)
            if page is None or not (0 <= page < self.n_pages):
                return None
            y = None
            kind = str(dest[1]) if len(dest) > 1 else "/Fit"
            top = None
            if kind == "/XYZ" and len(dest) > 3 and dest[3] is not None:
                top = dest[3]
            elif kind in ("/FitH", "/FitBH") and len(dest) > 2:
                top = dest[2]
            elif kind == "/FitR" and len(dest) > 5:
                top = dest[5]
            if top is not None:
                try:
                    y = self.to_poppler(page, self._box[page][0], float(top))[1]
                except (TypeError, ValueError):
                    y = None
            return ("page", (page, y))
        except Exception:
            return None

    def outline(self):
        """Tabla de contenidos: lista de (título, página, y, hijos)."""
        pdf = self._pike()
        if pdf is None:
            return []
        import pikepdf

        def conv(items, depth=0):
            out = []
            for it in items:
                if depth > 30:
                    break
                target = None
                try:
                    if it.destination is not None:
                        target = self._resolve_dest(pdf, it.destination)
                    elif it.action is not None and str(it.action.get("/S", "")) == "/GoTo":
                        target = self._resolve_dest(pdf, it.action.D)
                except Exception:
                    target = None
                page, y = target[1] if target and target[0] == "page" else (-1, None)
                out.append((str(it.title or "").strip(), page, y, conv(it.children, depth + 1)))
            return out
        try:
            with pdf.open_outline() as ol:
                return conv(ol.root)
        except Exception:
            return []

    def links(self, i):
        cache = self.__dict__.setdefault("_links", {})
        if i in cache:
            return cache[i]
        out = []
        pdf = self._pike()
        if pdf is not None:
            import pikepdf
            try:
                page = pdf.pages[i]
                for a in page.obj.get("/Annots", []) or []:
                    if a.get("/Subtype") != pikepdf.Name.Link or "/Rect" not in a:
                        continue
                    r = [float(v) for v in a.Rect]
                    rect = self.rect_to_poppler(i, (min(r[0], r[2]), min(r[1], r[3]), abs(r[2] - r[0]), abs(r[3] - r[1])))
                    target = None
                    if "/Dest" in a:
                        target = self._resolve_dest(pdf, a.Dest)
                    elif "/A" in a:
                        act = a.A
                        st = str(act.get("/S", ""))
                        if st == "/URI" and "/URI" in act:
                            target = ("uri", str(act.URI))
                        elif st == "/GoTo" and "/D" in act:
                            target = self._resolve_dest(pdf, act.D)
                        elif st == "/Named" and "/N" in act:
                            target = ("named", str(act.N)[1:])
                        elif st in ("/GoToR", "/Launch"):
                            target = ("external", None)
                    if target is not None:
                        out.append((rect, target))
            except Exception:
                pass
        cache[i] = out
        return out

    # -- coordenadas ---------------------------------------------------

    def to_poppler(self, i, x, y):
        """Punto PDF (origen abajo-izquierda, sin rotar) -> punto Poppler (arriba-izquierda, rotado)."""
        x0, y0, x1, y1 = self._box[i]
        r = self._rot[i]
        if r == 90:
            return (y - y0, x - x0)
        if r == 180:
            return (x1 - x, y - y0)
        if r == 270:
            return (y1 - y, x1 - x)
        return (x - x0, y1 - y)

    def from_poppler(self, i, px, py):
        x0, y0, x1, y1 = self._box[i]
        r = self._rot[i]
        if r == 90:
            return (py + x0, px + y0)
        if r == 180:
            return (x1 - px, py + y0)
        if r == 270:
            return (x1 - py, y1 - px)
        return (px + x0, y1 - py)

    def _rect_map(self, f, i, r):
        x, y, w, h = r
        pts = [f(i, x, y), f(i, x + w, y), f(i, x, y + h), f(i, x + w, y + h)]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def rect_to_poppler(self, i, r):
        return self._rect_map(self.to_poppler, i, r)

    def rect_from_poppler(self, i, r):
        return self._rect_map(self.from_poppler, i, r)

    def pdf_box_from_poppler(self, i, r):
        """Rectángulo Poppler -> [x0, y0, x1, y1] PDF."""
        x, y, w, h = self.rect_from_poppler(i, r)
        return [x, y, x + w, y + h]

    # -- cambios con deshacer ------------------------------------------

    def notify(self, what="notes", note=None):
        for cb in list(self.listeners):
            cb(what, note)

    def _state(self, pdf):
        return {"notes": [n.copy() for n in self.notes],
                "pdf": (self._source_bytes(), self.pdf_modified) if pdf else None}

    def snapshot(self, pdf=False):
        """Guarda el estado para deshacer. Con pdf=True guarda también el PDF (cambios de páginas)."""
        self.undo_stack.append(self._state(pdf))
        while len(self.undo_stack) > 200:
            self.undo_stack.pop(0)
        # no acumular demasiados PDF completos en memoria
        heavy = [k for k, st in enumerate(self.undo_stack) if st["pdf"] is not None]
        for k in heavy[:-15]:
            self.undo_stack[k] = {"notes": self.undo_stack[k]["notes"], "pdf": None, "lost": True}
        self.redo_stack.clear()

    def _restore(self, st, other_stack):
        other_stack.append(self._state(st["pdf"] is not None))
        self.notes = st["notes"]
        self.dirty = True
        if st["pdf"] is not None:
            data, modified = st["pdf"]
            self._replace_pdf(data)
            self.pdf_modified = modified or self.pdf_modified
        else:
            self.notify("notes")

    def undo(self):
        if not self.undo_stack:
            return False
        self._restore(self.undo_stack.pop(), self.redo_stack)
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        self._restore(self.redo_stack.pop(), self.undo_stack)
        return True

    # -- operaciones con páginas ---------------------------------------

    def delete_pages(self, indices):
        from . import pdfedit
        indices = sorted(set(i for i in indices if 0 <= i < self.n_pages))
        if not indices or len(indices) >= self.n_pages:
            return False
        self.snapshot(pdf=True)
        data = pdfedit.delete_pages(self._source_bytes(), indices)
        keep = []
        for n in self.notes:
            if n.page in indices:
                continue
            n.page = n.page - sum(1 for i in indices if i < n.page)
            keep.append(n)
        self.notes = keep
        self.widgets = []
        self._replace_pdf(data)
        return True

    def _shift_notes(self, at, count):
        for n in self.notes:
            if n.page >= at:
                n.page = n.page + count

    def insert_blank(self, at, size=None):
        from . import pdfedit
        self.snapshot(pdf=True)
        ref = self.sizes[min(max(at - 1, 0), self.n_pages - 1)]
        data = pdfedit.insert_blank(self._source_bytes(), at, size or ref)
        self._shift_notes(at, 1)
        self._replace_pdf(data)

    def insert_pdf(self, at, path):
        from . import pdfedit
        self.snapshot(pdf=True)
        data, n = pdfedit.insert_pdf(self._source_bytes(), at, path)
        self._shift_notes(at, n)
        self._replace_pdf(data)
        return n

    def insert_image_page(self, at, path):
        from . import pdfedit
        self.snapshot(pdf=True)
        data = pdfedit.insert_image_page(self._source_bytes(), at, path)
        self._shift_notes(at, 1)
        self._replace_pdf(data)

    def move_page(self, i, j):
        from . import pdfedit
        if not (0 <= i < self.n_pages and 0 <= j < self.n_pages) or i == j:
            return
        self.snapshot(pdf=True)
        data = pdfedit.move_page(self._source_bytes(), i, j)
        order = list(range(self.n_pages))
        order.insert(j, order.pop(i))
        newpos = {old: new for new, old in enumerate(order)}
        for n in self.notes:
            n.page = newpos.get(n.page, n.page)
        self._replace_pdf(data)

    # -- imágenes --------------------------------------------------------

    def images(self, i):
        from . import pdfedit
        cache = self.__dict__.setdefault("_images", {})
        if i not in cache:
            pdf = self._pike()
            raw = pdfedit.images_on_page(pdf, i) if pdf is not None else []
            out = []
            for name, occ, box, w, h in raw:
                r = self.rect_to_poppler(i, (box[0], box[1], box[2] - box[0], box[3] - box[1]))
                out.append((name, occ, r, w, h))
            cache[i] = out
        return cache[i]

    def image_at(self, i, px, py):
        for img in reversed(self.images(i)):
            x, y, w, h = img[2]
            if x <= px <= x + w and y <= py <= y + h:
                return img
        return None

    def reorganize(self, plan):
        """Aplica un plan del organizador de páginas (ver pdfedit.rebuild)."""
        from . import pdfedit
        self.snapshot(pdf=True)
        data = pdfedit.rebuild(self._source_bytes(), plan)
        by_page = {}
        for n in self.notes:
            by_page.setdefault(n.page, []).append(n)
        used = set()
        new_notes = []
        for k, item in enumerate(plan):
            src = item.get("src")
            if src is None or item.get("crop") or item.get("resize") or item.get("merge"):
                continue      # las notas no se pueden recolocar en páginas transformadas
            for n in by_page.get(src, []):
                if (src, id(n)) in used:
                    n = n.copy()
                else:
                    used.add((src, id(n)))
                n.page = k
                new_notes.append(n)
        self.notes = new_notes
        self.widgets = []
        self._replace_pdf(data)

    def pdf_edit(self, func, *args):
        """Aplica una función de pdfedit que devuelve bytes nuevos, con deshacer."""
        self.snapshot(pdf=True)
        self._replace_pdf(func(self._source_bytes(), *args))

    def add_note(self, note, snapshot=True):
        if snapshot:
            self.snapshot()
        note.d.setdefault("modificationDate", N.now())
        self.notes.append(note)
        self.dirty = True
        self.notify("added", note)
        return note

    def remove_note(self, note, snapshot=True):
        if note not in self.notes:
            return
        if snapshot:
            self.snapshot()
        self.notes.remove(note)
        self.dirty = True
        self.notify("removed", note)

    def changed(self, note, what="changed"):
        if note is not None:
            note.touch()
            note._text_cache = None if what == "text-raw" else note._text_cache
        self.dirty = True
        self.notify(what, note)

    def notes_on_page(self, i):
        return [n for n in self.notes if n.page == i]

    # -- creación de notas ---------------------------------------------

    def new_note(self, kind, page, bounds, **extra):
        d = {"type": kind, "pageIndex": page, "bounds": N.string_from_rect(bounds),
             "color": list(DEFAULT_COLORS.get(kind, [1, 1, 0, 1])), "contents": "",
             "modificationDate": N.now()}
        user = GLib.get_real_name() or GLib.get_user_name()
        if user and user != "Unknown":
            d["userName"] = user
        if kind in DEFAULT_LINE_WIDTH:
            d["lineWidth"] = DEFAULT_LINE_WIDTH[kind]
            d["borderStyle"] = 0
        if kind == "Note":
            d["iconType"] = 0
        if kind == "FreeText":
            d["fontName"] = "Helvetica"
            d["fontSize"] = 11.0
            d["fontColor"] = [0.0, 1.0]
            d["alignment"] = 0
        if kind == "Line":
            d["startLineStyle"] = 0
            d["endLineStyle"] = 4
        d.update(extra)
        return Note(d)

    # -- guardado ------------------------------------------------------

    def notes_dicts(self):
        return [n.d for n in self.notes] + list(self.widgets)

    def save(self, path=None):
        """Guarda el PDF (si cambió) y las notas. Devuelve avisos."""
        path = os.path.abspath(path or self.path)
        warnings = []
        if self.pdf_modified and self.pdf_bytes is not None:
            tmp = path + ".ojeada-tmp"
            with open(tmp, "wb") as fh:
                fh.write(self.pdf_bytes)
            try:
                os.chmod(tmp, os.stat(self.path).st_mode & 0o7777)
            except OSError:
                pass
            os.replace(tmp, path)
        elif path != self.path:
            import shutil
            shutil.copyfile(self.path, path)
        warnings += S.write_notes(path, self.notes_dicts())
        self.path = path
        self.pdf_modified = False
        self.dirty = False
        self.notes_source = S.NotesSource.XATTR
        self.notify("saved")
        return warnings

    # -- conversión de anotaciones del PDF en notas ---------------------

    def convertible_annotation_count(self):
        n = 0
        for p in self.pages:
            for m in p.get_annot_mapping():
                if m.annot.get_annot_type() in _CONVERTIBLE:
                    n += 1
        return n

    def convert_annotations(self):
        import io
        import pikepdf
        from skimnotes_linux import pdfnotes as P
        src = self.pdf_bytes if self.pdf_bytes is not None else open(self.path, "rb").read()
        with pikepdf.open(io.BytesIO(src)) as pdf:
            new = P.unembed_notes(pdf)
            if not new:
                return 0
            out = io.BytesIO()
            pdf.save(out)
        self.snapshot(pdf=True)
        for d in new:
            self.notes.append(Note(d))
        self._replace_pdf(out.getvalue())
        return len(new)


_CONVERTIBLE = {getattr(Poppler.AnnotType, n) for n in
                ("FREE_TEXT", "TEXT", "STAMP", "CIRCLE", "SQUARE", "HIGHLIGHT", "UNDERLINE",
                 "STRIKE_OUT", "SQUIGGLY", "LINE", "INK") if hasattr(Poppler.AnnotType, n)}


class PasswordRequired(Exception):
    pass


def now():
    return datetime.datetime.now()
