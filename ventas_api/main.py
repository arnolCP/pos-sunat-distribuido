import logging
import uuid
from typing import List, Optional
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from ventas_api.grpc_client import grpc_client
from ventas_api.schemas import BoletaCreateRequest, BoletaResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
logger = logging.getLogger("ventas_api")

app = FastAPI(
    title="Servicio de Ventas API (Frontera REST)",
    version="1.0.0",
    description="Frontera pública REST/JSON y cliente gRPC para POS + Facturación SUNAT.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    corr_id = request.headers.get("X-Correlation-ID") or f"CORR-{uuid.uuid4().hex[:12].upper()}"
    request.state.correlation_id = corr_id
    logger.info(f"[REST][{corr_id}] -> {request.method} {request.url.path}")
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = corr_id
    logger.info(f"[REST][{corr_id}] <- HTTP {response.status_code}")
    return response


@app.get("/health")
def health_check():
    grpc_ok = grpc_client.verificar_conectividad()
    return {
        "status": "ok",
        "servicio": "ventas-api",
        "grpc_conectado": grpc_ok,
    }


@app.post("/api/v1/boletas", response_model=BoletaResponse)
def emitir_boleta(
    body: BoletaCreateRequest,
    request: Request,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    corr_id = request.state.correlation_id
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(
            status_code=400,
            detail={
                "error": "MISSING_IDEMPOTENCY_KEY",
                "detalle": "La cabecera Idempotency-Key es obligatoria.",
                "correlation_id": corr_id,
            },
        )

    resultado = grpc_client.emitir_boleta(
        payload=body.model_dump(),
        idempotency_key=idempotency_key.strip(),
        correlation_id=corr_id,
    )
    response.status_code = 200 if resultado.get("duplicado_evitado") else 201
    return resultado


@app.get("/api/v1/boletas/{numero}", response_model=BoletaResponse)
def consultar_boleta(numero: str, request: Request):
    return grpc_client.consultar_boleta(numero, request.state.correlation_id)


@app.post("/api/v1/boletas/{numero}/reintentar", response_model=BoletaResponse)
def reintentar_boleta(numero: str, request: Request):
    return grpc_client.reintentar_envio(numero, request.state.correlation_id)


@app.get("/api/v1/boletas", response_model=List[BoletaResponse])
def listar_boletas(request: Request, limite: int = 50):
    return grpc_client.listar_boletas(limite=limite, correlation_id=request.state.correlation_id)