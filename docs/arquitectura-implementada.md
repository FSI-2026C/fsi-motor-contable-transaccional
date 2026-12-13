# Arquitectura implementada

## Flujo de operaciones

COMERCIAL ANDINA S.A.C. opera en una sesión individual. `backend/app.py` sirve archivos estáticos y JSON en `127.0.0.1:8080` mediante ThreadingHTTPServer. La interfaz y la API comparten origen. Un hilo atiende cada solicitud y el motor usa conexiones SQLite de corta duración.

```mermaid
flowchart LR
  UI["Navegador · app.js / erp.js"] -->|HTTP local| API["app.py"]
  API -->|Lote| L["operaciones_erp.py"]
  F["integracion/operaciones_erp.json"] --> L
  API -->|Evento individual| S["integracion_erp.py"]
  L -->|Una transacción por evento| S
  S --> R["reglas_contables.py"]
  R -->|Cabecera y líneas| M["motor_contable.py"]
  API -->|Registro manual, extorno, libros y PLE| M
  M --> BD[("SQLite")]
  S -->|Origen y diagnóstico| BD
```

`frontend/static/js/pcge.js` aporta plantillas al formulario manual. Las operaciones ERP se transforman en el servidor. Al procesar el lote, el navegador vuelve a consultar el estado del período y lee Diario y Mayor de una misma instantánea. El CSV se genera en el navegador. El PLE se genera en el servidor y su exportación deja constancia en auditoría.

## Contrato HTTP

Base local `http://127.0.0.1:8080`. Para enviar datos use un objeto JSON UTF-8, `Content-Type: application/json` y longitud explícita de hasta 65 536 bytes. Se rechazan longitudes ambiguas, Transfer-Encoding, claves duplicadas, números no finitos y raíces distintas de objeto.

| Método y ruta | Entrada y resultado |
| --- | --- |
| `POST /api/v1/eventos-contables/` | Una operación del contrato 1.0. Devuelve `ok` y `resultado` o un error. |
| `POST /api/erp/operaciones/procesar` | Cuerpo vacío o `{}`. Procesa el archivo fijo de ocho operaciones de prueba. |
| `GET /api/erp/operaciones/resultados` | Consulta las identidades del archivo. Omite las ausentes e informa conflictos sin atribuir un CUO ajeno. |
| `GET /api/estado-sistema?periodo=2026-06` | Período, catálogo, Diario, Mayor y últimas 50 entradas de auditoría global. Junio de 2026 por defecto. |
| `GET /api/asientos` | Cabeceras con líneas. `periodo=AAAA-MM` es opcional. Al omitirlo devuelve todos los meses. |
| `POST /api/asientos` | Registro manual con `cuo`, `fecha`, `libro_sunat`, `tipo_doc`, `num_doc`, `ruc_tercero`, `razon_social`, `glosa` y `lineas` con cuenta, debe y haber. Alta 201. |
| `POST /api/asientos/extornar` | `cuo` y motivo opcional. Alta 201 del contra-asiento. |
| `POST /api/periodo/estado` | `periodo` y `estado`, ABIERTO o CERRADO. El cierre exige cuadre. |
| `GET /api/exportar/ple?periodo=2026-06` | Descarga de texto PLE 5.1 con 21 campos y delimitador final. |

Por compatibilidad se aceptan los alias `POST /api/demo/ejecutar` y `GET /api/demo/resultados`. La restauración destructiva está deshabilitada.

### Evento individual

Todos los campos son obligatorios. El [archivo de operaciones](../integracion/operaciones_erp.json) contiene ejemplos completos. `empresa` conserva el identificador técnico `DEMO-01` de COMERCIAL ANDINA S.A.C. para mantener la identidad ya registrada.

| Campos | Formato |
| --- | --- |
| `version`, `moneda` | Cadenas `1.0` y `PEN` |
| `empresa`, `modulo`, `evento_externo` | Identidad compuesta. Cada parte tiene 1–80 caracteres ASCII entre letras, dígitos y `_.:-` |
| `tipo_operacion` | Regla habilitada para el módulo |
| `fecha_economica`, `fecha_contable` | Fechas reales AAAA-MM-DD de junio de 2026. El período contable debe existir y estar abierto |
| `documento` | `tipo` 01 para factura o 00 para cobro y `numero` de 4–32 letras mayúsculas ASCII, dígitos o guiones |
| `tercero` | `ruc` de once dígitos y `razon_social` de 1–120 caracteres |
| `importes` | `base`, `igv` y `total` como cadenas no negativas de hasta diez enteros y dos decimales, con punto. Base positiva y total igual a base más IGV |

`X-Empresa-ID` e `Idempotency-Key` son opcionales y deben coincidir con `empresa` y `evento_externo`. El módulo sigue siendo parte de la identidad. Las cabeceras no autentican al emisor.

Ejemplo en Python desde la raíz, con el servidor activo. Persiste el primer caso o recupera su resultado.

```python
import json
from pathlib import Path
from urllib.request import Request, urlopen

casos = json.loads(Path("integracion/operaciones_erp.json").read_text(encoding="utf-8"))
peticion = Request("http://127.0.0.1:8080/api/v1/eventos-contables/",
                   data=json.dumps(casos[0]).encode(),
                   headers={"Content-Type": "application/json", "Idempotency-Key": "EV-001"})
with urlopen(peticion, timeout=10) as respuesta:
    print(respuesta.status, json.load(respuesta))
```

Respuesta 201 si EV-001 es la primera operación de origen en una base inicializada con junio abierto.

```json
{"ok":true,"resultado":{"id":1,"estado":"REGISTRADA","cuo":"ERP-58175615EDCE35DAD813","codigo":null,"descripcion":null,"recuperado":false}}
```

| HTTP | Interpretación |
| --- | --- |
| 201 / 200 | Asiento nuevo / resultado contabilizado recuperado |
| 422 | Rechazo persistido, también al repetir. `ok=false`, `cuo=null` y diagnóstico |
| 409 | Misma identidad y huella diferente. Se preserva el resultado previo |
| 400 / 403 | Solicitud o identidad inválida / origen no permitido |
| 500 | Fallo global o técnico individual. Mensaje genérico, sin revelar la excepción |

Los códigos posibles de `resultado.codigo` son FORMATO, AMBITO, SIN_REGLA, FECHA, PERIODO, DOCUMENTO, RUC, TERCERO, IMPORTES y MOTOR_CONTABLE. Para 400, 403, 409 y 500 la API comunica `ok=false` y `error`.

El lote responde 200 al completar el recorrido con `resumen` y `resultados`. Cada fila distingue REGISTRADA, RECHAZADA, CONFLICTO y ERROR_TECNICO. Los dos últimos hacen que `ok` sea falso. Un fallo individual permite continuar. El GET refleja lo persistido y puede devolver menos de ocho filas tras un fallo técnico.

### Transformación y control contable

| Módulo / operación | Debe | Haber |
| --- | --- | --- |
| VENTAS / VENTA_CREDITO | 1212 total | 4011 IGV, 7012 base |
| COMPRAS / COMPRA_MERCADERIA | 6011 base, 4011 IGV, 2011 base | 4212 total, 6111 base |
| TESORERIA / COBRO_BANCARIO | 1041 total | 1212 total |
| COMPRAS / COMPRA_SERVICIO | 6361 base, 4011 IGV, 9411 base | 4212 total, 7911 base |

La base gravada resulta de dividir el total entre 1,18 y redondear con Decimal y ROUND_HALF_UP a centavos. El cobro exige IGV cero. El motor comprueba calendario, cuentas del catálogo, importes finitos, un único lado positivo por línea y totales iguales. Un registro manual puede abrir un mes nuevo por API. La interfaz trabaja en junio.

## SQLite e integridad

El [esquema](../database/schema.sql) se aplica al arrancar. Cada conexión activa claves foráneas. En una base nueva se cargan junio, 22 cuentas y cinco asientos. La carga de asientos iniciales ocurre en una transacción y se omite si ya hay asientos u operaciones.

| Tabla | Identidad, referencias y controles |
| --- | --- |
| `periodos_contables` | PK periodo, estado abierto o cerrado y datos de cierre |
| `cuentas_pcge` | PK codigo, clase y denominación |
| `asientos_cabecera` | PK cuo, FK periodo, estado REGISTRADO, EXTORNADO o EXTORNO. cuo_referencia es referencia lógica |
| `asientos_detalle` | PK id, FK cuo con borrado en cascada en el esquema, FK cuenta_pcge. CHECK de lados y signo |
| `auditoria_transacciones` | PK id, acción, usuario declarado, fecha, detalle y referencia lógica a CUO o período |
| `operaciones_origen` | PK id. Identidad compuesta única, JSON canónico, huella de 64 caracteres y FK cuo única. Solo REGISTRADA tiene CUO |
| `errores_procesamiento` | PK y FK operacion_id. Guarda código y descripción del rechazo |

1. Se ordenan las claves JSON y se calcula SHA-256 sobre la serialización compacta. El CUO ERP utiliza el prefijo `ERP-` y los primeros veinte caracteres hexadecimales en mayúsculas.
2. `BEGIN IMMEDIATE` reserva la escritura antes de consultar la identidad. Una huella idéntica recupera el resultado, incluso si el asiento fue extornado o el período cambió. Una identidad distinta para un mismo documento requiere controles adicionales.
3. Un SAVEPOINT rodea la transformación y el registro. El éxito confirma cabecera, detalle, auditoría y origen juntos. El rechazo revierte el asiento y confirma origen y error. El fallo técnico revierte toda la operación. Una colisión de CUO se trata como fallo técnico.
4. Los extornos conservan el asiento original y generan otro con importes invertidos. Las glosas históricas normalizadas se identifican en pantalla y exportaciones. La API conserva `glosa` y `razon_social` originales y proporciona campos de presentación para etiquetas históricas reconocidas.

## Límites de integración

SQLite serializa escritores y puede agotar el tiempo de espera. Los importes REAL y las sumas SQL tienen precisión binaria limitada pese a la validación decimal. Antes de ampliar el uso se deben acordar reglas con Finanzas, política de reproceso y conciliación, responsables y versiones del contrato, credenciales de emisores, aislamiento por empresa y pruebas conjuntas. La [propuesta arquitectónica histórica](arquitectura/arquitectura-propuesta.pdf) y el [diccionario del equipo](diccionario-datos/diccionario-propuesta.xlsx) documentan antecedentes. La base institucional y su adaptación siguen pendientes de confirmación.
