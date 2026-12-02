"""Acceso a PostgreSQL con psycopg2.

Todas las consultas usan parámetros (%s) para evitar inyección SQL.
"""
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import RealDictCursor

from app.security import hashear_password

load_dotenv()

RAIZ = Path(__file__).resolve().parent.parent


def _conectar():
    url = os.getenv("DATABASE_URL")
    if url:
        return psycopg2.connect(url, cursor_factory=RealDictCursor)
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "inventario_ssr"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        cursor_factory=RealDictCursor,
    )


@contextmanager
def conexion():
    """Abre una conexión; confirma al salir bien y revierte si hay error."""
    conn = _conectar()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def consultar(sql, params=(), uno=False):
    with conexion() as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.fetchone() if uno else cur.fetchall()


def ejecutar(sql, params=()):
    """Ejecuta INSERT/UPDATE/DELETE y devuelve las filas afectadas."""
    with conexion() as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.rowcount


def insertar(sql, params=()):
    """Ejecuta un INSERT ... RETURNING id y devuelve el id nuevo."""
    with conexion() as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.fetchone()["id"]


def inicializar_bd():
    """Crea las tablas si no existen y siembra el administrador y datos demo."""
    esquema = (RAIZ / "sql" / "schema.sql").read_text(encoding="utf-8")
    with conexion() as conn:
        conn.cursor().execute(esquema)

    if not consultar("SELECT id FROM usuarios LIMIT 1", uno=True):
        ejecutar(
            "INSERT INTO usuarios (nombre, username, password_hash, rol) "
            "VALUES (%s, %s, %s, 'admin')",
            (
                os.getenv("ADMIN_NOMBRE", "Administrador"),
                os.getenv("ADMIN_USER", "admin"),
                hashear_password(os.getenv("ADMIN_PASSWORD", "Admin2026!")),
            ),
        )

    if os.getenv("SEED_DEMO", "1") == "1" and not consultar(
        "SELECT id FROM productos LIMIT 1", uno=True
    ):
        _sembrar_demo()


def _sembrar_demo():
    categorias = {
        "Computo": "Equipos y accesorios de cómputo",
        "Papeleria": "Artículos de oficina y escuela",
        "Redes": "Cables, switches y conectividad",
    }
    ids = {}
    for nombre, desc in categorias.items():
        ids[nombre] = insertar(
            "INSERT INTO categorias (nombre, descripcion) VALUES (%s, %s) RETURNING id",
            (nombre, desc),
        )
    productos = [
        ("COM-001", "Teclado mecánico", "Computo", 899, 15, 5),
        ("COM-002", "Mouse inalámbrico", "Computo", 349, 40, 10),
        ("COM-003", "Monitor 24 pulgadas", "Computo", 2799, 8, 3),
        ("COM-004", "Memoria USB 64 GB", "Computo", 159, 3, 10),
        ("PAP-001", "Cuaderno profesional", "Papeleria", 45, 120, 30),
        ("PAP-002", "Caja de bolígrafos", "Papeleria", 89, 25, 10),
        ("PAP-003", "Marcadores de pizarrón", "Papeleria", 120, 4, 8),
        ("RED-001", "Cable UTP Cat6 (metro)", "Redes", 12, 200, 50),
        ("RED-002", "Switch de 8 puertos", "Redes", 540, 6, 4),
        ("RED-003", "Router inalámbrico", "Redes", 780, 0, 3),
    ]
    admin = consultar("SELECT id FROM usuarios ORDER BY id LIMIT 1", uno=True)["id"]
    for sku, nombre, cat, precio, exist, minimo in productos:
        pid = insertar(
            "INSERT INTO productos (sku, nombre, categoria_id, precio, existencia, stock_minimo) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (sku, nombre, ids[cat], precio, exist, minimo),
        )
        if exist > 0:
            ejecutar(
                "INSERT INTO movimientos (producto_id, usuario_id, tipo, cantidad, motivo) "
                "VALUES (%s, %s, 'entrada', %s, 'Inventario inicial')",
                (pid, admin, exist),
            )


def registrar_movimiento(producto_id, usuario_id, tipo, cantidad, motivo):
    """Registra un movimiento y actualiza la existencia en UNA transacción.

    Devuelve la nueva existencia o None si no se pudo (producto inexistente,
    inactivo o salida mayor a la existencia).
    """
    with conexion() as conn:
        cur = conn.cursor()
        if tipo == "entrada":
            cur.execute(
                "UPDATE productos SET existencia = existencia + %s "
                "WHERE id = %s AND activo = TRUE RETURNING existencia",
                (cantidad, producto_id),
            )
        else:
            cur.execute(
                "UPDATE productos SET existencia = existencia - %s "
                "WHERE id = %s AND activo = TRUE AND existencia >= %s RETURNING existencia",
                (cantidad, producto_id, cantidad),
            )
        fila = cur.fetchone()
        if fila is None:
            return None
        cur.execute(
            "INSERT INTO movimientos (producto_id, usuario_id, tipo, cantidad, motivo) "
            "VALUES (%s, %s, %s, %s, %s)",
            (producto_id, usuario_id, tipo, cantidad, motivo),
        )
        return fila["existencia"]
