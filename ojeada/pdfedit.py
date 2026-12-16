"""Operaciones que modifican el PDF (con pikepdf): páginas e imágenes.

Todas reciben los bytes del PDF y devuelven los bytes nuevos; el documento
los mantiene en memoria hasta que se guarda.
"""

import io
import zlib

import pikepdf
from pikepdf import Array, Dictionary, Name


def _open(src):
    return pikepdf.open(io.BytesIO(src))


def _save(pdf):
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------
# páginas


def delete_pages(src, indices):
    with _open(src) as pdf:
        for i in sorted(set(indices), reverse=True):
            if 0 <= i < len(pdf.pages) and len(pdf.pages) > 1:
                del pdf.pages[i]
        return _save(pdf)


def insert_blank(src, at, size):
    with _open(src) as pdf:
        w, h = size
        page = pikepdf.Page(pdf.make_indirect(Dictionary(
            Type=Name.Page, MediaBox=Array([0, 0, w, h]), Resources=Dictionary(), Contents=pdf.make_stream(b""))))
        pdf.pages.insert(at, page)
        return _save(pdf)


def insert_pdf(src, at, other_path, password=""):
    with _open(src) as pdf, pikepdf.open(other_path, password=password) as other:
        n = len(other.pages)
        for k, page in enumerate(other.pages):
            pdf.pages.insert(at + k, page)
        return _save(pdf), n


def move_page(src, i, j):
    with _open(src) as pdf:
        n = len(pdf.pages)
        if not (0 <= i < n and 0 <= j < n) or i == j:
            return src
        order = list(range(n))
        order.insert(j, order.pop(i))
    return rebuild(src, [{"src": k} for k in order])


def extract_pages(src, indices):
    with _open(src) as pdf:
        new = pikepdf.new()
        for i in indices:
            if 0 <= i < len(pdf.pages):
                new.pages.append(pdf.pages[i])
        out = io.BytesIO()
        new.save(out)
        return out.getvalue()


# --------------------------------------------------------------------------
# imágenes


def image_xobject(pdf, path):
    """Crea un XObject de imagen a partir de un archivo (JPEG tal cual; el resto, sin pérdidas)."""
    from PIL import Image
    with open(path, "rb") as fh:
        raw = fh.read()
    img = Image.open(io.BytesIO(raw))
    w, h = img.size
    if img.format == "JPEG" and img.mode in ("RGB", "L", "CMYK"):
        cs = {"RGB": Name.DeviceRGB, "L": Name.DeviceGray, "CMYK": Name.DeviceCMYK}[img.mode]
        xo = pdf.make_stream(raw, Type=Name.XObject, Subtype=Name.Image, Width=w, Height=h,
                             ColorSpace=cs, BitsPerComponent=8, Filter=Name.DCTDecode)
        if img.mode == "CMYK":
            xo.Decode = Array([1, 0, 1, 0, 1, 0, 1, 0])
        return xo, w, h
    alpha = None
    if img.mode in ("RGBA", "LA", "P", "PA"):
        img = img.convert("RGBA")
        alpha = img.getchannel("A")
        if alpha.getextrema() == (255, 255):
            alpha = None
        img = img.convert("RGB")
    elif img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    cs = Name.DeviceGray if img.mode == "L" else Name.DeviceRGB
    xo = pdf.make_stream(zlib.compress(img.tobytes(), 9), Type=Name.XObject, Subtype=Name.Image,
                         Width=w, Height=h, ColorSpace=cs, BitsPerComponent=8, Filter=Name.FlateDecode)
    if alpha is not None:
        sm = pdf.make_stream(zlib.compress(alpha.tobytes(), 9), Type=Name.XObject, Subtype=Name.Image,
                             Width=w, Height=h, ColorSpace=Name.DeviceGray, BitsPerComponent=8,
                             Filter=Name.FlateDecode)
        xo.SMask = sm
    return xo, w, h


def _unique_name(res, base):
    xo = res.get("/XObject", {})
    k = 1
    while Name(f"/{base}{k}") in xo:
        k += 1
    return Name(f"/{base}{k}")


def _append_content(pdf, page, data):
    page.contents_add(pdf.make_stream(data), prepend=False)


def insert_image_page(src, at, path):
    with _open(src) as pdf:
        xo, w, h = image_xobject(pdf, path)
        # tamaño de página: la imagen a 150 ppp
        pw, ph = w * 72 / 150, h * 72 / 150
        page = pikepdf.Page(pdf.make_indirect(Dictionary(
            Type=Name.Page, MediaBox=Array([0, 0, pw, ph]),
            Resources=Dictionary(XObject=Dictionary(Im1=xo)),
            Contents=pdf.make_stream(f"q {pw:.3f} 0 0 {ph:.3f} 0 0 cm /Im1 Do Q".encode()))))
        pdf.pages.insert(at, page)
        return _save(pdf)


def place_image(src, i, path, rect):
    """Dibuja una imagen sobre la página i en rect = [x0, y0, x1, y1] (coordenadas PDF)."""
    with _open(src) as pdf:
        page = pdf.pages[i]
        xo, w, h = image_xobject(pdf, path)
        x0, y0, x1, y1 = rect
        bw, bh = x1 - x0, y1 - y0
        s = min(bw / w, bh / h)
        dw, dh = w * s, h * s
        dx, dy = x0 + (bw - dw) / 2, y0 + (bh - dh) / 2
        if "/Resources" not in page.obj:
            page.obj.Resources = Dictionary()
        res = page.obj.Resources
        if "/XObject" not in res:
            res.XObject = Dictionary()
        name = _unique_name(res, "OjIm")
        res.XObject[name] = xo
        # aislar el contenido anterior para que su estado gráfico no afecte a la imagen
        page.contents_coalesce()
        page.contents_add(pdf.make_stream(b"q\n"), prepend=True)
        _append_content(pdf, page, f"\nQ q {dw:.3f} 0 0 {dh:.3f} {dx:.3f} {dy:.3f} cm {name} Do Q".encode())
        return _save(pdf)


def _mul(a, b):
    # matrices PDF [a b c d e f]: a·b
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


def images_on_page(src_or_pdf, i):
    """Imágenes dibujadas en la página: [(nombre, ocurrencia, [x0, y0, x1, y1], ancho, alto)]."""
    own = not isinstance(src_or_pdf, pikepdf.Pdf)
    pdf = _open(src_or_pdf) if own else src_or_pdf
    try:
        page = pdf.pages[i]
        xobjs = page.obj.get("/Resources", {}).get("/XObject", {})
        ctm = [1, 0, 0, 1, 0, 0]
        stack = []
        out = []
        count = {}
        for operands, op in pikepdf.parse_content_stream(page):
            o = str(op)
            if o == "q":
                stack.append(ctm)
            elif o == "Q":
                ctm = stack.pop() if stack else [1, 0, 0, 1, 0, 0]
            elif o == "cm" and len(operands) == 6:
                ctm = _mul([float(v) for v in operands], ctm)
            elif o == "Do" and operands:
                name = operands[0]
                xo = xobjs.get(name)
                if xo is None or xo.get("/Subtype") != Name.Image:
                    continue
                k = count.get(str(name), 0)
                count[str(name)] = k + 1
                pts = [(ctm[0] * x + ctm[2] * y + ctm[4], ctm[1] * x + ctm[3] * y + ctm[5])
                       for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                out.append((str(name), k, [min(xs), min(ys), max(xs), max(ys)],
                            int(xo.get("/Width", 0)), int(xo.get("/Height", 0))))
        return out
    except Exception:
        return []
    finally:
        if own:
            pdf.close()


def extract_image(src, i, name):
    """Devuelve (bytes, extensión) de la imagen `name` de la página i."""
    from pikepdf import PdfImage
    with _open(src) as pdf:
        xo = pdf.pages[i].obj.Resources.XObject[Name(name)]
        img = PdfImage(xo)
        buf = io.BytesIO()
        ext = img.extract_to(stream=buf)
        return buf.getvalue(), ext


def image_as_pil(src, i, name):
    from pikepdf import PdfImage
    with _open(src) as pdf:
        xo = pdf.pages[i].obj.Resources.XObject[Name(name)]
        return PdfImage(xo).as_pil_image()


def remove_image(src, i, name, occurrence):
    with _open(src) as pdf:
        page = pdf.pages[i]
        ops = pikepdf.parse_content_stream(page)
        out = []
        k = 0
        for operands, op in ops:
            if str(op) == "Do" and operands and str(operands[0]) == name:
                if k == occurrence:
                    k += 1
                    continue
                k += 1
            out.append((operands, op))
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(out))
        return _save(pdf)


def replace_image(src, i, name, path):
    """Sustituye la imagen (todas sus apariciones) por otra, ajustada al mismo hueco."""
    with _open(src) as pdf:
        page = pdf.pages[i]
        res = page.obj.Resources.XObject
        new, w, h = image_xobject(pdf, path)
        res[Name(name)] = new
        return _save(pdf)


# --------------------------------------------------------------------------
# texto


def document_text(doc):
    parts = []
    for i in range(doc.n_pages):
        t = doc.pages[i].get_text() or ""
        parts.append(f"— Página {doc.page_label(i)} —\n{t.strip()}\n")
    return "\n".join(parts)


# --------------------------------------------------------------------------
# reorganización completa (organizador de páginas)


def _inherited(obj, key):
    for _ in range(30):
        if obj is None:
            return None
        if key in obj:
            return obj[key]
        obj = obj.get("/Parent")
    return None


def _effective_box(page):
    """Caja visible (x0, y0, x1, y1) y rotación de una página."""
    box = _inherited(page.obj, "/CropBox") or _inherited(page.obj, "/MediaBox") or Array([0, 0, 612, 792])
    x0, y0, x1, y1 = [float(v) for v in box]
    rot = _inherited(page.obj, "/Rotate")
    try:
        rot = int(rot) % 360 if rot is not None else 0
    except (TypeError, ValueError):
        rot = 0
    if rot not in (0, 90, 180, 270):
        rot = 0
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), rot


def _vis_to_pdf(box, rot, u, v):
    """Punto visual (u, v en fracciones, v hacia abajo) → coordenadas PDF."""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    if rot == 90:
        return x0 + v * W, y0 + u * H
    if rot == 180:
        return x1 - u * W, y0 + v * H
    if rot == 270:
        return x1 - v * W, y1 - u * H
    return x0 + u * W, y1 - v * H


def _fresh(new):
    """Sustituye la última página por una copia propia de su diccionario, para
    poder modificarla sin afectar a duplicados que compartan el objeto."""
    pg = new.pages[-1]
    obj = pg.obj
    d = Dictionary()
    for k in obj.keys():
        if k != "/Parent":
            d[k] = obj[k]
    for key in ("/Resources", "/MediaBox", "/CropBox", "/Rotate"):
        if key not in d:
            val = _inherited(obj, key)
            if val is not None:
                d[key] = val
    if "/Annots" in d:
        d.Annots = Array([new.make_indirect(Dictionary({k: a[k] for k in a.keys() if k != "/P"}))
                          for a in d.Annots if isinstance(a, Dictionary)])
    del new.pages[-1]
    new.pages.append(pikepdf.Page(new.make_indirect(d)))
    return new.pages[-1]


def _apply_crop(page, frac):
    box, rot = _effective_box(page)
    u0, v0, u1, v1 = frac
    pts = [_vis_to_pdf(box, rot, u, v) for u in (u0, u1) for v in (v0, v1)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    page.obj.CropBox = Array([min(xs), min(ys), max(xs), max(ys)])
    for k in ("/TrimBox", "/BleedBox", "/ArtBox"):
        if k in page.obj:
            del page.obj[k]


def _apply_resize(new, page, resize):
    """Cambia el tamaño de la página. resize = {"w", "h" (pt, visuales), "mode"}
    con mode "scale" (proporcional), "stretch" o "none" (márgenes), o {"scale": f}."""
    box, rot = _effective_box(page)
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    if "scale" in resize:
        f = float(resize["scale"])
        W, H, mode = bw * f, bh * f, "stretch"
    else:
        W, H, mode = float(resize["w"]), float(resize["h"]), resize.get("mode", "scale")
        if rot % 180:
            W, H = H, W
    if mode == "stretch":
        sx, sy = W / bw, H / bh
    elif mode == "none":
        sx = sy = 1.0
    else:
        sx = sy = min(W / bw, H / bh)
    tx = (W - bw * sx) / 2 - x0 * sx
    ty = (H - bh * sy) / 2 - y0 * sy
    page.contents_coalesce()
    page.contents_add(new.make_stream(f"q {sx:.6f} 0 0 {sy:.6f} {tx:.4f} {ty:.4f} cm\n".encode()), prepend=True)
    page.contents_add(new.make_stream(b"\nQ\n"), prepend=False)
    page.obj.MediaBox = Array([0, 0, W, H])
    for k in ("/CropBox", "/TrimBox", "/BleedBox", "/ArtBox"):
        if k in page.obj:
            del page.obj[k]
    if "/Annots" in page.obj:
        for an in page.obj.Annots:
            try:
                r = [float(v) for v in an.Rect]
                an.Rect = Array([r[0] * sx + tx, r[1] * sy + ty, r[2] * sx + tx, r[3] * sy + ty])
            except Exception:
                pass


def _merge_sheet(new, item, build):
    """Crea una hoja con varias páginas colocadas en cuadrícula (n-up)."""
    cols, rows = int(item.get("cols", 2)), int(item.get("rows", 1))
    m = float(item.get("margin", 0))
    cw, ch = item["cell"]
    W, H = cols * cw + (cols + 1) * m, rows * ch + (rows + 1) * m
    forms = []
    for sub in item["merge"]:
        build(sub)
        pg = new.pages[-1]
        forms.append(pg.as_form_xobject())
        del new.pages[-1]
    xobjs = Dictionary()
    ops = b""
    for k, fx in enumerate(forms):
        c, r = _cell_position(k, cols, rows, item)
        x = m + c * (cw + m)
        y = H - (m + (r + 1) * ch + r * m)
        name = Name(f"/Pg{k}")
        xobjs[name] = new.make_indirect(fx) if not fx.is_indirect else fx
        ops += pikepdf.Page(new.make_indirect(Dictionary(Type=Name.Page, MediaBox=Array([0, 0, W, H])))) \
            .calc_form_xobject_placement(xobjs[name], name, pikepdf.Rectangle(x, y, x + cw, y + ch)) + b"\n"
    new.pages.append(pikepdf.Page(new.make_indirect(Dictionary(
        Type=Name.Page, MediaBox=Array([0, 0, W, H]), Resources=Dictionary(XObject=xobjs),
        Contents=new.make_stream(ops)))))


def _cell_position(k, cols, rows, item):
    """Columna y fila (desde arriba-izquierda) de la k-ésima página de la hoja."""
    if item.get("horizontal", True):
        c, r = k % cols, k // cols
    else:
        r, c = k % rows, k // rows
    if not item.get("ltr", True):
        c = cols - 1 - c
    if not item.get("ttb", True):
        r = rows - 1 - r
    return c, r


def rebuild(src, plan, extra_files=None):
    """Construye el documento según `plan`: lista de dicts
    {"src": índice | None, "file": ruta, "fpage": n, "blank": (w, h), "image": ruta,
     "merge": [subelementos] (+ cols, rows, margin, cell, horizontal, ltr, ttb),
     "crop": (u0, v0, u1, v1), "resize": {...}, "rotate": grados}.
    Orden de aplicación: página base → recorte → tamaño → giro.
    Devuelve los bytes del nuevo PDF."""
    with _open(src) as pdf:
        new = pikepdf.new()
        others = {}

        def build(item):
            if item.get("merge"):
                _merge_sheet(new, item, build)
            elif item.get("src") is not None:
                new.pages.append(pdf.pages[item["src"]])
            elif item.get("file"):
                path = item["file"]
                if path not in others:
                    others[path] = pikepdf.open(path)
                new.pages.append(others[path].pages[item.get("fpage", 0)])
            elif item.get("image"):
                xo, w, h = image_xobject(new, item["image"])
                pw, ph = w * 72 / 150, h * 72 / 150
                new.pages.append(pikepdf.Page(new.make_indirect(Dictionary(
                    Type=Name.Page, MediaBox=Array([0, 0, pw, ph]),
                    Resources=Dictionary(XObject=Dictionary(Im1=xo)),
                    Contents=new.make_stream(f"q {pw:.3f} 0 0 {ph:.3f} 0 0 cm /Im1 Do Q".encode())))))
            else:
                w, h = item.get("blank", (595.28, 841.89))
                new.pages.append(pikepdf.Page(new.make_indirect(Dictionary(
                    Type=Name.Page, MediaBox=Array([0, 0, w, h]), Resources=Dictionary(),
                    Contents=new.make_stream(b"")))))
            rot = int(item.get("rotate", 0) or 0) % 360
            if item.get("crop") or item.get("resize") or rot:
                pg = _fresh(new)
                if item.get("crop"):
                    _apply_crop(pg, item["crop"])
                if item.get("resize"):
                    _apply_resize(new, pg, item["resize"])
                if rot:
                    _box, cur = _effective_box(pg)
                    pg.obj.Rotate = (cur + rot) % 360

        try:
            for item in plan:
                build(item)
            # conservar los metadatos del original
            try:
                new.docinfo = new.copy_foreign(pdf.docinfo)
            except Exception:
                pass
            out = io.BytesIO()
            new.save(out)
            return out.getvalue()
        finally:
            for o in others.values():
                o.close()


def split(src, ranges, base_path):
    """Guarda cada intervalo [(a, b)] (índices incluidos) como archivo aparte. Devuelve las rutas."""
    paths = []
    for k, (a, b) in enumerate(ranges, 1):
        data = extract_pages(src, list(range(a, b + 1)))
        path = f"{base_path}-{k:02d}.pdf"
        with open(path, "wb") as fh:
            fh.write(data)
        paths.append(path)
    return paths


# --------------------------------------------------------------------------
# edición del contenido de la página


def _inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return [1, 0, 0, 1, 0, 0]
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return [ia, ib, ic, id_, -(e * ia + f * ic), -(e * ib + f * id_)]


def transform_image(src, i, name, occurrence, old_box, new_box):
    """Mueve/redimensiona una aparición de una imagen: de old_box a new_box (cajas PDF)."""
    ox0, oy0, ox1, oy1 = old_box
    nx0, ny0, nx1, ny1 = new_box
    sx = (nx1 - nx0) / max(ox1 - ox0, 1e-6)
    sy = (ny1 - ny0) / max(oy1 - oy0, 1e-6)
    # T (en espacio de página): lleva old_box a new_box
    T = [sx, 0, 0, sy, nx0 - ox0 * sx, ny0 - oy0 * sy]
    with _open(src) as pdf:
        page = pdf.pages[i]
        ctm = [1, 0, 0, 1, 0, 0]
        stack = []
        out = []
        k = 0
        for operands, op in pikepdf.parse_content_stream(page):
            o = str(op)
            if o == "q":
                stack.append(ctm)
            elif o == "Q":
                ctm = stack.pop() if stack else [1, 0, 0, 1, 0, 0]
            elif o == "cm" and len(operands) == 6:
                ctm = _mul([float(v) for v in operands], ctm)
            elif o == "Do" and operands and str(operands[0]) == name:
                if k == occurrence:
                    # CTM' = M × CTM = CTM × T  =>  M = CTM × T × CTM⁻¹
                    M = _mul(_mul(ctm, T), _inv(ctm))
                    out.append(([], pikepdf.Operator("q")))
                    out.append(([float(v) for v in M], pikepdf.Operator("cm")))
                    out.append((operands, op))
                    out.append(([], pikepdf.Operator("Q")))
                    k += 1
                    continue
                k += 1
            out.append((operands, op))
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(out))
        return _save(pdf)


def _page_append(pdf, page, ops, res_fonts=None):
    """Añade operaciones al final de la página, aisladas del estado gráfico anterior."""
    if "/Resources" not in page.obj:
        page.obj.Resources = Dictionary()
    res = page.obj.Resources
    if res_fonts:
        if "/Font" not in res:
            res.Font = Dictionary()
        for k, v in res_fonts.items():
            res.Font[k] = v
    page.contents_coalesce()
    page.contents_add(pdf.make_stream(b"q\n"), prepend=True)
    page.contents_add(pdf.make_stream(b"\nQ\n" + ops), prepend=False)


def cover_boxes(src, i, boxes, color=(1, 1, 1)):
    """Tapa zonas (cajas PDF) con un rectángulo de color."""
    with _open(src) as pdf:
        page = pdf.pages[i]
        r, g, b = color
        ops = f"q {r:.3f} {g:.3f} {b:.3f} rg ".encode()
        for x0, y0, x1, y1 in boxes:
            ops += f"{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f} re ".encode()
        ops += b"f Q\n"
        _page_append(pdf, page, ops)
        return _save(pdf)


_BASE14 = {"Helvetica": "Helvetica", "Times": "Times-Roman", "Courier": "Courier",
           "Helvetica-Bold": "Helvetica-Bold", "Times-Bold": "Times-Bold"}


def _esc(text):
    b = text.encode("cp1252", "replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def write_text(src, i, lines, x, y_top, size, font="Helvetica", color=(0, 0, 0), cover=None, leading=1.18):
    """Escribe texto permanente en la página (fuente estándar PDF). Opcionalmente tapa antes `cover`."""
    with _open(src) as pdf:
        page = pdf.pages[i]
        base = _BASE14.get(font, "Helvetica")
        fname = Name("/OjF" + base.replace("-", ""))
        fdict = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/" + base),
                                             Encoding=Name.WinAnsiEncoding))
        ops = b""
        if cover:
            ops += b"q 1 1 1 rg "
            for x0, y0, x1, y1 in cover:
                ops += f"{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f} re ".encode()
            ops += b"f Q\n"
        r, g, b = color
        ops += f"q BT {fname} {size:.2f} Tf {r:.3f} {g:.3f} {b:.3f} rg ".encode()
        yy = y_top - size * 0.8
        for line in lines:
            ops += f"1 0 0 1 {x:.3f} {yy:.3f} Tm (".encode() + _esc(line) + b") Tj "
            yy -= size * leading
        ops += b"ET Q\n"
        _page_append(pdf, page, ops, {fname: fdict})
        return _save(pdf)


def rasterize_redact(src, i, render_png, page_box):
    """Censura definitiva: sustituye la página por una imagen (sin texto debajo)."""
    with _open(src) as pdf:
        page = pdf.pages[i]
        from PIL import Image
        img = Image.open(io.BytesIO(render_png)).convert("RGB")
        w, h = img.size
        xo = pdf.make_stream(zlib.compress(img.tobytes(), 6), Type=Name.XObject, Subtype=Name.Image,
                             Width=w, Height=h, ColorSpace=Name.DeviceRGB, BitsPerComponent=8,
                             Filter=Name.FlateDecode)
        x0, y0, x1, y1 = page_box
        page.obj.Resources = Dictionary(XObject=Dictionary(Im1=xo))
        page.obj.Contents = pdf.make_stream(
            f"q {x1 - x0:.3f} 0 0 {y1 - y0:.3f} {x0:.3f} {y0:.3f} cm /Im1 Do Q".encode())
        for key in ("/Annots",):
            if key in page.obj:
                del page.obj[key]
        return _save(pdf)


def flatten_notes(src, notes):
    """Incrusta las notas como anotaciones y las aplana en el contenido de la página."""
    from skimnotes_linux import pdfnotes as P
    with _open(src) as pdf:
        P.embed_notes(pdf, notes)
        pdf.flatten_annotations(mode="all")
        return _save(pdf)


def optimize(src, max_dpi=150, quality=80):
    """Reduce el tamaño: recomprime en JPEG las imágenes grandes y comprime los objetos."""
    from PIL import Image
    from pikepdf import PdfImage
    with _open(src) as pdf:
        done = set()
        for page in pdf.pages:
            for name, raw in list(page.images.items()):
                if raw.objgen in done:
                    continue
                done.add(raw.objgen)
                try:
                    if "/SMask" in raw or raw.get("/ImageMask", False):
                        continue
                    img = PdfImage(raw).as_pil_image()
                    if img.mode not in ("RGB", "L"):
                        img = img.convert("RGB")
                    w, h = img.size
                    limit = 1600 if max_dpi >= 150 else 1100
                    if max(w, h) > limit:
                        s = limit / max(w, h)
                        img = img.resize((max(int(w * s), 1), max(int(h * s), 1)), Image.LANCZOS)
                    buf = io.BytesIO()
                    img.save(buf, "JPEG", quality=quality, optimize=True)
                    if buf.tell() >= len(raw.read_raw_bytes()):
                        continue
                    raw.write(buf.getvalue(), filter=Name.DCTDecode)
                    raw.Width, raw.Height = img.size
                    raw.ColorSpace = Name.DeviceGray if img.mode == "L" else Name.DeviceRGB
                    raw.BitsPerComponent = 8
                    for key in ("/DecodeParms", "/Decode"):
                        if key in raw:
                            del raw[key]
                except Exception:
                    continue
        out = io.BytesIO()
        pdf.remove_unreferenced_resources()
        pdf.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        return out.getvalue()
