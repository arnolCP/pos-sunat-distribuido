from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import threading
from typing import Literal

ChaosMode = Literal["normal", "slow", "error_503", "always_503", "reject_422"]


@dataclass
class ChaosState:
    mode: ChaosMode = "normal"
    delay_seconds: float = 5.0
    fail_503_remaining: int = 2
    fail_503_initial: int = 2
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _cdr_store: dict[str, dict] = field(default_factory=dict, repr=False)
    _correlative_counter: int = field(default=0, repr=False)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "mode": self.mode,
                "delay_seconds": self.delay_seconds,
                "fail_503_remaining": self.fail_503_remaining,
                "fail_503_initial": self.fail_503_initial,
                "accepted_count": len(self._cdr_store),
            }

    def configure(
        self,
        mode: ChaosMode,
        delay_seconds: float | None = None,
        fail_503_attempts: int | None = None,
    ) -> dict:
        with self._lock:
            self.mode = mode
            if delay_seconds is not None and delay_seconds > 0:
                self.delay_seconds = delay_seconds
            elif mode == "slow" and self.delay_seconds <= 0:
                self.delay_seconds = 5.0
            if fail_503_attempts is not None and fail_503_attempts > 0:
                self.fail_503_initial = fail_503_attempts
                self.fail_503_remaining = fail_503_attempts
            elif mode == "error_503":
                if self.fail_503_initial <= 0:
                    self.fail_503_initial = 2
                self.fail_503_remaining = self.fail_503_initial
            return {
                "mode": self.mode,
                "delay_seconds": self.delay_seconds,
                "fail_503_remaining": self.fail_503_remaining,
                "fail_503_initial": self.fail_503_initial,
                "accepted_count": len(self._cdr_store),
            }

    def get_existing_cdr(self, numero_comprobante: str) -> dict | None:
        with self._lock:
            existing = self._cdr_store.get(numero_comprobante)
            if not existing:
                return None
            return {
                **existing,
                "ya_informado": True,
                "cdr_mensaje": f"Comprobante ya informado previamente ({existing['cdr_codigo']}).",
            }

    def consume_503_attempt(self) -> tuple[bool, int]:
        with self._lock:
            if self.mode == "always_503":
                return True, -1
            if self.mode == "error_503" and self.fail_503_remaining > 0:
                self.fail_503_remaining -= 1
                return True, self.fail_503_remaining
            return False, 0

    def issue_cdr(self, numero_comprobante: str, total: float, correlation_id: str) -> dict:
        with self._lock:
            if numero_comprobante in self._cdr_store:
                existing = self._cdr_store[numero_comprobante]
                return {
                    **existing,
                    "ya_informado": True,
                    "cdr_mensaje": f"Comprobante ya informado previamente ({existing['cdr_codigo']}).",
                }

            self._correlative_counter += 1
            cdr_codigo = f"CDR-SUNAT-2026-{self._correlative_counter:04d}"
            fecha_emision = datetime.now(timezone.utc).isoformat()
            raw = f"{numero_comprobante}|{total:.2f}|{correlation_id}|{cdr_codigo}|{fecha_emision}"
            cdr_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()

            record = {
                "estado": "ACEPTADA",
                "numero_comprobante": numero_comprobante,
                "cdr_codigo": cdr_codigo,
                "cdr_mensaje": f"La Boleta {numero_comprobante} ha sido aceptada por SUNAT.",
                "cdr_hash": cdr_hash,
                "fecha_recepcion": fecha_emision,
                "correlation_id": correlation_id,
                "ya_informado": False,
            }
            self._cdr_store[numero_comprobante] = record
            return dict(record)


chaos_state = ChaosState()