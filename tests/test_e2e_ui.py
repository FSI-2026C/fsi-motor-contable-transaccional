#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pruebas E2E (End-to-End) en Navegador Real (Playwright + Chromium)
Ejecutadas automáticamente en GitHub Actions (.github/workflows/qa-e2e-navegador.yml).
Simula a un usuario contador real usando la interfaz web del Motor Contable Transaccional.
"""

import csv
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "backend"))

from playwright.sync_api import expect, sync_playwright

import app
from operaciones_erp import MUESTRAS
from motor_contable import MotorContable


class NavegadorTemporal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        cls.orig_motor = app.motor
        app.motor = MotorContable(cls.tmp.name)

        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.FinanzasHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

        cls.evidencias_dir = os.environ.get("E2E_DIR", os.path.join(PROJECT_ROOT, "evidencias_e2e"))
        os.makedirs(cls.evidencias_dir, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        app.motor = cls.orig_motor
        try:
            os.unlink(cls.tmp.name)
        except OSError:
            pass


class TestE2ENavegadorQA(NavegadorTemporal):
    def test_flujo_completo_usuario_contador_e2e(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 900})

            # 1. Cargar Libro Diario (Formato 5.1)
            page.goto(f"{self.base_url}/index.html", wait_until="networkidle")
            page.wait_for_selector("#kpi-debe")
            self.assertEqual(page.locator("#kpi-debe").inner_text().strip(), "S/ 11,080.00")
            self.assertEqual(page.locator("#kpi-diff").inner_text().strip(), "S/ 0.00")
            page.screenshot(path=os.path.join(self.evidencias_dir, "01_libro_diario_inicial.png"))

            # 2. Navegar a Registrar Asiento y aplicar plantilla de Compra + Destino Almacén
            page.click("#tab-2")
            page.select_option("#tpl-select", "compra_mercaderia")
            page.fill("#calc-monto", "2360.00")
            page.click("button:has-text('Calcular IGV (18%)')")
            self.assertIn("[OK] Partida doble", page.locator("#v-r1").inner_text())
            page.screenshot(path=os.path.join(self.evidencias_dir, "02_registro_asiento_sunat.png"))

            # 3. Grabar el asiento y validar actualización del Libro Diario
            page.click("#btn-grabar-asiento")
            page.wait_for_selector("text=CUO-0006")
            self.assertEqual(page.locator("#kpi-count").inner_text().strip(), "6 asientos")
            self.assertEqual(page.locator("#kpi-diff").inner_text().strip(), "S/ 0.00")

            # 4. Ejecutar Extorno desde la interfaz y confirmar el modal
            page.locator("tr:has-text('CUO-0006') button:has-text('Extornar')").first.click()
            page.wait_for_selector("#modal-extorno.open")
            page.fill("#extorno-motivo", "Extorno automatizado en prueba E2E Playwright")
            page.click("button:has-text('Confirmar extorno')")
            page.wait_for_selector("text=EXT-CUO-0006")
            page.screenshot(path=os.path.join(self.evidencias_dir, "03_diario_con_extorno.png"))

            # 5. Revisar pestaña Auditoría y Período
            page.click("#tab-4")
            page.wait_for_selector("text=EXTORNO_ASIENTO")
            page.screenshot(path=os.path.join(self.evidencias_dir, "04_auditoria_transaccional.png"))

            browser.close()


class TestOperacionesERP(NavegadorTemporal):
    def test_lote_comprobante_repeticion_y_desconexion(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errores = []
            peticiones = []
            page.on("pageerror", lambda e: errores.append(str(e)))
            page.on("request", lambda r: peticiones.append(r.url) if r.method == "POST" else None)
            page.goto(self.base_url + "/index.html?view=5")
            boton = page.locator("#erp-ejecutar")
            expect(boton).to_be_enabled()
            expect(page.locator("#erp-recibidos")).to_have_text("0")
            page.screenshot(path=os.path.join(self.evidencias_dir, "11_integracion_erp.png"))
            page.get_by_role("button", name="Procesar operaciones ERP").dblclick()
            expect(page.locator("#erp-nuevos")).to_have_text("4")
            self.assertEqual(len(peticiones), 1)
            for clave, total in (("recibidos", 8), ("contabilizados", 4), ("rechazados", 4),
                                 ("recuperados", 0), ("fallos_tecnicos", 0)):
                expect(page.locator("#erp-" + clave)).to_have_text(str(total))
            filas = page.locator("#erp-filas tr")
            expect(filas).to_have_count(8)
            for i, motivo in enumerate(("once dígitos", "base más IGV", "calendario", "no habilitada"), 4):
                expect(filas.nth(i)).to_contain_text(motivo)
            expect(page.locator("#btn-restaurar")).to_have_count(0)
            expect(page.locator("#view-5")).to_contain_text("COMERCIAL ANDINA S.A.C.")
            expect(page.locator("#view-5")).not_to_contain_text("DEMO-01")
            page.locator("#erp-filas").screenshot(path=os.path.join(self.evidencias_dir, "10_rechazos.png"))
            page.screenshot(path=os.path.join(self.evidencias_dir, "05_erp.png"), full_page=True)
            cuo = filas.first.get_by_role("button").inner_text()
            filas.first.get_by_role("button").click()
            expect(page.locator("#voucher-body")).to_contain_text(cuo)
            expect(page.locator("#voucher-body")).to_contain_text("TERCERO DE PRUEBA 1")
            expect(page.locator("#voucher-body")).not_to_contain_text("DEMO")
            page.screenshot(path=os.path.join(self.evidencias_dir, "06_comprobante.png"))
            expect(page.locator("#voucher-body")).to_contain_text("Venta de mercadería al crédito")
            page.emulate_media(media="print")
            expect(page.locator("#voucher-body")).to_be_visible()
            expect(page.locator(".workspace")).to_be_hidden()
            expect(page.locator("#modal-voucher .modal-foot")).to_be_hidden()
            page.emulate_media(media="screen")
            page.locator("#modal-voucher .modal-head").get_by_text("Cerrar").click()
            boton.click()
            expect(page.locator("#erp-recuperados")).to_have_text("8")
            expect(page.locator("#erp-nuevos")).to_have_text("0")
            self.assertEqual(len(peticiones), 2)
            page.screenshot(path=os.path.join(self.evidencias_dir, "07_repeticion.png"))
            page.click("#tab-1")
            expect(page.locator("#kpi-count")).to_have_text("9 asientos")
            expect(page.locator("#kpi-diff")).to_have_text("S/ 0.00")
            expect(page.locator("#diario-tbody")).to_contain_text("ERP · EV-001")
            expect(page.locator("#diario-tbody")).not_to_contain_text("DEMO")
            page.screenshot(path=os.path.join(self.evidencias_dir, "12_diario.png"), full_page=True)
            with page.expect_download() as archivo:
                page.get_by_text("Exportar CSV", exact=False).click()
            with archivo.value.path().open(encoding="utf-8-sig", newline="") as f:
                filas_csv = list(csv.reader(f))
            self.assertEqual(len(filas_csv), 35)
            self.assertNotIn("DEMO", str(filas_csv))
            self.assertIn("TERCERO DE PRUEBA 1", str(filas_csv))
            self.assertTrue(all(len(fila) == 13 for fila in filas_csv))
            with page.expect_download() as ple:
                page.get_by_text("Exportar PLE", exact=False).click()
            lineas = ple.value.path().read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lineas), 34)
            self.assertTrue(all(len(linea.split("|")) == 22 for linea in lineas))
            self.assertEqual(ple.value.suggested_filename, app.motor.generar_ple_5_1()[0])
            page.click("#tab-3")
            page.screenshot(path=os.path.join(self.evidencias_dir, "13_mayor.png"), full_page=True)
            expect(page.locator("#mayor-tbody tr")).to_have_count(len(app.motor.obtener_libro_mayor("2026-06")))
            page.click("#tab-5")
            expect(boton).to_be_enabled()
            page.context.set_offline(True)
            expect(boton).to_be_disabled(timeout=9000)
            expect(page.locator("#erp-conexion")).to_contain_text("no disponible")
            expect(filas).to_have_count(0)
            page.screenshot(path=os.path.join(self.evidencias_dir, "08_sin_conexion.png"))
            page.click("#tab-2")
            expect(page.locator("#btn-grabar-asiento")).to_be_disabled()
            expect(page.locator("#aviso-conexion")).to_be_visible()
            page.context.set_offline(False)
            page.reload()
            expect(page.locator("#erp-recuperados")).to_have_text("8")
            self.assertEqual(errores, [])
            browser.close()


class TestIncidenciasERP(NavegadorTemporal):
    def test_fallo_tecnico_y_contenido_externo(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.goto(self.base_url + "/index.html?view=5")
            boton = page.locator("#erp-ejecutar")
            expect(boton).to_be_enabled()
            with patch.object(app.motor, "registrar_en_transaccion", side_effect=RuntimeError("privado")):
                boton.click()
                expect(page.locator("#erp-fallos_tecnicos")).to_have_text("4")
            expect(page.locator("#erp-contabilizados")).to_have_text("0")
            expect(page.locator("#erp-filas button")).to_have_count(0)
            expect(page.locator("#erp-filas")).not_to_contain_text("privado")
            page.screenshot(path=os.path.join(self.evidencias_dir, "09_incidencias.png"))
            evento = json.loads(MUESTRAS.read_text(encoding="utf-8"))[0]
            evento["tercero"]["razon_social"] = "<b>Texto externo</b>"
            respuesta = page.request.post(self.base_url + "/api/v1/eventos-contables/", data=evento)
            self.assertEqual(respuesta.status, 201)
            page.reload()
            # La identidad coincide, pero la huella cambió. Solo el Diario muestra este asiento.
            expect(page.locator("#erp-conflictos")).to_have_text("1")
            expect(page.locator("#erp-contabilizados")).to_have_text("0")
            expect(page.locator("#erp-filas button")).to_have_count(0)
            page.click("#tab-1")
            fila = page.locator("#diario-tbody tr").filter(has_text=respuesta.json()["resultado"]["cuo"])
            fila.get_by_role("button", name="Ver comprobante").click()
            expect(page.locator("#voucher-body")).to_contain_text("<B>TEXTO EXTERNO</B>")
            expect(page.locator("#voucher-body b")).to_have_count(0)
            browser.close()


class TestExportacionSegura(NavegadorTemporal):
    def test_csv_seguro_y_archivo_sin_servidor(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(self.base_url + "/index.html")
            page.click("#tab-2")
            page.fill("#f-glosa", '=SUMA(1,2) "texto"')
            page.click("#btn-grabar-asiento")
            expect(page.locator("#kpi-count")).to_have_text("6 asientos")
            with page.expect_download() as descarga:
                page.get_by_text("Exportar CSV", exact=False).click()
            with descarga.value.path().open(encoding="utf-8-sig", newline="") as f:
                filas = [r for r in csv.reader(f) if r[0] == "CUO-0006"]
            self.assertEqual(len(filas), 3)
            self.assertEqual(filas[0][8], "'" + '=SUMA(1,2) "texto"')
            page.goto(MUESTRAS.parents[1].joinpath("frontend/index.html").as_uri())
            page.click("#tab-5")
            expect(page.locator("#erp-ejecutar")).to_be_disabled()
            expect(page.locator("#erp-conexion")).to_contain_text("no disponible")
            page.click("#tab-2")
            expect(page.locator("#btn-grabar-asiento")).to_be_disabled()
            browser.close()


if __name__ == "__main__":
    unittest.main()
