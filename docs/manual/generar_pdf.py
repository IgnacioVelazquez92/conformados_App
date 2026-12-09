"""Convierte manual_control_conformados.html a PDF (A4) con Chromium/Playwright.

Uso (desde cualquier carpeta):
    pip install playwright && playwright install chromium
    python docs/manual/generar_pdf.py

Genera docs/manual/Manual_Control_de_Conformados.pdf
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
HTML = BASE / "manual_control_conformados.html"
PDF = BASE / "Manual_Control_de_Conformados.pdf"

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.goto(HTML.as_uri())
    page.wait_for_load_state("networkidle")
    page.pdf(path=str(PDF), format="A4", print_background=True, prefer_css_page_size=True)
    browser.close()

print(f"PDF generado: {PDF}")
