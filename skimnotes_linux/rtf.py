"""Conversión mínima RTF <-> texto.

Skim guarda el texto enriquecido de las notas ("text") como datos RTF y
genera además una versión RTF de todas las notas. En Linux no hay
NSAttributedString, así que aquí se hace lo imprescindible: extraer el texto
plano de un RTF (para las notas de texto y la interfaz) y escribir RTF
sencillo y válido (Helvetica 12, como Cocoa por defecto).
"""

import re

_SKIP_DESTINATIONS = {
    "fonttbl", "colortbl", "expandedcolortbl", "stylesheet", "info", "pict", "header", "footer",
    "headerl", "headerr", "footerl", "footerr", "listtable", "listoverridetable", "rsidtbl",
    "generator", "xmlnstbl", "themedata", "colorschememapping", "latentstyles", "datastore",
    "object", "objdata", "NeXTGraphic", "field_inst", "fldinst",
}

_TOKEN = re.compile(rb"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|([^\\{}\r\n]+)|[\r\n]+", re.S)


def rtf_to_text(data):
    """Devuelve el texto plano de un documento RTF (bytes o str)."""
    if data is None:
        return ""
    if isinstance(data, str):
        data = data.encode("latin-1", "replace")
    if not data.lstrip().startswith(b"{\\rtf"):
        # no es RTF: probablemente texto plano
        return data.decode("utf-8", "replace")

    out = []
    stack = []
    skip = False
    uc = 1          # caracteres de reserva tras \uN
    pending_skip = 0
    codepage = "cp1252"
    star = False

    for m in _TOKEN.finditer(data):
        word, arg, hexch, sym, brace, text = m.groups()
        if brace == b"{":
            stack.append((skip, uc))
            star = False
            continue
        if brace == b"}":
            if stack:
                skip, uc = stack.pop()
            continue
        if word is not None:
            w = word.decode()
            if pending_skip and w not in ("u",):
                pending_skip = 0
            if w in _SKIP_DESTINATIONS or star:
                skip = True
                star = False
                continue
            if skip:
                continue
            if w in ("par", "line", "sect", "page"):
                out.append("\n")
            elif w == "tab":
                out.append("\t")
            elif w == "uc" and arg is not None:
                uc = int(arg)
            elif w == "u" and arg is not None:
                n = int(arg)
                if n < 0:
                    n += 65536
                out.append(chr(n))
                pending_skip = uc
            elif w == "ansicpg" and arg is not None:
                codepage = "cp" + arg.decode()
            elif w in ("emdash",):
                out.append("\u2014")
            elif w in ("endash",):
                out.append("\u2013")
            elif w == "bullet":
                out.append("\u2022")
            elif w == "lquote":
                out.append("\u2018")
            elif w == "rquote":
                out.append("\u2019")
            elif w == "ldblquote":
                out.append("\u201c")
            elif w == "rdblquote":
                out.append("\u201d")
            continue
        if sym is not None:
            if sym == b"*":
                star = True
                continue
            if skip:
                continue
            if sym in (b"\\", b"{", b"}"):
                out.append(sym.decode())
            elif sym == b"~":
                out.append("\u00a0")
            elif sym in (b"\n", b"\r"):
                out.append("\n")
            continue
        if hexch is not None:
            if skip:
                continue
            if pending_skip:
                pending_skip -= 1
                continue
            try:
                out.append(bytes([int(hexch, 16)]).decode(codepage, "replace"))
            except LookupError:
                out.append(bytes([int(hexch, 16)]).decode("cp1252", "replace"))
            continue
        if text is not None:
            if skip:
                continue
            t = text
            if pending_skip:
                drop = min(pending_skip, len(t))
                t = t[drop:]
                pending_skip -= drop
            try:
                out.append(t.decode(codepage, "replace"))
            except LookupError:
                out.append(t.decode("cp1252", "replace"))
    result = "".join(out)
    # \uN codifica UTF-16: recomponer los pares sustitutos (emojis, etc.)
    try:
        result = result.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeDecodeError:
        pass
    return result


def _escape(text):
    parts = []
    for ch in text:
        o = ord(ch)
        if ch == "\\":
            parts.append("\\\\")
        elif ch == "{":
            parts.append("\\{")
        elif ch == "}":
            parts.append("\\}")
        elif ch == "\n":
            parts.append("\\\n")
        elif ch == "\t":
            parts.append("\\tab ")
        elif o < 128:
            parts.append(ch)
        else:
            # \uN con un carácter de reserva; los no BMP van como pares sustitutos
            for unit in (ch.encode("utf-16-be"),):
                for i in range(0, len(unit), 2):
                    n = int.from_bytes(unit[i:i + 2], "big")
                    if n > 32767:
                        n -= 65536
                    parts.append(f"\\uc0\\u{n} ")
    return "".join(parts)


def text_to_rtf(text):
    """Genera un documento RTF (bytes) con el texto dado."""
    body = _escape(text or "")
    doc = ("{\\rtf1\\ansi\\ansicpg1252\\cocoartf2580\n"
           "{\\fonttbl\\f0\\fswiss\\fcharset0 Helvetica;}\n"
           "{\\colortbl;\\red255\\green255\\blue255;}\n"
           "\\pard\\tx560\\tx1120\\tx1680\\tx2240\\tx2800\\tx3360\\tx3920\\tx4480\\tx5040\\tx5600\\tx6160\\tx6720\\pardirnatural\\partightenfactor0\n"
           "\n\\f0\\fs24 \\cf0 " + body + "}")
    return doc.encode("ascii")
