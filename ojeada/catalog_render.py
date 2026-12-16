"""Modelo de los elementos del catálogo de páginas y su dibujo.

Un elemento es un dict como los del plan de pdfedit.rebuild:
página base ("src", "file"+"fpage", "image", "blank" o "merge") y, encima,
"crop" (fracciones visuales), "resize" y "rotate", aplicados en ese orden.

Las miniaturas se dibujan en un hilo aparte con sus propios documentos de
Poppler, así la ventana no se bloquea (como hace PDF Arranger)."""

import json
import math
import threading
from collections import OrderedDict

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Poppler  # noqa: E402

IMAGE_DPI = 150          # las imágenes se convierten en páginas a 150 ppp
MM = 72 / 25.4


def clean(item):
    """Copia sin las claves internas (las que empiezan por «_»)."""
    out = {}
    for k, v in item.items():
        if k.startswith("_"):
            continue
        if k == "merge":
            v = [clean(x) for x in v]
        elif isinstance(v, dict):
            v = dict(v)
        elif isinstance(v, list):
            v = list(v)
        out[k] = v
    return out


def item_key(item):
    return json.dumps(clean(item), sort_keys=True, default=str)


def is_plain(item):
    return not (item.get("crop") or item.get("resize") or item.get("merge"))


# -- tamaños ------------------------------------------------------------------

def base_size(item, sizes):
    """Tamaño visual (pt) de la página base. `sizes(item)` da el de src/file/image."""
    if item.get("merge"):
        cols, rows = int(item.get("cols", 2)), int(item.get("rows", 1))
        m = float(item.get("margin", 0))
        cw, ch = item["cell"]
        return cols * cw + (cols + 1) * m, rows * ch + (rows + 1) * m
    if item.get("src") is not None or item.get("file") or item.get("image"):
        return sizes(item)
    return tuple(item.get("blank", (595.28, 841.89)))


def stage_size(item, sizes):
    """Tamaño tras recorte y cambio de tamaño, antes del giro."""
    w, h = base_size(item, sizes)
    if item.get("crop"):
        u0, v0, u1, v1 = item["crop"]
        w, h = w * (u1 - u0), h * (v1 - v0)
    rz = item.get("resize")
    if rz:
        if "scale" in rz:
            w, h = w * rz["scale"], h * rz["scale"]
        else:
            w, h = rz["w"], rz["h"]
    return w, h


def visual_size(item, sizes):
    w, h = stage_size(item, sizes)
    if int(item.get("rotate", 0) or 0) % 180:
        w, h = h, w
    return w, h


def cell_position(k, cols, rows, item):
    if item.get("horizontal", True):
        c, r = k % cols, k // cols
    else:
        r, c = k % rows, k // rows
    if not item.get("ltr", True):
        c = cols - 1 - c
    if not item.get("ttb", True):
        r = rows - 1 - r
    return c, r


def unrotate_frac(frac, rot):
    """Rectángulo en fracciones visuales (tras girar `rot`) → antes del giro."""
    u0, v0, u1, v1 = frac
    pts = []
    for u, v in ((u0, v0), (u1, v1)):
        if rot == 90:
            pts.append((v, 1 - u))
        elif rot == 180:
            pts.append((1 - u, 1 - v))
        elif rot == 270:
            pts.append((1 - v, u))
        else:
            pts.append((u, v))
    (a, b), (c, d) = pts
    return min(a, c), min(b, d), max(a, c), max(b, d)


def compose_crop(old, new):
    if not old:
        return tuple(new)
    u0, v0, u1, v1 = old
    w, h = u1 - u0, v1 - v0
    return (u0 + new[0] * w, v0 + new[1] * h, u0 + new[2] * w, v0 + new[3] * h)


# -- dibujo ---------------------------------------------------------------------

class Sources:
    """Documentos de Poppler propios de un hilo."""

    def __init__(self, doc_bytes):
        self.doc_bytes = doc_bytes
        self.main = None
        self.files = {}
        self.images = {}

    def page(self, item):
        if item.get("src") is not None:
            if self.main is None:
                self.main = Poppler.Document.new_from_bytes(GLib.Bytes.new(self.doc_bytes), None)
            return self.main.get_page(item["src"])
        path = item["file"]
        d = self.files.get(path)
        if d is None:
            d = Poppler.Document.new_from_file(Gio.File.new_for_path(path).get_uri(), None)
            self.files[path] = d
        return d.get_page(item.get("fpage", 0))

    def image(self, path):
        pix = self.images.get(path)
        if pix is None:
            pix = GdkPixbuf.Pixbuf.new_from_file(path)
            if len(self.images) > 8:
                self.images.clear()
            self.images[path] = pix
        return pix


def drawer(item, src):
    """(ancho, alto, función que dibuja el elemento en [0,ancho]×[0,alto])."""
    if item.get("merge"):
        cols, rows = int(item.get("cols", 2)), int(item.get("rows", 1))
        m = float(item.get("margin", 0))
        cw, ch = item["cell"]
        W, H = cols * cw + (cols + 1) * m, rows * ch + (rows + 1) * m
        subs = [drawer(x, src) for x in item["merge"]]

        def draw(cr):
            for k, (sw, sh, f) in enumerate(subs):
                c, r = cell_position(k, cols, rows, item)
                x, y = m + c * (cw + m), m + r * (ch + m)
                s = min(cw / sw, ch / sh)
                cr.save()
                cr.translate(x + (cw - sw * s) / 2, y + (ch - sh * s) / 2)
                cr.scale(s, s)
                cr.rectangle(0, 0, sw, sh)
                cr.clip()
                f(cr)
                cr.restore()
        w, h = W, H
    elif item.get("src") is not None or item.get("file"):
        page = src.page(item)
        w, h = page.get_size()

        def draw(cr, page=page):
            page.render(cr)
    elif item.get("image"):
        pix = src.image(item["image"])
        iw, ih = pix.get_width(), pix.get_height()
        w, h = iw * 72 / IMAGE_DPI, ih * 72 / IMAGE_DPI

        def draw(cr, pix=pix, iw=iw, w=w):
            cr.save()
            cr.scale(w / iw, w / iw)
            Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
            cr.paint()
            cr.restore()
    else:
        w, h = item.get("blank", (595.28, 841.89))

        def draw(cr):
            pass

    if item.get("crop"):
        u0, v0, u1, v1 = item["crop"]
        inner, bw, bh = draw, w, h
        w, h = bw * (u1 - u0), bh * (v1 - v0)

        def draw(cr, inner=inner, bw=bw, bh=bh, u0=u0, v0=v0, w=w, h=h):
            cr.save()
            cr.rectangle(0, 0, w, h)
            cr.clip()
            cr.translate(-u0 * bw, -v0 * bh)
            inner(cr)
            cr.restore()

    rz = item.get("resize")
    if rz:
        inner, bw, bh = draw, w, h
        if "scale" in rz:
            W, H = bw * rz["scale"], bh * rz["scale"]
            sx = sy = rz["scale"]
        else:
            W, H = rz["w"], rz["h"]
            mode = rz.get("mode", "scale")
            if mode == "stretch":
                sx, sy = W / bw, H / bh
            elif mode == "none":
                sx = sy = 1.0
            else:
                sx = sy = min(W / bw, H / bh)

        def draw(cr, inner=inner, bw=bw, bh=bh, W=W, H=H, sx=sx, sy=sy):
            cr.save()
            cr.rectangle(0, 0, W, H)
            cr.clip()
            cr.translate((W - bw * sx) / 2, (H - bh * sy) / 2)
            cr.scale(sx, sy)
            inner(cr)
            cr.restore()
        w, h = W, H

    rot = int(item.get("rotate", 0) or 0) % 360
    if rot:
        inner, bw, bh = draw, w, h
        if rot % 180:
            w, h = bh, bw

        def draw(cr, inner=inner, bw=bw, bh=bh, rot=rot):
            cr.save()
            if rot == 90:
                cr.translate(bh, 0)
            elif rot == 180:
                cr.translate(bw, bh)
            else:
                cr.translate(0, bw)
            cr.rotate(math.radians(rot))
            inner(cr)
            cr.restore()
    return w, h, draw


def render_surface(item, src, size=None, scale=None, alpha=False):
    """Dibuja el elemento con el lado mayor de `size` px, o a `scale` px por punto."""
    w, h, draw = drawer(item, src)
    s = scale if scale is not None else size / max(w, h)
    tw, th = max(int(round(w * s)), 1), max(int(round(h * s)), 1)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32 if alpha else cairo.FORMAT_RGB24, tw, th)
    cr = cairo.Context(surf)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.scale(tw / w, th / h)
    draw(cr)
    surf.flush()
    return surf


def framed(surf_or_pix, stripe=None):
    """Miniatura con borde y sombra; franja de color para páginas de otros archivos."""
    if isinstance(surf_or_pix, cairo.ImageSurface):
        w, h = surf_or_pix.get_width(), surf_or_pix.get_height()
    else:
        w, h = surf_or_pix.get_width(), surf_or_pix.get_height()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w + 8, h + 8)
    cr = cairo.Context(surf)
    for k, a in ((4, 0.06), (3, 0.08), (2, 0.12)):
        cr.set_source_rgba(0, 0, 0, a)
        cr.rectangle(4 - k + 2, 4 - k + 3, w + 2 * k - 2, h + 2 * k - 2)
        cr.fill()
    if isinstance(surf_or_pix, cairo.ImageSurface):
        cr.set_source_surface(surf_or_pix, 4, 4)
    else:
        Gdk.cairo_set_source_pixbuf(cr, surf_or_pix, 4, 4)
    cr.paint()
    cr.set_source_rgba(0, 0, 0, 0.35)
    cr.set_line_width(1)
    cr.rectangle(3.5, 3.5, w + 1, h + 1)
    cr.stroke()
    if stripe is not None:
        cr.set_source_rgba(*stripe, 0.9)
        cr.rectangle(4, h + 1, w, 3)
        cr.fill()
    surf.flush()
    return Gdk.pixbuf_get_from_surface(surf, 0, 0, w + 8, h + 8)


def placeholder(w, h, size, stripe=None):
    s = size / max(w, h)
    tw, th = max(int(round(w * s)), 1), max(int(round(h * s)), 1)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, tw, th)
    cr = cairo.Context(surf)
    cr.set_source_rgb(0.97, 0.97, 0.97)
    cr.paint()
    return framed(surf, stripe)


# -- hilo de dibujo ---------------------------------------------------------------

class ThumbWorker:
    """Dibuja miniaturas en segundo plano. `on_ready(dict clave→pixbuf)` se llama
    en el hilo principal con los resultados agrupados."""

    def __init__(self, doc_bytes, on_ready, stripe_for):
        self.src = Sources(doc_bytes)
        self.on_ready = on_ready
        self.stripe_for = stripe_for
        self.cache = OrderedDict()
        self.jobs = []            # [(clave, elemento, tamaño)]
        self.results = {}
        self.cond = threading.Condition()
        self.alive = True
        self._flush_id = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def get(self, key):
        pix = self.cache.get(key)
        if pix is not None:
            self.cache.move_to_end(key)
        return pix

    def schedule(self, jobs):
        """Sustituye la cola por `jobs` (ordenados por prioridad)."""
        with self.cond:
            seen = set()
            self.jobs = []
            for key, item, size in jobs:
                if key in seen or key in self.cache:
                    continue
                seen.add(key)
                self.jobs.append((key, clean(item), size))
            self.cond.notify()

    def stop(self):
        with self.cond:
            self.alive = False
            self.jobs = []
            self.cond.notify()

    def _run(self):
        while True:
            with self.cond:
                while self.alive and not self.jobs:
                    self.cond.wait()
                if not self.alive:
                    return
                key, item, size = self.jobs.pop(0)
            try:
                surf = render_surface(item, self.src, size=size)
                pix = framed(surf, self.stripe_for(item))
            except Exception:
                pix = None
            if pix is None:
                continue
            with self.cond:
                self.results[key] = pix
                if self._flush_id is None:
                    self._flush_id = GLib.timeout_add(40, self._flush)

    def _flush(self):
        with self.cond:
            res, self.results = self.results, {}
            self._flush_id = None
        for k, v in res.items():
            self.cache[k] = v
        while len(self.cache) > 3000:
            self.cache.popitem(last=False)
        if res and self.alive:
            self.on_ready(res)
        return False
