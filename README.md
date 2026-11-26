# Ecosistema de Integración Distribuida — POS + Facturación SUNAT

Prototipo distribuido local (Opción A) con frontera externa REST (FastAPI), comunicación interna binaria gRPC (Protobuf/HTTP2), persistencia idempotente en SQLite y simulador local SUNAT/OSE con Modo Caos.

## Arquitectura y Puertos Locales
- `pos_client/` — Cliente POS interactivo (`http://127.0.0.1:3000`) — Integrante 4
- `ventas_api/` — Servicio de Ventas REST + Cliente gRPC (`http://127.0.0.1:8000`) — Integrante 1
- `facturacion_grpc/` — Core de Facturación gRPC + SQLite (`localhost:50051`) — Integrante 2
- `sunat_mock/` — Simulador SUNAT/OSE + Modo Caos (`http://127.0.0.1:8001`) — Integrante 3
- `tests/`, `scripts/`, `docs/` — QA, automatización y documentación — Integrante 5

## Configuración Inicial (Windows PowerShell)
1. `python -m venv .venv`
2. `.\.venv\Scripts\Activate.ps1`
3. `pip install -r requirements.txt`