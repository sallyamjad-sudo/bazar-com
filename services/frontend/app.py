
import os

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

CATALOG_URL = os.getenv("CATALOG_URL", "http://localhost:5001")


# Health Check
@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "service": "frontend",
        "status": "healthy"
    }), 200


# Get All Books / Search by Topic
@app.route("/books", methods=["GET"])
def get_books():
    try:
        params = {}
        topic = request.args.get("topic")

        if topic:
            params["topic"] = topic

        response = requests.get(
            f"{CATALOG_URL}/books",
            params=params,
            timeout=5
        )
        response.raise_for_status()

        return jsonify(response.json()), 200

    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Catalog service unavailable"
        }), 503


# Get Book Information by ID
@app.route("/books/<int:book_id>", methods=["GET"])
def get_book(book_id):
    try:
        response = requests.get(
            f"{CATALOG_URL}/books/{book_id}",
            timeout=5
        )

        if response.status_code == 404:
            return jsonify({
                "error": "Book not found"
            }), 404

        response.raise_for_status()

        return jsonify(response.json()), 200

    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Catalog service unavailable"
        }), 503


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
