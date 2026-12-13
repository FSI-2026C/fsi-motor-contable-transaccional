# Manual DevOps

## Entorno reproducible

Use la [instalación de la raíz](../README.md#instalación-y-arranque). La aplicación solo requiere Python con SQLite. Para QA, active el entorno con `source .venv/bin/activate` en Linux o `.\.venv\Scripts\Activate.ps1` en PowerShell. Si la política de PowerShell impide la activación, use los ejecutables de `.venv\Scripts` directamente.

Con autorización para instalar herramientas, ejecute desde la raíz lo siguiente.

```bash
python -m pip install -r requirements-qa.txt
python -m pip check
python -m playwright install chromium
```

[requirements-qa.txt](../requirements-qa.txt) fija las versiones del entorno Linux verificado. Incluye pytest 9.2.0, pytest-cov 7.1.0, Playwright 1.66.0, Ruff 0.17.7 y Bandit 1.9.4. El navegador se descarga por separado. CI instala también las bibliotecas de sistema de Chromium. Se verificaron Git 2.43.0 y Node.js 24.15.0. Al actualizar herramientas valide la resolución en ambas versiones de Python de la matriz y revise los cambios de dependencias.

## Controles locales

```bash
python -m pytest tests -q --cov=backend --cov-report=term-missing --cov-fail-under=75
ruff check backend tests --select E,F,W --ignore E501,E402
bandit -r backend -ll
node --check frontend/static/js/pcge.js
node --check frontend/static/js/app.js
node --check frontend/static/js/erp.js
git diff --check
git status --short
```

Las suites crean bases temporales. HTTP y E2E inyectan el motor de prueba y usan puertos locales efímeros. No arranque el servicio habitual como requisito de pruebas. Para aislar una incidencia, use `python -m pytest tests/test_e2e_ui.py -v` o sustituya el archivo por el de la suite afectada. Las capturas quedan en `evidencias_e2e/` o en la ruta indicada por `E2E_DIR`.

| Suite en `tests/` | Cobertura funcional |
| --- | --- |
| `test_motor_contable.py` | Asientos, partida doble, extornos, períodos y PLE |
| `test_integracion_erp.py` | Transformación, identidad, atomicidad, fallos y concurrencia |
| `test_api_integracion.py` | HTTP, persistencia, reinicio, compatibilidad y seguridad |
| `test_rendimiento_y_reglas_sunat.py` | Centavos, rollback y 150 registros en menos de 10 segundos |
| `test_e2e_ui.py` | Chromium real, registro, lote, repetición, impresión, descargas y desconexión |

Referencia local de la entrega en Python 3.12.3 con base aislada, 51 pruebas sin navegador y 4 con Chromium, 23 subpruebas y 92,88 % de cobertura acumulada. La ejecución de GitHub Actions se verifica por separado para cada revisión.

## Integración continua

Los cuatro flujos están en [GitHub Actions](../.github/workflows/). La entrega usa integración continua sin despliegue automático.

| Archivo | Activación y controles |
| --- | --- |
| `ci-qa-motor-contable.yml` | Push o PR sobre develop/main y ejecución manual. Ruff, Bandit, todos los JS de la carpeta, archivos prohibidos, matriz 3.11 y 3.12 sin navegador, cobertura mínima 75 %, JUnit, HTML, XML y estructura PLE |
| `qa-e2e-navegador.yml` | Mismos eventos. Python 3.12 y Chromium. Ejecuta el archivo E2E completo. La ausencia de Playwright o del navegador provoca fallo. Publica capturas disponibles y JUnit |
| `pr-validacion-flujo.yml` | Apertura, edición, sincronización y reapertura de PR hacia develop/main. Valida prefijo del título, rama de origen hacia develop y descripción de al menos 25 caracteres |
| `qa-pruebas-regresion-programadas.yml` | Diario a las 03:00 UTC y ejecución manual. Python 3.12, regresión sin navegador, carga y JUnit |

Los trabajos limitan permisos a lectura de contenido cuando necesitan checkout. La validación del PR no solicita permisos. El checkout no conserva credenciales. Los artefactos generados se retienen 14 días. Revise los registros y los artefactos disponibles incluso ante fallos. Una ejecución programada depende de la versión del flujo en la rama predeterminada.

## Flujo de entrega

1. DevOps mantiene herramientas, controles, exclusiones y evidencias. Siga el [flujo del equipo](flujo-de-trabajo.md), la [Definition of Done](definition-of-done.md) y la [plantilla de PR](../.github/pull_request_template.md).
2. Parta de `develop` y use ramas `tipo/descripcion-sin-acentos`. Los tipos admitidos en ramas y commits son `feat`, `fix`, `test`, `chore` y `docs`. Cada commit agrupa un cambio coherente. Ejemplo de título `fix: valida importes antes de registrar el asiento`.
3. Antes de publicar revise también los archivos nuevos. Excluya bases y auxiliares SQLite, credenciales, .env, entornos, cachés, capturas, dependencias, informes de ejecución e instrucciones personales. El control por nombre de archivo no sustituye la revisión de contenido.
4. Tras autorización, publique solo la rama de trabajo y abra el PR hacia `develop`. Vincule el issue real, documente los contratos afectados y notifique las dependencias conforme al flujo. No haga push directo a develop o main.
5. Revise el SHA del PR, los dos resultados de matriz, el recuento E2E, las capturas y el PLE. Exija revisión independiente, validación QA y resolución de conversaciones. Solo después de la aprobación corresponden la integración por squash y la limpieza de rama acordadas.

## Operación segura y recuperación

Use una sesión individual en un equipo de confianza. Mantenga el enlace a loopback, los permisos de carpeta restringidos y los datos de prueba separados de información real. El servidor carece de autenticación fuerte, autorización por rol, TLS y límites por cliente. Los campos de usuario en auditoría no prueban identidad.

Ante fallo, detenga el servicio y conserve el archivo SQLite y sus auxiliares. Con el servidor detenido y sin escrituras pendientes, resguarde la base antes de actualizar. Valide `PRAGMA integrity_check` y `PRAGMA foreign_key_check` en una copia aislada. Compare CUO, operación, auditoría y totales con el último respaldo verificado. No sobrescriba el original. La recuperación desde respaldo requiere confirmar el punto de restauración con el responsable y conciliar movimientos posteriores. Si falla CI, identifique la primera etapa fallida, reproduzca el caso en una base temporal y repita el control tras corregir la causa.
