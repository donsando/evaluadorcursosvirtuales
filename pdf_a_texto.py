#!/usr/bin/env python3
"""
PDF → Texto
───────────
Convierte un archivo PDF a texto plano limpio (.txt),
optimizado como insumo para análisis con LLMs.

Usa pypdf (librería pura Python, sin dependencias nativas).
Requiere Python 3.8+ y: pip install pypdf

Uso: abrir este archivo con Python. Se desplegará un selector de archivo.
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
        "En Linux instala: sudo apt-get install python3-tk\n"
        "En macOS/Windows debería estar incluido con Python."
    )
    sys.exit(1)

try:
    from pypdf import PdfReader
    PYPDF_OK = True
except ImportError:
    PYPDF_OK = False


# ══════════════════════════════════════════════════════════════════════════════
#  LIMPIEZA DEL TEXTO EXTRAÍDO
# ══════════════════════════════════════════════════════════════════════════════

# Ligaduras tipográficas y comillas tipográficas → caracteres estándar
_LIGADURAS = str.maketrans({
    "ﬀ": "ff",  "ﬁ": "fi",  "ﬂ": "fl",
    "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "--", "…": "...",
    "­": "",  # guion suave → eliminar
})

_RE_SOLO_NUMERO    = re.compile(r"^\s*\d{1,4}\s*$")
_RE_GUION_LINEA    = re.compile(r"(\w)-\n(\w)")
_RE_ESPACIOS_MULTI = re.compile(r"[ \t]{2,}")
_RE_BLANCOS_MULTI  = re.compile(r"\n{3,}")


def _detectar_repetitivos(paginas: list[str], umbral: float = 0.65) -> set[str]:
    """Detecta encabezados/pies de página que se repiten en la mayoría de páginas."""
    total = len(paginas)
    if total < 4:
        return set()

    conteo: Counter = Counter()
    for pagina in paginas:
        lineas = pagina.strip().splitlines()
        candidatas = lineas[:3] + lineas[-3:] if len(lineas) >= 6 else lineas
        for linea in set(candidatas):
            limpia = linea.strip()
            if len(limpia) > 3:
                conteo[limpia] += 1

    return {linea for linea, cnt in conteo.items() if cnt / total >= umbral}


def limpiar_texto(paginas: list[str]) -> str:
    """
    Recibe lista de textos por página y retorna texto limpio:
      1. Detecta y elimina headers/footers repetitivos
      2. Elimina líneas que son solo números de página
      3. Recompone palabras partidas con guión al final de línea
      4. Normaliza ligaduras tipográficas
      5. Colapsa múltiples espacios
      6. Reduce líneas en blanco excesivas (máx. 2 seguidas)
    """
    paginas = [p for p in paginas if p and p.strip()]
    if not paginas:
        return ""

    repetitivos = _detectar_repetitivos(paginas)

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
    texto = _RE_GUION_LINEA.sub(r"\1\2", texto)
    texto = texto.translate(_LIGADURAS)
    texto = _RE_ESPACIOS_MULTI.sub(" ", texto)
    texto = _RE_BLANCOS_MULTI.sub("\n\n", texto)
    return texto.strip()


# ══════════════════════════════════════════════════════════════════════════════
#  CONVERSIÓN
# ══════════════════════════════════════════════════════════════════════════════

def convertir_pdf(ruta_pdf: str, ruta_salida: str, cb_progreso=None) -> dict:
    """
    Convierte el PDF a texto limpio usando pypdf y guarda el resultado.

    Args:
        ruta_pdf:    Ruta al archivo .pdf de entrada.
        ruta_salida: Ruta al archivo .txt de salida.
        cb_progreso: Función(mensaje: str, porcentaje: int) para reportar avance.

    Returns:
        Diccionario con estadísticas de la conversión.
    """
    if not PYPDF_OK:
        raise RuntimeError(
            "pypdf no está instalado.\n"
            "Instálalo ejecutando en la terminal:\n\n"
            "    pip install pypdf\n\n"
            "Luego vuelve a abrir este programa."
        )

    ruta_pdf    = Path(ruta_pdf)
    ruta_salida = Path(ruta_salida)

    if cb_progreso:
        cb_progreso("Abriendo PDF…", 10)

    reader = PdfReader(str(ruta_pdf))
    n_paginas = len(reader.pages)

    if n_paginas == 0:
        raise RuntimeError("El PDF no contiene páginas reconocibles.")

    if cb_progreso:
        cb_progreso(f"Extrayendo texto ({n_paginas} páginas)…", 20)

    paginas: list[str] = []
    for i, page in enumerate(reader.pages):
        try:
            texto_pag = page.extract_text() or ""
        except Exception:
            texto_pag = ""
        paginas.append(texto_pag)

        if cb_progreso and n_paginas > 1:
            pct = 20 + int((i + 1) / n_paginas * 55)
            cb_progreso(f"Página {i + 1} / {n_paginas}…", pct)

    texto_total = "".join(paginas).strip()
    if not texto_total:
        raise RuntimeError(
            "No se encontró texto extraíble en el PDF.\n"
            "El archivo puede ser un PDF escaneado (solo imágenes).\n"
            "En ese caso se necesitaría OCR, que no está incluido en esta herramienta."
        )

    if cb_progreso:
        cb_progreso("Limpiando artefactos del PDF…", 78)

    texto_limpio = limpiar_texto(paginas)

    if cb_progreso:
        cb_progreso("Guardando archivo de texto…", 92)

    ruta_salida.parent.mkdir(parents=True, exist_ok=True)
    ruta_salida.write_text(texto_limpio, encoding="utf-8")

    if cb_progreso:
        cb_progreso("Listo.", 100)

    peso_orig_kb = ruta_pdf.stat().st_size / 1024
    peso_out_kb  = ruta_salida.stat().st_size / 1024
    reduccion    = round((1 - peso_out_kb / max(peso_orig_kb, 1)) * 100)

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

        if not PYPDF_OK:
            self.after(200, self._advertir_sin_pypdf)
        else:
            self.after(150, self._seleccionar_pdf)

    # ── Layout ────────────────────────────────────────────────────────────────

    def _construir_ui(self):
        enc = tk.Frame(self, bg=COLOR_AZUL, pady=18)
        enc.pack(fill="x")

        fila_titulo = tk.Frame(enc, bg=COLOR_AZUL)
        fila_titulo.pack()

        tk.Label(fila_titulo, text="📄  PDF → Texto",
                 font=FUENTE_TITULO, fg="white", bg=COLOR_AZUL).pack(side="left")

        chip_txt   = "  [pypdf]" if PYPDF_OK else "  [pypdf no instalado]"
        chip_color = "#a8d5a2"   if PYPDF_OK else "#ffaaaa"
        tk.Label(fila_titulo, text=chip_txt,
                 font=FUENTE_CHIP, fg=chip_color, bg=COLOR_AZUL).pack(side="left", padx=(6, 0))

        tk.Label(enc,
                 text="Convierte PDFs a texto plano optimizado para LLMs",
                 font=FUENTE_SUB, fg="#c5d8ff", bg=COLOR_AZUL).pack(pady=(2, 0))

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

        self._pct = tk.DoubleVar(value=0)
        ttk.Progressbar(cuerpo, variable=self._pct, maximum=100).pack(fill="x", pady=(14, 4))

        self._lbl_status = tk.Label(
            cuerpo, text="", font=FUENTE_STATUS,
            fg=COLOR_GRIS, bg=COLOR_FONDO, anchor="w",
        )
        self._lbl_status.pack(fill="x")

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
            self.after(0, lambda: self._error(str(e)))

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

    def _advertir_sin_pypdf(self):
        messagebox.showwarning(
            "Dependencia faltante",
            "pypdf no está instalado.\n\n"
            "Abre una terminal (cmd o PowerShell) y ejecuta:\n\n"
            "    pip install pypdf\n\n"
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
