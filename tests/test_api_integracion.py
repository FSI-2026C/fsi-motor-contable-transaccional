#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pruebas de Integración QA — API REST HTTP del Motor Contable Transaccional
Verifica el flujo completo extremo a extremo (HTTP -> API -> Motor ACID -> SQLite).
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from http.client import HTTPConnection
from unittest.mock import patch

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "backend"))

import app
from operaciones_erp import MUESTRAS
from motor_contable import ASIENTOS_SEMILLA, ErrorValidacionContable, MotorContable


class TestApiIntegracionQA(unittest.TestCase):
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

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        app.motor = cls.orig_motor
        try:
            os.unlink(cls.tmp.name)
        except OSError:
            pass

    def _post(self, path, payload):
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_01_get_frontend_y_estado_sistema(self):
        with urllib.request.urlopen(f"{self.base_url}/index.html") as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
            self.assertIn("Motor Contable Transaccional", html)

        with urllib.request.urlopen(f"{self.base_url}/api/estado-sistema?periodo=2026-06") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(len(data["asientos"]), 5)
            self.assertGreaterEqual(len(data["cuentas_pcge"]), 20)

    def test_02_post_asiento_valido_retorna_201(self):
        status, body = self._post(
            "/api/asientos",
            {
                "cuo": "CUO-API-01",
                "fecha": "2026-06-22",
                "libro_sunat": "14 · Registro de Ventas e Ingresos",
                "tipo_doc": "01 - Factura",
                "num_doc": "F001-00555",
                "ruc_tercero": "20604152631",
                "razon_social": "EMPRESA INTEGRACION QA S.A.C.",
                "glosa": "Por la venta de servicios verificada mediante prueba de integración QA",
                "lineas": [
                    {"cuenta": "1212", "debe": 590.00, "haber": 0.00},
                    {"cuenta": "4011", "debe": 0.00, "haber": 90.00},
                    {"cuenta": "7012", "debe": 0.00, "haber": 500.00},
                ],
            },
        )
        self.assertEqual(status, 201)
        self.assertTrue(body["ok"])

    def test_03_post_asiento_descuadrado_retorna_400(self):
        status, body = self._post(
            "/api/asientos",
            {
                "cuo": "CUO-API-ERR",
                "fecha": "2026-06-22",
                "libro_sunat": "05 · Libro Diario",
                "tipo_doc": "01 - Factura",
                "num_doc": "F001-00556",
                "ruc_tercero": "20604152631",
                "razon_social": "PRUEBA ERROR S.A.C.",
                "glosa": "Intento de registro descuadrado para prueba QA",
                "lineas": [
                    {"cuenta": "1212", "debe": 500.00, "haber": 0.00},
                    {"cuenta": "7012", "debe": 0.00, "haber": 400.00},
                ],
            },
        )
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertIn("Partida Doble", body["error"])

    def test_04_post_extorno_y_cierre_periodo_via_api(self):
        status, body = self._post(
            "/api/asientos/extornar",
            {"cuo": "CUO-API-01", "motivo": "Prueba QA de extorno vía API REST"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(body["extorno"]["cuo_extorno"], "EXT-CUO-API-01")

        # Cerrar período y comprobar bloqueo HTTP 400
        status_cierre, _ = self._post("/api/periodo/estado", {"periodo": "2026-06", "estado": "CERRADO"})
        self.assertEqual(status_cierre, 200)

        status_bloq, body_bloq = self._post(
            "/api/asientos",
            {
                "cuo": "CUO-API-BLQ",
                "fecha": "2026-06-25",
                "libro_sunat": "05 · Libro Diario",
                "tipo_doc": "00 - Otros",
                "num_doc": "OP-001",
                "ruc_tercero": "20604152631",
                "razon_social": "PRUEBA BLOQUEO S.A.C.",
                "glosa": "Debe ser bloqueado porque el período 2026-06 está cerrado",
                "lineas": [
                    {"cuenta": "1041", "debe": 100.00, "haber": 0.00},
                    {"cuenta": "1212", "debe": 0.00, "haber": 100.00},
                ],
            },
        )
        self.assertEqual(status_bloq, 400)
        self.assertIn("CERRADO", body_bloq["error"])

        # Reabrir período para dejar estado limpio
        self._post("/api/periodo/estado", {"periodo": "2026-06", "estado": "ABIERTO"})

    def test_05_descarga_ple_formato_5_1(self):
        with urllib.request.urlopen(f"{self.base_url}/api/exportar/ple?periodo=2026-06") as resp:
            self.assertEqual(resp.status, 200)
            disp = resp.headers.get("Content-Disposition", "")
            self.assertIn("LE2060184921120260600050100001111.txt", disp)
            content = resp.read().decode("utf-8")
            self.assertTrue(len(content.splitlines()) >= 19)


class TestEventosHTTP(unittest.TestCase):
    lote = "/api/erp/operaciones/procesar"
    consulta = "/api/erp/operaciones/resultados"
    individual = "/api/v1/eventos-contables/"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "erp.db")
        self.eventos = json.loads(MUESTRAS.read_text(encoding="utf-8"))
        self.addCleanup(setattr, app, "motor", app.motor)
        self.iniciar()
        self.addCleanup(self.parar)

    def iniciar(self):
        app.motor = MotorContable(self.db)
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.FinanzasHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()

    def parar(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def pedir(self, ruta, cuerpo=None, **headers):
        cliente = HTTPConnection(*self.server.server_address, timeout=15)
        try:
            if cuerpo is not None and not isinstance(cuerpo, bytes):
                cuerpo = json.dumps(cuerpo)
            cliente.request("GET" if cuerpo is None else "POST", ruta, cuerpo,
                            {"Content-Type": "application/json", **headers})
            respuesta = cliente.getresponse()
            return respuesta.status, json.loads(respuesta.read())
        finally:
            cliente.close()

    def test_lote_reinicio_repeticion_y_preservacion(self):
        previos = app.motor.listar_asientos()
        self.assertEqual(self.pedir(self.consulta)[1]["resultados"], [])
        status, data = self.pedir(self.lote, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["resumen"], dict(recibidos=8, nuevos=4, contabilizados=4, rechazados=4,
                                              recuperados=0, conflictos=0, fallos_tecnicos=0))
        self.assertEqual([f["codigo"] for f in data["resultados"][4:]], ["RUC", "IMPORTES", "FECHA", "SIN_REGLA"])
        self.parar()
        self.iniciar()
        guardados = self.pedir(self.consulta)[1]
        repeticion = self.pedir(self.lote, {})[1]
        self.assertEqual(guardados, repeticion)
        self.assertEqual(repeticion["resultados"], [dict(f, recuperado=True) for f in data["resultados"]])
        self.assertEqual(repeticion["resumen"]["nuevos"], 0)
        self.assertEqual(repeticion["resumen"]["recuperados"], 8)
        asientos = app.motor.listar_asientos()
        self.assertEqual(len(asientos), 9)
        self.assertEqual([a for a in asientos if not a["evento_erp"]], previos)
        self.assertEqual(len(app.motor.obtener_auditoria()), 9)
        for a in asientos:
            self.assertEqual(sum(Decimal(str(linea["debe"])) - Decimal(str(linea["haber"])) for linea in a["lineas"]), 0)

    def test_identidad_cabeceras_conflicto_y_rechazo(self):
        e = self.eventos[0]
        headers = {"Idempotency-Key": e["evento_externo"], "X-Empresa-ID": e["empresa"]}
        for key in headers:
            self.assertEqual(self.pedir(self.individual, e, **{key: "otra"})[0], 400)
        self.assertEqual(self.pedir(self.individual, e, **headers)[0], 201)
        status, datos = self.pedir(self.individual, e)
        self.assertEqual(status, 200)
        self.assertTrue(datos["resultado"]["recuperado"])
        self.assertEqual(self.pedir(self.individual, dict(e, moneda="USD"))[0], 409)
        for repetido in [False, True]:
            status, datos = self.pedir(self.individual, self.eventos[4])
            self.assertEqual(status, 422)
            self.assertFalse(datos["ok"])
            self.assertEqual(datos["resultado"]["recuperado"], repetido)
            self.assertEqual(datos["resultado"]["codigo"], "RUC")

    def test_peticion_invalida_sin_persistir(self):
        for raw in (b"{", b"[]", b'{"a":1,"a":2}', b'{"x":NaN}', b'{"x":"\xff"}',
                    b'{"x":"\\ud800"}', b' ' * (app.MAX_BODY + 1), {}, dict(self.eventos[0], modulo=" ")):
            self.assertEqual(self.pedir(self.individual, raw)[0], 400)
        self.assertEqual(self.pedir(self.individual, self.eventos[0], **{"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.pedir(self.lote, {"eventos": []})[0], 400)
        with app.motor.lectura() as conn:
            self.assertFalse(app.motor.hay_operaciones_erp(conn))

    def test_conflicto_de_muestra_no_suplanta_resultado(self):
        otro = dict(self.eventos[0], fecha_contable="2026-06-19")
        self.assertEqual(self.pedir(self.individual, otro)[0], 201)
        self.assertEqual(self.pedir(self.individual, dict(otro, evento_externo="FUERA"))[0], 201)
        for data in (self.pedir(self.lote, {})[1], self.pedir(self.consulta)[1]):
            self.assertFalse(data["ok"])
            self.assertEqual(data["resumen"]["conflictos"], 1)
            self.assertEqual(data["resultados"][0]["estado"], "CONFLICTO")
            self.assertIsNone(data["resultados"][0]["cuo"])
            self.assertEqual(len(data["resultados"]), 8)

    def test_error_tecnico_aislado_y_reintento(self):
        real = app.motor.registrar_en_transaccion

        def fallo(conn, asiento, *args, **kwargs):
            r = real(conn, asiento, *args, **kwargs)
            if asiento["num_doc"] == self.eventos[1]["documento"]["numero"]:
                raise RuntimeError("detalle privado")
            return r

        with patch.object(app.motor, "registrar_en_transaccion", fallo), self.assertLogs(level="ERROR"):
            status, data = self.pedir(self.individual, self.eventos[1])
            self.assertEqual(status, 500)
            self.assertNotIn("detalle privado", str(data))
            data = self.pedir(self.lote, {})[1]
        self.assertFalse(data["ok"])
        self.assertNotIn("detalle privado", str(data))
        self.assertEqual(data["resumen"]["fallos_tecnicos"], 1)
        self.assertEqual(data["resumen"]["nuevos"], 3)
        self.assertEqual(data["resultados"][1]["estado"], "ERROR_TECNICO")
        self.assertEqual(self.pedir(self.consulta)[1]["resumen"]["recibidos"], 7)
        self.assertEqual(len(app.motor.listar_asientos()), 8)
        self.assertEqual(self.pedir(self.lote, {})[1]["resumen"]["nuevos"], 1)

    def test_solicitudes_concurrentes(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            estados = list(pool.map(lambda _: self.pedir(self.individual, self.eventos[0])[0], range(4)))
            lotes = list(pool.map(lambda _: self.pedir(self.lote, {})[1]["resumen"], range(4)))
        self.assertEqual(sorted(estados), [200, 200, 200, 201])
        self.assertEqual(sum(r["nuevos"] for r in lotes), 3)
        self.assertEqual(sum(r["recuperados"] for r in lotes), 25)
        self.assertEqual(len(app.motor.listar_asientos()), 9)

    def test_libros_por_periodo(self):
        app.motor.registrar_asiento(dict(ASIENTOS_SEMILLA[0], fecha="2026-07-01", cuo="OTRO-MES"))
        self.pedir(self.lote, {})
        for mes, cantidad in [("06", 9), ("07", 1), ("08", 0)]:
            query = "?periodo=2026-" + mes
            data = self.pedir("/api/estado-sistema" + query)[1]
            self.assertEqual(data["asientos"], self.pedir("/api/asientos" + query)[1]["asientos"])
            self.assertEqual(len(data["asientos"]), cantidad)
            totales = {}
            for a in data["asientos"]:
                self.assertEqual(a["periodo"], "2026-" + mes)
                for linea in a["lineas"]:
                    par = totales.setdefault(linea["cuenta"], [0, 0])
                    par[0] += round(linea["debe"] * 100)
                    par[1] += round(linea["haber"] * 100)
            self.assertEqual(totales, {c["codigo"]: [round(c["total_debe"] * 100), round(c["total_haber"] * 100)]
                                       for c in data["mayor"]})
        self.assertEqual(len(self.pedir("/api/asientos")[1]["asientos"]), 10)

    def test_proteccion_incluso_con_solo_rechazos(self):
        self.assertTrue(self.pedir("/api/estado-sistema")[1]["restauracion_bloqueada"])
        self.pedir(self.individual, self.eventos[4])
        self.assertTrue(self.pedir("/api/estado-sistema")[1]["restauracion_bloqueada"])
        with self.assertRaises(ErrorValidacionContable):
            app.motor.validar_restauracion()


    def test_alias_y_glosas_sin_alterar_identidad(self):
        data = self.pedir("/api/demo/ejecutar", {})[1]
        self.assertEqual(self.pedir("/api/demo/resultados")[1], self.pedir(self.consulta)[1])
        self.assertEqual(self.pedir(self.lote, {})[1]["resumen"]["recuperados"], 8)
        asientos = {a["cuo"]: a for a in app.motor.listar_asientos()}
        glosas = ["Venta de mercadería al crédito", "Compra de mercadería",
                  "Cobro mediante entidad bancaria", "Compra de servicios"]
        self.assertEqual([asientos[f["cuo"]]["glosa"] for f in data["resultados"][:4]], glosas)

    def test_datos_historicos_y_huella(self):
        fila = self.pedir(self.individual, self.eventos[0])[1]["resultado"]
        original = "Demo ERP VENTA CREDITO " + self.eventos[0]["documento"]["numero"]
        with app.motor.transaccion() as conn:
            # Solo en el fixture aislado se reproduce la glosa de una versión previa.
            conn.execute("UPDATE asientos_cabecera SET glosa=? WHERE cuo=?", (original, fila["cuo"]))
            evidencia = tuple(conn.execute("SELECT * FROM operaciones_origen").fetchone())
        self.parar()
        self.iniciar()
        self.assertEqual(self.pedir(self.individual, self.eventos[0])[0], 200)
        asiento = next(a for a in self.pedir("/api/asientos")[1]["asientos"] if a["cuo"] == fila["cuo"])
        self.assertEqual(asiento["glosa"], original)
        self.assertEqual(asiento["razon_social"], self.eventos[0]["tercero"]["razon_social"])
        self.assertEqual(asiento["tercero_presentacion"], "TERCERO DE PRUEBA 1")
        self.assertIn("glosa histórica", asiento["glosa_presentacion"])
        app.motor.extornar_asiento(fila["cuo"])
        extorno = next(a for a in app.motor.listar_asientos() if a["estado"] == "EXTORNO")
        self.assertEqual(extorno["tercero_presentacion"], asiento["tercero_presentacion"])
        self.assertIn("glosa histórica", extorno["glosa_presentacion"])
        self.assertIsNone(extorno["evento_erp"])
        self.assertEqual(extorno["evento_extornado"], self.eventos[0]["evento_externo"])
        self.assertEqual(self.pedir(self.individual, self.eventos[0])[0], 200)
        with app.motor.lectura() as conn:
            self.assertEqual(tuple(conn.execute("SELECT * FROM operaciones_origen").fetchone()), evidencia)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_origen_y_periodos(self):
        for headers in [{"Origin": "https://externo.invalid"}, {"Host": "externo.invalid"},
                        {"Sec-Fetch-Site": "cross-site"}]:
            self.assertEqual(self.pedir(self.lote, {}, **headers)[0], 403)
        self.assertEqual(self.pedir(self.consulta, None, Host="externo.invalid")[0], 403)
        for ruta in ("/api/estado-sistema?periodo=2026-13", "/api/exportar/ple?periodo=2026-00",
                     "/api/asientos?periodo=x&periodo=y"):
            self.assertEqual(self.pedir(ruta)[0], 400)
        for cuerpo in ({}, {"periodo": "2026-06"}, {"periodo": "0000-01", "estado": "CERRADO"}):
            self.assertEqual(self.pedir("/api/periodo/estado", cuerpo)[0], 400)
        self.assertEqual(len(app.motor.obtener_auditoria()), 5)

    def test_entrada_manual_y_exportacion(self):
        asiento = dict(ASIENTOS_SEMILLA[0], cuo="CUO-SEG")
        for cambios in ({"cuo": "ERP-100"}, {"cuo": "EXT-A"}, {"usuario": []},
                        {"usuario": ""}, {"razon_social": None}, {"glosa": "un salto\nde línea"},
                        {"lineas": [None, {}]}):
            self.assertEqual(self.pedir("/api/asientos", dict(asiento, **cambios))[0], 400)
        for monto in ("Infinity", "NaN", "0.001", "10000000000", True, [], "abc"):
            lineas = [{"cuenta": "1212", "debe": monto}, {"cuenta": "7012", "haber": monto}]
            self.assertEqual(self.pedir("/api/asientos", dict(asiento, lineas=lineas))[0], 400)
        self.assertEqual(self.pedir("/api/asientos", dict(asiento, num_doc="F|01-0001"))[0], 201)
        contenido = app.motor.generar_ple_5_1()[1]
        self.assertTrue(all(len(linea.split("|")) == 22 for linea in contenido.splitlines()))

    def test_recursos_publicos_limitados(self):
        for metodo in ("HEAD", "GET"):
            cliente = HTTPConnection(*self.server.server_address, timeout=5)
            try:
                cliente.request(metodo, "/static/")
                self.assertEqual(cliente.getresponse().status, 404)
            finally:
                cliente.close()


if __name__ == "__main__":
    unittest.main()
