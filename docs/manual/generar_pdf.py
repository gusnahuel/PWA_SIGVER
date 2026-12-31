"""
Arma docs/manual/manual-sigver.pdf (anexo del trabajo final) con las dos guías.

    pip install markdown weasyprint      # weasyprint ya está en el backend
    python docs/manual/generar_pdf.py

Las capturas de img/ se regeneran con: cd e2e && ./manual.sh
"""
import datetime
import re
from pathlib import Path

import markdown
from weasyprint import HTML

AQUI = Path(__file__).resolve().parent
GUIAS = ['tecnico.md', 'supervisor.md']
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
         'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']

ESTILO = """
@page { size: A4; margin: 2cm 2cm 2.2cm;
        @bottom-center { content: counter(page); font-size: 9pt; color: #6b7280; } }
@page :first { @bottom-center { content: none; } }
body { font-family: 'DejaVu Sans', sans-serif; font-size: 10.5pt; line-height: 1.5; color: #111827; }
h1 { color: #0a2d6e; font-size: 20pt; border-bottom: 3px solid #f5b800; padding-bottom: 6px;
     page-break-before: always; margin-top: 0; }
h2 { color: #0a2d6e; font-size: 14pt; margin-top: 22px; page-break-after: avoid; }
h3 { font-size: 11.5pt; margin-top: 16px; page-break-after: avoid; }
table { border-collapse: collapse; margin: 10px 0; width: 100%; page-break-inside: avoid; }
th, td { border: 1px solid #d1d5db; padding: 5px 8px; text-align: left; vertical-align: top; }
th { background: #eef2f9; }
blockquote { margin: 10px 0; padding: 8px 12px; background: #fff8e1; border-left: 4px solid #f5b800; }
blockquote p { margin: 0; }
code { font-size: 9.5pt; background: #f3f4f6; padding: 1px 4px; border-radius: 3px; }
pre { background: #f3f4f6; padding: 10px; font-size: 9pt; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
img { display: block; margin: 12px auto; border: 1px solid #d1d5db; border-radius: 6px; }
img.celular { width: 5.4cm; }
img.pantalla { width: 100%; }
img.hoja { width: 7.6cm; }
.par { text-align: center; page-break-inside: avoid; }
.par img { display: inline-block; margin: 12px 0.4cm; }
.portada { text-align: center; padding-top: 5cm; }
.portada h1 { border: none; page-break-before: avoid; font-size: 30pt; margin-bottom: 4px; }
.portada .sub { font-size: 15pt; color: #374151; }
.portada .pie { margin-top: 9cm; color: #6b7280; }
.indice { page-break-before: always; }
.indice h2 { margin-top: 0; }
.indice ol { line-height: 2; font-size: 12pt; }
"""


def convertir(texto):
    # Las imágenes solas en su renglón no deben quedar dentro de un <p>
    html = markdown.markdown(texto, extensions=['tables', 'fenced_code'])
    return re.sub(r'<p>\s*(<img [^>]+>)\s*</p>', r'\1', html)


def main():
    hoy = datetime.date.today()
    titulos = [Path(AQUI / g).read_text(encoding='utf-8').splitlines()[0].lstrip('# ') for g in GUIAS]
    portada = f"""
<section class="portada">
  <h1>SIGVER</h1>
  <p class="sub">Manual de usuario</p>
  <p>Sistema de gestión de verificaciones de equipos de la red de distribución</p>
  <p class="pie">ANDE · Administración Nacional de Electricidad<br>{MESES[hoy.month - 1].capitalize()} de {hoy.year}</p>
</section>
<section class="indice"><h2>Contenido</h2><ol>{''.join(f'<li>{t}</li>' for t in titulos)}</ol></section>
"""
    cuerpo = ''.join(convertir((AQUI / g).read_text(encoding='utf-8')) for g in GUIAS)
    documento = f'<html lang="es"><head><meta charset="utf-8"><style>{ESTILO}</style></head><body>{portada}{cuerpo}</body></html>'
    salida = AQUI / 'manual-sigver.pdf'
    HTML(string=documento, base_url=str(AQUI)).write_pdf(salida)
    print(f'Listo: {salida}')


if __name__ == '__main__':
    main()
