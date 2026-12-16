import os
import sqlite3

from flask import Flask, jsonify, request
from database import DB_PATH, initialize_database
from replication import register_replication


app = Flask(__name__)

# Catalog replication configuration
CATALOG_ROLE = os.getenv("CATALOG_ROLE", "primary")


# Protect replica from direct inventory writes
@app.before_request
def protect_replica():
    if (
        CATALOG_ROLE == "replica"
        and request.endpoint in ("update_book", "reserve_book")
    ):
        return jsonify({
            "error": "Write requests must be sent to the primary catalog"
        }), 403


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({
        "service": "catalog",
        "status": "healthy",
        "role": CATALOG_ROLE
    }), 200


@app.route("/books", methods=["GET"])
@app.route("/search/<path:topic>", methods=["GET"])
def search_books(topic=None):
    if topic is None:
        topic = request.args.get("topic", "").strip()
    else:
        topic = topic.strip()

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        if topic:
            rows = connection.execute(
                "SELECT * FROM books WHERE LOWER(topic) LIKE LOWER(?)",
                (f"%{topic}%",)
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM books"
            ).fetchall()

        books = [dict(row) for row in rows]

        return jsonify({"books": books}), 200

    finally:
        connection.close()


@app.route("/books/<int:book_id>", methods=["GET"])
@app.route("/info/<int:book_id>", methods=["GET"])
def get_book_info(book_id):
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        row = connection.execute(
            "SELECT * FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        if row is None:
            return jsonify({
                "error": "Book not found"
            }), 404

        return jsonify(dict(row)), 200

    finally:
        connection.close()


@app.route("/books/<int:book_id>", methods=["PATCH"])
def update_book(book_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or not data:
        return jsonify({
            "error": "Invalid JSON body"
        }), 400

    if any(key not in ("price", "quantity") for key in data):
        return jsonify({
            "error": "Only price and quantity can be updated"
        }), 400

    if "price" in data:
        price = data["price"]

        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not 0 <= price < float("inf")
        ):
            return jsonify({
                "error": "Invalid price"
            }), 400

    if "quantity" in data:
        quantity = data["quantity"]

        if type(quantity) is not int or quantity < 0:
            return jsonify({
                "error": "Invalid quantity"
            }), 400

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        existing = connection.execute(
            "SELECT id FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        if existing is None:
            return jsonify({
                "error": "Book not found"
            }), 404

        fields = []
        values = []

        if "price" in data:
            fields.append("price = ?")
            values.append(data["price"])

        if "quantity" in data:
            fields.append("quantity = ?")
            values.append(data["quantity"])

        values.append(book_id)

        connection.execute(
            f"UPDATE books SET {', '.join(fields)} WHERE id = ?",
            values
        )

        connection.commit()

        updated = connection.execute(
            "SELECT * FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        return jsonify(dict(updated)), 200

    finally:
        connection.close()


@app.route("/books/<int:book_id>/reserve", methods=["POST"])
def reserve_book(book_id):
    data = request.get_json(silent=True)

    # Support old requests with an empty body
    if data is None:
        if request.data and not request.is_json:
            return jsonify({
                "error": "Invalid JSON body"
            }), 400

        if request.is_json and request.data:
            return jsonify({
                "error": "Invalid JSON body"
            }), 400

        data = {}

    if not isinstance(data, dict):
        return jsonify({
            "error": "Invalid JSON body"
        }), 400

    quantity = data.get("quantity", 1)
    request_id = data.get("request_id")

    # Validate quantity
    if type(quantity) is not int or quantity <= 0:
        return jsonify({
            "error": "Invalid quantity"
        }), 400

    # Validate request ID when provided
    if request_id is not None:
        if not isinstance(request_id, str) or not request_id.strip():
            return jsonify({
                "error": "Invalid request_id"
            }), 400

        request_id = request_id.strip()

    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row

    try:
        # Acquire the SQLite write lock before checking stock
        connection.execute("BEGIN IMMEDIATE")

        # Check for a previous reservation
        if request_id is not None:
            existing = connection.execute(
                """
                SELECT book_id, quantity
                FROM reservations
                WHERE request_id = ?
                """,
                (request_id,)
            ).fetchone()

            if existing is not None:
                if (
                    existing["book_id"] != book_id
                    or existing["quantity"] != quantity
                ):
                    connection.rollback()

                    return jsonify({
                        "error": (
                            "request_id already used "
                            "for another reservation"
                        )
                    }), 409

                row = connection.execute(
                    "SELECT quantity FROM books WHERE id = ?",
                    (book_id,)
                ).fetchone()

                connection.commit()

                return jsonify({
                    "book_id": book_id,
                    "status": "already_reserved",
                    "remaining_quantity": row["quantity"]
                }), 200

        # Atomically reserve the requested quantity
        cursor = connection.execute(
            """
            UPDATE books
            SET quantity = quantity - ?
            WHERE id = ? AND quantity >= ?
            """,
            (quantity, book_id, quantity)
        )

        if cursor.rowcount != 1:
            row = connection.execute(
                "SELECT id FROM books WHERE id = ?",
                (book_id,)
            ).fetchone()

            connection.rollback()

            if row is None:
                return jsonify({
                    "error": "Book not found"
                }), 404

            return jsonify({
                "error": "Book out of stock"
            }), 409

        # Record the reservation in the same transaction
        if request_id is not None:
            connection.execute(
                """
                INSERT INTO reservations
                    (request_id, book_id, quantity)
                VALUES (?, ?, ?)
                """,
                (request_id, book_id, quantity)
            )

        row = connection.execute(
            "SELECT quantity FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        remaining_quantity = row["quantity"]

        connection.commit()

        return jsonify({
            "book_id": book_id,
            "status": "reserved",
            "remaining_quantity": remaining_quantity
        }), 200

    except sqlite3.Error:
        connection.rollback()

        app.logger.exception(
            "Inventory reservation failed"
        )

        return jsonify({
            "error": "Database operation failed"
        }), 500

    finally:
        connection.close()


# Register replication endpoints and synchronization hooks
register_replication(
    app,
    CATALOG_ROLE,
    lambda: DB_PATH
)


if __name__ == "__main__":
    initialize_database()

    print(
        f"Starting Catalog Service - Role: {CATALOG_ROLE}",
        flush=True
    )

    app.run(
        host="0.0.0.0",
        port=5001,
        debug=False
    )