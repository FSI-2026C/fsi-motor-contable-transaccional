# Manual de usuario

**COMERCIAL ANDINA S.A.C. · Junio de 2026 · Soles (PEN)**

## Inicio y navegación

Después de la [instalación](../README.md#instalación-y-arranque), inicie el servidor desde la raíz con `.venv/bin/python backend/app.py` en Linux o `.\.venv\Scripts\python.exe backend\app.py` en Windows. Abra [el sistema](http://127.0.0.1:8080/index.html). Mantenga la terminal abierta. Al terminar, detenga el servidor con Ctrl+C. La base se conserva entre sesiones.

La barra superior muestra empresa, período y estado. Las cinco pestañas permiten consultar los libros, registrar, revisar la auditoría y procesar operaciones. Use datos de prueba. Los registros se guardan en la base del equipo.

## Procesar operaciones ERP

1. Verifique que junio figure **ABIERTO**. Si está cerrado, consulte al responsable antes de procesar. Un rechazo guardado por cierre se recupera aunque después se reabra el mes.
2. Entre en **Integración ERP**. La consulta inicial muestra los resultados ya guardados. Espere el indicador **Backend conectado**.
3. Pulse **Procesar operaciones ERP** una vez. El botón se bloquea mientras se procesan los ocho casos del archivo de validación.
4. Revise las columnas de estado, procesamiento y motivo. Pulse un CUO para consultar el asiento, sus cuentas y totales. Seleccione **Imprimir comprobante** para abrir el diálogo de impresión del navegador.
5. En **Libro Diario** localice la etiqueta ERP y el identificador del evento. Consulte **Libro Mayor** para comprobar el movimiento por cuenta.

| Casos | Qué verificar en una base inicial con junio abierto |
| --- | --- |
| EV-001 a EV-004 | Venta al crédito, compra de mercadería, cobro bancario y compra de servicios. Cuatro CUO distintos |
| EV-005 a EV-008 | Rechazos por RUC, importes, fecha inexistente y módulo de Logística sin regla. Sin CUO |
| Segunda ejecución | Ocho recuperados, cero nuevos. El Diario mantiene nueve asientos si no hubo otros movimientos |

**Contabilizados** incluye asientos nuevos y recuperados. **Recuperados** también incluye rechazos anteriores. No sume todos los indicadores. Los datos corresponden a pruebas funcionales de Compras, Ventas y Tesorería sin conexión directa a esos módulos.

## Registro manual y correcciones

1. En **Registrar Asiento**, seleccione el tipo de asiento. Indique el importe y recalcule la plantilla antes de editar las líneas.
2. Revise el CUO propuesto, la fecha de junio, el libro, el documento, el RUC de once dígitos, la razón social y una glosa de al menos ocho caracteres. Use un CUO libre. Los prefijos ERP- y EXT- se reservan para el servidor.
3. Compruebe las cuentas, los destinos de compra o gasto y el impuesto cuando corresponda. Cada línea tiene importe positivo en un solo lado. Debe y Haber deben coincidir.
4. Pulse **Grabar asiento en Libro Diario** y confirme el CUO en el Diario. Si recibe un error, revise los datos antes de reenviar.
5. Para corregir un asiento registrado en período abierto, use **Extornar**, consigne el motivo y confirme. El sistema conserva el original como EXTORNADO y registra un contra-asiento EXTORNO con los lados invertidos. Repetir el evento ERP original no crea un reemplazo.

## Consulta, informes y cierre

- **Libro Diario** permite buscar por CUO, documento, cuenta o glosa, filtrar por libro y alternar entre líneas y asientos agrupados. Los totales de tabla corresponden al filtro. Los indicadores superiores corresponden al período.
- **Libro Mayor** muestra Debe, Haber y naturaleza del saldo por cuenta. Ante una diferencia, quite los filtros del Diario y compare el mismo mes.
- **Exportar CSV / Excel** descarga el Diario completo del período en CSV UTF-8. **Exportar PLE (.txt)** genera el archivo 5.1 y registra la exportación. **Imprimir** envía la vista actual al diálogo del navegador.
- **Auditoría y Período** muestra las últimas acciones. Verifique el cuadre antes de cerrar junio. El cierre bloquea altas y extornos del mes. Reabra únicamente con autorización del responsable.

## Ante incidencias

| Situación | Acción |
| --- | --- |
| Sin conexión | Compruebe la terminal, el puerto 8080 y la URL HTTP. Recargue. Abrir el HTML como archivo no permite guardar. |
| Respuesta perdida | Consulte el Diario y los resultados antes de reintentar. El lote admite repetición con idéntico contenido. |
| Rechazo | Lea el motivo. La operación quedó registrada sin asiento. Coordine una corrección trazable antes de enviar otra identidad. |
| Conflicto | Compare el contenido con la operación original. Conserve la evidencia y comunique la discrepancia. |
| Fallo técnico | Compruebe disco, permisos y disponibilidad del servidor. Tras resolverlo, repita el lote. Los demás resultados permanecen guardados. |
