# Compilar Ojeada para Windows y macOS

Ojeada usa GTK 3 y Poppler, que en Windows y macOS hay que llevar dentro del
programa. Para no necesitar un PC con Windows ni un Mac, la compilación se
hace en los equipos de **GitHub Actions** (gratis en repositorios públicos):

| Sistema | Archivo que se obtiene |
|---|---|
| Windows 10 y 11 (64 bits) | `Ojeada-X.Y.Z-Windows-instalador.exe` y `Ojeada-X.Y.Z-Windows-portatil.zip` |
| Mac con chip M (M1, M2, M3, M4…) | `Ojeada-X.Y.Z-macOS-Apple-Silicon.dmg` |
| Mac con procesador Intel | `Ojeada-X.Y.Z-macOS-Intel.dmg` |

Cada compilación prueba el programa antes de empaquetarlo y después
(`Ojeada --self-test`): abre un PDF, lo dibuja, edita páginas, guarda notas,
abre la ventana y el catálogo. Los informes van junto a los archivos.

## Primera vez

1. Cree una cuenta en <https://github.com> si no la tiene.
2. Pulse **New repository**, llámelo `ojeada`, márquelo como **Public** y créelo.
3. Suba el contenido de esta carpeta. Con git, desde una terminal en esta carpeta:

   ```
   git init
   git add .
   git commit -m "Ojeada"
   git branch -M main
   git remote add origin https://github.com/SU_USUARIO/ojeada.git
   git push -u origin main
   ```

   (Si prefiere la web: «uploading an existing file» y arrastrar todo,
   **incluida la carpeta oculta `.github`**; en Nemo se ven con Ctrl+H.)

## Compilar

1. En el repositorio, pestaña **Actions** › **Compilar Ojeada** › **Run workflow**.
2. Tarda unos 15-25 minutos. Al terminar, abajo en **Artifacts** están
   `Ojeada-Windows`, `Ojeada-macOS-Apple-Silicon` y `Ojeada-macOS-Intel`.

Para publicar una versión con descarga directa, cree una etiqueta:

```
git tag v0.6.0
git push origin v0.6.0
```

y GitHub crea una página «Release» con el instalador y los .dmg.

## Avisos al instalar

* **Windows**: como el instalador no está firmado con un certificado de pago,
  SmartScreen puede decir «Windows protegió su PC». Pulse *Más información* ›
  *Ejecutar de todas formas*.
* **macOS**: tampoco está firmado por Apple. La primera vez, ábralo, cierre el
  aviso y vaya a *Ajustes del Sistema › Privacidad y seguridad › Abrir igualmente*.
  El .dmg lleva un `Léeme.txt` con los pasos.
* Las librerías de Homebrew exigen la versión de macOS del equipo de
  compilación (hoy macOS 15 Sequoia o posterior).

## Diferencias con la versión de Linux

* **Notas**: en macOS se guardan en atributos extendidos con los mismos nombres
  que Skim (compatibles con Skim en el mismo Mac). En Windows, que no tiene
  atributos extendidos, van en un archivo `.skim` junto al PDF.
* **Voz**: «say» en macOS y la voz de Windows en Windows.
* **SyncTeX**: busca `synctex` en MiKTeX o TeX Live (Windows) y en MacTeX
  (`/Library/TeX/texbin`). El editor se elige en Preferencias.
* En el Mac, los menús van en la barra de menús de arriba.
