#!/usr/bin/env python3
"""
IMSCC Extractor
───────────────
Extrae los componentes pedagógicos de un paquete de curso .imscc
(evaluaciones QTI, páginas de contenido, estructura de módulos)
sin incluir los archivos multimedia pesados (imágenes, videos, PDFs).

También genera un archivo contenido_consolidado.md con TODO el contenido
en texto plano, listo para ser enviado como contexto a un LLM.

Uso: abrir este archivo con Python. Se desplegará un selector de archivo.
Requiere Python 3.8+ (incluido en macOS y Windows modernos).
"""

import html as html_std
import json
import os
import platform
import re
import subprocess
import sys
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

# ── Importar tkinter (incluido en Python stdlib) ──────────────────────────────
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


# ══════════════════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN — qué incluir y qué excluir al extraer
# ══════════════════════════════════════════════════════════════════════════════

ALWAYS_INCLUDE = [
    "imsmanifest.xml",
    "course_settings/",
    "non_cc_assessments/",
    "wiki_content/",
]

CONDITIONAL_INCLUDE = [
    "lti_resource_links/",
    "external_content/",
]

SKIP_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp", ".tiff",
    ".mp4", ".mp3", ".wav", ".ogg", ".webm", ".m4v", ".mov", ".avi", ".m4a",
    ".pdf", ".zip", ".7z", ".tar", ".gz", ".rar",
    ".ttf", ".woff", ".woff2", ".eot",
    ".swf", ".flv",
}

SKIP_PREFIXES = [
    "web_resources/",
    "__MACOSX/",
    ".DS_Store",
]

# Namespaces conocidos
NS_CANVAS = "{http://canvas.instructure.com/xsd/cccv1p0}"
NS_QTI    = "{http://www.imsglobal.org/xsd/ims_qtiasiv1p2}"
NS_LTI    = "{http://www.imsglobal.org/xsd/imsbasiclti_v1p0}"


# ══════════════════════════════════════════════════════════════════════════════
#  UTILIDADES XML
# ══════════════════════════════════════════════════════════════════════════════

def _quitar_ns(arbol: ET.ElementTree) -> ET.ElementTree:
    """Elimina prefijos de namespace de todos los tags del árbol."""
    for elem in arbol.iter():
        if "}" in elem.tag:
            elem.tag = elem.tag.split("}", 1)[1]
    return arbol


def _findtext(elem, *paths) -> str:
    """Busca texto en múltiples rutas XPath y retorna el primero encontrado."""
    for path in paths:
        val = elem.findtext(path)
        if val is not None:
            return val.strip()
    return ""


# ══════════════════════════════════════════════════════════════════════════════
#  LÓGICA DE FILTRADO Y EXTRACCIÓN DEL .imscc
# ══════════════════════════════════════════════════════════════════════════════

def debe_incluir(nombre: str) -> bool:
    for skip in SKIP_PREFIXES:
        if nombre.startswith(skip) or nombre == skip:
            return False
    if Path(nombre).suffix.lower() in SKIP_EXTENSIONS:
        return False
    for prefijo in ALWAYS_INCLUDE:
        if nombre == prefijo or nombre.startswith(prefijo):
            return True
    for prefijo in CONDITIONAL_INCLUDE:
        if nombre.startswith(prefijo):
            return True
    return False


def obtener_archivos(zf: zipfile.ZipFile) -> list:
    return [
        info for info in zf.infolist()
        if not info.filename.endswith("/") and debe_incluir(info.filename)
    ]


def peso_mb(archivos: list) -> float:
    return sum(i.file_size for i in archivos) / (1024 * 1024)


_RESERVADOS_WIN = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def nombre_seguro(nombre: str) -> str:
    """Devuelve un nombre de archivo válido en Windows, macOS y Linux."""
    partes = nombre.replace("\\", "/").split("/")
    seguras: list[str] = []
    for parte in partes:
        parte = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", parte)
        parte = parte.strip(" .")
        if not parte:
            parte = "_"
        if parte.split(".")[0].upper() in _RESERVADOS_WIN:
            parte = "_" + parte
        seguras.append(parte)
    return "/".join(seguras)


def _prefijo_nt(p: Path) -> Path:
    """En Windows, convierte a ruta de longitud extendida (evita MAX_PATH=260)."""
    if os.name != "nt":
        return p
    s = os.path.abspath(str(p))
    return Path(s) if s.startswith("\\\\?\\") else Path("\\\\?\\" + s)


def _sin_prefijo_nt(p) -> str:
    s = str(p)
    return s[4:] if s.startswith("\\\\?\\") else s


def titulo_del_manifest(zf: zipfile.ZipFile) -> str:
    try:
        with zf.open("imsmanifest.xml") as f:
            arbol = ET.parse(f)
            _quitar_ns(arbol)
            for elem in arbol.iter("string"):
                if elem.text and elem.text.strip():
                    return elem.text.strip()
    except Exception:
        pass
    return "Curso sin título"


def extraer_imscc(ruta_imscc: str, carpeta_destino: str, cb_progreso=None) -> dict:
    ruta      = Path(ruta_imscc)
    destino   = Path(carpeta_destino)
    destino_d = _prefijo_nt(destino)

    avisos: list[str] = []

    with zipfile.ZipFile(ruta, "r") as zf:
        todos            = zf.namelist()
        seleccionados    = obtener_archivos(zf)
        peso_total       = peso_mb(seleccionados)
        titulo           = titulo_del_manifest(zf)

        destino_d.mkdir(parents=True, exist_ok=True)

        total = len(seleccionados)
        for i, info in enumerate(seleccionados):
            if cb_progreso:
                cb_progreso(i, total, info.filename)
            dest_archivo = destino_d / nombre_seguro(info.filename)
            try:
                dest_archivo.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(dest_archivo, "wb") as dst:
                    dst.write(src.read())
            except OSError as ex:
                avisos.append(f"{info.filename}: {ex}")

        if cb_progreso:
            cb_progreso(total, total, "Generando archivo consolidado...")

        qti  = [f for f in seleccionados if f.filename.endswith(".qti")]
        wiki = [f for f in seleccionados if "wiki_content/" in f.filename and f.filename.endswith(".html")]
        lti  = [f for f in seleccionados if "lti_resource_links/" in f.filename]

        resumen = {
            "curso":                  titulo,
            "archivo_origen":         ruta.name,
            "peso_original_mb":       round(ruta.stat().st_size / (1024 * 1024), 2),
            "peso_extraido_mb":       round(peso_total, 2),
            "archivos_extraidos":     total,
            "archivos_omitidos":      len(todos) - total,
            "evaluaciones_qti":       len(qti),
            "paginas_contenido_html": len(wiki),
            "actividades_lti_h5p":    len(lti),
            "carpeta_destino":        _sin_prefijo_nt(destino_d),
        }

        # Generar archivo consolidado
        ruta_md = crear_archivo_consolidado(destino_d, titulo, ruta.name, avisos)
        resumen["archivo_consolidado"] = _sin_prefijo_nt(ruta_md)
        resumen["peso_consolidado_kb"] = round(ruta_md.stat().st_size / 1024, 1)

        resumen["errores_extraccion"] = avisos

        if avisos:
            with open(destino_d / "errores_extraccion.txt", "w", encoding="utf-8") as f:
                f.write("\n".join(avisos))

        with open(destino_d / "resumen_extraccion.json", "w", encoding="utf-8") as f:
            json.dump(resumen, f, ensure_ascii=False, indent=2)

        return resumen


# ══════════════════════════════════════════════════════════════════════════════
#  PARSERS DE CONTENIDO
# ══════════════════════════════════════════════════════════════════════════════

# ── HTML → texto limpio ───────────────────────────────────────────────────────

class _HTMLaTexto(HTMLParser):
    """Extrae texto plano de HTML descartando scripts, estilos e imágenes."""

    _BLOQUES = {
        "p", "div", "section", "article", "header", "footer", "main",
        "h1", "h2", "h3", "h4", "h5", "h6",
        "li", "ul", "ol", "tr", "th", "td", "table",
        "blockquote", "pre", "br", "hr",
    }
    _OMITIR  = {"script", "style", "head", "noscript", "iframe", "svg", "canvas"}
    _HEADING = {"h1": 3, "h2": 4, "h3": 5, "h4": 6, "h5": 6, "h6": 6}

    def __init__(self):
        super().__init__()
        self._partes: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._OMITIR:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in self._BLOQUES:
            self._partes.append("\n")
        if tag in self._HEADING:
            self._partes.append("#" * self._HEADING[tag] + " ")

    def handle_endtag(self, tag):
        if tag in self._OMITIR:
            self._skip = max(0, self._skip - 1)
            return
        if not self._skip and tag in self._BLOQUES:
            self._partes.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self._partes.append(data)

    def handle_entityref(self, name):
        if not self._skip:
            self._partes.append(html_std.unescape(f"&{name};"))

    def handle_charref(self, name):
        if not self._skip:
            self._partes.append(html_std.unescape(f"&#{name};"))

    def resultado(self) -> str:
        texto = "".join(self._partes)
        texto = re.sub(r"[ \t]+", " ", texto)
        texto = re.sub(r"\n[ \t]+", "\n", texto)
        texto = re.sub(r"\n{3,}", "\n\n", texto)
        return texto.strip()


def html_a_texto(html_str: str) -> str:
    parser = _HTMLaTexto()
    try:
        parser.feed(html_str)
        return parser.resultado()
    except Exception:
        return re.sub(r"<[^>]+>", " ", html_str).strip()


# ── Parsear módulos (module_meta.xml) ─────────────────────────────────────────

def parsear_modulos(ruta: Path) -> list[dict]:
    """Retorna lista de módulos [{titulo, posicion, items:[{titulo, tipo}]}]."""
    try:
        arbol = ET.parse(ruta)
        _quitar_ns(arbol)
        raiz = arbol.getroot()
    except Exception:
        return []

    modulos = []
    for mod in raiz.findall(".//module"):
        titulo   = _findtext(mod, "title")
        posicion = int(_findtext(mod, "position") or 0)
        items = []
        for item in mod.findall(".//items/item"):
            t = _findtext(item, "title")
            c = _findtext(item, "content_type")
            p = int(_findtext(item, "position") or 0)
            if t:
                items.append({"titulo": t, "tipo": c, "pos": p})
        items.sort(key=lambda x: x["pos"])
        modulos.append({"titulo": titulo, "posicion": posicion, "items": items})

    modulos.sort(key=lambda m: m["posicion"])
    return modulos


# ── Parsear rúbricas (rubrics.xml) ────────────────────────────────────────────

def parsear_rubricas(ruta: Path) -> list[dict]:
    """Retorna lista de rúbricas [{titulo, puntos_max, criterios:[...]}]."""
    try:
        arbol = ET.parse(ruta)
        _quitar_ns(arbol)
        raiz = arbol.getroot()
    except Exception:
        return []

    rubricas = []
    for rub in raiz.findall(".//rubric"):
        titulo    = _findtext(rub, "title")
        puntos_mx = _findtext(rub, "points_possible")
        criterios = []
        for crit in rub.findall(".//criteria/criterion"):
            desc      = _findtext(crit, "description")
            desc_larga = _findtext(crit, "long_description")
            puntos    = _findtext(crit, "points")
            niveles   = []
            for rating in crit.findall(".//ratings/rating"):
                r_desc  = _findtext(rating, "description")
                r_larga = _findtext(rating, "long_description")
                r_pts   = _findtext(rating, "points")
                niveles.append({"desc": r_desc, "detalle": r_larga, "pts": r_pts})
            criterios.append({
                "descripcion":  desc,
                "detalle":      desc_larga,
                "puntos":       puntos,
                "niveles":      niveles,
            })
        rubricas.append({"titulo": titulo, "puntos_max": puntos_mx, "criterios": criterios})

    return rubricas


# ── Parsear QTI ───────────────────────────────────────────────────────────────

def _meta_qti(elem, campo: str) -> str:
    """Busca un campo en <qtimetadata> dentro de elem."""
    for f in elem.findall(".//qtimetadatafield"):
        lbl = f.find("fieldlabel")
        ent = f.find("fieldentry")
        if lbl is not None and lbl.text == campo and ent is not None:
            return (ent.text or "").strip()
    return ""


def _parsear_item(item: ET.Element, numero: int) -> dict | None:
    tipo   = _meta_qti(item, "question_type") or "unknown"
    titulo = item.get("title", f"Pregunta {numero}")

    # Texto de la pregunta (puede estar HTML-encoded)
    texto_el = item.find(".//presentation/material/mattext")
    if texto_el is None or not texto_el.text:
        return None
    texto = html_a_texto(html_std.unescape(texto_el.text))

    # Opciones
    opciones = []
    for op in item.findall(".//response_label"):
        op_id = op.get("ident", "")
        mt    = op.find(".//mattext")
        if mt is not None and mt.text:
            opciones.append({"id": op_id, "texto": html_a_texto(html_std.unescape(mt.text))})

    # Respuesta correcta: respcondition que tiene <setvar>100</setvar>
    correcta = None
    for cond in item.findall(".//respcondition"):
        sv = cond.find("setvar")
        if sv is not None and (sv.text or "").strip() == "100":
            ve = cond.find(".//varequal")
            if ve is not None:
                correcta = ve.text
                break

    return {
        "numero":    numero,
        "titulo":    titulo,
        "tipo":      tipo,
        "texto":     texto,
        "opciones":  opciones,
        "correcta":  correcta,
    }


def parsear_qti(ruta: Path) -> dict:
    """
    Retorna {nombre, tipo ('banco'|'evaluacion'|'desconocido'), preguntas:[...]}.
    """
    try:
        arbol = ET.parse(ruta)
        _quitar_ns(arbol)
        raiz = arbol.getroot()
    except Exception:
        return {"nombre": ruta.stem, "tipo": "desconocido", "preguntas": []}

    banco      = raiz.find("objectbank")
    assessment = raiz.find("assessment")

    if banco is not None:
        contenedor = banco
        tipo       = "banco"
        nombre     = _meta_qti(banco, "bank_title") or ruta.stem
    elif assessment is not None:
        contenedor = assessment
        tipo       = "evaluacion"
        nombre     = assessment.get("title") or ruta.stem
    else:
        return {"nombre": ruta.stem, "tipo": "desconocido", "preguntas": []}

    preguntas = []
    for num, item in enumerate(contenedor.findall(".//item"), 1):
        p = _parsear_item(item, num)
        if p:
            preguntas.append(p)

    return {"nombre": nombre, "tipo": tipo, "preguntas": preguntas}


# ── Parsear actividades LTI ───────────────────────────────────────────────────

def parsear_lti(ruta: Path) -> dict:
    """Retorna {titulo, url_herramienta, url_recurso} de un archivo LTI."""
    try:
        arbol = ET.parse(ruta)
        _quitar_ns(arbol)
        raiz = arbol.getroot()

        titulo  = _findtext(raiz, ".//title") or ruta.stem
        url_h   = _findtext(raiz, ".//secure_launch_url") or _findtext(raiz, ".//launch_url")

        # URL específica del recurso H5P (en <property name="resource_link_url">)
        url_r = ""
        for prop in raiz.iter("property"):
            if "resource_link_url" in (prop.get("name") or ""):
                url_r = (prop.text or "").strip()
                break

        return {"titulo": titulo, "url_herramienta": url_h, "url_recurso": url_r}
    except Exception:
        return {"titulo": ruta.stem, "url_herramienta": "", "url_recurso": ""}


# ══════════════════════════════════════════════════════════════════════════════
#  GENERADOR DEL ARCHIVO CONSOLIDADO
# ══════════════════════════════════════════════════════════════════════════════

LETRAS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

def _sep(lineas: list[str]):
    lineas += ["", "---", ""]

def crear_archivo_consolidado(carpeta: Path, titulo_curso: str, nombre_origen: str, avisos: list[str] | None = None) -> Path:
    """
    Lee todos los archivos extraídos y genera contenido_consolidado.md
    con el contenido completo del curso en texto legible por un LLM.
    Los problemas de lectura se registran en `avisos` (no dentro del .md).
    """
    if avisos is None:
        avisos = []
    L: list[str] = []

    # ── Encabezado ────────────────────────────────────────────────────────────
    L.append(f"# {titulo_curso}")
    L.append("")
    L.append(f"> **Archivo origen:** `{nombre_origen}`  ")
    L.append(f"> **Generado:** {date.today().isoformat()}")
    _sep(L)

    # ══ SECCIÓN 1: Estructura del curso ══════════════════════════════════════
    L.append("## SECCIÓN 1 — ESTRUCTURA DEL CURSO")
    L.append("")

    ruta_modulos = carpeta / "course_settings" / "module_meta.xml"
    if ruta_modulos.exists():
        try:
            modulos = parsear_modulos(ruta_modulos)
        except Exception as ex:
            avisos.append(f"module_meta.xml: {ex}")
            modulos = []
        if modulos:
            for mod in modulos:
                L.append(f"### Módulo {mod['posicion']}: {mod['titulo']}")
                L.append("")
                for item in mod["items"]:
                    tipo_str = f" *({item['tipo']})*" if item["tipo"] else ""
                    L.append(f"- {item['titulo']}{tipo_str}")
                L.append("")
        else:
            L.append("*(No se encontraron módulos)*")
            L.append("")
    else:
        L.append("*(module_meta.xml no encontrado)*")
        L.append("")

    _sep(L)

    # ══ SECCIÓN 2: Contenido de páginas ══════════════════════════════════════
    L.append("## SECCIÓN 2 — CONTENIDO DE PÁGINAS")
    L.append("")

    carpeta_wiki = carpeta / "wiki_content"
    if carpeta_wiki.exists():
        paginas = sorted(carpeta_wiki.glob("*.html"))
        if paginas:
            for pagina in paginas:
                L.append(f"### {pagina.stem}")
                L.append("")
                try:
                    html_raw = pagina.read_text(encoding="utf-8", errors="replace")
                    texto    = html_a_texto(html_raw)
                    L.append(texto if texto else "*(sin contenido textual)*")
                except Exception as ex:
                    avisos.append(f"{pagina.name}: {ex}")
                    L.append("*(contenido no disponible)*")
                L.append("")
        else:
            L.append("*(No se encontraron páginas HTML)*")
            L.append("")
    else:
        L.append("*(carpeta wiki_content no encontrada)*")
        L.append("")

    _sep(L)

    # ══ SECCIÓN 3: Evaluaciones ═══════════════════════════════════════════════
    L.append("## SECCIÓN 3 — EVALUACIONES Y BANCOS DE PREGUNTAS")
    L.append("")

    carpeta_qti = carpeta / "non_cc_assessments"
    if carpeta_qti.exists():
        archivos_qti = sorted(carpeta_qti.glob("*.qti"))
        if archivos_qti:
            for archivo in archivos_qti:
                try:
                    datos = parsear_qti(archivo)
                except Exception as ex:
                    avisos.append(f"{archivo.name}: {ex}")
                    continue
                tipo_str = "Banco de preguntas" if datos["tipo"] == "banco" else "Evaluación"
                L.append(f"### {tipo_str}: {datos['nombre']}")
                L.append("")

                if datos["preguntas"]:
                    for pq in datos["preguntas"]:
                        L.append(f"**Pregunta {pq['numero']}** | *{pq['tipo']}*")
                        L.append("")
                        L.append(pq["texto"])
                        L.append("")
                        for idx, op in enumerate(pq["opciones"]):
                            letra    = LETRAS[idx] if idx < len(LETRAS) else str(idx + 1)
                            marca    = " ✓" if op["id"] == pq["correcta"] else ""
                            L.append(f"- {letra}) {op['texto']}{marca}")
                        L.append("")
                else:
                    L.append("*(Sin preguntas parseables en este archivo)*")
                    L.append("")
        else:
            L.append("*(No se encontraron archivos QTI)*")
            L.append("")
    else:
        L.append("*(carpeta non_cc_assessments no encontrada)*")
        L.append("")

    _sep(L)

    # ══ SECCIÓN 4: Rúbricas ════════════════════════════════════════════════════
    L.append("## SECCIÓN 4 — RÚBRICAS DE EVALUACIÓN")
    L.append("")

    ruta_rub = carpeta / "course_settings" / "rubrics.xml"
    if ruta_rub.exists() and ruta_rub.stat().st_size > 100:
        try:
            rubricas = parsear_rubricas(ruta_rub)
        except Exception as ex:
            avisos.append(f"rubrics.xml: {ex}")
            rubricas = []
        if rubricas:
            for rub in rubricas:
                L.append(f"### {rub['titulo']}  *(puntaje total: {rub['puntos_max']})*")
                L.append("")
                for crit in rub["criterios"]:
                    L.append(f"#### Criterio: {crit['descripcion']}  *(máx. {crit['puntos']} pts)*")
                    if crit["detalle"]:
                        L.append(f"> {crit['detalle']}")
                    L.append("")
                    if crit["niveles"]:
                        L.append("| Nivel | Detalle | Puntos |")
                        L.append("|---|---|---|")
                        for nv in crit["niveles"]:
                            detalle_md = nv["detalle"].replace("|", "\\|").replace("\n", " ")
                            L.append(f"| {nv['desc']} | {detalle_md} | {nv['pts']} |")
                    L.append("")
        else:
            L.append("*(No se encontraron rúbricas)*")
            L.append("")
    else:
        L.append("*(rubrics.xml no encontrado o vacío)*")
        L.append("")

    _sep(L)

    # ══ SECCIÓN 5: Actividades interactivas ════════════════════════════════════
    L.append("## SECCIÓN 5 — ACTIVIDADES INTERACTIVAS (H5P / LTI)")
    L.append("")

    carpeta_lti = carpeta / "lti_resource_links"
    if carpeta_lti.exists():
        archivos_lti = sorted(carpeta_lti.glob("*.xml"))
        if archivos_lti:
            L.append(f"Total de actividades: **{len(archivos_lti)}**")
            L.append("")
            L.append("| # | Título | URL del recurso |")
            L.append("|---|---|---|")
            for num, archivo in enumerate(archivos_lti, 1):
                try:
                    datos_lti = parsear_lti(archivo)
                except Exception as ex:
                    avisos.append(f"{archivo.name}: {ex}")
                    continue
                url       = datos_lti["url_recurso"] or datos_lti["url_herramienta"] or "—"
                titulo_lti = datos_lti["titulo"].replace("|", "\\|")
                L.append(f"| {num} | {titulo_lti} | {url} |")
            L.append("")
        else:
            L.append("*(No se encontraron actividades LTI)*")
            L.append("")
    else:
        L.append("*(carpeta lti_resource_links no encontrada)*")
        L.append("")

    _sep(L)

    # ══ SECCIÓN 6: Configuración del curso ════════════════════════════════════
    L.append("## SECCIÓN 6 — CONFIGURACIÓN DEL CURSO")
    L.append("")

    # course_settings.xml
    ruta_cs = carpeta / "course_settings" / "course_settings.xml"
    if ruta_cs.exists():
        L.append("### Parámetros generales")
        L.append("")
        try:
            arbol = ET.parse(ruta_cs)
            _quitar_ns(arbol)
            raiz = arbol.getroot()
            campos_interes = {
                "title", "course_code", "default_view", "is_public",
                "allow_student_wiki_edits", "conditional_release",
                "enable_course_paces", "restrict_student_future_view",
            }
            for child in raiz:
                tag = child.tag
                if tag in campos_interes and child.text and child.text.strip():
                    L.append(f"- **{tag}:** {child.text.strip()}")
        except Exception:
            pass
        L.append("")

    # assignment_groups.xml
    ruta_ag = carpeta / "course_settings" / "assignment_groups.xml"
    if ruta_ag.exists():
        L.append("### Grupos de calificación")
        L.append("")
        try:
            arbol = ET.parse(ruta_ag)
            _quitar_ns(arbol)
            raiz = arbol.getroot()
            for grupo in raiz.findall(".//assignmentGroup"):
                t = _findtext(grupo, "title")
                p = _findtext(grupo, "group_weight")
                if t:
                    L.append(f"- **{t}** — peso: {p}%")
        except Exception:
            pass
        L.append("")

    # external_content JSONs
    carpeta_ext = carpeta / "external_content"
    if carpeta_ext.exists():
        for jf in sorted(carpeta_ext.glob("*.json")):
            L.append(f"### {jf.name}")
            L.append("")
            try:
                contenido = json.loads(jf.read_text(encoding="utf-8"))
                L.append("```json")
                L.append(json.dumps(contenido, ensure_ascii=False, indent=2))
                L.append("```")
            except Exception as ex:
                avisos.append(f"{jf.name}: {ex}")
                L.append("*(contenido no disponible)*")
            L.append("")

    _sep(L)

    # ── Pie de página ─────────────────────────────────────────────────────────
    L.append(f"*Archivo generado automáticamente por IMSCC Extractor — {date.today().isoformat()}*")

    # ── Escribir archivo ──────────────────────────────────────────────────────
    ruta_salida = carpeta / "contenido_consolidado.md"
    ruta_salida.write_text("\n".join(L), encoding="utf-8")
    return ruta_salida


# ══════════════════════════════════════════════════════════════════════════════
#  INTERFAZ GRÁFICA
# ══════════════════════════════════════════════════════════════════════════════

COLOR_AZUL        = "#1a73e8"
COLOR_AZUL_CLARO  = "#e8f0fe"
COLOR_FONDO       = "#f8f9fa"
COLOR_TEXTO       = "#202124"
COLOR_GRIS        = "#80868b"
COLOR_VERDE       = "#1e8e3e"
COLOR_ROJO        = "#c5221f"

FUENTE_TITULO   = ("Helvetica", 15, "bold")
FUENTE_SUB      = ("Helvetica", 10)
FUENTE_LABEL    = ("Helvetica", 10, "bold")
FUENTE_VALOR    = ("Helvetica", 10)
FUENTE_BOTON    = ("Helvetica", 10, "bold")
FUENTE_STATUS   = ("Helvetica", 9)


class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("IMSCC Extractor")
        self.configure(bg=COLOR_FONDO)
        self.resizable(False, False)

        self._ruta_imscc: str | None = None
        self._carpeta_destino: str | None = None

        self._construir_ui()
        self._centrar(520, 400)
        self.after(150, self._seleccionar_archivo)

    # ── Layout ─────────────────────────────────────────────────────────────────

    def _construir_ui(self):
        # Encabezado
        enc = tk.Frame(self, bg=COLOR_AZUL, pady=18)
        enc.pack(fill="x")
        tk.Label(enc, text="📦  IMSCC Extractor", font=FUENTE_TITULO,
                 fg="white", bg=COLOR_AZUL).pack()
        tk.Label(enc, text="Extrae el contenido pedagógico de paquetes de curso e-learning",
                 font=FUENTE_SUB, fg="#c5d8ff", bg=COLOR_AZUL).pack(pady=(2, 0))

        # Cuerpo
        cuerpo = tk.Frame(self, bg=COLOR_FONDO, padx=28, pady=22)
        cuerpo.pack(fill="both", expand=True)

        self._fila(cuerpo, "Archivo .imscc:", "Ningún archivo seleccionado",
                   "Examinar…", self._seleccionar_archivo, "lbl_archivo")

        tk.Frame(cuerpo, height=2, bg=COLOR_FONDO).pack()

        self._fila(cuerpo, "Carpeta de destino:", "(se creará junto al archivo .imscc)",
                   "Cambiar…", self._seleccionar_destino, "lbl_destino")

        tk.Frame(cuerpo, height=1, bg="#dadce0").pack(fill="x", pady=(14, 0))

        # Progreso
        self._pct = tk.DoubleVar(value=0)
        ttk.Progressbar(cuerpo, variable=self._pct, maximum=100).pack(fill="x", pady=(14, 4))

        self._lbl_status = tk.Label(cuerpo, text="", font=FUENTE_STATUS,
                                    fg=COLOR_GRIS, bg=COLOR_FONDO, anchor="w")
        self._lbl_status.pack(fill="x")

        # Botón principal
        self._btn = tk.Button(
            cuerpo,
            text="Extraer contenido del curso",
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
        lbl = tk.Label(fila, text=placeholder, font=FUENTE_VALOR,
                       fg=COLOR_GRIS, bg="white", relief="solid", bd=1,
                       anchor="w", padx=10)
        lbl.pack(side="left", fill="x", expand=True, ipady=7)
        tk.Button(fila, text=texto_btn, font=FUENTE_VALOR,
                  bg=COLOR_AZUL_CLARO, fg=COLOR_AZUL,
                  activebackground="#d0e3ff", relief="solid", bd=1,
                  padx=10, cursor="hand2", command=accion
                  ).pack(side="left", padx=(8, 0), ipady=7)
        setattr(self, attr, lbl)

    # ── Selección de rutas ─────────────────────────────────────────────────────

    def _seleccionar_archivo(self):
        ruta = filedialog.askopenfilename(
            title="Seleccionar paquete de curso",
            filetypes=[("Paquete de curso e-learning", "*.imscc"),
                       ("Todos los archivos", "*.*")],
        )
        if not ruta:
            return
        self._ruta_imscc = ruta
        self.lbl_archivo.config(text=self._truncar(Path(ruta).name, 52), fg=COLOR_TEXTO)

        auto = str(Path(ruta).parent / (Path(ruta).stem + "_extraido"))
        self._carpeta_destino = auto
        self.lbl_destino.config(text=self._truncar(auto, 52), fg="#444")

        self._btn.config(state="normal")
        self._lbl_status.config(text="")
        self._pct.set(0)

    def _seleccionar_destino(self):
        ruta = filedialog.askdirectory(title="Seleccionar carpeta de destino")
        if ruta:
            self._carpeta_destino = ruta
            self.lbl_destino.config(text=self._truncar(ruta, 52), fg="#444")

    # ── Extracción ─────────────────────────────────────────────────────────────

    def _iniciar(self):
        if not self._ruta_imscc or not self._carpeta_destino:
            return
        self._btn.config(state="disabled", text="Procesando…")
        self._pct.set(0)
        self._lbl_status.config(text="Iniciando…", fg=COLOR_GRIS)
        threading.Thread(target=self._ejecutar, daemon=True).start()

    def _ejecutar(self):
        def progreso(actual, total, nombre):
            pct = (actual / total * 100) if total else 0
            self._pct.set(pct)
            self._lbl_status.config(text=f"Procesando: {Path(nombre).name}", fg=COLOR_GRIS)
            self.update_idletasks()

        try:
            resumen = extraer_imscc(self._ruta_imscc, self._carpeta_destino, progreso)
            self.after(0, lambda: self._resultado(resumen))
        except zipfile.BadZipFile:
            self.after(0, lambda: self._error(
                "El archivo seleccionado no es un paquete .imscc válido.\n"
                "Asegúrate de seleccionar un archivo exportado desde Canvas u otro LMS."
            ))
        except PermissionError as e:
            self.after(0, lambda e=e: self._error(f"Sin permisos de escritura:\n{e}"))
        except Exception as e:
            self.after(0, lambda e=e: self._error(str(e)))

    def _resultado(self, r: dict):
        self._pct.set(100)
        self._lbl_status.config(text="✅  Extracción y consolidación completadas", fg=COLOR_VERDE)
        self._btn.config(state="normal", text="Extraer otro archivo")

        reduccion = round((1 - r["peso_extraido_mb"] / r["peso_original_mb"]) * 100) \
                    if r["peso_original_mb"] else 0

        msg = (
            f"Curso:  {r['curso']}\n\n"
            f"📝  Evaluaciones QTI:           {r['evaluaciones_qti']}\n"
            f"📄  Páginas de contenido:       {r['paginas_contenido_html']}\n"
            f"🎮  Actividades interactivas:   {r['actividades_lti_h5p']}\n\n"
            f"💾  Peso original:    {r['peso_original_mb']} MB\n"
            f"💾  Peso extraído:    {r['peso_extraido_mb']} MB  (−{reduccion}%)\n"
            f"📋  Archivo consolidado:  {r.get('peso_consolidado_kb', '?')} KB\n\n"
            f"Archivos en:\n{r['carpeta_destino']}\n\n"
            f"¿Abrir la carpeta ahora?"
        )
        if messagebox.askyesno("✅  Proceso completado", msg):
            self._abrir_carpeta(r["carpeta_destino"])

    def _error(self, msg: str):
        self._btn.config(state="normal", text="Extraer contenido del curso")
        self._lbl_status.config(text="❌  Error durante el proceso", fg=COLOR_ROJO)
        messagebox.showerror("Error", f"Ocurrió un problema:\n\n{msg}")

    # ── Utilidades ─────────────────────────────────────────────────────────────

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
