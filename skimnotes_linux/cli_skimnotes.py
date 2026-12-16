"""skimnotes: lee y escribe notas de Skim (port de skimnotes.m a Linux)."""

import os
import shutil
import sys

from . import SKIMNOTES_TOOL_VERSION, __version__
from . import notes as N
from . import storage as S
from .archiver import is_keyed_archive

USAGE = """Uso:
 skimnotes get [-format skim|archive|plist|text|rtf] ARCHIVO_PDF [ARCHIVO_NOTAS|-]
 skimnotes set [-s|-n] ARCHIVO_PDF [ARCHIVO_SKIM|-] [ARCHIVO_TEXTO] [ARCHIVO_RTF]
 skimnotes remove ARCHIVO_PDF
 skimnotes test [-s|-n] ARCHIVO_PDF
 skimnotes convert [-s|-n] PDF_ENTRADA [PDF_SALIDA]
 skimnotes format archive|plist|text|rtf SKIM_ENTRADA|- [SALIDA|-]
 skimnotes offset DX DY SKIM_ENTRADA|- [SKIM_SALIDA|-]
 skimnotes help [VERBO]
 skimnotes version"""

VERSION = f"SkimNotes command-line client, version {SKIMNOTES_TOOL_VERSION} (Linux {__version__})"

HELP = {
    "get": """skimnotes get: lee las notas de Skim de un PDF
Uso: skimnotes get [-format skim|archive|plist|text|rtf] ARCHIVO_PDF [ARCHIVO_NOTAS|-]

Lee las notas de Skim, de texto o RTF de los atributos extendidos de ARCHIVO_PDF
(o de su archivo AppleDouble "._", o del contenido del paquete .pdfd) y las
escribe en ARCHIVO_NOTAS o en la salida estándar.
Si no se indica ARCHIVO_NOTAS se usa el mismo nombre base que ARCHIVO_PDF.
Sin formato, lee las notas de Skim.""",
    "set": """skimnotes set: escribe notas de Skim en un PDF
Uso: skimnotes set [-s|-n] ARCHIVO_PDF [ARCHIVO_SKIM|-] [ARCHIVO_TEXTO] [ARCHIVO_RTF]

Escribe las notas de ARCHIVO_SKIM (o de la entrada estándar) en los atributos
extendidos de ARCHIVO_PDF o en el paquete .pdfd.
Si no se indica ARCHIVO_SKIM se usa el mismo nombre base que ARCHIVO_PDF.
Si faltan ARCHIVO_TEXTO o ARCHIVO_RTF se generan a partir de las notas.
Con -s (-n) escribe notas (no) sincronizables; por omisión, sincronizables.
Si el sistema de archivos no admite tantos datos (ext4 ~4 KB) las notas se
guardan en un archivo .skim junto al PDF y se avisa.""",
    "remove": """skimnotes remove: elimina las notas de Skim de un PDF
Uso: skimnotes remove ARCHIVO_PDF

Elimina las notas de los atributos extendidos de ARCHIVO_PDF o del paquete .pdfd.""",
    "test": """skimnotes test: comprueba si un PDF tiene notas de Skim
Uso: skimnotes test [-s|-n] ARCHIVO_PDF

Devuelve 0 (verdadero) si ARCHIVO_PDF tiene notas de Skim y 1 (falso) si no.
Con -s (-n) solo se tienen en cuenta las notas (no) sincronizables.""",
    "convert": """skimnotes convert: convierte entre un PDF y un paquete PDF (.pdfd)
Uso: skimnotes convert [-s|-n] PDF_ENTRADA [PDF_SALIDA]

Convierte un PDF en un paquete .pdfd o un paquete en un PDF, o cambia la
sincronizabilidad de las notas.
Si no se indica PDF_SALIDA se usa el mismo nombre base con la otra extensión.""",
    "format": """skimnotes format: convierte datos de notas de Skim a archive, plist, texto o RTF
Uso: skimnotes format archive|plist|text|rtf SKIM_ENTRADA|- [SALIDA|-]

Convierte SKIM_ENTRADA (o la entrada estándar) y escribe el resultado en SALIDA
o en la salida estándar. Los datos plist sirven como archivo .skim y para
adjuntarlos a un PDF. (En Linux no se puede generar el formato "archive";
Skim lee igualmente el formato plist.)""",
    "offset": """skimnotes offset: desplaza todas las notas de un archivo SKIM
Uso: skimnotes offset DX DY SKIM_ENTRADA|- [SKIM_SALIDA|-]

Desplaza todas las notas una cantidad (DX, DY) y escribe el resultado en
SKIM_SALIDA o en la salida estándar. Si no se indica SKIM_SALIDA, reescribe
SKIM_ENTRADA.""",
    "help": """skimnotes help: ayuda sobre la herramienta skimnotes
Uso: skimnotes help [VERBO]""",
    "version": """skimnotes version: versión de la herramienta skimnotes
Uso: skimnotes version""",
    "agent": """skimnotes agent: no disponible en Linux
El agente usa Distributed Objects / XPC, que solo existen en macOS.""",
    "protocol": """skimnotes protocol: no disponible en Linux
El agente usa Distributed Objects / XPC, que solo existen en macOS.""",
}

ACTIONS = {"get", "set", "remove", "test", "convert", "format", "offset", "agent", "protocol", "help", "version"}

FORMATS = {
    "archive": "archive", "a": "archive", "plist": "plist", "p": "plist", "skim": "skim", "s": "skim",
    "text": "text", "txt": "text", "t": "text", "rtf": "rtf", "r": "rtf",
}

STD = "-"


def err(msg):
    sys.stderr.write(msg.rstrip("\n") + "\n")


def usage_error():
    err(USAGE + "\n" + VERSION)
    return 1


def normalized(path):
    if path == STD:
        return path
    return os.path.normpath(os.path.abspath(os.path.expanduser(path)))


def ext(path):
    return os.path.splitext(path)[1][1:].lower()


def with_ext(path, e):
    return os.path.splitext(path)[0] + "." + e


def read_stdin():
    return sys.stdin.buffer.read()


def write_out(path, data):
    if path == STD:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    else:
        tmp = path + ".tmp-skimnotes"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)


def reformat(data, fmt):
    """Convierte datos de notas al formato pedido (plist / archive / text / rtf)."""
    if fmt == "text":
        return N.text_notes(N.notes_from_data(data) or []).encode("utf-8")
    if fmt == "rtf":
        return N.rtf_notes(N.notes_from_data(data) or [])
    if fmt == "plist":
        if N.is_plist_notes_data(data):
            return data
        return N.data_from_notes(N.notes_from_data(data) or [])
    if fmt == "archive":
        if is_keyed_archive(data) or not data:
            return data
        raise S.NotesError("El formato «archive» (NSKeyedArchiver) no se puede generar en Linux; "
                           "use «plist», que Skim lee igual.")
    return data


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    argc = len(argv)
    if argc < 2:
        return usage_error()
    action = argv[1].lower()
    if action not in ACTIONS:
        return usage_error()

    if action in ("agent", "protocol"):
        err(HELP[action])
        return 1
    if action == "help":
        verb = argv[2].lower() if argc > 2 else ""
        if verb in HELP:
            print(HELP[verb])
        else:
            print(USAGE + "\n" + VERSION)
        return 0
    if action == "version":
        print(VERSION)
        return 0

    if argc < 3:
        return usage_error()

    fmt = "auto"
    dx = dy = 0.0
    syncable = S.SYNC_ANY
    offset = 2

    if action == "get" and argv[2] == "-format":
        if argc < 5:
            return usage_error()
        offset = 4
        fmt = FORMATS.get(argv[3].lower(), "auto")
    elif action in ("set", "convert", "test") and argv[2] in ("-s", "-n"):
        if argc < 4:
            return usage_error()
        syncable = S.SYNC_YES if argv[2] == "-s" else S.SYNC_NO
        offset = 3
    elif action == "format":
        if argc < 4:
            return usage_error()
        offset = 3
        fmt = FORMATS.get(argv[2].lower(), "auto")
    elif action == "offset":
        if argc < 5:
            return usage_error()
        offset = 4
        try:
            dx, dy = float(argv[2]), float(argv[3])
        except ValueError:
            return usage_error()

    in_path = normalized(argv[offset])
    out_path = normalized(argv[offset + 1]) if argc > offset + 1 else None
    is_bundle = False
    is_stdin = False

    if action in ("offset", "format"):
        if in_path == STD:
            is_stdin = True
        elif ext(in_path) != S.SKIM_EXTENSION:
            in_path = with_ext(in_path, S.SKIM_EXTENSION)
    elif ext(in_path) == S.PDFD_EXTENSION:
        is_bundle = True
    elif ext(in_path) != S.PDF_EXTENSION:
        in_path = with_ext(in_path, S.PDF_EXTENSION)

    if action not in ("remove", "test") and out_path is None:
        if action == "convert":
            out_path = with_ext(in_path, S.PDF_EXTENSION if is_bundle else S.PDFD_EXTENSION)
        elif action == "offset":
            out_path = STD if is_stdin else in_path
        elif action == "format":
            out_path = STD if is_stdin else with_ext(in_path, {"text": S.TXT_EXTENSION, "rtf": S.RTF_EXTENSION}.get(fmt, S.SKIM_EXTENSION))
        else:
            out_path = with_ext(in_path, {"text": S.TXT_EXTENSION, "rtf": S.RTF_EXTENSION}.get(fmt, S.SKIM_EXTENSION))

    if not is_stdin:
        exists = os.path.exists(in_path)
        if not exists or os.path.isdir(in_path) != is_bundle:
            if action in ("offset", "format"):
                err("El archivo Skim no existe.")
            elif is_bundle:
                err("El paquete PDF no existe.")
            else:
                err("El archivo PDF no existe.")
            return 1

    try:
        if action == "get":
            return do_get(in_path, out_path, fmt)
        if action == "set":
            return do_set(argv, argc, offset, in_path, out_path, syncable)
        if action == "remove":
            for w in S.remove_notes(in_path):
                err("Aviso: " + w)
            return 0
        if action == "test":
            return 0 if S.has_notes(in_path, syncable) else 1
        if action == "convert":
            return do_convert(in_path, out_path, is_bundle, syncable)
        if action == "format":
            data = read_stdin() if is_stdin else open(in_path, "rb").read()
            write_out(out_path, reformat(data, fmt))
            return 0
        if action == "offset":
            data = read_stdin() if is_stdin else open(in_path, "rb").read()
            notes = N.notes_from_data(data)
            if notes is None:
                err("Datos de notas no válidos.")
                return 1
            write_out(out_path, N.data_from_notes(N.offset_notes(notes, dx, dy)))
            return 0
    except (S.NotesError, N.NotesFormatError, OSError) as e:
        err(str(e) if not isinstance(e, OSError) or not e.strerror else e.strerror)
        return 1
    return 1


def do_get(in_path, out_path, fmt):
    if fmt == "auto":
        e = ext(out_path) if out_path != STD else ""
        fmt = "rtf" if e == S.RTF_EXTENSION else "text" if e in (S.TXT_EXTENSION, S.TEXT_EXTENSION) else "skim"
    if fmt == "skim":
        data = S.skim_notes_data(in_path)
    elif fmt == "text":
        data = S.skim_text_notes(in_path).encode("utf-8")
    elif fmt == "rtf":
        data = S.skim_rtf_notes(in_path)
    else:
        data = reformat(S.skim_notes_data(in_path), fmt)
    if out_path == STD:
        if data:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        return 0
    if data:
        write_out(out_path, data)
    elif os.path.isfile(out_path):
        os.remove(out_path)
    return 0


def do_set(argv, argc, offset, in_path, out_path, syncable):
    if not (out_path == STD or os.path.isfile(out_path)):
        err("El archivo de notas no existe.")
        return 1
    data = read_stdin() if out_path == STD else open(out_path, "rb").read()
    text = rtf = None
    if argc > offset + 2:
        p2 = normalized(argv[offset + 2])
        p3 = normalized(argv[offset + 3]) if argc > offset + 3 else None
        for p in (p2, p3):
            if p and ext(p) in (S.TXT_EXTENSION, S.TEXT_EXTENSION) and text is None:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
        for p in (p3, p2):
            if p and ext(p) == S.RTF_EXTENSION and rtf is None:
                with open(p, "rb") as fh:
                    rtf = fh.read()
    if data:
        N.notes_from_data(data)  # valida antes de escribir
        warnings = S.write_notes_data(in_path, data, text, rtf, syncable != S.SYNC_NO)
    else:
        warnings = S.remove_notes(in_path)
    for w in warnings:
        err("Aviso: " + w)
    return 0


def do_convert(in_path, out_path, is_bundle, syncable):
    if is_bundle:
        pdf = S.bundled_file(in_path, S.PDF_EXTENSION)
        if pdf is None:
            err("El paquete PDF no contiene ningún archivo PDF.")
            return 1
        shutil.copyfile(pdf, out_path)
    elif ext(out_path) == S.PDFD_EXTENSION:
        os.mkdir(out_path)
        shutil.copyfile(in_path, os.path.join(out_path, os.path.splitext(os.path.basename(out_path))[0] + ".pdf"))
    elif in_path != out_path:
        shutil.copyfile(in_path, out_path)
    data = S.skim_notes_data(in_path)
    if data:
        text = S.skim_text_notes(in_path)
        rtf = S.skim_rtf_notes(in_path)
        for w in S.write_notes_data(out_path, data, text, rtf, syncable != S.SYNC_NO):
            err("Aviso: " + w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
