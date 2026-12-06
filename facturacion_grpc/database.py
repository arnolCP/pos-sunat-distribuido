import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(__file__).resolve().parent / "facturacion.db"
DB_LOCK = threading.Lock()


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with DB_LOCK:
        conn = get_connection()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS boletas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    payload_hash TEXT NOT NULL,
                    numero_comprobante TEXT UNIQUE NOT NULL,
                    cliente_tipo_doc TEXT NOT NULL,
                    cliente_num_doc TEXT NOT NULL,
                    cliente_nombre TEXT NOT NULL,
                    moneda TEXT NOT NULL,
                    subtotal REAL NOT NULL,
                    igv REAL NOT NULL,
                    total REAL NOT NULL,
                    estado TEXT NOT NULL,
                    cdr_codigo TEXT DEFAULT '',
                    cdr_mensaje TEXT DEFAULT '',
                    intentos_envio INTEGER NOT NULL DEFAULT 0,
                    correlation_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS boleta_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    boleta_id INTEGER NOT NULL,
                    sku TEXT NOT NULL,
                    descripcion TEXT NOT NULL,
                    cantidad INTEGER NOT NULL,
                    precio_unitario REAL NOT NULL,
                    FOREIGN KEY (boleta_id) REFERENCES boletas(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS auditoria_eventos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    numero_comprobante TEXT NOT NULL,
                    correlation_id TEXT NOT NULL,
                    evento TEXT NOT NULL,
                    detalle TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()


def registrar_auditoria(
    conn: sqlite3.Connection,
    numero_comprobante: str,
    correlation_id: str,
    evento: str,
    detalle: str,
) -> None:
    ahora = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO auditoria_eventos (numero_comprobante, correlation_id, evento, detalle, timestamp)
        VALUES (?, ?, ?, ?, ?)
        """,
        (numero_comprobante, correlation_id, evento, detalle, ahora),
    )


def obtener_boleta_por_idempotency_key(idempotency_key: str) -> Optional[Dict[str, Any]]:
    with DB_LOCK:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT * FROM boletas WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def obtener_boleta_por_numero(numero_comprobante: str) -> Optional[Dict[str, Any]]:
    with DB_LOCK:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT * FROM boletas WHERE numero_comprobante = ?",
                (numero_comprobante,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def obtener_items_boleta(boleta_id: int) -> List[Dict[str, Any]]:
    with DB_LOCK:
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT sku, descripcion, cantidad, precio_unitario FROM boleta_items WHERE boleta_id = ?",
                (boleta_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def listar_boletas(limite: int = 50) -> List[Dict[str, Any]]:
    limite_seguro = limite if limite and limite > 0 else 50
    with DB_LOCK:
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT * FROM boletas ORDER BY id DESC LIMIT ?",
                (limite_seguro,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def crear_boleta_pendiente(
    idempotency_key: str,
    payload_hash: str,
    cliente_tipo_doc: str,
    cliente_num_doc: str,
    cliente_nombre: str,
    moneda: str,
    subtotal: float,
    igv: float,
    total: float,
    correlation_id: str,
    items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    with DB_LOCK:
        conn = get_connection()
        try:
            # Verificar nuevamente dentro del Lock por si hubo una petición simultánea
            existente = conn.execute(
                "SELECT * FROM boletas WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existente:
                return dict(existente)

            total_filas = conn.execute("SELECT COUNT(*) FROM boletas").fetchone()[0]
            numero_comprobante = f"B001-{total_filas + 1:06d}"
            fecha_creacion = datetime.now(timezone.utc).isoformat()

            cursor = conn.execute(
                """
                INSERT INTO boletas (
                    idempotency_key, payload_hash, numero_comprobante,
                    cliente_tipo_doc, cliente_num_doc, cliente_nombre, moneda,
                    subtotal, igv, total, estado, cdr_codigo, cdr_mensaje,
                    intentos_envio, correlation_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDIENTE', '', '', 0, ?, ?)
                """,
                (
                    idempotency_key,
                    payload_hash,
                    numero_comprobante,
                    cliente_tipo_doc,
                    cliente_num_doc,
                    cliente_nombre,
                    moneda,
                    subtotal,
                    igv,
                    total,
                    correlation_id,
                    fecha_creacion,
                ),
            )
            boleta_id = cursor.lastrowid

            for item in items:
                conn.execute(
                    """
                    INSERT INTO boleta_items (boleta_id, sku, descripcion, cantidad, precio_unitario)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        boleta_id,
                        item["sku"],
                        item["descripcion"],
                        item["cantidad"],
                        item["precio_unitario"],
                    ),
                )

            registrar_auditoria(
                conn,
                numero_comprobante,
                correlation_id,
                "CREADA_PENDIENTE",
                f"Boleta reservada con clave idempotente {idempotency_key}",
            )
            conn.commit()

            creada = conn.execute(
                "SELECT * FROM boletas WHERE id = ?",
                (boleta_id,),
            ).fetchone()
            return dict(creada)
        finally:
            conn.close()


def actualizar_estado_boleta(
    numero_comprobante: str,
    nuevo_estado: str,
    correlation_id: str,
    cdr_codigo: Optional[str] = None,
    cdr_mensaje: Optional[str] = None,
    intentos_envio: Optional[int] = None,
) -> Dict[str, Any]:
    with DB_LOCK:
        conn = get_connection()
        try:
            actual = conn.execute(
                "SELECT * FROM boletas WHERE numero_comprobante = ?",
                (numero_comprobante,),
            ).fetchone()
            if not actual:
                raise ValueError(f"Boleta {numero_comprobante} no encontrada")

            cdr_cod_final = cdr_codigo if cdr_codigo is not None else actual["cdr_codigo"]
            cdr_msg_final = cdr_mensaje if cdr_mensaje is not None else actual["cdr_mensaje"]
            intentos_final = (
                intentos_envio if intentos_envio is not None else actual["intentos_envio"]
            )

            conn.execute(
                """
                UPDATE boletas
                SET estado = ?, cdr_codigo = ?, cdr_mensaje = ?, intentos_envio = ?
                WHERE numero_comprobante = ?
                """,
                (
                    nuevo_estado,
                    cdr_cod_final,
                    cdr_msg_final,
                    intentos_final,
                    numero_comprobante,
                ),
            )

            registrar_auditoria(
                conn,
                numero_comprobante,
                correlation_id,
                f"ESTADO_{nuevo_estado}",
                f"Transición a {nuevo_estado}. CDR: {cdr_cod_final} - {cdr_msg_final}",
            )
            conn.commit()

            actualizada = conn.execute(
                "SELECT * FROM boletas WHERE numero_comprobante = ?",
                (numero_comprobante,),
            ).fetchone()
            return dict(actualizada)
        finally:
            conn.close()
