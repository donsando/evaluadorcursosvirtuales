# Evaluador de Cursos Virtuales

Herramienta de diagnóstico pedagógico para cursos en Canvas. Contiene:

- **`diagnostico_ave_active.html`** — Interfaz web principal. Conecta con la API de IA y evalúa el curso contra la lista de chequeo institucional.
- **`imscc_extractor.py`** — Convierte la exportación `.imscc` de Canvas a un archivo `.md` consolidado listo para enviar a la IA.
- **`pdf_a_texto.py`** — Convierte la arquitectura pedagógica en `.pdf` a texto plano `.txt`.

---

## Requisitos

- Python 3.8 o superior → [python.org/downloads](https://www.python.org/downloads/)
  - En Windows: al instalar, marcar **"Add Python to PATH"**
- Una sola dependencia externa (solo para `pdf_a_texto.py`):

```
pip install pypdf
```

`imscc_extractor.py` no requiere ninguna instalación adicional — usa solo la librería estándar de Python.

---

## Uso directo (con Python instalado)

Hacer doble clic en el archivo `.py`, o desde terminal:

```
python imscc_extractor.py
python pdf_a_texto.py
```

---

## Generar ejecutables `.exe` para Windows (sin necesidad de instalar Python)

Si se quiere distribuir a equipos sin Python, se puede empaquetar cada script en un `.exe` autónomo usando **PyInstaller**. El `.exe` incluye el intérprete y todas las dependencias — el usuario final solo hace doble clic.

### 1. Instalar PyInstaller (una sola vez)

```
pip install pyinstaller pypdf
```

### 2. Generar los ejecutables

Ejecutar desde la carpeta del proyecto:

```
pyinstaller --onefile --windowed --name "IMSCC_Extractor" imscc_extractor.py
pyinstaller --onefile --windowed --name "PDF_a_Texto"     pdf_a_texto.py
```

- `--onefile` → todo en un único `.exe`
- `--windowed` → sin ventana de consola (solo GUI)

Los archivos quedan en la carpeta `dist/`:

```
dist/
  IMSCC_Extractor.exe
  PDF_a_Texto.exe
```

### 3. Distribuir

Copiar los `.exe` de la carpeta `dist/` al equipo destino. No requieren instalación.

> **Nota:** PyInstaller genera el `.exe` para el sistema operativo donde se ejecuta. Para obtener un `.exe` de Windows hay que correr el comando en Windows (no en Mac ni Linux).

---

## Notas sobre la conversión de PDF

`pdf_a_texto.py` usa `pypdf` (librería pura Python). Funciona con PDFs que contienen texto seleccionable. Si el PDF es un escaneo (imagen), no extraerá texto — en ese caso se necesitaría OCR, que no está incluido.
