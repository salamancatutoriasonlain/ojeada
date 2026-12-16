"""skimpdf: incrusta, extrae, une y recorta PDF con notas de Skim (port de skimpdf.m)."""

import os
import shutil
import sys
import tempfile

from . import SKIMPDF_TOOL_VERSION, __version__
from . import notes as N
from . import storage as S

USAGE = """Uso:
 skimpdf embed PDF_ENTRADA [PDF_SALIDA]
 skimpdf unembed [-s|-n] [-p|-a] PDF_ENTRADA [PDF_SALIDA]
 skimpdf merge [-s|-n] [-p|-a] PDF_ENTRADA_1 PDF_ENTRADA_2 [PDF_SALIDA]
 skimpdf extract [-s|-n] [-p|-a] PDF_ENTRADA [PDF_SALIDA] [-range INICIO [LONGITUD] | -page PÁG1... | -odd | -even]
 skimpdf help [VERBO]
 skimpdf version"""

VERSION = f"SkimPDF command-line client, version {SKIMPDF_TOOL_VERSION} (Linux {__version__})"

_OPTS = ("Escribe notas (no) sincronizables con -s (-n); por omisión, sincronizables. "
         "-p escribe datos plist (por omisión); -a (archive) no está disponible en Linux y se usa plist.")

HELP = {
    "embed": """skimpdf embed: incrusta las notas de Skim en un PDF
Uso: skimpdf embed PDF_ENTRADA [PDF_SALIDA]

Convierte las notas de Skim de PDF_ENTRADA en anotaciones PDF estándar (visibles
en cualquier visor) y escribe el resultado en PDF_SALIDA (o en PDF_ENTRADA).""",
    "unembed": """skimpdf unembed: convierte las anotaciones de un PDF en notas de Skim
Uso: skimpdf unembed [-s|-n] [-p|-a] PDF_ENTRADA [PDF_SALIDA]

Convierte las anotaciones incrustadas en PDF_ENTRADA en notas de Skim, las quita
del PDF y escribe el resultado en PDF_SALIDA (o en PDF_ENTRADA) con las notas en
los atributos extendidos.
""" + _OPTS,
    "merge": """skimpdf merge: une dos PDF con sus notas de Skim
Uso: skimpdf merge [-s|-n] [-p|-a] PDF_ENTRADA_1 PDF_ENTRADA_2 [PDF_SALIDA]

Une PDF_ENTRADA_1 y PDF_ENTRADA_2 con sus notas y escribe el resultado en
PDF_SALIDA (o en PDF_ENTRADA_1).
""" + _OPTS,
    "extract": """skimpdf extract: extrae páginas de un PDF con sus notas de Skim
Uso: skimpdf extract [-s|-n] [-p|-a] PDF_ENTRADA [PDF_SALIDA] [-range INICIO [LONGITUD] | -page PÁG1... | -odd | -even]

Extrae las páginas indicadas (y sus notas) de PDF_ENTRADA y las escribe en
PDF_SALIDA (o en PDF_ENTRADA). Los números negativos cuentan desde el final.
""" + _OPTS,
    "help": "skimpdf help: ayuda sobre la herramienta skimpdf\nUso: skimpdf help [VERBO]",
    "version": "skimpdf version: versión de la herramienta skimpdf\nUso: skimpdf version",
}

ACTIONS = {"embed", "unembed", "merge", "extract", "help", "version"}


def err(msg):
    sys.stderr.write(msg.rstrip("\n") + "\n")


def usage_error():
    err(USAGE + "\n" + VERSION)
    return 1


def normalized(path):
    return os.path.normpath(os.path.abspath(os.path.expanduser(path)))


def _open(path):
    import pikepdf
    try:
        return pikepdf.open(path, allow_overwriting_input=True)
    except pikepdf.PasswordError:
        raise S.NotesError("El PDF está protegido con contraseña.") from None
    except pikepdf.PdfError as e:
        raise S.NotesError(f"No se puede abrir el documento PDF: {e}") from None


def _check(pdf, action):
    if action in ("merge", "extract"):
        allow = getattr(pdf, "allow", None)
        if allow is not None and not allow.modify_assembly:
            raise S.NotesError("El PDF no tiene los permisos necesarios.")
    # embed/unembed: como el original, se ignora la restricción de comentarios


def write_pdf_and_notes(pdf, out_path, notes, syncable):
    out_dir = os.path.dirname(out_path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".skimpdf-", suffix=".pdf", dir=out_dir)
    os.close(fd)
    try:
        pdf.save(tmp)
        try:
            st = os.stat(out_path)
            os.chmod(tmp, st.st_mode & 0o7777)
        except OSError:
            os.chmod(tmp, 0o644)
        os.replace(tmp, out_path)
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise S.NotesError(f"No se puede escribir el documento PDF: {e}") from None
    warnings = []
    if notes:
        warnings = S.write_notes(out_path, notes, syncable)
    return warnings


def copy_file_and_notes(in_path, out_path, notes, syncable):
    if os.path.normcase(in_path) == os.path.normcase(out_path):
        return []
    if os.path.exists(out_path):
        os.remove(out_path)
    shutil.copyfile(in_path, out_path)
    text = S.skim_text_notes(in_path) if notes else None
    rtf = S.skim_rtf_notes(in_path) if notes else None
    return S.write_notes(out_path, notes, syncable, text, rtf)


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    argc = len(argv)
    if argc < 2:
        return usage_error()
    action = argv[1].lower()
    if action not in ACTIONS:
        return usage_error()
    if action == "help":
        verb = argv[2].lower() if argc > 2 else ""
        print(HELP.get(verb, USAGE + "\n" + VERSION))
        return 0
    if action == "version":
        print(VERSION)
        return 0
    if argc < 3:
        return usage_error()

    syncable = True
    offset = 0
    # FIX de la auditoría: se recorre cada opción (antes solo contaba args[2])
    while offset + 2 < argc and len(argv[offset + 2]) == 2 and argv[offset + 2].startswith("-"):
        opt = argv[offset + 2]
        if opt == "-s":
            syncable = True
        elif opt == "-n":
            syncable = False
        elif opt == "-p":
            pass
        elif opt == "-a":
            err("Aviso: el formato «archive» no está disponible en Linux; se usa plist.")
        else:
            return usage_error()
        offset += 1
    if offset + 2 >= argc:
        return usage_error()

    in_path = normalized(argv[offset + 2])
    in_path2 = None
    if action == "merge":
        offset += 1
        if argc < offset + 3:
            return usage_error()
        in_path2 = normalized(argv[offset + 2])

    out_path = in_path if argc < offset + 4 else argv[offset + 3]

    try:
        for p in (in_path, in_path2):
            if p and not os.path.isfile(p):
                err("El archivo PDF no existe.")
                return 1
        pdf = _open(in_path)
        pdf2 = _open(in_path2) if in_path2 else None
        _check(pdf, action)
        if pdf2 is not None:
            _check(pdf2, action)

        from . import pdfnotes as P
        warnings = []

        if action == "embed":
            out_path = normalized(out_path)
            notes = S.read_notes(in_path) or []
            if notes:
                P.embed_notes(pdf, notes)
                warnings = write_pdf_and_notes(pdf, out_path, None, syncable)
            else:
                warnings = copy_file_and_notes(in_path, out_path, notes, syncable)

        elif action == "unembed":
            out_path = normalized(out_path)
            in_notes = S.read_notes(in_path) or []
            new = P.unembed_notes(pdf)
            notes = in_notes + new
            if new:
                warnings = write_pdf_and_notes(pdf, out_path, notes, syncable)
            else:
                warnings = copy_file_and_notes(in_path, out_path, notes, syncable)

        elif action == "merge":
            out_path = normalized(out_path)
            count = len(pdf.pages)
            pdf.pages.extend(pdf2.pages)
            notes = list(S.read_notes(in_path) or [])
            for note in S.read_notes(in_path2) or []:
                n = dict(note)
                n["pageIndex"] = N.page_index(note) + count
                notes.append(n)
            warnings = write_pdf_and_notes(pdf, out_path, notes, syncable)

        elif action == "extract":
            if argc < offset + 4 or argv[offset + 3].startswith("-"):
                out_path = in_path
            else:
                out_path = normalized(argv[offset + 3])
                offset += 1
            page_count = len(pdf.pages)
            indexes = set()
            if argc < offset + 4:
                indexes = set(range(page_count))
            else:
                option = argv[offset + 3].lower()
                rest = argv[offset + 4:]
                try:
                    if option == "-range":
                        start = int(rest[0]) if rest else 1
                        if start < 0:
                            start += page_count + 1
                        length = int(rest[1]) if len(rest) > 1 else page_count - start + 1
                        if start > 0 and length > 0:
                            indexes = set(range(start - 1, start - 1 + length))
                    elif option == "-page":
                        for p in rest:
                            p = int(p)
                            if p < 0:
                                p += page_count + 1
                            if p > 0:
                                indexes.add(p - 1)
                    elif option == "-odd":
                        indexes = set(range(0, page_count, 2))
                    elif option == "-even":
                        indexes = set(range(1, page_count, 2))
                    else:
                        return usage_error()
                except ValueError:
                    return usage_error()
            # FIX de la auditoría: el último índice válido es page_count - 1
            if not indexes or max(indexes) >= page_count:
                err("Intervalo de páginas no válido.")
                return 1
            if len(indexes) < page_count:
                for i in range(page_count - 1, -1, -1):
                    if i not in indexes:
                        del pdf.pages[i]
                ordered = sorted(indexes)
                notes = []
                for note in S.read_notes(in_path) or []:
                    pi = N.page_index(note)
                    if pi in indexes:
                        n = dict(note)
                        n["pageIndex"] = ordered.index(pi)
                        notes.append(n)
                warnings = write_pdf_and_notes(pdf, out_path, notes, syncable)
            else:
                warnings = copy_file_and_notes(in_path, out_path, S.read_notes(in_path) or [], syncable)

        for w in warnings:
            err("Aviso: " + w)
        return 0
    except (S.NotesError, N.NotesFormatError) as e:
        err(str(e))
        return 1
    except OSError as e:
        err(e.strerror or str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
