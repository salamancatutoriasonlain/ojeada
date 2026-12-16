#!/bin/bash
# Construye ojeada_<versión>_all.deb para Linux Mint 22.x / Ubuntu 24.04
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SKIMNOTES="${SKIMNOTES:-$HERE/../skimnotes-linux/skimnotes_linux}"
VERSION="$(python3 -c "import sys; sys.path.insert(0, '$HERE'); import ojeada; print(ojeada.__version__)")-1"
PKG=ojeada
OUT="${1:-$HERE/dist}"
ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/share/$PKG" "$ROOT/usr/share/applications" \
           "$ROOT/usr/share/man/man1" "$ROOT/usr/share/doc/$PKG" "$ROOT/usr/share/icons/hicolor/scalable/apps"

cp -r "$HERE/ojeada" "$ROOT/usr/share/$PKG/"
cp -rL "$SKIMNOTES" "$ROOT/usr/share/$PKG/skimnotes_linux"
find "$ROOT/usr/share/$PKG" -name '__pycache__' -prune -exec rm -rf {} +
find "$ROOT/usr/share/$PKG" -type f -exec chmod 0644 {} +
find "$ROOT/usr/share/$PKG" -type d -exec chmod 0755 {} +

cat > "$ROOT/usr/bin/ojeada" <<'EOF'
#!/usr/bin/python3
import sys
sys.path.insert(0, "/usr/share/ojeada")
from ojeada.app import main
sys.exit(main())
EOF
chmod 0755 "$ROOT/usr/bin/ojeada"

cat > "$ROOT/usr/bin/ojeada-displayline" <<'SH'
#!/bin/sh
# Sincronización directa con SyncTeX, como displayline de Skim:
#   ojeada-displayline [-r] [-b] [-g] LÍNEA ARCHIVO.pdf [ARCHIVO.tex]
exec ojeada --displayline "$@"
SH
chmod 0755 "$ROOT/usr/bin/ojeada-displayline"

install -m 0644 "$HERE/data/ojeada.desktop" "$ROOT/usr/share/applications/ojeada.desktop"
install -m 0644 "$HERE/data/ojeada.svg" "$ROOT/usr/share/icons/hicolor/scalable/apps/ojeada.svg"
for s in 16 24 32 48 64 128 256; do
    install -d "$ROOT/usr/share/icons/hicolor/${s}x${s}/apps"
    install -m 0644 "$HERE/data/icon-$s.png" "$ROOT/usr/share/icons/hicolor/${s}x${s}/apps/ojeada.png"
done
gzip -9n -c "$HERE/data/ojeada.1" > "$ROOT/usr/share/man/man1/ojeada.1.gz"
chmod 0644 "$ROOT/usr/share/man/man1/ojeada.1.gz"

install -m 0644 "$HERE/README.md" "$ROOT/usr/share/doc/$PKG/README.md"
cat > "$ROOT/usr/share/doc/$PKG/copyright" <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: Ojeada
Source: https://skim-app.sourceforge.io/

Files: *
Copyright: 2026 Cuco R. Estampa <empunto@hotmail.com>
License: GPL-3+
 Este programa es software libre: puede redistribuirlo y/o modificarlo según
 los términos de la Licencia Pública General de GNU publicada por la Free
 Software Foundation, ya sea la versión 3 de la Licencia o (a su elección)
 cualquier versión posterior.
 .
 Se distribuye con la esperanza de que sea útil, pero SIN NINGUNA GARANTÍA;
 ni siquiera la garantía implícita de COMERCIABILIDAD o IDONEIDAD PARA UN
 PROPÓSITO PARTICULAR. Consulte la Licencia Pública General de GNU.
 .
 En Debian y derivadas, el texto completo de la licencia está en
 /usr/share/common-licenses/GPL-3.

Files: ojeada/icons.py skimnotes_linux/*
Copyright: 2007-2026 Christiaan Hofman, Adam R. Maxwell and contributors (Skim, SkimNotes)
           2026 Cuco R. Estampa <empunto@hotmail.com> (adaptación a Linux)
Comment: Diseños de iconos y formato de notas de Skim. Este código se publica
 con licencia BSD, compatible con la GPL; el conjunto se distribuye bajo GPL-3+.
License: BSD-3-clause
 Redistribution and use in source and binary forms, with or without
 modification, are permitted provided that the following conditions are met:
 .
 Redistributions of source code must retain the above copyright notice, this
 list of conditions and the following disclaimer.
 .
 Redistributions in binary form must reproduce the above copyright notice,
 this list of conditions and the following disclaimer in the documentation
 and/or other materials provided with the distribution.
 .
 Neither the name of the copyright holders nor the names of any other
 contributors may be used to endorse or promote products derived from this
 software without specific prior written permission.
 .
 THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
 AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
 DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE
 FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
 SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
 CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
 OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
EOF
chmod 0644 "$ROOT/usr/share/doc/$PKG/copyright"
printf '%s (%s) noble; urgency=medium\n\n  * 0.6.1: en el catálogo se pueden soltar PDF e imágenes arrastrados desde el\n    gestor de archivos, sobre las miniaturas o en cualquier parte de la ventana.\n  * 0.6: versiones para Windows (instalador) y macOS (.dmg); notas en\n    atributos de Skim en macOS y en archivo .skim en Windows; voz de cada\n    sistema; prueba automática con --self-test.\n  * 0.5.1: en el catálogo se puede seleccionar mientras se generan las\n    miniaturas, y Mayús+clic o Mayús+flechas seleccionan por orden de páginas.\n  * 0.5: catálogo con deshacer/rehacer, tamaño de página, dividir y fusionar\n    páginas, exportar páginas como PNG/JPG y miniaturas en segundo plano.\n  * 0.4: catálogo de páginas al estilo de PDF-Shuffler, con botón en la barra:\n    arrastrar y soltar archivos, cortar/copiar/pegar páginas, exportar la\n    selección, guardar como, tamaño de miniaturas y vista ampliada.\n  * 0.3.1: los ajustes al ancho y a la página completa usan la página que se\n    está viendo, no la más grande del documento.\n  * 0.3: ajuste del zoom a la página completa (Ctrl+9), además del ajuste\n    al ancho (Ctrl+8).\n  * 0.2: capturas, marcadores, SyncTeX, recorte, transiciones, lectura en voz\n    alta, organizador de páginas y edición de imágenes y texto del PDF.\n    Icono nuevo. Licencia GPL-3+.\n\n -- Cuco R. Estampa <empunto@hotmail.com>  %s\n' \
    "$PKG" "$VERSION" "$(date -R)" | gzip -9n > "$ROOT/usr/share/doc/$PKG/changelog.Debian.gz"
chmod 0644 "$ROOT/usr/share/doc/$PKG/changelog.Debian.gz"

SIZE=$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Architecture: all
Maintainer: Cuco R. Estampa <empunto@hotmail.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, python3-cairo, gir1.2-gtk-3.0, gir1.2-poppler-0.18, python3-pikepdf, python3-pil
Recommends: speech-dispatcher | espeak-ng
Suggests: texlive-binaries
Section: graphics
Priority: optional
Homepage: https://skim-app.sourceforge.io/
Description: lector y editor de PDF inspirado en Skim, con notas compatibles con macOS
 Ojeada es un lector de PDF para escritorios GTK (Cinnamon, MATE, Xfce,
 GNOME) con la disposición y las herramientas de Skim: miniaturas, índice,
 búsqueda con lista de resultados, panel de notas, herramientas de texto,
 desplazamiento, lupa, selección y nota, barra de lectura, capturas,
 marcadores, sincronización con LaTeX (SyncTeX), lectura en voz alta,
 pantalla completa y presentación con transiciones.
 .
 También edita el PDF: organizar, insertar, girar, eliminar, extraer y dividir
 páginas; recortar márgenes; mover, redimensionar y sustituir imágenes; añadir
 y sustituir texto; censurar; aplanar notas y reducir el tamaño.
 .
 Las notas (de texto, ancladas, círculos, cajas, resaltados, subrayados,
 tachados, líneas y trazos a mano) se guardan como en Skim, en atributos
 extendidos del PDF y sin modificar su contenido, así que son compatibles con
 Skim para macOS. También puede exportarlas incrustadas en el PDF, como .skim,
 texto o RTF.
EOF

mkdir -p "$OUT"
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$OUT/${PKG}_${VERSION}_all.deb" >/dev/null
echo "$OUT/${PKG}_${VERSION}_all.deb"
