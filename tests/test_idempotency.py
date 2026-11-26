import uuid
import httpx
from tests.conftest import VENTAS_URL, crear_payload_boleta, headers_venta


def test_reintento_misma_idempotency_key_no_duplica():
    key = str(uuid.uuid4())
    payload = crear_payload_boleta()

    r1 = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=payload,
        headers=headers_venta(idempotency_key=key),
        timeout=10.0,
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["duplicado_evitado"] is False

    r2 = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=payload,
        headers=headers_venta(idempotency_key=key),
        timeout=10.0,
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["duplicado_evitado"] is True
    assert d2["numero_comprobante"] == d1["numero_comprobante"]
    assert d2["cdr_codigo"] == d1["cdr_codigo"]


def test_misma_key_con_monto_distinto_retorna_409():
    key = str(uuid.uuid4())

    r1 = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(precio_laptop=1250.00),
        headers=headers_venta(idempotency_key=key),
        timeout=10.0,
    )
    assert r1.status_code == 201, r1.text

    r2 = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(precio_laptop=999.00),
        headers=headers_venta(idempotency_key=key),
        timeout=10.0,
    )
    assert r2.status_code == 409, r2.text