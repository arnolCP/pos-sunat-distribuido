from dataclasses import asdict, is_dataclass
import hashlib
import json
from typing import Any, Dict, List, Tuple

from facturacion_grpc.database import (
    actualizar_estado_boleta,
    crear_boleta_pendiente,
    obtener_boleta_por_idempotency_key,
    obtener_boleta_por_numero,
    obtener_items_boleta,
)

# Importa el adaptador real del Integrante 3 si ya existe; de lo contrario usa stub local
try:
    from facturacion_grpc.adaptador_sunat import enviar_boleta_a_sunat
except ImportError:
    def enviar_boleta_a_sunat(boleta: Dict[str, Any], correlation_id: str) -> Dict[str, Any]:
        numero = boleta["numero_comprobante"]
        return {
            "estado": "ACEPTADA",
            "cdr_codigo": f"CDR-SUNAT-2026-{numero.split('-')[-1]}",
            "cdr_mensaje": f"La Boleta {numero} ha sido aceptada por SUNAT (stub local).",
            "intentos_envio": boleta.get("intentos_envio", 0) + 1,
        }


class ConflictoIdempotenciaError(Exception):
    """Se lanza cuando una Idempotency-Key ya existe pero con un payload distinto."""


class EstadoTerminalError(Exception):
    """Se lanza cuando se intenta reenviar una boleta ya ACEPTADA o REOBSERVADA."""


class BoletaNoEncontradaError(Exception):
    """Se lanza cuando el número de boleta no existe en SQLite."""


def calcular_totales_igv(items: List[Dict[str, Any]]) -> Tuple[float, float, float]:
    total = round(
        sum(int(item["cantidad"]) * float(item["precio_unitario"]) for item in items),
        2,
    )
    subtotal = round(total / 1.18, 2)
    igv = round(total - subtotal, 2)
    return subtotal, igv, total


def calcular_payload_hash(
    cliente_tipo_doc: str,
    cliente_num_doc: str,
    cliente_nombre: str,
    moneda: str,
    items: List[Dict[str, Any]],
) -> str:
    items_normalizados = [
        {
            "sku": str(i["sku"]).strip(),
            "descripcion": str(i["descripcion"]).strip(),
            "cantidad": int(i["cantidad"]),
            "precio_unitario": round(float(i["precio_unitario"]), 2),
        }
        for i in items
    ]
    estructura = {
        "cliente_tipo_doc": cliente_tipo_doc.strip().upper(),
        "cliente_num_doc": cliente_num_doc.strip(),
        "cliente_nombre": cliente_nombre.strip(),
        "moneda": moneda.strip().upper(),
        "items": items_normalizados,
    }
    canonico = json.dumps(estructura, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def _despachar_hacia_sunat(
    boleta: Dict[str, Any],
    items: List[Dict[str, Any]],
    correlation_id: str,
) -> Dict[str, Any]:
    numero = boleta["numero_comprobante"]
    intentos_previos = int(boleta.get("intentos_envio", 0))

    # Transición explícita a ENVIANDO antes de invocar al adaptador externo
    boleta_enviando = actualizar_estado_boleta(
        numero_comprobante=numero,
        nuevo_estado="ENVIANDO",
        correlation_id=correlation_id,
    )

    payload_canonico = {
        "numero_comprobante": numero,
        "idempotency_key": boleta_enviando["idempotency_key"],
        "correlation_id": correlation_id,
        "cliente_tipo_doc": boleta_enviando["cliente_tipo_doc"],
        "cliente_num_doc": boleta_enviando["cliente_num_doc"],
        "cliente_nombre": boleta_enviando["cliente_nombre"],
        "moneda": boleta_enviando["moneda"],
        "subtotal": boleta_enviando["subtotal"],
        "igv": boleta_enviando["igv"],
        "total": boleta_enviando["total"],
        "intentos_previos": intentos_previos,
        "items": items,
    }

    resultado = enviar_boleta_a_sunat(payload_canonico, correlation_id)
    if is_dataclass(resultado):
        resultado = asdict(resultado)

    estado_final = resultado.get("estado", "ERROR_TEMPORAL")
    if estado_final not in {"ACEPTADA", "REOBSERVADA", "ERROR_TEMPORAL"}:
        estado_final = "ERROR_TEMPORAL"

    intentos_reportados = resultado.get("intentos_envio")
    if intentos_reportados is not None:
        total_intentos = (
            int(intentos_reportados)
            if int(intentos_reportados) > intentos_previos
            else intentos_previos + int(intentos_reportados)
        )
    else:
        total_intentos = intentos_previos + 1

    return actualizar_estado_boleta(
        numero_comprobante=numero,
        nuevo_estado=estado_final,
        correlation_id=correlation_id,
        cdr_codigo=resultado.get("cdr_codigo", ""),
        cdr_mensaje=resultado.get("cdr_mensaje", ""),
        intentos_envio=total_intentos,
    )


def procesar_emision_boleta(
    idempotency_key: str,
    correlation_id: str,
    cliente_tipo_doc: str,
    cliente_num_doc: str,
    cliente_nombre: str,
    moneda: str,
    items: List[Dict[str, Any]],
) -> Tuple[Dict[str, Any], bool]:
    """
    Aplica la regla de idempotencia transaccional y retorna (registro_boleta, duplicado_evitado).
    """
    payload_hash = calcular_payload_hash(
        cliente_tipo_doc, cliente_num_doc, cliente_nombre, moneda, items
    )

    existente = obtener_boleta_por_idempotency_key(idempotency_key)

    if existente is not None:
        # Caso B: Misma clave pero distinto payload/monto -> Conflicto 409 / ALREADY_EXISTS
        if existente["payload_hash"] != payload_hash:
            raise ConflictoIdempotenciaError(
                f"La Idempotency-Key '{idempotency_key}' ya fue usada con un payload diferente."
            )

        # Caso C: Ya está ACEPTADA -> Retornar inmediatamente sin volver a llamar a SUNAT
        if existente["estado"] == "ACEPTADA":
            return existente, True

        # Caso D: Quedó en PENDIENTE o ERROR_TEMPORAL -> Reutilizar el MISMO correlativo y reintentar
        if existente["estado"] in {"PENDIENTE", "ERROR_TEMPORAL", "ENVIANDO"}:
            items_guardados = obtener_items_boleta(existente["id"])
            actualizada = _despachar_hacia_sunat(existente, items_guardados, correlation_id)
            return actualizada, True

        # Si fue REOBSERVADA con exactamente el mismo payload, devolver el estado sin duplicar
        return existente, True

    # Caso A: Primera vez que llega esta Idempotency-Key
    subtotal, igv, total = calcular_totales_igv(items)
    nueva_boleta = crear_boleta_pendiente(
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
        cliente_tipo_doc=cliente_tipo_doc.strip().upper(),
        cliente_num_doc=cliente_num_doc.strip(),
        cliente_nombre=cliente_nombre.strip(),
        moneda=moneda.strip().upper(),
        subtotal=subtotal,
        igv=igv,
        total=total,
        correlation_id=correlation_id,
        items=items,
    )

    # Si otra petición concurrente ganó la carrera dentro del Lock con payload distinto
    if nueva_boleta["payload_hash"] != payload_hash:
        raise ConflictoIdempotenciaError(
            f"La Idempotency-Key '{idempotency_key}' ya fue usada con un payload diferente."
        )

    if nueva_boleta["estado"] == "ACEPTADA":
        return nueva_boleta, True

    finalizada = _despachar_hacia_sunat(nueva_boleta, items, correlation_id)
    return finalizada, False


def procesar_reintento_manual(
    numero_comprobante: str,
    correlation_id: str,
) -> Dict[str, Any]:
    boleta = obtener_boleta_por_numero(numero_comprobante)
    if not boleta:
        raise BoletaNoEncontradaError(f"No existe la boleta {numero_comprobante}.")

    if boleta["estado"] in {"ACEPTADA", "REOBSERVADA"}:
        raise EstadoTerminalError(
            f"La boleta {numero_comprobante} ya se encuentra en estado terminal {boleta['estado']}."
        )

    items = obtener_items_boleta(boleta["id"])
    return _despachar_hacia_sunat(boleta, items, correlation_id)
