import logging
import sys
import uuid
from concurrent import futures
from pathlib import Path
from typing import Any, Dict

import grpc

# Asegura que tanto 'generated' como la raíz del repo estén en sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
GENERATED_DIR = ROOT_DIR / "generated"
for path_str in (str(ROOT_DIR), str(GENERATED_DIR)):
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

from generated import facturacion_pb2, facturacion_pb2_grpc
from facturacion_grpc.business_logic import (
    BoletaNoEncontradaError,
    ConflictoIdempotenciaError,
    EstadoTerminalError,
    procesar_emision_boleta,
    procesar_reintento_manual,
)
from facturacion_grpc.database import (
    init_db,
    listar_boletas,
    obtener_boleta_por_numero,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("facturacion-grpc")

MAPA_ESTADOS_PROTO = {
    "PENDIENTE": facturacion_pb2.PENDIENTE,
    "ENVIANDO": facturacion_pb2.ENVIANDO,
    "ACEPTADA": facturacion_pb2.ACEPTADA,
    "REOBSERVADA": facturacion_pb2.REOBSERVADA,
    "ERROR_TEMPORAL": facturacion_pb2.ERROR_TEMPORAL,
}


def _dict_a_response(
    registro: Dict[str, Any],
    duplicado_evitado: bool = False,
    correlation_id_override: str = "",
) -> facturacion_pb2.EmitirBoletaResponse:
    estado_enum = MAPA_ESTADOS_PROTO.get(
        registro.get("estado", ""),
        facturacion_pb2.ESTADO_DESCONOCIDO,
    )
    corr = correlation_id_override or registro.get("correlation_id", "")
    return facturacion_pb2.EmitirBoletaResponse(
        correlation_id=corr,
        idempotency_key=registro["idempotency_key"],
        numero_comprobante=registro["numero_comprobante"],
        estado=estado_enum,
        duplicado_evitado=duplicado_evitado,
        subtotal=float(registro["subtotal"]),
        igv=float(registro["igv"]),
        total=float(registro["total"]),
        cdr_codigo=registro.get("cdr_codigo") or "",
        cdr_mensaje=registro.get("cdr_mensaje") or "",
        intentos_envio=int(registro.get("intentos_envio", 0)),
        fecha_creacion=registro.get("created_at", ""),
    )


class FacturacionSUNATServicer(facturacion_pb2_grpc.FacturacionSUNATServiceServicer):
    def EmitirBoleta(self, request, context):
        corr_id = request.correlation_id.strip() or f"CORR-{uuid.uuid4().hex[:8].upper()}"
        idem_key = request.idempotency_key.strip()

        logger.info(
            f"[gRPC][{corr_id}] EmitirBoleta recibido | Idempotency-Key={idem_key} | Items={len(request.items)}"
        )

        if not idem_key:
            context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "El campo idempotency_key es obligatorio.",
            )
        if not request.items:
            context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "La boleta debe contener al menos un ítem.",
            )

        items = []
        for it in request.items:
            if it.cantidad <= 0 or it.precio_unitario <= 0:
                context.abort(
                    grpc.StatusCode.INVALID_ARGUMENT,
                    f"Cantidad y precio_unitario deben ser mayores a 0 (SKU: {it.sku}).",
                )
            items.append(
                {
                    "sku": it.sku,
                    "descripcion": it.descripcion,
                    "cantidad": it.cantidad,
                    "precio_unitario": it.precio_unitario,
                }
            )

        try:
            registro, duplicado = procesar_emision_boleta(
                idempotency_key=idem_key,
                correlation_id=corr_id,
                cliente_tipo_doc=request.cliente_tipo_doc or "DNI",
                cliente_num_doc=request.cliente_num_doc,
                cliente_nombre=request.cliente_nombre,
                moneda=request.moneda or "PEN",
                items=items,
            )
        except ConflictoIdempotenciaError as exc:
            logger.warning(f"[gRPC][{corr_id}] Conflicto de idempotencia: {exc}")
            context.abort(grpc.StatusCode.ALREADY_EXISTS, str(exc))
        except Exception as exc:
            logger.exception(f"[gRPC][{corr_id}] Error interno en EmitirBoleta: {exc}")
            context.abort(grpc.StatusCode.INTERNAL, f"Error interno de facturación: {exc}")

        logger.info(
            f"[gRPC][{corr_id}] Resultado {registro['numero_comprobante']} | "
            f"Estado={registro['estado']} | DuplicadoEvitado={duplicado} | Total={registro['total']}"
        )
        return _dict_a_response(registro, duplicado_evitado=duplicado, correlation_id_override=corr_id)

    def ConsultarEstadoBoleta(self, request, context):
        corr_id = request.correlation_id.strip() or f"CORR-{uuid.uuid4().hex[:8].upper()}"
        numero = request.numero_comprobante.strip()
        logger.info(f"[gRPC][{corr_id}] ConsultarEstadoBoleta | Comprobante={numero}")

        registro = obtener_boleta_por_numero(numero)
        if not registro:
            context.abort(
                grpc.StatusCode.NOT_FOUND,
                f"No se encontró la boleta {numero}.",
            )

        return _dict_a_response(registro, duplicado_evitado=False, correlation_id_override=corr_id)

    def ReintentarEnvio(self, request, context):
        corr_id = request.correlation_id.strip() or f"CORR-{uuid.uuid4().hex[:8].upper()}"
        numero = request.numero_comprobante.strip()
        logger.info(f"[gRPC][{corr_id}] ReintentarEnvio | Comprobante={numero}")

        try:
            registro = procesar_reintento_manual(
                numero_comprobante=numero,
                correlation_id=corr_id,
            )
        except BoletaNoEncontradaError as exc:
            context.abort(grpc.StatusCode.NOT_FOUND, str(exc))
        except EstadoTerminalError as exc:
            logger.warning(f"[gRPC][{corr_id}] Reintento rechazado: {exc}")
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(exc))
        except Exception as exc:
            logger.exception(f"[gRPC][{corr_id}] Error en ReintentarEnvio: {exc}")
            context.abort(grpc.StatusCode.INTERNAL, str(exc))

        logger.info(
            f"[gRPC][{corr_id}] Reintento completado {registro['numero_comprobante']} -> {registro['estado']}"
        )
        return _dict_a_response(registro, duplicado_evitado=False, correlation_id_override=corr_id)

    def ListarBoletas(self, request, context):
        limite = request.limite if request.limite > 0 else 50
        logger.info(f"[gRPC] ListarBoletas | limite={limite}")
        registros = listar_boletas(limite=limite)
        respuestas = [_dict_a_response(r, duplicado_evitado=False) for r in registros]
        return facturacion_pb2.ListarBoletasResponse(boletas=respuestas)


def serve(port: int = 50051) -> None:
    init_db()
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    facturacion_pb2_grpc.add_FacturacionSUNATServiceServicer_to_server(
        FacturacionSUNATServicer(),
        server,
    )
    server.add_insecure_port(f"[::]:{port}")
    server.start()
    logger.info(f"Servidor gRPC FacturacionSUNATService escuchando en [::]:{port}")
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        logger.info("Deteniendo servidor gRPC...")
        server.stop(grace=2)


if __name__ == "__main__":
    serve()
