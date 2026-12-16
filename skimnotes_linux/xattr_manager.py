"""Port de SKNExtendedAttributeManager a Linux.

Skim guarda las notas en el atributo extendido "net_sourceforge_skim-app_notes"
(más "_text_notes" y "_rtf_notes"). Si el valor pasa de 2048 bytes lo comprime
con bzip2 y lo trocea en fragmentos de 2048 bytes con nombres únicos; el
atributo principal pasa a ser un pequeño plist "envoltorio" que indica el
nombre base y el número de fragmentos. Desde macOS 10.10 los nombres llevan
el sufijo "#S" para que el atributo se sincronice (iCloud).

En Linux los atributos de usuario deben ir en el espacio de nombres "user.",
que es exactamente lo que hacen rsync -X, cp --preserve=xattr, Samba, etc. al
copiar desde un Mac. Este módulo traduce los nombres de forma transparente.

Incluye las correcciones de la auditoría:
  * los fragmentos no heredan XATTR_CREATE / XATTR_REPLACE;
  * un fragmento que falla devuelve error y deshace la escritura parcial;
  * los errores de lectura distintos de "no existe" se propagan.
"""

import bz2
import ctypes
import ctypes.util
import errno
import os
import plistlib
import sys
import uuid

from .appledouble import read_appledouble_xattrs

MAX_XATTR_LENGTH = 2048
MAX_NAME_PREFIX_LENGTH = 80
MIN_EXTRA_NAME_LENGTH = 34
PREFIX = "net_sourceforge_skim-app"

FRAGMENT_NAME_SEPARATOR = "-"
NAME_SEPARATOR = "_"
UNIQUE_KEY_SUFFIX = "_unique_key"
WRAPPER_KEY_SUFFIX = "_has_wrapper"
FRAGMENTS_KEY_SUFFIX = "_number_of_fragments"

SYNCABLE_FLAG = "#S"
SYNCABLE_SEPARATOR = "#"

LINUX_NAMESPACE = "user."
IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform.startswith("win")
# Linux exige el espacio de nombres "user."; macOS usa los nombres tal cual
# (los mismos que escribe Skim); Windows no tiene atributos extendidos y se
# recurre al archivo .skim junto al PDF.
NAMESPACE = "" if IS_MAC else LINUX_NAMESPACE
FLAG_CREATE, FLAG_REPLACE = 1, 2      # valores de Linux; cada plataforma los traduce

ENOATTR = getattr(errno, "ENOATTR", errno.ENODATA)

# opciones (mismos valores que SKNXattrFlags)
XATTR_DEFAULT = 0
XATTR_NOFOLLOW = 1 << 0
XATTR_CREATE_ONLY = 1 << 1
XATTR_REPLACE_ONLY = 1 << 2
XATTR_NO_SPLIT = 1 << 3
XATTR_NO_COMPRESS = 1 << 4
XATTR_SYNCABLE = 1 << 5


class XattrError(OSError):
    """Error de atributos extendidos con mensaje en castellano."""


_MESSAGES = {
    errno.ENOTSUP: "El sistema de archivos no admite atributos extendidos o están desactivados.",
    errno.ERANGE: "Búfer demasiado pequeño para los nombres de atributo.",
    errno.EPERM: "Este objeto del sistema de archivos no admite atributos extendidos.",
    errno.ENOTDIR: "Un componente de la ruta no es un directorio.",
    errno.ENAMETOOLONG: "Nombre de archivo demasiado largo.",
    errno.EACCES: "Permiso denegado para esta ruta.",
    errno.ELOOP: "Demasiados enlaces simbólicos al resolver la ruta.",
    errno.EIO: "Error de entrada/salida.",
    errno.EINVAL: "Opciones no reconocidas.",
    errno.EEXIST: "Se pidió crear el atributo, pero ya existe.",
    ENOATTR: "El atributo no existe.",
    errno.EROFS: "Sistema de archivos de solo lectura: no se pueden cambiar los atributos.",
    errno.E2BIG: "El valor del atributo extendido es demasiado grande.",
    errno.ENOSPC: "No queda espacio para atributos extendidos en este archivo "
                  "(ext4 limita el total a unos 4 KB por archivo).",
    errno.ENOENT: "El archivo no existe.",
}


def xattr_error(err, path):
    return XattrError(err, _MESSAGES.get(err, "Error desconocido."), path)


def is_bzip(data):
    return data is not None and data[:3] == b"BZh"


def is_plist(data):
    return data is not None and data[:8] == b"bplist00"


def bunzip(data):
    try:
        return bz2.decompress(data)
    except (OSError, ValueError, EOFError):
        return None


def bzip(data):
    return bz2.compress(data, 5)


# --------------------------------------------------------------------------
# Backends: de dónde se leen los atributos


class _MacXattr:
    """Atributos extendidos de macOS mediante la libc (os.*xattr solo existe en Linux)."""
    NOFOLLOW, CREATE, REPLACE = 0x1, 0x2, 0x4

    def __init__(self):
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        c = ctypes
        self.getxattr = libc.getxattr
        self.getxattr.argtypes = [c.c_char_p, c.c_char_p, c.c_void_p, c.c_size_t, c.c_uint32, c.c_int]
        self.getxattr.restype = c.c_ssize_t
        self.setxattr = libc.setxattr
        self.setxattr.argtypes = [c.c_char_p, c.c_char_p, c.c_void_p, c.c_size_t, c.c_uint32, c.c_int]
        self.setxattr.restype = c.c_int
        self.listxattr = libc.listxattr
        self.listxattr.argtypes = [c.c_char_p, c.c_char_p, c.c_size_t, c.c_int]
        self.listxattr.restype = c.c_ssize_t
        self.removexattr = libc.removexattr
        self.removexattr.argtypes = [c.c_char_p, c.c_char_p, c.c_int]
        self.removexattr.restype = c.c_int

    @staticmethod
    def _fail():
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))

    def _opt(self, follow):
        return 0 if follow else self.NOFOLLOW

    def list(self, path, follow=True):
        p = os.fsencode(path)
        n = self.listxattr(p, None, 0, self._opt(follow))
        if n < 0:
            self._fail()
        buf = ctypes.create_string_buffer(n or 1)
        n = self.listxattr(p, buf, n, self._opt(follow))
        if n < 0:
            self._fail()
        return [x.decode("utf-8", "replace") for x in buf.raw[:n].split(b"\0") if x]

    def get(self, path, name, follow=True):
        p, k = os.fsencode(path), name.encode("utf-8")
        n = self.getxattr(p, k, None, 0, 0, self._opt(follow))
        if n < 0:
            self._fail()
        buf = ctypes.create_string_buffer(n or 1)
        n = self.getxattr(p, k, buf, n, 0, self._opt(follow))
        if n < 0:
            self._fail()
        return buf.raw[:n]

    def set(self, path, name, value, flags=0, follow=True):
        opt = self._opt(follow)
        if flags & FLAG_CREATE:
            opt |= self.CREATE
        if flags & FLAG_REPLACE:
            opt |= self.REPLACE
        buf = ctypes.create_string_buffer(bytes(value), len(value))
        if self.setxattr(os.fsencode(path), name.encode("utf-8"), buf, len(value), 0, opt) != 0:
            self._fail()

    def remove(self, path, name, follow=True):
        if self.removexattr(os.fsencode(path), name.encode("utf-8"), self._opt(follow)) != 0:
            self._fail()


class _LinuxXattr:
    def list(self, path, follow=True):
        return os.listxattr(path, follow_symlinks=follow)

    def get(self, path, name, follow=True):
        return os.getxattr(path, name, follow_symlinks=follow)

    def set(self, path, name, value, flags=0, follow=True):
        f = (os.XATTR_CREATE if flags & FLAG_CREATE else 0) | (os.XATTR_REPLACE if flags & FLAG_REPLACE else 0)
        os.setxattr(path, name, value, f, follow_symlinks=follow)

    def remove(self, path, name, follow=True):
        os.removexattr(path, name, follow_symlinks=follow)


class _NoXattr:
    """Windows: sin atributos extendidos (las notas van al archivo .skim)."""

    def _fail(self, *a, **k):
        raise OSError(errno.ENOTSUP, "No hay atributos extendidos en este sistema")
    list = get = set = remove = _fail


if IS_MAC:
    _SYS = _MacXattr()
elif hasattr(os, "getxattr"):
    _SYS = _LinuxXattr()
else:
    _SYS = _NoXattr()


class LinuxXattrBackend:
    """Atributos extendidos reales del sistema de archivos (espacio "user." en
    Linux; nombres de Skim tal cual en macOS; no disponibles en Windows)."""

    writable = True

    def __init__(self, path, follow=True):
        self.path = path
        self.follow = follow

    def _sys(self, name):
        return NAMESPACE + name

    def list(self):
        try:
            names = _SYS.list(self.path, self.follow)
        except OSError as e:
            raise xattr_error(e.errno, self.path) from None
        return [n[len(NAMESPACE):] for n in names if n.startswith(NAMESPACE)]

    def get(self, name):
        try:
            return _SYS.get(self.path, self._sys(name), self.follow)
        except OSError as e:
            raise xattr_error(e.errno, self.path) from None

    def set(self, name, value, flags=0):
        try:
            _SYS.set(self.path, self._sys(name), value, flags, self.follow)
        except OSError as e:
            raise xattr_error(e.errno, self.path) from None

    def remove(self, name):
        try:
            _SYS.remove(self.path, self._sys(name), self.follow)
        except OSError as e:
            raise xattr_error(e.errno, self.path) from None


class AppleDoubleBackend:
    """Atributos leídos de un archivo "._nombre" (solo lectura)."""

    writable = False

    def __init__(self, path):
        self.path = path
        self._attrs = read_appledouble_xattrs(path)

    def __bool__(self):
        return bool(self._attrs)

    def list(self):
        return list(self._attrs)

    def get(self, name):
        try:
            return self._attrs[name]
        except KeyError:
            raise xattr_error(ENOATTR, self.path) from None

    def set(self, name, value, flags=0):
        raise xattr_error(errno.EROFS, self.path)

    def remove(self, name):
        raise xattr_error(errno.EROFS, self.path)


# --------------------------------------------------------------------------


class ExtendedAttributeManager:

    def __init__(self, prefix=PREFIX):
        if prefix is None:
            self.unique_key = self.wrapper_key = self.fragments_key = None
            self.name_prefix = None
        else:
            self.unique_key = prefix + UNIQUE_KEY_SUFFIX
            self.wrapper_key = prefix + WRAPPER_KEY_SUFFIX
            self.fragments_key = prefix + FRAGMENTS_KEY_SUFFIX
            self.name_prefix = prefix[:MAX_NAME_PREFIX_LENGTH] + NAME_SEPARATOR

    # -- nombres ---------------------------------------------------------

    def names(self, backend, include_fragments=False):
        out = []
        for name in backend.list():
            if (include_fragments or self.name_prefix is None or not name.startswith(self.name_prefix)
                    or len(name) < len(self.name_prefix) + MIN_EXTRA_NAME_LENGTH):
                out.append(name)
        return out

    def _unique_name(self):
        return self.name_prefix + str(uuid.uuid4()).upper()

    @staticmethod
    def _suffix(attr):
        j = attr.find(SYNCABLE_SEPARATOR)
        return "" if j == -1 or j == len(attr) - 1 else attr[j:]

    # -- lectura ---------------------------------------------------------

    def get(self, backend, attr):
        """Lee un atributo reensamblando los fragmentos si hace falta."""
        try:
            value = backend.get(attr)
        except XattrError as e:
            if e.errno == ENOATTR and SYNCABLE_SEPARATOR not in attr:
                attr = attr + SYNCABLE_FLAG
                value = backend.get(attr)  # propaga el error si tampoco existe
            else:
                raise

        if self.name_prefix and is_plist(value):
            try:
                plist = plistlib.loads(value)
            except Exception:
                plist = None
            if isinstance(plist, dict) and plist.get(self.wrapper_key):
                unique = plist.get(self.unique_key)
                count = plist.get(self.fragments_key) or 0
                if not isinstance(unique, str) or count <= 0:
                    raise XattrError(errno.EINVAL, "No se pudo reensamblar el atributo.", backend.path)
                unique += FRAGMENT_NAME_SEPARATOR
                suffix = self._suffix(attr)
                buf = bytearray()
                for i in range(count):
                    name = f"{unique}{i}{suffix}"
                    try:
                        sub = backend.get(name)
                    except XattrError as e:
                        sub = None
                        if i == 0 and suffix and e.errno == ENOATTR:
                            try:
                                sub = backend.get(f"{unique}{i}")
                                suffix = ""
                            except XattrError:
                                sub = None
                    if sub is None:
                        raise XattrError(errno.EINVAL, f"Falta el fragmento {name} del atributo {attr}.", backend.path)
                    buf += sub
                value = bunzip(bytes(buf))
                if value is None:
                    raise XattrError(errno.EINVAL, "Datos no válidos.", backend.path)
        return value

    def get_plist(self, backend, attr):
        data = self.get(backend, attr)
        if is_bzip(data):
            data = bunzip(data)
            if data is None:
                raise XattrError(errno.EINVAL, "Datos no válidos.", backend.path)
        return plistlib.loads(data)

    # -- escritura -------------------------------------------------------

    def set(self, backend, attr, value, options=XATTR_DEFAULT):
        if options & XATTR_SYNCABLE and SYNCABLE_SEPARATOR not in attr:
            attr += SYNCABLE_FLAG

        flags = 0
        if options & XATTR_CREATE_ONLY:
            flags |= FLAG_CREATE
        if options & XATTR_REPLACE_ONLY:
            flags |= FLAG_REPLACE

        if not (options & XATTR_NO_SPLIT) and self.name_prefix and len(value) > MAX_XATTR_LENGTH:
            value = bzip(value)
            unique = self._unique_name()
            n = len(value) // MAX_XATTR_LENGTH + (1 if len(value) % MAX_XATTR_LENGTH else 0)
            wrapper = {self.wrapper_key: True, self.unique_key: unique, self.fragments_key: n}
            backend.set(attr, plistlib.dumps(wrapper, fmt=plistlib.FMT_BINARY), flags)
            suffix = self._suffix(attr)
            base = unique + FRAGMENT_NAME_SEPARATOR
            written = []
            try:
                for i in range(n):
                    name = f"{base}{i}{suffix}"
                    # los fragmentos son nombres nuevos: sin CREATE/REPLACE
                    backend.set(name, value[i * MAX_XATTR_LENGTH:(i + 1) * MAX_XATTR_LENGTH], 0)
                    written.append(name)
            except XattrError:
                for name in written:
                    try:
                        backend.remove(name)
                    except XattrError:
                        pass
                try:
                    backend.remove(attr)
                except XattrError:
                    pass
                raise
        else:
            backend.set(attr, value, flags)

    def set_plist(self, backend, attr, obj, options=XATTR_DEFAULT):
        data = plistlib.dumps(obj, fmt=plistlib.FMT_BINARY)
        if (((options & XATTR_NO_SPLIT) or self.name_prefix is None)
                and not (options & XATTR_NO_COMPRESS) and len(data) > MAX_XATTR_LENGTH):
            data = bzip(data)
        self.set(backend, attr, data, options)

    # -- borrado ---------------------------------------------------------

    def remove(self, backend, attr):
        try:
            raw = backend.get(attr)
        except XattrError as e:
            raw = None
            if e.errno == ENOATTR and SYNCABLE_SEPARATOR not in attr:
                try:
                    raw = backend.get(attr + SYNCABLE_FLAG)
                    attr = attr + SYNCABLE_FLAG
                except XattrError:
                    raw = None

        if raw is not None and self.name_prefix and is_plist(raw):
            try:
                plist = plistlib.loads(raw)
            except Exception:
                plist = None
            if isinstance(plist, dict) and plist.get(self.wrapper_key):
                unique = str(plist.get(self.unique_key)) + FRAGMENT_NAME_SEPARATOR
                suffix = self._suffix(attr)
                for i in range(plist.get(self.fragments_key) or 0):
                    try:
                        backend.remove(f"{unique}{i}{suffix}")
                    except XattrError as e:
                        if i == 0 and suffix and e.errno == ENOATTR:
                            try:
                                backend.remove(f"{unique}{i}")
                                suffix = ""
                            except XattrError:
                                pass

        backend.remove(attr)  # propaga ENOATTR si no existía
        if SYNCABLE_SEPARATOR not in attr:
            try:
                self.remove(backend, attr + SYNCABLE_FLAG)
            except XattrError:
                pass
        return True


shared_manager = ExtendedAttributeManager()
