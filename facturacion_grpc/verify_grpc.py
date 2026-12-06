import sys
import threading
import time
from concurrent import futures
from pathlib import Path

import grpc

ROOT_DIR = Path(__file__).resolve().parent.parent
GENERATED_DIR = ROOT_DIR / "generated"
for p in (str(ROOT_DIR), str(GENERATED_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from generated import facturacion_pb2, facturacion_pb2_grpc
from facturacion_grpc import business_logic
from facturacion_grpc.database import DB_PATH, init_db
from facturacion_grpc.server import FacturacionSUNATServicer


def run_verificacion():
    if DB_PATH.exists():
        DB_PATH.unlink()
    init_db()

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    facturacion_pb2_grpc.add_FacturacionSUNATServiceServicer_to_server(
        FacturacionSUNATServicer(), server
    )
    server.add_insecure_port("127.0.0.1:50051")
    server.start()
    time.sleep(0.3)

    try:
        with grpc.insecure_channel("127.0.0.1:50051") as channel:
            stub = facturacion_pb2_grpc.FacturacionSUNATServiceStub(channel)

            items_base = [
                facturacion_pb2.ItemVenta(
                    sku="PROD-101", descripcion="Laptop Gamer 15", cantidad=1, precio_unitario=1250.00
                ),
                facturacion_pb2.ItemVenta(
                    sku="PROD-102", descripcion="Mouse Inalámbrico", cantidad=2, precio_unitario=45.00
                ),
            ]

            # 1. Emisión normal
            r1 = stub.EmitirBoleta(
                facturacion_pb2.EmitirBoletaRequest(
                    idempotency_key="KEY-TEST-001",
                    correlation_id="CORR-TEST-01",
                    cliente_tipo_doc="DNI",
                    cliente_num_doc="71234567",
                    cliente_nombre="Carlos Mendoza Ruiz",
                    moneda="PEN",
                    items=items_base,
                )
            )
            assert r1.numero_comprobante == "B001-000001"
            assert r1.estado == facturacion_pb2.ACEPTADA
            assert r1.duplicado_evitado is False
            assert (r1.subtotal, r1.igv, r1.total) == (1135.59, 204.41, 1340.00)
            print("[OK 1] Emisión normal ->", r1.numero_comprobante, f"Total={r1.total}, IGV={r1.igv}")

            # 2. Doble clic (misma key y mismo payload)
            r2 = stub.EmitirBoleta(
                facturacion_pb2.EmitirBoletaRequest(
                    idempotency_key="KEY-TEST-001",
                    correlation_id="CORR-TEST-02",
                    cliente_tipo_doc="DNI",
                    cliente_num_doc="71234567",
                    cliente_nombre="Carlos Mendoza Ruiz",
                    moneda="PEN",
                    items=items_base,
                )
            )
            assert r2.numero_comprobante == "B001-000001"
            assert r2.duplicado_evitado is True
            print("[OK 2] Doble clic idempotente ->", r2.numero_comprobante, "duplicado_evitado=True")

            # 3. Conflicto de payload (misma key, monto distinto -> ALREADY_EXISTS)
            try:
                stub.EmitirBoleta(
                    facturacion_pb2.EmitirBoletaRequest(
                        idempotency_key="KEY-TEST-001",
                        correlation_id="CORR-TEST-03",
                        cliente_tipo_doc="DNI",
                        cliente_num_doc="71234567",
                        cliente_nombre="Carlos Mendoza Ruiz",
                        moneda="PEN",
                        items=[
                            facturacion_pb2.ItemVenta(
                                sku="PROD-101", descripcion="Laptop Alterada", cantidad=1, precio_unitario=999.00
                            )
                        ],
                    )
                )
                raise AssertionError("Debió lanzar ALREADY_EXISTS")
            except grpc.RpcError as err:
                assert err.code() == grpc.StatusCode.ALREADY_EXISTS
                print("[OK 3] Conflicto payload -> StatusCode.ALREADY_EXISTS capturado")

            # 4. Recuperación tras fallo temporal sin saltar correlativo
            original_adaptador = business_logic.enviar_boleta_a_sunat
            business_logic.enviar_boleta_a_sunat = lambda b, c: {
                "estado": "ERROR_TEMPORAL",
                "cdr_codigo": "",
                "cdr_mensaje": "Timeout simulado SUNAT",
                "intentos_envio": 3,
            }
            r4_fail = stub.EmitirBoleta(
                facturacion_pb2.EmitirBoletaRequest(
                    idempotency_key="KEY-TEST-002",
                    correlation_id="CORR-TEST-04A",
                    cliente_tipo_doc="DNI",
                    cliente_num_doc="76543210",
                    cliente_nombre="Ana Torres",
                    moneda="PEN",
                    items=items_base,
                )
            )
            assert r4_fail.numero_comprobante == "B001-000002"
            assert r4_fail.estado == facturacion_pb2.ERROR_TEMPORAL

            business_logic.enviar_boleta_a_sunat = original_adaptador
            r4_ok = stub.EmitirBoleta(
                facturacion_pb2.EmitirBoletaRequest(
                    idempotency_key="KEY-TEST-002",
                    correlation_id="CORR-TEST-04B",
                    cliente_tipo_doc="DNI",
                    cliente_num_doc="76543210",
                    cliente_nombre="Ana Torres",
                    moneda="PEN",
                    items=items_base,
                )
            )
            assert r4_ok.numero_comprobante == "B001-000002"
            assert r4_ok.estado == facturacion_pb2.ACEPTADA
            assert r4_ok.duplicado_evitado is True
            print("[OK 4] Recuperación tras fallo temporal -> Conservó", r4_ok.numero_comprobante)

            # 5. Listado de boletas
            lista = stub.ListarBoletas(facturacion_pb2.ListarBoletasRequest(limite=10))
            assert len(lista.boletas) == 2
            print("[OK 5] ListarBoletas ->", len(lista.boletas), "registros exactos en SQLite")

    finally:
        server.stop(grace=1)
        if DB_PATH.exists():
            DB_PATH.unlink()
        print("\n¡TODOS LOS 5 ESCENARIOS gRPC PASARON EXITOSAMENTE!")


if __name__ == "__main__":
    run_verificacion()
