import os
import sqlite3
import requests

from uuid import uuid4
from contextlib import nullcontext
from flask import Flask, jsonify, request, make_response

try:
    from . import database as order_database
    from .replication import OrderReplication
except ImportError:
    import database as order_database
    from replication import OrderReplication


app = Flask(__name__)

CATALOG_URL = os.getenv(
    "CATALOG_URL",
    "http://localhost:5001"
)


# Initialize order database
order_database.init_db()

# Initialize replication coordinator
order_replication = OrderReplication(
    app,
    order_database
)

# Preserve database helper interfaces
init_db = order_database.init_db
get_connection = order_database.get_connection

create_order = order_replication.create_order
get_order_by_request_id = (
    order_replication.get_order_by_request_id
)
update_order_status = (
    order_replication.update_order_status
)


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "service": "order",
        "status": "healthy",
        "role": order_replication.role
    }), 200


def fetch_book(book_id):
    response = requests.get(
        f"{CATALOG_URL}/books/{book_id}",
        timeout=5
    )

    if response.status_code == 404:
        return None

    response.raise_for_status()

    return response.json()


def reserve_book(book_id, quantity, request_id):
    response = requests.post(
        f"{CATALOG_URL}/books/{book_id}/reserve",
        json={
            "request_id": request_id,
            "quantity": quantity
        },
        timeout=5
    )

    return response


def complete_order(order):
    request_id = order["request_id"]
    book_id = order["book_id"]
    quantity = order["quantity"]

    # Already confirmed orders must not reserve again
    if order["status"] == "confirmed":
        return jsonify({
            "message": "Order already confirmed",
            "order": order
        }), 200

    # Rejected orders must not be retried
    if order["status"] == "rejected":
        return jsonify({
            "error": "Order already rejected",
            "order": order
        }), 409

    try:
        response = reserve_book(
            book_id,
            quantity,
            request_id
        )

    except requests.RequestException:
        return jsonify({
            "error": (
                "Catalog unavailable or reservation result unknown"
            ),
            "request_id": request_id,
            "status": "pending"
        }), 503

    if response.status_code == 200:
        try:
            updated = update_order_status(
                request_id,
                "confirmed"
            )

            confirmed_order = get_order_by_request_id(
                request_id
            )

            if (
                confirmed_order is None
                or confirmed_order["status"] != "confirmed"
            ):
                raise sqlite3.DatabaseError(
                    "Order confirmation could not be saved"
                )

        except sqlite3.Error:
            return jsonify({
                "error": (
                    "Reservation succeeded but order "
                    "confirmation could not be saved"
                ),
                "request_id": request_id,
                "status": "unknown"
            }), 503

        if updated:
            try:
                book = fetch_book(book_id)

                book_name = (
                    book["title"]
                    if book
                    else f"ID {book_id}"
                )

            except (
                requests.RequestException,
                KeyError,
                TypeError
            ):
                book_name = f"ID {book_id}"

            print(
                f"bought book {book_name}",
                flush=True
            )

        return jsonify({
            "message": "Order confirmed",
            "order": confirmed_order
        }), 200

    if response.status_code in (404, 409):
        try:
            details = response.json()

            if not isinstance(details, dict):
                details = {
                    "error": "Reservation rejected by Catalog"
                }

        except ValueError:
            details = {
                "error": "Reservation rejected by Catalog"
            }

        # Only known terminal failures are marked rejected
        is_final_rejection = (
            response.status_code == 404
            or (
                response.status_code == 409
                and details.get("error") == "Book out of stock"
            )
        )

        if not is_final_rejection:
            return jsonify({
                "error": "Reservation conflict",
                "details": details,
                "request_id": request_id,
                "status": "pending"
            }), 409

        try:
            updated = update_order_status(
                request_id,
                "rejected"
            )

            if not updated:
                saved_order = get_order_by_request_id(
                    request_id
                )

                if (
                    saved_order is None
                    or saved_order["status"] != "rejected"
                ):
                    raise sqlite3.DatabaseError(
                        "Order rejection could not be saved"
                    )

        except sqlite3.Error:
            return jsonify({
                "error": (
                    "Reservation rejected, "
                    "but order status update failed"
                ),
                "request_id": request_id,
                "status": "unknown"
            }), 503

        return jsonify({
            "error": "Reservation rejected",
            "details": details,
            "request_id": request_id,
            "status": "rejected"
        }), response.status_code

    return jsonify({
        "error": "Reservation could not be confirmed",
        "request_id": request_id,
        "status": "pending"
    }), 503


def process_order(request_id, book_id, quantity):
    # Check for an existing order
    existing_order = get_order_by_request_id(
        request_id
    )

    if existing_order is not None:
        if (
            existing_order["book_id"] != book_id
            or existing_order["quantity"] != quantity
        ):
            return jsonify({
                "error": (
                    "request_id already used for another order"
                )
            }), 409

        return complete_order(existing_order)

    # Fetch book information from Catalog
    try:
        book = fetch_book(book_id)

    except requests.RequestException:
        return jsonify({
            "error": "Catalog service unavailable"
        }), 503

    if book is None:
        return jsonify({
            "error": "Book not found"
        }), 404

    total_price = book["price"] * quantity

    # Save and synchronize pending order before reserving stock
    try:
        create_order(
            request_id=request_id,
            book_id=book_id,
            quantity=quantity,
            total_price=total_price,
            status="pending"
        )

    except sqlite3.IntegrityError:
        # Another request may have created this order
        existing_order = get_order_by_request_id(
            request_id
        )

        if existing_order is None:
            return jsonify({
                "error": "Could not create order"
            }), 409

        if (
            existing_order["book_id"] != book_id
            or existing_order["quantity"] != quantity
        ):
            return jsonify({
                "error": (
                    "request_id already used for another order"
                )
            }), 409

        return complete_order(existing_order)

    except sqlite3.Error:
        return jsonify({
            "error": "Order database or replication unavailable",
            "request_id": request_id,
            "status": "unknown"
        }), 503

    saved_order = get_order_by_request_id(
        request_id
    )

    if saved_order is None:
        return jsonify({
            "error": "Order could not be retrieved"
        }), 503

    return complete_order(saved_order)


@app.route("/orders", methods=["POST"])
@app.route("/purchase/<int:item_id>", methods=["POST"])
def place_order(item_id=None):
    data = request.get_json(silent=True)

    if item_id is not None:

        if data is None:
            if request.data:
                return jsonify({
                    "error": "Invalid JSON body"
                }), 400

            data = {}

        if not isinstance(data, dict):
            return jsonify({
                "error": "Invalid JSON body"
            }), 400

        if "book_id" in data and data["book_id"] != item_id:
            return jsonify({
                "error": "Book ID does not match URL"
            }), 400

        data["book_id"] = item_id

        data.setdefault(
            "request_id",
            str(uuid4())
        )

    elif not isinstance(data, dict):
        return jsonify({
            "error": "Invalid JSON body"
        }), 400

    request_id = data.get("request_id")
    book_id = data.get("book_id")
    quantity = data.get("quantity", 1)

    # Validate request ID
    if (
        not isinstance(request_id, str)
        or not request_id.strip()
    ):
        return jsonify({
            "error": "Invalid request_id"
        }), 400

    request_id = request_id.strip()

    # Validate book ID
    if type(book_id) is not int or book_id <= 0:
        return jsonify({
            "error": "Invalid book_id"
        }), 400

    # Validate quantity
    if type(quantity) is not int or quantity <= 0:
        return jsonify({
            "error": "Invalid quantity"
        }), 400

    # Route the request to its assigned order worker
    if not order_replication.owns_request(request_id):

        try:
            response = order_replication.forward_purchase({
                "request_id": request_id,
                "book_id": book_id,
                "quantity": quantity
            })

            result = jsonify(response.json())

            worker = response.headers.get(
                "X-Order-Worker"
            )

            if worker:
                result.headers["X-Order-Worker"] = worker

            return result, response.status_code

        except (requests.RequestException, ValueError):
            return jsonify({
                "error": (
                    "Assigned order worker unavailable "
                    "or result unknown"
                ),
                "request_id": request_id
            }), 503

    # Serialize workflows handled by this worker
    # In standalone mode, retain Lab 1 concurrency behavior
    workflow_context = (
        order_replication.workflow_lock
        if order_replication.enabled
        else nullcontext()
    )

    try:
        with workflow_context:
            result = make_response(
                process_order(
                    request_id,
                    book_id,
                    quantity
                )
            )

    except sqlite3.Error:
        result = make_response(jsonify({
            "error": "Order database or replication unavailable",
            "request_id": request_id,
            "status": "unknown"
        }), 503)

    # Identify the worker that processed the purchase
    result.headers["X-Order-Worker"] = (
        order_replication.role
    )

    return result


if __name__ == "__main__":
    print(
        f"Starting Order Service - Role: {order_replication.role}",
        flush=True
    )

    app.run(
        host="0.0.0.0",
        port=5002,
        debug=False
    )