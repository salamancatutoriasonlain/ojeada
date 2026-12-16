"""Notas de Skim <-> anotaciones PDF (equivale a la parte PDFKit de skimpdf).

Usa pikepdf (qpdf). Al incrustar se generan flujos de apariencia (/AP) para
que las notas se vean igual en cualquier visor (Xreader, Evince, Okular,
Firefox, Acrobat...), y en las notas de tipo Nota se guarda también la clave
/SkimContents, como hace Skim, para poder recuperarlas sin pérdidas.
"""

import datetime
import math
import re
import uuid

import pikepdf
from pikepdf import Array, Dictionary, Name, String

from . import notes as N
from .rtf import text_to_rtf
from .inkpath import smooth_segments

# Anchuras AFM (1/1000 em) de los caracteres 32..126
_HELVETICA = [278, 278, 355, 556, 556, 889, 667, 222, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 222, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_TIMES = [250, 333, 408, 500, 500, 833, 778, 333, 333, 333, 500, 564, 250, 333, 250, 278, 500, 500, 500, 500, 500, 500, 500, 500, 500, 500, 278, 278, 564, 564, 564, 444, 921, 722, 667, 667, 722, 611, 556, 722, 722, 333, 389, 722, 611, 889, 722, 722, 556, 722, 667, 556, 611, 722, 722, 944, 722, 722, 611, 333, 278, 333, 469, 500, 333, 444, 500, 444, 500, 444, 333, 500, 500, 278, 278, 500, 278, 778, 500, 500, 500, 500, 333, 389, 278, 500, 500, 722, 500, 500, 444, 480, 200, 480, 541]

ICON_NAMES = ["Comment", "Key", "Note", "Help", "NewParagraph", "Paragraph", "Insert"]
LINE_STYLES = ["None", "Square", "Circle", "Diamond", "OpenArrow", "ClosedArrow"]
BORDER_STYLES = ["S", "D", "B", "I", "U"]  # PDFBorderStyle: Solid, Dashed, Beveled, Inset, Underline

CONVERTIBLE = {"FreeText", "Text", "Stamp", "Circle", "Square", "Highlight", "Underline",
               "StrikeOut", "Squiggly", "Line", "Ink"}

KAPPA = 0.5522847498


class PDFNotesError(Exception):
    pass


# --------------------------------------------------------------------------
# utilidades


def _n(x):
    s = ("%.4f" % float(x)).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def pdf_date(dt):
    if not isinstance(dt, datetime.datetime):
        dt = N.now()
    return "D:" + dt.strftime("%Y%m%d%H%M%S") + "Z"


_DATE_RE = re.compile(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?")


def parse_pdf_date(s):
    m = _DATE_RE.match(s or "")
    if not m:
        return None
    y, mo, d, h, mi, se, tz, th, tm = m.groups()
    try:
        dt = datetime.datetime(int(y), int(mo or 1), int(d or 1), int(h or 0), int(mi or 0), int(se or 0))
    except ValueError:
        return None
    if tz in ("+", "-") and th:
        off = datetime.timedelta(hours=int(th), minutes=int(tm or 0))
        dt = dt - off if tz == "+" else dt + off
    return dt


def _color_ops(c, stroke):
    r, g, b, _a = c
    return f"{_n(r)} {_n(g)} {_n(b)} {'RG' if stroke else 'rg'}"


def _pdf_text(s):
    """Cadena de texto PDF: PDFDocEncoding si se puede, si no UTF-16."""
    return String(s or "")


def _winansi(s):
    return (s or "").encode("cp1252", "replace")


def _escape_pdf_bytes(b):
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _font_for(name):
    name = (name or "Helvetica").lower()
    if "courier" in name or "mono" in name:
        return "Courier", None
    if "times" in name or "serif" in name and "sans" not in name or "georgia" in name:
        return "Times-Roman", _TIMES
    return "Helvetica", _HELVETICA


def _text_width(text, widths, size):
    if widths is None:  # Courier
        return 0.6 * size * len(text)
    total = 0
    for ch in text:
        o = ord(ch)
        total += widths[o - 32] if 32 <= o <= 126 else 556
    return total * size / 1000.0


def _wrap(text, widths, size, maxw):
    lines = []
    for para in (text or "").split("\n"):
        words = para.split(" ")
        cur = ""
        for w in words:
            trial = w if not cur else cur + " " + w
            if _text_width(trial, widths, size) <= maxw or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


# --------------------------------------------------------------------------
# flujos de apariencia


def _ap(pdf, rect, content, resources=None):
    x1, y1, x2, y2 = rect
    d = Dictionary(Type=Name.XObject, Subtype=Name.Form, BBox=Array([x1, y1, x2, y2]))
    if resources is not None:
        d.Resources = resources
    stream = pikepdf.Stream(pdf, content.encode("latin-1"))
    for k, v in d.items():
        stream[k] = v
    return Dictionary(N=stream)


def _dash_ops(note):
    dash = note.get("dashPattern")
    style = note.get("borderStyle", 0)
    if isinstance(dash, list) and dash:
        return "[" + " ".join(_n(d) for d in dash) + "] 0 d "
    if style == 1:
        return "[3] 0 d "
    return ""


def _line_width(note, default=1.0):
    lw = note.get("lineWidth")
    try:
        return float(lw) if lw is not None else default
    except (TypeError, ValueError):
        return default


def _ellipse(x, y, w, h):
    cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2
    kx, ky = rx * KAPPA, ry * KAPPA
    return (f"{_n(cx + rx)} {_n(cy)} m "
            f"{_n(cx + rx)} {_n(cy + ky)} {_n(cx + kx)} {_n(cy + ry)} {_n(cx)} {_n(cy + ry)} c "
            f"{_n(cx - kx)} {_n(cy + ry)} {_n(cx - rx)} {_n(cy + ky)} {_n(cx - rx)} {_n(cy)} c "
            f"{_n(cx - rx)} {_n(cy - ky)} {_n(cx - kx)} {_n(cy - ry)} {_n(cx)} {_n(cy - ry)} c "
            f"{_n(cx + kx)} {_n(cy - ry)} {_n(cx + rx)} {_n(cy - ky)} {_n(cx + rx)} {_n(cy)} c ")


def _line_ending(style, tip, other, lw):
    """Operadores para un extremo de línea en `tip` (la línea viene desde `other`)."""
    if style <= 0 or style >= len(LINE_STYLES):
        return ""
    dx, dy = tip[0] - other[0], tip[1] - other[1]
    L = math.hypot(dx, dy) or 1.0
    ux, uy = dx / L, dy / L
    s = max(3 * lw, 4.0)
    name = LINE_STYLES[style]
    if name in ("OpenArrow", "ClosedArrow"):
        bx, by = tip[0] - ux * s * 1.5, tip[1] - uy * s * 1.5
        p1 = (bx - uy * s * 0.75, by + ux * s * 0.75)
        p2 = (bx + uy * s * 0.75, by - ux * s * 0.75)
        path = f"{_n(p1[0])} {_n(p1[1])} m {_n(tip[0])} {_n(tip[1])} l {_n(p2[0])} {_n(p2[1])} l "
        return path + ("h b " if name == "ClosedArrow" else "S ")
    if name == "Square":
        return f"{_n(tip[0] - s / 2)} {_n(tip[1] - s / 2)} {_n(s)} {_n(s)} re b "
    if name == "Circle":
        return _ellipse(tip[0] - s / 2, tip[1] - s / 2, s, s) + "b "
    if name == "Diamond":
        h = s / 2
        return (f"{_n(tip[0])} {_n(tip[1] + h)} m {_n(tip[0] + h)} {_n(tip[1])} l "
                f"{_n(tip[0])} {_n(tip[1] - h)} l {_n(tip[0] - h)} {_n(tip[1])} l h b ")
    return ""


# --------------------------------------------------------------------------
# incrustar: nota de Skim -> anotación PDF


def _note_to_annotation(pdf, page, note, origin):
    typ = N.note_type(note)
    if typ == N.MARKUP:
        typ = N.HIGHLIGHT
    x, y, w, h = N.rect_from_string(note.get("bounds"))
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    ox, oy = origin
    x += ox
    y += oy
    rect = (x, y, x + w, y + h)
    color = N.normalize_color(note.get("color"))
    contents = note.get("contents") if isinstance(note.get("contents"), str) else ""

    a = Dictionary(Type=Name.Annot, Rect=Array([_n_f(v) for v in rect]), F=4,
                   NM=String("skim-" + str(uuid.uuid4())), P=page.obj)
    a.M = String(pdf_date(note.get("modificationDate")))
    if isinstance(note.get("userName"), str):
        a.T = _pdf_text(note["userName"])
    if color:
        a.C = Array(list(color[:3]))
        if color[3] < 1.0:
            a.CA = color[3]
    c = color or (0.0, 0.0, 0.0, 1.0)

    lw = _line_width(note, 1.0)
    if typ in ("Circle", "Square", "Line", "Ink", "FreeText") and ("lineWidth" in note or typ != "FreeText"):
        bs = Dictionary(W=lw, S=Name("/" + BORDER_STYLES[int(note.get("borderStyle", 0)) % 5]))
        if isinstance(note.get("dashPattern"), list) and note["dashPattern"]:
            bs.D = Array(note["dashPattern"])
        a.BS = bs

    gs = ""
    if color and color[3] < 1.0:
        gs = "/GS0 gs "
    resources = Dictionary(ExtGState=Dictionary(GS0=Dictionary(CA=c[3], ca=c[3])))

    if typ in ("Square", "Circle"):
        a.Subtype = Name("/" + typ)
        if contents:
            a.Contents = _pdf_text(contents)
        ic = N.normalize_color(note.get("interiorColor"))
        if ic:
            a.IC = Array(list(ic[:3]))
        inset = lw / 2
        shape = (f"{_n(x + inset)} {_n(y + inset)} {_n(w - lw)} {_n(h - lw)} re " if typ == "Square"
                 else _ellipse(x + inset, y + inset, w - lw, h - lw))
        op = ("B" if lw > 0 else "f") if ic else ("S" if lw > 0 else "n")
        content = (f"q {gs}{_n(lw)} w {_dash_ops(note)}{_color_ops(c, True)} "
                   f"{_color_ops(ic, False) if ic else ''} {shape}{op} Q")
        a.AP = _ap(pdf, rect, content, resources)

    elif typ == "Line":
        a.Subtype = Name.Line
        if contents:
            a.Contents = _pdf_text(contents)
        sp = N.point_from_string(note.get("startPoint"))
        ep = N.point_from_string(note.get("endPoint"))
        p1 = (x + sp[0], y + sp[1])
        p2 = (x + ep[0], y + ep[1])
        a.L = Array([p1[0], p1[1], p2[0], p2[1]])
        ss, es = int(note.get("startLineStyle", 0) or 0), int(note.get("endLineStyle", 0) or 0)
        a.LE = Array([Name("/" + LINE_STYLES[ss % 6]), Name("/" + LINE_STYLES[es % 6])])
        ic = N.normalize_color(note.get("interiorColor"))
        if ic:
            a.IC = Array(list(ic[:3]))
        fill = _color_ops(ic, False) if ic else _color_ops(c, False)
        content = (f"q {gs}{_n(lw)} w 1 J {_dash_ops(note)}{_color_ops(c, True)} {fill} "
                   f"{_n(p1[0])} {_n(p1[1])} m {_n(p2[0])} {_n(p2[1])} l S [] 0 d "
                   f"{_line_ending(ss, p1, p2, lw)}{_line_ending(es, p2, p1, lw)}Q")
        a.AP = _ap(pdf, rect, content, resources)

    elif typ == "Ink":
        a.Subtype = Name.Ink
        if contents:
            a.Contents = _pdf_text(contents)
        inklist = []
        paths = []
        for plist in note.get("pointLists") or []:
            if not isinstance(plist, list):
                continue
            pts = [N.point_from_string(p) for p in plist if isinstance(p, str)]
            pts = [(x + px, y + py) for px, py in pts]
            if not pts:
                continue
            inklist.append(Array([v for p in pts for v in p]))
            seg = ""
            for sg in smooth_segments(pts) if len(pts) > 1 else [("M", pts[0]), ("L", (pts[0][0] + 0.01, pts[0][1]))]:
                if sg[0] == "M":
                    seg += f"{_n(sg[1][0])} {_n(sg[1][1])} m "
                elif sg[0] == "L":
                    seg += f"{_n(sg[1][0])} {_n(sg[1][1])} l "
                else:
                    seg += " ".join(f"{_n(v[0])} {_n(v[1])}" for v in sg[1:]) + " c "
            paths.append(seg + "S ")
        a.InkList = Array(inklist)
        content = f"q {gs}{_n(lw)} w 1 J 1 j {_dash_ops(note)}{_color_ops(c, True)} " + "".join(paths) + "Q"
        a.AP = _ap(pdf, rect, content, resources)

    elif typ in N.MARKUP_TYPES:
        a.Subtype = Name("/" + typ)
        if contents:
            a.Contents = _pdf_text(contents)
        pts = [N.point_from_string(p) for p in note.get("quadrilateralPoints") or [] if isinstance(p, str)]
        pts = [(x + px, y + py) for px, py in pts]
        if not pts:
            pts = [(x, y + h), (x + w, y + h), (x, y), (x + w, y)]
        pts = pts[:len(pts) // 4 * 4]
        a.QuadPoints = Array([v for p in pts for v in p])
        ops = []
        for i in range(0, len(pts), 4):
            p0, p1, p2, p3 = pts[i:i + 4]
            if typ == "Highlight":
                ops.append(f"{_n(p0[0])} {_n(p0[1])} m {_n(p1[0])} {_n(p1[1])} l "
                           f"{_n(p3[0])} {_n(p3[1])} l {_n(p2[0])} {_n(p2[1])} l h f ")
            else:
                qh = math.hypot(p0[0] - p2[0], p0[1] - p2[1])
                t = max(qh / 14.0, 0.5)
                if typ == "StrikeOut":
                    a0 = ((p0[0] + p2[0]) / 2, (p0[1] + p2[1]) / 2)
                    a1 = ((p1[0] + p3[0]) / 2, (p1[1] + p3[1]) / 2)
                    ops.append(f"{_n(t)} w {_n(a0[0])} {_n(a0[1])} m {_n(a1[0])} {_n(a1[1])} l S ")
                elif typ == "Squiggly":
                    n = max(int(math.hypot(p3[0] - p2[0], p3[1] - p2[1]) / (2 * t + 2)), 1)
                    seg = f"{_n(t)} w {_n(p2[0])} {_n(p2[1] + t)} m "
                    for k in range(1, n + 1):
                        fx = p2[0] + (p3[0] - p2[0]) * k / n
                        fy = p2[1] + (p3[1] - p2[1]) * k / n + (t if k % 2 == 0 else 3 * t)
                        seg += f"{_n(fx)} {_n(fy)} l "
                    ops.append(seg + "S ")
                else:  # Underline
                    ops.append(f"{_n(t)} w {_n(p2[0])} {_n(p2[1] + t)} m {_n(p3[0])} {_n(p3[1] + t)} l S ")
        if typ == "Highlight":
            resources.ExtGState.GS0.BM = Name.Multiply
            content = f"q /GS0 gs {_color_ops(c, False)} " + "".join(ops) + "Q"
        else:
            content = f"q {gs}{_color_ops(c, True)} " + "".join(ops) + "Q"
        a.AP = _ap(pdf, rect, content, resources)

    elif typ == "FreeText":
        a.Subtype = Name.FreeText
        if contents:
            a.Contents = _pdf_text(contents)
        base, widths = _font_for(note.get("fontName"))
        size = float(note.get("fontSize") or 12.0) or 12.0
        fc = N.normalize_color(note.get("fontColor")) or (0.0, 0.0, 0.0, 1.0)
        align = int(note.get("alignment", 0) or 0)   # Skim/macOS: 0 izq., 1 der., 2 centro
        q = {0: 0, 1: 2, 2: 1}.get(align, 0)          # PDF /Q: 0 izq., 1 centro, 2 der.
        a.Q = q
        a.DA = String(f"/F0 {_n(size)} Tf {_color_ops(fc, False)}")
        font = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/" + base),
                          Encoding=Name.WinAnsiEncoding)
        resources.Font = Dictionary(F0=font)
        a.DR = Dictionary(Font=Dictionary(F0=font))
        if isinstance(note.get("fontName"), str):
            a.SkimFontName = _pdf_text(note["fontName"])
        border = _line_width(note, 0.0) if "lineWidth" in note else 0.0
        pad = 2 + border
        lines = _wrap(contents, widths, size, max(w - 2 * pad, size))
        leading = size * 1.17
        ops = [f"q {gs}"]
        if border > 0 and color:
            ops.append(f"{_n(border)} w {_dash_ops(note)}{_color_ops(c, True)} "
                       f"{_n(x + border / 2)} {_n(y + border / 2)} {_n(w - border)} {_n(h - border)} re S ")
        ops.append(f"{_n(x)} {_n(y)} {_n(w)} {_n(h)} re W n BT /F0 {_n(size)} Tf {_color_ops(fc, False)} ")
        ty = y + h - pad - size * 0.85
        for line in lines:
            lwid = _text_width(line, widths, size)
            if q == 1:
                tx = x + (w - lwid) / 2
            elif q == 2:
                tx = x + w - pad - lwid
            else:
                tx = x + pad
            ops.append(f"1 0 0 1 {_n(tx)} {_n(ty)} Tm ({_escape_pdf_bytes(_winansi(line)).decode('latin-1')}) Tj ")
            ty -= leading
        ops.append("ET Q")
        a.AP = _ap(pdf, rect, "".join(ops), resources)

    elif typ in N.NOTE_TYPES:
        # Nota de Skim -> anotación /Text con el contenido completo y /SkimContents
        text = N.note_text(note)
        full = contents + ("  " + text if text else "")
        a.Subtype = Name.Text
        a.Contents = _pdf_text(full)
        a.SkimContents = _pdf_text(contents)
        icon = note.get("iconType", 0)
        try:
            a.Name = Name("/" + ICON_NAMES[int(icon)])
        except (ValueError, IndexError, TypeError):
            a.Name = Name.Comment
        a.Open = False
        if typ == N.STAMP or note.get("drawsImage"):
            a.SkimDrawsImage = True
    else:
        return None
    return a


def _n_f(v):
    return float(_n(v))


def _apply_widget(page, note, origin):
    """Rellena el campo de formulario que coincide con una nota de tipo Widget."""
    x, y, w, h = N.rect_from_string(note.get("bounds"))
    x += origin[0]
    y += origin[1]
    field = note.get("fieldName") or ""
    for annot in page.obj.get("/Annots", []) or []:
        if annot.get("/Subtype") != Name.Widget:
            continue
        t = annot.get("/T")
        if t is None and "/Parent" in annot:
            t = annot.Parent.get("/T")
        name = str(t) if t is not None else ""
        if name != field:
            continue
        r = [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])]
        if round(min(r[0], r[2])) != round(x) or round(min(r[1], r[3])) != round(y):
            continue
        target = annot if "/FT" in annot or "/Parent" not in annot else annot.Parent
        if note.get("widgetType") == 2:  # botón
            on = "Off"
            if note.get("state"):
                ap = annot.get("/AP", {}).get("/N", {})
                ons = [k for k in ap.keys() if k != "/Off"] if hasattr(ap, "keys") else []
                on = ons[0][1:] if ons else "Yes"
            target.V = Name("/" + on)
            annot.AS = Name("/" + on)
        elif isinstance(note.get("stringValue"), str):
            target.V = _pdf_text(note["stringValue"])
        return True
    return False


def embed_notes(pdf, notes):
    """Añade las notas como anotaciones del PDF abierto con pikepdf."""
    count = len(pdf.pages)
    if count == 0:
        return 0
    added = 0
    for note in notes:
        idx = N.page_index(note)
        if N.note_type(note) == N.WIDGET:
            if idx < count:
                page = pdf.pages[idx]
                origin = _media_origin(page)
                _apply_widget(page, note, origin)
            continue
        if idx >= count:
            idx = count - 1
        page = pdf.pages[idx]
        annot = _note_to_annotation(pdf, page, note, _media_origin(page))
        if annot is None:
            continue
        annot = pdf.make_indirect(annot)
        if "/Annots" not in page.obj:
            page.obj.Annots = Array()
        page.obj.Annots.append(annot)
        added += 1
    if any(N.note_type(n) == N.WIDGET for n in notes) and "/AcroForm" in pdf.Root:
        pdf.Root.AcroForm.NeedAppearances = True
    return added


def _media_origin(page):
    try:
        mb = [float(v) for v in page.mediabox]
        return (min(mb[0], mb[2]), min(mb[1], mb[3]))
    except Exception:
        return (0.0, 0.0)


# --------------------------------------------------------------------------
# desincrustar: anotación PDF -> nota de Skim


def _color_from_pdf(arr, alpha=1.0):
    try:
        c = [float(v) for v in arr]
    except Exception:
        return None
    if len(c) == 1:
        return [c[0], alpha]
    if len(c) == 3:
        return c + [alpha]
    if len(c) == 4:
        cy, m, y, k = c
        return [(1 - cy) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k), alpha]
    return None


def _str(obj):
    if obj is None:
        return None
    try:
        return str(obj)
    except Exception:
        return None


def _parse_da(da):
    """Fuente, tamaño y color de una cadena /DA."""
    font, size, color = None, None, None
    m = re.search(r"/([^\s/]+)\s+([\d.]+)\s+Tf", da or "")
    if m:
        font, size = m.group(1), float(m.group(2))
    m = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da or "")
    if m:
        color = [float(m.group(1)), float(m.group(2)), float(m.group(3)), 1.0]
    else:
        m = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+k", da or "")
        if m:
            color = _color_from_pdf([m.group(i) for i in range(1, 5)])
        else:
            m = re.search(r"(?<![\d.])([\d.]+)\s+g\b", da or "")
            if m:
                color = [float(m.group(1)), 1.0]
    fonts = {"Helv": "Helvetica", "HeBo": "Helvetica-Bold", "TiRo": "Times-Roman", "Cour": "Courier"}
    if font:
        font = fonts.get(font, font)
    return font, size, color


def _split_note_contents(contents):
    """Heurística de skimpdf para separar el contenido y el texto de una nota."""
    r = contents.find("  ")
    r1 = contents.find("\n")
    cands = [(i, 2) for i in (r,) if i >= 0] + [(i, 1) for i in (r1,) if i >= 0]
    if not cands:
        return contents, None
    loc, ln = min(cands)
    if loc + ln < len(contents):
        return contents[:loc], contents[loc + ln:]
    return contents, None


def annotation_to_note(annot, page_index, origin):
    sub = annot.get("/Subtype")
    typ = str(sub)[1:] if sub is not None else ""
    if typ not in CONVERTIBLE:
        return None
    ox, oy = origin
    r = [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])]
    x, y = min(r[0], r[2]) - ox, min(r[1], r[3]) - oy
    w, h = abs(r[2] - r[0]), abs(r[3] - r[1])
    note = {"type": typ, "pageIndex": page_index}
    contents = _str(annot.get("/Contents"))
    if contents is not None:
        note["contents"] = contents
    alpha = float(annot.get("/CA", 1.0))
    if "/C" in annot:
        col = _color_from_pdf(annot.C, alpha)
        if col:
            note["color"] = col
    if "/M" in annot:
        dt = parse_pdf_date(_str(annot.M))
        if dt:
            note["modificationDate"] = dt
    if "/T" in annot and _str(annot.T):
        note["userName"] = _str(annot.T)

    bs = annot.get("/BS")
    if bs is not None:
        lw = float(bs.get("/W", 1))
        if lw > 0:
            note["lineWidth"] = lw
            st = str(bs.get("/S", "/S"))[1:]
            note["borderStyle"] = BORDER_STYLES.index(st) if st in BORDER_STYLES else 0
            if "/D" in bs:
                note["dashPattern"] = [float(v) for v in bs.D]
    elif "/Border" in annot and len(annot.Border) >= 3 and float(annot.Border[2]) > 0:
        note["lineWidth"] = float(annot.Border[2])
        note["borderStyle"] = 0
        if len(annot.Border) > 3:
            note["dashPattern"] = [float(v) for v in annot.Border[3]]
            note["borderStyle"] = 1

    if typ in ("Circle", "Square", "Line") and "/IC" in annot:
        ic = _color_from_pdf(annot.IC)
        if ic:
            note["interiorColor"] = ic

    if typ == "Line" and "/L" in annot:
        L = [float(v) for v in annot.L]
        note["startPoint"] = N.string_from_point((L[0] - ox - x, L[1] - oy - y))
        note["endPoint"] = N.string_from_point((L[2] - ox - x, L[3] - oy - y))
        le = annot.get("/LE")
        if le is not None and len(le) == 2:
            for key, v in zip(("startLineStyle", "endLineStyle"), le):
                s = str(v)[1:]
                note[key] = LINE_STYLES.index(s) if s in LINE_STYLES else 0

    elif typ == "FreeText":
        font, size, fcolor = _parse_da(_str(annot.get("/DA")))
        if font:
            # el nombre de /DA es un recurso: buscar la fuente real
            for res in (annot.get("/DR"), annot.get("/AP", {}).get("/N", {}).get("/Resources") if "/AP" in annot else None):
                try:
                    base = res.Font[Name("/" + font)].BaseFont
                    font = str(base)[1:]
                    break
                except Exception:
                    continue
            if _str(annot.get("/SkimFontName")):
                font = _str(annot.SkimFontName)
            note["fontName"] = font
            note["fontSize"] = size or 12.0
        if fcolor:
            note["fontColor"] = fcolor
        q = int(annot.get("/Q", 0))
        note["alignment"] = {0: 0, 1: 2, 2: 1}.get(q, 0)

    elif typ in N.MARKUP_TYPES and "/QuadPoints" in annot:
        qp = [float(v) for v in annot.QuadPoints]
        note["quadrilateralPoints"] = [N.string_from_point((qp[i] - ox - x, qp[i + 1] - oy - y))
                                       for i in range(0, len(qp) - 1, 2)]

    elif typ == "Ink" and "/InkList" in annot:
        lists = []
        for path in annot.InkList:
            v = [float(p) for p in path]
            lists.append([N.string_from_point((v[i] - ox - x, v[i + 1] - oy - y)) for i in range(0, len(v) - 1, 2)])
        note["pointLists"] = lists

    elif typ in ("Text", "Stamp"):
        skim_contents = _str(annot.get("/SkimContents"))
        full = contents or ""
        text = None
        if skim_contents is not None and full.startswith(skim_contents):
            rest = full[len(skim_contents):].lstrip()
            note["contents"] = skim_contents
            text = rest or None
        elif full:
            c, text = _split_note_contents(full)
            note["contents"] = c
        if text:
            note["text"] = text_to_rtf(text)
        name = str(annot.get("/Name", "/Note"))[1:]
        note["iconType"] = ICON_NAMES.index(name) if name in ICON_NAMES else 2
        if typ == "Stamp" or annot.get("/SkimDrawsImage"):
            note["drawsImage"] = True
            if typ == "Stamp":
                note["name"] = "/" + name
        if typ == "Text" and (w, h) != N.NOTE_SIZE:
            y = y + h - N.NOTE_SIZE[1]
            w, h = N.NOTE_SIZE
        note["type"] = N.NOTE

    note["bounds"] = N.string_from_rect((x, y, w, h))
    return note


def unembed_notes(pdf):
    """Convierte y elimina las anotaciones convertibles. Devuelve la lista de notas."""
    out = []
    for i, page in enumerate(pdf.pages):
        annots = page.obj.get("/Annots")
        if not annots:
            continue
        origin = _media_origin(page)
        keep = []
        removed_popups = set()
        converted = []
        for annot in list(annots):
            note = annotation_to_note(annot, i, origin)
            if note is None:
                keep.append(annot)
                continue
            out.append(note)
            converted.append(annot)
            pop = annot.get("/Popup")
            if pop is not None:
                try:
                    removed_popups.add(pop.objgen)
                except Exception:
                    pass
        if converted:
            parents = set()
            for a in converted:
                try:
                    parents.add(a.objgen)
                except Exception:
                    pass
            final = []
            for a in keep:
                try:
                    og = a.objgen
                except Exception:
                    og = None
                if og in removed_popups:
                    continue
                par = a.get("/Parent")
                if a.get("/Subtype") == Name.Popup and par is not None and getattr(par, "objgen", None) in parents:
                    continue
                final.append(a)
            if final:
                page.obj.Annots = Array(final)
            else:
                del page.obj["/Annots"]
    return out
