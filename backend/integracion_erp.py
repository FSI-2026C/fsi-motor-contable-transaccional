"""Recepción interna de eventos JSON de integración ERP. Sin transporte HTTP."""

import hashlib
import json
import re

if __package__:
    from .motor_contable import ErrorValidacionContable, MotorContable
    from .reglas_contables import Rechazo, generar_asiento
else:
    from motor_contable import ErrorValidacionContable, MotorContable
    from reglas_contables import Rechazo, generar_asiento


class IdentidadInvalida(ValueError):
    """Sin identidad estable no se puede registrar ni recuperar una operación."""


class ConflictoIdentidad(ValueError):
    """La identidad ya tiene otro contenido y su resultado se conserva."""


def _identidad(evento):
    if not isinstance(evento, dict):
        raise IdentidadInvalida("Se requiere un objeto JSON.")
    clave = tuple(evento.get(campo) for campo in ("empresa", "modulo", "evento_externo"))
    for valor in clave:
        if not isinstance(valor, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", valor):
            raise IdentidadInvalida("Empresa, módulo e identificador externo obligatorios.")
    return clave


def _resultado(conn, clave, huella):
    fila = conn.execute(
        """SELECT o.id, o.huella_sha256, o.estado, o.cuo, e.codigo, e.descripcion
           FROM operaciones_origen o
           LEFT JOIN errores_procesamiento e ON e.operacion_id = o.id
           WHERE o.empresa = ? AND o.modulo = ? AND o.evento_externo = ?""",
        clave,
    ).fetchone()
    if fila is None:
        return None
    resultado = dict(fila)
    if resultado.pop("huella_sha256") != huella:
        raise ConflictoIdentidad("Ya existe una operación con esta identidad y contenido diferente.")
    return resultado


def _registrar(conn, motor, evento, huella):
    # Espacio de CUO independiente del contador del navegador.
    cuo = "ERP-" + huella[:20].upper()
    asiento = generar_asiento(evento, cuo)
    if conn.execute("SELECT 1 FROM asientos_cabecera WHERE cuo = ?", (cuo,)).fetchone():
        raise RuntimeError("Colisión de CUO generado. Revisar la base antes de reintentar.")
    return motor.registrar_en_transaccion(conn, asiento, usuario="operaciones_erp")["cuo"]


def _contenido(evento):
    contenido = json.dumps(evento, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evento = json.loads(contenido)
    clave = _identidad(evento)
    huella = hashlib.sha256(contenido.encode("utf-8")).hexdigest()

    return evento, clave, contenido, huella


def consultar_evento(conn, evento):
    """Exige la identidad y la huella de la muestra."""
    _, clave, _, huella = _contenido(evento)
    return _resultado(conn, clave, huella)


def procesar_evento(motor: MotorContable, evento: dict, *, incluir_recuperado=False) -> dict:
    """Distingue repeticiones en la misma transacción sin cambiar el contrato predeterminado."""
    evento, clave, contenido, huella = _contenido(evento)
    with motor.transaccion() as conn:
        previo = _resultado(conn, clave, huella)
        if previo is not None:
            if incluir_recuperado:
                previo["recuperado"] = True
            return previo

        error = None
        conn.execute("SAVEPOINT asiento_erp")
        try:
            cuo = _registrar(conn, motor, evento, huella)
        except (Rechazo, ErrorValidacionContable) as exc:
            conn.execute("ROLLBACK TO asiento_erp")
            cuo = None
            error = (exc.codigo if isinstance(exc, Rechazo) else "MOTOR_CONTABLE", str(exc))
        conn.execute("RELEASE asiento_erp")

        estado = "RECHAZADA" if error else "REGISTRADA"
        cursor = conn.execute(
            """INSERT INTO operaciones_origen
               (empresa, modulo, evento_externo, contenido_json, huella_sha256, estado, cuo)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (*clave, contenido, huella, estado, cuo),
        )
        if error:
            conn.execute(
                """INSERT INTO errores_procesamiento (operacion_id, codigo, descripcion)
                   VALUES (?, ?, ?)""",
                (cursor.lastrowid, *error),
            )
        resultado = _resultado(conn, clave, huella)
        if incluir_recuperado:
            resultado["recuperado"] = False
        return resultado
