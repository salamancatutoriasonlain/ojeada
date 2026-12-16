"""Lectura y escritura de notas en PDF, paquetes .pdfd y archivos .skim.

Equivale a NSFileManager_SKNToolExtensions.m, con dos añadidos para Linux:

* Lectura de archivos AppleDouble "._nombre.pdf": es como llegan las notas
  de un Mac cuando el PDF pasa por un pendrive FAT/exFAT, un .zip, etc.
* Archivo .skim de respaldo: ext4 (el sistema de archivos por defecto de
  Linux Mint) solo admite unos 4 KB de atributos extendidos por archivo.
  Si las notas no caben, se guardan en "nombre.skim" junto al PDF (Skim
  puede importar ese archivo) y se avisa al usuario.
"""

import errno
import os
import sys

from . import notes as N
from .xattr_manager import (
    shared_manager, LinuxXattrBackend, AppleDoubleBackend, XattrError, ENOATTR,
    XATTR_DEFAULT, XATTR_SYNCABLE,
)

SKIM_NOTES_KEY = "net_sourceforge_skim-app_notes"
SKIM_RTF_NOTES_KEY = "net_sourceforge_skim-app_rtf_notes"
SKIM_TEXT_NOTES_KEY = "net_sourceforge_skim-app_text_notes"

PDF_EXTENSION = "pdf"
PDFD_EXTENSION = "pdfd"
SKIM_EXTENSION = "skim"
TXT_EXTENSION = "txt"
TEXT_EXTENSION = "text"
RTF_EXTENSION = "rtf"
FDF_EXTENSION = "fdf"

BUNDLE_DATA_FILENAME = "data"

SYNC_ANY, SYNC_YES, SYNC_NO = 0, 1, 2

# errores de escritura que indican "no caben / no se admiten atributos aquí"
_FALLBACK_ERRNOS = {errno.ENOSPC, errno.E2BIG, errno.ENOTSUP, errno.EPERM}


class NotesError(Exception):
    pass


def ext(path):
    return os.path.splitext(path)[1][1:].lower()


def is_bundle(path):
    return ext(path) == PDFD_EXTENSION


def sidecar_path(pdf_path):
    return os.path.splitext(pdf_path)[0] + "." + SKIM_EXTENSION


# --------------------------------------------------------------------------
# paquetes .pdfd


def bundled_file(path, extension):
    """Archivo con la extensión dada dentro de un paquete .pdfd (o None)."""
    path = os.path.normpath(path)
    extension = extension.lower()
    if extension in (SKIM_EXTENSION, PDF_EXTENSION):
        try:
            files = []
            for root, _dirs, fnames in os.walk(path):
                for f in fnames:
                    files.append(os.path.relpath(os.path.join(root, f), path))
        except OSError:
            return None
        files.sort()
        name = os.path.splitext(os.path.basename(path))[0] + "." + extension
        if name not in files:
            name = next((f for f in files if ext(f) == extension), None)
        return os.path.join(path, name) if name else None
    skim = bundled_file(path, SKIM_EXTENSION)
    if skim:
        candidate = os.path.splitext(skim)[0] + "." + extension
        if os.path.exists(candidate):
            return candidate
    return None


# --------------------------------------------------------------------------
# lectura


class NotesSource:
    XATTR = "atributos extendidos"
    APPLEDOUBLE = "archivo AppleDouble (._)"
    SIDECAR = "archivo .skim junto al PDF"
    BUNDLE = "paquete .pdfd"
    SKIMFILE = "archivo .skim"
    NONE = "ninguna"


def _read_attr(backend, key):
    try:
        return shared_manager.get(backend, key)
    except XattrError as e:
        if e.errno == ENOATTR:
            return None
        raise


def skim_notes_data(path, with_source=False):
    """Datos de notas de Skim (bytes; b"" si no hay notas). Equivale a SkimNotesAtPath."""
    path = os.path.normpath(path)
    e = ext(path)
    data, source = None, NotesSource.NONE
    if e == PDFD_EXTENSION:
        f = bundled_file(path, SKIM_EXTENSION)
        if f is None:
            raise NotesError("No se encontró el archivo de notas.")
        with open(f, "rb") as fh:
            data, source = fh.read(), NotesSource.BUNDLE
    elif e == SKIM_EXTENSION:
        with open(path, "rb") as fh:
            data, source = fh.read(), NotesSource.SKIMFILE
    else:
        if not os.path.exists(path):
            raise NotesError("El archivo PDF no existe.")
        try:
            data = _read_attr(LinuxXattrBackend(path), SKIM_NOTES_KEY)
        except XattrError as err:
            if err.errno not in (errno.ENOTSUP,):
                raise NotesError(err.strerror) from None
            data = None
        if data is not None:
            source = NotesSource.XATTR
        else:
            ad = AppleDoubleBackend(path)
            if ad:
                try:
                    data = _read_attr(ad, SKIM_NOTES_KEY)
                except XattrError:
                    data = None
                if data is not None:
                    source = NotesSource.APPLEDOUBLE
            if data is None and os.path.isfile(sidecar_path(path)):
                with open(sidecar_path(path), "rb") as fh:
                    data, source = fh.read(), NotesSource.SIDECAR
        if data is None:
            data = b""
    return (data, source) if with_source else data


def read_notes(path, with_source=False):
    data, source = skim_notes_data(path, with_source=True)
    notes = N.notes_from_data(data)
    return (notes, source) if with_source else notes


def skim_text_notes(path):
    path = os.path.normpath(path)
    if is_bundle(path):
        f = bundled_file(path, TXT_EXTENSION)
        if f:
            with open(f, encoding="utf-8", errors="replace") as fh:
                return fh.read()
    elif ext(path) != SKIM_EXTENSION:
        for backend in (LinuxXattrBackend(path), AppleDoubleBackend(path)):
            try:
                value = shared_manager.get_plist(backend, SKIM_TEXT_NOTES_KEY)
                if isinstance(value, str):
                    return value
            except (XattrError, Exception):
                continue
    # sin notas de texto guardadas: generarlas a partir de las notas
    return N.text_notes(N.notes_from_data(skim_notes_data(path)) or [])


def skim_rtf_notes(path):
    path = os.path.normpath(path)
    if is_bundle(path):
        f = bundled_file(path, RTF_EXTENSION)
        if f:
            with open(f, "rb") as fh:
                return fh.read()
    elif ext(path) != SKIM_EXTENSION:
        for backend in (LinuxXattrBackend(path), AppleDoubleBackend(path)):
            try:
                value = shared_manager.get(backend, SKIM_RTF_NOTES_KEY)
                if value:
                    return value
            except XattrError:
                continue
    notes = N.notes_from_data(skim_notes_data(path)) or []
    return N.rtf_notes(notes) if notes else b""


# --------------------------------------------------------------------------
# escritura


def remove_notes(path):
    """Elimina las notas (atributos extendidos o archivos del paquete). Devuelve avisos."""
    warnings = []
    path = os.path.normpath(path)
    if is_bundle(path):
        failed = False
        for e in (SKIM_EXTENSION, TXT_EXTENSION, RTF_EXTENSION, FDF_EXTENSION):
            f = bundled_file(path, e)
            if f:
                try:
                    os.remove(f)
                except OSError:
                    failed = e != FDF_EXTENSION or failed
        if failed:
            raise NotesError("No se pudo eliminar el archivo de notas.")
        return warnings
    backend = LinuxXattrBackend(path)
    for key in (SKIM_NOTES_KEY, SKIM_TEXT_NOTES_KEY, SKIM_RTF_NOTES_KEY):
        try:
            shared_manager.remove(backend, key)
        except XattrError as e:
            if e.errno not in (ENOATTR, errno.ENOTSUP):
                raise NotesError(e.strerror) from None
    if AppleDoubleBackend(path):
        try:
            if _read_attr(AppleDoubleBackend(path), SKIM_NOTES_KEY) is not None:
                warnings.append(f"Siguen quedando notas en el archivo AppleDouble ._{os.path.basename(path)}; bórrelo si no las quiere.")
        except XattrError:
            pass
    return warnings


def write_notes_data(path, notes_data, text_notes=None, rtf_data=None, syncable=True):
    """Escribe datos de notas (bytes). Equivale a writeSkimNotes:textNotes:RTFNotes:atPath:.

    Devuelve una lista de avisos. Lanza NotesError si falla.
    """
    path = os.path.normpath(path)
    warnings = list(remove_notes(path))
    if not notes_data:
        return warnings
    if text_notes is None or rtf_data is None:
        notes = N.notes_from_data(notes_data) or []
        if notes:
            if text_notes is None:
                text_notes = N.text_notes(notes)
            if rtf_data is None:
                rtf_data = N.rtf_notes(notes)

    if is_bundle(path):
        name = os.path.splitext(os.path.basename(path))[0]
        if name.lower() == BUNDLE_DATA_FILENAME:
            name += "1"
        base = os.path.join(path, name)
        with open(base + "." + SKIM_EXTENSION, "wb") as fh:
            fh.write(notes_data)
        if text_notes:
            with open(base + "." + TXT_EXTENSION, "w", encoding="utf-8") as fh:
                fh.write(text_notes)
        if rtf_data:
            with open(base + "." + RTF_EXTENSION, "wb") as fh:
                fh.write(rtf_data)
        return warnings

    backend = LinuxXattrBackend(path)
    options = XATTR_SYNCABLE if syncable else XATTR_DEFAULT
    try:
        shared_manager.set(backend, SKIM_NOTES_KEY, notes_data, options)
    except XattrError as e:
        if e.errno in _FALLBACK_ERRNOS:
            side = sidecar_path(path)
            with open(side, "wb") as fh:
                fh.write(notes_data)
            if not sys.platform.startswith("win"):     # en Windows es lo normal
                warnings.append(f"Las notas no caben en los atributos extendidos: {e.strerror} "
                                f"Se han guardado en {os.path.basename(side)}, junto al PDF.")
            return warnings
        raise NotesError(e.strerror) from None
    # las versiones de texto son secundarias: si no caben, se omiten
    if text_notes:
        try:
            shared_manager.set_plist(backend, SKIM_TEXT_NOTES_KEY, text_notes, options)
        except XattrError:
            warnings.append("No se pudieron guardar las notas en formato texto (no caben); se regeneran al leerlas.")
    if rtf_data:
        try:
            shared_manager.set(backend, SKIM_RTF_NOTES_KEY, rtf_data, options)
        except XattrError:
            warnings.append("No se pudieron guardar las notas en formato RTF (no caben); se regeneran al leerlas.")
    return warnings


def write_notes(path, notes, syncable=True, text_notes=None, rtf_data=None):
    return write_notes_data(path, N.data_from_notes(notes) if notes else b"", text_notes, rtf_data, syncable)


def has_notes(path, syncable=SYNC_ANY):
    path = os.path.normpath(path)
    if is_bundle(path):
        return bundled_file(path, SKIM_EXTENSION) is not None
    names = []
    try:
        names = LinuxXattrBackend(path).list()
    except XattrError:
        pass
    names += AppleDoubleBackend(path).list()
    sync_name = SKIM_NOTES_KEY + "#S"
    if syncable == SYNC_YES:
        return sync_name in names
    if syncable == SYNC_NO:
        return SKIM_NOTES_KEY in names
    return SKIM_NOTES_KEY in names or sync_name in names or os.path.isfile(sidecar_path(path))
