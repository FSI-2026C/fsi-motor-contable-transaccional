#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SERVIDOR WEB Y API REST — MOTOR CONTABLE TRANSACCIONAL (SUNAT FORMATO 5.1)
Usa únicamente librería estándar de Python + SQLite (sin dependencias externas).
"""

import json
import logging
import os
from pathlib import Path
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

if __package__:
    from .operaciones_erp import consultar_operaciones, procesar_operaciones
    from .integracion_erp import ConflictoIdentidad, IdentidadInvalida, procesar_evento
    from .motor_contable import ErrorValidacionContable, MotorContable
else:
    from operaciones_erp import consultar_operaciones, procesar_operaciones
    from integracion_erp import ConflictoIdentidad, IdentidadInvalida, procesar_evento
    from motor_contable import ErrorValidacionContable, MotorContable

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")
DB_PATH = os.path.join(PROJECT_ROOT, "database", "finanzas_sunat.db")
PORT = 8080
MAX_BODY = 64 * 1024
EVENTOS = "/api/v1/eventos-contables/"


def _objeto_unico(pares):
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError("Claves duplicadas")
    return objeto


def recibir_evento(body, headers):
    for nombre, campo in (("Idempotency-Key", "evento_externo"), ("X-Empresa-ID", "empresa")):
        if nombre in headers and headers.get_all(nombre) != [body.get(campo)]:
            raise IdentidadInvalida(f"{nombre} debe coincidir con {campo}.")
    resultado = procesar_evento(motor, body, incluir_recuperado=True)
    registrado = resultado["estado"] == "REGISTRADA"
    status = (200 if resultado["recuperado"] else 201) if registrado else 422
    return {"ok": registrado, "resultado": resultado}, status

motor: MotorContable | None = None  # Las pruebas inyectan su propia base temporal.


class FinanzasHandler(SimpleHTTPRequestHandler):
    timeout = 10

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def _origen_local(self):
        puerto = self.server.server_port
        host = self.headers.get("Host")
        return (
            host in {f"localhost:{puerto}", f"127.0.0.1:{puerto}"}
            and self.headers.get_all("Host") == [host]
            and self.headers.get_all("Origin", []) in ([], [f"http://{host}"])
            and self.headers.get("Sec-Fetch-Site") != "cross-site"
        )

    def send_head(self):
        # Aplicar la misma lista de recursos a GET y HEAD. Evitar listados y enlaces fuera del frontend.
        ruta = urlparse(self.path).path
        publicos = {"/", "/index.html", "/static/css/styles.css", "/static/js/app.js",
                    "/static/js/pcge.js", "/static/js/erp.js"}
        archivo = Path(FRONTEND_DIR, ruta.lstrip("/") or "index.html")
        if not self._origen_local() or ruta not in publicos or not archivo.resolve().is_relative_to(FRONTEND_DIR):
            self.send_error(404)
            return None
        if ruta == "/":
            self.path = "/index.html"
        return super().send_head()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=FRONTEND_DIR, **kwargs)

    def _send_json(self, data: dict, status: int = 200):
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) > 1:
            raise ValueError
        longitud = self.headers.get("Content-Length", "0")
        if not longitud.isascii() or not longitud.isdecimal():
            raise ValueError
        length = int(longitud)
        if length > MAX_BODY:
            raise ValueError
        if not length:
            return {}
        if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != "application/json":
            raise ValueError
        self.connection.settimeout(5)
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_objeto_unico)
        if not isinstance(body, dict):
            raise ValueError
        # Descarta infinitos, NaN y sustitutos Unicode aislados antes de abrir SQLite.
        json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return body

    def _fallo(self):
        logging.exception("Fallo interno de la API contable")
        self._send_json({"ok": False, "error": "Error interno del servidor."}, status=500)

    def do_GET(self):
        try:
            if not self._origen_local():
                return self._send_json({"ok": False, "error": "Origen no permitido."}, 403)
            return self._get()
        except ErrorValidacionContable as exc:
            return self._send_json({"ok": False, "error": str(exc)}, 400)
        except Exception:
            return self._fallo()

    def _get(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query, keep_blank_values=True)
        if "periodo" in params and parsed.path.startswith("/api/"):
            if len(params["periodo"]) != 1:
                raise ErrorValidacionContable("Indique un único período.")
            motor.validar_periodo(params["periodo"][0])

        if parsed.path in ("/api/erp/operaciones/resultados", "/api/demo/resultados"):
            return self._send_json(consultar_operaciones(motor))

        if parsed.path == "/api/estado-sistema":
            periodo = params.get("periodo", ["2026-06"])[0]
            with motor.lectura() as conn:
                asientos = motor.listar_asientos(periodo, conexion=conn)
                mayor = motor.obtener_libro_mayor(periodo, conexion=conn)
            return self._send_json({
                "ok": True,
                "restauracion_bloqueada": True,
                "periodo_activo": periodo,
                "periodos": motor.obtener_periodos(),
                "cuentas_pcge": motor.obtener_cuentas_pcge(),
                "asientos": asientos,
                "mayor": mayor,
                "auditoria": motor.obtener_auditoria(),
            })

        if parsed.path == "/api/asientos":
            return self._send_json({"ok": True, "asientos": motor.listar_asientos(params.get("periodo", [None])[0])})

        if parsed.path == "/api/exportar/ple":
            periodo = params.get("periodo", ["2026-06"])[0]
            nombre_archivo, contenido = motor.generar_ple_5_1(periodo=periodo)
            raw = contenido.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{nombre_archivo}"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        return super().do_GET()

    def do_POST(self):
        if not self._origen_local():
            return self._send_json({"ok": False, "error": "Origen no permitido."}, 403)
        try:
            parsed = urlparse(self.path)
            body = self._read_json()
        except (ValueError, RecursionError, TimeoutError):
            return self._send_json({"ok": False, "error": "Se requiere un objeto JSON válido de hasta 64 KiB."}, 400)

        try:
            if parsed.path == EVENTOS:
                return self._send_json(*recibir_evento(body, self.headers))

            if parsed.path in ("/api/erp/operaciones/procesar", "/api/demo/ejecutar"):
                if body:
                    return self._send_json({"ok": False, "error": "El lote no admite parámetros."}, 400)
                return self._send_json(procesar_operaciones(motor))

            if parsed.path in ("/api/asientos", "/api/asientos/extornar", "/api/periodo/estado"):
                if not body:
                    raise ErrorValidacionContable("Faltan datos de la operación.")
                for campo in ("usuario", "cuo", "motivo"):
                    if campo in body:
                        body[campo] = motor.validar_texto(body[campo])
                if not body.get("usuario", "contador"):
                    raise ErrorValidacionContable("Usuario inválido.")

            if parsed.path == "/api/asientos":
                if body.get("cuo", "").upper().startswith(("ERP-", "EXT-")):
                    raise ErrorValidacionContable("CUO reservado para operaciones automáticas.")
                asiento = motor.registrar_asiento(body, usuario=body.get("usuario", "contador"))
                return self._send_json({"ok": True, "asiento": asiento}, status=201)

            if parsed.path == "/api/asientos/extornar":
                res = motor.extornar_asiento(
                    cuo_original=body.get("cuo", ""),
                    motivo=body.get("motivo", ""),
                    usuario=body.get("usuario", "contador"),
                )
                return self._send_json({"ok": True, "extorno": res}, status=201)

            if parsed.path == "/api/periodo/estado":
                res = motor.cambiar_estado_periodo(
                    periodo=body.get("periodo"),
                    nuevo_estado=body.get("estado"),
                    usuario=body.get("usuario", "contador"),
                )
                return self._send_json({"ok": True, "periodo": res})

            if parsed.path == "/api/reset":
                motor.validar_restauracion()

            return self._send_json({"ok": False, "error": "Endpoint no encontrado"}, status=404)

        except ConflictoIdentidad as exc:
            return self._send_json({"ok": False, "error": str(exc)}, 409)
        except (IdentidadInvalida, ErrorValidacionContable) as exc:
            return self._send_json({"ok": False, "error": str(exc)}, status=400)
        except Exception:
            return self._fallo()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), FinanzasHandler)
    motor = MotorContable(DB_PATH)
    url = f"http://127.0.0.1:{PORT}/index.html"
    print("=" * 72)
    print(" MOTOR CONTABLE TRANSACCIONAL — FORMATO 5.1 LIBRO DIARIO SUNAT (PCGE)")
    print(" COMERCIAL ANDINA S.A.C. · SQLite")
    print(f" Abrir en navegador   : {url}")
    print("=" * 72)
    try:
        webbrowser.open(url)
    except webbrowser.Error:
        print("Abra la URL manualmente.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
