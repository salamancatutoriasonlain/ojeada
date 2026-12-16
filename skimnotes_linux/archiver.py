"""Decodificador mínimo de NSKeyedArchiver.

Las versiones antiguas de Skim guardaban las notas como un "archive" de
NSKeyedArchiver con objetos NSColor, NSFont, NSAttributedString, NSImage...
Aquí se traduce ese árbol a la representación "plist" que usa Skim desde
hace años (colores como listas de números, fuente como nombre + tamaño,
texto como datos RTF), que es la que manejan el resto de módulos.
"""

import datetime
import plistlib
import re

APPLE_EPOCH = datetime.datetime(2001, 1, 1)

_FLOAT_RE = re.compile(rb"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


class UnarchiveError(ValueError):
    pass


def _floats(raw):
    if isinstance(raw, str):
        raw = raw.encode()
    if not isinstance(raw, (bytes, bytearray)):
        return []
    return [float(x) for x in _FLOAT_RE.findall(bytes(raw))]


class _Unarchiver:
    def __init__(self, archive):
        self.objects = archive["$objects"]
        self.cache = {}

    def resolve(self, ref):
        if isinstance(ref, plistlib.UID):
            idx = ref.data
            if idx in self.cache:
                return self.cache[idx]
            obj = self.objects[idx]
            value = self.decode(obj)
            self.cache[idx] = value
            return value
        return ref

    def classname(self, obj):
        cls = obj.get("$class")
        if isinstance(cls, plistlib.UID):
            cdict = self.objects[cls.data]
            return cdict.get("$classname", "")
        return ""

    def decode(self, obj):
        if isinstance(obj, str) and obj == "$null":
            return None
        if not isinstance(obj, dict) or "$class" not in obj:
            return obj  # str, int, float, bool, bytes
        name = self.classname(obj)
        r = self.resolve

        if name in ("NSArray", "NSMutableArray", "NSSet", "NSMutableSet"):
            return [r(x) for x in obj.get("NS.objects", [])]
        if name in ("NSDictionary", "NSMutableDictionary"):
            keys = [r(k) for k in obj.get("NS.keys", [])]
            vals = [r(v) for v in obj.get("NS.objects", [])]
            return {k: v for k, v in zip(keys, vals) if v is not None}
        if name in ("NSString", "NSMutableString"):
            s = obj.get("NS.string", "")
            return r(s) if isinstance(s, plistlib.UID) else s
        if name in ("NSData", "NSMutableData"):
            d = obj.get("NS.data", b"")
            return r(d) if isinstance(d, plistlib.UID) else d
        if name == "NSDate":
            return APPLE_EPOCH + datetime.timedelta(seconds=float(obj.get("NS.time", 0.0)))
        if name == "NSColor":
            return self.decode_color(obj)
        if name == "NSFont":
            fname = r(obj.get("NSName"))
            return {"__font__": True, "name": fname or "Helvetica", "size": float(obj.get("NSSize", 12.0))}
        if name in ("NSAttributedString", "NSMutableAttributedString", "NSConcreteAttributedString",
                    "NSConcreteMutableAttributedString", "NSTextStorage"):
            s = r(obj.get("NSString"))
            return {"__attributed__": True, "string": s or ""}
        if name in ("NSImage",):
            return self.decode_image(obj)
        if name in ("NSBitmapImageRep", "NSPDFImageRep"):
            for key in ("NSTIFFRepresentation", "NSPDFRepresentation"):
                if key in obj:
                    return {"__image__": True, "data": r(obj[key])}
            return None
        if name == "NSValue":
            return None
        # clase desconocida: no se puede representar
        return None

    def decode_color(self, obj):
        space = obj.get("NSColorSpace", 0)
        if space in (1, 2):  # RGB calibrado / de dispositivo
            c = _floats(obj.get("NSRGB"))
            c = (c + [0.0, 0.0, 0.0, 1.0][len(c):])[:4] if len(c) < 4 else c[:4]
            return c
        if space in (3, 4):  # gris
            c = _floats(obj.get("NSWhite"))
            if not c:
                c = [0.0]
            return [c[0], c[1] if len(c) > 1 else 1.0]
        if space == 5:  # CMYK
            c = _floats(obj.get("NSCMYK")) + [0.0, 0.0, 0.0, 0.0, 1.0]
            cy, m, y, k, a = c[:5]
            return [(1 - cy) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k), a]
        if space == 6:  # color de catálogo: usar el color de respaldo si existe
            fallback = obj.get("NSColor")
            if isinstance(fallback, plistlib.UID):
                return self.resolve(fallback)
            return [0.0, 0.0, 0.0, 1.0]
        if "NSComponents" in obj:
            c = _floats(obj["NSComponents"])
            if len(c) >= 4:
                return c[:4]
            if len(c) == 2:
                return c
        for key in ("NSRGB", "NSWhite"):
            if key in obj:
                c = _floats(obj[key])
                if c:
                    return c
        return None

    def decode_image(self, obj):
        reps = self.resolve(obj.get("NSReps"))
        stack = [reps]
        while stack:
            item = stack.pop()
            if isinstance(item, dict) and item.get("__image__"):
                return item
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, (bytes, bytearray)) and (item[:2] in (b"MM", b"II") or item[:4] == b"%PDF"):
                return {"__image__": True, "data": bytes(item)}
        return None


def unarchive(data):
    """Decodifica un archivo NSKeyedArchiver y devuelve el objeto raíz."""
    try:
        archive = plistlib.loads(data)
    except Exception as e:
        raise UnarchiveError(str(e)) from None
    if not isinstance(archive, dict) or archive.get("$archiver") != "NSKeyedArchiver":
        raise UnarchiveError("no es un archivo NSKeyedArchiver")
    top = archive.get("$top", {})
    root = top.get("root", top.get("$0"))
    if root is None:
        raise UnarchiveError("archivo sin objeto raíz")
    return _Unarchiver(archive).resolve(root)


def is_keyed_archive(data):
    """Equivale a la prueba de SKNSkimNotesFromData: el primer objeto es un diccionario."""
    return data is not None and len(data) > 8 and data[:8] == b"bplist00" and (data[8] >> 4) == 0xD
