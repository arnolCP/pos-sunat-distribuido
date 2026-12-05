from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any
from xml.sax.saxutils import escape

import httpx

DEFAULT_SUNAT_URL = "http://127.0.0.1:8001/sunat/v1/recepcion-boleta"
BACKOFF_DELAYS = (0.5, 1.0, 2.0)
MAX_RETRIES = 3


@dataclass
class AdaptadorSunatResult:
    estado: str
    cdr_codigo: str
    cdr_mensaje: str
    intentos_envio: int
    cdr_hash: str = ""
    ya_informado: bool = False


def construir_xml_ubl(boleta: dict[str, Any]) -> str:
    numero = escape(str(boleta.get("numero_comprobante", "")))
    moneda = escape(str(boleta.get("moneda", "PEN")))
    doc_tipo = escape(str(boleta.get("cliente_tipo_doc", "DNI")))
    doc_num = escape(str(boleta.get("cliente_num_doc", "")))
    nombre = escape(str(boleta.get("cliente_nombre", "")))
    subtotal = float(boleta.get("subtotal", 0.0))
    igv = float(boleta.get("igv", 0.0))
    total = float(boleta.get("total", 0.0))

    items_xml = []
    for idx, item in enumerate(boleta.get("items", []), start=1):
        sku = escape(str(item.get("sku", "")))
        desc = escape(str(item.get("descripcion", "")))
        cant = int(item.get("cantidad", 1))
        pu = float(item.get("precio_unitario", 0.0))
        importe = round(cant * pu, 2)
        items_xml.append(
            f"    <cac:InvoiceLine><cbc:ID>{idx}</cbc:ID>"
            f"<cbc:InvoicedQuantity unitCode='NIU'>{cant}</cbc:InvoicedQuantity>"
            f"<cbc:LineExtensionAmount currencyID='{moneda}'>{importe:.2f}</cbc:LineExtensionAmount>"
            f"<cac:Item><cbc:Description>{desc}</cbc:Description>"
            f"<cac:SellersItemIdentification><cbc:ID>{sku}</cbc:ID></cac:SellersItemIdentification></cac:Item>"
            f"<cac:Price><cbc:PriceAmount currencyID='{moneda}'>{pu:.2f}</cbc:PriceAmount></cac:Price></cac:InvoiceLine>"
        )

    return (
        "<Invoice xmlns='urn:oasis:names:specification:ubl:schema:xsd:Invoice-2'>"
        f"<cbc:ID>{numero}</cbc:ID>"
        f"<cbc:DocumentCurrencyCode>{moneda}</cbc:DocumentCurrencyCode>"
        "<cac:AccountingCustomerParty><cac:Party><cac:PartyIdentification>"
        f"<cbc:ID schemeID='{doc_tipo}'>{doc_num}</cbc:ID>"
        "</cac:PartyIdentification><cac:PartyLegalEntity>"
        f"<cbc:RegistrationName>{nombre}</cbc:RegistrationName>"
        "</cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>"
        "<cac:TaxTotal>"
        f"<cbc:TaxAmount currencyID='{moneda}'>{igv:.2f}</cbc:TaxAmount>"
        "</cac:TaxTotal>"
        "<cac:LegalMonetaryTotal>"
        f"<cbc:LineExtensionAmount currencyID='{moneda}'>{subtotal:.2f}</cbc:LineExtensionAmount>"
        f"<cbc:PayableAmount currencyID='{moneda}'>{total:.2f}</cbc:PayableAmount>"
        "</cac:LegalMonetaryTotal>"
        + "".join(items_xml)
        + "</Invoice>"
    )


def enviar_boleta_a_sunat(
    boleta: dict[str, Any],
    correlation_id: str,
    sunat_url: str = DEFAULT_SUNAT_URL,
    attempt_timeout: float = 1.5,
) -> AdaptadorSunatResult:
    payload = {
        "numero_comprobante": boleta["numero_comprobante"],
        "cliente_tipo_doc": boleta.get("cliente_tipo_doc", "DNI"),
        "cliente_num_doc": boleta["cliente_num_doc"],
        "cliente_nombre": boleta["cliente_nombre"],
        "moneda": boleta.get("moneda", "PEN"),
        "subtotal": round(float(boleta["subtotal"]), 2),
        "igv": round(float(boleta["igv"]), 2),
        "total": round(float(boleta["total"]), 2),
        "xml_ubl": construir_xml_ubl(boleta),
    }
    headers = {"X-Correlation-ID": correlation_id}

    intentos = 0
    ultimo_error = "Sin respuesta de SUNAT/OSE."

    with httpx.Client(timeout=attempt_timeout) as client:
        while True:
            intentos += 1
            try:
                response = client.post(sunat_url, json=payload, headers=headers)

                if response.status_code == 200:
                    data = response.json()
                    return AdaptadorSunatResult(
                        estado="ACEPTADA",
                        cdr_codigo=data.get("cdr_codigo", "CDR-SUNAT-2026-0000"),
                        cdr_mensaje=data.get("cdr_mensaje", "Aceptada por SUNAT."),
                        intentos_envio=intentos,
                        cdr_hash=data.get("cdr_hash", ""),
                        ya_informado=bool(data.get("ya_informado", False)),
                    )

                if response.status_code == 422:
                    data = response.json() if response.content else {}
                    mensaje = data.get("mensaje", "Comprobante reobservado por SUNAT (HTTP 422).")
                    return AdaptadorSunatResult(
                        estado="REOBSERVADA",
                        cdr_codigo="",
                        cdr_mensaje=mensaje,
                        intentos_envio=intentos,
                    )

                if response.status_code == 503:
                    ultimo_error = f"HTTP 503 recibido de SUNAT en intento {intentos}."
                else:
                    ultimo_error = f"HTTP {response.status_code} inesperado de SUNAT en intento {intentos}."

            except httpx.TimeoutException:
                ultimo_error = f"Timeout ({attempt_timeout}s) esperando respuesta de SUNAT en intento {intentos}."
            except httpx.HTTPError as exc:
                ultimo_error = f"Error de red hacia SUNAT en intento {intentos}: {exc}"

            retry_index = intentos - 1
            if retry_index < MAX_RETRIES:
                espera = BACKOFF_DELAYS[retry_index]
                print(
                    f"[AdaptadorSUNAT][{correlation_id}] {ultimo_error} "
                    f"Reintentando en {espera}s ({intentos}/{MAX_RETRIES})..."
                )
                time.sleep(espera)
            else:
                print(
                    f"[AdaptadorSUNAT][{correlation_id}] Se agotaron los {MAX_RETRIES} reintentos. "
                    f"Marcando ERROR_TEMPORAL: {ultimo_error}"
                )
                return AdaptadorSunatResult(
                    estado="ERROR_TEMPORAL",
                    cdr_codigo="",
                    cdr_mensaje=ultimo_error,
                    intentos_envio=intentos,
                )