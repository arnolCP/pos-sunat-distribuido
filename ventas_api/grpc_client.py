import sys
from pathlib import Path
import grpc
from fastapi import HTTPException

from ventas_api.config import GRPC_TARGET, GRPC_TIMEOUT_SECONDS

# Asegura que Python encuentre los stubs autogenerados en /generated
ROOT_DIR = Path(__file__).resolve().parent.parent
GENERATED_DIR = ROOT_DIR / "generated"
if str(GENERATED_DIR) not in sys.path:
    sys.path.insert(0, str(GENERATED_DIR))

import facturacion_pb2
import facturacion_pb2_grpc


class FacturacionGRPCClient:
    def __init__(self) -> None:
        self.channel = grpc.insecure_channel(GRPC_TARGET)
        self.stub = facturacion_pb2_grpc.FacturacionSUNATServiceStub(self.channel)

    def _mapear_error_grpc(self, exc: grpc.RpcError, correlation_id: str) -> HTTPException:
        code = exc.code()
        detalle = exc.details() or "Error de comunicación interna con Facturación."

        mapa = {
            grpc.StatusCode.DEADLINE_EXCEEDED: (504, "GATEWAY_TIMEOUT"),
            grpc.StatusCode.UNAVAILABLE: (503, "SERVICE_UNAVAILABLE"),
            grpc.StatusCode.ALREADY_EXISTS: (409, "CONFLICT"),
            grpc.StatusCode.FAILED_PRECONDITION: (409, "CONFLICT"),
            grpc.StatusCode.NOT_FOUND: (404, "NOT_FOUND"),
            grpc.StatusCode.INVALID_ARGUMENT: (400, "BAD_REQUEST"),
        }
        status_code, error_name = mapa.get(code, (502, "BAD_GATEWAY"))

        return HTTPException(
            status_code=status_code,
            detail={
                "error": error_name,
                "detalle": detalle,
                "correlation_id": correlation_id,
            },
        )

    def _a_diccionario(self, resp: facturacion_pb2.EmitirBoletaResponse) -> dict:
        return {
            "correlation_id": resp.correlation_id,
            "idempotency_key": resp.idempotency_key,
            "numero_comprobante": resp.numero_comprobante,
            "estado": facturacion_pb2.EstadoComprobante.Name(resp.estado),
            "duplicado_evitado": resp.duplicado_evitado,
            "subtotal": resp.subtotal,
            "igv": resp.igv,
            "total": resp.total,
            "cdr_codigo": resp.cdr_codigo,
            "cdr_mensaje": resp.cdr_mensaje,
            "intentos_envio": resp.intentos_envio,
            "fecha_creacion": resp.fecha_creacion,
        }

    def verificar_conectividad(self) -> bool:
        try:
            grpc.channel_ready_future(self.channel).result(timeout=1.0)
            return True
        except grpc.FutureTimeoutError:
            return False

    def emitir_boleta(self, payload: dict, idempotency_key: str, correlation_id: str) -> dict:
        items_proto = [
            facturacion_pb2.ItemVenta(
                sku=item["sku"],
                descripcion=item["descripcion"],
                cantidad=item["cantidad"],
                precio_unitario=item["precio_unitario"],
            )
            for item in payload["items"]
        ]
        request = facturacion_pb2.EmitirBoletaRequest(
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            cliente_tipo_doc=payload["cliente_tipo_doc"],
            cliente_num_doc=payload["cliente_num_doc"],
            cliente_nombre=payload["cliente_nombre"],
            moneda=payload["moneda"],
            items=items_proto,
        )
        try:
            resp = self.stub.EmitirBoleta(request, timeout=GRPC_TIMEOUT_SECONDS)
            return self._a_diccionario(resp)
        except grpc.RpcError as exc:
            raise self._mapear_error_grpc(exc, correlation_id)

    def consultar_boleta(self, numero: str, correlation_id: str) -> dict:
        request = facturacion_pb2.ConsultarEstadoRequest(
            numero_comprobante=numero,
            correlation_id=correlation_id,
        )
        try:
            resp = self.stub.ConsultarEstadoBoleta(request, timeout=GRPC_TIMEOUT_SECONDS)
            return self._a_diccionario(resp)
        except grpc.RpcError as exc:
            raise self._mapear_error_grpc(exc, correlation_id)

    def reintentar_envio(self, numero: str, correlation_id: str) -> dict:
        request = facturacion_pb2.ReintentarEnvioRequest(
            numero_comprobante=numero,
            correlation_id=correlation_id,
        )
        try:
            resp = self.stub.ReintentarEnvio(request, timeout=GRPC_TIMEOUT_SECONDS)
            return self._a_diccionario(resp)
        except grpc.RpcError as exc:
            raise self._mapear_error_grpc(exc, correlation_id)

    def listar_boletas(self, limite: int = 50, correlation_id: str = "LIST") -> list[dict]:
        request = facturacion_pb2.ListarBoletasRequest(limite=limite)
        try:
            resp = self.stub.ListarBoletas(request, timeout=GRPC_TIMEOUT_SECONDS)
            return [self._a_diccionario(b) for b in resp.boletas]
        except grpc.RpcError as exc:
            raise self._mapear_error_grpc(exc, correlation_id)


grpc_client = FacturacionGRPCClient()