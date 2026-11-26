import httpx
from tests.conftest import VENTAS_URL, crear_payload_boleta, headers_venta


def test_health_ventas():
    resp = httpx.get(f"{VENTAS_URL}/health", timeout=5.0)
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("status") == "ok"


def test_emitir_boleta_camino_feliz():
    headers = headers_venta()
    resp = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(),
        headers=headers,
        timeout=10.0,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()

    assert data["numero_comprobante"].startswith("B001-")
    assert data["estado"] == "ACEPTADA"
    assert data["duplicado_evitado"] is False
    assert data["total"] == 1340.00
    assert data["subtotal"] == 1135.59
    assert data["igv"] == 204.41
    assert data["cdr_codigo"].startswith("CDR-")
    assert data["intentos_envio"] >= 1

    get_resp = httpx.get(
        f"{VENTAS_URL}/api/v1/boletas/{data['numero_comprobante']}",
        timeout=5.0,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["numero_comprobante"] == data["numero_comprobante"]


def test_boleta_inexistente_retorna_404():
    resp = httpx.get(f"{VENTAS_URL}/api/v1/boletas/B001-999999", timeout=5.0)
    assert resp.status_code == 404


def test_validaciones_sin_idempotency_key_y_datos_invalidos():
    resp_sin_key = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(),
        timeout=5.0,
    )
    assert resp_sin_key.status_code in (400, 422)

    resp_invalido = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(dni="123", precio_laptop=-10.0),
        headers=headers_venta(),
        timeout=5.0,
    )
    assert resp_invalido.status_code == 422