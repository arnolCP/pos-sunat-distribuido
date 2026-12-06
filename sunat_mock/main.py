from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from sunat_mock.chaos_state import ChaosMode, chaos_state

app = FastAPI(title="Mock SUNAT / OSE - Modo Caos", version="1.0.0")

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


class ChaosConfigRequest(BaseModel):
    mode: ChaosMode
    delay_seconds: float | None = Field(default=None, ge=0.0, le=30.0)
    fail_503_attempts: int | None = Field(default=None, ge=0, le=10)


class RecepcionBoletaRequest(BaseModel):
    numero_comprobante: str = Field(..., min_length=5)
    cliente_tipo_doc: str = Field(..., min_length=2)
    cliente_num_doc: str = Field(..., min_length=8)
    cliente_nombre: str = Field(..., min_length=1)
    moneda: Literal["PEN", "USD"] = "PEN"
    subtotal: float = Field(..., ge=0.0)
    igv: float = Field(..., ge=0.0)
    total: float = Field(..., gt=0.0)
    xml_ubl: str | None = None


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "sunat-mock", "chaos": chaos_state.snapshot()}


@app.get("/chaos/estado")
async def get_chaos_estado() -> dict:
    return chaos_state.snapshot()


@app.post("/chaos/configurar")
async def post_chaos_configurar(payload: ChaosConfigRequest) -> dict:
    updated = chaos_state.configure(
        mode=payload.mode,
        delay_seconds=payload.delay_seconds,
        fail_503_attempts=payload.fail_503_attempts,
    )
    return {"mensaje": "Modo Caos actualizado", "chaos": updated}


@app.post("/sunat/v1/recepcion-boleta")
async def recepcion_boleta(
    payload: RecepcionBoletaRequest,
    request: Request,
    x_correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
) -> JSONResponse:
    correlation_id = x_correlation_id or request.headers.get("x-correlation-id") or "CORR-MOCK-000"
    current = chaos_state.snapshot()

    # Si ya fue aceptado antes por SUNAT, devolver el CDR original sin re-emitir
    existing = chaos_state.get_existing_cdr(payload.numero_comprobante)
    if existing and current["mode"] not in ("always_503", "reject_422"):
        return JSONResponse(status_code=200, content=existing)

    if current["mode"] == "slow":
        await asyncio.sleep(current["delay_seconds"])
    elif current["mode"] == "normal":
        await asyncio.sleep(0.02)

    if current["mode"] == "reject_422":
        return JSONResponse(
            status_code=422,
            content={
                "estado": "REOBSERVADA",
                "numero_comprobante": payload.numero_comprobante,
                "codigo_error": "2011",
                "mensaje": f"Rechazo tributario simulado para {payload.cliente_num_doc} en {payload.numero_comprobante}.",
                "correlation_id": correlation_id,
            },
        )

    should_503, remaining = chaos_state.consume_503_attempt()
    if should_503:
        return JSONResponse(
            status_code=503,
            content={
                "estado": "ERROR_TEMPORAL",
                "numero_comprobante": payload.numero_comprobante,
                "mensaje": "SUNAT/OSE temporalmente no disponible (HTTP 503).",
                "reintentos_restantes_caos": remaining,
                "correlation_id": correlation_id,
            },
        )

    cdr = chaos_state.issue_cdr(
        numero_comprobante=payload.numero_comprobante,
        total=payload.total,
        correlation_id=correlation_id,
    )
    return JSONResponse(status_code=200, content=cdr)