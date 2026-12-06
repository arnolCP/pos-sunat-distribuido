from typing import List, Literal, Optional
from pydantic import BaseModel, Field, model_validator


class ItemVentaIn(BaseModel):
    sku: str = Field(..., min_length=1, examples=["PROD-101"])
    descripcion: str = Field(..., min_length=1, examples=["Laptop Gamer 15"])
    cantidad: int = Field(..., gt=0, examples=[1])
    precio_unitario: float = Field(..., gt=0, examples=[1250.00])


class BoletaCreateRequest(BaseModel):
    cliente_tipo_doc: Literal["DNI", "RUC"] = "DNI"
    cliente_num_doc: str = Field(..., examples=["71234567"])
    cliente_nombre: str = Field(..., min_length=2, examples=["Carlos Mendoza Ruiz"])
    moneda: Literal["PEN", "USD"] = "PEN"
    items: List[ItemVentaIn] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validar_documento(self):
        doc = self.cliente_num_doc.strip()
        if not doc.isdigit():
            raise ValueError("El número de documento debe contener solo dígitos.")
        if self.cliente_tipo_doc == "DNI" and len(doc) != 8:
            raise ValueError("El DNI debe tener exactamente 8 dígitos.")
        if self.cliente_tipo_doc == "RUC" and len(doc) != 11:
            raise ValueError("El RUC debe tener exactamente 11 dígitos.")
        self.cliente_num_doc = doc
        return self


class BoletaResponse(BaseModel):
    correlation_id: str
    idempotency_key: str
    numero_comprobante: str
    estado: str
    duplicado_evitado: bool
    subtotal: float
    igv: float
    total: float
    cdr_codigo: str = ""
    cdr_mensaje: str = ""
    intentos_envio: int
    fecha_creacion: Optional[str] = ""