# Ojeada 0.6

Lector **y editor** de PDF para Linux inspirado en **Skim**: misma disposición, mismas herramientas e iconos dibujados a partir de los de Skim. Funciona con GTK 3, que es lo que usa Cinnamon.

Las **notas son compatibles con Skim para macOS**: se guardan igual que en el Mac, en atributos extendidos del PDF y sin tocar su contenido. Además, desde la 0.2 Ojeada edita el propio PDF (páginas, imágenes, texto), así que no hacen falta PDF Arranger, PDF-Shuffler ni LibreOffice Draw.

Autor: Cuco R. Estampa <empunto@hotmail.com>. Licencia: GPL 3 o posterior.

## Windows y macOS

Desde la 0.6 hay instalador para **Windows 10 y 11** y `.dmg` para **Mac con chip M** y **Mac Intel**. Se compilan en GitHub Actions; los pasos están en `COMPILAR-WINDOWS-MAC.md`.

## Instalación (Linux Mint 22.x)

```
sudo apt install ./ojeada_0.6.1-1_all.deb
```

Para que sea el lector por omisión: clic derecho en un PDF › *Abrir con* › *Ojeada* › *Establecer como predeterminado*.

## Lectura y notas

- **Ventana como la de Skim**, con panel de contenido (miniaturas, índice, resultados de búsqueda) y panel de notas (notas y capturas).
- **Ajuste del zoom:** al ancho de página (Ctrl+8) o a la página completa (Ctrl+9), con dos botones en la barra. El ajuste se mantiene al cambiar el tamaño de la ventana, y con la página completa AvPág y RePág pasan de página en página.
- **Herramientas:** texto, desplazamiento, lupa, selección de área y nota.
- **Nueve tipos de nota**, con editor de color, grosor, flechas, fuente…; trazos a mano alzada suavizados (tableta Wacom).
- **Cortar, copiar y pegar notas** (Ctrl+X/C/V). Pegar texto crea una nota de texto; pegar una imagen la inserta en la página.
- **Capturas** (Ctrl+Mayús+N): ventanitas flotantes con una zona del PDF, que se quedan abiertas mientras lees otra parte. Se recuerdan por documento.
- **Marcadores** (Ctrl+D) entre documentos, y *Marcar página* / *Ir a la página marcada*.
- **Barra de lectura** (Ctrl+R), **pantalla completa** (F11) y **presentación** (F5) con transiciones (fundido, empujar, cubrir, barrido, zoom).
- **Lectura en voz alta** (Ctrl+Mayús+R) de la selección o desde la página actual, con speech-dispatcher o espeak-ng.
- **Sincronización con LaTeX (SyncTeX)**: Ctrl+Mayús+clic en el PDF abre el código en el editor (xed, TeXstudio, Texmaker, Kile, VS Code…); desde el editor, `ojeada --displayline LÍNEA archivo.pdf archivo.tex` salta al PDF y resalta la línea. El PDF se recarga solo al recompilar.
- **Exportar** el PDF con notas incrustadas, las notas como .skim, texto o RTF, o todo el **texto** del documento.

## Edición del PDF (menús Páginas y Contenido)

- **Catálogo de páginas** (botón *Catálogo* de la barra, o Ctrl+Mayús+O), al estilo de PDF-Shuffler / PDF Arranger: todas las páginas en una cuadrícula que se dibuja en segundo plano, así que va fluida incluso con cientos de páginas.
  - Reordenar arrastrando; girar, duplicar, eliminar, cortar, copiar y pegar páginas (Ctrl+X/C/V); **deshacer y rehacer** cualquier paso (Ctrl+Z, Ctrl+Mayús+Z).
  - Añadir páginas de otros PDF o imágenes desde *Añadir* o **arrastrando los archivos desde Nemo** al punto exacto de la cuadrícula.
  - Menú *Páginas*: **Tamaño de página** (ajustar a un papel A4, A3, Carta… con escala, estirado o márgenes, o cambio relativo en %), **Dividir páginas** en columnas y filas (iguales o con porcentajes) y **Fusionar páginas** varias en una hoja (n-up), con margen y orden.
  - Menú *Exportar*: la selección como PDF, **páginas como imágenes PNG o JPG** (seleccionadas, todas, un intervalo, impares, pares o una de cada N, a la resolución que quieras) y dividir el documento en varios PDF.
  - *Guardar como…* escribe el resultado en otro archivo sin tocar el original; *Aplicar cambios* lo lleva al documento abierto.
  - Ctrl+rueda cambia el tamaño de las miniaturas y doble clic amplía una página.
- **Páginas sueltas:** insertar, duplicar, eliminar, subir/bajar y girar, también con clic derecho en las miniaturas.
- **Recorte:** a la zona seleccionada (una página o todas), recorte automático de márgenes, quitar recorte.
- **Imágenes:** con la herramienta de selección (Ctrl+4) se hace clic en una imagen del PDF y se mueve o redimensiona con los tiradores (Mayús para deformar). Clic derecho: guardar, copiar, sustituir o eliminar. *Insertar imagen en la página* coloca una nueva.
- **Texto:** *Añadir texto a la página*, *Sustituir el texto seleccionado* (tapa el original y escribe el nuevo), *Tapar con blanco* y *Censura definitiva* (tapa de negro y convierte la página en imagen, sin texto recuperable debajo).
- **Aplanar las notas** en el contenido del PDF y **reducir el tamaño** del archivo recomprimiendo imágenes.
- Todo se puede **deshacer** (Ctrl+Z) y no se escribe en el archivo hasta que guardas (Ctrl+S).

## Preferencias

Edición › *Preferencias* (Ctrl+,): editor de LaTeX, tipo y duración de la transición, velocidad de la voz y si se recuerdan las capturas y la última página.

## Licencia

Ojeada es software libre bajo la **GNU GPL versión 3 o posterior**. Los iconos y el formato de notas se basan en Skim y SkimNotes (© Christiaan Hofman, Adam Maxwell y colaboradores), publicados con licencia BSD de 3 cláusulas, que es compatible con la GPL; su aviso de copyright se conserva en `/usr/share/doc/ojeada/copyright`.
