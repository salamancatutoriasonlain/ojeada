"""Lectura de archivos AppleDouble ("._nombre").

Cuando un Mac copia un archivo a un volumen que no admite atributos
extendidos (FAT, exFAT, muchos recursos SMB/NFS, un .zip o un .tar hecho
con el tar de macOS), guarda esos atributos en un archivo oculto "._nombre"
junto al original. Ahí suelen viajar las notas de Skim cuando un PDF llega
a Linux desde un pendrive.

Formato (todo big-endian):
  cabecera: magic 0x00051607, versión 0x00020000, 16 bytes de relleno,
            número de entradas (u16), entradas (id u32, offset u32, longitud u32)
  la entrada 9 (Finder Info) contiene 32 bytes de FinderInfo seguidos de
  2 bytes de relleno y una cabecera "ATTR" con los atributos extendidos.
"""

import os
import struct

APPLEDOUBLE_MAGIC = 0x00051607
ENTRY_FINDER_INFO = 9
ATTR_MAGIC = b"ATTR"


def appledouble_path(path):
    d, name = os.path.split(path)
    return os.path.join(d, "._" + name)


def read_appledouble_xattrs(path):
    """Devuelve {nombre: bytes} con los atributos guardados en el "._" de `path`.

    Devuelve un diccionario vacío si no hay archivo AppleDouble o no es válido.
    """
    adpath = appledouble_path(path)
    try:
        with open(adpath, "rb") as fh:
            data = fh.read()
    except OSError:
        return {}
    return parse_appledouble(data)


def parse_appledouble(data):
    attrs = {}
    if len(data) < 26:
        return attrs
    magic, _version = struct.unpack_from(">II", data, 0)
    if magic != APPLEDOUBLE_MAGIC:
        return attrs
    (nentries,) = struct.unpack_from(">H", data, 24)
    pos = 26
    for _ in range(nentries):
        if pos + 12 > len(data):
            break
        eid, off, length = struct.unpack_from(">III", data, pos)
        pos += 12
        if eid != ENTRY_FINDER_INFO:
            continue
        # 32 bytes de FinderInfo + 2 de relleno, después la cabecera ATTR
        hdr = off + 34
        if hdr + 36 > len(data) or data[hdr:hdr + 4] != ATTR_MAGIC:
            continue
        # magic, debug_tag, total_size, data_start, data_length, reserved[3], flags u16, num_attrs u16
        (_m, _dbg, _total, _dstart, _dlen, _r1, _r2, _r3, _flags, nattrs) = struct.unpack_from(">4sIIIIIIIHH", data, hdr)
        epos = hdr + 36
        for _ in range(nattrs):
            if epos + 11 > len(data):
                break
            aoff, alen, _aflags, namelen = struct.unpack_from(">IIHB", data, epos)
            name_bytes = data[epos + 11: epos + 11 + namelen]
            name = name_bytes.rstrip(b"\x00").decode("utf-8", "replace")
            if aoff + alen <= len(data):
                attrs[name] = data[aoff: aoff + alen]
            # cada entrada se alinea a 4 bytes
            epos = (epos + 11 + namelen + 3) & ~3
    return attrs
