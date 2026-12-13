"""Regresiones del servicio interno con SQLite real en un directorio por prueba."""

import json
import runpy
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from integracion_erp import ConflictoIdentidad, IdentidadInvalida, procesar_evento
from motor_contable import ErrorValidacionContable, MotorContable
from reglas_contables import REGLAS, generar_asiento


class TestIntegracionERP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "temporal.db"
        self.motor = MotorContable(self.db)
        self.eventos = json.loads((ROOT / "integracion/operaciones_erp.json").read_text(encoding="utf-8"))

    def filas(self, sql, *args):
        with self.motor.transaccion() as conn:
            return [tuple(row) for row in conn.execute(sql, args)]

    def conteos(self):
        return self.filas("""
            SELECT (SELECT count(*) FROM asientos_cabecera),
                   (SELECT count(*) FROM asientos_detalle),
                   (SELECT count(*) FROM auditoria_transacciones),
                   (SELECT count(*) FROM operaciones_origen),
                   (SELECT count(*) FROM errores_procesamiento)
        """)[0]

    def test_importar_app_no_abre_base(self):
        with patch("motor_contable.MotorContable") as clase:
            runpy.run_path(str(ROOT / "backend/app.py"))
            clase.assert_not_called()

    def test_cuatro_asientos_exactos_y_preservacion(self):
        anteriores = self.motor.listar_asientos()
        auditoria = self.motor.obtener_auditoria()
        self.assertEqual(self.conteos(), (5, 19, 5, 0, 0))
        esperadas = [
            [("1212", 1180, 0), ("4011", 0, 180), ("7012", 0, 1000)],
            [("6011", 2000, 0), ("4011", 360, 0), ("4212", 0, 2360), ("2011", 2000, 0), ("6111", 0, 2000)],
            [("1041", 1180, 0), ("1212", 0, 1180)],
            [("6361", 500, 0), ("4011", 90, 0), ("4212", 0, 590), ("9411", 500, 0), ("7911", 0, 500)],
        ]
        for evento, esperado in zip(self.eventos[:4], esperadas, strict=True):
            res = procesar_evento(self.motor, evento)
            self.assertEqual(res["estado"], "REGISTRADA")
            self.assertIsNone(res["codigo"])
            self.assertTrue(res["cuo"].startswith("ERP-"))
            lineas = self.filas(
                "SELECT cuenta_pcge, debe, haber FROM asientos_detalle WHERE cuo=? ORDER BY item", res["cuo"]
            )
            self.assertEqual(lineas, esperado)
            self.assertEqual(sum(d - h for _, d, h in lineas), 0)
            self.assertEqual(
                self.filas(
                    "SELECT usuario, accion FROM auditoria_transacciones WHERE cuo_afectado=?", res["cuo"]
                ),
                [("operaciones_erp", "REGISTRO_ASIENTO")],
            )
            self.assertEqual(
                self.filas("SELECT fecha, num_doc FROM asientos_cabecera WHERE cuo=?", res["cuo"]),
                [(evento["fecha_contable"], evento["documento"]["numero"])],
            )
        self.motor = MotorContable(self.db)
        self.assertEqual(self.conteos(), (9, 34, 9, 4, 0))
        self.assertEqual(self.filas("PRAGMA foreign_key_check"), [])
        self.assertTrue(all(a in self.motor.listar_asientos() for a in anteriores))
        self.assertTrue(all(a in self.motor.obtener_auditoria() for a in auditoria))

    def test_ocho_resultados_persisten_y_se_recuperan_sin_reprocesar(self):
        resultados = [procesar_evento(self.motor, e) for e in self.eventos]
        self.assertEqual([r["codigo"] for r in resultados[4:]], ["RUC", "IMPORTES", "FECHA", "SIN_REGLA"])
        for r in resultados[4:]:
            self.assertEqual(r["estado"], "RECHAZADA")
            self.assertIsNone(r["cuo"])
            self.assertTrue(r["descripcion"])
        self.motor = MotorContable(self.db)
        with patch.object(self.motor, "registrar_en_transaccion", side_effect=AssertionError):
            repetidos = [procesar_evento(self.motor, dict(reversed(e.items()))) for e in self.eventos]
        self.assertEqual(repetidos, resultados)
        self.assertEqual(self.conteos(), (9, 34, 9, 8, 4))
        guardados = self.filas(
            "SELECT contenido_json, length(huella_sha256) FROM operaciones_origen ORDER BY id"
        )
        self.assertEqual([(json.loads(s), n) for s, n in guardados], [(e, 64) for e in self.eventos])

    def test_conflicto_en_exito_y_rechazo(self):
        for e in (self.eventos[0], self.eventos[4]):
            previo = procesar_evento(self.motor, e)
            with self.assertRaises(ConflictoIdentidad):
                procesar_evento(self.motor, dict(e, fecha_contable="2026-06-30"))
            self.assertEqual(procesar_evento(self.motor, e), previo)
        self.assertEqual(self.conteos(), (6, 22, 6, 2, 1))

    def test_identidad_compuesta(self):
        e = self.eventos[0]
        procesar_evento(self.motor, e)
        otro = dict(self.eventos[1], evento_externo=e["evento_externo"])
        self.assertEqual(procesar_evento(self.motor, otro)["estado"], "REGISTRADA")
        self.assertEqual(procesar_evento(self.motor, dict(e, empresa="OTRA"))["codigo"], "AMBITO")
        self.assertEqual(self.conteos(), (7, 27, 7, 3, 1))

    def test_sin_identidad_no_hay_operacion(self):
        for evento in (None, {}, dict(self.eventos[0], evento_externo=" ")):
            with self.assertRaises(IdentidadInvalida):
                procesar_evento(self.motor, evento)
        self.assertEqual(self.conteos(), (5, 19, 5, 0, 0))

    def test_centimos_y_decimal(self):
        e = dict(self.eventos[0], importes={"base": "0.10", "igv": "0.02", "total": "0.12"})
        self.assertIsInstance(generar_asiento(e, "QA")["lineas"][0]["debe"], Decimal)
        r = procesar_evento(self.motor, e)
        self.assertEqual(
            self.filas("SELECT debe, haber FROM asientos_detalle WHERE cuo=? ORDER BY item", r["cuo"]),
            [(0.12, 0), (0, 0.02), (0, 0.10)],
        )

    def test_cobro_no_admite_segundo_igv(self):
        cobro = dict(self.eventos[2], importes=self.eventos[0]["importes"])
        self.assertEqual(procesar_evento(self.motor, cobro)["codigo"], "IMPORTES")
        self.assertEqual(self.conteos(), (5, 19, 5, 1, 1))

    def test_colision_con_cuo_preexistente_no_altera_el_asiento(self):
        with tempfile.TemporaryDirectory() as temporal:
            otro_motor = MotorContable(Path(temporal) / "referencia.db")
            cuo = procesar_evento(otro_motor, self.eventos[0])["cuo"]
        self.motor.registrar_asiento(generar_asiento(self.eventos[2], cuo))
        antes = self.motor.listar_asientos()
        with self.assertRaisesRegex(RuntimeError, "Colisión"):
            procesar_evento(self.motor, self.eventos[0])
        self.assertEqual(self.motor.listar_asientos(), antes)
        self.assertEqual(self.conteos(), (6, 21, 6, 0, 0))

    def test_rechazos_de_contrato_y_ambito(self):
        casos = [
            ("AMBITO", {"version": "2.0"}),
            ("AMBITO", {"moneda": "USD"}),
            ("FORMATO", {"cuo": "CUO-01"}),
            ("FORMATO", {"lineas": []}),
            ("DOCUMENTO", {"documento": {"tipo": "00", "numero": "XXXX"}}),
            ("TERCERO", {"tercero": {"ruc": "00000000001", "razon_social": ""}}),
            ("FECHA", {"fecha_contable": "2026-06-31"}),
            ("FECHA", {"fecha_economica": "20260601"}),
            ("PERIODO", {"fecha_contable": "2026-07-01"}),
            ("PERIODO", {"fecha_economica": "2026-05-31"}),
            ("SIN_REGLA", {"tipo_operacion": "OTRA"}),
            ("IMPORTES", {"importes": {"base": "1.00", "igv": "0.00", "total": "1.00"}}),
            ("IMPORTES", {"importes": {"base": "1.00", "igv": "0.15", "total": "1.15"}}),
        ]
        for valor in ("0.001", "NaN", "1e2", "-1.00", 1.18, None, "99999999999.00"):
            casos.append(("IMPORTES", {"importes": dict(self.eventos[0]["importes"], base=valor)}))
        for i, (codigo, cambios) in enumerate(casos):
            with self.subTest(cambios=cambios):
                evento = dict(self.eventos[0], evento_externo=str(i), **cambios)
                self.assertEqual(procesar_evento(self.motor, evento)["codigo"], codigo)
        self.assertEqual(self.conteos(), (5, 19, 5, len(casos), len(casos)))

    def test_periodo_cerrado_y_reintento_tras_reapertura(self):
        self.motor.cambiar_estado_periodo("2026-06", "CERRADO")
        r = procesar_evento(self.motor, self.eventos[0])
        self.assertIn("CERRADO", r["descripcion"])
        self.motor.cambiar_estado_periodo("2026-06", "ABIERTO")
        self.assertEqual(procesar_evento(self.motor, self.eventos[0]), r)
        self.assertEqual(self.conteos(), (5, 19, 7, 1, 1))

    def test_motor_exige_periodo_previo_y_calendario(self):
        asiento = generar_asiento(self.eventos[0], "QA")
        for fecha in ("2026-07-01", "2026-06-31"):
            with self.assertRaises(ErrorValidacionContable), self.motor.transaccion() as conn:
                self.motor.registrar_en_transaccion(conn, dict(asiento, fecha=fecha), "qa")
        self.assertEqual(self.filas("SELECT periodo FROM periodos_contables"), [("2026-06",)])

    def test_motor_real_rechaza_cuenta_ausente_y_descuadre(self):
        clave = ("VENTAS", "VENTA_CREDITO")
        for i, (movimiento, motivo) in enumerate(
            [
                (("9999", "debe", "total"), "no existe"),
                (("1212", "debe", "base"), "Partida Doble"),
            ]
        ):
            regla = deepcopy(REGLAS[clave])
            regla[2][0] = movimiento
            with patch.dict(REGLAS, {clave: regla}):
                resultado = procesar_evento(self.motor, dict(self.eventos[0], evento_externo=str(i)))
            self.assertEqual(resultado["codigo"], "MOTOR_CONTABLE")
            self.assertIn(motivo, resultado["descripcion"])
        self.assertEqual(self.conteos(), (5, 19, 5, 2, 2))

    def test_rechazo_despues_de_escribir_revierte_hasta_savepoint(self):
        registrar = self.motor.registrar_en_transaccion

        def rechazar(*args, **kwargs):
            registrar(*args, **kwargs)
            raise ErrorValidacionContable("Rechazo tardío de prueba")

        with patch.object(self.motor, "registrar_en_transaccion", side_effect=rechazar):
            r = procesar_evento(self.motor, self.eventos[0])
        self.assertEqual(r["descripcion"], "Rechazo tardío de prueba")
        self.assertEqual(self.conteos(), (5, 19, 5, 1, 1))

    def test_fallos_tecnicos_revierten_todo_y_permiten_reintento(self):
        for tabla, evento in [
            ("auditoria_transacciones", self.eventos[0]),
            ("operaciones_origen", self.eventos[0]),
            ("errores_procesamiento", self.eventos[4]),
        ]:
            with self.subTest(tabla=tabla):
                with self.motor.transaccion() as conn:
                    conn.execute(f"""CREATE TRIGGER fallo BEFORE INSERT ON {tabla}
                                     BEGIN SELECT RAISE(ABORT, 'fallo técnico'); END""")
                with self.assertRaisesRegex(sqlite3.IntegrityError, "fallo técnico"):
                    procesar_evento(self.motor, evento)
                self.assertEqual(self.conteos(), (5, 19, 5, 0, 0))
                with self.motor.transaccion() as conn:
                    conn.execute("DROP TRIGGER fallo")
        self.assertEqual(procesar_evento(self.motor, self.eventos[0])["estado"], "REGISTRADA")
        self.assertEqual(procesar_evento(self.motor, self.eventos[4])["estado"], "RECHAZADA")
        self.assertEqual(self.conteos(), (6, 22, 6, 2, 1))

    def test_repeticiones_concurrentes(self):
        for evento in (self.eventos[0], self.eventos[4]):
            barrera = Barrier(8, timeout=10)

            def recibir(_):
                barrera.wait()
                return procesar_evento(self.motor, evento)

            with ThreadPoolExecutor(max_workers=8) as pool:
                resultados = list(pool.map(recibir, range(8)))
            self.assertEqual(resultados, [resultados[0]] * 8)
        self.assertEqual(self.conteos(), (6, 22, 6, 2, 1))

    def test_conflicto_concurrente(self):
        barrera = Barrier(2, timeout=10)

        def recibir(evento):
            barrera.wait()
            try:
                return procesar_evento(self.motor, evento)["estado"]
            except ConflictoIdentidad:
                return "CONFLICTO"

        e = self.eventos[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(recibir, (e, dict(e, fecha_contable="2026-06-29"))))
        self.assertCountEqual(resultados, ["CONFLICTO", "REGISTRADA"])
        self.assertEqual(self.conteos(), (6, 22, 6, 1, 0))
