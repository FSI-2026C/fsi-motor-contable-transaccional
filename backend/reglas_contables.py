"""Reglas contables inspiradas en frontend/static/js/pcge.js, pendientes de Finanzas."""

import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

EMPRESA = "DEMO-01"  # Identidad técnica estable en el contrato 1.0.
GLOSAS = {
    "VENTA_CREDITO": "Venta de mercadería al crédito",
    "COMPRA_MERCADERIA": "Compra de mercadería",
    "COBRO_BANCARIO": "Cobro mediante entidad bancaria",
    "COMPRA_SERVICIO": "Compra de servicios",
}
PERIODO = "2026-06"
COMPRAS = "08 · Registro de Compras"
FACTURA = "01 - Factura"
# Libro, documento y movimientos (cuenta, lado, importe del evento).
REGLAS = {
    ("VENTAS", "VENTA_CREDITO"): (
        "14 · Registro de Ventas e Ingresos",
        FACTURA,
        [("1212", "debe", "total"), ("4011", "haber", "igv"), ("7012", "haber", "base")],
    ),
    ("COMPRAS", "COMPRA_MERCADERIA"): (
        COMPRAS,
        FACTURA,
        [
            ("6011", "debe", "base"),
            ("4011", "debe", "igv"),
            ("4212", "haber", "total"),
            ("2011", "debe", "base"),
            ("6111", "haber", "base"),
        ],
    ),
    ("TESORERIA", "COBRO_BANCARIO"): (
        "01 · Libro Caja y Bancos",
        "00 - Otros",
        [("1041", "debe", "total"), ("1212", "haber", "total")],
    ),
    ("COMPRAS", "COMPRA_SERVICIO"): (
        COMPRAS,
        FACTURA,
        [
            ("6361", "debe", "base"),
            ("4011", "debe", "igv"),
            ("4212", "haber", "total"),
            ("9411", "debe", "base"),
            ("7911", "haber", "base"),
        ],
    ),
}


class Rechazo(ValueError):
    def __init__(self, codigo: str, descripcion: str):
        super().__init__(descripcion)
        self.codigo = codigo


def _campos(objeto, *campos):
    if not isinstance(objeto, dict) or objeto.keys() != set(campos):
        raise Rechazo("FORMATO", "Campos ausentes o adicionales en el evento.")


def _validar_fecha(valor):
    if not isinstance(valor, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", valor):
        raise Rechazo("FECHA", "Se requiere una fecha AAAA-MM-DD.")
    try:
        date.fromisoformat(valor)
    except ValueError as exc:
        raise Rechazo("FECHA", "La fecha no existe en el calendario.") from exc
    if valor[:7] != PERIODO:
        raise Rechazo("PERIODO", "El sistema solo admite junio de 2026.")


def _importes(datos, cobro):
    _campos(datos, "base", "igv", "total")
    for valor in datos.values():
        if not isinstance(valor, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})\.[0-9]{2}", valor):
            raise Rechazo("IMPORTES", "Se requieren importes no negativos con dos decimales.")
    importes = {clave: Decimal(valor) for clave, valor in datos.items()}
    base, igv = importes["base"], importes["igv"]
    if base <= 0 or base + igv != importes["total"]:
        raise Rechazo("IMPORTES", "La base debe ser positiva y base más IGV debe igualar el total.")
    if cobro:
        if igv != 0:
            raise Rechazo("IMPORTES", "El cobro bancario no genera otro IGV.")
    else:
        # pcge.js desglosa desde el total. Criterio pendiente de Finanzas.
        calculada = (importes["total"] / Decimal("1.18")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if igv == 0 or calculada != base:
            raise Rechazo("IMPORTES", "Desglose incompatible con la plantilla gravada al 18 %.")
    return importes


def generar_asiento(evento: dict, cuo: str) -> dict:
    _campos(
        evento,
        "version",
        "empresa",
        "modulo",
        "evento_externo",
        "tipo_operacion",
        "fecha_economica",
        "fecha_contable",
        "moneda",
        "documento",
        "tercero",
        "importes",
    )
    if evento["version"] != "1.0" or evento["empresa"] != EMPRESA or evento["moneda"] != "PEN":
        raise Rechazo("AMBITO", "Se exige versión 1.0, COMERCIAL ANDINA S.A.C. y moneda PEN.")
    tipo = evento["tipo_operacion"]
    if not isinstance(tipo, str) or (evento["modulo"], tipo) not in REGLAS:
        raise Rechazo("SIN_REGLA", "Combinación de módulo y operación no habilitada.")
    libro, tipo_doc, movimientos = REGLAS[evento["modulo"], tipo]
    _validar_fecha(evento["fecha_economica"])
    _validar_fecha(evento["fecha_contable"])

    doc, tercero = evento["documento"], evento["tercero"]
    _campos(doc, "tipo", "numero")
    _campos(tercero, "ruc", "razon_social")
    numero, ruc, nombre = doc["numero"], tercero["ruc"], tercero["razon_social"]
    if (
        doc["tipo"] != tipo_doc[:2]
        or not isinstance(numero, str)
        or not re.fullmatch(r"[A-Z0-9-]{4,32}", numero)
    ):
        raise Rechazo("DOCUMENTO", "Tipo o número de documento incompatible con la regla.")
    if not isinstance(ruc, str) or not re.fullmatch("[0-9]{11}", ruc):
        raise Rechazo("RUC", "El RUC debe contener once dígitos.")
    if not isinstance(nombre, str) or not nombre.strip() or len(nombre) > 120:
        raise Rechazo("TERCERO", "Razón social ausente o demasiado larga.")

    montos = _importes(evento["importes"], tipo == "COBRO_BANCARIO")
    lineas = []
    for cuenta, lado, concepto in movimientos:
        linea = {"cuenta": cuenta, "debe": Decimal(0), "haber": Decimal(0)}
        linea[lado] = montos[concepto]
        lineas.append(linea)
    return {
        "cuo": cuo,
        "fecha": evento["fecha_contable"],
        "libro_sunat": libro,
        "tipo_doc": tipo_doc,
        "num_doc": numero,
        "ruc_tercero": ruc,
        "razon_social": nombre,
        "glosa": GLOSAS[tipo],
        "lineas": lineas,
    }
