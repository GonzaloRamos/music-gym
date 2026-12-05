#!/usr/bin/env python3
"""Armado del expediente técnico Music Gym — Entrega 2 (UTN FRBA Nivel 2).

Pasos:
  1. Renderiza los diagramas Mermaid (src/diagrams/*.mmd) con Chrome headless (--dump-dom)
     y extrae cada SVG a build/diagrams/<nombre>.svg.
  2. Copia las capturas reales desde ../tests/artifacts/screenshots/ a build/screenshots/
     para embeber evidencia empírica de silicio sin duplicar binarios en src/.
  3. Compone build/index.html insertando SVG, hash SHA-256 de cowork/ y páginas {{pg:...}}.
  4. Imprime en dos pasadas (pass1 -> índices -> Music_Gym_Entrega2_N2.pdf) y ejecuta
     chequeos automáticos contra la rúbrica de Entrega 2.

Uso: python3 -I entrega2/tools/build.py [--diagrams-only] [--no-diagrams] [--hash]
"""
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # music-gym/entrega2
REPO_ROOT = ROOT.parent                                # music-gym
SRC = ROOT / "src"
BUILD = ROOT / "build"
VENDOR = ROOT / "tools" / "vendor" / "mermaid-11.17.2.min.js"
SCREENSHOTS_SRC = REPO_ROOT / "tests" / "artifacts" / "screenshots"
FINAL_PDF = ROOT / "Music_Gym_Entrega2_N2.pdf"
CHROME = "google-chrome"

TOC = {
    "ficha": ("PORTADA FORMAL Y FICHA TÉCNICA", 2),
    "guia": ("GUÍA RÁPIDA DE EVALUACIÓN EN PRODUCCIÓN", 3),
    "s1": ("SECCIÓN 1 ·", 3),
    "s2": ("SECCIÓN 2 ·", 3),
    "s3": ("SECCIÓN 3 ·", 3),
    "s31": ("3.1 Capturas de pantalla", 3),
    "s32": ("3.2 Trazas de terminal", 3),
    "s4": ("SECCIÓN 4 ·", 3),
    "s42": ("4.2 Prueba con usuario real", 3),
    "s5": ("SECCIÓN 5 ·", 3),
    "s6": ("SECCIÓN 6 ·", 3),
    "s7": ("SECCIÓN 7 ·", 3),
    "s8": ("SECCIÓN 8 ·", 3),
    "anexo_a": ("ANEXO A ·", 3),
    "anexo_b": ("ANEXO B ·", 3),
    "anexo_c": ("ANEXO C ·", 3),
    "anexo_d": ("ANEXO D ·", 3),
}

REQUIRED_TEXT = [
    "TABLA OBLIGATORIA DE ACCESO DIRECTO",
    "GUÍA RÁPIDA DE EVALUACIÓN EN PRODUCCIÓN",
    "SECCIÓN 1 · ARQUITECTURA TÉCNICA DEFINITIVA",
    "SECCIÓN 2 · STACK TECNOLÓGICO JUSTIFICADO",
    "SECCIÓN 3 · EVIDENCIA EMPÍRICA DE SILICIO",
    "SECCIÓN 4 · EVALUACIÓN UX/UI Y HEURÍSTICAS DE NIELSEN",
    "SECCIÓN 5 · LOG DE CIBERSEGURIDAD OWASP",
    "SECCIÓN 6 · REGISTRO CRÍTICO DE CO-WORK",
    "SECCIÓN 7 · PARTE 2: IA LOCAL EN TU PROYECTO",
    "SECCIÓN 8 · MATRIZ DE EVALUACIÓN FINAL",
    "ANEXO A · BITÁCORA HITL COMPLETA",
    "ANEXO B · HISTORIAL COMPLETO DE COMMITS",
    "ANEXO C · EVIDENCIA DE PRUEBAS",
    "ANEXO D · GALERÍA DE CAPTURAS",
    "https://github.com/GonzaloRamos/music-gym",
    "https://music-gym.onrender.com",
    "dc20d1c",
    "lucia",
    "Lucia2026!",
    "laura",
    "Laura2026!",
    "tomas",
    "Tomas2026!",
    "admin",
    "Admin2026!",
    "qwen2.5:1.5b",
    "OWASP LLM01",
    "OWASP API2",
]
FORBIDDEN_TEXT = ["Syntax error", "[ Ingrese", "{{pg:", "{{hash:", "<!--#svg", "undefined", "NaN", "Pendiente", "https://<"]

MERMAID_CONFIG = {
    "startOnLoad": False,
    "theme": "base",
    "htmlLabels": False,
    "fontFamily": "'Liberation Sans Narrow', 'Arial Narrow', sans-serif",
    "themeVariables": {
        "fontFamily": "'Liberation Sans Narrow', 'Arial Narrow', sans-serif",
        "fontSize": "14px",
        "primaryColor": "#E8F5E9", "primaryBorderColor": "#2E7D32", "primaryTextColor": "#1B2430",
        "secondaryColor": "#FFF3E0", "tertiaryColor": "#F3F6F9", "lineColor": "#5B6675",
        "edgeLabelBackground": "#FFFFFF", "clusterBkg": "#FAFBFC", "clusterBorder": "#B8C2CC",
        "actorBkg": "#0B4F6C", "actorBorder": "#0B4F6C", "actorTextColor": "#FFFFFF",
        "actorLineColor": "#9AA5B1", "signalColor": "#1B2430", "signalTextColor": "#1B2430",
        "labelBoxBkgColor": "#FFF3E0", "labelBoxBorderColor": "#E65100", "labelTextColor": "#1B2430",
        "loopTextColor": "#1B2430", "noteBkgColor": "#FFF8E1", "noteBorderColor": "#E65100",
        "activationBkgColor": "#E3F2FD", "sequenceNumberColor": "#FFFFFF",
    },
    "flowchart": {"htmlLabels": False, "curve": "basis", "nodeSpacing": 18, "rankSpacing": 30,
                  "padding": 8, "useMaxWidth": True, "wrappingWidth": 240},
    "sequence": {"useMaxWidth": True, "mirrorActors": False, "messageFontSize": 14,
                 "actorFontSize": 14, "noteFontSize": 12, "boxMargin": 6, "messageMargin": 14,
                 "width": 94, "height": 42, "actorMargin": 14, "wrap": False},
}


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def chrome_base():
    return [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--no-first-run", "--no-default-browser-check", "--allow-file-access-from-files"]


def render_diagrams():
    sources = {p.stem: p.read_text(encoding="utf-8") for p in sorted((SRC / "diagrams").glob("*.mmd"))}
    page = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<style>body{{font-family:Lato,'Noto Sans',sans-serif;margin:0;width:1400px}}</style>
<script src="file://{VENDOR}"></script></head><body>
<script>
mermaid.initialize({json.dumps(MERMAID_CONFIG)});
const SRC = {json.dumps(sources, ensure_ascii=False)};
(async () => {{
  const errs = [];
  for (const [name, code] of Object.entries(SRC)) {{
    try {{
      const r = await mermaid.render('mmd-' + name, code);
      const div = document.createElement('div');
      div.innerHTML = '<!--BEGIN:' + name + '-->' + r.svg + '<!--END:' + name + '-->';
      document.body.appendChild(div);
    }} catch (e) {{ errs.push(name + ': ' + ((e && e.message) || e)); }}
  }}
  const pre = document.createElement('pre'); pre.id = 'errors';
  pre.textContent = errs.length ? errs.join('\\n') : 'OK';
  document.body.appendChild(pre);
  document.title = 'DONE';
}})();
</script></body></html>"""
    (BUILD / "render.html").write_text(page, encoding="utf-8")
    out = run(chrome_base() + ["--virtual-time-budget=60000", "--dump-dom",
                               f"file://{BUILD / 'render.html'}"]).stdout
    m = re.search(r'<pre id="errors">(.*?)</pre>', out, re.S)
    status = html.unescape(m.group(1)) if m else "SIN RESULTADO"
    ddir = BUILD / "diagrams"
    ddir.mkdir(exist_ok=True)
    found = []
    for name in sources:
        mm = re.search(rf"<!--BEGIN:{re.escape(name)}-->(.*?)<!--END:{re.escape(name)}-->", out, re.S)
        if mm:
            (ddir / f"{name}.svg").write_text(mm.group(1), encoding="utf-8")
            found.append(name)
    print(f"[diagramas] estado: {status.strip()} · extraídos: {', '.join(found)}")
    if status.strip() != "OK" or len(found) != len(sources):
        sys.exit("ERROR: falló el render de algún diagrama Mermaid")


def cowork_hash():
    h = hashlib.sha256()
    for f in sorted((ROOT / "cowork").glob("*.md")):
        h.update(f.name.encode() + b"\n" + f.read_bytes())
    return h.hexdigest()


def bitacora_hash():
    p = ROOT / "cowork" / "bitacora-hitl.md"
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


def compose(pages=None):
    src_html = (SRC / "index.html").read_text(encoding="utf-8")
    src_html = src_html.replace("{{hash:cowork}}", cowork_hash()[:16])
    src_html = src_html.replace("{{hash:bitacora}}", bitacora_hash())

    def repl(m):
        kind, name = m.group(1), m.group(2)
        path = (BUILD / "diagrams" / f"{name}.svg") if kind == "diagrams" else (SRC / "figures" / f"{name}.svg")
        svg = path.read_text(encoding="utf-8")
        return re.sub(r"<\?xml[^>]*\?>", "", svg)

    out = re.sub(r"<!--#svg (diagrams|figures)/([\w\-]+)-->", repl, src_html)
    if pages is not None:
        out = re.sub(r"\{\{pg:(\w+)\}\}", lambda m: str(pages.get(m.group(1), "?")), out)
    else:
        out = re.sub(r"\{\{pg:(\w+)\}\}", "00", out)
    (BUILD / "index.html").write_text(out, encoding="utf-8")
    shutil.copy(SRC / "styles.css", BUILD / "styles.css")
    adir = BUILD / "assets"
    adir.mkdir(exist_ok=True)
    for p in (SRC / "assets").iterdir():
        shutil.copy(p, adir / p.name)
    sdir = BUILD / "screenshots"
    sdir.mkdir(exist_ok=True)
    if SCREENSHOTS_SRC.exists():
        for p in sorted(SCREENSHOTS_SRC.glob("*.png")):
            shutil.copy(p, sdir / p.name)


def print_pdf(dst):
    run(chrome_base() + ["--no-pdf-header-footer", "--virtual-time-budget=20000",
                         f"--print-to-pdf={dst}", f"file://{BUILD / 'index.html'}"])


def page_count(pdf):
    info = run(["pdfinfo", str(pdf)]).stdout
    return int(re.search(r"Pages:\s+(\d+)", info).group(1)), re.search(r"Page size:\s+(.*)", info).group(1)


def page_texts(pdf, n):
    return [run(["pdftotext", "-layout", "-f", str(i), "-l", str(i), str(pdf), "-"]).stdout for i in range(1, n + 1)]


def norm(s):
    return re.sub(r"\s+", " ", s)


def find_pages(pdf):
    n, _ = page_count(pdf)
    texts = [norm(t) for t in page_texts(pdf, n)]
    pages = {}
    for key, (needle, start) in TOC.items():
        for i in range(start, n + 1):
            if needle in texts[i - 1]:
                pages[key] = i
                break
    missing = [k for k in TOC if k not in pages]
    if missing:
        print(f"[índice] no encontrados: {missing}")
    return pages


def checks(pdf):
    n, size = page_count(pdf)
    full = norm(run(["pdftotext", str(pdf), "-"]).stdout)
    print(f"[chequeo] páginas: {n} · tamaño: {size}")
    src = (BUILD / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<div id="abstract"[^>]*>(.*?)</div>', src, re.S)
    ok = True
    if m:
        text = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
        words = [w for w in text.split() if re.search(r"[0-9A-Za-zÁÉÍÓÚÑáéíóúñü]", w)]
        status = "OK" if len(words) <= 250 else "EXCEDE 250"
        print(f"[chequeo] palabras del resumen ejecutivo: {len(words)} ({status})")
        if len(words) > 250:
            ok = False
    else:
        print("[chequeo] FALTA #abstract")
        ok = False
    for t in REQUIRED_TEXT:
        if t not in full:
            print(f"[chequeo] FALTA texto obligatorio: {t!r}")
            ok = False
    for t in FORBIDDEN_TEXT:
        if t in full:
            print(f"[chequeo] APARECE texto prohibido: {t!r}")
            ok = False
    fonts = run(["pdffonts", str(pdf)]).stdout.splitlines()[2:]
    not_emb = [f for f in fonts if f.split() and " no " in f]
    print(f"[chequeo] fuentes: {len(fonts)} · no embebidas: {len(not_emb)}")
    if not_emb:
        ok = False
    if not ok:
        sys.exit("ERROR: fallaron los chequeos del PDF Entrega 2")
    return n


def main():
    BUILD.mkdir(exist_ok=True)
    args = set(sys.argv[1:])
    if "--hash" in args:
        print(cowork_hash())
        return
    if "--no-diagrams" not in args:
        render_diagrams()
    if "--diagrams-only" in args:
        return
    compose()
    p1 = BUILD / "pass1.pdf"
    print_pdf(p1)
    pages = find_pages(p1)
    compose(pages)
    print_pdf(FINAL_PDF)
    print(f"[índice] {json.dumps(pages)}")
    checks(FINAL_PDF)
    print(f"[ok] PDF: {FINAL_PDF}")


if __name__ == "__main__":
    main()
