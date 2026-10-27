
import sqlite3

from flask import Flask, jsonify, request
from database import DB_PATH, initialize_database

app = Flask(__name__)


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({
        "service": "catalog",
        "status": "healthy"
    }), 200


@app.route("/books", methods=["GET"])
def search_books():
    topic = request.args.get("topic", "").strip()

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
def get_book_info(book_id):
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        row = connection.execute(
            "SELECT * FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        if row is None:
            return jsonify({"error": "Book not found"}), 404

        return jsonify(dict(row)), 200

    finally:
        connection.close()


@app.route("/books/<int:book_id>", methods=["PATCH"])
def update_book(book_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or not data:
        return jsonify({"error": "Invalid JSON body"}), 400

    if any(key not in ("price", "quantity") for key in data):
        return jsonify({"error": "Only price and quantity can be updated"}), 400

    if "price" in data:
        price = data["price"]

        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not 0 <= price < float("inf")
        ):
            return jsonify({"error": "Invalid price"}), 400

    if "quantity" in data:
        quantity = data["quantity"]

        if type(quantity) is not int or quantity < 0:
            return jsonify({"error": "Invalid quantity"}), 400

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        existing = connection.execute(
            "SELECT id FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        if existing is None:
            return jsonify({"error": "Book not found"}), 404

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
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        cursor = connection.execute(
            """
            UPDATE books
            SET quantity = quantity - 1
            WHERE id = ? AND quantity > 0
            """,
            (book_id,)
        )

        if cursor.rowcount == 1:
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

        row = connection.execute(
            "SELECT id FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        if row is None:
            return jsonify({"error": "Book not found"}), 404

        return jsonify({"error": "Book out of stock"}), 409

    except sqlite3.Error:
        connection.rollback()
        app.logger.exception("Inventory reservation failed")
        return jsonify({"error": "Database operation failed"}), 500

    finally:
        connection.close()


if __name__ == "__main__":
    initialize_database()
    app.run(host="0.0.0.0", port=5001, debug=True)
