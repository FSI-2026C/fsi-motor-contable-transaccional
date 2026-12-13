# Motor Contable Transaccional

**FSI-2026C · Tribu Financiera · COMERCIAL ANDINA S.A.C.**

Esta entrega académica convierte operaciones económicas en asientos de partida doble y permite seguir cada registro desde su origen hasta los libros contables. Opera en una sesión local, con una empresa, moneda PEN y la interfaz centrada en junio de 2026.

## Instalación y arranque

Parta de la raíz de una copia de este repositorio. Se requiere Python 3.12 con SQLite y venv, un navegador actual, permiso de escritura en `database/` y el puerto local 8080 disponible. El servidor y la interfaz funcionan con la biblioteca estándar de Python y los archivos del repositorio. Las herramientas de pruebas se instalan por separado.

**Linux**

```bash
python3.12 -m venv .venv
.venv/bin/python -c "import sqlite3; print(sqlite3.sqlite_version)"
.venv/bin/python backend/app.py
```

**Windows · PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -c "import sqlite3; print(sqlite3.sqlite_version)"
.\.venv\Scripts\python.exe backend\app.py
```

En siguientes arranques basta el último comando. Windows también incluye `iniciar_sistema.bat`. Abra [el Libro Diario](http://127.0.0.1:8080/index.html) y mantenga la terminal abierta. Para detener el servicio use Ctrl+C.

## Qué se puede verificar

- **Contabilidad.** Registro manual con plantillas PCGE, control de período, comprobantes, extornos, Diario, Mayor, auditoría y exportaciones CSV y PLE 5.1.
- **Integración ERP.** En [Integración ERP](http://127.0.0.1:8080/index.html?view=5), seleccione **Procesar operaciones ERP**. Los ocho casos son datos de prueba de validación funcional. El backend construye las líneas y asigna el CUO. Registra rechazos con sus causas.
- **Integridad.** Con una base recién inicializada y junio abierto hay cinco asientos iniciales. El primer lote añade cuatro asientos y registra cuatro rechazos. Repetirlo recupera ocho resultados sin agregar asientos. Un cambio de contenido bajo la misma identidad genera conflicto.
- **API local.** `POST /api/v1/eventos-contables/` recibe una operación, `POST /api/erp/operaciones/procesar` procesa el lote y `GET /api/erp/operaciones/resultados` consulta sus resultados.

## Arquitectura y organización

| Ruta | Función |
| --- | --- |
| `backend/` | Servidor HTTP Python, reglas, servicio transaccional y motor |
| `frontend/` | HTML, CSS y JavaScript servidos desde el mismo origen |
| `database/` | Esquema y archivo persistente local `finanzas_sunat.db`, excluido de Git |
| `integracion/` | Operaciones de prueba con identidad estable |
| `tests/` y `.github/workflows/` | Pruebas aisladas y controles de GitHub Actions |
| `docs/` | Manuales, arquitectura implementada y antecedentes del equipo |

El entorno verificado usa Python 3.12.3 y SQLite 3.45.1. Git y GitHub gestionan los cambios. Pytest y Playwright verifican el motor, la API y Chromium. Ruff, Bandit y Node.js comprueban el código. El umbral de cobertura del backend es 75 %.

- [Arquitectura, API y base de datos](docs/arquitectura-implementada.md)
- [Manual de usuario](docs/manual-de-usuario.md)
- [Manual DevOps y validación de la entrega](docs/manual-devops.md)

## Equipo y responsabilidades

| Integrante | Rol |
| :--- | :--- |
| LAYME SALAS, RODRIGO FABRICIO | Scrum Master |
| NAGIN JAZMIN, CARFER CARPIO | Product Owner |
| ARAGON CARPIO, FREDY JOSÉ | Backend |
| CONDORI IDME, RAÚL WILFREDO | Frontend |
| CALLO CCAGIAVILCA, KEVIN JOEL | QA / Pruebas |
| CARLOS CCAMAQQUE, WILSON FREDDY | Arquitectura |
| DEL CASTILLO MONTOYA, CHRISTOPHER BRAD | DevOps |
| SARMIENTO TICO, LIMBERG | Patrones de diseño |

## Alcance, seguridad y evolución

El servicio se restringe a localhost y a un equipo de confianza. El arranque reutiliza la base existente. Resguarde el archivo con el servidor detenido. Los datos de prueba quedan registrados y la restauración destructiva está deshabilitada.

La entrega no acredita conexiones activas con Compras, Ventas o Tesorería, certificación tributaria ni aptitud para exposición pública. Quedan pendientes la validación de Finanzas, la confirmación de la base institucional, el aislamiento multiempresa, las políticas de corrección y reproceso y la evolución de la precisión monetaria y de la seguridad. Los [acuerdos tecnológicos históricos](docs/stack-tecnologico.md) se conservan sin atribuir una aprobación institucional al entorno de esta entrega.
