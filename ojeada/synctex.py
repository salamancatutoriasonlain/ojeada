"""Sincronización con LaTeX mediante la orden `synctex` de TeX Live.

* Directa (del editor al PDF):  ojeada --displayline LÍNEA archivo.pdf [archivo.tex]
* Inversa (del PDF al editor): Ctrl+Mayús+clic sobre el PDF.
"""

import os
import shlex
import shutil
import subprocess
import sys

from gi.repository import GLib

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

# carpetas habituales de TeX que no siempre están en el PATH de las apps gráficas
_TEX_DIRS = []
if IS_MAC:
    _TEX_DIRS = ["/Library/TeX/texbin", "/opt/homebrew/bin", "/usr/local/bin"]
elif IS_WINDOWS:
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", r"C:\Program Files")):
        if base:
            _TEX_DIRS.append(os.path.join(base, "Programs", "MiKTeX", "miktex", "bin", "x64"))
            _TEX_DIRS.append(os.path.join(base, "MiKTeX", "miktex", "bin", "x64"))
    _TEX_DIRS += [rf"C:\texlive\{y}\bin\windows" for y in range(2035, 2019, -1)]
    _TEX_DIRS += [rf"C:\texlive\{y}\bin\win64" for y in range(2035, 2019, -1)]


def synctex_cmd():
    found = shutil.which("synctex")
    if found:
        return found
    for d in _TEX_DIRS:
        for name in ("synctex.exe", "synctex"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
    return None


if IS_WINDOWS:
    EDITORS = [
        ("TeXstudio", r'"C:\Program Files\texstudio\texstudio.exe" --line %line %file'),
        ("TeXworks (MiKTeX / TeX Live)", "texworks --position=%line %file"),
        ("Visual Studio Code", "code --goto %file:%line"),
        ("Notepad++", r'"C:\Program Files\Notepad++\notepad++.exe" -n%line %file'),
        ("Sublime Text", "subl %file:%line"),
    ]
elif IS_MAC:
    EDITORS = [
        ("TeXShop", "open -a TeXShop %file"),
        ("TeXstudio", "/Applications/texstudio.app/Contents/MacOS/texstudio --line %line %file"),
        ("Visual Studio Code", "/usr/local/bin/code --goto %file:%line"),
        ("BBEdit", "/usr/local/bin/bbedit +%line %file"),
        ("Sublime Text", "/usr/local/bin/subl %file:%line"),
        ("MacVim", "/usr/local/bin/mvim --remote-silent +%line %file"),
    ]
else:
    EDITORS = [
    ("Xed (editor de Mint)", "xed +%line %file"),
    ("TeXstudio", "texstudio --line %line %file"),
    ("Texmaker", "texmaker -line %line %file"),
    ("Kile", "kile --line %line %file"),
    ("Gedit", "gedit +%line %file"),
    ("Visual Studio Code", "code --goto %file:%line"),
    ("VSCodium", "codium --goto %file:%line"),
    ("Sublime Text", "subl %file:%line"),
    ("Emacs (emacsclient)", "emacsclient --no-wait +%line %file"),
    ("Vim (gvim)", "gvim --remote-silent +%line %file"),
]


class SyncTeXError(Exception):
    pass


def available():
    return synctex_cmd() is not None


def _run(args):
    if not available():
        raise SyncTeXError("No se encuentra la orden «synctex». Instale TeX Live "
                           "(sudo apt install texlive-binaries).")
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SyncTeXError(str(e)) from None
    return out.stdout


def _records(text):
    recs, cur = [], {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        if k in ("Output", "Input") and cur:
            recs.append(cur)
            cur = {}
        if k in cur and k in ("Page", "Line"):
            recs.append(cur)
            cur = {}
        cur[k] = v
    if cur:
        recs.append(cur)
    return recs


def forward(pdf, tex, line, column=0):
    """Del código al PDF. Devuelve [(página, (x, y, w, h))] en puntos (arriba-izquierda)."""
    out = _run([synctex_cmd() or "synctex", "view", "-i", f"{int(line)}:{int(column)}:{tex}", "-o", pdf])
    hits = []
    for r in _records(out):
        try:
            page = int(r["Page"]) - 1
            h, v = float(r.get("h", r.get("x", 0))), float(r.get("v", r.get("y", 0)))
            W, H = float(r.get("W", 0)), float(r.get("H", 0))
        except (KeyError, ValueError):
            continue
        if W <= 0:
            W = 20
        if H <= 0:
            H = 12
        hits.append((page, (h, v - H, W, H)))
    return hits


def inverse(pdf, page, x, y):
    """Del PDF al código. Devuelve (archivo, línea) o None."""
    out = _run([synctex_cmd() or "synctex", "edit", "-o", f"{page + 1}:{x:.2f}:{y:.2f}:{pdf}"])
    for r in _records(out):
        f = r.get("Input")
        try:
            line = int(r.get("Line", "0"))
        except ValueError:
            line = 0
        if f and line > 0:
            f = os.path.normpath(os.path.join(os.path.dirname(pdf), f)) if not os.path.isabs(f) else os.path.normpath(f)
            return f, line
    return None


def open_in_editor(command, path, line):
    if not command.strip():
        raise SyncTeXError("Configure el editor de LaTeX en Edición › Preferencias.")
    parts = []
    for tok in shlex.split(command, posix=not IS_WINDOWS):
        if IS_WINDOWS and len(tok) > 1 and tok[0] == tok[-1] == '"':
            tok = tok[1:-1]
        tok = tok.replace("%line", str(line)).replace("%file", path)
        parts.append(tok)
    if "%file" not in command:
        parts.append(path)
    try:
        GLib.spawn_async(parts, flags=GLib.SpawnFlags.SEARCH_PATH)
    except GLib.Error as e:
        raise SyncTeXError(f"No se pudo lanzar el editor: {e.message}") from None
