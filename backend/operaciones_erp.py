"""Lote fijo de eventos sintéticos. Cada escritura usa su propia transacción."""

import json
import logging
from pathlib import Path

if __package__:
    from .integracion_erp import ConflictoIdentidad, consultar_evento, procesar_evento
else:
    from integracion_erp import ConflictoIdentidad, consultar_evento, procesar_evento

MUESTRAS = Path(__file__).resolve().parents[1] / "integracion" / "operaciones_erp.json"


def _lote(procesar):
    filas = []
    for evento in json.loads(MUESTRAS.read_text(encoding="utf-8")):
        datos = {k: evento[k] for k in ("modulo", "evento_externo", "tipo_operacion")}
        try:
            resultado = procesar(evento)
        except ConflictoIdentidad as exc:
            resultado = dict(estado="CONFLICTO", descripcion=str(exc), cuo=None, recuperado=False)
        except Exception:
            logging.exception("Fallo de muestra %s", datos["evento_externo"])
            resultado = dict(estado="ERROR_TECNICO", descripcion="Fallo técnico. Reintente.", cuo=None, recuperado=False)
        if resultado is not None:
            filas.append({**datos, **resultado})

    resumen = {
        "recibidos": len(filas),
        "contabilizados": sum(f["estado"] == "REGISTRADA" for f in filas),
        "nuevos": sum(f["estado"] == "REGISTRADA" and not f["recuperado"] for f in filas),
        "rechazados": sum(f["estado"] == "RECHAZADA" for f in filas),
        "recuperados": sum(f["recuperado"] for f in filas),
        "conflictos": sum(f["estado"] == "CONFLICTO" for f in filas),
        "fallos_tecnicos": sum(f["estado"] == "ERROR_TECNICO" for f in filas),
    }
    return {"ok": not (resumen["fallos_tecnicos"] or resumen["conflictos"]), "resumen": resumen, "resultados": filas}


def procesar_operaciones(motor):
    return _lote(lambda evento: procesar_evento(motor, evento, incluir_recuperado=True))


def consultar_operaciones(motor):
    with motor.lectura() as conn:
        def consultar(evento):
            fila = consultar_evento(conn, evento)
            return {**fila, "recuperado": True} if fila else None

        return _lote(consultar)
