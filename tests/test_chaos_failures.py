import uuid
import httpx
from tests.conftest import (
    VENTAS_URL,
    configurar_caos_sunat,
    crear_payload_boleta,
    headers_venta,
)


def test_timeout_latencia_alta_y_recuperacion_idempotente():
    key = str(uuid.uuid4())
    payload = crear_payload_boleta()

    configurar_caos_sunat("slow", delay_segundos=5.0)
    r_timeout = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=payload,
        headers=headers_venta(idempotency_key=key),
        timeout=10.0,
    )
    assert r_timeout.status_code == 504, r_timeout.text

    configurar_caos_sunat("normal")
    r_retry = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=payload,
        headers=headers_venta(idempotency_key=key),
        timeout=10.0,
    )
    assert r_retry.status_code in (200, 201), r_retry.text
    data = r_retry.json()
    assert data["estado"] == "ACEPTADA"
    assert data["numero_comprobante"].startswith("B001-")


def test_error_503_transitorio_se_recupera_con_backoff():
    configurar_caos_sunat("error_503", fallos_antes_exito=2)

    resp = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(),
        headers=headers_venta(),
        timeout=15.0,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["estado"] == "ACEPTADA"
    assert data["intentos_envio"] >= 3


def test_rechazo_tributario_422_pasa_a_reobservada():
    configurar_caos_sunat("reject_422")

    resp = httpx.post(
        f"{VENTAS_URL}/api/v1/boletas",
        json=crear_payload_boleta(),
        headers=headers_venta(),
        timeout=10.0,
    )
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    assert data["estado"] == "REOBSERVADA"