#!/usr/bin/env python3
"""
PDF → Texto
───────────
Convierte un archivo PDF a texto plano limpio (.txt),
optimizado como insumo para análisis con LLMs.

Usa pdftotext (incluido con Homebrew/poppler). Sin dependencias adicionales.
Requiere Python 3.8+ (incluido en macOS y Windows modernos).
"""

import platform
import re
import subprocess
import sys
import threading
from collections import Counter
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:
    print(
        "Error: tkinter no está disponible.\n"
        "En Linux instala: sudo apt-get install python3-tk"
    )
    sys.exit(1)


# ══════════════════════════════════════════════════════════════════════════════
#  DETECCIÓN DE pdftotext
# ══════════════════════════════════════════════════════════════════════════════

def _encontrar_pdftotext() -> str | None:
    """Busca pdftotext en rutas conocidas y en el PATH del sistema."""
    rutas_fijas = [
        "/opt/homebrew/bin/pdftotext",   # Homebrew Apple Silicon
        "/usr/local/bin/pdftotext",      # Homebrew Intel / Linux
        "/usr/bin/pdftotext",            # Linux nativo
    ]
    for ruta in rutas_fijas:
        if Path(ruta).exists():
            return ruta
    try:
        res = subprocess.run(["which", "pdftotext"], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return None


PDFTOTEXT = _encontrar_pdftotext()


# ══════════════════════════════════════════════════════════════════════════════
#  LIMPIEZA DEL TEXTO EXTRAÍDO
# ══════════════════════════════════════════════════════════════════════════════

# Ligaduras tipográficas y comillas tipográficas → caracteres estándar
_LIGADURAS = str.maketrans({
    "ﬀ": "ff",  "ﬁ": "fi",  "ﬂ": "fl",
    "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
    "‘": "'",   "’": "'",   "“": '"',  "”": '"',
    "–": "-",   "—": "--",  "…": "...",
    "­": "",    # guion suave → eliminar
})

_RE_SOLO_NUMERO    = re.compile(r"^\s*\d{1,4}\s*$")     # líneas que son solo número de página
_RE_GUION_LINEA    = re.compile(r"(\w)-\n(\w)")          # pala-\nbra → palabra
_RE_ESPACIOS_MULTI = re.compile(r"[ \t]{2,}")            # múltiples espacios → uno
_RE_BLANCOS_MULTI  = re.compile(r"\n{3,}")               # más de 2 líneas vacías → 2


def _detectar_repetitivos(paginas: list[str], umbral: float = 0.65) -> set[str]:
    """
    Detecta líneas que aparecen en más del umbral% de las páginas.
    Estas suelen ser encabezados o pies de página del PDF.
    Solo analiza las primeras y últimas 3 líneas de cada página.
    """
    total = len(paginas)
    if total < 4:
        return set()

    conteo: Counter = Counter()
    for pagina in paginas:
        lineas = pagina.strip().splitlines()
        # Examinar solo el inicio y final de cada página
        candidatas = lineas[:3] + lineas[-3:] if len(lineas) >= 6 else lineas
        for linea in set(candidatas):
            limpia = linea.strip()
            if len(limpia) > 3:
                conteo[limpia] += 1

    return {linea for linea, cnt in conteo.items() if cnt / total >= umbral}


def limpiar_texto(texto_raw: str) -> str:
    """
    Limpia el texto extraído por pdftotext aplicando en orden:
      1. Separar páginas por form-feed (\x0c)
      2. Detectar y eliminar headers/footers repetitivos
      3. Eliminar líneas que son solo números de página
      4. Recomponer palabras partidas con guión al final de línea
      5. Normalizar ligaduras tipográficas
      6. Colapsar múltiples espacios en uno
      7. Reducir líneas en blanco excesivas (máx. 2 seguidas)
    """
    # 1. Dividir por páginas (pdftotext inserta \x0c entre páginas)
    paginas = texto_raw.split("\x0c")
    paginas = [p for p in paginas if p.strip()]  # descartar páginas vacías

    # 2. Detectar repetitivos (headers/footers)
    repetitivos = _detectar_repetitivos(paginas)

    # 3. Filtrar líneas en cada página
    partes: list[str] = []
    for pagina in paginas:
        lineas = pagina.splitlines()
        filtradas = [
            l for l in lineas
            if l.strip() not in repetitivos
            and not _RE_SOLO_NUMERO.match(l)
        ]
        partes.append("\n".join(filtradas))

    texto = "\n\n".join(partes)

    # 4. Recomponer palabras partidas (orga-\nnización → organización)
    texto = _RE_GUION_LINEA.sub(r"\1\2", texto)

    # 5. Normalizar ligaduras y caracteres tipográficos
    texto = texto.translate(_LIGADURAS)

    # 6. Colapsar múltiples espacios en uno
    texto = _RE_ESPACIOS_MULTI.sub(" ", texto)

    # 7. Máximo 2 líneas en blanco consecutivas
    texto = _RE_BLANCOS_MULTI.sub("\n\n", texto)

    return texto.strip()


# ══════════════════════════════════════════════════════════════════════════════
#  CONVERSIÓN
# ══════════════════════════════════════════════════════════════════════════════

def contar_paginas_pdf(ruta_pdf: Path) -> int:
    """Cuenta páginas del PDF usando pdfinfo (viene con poppler junto a pdftotext)."""
    try:
        pdfinfo = Path(PDFTOTEXT).parent / "pdfinfo"
        if pdfinfo.exists():
            res = subprocess.run(
                [str(pdfinfo), str(ruta_pdf)],
                capture_output=True, text=True,
            )
            for linea in res.stdout.splitlines():
                if linea.startswith("Pages:"):
                    return int(linea.split(":")[1].strip())
    except Exception:
        pass
    return 0


def convertir_pdf(ruta_pdf: str, ruta_salida: str, cb_progreso=None) -> dict:
    """
    Convierte el PDF a texto limpio y guarda el resultado.

    Args:
        ruta_pdf:    Ruta al archivo .pdf de entrada.
        ruta_salida: Ruta al archivo .txt de salida.
        cb_progreso: Función(mensaje: str, porcentaje: int) para reportar avance.

    Returns:
        Diccionario con estadísticas de la conversión.
    """
    if not PDFTOTEXT:
        raise RuntimeError(
            "pdftotext no está disponible en este sistema.\n"
            "Instálalo con:  brew install poppler\n"
            "Luego vuelve a abrir este programa."
        )

    ruta_pdf    = Path(ruta_pdf)
    ruta_salida = Path(ruta_salida)

    if cb_progreso:
        cb_progreso("Extrayendo texto del PDF…", 15)

    # Llamar a pdftotext: -enc UTF-8, salida a stdout (-)
    # No usamos -nopgbrk para conservar \x0c y poder detectar páginas
    resultado = subprocess.run(
        [PDFTOTEXT, "-enc", "UTF-8", str(ruta_pdf), "-"],
        capture_output=True,
    )

    if resultado.returncode != 0:
        detalle = resultado.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"pdftotext falló (código {resultado.returncode}).\n{detalle}"
        )

    texto_raw = resultado.stdout.decode("utf-8", errors="replace")

    if not texto_raw.strip():
        raise RuntimeError(
            "No se encontró texto extraíble en el PDF.\n"
            "El archivo puede ser un PDF escaneado (solo imágenes).\n"
            "En ese caso se necesitaría OCR, que no está incluido en esta herramienta."
        )

    if cb_progreso:
        cb_progreso("Limpiando artefactos del PDF…", 55)

    texto_limpio = limpiar_texto(texto_raw)

    if cb_progreso:
        cb_progreso("Guardando archivo de texto…", 88)

    ruta_salida.parent.mkdir(parents=True, exist_ok=True)
    ruta_salida.write_text(texto_limpio, encoding="utf-8")

    if cb_progreso:
        cb_progreso("Listo.", 100)

    # Estadísticas
    n_paginas    = texto_raw.count("\x0c") + 1
    peso_orig_kb = ruta_pdf.stat().st_size / 1024
    peso_out_kb  = ruta_salida.stat().st_size / 1024
    reduccion    = round((1 - peso_out_kb / peso_orig_kb) * 100)

    return {
        "archivo_origen":   ruta_pdf.name,
        "archivo_salida":   str(ruta_salida),
        "paginas":          n_paginas,
        "peso_original_kb": round(peso_orig_kb),
        "peso_salida_kb":   round(peso_out_kb),
        "reduccion_pct":    reduccion,
        "caracteres":       len(texto_limpio),
    }


# ══════════════════════════════════════════════════════════════════════════════
#  INTERFAZ GRÁFICA
# ══════════════════════════════════════════════════════════════════════════════

COLOR_AZUL       = "#1a73e8"
COLOR_AZUL_CLARO = "#e8f0fe"
COLOR_FONDO      = "#f8f9fa"
COLOR_TEXTO      = "#202124"
COLOR_GRIS       = "#80868b"
COLOR_VERDE      = "#1e8e3e"
COLOR_ROJO       = "#c5221f"

FUENTE_TITULO = ("Helvetica", 15, "bold")
FUENTE_SUB    = ("Helvetica", 10)
FUENTE_LABEL  = ("Helvetica", 10, "bold")
FUENTE_VALOR  = ("Helvetica", 10)
FUENTE_BOTON  = ("Helvetica", 10, "bold")
FUENTE_STATUS = ("Helvetica", 9)
FUENTE_CHIP   = ("Helvetica", 8, "bold")


class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("PDF → Texto")
        self.configure(bg=COLOR_FONDO)
        self.resizable(False, False)

        self._ruta_pdf: str | None = None
        self._ruta_salida: str | None = None

        self._construir_ui()
        self._centrar(520, 400)

        if not PDFTOTEXT:
            self.after(200, self._advertir_sin_herramienta)
        else:
            self.after(150, self._seleccionar_pdf)

    # ── Layout ────────────────────────────────────────────────────────────────

    def _construir_ui(self):
        # Encabezado
        enc = tk.Frame(self, bg=COLOR_AZUL, pady=18)
        enc.pack(fill="x")

        fila_titulo = tk.Frame(enc, bg=COLOR_AZUL)
        fila_titulo.pack()

        tk.Label(fila_titulo, text="📄  PDF → Texto",
                 font=FUENTE_TITULO, fg="white", bg=COLOR_AZUL).pack(side="left")

        # Chip que indica el motor en uso
        if PDFTOTEXT:
            chip_txt   = "  [pdftotext]"
            chip_color = "#a8d5a2"
        else:
            chip_txt   = "  [sin herramienta]"
            chip_color = "#ffaaaa"

        tk.Label(fila_titulo, text=chip_txt,
                 font=FUENTE_CHIP, fg=chip_color, bg=COLOR_AZUL).pack(side="left", padx=(6, 0))

        tk.Label(enc,
                 text="Convierte PDFs a texto plano optimizado para LLMs",
                 font=FUENTE_SUB, fg="#c5d8ff", bg=COLOR_AZUL).pack(pady=(2, 0))

        # Cuerpo
        cuerpo = tk.Frame(self, bg=COLOR_FONDO, padx=28, pady=22)
        cuerpo.pack(fill="both", expand=True)

        self._fila(cuerpo,
                   "Archivo PDF:",
                   "Ningún archivo seleccionado",
                   "Examinar…", self._seleccionar_pdf, "lbl_pdf")

        tk.Frame(cuerpo, height=2, bg=COLOR_FONDO).pack()

        self._fila(cuerpo,
                   "Archivo de salida (.txt):",
                   "(se creará junto al PDF original)",
                   "Cambiar…", self._seleccionar_salida, "lbl_salida")

        tk.Frame(cuerpo, height=1, bg="#dadce0").pack(fill="x", pady=(14, 0))

        # Barra de progreso
        self._pct = tk.DoubleVar(value=0)
        ttk.Progressbar(cuerpo, variable=self._pct, maximum=100).pack(fill="x", pady=(14, 4))

        self._lbl_status = tk.Label(
            cuerpo, text="", font=FUENTE_STATUS,
            fg=COLOR_GRIS, bg=COLOR_FONDO, anchor="w",
        )
        self._lbl_status.pack(fill="x")

        # Botón principal
        self._btn = tk.Button(
            cuerpo,
            text="Convertir a texto",
            font=FUENTE_BOTON,
            bg=COLOR_AZUL, fg="white",
            activebackground="#1557b0", activeforeground="white",
            relief="flat", padx=24, pady=9,
            cursor="hand2", state="disabled",
            command=self._iniciar,
        )
        self._btn.pack(pady=(14, 0))

    def _fila(self, padre, etiqueta, placeholder, texto_btn, accion, attr):
        """Crea una fila con etiqueta, campo de ruta y botón de selección."""
        tk.Label(padre, text=etiqueta, font=FUENTE_LABEL,
                 fg=COLOR_TEXTO, bg=COLOR_FONDO, anchor="w").pack(fill="x")

        fila = tk.Frame(padre, bg=COLOR_FONDO)
        fila.pack(fill="x", pady=(4, 8))

        lbl = tk.Label(
            fila, text=placeholder, font=FUENTE_VALOR,
            fg=COLOR_GRIS, bg="white", relief="solid", bd=1,
            anchor="w", padx=10,
        )
        lbl.pack(side="left", fill="x", expand=True, ipady=7)

        tk.Button(
            fila, text=texto_btn, font=FUENTE_VALOR,
            bg=COLOR_AZUL_CLARO, fg=COLOR_AZUL,
            activebackground="#d0e3ff", relief="solid", bd=1,
            padx=10, cursor="hand2", command=accion,
        ).pack(side="left", padx=(8, 0), ipady=7)

        setattr(self, attr, lbl)

    # ── Selección de rutas ────────────────────────────────────────────────────

    def _seleccionar_pdf(self):
        ruta = filedialog.askopenfilename(
            title="Seleccionar archivo PDF",
            filetypes=[("Archivos PDF", "*.pdf"), ("Todos los archivos", "*.*")],
        )
        if not ruta:
            return

        self._ruta_pdf = ruta
        self.lbl_pdf.config(text=self._truncar(Path(ruta).name, 52), fg=COLOR_TEXTO)

        # Ruta de salida por defecto: misma carpeta, mismo nombre, extensión .txt
        auto = str(Path(ruta).parent / (Path(ruta).stem + ".txt"))
        self._ruta_salida = auto
        self.lbl_salida.config(text=self._truncar(auto, 52), fg="#444")

        self._btn.config(state="normal")
        self._pct.set(0)
        self._lbl_status.config(text="")

    def _seleccionar_salida(self):
        ruta = filedialog.asksaveasfilename(
            title="Guardar texto como…",
            defaultextension=".txt",
            filetypes=[
                ("Archivo de texto", "*.txt"),
                ("Markdown", "*.md"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if ruta:
            self._ruta_salida = ruta
            self.lbl_salida.config(text=self._truncar(ruta, 52), fg="#444")

    # ── Conversión ────────────────────────────────────────────────────────────

    def _iniciar(self):
        if not self._ruta_pdf or not self._ruta_salida:
            return
        self._btn.config(state="disabled", text="Convirtiendo…")
        self._pct.set(0)
        self._lbl_status.config(text="Iniciando…", fg=COLOR_GRIS)
        threading.Thread(target=self._ejecutar, daemon=True).start()

    def _ejecutar(self):
        def progreso(msg: str, pct: int):
            self._pct.set(pct)
            self._lbl_status.config(text=msg, fg=COLOR_GRIS)
            self.update_idletasks()

        try:
            stats = convertir_pdf(self._ruta_pdf, self._ruta_salida, progreso)
            self.after(0, lambda: self._resultado(stats))
        except Exception as e:
            self.after(0, lambda e=e: self._error(str(e)))

    def _resultado(self, s: dict):
        self._pct.set(100)
        self._lbl_status.config(text="✅  Conversión completada", fg=COLOR_VERDE)
        self._btn.config(state="normal", text="Convertir otro PDF")

        msg = (
            f"📄  Archivo:       {s['archivo_origen']}\n"
            f"📑  Páginas:       {s['paginas']}\n"
            f"🔤  Caracteres:    {s['caracteres']:,}\n\n"
            f"💾  Peso original: {s['peso_original_kb']:,} KB\n"
            f"💾  Peso del .txt: {s['peso_salida_kb']:,} KB  (−{s['reduccion_pct']}%)\n\n"
            f"Guardado en:\n{s['archivo_salida']}\n\n"
            f"¿Abrir la carpeta?"
        )
        if messagebox.askyesno("✅  Conversión completada", msg):
            self._abrir_carpeta(str(Path(s["archivo_salida"]).parent))

    def _error(self, msg: str):
        self._btn.config(state="normal", text="Convertir a texto")
        self._lbl_status.config(text="❌  Error en la conversión", fg=COLOR_ROJO)
        messagebox.showerror("Error", f"Ocurrió un problema:\n\n{msg}")

    def _advertir_sin_herramienta(self):
        messagebox.showwarning(
            "Herramienta no encontrada",
            "No se encontró pdftotext en este sistema.\n\n"
            "Instálalo con:\n"
            "    brew install poppler\n\n"
            "Luego vuelve a abrir este programa.",
        )

    # ── Utilidades ────────────────────────────────────────────────────────────

    @staticmethod
    def _abrir_carpeta(ruta: str):
        sistema = platform.system()
        if sistema == "Darwin":
            subprocess.run(["open", ruta])
        elif sistema == "Windows":
            subprocess.run(["explorer", ruta])
        else:
            subprocess.run(["xdg-open", ruta])

    @staticmethod
    def _truncar(texto: str, max_len: int) -> str:
        return texto if len(texto) <= max_len else "…" + texto[-(max_len - 1):]

    def _centrar(self, w: int, h: int):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")


# ══════════════════════════════════════════════════════════════════════════════
#  PUNTO DE ENTRADA
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    App().mainloop()
