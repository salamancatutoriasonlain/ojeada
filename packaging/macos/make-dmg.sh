#!/bin/bash
# Crea el .dmg de Ojeada a partir de dist/Ojeada.app (PyInstaller).
#   bash packaging/macos/make-dmg.sh Apple-Silicon|Intel
set -euo pipefail
cd "$(dirname "$0")/../.."
NAME="${1:-$(uname -m)}"
VER="$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"", open("ojeada/__init__.py").read()).group(1))')"
APP="dist/Ojeada.app"
OUT="dist-installer/Ojeada-$VER-macOS-$NAME.dmg"
mkdir -p dist-installer

# firma «ad hoc» (sin certificado de Apple): imprescindible en los Mac con chip M
codesign --force --deep --sign - "$APP" || echo "Aviso: no se pudo volver a firmar (PyInstaller ya lo firmó)"
codesign --verify --deep --strict "$APP" || echo "Aviso: la verificación de la firma ha fallado"

STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Aplicaciones"
cat > "$STAGE/Léeme.txt" <<EOF
Ojeada $VER — lector y editor de PDF inspirado en Skim
© 2026 Cuco R. Estampa <empunto@hotmail.com> · Licencia GPL 3

INSTALACIÓN
Arrastre Ojeada.app a la carpeta Aplicaciones.

PRIMERA VEZ QUE SE ABRE
Ojeada no está firmado con un certificado de Apple, así que macOS avisa
de que «no se puede verificar el desarrollador». Para abrirlo:
  1. Intente abrirlo una vez (doble clic) y cierre el aviso.
  2. Vaya a Ajustes del Sistema › Privacidad y seguridad.
  3. Abajo aparece «Se ha bloqueado Ojeada»: pulse «Abrir igualmente».
Después ya se abre normalmente.
(También vale, en el Terminal:  xattr -dr com.apple.quarantine /Applications/Ojeada.app)

Las notas se guardan como en Skim (atributos extendidos), así que son
compatibles con Skim en el mismo Mac.
EOF

hdiutil create -volname "Ojeada $VER" -srcfolder "$STAGE" -ov -format UDZO -fs HFS+ "$OUT"
rm -rf "$STAGE"
echo "Creado $OUT"
