
import os
import sqlite3
from pathlib import Path


DEFAULT_DB_PATH = Path(__file__).resolve().parent / "orders.db"
DB_PATH = os.getenv("ORDER_DB_PATH", str(DEFAULT_DB_PATH))


def get_connection():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT UNIQUE,
                book_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                total_price REAL NOT NULL CHECK (total_price >= 0),
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(orders)")
        }

        if "request_id" not in columns:
            connection.execute(
                "ALTER TABLE orders ADD COLUMN request_id TEXT"
            )

        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_request_id
            ON orders(request_id)
        """)

        connection.commit()


def create_order(
    request_id,
    book_id,
    quantity,
    total_price,
    status="pending"
):
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO orders
                (request_id, book_id, quantity, total_price, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (request_id, book_id, quantity, total_price, status)
        )

        connection.commit()
        return cursor.lastrowid


def get_order_by_request_id(request_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM orders
            WHERE request_id = ?
            """,
            (request_id,)
        ).fetchone()

        return dict(row) if row is not None else None


def update_order_status(request_id, status):
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE orders
            SET status = ?
            WHERE request_id = ?
              AND status = 'pending'
            """,
            (status, request_id)
        )

        connection.commit()
        return cursor.rowcount == 1
