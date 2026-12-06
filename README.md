# Ecosistema de Integración Distribuida — POS + Facturación Electrónica SUNAT

Prototipo distribuido 100% local (Opción A — Curso de Sistemas Distribuidos) que integra un **Punto de Venta (POS)** con un **Core de Facturación Electrónica** y un **Simulador SUNAT/OSE con Modo Caos**.

Demuestra separación real de procesos sin memoria compartida, frontera pública **REST/JSON (FastAPI)**, comunicación interna tipada **gRPC (Protobuf sobre HTTP/2)**, persistencia idempotente en **SQLite**, *timeouts* estrictos, reintentos con *Exponential Backoff* y trazabilidad de extremo a extremo (`X-Correlation-ID`).

---

## Arquitectura del Sistema

![Diagrama de Arquitectura Distribuida](docs/diagrama_arquitectura.png)

| Servicio | Carpeta | Puerto / Dirección | Responsable | Rol principal |
| :--- | :--- | :--- | :--- | :--- |
| **Cliente POS Web** | `pos_client/` | `http://127.0.0.1:3000` | Integrante 4 | Caja POS, generación de `Idempotency-Key`, pruebas de conflicto y panel Modo Caos |
| **Ventas API (Gateway)** | `ventas_api/` | `http://127.0.0.1:8000` | Integrante 1 | API REST FastAPI, CORS, middleware `X-Correlation-ID`, cliente gRPC (`timeout=3.5s`) |
| **Core Facturación gRPC** | `facturacion_grpc/` y `contratos/` | `localhost:50051` | Integrante 2 | Contrato `.proto`, cálculo IGV 18%, correlativo `B001-XXXXXX`, SQLite e idempotencia SHA-256 |
| **Mock SUNAT / OSE + Adaptador** | `sunat_mock/` y `facturacion_grpc/adaptador_sunat.py` | `http://127.0.0.1:8001` | Integrante 3 | Construcción XML UBL 2.1, *Retry + Exponential Backoff* (`0.5s / 1.0s / 2.0s`), emisión de CDR y Modo Caos |
| **Integración, QA & DevOps** | `scripts/`, `tests/`, `docs/` | Local | Integrante 5 | Automatización PowerShell, suite `pytest` (9 pruebas), colección Postman y diagramas |

---

## Flujo de Fallos Distribuidos e Idempotencia

![Diagrama de Secuencia de Fallos e Idempotencia](docs/diagrama_secuencia_fallos.png)

---

## Requisitos e Instalación (Windows PowerShell)

1. Clonar el repositorio y entrar a la carpeta:
```powershell
git clone https://github.com/arnolCP/pos-sunat-distribuido.git
cd pos-sunat-distribuido
```

2. Crear y activar el entorno virtual e instalar dependencias:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(Si PowerShell bloquea scripts locales, ejecutar primero: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`).*

---

## Ejecución del Ecosistema (1 comando)

Para levantar los **4 servicios en procesos independientes** con orden garantizado:

```powershell
.\scripts\iniciar_todo.ps1
```

Se abrirán 4 ventanas etiquetadas:
1. **Mock SUNAT/OSE:** `http://127.0.0.1:8001/docs`
2. **Core Facturación gRPC:** `localhost:50051`
3. **Ventas API (Swagger UI):** `http://127.0.0.1:8000/docs`
4. **Cliente POS Web:** `http://127.0.0.1:3000` *(abrir siempre con `127.0.0.1:3000` para coincidir con CORS)*

*(Si se modifica `contratos/facturacion.proto`, recompilar stubs con `.\scripts\compilar_proto.ps1`).*

---

## Contratos y Endpoints Principales

### Ventas API REST (`http://127.0.0.1:8000`)
| Método | Ruta | Cabeceras clave | Códigos esperados | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health` | — | `200` | Verifica salud del gateway y conectividad con gRPC `:50051` |
| `POST` | `/api/v1/boletas` | `Idempotency-Key` *(obligatoria)*, `X-Correlation-ID` | `201`, `200`, `400`, `409`, `422`, `503`, `504` | Emite boleta nueva (`201`) o devuelve la existente sin duplicar (`200`) |
| `GET` | `/api/v1/boletas` | — | `200` | Lista las últimas boletas persistidas en SQLite |
| `GET` | `/api/v1/boletas/{numero}` | — | `200`, `404` | Consulta el estado y CDR de una boleta (`B001-XXXXXX`) |
| `POST` | `/api/v1/boletas/{numero}/reintentar` | `X-Correlation-ID` | `200`, `404`, `409` | Reintenta envío hacia SUNAT en boletas en `ERROR_TEMPORAL` o `PENDIENTE` |

### Mock SUNAT / OSE (`http://127.0.0.1:8001`)
* `GET /chaos/estado`: devuelve el modo de caos actual y contador de CDR emitidos.
* `POST /chaos/configurar`: configura el comportamiento de SUNAT:
```json
{ "mode": "normal | slow | error_503 | always_503 | reject_422", "delay_seconds": 5.0, "fail_503_attempts": 2 }
```
* `POST /sunat/v1/recepcion-boleta`: recibe XML UBL 2.1 y retorna CDR firmado (`200`), error transitorio (`503`) o rechazo tributario (`422`).

---

## Pruebas Automatizadas (Pytest) y Colección Postman

Con los 4 servicios activos (`.\scripts\iniciar_todo.ps1`), ejecutar la suite automatizada:

```powershell
python -m pytest -v tests/
```

**Cobertura verificada (9/9 pruebas en verde):**
* `tests/test_happy_path.py`: `/health`, emisión normal `201` (subtotal, IGV 18%, total y CDR), consulta `GET`, `404` inexistente y validaciones `400`/`422`.
* `tests/test_idempotency.py`: reintento con la misma `Idempotency-Key` (`200`, mismo correlativo, `duplicado_evitado: true`) y mutación de monto con la misma clave (`409 Conflict`).
* `tests/test_chaos_failures.py`: latencia alta `slow 5s` (`504 Gateway Timeout`) + recuperación idempotente, fallo transitorio `error_503` (2 fallos recuperados en intento 3 con *backoff*) y rechazo tributario `422` (`REOBSERVADA`).

**Colección Postman:** importar `docs/coleccion_postman.json` desde Postman (*Import*) para ejecutar los 4 grupos de pruebas con aserciones automáticas.

---

## Guion de Demostración en Vivo (5 Escenarios)

Abrir `http://127.0.0.1:3000` y ejecutar en orden:
1. **Camino feliz (`Normal`):** Agregar productos y emitir boleta → `HTTP 201`, estado `ACEPTADA`, CDR generado.
2. **Idempotencia y conflicto:** Presionar *Reintentar última petición* → `HTTP 200` (`duplicado evitado`, mismo correlativo); presionar *Misma key con monto distinto* → `HTTP 409 CONFLICT`.
3. **Latencia alta y recuperación sin duplicados:** Activar `Lento 5 s` y emitir → `HTTP 504` a los `3.5 s`; volver a `Normal` y presionar *Reintentar última petición* → `HTTP 200` recuperando el mismo correlativo.
4. **Recuperación automática con Exponential Backoff:** Activar `503 temporal (2 fallos)` y emitir → tarda `~1.5 s` y devuelve `HTTP 201` en `ACEPTADA` con `INTENTOS = 3`.
5. **Caída del servicio interno gRPC:** Detener la ventana `:50051` con `Ctrl + C` y emitir desde el POS → el gateway `:8000` sigue activo y responde `HTTP 503 SERVICE_UNAVAILABLE` controlado.

---

## Flujo Git Utilizado

* Ramas `feature/*` separadas por módulo e integradas a `develop` mediante Pull Requests.
* Integración validada con `pytest` (9/9) y pruebas en vivo antes de consolidar la entrega final en `main`.
