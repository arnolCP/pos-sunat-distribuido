import uuid
import httpx
import pytest

VENTAS_URL = "http://127.0.0.1:8000"
SUNAT_URL = "http://127.0.0.1:8001"


def crear_payload_boleta(
    dni: str = "71234567",
    nombre: str = "Carlos Mendoza Ruiz",
    precio_laptop: float = 1250.00,
):
    return {
        "cliente_tipo_doc": "DNI",
        "cliente_num_doc": dni,
        "cliente_nombre": nombre,
        "moneda": "PEN",
        "items": [
            {
                "sku": "PROD-101",
                "descripcion": "Laptop Gamer 15",
                "cantidad": 1,
                "precio_unitario": precio_laptop,
            },
            {
                "sku": "PROD-102",
                "descripcion": "Mouse Inalambrico",
                "cantidad": 2,
                "precio_unitario": 45.00,
            },
        ],
    }


def headers_venta(idempotency_key: str | None = None, correlation_id: str | None = None):
    return {
        "Idempotency-Key": idempotency_key or str(uuid.uuid4()),
        "X-Correlation-ID": correlation_id or f"TEST-{uuid.uuid4().hex[:8]}",
    }


def configurar_caos_sunat(modo: str, delay_segundos: float | None = None, fallos_antes_exito: int | None = None):
    payload: dict = {"mode": modo}
    if delay_segundos is not None:
        payload["delay_seconds"] = delay_segundos
    if fallos_antes_exito is not None:
        payload["fail_503_attempts"] = fallos_antes_exito
    resp = httpx.post(f"{SUNAT_URL}/chaos/configurar", json=payload, timeout=5.0)
    assert resp.status_code == 200, f"No se pudo configurar Modo Caos: {resp.text}"
    return resp.json()


@pytest.fixture(autouse=True)
def restablecer_sunat_normal():
    """Garantiza que cada test inicie y termine con SUNAT en modo normal."""
    try:
        configurar_caos_sunat("normal")
    except Exception:
        pass
    yield
    try:
        configurar_caos_sunat("normal")
    except Exception:
        pass