# Image Scraper

Proyecto simple para extraer imagenes de paginas web usando Python, sin dependencias externas.

## Requisitos

Ya deje una copia portable de Python en:

```powershell
.\.tools\python-3.14.6\python.exe
```

Tambien puedes usar un Python instalado globalmente si luego decides instalarlo en Windows.

## Uso rapido

Con el helper recomendado para Windows:

```powershell
.\scrape-images.bat "https://example.com"
```

O llamando Python directo:

```powershell
.\.tools\python-3.14.6\python.exe .\image_scraper.py "https://example.com"
```

Las imagenes quedan en `downloads\<dominio>`.

## Opciones utiles

Ver imagenes detectadas sin descargar:

```powershell
.\scrape-images.bat "https://example.com" --dry-run
```

Limitar descargas:

```powershell
.\scrape-images.bat "https://example.com" --limit 20
```

Cambiar carpeta de salida:

```powershell
.\scrape-images.bat "https://example.com" --output "imagenes"
```

Ignorar archivos pequenos, util para saltar iconos:

```powershell
.\scrape-images.bat "https://example.com" --min-bytes 10000
```

Varias URLs:

```powershell
.\scrape-images.bat "https://example.com" "https://www.python.org"
```

Tambien existe `scrape-images.ps1`, pero en algunos Windows la politica de ejecucion bloquea scripts de PowerShell.

## Notas

- El scraper detecta imagenes en `img`, `source srcset`, `meta og:image`, enlaces directos a imagenes y estilos con `background-image`.
- Algunas paginas cargan imagenes con JavaScript despues de abrirse; este scraper no ejecuta JavaScript.
- Respeta los terminos de uso, derechos de autor y reglas del sitio que vayas a revisar.
