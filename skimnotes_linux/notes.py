"""Modelo de notas de Skim (equivalente a SKNUtilities.m).

Las notas se representan como en el formato "plist" de Skim: una lista de
diccionarios con claves como "type", "bounds", "pageIndex", "contents",
"color" (lista [r, g, b, a] o [blanco, a]), "text" (datos RTF), etc.
"""

import datetime
import plistlib
import re

from .archiver import is_keyed_archive, unarchive, UnarchiveError
from .rtf import rtf_to_text, text_to_rtf

NSNotFound = 0x7FFFFFFFFFFFFFFF
INT_MAX = 0x7FFFFFFF

# tipos
FREE_TEXT = "FreeText"
TEXT = "Text"
STAMP = "Stamp"
NOTE = "Note"
CIRCLE = "Circle"
SQUARE = "Square"
MARKUP = "MarkUp"
HIGHLIGHT = "Highlight"
UNDERLINE = "Underline"
STRIKE_OUT = "StrikeOut"
SQUIGGLY = "Squiggly"
LINE = "Line"
INK = "Ink"
WIDGET = "Widget"

MARKUP_TYPES = {HIGHLIGHT, UNDERLINE, STRIKE_OUT, MARKUP, SQUIGGLY}
NOTE_TYPES = {NOTE, TEXT, STAMP}

NOTE_SIZE = (16.0, 16.0)

TYPE_NAMES_ES = {
    FREE_TEXT: "Cuadro de texto", TEXT: "Texto", STAMP: "Sello", NOTE: "Nota",
    CIRCLE: "Círculo", SQUARE: "Rectángulo", MARKUP: "Marcado", HIGHLIGHT: "Resaltado",
    UNDERLINE: "Subrayado", STRIKE_OUT: "Tachado", SQUIGGLY: "Ondulado", LINE: "Línea",
    INK: "Trazo a mano", WIDGET: "Campo de formulario",
}


class NotesFormatError(ValueError):
    pass


# --------------------------------------------------------------------------
# geometría con el formato de NSStringFromRect / NSStringFromPoint

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _fmt(x):
    x = float(x)
    if x == int(x) and abs(x) < 1e15:
        return str(int(x))
    return repr(x)


def rect_from_string(s):
    nums = [float(n) for n in _NUM.findall(s or "")]
    nums += [0.0] * (4 - len(nums))
    return tuple(nums[:4])  # x, y, w, h


def string_from_rect(r):
    x, y, w, h = r
    return "{{%s, %s}, {%s, %s}}" % (_fmt(x), _fmt(y), _fmt(w), _fmt(h))


def point_from_string(s):
    nums = [float(n) for n in _NUM.findall(s or "")]
    nums += [0.0] * (2 - len(nums))
    return tuple(nums[:2])


def string_from_point(p):
    return "{%s, %s}" % (_fmt(p[0]), _fmt(p[1]))


# --------------------------------------------------------------------------
# colores


def normalize_color(value):
    """Lista de números de Skim -> (r, g, b, a) en 0..1, o None."""
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, (int, float)) for v in value):
        return None
    c = [float(v) for v in value]
    if len(c) > 2:
        c = (c + [0.0, 0.0, 0.0, 1.0][len(c):])[:4]   # FIX auditoría: MIN, no MAX
        return tuple(c)
    if len(c) > 0:
        w = c[0]
        a = c[1] if len(c) == 2 else 1.0
        return (w, w, w, a)
    return (0.0, 0.0, 0.0, 0.0)


# --------------------------------------------------------------------------
# lectura / escritura del formato de datos de Skim


def _from_archive_value(key, value):
    if isinstance(value, dict) and value.get("__font__"):
        return value
    if isinstance(value, dict) and value.get("__attributed__"):
        return text_to_rtf(value["string"])
    if isinstance(value, dict) and value.get("__image__"):
        return value.get("data")
    return value


def notes_from_data(data):
    """Equivalente a SKNSkimNotesFromData. Devuelve una lista de diccionarios."""
    if data is None:
        return None
    if len(data) == 0:
        return []
    if is_keyed_archive(data):
        try:
            root = unarchive(data)
        except UnarchiveError as e:
            raise NotesFormatError(f"Archivo de notas no válido: {e}") from None
        if not isinstance(root, list):
            raise NotesFormatError("Archivo de notas no válido.")
        notes = []
        for d in root:
            if not isinstance(d, dict):
                continue
            nd = {}
            for k, v in d.items():
                v = _from_archive_value(k, v)
                if isinstance(v, dict) and v.get("__font__"):
                    nd["fontName"] = v["name"]
                    nd["fontSize"] = v["size"]
                elif v is not None:
                    nd[k] = v
            notes.append(nd)
        return notes
    try:
        notes = plistlib.loads(data)
    except Exception as e:
        raise NotesFormatError(f"Archivo de notas no válido: {e}") from None
    if not isinstance(notes, list):
        raise NotesFormatError("Archivo de notas no válido.")
    clean = []
    for d in notes:
        if not isinstance(d, dict):
            continue
        d = dict(d)
        # "text" debe ser RTF (datos); un texto suelto se convierte
        t = d.get("text")
        if isinstance(t, str):
            d["text"] = text_to_rtf(t)
        elif t is not None and not isinstance(t, (bytes, bytearray)):
            d.pop("text", None)
        img = d.get("image")
        if img is not None and not isinstance(img, (bytes, bytearray)):
            d.pop("image", None)
        clean.append(d)
    return clean


def data_from_notes(notes):
    """Equivalente a SKNDataFromSkimNotes(notes, YES): plist binario."""
    if notes is None:
        return None
    out = []
    for d in notes:
        d = {k: v for k, v in d.items() if v is not None}
        for k in ("color", "interiorColor", "fontColor"):
            if k in d and normalize_color(d[k]) is None:
                del d[k]
        if isinstance(d.get("text"), str):
            d["text"] = text_to_rtf(d["text"])
        out.append(d)
    return plistlib.dumps(out, fmt=plistlib.FMT_BINARY)


def is_plist_notes_data(data):
    return data is not None and len(data) > 8 and data[:8] == b"bplist00" and (data[8] >> 4) == 0xA


# --------------------------------------------------------------------------
# accesores cómodos


def page_index(note):
    try:
        idx = int(note.get("pageIndex", 0))
    except (TypeError, ValueError):
        idx = 0
    if idx in (NSNotFound, INT_MAX) or idx < 0:
        idx = 0
    return idx


def note_text(note):
    """Texto plano del texto enriquecido de una nota."""
    t = note.get("text")
    if t is None:
        return ""
    return rtf_to_text(t)


def note_type(note):
    t = note.get("type")
    return t if isinstance(t, str) else ""


# --------------------------------------------------------------------------
# notas de texto y RTF (SKNSkimTextNotes / SKNSkimRTFNotes)


def _summary_lines(notes):
    for d in notes:
        typ = note_type(d)
        if typ == WIDGET:
            continue
        yield typ, page_index(d), d.get("contents") if isinstance(d.get("contents"), str) else "", note_text(d)


def text_notes(notes):
    out = []
    for typ, idx, contents, text in _summary_lines(notes):
        out.append(f"* {typ}, page {idx + 1}\n\n")
        if contents:
            out.append(contents + " \n\n")
        if text:
            out.append(text + " \n\n")
    return "".join(out)


def rtf_notes(notes):
    return text_to_rtf(text_notes(notes))


def offset_notes(notes, dx, dy):
    out = []
    for d in notes:
        d = dict(d)
        b = d.get("bounds")
        if isinstance(b, str):
            x, y, w, h = rect_from_string(b)
            d["bounds"] = string_from_rect((x + dx, y + dy, w, h))
        out.append(d)
    return out


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
